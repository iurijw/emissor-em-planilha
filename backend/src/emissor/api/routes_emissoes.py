"""Lotes de emissão, consulta de emissões e downloads (XML/PDF, individual e ZIP)."""

from __future__ import annotations

import logging
import re
import zipfile
from collections.abc import Iterator
from contextlib import nullcontext
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy import Integer, Numeric, cast, false
from sqlmodel import func, or_, select

from emissor import auth, empresas
from emissor.api.deps import UsuarioAtual
from emissor.api.serial import emissao_detalhe, emissao_resumo, excluivel, lote_dict
from emissor.auth import Acesso
from emissor.db import Emissao, EventoEntrada, EventoNFSe, LinhaTabela, Lote, sessao
from emissor.nfse.documentos import formatar_documento
from emissor.nfse.models import normalizar_documento
from emissor.services import arquivos
from emissor.services import empresas as emp_service
from emissor.services import eventos as eventos_service
from emissor.services import historico as historico_service
from emissor.services import relatorio as relatorio_service
from emissor.services.emissao import criar_lote, verificar_na_sefin, worker

# Notas que existem na Sefin e têm XML/PDF para baixar.
COM_ARQUIVOS = ("autorizada", "cancelada", "substituida")

log = logging.getLogger(__name__)
router = APIRouter()


class NovoLote(BaseModel):
    linha_ids: list[int]


@router.post("/lotes")
def novo_lote(entrada: NovoLote, acesso: UsuarioAtual) -> dict[str, Any]:
    lote = criar_lote(entrada.linha_ids)
    auth.auditar("lote_criado", f"lote {lote.id}: {lote.total} nota(s), ambiente {lote.ambiente}", acesso)
    return obter_lote(lote.id)


@router.get("/lotes")
def listar_lotes(limite: int = 20) -> list[dict[str, Any]]:
    with sessao() as s:
        return [lote_dict(lt) for lt in s.exec(select(Lote).order_by(Lote.criado_em.desc()).limit(limite))]


@router.get("/lotes/{lote_id}")
def obter_lote(lote_id: str) -> dict[str, Any]:
    with sessao() as s:
        lote = s.get(Lote, lote_id)
        if lote is None:
            raise HTTPException(404, "Lote não encontrado.")
        emissoes = list(s.exec(select(Emissao).where(Emissao.lote_id == lote_id).order_by(Emissao.id)))
    d = lote_dict(lote, emissoes)
    d["em_processamento"] = worker().lote_atual == lote_id
    return d


@router.post("/lotes/{lote_id}/cancelar")
def cancelar_lote(lote_id: str, acesso: UsuarioAtual) -> dict[str, Any]:
    with sessao() as s:
        lote = s.get(Lote, lote_id)
    if lote is None:
        raise HTTPException(404, "Lote não encontrado.")
    if lote.status != "em_andamento":
        raise HTTPException(400, "Este lote já foi finalizado.")
    worker().cancelar(lote_id)
    auth.auditar("lote_interrompido", f"lote {lote_id}", acesso)
    return {"ok": True, "mensagem": "Cancelamento solicitado: a nota em envio termina e as demais não serão enviadas."}


# --- emissões -------------------------------------------------------------------------------------


class FiltroNotas(BaseModel):
    """Filtros da aba Emissões (os de sempre e os de "Filtros avançados"), usados pela lista, pela planilha e pelo
    ZIP. Lista fechada de campos: a consulta nunca é montada com o nome de um campo vindo da tela."""

    status: str | None = None  # várias separadas por vírgula
    ambiente: str | None = None
    de: date | None = None
    ate: date | None = None
    q: str | None = None  # busca rápida (cliente, CNPJ, número, chave ou descrição)
    lote_id: str | None = None
    # Filtros avançados
    empresas: str | None = None  # ids separados por vírgula; vazio = só a empresa aberta
    tomador: str | None = None  # CNPJ/CPF completo ou o começo (a raiz do CNPJ pega as filiais)
    tomador_nome: str | None = None
    numero_de: int | None = None
    numero_ate: int | None = None
    chave: str | None = None
    valor_min: Decimal | None = None
    valor_max: Decimal | None = None
    descricao: str | None = None
    tributacao: str | None = None  # nome; TRIBUTACAO_PADRAO = a das configurações
    dps_de: int | None = None
    dps_ate: int | None = None


TRIBUTACAO_PADRAO = "__padrao__"

Filtro = Annotated[FiltroNotas, Depends()]


