"""Constantes do Sistema Nacional NFS-e (leiaute 1.01)."""

from __future__ import annotations

import os
from datetime import datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

from emissor.nfse import codes

NS_NFSE = "http://www.sped.fazenda.gov.br/nfse"
NS_DSIG = "http://www.w3.org/2000/09/xmldsig#"
VERSAO_LEIAUTE = "1.01"

# Faixas de série da DPS por canal de emissão (fora da faixa → rejeição E0010).
SERIE_API_MIN = 1
SERIE_API_MAX = 49999

# Endpoint da Sefin para o leiaute 1.02 na produção (gov.br, "APIs - Prod. Restrita e Produção": "Ambiente 2 · v1.02
# (Releases 1, 2 e 3)" https://sefin.nfse.gov.br/v2/docs/index), em convivência com o da 1.01.
SEFIN_URL_V102_PRODUCAO = "https://sefin.nfse.gov.br/v2"

URL_CONSULTA_PUBLICA = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={chave}"


class Ambiente(StrEnum):
    """``tpAmb`` da DPS: 1 = Produção, 2 = Homologação (Produção Restrita)."""

    PRODUCAO = "1"
    HOMOLOGACAO = "2"

    @property
    def sefin_url(self) -> str:
        return {
            Ambiente.PRODUCAO: "https://sefin.nfse.gov.br/SefinNacional",
            Ambiente.HOMOLOGACAO: "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
        }[self]

    def sefin_url_da_versao(self, versao: str | None) -> str:
        """Endpoint da Sefin para um documento na ``versao`` do leiaute. Na produção a 1.02 tem endpoint próprio
        (``/v2``, em convivência com a 1.01); na Produção Restrita as duas versões vão pelo mesmo."""
        if versao == "1.02" and self is Ambiente.PRODUCAO:
            return SEFIN_URL_V102_PRODUCAO
        return self.sefin_url

    @property
    def adn_url(self) -> str:
        return {
            Ambiente.PRODUCAO: "https://adn.nfse.gov.br",
            Ambiente.HOMOLOGACAO: "https://adn.producaorestrita.nfse.gov.br",
        }[self]

    @property
    def descricao(self) -> str:
        return {Ambiente.PRODUCAO: "Produção", Ambiente.HOMOLOGACAO: "Homologação (Produção Restrita)"}[self]


