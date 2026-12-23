"""Tabela de notas a emitir e cadastro de clientes."""

from __future__ import annotations

import json
import logging
import re
import threading
import time
import unicodedata
from datetime import datetime
from typing import Any

from fastapi import APIRouter, File, HTTPException, Query, UploadFile
from fastapi.responses import Response
from pydantic import BaseModel, Field
from sqlmodel import select

from emissor.api.serial import cliente_dict, linha_dict
from emissor.db import Aba, Cliente, Emissao, LinhaTabela, agora, obter_config, sessao
from emissor.db import obter_cliente as _cliente_db
from emissor.nfse import codes
from emissor.nfse.exterior import limpar as limpar_exterior
from emissor.nfse.locacao import limpar as limpar_locacao
from emissor.nfse.models import aplicar_tributacao, limpar_texto, normalizar_documento, somente_digitos
from emissor.services import clientes as cli_service
from emissor.services import parametros, regras_prefeitura
from emissor.services import tabela as tabela_service
from emissor.services import tributacao as trib_service
from emissor.services.emissao import aliquotas_iss, validar_linhas, verificar_prontidao

log = logging.getLogger(__name__)
router = APIRouter()


# --- tabela ------------------------------------------------------------------------------------


def _listar_linhas(aba_id: int) -> list[dict[str, Any]]:
    with sessao() as s:
        linhas = list(
            s.exec(select(LinhaTabela).where(LinhaTabela.aba_id == aba_id).order_by(LinhaTabela.ordem, LinhaTabela.id))
        )
        ids = [ln.ultima_emissao_id for ln in linhas if ln.ultima_emissao_id]
        emissoes = {e.id: e for e in s.exec(select(Emissao).where(Emissao.id.in_(ids)))} if ids else {}
        return [linha_dict(ln, emissoes.get(ln.ultima_emissao_id)) for ln in linhas]


def _aba(aba_id: int | None) -> Aba:
    with sessao() as s:
        return trib_service.resolver_aba(s, aba_id)


@router.get("/tabela")
def obter_tabela(aba_id: int | None = None) -> dict[str, Any]:
    aba = _aba(aba_id)
    return {"aba_id": aba.id, "linhas": _listar_linhas(aba.id)}


class LinhaEntrada(BaseModel):
    id: int | None = None
    # Só vale para linha excluída que volta pelo "Desfazer": religa a última emissão dela.
    ultima_emissao_id: int | None = None
    nome: str = ""
    documento: str = ""
    valor: str | float | None = ""
    valor_conta: str | None = None  # "=300+23+52": a conta que deu o valor, só para editar de novo
    descricao: str = ""
    locacao: dict[str, str | float | None] | None = None  # só nas abas de locação de imóvel (nfse/locacao.py)
    exterior: dict[str, str | float | None] | None = None  # tomador no exterior (nfse/exterior.py)
    info_adicional: str | None = None  # coluna opcional: informações complementares da nota (até 2.000)
    competencia: str | None = None  # coluna opcional: competência como digitada (vazia = dia da emissão)


class TabelaEntrada(BaseModel):
    linhas: list[LinhaEntrada]


def _normalizar_valor(v: str | float | None) -> str:
    try:
        return tabela_service.parse_valor(v)
    except ValueError:
        return str(v or "").strip()  # mantém o texto para o usuário corrigir; a validação acusa


def _conta(conta: str | None, valor: str) -> str | None:
    """Guarda a conta só se for uma ("=...") e se o valor dela foi calculado (texto inválido fica no próprio valor)."""
    c = (conta or "").strip()
    if not c.startswith("=") or len(c) > 200 or not valor:
        return None
    try:
        tabela_service.parse_valor(valor)
    except ValueError:
        return None
    return c