def _filtros(f: FiltroNotas) -> list:
    filtros = []
    if f.status:
        filtros.append(Emissao.status.in_(f.status.split(",")))
    if f.ambiente:
        filtros.append(Emissao.ambiente == f.ambiente)
    if f.de:
        filtros.append(Emissao.criado_em >= datetime.combine(f.de, datetime.min.time()))
    if f.ate:
        filtros.append(Emissao.criado_em < datetime.combine(f.ate + timedelta(days=1), datetime.min.time()))
    if f.lote_id:
        filtros.append(Emissao.lote_id == f.lote_id)
    if f.q and f.q.strip():
        q = f.q.strip()
        termo = f"%{q}%"
        doc = normalizar_documento(q) or "__nada__"
        filtros.append(
            or_(
                Emissao.tomador_nome.ilike(termo),
                Emissao.tomador_documento.contains(doc),
                Emissao.numero_nfse == q,
                Emissao.chave_acesso == q,
                Emissao.descricao.ilike(termo),
            )
        )
    if f.tomador and f.tomador.strip():
        doc = re.sub(r"[^0-9A-Za-z]", "", f.tomador).upper()
        filtros.append(Emissao.tomador_documento.startswith(doc) if doc else false())
    if f.tomador_nome and f.tomador_nome.strip():
        filtros.append(Emissao.tomador_nome.ilike(f"%{f.tomador_nome.strip()}%"))
    numero = cast(Emissao.numero_nfse, Integer)
    if f.numero_de is not None and f.numero_ate is None:
        filtros.append(Emissao.numero_nfse == str(f.numero_de))  # número único: usa o índice
    elif f.numero_de is not None or f.numero_ate is not None:
        filtros.append(Emissao.numero_nfse.is_not(None))
        if f.numero_de is not None:
            filtros.append(numero >= f.numero_de)
        filtros.append(numero <= f.numero_ate)
    if f.chave and f.chave.strip():
        filtros.append(Emissao.chave_acesso == re.sub(r"[^0-9A-Za-z]", "", f.chave).upper())
    valor = cast(Emissao.valor, Numeric(15, 2))
    if f.valor_min is not None:
        filtros.append(valor >= f.valor_min)
    if f.valor_max is not None:
        filtros.append(valor <= f.valor_max)
    if f.descricao and f.descricao.strip():
        filtros.append(Emissao.descricao.ilike(f"%{f.descricao.strip()}%"))
    if f.tributacao:
        if f.tributacao == TRIBUTACAO_PADRAO:
            filtros.append(Emissao.tributacao_json.is_(None))
        else:
            filtros.append(Emissao.tributacao_nome == f.tributacao)
    if f.dps_de is not None:
        filtros.append(Emissao.n_dps >= f.dps_de)
    if f.dps_ate is not None:
        filtros.append(Emissao.n_dps <= f.dps_ate)
    return filtros


def _empresas_pesquisadas(acesso: Acesso, pedidas: str | list[int] | None) -> list[int] | None:
    try:
        return empresas.pesquisadas(acesso.usuario_id, acesso.admin, pedidas)
    except empresas.EmpresaNegada as e:
        raise HTTPException(e.status, e.mensagem) from e


def _escopo(stmt, ids: list[int] | None):
    """Consulta nas empresas escolhidas (já conferidas por ``empresas.pesquisadas``) ou só na do contexto."""
    if not ids:
        return stmt
    return stmt.where(Emissao.empresa_id.in_(ids)).execution_options(todas_empresas=True)


@router.get("/emissoes")
def listar_emissoes(f: Filtro, acesso: UsuarioAtual, pagina: int = 1, por_pagina: int = 50) -> dict[str, Any]:
    ids = _empresas_pesquisadas(acesso, f.empresas)
    filtros = _filtros(f)
    por_pagina = max(1, min(por_pagina, 500))
    with sessao() as s:
        total = s.exec(_escopo(select(func.count()).select_from(Emissao).where(*filtros), ids)).one()
        itens = s.exec(
            _escopo(
                select(Emissao)
                .where(*filtros)
                # A mais recente primeiro, de qualquer empresa; pela data, não pelo id: as notas trazidas do Ambiente
                # Nacional (``notas_adn``) entram depois com a data em que foram emitidas.
                .order_by(Emissao.criado_em.desc(), Emissao.id.desc())
                .offset((max(pagina, 1) - 1) * por_pagina)
                .limit(por_pagina),
                ids,
            )
        ).all()
        soma = s.exec(_escopo(select(Emissao.valor).where(*filtros, Emissao.status == "autorizada"), ids)).all()
    return {
        "itens": [emissao_resumo(e) for e in itens],
        "total": total,
        "pagina": pagina,
        "por_pagina": por_pagina,
        "valor_autorizado": f"{sum(float(v) for v in soma):.2f}",
        "empresas": ids or [],
    }


