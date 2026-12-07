"""Tributações e clientes a partir das notas já emitidas, lidas no Ambiente Nacional (ADN).

A distribuição do ADN (``GET /contribuintes/DFe/{NSU}``) entrega, 50 por vez e em ordem de chegada, os documentos em
que o CNPJ aparece: NFS-e emitidas, NFS-e **recebidas** (a empresa como tomadora) e eventos. Não filtra por data nem
por tipo, então a leitura começa do NSU 0 e anda até o fim (ou até o teto). Cada leitor guarda o próprio NSU: o
sistema do contador lendo ao mesmo tempo não interfere. Só leitura, sempre no ADN de **produção** (a Produção
Restrita não tem as notas reais), com o mesmo mTLS e ``cnpjConsulta`` da sincronização.

Cuidados com o ADN (sem limite documentado, mas a NF-e bloqueia por "consumo indevido"): pausa entre as páginas,
uma leitura por vez por empresa (também contra a sincronização da tela Emissões), intervalo mínimo entre leituras,
leitura completa (do NSU 0) no máximo a cada ``INTERVALO_COMPLETA`` e parada na primeira recusa, guardando onde parou.

Notas recebidas e canceladas são descartadas; dos XMLs ficam só os dados de cada nota (nada é gravado em disco).
Notas iguais na forma de tributar (``impressao``) viram uma tributação; alíquotas e percentuais que mudam de mês a mês
vêm da nota mais recente do grupo.
"""

from __future__ import annotations

import hashlib
import json
import logging
import threading
import time
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlmodel import select

from emissor import config, empresas
from emissor.api.serial import fiscal_dict
from emissor.db import (
    Emissao,
    SincronizacaoADN,
    Tributacao,
    agora,
    obter_cliente,
    obter_config,
    sessao,
)
from emissor.logging_setup import bind_context
from emissor.nfse import codes
from emissor.nfse.client import DocumentoDistribuido
from emissor.nfse.constants import Ambiente
from emissor.nfse.documentos import cnpj_valido, normalizar_documento
from emissor.nfse.errors import SefinError
from emissor.nfse.eventos import SITUACAO_POR_EVENTO, TIPO_EVENTO_ADN
from emissor.nfse.locacao import de_nfse as locacao_de_nfse
from emissor.nfse.models import (
    CAMPOS_PERCENTUAIS,
    CAMPOS_TRIBUTACAO,
    RETENCOES_PIS_COFINS,
    ConfigFiscal,
    Tomador,
    tributacao_de,
)
from emissor.nfse.tributos import pct
from emissor.nfse.xml_reader import NFSeDoc, NfseXmlError, extrair_padroes, extrair_tomador
from emissor.services import certificado as cert_service
from emissor.services import tributacao as trib_service
from emissor.services.emissao import ClientFactory

log = logging.getLogger(__name__)

AMBIENTE = Ambiente.PRODUCAO
TAMANHO_LOTE = 50
MAX_PAGINAS = 200  # 10.000 documentos (~4 min com a pausa)
PAUSA_ENTRE_PAGINAS = 1.0
INTERVALO_MINIMO = timedelta(minutes=2)
INTERVALO_COMPLETA = timedelta(hours=24)
MESES_EM_USO = 12  # tributação usada só antes disso vem desmarcada
MESES_RECENTES = 3  # padrão sugerida e linhas da tabela

# Mudam de nota para nota (alíquota do Simples, totais aproximados) ou são só o valor da retenção: não separam
# tributações; vêm da nota mais recente do grupo. A presença de cada retenção separa.
_VARIAVEIS = {
    "p_aliq_iss",
    "p_aliq_iss_atualizada_em",
    "p_tot_trib_sn",
    "arredondar_cima",
    *CAMPOS_PERCENTUAIS,
}


class ImportacaoError(ValueError):
    """Leitura impossível agora (mensagem para o usuário)."""

    def __init__(self, mensagem: str, detalhes: list[str] | None = None):
        super().__init__(mensagem)
        self.mensagem = mensagem
        self.detalhes = detalhes or []