def _linha_restaurada(s: Any, e: LinhaEntrada) -> LinhaTabela | None:
    """Linha excluída que voltou pelo "Desfazer": recria com o mesmo id (se ninguém o usa) e a última emissão."""
    if e.id is None or s.get(LinhaTabela, e.id) is not None:
        return None
    ln = LinhaTabela(id=e.id)
    if e.ultima_emissao_id is not None:
        em = s.get(Emissao, e.ultima_emissao_id)
        if em is not None and em.linha_id == e.id:
            ln.ultima_emissao_id = em.id
    return ln


@router.put("/tabela")
def salvar_tabela(entrada: TabelaEntrada, aba_id: int | None = None) -> dict[str, Any]:
    """Substitui as linhas de uma aba (a grade envia o estado completo da aba após cada edição)."""
    aba = _aba(aba_id)
    with sessao() as s:
        existentes = {ln.id: ln for ln in s.exec(select(LinhaTabela).where(LinhaTabela.aba_id == aba.id))}
        manter = set()
        for ordem, e in enumerate(entrada.linhas):
            ln = existentes.get(e.id) if e.id is not None else None
            if ln is None:
                ln = _linha_restaurada(s, e) or LinhaTabela(aba_id=aba.id)
                ln.aba_id = aba.id
            ln.ordem = ordem
            ln.nome = (e.nome or "").strip()
            ln.documento = normalizar_documento(e.documento) or ""
            ln.valor = _normalizar_valor(e.valor)
            ln.valor_conta = _conta(e.valor_conta, ln.valor)
            ln.descricao = (e.descricao or "").strip()
            locacao = limpar_locacao(e.locacao)
            ln.locacao_json = json.dumps(locacao, ensure_ascii=False) if locacao else None
            ext = limpar_exterior(e.exterior)
            ln.exterior_json = json.dumps(ext, ensure_ascii=False) if ext else None
            ln.info_adicional = (e.info_adicional or "").strip()[:4000] or None
            ln.competencia = (e.competencia or "").strip()[:40] or None
            ln.atualizado_em = agora()
            s.add(ln)
            s.flush()
            manter.add(ln.id)
        for id_, ln in existentes.items():
            if id_ not in manter:
                s.delete(ln)
        s.commit()
    return obter_tabela(aba.id)


@router.post("/tabela/importar")
def importar_tabela(
    arquivo: UploadFile = File(...), modo: str = Query("substituir"), aba_id: int | None = None
) -> dict[str, Any]:
    if modo not in ("substituir", "acrescentar"):
        raise HTTPException(400, "Modo deve ser 'substituir' ou 'acrescentar'.")
    aba = _aba(aba_id)
    # Rota síncrona (roda fora do loop de eventos); lê no máximo 1 byte além do limite.
    conteudo = arquivo.file.read(tabela_service.MAX_BYTES_IMPORTACAO + 1)
    res = tabela_service.importar(arquivo.filename or "", conteudo)
    with sessao() as s:
        _documentos_pelo_nome(s, res)
        atuais = list(s.exec(select(LinhaTabela).where(LinhaTabela.aba_id == aba.id)))
        if modo == "substituir":
            for ln in atuais:
                s.delete(ln)
            inicio = 0
        else:
            inicio = len(atuais)
        for i, li in enumerate(res.linhas):
            s.add(
                LinhaTabela(
                    aba_id=aba.id,
                    ordem=inicio + i,
                    nome=li.nome,
                    documento=li.documento,
                    valor=li.valor,
                    descricao=li.descricao,
                    locacao_json=json.dumps(li.locacao, ensure_ascii=False) if li.locacao else None,
                    exterior_json=json.dumps(li.exterior, ensure_ascii=False) if li.exterior else None,
                    info_adicional=li.info_adicional or None,
                    competencia=li.competencia or None,
                )
            )
        s.commit()
        clientes = _cadastrar_da_planilha(s, res)
    log.info(
        "tabela importada",
        extra={
            "arquivo": arquivo.filename,
            "linhas": len(res.linhas),
            "modo": modo,
            "aba_id": aba.id,
            "reconhecido": res.reconhecido,
            "clientes": clientes,
        },
    )
    return {
        "aba_id": aba.id,
        "linhas": _listar_linhas(aba.id),
        "importadas": len(res.linhas),
        "avisos": res.avisos,
        "reconhecido": res.reconhecido,
        "informacoes": res.informacoes,
    }


