"""Cadastro de bens para locação (imóveis e equipamentos)."""

from __future__ import annotations

import logging
from typing import Any

from fastapi import APIRouter, File, HTTPException, UploadFile
from pydantic import BaseModel

from emissor.db import Bem, sessao
from emissor.nfse import bens_moveis, codes
from emissor.services import bens as bens_service
from emissor.services import tabela as tabela_service

log = logging.getLogger(__name__)
router = APIRouter()


def bem_dict(b: Bem, linhas: int = 0) -> dict[str, Any]:
    dados = b.dados()
    return {
        "id": b.id,
        "tipo": b.tipo,
        "nome": b.nome,
        "dados": dados,
        "municipio": codes.municipio_uf(dados.get("c_mun")),
        "descricao_ncm": bens_moveis.descricao_curta(dados.get("ncm")) or None,
        "linhas": linhas,
    }


class BemEntrada(BaseModel):
    tipo: str
    nome: str
    dados: dict[str, str | float | None] = {}


@router.get("/bens")
def listar_bens() -> list[dict[str, Any]]:
    """Todos os bens da empresa; ``linhas`` = quantas linhas da planilha usam cada um."""
    with sessao() as s:
        bens = bens_service.listar(s)
        usos = bens_service.usos(s, bens) if bens else {}
        return [bem_dict(b, usos[b.id]) for b in bens]


@router.post("/bens")
def criar_bem(entrada: BemEntrada) -> dict[str, Any]:
    with sessao() as s:
        b = bens_service.salvar(s, entrada.tipo, entrada.nome, entrada.dados)
        s.commit()
        log.info("bem cadastrado", extra={"bem_id": b.id, "tipo": b.tipo})
        return bem_dict(b)


@router.put("/bens/{bem_id}")
def alterar_bem(bem_id: int, entrada: BemEntrada) -> dict[str, Any]:
    with sessao() as s:
        b = bens_service.salvar(s, entrada.tipo, entrada.nome, entrada.dados, bem_id)
        s.commit()
        log.info("bem alterado", extra={"bem_id": b.id, "tipo": b.tipo})
        return bem_dict(b, bens_service.usos(s, [b])[b.id])


@router.delete("/bens/{bem_id}")
def excluir_bem(bem_id: int) -> dict[str, bool]:
    """As linhas da planilha ficam com o nome e acusam o erro na conferência até outro bem ser escolhido."""
    with sessao() as s:
        b = s.get(Bem, bem_id)
        if b is None:
            raise HTTPException(404, "Bem não encontrado. Recarregue a página.")
        s.delete(b)
        s.commit()
    log.info("bem excluído", extra={"bem_id": bem_id})
    return {"ok": True}


@router.post("/bens/importar")
def importar_bens(arquivo: UploadFile = File(...)) -> dict[str, Any]:
    conteudo = arquivo.file.read(tabela_service.MAX_BYTES_IMPORTACAO + 1)
    with sessao() as s:
        res = bens_service.importar(s, arquivo.filename or "", conteudo)
        s.commit()
    log.info("bens importados", extra={"criados": res.criados, "alterados": res.alterados, "avisos": len(res.avisos)})
    return {"criados": res.criados, "alterados": res.alterados, "avisos": res.avisos}
