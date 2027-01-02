"""Testes ponta a ponta contra a Sefin/ADN simulados (``sefin_simulada.py``), sem certificado real.

Passam pelo sistema inteiro como em produção (API → fila → montagem/assinatura da DPS → "Sefin" → XML/PDF →
eventos), trocando só a rede: todo ``SefinClient`` criado sem transporte fala com a simulação, que confere a DPS
no XSD oficial e a assinatura com o certificado da conexão, e devolve uma NFS-e montada a partir dela.
O último teste chama **todas** as rotas da API e falha se aparecer uma rota nova sem teste ou um erro 500.
"""

from __future__ import annotations

import io
import re
import zipfile
from collections.abc import Iterator

import httpx
import pytest
from fastapi.testclient import TestClient
from lxml import etree
from openpyxl import load_workbook
from sqlmodel import select

from emissor import auth, config
from emissor.api.app import create_app
from emissor.db import INDICES, Emissao, agora, sessao
from emissor.nfse.certificate import Certificado
from emissor.nfse.client import SefinClient, gzip_b64, ungzip_b64
from emissor.nfse.constants import NS_NFSE
from emissor.nfse.documentos import formatar_documento
from emissor.nfse.signer import verificar
from emissor.nfse.xml_reader import NFSeDoc
from emissor.nfse.xsd import validar_dps, validar_evento, validar_nfse
from emissor.services import clientes as clientes_service
from emissor.services import emissao as emissao_service
from emissor.services import eventos as eventos_service
from emissor.services import importacao_adn, notas_adn, parametros, regras_prefeitura, relatorio, variaveis

from .conftest import ADMIN_EMAIL, ADMIN_SENHA, CNPJ_PRESTADOR, SENHA_PFX, _gerar_pfx, entrar_como_admin
from .sefin_simulada import BRASILAPI_CLIENTE, SefinSimulada, brasilapi_simulada, conferir_assinatura_sefin

N = f"{{{NS_NFSE}}}"
CNPJ_SEFIN = "00394460005887"  # fictício: só assina as NFS-e e os eventos da simulação

TOMADOR_CNPJ = "11222333000181"
TOMADOR_CPF = "52998224725"


@pytest.fixture(scope="session")
def cert_sefin() -> Certificado:
    return Certificado(_gerar_pfx(CNPJ_SEFIN, "sefin"), "sefin")


@pytest.fixture
def sim(cert_sefin, monkeypatch) -> SefinSimulada:
    """Liga a simulação: todo ``SefinClient`` sem transporte (fila, verificar, testar conexão...) fala com ela."""
    s = SefinSimulada(cert_sefin)
    monkeypatch.setattr(parametros, "ATIVA", True)  # conferência na prefeitura pelo ADN simulado
    init_original = SefinClient.__init__

    def init(self, ambiente, certificado, *, transport=None, **kw):
        init_original(self, ambiente, certificado, transport=transport or s.transport(certificado), **kw)

    monkeypatch.setattr(SefinClient, "__init__", init)
    consultar_original = clientes_service.consultar_cnpj
    monkeypatch.setattr(
        clientes_service,
        "consultar_cnpj",
        lambda doc, http=None: consultar_original(
            doc, http or httpx.Client(transport=httpx.MockTransport(brasilapi_simulada))
        ),
    )
    cep_original = clientes_service.consultar_cep
    monkeypatch.setattr(
        clientes_service,
        "consultar_cep",
        lambda cep, http=None: cep_original(
            cep, http or httpx.Client(transport=httpx.MockTransport(brasilapi_simulada))
        ),
    )
    clientes_service._CACHE_CEP.clear()
    return s


class ClienteRegistrado(TestClient):
    """TestClient que anota cada rota chamada (``MÉTODO /caminho/{param}``) e falha em qualquer erro 500."""

    def __init__(self, *a, rotas: dict[tuple[str, re.Pattern], str], chamadas: set[str], **kw):
        super().__init__(*a, **kw)
        self._rotas = rotas
        self._chamadas = chamadas

    def request(self, method, url, *a, **kw):  # type: ignore[override]
        resp = super().request(method, url, *a, **kw)
        caminho = httpx.URL(str(url)).path
        for (metodo, padrao), modelo in self._rotas.items():
            if metodo == method.upper() and padrao.fullmatch(caminho):
                self._chamadas.add(f"{metodo} {modelo}")
                break
        assert resp.status_code < 500, f"{method} {url} → {resp.status_code}: {resp.text[:500]}"
        return resp


def _rotas_da_api(app) -> dict[tuple[str, re.Pattern], str]:
    rotas = {}
    for caminho, metodos in app.openapi()["paths"].items():
        if not caminho.startswith("/api/"):
            continue
        padrao = re.compile(re.sub(r"\{[^/]+\}", "[^/]+", caminho))
        for metodo in metodos:
            rotas[(metodo.upper(), padrao)] = caminho
    # Rotas fixas antes das com parâmetro (ex.: /clientes/importar-xmls antes de /clientes/{documento}).
    return dict(sorted(rotas.items(), key=lambda kv: kv[1].count("{")))


@pytest.fixture
def chamadas() -> set[str]:
    return set()


@pytest.fixture
def api(sim, chamadas) -> Iterator[ClienteRegistrado]:
    w = emissao_service.EmissionWorker(dormir=lambda s: None)  # fábrica padrão = SefinClient (simulado)
    emissao_service.definir_worker(w)
    eventos_service.definir_sincronizador(eventos_service.Sincronizador(dormir=lambda s: None))
    app = create_app(iniciar_worker=False)
    with ClienteRegistrado(app, rotas=_rotas_da_api(app), chamadas=chamadas) as c:
        c.worker = w
        c.app_rotas = _rotas_da_api(app)
        entrar_como_admin(c)
        yield c


# --- ajudantes --------------------------------------------------------------------------------------------


def _onboarding(api, pfx_bytes, nfse_exemplo_bytes) -> dict:
    r = api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX})
    assert r.status_code == 200, r.text
    assert api.get("/api/onboarding/padroes").status_code == 200
    dados = api.post("/api/onboarding/xmls", files=[("arquivos", ("n.xml", nfse_exemplo_bytes))]).json()
    r = api.post(
        "/api/onboarding/concluir",
        json={"fiscal": dados["fiscal"], "ambiente": "2", "serie": 1, "linhas": dados["linhas_sugeridas"]},
    )
    assert r.status_code == 200 and r.json()["pronto_para_emitir"], r.text
    return dados


def _linhas(api, linhas: list[dict], aba_id: int | None = None) -> list[int]:
    params = {"aba_id": aba_id} if aba_id else {}
    r = api.put("/api/tabela", params=params, json={"linhas": linhas})
    assert r.status_code == 200, r.text
    return [ln["id"] for ln in r.json()["linhas"]]


def _emitir(api, linha_ids: list[int]) -> dict:
    r = api.post("/api/lotes", json={"linha_ids": linha_ids})
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    return api.get(f"/api/lotes/{r.json()['id']}").json()