def _documentos_pelo_nome(s, res: tabela_service.ResultadoImportacao) -> None:
    """Linhas sem CNPJ (o relatório de comissões da Shopee só traz o nome da loja): procura o mesmo nome, sem acento e
    sem caixa, nas linhas da tabela, nas notas já emitidas e no cadastro, nessa ordem."""
    faltam = [li for li in res.linhas if not li.documento and li.nome]
    if not faltam:
        return
    achados: dict[str, str] = {}

    def guardar(nome: str | None, doc: str | None) -> None:
        if nome and doc and cli_service.documento_valido(doc):
            achados.setdefault(tabela_service._norm(nome), doc)

    for ln in s.exec(select(LinhaTabela).where(LinhaTabela.documento != "")):
        guardar(ln.nome, ln.documento)
    for e in s.exec(select(Emissao).order_by(Emissao.id.desc()).limit(20_000)):
        guardar(e.tomador_nome, e.tomador_documento)
    for c in s.exec(select(Cliente)):
        guardar(c.nome, c.documento)
    sem = 0
    for li in faltam:
        li.documento = achados.get(tabela_service._norm(li.nome), "")
        sem += not li.documento
    if sem:
        res.informacoes.append(
            f"{sem} loja(s) sem CNPJ: o relatório não traz o CNPJ. Preencha a coluna CNPJ/CPF; nos próximos meses o "
            "sistema reconhece a loja pelo nome."
        )


def _cadastrar_da_planilha(s, res: tabela_service.ResultadoImportacao) -> int:
    """E-mail e endereço que vieram na planilha: cadastro novo ou só os campos vazios do existente.

    Cliente novo fica com ``origem = "planilha"``; sem endereço completo, a consulta automática da Receita ainda o
    completa (``pendente_receita``). Nada que já estava no cadastro é trocado.
    """
    n = 0
    for li in res.linhas:
        if not li.cadastro or not cli_service.documento_valido(li.documento):
            continue
        novo = cli_service.de_planilha(li.documento, li.nome, li.cadastro)
        atual = _cliente_db(s, li.documento)
        if atual is None:
            if not li.nome:
                continue  # sem nome não dá para cadastrar; a Receita preenche
            s.add(novo)
            n += 1
        elif cli_service.completar_vazios(atual, novo):
            s.add(atual)
            n += 1
    s.commit()
    return n


def _tributacao_da_aba(aba: Aba):
    with sessao() as s:
        base = obter_config(s).config_fiscal()
        try:
            dados = trib_service.tributacao_da_aba(s, aba)[1]
        except trib_service.TributacaoError:
            return None
    return aplicar_tributacao(base, dados) if base else None


def _aba_de_locacao(aba: Aba) -> str | None:
    """``"imovel"`` (99.03), ``"moveis"`` (99.04.01) ou None, pela tributação da aba."""
    cfg = _tributacao_da_aba(aba)
    if cfg is None:
        return None
    if codes.eh_bens_moveis(cfg.c_trib_nac):
        return "moveis"
    return "imovel" if codes.eh_locacao(cfg.c_trib_nac) else None


def _locacao_das_linhas(linhas: list[dict]) -> str | None:
    locs = [ln.get("locacao") for ln in linhas if ln.get("locacao")]
    if any("ncm" in loc or "quantidade" in loc for loc in locs):
        return "moveis"
    return "imovel" if locs else None


def _aba_de_exterior(aba: Aba) -> bool:
    """Tributação de exportação, de serviço prestado no exterior ou de tomador no exterior (também com ISS)."""
    cfg = _tributacao_da_aba(aba)
    return cfg is not None and (cfg.trib_issqn == "3" or bool(cfg.c_pais_prestacao) or bool(cfg.comex_tp_moeda))


