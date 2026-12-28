"""IBS/CBS nas configurações, tributações predefinidas, abas (com clientes exclusivos) e nota avulsa."""
# ruff: noqa: F811  (fixtures api/sefin importadas de test_api)

import sqlite3
from dataclasses import replace

from fastapi.testclient import TestClient

from emissor import config, db
from emissor.api.app import create_app

from .test_api import _onboarding, api, sefin  # noqa: F401 (fixtures)

LINHA_PADRAO = {
    "nome": "CLIENTE EXEMPLO LTDA",
    "documento": "11222333000181",
    "valor": "100",
    "descricao": "honorarios",
}


def _tributacao(api, nome="ISS retido", **dados):
    corpo = {"nome": nome, "dados": {"c_trib_nac": "010101", "tp_ret_issqn": "2", **dados}}
    r = api.post("/api/tributacoes", json=corpo)
    assert r.status_code == 200, r.text
    return r.json()


def _emitir(api, linha_ids):
    lote = api.post("/api/lotes", json={"linha_ids": linha_ids})
    assert lote.status_code == 200, lote.text
    api.worker.processar_lote(lote.json()["id"])
    return api.get(f"/api/lotes/{lote.json()['id']}").json()


def test_ibscbs_nas_configuracoes(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    dados = _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = dados["fiscal"] | {"ibscbs": True, "ibscbs_c_ind_op": "999999"}
    r = api.put("/api/config", json={"fiscal": fiscal})
    assert r.status_code == 400 and any("Indicador da operação" in d for d in r.json()["detalhes"])
    r = api.put("/api/config", json={"fiscal": fiscal | {"ibscbs_c_ind_op": "100301", "c_nbs": ""}})
    assert r.status_code == 400 and any("NBS" in d for d in r.json()["detalhes"])
    r = api.put("/api/config", json={"fiscal": fiscal | {"ibscbs_c_ind_op": "100301"}})
    assert r.status_code == 200, r.text
    assert r.json()["fiscal"]["ibscbs"] is True
    opcoes = api.get("/api/config/opcoes").json()
    assert {"valor": "100301"}.items() <= opcoes["ibscbs_c_ind_op"][0].items()

    ids = [ln["id"] for ln in api.get("/api/tabela").json()["linhas"]]
    lote = _emitir(api, ids)
    assert lote["contagem"] == {"autorizada": 1}
    assert b"<cIndOp>100301</cIndOp>" in sefin.enviadas[0] and b"<CST>000</CST>" in sefin.enviadas[0]


def test_ibscbs_com_servico_que_exige_tipo_de_operacao(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    """17.12 (administração de bens e negócios de terceiros) exige tpOper com o IBS/CBS (E0903)."""
    dados = _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    fiscal = dados["fiscal"] | {"ibscbs": True, "c_trib_nac": "171201", "c_nbs": "114012100", "c_trib_mun": None}
    r = api.put("/api/config", json={"fiscal": fiscal})
    assert r.status_code == 400 and any("tipo de operação" in d for d in r.json()["detalhes"])
    r = api.put("/api/config", json={"fiscal": fiscal | {"ibscbs_tp_oper": "2"}})
    assert r.status_code == 200  # 2 e 3 pedem as NFS-e referenciadas, que vêm de cada nota avulsa
    r = api.put("/api/config", json={"fiscal": fiscal | {"ibscbs_tp_oper": "5"}})
    assert r.status_code == 200, r.text
    assert r.json()["fiscal"]["ibscbs_tp_oper"] == "5"
    assert [o["valor"] for o in api.get("/api/config/opcoes").json()["ibscbs_tp_oper"]] == ["5", "1", "4", "2", "3"]

    ids = [ln["id"] for ln in api.get("/api/tabela").json()["linhas"]]
    lote = _emitir(api, ids)
    assert lote["contagem"] == {"autorizada": 1}, lote
    assert b"<cIndOp>100301</cIndOp><tpOper>5</tpOper>" in sefin.enviadas[0]


def test_abas_com_tributacao_propria(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    abas = api.get("/api/abas").json()
    assert [a["nome"] for a in abas] == ["Notas"] and abas[0]["linhas"] == 1  # linha do onboarding adotada
    principal = abas[0]["id"]

    t = _tributacao(api, ibscbs=True, ibscbs_c_class_trib="200052")
    assert t["dados"]["c_trib_nac"] == "010101" and t["dados"]["c_nbs"] == "113022100"  # resto vem dos padrões
    r = api.post("/api/tributacoes", json={"nome": "ISS retido", "dados": {}})
    assert r.status_code == 400 and "Já existe" in r.json()["mensagem"]

    r = api.post("/api/abas", json={"nome": "Retenção", "tributacao_id": t["id"]})
    assert r.status_code == 200, r.text
    aba = r.json()
    assert aba["tributacao_nome"] == "ISS retido" and aba["linhas"] == 0

    # Cada aba tem a sua tabela: salvar uma não apaga a outra.
    r = api.put("/api/tabela", params={"aba_id": aba["id"]}, json={"linhas": [LINHA_PADRAO]})
    assert r.status_code == 200 and r.json()["aba_id"] == aba["id"]
    linha_aba = r.json()["linhas"][0]["id"]
    linha_principal = api.get("/api/tabela", params={"aba_id": principal}).json()["linhas"][0]["id"]
    assert api.get("/api/tabela").json()["aba_id"] == principal  # sem aba_id = primeira aba

    lote = _emitir(api, [linha_principal, linha_aba])
    assert lote["contagem"] == {"autorizada": 2}
    sem, com = sefin.enviadas
    assert b"<cTribNac>171901</cTribNac>" in sem and b"<IBSCBS>" not in sem
    assert b"<cTribNac>010101</cTribNac>" in com and b"<tpRetISSQN>2</tpRetISSQN>" in com
    assert b"<cClassTrib>200052</cClassTrib>" in com and b"<CST>200</CST>" in com
    assert [e["tributacao_nome"] for e in lote["emissoes"]] == [None, "ISS retido"]

    # Tributação em uso não pode ser excluída; a aba pode voltar aos padrões.
    r = api.delete(f"/api/tributacoes/{t['id']}")
    assert r.status_code == 400 and r.json()["detalhes"] == ["Aba “Retenção”"]
    r = api.put(f"/api/abas/{aba['id']}", json={"tributacao_id": None})
    assert r.status_code == 200 and r.json()["tributacao_nome"] is None
    assert api.delete(f"/api/tributacoes/{t['id']}").status_code == 200

    # Excluir a aba apaga as linhas dela; a última aba não pode ser excluída.
    assert api.delete(f"/api/abas/{aba['id']}").status_code == 200
    assert api.get("/api/tabela", params={"aba_id": aba["id"]}).status_code == 400
    assert api.delete(f"/api/abas/{principal}").status_code == 400


def test_aba_de_clientes_exclusivos(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    r = api.post("/api/abas", json={"nome": "Cliente Exemplo", "clientes": ["11.222.333/0001-81"]})
    assert r.status_code == 200, r.text
    aba = r.json()
    assert aba["clientes"] == [{"documento": "11222333000181", "nome": "CLIENTE EXEMPLO LTDA"}]
    outro = {"nome": "PESSOA", "documento": "529.982.247-25", "valor": "50", "descricao": "consultoria"}
    linhas = api.put("/api/tabela", params={"aba_id": aba["id"]}, json={"linhas": [LINHA_PADRAO, outro]}).json()
    ids = [ln["id"] for ln in linhas["linhas"]]
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert val["linhas"][0]["erros"] == []
    assert "só dos clientes" in val["linhas"][1]["erros"][0]
    # Na aba principal, o mesmo cliente gera só um aviso.
    principal = api.get("/api/tabela").json()["linhas"][0]["id"]
    val = api.post("/api/tabela/validar", json={"linha_ids": [principal]}).json()
    assert val["linhas"][0]["erros"] == [] and any("aba própria" in a for a in val["linhas"][0]["avisos"])


def test_nota_avulsa(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    t = _tributacao(api)
    nota = {"nome": "", "documento": "11.222.333/0001-81", "valor": "1.500,00", "descricao": "parecer"}

    val = api.post("/api/avulsa/validar", json=nota | {"tributacao_id": t["id"]}).json()
    assert val["problemas"] == [] and val["linhas"][0]["erros"] == [] and val["total"] == "1500.00"
    assert val["tributacao_nome"] == "ISS retido"
    ruim = api.post("/api/avulsa/validar", json=nota | {"documento": "123", "valor": "0"}).json()
    assert len(ruim["linhas"][0]["erros"]) == 3  # documento, nome e valor
    r = api.post("/api/avulsa", json=nota | {"valor": ""})
    assert r.status_code == 400 and r.json()["detalhes"]

    lotes = []
    for extra in ({"tributacao_id": t["id"]}, {"tributacao": {"c_trib_nac": "020101"}}, {}):
        r = api.post("/api/avulsa", json=nota | extra)
        assert r.status_code == 200, r.text
        api.worker.processar_lote(r.json()["id"])
        lotes.append(api.get(f"/api/lotes/{r.json()['id']}").json())
    assert all(lt["contagem"] == {"autorizada": 1} for lt in lotes)
    e = [lt["emissoes"][0] for lt in lotes]
    assert e[0]["tomador_nome"] == "CLIENTE EXEMPLO LTDA" and e[0]["linha_id"] is None
    assert [x["tributacao_nome"] for x in e] == ["ISS retido", "Só desta nota", None]
    assert b"<cTribNac>010101</cTribNac>" in sefin.enviadas[0]
    assert b"<cTribNac>020101</cTribNac>" in sefin.enviadas[1]
    assert b"<cTribNac>171901</cTribNac>" in sefin.enviadas[2]
    assert [n for n in (1, 2, 3)] == [x["n_dps"] for x in e]  # mesma numeração da tabela
    r = api.post("/api/avulsa", json=nota | {"tributacao": {"c_trib_nac": "12"}})
    assert r.status_code == 400 and "6 dígitos" in r.json()["detalhes"][0]
    acoes = [a["acao"] for a in api.get("/api/auditoria").json()["itens"]]
    assert acoes.count("nota_avulsa") == 3 and "tributacao_criada" in acoes


def test_operador_usa_mas_nao_cria_tributacao(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    t = _tributacao(api)
    link = api.post("/api/usuarios", json={"email": "op@exemplo.com.br", "nome": "Op", "papel": "operador"}).json()
    with TestClient(create_app(iniciar_worker=False)) as op:
        r = op.post("/api/auth/convite", json={"token": link["link"].split("token=")[1], "senha": "operador-senha-1"})
        assert r.status_code == 200
        assert op.post("/api/tributacoes", json={"nome": "X", "dados": {}}).status_code == 403
        assert op.delete(f"/api/tributacoes/{t['id']}").status_code == 403
        assert op.get("/api/tributacoes").json()["itens"][0]["nome"] == "ISS retido"
        r = op.post("/api/abas", json={"nome": "Mensais", "tributacao_id": t["id"]})
        assert r.status_code == 200 and r.json()["tributacao_nome"] == "ISS retido"


def test_migracao_acrescenta_colunas_em_banco_antigo():
    db.reset_engine()
    config.ensure_dirs()
    con = sqlite3.connect(config.DB_FILE)
    con.execute(
        "CREATE TABLE linha_tabela (id INTEGER PRIMARY KEY, ordem INTEGER, nome VARCHAR, documento VARCHAR, "
        "valor VARCHAR, descricao VARCHAR, ultima_emissao_id INTEGER, atualizado_em DATETIME)"
    )
    con.execute("INSERT INTO linha_tabela VALUES (1, 0, 'A', '11222333000181', '10.00', 'x', NULL, '2026-10-01')")
    con.commit()
    con.close()
    with db.sessao() as s:
        from emissor.services.tributacao import garantir_abas

        abas = garantir_abas(s)
        ln = s.get(db.LinhaTabela, 1)
        assert ln.aba_id == abas[0].id


def test_coerencia_de_aliquotas_e_retencoes(config_fiscal):
    from dataclasses import replace

    from emissor.services.tributacao import coerencia, normalizar

    def erros(base=config_fiscal, **t):
        return coerencia(normalizar(t)[0] | {"c_trib_nac": "171901"}, base)

    assert erros(tp_ret_issqn="2") == []
    assert any("MEI" in e for e in erros(replace(config_fiscal, op_simp_nac="2"), tp_ret_issqn="2"))
    simples_iss = replace(config_fiscal, reg_ap_trib_sn="1")
    assert any("1.80%" in e for e in erros(simples_iss, tp_ret_issqn="2", p_aliq_iss="1,5"))
    assert erros(simples_iss, tp_ret_issqn="2", p_aliq_iss="2,5") == []
    assert any("CST" in e for e in erros(cst_pis_cofins=None, p_aliq_pis="0.65"))
    assert any("alíquota do PIS" in e for e in erros(cst_pis_cofins="01", tp_ret_pis_cofins="5"))
    assert any("CSLL retida" in e for e in erros(cst_pis_cofins="01", tp_ret_pis_cofins="8"))
    assert any("E0720" in e for e in erros(cst_pis_cofins="01", tp_ret_pis_cofins="0", p_ret_csll="1"))
    assert any("E0712" in e for e in erros(replace(config_fiscal, p_tot_trib_sn=None)))
    assert normalizar({"p_ret_irrf": "abc"})[1]


def test_dps_com_aliquotas_e_retencoes(dps_input):
    from dataclasses import replace

    import pytest

    from emissor.nfse.dps_builder import DpsBuildError, build_dps
    from emissor.nfse.xsd import validar_dps

    cfg = replace(
        dps_input.config,
        reg_ap_trib_sn="1",
        tp_ret_issqn="2",
        cst_pis_cofins="01",
        p_aliq_pis="0.65",
        p_aliq_cofins="3.00",
        tp_ret_pis_cofins="2",
        p_ret_irrf="1.50",
        p_ret_cp="11.00",
    )
    with pytest.raises(DpsBuildError, match="alíquota do ISS"):
        build_dps(replace(dps_input, config=cfg))
    dps = build_dps(replace(dps_input, config=replace(cfg, p_aliq_iss="2.01")))
    assert validar_dps(dps) == []
    ns = {"n": "http://www.sped.fazenda.gov.br/nfse"}
    val = lambda c: dps.findtext(f".//n:{c}", namespaces=ns)  # noqa: E731
    assert (val("pAliq"), val("vBCPisCofins"), val("vPis"), val("vCofins")) == ("2.01", "450.00", "2.93", "13.50")
    assert (val("vRetCP"), val("vRetIRRF"), val("vRetCSLL"), val("tpRetPisCofins")) == ("49.50", "6.75", None, "2")
    # Sem retenção, a alíquota guardada não vai (o município define; E0625).
    dps = build_dps(replace(dps_input, config=replace(cfg, tp_ret_issqn="1", p_aliq_iss="2.01")))
    assert dps.findtext(".//n:pAliq", namespaces=ns) is None and validar_dps(dps) == []
    mei = build_dps(replace(dps_input, config=replace(dps_input.config, op_simp_nac="2", reg_ap_trib_sn=None)))
    assert mei.findtext(".//n:indTotTrib", namespaces=ns) == "0" and validar_dps(mei) == []


def test_contribuicoes_sociais_somam_pis_cofins_e_csll(config_fiscal):
    """vRetCSLL é "Contribuições Sociais - Retidas": a Sefin só tira do líquido o que vai nele (nota real de 16/11/2026)."""
    from dataclasses import replace
    from decimal import Decimal

    from emissor.nfse.models import csll_sem_pis_cofins
    from emissor.nfse.tributos import calcular

    base = replace(config_fiscal, cst_pis_cofins="01", p_aliq_pis="0.65", p_aliq_cofins="3.00", p_ret_irrf="1.50")
    # O caso da nota real: R$ 50.023,16, CSLL 1% + PIS 0,65% + COFINS 3% = 4,65% nas contribuições sociais.
    t, erros = calcular(replace(base, tp_ret_pis_cofins="3", p_ret_csll="1"), Decimal("50023.16"))
    assert erros == []
    assert (t.v_csll, t.v_pis, t.v_cofins) == (Decimal("500.23"), Decimal("325.15"), Decimal("1500.69"))
    assert t.v_ret_csll == Decimal("2326.07")
    assert t.total_retido == Decimal("750.35") + Decimal("2326.07")
    # Só PIS/COFINS retidos (CSLL não): as contribuições sociais levam os dois, sem percentual de CSLL.
    t, _ = calcular(replace(base, tp_ret_pis_cofins="4"), Decimal("1000"))
    assert (t.v_csll, t.v_ret_csll) == (None, Decimal("36.50"))
    t, _ = calcular(replace(base, tp_ret_pis_cofins="9", p_ret_csll="1"), Decimal("1000"))
    assert t.v_ret_csll == Decimal("16.50")  # CSLL 10,00 + PIS 6,50 (COFINS não retida)
    # Não retidos: nada nas contribuições sociais.
    t, _ = calcular(replace(base, tp_ret_pis_cofins="2"), Decimal("1000"))
    assert t.v_ret_csll is None and t.total_retido == Decimal("15.00")
    # tpRetPisCofins 1: a NT 008 soma vRetCSLL + vPis + vCofins, então o vRetCSLL fica só com a CSLL.
    t, _ = calcular(replace(base, tp_ret_pis_cofins="1", p_ret_csll="1"), Decimal("1000"))
    assert t.v_ret_csll == Decimal("10.00") and t.total_retido == Decimal("61.50")

    d = Decimal
    assert csll_sem_pis_cofins(d("46.50"), "3", d("6.50"), d("30.00")) == d("10.00")
    assert csll_sem_pis_cofins(d("10.00"), "3", d("6.50"), d("30.00")) == d("10.00")  # nota antiga: só a CSLL
    assert csll_sem_pis_cofins(d("36.50"), "4", d("6.50"), d("30.00")) == d("0")
    assert csll_sem_pis_cofins(d("10.00"), "1", d("6.50"), d("30.00")) == d("10.00")


def test_contribuicoes_sociais_digitadas(config_fiscal):
    """Sem somar, o vRetCSLL é o percentual retido de fato (o tomador pode reter só parte)."""
    from decimal import Decimal

    from emissor.nfse.models import aplicar_tributacao, tributacao_de
    from emissor.nfse.tributos import calcular
    from emissor.services.tributacao import coerencia, normalizar

    base = replace(
        config_fiscal,
        cst_pis_cofins="01",
        p_aliq_pis="0.65",
        p_aliq_cofins="3.00",
        tp_ret_pis_cofins="3",
        p_ret_csll="1",
    )
    manual = replace(base, somar_contrib_sociais=False, p_ret_contrib_sociais="3.65")
    t, erros = calcular(manual, Decimal("1000"))
    assert erros == [] and t.v_ret_csll == Decimal("36.50") and t.total_retido == Decimal("36.50")
    # Sem PIS/COFINS retidos, a opção não muda nada (as contribuições sociais são só a CSLL).
    t, _ = calcular(replace(manual, tp_ret_pis_cofins="8"), Decimal("1000"))
    assert t.v_ret_csll == Decimal("10.00")
    t, _ = calcular(replace(manual, tp_ret_pis_cofins="1"), Decimal("1000"))
    assert t.v_ret_csll == Decimal("10.00")

    dados = tributacao_de(manual) | {"p_ret_csll": None, "p_ret_contrib_sociais": None}
    assert any("Contribuições Sociais" in e for e in coerencia(dados))
    dados["p_ret_contrib_sociais"] = "3,65"
    dados, erros = normalizar(dados | {"somar_contrib_sociais": "false"})
    assert erros == [] and dados["p_ret_contrib_sociais"] == "3.65" and dados["somar_contrib_sociais"] is False
    assert coerencia(dados) == []
    # Tributação gravada antes da opção soma, mesmo que as configurações não somem.
    antiga = {
        k: v for k, v in tributacao_de(base).items() if k not in ("somar_contrib_sociais", "p_ret_contrib_sociais")
    }
    assert aplicar_tributacao(manual, antiga).somar_contrib_sociais is True


def test_cst_pis_cofins_tem_todos_os_codigos_do_xsd(dps_input):
    import re
    from dataclasses import replace

    from emissor.config import PACKAGE_DIR
    from emissor.nfse import codes
    from emissor.nfse.dps_builder import build_dps
    from emissor.nfse.xsd import validar_dps

    xsd = (PACKAGE_DIR / "nfse/xsd/v1_01/tiposSimples_v1.01.xsd").read_text(encoding="utf-8")
    tipo = xsd[xsd.index('name="TSTipoCST"') :]
    oficiais = re.findall(r'value="(\d{2})"', tipo[: tipo.index("</xs:simpleType>")])
    assert list(codes.CST_PIS_COFINS) == oficiais and "99" in oficiais
    dps = build_dps(replace(dps_input, config=replace(dps_input.config, cst_pis_cofins="99")))
    assert validar_dps(dps) == []


# Listas de códigos que a tela oferece x tipo enumerado do XSD 1.01. Uma lista digitada à mão que fique incompleta
# (como a do CST do PIS/COFINS até 2026-10-12) ou com código a mais falha aqui. C_IND_OP fica de fora: é de propósito
# só uma parte do Anexo C (ver codes.py).
LISTAS_DO_XSD = {
    "TP_AMB": "TSTipoAmbiente",
    "AMB_GER": "TSAmbGeradorNFSe",
    "TP_EMIT": "TSEmitenteDPS",
    "C_STAT": "TStat",
    "FIN_NFSE": "TSRTCFinNFSe",
    "OP_SIMP_NAC": "TSOpSimpNac",
    "REG_AP_TRIB_SN": "TSRegimeApuracaoSimpNac",
    "REG_ESP_TRIB": "TSRegEspTrib",
    "TRIB_ISSQN": "TSTribISSQN",
    "TP_RET_ISSQN": "TSTipoRetISSQN",
    "TP_IMUNIDADE": "TSTipoImunidadeISSQN",
    "TP_SUSP": "TSOpExigSuspensa",
    "TP_BM": "TBMISSQN",
    "TP_RET_PIS_COFINS": "TSTipoRetPISCofins",
    "CST_PIS_COFINS": "TSTipoCST",
    "IND_FINAL": "TSRTCIndFinal",
}


def test_listas_de_codigos_iguais_ao_xsd():
    import re

    from emissor.config import PACKAGE_DIR
    from emissor.nfse import codes

    xsd = "".join(p.read_text(encoding="utf-8") for p in (PACKAGE_DIR / "nfse/xsd/v1_01").glob("*.xsd"))
    for lista, tipo in LISTAS_DO_XSD.items():
        m = re.search(rf'<xs:simpleType name="{tipo}">(.*?)</xs:simpleType>', xsd, re.S)
        assert m, f"{tipo} não está no XSD"
        oficiais = re.findall(r'<xs:enumeration value="([^"]*)"', m.group(1))
        assert list(getattr(codes, lista)) == oficiais, lista


def test_coerencia_de_imunidade_suspensao_beneficio_e_grupos_do_ibscbs(config_fiscal):
    from emissor.nfse.models import tributacao_de
    from emissor.services.tributacao import coerencia

    base = tributacao_de(config_fiscal)

    def erros(**kw):
        return coerencia(base | kw, config_fiscal)

    assert any("E0592" in e for e in erros(trib_issqn="2"))
    assert erros(trib_issqn="2", tp_imunidade="3") == []
    assert any("Exportação" in e for e in erros(trib_issqn="3"))
    assert any("E0585" in e for e in erros(trib_issqn="4", tp_susp="1", n_processo="1" * 30))
    assert any("30 dígitos" in e for e in erros(tp_susp="1", n_processo="123"))
    assert erros(tp_susp="2", n_processo="1" * 30) == []
    # ME/EPP com ISS pelo Simples não tem benefício municipal (E0536), salvo 07.02/07.05
    simples = coerencia(base | {"n_bm": "1" * 14}, replace(config_fiscal, reg_ap_trib_sn="1"))
    assert any("E0536" in e for e in simples)
    assert erros(n_bm="1" * 14, p_red_bcbm="10.00") == []
    assert any("% ou em R$" in e for e in erros(n_bm="1" * 14, p_red_bcbm="10.00", v_red_bcbm="5.00"))
    ibs = {"ibscbs": True, "c_nbs": "113022100"}
    assert any("E0972" in e for e in erros(**ibs, ibscbs_c_class_trib="515001"))
    assert any("E0971" in e for e in erros(**ibs, ibscbs_p_dif_uf="1.00"))
    assert any("E0965" in e for e in erros(**ibs, ibscbs_c_class_trib="550016"))
    assert erros(**ibs, ibscbs_c_class_trib="550016", ibscbs_c_class_trib_reg="000001") == []


def test_nota_avulsa_com_desconto_e_informacoes_complementares(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    nota = {
        "documento": "11.222.333/0001-81",
        "valor": "1.000,00",
        "descricao": "parecer",
        "x_inf_comp": "Contrato 12/2026",
        "x_ped": "PED-1",
        "itens_pedido": ["10", " "],
        "v_desc_incond": "100,00",
        "v_desc_cond": "",
    }
    val = api.post("/api/avulsa/validar", json=nota).json()
    assert val["linhas"][0]["erros"] == [], val
    ruim = api.post("/api/avulsa/validar", json=nota | {"v_desc_incond": "1.000,00"}).json()
    assert any("E0431" in e for e in ruim["linhas"][0]["erros"])
    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    assert api.get(f"/api/lotes/{r.json()['id']}").json()["contagem"] == {"autorizada": 1}
    dps = sefin.enviadas[-1]
    assert b"<vDescIncond>100.00</vDescIncond>" in dps and b"<vDescCond>" not in dps
    assert b"<xPed>PED-1</xPed>" in dps and b"<xItemPed>10</xItemPed>" in dps
    assert b"<xInfComp>Contrato 12/2026</xInfComp>" in dps


def test_nota_avulsa_de_exportacao(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    comex = {
        "comex_md_prestacao": "1",
        "comex_vinc_prest": "0",
        "comex_tp_moeda": "220",
        "comex_mec_af_p": "01",
        "comex_mec_af_t": "01",
        "comex_mov_temp_bens": "1",
        "comex_mdic": "0",
    }
    externo = {
        "nif": "98-7654321",
        "nome": "EXAMPLE CONSULTING LLC",
        "c_pais": "us",
        "c_end_post": "10001",
        "cidade": "New York",
        "estado": "NY",
        "logradouro": "5th Avenue",
        "numero": "100",
        "bairro": "Manhattan",
    }
    nota = {
        "valor": "500,00",
        "descricao": "consultoria",
        "tomador_exterior": externo,
        "v_serv_moeda": "90,00",
        "tributacao": {"trib_issqn": "3", "c_pais_result": "US", "cst_pis_cofins": None, **comex},
    }
    val = api.post("/api/avulsa/validar", json=nota).json()
    assert val["problemas"] == [] and val["linhas"][0]["erros"] == [], val
    sem_moeda = api.post("/api/avulsa/validar", json=nota | {"v_serv_moeda": ""}).json()
    assert any("moeda estrangeira" in e for e in sem_moeda["linhas"][0]["erros"])
    incompleto = api.post("/api/avulsa/validar", json=nota | {"tomador_exterior": externo | {"cidade": ""}}).json()
    assert any("cidade" in e for e in incompleto["linhas"][0]["erros"])
    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    lote = api.get(f"/api/lotes/{r.json()['id']}").json()
    assert lote["contagem"] == {"autorizada": 1}, lote
    assert lote["emissoes"][0]["tomador_nome"] == "EXAMPLE CONSULTING LLC"
    dps = sefin.enviadas[-1]
    assert b"<NIF>98-7654321</NIF>" in dps and b"<cPais>US</cPais>" in dps and b"<comExt>" in dps
    # na tabela, a aba de exportação pede o valor na moeda de cada linha (coluna própria)
    t = _tributacao(api, "Exportação", tp_ret_issqn="1", trib_issqn="3", c_pais_result="US", **comex)
    aba = api.post("/api/abas", json={"nome": "Exterior", "tributacao_id": t["id"]}).json()
    api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": [LINHA_PADRAO]})
    linha = api.get(f"/api/tabela?aba_id={aba['id']}").json()["linhas"][0]
    val = api.post("/api/tabela/validar", json={"linha_ids": [linha["id"]]}).json()
    assert any("Valor na moeda estrangeira" in e for e in val["linhas"][0]["erros"]), val


def test_tomador_no_exterior_pela_tabela(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    comex = {
        "comex_md_prestacao": "1",
        "comex_vinc_prest": "0",
        "comex_tp_moeda": "220",
        "comex_mec_af_p": "01",
        "comex_mec_af_t": "01",
        "comex_mov_temp_bens": "1",
        "comex_mdic": "0",
    }
    t = _tributacao(api, "Exportação", tp_ret_issqn="1", trib_issqn="3", c_pais_result="US", **comex)
    aba = api.post("/api/abas", json={"nome": "Exterior", "tributacao_id": t["id"]}).json()
    exterior = {
        "c_pais": "Estados Unidos",
        "nif": "98-7654321",
        "v_serv_moeda": "90,00",
        "logradouro": "5th Avenue",
        "numero": "100",
        "bairro": "Manhattan",
        "cidade": "New York",
        "estado": "NY",
        "c_end_post": "10001",
        "lixo": "ignorado",
    }
    linha = {"nome": "EXAMPLE CONSULTING LLC", "documento": "", "valor": "500,00", "descricao": "consultoria"}
    api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": [linha | {"exterior": exterior}]})
    ln = api.get(f"/api/tabela?aba_id={aba['id']}").json()["linhas"][0]
    assert ln["exterior"]["c_pais"] == "Estados Unidos" and "lixo" not in ln["exterior"]
    val = api.post("/api/tabela/validar", json={"linha_ids": [ln["id"]]}).json()
    assert val["linhas"][0]["erros"] == [], val

    def erros(**troca):
        api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": [linha | {"id": ln["id"], **troca}]})
        return api.post("/api/tabela/validar", json={"linha_ids": [ln["id"]]}).json()["linhas"][0]["erros"]

    assert any("País do tomador não reconhecido" in e for e in erros(exterior=exterior | {"c_pais": "Atlântida"}))
    assert sum("País do tomador" in e for e in erros(exterior=exterior | {"c_pais": "Atlântida"})) == 1
    assert any("CNPJ/CPF vazio" in e for e in erros(documento="11.222.333/0001-81", exterior=exterior))
    assert any("moeda estrangeira inválido" in e for e in erros(exterior=exterior | {"v_serv_moeda": "abc"}))
    assert any("cidade" in e for e in erros(exterior=exterior | {"cidade": ""}))
    assert any("NIF" in e for e in erros(exterior=exterior | {"nif": "", "c_nao_nif": "talvez"}))
    assert erros(exterior=exterior | {"nif": "", "c_nao_nif": "Dispensado do NIF"}) == []
    assert erros(exterior=exterior) == []

    # exportar e importar de volta mantêm as colunas do exterior
    xlsx = api.get(f"/api/tabela/exportar?formato=xlsx&aba_id={aba['id']}").content
    r = api.post(
        f"/api/tabela/importar?modo=substituir&aba_id={aba['id']}",
        files={"arquivo": ("notas.xlsx", xlsx, "application/octet-stream")},
    ).json()
    assert any("tomador no exterior" in i for i in r["informacoes"]), r
    ln = r["linhas"][0]
    assert ln["exterior"]["nif"] == "98-7654321" and ln["exterior"]["v_serv_moeda"] == "90,00", ln
    csv = api.get(f"/api/tabela/exportar?formato=csv&aba_id={aba['id']}").content.decode("utf-8-sig")
    assert "País do tomador" in csv.splitlines()[0] and "New York" in csv

    lote = api.post("/api/lotes", json={"linha_ids": [ln["id"]]})
    assert lote.status_code == 200, lote.text
    api.worker.processar_lote(lote.json()["id"])
    res = api.get(f"/api/lotes/{lote.json()['id']}").json()
    assert res["contagem"] == {"autorizada": 1}, res
    assert res["emissoes"][0]["tomador_nome"] == "EXAMPLE CONSULTING LLC"
    dps = sefin.enviadas[-1]
    assert b"<NIF>98-7654321</NIF>" in dps and b"<cPais>US</cPais>" in dps and b"<comExt>" in dps
    assert b"<CNPJ>11222333000181</CNPJ>" not in dps


def test_tomador_no_exterior_com_iss(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    """Serviço prestado no Brasil, tributado (com ISS), para tomador sem CNPJ/CPF: a tributação normal com os dados de
    comércio exterior serve para tomadores de vários países (o país vem de cada linha)."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    comex = {
        "comex_md_prestacao": "1",
        "comex_vinc_prest": "0",
        "comex_tp_moeda": "220",
        "comex_mec_af_p": "01",
        "comex_mec_af_t": "01",
        "comex_mov_temp_bens": "1",
        "comex_mdic": "0",
    }
    incompleta = api.post(
        "/api/tributacoes",
        json={"nome": "Incompleta", "dados": {"c_trib_nac": "010101", "tp_ret_issqn": "1", "comex_tp_moeda": "220"}},
    )
    assert incompleta.status_code == 400 and "comércio exterior" in incompleta.text, incompleta.text
    t = _tributacao(api, "Comissão exterior", tp_ret_issqn="1", trib_issqn="1", **comex)
    aba = api.post("/api/abas", json={"nome": "Exterior", "tributacao_id": t["id"]}).json()
    base = {"v_serv_moeda": "90,00", "logradouro": "Rua 1", "numero": "1", "bairro": "Centro", "c_end_post": "1000"}
    linhas = [
        {
            "nome": "EXAMPLE LLC",
            "documento": "",
            "valor": "500,00",
            "descricao": "comissão",
            "exterior": base | {"c_pais": "US", "nif": "98-7654321", "cidade": "New York", "estado": "NY"},
        },
        {
            "nome": "EXEMPLO PTE LTD",
            "documento": "",
            "valor": "300,00",
            "descricao": "comissão",
            "exterior": base | {"c_pais": "Cingapura", "nif": "201912345K", "cidade": "Singapore", "estado": "SG"},
        },
    ]
    api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": linhas})
    ids = [ln["id"] for ln in api.get(f"/api/tabela?aba_id={aba['id']}").json()["linhas"]]
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert all(v["erros"] == [] for v in val["linhas"]), [v["erros"] for v in val["linhas"]]
    lote = api.post("/api/lotes", json={"linha_ids": ids})
    assert lote.status_code == 200, lote.text
    api.worker.processar_lote(lote.json()["id"])
    res = api.get(f"/api/lotes/{lote.json()['id']}").json()
    assert res["contagem"] == {"autorizada": 2}, res
    for dps, pais in zip(sefin.enviadas[-2:], (b"US", b"SG"), strict=True):
        assert b"<tribISSQN>1</tribISSQN>" in dps and b"<comExt>" in dps and b"<cPais>" + pais + b"</cPais>" in dps
        assert b"cPaisResult" not in dps

    # na tributação sem comércio exterior, a linha do exterior pede a tributação certa
    api.put(f"/api/abas/{aba['id']}", json={"nome": "Exterior", "tributacao_id": None})
    val = api.post("/api/tabela/validar", json={"linha_ids": ids[:1]}).json()
    assert any("O tomador fica no exterior?" in e for e in val["linhas"][0]["erros"]), val


def test_nota_avulsa_de_obra_com_deducao(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    obra = {"cep": "88010400", "logradouro": "Rua das Obras", "numero": "10", "bairro": "Centro"}
    trib = {"c_trib_nac": "070201", "c_nbs": "101011100"}
    nota = {**LINHA_PADRAO, "tributacao": trib, "obra": obra, "ajuste_bc_p": "40"}
    val = api.post("/api/avulsa/validar", json=nota).json()
    erros = val["linhas"][0]["erros"]
    # o prestador do exemplo é ME/EPP: com ISS pelo Simples só alguns serviços deduzem (070201 está entre eles)
    assert erros == [], val
    sem_obra = api.post("/api/avulsa/validar", json=nota | {"obra": None}).json()
    assert any("E0370" in e for e in sem_obra["linhas"][0]["erros"])
    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    lote = api.get(f"/api/lotes/{r.json()['id']}").json()
    assert lote["contagem"] == {"autorizada": 1}, lote
    assert b"<obra>" in sefin.enviadas[-1]
    # na tabela, o serviço de obra pede a nota avulsa
    t = _tributacao(api, "Obras", tp_ret_issqn="1", **trib)
    aba = api.post("/api/abas", json={"nome": "Obras", "tributacao_id": t["id"]}).json()
    api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": [LINHA_PADRAO]})
    linha = api.get(f"/api/tabela?aba_id={aba['id']}").json()["linhas"][0]
    val = api.post("/api/tabela/validar", json={"linha_ids": [linha["id"]]}).json()
    assert any("nota avulsa" in e for e in val["linhas"][0]["erros"])


def test_nota_avulsa_com_intermediario(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    interm = {
        "documento": "11.444.777/0001-61",
        "nome": "INTERMEDIARIA EXEMPLO LTDA",
        "c_mun": "4205407",
        "cep": "88010-400",
        "logradouro": "Rua Exemplo",
        "numero": "1",
        "bairro": "Centro",
    }
    api.put(
        "/api/clientes/11222333000181",
        json={
            "nome": "CLIENTE EXEMPLO LTDA",
            "c_mun": "4205407",
            "cep": "88010400",
            "logradouro": "Rua A",
            "numero": "1",
            "bairro": "Centro",
        },
    )
    nota = {**LINHA_PADRAO, "tributacao": {"tp_ret_issqn": "3"}, "intermediario": interm}
    sem = api.post("/api/avulsa/validar", json=nota | {"intermediario": None}).json()
    assert any("intermediário" in e for e in sem["linhas"][0]["erros"])
    val = api.post("/api/avulsa/validar", json=nota).json()
    assert val["linhas"][0]["erros"] == [], val
    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    assert api.get(f"/api/lotes/{r.json()['id']}").json()["contagem"] == {"autorizada": 1}
    assert b"<interm><CNPJ>11444777000161</CNPJ>" in sefin.enviadas[-1]
    t = _tributacao(api, "Intermediada", tp_ret_issqn="3")
    aba = api.post("/api/abas", json={"nome": "Interm", "tributacao_id": t["id"]}).json()
    api.put(f"/api/tabela?aba_id={aba['id']}", json={"linhas": [LINHA_PADRAO]})
    linha = api.get(f"/api/tabela?aba_id={aba['id']}").json()["linhas"][0]
    val = api.post("/api/tabela/validar", json={"linha_ids": [linha["id"]]}).json()
    assert any("nota avulsa" in e for e in val["linhas"][0]["erros"])


def test_arredondar_sempre_para_cima(config_fiscal):
    """Retenção com "arredondar para cima": qualquer fração de centavo sobe (70,771 → 70,78; 70,770 fica 70,77)."""
    from decimal import Decimal

    from emissor.nfse.models import aplicar_tributacao, tributacao_de
    from emissor.nfse.tributos import calcular
    from emissor.services.tributacao import normalizar

    # 1,5% de R$ 4.718,07 = 70,77105: o comum dá 70,77; para cima, 70,78.
    irrf = replace(config_fiscal, p_ret_irrf="1.50")
    assert calcular(irrf, Decimal("4718.07"))[0].v_ret_irrf == Decimal("70.77")
    assert calcular(replace(irrf, arredondar_cima=["irrf"]), Decimal("4718.07"))[0].v_ret_irrf == Decimal("70.78")
    # Conta exata (1,5% de R$ 4.718,00 = 70,77): não há o que arredondar.
    assert calcular(replace(irrf, arredondar_cima=["irrf"]), Decimal("4718.00"))[0].v_ret_irrf == Decimal("70.77")
    # Mesmo bem abaixo da metade do centavo (1% de 100,01 = 1,0001) sobe.
    cp = replace(config_fiscal, p_ret_cp="1", arredondar_cima=["cp"])
    assert calcular(cp, Decimal("100.01"))[0].v_ret_cp == Decimal("1.01")

    # PIS/COFINS retidos: sobe a parte que entra nas Contribuições Sociais; vPis/vCofins seguem base x alíquota
    # (E0694/E0696). R$ 1.000,10: CSLL 1% = 10,001; PIS 0,65% = 6,50065; COFINS 3% = 30,003.
    base = replace(
        config_fiscal,
        cst_pis_cofins="01",
        p_aliq_pis="0.65",
        p_aliq_cofins="3.00",
        tp_ret_pis_cofins="3",
        p_ret_csll="1",
    )
    t, _ = calcular(base, Decimal("1000.10"))
    assert (t.v_pis, t.v_cofins, t.v_ret_csll) == (Decimal("6.50"), Decimal("30.00"), Decimal("46.50"))
    t, _ = calcular(replace(base, arredondar_cima=["pis", "cofins", "csll"]), Decimal("1000.10"))
    assert (t.v_pis, t.v_cofins) == (Decimal("6.50"), Decimal("30.00"))
    assert (t.v_csll, t.v_ret_csll) == (Decimal("10.01"), Decimal("46.53"))  # 10,01 + 6,51 + 30,01
    t, _ = calcular(replace(base, arredondar_cima=["cofins"]), Decimal("1000.10"))
    assert t.v_ret_csll == Decimal("46.51")
    # Digitadas: a chave "contrib".
    manual = replace(base, somar_contrib_sociais=False, p_ret_contrib_sociais="3.65", arredondar_cima=["contrib"])
    assert calcular(manual, Decimal("1000.10"))[0].v_ret_csll == Decimal("36.51")  # 36,50365

    # Gravação: só chaves conhecidas, na ordem da lista; tributação antiga (sem a chave) não herda das configurações.
    dados, erros = normalizar(tributacao_de(irrf) | {"arredondar_cima": ["cp", "xyz", "irrf", "irrf"]})
    assert erros == [] and dados["arredondar_cima"] == ["irrf", "cp"]
    assert normalizar({"arredondar_cima": "irrf, csll"})[0]["arredondar_cima"] == ["irrf", "csll"]
    antiga = {k: v for k, v in tributacao_de(irrf).items() if k != "arredondar_cima"}
    assert aplicar_tributacao(replace(irrf, arredondar_cima=["irrf"]), antiga).arredondar_cima == []


def test_nota_sem_tomador(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    nota = {"nome": "", "documento": "", "valor": "250,00", "descricao": "consulta", "sem_tomador": True}

    val = api.post("/api/avulsa/validar", json=nota).json()
    assert val["linhas"][0] == {"linha_id": 0, "erros": [], "avisos": []}, val
    sem_marcar = api.post("/api/avulsa/validar", json=nota | {"sem_tomador": False}).json()
    assert "CNPJ/CPF não informado." in sem_marcar["linhas"][0]["erros"]
    r = api.post("/api/avulsa/validar", json=nota | {"documento": "11.222.333/0001-81"})
    assert r.status_code == 400 and "sem tomador" in r.json()["mensagem"]
    # Regras que exigem o tomador: ISS retido por ele (E0204) e IBS/CBS no domicílio do adquirente (E0234/E0243).
    retido = api.post("/api/avulsa/validar", json=nota | {"tributacao": {"tp_ret_issqn": "2", "p_aliq_iss": "2.00"}})
    assert any("E0204" in e for e in retido.json()["linhas"][0]["erros"])
    ibs = {"ibscbs": True, "ibscbs_c_ind_op": "100301"}
    assert any(
        "E0243" in e
        for e in api.post("/api/avulsa/validar", json=nota | {"tributacao": ibs}).json()["linhas"][0]["erros"]
    )
    local = api.post("/api/avulsa/validar", json=nota | {"tributacao": ibs | {"ibscbs_c_ind_op": "030101"}}).json()
    assert local["linhas"][0]["erros"] == [], local

    r = api.post("/api/avulsa", json=nota)
    assert r.status_code == 200, r.text
    api.worker.processar_lote(r.json()["id"])
    lote = api.get(f"/api/lotes/{r.json()['id']}").json()
    assert lote["contagem"] == {"autorizada": 1}, lote
    assert b"<toma>" not in sefin.enviadas[-1]
    e = lote["emissoes"][0]
    assert e["tomador_documento"] == "" and e["tomador_nome"] == ""
    pdf = api.get(f"/api/emissoes/{e['id']}/pdf")
    assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF")
    assert api.get(f"/api/emissoes/{e['id']}/copia").json()["nota"]["sem_tomador"] is True

    # Na tabela: linha sem CNPJ/CPF e sem nome sai sem tomador (com aviso); só o nome continua sendo erro.
    linhas = [
        {"nome": "", "documento": "", "valor": "100", "descricao": "honorarios"},
        {"nome": "SO O NOME", "documento": "", "valor": "100", "descricao": "honorarios"},
    ]
    ids = [ln["id"] for ln in api.put("/api/tabela", json={"linhas": linhas}).json()["linhas"]]
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    sem, so_nome = val["linhas"]
    assert sem["erros"] == [] and any("sem tomador" in a for a in sem["avisos"]), sem
    assert any("apague também o nome" in x for x in so_nome["erros"])
    lote = _emitir(api, ids[:1])
    assert lote["contagem"] == {"autorizada": 1}, lote
    assert b"<toma>" not in sefin.enviadas[-1]


def test_moedas_tem_o_real():
    # cliente do exterior que paga em reais: a tabela do Banco Central tem o Real (790), a de cotações do PTAX não
    from emissor.nfse import codes

    assert codes.moedas()["790"] == "BRL - Real"
    assert "790" in list(codes.moedas())[:3]  # junto do dólar e do euro, no topo da lista


def _texto_pdf(pdf: bytes) -> str:
    import io

    from pypdf import PdfReader

    return " ".join((p.extract_text() or "") for p in PdfReader(io.BytesIO(pdf)).pages)


def test_previa_da_nota_avulsa_nao_envia_nem_reserva_numero(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    t = _tributacao(api, p_ret_irrf="1.5")
    proximo = api.get("/api/config").json()["proximo_ndps_homologacao"]
    nota = {"nome": "", "documento": "11.222.333/0001-81", "valor": "1.000,00", "descricao": "parecer de {mes}"}

    r = api.post("/api/avulsa/previa", json=nota | {"tributacao_id": t["id"], "aliquota_iss": "2"})
    assert r.status_code == 200, r.text
    assert r.headers["content-type"] == "application/pdf" and r.content.startswith(b"%PDF")
    assert r.headers["content-disposition"].startswith("inline")
    texto = _texto_pdf(r.content)
    assert "PRÉVIA SEM VALOR FISCAL" in texto and "CLIENTE EXEMPLO LTDA" in texto
    assert "parecer de " in texto and "{mes}" not in texto  # variáveis trocadas como na emissão
    # ISS retido a 2% de 1.000 (R$ 20,00) e IRRF de 1,5% (R$ 15,00) saem do líquido: R$ 965,00
    assert "R$ 20,00" in texto and "R$ 15,00" in texto and "R$ 965,00" in texto
    assert sefin.enviadas == [] and api.get("/api/config").json()["proximo_ndps_homologacao"] == proximo
    assert api.get("/api/emissoes").json()["total"] == 0

    # Sem a alíquota, o ISS fica para a Sefin e a prévia avisa
    texto = _texto_pdf(api.post("/api/avulsa/previa", json=nota | {"tributacao_id": t["id"]}).content)
    assert "alíquota da prefeitura" in texto

    ruim = api.post("/api/avulsa/previa", json=nota | {"valor": "0"})
    assert ruim.status_code == 400 and ruim.json()["detalhes"]


def test_previa_da_tributacao_numa_nota_de_exemplo(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    # Depois de uma nota autorizada, o prestador da prévia sai com o nome e o endereço dela
    lote = api.post(
        "/api/avulsa", json={"nome": "", "documento": "11.222.333/0001-81", "valor": "10", "descricao": "a"}
    )
    api.worker.processar_lote(lote.json()["id"])
    enviadas = len(sefin.enviadas)
    dados = {"c_trib_nac": "010101", "tp_ret_issqn": "1", "p_ret_irrf": "1.5"}

    r = api.post("/api/tributacoes/previa", json={"dados": dados, "valor": "2.000,00", "aliquota_iss": "5"})
    assert r.status_code == 200, r.text
    texto = _texto_pdf(r.content)
    assert "TOMADOR DE EXEMPLO" in texto and "PRESTADOR EXEMPLO LTDA" in texto
    assert "R$ 100,00" in texto and "R$ 1.970,00" in texto  # ISS não retido; o IRRF (R$ 30,00) sai do líquido
    assert len(sefin.enviadas) == enviadas
    assert api.post("/api/tributacoes/previa", json={"dados": dados, "valor": ""}).status_code == 400
    invalida = api.post("/api/tributacoes/previa", json={"dados": {"c_trib_nac": "12"}})
    assert invalida.status_code == 400