def _cursor_id(cnpj: str) -> str:
    # Sem ":<cnpj>" no fim: os cursores da sincronização são "<ambiente>:<cnpj>" (ver Sincronizador._cursores).
    return f"importacao-{cnpj}"


# Preenchidos de jeitos diferentes por cada emissor (o Emissor Web antigo mandava CST 99 e ``tpRetPisCofins`` 0, outros
# omitem o grupo ``piscofins``) sem mudar a forma de tributar: no lugar deles, só o que é retido e se há alíquota.
_PIS_COFINS = {"cst_pis_cofins", "tp_ret_pis_cofins"}


def impressao(t: dict[str, Any], *, sem: tuple[str, ...] = ()) -> str:
    """O que separa uma tributação da outra (hash curto, estável)."""
    chave: dict[str, Any] = {}
    for k in CAMPOS_TRIBUTACAO:
        v = t.get(k)
        if k in sem or k in _PIS_COFINS:
            continue
        if k in _VARIAVEIS:
            if k.startswith("p_ret_") or k in ("p_aliq_pis", "p_aliq_cofins"):
                chave[k] = bool(pct(v))
            continue
        chave[k] = None if v in ("", None, False) else str(v)
    pis, cofins, _csll = RETENCOES_PIS_COFINS.get(t.get("tp_ret_pis_cofins") or "", (False, False, None))
    chave["pis_cofins_retidos"] = [pis, cofins]
    return hashlib.sha256(json.dumps(chave, sort_keys=True).encode()).hexdigest()[:16]


@dataclass
class _Nota:
    grupo: str
    dh: str
    tomador: str | None
    valor: str
    descricao: str
    locacao: dict | None


@dataclass
class _Grupo:
    dh: str = ""
    tributacao: dict = field(default_factory=dict)
    fiscal: dict = field(default_factory=dict)


@dataclass
class Estado:
    em_andamento: bool = False
    modo: str | None = None
    iniciada_em: datetime | None = None
    concluida_em: datetime | None = None
    parada: bool = False  # interrompida pela pessoa
    completa: bool = False  # chegou ao fim da distribuição
    documentos: int = 0
    emitidas: int = 0
    recebidas: int = 0
    canceladas: int = 0
    ilegiveis: int = 0
    ultima_data: str | None = None  # data do último documento lido (andamento)
    erro: dict | None = None

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        for k in ("iniciada_em", "concluida_em"):
            d[k] = self.__dict__[k].isoformat() if self.__dict__[k] else None
        return d