def _conferir_nota(api, sim: SefinSimulada, emissao: dict, *, documento: str, valor: str) -> NFSeDoc:
    """A nota guardada é a NFS-e que a Sefin devolveu, válida no XSD, e corresponde ao que foi pedido."""
    assert emissao["status"] == "autorizada", emissao.get("erro")
    xml = api.get(f"/api/emissoes/{emissao['id']}/xml").content
    nota = sim.notas[emissao["chave_acesso"]]
    assert xml == nota.xml
    assert validar_nfse(xml) == []
    conferir_assinatura_sefin(xml, sim.cert_sefin)
    doc = NFSeDoc.from_bytes(xml)
    dps = etree.fromstring(xml).find(f"{N}infNFSe/{N}DPS")
    assert validar_dps(dps) == []
    # A DPS embutida continua com a assinatura do prestador (a mesma conferida pela simulação ao receber).
    assert verificar(etree.tostring(dps), nota.cert_prestador_pem)
    assert doc.chave == emissao["chave_acesso"]
    assert (doc.dps("toma/CNPJ") or doc.dps("toma/CPF")) == documento
    assert doc.dps("valores/vServPrest/vServ") == valor
    assert doc.dps("prest/CNPJ") == CNPJ_PRESTADOR
    pdf = api.get(f"/api/emissoes/{emissao['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    return doc


# --- várias empresas e procuração -------------------------------------------------------------------------

CNPJ_ESCRITORIO = "33444555000181"  # procurador (escritório de contabilidade)
CNPJ_FILIAL = "11444777000242"  # empresa 2: com o A1 dela
CNPJ_PROCURACAO = "77555444000118"  # empresa 3: emitida com o certificado do escritório
CNPJ_OUTRA = "11444777000323"  # empresa adicionada e descartada antes da configuração
CNPJ_OUTRA = "11444777000323"  # empresa 3: emitida com o certificado do escritório


def _como(api, empresa_id: int):
    """Cabeçalho da empresa em cada chamada (como o navegador faz)."""

    class _Com:
        def __getattr__(self, metodo):
            def chamar(url, **kw):
                kw["headers"] = {**kw.get("headers", {}), "X-Empresa": str(empresa_id)}
                return getattr(api, metodo)(url, **kw)

            return chamar

    return _Com()


def _nova_empresa(api, pfx: bytes, cnpj: str | None = None) -> dict:
    cert = api.post("/api/certificados", files={"arquivo": ("c.pfx", pfx)}, data={"senha": SENHA_PFX})
    assert cert.status_code == 200, cert.text
    r = api.post("/api/empresas", json={"certificado_id": cert.json()["id"], "cnpj": cnpj})
    assert r.status_code == 200, r.text
    emp = r.json()
    fiscal = {**api.get("/api/config", headers={"X-Empresa": "1"}).json()["fiscal"], "cnpj": emp["cnpj"]}
    e = _como(api, emp["id"])
    assert e.get("/api/status").json()["onboarding_concluido"] is False
    r = e.post("/api/onboarding/concluir", json={"fiscal": fiscal, "ambiente": "2", "serie": 1, "linhas": []})
    assert r.status_code == 200 and r.json()["pronto_para_emitir"], r.text
    return emp


def _emitir_na(api, empresa_id: int, documento: str, valor: str) -> dict:
    e = _como(api, empresa_id)
    r = e.put(
        "/api/tabela",
        json={"linhas": [{"nome": "Cliente", "documento": documento, "valor": valor, "descricao": "Serviço"}]},
    )
    assert r.status_code == 200, r.text
    lote = e.post("/api/lotes", json={"linha_ids": [r.json()["linhas"][0]["id"]]})
    assert lote.status_code == 200, lote.text
    api.worker.processar_lote(lote.json()["id"])
    return e.get(f"/api/lotes/{lote.json()['id']}").json()["emissoes"][0]


def _fluxo_api_v1(api, sim) -> None:
    """API de integração: tokens, notas, lotes, referência externa, cancelamento, clientes e webhooks."""
    import hashlib
    import hmac
    import json as json_

    from emissor.api import docs_v1
    from emissor.services import webhooks

    recebidos: list[httpx.Request] = []

    def mesmas_chaves(resposta: dict, exemplo: dict) -> None:
        """Os exemplos de /api/v1/docs têm de ter as mesmas chaves das respostas de verdade."""
        assert set(resposta) == set(exemplo), (sorted(set(resposta) ^ set(exemplo)), resposta)

    def destino(req: httpx.Request) -> httpx.Response:
        recebidos.append(req)
        return httpx.Response(204)

    webhooks.definir_entregador(webhooks.Entregador(transport=httpx.MockTransport(destino)))

    def ok(r: httpx.Response, status: int = 200) -> httpx.Response:
        assert r.status_code == status, f"{r.request.method} {r.request.url} → {r.status_code}: {r.text[:500]}"
        return r

    info = ok(api.get("/api/integracoes")).json()
    todos = [e["id"] for e in info["escopos"]]
    token = ok(api.post("/api/integracoes/tokens", json={"nome": "ERP", "escopos": todos, "ambiente": "homologacao"}))
    token = token.json()["token"]
    assert token.startswith("emp_") and token not in str(ok(api.get("/api/integracoes")).json())
    h = {"Authorization": f"Bearer {token}"}

    # O cookie da tela não abre a API, e o token não abre a tela.
    ok(api.get("/api/v1/empresa"), 401)
    ok(api.get("/api/v1/empresa", headers={"Authorization": "Bearer emp_x_y"}), 401)
    with TestClient(api.app) as anonimo:
        assert anonimo.get("/api/status", headers=h).status_code == 401
        assert anonimo.get("/api/v1/openapi.json").status_code == 200
        assert anonimo.get("/api/v1/docs").status_code == 200
        doc = anonimo.get("/api/v1/openapi.json").json()
    for caminho, ops in doc["paths"].items():
        for metodo, op in ops.items():
            sucesso = next(v for k, v in op["responses"].items() if k.startswith("2"))
            tipos = sucesso.get("content", {})
            assert op.get("description") or caminho.endswith(("/xml", "/pdf")) or metodo == "get", (metodo, caminho)
            assert any("example" in t or "examples" in t for t in tipos.values()) or caminho.endswith(
                ("/xml", "/pdf")
            ), f"{metodo} {caminho} sem exemplo de resposta"
            if "requestBody" in op:
                assert "examples" in op["requestBody"]["content"]["application/json"], f"{metodo} {caminho}"
    assert set(doc["webhooks"]) == set(webhooks.EVENTOS)
    exemplo = doc["paths"]["/api/v1/notas"]["post"]["responses"]["202"]["content"]["application/json"]["example"]
    assert exemplo["numero_nfse"] is None  # o FastAPI tira as chaves None; docs_v1.ajustar põe de volta
    assert "HTTPValidationError" not in str(doc)

    emp = ok(api.get("/api/v1/empresa", headers=h)).json()
    assert emp["pronta_para_emitir"] is True and emp["ambiente_token"] == "homologacao", emp
    mesmas_chaves(emp, docs_v1.EMPRESA)
    ok(api.get("/api/v1/tributacoes", headers=h))

    wh = ok(
        api.post(
            "/api/integracoes/webhooks",
            json={
                "url": "https://exemplo.com.br/nfse",
                "eventos": ["nota.autorizada", "lote.concluido"],
                "ambiente": "homologacao",
            },
        )
    ).json()
    segredo = wh["segredo"]
    assert ok(api.post(f"/api/integracoes/webhooks/{wh['id']}/testar")).json()["ok"] is True
    recebidos.clear()

    nota = {"documento": TOMADOR_CPF, "nome": "P", "valor": "7,50", "descricao": "Cobrança {mes}"}
    v = ok(api.post("/api/v1/notas/validar", json=nota, headers=h)).json()
    assert v["pode_emitir"] is True, v
    mesmas_chaves(v, docs_v1.VALIDACAO_OK)
    criada = ok(api.post("/api/v1/notas", json=nota | {"referencia_externa": "cob_1"}, headers=h), 202).json()
    assert criada["status"] == "pendente" and criada["repetida"] is False
    mesmas_chaves(criada, docs_v1.NOTA_PENDENTE | {"repetida": False})
    repetida = ok(api.post("/api/v1/notas", json=nota, headers=h | {"Idempotency-Key": "cob_1"})).json()
    assert repetida["id"] == criada["id"] and repetida["repetida"] is True
    api.worker.processar_lote(criada["lote_id"])
    n = ok(api.get(f"/api/v1/notas/{criada['id']}", headers=h)).json()
    assert n["status"] == "autorizada" and n["numero_nfse"] and n["origem"].startswith("api:"), n
    mesmas_chaves(n, docs_v1.NOTA_AUTORIZADA)
    ok(api.get(f"/api/v1/notas/{n['id']}/xml", headers=h))
    assert ok(api.get(f"/api/v1/notas/{n['id']}/pdf", headers=h)).content.startswith(b"%PDF")
    lista = ok(api.get("/api/v1/notas", params={"referencia_externa": "cob_1"}, headers=h)).json()
    assert [i["id"] for i in lista["itens"]] == [n["id"]]
    mesmas_chaves(lista, {"itens": [], "total": 0, "pagina": 1, "por_pagina": 50})

    lote = ok(
        api.post(
            "/api/v1/lotes",
            json={"notas": [nota | {"referencia_externa": "cob_2"}, nota | {"referencia_externa": "cob_3"}]},
            headers=h,
        ),
        202,
    ).json()
    mesmas_chaves(lote, docs_v1.LOTE)
    ok(api.post("/api/v1/lotes", json={"notas": [nota | {"referencia_externa": "cob_2"}]}, headers=h), 409)
    api.worker.processar_lote(lote["id"])
    assert ok(api.get(f"/api/v1/lotes/{lote['id']}", headers=h)).json()["contagem"] == {"autorizada": 2}

    # Webhooks: uma nota.autorizada por nota e um lote.concluido por lote, assinados com o segredo.
    webhooks.entregador().processar_pendentes()
    eventos = sorted(r.headers["X-Emissor-Evento"] for r in recebidos)
    assert eventos == ["lote.concluido"] * 2 + ["nota.autorizada"] * 3, eventos
    for r in recebidos:
        t, v1 = (p.split("=", 1)[1] for p in r.headers["X-Emissor-Assinatura"].split(","))
        esperado = hmac.new(segredo.encode(), f"{t}.{r.content.decode()}".encode(), hashlib.sha256).hexdigest()
        assert hmac.compare_digest(v1, esperado)
        assert json_.loads(r.content)["id"] == r.headers["X-Emissor-Entrega"]
        mesmas_chaves(json_.loads(r.content), docs_v1.EVENTO_WEBHOOK)
        corpo = json_.loads(r.content)
        if corpo["evento"] == "nota.autorizada":
            assert (corpo["dados"]["origem_tipo"], corpo["dados"]["aba"]) == ("api", None), corpo["dados"]
    entregas = ok(api.get(f"/api/integracoes/webhooks/{wh['id']}/entregas")).json()
    assert {e["status"] for e in entregas} == {"entregue"}
    ok(api.post(f"/api/integracoes/entregas/{entregas[0]['id']}/reenviar"))
    ok(api.put(f"/api/integracoes/webhooks/{wh['id']}", json={"ativo": False}))
    ok(api.delete(f"/api/integracoes/webhooks/{wh['id']}"))

    c = ok(
        api.post(
            f"/api/v1/notas/{n['id']}/cancelamento",
            json={"c_motivo": "2", "x_motivo": "Serviço não prestado"},
            headers=h,
        )
    ).json()
    assert c["status"] == "cancelada"
    mesmas_chaves(c, docs_v1.NOTA_AUTORIZADA | {"aviso": None})
    ok(api.put(f"/api/v1/clientes/{TOMADOR_CPF}", json={"nome": "Pessoa Teste"}, headers=h))
    cli = ok(api.get(f"/api/v1/clientes/{TOMADOR_CPF}", headers=h)).json()
    assert cli["nome"] == "Pessoa Teste"
    mesmas_chaves(cli, docs_v1.CLIENTE)
    w = ok(
        api.post(
            "/api/v1/webhooks", json={"url": "https://exemplo.com.br/x", "eventos": ["nota.cancelada"]}, headers=h
        ),
        201,
    ).json()
    mesmas_chaves(w, docs_v1.WEBHOOK | {"segredo": ""})
    assert [x["id"] for x in ok(api.get("/api/v1/webhooks", headers=h)).json()] == [w["id"]]
    ok(api.delete(f"/api/v1/webhooks/{w['id']}", headers=h))

    # Token de produção numa empresa em homologação não emite; sem a permissão, 403.
    prod = ok(
        api.post("/api/integracoes/tokens", json={"nome": "Prod", "escopos": ["notas:emitir"], "ambiente": "producao"})
    ).json()
    hp = {"Authorization": f"Bearer {prod['token']}"}
    assert ok(api.post("/api/v1/notas", json=nota, headers=hp), 409).json()["ambiente_token"] == "producao"
    ok(api.get("/api/v1/notas", headers=hp), 403)
    ok(api.delete(f"/api/integracoes/tokens/{prod['id']}"))
    ok(api.delete(f"/api/integracoes/tokens/{prod['id']}?excluir=true"))
    assert prod["id"] not in [t["id"] for t in ok(api.get("/api/integracoes")).json()["tokens"]]
    ok(api.delete(f"/api/integracoes/tokens/{prod['id']}?excluir=true"), 404)
    ok(api.get("/api/v1/empresa", headers=hp), 401)
    webhooks.definir_entregador(None)


def _fluxo_asaas(api, sim) -> None:
    """Conector do Asaas: pagamento recebido vira nota, aviso repetido não duplica, estorno e erros ficam registrados."""
    import json as json_

    from emissor.services import conectores

    pedidos: list[httpx.Request] = []

    def asaas(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        if req.headers.get("access_token") != "$aact_hmlg_chave-teste":
            return httpx.Response(401, json={"errors": [{"code": "invalid_access_token", "description": "x"}]})
        if req.url.path == "/v3/customers":
            return httpx.Response(200, json={"object": "list", "data": []})
        if req.url.path == "/v3/customers/cus_1":
            return httpx.Response(
                200,
                json={
                    "object": "customer",
                    "id": "cus_1",
                    "name": "Cliente Asaas Ltda",
                    "cpfCnpj": TOMADOR_CNPJ,
                    "email": "financeiro@exemplo.com.br",
                    "address": "Rua das Flores",
                    "addressNumber": "100",
                    "province": "Centro",
                    "postalCode": "89000000",
                    "cityName": "Itajaí",
                    "state": "SC",
                    "campoNovo": "ignorado",
                },
            )
        if req.url.path == "/v3/customers/cus_sem_doc":
            return httpx.Response(200, json={"id": "cus_sem_doc", "name": "Sem Documento", "cpfCnpj": None})
        return httpx.Response(404, json={"errors": []})

    conectores.definir_transporte(httpx.MockTransport(asaas))

    def ok(r: httpx.Response, status: int = 200) -> httpx.Response:
        assert r.status_code == status, f"{r.request.method} {r.request.url} → {r.status_code}: {r.text[:500]}"
        return r

    base = {"ambiente": "homologacao", "descricao": "Mensalidade {mes}: {cobranca}"}
    ok(api.post("/api/integracoes/conectores", json=base | {"chave": "$aact_hmlg_errada"}), 400)
    ok(api.post("/api/integracoes/conectores", json=base | {"chave": "$aact_hmlg_x", "ambiente": "producao"}), 400)
    con = ok(api.post("/api/integracoes/conectores", json=base | {"chave": "$aact_hmlg_chave-teste"})).json()
    assert con["ambiente_origem"] == "sandbox" and con["caminho"].startswith("/api/v1/entrada/asaas/")
    token = con["token"]
    assert token not in str(ok(api.get("/api/integracoes")).json())

    def aviso(evento: str, evt: str, pagamento: str = "pay_1", cliente: str = "cus_1", valor=150.5, tok=token):
        corpo = {
            "id": evt,
            "event": evento,
            "dateCreated": "2026-11-15 10:00:00",
            "payment": {
                "object": "payment",
                "id": pagamento,
                "customer": cliente,
                "value": valor,
                "description": "Plano {mensal}",
                "billingType": "PIX",
                "status": "RECEIVED",
            },
        }
        with TestClient(api.app) as fora:  # o Asaas não tem o cookie da tela
            return fora.post(con["caminho"], content=json_.dumps(corpo), headers={"asaas-access-token": tok})

    assert aviso("PAYMENT_RECEIVED", "evt_1", tok="errado").status_code == 401
    assert aviso("PAYMENT_RECEIVED", "evt_1").json() == {"ok": True, "repetido": False}
    assert aviso("PAYMENT_RECEIVED", "evt_1").json()["repetido"] is True  # o Asaas entrega mais de uma vez
    aviso("PAYMENT_CONFIRMED", "evt_2", pagamento="pay_2")  # gatilho "recebido": confirmado não emite
    aviso("PAYMENT_REFUNDED", "evt_3")
    aviso("PAYMENT_RECEIVED", "evt_4", pagamento="pay_4", cliente="cus_sem_doc")
    assert conectores.processador().processar_pendentes() == 4

    evs = {e["id"].split(":", 1)[1]: e for e in ok(api.get(f"/api/integracoes/conectores/{con['id']}/eventos")).json()}
    assert evs["evt_1"]["status"] == "emitida", evs
    assert evs["evt_2"]["status"] == "ignorado" and evs["evt_3"]["status"] == "ignorado"
    assert "Estorno" in evs["evt_3"]["mensagem"]
    assert evs["evt_4"]["status"] == "erro" and "CPF/CNPJ" in evs["evt_4"]["mensagem"]
    nota = ok(api.get(f"/api/emissoes/{evs['evt_1']['emissao_id']}")).json()
    assert nota["valor"] in ("150.50", "150,50", 150.5), nota
    assert "(mensal)" in nota["descricao"] and nota["tomador_documento"] == TOMADOR_CNPJ, nota
    cli = ok(api.get(f"/api/clientes/{TOMADOR_CNPJ}")).json()
    assert cli["c_mun"] and cli["logradouro"], cli

    # Outro evento da mesma cobrança (ex.: confirmado e depois recebido) não faz outra nota.
    ok(api.put(f"/api/integracoes/conectores/{con['id']}", json={"gatilho": "confirmado"}))
    aviso("PAYMENT_CONFIRMED", "evt_5")
    conectores.processador().processar_pendentes()
    evs = {e["id"].split(":", 1)[1]: e for e in ok(api.get(f"/api/integracoes/conectores/{con['id']}/eventos")).json()}
    assert evs["evt_5"]["status"] == "repetida" and evs["evt_5"]["emissao_id"] == evs["evt_1"]["emissao_id"]

    # Reprocessar o aviso que ficou com erro, depois de completar o cliente.
    ok(api.post(f"/api/integracoes/eventos-entrada/{evs['evt_4']['id']}/reprocessar"))
    ok(api.post(f"/api/integracoes/eventos-entrada/{evs['evt_1']['id']}/reprocessar"), 400)
    novo = ok(api.post(f"/api/integracoes/conectores/{con['id']}/token")).json()["token"]
    assert aviso("PAYMENT_RECEIVED", "evt_6", tok=token).status_code == 401
    assert aviso("PAYMENT_RECEIVED", "evt_6", tok=novo).status_code == 200
    ok(api.delete(f"/api/integracoes/conectores/{con['id']}"))
    with TestClient(api.app) as fora:
        assert fora.post(con["caminho"], content=b"{}", headers={"asaas-access-token": novo}).status_code == 404
    conectores.definir_transporte(None)


def _fluxo_stripe(api, sim) -> None:
    """Conector da Stripe: webhook criado na Stripe, assinatura conferida, fatura paga e Checkout viram nota."""
    import hashlib
    import hmac
    import json as json_
    import os
    import time as time_
    from urllib.parse import parse_qs

    from emissor.services import conectores

    pedidos: list[httpx.Request] = []

    def stripe(req: httpx.Request) -> httpx.Response:
        pedidos.append(req)
        if req.headers.get("authorization") != "Bearer rk_test_chave-teste":
            return httpx.Response(401, json={"error": {"type": "invalid_request_error", "message": "Invalid API Key"}})
        caminho = req.url.path
        if req.method == "GET" and caminho == "/v1/customers":
            return httpx.Response(200, json={"object": "list", "data": []})
        if req.method == "POST" and caminho == "/v1/webhook_endpoints":
            return httpx.Response(200, json={"id": "we_1", "object": "webhook_endpoint", "secret": "whsec_automatico"})
        if req.method == "DELETE" and caminho.startswith("/v1/webhook_endpoints/"):
            return httpx.Response(200, json={"id": caminho.rsplit("/", 1)[1], "deleted": True})
        if caminho == "/v1/customers/cus_2":
            return httpx.Response(
                200,
                json={"id": "cus_2", "name": "Maria Teste", "metadata": {"cpf_cnpj": "529.982.247-25"}, "tax_ids": {}},
            )
        if caminho == "/v1/checkout/sessions/cs_1/line_items":
            return httpx.Response(200, json={"object": "list", "data": [{"description": "Consultoria {extra}"}]})
        return httpx.Response(404, json={"error": {"message": "No such object"}})

    conectores.definir_transporte(httpx.MockTransport(stripe))

    def ok(r: httpx.Response, status: int = 200) -> httpx.Response:
        assert r.status_code == status, f"{r.request.method} {r.request.url} → {r.status_code}: {r.text[:500]}"
        return r

    base = {"tipo": "stripe", "ambiente": "homologacao", "descricao": "{cobranca}"}
    antes = os.environ.get("EMISSOR_URL_PUBLICA")
    os.environ.pop("EMISSOR_URL_PUBLICA", None)
    try:
        pendente = ok(
            api.post("/api/integracoes/conectores", json=base | {"chave": "rk_test_chave-teste", "nome": "Sem https"})
        ).json()
        assert pendente["segredo_pendente"] is True and pendente["webhook_criado"] is False
        ok(api.post("/api/integracoes/conectores", json=base | {"chave": "rk_live_x", "ambiente": "producao"}), 400)
        ok(api.post("/api/integracoes/conectores", json=base | {"chave": "rk_test_x", "ambiente": "producao"}), 400)
        manual = ok(
            api.post(
                "/api/integracoes/conectores",
                json=base | {"chave": "rk_test_chave-teste", "segredo_webhook": "whsec_manual", "nome": "Manual"},
            )
        ).json()
        assert manual["token"] is None and manual["webhook_criado"] is False and manual["segredo_pendente"] is False
        ok(api.delete(f"/api/integracoes/conectores/{pendente['id']}"))
        os.environ["EMISSOR_URL_PUBLICA"] = "https://empresa.exemplo.com.br"
        assert ok(api.get("/api/integracoes")).json()["stripe_cria_webhook"] is True
        con = ok(api.post("/api/integracoes/conectores", json=base | {"chave": "rk_test_chave-teste"})).json()
    finally:
        os.environ.pop("EMISSOR_URL_PUBLICA", None)
        if antes is not None:
            os.environ["EMISSOR_URL_PUBLICA"] = antes
    assert con["webhook_criado"] is True and con["ambiente_origem"] == "teste" and con["gatilho"] == "pago"
    criado = next(p for p in pedidos if p.method == "POST" and p.url.path == "/v1/webhook_endpoints")
    form = parse_qs(criado.content.decode())
    assert form["url"] == ["https://empresa.exemplo.com.br" + con["caminho"]]
    assert set(form["enabled_events[]"]) == set(conectores.EVENTOS_STRIPE)
    ok(api.post(f"/api/integracoes/conectores/{con['id']}/token"), 400)  # a Stripe não usa token

    def aviso(tipo: str, evt: str, obj: dict, *, livemode=False, segredo="whsec_automatico", t=None):
        corpo = json_.dumps(
            {"id": evt, "object": "event", "type": tipo, "livemode": livemode, "data": {"object": obj}}
        ).encode()
        t = int(t or time_.time())
        v1 = hmac.new(segredo.encode(), f"{t}.".encode() + corpo, hashlib.sha256).hexdigest()
        with TestClient(api.app) as fora:
            return fora.post(con["caminho"], content=corpo, headers={"Stripe-Signature": f"t={t},v1={v1}"})

    fatura = {
        "object": "invoice",
        "id": "in_1",
        "number": "ABC-0001",
        "amount_paid": 15050,
        "currency": "brl",
        "customer": "cus_1",
        "customer_name": "Cliente Stripe Ltda",
        "customer_email": "financeiro@exemplo.com.br",
        "customer_address": {
            "line1": "Rua das Flores, 100",
            "line2": "Sala 2",
            "city": "Itajaí",
            "state": "SC",
            "postal_code": "89000-000",
            "country": "BR",
        },
        "customer_tax_ids": [{"type": "br_cnpj", "value": TOMADOR_CNPJ}],
        "lines": {"data": [{"description": "Plano Pro (nov/2026)"}]},
    }
    assert aviso("invoice.paid", "evt_1", fatura, segredo="whsec_errado").status_code == 400
    assert aviso("invoice.paid", "evt_1", fatura, t=time_.time() - 3600).status_code == 400  # assinatura velha
    assert aviso("invoice.paid", "evt_1", fatura).json() == {"ok": True, "repetido": False}
    assert aviso("invoice.paid", "evt_1", fatura).json()["repetido"] is True
    aviso("invoice.paid", "evt_2", fatura | {"id": "in_0", "amount_paid": 0})
    aviso("invoice.paid", "evt_3", fatura | {"id": "in_real"}, livemode=True)
    aviso("invoice.paid", "evt_4", fatura | {"id": "in_usd", "currency": "usd"})
    sessao_base = {
        "object": "checkout.session",
        "id": "cs_1",
        "mode": "payment",
        "payment_status": "paid",
        "amount_total": 9900,
        "currency": "brl",
        "customer": "cus_2",
        "invoice": None,
        "customer_details": {"name": None, "email": "maria@exemplo.com.br", "address": None, "tax_ids": []},
    }
    aviso("checkout.session.completed", "evt_5", sessao_base)
    aviso("checkout.session.completed", "evt_6", sessao_base | {"id": "cs_sub", "mode": "subscription"})
    aviso("checkout.session.completed", "evt_7", sessao_base | {"id": "cs_boleto", "payment_status": "unpaid"})
    assert conectores.processador().processar_pendentes() == 7

    evs = {e["id"].split(":", 1)[1]: e for e in ok(api.get(f"/api/integracoes/conectores/{con['id']}/eventos")).json()}
    assert evs["evt_1"]["status"] == "emitida", evs["evt_1"]["mensagem"]
    assert evs["evt_5"]["status"] == "emitida", evs["evt_5"]["mensagem"]
    assert evs["evt_2"]["status"] == "ignorado" and evs["evt_3"]["status"] == "ignorado", evs
    assert evs["evt_4"]["status"] == "erro" and "USD" in evs["evt_4"]["mensagem"], evs
    assert evs["evt_6"]["status"] == "ignorado" and evs["evt_7"]["status"] == "ignorado", evs
    nota = ok(api.get(f"/api/emissoes/{evs['evt_1']['emissao_id']}")).json()
    assert nota["valor"] in ("150.50", "150,50", 150.5) and "Plano Pro" in nota["descricao"], nota
    assert nota["tomador_documento"] == TOMADOR_CNPJ, nota
    nota = ok(api.get(f"/api/emissoes/{evs['evt_5']['emissao_id']}")).json()
    assert nota["tomador_documento"] == "52998224725" and "(extra)" in nota["descricao"], nota
    cli = ok(api.get("/api/clientes/52998224725")).json()
    assert cli["nome"] in ("Maria Teste", "Pessoa Teste") and cli["email"], cli  # cadastro já existente prevalece

    endereco = conectores._endereco_stripe(fatura["customer_address"])
    assert endereco["logradouro"] == "Rua das Flores" and endereco["numero"] == "100"
    assert endereco["complemento"] == "Sala 2" and endereco["cep"] == "89000000" and endereco["c_mun"]

    ok(api.put(f"/api/integracoes/conectores/{con['id']}", json={"segredo_webhook": "whsec_novo"}))
    assert aviso("invoice.paid", "evt_8", fatura, segredo="whsec_novo").status_code == 200
    ok(api.delete(f"/api/integracoes/conectores/{con['id']}"))
    assert any(p.method == "DELETE" and p.url.path == "/v1/webhook_endpoints/we_1" for p in pedidos)
    ok(api.delete(f"/api/integracoes/conectores/{manual['id']}"))
    assert sum(p.method == "DELETE" for p in pedidos) == 1  # o endpoint manual é do administrador
    conectores.definir_transporte(None)


def _pesquisa_em_varias_empresas(um, filial, procurada, nf, np_) -> None:
    """Filtros avançados com o seletor de empresas: lista, planilha e ZIP das notas de várias empresas."""

    def ok(r, status=200):
        assert r.status_code == status, f"{r.request.method} {r.request.url} → {r.status_code}: {r.text[:500]}"
        return r

    todas = f"1,{filial['id']},{procurada['id']}"
    r = ok(um.get("/api/emissoes", params={"empresas": todas})).json()
    por_id = {i["id"]: i for i in r["itens"]}
    assert {nf["id"], np_["id"]} <= set(por_id)
    assert por_id[nf["id"]]["empresa_id"] == filial["id"] and por_id[np_["id"]]["empresa_id"] == procurada["id"]
    assert sorted(r["empresas"]) == sorted(int(x) for x in todas.split(","))
    # Só a empresa aberta: igual a não mandar o parâmetro.
    assert ok(um.get("/api/emissoes", params={"empresas": "1"})).json()["empresas"] == []
    # Filtros avançados valem junto com as empresas.
    r = ok(um.get("/api/emissoes", params={"empresas": todas, "valor_min": "150", "tomador": TOMADOR_CNPJ[:8]})).json()
    ids = {i["id"] for i in r["itens"]}
    assert np_["id"] in ids and nf["id"] not in ids
    assert all(float(i["valor"]) >= 150 and i["tomador_documento"].startswith(TOMADOR_CNPJ[:8]) for i in r["itens"])
    r = ok(um.get("/api/emissoes", params={"empresas": todas, "chave": nf["chave_acesso"]})).json()
    assert [i["id"] for i in r["itens"]] == [nf["id"]]
    r = ok(um.get("/api/emissoes", params={"empresas": todas, "numero_de": nf["numero_nfse"], "valor_max": "150"}))
    assert nf["id"] in {i["id"] for i in r.json()["itens"]}
    assert all(i["numero_nfse"] == nf["numero_nfse"] for i in r.json()["itens"])
    r = ok(um.get("/api/emissoes", params={"empresas": todas, "numero_de": "0", "numero_ate": "0"})).json()
    assert r["total"] == 0
    assert um.get("/api/emissoes", params={"empresas": "1,abc"}).status_code == 400
    with sessao() as s:
        indices = {r[1] for r in s.connection().exec_driver_sql("PRAGMA index_list('emissao')")}
    assert set(INDICES) <= indices
    # ZIP: uma pasta por empresa (pelos filtros e pelas marcadas).
    nomes = zipfile.ZipFile(io.BytesIO(ok(um.get("/api/emissoes/zip", params={"empresas": todas})).content)).namelist()
    assert any(n.startswith(f"{CNPJ_FILIAL} - ") and "/xml/" in n for n in nomes), nomes
    assert any(n.startswith(f"{CNPJ_PROCURACAO}") and n.endswith(".pdf") for n in nomes), nomes
    marcadas = ok(
        um.post(
            "/api/emissoes/zip", json={"ids": [nf["id"], np_["id"]], "conteudo": "xml", "empresas": todas.split(",")}
        )
    )
    assert len(zipfile.ZipFile(io.BytesIO(marcadas.content)).namelist()) == 2
    # Sem as empresas, as notas das outras não entram.
    assert um.post("/api/emissoes/zip", json={"ids": [nf["id"]]}).status_code == 400
    # Planilha com a empresa de cada nota no fim.
    wb = load_workbook(io.BytesIO(ok(um.get("/api/emissoes/relatorio", params={"empresas": todas})).content))
    linhas = list(wb.active.iter_rows(values_only=True))
    assert linhas[0][-2:] == ("Empresa", "CNPJ da empresa")
    assert {ln[-1] for ln in linhas[1:]} >= {formatar_documento(CNPJ_FILIAL), formatar_documento(CNPJ_PROCURACAO)}
    sel = ok(
        um.post("/api/emissoes/relatorio", json={"ids": [nf["id"]], "formato": "csv", "empresas": todas.split(",")})
    )
    assert "CNPJ da empresa" in sel.content.decode("utf-8-sig").splitlines()[0]


def _fluxo_varias_empresas(api, sim) -> None:
    """Duas empresas a mais (uma com o A1 dela, outra por procuração), isoladas entre si."""
    um = _como(api, 1)
    assert api.get("/api/empresas").json()["disponivel"] is True
    filial = _nova_empresa(api, _gerar_pfx(CNPJ_FILIAL, SENHA_PFX))
    assert filial["acesso"] == "certificado"
    escritorio = _gerar_pfx(CNPJ_ESCRITORIO, SENHA_PFX)
    procurada = _nova_empresa(api, escritorio, CNPJ_PROCURACAO)
    assert procurada["acesso"] == "procuracao"
    assert {e["id"] for e in api.get("/api/empresas").json()["empresas"]} == {1, filial["id"], procurada["id"]}

    # Procuração conferida no ADN: recusada (E2245) até existir; depois, aceita.
    p = _como(api, procurada["id"])
    conf = p.post(f"/api/empresas/{procurada['id']}/conferir-procuracao").json()
    assert conf["ok"] is False and "E2245" in conf["mensagem"]
    sim.procuracoes.add((CNPJ_ESCRITORIO, CNPJ_PROCURACAO))
    assert p.post(f"/api/empresas/{procurada['id']}/conferir-procuracao").json()["ok"] is True

    # Cada empresa com a sua numeração e o seu certificado.
    nf = _emitir_na(api, filial["id"], TOMADOR_CNPJ, "100.00")
    np_ = _emitir_na(api, procurada["id"], TOMADOR_CNPJ, "200.00")
    for e, cnpj in ((nf, CNPJ_FILIAL), (np_, CNPJ_PROCURACAO)):
        assert e["status"] == "autorizada", e.get("erro")
        assert e["n_dps"] == 1
        doc = NFSeDoc.from_bytes(
            _como(api, 1 if cnpj == CNPJ_PRESTADOR else (filial["id"] if cnpj == CNPJ_FILIAL else procurada["id"]))
            .get(f"/api/emissoes/{e['id']}/xml")
            .content
        )
        assert doc.dps("prest/CNPJ") == cnpj
        with sessao() as s:
            caminho = s.exec(select(Emissao).where(Emissao.id == e["id"]).execution_options(todas_empresas=True)).one()
            assert f"/homologacao/{cnpj}/" in caminho.xml_path  # filial com o mesmo nome não sobrescreve
    nota_proc = sim.notas[np_["chave_acesso"]]
    assert Certificado(escritorio, SENHA_PFX).cert_pem() == nota_proc.cert_prestador_pem  # assinada pelo procurador

    # Isolamento: uma empresa não vê as notas, as abas e os clientes da outra.
    assert um.get(f"/api/emissoes/{nf['id']}").status_code == 404
    assert um.get(f"/api/emissoes/{nf['id']}/xml").status_code == 404
    assert all(i["id"] not in (nf["id"], np_["id"]) for i in um.get("/api/emissoes").json()["itens"])
    assert _como(api, filial["id"]).get("/api/emissoes").json()["total"] == 1
    assert api.get(f"/api/emissoes/{nf['id']}/xml", params={"empresa": filial["id"]}).status_code == 200
    _pesquisa_em_varias_empresas(um, filial, procurada, nf, np_)
    um.put(f"/api/clientes/{TOMADOR_CPF}", json={"nome": "SO DA EMPRESA UM"})
    assert _como(api, filial["id"]).get(f"/api/clientes/{TOMADOR_CPF}").status_code == 404

    # Cancelamento por procuração: o autor do evento é a empresa (E0813); o escritório só assina.
    r = p.post(f"/api/emissoes/{np_['id']}/cancelar", json={"c_motivo": "2", "x_motivo": "Serviço não prestado"})
    assert r.status_code == 200, r.text

    # Cadastro de clientes compartilhado e separado de novo.
    assert api.get("/api/instancia/clientes").json()["compartilhar"] is False
    assert api.put("/api/instancia/clientes", json={"compartilhar": True}).json()["compartilhar"] is True
    assert _como(api, filial["id"]).get(f"/api/clientes/{TOMADOR_CPF}").json()["nome"] == "SO DA EMPRESA UM"
    api.put("/api/instancia/clientes", json={"compartilhar": False, "empresa_destino": 1})
    assert _como(api, filial["id"]).get(f"/api/clientes/{TOMADOR_CPF}").status_code == 404
    assert um.get(f"/api/clientes/{TOMADOR_CPF}").status_code == 200

    # Operador só da empresa 1: não vê as outras nem consegue pedir por elas.
    convite = api.post(
        "/api/usuarios", json={"email": "op1@exemplo.com.br", "empresas": [{"empresa_id": 1, "papel": "operador"}]}
    )
    token = convite.json()["link"].split("token=")[1]
    op_id = convite.json()["usuario"]["id"]
    with TestClient(api.app) as op:
        assert op.post("/api/auth/convite", json={"token": token, "senha": "operador-senha-2"}).status_code == 200
        assert [e["id"] for e in op.get("/api/empresas").json()["empresas"]] == [1]
        assert op.get("/api/emissoes", headers={"X-Empresa": str(filial["id"])}).status_code == 404
        assert op.get(f"/api/emissoes/{nf['id']}/xml", params={"empresa": filial["id"]}).status_code == 404
        # Pesquisa em várias empresas: só nas que o usuário acessa.
        assert op.get("/api/emissoes", params={"empresas": f"1,{filial['id']}"}).status_code == 403
        assert op.get("/api/emissoes/zip", params={"empresas": f"1,{filial['id']}"}).status_code == 403
        assert op.post("/api/emissoes/zip", json={"ids": [nf["id"]], "empresas": [filial["id"]]}).status_code == 403
        assert op.get("/api/emissoes", params={"empresas": "1"}).status_code == 200
        assert (
            api.put(
                f"/api/usuarios/{op_id}/empresas", json={"empresas": [{"empresa_id": filial["id"], "papel": "admin"}]}
            ).status_code
            == 200
        )
        assert op.get("/api/emissoes", headers={"X-Empresa": str(filial["id"])}).status_code == 200
        assert op.get("/api/emissoes", headers={"X-Empresa": "1"}).status_code == 404
        # Administrador da empresa mexe nela, mas não cria empresas nem vê os certificados de todos.
        assert (
            op.put(
                f"/api/empresas/{filial['id']}", json={"nome": "Filial"}, headers={"X-Empresa": str(filial["id"])}
            ).status_code
            == 200
        )
        assert op.get("/api/certificados").status_code == 403

    r = _como(api, procurada["id"]).put(f"/api/empresas/{procurada['id']}", json={"nome": "Cliente do escritório"})
    assert r.json()["nome"] == "Cliente do escritório"

    # Certificados guardados, troca de certificado, desativar e reativar.
    certs = api.get("/api/certificados").json()
    assert {c["cnpj"] for c in certs} >= {CNPJ_PRESTADOR, CNPJ_FILIAL, CNPJ_ESCRITORIO}
    solto = api.post(
        "/api/certificados", files={"arquivo": ("c.pfx", _gerar_pfx(CNPJ_FILIAL, SENHA_PFX))}, data={"senha": SENHA_PFX}
    ).json()
    assert api.delete(f"/api/certificados/{solto['id']}").status_code == 200
    escr_id = next(c["id"] for c in certs if c["cnpj"] == CNPJ_ESCRITORIO)
    r = api.post(f"/api/empresas/{filial['id']}/usar-certificado", json={"certificado_id": escr_id})
    assert r.json()["acesso"] == "procuracao"
    assert api.post(f"/api/empresas/{filial['id']}/desativar").status_code == 200
    assert filial["id"] not in {e["id"] for e in api.get("/api/empresas").json()["empresas"]}
    assert api.post(f"/api/empresas/{filial['id']}/reativar").status_code == 200

    # Desistir de uma empresa adicionada antes de configurá-la: some de vez, com o certificado que só ela usava.
    assert api.post(f"/api/empresas/{filial['id']}/desistir").status_code == 409  # já configurada
    cert = api.post(
        "/api/certificados", files={"arquivo": ("c.pfx", _gerar_pfx(CNPJ_OUTRA, SENHA_PFX))}, data={"senha": SENHA_PFX}
    ).json()
    nova = api.post("/api/empresas", json={"certificado_id": cert["id"]}).json()
    assert nova["nome_definido"] == "EMPRESA TESTE LTDA"  # sem nome: a razão social do certificado
    assert _como(api, nova["id"]).get("/api/status").json()["onboarding_concluido"] is False
    assert api.post(f"/api/empresas/{nova['id']}/desistir").status_code == 200
    assert nova["id"] not in {e["id"] for e in api.get("/api/empresas").json()["empresas"]}
    assert nova["id"] not in {e["id"] for e in api.get("/api/empresas").json()["desativadas"]}
    assert cert["id"] not in {c["id"] for c in api.get("/api/certificados").json()}

    # Por procuração e sem nome: a razão social vem da Receita.
    proc = api.post("/api/empresas", json={"certificado_id": escr_id, "cnpj": BRASILAPI_CLIENTE["cnpj"]}).json()
    assert proc["nome_definido"] == BRASILAPI_CLIENTE["razao_social"]
    assert api.post(f"/api/empresas/{proc['id']}/desistir").status_code == 200


# --- fluxos -----------------------------------------------------------------------------------------------


def test_simulacao_recusa_dps_adulterada(sim, certificado, dps_input):
    """Garante que a simulação confere de verdade (senão os testes abaixo passariam sem provar nada)."""
    from emissor.nfse.emissao import preparar_dps

    _, dps = preparar_dps(dps_input, certificado)
    with SefinClient(dps_input.ambiente, certificado) as c:

        def enviar(xml: bytes) -> httpx.Response:
            return c._http.post(f"{dps_input.ambiente.sefin_url}/nfse", json={"dpsXmlGZipB64": gzip_b64(xml)})

        adulterada = dps.replace(b"<vServ>450.00</vServ>", b"<vServ>4500.00</vServ>")
        assert enviar(adulterada).json()["erros"][0]["Codigo"] == "SIM-ASSIN"
        assert enviar(dps.replace(b"<serie>1</serie>", b"<serie>A</serie>")).json()["erros"][0]["Codigo"] == "SIM-XSD"
        outro = Certificado(_gerar_pfx("11222333000181", "x"), "x")
        with SefinClient(dps_input.ambiente, outro) as c2:
            r = c2._http.post(f"{dps_input.ambiente.sefin_url}/nfse", json={"dpsXmlGZipB64": gzip_b64(dps)})
            assert r.json()["erros"][0]["Codigo"] == "SIM-ASSIN"  # assinada por outro certificado
        r = enviar(dps)
        assert r.status_code == 201 and validar_nfse(ungzip_b64(r.json()["nfseXmlGZipB64"])) == []
        assert enviar(dps).json()["erros"][0]["Codigo"] == "E0014"


def test_lote_com_ibscbs_desligado_e_ligado(api, sim, pfx_bytes, nfse_exemplo_bytes):
    dados = _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(
        api,
        [
            {"nome": "CLIENTE EXEMPLO LTDA", "documento": TOMADOR_CNPJ, "valor": "490", "descricao": "honorarios"},
            {"nome": "PESSOA FISICA", "documento": TOMADOR_CPF, "valor": "1.234,56", "descricao": "consultoria"},
        ],
    )
    lote = _emitir(api, ids)
    assert lote["status"] == "concluido" and lote["contagem"] == {"autorizada": 2}, lote
    assert sim.rejeicoes == []
    d1 = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="490.00")
    d2 = _conferir_nota(api, sim, lote["emissoes"][1], documento=TOMADOR_CPF, valor="1234.56")
    assert d1.el("IBSCBS") is None and d1.el("DPS/infDPS/IBSCBS") is None
    assert [d1.dps("nDPS"), d2.dps("nDPS")] == ["1", "2"]
    assert d1.dps("tpAmb") == "2" and d1.dps("serie") == "1"

    fiscal = dados["fiscal"] | {"ibscbs": True, "ibscbs_c_class_trib": "200052"}
    assert api.put("/api/config", json={"fiscal": fiscal}).status_code == 200
    lote = _emitir(api, ids[:1])
    assert lote["contagem"] == {"autorizada": 1}, lote
    d3 = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="490.00")
    # homologação = leiaute da NT 009: finNFSe em infDPS e CST/cClassTrib direto em IBSCBS/valores/trib
    assert d3.dps("finNFSe") == "0" and d3.dps("IBSCBS/finNFSe") is None
    assert d3.dps("IBSCBS/valores/trib/CST") == "200"
    assert d3.dps("IBSCBS/valores/trib/cClassTrib") == "200052"
    assert d3.t("IBSCBS/totCIBS/gCBS/vCBS") == "4.32"  # (490 - ISS 9,80) x 0,9% calculado pela "Sefin"
    assert d3.dps("nDPS") == "3"