# Pasta do XSD (``xsd/<pasta>``) usada em cada ambiente. A NT 009 (finNFSe em infDPS, CST/cClassTrib em
# IBSCBS/valores/trib, vAjusteBC) entrou na Produção Restrita em 20/10/2026 e entra na Produção em 01/12/2026
# (comunicado do CGNFS-e de 20/10/2026: o leiaute atual vale até 30/11/2026). O builder e o XSD seguem ``leiaute()``.
# Em 25/11/2026 a Produção Restrita passou ao pacote "Esquemas XSD Produção Restrita 20261124" (``v1_01_nt009_20261124``):
# indDest/dest saem do grupo IBSCBS e vão para infDPS (indDest obrigatório em toda DPS, logo depois de toma), o comExt
# troca vServMoeda/nDI/nRE por nFatura/vFatura/nDUIMP/nDUE/nContCambio e entram condomínios, cMun do evento e
# vAjusteBCIBSCBSComExt. A Produção continua indo para ``v1_01_nt009`` (20/10) em 01/12 até a Sefin publicar o pacote de
# produção: se ele for o de 24/11, basta trocar ``LEIAUTE_NT009_PRODUCAO``.
# Em 26/11/2026 de manhã a Produção Restrita recusou indDest em infDPS (E1235, "esperado interm, serv") e, à tarde,
# passou a exigi-lo (E1235, "esperado indDest", visto às 15:45 e em 27/11): a Sefin troca de pacote sem aviso. Por isso
# o pacote da NT 009 de cada ambiente é só o ponto de partida: uma recusa E1235 sobre o indDest troca o pacote do
# ambiente (``usar_pacote``) e a mesma DPS é montada de novo e reenviada (``services/emissao.py``). A troca vale
# para o processo inteiro até o servidor reiniciar.
# Em 30/11/2026 a página "Atualizações e Implantações" do gov.br ainda não tinha a NT 009 na coluna Produção e o
# comunicado de 29/10/2026 diz só que os releases 1 a 3 "deverão estar em produção em 01/12/2026", com cronograma formal
# a publicar. Por isso, em produção, o pacote de 01/12 também é só o ponto de partida: um E1235 da Sefin (falha de
# esquema, nada registrado) faz a mesma DPS ser montada e reenviada nos outros pacotes, inclusive no leiaute anterior
# (``pacotes_alternativos``/``usar_pacote``), e o pacote aceito vale para as próximas notas até o servidor reiniciar.
# Em 08/12/2026 os releases 1 a 3 da NT 009 (leiaute 1.02, ``versao="1.02"``) entraram na Produção e na Produção
# Restrita. O gov.br diz que a 1.02 vai por endpoints novos, em convivência com a 1.01, mas não publicou os endereços
# nem o XSD; integradores relatam E1235 sobre o atributo ``versao`` nos endpoints atuais (na Produção Restrita desde
# 07/12), e a produção ainda aceitava a 1.01 em 08/12. Por isso a 1.02 (``v1_02``, cópia do pacote de 24/11 com
# ``versao="1.02"``) entra só como mais um pacote a tentar depois de um E1235, nos dois ambientes.
# Em 17/12/2026 o gov.br já tinha o pacote oficial da 1.02 (esquemas-xsd-v1.02-20261208, igual ao da Produção Restrita)
# e, na página "APIs - Prod. Restrita e Produção", os endpoints da 1.02 em produção (``SEFIN_URL_V102_PRODUCAO``), em
# convivência com a 1.01 e sem data de fim; a Produção Restrita tem um endpoint só para as duas versões. Conferido com
# GET na Sefin no mesmo dia: /v2 responde as mesmas rotas (Swagger com servers "/v2/") e a produção ainda aceitava a
# 1.01 no endpoint de sempre. A 1.02 continua só como pacote a tentar depois de um E1235.
LEIAUTE_ANTERIOR = "v1_01"
LEIAUTE_NT009 = "v1_01_nt009"
LEIAUTE_NT009_20261124 = "v1_01_nt009_20261124"
LEIAUTE_V102 = "v1_02"
LEIAUTES_NT009 = (LEIAUTE_NT009, LEIAUTE_NT009_20261124, LEIAUTE_V102)
# Pacotes que a Sefin de produção pode estar usando a partir de 01/12, na ordem em que são tentados.
LEIAUTES_PRODUCAO = (LEIAUTE_NT009, LEIAUTE_NT009_20261124, LEIAUTE_ANTERIOR, LEIAUTE_V102)
# Pacote da produção para DPS com dhEmi desde 01/12 (pode virar o anterior se a Sefin ainda não tiver trocado).
LEIAUTE_NT009_PRODUCAO = LEIAUTE_NT009


# Teste: ``EMISSOR_LEIAUTE_PRODUCAO`` (uma pasta de ``LEIAUTES_PRODUCAO``) troca o pacote de partida da produção, para
# conferir um pacote antes de a Sefin exigi-lo (ex.: ``v1_02`` na instância de testes, 17/12/2026). Os outros continuam
# como alternativa num E1235.
def pacote_de_partida_producao(padrao: str = LEIAUTE_NT009) -> str:
    """Pacote de partida da produção: o de ``EMISSOR_LEIAUTE_PRODUCAO``, se for um de ``LEIAUTES_PRODUCAO``."""
    valor = os.environ.get("EMISSOR_LEIAUTE_PRODUCAO", "")
    return valor if valor in LEIAUTES_PRODUCAO else padrao


LEIAUTE_NT009_PRODUCAO = pacote_de_partida_producao()
INICIO_NT009_PRODUCAO = datetime(2026, 12, 1, tzinfo=ZoneInfo("America/Sao_Paulo"))
LEIAUTE_NT009_HOMOLOGACAO = LEIAUTE_NT009_20261124