class Leitor:
    """Leitura de uma empresa (uma por vez); o resultado fica em memória até a próxima leitura."""

    def __init__(self, client_factory: ClientFactory | None = None, dormir=time.sleep):
        self.client_factory = client_factory
        self.dormir = dormir
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._parar = threading.Event()
        self.estado = Estado()
        self._notas: dict[str, _Nota] = {}
        self._grupos: dict[str, _Grupo] = {}
        self._tomadores: dict[str, tuple[str, Tomador]] = {}
        self._canceladas: set[str] = set()
        self._contato: dict[str, str] = {}

    # --- controle ---------------------------------------------------------------------------------
    def em_andamento(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def iniciar(self, modo: str, *, cnpj: str | None = None, em_segundo_plano: bool = True) -> None:
        """``completa`` lê desde o início; ``novas`` lê só o que chegou desde a última leitura."""
        if modo not in ("completa", "novas"):
            raise ImportacaoError("Modo de leitura inválido.")
        empresa_id = empresas.atual()
        with self._lock:
            if self.em_andamento():
                raise ImportacaoError("A leitura das notas já está em andamento.")
            from emissor.services import eventos as eventos_service

            if eventos_service.sincronizador().estado().get("em_andamento"):
                raise ImportacaoError(
                    "A situação das notas está sendo atualizada no Ambiente Nacional agora. Tente de novo em um minuto."
                )
            from emissor.services import notas_adn

            if notas_adn.importador().em_andamento():
                raise ImportacaoError(
                    "As notas já emitidas estão sendo trazidas do Ambiente Nacional agora. Tente de novo quando terminar."
                )
            cnpj = self._cnpj(cnpj)
            with sessao() as s:
                cursor = s.get(SincronizacaoADN, _cursor_id(cnpj))
            ultima = cursor.iniciada_em if cursor else None
            if ultima and agora() - ultima < INTERVALO_MINIMO:
                raise ImportacaoError("As notas foram lidas há menos de 2 minutos. Espere um pouco e tente de novo.")
            nsu = 0
            if modo == "novas" and cursor and cursor.ultimo_nsu:
                nsu = cursor.ultimo_nsu
            elif (
                cursor
                and cursor.concluida_em
                and agora() - cursor.concluida_em < INTERVALO_COMPLETA
                and (self.estado.completa and self._notas)
            ):
                raise ImportacaoError(
                    "Todas as notas já foram lidas nas últimas 24 horas: confira o resultado abaixo ou busque só as "
                    "notas novas."
                )
            self._limpar()
            self.estado = Estado(em_andamento=True, modo=modo, iniciada_em=agora())
            self._parar.clear()
            if em_segundo_plano:
                self._thread = threading.Thread(
                    target=self._rodar, args=(empresa_id, cnpj, nsu), name="importacao-adn", daemon=True
                )
                self._thread.start()
                return
        self._rodar(empresa_id, cnpj, nsu)

    def ultima_leitura(self) -> str | None:
        """Quando a última leitura terminou sem erro (com fuso, para a tela), ou None."""
        try:
            cnpj = self._cnpj()
        except ImportacaoError:
            return None
        with sessao() as s:
            cursor = s.get(SincronizacaoADN, _cursor_id(cnpj))
            quando = cursor.concluida_em if cursor else None
        return quando.replace(tzinfo=ZoneInfo(config.TIMEZONE)).isoformat() if quando else None

    def parar(self) -> None:
        self._parar.set()

    def _limpar(self) -> None:
        self._notas, self._grupos, self._tomadores, self._canceladas, self._contato = {}, {}, {}, set(), {}

    @staticmethod
    def _cnpj(informado: str | None = None) -> str:
        """CNPJ da empresa; antes da configuração inicial, o digitado no passo do certificado (procuração)."""
        with sessao() as s:
            cfg = obter_config(s)
            fiscal = cfg.config_fiscal()
            cnpj = normalizar_documento(
                (fiscal.cnpj if fiscal else None) or (informado if fiscal is None else None) or cfg.cnpj or ""
            )
        if cnpj and not cnpj_valido(cnpj):
            raise ImportacaoError("CNPJ da empresa inválido: confira os dígitos.")
        if not cnpj and (info := cert_service.info()):
            cnpj = info.cnpj or ""
        if not cnpj or len(cnpj) != 14:
            raise ImportacaoError("Informe o CNPJ da empresa antes de buscar as notas.")
        return cnpj

    # --- leitura ----------------------------------------------------------------------------------
    def _rodar(self, empresa_id: int, cnpj: str, nsu: int) -> None:
        try:
            with empresas.usar(empresa_id), bind_context(importacao_adn=cnpj):
                self._ler(cnpj, nsu)
        except Exception as exc:  # nunca derrubar a thread sem registrar
            log.exception("falha inesperada na leitura das notas no ADN")
            self.estado.erro = {"resumo": f"Falha inesperada: {exc}", "mensagens": []}
        finally:
            self.estado.em_andamento = False
            self.estado.concluida_em = agora()

    def _ler(self, cnpj: str, nsu: int) -> None:
        from emissor.services.eventos import _fabrica

        cert = cert_service.carregar()
        if cert is None:
            self.estado.erro = {"resumo": "Envie o certificado digital antes de buscar as notas.", "mensagens": []}
            return
        self._gravar_cursor(cnpj, iniciada=True)
        try:
            with _fabrica(self.client_factory)(AMBIENTE, cert) as client:
                for pagina in range(MAX_PAGINAS):
                    if self._parar.is_set():
                        self.estado.parada = True
                        break
                    if pagina:
                        self.dormir(PAUSA_ENTRE_PAGINAS)
                    lote = client.distribuicao_dfe(nsu, cnpj_consulta=cnpj)
                    docs = sorted(
                        (d for d in lote.documentos if d.nsu is not None and d.nsu > nsu), key=lambda d: d.nsu
                    )
                    for d in docs:
                        self._documento(d, cnpj)
                    if docs:
                        nsu = docs[-1].nsu
                        self._gravar_cursor(cnpj, nsu=nsu)
                    if not docs or len(lote.documentos) < TAMANHO_LOTE:
                        self.estado.completa = True
                        break
        except SefinError as err:
            self.estado.erro = err.as_dict()
            log.warning("leitura das notas no ADN interrompida: %s", err)
        if self.estado.completa and not self.estado.erro:
            self._gravar_cursor(cnpj, concluida=True)
            self._adiantar_sincronizacao(cnpj, nsu)
        log.info(
            "notas lidas no ADN",
            extra={k: getattr(self.estado, k) for k in ("documentos", "emitidas", "recebidas", "canceladas")},
        )

    def _documento(self, d: DocumentoDistribuido, cnpj: str) -> None:
        self.estado.documentos += 1
        if d.data_geracao:
            self.estado.ultima_data = str(d.data_geracao)[:10]
        if d.tipo_documento == "EVENTO":
            codigo = TIPO_EVENTO_ADN.get(d.tipo_evento or "", d.tipo_evento or "")
            if SITUACAO_POR_EVENTO.get(codigo) and d.chave_acesso:
                self._canceladas.add(d.chave_acesso)
            return
        if d.tipo_documento != "NFSE" or not d.xml:
            return
        try:
            doc = NFSeDoc.from_bytes(d.xml)
        except NfseXmlError:
            self.estado.ilegiveis += 1
            return
        prestador = normalizar_documento(doc.dps("prest/CNPJ") or doc.t("emit/CNPJ") or "")
        if prestador != cnpj:
            self.estado.recebidas += 1  # nota recebida de fornecedor: descartada sem guardar nada
            return
        self.estado.emitidas += 1
        try:
            fiscal = extrair_padroes([doc])
            trib = tributacao_de(fiscal)
        except Exception as exc:  # nota que o leitor não entende não pode parar a leitura
            log.warning("nota do ADN sem tributação legível (%s): %s", doc.chave, exc)
            self.estado.ilegiveis += 1
            return
        dh = doc.data_processamento or doc.dps("dhEmi") or ""
        grupo = impressao(trib)
        g = self._grupos.setdefault(grupo, _Grupo())
        if dh >= g.dh:
            g.dh, g.tributacao, g.fiscal = dh, trib, fiscal_dict(fiscal)
        for k in ("fone", "email"):
            if getattr(fiscal, k) and dh >= self._contato.get(f"{k}_dh", ""):
                self._contato[k], self._contato[f"{k}_dh"] = getattr(fiscal, k), dh
        tomador = None
        t = extrair_tomador(doc)
        if t is not None and (documento := normalizar_documento(t.documento)) and documento != cnpj:
            tomador = documento
            if dh >= self._tomadores.get(documento, ("", None))[0]:
                self._tomadores[documento] = (dh, t)
        self._notas[doc.chave] = _Nota(
            grupo=grupo,
            dh=dh,
            tomador=tomador,
            valor=f"{doc.valor_servico:.2f}",
            descricao=doc.dps("serv/cServ/xDescServ") or "",
            locacao=locacao_de_nfse(doc),
        )

    @staticmethod
    def _gravar_cursor(cnpj: str, *, nsu: int | None = None, iniciada=False, concluida=False) -> None:
        with sessao() as s:
            cursor = s.get(SincronizacaoADN, _cursor_id(cnpj)) or SincronizacaoADN(id=_cursor_id(cnpj))
            if iniciada:
                cursor.iniciada_em = agora()
            if nsu is not None:
                cursor.ultimo_nsu = nsu
            if concluida:
                cursor.concluida_em = agora()
            s.add(cursor)
            s.commit()

    @staticmethod
    def _adiantar_sincronizacao(cnpj: str, nsu: int) -> None:
        """A sincronização da situação das notas começa de onde esta leitura terminou (empresa sem notas emitidas
        em produção por este sistema: nada antes disso é dela)."""
        chave = f"{AMBIENTE.value}:{cnpj}"
        with sessao() as s:
            if s.get(SincronizacaoADN, chave):
                return
            if s.exec(select(Emissao.id).where(Emissao.ambiente == AMBIENTE.value)).first():
                return
            s.add(SincronizacaoADN(id=chave, ultimo_nsu=nsu))
            s.commit()

    # --- resultado --------------------------------------------------------------------------------
    def resultado(self) -> dict[str, Any] | None:
        """Tributações propostas, clientes e linhas sugeridas (None antes de qualquer leitura com notas)."""
        if self.em_andamento() or not self._notas:
            return None
        self._juntar_sem_nbs()
        notas = {c: n for c, n in self._notas.items() if c not in self._canceladas}
        self.estado.canceladas = len(self._notas) - len(notas)
        if not notas:
            return None
        hoje = agora()
        limite_uso = (hoje - timedelta(days=30 * MESES_EM_USO)).isoformat()
        limite_recente = (hoje - timedelta(days=30 * MESES_RECENTES)).isoformat()
        with sessao() as s:
            existentes = {impressao(t.dados()): t.nome for t in s.exec(select(Tributacao))}
            fiscal = obter_config(s).config_fiscal()
            if fiscal is not None:
                existentes.setdefault(impressao(tributacao_de(fiscal)), trib_service.nome_padrao(s))
        por_grupo: dict[str, list[_Nota]] = {}
        for n in notas.values():
            por_grupo.setdefault(n.grupo, []).append(n)
        grupos = []
        for chave, lista in por_grupo.items():
            g = self._grupos[chave]
            recentes = sum(1 for n in lista if n.dh >= limite_recente)
            erros = trib_service.coerencia(g.tributacao, _config(g.fiscal))
            ultima = max(n.dh for n in lista)
            grupos.append(
                {
                    "chave": chave,
                    "nome": existentes.get(chave) or _nome(g.tributacao, g.fiscal.get("c_mun_emissor")),
                    "resumo": _resumo(g.tributacao, g.fiscal.get("c_mun_emissor")),
                    "notas": len(lista),
                    "recentes": recentes,
                    "clientes": len({n.tomador for n in lista if n.tomador}),
                    "ultima": ultima[:10],
                    "em_uso": ultima >= limite_uso,
                    "ja_cadastrada": existentes.get(chave),
                    "revisar": erros,
                    "tributacao": g.tributacao,
                }
            )
        grupos.sort(key=lambda g: (-g["recentes"], -g["notas"], g["nome"]))
        _nomes_unicos(grupos)
        padrao = grupos[0]["chave"]
        datas = sorted(n.dh for n in notas.values())
        with sessao() as s:
            novos = sum(1 for doc in self._tomadores if obter_cliente(s, doc) is None)
        return {
            "notas": len(notas),
            "de": datas[0][:10],
            "ate": datas[-1][:10],
            "grupos": grupos,
            "padrao": padrao,
            "clientes": len(self._tomadores),
            "clientes_novos": novos,
            "linhas": len(self._linhas(notas, limite_recente)),
        }

    def _juntar_sem_nbs(self) -> None:
        """Notas de antes do NBS obrigatório entram na tributação igual que tem o NBS (a com mais notas)."""
        com_nbs: dict[str, str] = {}
        contagem: dict[str, int] = {}
        for n in self._notas.values():
            contagem[n.grupo] = contagem.get(n.grupo, 0) + 1
        for chave, g in sorted(self._grupos.items(), key=lambda kv: contagem.get(kv[0], 0)):
            if g.tributacao.get("c_nbs"):
                com_nbs[impressao(g.tributacao, sem=("c_nbs",))] = chave
        destino = {
            chave: alvo
            for chave, g in self._grupos.items()
            if not g.tributacao.get("c_nbs") and (alvo := com_nbs.get(impressao(g.tributacao, sem=("c_nbs",))))
        }
        for n in self._notas.values():
            n.grupo = destino.get(n.grupo, n.grupo)
        for chave in destino:
            del self._grupos[chave]

    def _linhas(self, notas: dict[str, _Nota], limite: str) -> list[dict[str, Any]]:
        """Última nota de cada cliente (e imóvel, no aluguel) nos últimos meses."""
        ultimas: dict[tuple[str, str], _Nota] = {}
        for n in sorted(notas.values(), key=lambda n: n.dh):
            if n.tomador and n.dh >= limite:
                loc = n.locacao or {}
                imovel = (
                    loc.get("c_cib") or loc.get("insc_imob_fisc") or f"{loc.get('cep', '')} {loc.get('logradouro', '')}"
                )
                ultimas[(n.tomador, imovel if n.locacao else "")] = n
        res = []
        for (doc, _), n in ultimas.items():
            t = self._tomadores.get(doc, ("", None))[1]
            res.append(
                {
                    "nome": t.nome if t else "",
                    "documento": doc,
                    "valor": n.valor,
                    "descricao": n.descricao,
                    "locacao": n.locacao,
                    "grupo": n.grupo,
                }
            )
        return res

    def aplicar(self, grupos: list[dict[str, Any]], padrao: str | None, clientes: bool, linhas: bool) -> dict:
        """Cria as tributações marcadas e cadastra os clientes.

        Na configuração inicial (sem configuração fiscal), a padrão não é criada: volta em ``fiscal`` para os passos
        seguintes, com as linhas sugeridas da tabela; as outras viram tributações predefinidas.
        """
        from emissor.services import clientes as cli_service

        res = self.resultado()
        if res is None:
            raise ImportacaoError("Não há notas lidas para aplicar. Busque as notas de novo.")
        por_chave = {g["chave"]: g for g in res["grupos"]}
        escolhidos = [(por_chave[g["chave"]], g.get("nome")) for g in grupos if g.get("chave") in por_chave]
        with sessao() as s:
            fiscal_atual = obter_config(s).config_fiscal()
        inicial = fiscal_atual is None
        fiscal = None
        if inicial:
            chave = padrao if padrao in por_chave else res["padrao"]
            fiscal = dict(self._grupos[chave].fiscal)
            for k in ("fone", "email"):
                if self._contato.get(k):
                    fiscal[k] = self._contato[k]
        base = _config(fiscal) if inicial else fiscal_atual
        criadas: dict[str, int] = {}
        erros: list[str] = []
        with sessao() as s:
            usados = {t.nome for t in s.exec(select(Tributacao))} | {trib_service.nome_padrao(s)}
            for g, nome in escolhidos:
                if g["ja_cadastrada"] or (inicial and g["chave"] == (padrao or res["padrao"])):
                    continue
                nome = " ".join((nome or g["nome"]).split())[:60]
                if not nome or nome in usados:
                    erros.append(f"Já existe uma tributação chamada “{nome}”: escolha outro nome.")
                    continue
                try:
                    dados = trib_service.validar_completa(g["tributacao"], base)
                except trib_service.TributacaoError as exc:
                    erros.append(f"{nome}: " + "; ".join(exc.detalhes or [exc.mensagem]))
                    continue
                t = Tributacao(nome=nome, dados_json=trib_service.dumps(dados))
                s.add(t)
                s.flush()
                usados.add(nome)
                criadas[g["chave"]] = t.id
            if erros:
                s.rollback()
                raise ImportacaoError("Algumas tributações não puderam ser criadas.", erros)
            lista_clientes = []
            if clientes:
                for _, t in self._tomadores.values():
                    c = cli_service.upsert(s, cli_service.de_tomador(t, "adn"), sobrescrever=inicial)
                    lista_clientes.append(c)
            s.commit()
            for c in lista_clientes:
                s.refresh(c)
        resposta: dict[str, Any] = {"tributacoes_criadas": len(criadas), "clientes": lista_clientes}
        if inicial:
            limite = (agora() - timedelta(days=30 * MESES_RECENTES)).isoformat()
            notas = {c: n for c, n in self._notas.items() if c not in self._canceladas}
            sugeridas = []
            if linhas:
                for ln in self._linhas(notas, limite):
                    grupo = ln.pop("grupo")
                    if grupo in criadas:
                        ln["tributacao_id"] = criadas[grupo]
                    elif grupo != (padrao or res["padrao"]):
                        ln["tributacao_id"] = _id_existente(por_chave.get(grupo))
                    sugeridas.append(ln)
            resposta |= {"fiscal": fiscal, "linhas_sugeridas": sugeridas, "notas_lidas": res["notas"]}
        return resposta


def _id_existente(g: dict | None) -> int | None:
    if not g or not g.get("ja_cadastrada"):
        return None
    with sessao() as s:
        t = s.exec(select(Tributacao).where(Tributacao.nome == g["ja_cadastrada"])).first()
    return t.id if t else None


def _config(fiscal: dict | None) -> ConfigFiscal | None:
    if not fiscal:
        return None
    from decimal import Decimal

    campos = {f for f in ConfigFiscal.__dataclass_fields__}
    dados = {k: v for k, v in fiscal.items() if k in campos}
    if dados.get("p_tot_trib_sn") not in (None, ""):
        dados["p_tot_trib_sn"] = Decimal(str(dados["p_tot_trib_sn"]))
    try:
        return ConfigFiscal(**dados)
    except TypeError:
        return None


def _nome(t: dict[str, Any], prestador: str | None = None) -> str:
    """Nome sugerido: o serviço da lista nacional e o que distingue a tributação."""
    s = codes.servico(t.get("c_trib_nac"))
    nome = (s or {}).get("subitem_descricao") or (s or {}).get("descricao") or f"Serviço {t.get('c_trib_nac') or ''}"
    nome = nome.split(",")[0].split(";")[0].strip()
    if len(nome) > 40:
        nome = nome[:40].rsplit(" ", 1)[0]
    extras = []
    if t.get("tp_ret_issqn") in ("2", "3"):
        extras.append("ISS retido")
    if t.get("trib_issqn") == "3":
        extras.append("exportação")
    elif t.get("trib_issqn") == "2":
        extras.append("imune")
    elif t.get("trib_issqn") == "4":
        extras.append("não incidência")
    if t.get("c_loc_prestacao") and t.get("c_loc_prestacao") != prestador:
        m = codes.municipio(t["c_loc_prestacao"])
        extras.append(f"em {m[0]}" if m else "outro município")
    return " · ".join([nome, *extras])[:60]


def _resumo(t: dict[str, Any], prestador: str | None = None) -> str:
    partes = [str(t.get("c_trib_nac") or "")]
    if t.get("c_nbs"):
        partes.append(f"NBS {t['c_nbs']}")
    if t.get("c_trib_mun"):
        partes.append(f"código municipal {t['c_trib_mun']}")
    if t.get("trib_issqn") not in (None, "", "1"):
        partes.append(codes.descricao(codes.TRIB_ISSQN, t.get("trib_issqn")) or "")
    if t.get("c_loc_prestacao") and t.get("c_loc_prestacao") != prestador:
        partes.append(f"prestado em {codes.municipio_uf(t['c_loc_prestacao']) or t['c_loc_prestacao']}")
    partes.append(trib_service.resumo(t).split(", ", 1)[-1])
    return " · ".join(p for p in partes if p)


def _nomes_unicos(grupos: list[dict[str, Any]]) -> None:
    vistos: dict[str, int] = {}
    for g in grupos:
        if g["ja_cadastrada"]:
            continue
        n = vistos.get(g["nome"], 0)
        vistos[g["nome"]] = n + 1
        if n:
            g["nome"] = f"{g['nome']} ({n + 1})"[:60]


_por_empresa: dict[int, Leitor] = {}
_leitor: Leitor | None = None  # injetado nos testes (vale para todas as empresas)
_lock = threading.Lock()


def leitor() -> Leitor:
    if _leitor is not None:
        return _leitor
    with _lock:
        eid = empresas.atual()
        if eid not in _por_empresa:
            _por_empresa[eid] = Leitor()
        return _por_empresa[eid]


def definir_leitor(novo: Leitor | None) -> None:
    global _leitor
    _leitor = novo