@router.get("/emissoes/relatorio")
def relatorio(f: Filtro, acesso: UsuarioAtual, formato: str = "xlsx") -> Response:
    """Planilha das notas filtradas (as mesmas da aba Emissões), uma linha por nota com ISS, retenções e líquido.
    Só entram notas com XML (autorizadas, canceladas e substituídas)."""
    if formato not in ("xlsx", "csv"):
        raise HTTPException(400, "Formato deve ser xlsx ou csv.")
    ids = _empresas_pesquisadas(acesso, f.empresas)
    filtros = _filtros(f)
    with sessao() as s:
        emissoes = s.exec(
            _escopo(
                select(Emissao)
                .where(*filtros, Emissao.status.in_(COM_ARQUIVOS))
                .order_by(Emissao.id)
                .limit(relatorio_service.MAX_NOTAS + 1),
                ids,
            )
        ).all()
    if len(emissoes) > relatorio_service.MAX_NOTAS:
        raise HTTPException(
            400, f"São mais de {relatorio_service.MAX_NOTAS} notas: filtre por um período menor para o relatório."
        )
    if not emissoes:
        raise HTTPException(400, "Nenhuma nota autorizada nos filtros escolhidos.")
    periodo = f"{f.de:%Y%m%d}-{f.ate:%Y%m%d}" if f.de and f.ate else f"{datetime.now():%Y%m%d-%H%M}"
    return _planilha_notas(emissoes, f"notas-nfse-{periodo}", formato, ids)


class RelatorioEntrada(BaseModel):
    ids: list[int] = Field(max_length=relatorio_service.MAX_NOTAS * 2)
    formato: str = "xlsx"  # xlsx | csv
    empresas: list[int] | None = None  # notas marcadas em outras empresas (pesquisa em várias empresas)


@router.post("/emissoes/relatorio")
def relatorio_selecionadas(entrada: RelatorioEntrada, acesso: UsuarioAtual) -> Response:
    """A mesma planilha, só das notas marcadas na lista (as que não têm XML ficam de fora)."""
    if entrada.formato not in ("xlsx", "csv"):
        raise HTTPException(400, "Formato deve ser xlsx ou csv.")
    if not entrada.ids:
        raise HTTPException(400, "Selecione ao menos uma nota.")
    ids = list(dict.fromkeys(entrada.ids))
    if len(ids) > relatorio_service.MAX_NOTAS:
        raise HTTPException(400, f"Selecione no máximo {relatorio_service.MAX_NOTAS} notas por planilha.")
    emp = _empresas_pesquisadas(acesso, entrada.empresas)
    with sessao() as s:
        emissoes = s.exec(
            _escopo(
                select(Emissao).where(Emissao.id.in_(ids), Emissao.status.in_(COM_ARQUIVOS)).order_by(Emissao.id),
                emp,
            )
        ).all()
    if not emissoes:
        raise HTTPException(400, "Nenhuma das notas selecionadas foi autorizada.")
    return _planilha_notas(emissoes, f"notas-nfse-selecionadas-{datetime.now():%Y%m%d-%H%M}", entrada.formato, emp)


def _nomes_empresas(ids: list[int] | None) -> dict[int, tuple[str, str]]:
    """Nome e CNPJ de cada empresa pesquisada (só quando a pesquisa abrange mais de uma)."""
    if not ids:
        return {}
    with sessao() as s:
        return {
            c.id: (d["nome"] or "", formatar_documento(d["cnpj"] or ""))
            for c in emp_service.ativas(s)
            if c.id in ids
            for d in [emp_service.empresa_dict(s, c)]
        }


def _planilha_notas(emissoes, nome: str, formato: str, empresas_: list[int] | None = None) -> Response:
    linhas = relatorio_service.linhas(emissoes, _nomes_empresas(empresas_))
    com_empresa = bool(empresas_)
    if formato == "csv":
        return _anexo(f"{nome}.csv", relatorio_service.csv_bytes(linhas, com_empresa), "text/csv; charset=utf-8")
    return _anexo(
        f"{nome}.xlsx",
        relatorio_service.xlsx_bytes(linhas, com_empresa),
        "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
    )


