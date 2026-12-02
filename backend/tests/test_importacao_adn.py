"""Tributações e clientes a partir das notas já emitidas, lidas na distribuição do ADN (produção)."""

from __future__ import annotations

from datetime import timedelta

import httpx
import pytest
from fastapi.testclient import TestClient

from emissor.api.app import create_app
from emissor.db import SincronizacaoADN, agora, sessao
from emissor.nfse.client import SefinClient, gzip_b64
from emissor.services import emissao as emissao_service
from emissor.services import eventos as eventos_service
from emissor.services import importacao_adn

from .conftest import SENHA_PFX, entrar_como_admin

CNPJ = "11444777000161"


def _nota(
    base: str,
    n: int,
    *,
    dias: int,
    tomador: str = "11222333000181",
    trib_nac: str | None = None,
    retido: bool = False,
    prestador: str = CNPJ,
) -> bytes:
    """Variação da nota de exemplo: chave, data, tomador, serviço, ISS retido e prestador."""
    xml = base
    chave = f"4205407221144477700016100000000000{n:04d}085712554750"[:50]
    xml = xml.replace("NFS42054072211444777000161000000000000626085712554750", f"NFS{chave}")
    dh = (agora() - timedelta(days=dias)).strftime("%Y-%m-%dT%H:%M:%S-03:00")
    xml = xml.replace("2026-08-07T17:24:23-03:00", dh)
    xml = xml.replace("<toma><CNPJ>11222333000181</CNPJ>", f"<toma><CNPJ>{tomador}</CNPJ>")
    if trib_nac:
        xml = xml.replace("<cTribNac>171901</cTribNac>", f"<cTribNac>{trib_nac}</cTribNac>")
    if retido:
        xml = xml.replace("<tpRetISSQN>1</tpRetISSQN>", "<tpRetISSQN>2</tpRetISSQN>")
    if prestador != CNPJ:
        xml = xml.replace(f"<prest><CNPJ>{CNPJ}</CNPJ>", f"<prest><CNPJ>{prestador}</CNPJ>")
        xml = xml.replace(f"<emit><CNPJ>{CNPJ}</CNPJ>", f"<emit><CNPJ>{prestador}</CNPJ>")
    return xml.encode(), chave


class AdnFalso:
    def __init__(self):
        self.docs: list[dict] = []
        self.pedidos: list[httpx.Request] = []
        self.recusar: tuple[int, dict] | None = None

    def nota(self, xml_chave) -> None:
        xml, chave = xml_chave
        self._doc("NFSE", chave, xml)

    def cancelamento(self, chave: str) -> None:
        self._doc("EVENTO", chave, b"<evento/>", "CANCELAMENTO")

    def _doc(self, tipo, chave, xml, evento=None):
        self.docs.append(
            {
                "NSU": len(self.docs) + 1,
                "ChaveAcesso": chave,
                "TipoDocumento": tipo,
                "TipoEvento": evento,
                "ArquivoXml": gzip_b64(xml),
                "DataHoraGeracao": "2026-11-20T10:00:00",
            }
        )

    def handler(self, req: httpx.Request) -> httpx.Response:
        self.pedidos.append(req)
        assert req.url.host == "adn.nfse.gov.br"  # sempre produção
        assert req.url.params["cnpjConsulta"] == CNPJ
        if self.recusar:
            return httpx.Response(self.recusar[0], json=self.recusar[1])
        nsu = int(req.url.path.rsplit("/", 1)[1])
        lote = [d for d in self.docs if d["NSU"] > nsu][:50]
        if not lote:
            return httpx.Response(
                404,
                json={
                    "StatusProcessamento": "NENHUM_DOCUMENTO_LOCALIZADO",
                    "LoteDFe": None,
                    "Erros": [{"Codigo": "E2220", "Descricao": "Nenhum documento"}],
                },
            )
        return httpx.Response(200, json={"StatusProcessamento": "DOCUMENTOS_LOCALIZADOS", "LoteDFe": lote})


@pytest.fixture
def adn():
    return AdnFalso()


