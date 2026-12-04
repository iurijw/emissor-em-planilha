"""Notas já emitidas pela empresa, trazidas do Ambiente Nacional (ADN) para a aba Emissões.

Lê a distribuição do ADN de **produção** (``GET /contribuintes/DFe/{NSU}``, só leitura, mesmo mTLS e ``cnpjConsulta``
da sincronização) e grava cada NFS-e emitida pela empresa que ainda não está no sistema como uma emissão
``autorizada`` com ``origem = "adn"``: o XML vai para ``data/xml`` como o das notas emitidas aqui, então consulta,
PDF, ZIP, planilha e cancelamento funcionam igual. Os eventos distribuídos depois da nota (cancelamento, substituição)
são aplicados pelo mesmo ``registrar_evento`` da sincronização. Notas recebidas de fornecedores são ignoradas.

Sem duplicar: a nota já gravada (mesma chave de acesso) é pulada, e também a nota cuja DPS é de uma emissão do
sistema que ainda está em andamento ou com erro de comunicação (o "Verificar na Sefin" dela a recupera).

Cuidados com o ADN (os mesmos da busca das tributações, ``importacao_adn``): pausa entre as páginas, uma leitura do
ADN por vez por empresa (contra a sincronização e a busca das tributações), 2 minutos entre leituras e parada na
primeira recusa. Cada leitura continua de onde a anterior parou (cursor próprio ``notas-<CNPJ>``); a primeira lê desde
o início.

Desligado na hospedagem (``EMISSOR_IMPORTAR_NOTAS``, como ``EMISSOR_PROCURACAO``): grava muitos XMLs no volume.
"""

from __future__ import annotations

import logging
import os
import threading
import time
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from sqlmodel import select

from emissor import config, empresas
from emissor.db import Emissao, SincronizacaoADN, agora, obter_cliente, obter_config, para_local, sessao
from emissor.logging_setup import bind_context
from emissor.nfse.client import DocumentoDistribuido
from emissor.nfse.constants import Ambiente
from emissor.nfse.documentos import cnpj_valido, cpf_valido, normalizar_documento
from emissor.nfse.errors import SefinError
from emissor.nfse.eventos import EventoXmlError
from emissor.nfse.models import Tomador
from emissor.nfse.xml_reader import NFSeDoc, NfseXmlError, extrair_tomador
from emissor.services import arquivos
from emissor.services import certificado as cert_service
from emissor.services.emissao import ClientFactory

log = logging.getLogger(__name__)

AMBIENTE = Ambiente.PRODUCAO
ORIGEM = "adn"
TAMANHO_LOTE = 50
MAX_PAGINAS = 1000  # 50.000 documentos por leitura (~20 min com a pausa); a próxima continua de onde parou
PAUSA_ENTRE_PAGINAS = 1.0
INTERVALO_MINIMO = timedelta(minutes=2)
# Emissões do sistema que ainda podem virar a mesma nota (a DPS foi ou pode ter sido enviada).
_EM_ABERTO = ("pendente", "processando", "erro")


def permitida() -> bool:
    """``EMISSOR_IMPORTAR_NOTAS`` decide quando definida (1/0); sem ela, liberada na instalação própria e desligada
    na hospedagem (``FLY_APP_NAME``)."""
    bruto = os.environ.get("EMISSOR_IMPORTAR_NOTAS", "").strip().lower()
    if bruto:
        return bruto in ("1", "true", "sim", "yes")
    return not os.environ.get("FLY_APP_NAME")


class ImportacaoNotasError(ValueError):
    """Leitura impossível agora (mensagem para o usuário)."""

    def __init__(self, mensagem: str):
        super().__init__(mensagem)
        self.mensagem = mensagem


def _cursor_id(cnpj: str) -> str:
    # Sem ":<cnpj>" no fim: os cursores da sincronização são "<ambiente>:<cnpj>" (ver Sincronizador._cursores).
    return f"notas-{cnpj}"