def _emissao(emissao_id: int) -> Emissao:
    with sessao() as s:
        e = s.get(Emissao, emissao_id)
    if e is None:
        raise HTTPException(404, "Emissão não encontrada.")
    return e


def _detalhe(e: Emissao) -> dict[str, Any]:
    return emissao_detalhe(e, eventos_service.eventos_da_emissao(e.id))


@router.get("/emissoes/zip")
def baixar_zip_filtradas(f: Filtro, acesso: UsuarioAtual, conteudo: str = "ambos") -> Response:
    """ZIP de todas as notas dos filtros da aba Emissões (não só as da página). Por GET para o navegador baixar
    direto para o disco, com o progresso dele, sem guardar centenas de MB na memória da página."""
    if conteudo not in CONTEUDOS_ZIP:
        raise HTTPException(400, "Conteúdo deve ser xml, pdf ou ambos.")
    ids = _empresas_pesquisadas(acesso, f.empresas)
    filtros = _filtros(f)
    with sessao() as s:
        emissoes = s.exec(
            _escopo(
                select(Emissao)
                .where(*filtros, Emissao.status.in_(COM_ARQUIVOS))
                .order_by(Emissao.id)
                .limit(MAX_NOTAS_ZIP + 1),
                ids,
            )
        ).all()
    if len(emissoes) > MAX_NOTAS_ZIP:
        raise HTTPException(400, f"São mais de {MAX_NOTAS_ZIP} notas: filtre por um período menor.")
    if not emissoes:
        raise HTTPException(400, "Nenhuma nota autorizada nos filtros escolhidos.")
    return _resposta_zip(emissoes, conteudo, ids)


@router.get("/emissoes/{emissao_id}")
def detalhe(emissao_id: int) -> dict[str, Any]:
    return _detalhe(_emissao(emissao_id))


@router.get("/emissoes/{emissao_id}/copia")
def copiar(emissao_id: int) -> dict[str, Any]:
    """Dados da nota para começar uma nota avulsa igual (tomador, valor, descrição, tributação e dados da nota)."""
    with sessao() as s:
        e = s.get(Emissao, emissao_id)
        if e is None:
            raise HTTPException(404, "Emissão não encontrada.")
        return historico_service.copia(s, e)


class Exclusao(BaseModel):
    ids: list[int] = Field(min_length=1, max_length=5000)


@router.post("/emissoes/excluir")
def excluir(entrada: Exclusao, acesso: UsuarioAtual) -> dict[str, Any]:
    """Tira da lista as notas não emitidas. O XML da DPS e os logs ficam (diagnóstico); a numeração não volta."""
    with sessao() as s:
        emissoes = list(s.exec(select(Emissao).where(Emissao.id.in_(entrada.ids))))  # type: ignore[union-attr]
        apagar = [e for e in emissoes if excluivel(e)]
        ids = [e.id for e in apagar]
        if ids:
            for ln in s.exec(select(LinhaTabela).where(LinhaTabela.ultima_emissao_id.in_(ids))):  # type: ignore[union-attr]
                ln.ultima_emissao_id = None
                s.add(ln)
            for ev in s.exec(select(EventoEntrada).where(EventoEntrada.emissao_id.in_(ids))):  # type: ignore[union-attr]
                ev.emissao_id = None
                s.add(ev)
            lotes = {e.lote_id for e in apagar if e.lote_id}
            for e in apagar:
                s.delete(e)
            s.flush()
            for lote_id in lotes:
                resta = s.exec(select(func.count()).select_from(Emissao).where(Emissao.lote_id == lote_id)).one()
                lote = s.get(Lote, lote_id)
                if not resta and lote is not None and lote.status != "em_andamento":
                    s.delete(lote)
            s.commit()
    if ids:
        auth.auditar("notas_excluidas", f"{len(ids)} nota(s) não emitida(s): {', '.join(map(str, ids[:50]))}", acesso)
    return {"excluidas": len(ids), "ignoradas": len(entrada.ids) - len(ids)}


@router.post("/emissoes/{emissao_id}/verificar")
def verificar(emissao_id: int) -> dict[str, Any]:
    return _detalhe(verificar_na_sefin(emissao_id))


class PedidoCancelamento(BaseModel):
    c_motivo: str
    x_motivo: str