@pytest.fixture
def api(adn):
    fabrica = lambda amb, cert: SefinClient(amb, cert, transport=httpx.MockTransport(adn.handler))  # noqa: E731
    emissao_service.definir_worker(emissao_service.EmissionWorker(client_factory=fabrica, dormir=lambda s: None))
    eventos_service.definir_sincronizador(eventos_service.Sincronizador(dormir=lambda s: None))
    leitor = importacao_adn.Leitor(client_factory=fabrica, dormir=lambda s: None)
    importacao_adn.definir_leitor(leitor)
    with TestClient(create_app(iniciar_worker=False)) as c:
        entrar_como_admin(c)
        c.leitor = leitor
        yield c
    importacao_adn.definir_leitor(None)


def _ler(api, modo="completa") -> dict:
    r = api.post("/api/importacao-adn", json={"modo": modo})
    assert r.status_code == 200, r.text
    api.leitor._thread.join(10)
    return api.get("/api/importacao-adn").json()


def _carteira(adn, nfse_exemplo_bytes):
    base = nfse_exemplo_bytes.decode()
    for i in range(60):  # mais de uma página
        adn.nota(_nota(base, i, dias=i, tomador="11222333000181" if i % 2 else "52998224725"))
    adn.nota(_nota(base, 100, dias=5, retido=True, tomador="23456781000129"))
    cancelada = _nota(base, 101, dias=4, trib_nac="170101")
    adn.nota(cancelada)
    adn.cancelamento(cancelada[1])
    adn.nota(_nota(base, 102, dias=500, trib_nac="171701"))  # só há mais de 12 meses
    adn.nota(_nota(base, 103, dias=3, prestador="23456781000129"))  # recebida de um fornecedor


def test_onboarding_pelo_adn(api, adn, pfx_bytes, nfse_exemplo_bytes):
    _carteira(adn, nfse_exemplo_bytes)
    assert (
        api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX}).status_code
        == 200
    )
    dados = _ler(api)
    est, res = dados["estado"], dados["resultado"]
    assert est["completa"] and not est["erro"] and est["recebidas"] == 1
    assert res["notas"] == 62 and est["canceladas"] == 1  # a cancelada sai da conta
    grupos = {g["tributacao"]["c_trib_nac"] + g["tributacao"]["tp_ret_issqn"]: g for g in res["grupos"]}
    assert set(grupos) == {"1719011", "1719012", "1717011"}
    assert res["padrao"] == grupos["1719011"]["chave"] and grupos["1719011"]["notas"] == 60
    assert grupos["1719012"]["nome"].endswith("ISS retido")
    assert not grupos["1717011"]["em_uso"]
    assert res["clientes"] == 3 and res["clientes_novos"] == 3  # o fornecedor não vira cliente
    assert len(adn.pedidos) == 2  # duas páginas e para

    escolhidos = [{"chave": grupos["1719011"]["chave"]}, {"chave": grupos["1719012"]["chave"], "nome": "Retido"}]
    r = api.post("/api/importacao-adn/aplicar", json={"grupos": escolhidos, "padrao": res["padrao"]})
    assert r.status_code == 200, r.text
    ap = r.json()
    assert ap["tributacoes_criadas"] == 1 and len(ap["clientes"]) == 3
    assert ap["fiscal"]["c_trib_nac"] == "171901" and ap["fiscal"]["cnpj"] == CNPJ
    trib = {t["nome"]: t for t in api.get("/api/tributacoes").json()["itens"]}
    assert list(trib) == ["Retido"]
    linhas = ap["linhas_sugeridas"]
    assert {ln["documento"] for ln in linhas} == {"11222333000181", "52998224725", "23456781000129"}
    assert [ln.get("tributacao_id") for ln in linhas if ln["documento"] == "23456781000129"] == [trib["Retido"]["id"]]

    r = api.post(
        "/api/onboarding/concluir", json={"fiscal": ap["fiscal"], "ambiente": "2", "serie": 1, "linhas": linhas}
    )
    assert r.status_code == 200, r.text
    abas = api.get("/api/abas").json()
    assert [a["nome"] for a in abas] == ["Notas", "Retido"]
    assert abas[1]["tributacao_id"] == trib["Retido"]["id"]
    # A sincronização da situação começa de onde a leitura terminou
    with sessao() as s:
        assert s.get(SincronizacaoADN, f"1:{CNPJ}").ultimo_nsu == len(adn.docs)


