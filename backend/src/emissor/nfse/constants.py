"""Constantes do Sistema Nacional NFS-e (leiaute 1.01)."""

from __future__ import annotations

from datetime import datetime
from enum import StrEnum
from zoneinfo import ZoneInfo

NS_NFSE = "http://www.sped.fazenda.gov.br/nfse"
NS_DSIG = "http://www.w3.org/2000/09/xmldsig#"
VERSAO_LEIAUTE = "1.02"

# Faixas de sÃ©rie da DPS por canal de emissÃ£o (fora da faixa â†’ rejeiÃ§Ã£o E0010).
SERIE_API_MIN = 1
SERIE_API_MAX = 49999

URL_CONSULTA_PUBLICA = "https://www.nfse.gov.br/ConsultaPublica/?tpc=1&chave={chave}"


class Ambiente(StrEnum):
    """``tpAmb`` da DPS: 1 = ProduÃ§Ã£o, 2 = HomologaÃ§Ã£o (ProduÃ§Ã£o Restrita)."""

    PRODUCAO = "1"
    HOMOLOGACAO = "2"

    @property
    def sefin_url(self) -> str:
        return {
            Ambiente.PRODUCAO: "https://sefin.nfse.gov.br/SefinNacional",
            Ambiente.HOMOLOGACAO: "https://sefin.producaorestrita.nfse.gov.br/SefinNacional",
        }[self]

    @property
    def adn_url(self) -> str:
        return {
            Ambiente.PRODUCAO: "https://adn.nfse.gov.br",
            Ambiente.HOMOLOGACAO: "https://adn.producaorestrita.nfse.gov.br",
        }[self]

    @property
    def descricao(self) -> str:
        return {Ambiente.PRODUCAO: "ProduÃ§Ã£o", Ambiente.HOMOLOGACAO: "HomologaÃ§Ã£o (ProduÃ§Ã£o Restrita)"}[self]


# Pasta do XSD (``xsd/<pasta>``) usada em cada ambiente. A NT 009 (finNFSe em infDPS, CST/cClassTrib em
# IBSCBS/valores/trib, vAjusteBC) entrou na ProduÃ§Ã£o Restrita em 20/10/2026 e entra na ProduÃ§Ã£o em 01/12/2026
# (comunicado do CGNFS-e de 20/10/2026: o leiaute atual vale atÃ© 30/11/2026). O builder e o XSD seguem ``leiaute()``.
# Em 25/11/2026 a ProduÃ§Ã£o Restrita passou ao pacote "Esquemas XSD ProduÃ§Ã£o Restrita 20261124" (``v1_01_nt009_20261124``):
# indDest/dest saem do grupo IBSCBS e vÃ£o para infDPS (indDest obrigatÃ³rio em toda DPS, logo depois de toma), o comExt
# troca vServMoeda/nDI/nRE por nFatura/vFatura/nDUIMP/nDUE/nContCambio e entram condomÃ­nios, cMun do evento e
# vAjusteBCIBSCBSComExt. A ProduÃ§Ã£o continua indo para ``v1_01_nt009`` (20/10) em 01/12 atÃ© a Sefin publicar o pacote de
# produÃ§Ã£o: se ele for o de 24/11, basta trocar ``LEIAUTE_NT009_PRODUCAO``.
# Em 26/11/2026 de manhÃ£ a ProduÃ§Ã£o Restrita recusou indDest em infDPS (E1235, "esperado interm, serv") e, Ã  tarde,
# passou a exigi-lo (E1235, "esperado indDest", visto Ã s 15:45 e em 27/11): a Sefin troca de pacote sem aviso. Por isso
# o pacote da NT 009 de cada ambiente Ã© sÃ³ o ponto de partida: uma recusa E1235 sobre o indDest troca o pacote do
# ambiente (``usar_pacote``) e a mesma DPS Ã© montada de novo e reenviada (``services/emissao.py``). A troca vale
# para o processo inteiro atÃ© o servidor reiniciar.
# Em 30/11/2026 a pÃ¡gina "AtualizaÃ§Ãµes e ImplantaÃ§Ãµes" do gov.br ainda nÃ£o tinha a NT 009 na coluna ProduÃ§Ã£o e o
# comunicado de 29/10/2026 diz sÃ³ que os releases 1 a 3 "deverÃ£o estar em produÃ§Ã£o em 01/12/2026", com cronograma formal
# a publicar. Por isso, em produÃ§Ã£o, o pacote de 01/12 tambÃ©m Ã© sÃ³ o ponto de partida: um E1235 da Sefin (falha de
# esquema, nada registrado) faz a mesma DPS ser montada e reenviada nos outros pacotes, inclusive no leiaute anterior
# (``pacotes_alternativos``/``usar_pacote``), e o pacote aceito vale para as prÃ³ximas notas atÃ© o servidor reiniciar.
LEIAUTE_ANTERIOR = "v1_01"
LEIAUTE_NT009 = "v1_01_nt009"
LEIAUTE_NT009_20261124 = "v1_01_nt009_20261124"
LEIAUTES_NT009 = (LEIAUTE_NT009, LEIAUTE_NT009_20261124)
# Pacotes que a Sefin de produÃ§Ã£o pode estar usando a partir de 01/12, na ordem em que sÃ£o tentados.
LEIAUTES_PRODUCAO = (LEIAUTE_NT009, LEIAUTE_NT009_20261124, LEIAUTE_ANTERIOR)
# Pacote da produÃ§Ã£o para DPS com dhEmi desde 01/12 (pode virar o anterior se a Sefin ainda nÃ£o tiver trocado).
LEIAUTE_NT009_PRODUCAO = LEIAUTE_NT009
INICIO_NT009_PRODUCAO = datetime(2026, 12, 1, tzinfo=ZoneInfo("America/Sao_Paulo"))
LEIAUTE_NT009_HOMOLOGACAO = LEIAUTE_NT009_20261124