def test_aba_com_tributacao_e_nota_avulsa(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    t = api.post(
        "/api/tributacoes",
        json={"nome": "ISS retido", "dados": {"c_trib_nac": "010101", "tp_ret_issqn": "2", "ibscbs": True}},
    ).json()
    aba = api.post("/api/abas", json={"nome": "Retenção", "tributacao_id": t["id"]}).json()
    ids = _linhas(api, [{"nome": "X", "documento": TOMADOR_CNPJ, "valor": "1000", "descricao": "servico"}], aba["id"])
    lote = _emitir(api, ids)
    doc = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="1000.00")
    assert doc.dps("serv/cServ/cTribNac") == "010101" and doc.dps("valores/trib/tribMun/tpRetISSQN") == "2"
    assert doc.t("valores/vTotalRet") == "20.00" and doc.t("valores/vLiq") == "980.00"
    assert doc.dps("IBSCBS/valores/trib/cClassTrib") == "000001"

    nota = {"nome": "PESSOA FISICA", "documento": "529.982.247-25", "valor": "77,10", "descricao": "parecer avulso"}
    for extra, c_trib in (({}, "171901"), ({"tributacao": {"c_trib_nac": "020101"}}, "020101")):
        r = api.post("/api/avulsa", json=nota | extra)
        assert r.status_code == 200, r.text
        api.worker.processar_lote(r.json()["id"])
        e = api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0]
        doc = _conferir_nota(api, sim, e, documento=TOMADOR_CPF, valor="77.10")
        assert doc.dps("serv/cServ/cTribNac") == c_trib and doc.el("DPS/infDPS/IBSCBS") is None
    assert len(sim.notas) == 3

    # Origem da nota (webhooks e /api/v1): a aba da tabela, copiada ao criar o lote; avulsa sem aba.
    from emissor.db import Emissao, sessao
    from emissor.services import webhooks

    assert api.put(f"/api/abas/{aba['id']}", json={"nome": "Renomeada"}).status_code == 200
    with sessao() as s:
        publicas = [webhooks.nota_publica(e) for e in s.exec(select(Emissao).order_by(Emissao.id))]
    assert [(p["origem_tipo"], p["aba"]) for p in publicas] == [
        ("tabela", {"id": aba["id"], "nome": "Retenção"}),
        ("avulsa", None),
        ("avulsa", None),
    ]
    assert all(p["origem"] == "tela" for p in publicas)