# Na produção, os fatos geradores novos da NT 009 (99.02 a 99.05) só existem na 1.02, pelos endpoints novos (/v2), desde
# 08/12/2026 por volta das 20h (gov.br, "Releases 1, 2 e 3 da Nota Técnica 009 são disponibilizadas em Ambiente de
# Produção"): o endpoint de sempre continua só com a 1.01 (NT 004 + NT 007), sem o grupo do imóvel nem o dos bens móveis.
# Por isso a locação de imóvel (99.03) e a de bens móveis (99.04.01) vão sempre na 1.02, sem depender do pacote em uso
# pelas outras notas (``usar_pacote``) e sem mudá-lo. Na Produção Restrita um endpoint só atende as duas versões, e todos
# os pacotes dela são da NT 009: a locação segue o pacote do ambiente.
INICIO_V102_PRODUCAO = datetime(2026, 12, 8, 20, 0, tzinfo=ZoneInfo("America/Sao_Paulo"))


def leiaute_proprio(ambiente: Ambiente, c_trib_nac: str | None, quando: datetime | None = None) -> str | None:
    """Pacote fixo do serviço no ambiente, fora do pacote em uso pelas outras notas: a 1.02 para a locação (99.03 e
    99.04.01) na produção desde 08/12/2026. None quando o serviço segue o pacote do ambiente."""
    if ambiente is not Ambiente.PRODUCAO or not codes.tem_dados_locacao(c_trib_nac):
        return None
    quando = quando or datetime.now(ZoneInfo("America/Sao_Paulo"))
    return LEIAUTE_V102 if quando >= INICIO_V102_PRODUCAO else None


def leiaute(ambiente: Ambiente, quando: datetime | None = None, c_trib_nac: str | None = None) -> str:
    """Pasta do XSD do ambiente na data ``quando`` (com fuso; sem ela, agora). A homologação já está toda na NT 009.
    Com ``c_trib_nac``, a do serviço (``leiaute_proprio``: locação na produção sempre na 1.02)."""
    quando = quando or datetime.now(ZoneInfo("America/Sao_Paulo"))
    if proprio := leiaute_proprio(ambiente, c_trib_nac, quando):
        return proprio
    if ambiente is Ambiente.HOMOLOGACAO:
        return LEIAUTE_NT009_HOMOLOGACAO
    return LEIAUTE_NT009_PRODUCAO if quando >= INICIO_NT009_PRODUCAO else LEIAUTE_ANTERIOR


def pacotes_alternativos(ambiente: Ambiente, enviado: str) -> list[str]:
    """Outros pacotes a tentar quando a Sefin recusa a DPS no pacote ``enviado`` por falha de esquema (E1235). Na
    homologação só os da NT 009; na produção também o leiaute anterior (a troca de 01/12 pode atrasar)."""
    todos = LEIAUTES_NT009 if ambiente is Ambiente.HOMOLOGACAO else LEIAUTES_PRODUCAO
    if enviado not in todos:
        return []
    return [p for p in todos if p != enviado]


def usar_pacote(ambiente: Ambiente, pasta: str) -> None:
    """Passa o ambiente ao pacote ``pasta`` (na produção, para as DPS desde 01/12). Vale até o servidor reiniciar."""
    global LEIAUTE_NT009_HOMOLOGACAO, LEIAUTE_NT009_PRODUCAO
    if ambiente is Ambiente.HOMOLOGACAO:
        LEIAUTE_NT009_HOMOLOGACAO = pasta
    else:
        LEIAUTE_NT009_PRODUCAO = pasta


def eh_nt009(pasta: str) -> bool:
    """O leiaute é da NT 009 (qualquer pacote)."""
    return pasta in LEIAUTES_NT009


def dest_em_infdps(pasta: str) -> bool:
    """indDest/dest em infDPS (pacote de 24/11/2026 e leiaute 1.02) em vez do grupo IBSCBS."""
    return pasta in (LEIAUTE_NT009_20261124, LEIAUTE_V102)


def versao_do_leiaute(pasta: str) -> str:
    """Atributo ``versao`` da DPS e do pedido de evento no pacote ``pasta``."""
    return "1.02" if pasta == LEIAUTE_V102 else VERSAO_LEIAUTE