def leiaute(ambiente: Ambiente, quando: datetime | None = None) -> str:
    """Pasta do XSD do ambiente na data ``quando`` (com fuso; sem ela, agora). A homologaÃ§Ã£o jÃ¡ estÃ¡ toda na NT 009."""
    quando = quando or datetime.now(ZoneInfo("America/Sao_Paulo"))
    if ambiente is Ambiente.HOMOLOGACAO:
        return LEIAUTE_NT009_HOMOLOGACAO
    return LEIAUTE_NT009_PRODUCAO if quando >= INICIO_NT009_PRODUCAO else LEIAUTE_ANTERIOR


def pacotes_alternativos(ambiente: Ambiente, enviado: str) -> list[str]:
    """Outros pacotes a tentar quando a Sefin recusa a DPS no pacote ``enviado`` por falha de esquema (E1235). Na
    homologaÃ§Ã£o sÃ³ os da NT 009; na produÃ§Ã£o tambÃ©m o leiaute anterior (a troca de 01/12 pode atrasar)."""
    todos = LEIAUTES_NT009 if ambiente is Ambiente.HOMOLOGACAO else LEIAUTES_PRODUCAO
    if enviado not in todos:
        return []
    return [p for p in todos if p != enviado]


def usar_pacote(ambiente: Ambiente, pasta: str) -> None:
    """Passa o ambiente ao pacote ``pasta`` (na produÃ§Ã£o, para as DPS desde 01/12). Vale atÃ© o servidor reiniciar."""
    global LEIAUTE_NT009_HOMOLOGACAO, LEIAUTE_NT009_PRODUCAO
    if ambiente is Ambiente.HOMOLOGACAO:
        LEIAUTE_NT009_HOMOLOGACAO = pasta
    else:
        LEIAUTE_NT009_PRODUCAO = pasta


def eh_nt009(pasta: str) -> bool:
    """O leiaute Ã© da NT 009 (qualquer pacote)."""
    return pasta in LEIAUTES_NT009


def dest_em_infdps(pasta: str) -> bool:
    """indDest/dest em infDPS (pacote de 24/11/2026) em vez do grupo IBSCBS."""
    return pasta == LEIAUTE_NT009_20261124