def _regime(api, **campos) -> None:
    fiscal = api.get("/api/config").json()["fiscal"] | campos
    r = api.put("/api/config", json={"fiscal": fiscal})
    assert r.status_code == 200, r.text


def test_iss_retido_no_simples_e_tributos_federais(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """ME/EPP com ISS pelo Simples e ISS retido: a alíquota é obrigatória e é pedida na emissão (E0621)."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, reg_ap_trib_sn="1")
    dados = {
        "tp_ret_issqn": "2",
        "cst_pis_cofins": "01",
        "p_aliq_pis": "0,65",
        "p_aliq_cofins": "3",
        "tp_ret_pis_cofins": "3",
        "p_ret_csll": "1",
        "p_ret_irrf": "1,5",
    }
    t = api.post("/api/tributacoes", json={"nome": "Retido SN", "dados": dados}).json()
    assert t["dados"]["p_aliq_pis"] == "0.65" and t["dados"]["p_aliq_iss"] is None
    aba = api.post("/api/abas", json={"nome": "Retenção", "tributacao_id": t["id"]}).json()
    ids = _linhas(api, [{"nome": "X", "documento": TOMADOR_CNPJ, "valor": "1000", "descricao": "servico"}], aba["id"])

    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert v["linhas"][0]["erros"] == []
    assert v["aliquotas_iss"] == [
        {
            "origem": "tributacao",
            "tributacao_id": t["id"],
            "nome": "Retido SN",
            "p_aliq_iss": None,
            "atualizada_em": None,
            "linhas": 1,
        }
    ]
    r = api.post("/api/lotes", json={"linha_ids": ids})
    assert r.status_code == 400 and "alíquota do ISS" in r.json()["mensagem"]

    assert (
        api.post("/api/tributacoes/aliquota-iss", json={"tributacao_id": t["id"], "p_aliq_iss": "9"}).status_code == 400
    )
    r = api.post("/api/tributacoes/aliquota-iss", json={"tributacao_id": t["id"], "p_aliq_iss": "2,5"})
    assert r.status_code == 200, r.text
    item = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["aliquotas_iss"][0]
    assert item["p_aliq_iss"] == "2.50" and item["atualizada_em"]

    doc = _conferir_nota(api, sim, _emitir(api, ids)["emissoes"][0], documento=TOMADOR_CNPJ, valor="1000.00")
    tf = "valores/trib/tribFed"
    assert doc.dps("valores/trib/tribMun/pAliq") == "2.50"
    assert (doc.dps(f"{tf}/piscofins/vPis"), doc.dps(f"{tf}/piscofins/vCofins")) == ("6.50", "30.00")
    # Contribuições Sociais - Retidas (vRetCSLL) = CSLL 10,00 + PIS 6,50 + COFINS 30,00: é assim que a Sefin tira o
    # PIS/COFINS retidos do líquido.
    assert (doc.dps(f"{tf}/vRetIRRF"), doc.dps(f"{tf}/vRetCSLL"), doc.dps(f"{tf}/vRetCP")) == ("15.00", "46.50", None)
    assert doc.t("valores/vTotalRet") == "86.50" and doc.t("valores/vLiq") == "913.50"

    # Retenções que passam do valor da nota bloqueiam a linha antes do envio.
    api.put(f"/api/tributacoes/{t['id']}", json={"nome": "Retido SN", "dados": t["dados"] | {"p_ret_cp": "99"}})
    erros = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"][0]["erros"]
    assert any("passam do valor" in e for e in erros)

    # Sem somar: o tomador retém só parte, e as contribuições sociais levam o percentual digitado.
    t = next(x for x in api.get("/api/tributacoes").json()["itens"] if x["nome"] == "Retido SN")
    r = api.put(
        f"/api/tributacoes/{t['id']}",
        json={
            "nome": "Retido SN",
            "dados": t["dados"]
            | {"somar_contrib_sociais": False, "p_ret_contrib_sociais": "1", "p_ret_cp": None, "p_aliq_iss": "2.5"},
        },
    )
    assert r.status_code == 200, r.text
    ids2 = _linhas(api, [{"nome": "X", "documento": TOMADOR_CNPJ, "valor": "1000", "descricao": "outro"}], aba["id"])
    doc = _conferir_nota(api, sim, _emitir(api, ids2)["emissoes"][0], documento=TOMADOR_CNPJ, valor="1000.00")
    assert doc.dps(f"{tf}/vRetCSLL") == "10.00" and doc.t("valores/vLiq") == "950.00"


def test_padroes_com_iss_retido_e_prestador_nao_optante(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, reg_ap_trib_sn="1", tp_ret_issqn="2")
    nota = {"nome": "X", "documento": TOMADOR_CNPJ, "valor": "200", "descricao": "avulsa"}
    v = api.post("/api/avulsa/validar", json=nota).json()
    assert [i["origem"] for i in v["aliquotas_iss"]] == ["padrao"]
    assert api.post("/api/tributacoes/aliquota-iss", json={"p_aliq_iss": "3.1"}).status_code == 200
    assert api.get("/api/config").json()["fiscal"]["p_aliq_iss"] == "3.10"
    # Tributação só desta nota: a alíquota vem junto com ela (nada é salvo).
    v = api.post("/api/avulsa/validar", json=nota | {"tributacao": {"p_aliq_iss": "4"}}).json()
    assert v["aliquotas_iss"][0]["origem"] == "nota" and v["aliquotas_iss"][0]["p_aliq_iss"] == "4.00"
    r = api.post("/api/avulsa", json=nota | {"tributacao": {"p_aliq_iss": "4"}})
    api.worker.processar_lote(r.json()["id"])
    doc = _conferir_nota(
        api, sim, api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0], documento=TOMADOR_CNPJ, valor="200.00"
    )
    assert doc.dps("valores/trib/tribMun/pAliq") == "4.00" and doc.t("valores/vLiq") == "192.00"

    # Não optante: alíquota do ISS não vai (a do município vale) e os totais aproximados vão por esfera (E0713).
    _regime(
        api,
        op_simp_nac="1",
        reg_ap_trib_sn=None,
        tp_ret_issqn="1",
        p_tot_trib_sn=None,
        p_tot_trib_fed="13,45",
        p_tot_trib_mun="2",
    )
    r = api.post("/api/avulsa", json=nota)
    api.worker.processar_lote(r.json()["id"])
    doc = _conferir_nota(
        api, sim, api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0], documento=TOMADOR_CNPJ, valor="200.00"
    )
    tot = "valores/trib/totTrib/pTotTrib"
    assert (doc.dps(f"{tot}/pTotTribFed"), doc.dps(f"{tot}/pTotTribEst"), doc.dps(f"{tot}/pTotTribMun")) == (
        "13.45",
        "0.00",
        "2.00",
    )
    assert doc.dps("valores/trib/tribMun/pAliq") is None and doc.dps("valores/trib/totTrib/indTotTrib") is None


def test_cancelamento_e_situacao_pelo_adn(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(
        api,
        [
            {"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"},
            {"nome": "B", "documento": TOMADOR_CPF, "valor": "20", "descricao": "b"},
        ],
    )
    e1, e2 = _emitir(api, ids)["emissoes"]

    r = api.post(f"/api/emissoes/{e1['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    evento = sim.notas[e1["chave_acesso"]].eventos["101101"]
    assert validar_evento(evento) == []
    conferir_assinatura_sefin(evento, sim.cert_sefin)
    ev = r.json()["eventos"][0]
    assert api.get(f"/api/emissoes/{e1['id']}/eventos/{ev['id']}/xml").content == evento
    r = api.post(f"/api/emissoes/{e1['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 400  # já cancelada: nem chega à Sefin
    assert len(sim.pedidos_recebidos) == 1

    sim.cancelar_no_portal(e2["chave_acesso"])
    eventos_service.sincronizador().executar()
    assert api.get(f"/api/emissoes/{e2['id']}").json()["status"] == "cancelada"
    assert api.get(f"/api/emissoes/{e2['id']}").json()["eventos"][0]["origem"] == "ambiente_nacional"
    assert api.get("/api/emissoes", params={"status": "cancelada"}).json()["total"] == 2


def test_adn_sem_acesso_a_lcr_nao_trava_a_emissao(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Desde 01/01/2027 o ADN real responde E2214 (erro de acesso à LCR) à distribuição, com um certificado bom que a
    Sefin aceita: a sincronização registra uma falha passageira do ADN, não um certificado recusado, e a emissão segue."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    sim.adn_sem_lcr = True
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    e = _emitir(api, ids)["emissoes"][0]
    assert e["status"] == "autorizada", e
    eventos_service.sincronizador().executar()
    est = api.get("/api/sincronizacao").json()
    assert "lista de revogação" in est["erro"] and "E2214" in est["erro"] and est["concluida_em"] is None
    sim.adn_sem_lcr = False
    eventos_service.sincronizador().executar()
    assert api.get("/api/sincronizacao").json()["erro"] is None


def test_rejeicao_queda_e_certificado_recusado(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    sim.rejeitar_tomador[TOMADOR_CPF] = ("E0312", "Tomador não pode ser identificado (simulação)")
    sim.cair_apos_processar = 1  # a 1ª nota é gerada, mas a resposta se perde (timeout)
    ids = _linhas(
        api,
        [
            {"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"},
            {"nome": "B", "documento": TOMADOR_CPF, "valor": "20", "descricao": "b"},
            {"nome": "C", "documento": TOMADOR_CNPJ, "valor": "30", "descricao": "c"},
        ],
    )
    lote = _emitir(api, ids)
    assert [e["status"] for e in lote["emissoes"]] == ["autorizada", "rejeitada", "autorizada"], lote
    # Sem duplicidade: a nota "perdida" foi recuperada pela consulta da DPS, não reenviada como outra nota.
    assert len(sim.notas) == 2
    _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="10.00")
    assert lote["emissoes"][1]["erro"]["mensagens"][0]["codigo"] == "E0312"

    sim.certificados_recusados.add(CNPJ_PRESTADOR)
    r = api.post("/api/config/testar-conexao").json()
    assert r["ok"] is False and r["erro"]["tipo"] == "autenticacao"
    lote = _emitir(api, ids)
    assert lote["status"] == "interrompido"
    assert [e["status"] for e in lote["emissoes"]] == ["erro", "nao_enviada", "nao_enviada"]


def test_consulta_da_dps_so_com_os_42_digitos(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Desde 28/11/2026 a Produção Restrita recusa o Id com "DPS" na consulta /dps (E2400): a nota cuja resposta se
    perdeu continua sendo recuperada pela consulta, sem ser enviada de novo."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    sim.dps_sem_prefixo = True
    sim.cair_apos_processar = 1
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    e = _emitir(api, ids)["emissoes"][0]
    assert e["status"] == "autorizada", e
    assert len(sim.notas) == 1
    _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")


def test_sefin_troca_o_pacote_da_nt009(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """A Produção Restrita recusou o indDest em infDPS em 26/11/2026 de manhã e passou a exigi-lo à tarde (E1235):
    a DPS é montada de novo no outro pacote e reenviada, com o mesmo Id, sem a pessoa ver a recusa."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    for pacote, com_inddest in (("v1_01_nt009", False), ("v1_01_nt009_20261124", True)):
        sim.pacote_nt009 = pacote
        antes = len(sim.dps_recebidas)
        e = _emitir(api, ids)["emissoes"][0]
        _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")
        enviadas = sim.dps_recebidas[antes:]
        assert len(enviadas) == 2, "uma recusa E1235 e um reenvio no outro pacote"
        ids_dps = {etree.fromstring(d).find(f"{N}infDPS").get("Id") for d in enviadas}
        assert len(ids_dps) == 1, "o reenvio é a mesma DPS (mesmo Id e número)"
        gravada = etree.fromstring(enviadas[-1]).find(f"{N}infDPS")
        assert (gravada.find(f"{N}indDest") is not None) is com_inddest
        # a próxima nota já sai no pacote certo, sem recusa
        antes = len(sim.dps_recebidas)
        assert _emitir(api, ids)["contagem"] == {"autorizada": 1}
        assert len(sim.dps_recebidas) == antes + 1
    assert sum(r["erros"][0]["Codigo"] == "E1235" for r in sim.rejeicoes) == 2


def test_sefin_que_exige_a_versao_102(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """NT 009 v1.02 (08/12/2026): se a Sefin passa a recusar versao="1.01" com E1235, a mesma DPS vai de novo nos
    outros pacotes até a 1.02, as próximas notas já saem nela, a chave nova (letras nas posições 46-49) é aceita e o
    cancelamento sai na 1.02."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    sim.pacote_nt009 = "v1_02"
    e = _emitir(api, ids)["emissoes"][0]
    _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")
    enviadas = sim.dps_recebidas
    assert [etree.fromstring(d).get("versao") for d in enviadas] == ["1.01", "1.01", "1.02"]
    assert len({etree.fromstring(d).find(f"{N}infDPS").get("Id") for d in enviadas}) == 1, "sempre a mesma DPS"
    assert re.fullmatch(r"\d{45}[0-9A-Z]{4}\d", e["chave_acesso"]) and not e["chave_acesso"][45:49].isdigit()
    antes = len(sim.dps_recebidas)
    assert _emitir(api, ids)["contagem"] == {"autorizada": 1}
    assert len(sim.dps_recebidas) == antes + 1
    r = api.post(f"/api/emissoes/{e['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    assert [etree.fromstring(p).get("versao") for p in sim.pedidos_recebidos] == ["1.02"]
    assert validar_evento(sim.notas[e["chave_acesso"]].eventos["101101"]) == []


def test_cancelamento_vai_na_outra_versao_depois_de_e1235(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Nota emitida na 1.01 e a Sefin passa a exigir a 1.02 depois: o pedido recusado por esquema (E1235, nada
    registrado) vai uma vez na outra versão."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    e = _emitir(api, ids)["emissoes"][0]
    assert e["status"] == "autorizada"
    sim.pacote_nt009 = "v1_02"
    r = api.post(f"/api/emissoes/{e['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    assert [etree.fromstring(p).get("versao") for p in sim.pedidos_recebidos] == ["1.01", "1.02"]


def test_homologacao_reenvia_sem_a_inscricao_municipal_no_e0120(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """E0120 na Produção Restrita (CNC sem a IM da empresa): a mesma DPS vai de novo sem o prest/IM, sem a pessoa ter de
    apagar a inscrição das configurações. Na produção o E0120 continua valendo."""
    dados = _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = dados["fiscal"] | {"inscricao_municipal": "12345"}
    assert api.put("/api/config", json={"fiscal": fiscal}).status_code == 200
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    sim.cnc_sem_im = True
    e = _emitir(api, ids)["emissoes"][0]
    _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")
    enviadas = [etree.fromstring(d).find(f"{N}infDPS") for d in sim.dps_recebidas]
    assert [d.find(f"{N}prest/{N}IM") is not None for d in enviadas] == [True, False]
    assert len({d.get("Id") for d in enviadas}) == 1, "a mesma DPS"
    assert api.get("/api/config").json()["fiscal"]["inscricao_municipal"] == "12345", "a configuração não muda"

    assert api.put("/api/config", json={"ambiente": "1"}).status_code == 200
    e = _emitir(api, ids)["emissoes"][0]
    assert e["status"] == "rejeitada" and "E0120" in str(e["erro"])


def test_producao_segue_o_pacote_que_a_sefin_aceita(api, sim, pfx_bytes, nfse_exemplo_bytes, monkeypatch):
    """A produção passa à NT 009 em 01/12/2026 sem cronograma formal: se a Sefin de produção ainda estiver no leiaute
    anterior (ou em outro pacote da NT 009), a mesma DPS vai de novo no pacote que ela aceita, e as próximas notas já
    saem nele. Quando a Sefin troca depois, a recusa E1235 leva de volta à NT 009."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from emissor.nfse import constants

    monkeypatch.setattr(constants, "INICIO_NT009_PRODUCAO", datetime(2026, 1, 1, tzinfo=ZoneInfo("America/Sao_Paulo")))
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    assert api.put("/api/config", json={"ambiente": "1", "proximo_ndps_producao": 700}).status_code == 200
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    for pacote, recusas in (("v1_01", 2), ("v1_01_nt009_20261124", 2), ("v1_01_nt009", 1)):
        sim.pacote_producao = pacote
        antes, rejeicoes = len(sim.dps_recebidas), len(sim.rejeicoes)
        e = _emitir(api, ids)["emissoes"][0]
        doc = _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")
        assert doc.dps("tpAmb") == "1"
        enviadas = sim.dps_recebidas[antes:]
        assert len({etree.fromstring(d).find(f"{N}infDPS").get("Id") for d in enviadas}) == 1, "sempre a mesma DPS"
        assert len(sim.rejeicoes) - rejeicoes <= recusas
        assert constants.leiaute(constants.Ambiente.PRODUCAO) == pacote
        # a próxima nota já sai no pacote aceito, sem recusa
        antes = len(sim.dps_recebidas)
        assert _emitir(api, ids)["contagem"] == {"autorizada": 1}
        assert len(sim.dps_recebidas) == antes + 1


def test_producao_manda_a_102_pelo_endpoint_v2(api, sim, pfx_bytes, nfse_exemplo_bytes, monkeypatch):
    """Na produção a 1.02 tem endpoint próprio (https://sefin.nfse.gov.br/v2, em convivência com a 1.01 em
    /SefinNacional; gov.br, 17/12/2026): quando a Sefin só aceita a 1.02, a DPS, a consulta e o cancelamento na 1.02
    vão por /v2. Na Produção Restrita continua um endpoint só."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from emissor.nfse import constants

    monkeypatch.setattr(constants, "INICIO_NT009_PRODUCAO", datetime(2026, 1, 1, tzinfo=ZoneInfo("America/Sao_Paulo")))
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    assert api.put("/api/config", json={"ambiente": "1", "proximo_ndps_producao": 800}).status_code == 200
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    sim.pacote_producao = "v1_02"
    sim.chamadas.clear()
    e = _emitir(api, ids)["emissoes"][0]
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="10.00")
    assert doc.dps("tpAmb") == "1"
    posts = [c for c in sim.chamadas if c.startswith("POST ") and c.endswith("/nfse")]
    assert posts[-1] == "POST sefin.nfse.gov.br/v2/nfse"
    assert all(c == "POST sefin.nfse.gov.br/SefinNacional/nfse" for c in posts[:-1])
    assert etree.fromstring(sim.dps_recebidas[-1]).get("versao") == "1.02"
    assert constants.leiaute(constants.Ambiente.PRODUCAO) == "v1_02"
    # O servidor reiniciou (pacote de volta ao padrão): o cancelamento segue a versão da nota, não a do pacote.
    constants.usar_pacote(constants.Ambiente.PRODUCAO, constants.LEIAUTE_NT009)
    sim.chamadas.clear()
    r = api.post(f"/api/emissoes/{e['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    assert [etree.fromstring(p).get("versao") for p in sim.pedidos_recebidos] == ["1.02"]
    assert f"POST sefin.nfse.gov.br/v2/nfse/{e['chave_acesso']}/eventos" in sim.chamadas


def test_locacao_na_producao_vai_na_102_depois_de_nota_comum_na_101(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Produção como em 28/12/2026: /SefinNacional só com a 1.01 e /v2 só com a 1.02 (gov.br, 08/12/2026). Uma nota comum
    deixa o ambiente no leiaute anterior; o aluguel na mesma instância passa na conferência e sai na 1.02 pelo /v2, sem
    mudar o pacote das outras notas, e o cancelamento dele vai pelo /v2."""
    from emissor.nfse import constants

    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, op_simp_nac="1", reg_ap_trib_sn=None, p_tot_trib_sn=None)
    assert api.put("/api/config", json={"ambiente": "1", "proximo_ndps_producao": 900}).status_code == 200
    sim.pacote_producao = constants.LEIAUTE_ANTERIOR
    comum = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    assert _emitir(api, comum)["contagem"] == {"autorizada": 1}
    assert constants.leiaute(constants.Ambiente.PRODUCAO) == constants.LEIAUTE_ANTERIOR

    dados = {
        "c_trib_nac": "990301",
        "c_trib_mun": None,
        "c_nbs": "110022000",
        "trib_issqn": "4",
        "ibscbs": True,
        "ibscbs_c_ind_op": "020101",
        "ibscbs_c_class_trib": "200027",
        "cst_pis_cofins": "01",
        "p_aliq_pis": "0,65",
        "p_aliq_cofins": "3",
    }
    t = api.post("/api/tributacoes", json={"nome": "Aluguéis", "dados": dados}).json()
    aba = api.post("/api/abas", json={"nome": "Aluguéis", "tributacao_id": t["id"]}).json()
    imovel = {"cep": "88010400", "logradouro": "Rua das Flores", "numero": "120", "bairro": "Centro"}
    ids = _linhas(
        api,
        [{"nome": "X", "documento": TOMADOR_CNPJ, "valor": "3000", "descricao": "Aluguel", "locacao": imovel}],
        aba["id"],
    )
    assert api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"][0]["erros"] == []
    sim.chamadas.clear()
    antes = len(sim.dps_recebidas)
    e = _emitir(api, ids)["emissoes"][0]
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="3000.00")
    assert doc.dps("serv/cServ/cTribNac") == "990301"
    assert len(sim.dps_recebidas) == antes + 1, "uma tentativa só, direto na 1.02"
    assert etree.fromstring(sim.dps_recebidas[-1]).get("versao") == "1.02"
    assert [c for c in sim.chamadas if c.startswith("POST ")] == ["POST sefin.nfse.gov.br/v2/nfse"]
    assert constants.leiaute(constants.Ambiente.PRODUCAO) == constants.LEIAUTE_ANTERIOR, "o pacote das outras não muda"

    # A nota comum seguinte vai direto no leiaute anterior, pelo endpoint de sempre.
    sim.chamadas.clear()
    assert _emitir(api, comum)["contagem"] == {"autorizada": 1}
    assert [c for c in sim.chamadas if c.startswith("POST ")] == ["POST sefin.nfse.gov.br/SefinNacional/nfse"]

    sim.chamadas.clear()
    r = api.post(f"/api/emissoes/{e['id']}/cancelar", json={"c_motivo": "1", "x_motivo": "Valor digitado errado"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelada"
    assert [c for c in sim.chamadas if c.startswith("POST ")] == [
        f"POST sefin.nfse.gov.br/v2/nfse/{e['chave_acesso']}/eventos"
    ]


def test_pacote_de_partida_da_producao_pela_variavel(monkeypatch):
    from emissor.nfse.constants import LEIAUTE_NT009, pacote_de_partida_producao

    assert pacote_de_partida_producao() == LEIAUTE_NT009
    monkeypatch.setenv("EMISSOR_LEIAUTE_PRODUCAO", "v1_02")
    assert pacote_de_partida_producao() == "v1_02"
    monkeypatch.setenv("EMISSOR_LEIAUTE_PRODUCAO", "qualquer")
    assert pacote_de_partida_producao() == LEIAUTE_NT009


def test_endpoint_da_sefin_por_versao():
    from emissor.nfse.client import versao_do_xml
    from emissor.nfse.constants import Ambiente

    assert Ambiente.PRODUCAO.sefin_url_da_versao("1.02") == "https://sefin.nfse.gov.br/v2"
    assert Ambiente.PRODUCAO.sefin_url_da_versao("1.01") == "https://sefin.nfse.gov.br/SefinNacional"
    assert Ambiente.PRODUCAO.sefin_url_da_versao(None) == "https://sefin.nfse.gov.br/SefinNacional"
    assert Ambiente.HOMOLOGACAO.sefin_url_da_versao("1.02") == Ambiente.HOMOLOGACAO.sefin_url
    assert versao_do_xml(b'<DPS versao="1.02"/>') == "1.02"
    assert versao_do_xml(b"nao e xml") is None and versao_do_xml(None) is None


def test_recusa_de_esquema_em_todos_os_pacotes(api, sim, pfx_bytes, nfse_exemplo_bytes, monkeypatch):
    """Nenhum pacote passa (E1235 por outro motivo): a recusa original fica na nota e o pacote não muda."""
    from datetime import datetime
    from zoneinfo import ZoneInfo

    from emissor.nfse import constants

    monkeypatch.setattr(constants, "INICIO_NT009_PRODUCAO", datetime(2026, 1, 1, tzinfo=ZoneInfo("America/Sao_Paulo")))
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    assert api.put("/api/config", json={"ambiente": "1"}).status_code == 200
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    import sys

    sim.pacote_producao = "v1_01"
    monkeypatch.setattr(
        sys.modules[type(sim).__module__], "validar_dps", lambda dps, pasta=None: ["falha"] if pasta else []
    )
    e = _emitir(api, ids)["emissoes"][0]
    assert e["status"] == "rejeitada"
    assert "E1235" in str(e["erro"])
    assert constants.leiaute(constants.Ambiente.PRODUCAO) == constants.LEIAUTE_NT009
    assert len(sim.dps_recebidas) == 4, "um envio por pacote"


def test_producao_usa_outro_endereco_e_outra_numeracao(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = [ln["id"] for ln in api.get("/api/tabela").json()["linhas"]]
    assert _emitir(api, ids)["contagem"] == {"autorizada": 1}
    r = api.put("/api/config", json={"ambiente": "1", "proximo_ndps_producao": 500})
    assert r.status_code == 200, r.text
    e = _emitir(api, ids)["emissoes"][0]
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="490.00")
    assert doc.dps("tpAmb") == "1" and doc.dps("nDPS") == "500"
    assert any(c.startswith("POST sefin.nfse.gov.br/SefinNacional/nfse") for c in sim.chamadas)


def test_numero_da_dps_ja_usado_por_outro_sistema(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """E0014 com a NFS-e de outra nota: não adota a nota alheia como se fosse a emitida (bug da 0.1.0)."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = _linhas(
        api,
        [
            {"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"},
            {"nome": "B", "documento": TOMADOR_CPF, "valor": "20", "descricao": "b"},
        ],
    )
    assert _emitir(api, ids[:1])["contagem"] == {"autorizada": 1}
    # Outro sistema com o mesmo CNPJ e série (ou o contador voltou): o próximo número já foi usado.
    assert api.put("/api/config", json={"proximo_ndps_homologacao": 1}).status_code == 200
    lote = _emitir(api, [ids[1], ids[0]])
    assert lote["status"] == "interrompido" and "numeração" in lote["motivo_interrupcao"]
    rej, nao = lote["emissoes"]
    assert rej["status"] == "rejeitada" and rej["chave_acesso"] is None, rej
    msg = rej["erro"]["mensagens"][0]
    assert msg["codigo"] == "E0014" and "nº 1 já gerou a NFS-e" in msg["descricao"] and msg["dica"]
    assert nao["status"] == "nao_enviada"
    assert len(sim.notas) == 1  # nada foi emitido nem reaproveitado
    assert api.get("/api/emissoes", params={"status": "autorizada"}).json()["total"] == 1


def test_servico_que_a_prefeitura_nao_administra(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """E0312: a conferência pelo ADN avisa antes de emitir (sem bloquear) e a rejeição traz a dica."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = api.get("/api/config").json()["fiscal"]
    c_trib, mun = fiscal["c_trib_nac"], fiscal["c_mun_emissor"]

    def conferir(**kw) -> dict:
        r = api.post("/api/config/conferir-servico", json={"c_trib_nac": c_trib, **kw})
        assert r.status_code == 200, r.text
        return r.json()

    def consultas() -> int:
        return sum("/aliquota" in c for c in sim.chamadas)

    r = conferir()
    assert r["situacao"] == "encontrado" and "2,00%" in r["mensagem"] and r["municipio"] == mun, r
    assert consultas() == 1
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    assert api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["avisos"] == []
    assert consultas() == 1  # resposta guardada: a validação não consulta de novo

    sim.servicos_nao_administrados.add((mun, c_trib))
    parametros.limpar_cache()
    r = conferir()
    assert r["situacao"] == "nao_encontrado" and "E0312" in r["mensagem"], r
    assert consultas() == 3  # sem cadastro no formato de referência, tenta o alternativo (que a simulação recusa)
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert len(val["avisos"]) == 1 and "(tributação padrão)" in val["avisos"][0], val
    assert val["linhas"][0]["erros"] == []  # aviso não bloqueia
    av = api.post(
        "/api/avulsa/validar", json={"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}
    ).json()
    assert len(av["avisos"]) == 1
    rej = _emitir(api, ids)["emissoes"][0]
    assert rej["status"] == "rejeitada", rej
    msg = rej["erro"]["mensagens"][0]
    assert msg["codigo"] == "E0312" and "a tela consulta a prefeitura" in msg["dica"]

    # Local da prestação em outro município (o ISS pode ser de outra prefeitura) e ADN fora do ar: sem conferir.
    assert conferir(c_loc_prestacao="3550308")["situacao"] == "nao_conferido"
    parametros.limpar_cache()
    sim.fora_do_ar = True
    r = conferir()
    assert r["situacao"] == "nao_conferido" and r["mensagem"].startswith("Não foi possível conferir agora"), r
    sim.fora_do_ar = False
    assert api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["avisos"] == []  # falha guardada 5 min


def test_conferencia_com_codigo_municipal(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Prefeitura que cadastrou o serviço só com o desdobramento (06.04.01.604): sem o falso aviso de E0312."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = api.get("/api/config").json()["fiscal"]
    c_trib, mun = fiscal["c_trib_nac"], fiscal["c_mun_emissor"]
    sim.so_desdobramento[(mun, c_trib)] = "604"
    parametros.limpar_cache()
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])

    # Sem o código municipal na tributação: o .000 não existe e o aviso sugere informar o código municipal.
    r = api.post("/api/config/conferir-servico", json={"c_trib_nac": c_trib}).json()
    assert r["situacao"] == "nao_encontrado" and "código municipal" in r["mensagem"], r

    # Com o 604 na tributação padrão: a consulta usa 06.04.01.604 (formato do ADN real) e encontra.
    assert api.put("/api/config", json={"fiscal": {**fiscal, "c_trib_mun": "604"}}).status_code == 200
    r = api.post("/api/config/conferir-servico", json={"c_trib_nac": c_trib, "c_trib_mun": "604"}).json()
    assert r["situacao"] == "encontrado" and r["mensagem"].count(".604") == 1, r
    assert any(re.search(r"\.\d{2}\.604/\d{4}-\d{2}-\d{2}/aliquota$", c) for c in sim.chamadas), sim.chamadas
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert val["avisos"] == [] and val["linhas"][0]["erros"] == [], val
    regras = api.post(
        "/api/config/regras-prefeitura", json={"tributacao": {"c_trib_nac": c_trib, "c_trib_mun": "604"}}
    ).json()
    assert regras["historico_aliquotas"], regras  # histórico também pelo desdobramento


def test_regras_da_prefeitura(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Retenção, regime especial, alíquota e benefício cadastrados pela prefeitura: avisos que não bloqueiam."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = api.get("/api/config").json()["fiscal"]
    c_trib, mun, cnpj = fiscal["c_trib_nac"], fiscal["c_mun_emissor"], fiscal["cnpj"]

    def regras(**trib) -> dict:
        r = api.post("/api/config/regras-prefeitura", json={"tributacao": {"c_trib_nac": c_trib, **trib}})
        assert r.status_code == 200, r.text
        return r.json()

    def titulos(r: dict) -> list[tuple[str, str]]:
        return [(x["tipo"], x["nivel"]) for x in r["regras"]]

    # Nada cadastrado além da alíquota: sem avisos, com o histórico.
    r = regras()
    assert r["municipio"] == mun and r["regras"] == [] and r["mensagem"] is None, r
    assert r["historico_aliquotas"][0]["aliquota"] == "2.00"

    # Retenção pelo tomador cadastrada e tributação sem retenção: aviso com a descrição da prefeitura.
    sim.retencoes[mun] = [("XI - a pessoa jurídica de direito público, tomadora", [2], [c_trib])]
    sim.regimes_especiais.add((mun, c_trib))
    hoje = agora().date()
    sim.historico_aliquotas[(mun, c_trib)] = [(2.0, "2025-01-01", None), (5.0, f"{hoje.year + 1}-01-01", None)]
    regras_prefeitura.limpar_cache()
    r = regras()
    assert ("retencao", "aviso") in titulos(r) and ("regime_especial", "aviso") in titulos(r), r
    ret = next(x for x in r["regras"] if x["tipo"] == "retencao")
    assert "pode ser retido pelo tomador" in ret["mensagem"] and "direito público" in ret["mensagem"]
    assert "legislação municipal" in ret["mensagem"]
    assert ("aliquota", "info") in titulos(r)  # alíquota nova já cadastrada para o ano que vem
    # Com retenção, a mesma regra vira informação; com o regime informado, o regime também.
    _regime(api, reg_esp_trib="6")
    r = regras(tp_ret_issqn="2", p_aliq_iss="2")
    assert ("retencao", "info") in titulos(r) and ("regime_especial", "info") in titulos(r), r

    # Regime informado sem cadastro na prefeitura: aviso.
    sim.regimes_especiais.clear()
    regras_prefeitura.limpar_cache()
    assert ("regime_especial", "aviso") in titulos(regras())
    _regime(api, reg_esp_trib="0")

    # Benefício municipal: não encontrado, de outro CNPJ e cadastrado.
    n_bm = f"{mun}0400001"
    r = regras(n_bm=n_bm, p_red_bcbm="10")
    assert any(x["tipo"] == "beneficio" and "não tem o benefício" in x["mensagem"] for x in r["regras"]), r
    sim.beneficios[n_bm] = {
        "codigoBeneficio": n_bm,
        "descricao": "Redução para serviços de contabilidade",
        "dataInicioVigencia": "2025-01-01T00:00:00",
        "dataFimVigencia": None,
        "tipoBeneficio": 2,
        "reducaoPercentualBC": 20.0,
        "aliquotaDiferenciada": None,
        "servicos": [
            {
                "codigoServico": f"{c_trib[:2]}.{c_trib[2:4]}.{c_trib[4:]}.000",
                "dataInicioVigencia": "2025-01-01T00:00:00",
            }
        ],
        "contribuintes": [
            {"tipoInscricao": 1, "inscricao": "99999999000191", "dataInicioVigencia": "2025-01-01T00:00:00"}
        ],
    }
    regras_prefeitura.limpar_cache()
    bm = next(x for x in regras(n_bm=n_bm, p_red_bcbm="10")["regras"] if x["tipo"] == "beneficio")
    assert bm["nivel"] == "aviso" and "CNPJ desta não está" in bm["mensagem"] and "20%" in bm["mensagem"], bm
    sim.beneficios[n_bm]["contribuintes"][0]["inscricao"] = cnpj
    regras_prefeitura.limpar_cache()
    bm = next(x for x in regras(n_bm=n_bm, p_red_bcbm="20")["regras"] if x["tipo"] == "beneficio")
    assert bm["nivel"] == "info", bm

    # Na emissão: os avisos vêm à parte, sem erro nem ciência, e a nota sai.
    ids = _linhas(api, [{"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}])
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert val["avisos"] == [] and val["linhas"][0]["erros"] == [], val
    assert {x["tipo"] for x in val["regras_prefeitura"]} == {"retencao"}, val["regras_prefeitura"]
    assert val["regras_prefeitura"][0]["origem"] == "tributação padrão"
    av = api.post(
        "/api/avulsa/validar", json={"nome": "A", "documento": TOMADOR_CNPJ, "valor": "10", "descricao": "a"}
    ).json()
    assert len(av["regras_prefeitura"]) == 1
    assert _emitir(api, ids)["emissoes"][0]["status"] == "autorizada"

    # ADN fora do ar: sem regras, com o motivo, e a validação continua.
    regras_prefeitura.limpar_cache()
    sim.fora_do_ar = True
    r = regras()
    assert r["regras"] == [] and r["mensagem"].startswith("Não foi possível conferir agora"), r
    assert api.post("/api/tabela/validar", json={"linha_ids": ids}).status_code == 200
    sim.fora_do_ar = False


# --- todas as rotas ---------------------------------------------------------------------------------------


def test_variaveis_na_descricao_e_relatorio(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """A descrição sai com as variáveis trocadas pela data da emissão; o relatório soma ISS, retenções e líquido."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, reg_ap_trib_sn="1")
    t = api.post(
        "/api/tributacoes",
        json={"nome": "Retido", "dados": {"tp_ret_issqn": "2", "p_aliq_iss": "2", "p_ret_irrf": "1,5"}},
    ).json()
    aba = api.post("/api/abas", json={"nome": "Retenção", "tributacao_id": t["id"]}).json()
    texto = "Honorários de {Mês}/{ano} (ref. {mes_anterior}, {competencia_anterior})"
    ids = _linhas(
        api,
        [
            {"nome": "X", "documento": TOMADOR_CNPJ, "valor": "1000", "descricao": texto},
            {"nome": "Y", "documento": TOMADOR_CPF, "valor": "200", "descricao": "Serviço de {mes_atual}"},
        ],
        aba["id"],
    )
    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]
    assert v[0]["erros"] == []
    assert any("{mes_atual}" in e for e in v[1]["erros"])
    nomes = [i["valor"] for i in api.get("/api/config/opcoes").json()["variaveis_descricao"]]
    assert "{mes}" in nomes and "{competencia_anterior}" in nomes

    ids = _linhas(
        api, [{"nome": "Y", "documento": TOMADOR_CNPJ, "valor": "200", "descricao": "Serviço {MES}"}], aba["id"]
    )
    ids += _linhas(api, [{"nome": "Z", "documento": TOMADOR_CPF, "valor": "300", "descricao": texto}])
    lote = _emitir(api, ids)
    assert lote["contagem"] == {"autorizada": 2}, lote
    e = lote["emissoes"][0]
    hoje = agora().date()
    esperado = variaveis.substituir(texto, hoje)
    assert "{" not in esperado and variaveis.MESES[hoje.month - 1].capitalize() in esperado
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CNPJ, valor="200.00")
    assert doc.dps("serv/cServ/xDescServ") == f"Serviço {variaveis.MESES[hoje.month - 1].upper()}"
    assert api.get(f"/api/emissoes/{e['id']}").json()["descricao"] == doc.dps("serv/cServ/xDescServ")
    outra = lote["emissoes"][1]
    assert api.get(f"/api/emissoes/{outra['id']}").json()["descricao"] == esperado
    # A tabela continua com as variáveis, para o mês que vem.
    linha = api.get("/api/tabela", params={"aba_id": aba["id"]}).json()["linhas"][0]
    assert linha["descricao"] == "Serviço {MES}"

    # Planilha das notas: retenção e líquido lidos do XML; a cancelada aparece com a situação.
    api.post(f"/api/emissoes/{outra['id']}/cancelar", json={"c_motivo": "2", "x_motivo": "Serviço não prestado"})
    r = api.get("/api/emissoes/relatorio")
    assert r.status_code == 200, r.text
    assert 'filename="notas-nfse-' in r.headers["content-disposition"]
    wb = load_workbook(io.BytesIO(r.content))
    assert wb.sheetnames == ["Notas"]
    notas = list(wb["Notas"].iter_rows(values_only=True))
    cab = notas[0]
    linhas_rel = [dict(zip(cab, ln, strict=True)) for ln in notas[1:]]
    assert len(linhas_rel) == 2
    retida = next(ln for ln in linhas_rel if ln["CNPJ/CPF"] == formatar_documento(TOMADOR_CNPJ))
    assert retida["Situação"] == "Autorizada"
    assert retida["IRRF retido"] == 3 and retida["ISS retido pelo tomador"] == 4
    assert retida["Total retido"] == 7 and retida["Valor líquido"] == 193
    cancelada = next(ln for ln in linhas_rel if ln["CNPJ/CPF"] == formatar_documento(TOMADOR_CPF))
    assert cancelada["Situação"] == "Cancelada" and cancelada["Valor do serviço"] == 300
    assert api.get("/api/emissoes/relatorio", params={"status": "rejeitada"}).status_code == 400
    assert api.get("/api/emissoes/relatorio", params={"formato": "pdf"}).status_code == 400


def test_locacao_de_imoveis_na_planilha_e_na_avulsa(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Locação de imóvel (99.03, NT 009) em lote pela planilha e pela nota avulsa, com o relatório de IBS/CBS."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, op_simp_nac="1", reg_ap_trib_sn=None, p_tot_trib_sn=None)
    dados = {
        "c_trib_nac": "990301",
        "c_trib_mun": None,
        "c_nbs": "110022000",
        "trib_issqn": "1",
        "ibscbs": True,
        "ibscbs_c_ind_op": "020101",
        "ibscbs_c_class_trib": "200027",
        "cst_pis_cofins": "01",
        "p_aliq_pis": "0,65",
        "p_aliq_cofins": "3",
    }
    r = api.post("/api/tributacoes", json={"nome": "Aluguéis", "dados": dados})
    assert r.status_code == 400 and "E0532" in r.text  # 99.xx sem ISSQN
    t = api.post("/api/tributacoes", json={"nome": "Aluguéis", "dados": dados | {"trib_issqn": "4"}}).json()
    aba = api.post("/api/abas", json={"nome": "Aluguéis", "tributacao_id": t["id"]}).json()
    imovel = {
        "cep": "88010400",
        "logradouro": "Rua das Flores",
        "numero": "120",
        "bairro": "Centro",
        "insc_imob_fisc": "123456",
        "venc": "10",
        "iptu": "150,00",
        "condominio": "400",
    }
    ids = _linhas(
        api,
        [
            {"nome": "X", "documento": TOMADOR_CNPJ, "valor": "3000", "descricao": "Aluguel {mes}", "locacao": imovel},
            {"nome": "Y", "documento": TOMADOR_CPF, "valor": "1000", "descricao": "Aluguel", "locacao": {}},
        ],
        aba["id"],
    )
    linhas = api.get("/api/tabela", params={"aba_id": aba["id"]}).json()["linhas"]
    assert linhas[0]["locacao"]["iptu"] == "150,00" and linhas[1]["locacao"] is None
    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]
    assert v[0]["erros"] == []
    assert any("CEP do imóvel" in e for e in v[1]["erros"])

    # Exportar e importar a aba levam as colunas do imóvel.
    xlsx = api.get("/api/tabela/exportar", params={"aba_id": aba["id"]}).content
    cab = next(load_workbook(io.BytesIO(xlsx)).active.iter_rows(values_only=True))
    assert "CEP do imóvel" in cab and "IPTU" in cab and "Condomínio" in cab
    r = api.post(
        "/api/tabela/importar",
        params={"aba_id": aba["id"], "modo": "substituir"},
        files={"arquivo": ("aluguel.xlsx", xlsx)},
    )
    assert r.status_code == 200, r.text
    linhas = r.json()["linhas"]
    assert linhas[0]["locacao"]["cep"] == "88010400" and linhas[0]["locacao"]["iptu"] == "150,00"

    lote = _emitir(api, [linhas[0]["id"]])
    doc = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="3000.00")
    assert doc.dps("serv/cServ/cTribNac") == "990301" and doc.dps("valores/trib/tribMun/tribISSQN") == "4"
    assert doc.dps("IBSCBS/imovel/gLocacao/vTotOper") == "3000.00"
    assert doc.dps("IBSCBS/imovel/gUnidImob/end/CEP") == "88010400"
    assert doc.t("IBSCBS/valores/vCalcAjusteBCLocImoveis") == "550.00"
    # vBC = 3000 - 550 (IPTU + condomínio) - PIS 19,50 - COFINS 90,00
    assert doc.t("IBSCBS/valores/vBC") == "2340.50"

    # Nota avulsa com copropriedade: o valor da nota é a parte do locador.
    nota = {
        "nome": "PESSOA FISICA",
        "documento": TOMADOR_CPF,
        "valor": "1500",
        "descricao": "Aluguel da sala",
        "tributacao_id": t["id"],
        "locacao": {"c_cib": "12345678", "p_copropriedade": "50", "condominio": "200"},
    }
    assert api.post("/api/avulsa/validar", json=nota).json()["linhas"][0]["erros"] == []
    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    e = api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0]
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CPF, valor="1500.00")
    assert doc.dps("IBSCBS/imovel/gLocacao/vTotOper") == "3000.00"
    assert doc.dps("IBSCBS/imovel/gUnidImob/cCIB") == "12345678"
    assert doc.t("IBSCBS/valores/vCalcAjusteBCLocImoveis") == "100.00"
    assert api.get(f"/api/emissoes/{e['id']}/copia").json()["nota"]["locacao"]["p_copropriedade"] == "50"

    # Relatório: valor da operação, ajustes, base, IBS e CBS por nota.
    wb = load_workbook(io.BytesIO(api.get("/api/emissoes/relatorio").content))
    notas = list(wb["Notas"].iter_rows(values_only=True))
    rel = [dict(zip(notas[0], ln, strict=True)) for ln in notas[1:]]
    primeira = next(ln for ln in rel if ln["CNPJ/CPF"] == formatar_documento(TOMADOR_CNPJ))
    assert primeira["Valor total da operação (imóvel)"] == 3000
    assert primeira["Ajustes da base do IBS/CBS"] == 550 and primeira["Base do IBS/CBS"] == 2340.5
    assert primeira["IBS"] and primeira["CBS"] and primeira["cClassTrib"] == "200027"
    segunda = next(ln for ln in rel if ln["CNPJ/CPF"] == formatar_documento(TOMADOR_CPF))
    assert segunda["Copropriedade (%)"] == 50

    # Onboarding com as notas de aluguel: a tributação e o imóvel de cada nota vêm para a tabela sugerida.
    xmls = [
        ("arquivos", (f"{x['id']}.xml", api.get(f"/api/emissoes/{x['id']}/xml").content, "application/xml"))
        for x in (lote["emissoes"][0], e)
    ]
    r = api.post("/api/onboarding/xmls", files=xmls).json()
    assert r["fiscal"]["c_trib_nac"] == "990301" and r["fiscal"]["trib_issqn"] == "4"
    assert r["fiscal"]["ibscbs"] and r["fiscal"]["ibscbs_c_ind_op"] == "020101"
    sugeridas = {ln["documento"]: ln["locacao"] for ln in r["linhas_sugeridas"]}
    assert sugeridas[TOMADOR_CNPJ]["cep"] == "88010400" and sugeridas[TOMADOR_CNPJ]["iptu"] == "150,00"
    assert sugeridas[TOMADOR_CPF] == {
        "c_cib": "12345678",
        "p_copropriedade": "50,00",
        "v_tot_oper": "3000,00",
        "condominio": "200,00",
        "c_mun": sugeridas[TOMADOR_CPF]["c_mun"],
    }


def test_locacao_de_bens_moveis_na_planilha_e_na_avulsa(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Locação de bens móveis (99.04.01, NT 009): planilha (um ou vários bens por linha), nota avulsa e onboarding."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, op_simp_nac="1", reg_ap_trib_sn=None, p_tot_trib_sn=None)
    assert api.get("/api/servicos/99.04.01").json()["nbs"][0]["c_ind_op"][0] == "010101"
    assert api.get("/api/ncm", params={"q": "rolos compressores"}).json()["itens"][0]["codigo"] == "84294000"
    dados = {
        "c_trib_nac": "990401",
        "c_trib_mun": None,
        "c_nbs": "111012000",
        "trib_issqn": "4",
        "ibscbs": True,
        "ibscbs_c_ind_op": "100301",
        "ibscbs_c_class_trib": "000001",
        "cst_pis_cofins": "01",
        "p_aliq_pis": "0,65",
        "p_aliq_cofins": "3",
    }
    r = api.post("/api/tributacoes", json={"nome": "Equipamentos", "dados": dados})
    assert r.status_code == 400 and "bem móvel" in r.text
    t = api.post(
        "/api/tributacoes", json={"nome": "Equipamentos", "dados": dados | {"ibscbs_c_ind_op": "010101"}}
    ).json()
    aba = api.post("/api/abas", json={"nome": "Equipamentos", "tributacao_id": t["id"]}).json()
    bens = {"ncm": "84295219; 8429.40.00", "bem": "Escavadeira; Rolo compactador", "quantidade": "1; 2"}
    ids = _linhas(
        api,
        [
            {"nome": "X", "documento": TOMADOR_CNPJ, "valor": "4800", "descricao": "Locação {mes}", "locacao": bens},
            {"nome": "Y", "documento": TOMADOR_CPF, "valor": "900", "descricao": "Locação", "locacao": {}},
            {"nome": "Z", "documento": TOMADOR_CPF, "valor": "900", "descricao": "Locação", "locacao": {"ncm": "1"}},
        ],
        aba["id"],
    )
    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]
    assert v[0]["erros"] == []
    assert any("E0963" in e for e in v[1]["erros"]) and any("8 dígitos" in e for e in v[2]["erros"])

    # Exportar e importar a aba levam as colunas dos bens (e não as do imóvel).
    xlsx = api.get("/api/tabela/exportar", params={"aba_id": aba["id"]}).content
    cab = next(load_workbook(io.BytesIO(xlsx)).active.iter_rows(values_only=True))
    assert "NCM do bem" in cab and "Quantidade" in cab and "CEP do imóvel" not in cab
    r = api.post(
        "/api/tabela/importar",
        params={"aba_id": aba["id"], "modo": "substituir"},
        files={"arquivo": ("equipamentos.xlsx", xlsx)},
    )
    assert r.status_code == 200, r.text
    linhas = r.json()["linhas"]
    assert linhas[0]["locacao"] == bens

    lote = _emitir(api, [linhas[0]["id"]])
    doc = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="4800.00")
    assert doc.dps("serv/cServ/cTribNac") == "990401" and doc.dps("IBSCBS/cIndOp") == "010101"
    assert doc.dps("IBSCBS/bensMoveis/cNCMBemMovel") == "84295219"
    assert doc.dps("IBSCBS/bensMoveis/xNCMBemMovel") == "Escavadeira"

    # Nota avulsa: NCM que a Sefin diz não existir é recusada (E0973); a com NCM válido sai.
    nota = {
        "nome": "PESSOA FISICA",
        "documento": TOMADOR_CPF,
        "valor": "350",
        "descricao": "Locação de andaimes",
        "tributacao_id": t["id"],
        "locacao": {"ncm": "73084000", "bem": "Andaime tubular", "quantidade": "20"},
    }
    assert api.post("/api/avulsa/validar", json=nota).json()["linhas"][0]["erros"] == []
    sim.ncm_inexistentes.add("73084000")
    r = api.post("/api/avulsa", json=nota)
    api.worker.processar_lote(r.json()["id"])
    e = api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0]
    assert e["status"] == "rejeitada" and "E0973" in str(e)
    sim.ncm_inexistentes.clear()
    r = api.post("/api/avulsa", json=nota)
    api.worker.processar_lote(r.json()["id"])
    e = api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0]
    doc = _conferir_nota(api, sim, e, documento=TOMADOR_CPF, valor="350.00")
    assert doc.dps("IBSCBS/bensMoveis/qtdNCMBemMovel") == "20"
    assert api.get(f"/api/emissoes/{e['id']}/copia").json()["nota"]["locacao"]["ncm"] == "73084000"
    assert api.get(f"/api/emissoes/{e['id']}/pdf").status_code == 200
    wb = load_workbook(io.BytesIO(api.get("/api/emissoes/relatorio").content))
    notas = list(wb["Notas"].iter_rows(values_only=True))
    rel = [dict(zip(notas[0], ln, strict=True)) for ln in notas[1:]]
    assert {r["Bens móveis locados (NCM x quantidade)"] for r in rel if r["Situação"] == "Autorizada"} == {
        "8429.52.19 x1; 8429.40.00 x2",
        "7308.40.00 x20",
    }

    # A coluna dos bens fica no fim e só existe com nota de locação de bens: as outras não mudam de lugar.
    assert notas[0][-1] == "Bens móveis locados (NCM x quantidade)"
    sem_bens = relatorio.csv_bytes([]).decode("utf-8-sig").strip().split(";")
    assert sem_bens == list(notas[0][:-1]) and sem_bens[-1] == "Chave de acesso"

    # Onboarding com as notas: a tributação 99.04.01 e os bens de cada nota vêm para a tabela sugerida.
    xmls = [
        ("arquivos", (f"{x['id']}.xml", api.get(f"/api/emissoes/{x['id']}/xml").content, "application/xml"))
        for x in (lote["emissoes"][0], e)
    ]
    r = api.post("/api/onboarding/xmls", files=xmls).json()
    assert r["fiscal"]["c_trib_nac"] == "990401" and r["fiscal"]["ibscbs_c_ind_op"] == "010101"
    sugeridas = {ln["documento"]: ln["locacao"] for ln in r["linhas_sugeridas"]}
    assert sugeridas[TOMADOR_CNPJ]["ncm"] == "84295219; 84294000"
    assert sugeridas[TOMADOR_CPF] == {"ncm": "73084000", "bem": "Andaime tubular", "quantidade": "20"}


def test_todas_as_rotas(api, sim, chamadas, pfx_bytes, nfse_exemplo_bytes):
    """Chama cada rota da API pelo menos uma vez num uso completo; rota nova sem teste faz este teste falhar."""

    def ok(r: httpx.Response, status: int = 200) -> httpx.Response:
        assert r.status_code == status, f"{r.request.method} {r.request.url} → {r.status_code}: {r.text[:500]}"
        return r

    # Público e sessão
    assert ok(api.get("/api/saude")).json()["administrador_criado"] is True
    assert ok(api.get("/api/auth/sessao")).json()["usuario"]["email"] == ADMIN_EMAIL
    ok(api.get("/api/auth/conta"))
    ok(api.post("/api/auth/sair"))
    ok(api.get("/api/status"), 401)
    ok(api.post("/api/auth/entrar", json={"email": ADMIN_EMAIL, "senha": ADMIN_SENHA}))
    ok(api.post("/api/auth/primeiro-acesso", json={"email": "x@x.com", "senha": "outra-senha-123"}), 409)
    ok(api.post("/api/auth/esqueci", json={"email": ADMIN_EMAIL}), 404)  # sem e-mail configurado
    ok(api.get("/api/suporte/passe"), 404)  # avisos e conversa só na hospedagem

    # Conta: senha e 2FA
    nova = ADMIN_SENHA + "-nova"
    ok(api.post("/api/auth/senha", json={"senha_atual": ADMIN_SENHA, "nova_senha": nova}))
    segredo = ok(api.post("/api/auth/2fa/iniciar", json={"senha": nova})).json()["segredo"]
    ok(api.post("/api/auth/2fa/ativar", json={"codigo": auth.totp_agora(segredo)}))
    ok(api.post("/api/auth/2fa/desativar", json={"senha": nova, "codigo": "000000"}), 400)
    # Preferências de tela: só as chaves conhecidas, com o tipo certo; voltam na sessão.
    colunas = ["valor", "nome", "documento", "descricao", "situacao"]
    prefs = ok(
        api.put("/api/auth/preferencias", json={"aviso_2fa_dispensado": True, "colunas_tabela": colunas, "x": 1})
    )
    assert prefs.json() == {"aviso_2fa_dispensado": True, "colunas_tabela": colunas}
    ok(api.put("/api/auth/preferencias", json={"colunas_tabela": ["nome"]}))  # incompleta: ignorada
    assert ok(api.get("/api/auth/sessao")).json()["preferencias"]["colunas_tabela"] == colunas
    # As colunas opcionais (competência, informações adicionais) também entram na ordem arrastada.
    com_opcionais = ["competencia", *colunas[:2], "info_adicional", *colunas[2:]]
    prefs = ok(api.put("/api/auth/preferencias", json={"colunas_tabela": com_opcionais})).json()
    assert prefs["colunas_tabela"] == com_opcionais
    ok(api.put("/api/auth/preferencias", json={"colunas_tabela": [*colunas, "competencia", "competencia"]}))  # repetida
    assert ok(api.get("/api/auth/sessao")).json()["preferencias"]["colunas_tabela"] == com_opcionais
    ok(api.put("/api/auth/preferencias", json={"colunas_tabela": colunas}))
    larguras = {"valor": 200, "loc:iptu": 30, "descricao": 5000, "x y": 100, "nome": "largo"}
    prefs = ok(api.put("/api/auth/preferencias", json={"larguras_colunas_tabela": larguras})).json()
    assert prefs["larguras_colunas_tabela"] == {"valor": 200, "loc:iptu": 70, "descricao": 900}
    prefs = ok(api.put("/api/auth/preferencias", json={"larguras_colunas_tabela": None})).json()
    assert "larguras_colunas_tabela" not in prefs
    prefs = ok(
        api.put("/api/auth/preferencias", json={"colunas_opcionais_tabela": {"competencia": True, "x": True}})
    ).json()
    assert prefs["colunas_opcionais_tabela"] == {"competencia": True}

    larguras = {"ext:c_pais": 180, "loc:nome_bem": 200}
    prefs = ok(api.put("/api/auth/preferencias", json={"larguras_colunas_tabela": larguras})).json()
    assert prefs["larguras_colunas_tabela"] == larguras
    grupos = {"loc_identificacao": True, "loc_outras": False}
    prefs = ok(api.put("/api/auth/preferencias", json={"colunas_opcionais_tabela": grupos})).json()
    assert prefs["colunas_opcionais_tabela"] == grupos

    # Cadastro de bens para locação
    bem = {"tipo": "equipamento", "nome": "Andaime", "dados": {"ncm": "7308.40.00"}}
    bem_id = ok(api.post("/api/bens", json=bem)).json()["id"]
    ok(api.put(f"/api/bens/{bem_id}", json=bem))
    ok(api.put("/api/bens/999", json=bem), 404)
    assert [b["id"] for b in ok(api.get("/api/bens")).json()] == [bem_id]
    csv_bens = b"Nome na planilha;NCM\nAndaime;73084000\n"
    assert ok(api.post("/api/bens/importar", files={"arquivo": ("b.csv", csv_bens)})).json()["alterados"] == 1
    ok(api.delete(f"/api/bens/{bem_id}"))

    # Usuários e convite
    convite = ok(api.post("/api/usuarios", json={"email": "op@exemplo.com.br", "nome": "Op"})).json()
    token = convite["link"].split("token=")[1]
    usuarios = ok(api.get("/api/usuarios")).json()
    op_id = next(u["id"] for u in usuarios if u["email"] == "op@exemplo.com.br")
    ok(api.put(f"/api/usuarios/{op_id}", json={"nome": "Operador"}))
    with TestClient(api.app) as op:
        assert op.post("/api/auth/convite/ver", json={"token": token}).json()["email"] == "op@exemplo.com.br"
        assert op.post("/api/auth/convite", json={"token": token, "senha": "operador-senha-1"}).status_code == 200
        assert op.put("/api/config", json={}).status_code == 403  # operador não mexe em configurações
    for caminho, corpo in (
        ("/api/auth/convite/ver", {"token": "x"}),
        ("/api/auth/convite", {"token": "x", "senha": "s" * 12}),
    ):
        assert api.post(caminho, json=corpo).status_code in (400, 404, 410)
    ok(api.post(f"/api/usuarios/{op_id}/redefinir", json={}))
    # Excluir: só depois de desativado; a auditoria guarda o e-mail.
    ok(api.post("/api/usuarios", json={"email": "sai@exemplo.com.br", "nome": "Sai"}))
    sai_id = next(u["id"] for u in ok(api.get("/api/usuarios")).json() if u["email"] == "sai@exemplo.com.br")
    ok(api.delete(f"/api/usuarios/{sai_id}"), 409)
    ok(api.put(f"/api/usuarios/{sai_id}", json={"ativo": False}))
    ok(api.delete(f"/api/usuarios/{sai_id}"))
    assert sai_id not in {u["id"] for u in ok(api.get("/api/usuarios")).json()}
    ok(api.get("/api/auditoria"))
    # Assinatura da hospedagem: sem o painel (instalação própria) não há nada a confirmar.
    assert ok(api.get("/api/assinatura")).json() == {"disponivel": False, "pode_confirmar": True}
    ok(api.post("/api/assinatura/confirmar"), 404)
    ok(api.post("/api/assinatura/recusar"), 404)
    # Versão e atualizações: fora do iniciar.bat não há atualização pela tela.
    assert ok(api.get("/api/atualizacoes")).json()["versao_atual"] == config.APP_VERSION
    ok(api.put("/api/atualizacoes/automatica", json={"automatica": True}), 404)
    ok(api.post("/api/atualizacoes/aplicar"), 404)

    # Onboarding e configurações
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ok(api.get("/api/status"))
    cfg = ok(api.get("/api/config")).json()
    ok(api.put("/api/config", json={"fiscal": cfg["fiscal"]}))
    ok(api.get("/api/config/opcoes"))
    assert "4205407" in [m["codigo"] for m in ok(api.get("/api/municipios", params={"q": "florian"})).json()]
    assert ok(api.get("/api/servicos", params={"q": "contabilidade"})).json()[0]["codigo"] == "171901"
    assert ok(api.get("/api/servicos/17.19.01")).json()["nbs"][0]["codigo"] == "113022100"
    ok(api.get("/api/servicos/999999"), 404)
    assert ok(api.get("/api/ncm", params={"q": "8429.40"})).json()["itens"][0]["codigo"] == "84294000"
    assert (
        ok(api.post("/api/config/conferir-servico", json={"c_trib_nac": "171901"})).json()["situacao"] == "encontrado"
    )
    assert ok(api.post("/api/config/regras-prefeitura", json={"tributacao": {"c_trib_nac": "171901"}})).json()[
        "municipio"
    ]
    assert ok(api.post("/api/config/testar-conexao")).json()["ok"] is True
    ok(api.post("/api/logs/cliente", json={"mensagem": "teste de log do navegador"}))

    # Clientes (BrasilAPI simulada)
    ok(api.post("/api/clientes/importar-xmls", files=[("arquivos", ("n.xml", nfse_exemplo_bytes))]))
    assert ok(api.get("/api/clientes", params={"q": "EXEMPLO"})).json()
    pag = ok(api.get("/api/clientes", params={"q": "EXEMPLO", "pagina": 1, "por_pagina": 1})).json()
    assert pag["total"] >= 1 and len(pag["itens"]) == 1 and pag["pagina"] == 1
    ok(api.get(f"/api/clientes/{TOMADOR_CNPJ}"))
    ok(api.post(f"/api/clientes/{TOMADOR_CNPJ}/consultar"))
    ok(api.put(f"/api/clientes/{TOMADOR_CPF}", json={"nome": "PESSOA FISICA"}))
    ok(api.post("/api/clientes/consultar-pendentes", json={"documentos": ["11444777000161"]}))
    ok(api.delete(f"/api/clientes/{TOMADOR_CPF}"))
    assert ok(api.get("/api/cep/88010-000")).json()["c_mun"] == "4205407"
    ok(api.get("/api/cep/99999999"), 404)
    ok(api.get("/api/cep/123"), 400)

    # Notas já emitidas pelo Ambiente Nacional (produção; as notas deste teste são de homologação: nada a importar)
    ok(api.post("/api/importacao-adn", json={"modo": "completa"}))
    for leitor in importacao_adn._por_empresa.values():
        if leitor._thread:
            leitor._thread.join(10)
    assert ok(api.get("/api/importacao-adn")).json()["estado"]["completa"] is True
    ok(api.post("/api/importacao-adn/parar"))
    ok(api.post("/api/importacao-adn/aplicar", json={"grupos": []}), 400)  # nenhuma nota lida
    # As próprias notas para a aba Emissões (nada a trazer: as deste teste são de homologação)
    assert ok(api.get("/api/notas-adn")).json()["permitida"] is True
    ok(api.post("/api/notas-adn", json={"cadastrar_clientes": True}))
    for imp in notas_adn._por_empresa.values():
        if imp._thread:
            imp._thread.join(10)
    assert ok(api.get("/api/notas-adn")).json()["estado"]["completa"] is True
    ok(api.post("/api/notas-adn/parar"))

    # Tributações, abas e tabela
    t = ok(api.post("/api/tributacoes", json={"nome": "Outra", "dados": {"c_trib_nac": "010101"}})).json()
    ok(api.put(f"/api/tributacoes/{t['id']}", json={"nome": "Outra 2", "dados": {"c_trib_nac": "010101"}}))
    ok(api.put("/api/tributacoes/padrao", json={"nome": "Outra 2"}), 400)  # nome de outra tributação
    ok(api.put("/api/tributacoes/padrao", json={"nome": "  Normal   do mês "}))
    assert ok(api.get("/api/tributacoes")).json()["padrao_nome"] == "Normal do mês"
    ok(api.post("/api/tributacoes", json={"nome": "Normal do mês", "dados": {}}), 400)
    ok(api.put("/api/tributacoes/padrao", json={"nome": "Tributação padrão"}))
    assert ok(api.get("/api/tributacoes")).json()["padrao_nome"] == "Tributação padrão"
    ok(api.post("/api/tributacoes/aliquota-iss", json={"tributacao_id": t["id"], "p_aliq_iss": "2"}))
    aba = ok(api.post("/api/abas", json={"nome": "Extra", "tributacao_id": t["id"]})).json()
    ok(api.put(f"/api/abas/{aba['id']}", json={"nome": "Extra 2", "tributacao_id": t["id"]}))
    ok(api.get("/api/abas"))
    ok(api.get("/api/tabela", params={"aba_id": aba["id"]}))
    csv = f"Nome;CNPJ;Valor;Descrição\nX;{TOMADOR_CNPJ};10,00;teste\n".encode()
    ok(api.post("/api/tabela/importar", params={"aba_id": aba["id"]}, files={"arquivo": ("t.csv", csv)}))
    assert ok(api.get("/api/tabela/exportar", params={"formato": "csv", "aba_id": aba["id"]})).content
    linhas = api.get("/api/tabela", params={"aba_id": aba["id"]}).json()["linhas"]
    linhas[0]["descricao"] = "teste editado na grade"
    ids_aba = _linhas(api, linhas, aba["id"])
    ok(api.post("/api/tabela/validar", json={"linha_ids": ids_aba}))

    # Emissão em lote, nota avulsa e lote cancelado
    lote = _emitir(api, ids_aba)
    assert lote["contagem"] == {"autorizada": 1}
    ok(api.get("/api/lotes"))
    ok(api.post("/api/avulsa/validar", json={"documento": TOMADOR_CPF, "nome": "P", "valor": "5", "descricao": "x"}))
    futura = {"documento": TOMADOR_CPF, "nome": "P", "valor": "5", "descricao": "x", "d_compet": "01/01/2999"}
    assert "E0015" in ok(api.post("/api/avulsa/validar", json=futura)).json()["linhas"][0]["erros"][0]
    previa = ok(
        api.post("/api/avulsa/previa", json={"documento": TOMADOR_CPF, "nome": "P", "valor": "5", "descricao": "x"})
    )
    assert previa.content.startswith(b"%PDF")
    ok(api.post("/api/tributacoes/previa", json={"dados": {"c_trib_nac": "171901"}, "valor": "100"}))
    avulsa = ok(api.post("/api/avulsa", json={"documento": TOMADOR_CPF, "nome": "P", "valor": "5", "descricao": "x"}))
    pendente = ok(api.post("/api/lotes", json={"linha_ids": ids_aba})).json()
    ok(api.post(f"/api/lotes/{pendente['id']}/cancelar"))
    api.worker.processar_lote(pendente["id"])
    cancelado = api.get(f"/api/lotes/{pendente['id']}").json()
    assert cancelado["status"] == "cancelado" and cancelado["contagem"] == {"nao_enviada": 1}, cancelado
    nao_enviada = cancelado["emissoes"][0]
    assert nao_enviada["pode_excluir"], nao_enviada
    api.worker.processar_lote(avulsa.json()["id"])

    # Emissões: consulta, downloads, verificar, cancelar, situação e sincronização
    itens = ok(api.get("/api/emissoes", params={"status": "autorizada"})).json()["itens"]
    assert len(itens) == 2
    eid = itens[0]["id"]
    ok(api.get(f"/api/emissoes/{eid}"))
    copia = ok(api.get(f"/api/emissoes/{eid}/copia")).json()
    assert copia["valor"] and copia["tributacao"]["tipo"] in ("padrao", "predefinida", "propria")
    hist = ok(api.get("/api/avulsa/historico", params={"documento": TOMADOR_CPF})).json()
    assert any(d["texto"] == "x" and d["do_tomador"] for d in hist["descricoes"])
    ok(api.get(f"/api/emissoes/{eid}/xml"))
    ok(api.get(f"/api/emissoes/{eid}/pdf"))
    ok(api.post(f"/api/emissoes/{eid}/verificar"), 400)  # só para resultado incerto
    ok(api.post(f"/api/emissoes/{eid}/situacao"))
    excl = ok(api.post("/api/emissoes/excluir", json={"ids": [eid, nao_enviada["id"]]})).json()
    assert excl == {"excluidas": 1, "ignoradas": 1}, excl  # a autorizada fica
    ok(api.get(f"/api/emissoes/{nao_enviada['id']}"), 404)
    ok(api.get(f"/api/lotes/{pendente['id']}"), 404)  # lote sem nenhuma nota some junto
    d = ok(api.post(f"/api/emissoes/{eid}/cancelar", json={"c_motivo": "2", "x_motivo": "Serviço não prestado"}))
    ok(api.get(f"/api/emissoes/{eid}/eventos/{d.json()['eventos'][0]['id']}/xml"))
    ok(api.post("/api/sincronizacao", params={"forcar": True}))
    if eventos_service.sincronizador()._thread:
        eventos_service.sincronizador()._thread.join(10)
    ok(api.get("/api/sincronizacao"))
    z = ok(api.post("/api/emissoes/zip", json={"ids": [i["id"] for i in itens], "conteudo": "ambos"}))
    assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 5  # 2 XML + 1 evento + 2 PDF
    z = ok(api.get("/api/emissoes/zip", params={"conteudo": "pdf", "ambiente": "2"}))  # todas as do filtro
    assert len(zipfile.ZipFile(io.BytesIO(z.content)).namelist()) == 2
    rel = ok(api.get("/api/emissoes/relatorio", params={"formato": "csv"}))
    assert rel.content.decode("utf-8-sig").count("\n") == 3  # cabeçalho + 2 notas
    sel = ok(api.post("/api/emissoes/relatorio", json={"ids": [itens[0]["id"], itens[0]["id"]], "formato": "csv"}))
    assert sel.content.decode("utf-8-sig").count("\n") == 2  # cabeçalho + a nota marcada (repetida entra uma vez)
    assert "selecionadas" in sel.headers["content-disposition"]
    ok(api.post("/api/emissoes/relatorio", json={"ids": []}), 400)
    ok(api.post("/api/emissoes/relatorio", json={"ids": [itens[0]["id"]], "formato": "pdf"}), 400)
    assert sim.rejeicoes == []

    # API de integração e webhooks
    _fluxo_api_v1(api, sim)
    _fluxo_asaas(api, sim)
    _fluxo_stripe(api, sim)

    # Várias empresas e procuração
    _fluxo_varias_empresas(api, sim)

    # Limpeza e diagnóstico
    ok(api.delete(f"/api/abas/{aba['id']}"))
    ok(api.delete(f"/api/tributacoes/{t['id']}"))
    assert ok(api.get("/api/diagnostico")).content.startswith(b"PK")

    faltando = sorted({f"{m} {p}" for (m, _), p in api.app_rotas.items()} - chamadas)
    assert faltando == [], f"Rotas sem teste ponta a ponta: {faltando}"


def test_api_de_integracao(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _fluxo_api_v1(api, sim)


def test_conector_asaas(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _fluxo_asaas(api, sim)


def test_conector_stripe(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _fluxo_stripe(api, sim)


def test_varias_empresas_e_procuracao(api, sim, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _fluxo_varias_empresas(api, sim)
    # A empresa 1 continua com a numeração dela.
    assert api.get("/api/config", headers={"X-Empresa": "1"}).json()["proximo_ndps_homologacao"] == 1


def test_hospedagem_sem_varias_empresas(api, pfx_bytes, nfse_exemplo_bytes, monkeypatch):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    monkeypatch.setenv("FLY_APP_NAME", "emp-x")
    assert api.get("/api/empresas").json()["disponivel"] is False
    cert = api.post(
        "/api/certificados", files={"arquivo": ("c.pfx", _gerar_pfx(CNPJ_FILIAL, SENHA_PFX))}, data={"senha": SENHA_PFX}
    )
    r = api.post("/api/empresas", json={"certificado_id": cert.json()["id"]})
    assert r.status_code == 403
    monkeypatch.setenv("EMISSOR_LIMITE_EMPRESAS", "2")
    assert api.post("/api/empresas", json={"certificado_id": cert.json()["id"]}).status_code == 200


def test_migracao_do_banco_de_uma_empresa(api, pfx_bytes, nfse_exemplo_bytes):
    """Banco de antes das várias empresas (cliente com chave só pelo documento, nome de tributação único, sem
    empresa_id) abre com tudo na empresa 1, a mesma numeração e cópia do banco em data/backups."""
    import sqlite3

    from emissor import db

    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    nota = _emitir_na(api, 1, TOMADOR_CNPJ, "10.00")
    assert nota["status"] == "autorizada"
    api.post("/api/tributacoes", json={"nome": "Antiga", "dados": {"c_trib_nac": "010101"}})
    antes = api.get("/api/config").json()
    clientes_antes = {c["documento"] for c in api.get("/api/clientes").json()}
    db.reset_engine()
    con = sqlite3.connect(config.DB_FILE)
    with con:
        colunas = [r[1] for r in con.execute('PRAGMA table_info("cliente")') if r[1] != "empresa_id"]
        lista = ", ".join(colunas)
        con.execute("ALTER TABLE cliente RENAME TO c_velha")
        con.execute(
            f"CREATE TABLE cliente ({', '.join(c + (' PRIMARY KEY' if c == 'documento' else '') for c in colunas)})"
        )
        con.execute(f"INSERT INTO cliente ({lista}) SELECT {lista} FROM c_velha")
        con.execute("DROP TABLE c_velha")
        for t in db.TABELAS_DA_EMPRESA:
            con.execute(f"UPDATE {t} SET empresa_id = NULL")
        con.execute("DROP INDEX ix_tributacao_nome")
        con.execute("CREATE UNIQUE INDEX ix_tributacao_nome ON tributacao (nome)")
        con.execute("UPDATE configuracao SET certificado_id = NULL, cnpj = NULL")
        con.execute("DELETE FROM migracao")
    con.close()
    db.engine()
    assert list((config.DATA_DIR / "backups").glob("emissor-antes-varias-empresas-*.db"))
    assert api.get("/api/config").json()["proximo_ndps_homologacao"] == antes["proximo_ndps_homologacao"]
    assert {c["documento"] for c in api.get("/api/clientes").json()} == clientes_antes
    assert api.get(f"/api/emissoes/{nota['id']}/xml").status_code == 200
    assert api.get("/api/status").json()["pronto_para_emitir"] is True
    assert _emitir_na(api, 1, TOMADOR_CNPJ, "11.00")["n_dps"] == antes["proximo_ndps_homologacao"]
    # Nome da tributação deixou de ser único na instalação (passa a ser por empresa).
    filial = _nova_empresa(api, _gerar_pfx(CNPJ_FILIAL, SENHA_PFX))
    r = _como(api, filial["id"]).post("/api/tributacoes", json={"nome": "Antiga", "dados": {"c_trib_nac": "010101"}})
    assert r.status_code == 200, r.text


def test_opcoes_da_instalacao_criadas_por_duas_requisicoes_ao_mesmo_tempo(api, monkeypatch):
    """Duas requisições na primeira abertura não acharam a linha de ``instancia`` e as duas tentaram criá-la
    (UNIQUE constraint failed: instancia.id, erro 500 em GET /api/clientes numa instalação própria)."""
    from sqlmodel import Session

    from emissor import db

    with sessao() as s:
        db.obter_instancia(s)  # a outra requisição já criou a linha
    get_original = Session.get
    vezes = {"n": 0}

    def get_atrasado(self, modelo, ident, *a, **kw):
        if modelo is db.Instancia and vezes["n"] == 0:
            vezes["n"] += 1
            return None  # esta requisição leu antes de a outra gravar
        return get_original(self, modelo, ident, *a, **kw)

    monkeypatch.setattr(Session, "get", get_atrasado)
    with sessao() as s:
        assert db.obter_instancia(s).id == 1
    assert vezes["n"] == 1


def _tributacao_de_aluguel(api, **campos) -> dict:
    dados = {
        "c_trib_nac": "990301",
        "c_trib_mun": None,
        "c_nbs": "110021000",
        "trib_issqn": "4",
        "ibscbs": True,
        "ibscbs_c_ind_op": "020101",
        "ibscbs_c_class_trib": "200027",
        "cst_pis_cofins": "01",
        "p_aliq_pis": "0,65",
        "p_aliq_cofins": "3",
    }
    r = api.post("/api/tributacoes", json={"nome": "Temporada", "dados": dados | campos})
    assert r.status_code == 200, r.text
    return r.json()


def test_cadastro_de_bens_e_estrangeiro_na_mesma_aba(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """O imóvel vem do cadastro pelo nome; brasileiro e estrangeiro saem da mesma aba, sem repetir o valor em Real."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, op_simp_nac="1", reg_ap_trib_sn=None, p_tot_trib_sn=None)
    endereco = {"cep": "88010-400", "logradouro": "Rua das Flores", "numero": "120", "c_mun": "4205407"}

    # Cadastro: o que falta é recusado com a mesma regra da nota.
    r = api.post("/api/bens", json={"tipo": "imovel", "nome": "Chalé 1", "dados": {"logradouro": "Rua"}})
    assert r.status_code == 400 and "CEP do imóvel" in r.text
    assert api.post("/api/bens", json={"tipo": "imovel", "nome": "A; B", "dados": endereco}).status_code == 400
    assert api.post("/api/bens", json={"tipo": "barco", "nome": "A", "dados": endereco}).status_code == 400
    r = api.post("/api/bens", json={"tipo": "equipamento", "nome": "Betoneira", "dados": {"ncm": "00000000"}})
    assert r.status_code == 400 and "E0973" in r.text
    r = api.post("/api/bens", json={"tipo": "imovel", "nome": "Chalé 1", "dados": endereco | {"p_copropriedade": 100}})
    assert r.status_code == 200, r.text
    chale = r.json()
    assert chale["dados"] == endereco | {"cep": "88010400"} and chale["municipio"] == "Florianópolis / SC"
    assert api.post("/api/bens", json={"tipo": "imovel", "nome": "chale 1", "dados": endereco}).status_code == 400
    meio = {"c_cib": "12345678", "p_copropriedade": "50"}
    assert api.post("/api/bens", json={"tipo": "imovel", "nome": "Sala 2", "dados": meio}).status_code == 200

    exterior = {
        "comex_md_prestacao": "2",
        "comex_vinc_prest": "0",
        "comex_tp_moeda": "790",
        "comex_mec_af_p": "01",
        "comex_mec_af_t": "01",
        "comex_mov_temp_bens": "1",
        "comex_mdic": "0",
    }
    t = _tributacao_de_aluguel(api, **exterior)
    aba = api.post("/api/abas", json={"nome": "Temporada", "tributacao_id": t["id"]}).json()
    # Aba ainda vazia: a exportação já sai com as colunas do bem e do tomador no exterior.
    vazia = api.get("/api/tabela/exportar", params={"aba_id": aba["id"], "formato": "csv"}).text
    assert ";Imóvel;" in vazia and "País do tomador" in vazia
    hospede = {
        "c_pais": "Estados Unidos",
        "nif": "98-7654321",
        "logradouro": "5th Avenue",
        "numero": "100",
        "bairro": "Manhattan",
        "cidade": "New York",
        "estado": "NY",
        "c_end_post": "10001",
    }
    base = {"descricao": "Hospedagem", "documento": TOMADOR_CPF, "nome": "MARIA EXEMPLO"}
    ids = _linhas(
        api,
        [
            base | {"valor": "1000", "locacao": {"nome_bem": "chalé 1", "iptu": "50"}},
            {
                "nome": "JOHN SAMPLE",
                "documento": "",
                "valor": "1500",
                "descricao": "Hospedagem",
                "locacao": {"nome_bem": "Chalé 1"},
                "exterior": hospede,
            },
            base | {"valor": "800", "locacao": {"nome_bem": "Sala 2"}},
            base | {"valor": "800", "locacao": {"nome_bem": "Chalé 9"}},
            base | {"valor": "800", "locacao": {"nome_bem": "Chalé 1", "cep": "88010400"}},
            base | {"valor": "800", "locacao": {"nome_bem": "Chalé 1; Sala 2"}},
            base | {"valor": "800", "documento": "", "locacao": {"nome_bem": "Chalé 1"}},
        ],
        aba["id"],
    )
    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]
    assert [x["erros"] for x in v[:3]] == [[], [], []]
    assert v[3]["erros"] == ["“Chalé 9” não está no cadastro de bens. Cadastre em Bens ou escolha um da lista."]
    assert len(v[4]["erros"]) == 1 and "deixe só um dos dois" in v[4]["erros"][0]
    assert v[5]["erros"] == ["Um imóvel por nota: separe os imóveis em linhas diferentes."]
    # Só o nome, sem CPF: a mensagem lembra das colunas do exterior.
    assert len(v[6]["erros"]) == 1 and "preencha as colunas do exterior" in v[6]["erros"][0]

    # Trocar o nome no cadastro troca nas linhas; os usos contam as linhas.
    r = api.put(f"/api/bens/{chale['id']}", json={"tipo": "imovel", "nome": "Chalé Azul", "dados": endereco})
    assert r.status_code == 200 and r.json()["linhas"] == 5
    linhas = api.get("/api/tabela", params={"aba_id": aba["id"]}).json()["linhas"]
    assert linhas[0]["locacao"]["nome_bem"] == "Chalé Azul" and linhas[5]["locacao"]["nome_bem"] == "Chalé Azul; Sala 2"

    # Exportar e importar levam o nome do bem.
    xlsx = api.get("/api/tabela/exportar", params={"aba_id": aba["id"]}).content
    r = api.post(
        "/api/tabela/importar",
        params={"aba_id": aba["id"], "modo": "substituir"},
        files={"arquivo": ("temporada.xlsx", xlsx)},
    )
    assert any("Imóvel" in i for i in r.json()["informacoes"])
    linhas = r.json()["linhas"]
    assert linhas[0]["locacao"] == {"nome_bem": "Chalé Azul", "iptu": "50"}

    lote = _emitir(api, [ln["id"] for ln in linhas[:3]])
    doc = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CPF, valor="1000.00")
    assert doc.dps("IBSCBS/imovel/gUnidImob/end/xLgr") == "Rua das Flores"
    assert doc.dps("serv/comExt/tpMoeda") is None  # brasileiro: sem comércio exterior
    fora = lote["emissoes"][1]
    assert fora["status"] == "autorizada", fora.get("erro")
    doc = NFSeDoc.from_bytes(api.get(f"/api/emissoes/{fora['id']}/xml").content)
    assert doc.dps("serv/comExt/tpMoeda") == "790" and doc.dps("serv/comExt/vFatura") == "1500.00"
    assert doc.dps("IBSCBS/imovel/gUnidImob/end/CEP") == "88010400"
    doc = _conferir_nota(api, sim, lote["emissoes"][2], documento=TOMADOR_CPF, valor="800.00")
    assert doc.dps("IBSCBS/imovel/gUnidImob/cCIB") == "12345678"
    assert doc.dps("IBSCBS/imovel/gLocacao/vTotOper") == "1600.00"
    copia = api.get(f"/api/emissoes/{lote['emissoes'][0]['id']}/copia").json()["nota"]["locacao"]
    assert copia["logradouro"] == "Rua das Flores" and "nome_bem" not in copia

    # Nota avulsa para fora do Brasil em Real: o valor na moeda também é o da nota.
    avulsa = {
        "valor": "900",
        "descricao": "Hospedagem",
        "tributacao_id": t["id"],
        "locacao": endereco,
        "tomador_exterior": {**hospede, "nome": "JOHN SAMPLE", "c_pais": "US"},
    }
    r = api.post("/api/avulsa", json=avulsa)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    e = api.get(f"/api/lotes/{r.json()['id']}").json()["emissoes"][0]
    assert e["status"] == "autorizada", e.get("erro")
    doc = NFSeDoc.from_bytes(api.get(f"/api/emissoes/{e['id']}/xml").content)
    assert doc.dps("serv/comExt/vFatura") == "900.00"

    # Excluído do cadastro: a linha acusa na conferência; a nota já emitida não muda.
    assert api.delete(f"/api/bens/{chale['id']}").status_code == 200
    assert api.delete(f"/api/bens/{chale['id']}").status_code == 404
    v = api.post("/api/tabela/validar", json={"linha_ids": [linhas[0]["id"]]}).json()["linhas"]
    assert "não está no cadastro" in v[0]["erros"][0]


def test_equipamentos_do_cadastro_na_planilha(api, sim, pfx_bytes, nfse_exemplo_bytes):
    """Locação de bens móveis (99.04.01) com os equipamentos do cadastro, vários na mesma nota, e a importação dele."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    _regime(api, op_simp_nac="1", reg_ap_trib_sn=None, p_tot_trib_sn=None)
    csv = (
        "Nome na planilha;Tipo;CEP;Endereço;Número;Município;NCM;Descrição na nota\r\n"
        "Gerador;Equipamento;;;;;8502.11.10;Grupo gerador a diesel, 10 kVA\r\n"
        "Andaime;;;;;;73084000;\r\n"
        "Sala 1;Imóvel;88010-400;Rua das Flores;45;Florianópolis / SC;;\r\n"
        "Sala 2;Imóvel;88010-400;Rua das Flores;46;Cidade Nenhuma / SC;;\r\n"
        "Quebrado;Equipamento;;;;;123;\r\n"
    )
    r = api.post("/api/bens/importar", files={"arquivo": ("bens.csv", csv.encode())})
    assert r.status_code == 200, r.text
    assert (r.json()["criados"], r.json()["alterados"], len(r.json()["avisos"])) == (3, 0, 2)
    r = api.post("/api/bens/importar", files={"arquivo": ("bens.csv", csv.encode())})
    assert (r.json()["criados"], r.json()["alterados"]) == (0, 3)
    assert api.post("/api/bens/importar", files={"arquivo": ("b.csv", b"a;b\r\n1;2\r\n")}).status_code == 400
    bens = api.get("/api/bens").json()
    assert [b["nome"] for b in bens] == ["Sala 1", "Andaime", "Gerador"]
    assert bens[0]["dados"]["c_mun"] == "4205407" and bens[1]["descricao_ncm"]

    campos = {
        "c_trib_nac": "990401",
        "c_nbs": "110111100",
        "ibscbs_c_ind_op": "010101",
        "ibscbs_c_class_trib": "000001",
    }
    t = _tributacao_de_aluguel(api, **campos)
    aba = api.post("/api/abas", json={"nome": "Equipamentos", "tributacao_id": t["id"]}).json()
    planilha = (
        "Nome do cliente;CNPJ/CPF;Valor;Descrição;Equipamento;Quantidade\r\n"
        f"X;{TOMADOR_CNPJ};4800;Locação;Gerador; 2\r\n"
        f"X;{TOMADOR_CNPJ};900;Locação;andaime; gerador\r\n"
    ).replace("andaime; gerador", '"andaime; gerador";"3; 1"')
    r = api.post("/api/tabela/importar", params={"aba_id": aba["id"]}, files={"arquivo": ("n.csv", planilha.encode())})
    linhas = r.json()["linhas"]
    assert linhas[0]["locacao"] == {"nome_bem": "Gerador", "quantidade": "2"}
    ids = [ln["id"] for ln in linhas]
    assert [x["erros"] for x in api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]] == [[], []]
    lote = _emitir(api, ids)
    doc = _conferir_nota(api, sim, lote["emissoes"][0], documento=TOMADOR_CNPJ, valor="4800.00")
    assert doc.dps("IBSCBS/bensMoveis/cNCMBemMovel") == "85021110"
    assert doc.dps("IBSCBS/bensMoveis/xNCMBemMovel") == "Grupo gerador a diesel, 10 kVA"
    assert doc.dps("IBSCBS/bensMoveis/qtdNCMBemMovel") == "2"
    xml = api.get(f"/api/emissoes/{lote['emissoes'][1]['id']}/xml").text
    assert xml.count("<bensMoveis>") == 2 and "<qtdNCMBemMovel>3<" in xml

    # Imóvel numa aba de equipamentos.
    ids = _linhas(api, [{"nome": "X", "documento": TOMADOR_CNPJ, "valor": "1", "descricao": "L",
                         "locacao": {"nome_bem": "Sala 1"}}], aba["id"])  # fmt: skip
    v = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()["linhas"]
    assert "cadastrado como imóvel" in v[0]["erros"][0]


@pytest.mark.parametrize(
    ("cabecalho", "esperado"),
    [
        (["CEP do imóvel", "Imóvel"], {"cep": "a", "logradouro": "b"}),  # planilha de antes do cadastro
        (["Imóvel", "IPTU"], {"nome_bem": "a", "iptu": "b"}),
        (["Imóvel", "CEP do imóvel", "Endereço do imóvel"], {"nome_bem": "a", "cep": "b", "logradouro": "c"}),
        (["NCM", "Equipamento"], {"ncm": "a", "bem": "b"}),
        (["Equipamento", "NCM do bem", "Descrição do bem"], {"nome_bem": "a", "ncm": "b", "bem": "c"}),
        (["Quantidade", "Valor"], {}),
    ],
)
def test_coluna_do_bem_na_importacao(cabecalho, esperado):
    from emissor.services.tabela import _mapear_locacao

    letras = dict(enumerate("abc"))
    assert {k: letras[i] for k, i in _mapear_locacao(cabecalho).items()} == esperado
