"""Busca das notas já emitidas no Ambiente Nacional: tributações (configuração inicial e Configurações) e as
próprias notas para a aba Emissões."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from emissor import auth
from emissor.api.deps import AdminEmpresa
from emissor.api.serial import cliente_dict
from emissor.services import importacao_adn, notas_adn

router = APIRouter()


def _estado() -> dict[str, Any]:
    leitor = importacao_adn.leitor()
    resultado = leitor.resultado()  # antes do estado: conta as canceladas
    return {"estado": leitor.estado.as_dict(), "resultado": resultado, "ultima_leitura": leitor.ultima_leitura()}


@router.get("/importacao-adn")
def estado(_admin: AdminEmpresa) -> dict[str, Any]:
    return _estado()


class Iniciar(BaseModel):
    modo: Literal["completa", "novas"] = "completa"
    cnpj: str | None = None  # configuração inicial por procuração: o CNPJ da empresa ainda não está salvo


@router.post("/importacao-adn")
def iniciar(entrada: Iniciar, admin: AdminEmpresa) -> dict[str, Any]:
    try:
        importacao_adn.leitor().iniciar(entrada.modo, cnpj=entrada.cnpj)
    except importacao_adn.ImportacaoError as exc:
        raise HTTPException(409, exc.mensagem) from exc
    auth.auditar("notas_adn_lidas", "desde o início" if entrada.modo == "completa" else "só as novas", admin)
    return _estado()


@router.post("/importacao-adn/parar")
def parar(_admin: AdminEmpresa) -> dict[str, Any]:
    importacao_adn.leitor().parar()
    return _estado()


class GrupoEscolhido(BaseModel):
    chave: str
    nome: str | None = None


class Aplicar(BaseModel):
    grupos: list[GrupoEscolhido] = []
    padrao: str | None = None
    clientes: bool = True
    linhas: bool = True


@router.post("/importacao-adn/aplicar")
def aplicar(entrada: Aplicar, admin: AdminEmpresa) -> dict[str, Any]:
    try:
        res = importacao_adn.leitor().aplicar(
            [g.model_dump() for g in entrada.grupos], entrada.padrao, entrada.clientes, entrada.linhas
        )
    except importacao_adn.ImportacaoError as exc:
        raise HTTPException(400, {"mensagem": exc.mensagem, "detalhes": exc.detalhes}) from exc
    auth.auditar(
        "tributacoes_importadas",
        f"{res['tributacoes_criadas']} tributação(ões), {len(res['clientes'])} cliente(s), pelo Ambiente Nacional",
        admin,
    )
    res["clientes"] = [cliente_dict(c) for c in res["clientes"]]
    return res


# --- notas já emitidas para a aba Emissões ------------------------------------------------------------


def _estado_notas() -> dict[str, Any]:
    imp = notas_adn.importador()
    return {
        "permitida": notas_adn.permitida(),
        "estado": imp.estado.as_dict(),
        "ultima_leitura": imp.ultima_leitura(),
    }


@router.get("/notas-adn")
def estado_notas(_admin: AdminEmpresa) -> dict[str, Any]:
    return _estado_notas()


class TrazerNotas(BaseModel):
    cadastrar_clientes: bool = True


@router.post("/notas-adn")
def trazer_notas(entrada: TrazerNotas, admin: AdminEmpresa) -> dict[str, Any]:
    try:
        notas_adn.importador().iniciar(cadastrar_clientes=entrada.cadastrar_clientes)
    except notas_adn.ImportacaoNotasError as exc:
        raise HTTPException(409, exc.mensagem) from exc
    auth.auditar(
        "notas_adn_importadas",
        "com cadastro dos clientes" if entrada.cadastrar_clientes else "sem cadastrar clientes",
        admin,
    )
    return _estado_notas()


@router.post("/notas-adn/parar")
def parar_notas(_admin: AdminEmpresa) -> dict[str, Any]:
    notas_adn.importador().parar()
    return _estado_notas()