@router.post("/emissoes/{emissao_id}/cancelar")
def cancelar(emissao_id: int, entrada: PedidoCancelamento, acesso: UsuarioAtual) -> dict[str, Any]:
    try:
        r = eventos_service.cancelar(emissao_id, entrada.c_motivo, entrada.x_motivo)
    except Exception as err:
        auth.auditar("cancelamento_recusado", f"emissão {emissao_id}: {err}", acesso)
        raise
    auth.auditar(
        "nota_cancelada",
        f"emissão {emissao_id}, NFS-e {r.emissao.numero_nfse or '-'} ({r.emissao.chave_acesso}), motivo {entrada.c_motivo}",
        acesso,
    )
    return _detalhe(r.emissao) | {"aviso": r.aviso}


@router.post("/emissoes/{emissao_id}/situacao")
def atualizar_situacao(emissao_id: int) -> dict[str, Any]:
    """Consulta no Ambiente Nacional (ADN) os eventos da nota (ex.: cancelada no portal)."""
    e, novos = eventos_service.atualizar_situacao(emissao_id)
    return _detalhe(e) | {"eventos_novos": novos}


@router.get("/sincronizacao")
def estado_sincronizacao() -> dict[str, Any]:
    return eventos_service.sincronizador().estado()


@router.post("/sincronizacao")
def sincronizar(forcar: bool = False) -> dict[str, Any]:
    """Lê no ADN os documentos novos (cancelamentos feitos fora do sistema etc.) em segundo plano."""
    return eventos_service.sincronizador().solicitar(forcar=forcar)


def _xml(e: Emissao) -> tuple[Path, bytes]:
    p = arquivos.absoluto(e.xml_path)
    if not p or not p.is_file():
        raise HTTPException(404, "XML desta NFS-e não está disponível (a nota não foi autorizada).")
    return p, p.read_bytes()


def _xmls_eventos(e: Emissao) -> list[tuple[Path, bytes]]:
    res = []
    for ev in eventos_service.eventos_da_emissao(e.id):
        p = arquivos.absoluto(ev.xml_path)
        if p and p.is_file():
            res.append((p, p.read_bytes()))
    return res


def _pdf(e: Emissao) -> tuple[str, bytes]:
    """DANFSe gerado agora a partir do XML, sem gravar (as notas emitidas até a 0.7 ainda têm o PDF guardado)."""
    p = arquivos.absoluto(e.pdf_path)
    if p and p.is_file():
        return p.name, p.read_bytes()
    xml_path, xml = _xml(e)
    try:
        pdf = eventos_service.gerar_pdf(e, xml)
    except Exception as exc:
        log.exception("falha ao gerar o DANFSe", extra={"emissao_id": e.id})
        raise HTTPException(500, "Não foi possível gerar o PDF desta NFS-e; o XML continua disponível.") from exc
    return xml_path.with_suffix(".pdf").name, pdf


def _anexo(nome: str, conteudo: bytes, tipo: str) -> Response:
    return Response(conteudo, media_type=tipo, headers={"Content-Disposition": f'attachment; filename="{nome}"'})


@router.get("/emissoes/{emissao_id}/xml")
def baixar_xml(emissao_id: int) -> Response:
    p, xml = _xml(_emissao(emissao_id))
    return _anexo(p.name, xml, "application/xml")


@router.get("/emissoes/{emissao_id}/eventos/{evento_id}/xml")
def baixar_xml_evento(emissao_id: int, evento_id: str) -> Response:
    with sessao() as s:
        ev = s.get(EventoNFSe, evento_id)
    p = arquivos.absoluto(ev.xml_path) if ev and ev.emissao_id == emissao_id else None
    if not p or not p.is_file():
        raise HTTPException(404, "XML do evento não encontrado.")
    return _anexo(p.name, p.read_bytes(), "application/xml")


@router.get("/emissoes/{emissao_id}/pdf")
def baixar_pdf(emissao_id: int, inline: bool = False) -> Response:
    nome, pdf = _pdf(_emissao(emissao_id))
    disp = "inline" if inline else "attachment"
    return Response(pdf, media_type="application/pdf", headers={"Content-Disposition": f'{disp}; filename="{nome}"'})


MAX_NOTAS_ZIP = 20000
CONTEUDOS_ZIP = ("xml", "pdf", "ambos")


class ZipEntrada(BaseModel):
    ids: list[int] = Field(max_length=MAX_NOTAS_ZIP * 2)
    conteudo: str = "ambos"  # xml | pdf | ambos
    empresas: list[int] | None = None  # notas marcadas em outras empresas (pesquisa em várias empresas)