@router.get("/tabela/exportar")
def exportar_tabela(formato: str = "xlsx", aba_id: int | None = None, colunas: str | None = None) -> Response:
    aba = _aba(aba_id)
    linhas = _listar_linhas(aba.id)
    locacao = _aba_de_locacao(aba) or _locacao_das_linhas(linhas)
    exterior = _aba_de_exterior(aba) or any(ln.get("exterior") for ln in linhas)
    # Colunas opcionais só quando alguma linha as usa ou a tela as mostra
    opcionais = [
        c
        for c in tabela_service.COLUNAS_OPCIONAIS
        if c in (colunas or "").split(",") or any(ln.get(c) for ln in linhas)
    ]
    sufixo = re.sub(r"[^0-9A-Za-z]+", "-", unicodedata.normalize("NFKD", aba.nome).encode("ascii", "ignore").decode())
    nome = f"notas-a-emitir-{sufixo.strip('-').lower() or 'aba'}-{datetime.now():%Y%m%d}"
    if formato == "csv":
        return Response(
            tabela_service.exportar_csv(linhas, locacao, opcionais, exterior),
            media_type="text/csv; charset=utf-8",
            headers={"Content-Disposition": f'attachment; filename="{nome}.csv"'},
        )
    return Response(
        tabela_service.exportar_xlsx(linhas, locacao, opcionais, exterior),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nome}.xlsx"'},
    )


class ValidarEntrada(BaseModel):
    linha_ids: list[int]


@router.post("/tabela/validar")
def validar(entrada: ValidarEntrada) -> dict[str, Any]:
    with sessao() as s:
        cfg = obter_config(s)
        linhas = [ln for ln in (s.get(LinhaTabela, i) for i in entrada.linha_ids) if ln is not None]
        res = validar_linhas(s, linhas, cfg.amb)
        aliquotas = aliquotas_iss(s, linhas)
        problemas = verificar_prontidao(s)
        total = sum((float(ln.valor) for ln in linhas if _eh_numero(ln.valor)), 0.0)
        c_mun, servicos = parametros.alvos(s, linhas)
    ate = time.monotonic() + parametros.ORCAMENTO_VALIDACAO
    return {
        "ambiente": cfg.ambiente,
        "ambiente_descricao": cfg.amb.descricao,
        "problemas": problemas,
        # Avisos de todas as linhas (ex.: serviço que a prefeitura não tem cadastrado); pedem a mesma ciência.
        "avisos": parametros.avisos(cfg.amb, c_mun, servicos, ate) if not problemas else [],
        # O que a prefeitura cadastrou (retenção, regime especial, alíquota, benefício): informa, sem pedir ciência.
        "regras_prefeitura": regras_prefeitura.avisos(cfg.amb, [(a.origem, a.cfg) for a in servicos if a.cfg], ate)
        if not problemas
        else [],
        "linhas": [{"linha_id": v.linha_id, "erros": v.erros, "avisos": v.avisos} for v in res],
        "quantidade": len(linhas),
        "total": f"{total:.2f}",
        "aliquotas_iss": aliquotas,
    }


def _eh_numero(v: str) -> bool:
    try:
        float(v)
        return True
    except (TypeError, ValueError):
        return False


# --- clientes ----------------------------------------------------------------------------------


