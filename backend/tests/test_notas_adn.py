"""Notas já emitidas trazidas do Ambiente Nacional (ADN de produção) para a aba Emissões."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlmodel import select

from emissor.api.app import create_app
from emissor.db import Cliente, Emissao, SincronizacaoADN, agora, sessao
from emissor.nfse.client import SefinClient
from emissor.nfse.constants import NS_NFSE
from emissor.services import emissao as emissao_service
from emissor.services import eventos as eventos_service
from emissor.services import importacao_adn, notas_adn, webhooks

from .conftest import entrar_como_admin
from .test_api import _onboarding
from .test_eventos import _pedido_portal, evento_de
from .test_importacao_adn import CNPJ, AdnFalso, _nota


def _cancelamento(adn: AdnFalso, chave: str) -> None:
    ped = _pedido_portal(
        chave, "101101", {"xDesc": "Cancelamento de NFS-e", "cMotivo": "1", "xMotivo": "Cancelada pelo portal nacional"}
    )
    ped.find(f"{{{NS_NFSE}}}infPedReg/{{{NS_NFSE}}}tpAmb").text = "1"
    adn._doc("EVENTO", chave, evento_de(ped), "CANCELAMENTO")


@pytest.fixture
def adn():
    return AdnFalso()


@pytest.fixture
def api(adn, pfx_bytes, nfse_exemplo_bytes):
    fabrica = lambda amb, cert: SefinClient(amb, cert, transport=httpx.MockTransport(adn.handler))  # noqa: E731
    emissao_service.definir_worker(emissao_service.EmissionWorker(client_factory=fabrica, dormir=lambda s: None))
    eventos_service.definir_sincronizador(eventos_service.Sincronizador(client_factory=fabrica, dormir=lambda s: None))
    importacao_adn.definir_leitor(importacao_adn.Leitor(client_factory=fabrica, dormir=lambda s: None))
    imp = notas_adn.Importador(client_factory=fabrica, dormir=lambda s: None)
    notas_adn.definir_importador(imp)
    with TestClient(create_app(iniciar_worker=False)) as c:
        entrar_como_admin(c)
        _onboarding(c, pfx_bytes, nfse_exemplo_bytes)
        c.imp = imp
        yield c
    notas_adn.definir_importador(None)
    importacao_adn.definir_leitor(None)


def _trazer(api, **corpo) -> dict:
    r = api.post("/api/notas-adn", json=corpo)
    assert r.status_code == 200, r.text
    api.imp._thread.join(10)
    return api.get("/api/notas-adn").json()


def _liberar_intervalo() -> None:
    with sessao() as s:
        c = s.get(SincronizacaoADN, f"notas-{CNPJ}")
        c.iniciada_em = agora() - timedelta(minutes=5)
        s.add(c)
        s.commit()


def test_traz_as_notas_e_cadastra_os_clientes(api, adn, nfse_exemplo_bytes, monkeypatch):
    enviados = []
    monkeypatch.setattr(webhooks, "notificar_emissao", lambda *a, **k: enviados.append(a))
    base = nfse_exemplo_bytes.decode()
    for i in range(55):  # mais de uma página
        adn.nota(_nota(base, i, dias=i, tomador="11222333000181" if i % 2 else "52998224725"))
    cancelada = _nota(base, 100, dias=3, tomador="23456781000129")
    adn.nota(cancelada)
    _cancelamento(adn, cancelada[1])
    adn.nota(_nota(base, 101, dias=2, prestador="23456781000129"))  # recebida de um fornecedor

    dados = _trazer(api)
    assert dados["permitida"] is True
    est = dados["estado"]
    assert est["completa"] and not est["erro"] and not est["em_andamento"]
    assert (est["importadas"], est["ja_existentes"], est["recebidas"], est["canceladas"]) == (56, 0, 1, 1)
    assert est["clientes_novos"] == 2  # o tomador da nota de exemplo já foi cadastrado na configuração inicial
    assert dados["ultima_leitura"] and est["de"] < est["ate"] == agora().date().isoformat()

    with sessao() as s:
        assert len(s.exec(select(Emissao).where(Emissao.origem == "adn")).all()) == 56
        e = s.exec(select(Emissao).where(Emissao.chave_acesso == cancelada[1])).one()
        assert e.status == "cancelada" and e.ambiente == "1" and e.numero_nfse == "6" and e.criado_em == e.dh_emissao
        assert s.exec(select(Cliente).where(Cliente.documento == "23456781000129")).one().origem == "adn"
    assert not enviados  # notas trazidas não disparam webhooks

    # Aparecem na lista (filtradas pela data da nota) com XML, PDF e a marca de importada
    lista = api.get("/api/emissoes", params={"de": (agora() - timedelta(days=60)).date().isoformat()}).json()
    importadas = [i for i in lista["itens"] if i["importada"]]
    assert len(importadas) >= 50
    detalhe = api.get(f"/api/emissoes/{e.id}").json()
    assert detalhe["eventos"][0]["descricao"]
    assert api.get(f"/api/emissoes/{e.id}/xml").status_code == 200
    assert api.get(f"/api/emissoes/{e.id}/pdf").status_code == 200

    # A sincronização da situação não relê o que já foi aplicado
    with sessao() as s:
        assert s.get(SincronizacaoADN, f"1:{CNPJ}").ultimo_nsu == len(adn.docs)

    # Logo depois: espera o intervalo; depois, só o que chegou e nada repetido
    r = api.post("/api/notas-adn", json={})
    assert r.status_code == 409 and "2 minutos" in r.json()["mensagem"]
    _liberar_intervalo()
    adn.nota(_nota(base, 200, dias=0))
    antes = len(adn.pedidos)
    est = _trazer(api, cadastrar_clientes=False)["estado"]
    assert adn.pedidos[antes].url.path.endswith(f"/DFe/{len(adn.docs) - 1}")
    assert (est["importadas"], est["clientes_novos"]) == (1, 0)


def test_nao_duplica_nota_ja_no_sistema(api, adn, nfse_exemplo_bytes):
    base = nfse_exemplo_bytes.decode()
    nota = _nota(base, 7, dias=1)
    with sessao() as s:
        s.add(
            Emissao(
                ambiente="1",
                status="autorizada",
                tomador_documento="11222333000181",
                tomador_nome="CLIENTE",
                valor="490.00",
                descricao="emitida aqui",
                chave_acesso=nota[1],
            )
        )
        s.commit()
    adn.nota(nota)
    adn.nota(_nota(base, 8, dias=1))
    est = _trazer(api, cadastrar_clientes=False)["estado"]
    assert (est["importadas"], est["ja_existentes"]) == (1, 1)
    with sessao() as s:
        assert len(s.exec(select(Emissao).where(Emissao.chave_acesso == nota[1])).all()) == 1


def test_recusa_do_adn_guarda_onde_parou(api, adn, nfse_exemplo_bytes):
    adn.recusar = (
        400,
        {"StatusProcessamento": "REJEICAO", "Erros": [{"Codigo": "E2245", "Descricao": "Sem procuração"}]},
    )
    est = _trazer(api)["estado"]
    assert est["erro"] and "E2245" in str(est["erro"]) and not est["completa"]


def test_desligada_na_hospedagem(api, monkeypatch):
    monkeypatch.setenv("FLY_APP_NAME", "emp-x")
    assert api.get("/api/notas-adn").json()["permitida"] is False
    r = api.post("/api/notas-adn", json={})
    assert r.status_code == 409 and "não está disponível" in r.json()["mensagem"]
    monkeypatch.setenv("EMISSOR_IMPORTAR_NOTAS", "1")
    assert api.get("/api/notas-adn").json()["permitida"] is True
    monkeypatch.delenv("FLY_APP_NAME")
    monkeypatch.setenv("EMISSOR_IMPORTAR_NOTAS", "0")
    assert api.get("/api/notas-adn").json()["permitida"] is False


def test_uma_leitura_do_adn_por_vez(api, monkeypatch):
    monkeypatch.setattr(importacao_adn.Leitor, "em_andamento", lambda self: True)
    r = api.post("/api/notas-adn", json={})
    assert r.status_code == 409 and "tributações" in r.json()["mensagem"]