@router.post("/emissoes/zip")
def baixar_zip(entrada: ZipEntrada, acesso: UsuarioAtual) -> Response:
    if entrada.conteudo not in CONTEUDOS_ZIP:
        raise HTTPException(400, "Conteúdo deve ser xml, pdf ou ambos.")
    if not entrada.ids:
        raise HTTPException(400, "Selecione ao menos uma nota.")
    ids = list(dict.fromkeys(entrada.ids))  # cada nota entra uma vez só
    if len(ids) > MAX_NOTAS_ZIP:
        raise HTTPException(400, f"Selecione no máximo {MAX_NOTAS_ZIP} notas por download.")
    emp = _empresas_pesquisadas(acesso, entrada.empresas)
    with sessao() as s:
        if emp:
            achadas = {e.id: e for e in s.exec(_escopo(select(Emissao).where(Emissao.id.in_(ids)), emp))}
            emissoes = [achadas[i] for i in ids if i in achadas and achadas[i].status in COM_ARQUIVOS]
        else:
            emissoes = [e for e in (s.get(Emissao, i) for i in ids) if e and e.status in COM_ARQUIVOS]
    if not emissoes:
        raise HTTPException(400, "Nenhuma das notas selecionadas foi autorizada.")
    return _resposta_zip(emissoes, entrada.conteudo, emp)


def _resposta_zip(emissoes: list[Emissao], conteudo: str, empresas_: list[int] | None = None) -> Response:
    # Enviado aos poucos, nota a nota: com os PDFs gerados na hora, milhares de notas levam minutos, e o
    # navegador (e o proxy da hospedagem) recebem dados desde o início em vez de esperar o arquivo inteiro.
    return StreamingResponse(
        _zip_em_partes(emissoes, conteudo, _pastas_empresas(empresas_)),
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="nfse-{datetime.now():%Y%m%d-%H%M}.zip"'},
    )


class _Saida:
    """Destino do ZIP sem ``seek``: o zipfile grava cada arquivo de uma vez e o conteúdo vai saindo em partes."""

    def __init__(self) -> None:
        self._partes: list[bytes] = []
        self._pos = 0

    def write(self, b: bytes) -> int:
        self._partes.append(bytes(b))
        self._pos += len(b)
        return len(b)

    def tell(self) -> int:
        return self._pos

    def flush(self) -> None:
        pass

    def retirar(self) -> bytes:
        dados = b"".join(self._partes)
        self._partes.clear()
        return dados


def _pastas_empresas(ids: list[int] | None) -> dict[int, str]:
    """Pasta de cada empresa no ZIP de várias empresas: "<CNPJ> - <nome>/"."""
    pastas = {}
    for eid, (nome, cnpj) in _nomes_empresas(ids).items():
        rotulo = re.sub(r"[^0-9A-Za-zÀ-ÿ .,&()-]", "", nome).strip()[:60]
        doc = re.sub(r"[^0-9A-Za-z]", "", cnpj)
        pastas[eid] = f"{doc} - {rotulo}/" if rotulo and rotulo != cnpj else f"{doc or eid}/"
    return pastas


def _zip_em_partes(emissoes: list[Emissao], conteudo: str, pastas: dict[int, str] | None = None) -> Iterator[bytes]:
    saida = _Saida()
    falhas = []
    pastas = pastas or {}
    with zipfile.ZipFile(saida, "w", zipfile.ZIP_DEFLATED) as z:
        for e in emissoes:
            pasta = pastas.get(e.empresa_id, "") if pastas else ""
            try:
                # Eventos da nota (XML de cancelamento) ficam com a empresa da nota.
                with empresas.usar(e.empresa_id) if pastas and e.empresa_id else nullcontext():
                    if conteudo in ("xml", "ambos"):
                        for p, xml in [_xml(e), *_xmls_eventos(e)]:
                            z.writestr(pasta + (f"xml/{p.name}" if conteudo == "ambos" else p.name), xml)
                    if conteudo in ("pdf", "ambos"):
                        nome, pdf = _pdf(e)
                        z.writestr(pasta + (f"pdf/{nome}" if conteudo == "ambos" else nome), pdf)
            except HTTPException as exc:
                falhas.append(f"NFS-e {e.numero_nfse or e.id}: {exc.detail}")
            yield saida.retirar()
        if falhas:
            z.writestr("LEIA-ME_falhas.txt", "\n".join(falhas))
    yield saida.retirar()
    log.info("ZIP gerado", extra={"qtd": len(emissoes), "conteudo": conteudo, "falhas": len(falhas)})