def test_em_configuracoes_so_as_novas_e_nada_repetido(api, adn, pfx_bytes, nfse_exemplo_bytes):
    _carteira(adn, nfse_exemplo_bytes)
    assert (
        api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX}).status_code
        == 200
    )
    res = _ler(api)["resultado"]
    ap = api.post("/api/importacao-adn/aplicar", json={"grupos": [], "padrao": res["padrao"]}).json()
    api.post("/api/onboarding/concluir", json={"fiscal": ap["fiscal"], "ambiente": "2", "serie": 1, "linhas": []})

    # Logo depois: espera o intervalo mínimo
    r = api.post("/api/importacao-adn", json={"modo": "novas"})
    assert r.status_code == 409 and "2 minutos" in r.json()["mensagem"]
    with sessao() as s:
        c = s.get(SincronizacaoADN, f"importacao-{CNPJ}")
        c.iniciada_em = agora() - timedelta(minutes=5)
        s.add(c)
        s.commit()
    adn.nota(_nota(nfse_exemplo_bytes.decode(), 200, dias=0, retido=True))
    antes = len(adn.pedidos)
    dados = _ler(api, "novas")
    assert adn.pedidos[antes].url.path.endswith(f"/DFe/{len(adn.docs) - 1}")  # só depois do último lido
    grupos = dados["resultado"]["grupos"]
    assert len(grupos) == 1 and not grupos[0]["ja_cadastrada"]
    r = api.post("/api/importacao-adn/aplicar", json={"grupos": [{"chave": grupos[0]["chave"]}], "clientes": False})
    assert r.status_code == 200 and r.json()["tributacoes_criadas"] == 1 and "fiscal" not in r.json()


def test_recusa_do_adn_guarda_o_que_leu(api, adn, pfx_bytes, nfse_exemplo_bytes):
    assert (
        api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX}).status_code
        == 200
    )
    adn.recusar = (
        400,
        {
            "StatusProcessamento": "REJEICAO",
            "LoteDFe": [],
            "Erros": [{"Codigo": "E2245", "Descricao": "Não há procuração"}],
        },
    )
    dados = _ler(api)
    assert dados["estado"]["erro"]["mensagens"][0]["codigo"] == "E2245"
    assert dados["resultado"] is None and len(adn.pedidos) == 1


def test_impressao_ignora_aliquotas_que_mudam():
    a = {"c_trib_nac": "171901", "tp_ret_issqn": "1", "p_tot_trib_sn": "11.08", "p_aliq_iss": "2.01"}
    b = a | {"p_tot_trib_sn": "9.50", "p_aliq_iss": "3.10"}
    assert importacao_adn.impressao(a) == importacao_adn.impressao(b)
    assert importacao_adn.impressao(a) != importacao_adn.impressao(a | {"p_ret_irrf": "1.50"})
    assert importacao_adn.impressao(a | {"p_ret_irrf": "1.50"}) == importacao_adn.impressao(a | {"p_ret_irrf": "1.00"})


def test_jeitos_de_preencher_nao_separam_tributacoes(api, adn, pfx_bytes, nfse_exemplo_bytes):
    """Visto numa leitura real: o mesmo serviço em seis "tributações" por CST 99, piscofins ausente e NBS ausente."""
    base = nfse_exemplo_bytes.decode()
    sem_piscofins = base.replace("<tribFed><piscofins><CST>00</CST></piscofins></tribFed>", "")
    cst_99 = base.replace("<CST>00</CST>", "<CST>99</CST><tpRetPisCofins>0</tpRetPisCofins>")
    sem_nbs = base.replace("<cNBS>113022100</cNBS>", "")
    nao_incidencia = sem_piscofins.replace("<tribISSQN>1</tribISSQN>", "<tribISSQN>4</tribISSQN>")
    for i, xml in enumerate([base, sem_piscofins, cst_99, sem_nbs, nao_incidencia, nao_incidencia]):
        adn.nota(_nota(xml, i, dias=i + 1))
    adn.nota(_nota(nao_incidencia.replace("<cNBS>113022100</cNBS>", ""), 9, dias=30))
    assert (
        api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX}).status_code
        == 200
    )
    grupos = _ler(api)["resultado"]["grupos"]
    assert [(g["nome"], g["notas"]) for g in grupos] == [("Contabilidade", 4), ("Contabilidade · não incidência", 3)]
    assert "Não Incidência" in grupos[1]["resumo"]
    assert grupos[0]["tributacao"]["cst_pis_cofins"] == "00"  # a da nota mais recente