@router.get("/clientes")
def listar_clientes(
    q: str | None = None, pagina: int | None = None, por_pagina: int = 50
) -> list[dict[str, Any]] | dict[str, Any]:
    """Sem `pagina`, a lista inteira (como antes); com ela, uma página e o total encontrado."""
    with sessao() as s:
        itens = cli_service.listar(s, q)
        if pagina is None:
            return [cliente_dict(c) for c in itens]
        por_pagina = max(1, min(por_pagina, 200))
        ultima = max(1, -(-len(itens) // por_pagina))
        pagina = min(max(pagina, 1), ultima)
        inicio = (pagina - 1) * por_pagina
        return {
            "itens": [cliente_dict(c) for c in itens[inicio : inicio + por_pagina]],
            "total": len(itens),
            "pagina": pagina,
            "por_pagina": por_pagina,
        }


@router.get("/clientes/{documento}")
def obter_cliente(documento: str) -> dict[str, Any]:
    with sessao() as s:
        c = _cliente_db(s, normalizar_documento(documento) or "")
    if c is None:
        raise HTTPException(404, "Cliente não cadastrado.")
    return cliente_dict(c)


class ClienteEntrada(BaseModel):
    nome: str
    c_mun: str | None = None
    cep: str | None = None
    logradouro: str | None = None
    numero: str | None = None
    complemento: str | None = None
    bairro: str | None = None
    fone: str | None = None
    email: str | None = None
    inscricao_municipal: str | None = None


@router.put("/clientes/{documento}")
def salvar_cliente(documento: str, entrada: ClienteEntrada) -> dict[str, Any]:
    doc = normalizar_documento(documento) or ""
    if not cli_service.documento_valido(doc):
        raise HTTPException(400, "CNPJ/CPF inválido.")

    erros = []
    if not limpar_texto(entrada.nome):
        erros.append("Nome é obrigatório.")
    if entrada.c_mun and not codes.municipio(entrada.c_mun):
        erros.append(f"Código IBGE de município inválido: {entrada.c_mun}.")
    cep = somente_digitos(entrada.cep)
    if cep and len(cep) != 8:
        erros.append("CEP deve ter 8 dígitos.")
    if erros:
        raise HTTPException(400, {"mensagem": "Cadastro inválido.", "detalhes": erros})
    with sessao() as s:
        c = _cliente_db(s, doc) or Cliente(documento=doc, nome="")
        c.nome = limpar_texto(entrada.nome) or ""
        c.c_mun = somente_digitos(entrada.c_mun)
        c.cep = cep
        c.logradouro = limpar_texto(entrada.logradouro)
        c.numero = limpar_texto(entrada.numero)
        c.complemento = limpar_texto(entrada.complemento)
        c.bairro = limpar_texto(entrada.bairro)
        c.fone = somente_digitos(entrada.fone)
        c.email = (entrada.email or "").strip() or None
        c.inscricao_municipal = limpar_texto(entrada.inscricao_municipal)
        c.origem = "manual"
        c.atualizado_em = agora()
        s.add(c)
        s.commit()
    log.info("cliente salvo", extra={"documento": doc})
    return cliente_dict(c)


@router.delete("/clientes/{documento}")
def excluir_cliente(documento: str) -> dict[str, bool]:
    with sessao() as s:
        c = _cliente_db(s, normalizar_documento(documento) or "")
        if c:
            s.delete(c)
            s.commit()
    return {"ok": True}


@router.post("/clientes/{documento}/consultar")
def consultar_cliente(documento: str) -> dict[str, Any]:
    doc = normalizar_documento(documento) or ""
    if len(doc) != 14:
        raise HTTPException(400, "Consulta automática disponível só para CNPJ.")
    r = cli_service.consultar_cnpj(doc)
    if not r.encontrado:
        raise HTTPException(404 if r.fonte else 502, r.erro)
    with sessao() as s:
        c = cli_service.upsert(s, r.cliente)
        s.commit()
    return {"fonte": r.fonte, "cliente": cliente_dict(c)}


@router.get("/cep/{cep}")
def consultar_cep(cep: str) -> dict[str, Any]:
    """Logradouro, bairro e município pelo CEP (BrasilAPI, ViaCEP), para completar o endereço do cliente."""
    if len(somente_digitos(cep) or "") != 8:
        raise HTTPException(400, "O CEP tem 8 dígitos.")
    r = cli_service.consultar_cep(cep)
    if not r.encontrado:
        raise HTTPException(404 if r.fonte else 502, r.erro)
    return {
        "fonte": r.fonte,
        "cep": r.cep,
        "logradouro": r.logradouro,
        "bairro": r.bairro,
        "c_mun": r.c_mun,
        "municipio": codes.municipio_uf(r.c_mun),
    }


class ConsultarPendentes(BaseModel):
    documentos: list[str] = Field(max_length=20_000)


MAX_ARQUIVOS_XML = 2000
# Uma consulta por vez na instância: cada chamada segura uma thread por até ~15 s ou mais.
_consulta_em_andamento = threading.Lock()


@router.post("/clientes/consultar-pendentes")
def consultar_pendentes(entrada: ConsultarPendentes) -> dict[str, Any]:
    """Consulta na Receita (BrasilAPI/CNPJá) os CNPJs da tabela ainda sem cadastro."""
    if not _consulta_em_andamento.acquire(blocking=False):
        raise HTTPException(429, "Já há uma consulta de CNPJs em andamento. Tente de novo em instantes.")
    try:
        return _consultar_pendentes(entrada)
    finally:
        _consulta_em_andamento.release()


def _consultar_pendentes(entrada: ConsultarPendentes) -> dict[str, Any]:
    resultados = []
    docs = []
    for d in entrada.documentos:
        n = normalizar_documento(d) or ""
        if len(n) == 14 and n not in docs:
            docs.append(n)
    with sessao() as s:
        faltando = [d for d in docs if cli_service.pendente_receita(_cliente_db(s, d))]
    for i, doc in enumerate(faltando[:50]):  # limite por chamada; o front repete se houver mais
        if i:
            time.sleep(0.3)  # gentileza com a API pública
        r = cli_service.consultar_cnpj(doc)
        if r.encontrado:
            with sessao() as s:
                c = _cliente_db(s, doc)
                if c is None:
                    c = cli_service.upsert(s, r.cliente, sobrescrever=False)
                else:  # cadastrado pela planilha: a Receita só completa o que faltou
                    cli_service.completar_vazios(c, r.cliente)
                    c.origem = r.cliente.origem
                    s.add(c)
                s.commit()
            resultados.append({"documento": doc, "ok": True, "fonte": r.fonte, "nome": c.nome})
        else:
            resultados.append({"documento": doc, "ok": False, "erro": r.erro})
    return {"consultados": len(resultados), "restantes": max(0, len(faltando) - 50), "resultados": resultados}


@router.post("/clientes/importar-xmls")
def importar_clientes_xmls(arquivos: list[UploadFile] = File(...)) -> dict[str, Any]:
    """Cadastro automático de clientes a partir de XMLs de NFS-e (soltos ou em .zip)."""
    if len(arquivos) > MAX_ARQUIVOS_XML:
        raise HTTPException(400, f"Envie no máximo {MAX_ARQUIVOS_XML} arquivos por vez (ou junte-os num .zip).")
    entrada = [(a.filename or "arquivo", a.file.read()) for a in arquivos]
    with sessao() as s:
        fiscal = obter_config(s).config_fiscal()
        res = cli_service.importar_de_xmls(s, entrada, fiscal.cnpj if fiscal else None)
        s.commit()
        nomes = {
            c.documento: c.nome
            for c in s.exec(select(Cliente).where(Cliente.documento.in_(res.novos + res.completados)))
        }
    if res.notas_lidas == 0:
        raise HTTPException(
            400,
            {
                "mensagem": "Nenhuma NFS-e válida encontrada nos arquivos enviados.",
                "detalhes": [f"{i['arquivo']}: {i['motivo']}" for i in res.ignorados],
            },
        )
    return {
        "notas_lidas": res.notas_lidas,
        "novos": [{"documento": d, "nome": nomes.get(d, "")} for d in res.novos],
        "completados": [{"documento": d, "nome": nomes.get(d, "")} for d in res.completados],
        "sem_alteracao": len(res.sem_alteracao),
        "ignorados": res.ignorados,
    }