@dataclass
class Estado:
    em_andamento: bool = False
    iniciada_em: datetime | None = None
    concluida_em: datetime | None = None
    parada: bool = False  # interrompida pela pessoa
    completa: bool = False  # chegou ao fim da distribuição
    cadastrar_clientes: bool = True
    documentos: int = 0
    importadas: int = 0
    ja_existentes: int = 0
    recebidas: int = 0
    canceladas: int = 0  # importadas que chegaram canceladas ou substituídas
    ilegiveis: int = 0
    clientes_novos: int = 0
    clientes_completados: int = 0
    ultima_data: str | None = None  # data do último documento lido (andamento)
    de: str | None = None  # período das notas trazidas nesta leitura (para a tela filtrar)
    ate: str | None = None
    erro: dict | None = None

    def as_dict(self) -> dict[str, Any]:
        d = dict(self.__dict__)
        for k in ("iniciada_em", "concluida_em"):
            v = self.__dict__[k]
            d[k] = v.replace(tzinfo=ZoneInfo(config.TIMEZONE)).isoformat() if v else None
        return d


class Importador:
    """Leitura de uma empresa (uma por vez)."""

    def __init__(self, client_factory: ClientFactory | None = None, dormir=time.sleep):
        self.client_factory = client_factory
        self.dormir = dormir
        self._lock = threading.Lock()
        self._thread: threading.Thread | None = None
        self._parar = threading.Event()
        self.estado = Estado()
        self._tomadores: dict[str, tuple[str, Tomador]] = {}

    def em_andamento(self) -> bool:
        return bool(self._thread and self._thread.is_alive())

    def iniciar(self, *, cadastrar_clientes: bool = True, em_segundo_plano: bool = True) -> None:
        if not permitida():
            raise ImportacaoNotasError("Trazer as notas do Ambiente Nacional não está disponível nesta instalação.")
        empresa_id = empresas.atual()
        with self._lock:
            if self.em_andamento():
                raise ImportacaoNotasError("As notas já estão sendo buscadas no Ambiente Nacional.")
            self._conferir_outras_leituras()
            cnpj = self._cnpj()
            with sessao() as s:
                cursor = s.get(SincronizacaoADN, _cursor_id(cnpj))
            if cursor and cursor.iniciada_em and agora() - cursor.iniciada_em < INTERVALO_MINIMO:
                raise ImportacaoNotasError(
                    "As notas foram buscadas há menos de 2 minutos. Espere um pouco e tente de novo."
                )
            nsu = cursor.ultimo_nsu if cursor else 0
            self._tomadores = {}
            self.estado = Estado(em_andamento=True, iniciada_em=agora(), cadastrar_clientes=cadastrar_clientes)
            self._parar.clear()
            if em_segundo_plano:
                self._thread = threading.Thread(
                    target=self._rodar, args=(empresa_id, cnpj, nsu), name="notas-adn", daemon=True
                )
                self._thread.start()
                return
        self._rodar(empresa_id, cnpj, nsu)

    def parar(self) -> None:
        self._parar.set()

    def ultima_leitura(self) -> str | None:
        try:
            cnpj = self._cnpj()
        except ImportacaoNotasError:
            return None
        with sessao() as s:
            cursor = s.get(SincronizacaoADN, _cursor_id(cnpj))
            quando = cursor.concluida_em if cursor else None
        return quando.replace(tzinfo=ZoneInfo(config.TIMEZONE)).isoformat() if quando else None

    @staticmethod
    def _conferir_outras_leituras() -> None:
        from emissor.services import eventos as eventos_service
        from emissor.services import importacao_adn
        from emissor.services.emissao import worker

        if eventos_service.sincronizador().estado().get("em_andamento"):
            raise ImportacaoNotasError(
                "A situação das notas está sendo conferida no Ambiente Nacional agora. Tente de novo em um minuto."
            )
        if importacao_adn.leitor().em_andamento():
            raise ImportacaoNotasError(
                "As tributações estão sendo buscadas no Ambiente Nacional agora. Tente de novo quando terminar."
            )
        if worker().lote_atual:
            raise ImportacaoNotasError("Há uma emissão em andamento. Busque as notas quando ela terminar.")

    @staticmethod
    def _cnpj() -> str:
        with sessao() as s:
            fiscal = obter_config(s).config_fiscal()
        cnpj = normalizar_documento(fiscal.cnpj if fiscal else "")
        if not cnpj or not cnpj_valido(cnpj):
            raise ImportacaoNotasError("Conclua a configuração da empresa antes de buscar as notas.")
        return cnpj

    # --- leitura ----------------------------------------------------------------------------------
    def _rodar(self, empresa_id: int, cnpj: str, nsu: int) -> None:
        try:
            with empresas.usar(empresa_id), bind_context(notas_adn=cnpj):
                self._ler(cnpj, nsu)
        except Exception as exc:  # nunca derrubar a thread sem registrar
            log.exception("falha inesperada ao trazer as notas do ADN")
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
        inicio = nsu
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
            log.warning("busca das notas no ADN interrompida: %s", err)
        finally:
            if self.estado.cadastrar_clientes:
                self._cadastrar_clientes()
        if self.estado.completa and not self.estado.erro:
            self._gravar_cursor(cnpj, concluida=True)
        self._adiantar_sincronizacao(cnpj, inicio, nsu)
        log.info(
            "notas trazidas do ADN",
            extra={
                k: getattr(self.estado, k)
                for k in ("documentos", "importadas", "ja_existentes", "recebidas", "canceladas", "clientes_novos")
            },
        )

    def _documento(self, d: DocumentoDistribuido, cnpj: str) -> None:
        self.estado.documentos += 1
        if d.data_geracao:
            self.estado.ultima_data = str(d.data_geracao)[:10]
        if d.tipo_documento == "EVENTO":
            self._evento(d)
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
            self.estado.recebidas += 1  # nota recebida de fornecedor
            return
        try:
            gravada = self._gravar_nota(doc, d.xml, cnpj)
        except Exception as exc:  # uma nota que não dá para gravar não pode parar a leitura
            log.warning("nota do ADN não gravada (%s): %s", doc.chave, exc)
            self.estado.ilegiveis += 1
            return
        if gravada:
            self.estado.importadas += 1
            dia = gravada.date().isoformat()
            self.estado.de = min(self.estado.de or dia, dia)
            self.estado.ate = max(self.estado.ate or dia, dia)
        else:
            self.estado.ja_existentes += 1
        t = extrair_tomador(doc)
        dh = doc.data_processamento or doc.dps("dhEmi") or ""
        if t is not None and (documento := normalizar_documento(t.documento)) and documento != cnpj:
            if (cnpj_valido(documento) or cpf_valido(documento)) and dh >= self._tomadores.get(documento, ("",))[0]:
                self._tomadores[documento] = (dh, t)

    def _evento(self, d: DocumentoDistribuido) -> None:
        """Cancelamento/substituição de uma nota do sistema (importada agora ou antes): o mesmo da sincronização."""
        if not d.xml:
            return
        from emissor.services.eventos import registrar_evento

        try:
            reg = registrar_evento(d.xml, "ambiente_nacional")
        except EventoXmlError as exc:
            log.warning("evento distribuído ilegível (NSU %s): %s", d.nsu, exc)
            return
        if reg.mudou_situacao and reg.evento is not None:
            with sessao() as s:
                e = s.get(Emissao, reg.evento.emissao_id)
                if e is not None and e.origem == ORIGEM:
                    self.estado.canceladas += 1

    @staticmethod
    def _gravar_nota(doc: NFSeDoc, xml: bytes, cnpj: str) -> datetime | None:
        """Grava a NFS-e como emissão autorizada e devolve a data dela; None quando ela (ou a DPS dela) já está no
        sistema."""
        chave = doc.chave
        if not chave:
            raise NfseXmlError("NFS-e sem chave de acesso.")
        ambiente = doc.tp_amb or AMBIENTE.value
        id_el = doc.el("DPS/infDPS")
        id_dps = id_el.get("Id") if id_el is not None else None
        with sessao() as s:
            if s.exec(select(Emissao.id).where(Emissao.chave_acesso == chave)).first():
                return None
            if (
                id_dps
                and s.exec(
                    select(Emissao.id).where(
                        Emissao.id_dps == id_dps, Emissao.ambiente == ambiente, Emissao.status.in_(_EM_ABERTO)
                    )
                ).first()
            ):
                return None
            dh_texto = doc.dps("dhEmi") or doc.data_processamento
            dh = para_local(datetime.fromisoformat(dh_texto)) if dh_texto else agora()
            tomador_doc = normalizar_documento(doc.tomador_documento or "") or ""
            tomador_nome = doc.tomador_nome or ""
            valor = f"{doc.valor_servico:.2f}"
            base = arquivos.nome_base(
                dh, doc.numero, doc.emitente_nome or "PRESTADOR", tomador_nome or "sem tomador", valor
            )
            caminho = arquivos.caminho_xml(ambiente, dh, base, empresas.atual(), cnpj)
            if caminho.exists():  # mesmo nome (outra nota igual no mesmo dia): não sobrescrever
                caminho = caminho.with_name(f"{caminho.stem}_{chave[-8:]}.xml")
            caminho.write_bytes(xml)
            serie, n_dps = doc.dps("serie"), doc.dps("nDPS")
            s.add(
                Emissao(
                    ambiente=ambiente,
                    status="autorizada",
                    serie=int(serie) if serie and serie.isdigit() else None,
                    n_dps=int(n_dps) if n_dps and n_dps.isdigit() else None,
                    id_dps=id_dps,
                    tomador_documento=tomador_doc,
                    tomador_nome=tomador_nome,
                    valor=valor,
                    descricao=doc.dps("serv/cServ/xDescServ") or "",
                    chave_acesso=chave,
                    numero_nfse=doc.numero,
                    dh_emissao=dh,
                    dh_processamento=doc.data_processamento,
                    xml_path=arquivos.relativo(caminho),
                    origem=ORIGEM,
                    criado_em=dh,  # a lista e os filtros de data seguem a data da nota, não a da importação
                    atualizado_em=agora(),
                )
            )
            s.commit()
        return dh

    def _cadastrar_clientes(self) -> None:
        """Clientes novos entram com os dados da nota mais recente; os existentes só têm os campos vazios completados."""
        from emissor.services import clientes as cli_service

        if not self._tomadores:
            return
        try:
            with sessao() as s:
                for documento, (_, t) in self._tomadores.items():
                    atual = obter_cliente(s, documento)
                    novo = cli_service.de_tomador(t, ORIGEM)
                    if atual is None:
                        self.estado.clientes_novos += 1
                        cli_service.upsert(s, novo)
                    elif cli_service.completar_vazios(atual, novo):
                        self.estado.clientes_completados += 1
                        s.add(atual)
                s.commit()
        except Exception:
            log.exception("falha ao cadastrar os clientes das notas do ADN")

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
    def _adiantar_sincronizacao(cnpj: str, inicio: int, fim: int) -> None:
        """Os eventos até ``fim`` já foram aplicados (também às notas emitidas aqui): a sincronização da situação não
        precisa relê-los. Só adianta quando ela já tinha lido até onde esta leitura começou (sem buraco no meio)."""
        if fim <= inicio:
            return
        chave = f"{AMBIENTE.value}:{cnpj}"
        with sessao() as s:
            cursor = s.get(SincronizacaoADN, chave)
            if cursor is None:
                cursor = SincronizacaoADN(id=chave, ultimo_nsu=0)
            if cursor.ultimo_nsu < inicio or cursor.ultimo_nsu >= fim:
                return
            cursor.ultimo_nsu = fim
            s.add(cursor)
            s.commit()


_por_empresa: dict[int, Importador] = {}
_importador: Importador | None = None  # injetado nos testes (vale para todas as empresas)
_lock = threading.Lock()


def importador() -> Importador:
    if _importador is not None:
        return _importador
    with _lock:
        eid = empresas.atual()
        if eid not in _por_empresa:
            _por_empresa[eid] = Importador()
        return _por_empresa[eid]


def definir_importador(novo: Importador | None) -> None:
    global _importador
    _importador = novo
