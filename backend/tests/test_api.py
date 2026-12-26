"""Fluxo completo pela API: onboarding → tabela → lote → emissões → downloads."""

import io
import json
import zipfile

import httpx
import pytest
from fastapi.testclient import TestClient

from emissor import config
from emissor.api.app import create_app
from emissor.nfse.client import SefinClient, gzip_b64
from emissor.services import emissao as emissao_service

from .conftest import SENHA_PFX, entrar_como_admin


class SefinFalsa:
    """Autoriza toda DPS, devolvendo a NFS-e de exemplo; comportamento ajustável por CNPJ do tomador."""

    def __init__(self, nfse_xml: bytes):
        self.nfse_xml = nfse_xml
        self.rejeitar: set[str] = set()
        self.cair: set[str] = set()
        self.enviadas: list[bytes] = []
        self.numero = 100

    def handler(self, req: httpx.Request) -> httpx.Response:
        if req.method == "POST":
            import base64
            import gzip

            dps = gzip.decompress(base64.b64decode(json.loads(req.content)["dpsXmlGZipB64"]))
            self.enviadas.append(dps)
            for doc in self.cair:
                if doc.encode() in dps:
                    return httpx.Response(403, text="Forbidden")
            for doc in self.rejeitar:
                if doc.encode() in dps:
                    return httpx.Response(400, json={"erros": [{"Codigo": "E0999", "Descricao": "Tomador rejeitado"}]})
            self.numero += 1
            nfse = self.nfse_xml.replace(b"<nNFSe>6</nNFSe>", f"<nNFSe>{self.numero}</nNFSe>".encode())
            return httpx.Response(201, json={"chaveAcesso": "4" * 50, "nfseXmlGZipB64": gzip_b64(nfse)})
        return httpx.Response(404)


@pytest.fixture
def sefin(nfse_exemplo_bytes):
    return SefinFalsa(nfse_exemplo_bytes)


@pytest.fixture
def api(sefin):
    w = emissao_service.EmissionWorker(
        client_factory=lambda amb, cert: SefinClient(amb, cert, transport=httpx.MockTransport(sefin.handler)),
        dormir=lambda s: None,
    )
    emissao_service.definir_worker(w)
    with TestClient(create_app(iniciar_worker=False)) as c:
        entrar_como_admin(c)
        c.worker = w
        yield c


def _onboarding(api, pfx_bytes, nfse_exemplo_bytes):
    r = api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": SENHA_PFX})
    assert r.status_code == 200, r.text
    assert r.json()["cnpj"] == "11444777000161"
    r = api.post("/api/onboarding/xmls", files=[("arquivos", ("n.xml", nfse_exemplo_bytes))])
    assert r.status_code == 200, r.text
    dados = r.json()
    assert dados["fiscal"]["c_trib_nac"] == "171901"
    assert dados["linhas_sugeridas"][0]["documento"] == "11222333000181"
    r = api.post(
        "/api/onboarding/concluir",
        json={"fiscal": dados["fiscal"], "ambiente": "2", "serie": 1, "linhas": dados["linhas_sugeridas"]},
    )
    assert r.status_code == 200, r.text
    assert r.json()["pronto_para_emitir"] is True
    return dados


def test_status_inicial(api):
    r = api.get("/api/status").json()
    assert r["onboarding_concluido"] is False
    assert r["pronto_para_emitir"] is False
    assert "Nenhum certificado digital carregado." in r["problemas"]


def test_certificado_senha_errada(api, pfx_bytes):
    r = api.post("/api/certificado", files={"arquivo": ("c.pfx", pfx_bytes)}, data={"senha": "x"})
    assert r.status_code == 400
    assert r.json()["mensagem"] == "Senha do certificado incorreta."


def test_fluxo_completo(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    tabela = api.get("/api/tabela").json()["linhas"]
    assert len(tabela) == 1 and tabela[0]["valor"] == "490.00"

    # Edita em massa: adiciona duas linhas (uma com CPF) e salva a tabela inteira
    linhas = tabela + [
        {
            "nome": "OUTRO CLIENTE LTDA",
            "documento": "11.444.777/0001-61",
            "valor": "1.234,50",
            "descricao": "honorarios",
        },
        {"nome": "PESSOA FISICA", "documento": "529.982.247-25", "valor": 100, "descricao": "consultoria"},
    ]
    tabela = api.put("/api/tabela", json={"linhas": linhas}).json()["linhas"]
    assert [ln["valor"] for ln in tabela] == ["490.00", "1234.50", "100.00"]
    ids = [ln["id"] for ln in tabela]

    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert val["problemas"] == [] and val["total"] == "1824.50"
    assert all(not v["erros"] for v in val["linhas"])
    assert any("sem o endereço" in a for v in val["linhas"] for a in v["avisos"])

    lote = api.post("/api/lotes", json={"linha_ids": ids}).json()
    assert lote["status"] == "em_andamento" and lote["total"] == 3
    api.worker.processar_lote(lote["id"])

    lote = api.get(f"/api/lotes/{lote['id']}").json()
    assert lote["status"] == "concluido"
    assert lote["contagem"] == {"autorizada": 3}
    assert [e["n_dps"] for e in lote["emissoes"]] == [1, 2, 3]
    assert len(sefin.enviadas) == 3
    assert b"<CPF>52998224725</CPF>" in sefin.enviadas[2]
    assert b"<xLgr>RUA EXEMPLO</xLgr>" in sefin.enviadas[0]  # endereço vindo do cadastro importado

    cfg = api.get("/api/config").json()
    assert cfg["proximo_ndps_homologacao"] == 4 and cfg["proximo_ndps_producao"] == 1

    tabela = api.get("/api/tabela").json()["linhas"]
    assert all(ln["ultima_emissao"]["status"] == "autorizada" for ln in tabela)

    lista = api.get("/api/emissoes", params={"status": "autorizada"}).json()
    assert lista["total"] == 3 and lista["valor_autorizado"] == "1824.50"
    eid = lista["itens"][0]["id"]
    r = api.get(f"/api/emissoes/{eid}/xml")
    assert r.status_code == 200 and b"<NFSe" in r.content
    assert "NFSe-0103" in r.headers["content-disposition"]
    r = api.get(f"/api/emissoes/{eid}/pdf")
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    assert "NFSe-0103" in r.headers["content-disposition"] and ".pdf" in r.headers["content-disposition"]
    assert not list(config.PDF_DIR.rglob("*.pdf"))  # o PDF é gerado no download, não fica guardado

    ids_zip = [e["id"] for e in lista["itens"]]
    r = api.post("/api/emissoes/zip", json={"ids": ids_zip + ids_zip, "conteudo": "ambos"})  # repetidos entram 1x
    assert r.status_code == 200
    nomes = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert len([n for n in nomes if n.startswith("xml/")]) == 3
    assert len([n for n in nomes if n.startswith("pdf/")]) == 3

    # Todas as notas do filtro, sem escolher uma a uma (vai além da página da lista)
    r = api.get("/api/emissoes/zip", params={"conteudo": "xml", "status": "autorizada"})
    assert r.status_code == 200 and len(zipfile.ZipFile(io.BytesIO(r.content)).namelist()) == 3
    assert api.get("/api/emissoes/zip", params={"q": "ninguém com esse nome"}).status_code == 400
    assert api.get("/api/emissoes/zip", params={"conteudo": "doc"}).status_code == 400

    # Segunda emissão para o mesmo cliente/valor no mês gera aviso de duplicidade
    val = api.post("/api/tabela/validar", json={"linha_ids": [ids[0]]}).json()
    assert any("Já existe NFS-e" in a for a in val["linhas"][0]["avisos"])


def test_linhas_invalidas_bloqueiam_lote(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    tabela = api.put(
        "/api/tabela",
        json={
            "linhas": [
                {"nome": "X", "documento": "11111111111111", "valor": "10", "descricao": "a"},
                {"nome": "", "documento": "", "valor": "abc", "descricao": ""},
            ]
        },
    ).json()["linhas"]
    r = api.post("/api/lotes", json={"linha_ids": [ln["id"] for ln in tabela]})
    assert r.status_code == 400
    corpo = r.json()
    assert "2 linha(s) com erro" in corpo["mensagem"]
    erros = [e for d in corpo["detalhes"] for e in d["erros"]]
    assert any("CNPJ/CPF inválido" in e for e in erros)
    assert any("Valor inválido" in e for e in erros)
    assert any("Descrição" in e for e in erros)


def test_rejeicao_nao_interrompe_e_certificado_recusado_interrompe(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    linhas = [
        {"nome": "A", "documento": "11222333000181", "valor": "10", "descricao": "a"},
        {"nome": "B", "documento": "11444777000161", "valor": "20", "descricao": "b"},
        {"nome": "C", "documento": "52998224725", "valor": "30", "descricao": "c"},
        {"nome": "D", "documento": "11222333000181", "valor": "40", "descricao": "d"},
    ]
    ids = [ln["id"] for ln in api.put("/api/tabela", json={"linhas": linhas}).json()["linhas"]]
    sefin.rejeitar.add("11444777000161</CNPJ><xNome>B")
    sefin.cair.add("52998224725")
    lote = api.post("/api/lotes", json={"linha_ids": ids}).json()
    api.worker.processar_lote(lote["id"])
    lote = api.get(f"/api/lotes/{lote['id']}").json()
    assert [e["status"] for e in lote["emissoes"]] == ["autorizada", "rejeitada", "erro", "nao_enviada"]
    assert lote["status"] == "interrompido"
    assert "Certificado recusado" in lote["motivo_interrupcao"]
    rej = lote["emissoes"][1]["erro"]
    assert rej["tipo"] == "rejeicao" and rej["mensagens"][0]["codigo"] == "E0999"
    assert lote["emissoes"][3]["erro"]["resumo"].startswith("Não enviada")


def test_retomada_apos_queda_do_servidor(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    """Emissão ficou 'processando' (servidor caiu após gravar a DPS): retoma sem duplicar."""
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    ids = [ln["id"] for ln in api.get("/api/tabela").json()["linhas"]]
    lote = api.post("/api/lotes", json={"linha_ids": ids}).json()

    w = api.worker
    original = w._processar

    def cai_apos_preparar(e, client, cert, fiscal, amb):
        w._preparar(e, cert, fiscal, amb)  # grava DPS e reserva número, mas "cai" antes de enviar
        raise KeyboardInterrupt

    w._processar = cai_apos_preparar
    with pytest.raises(KeyboardInterrupt):
        w.processar_lote(lote["id"])
    w._processar = original

    e = api.get(f"/api/lotes/{lote['id']}").json()["emissoes"][0]
    assert e["status"] == "processando" and e["n_dps"] == 1

    from emissor.db import Lote, sessao

    with sessao() as s:  # o finally marcou o lote; simula estado real pós-queda
        lt = s.get(Lote, lote["id"])
        lt.status = "em_andamento"
        s.add(lt)
        s.commit()
    w.processar_lote(lote["id"])
    e = api.get(f"/api/lotes/{lote['id']}").json()["emissoes"][0]
    assert e["status"] == "autorizada" and e["n_dps"] == 1
    assert len(sefin.enviadas) == 1  # consultou /dps (404) e enviou a mesma DPS uma vez
    assert api.get("/api/config").json()["proximo_ndps_homologacao"] == 2


def test_importar_exportar_tabela(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    csv_bytes = "Nome;CNPJ;Valor;Descrição\nEMPRESA A;11.222.333/0001-81;R$ 1.500,00;honorários 09/2026\n".encode(
        "cp1252"
    )
    r = api.post("/api/tabela/importar", params={"modo": "acrescentar"}, files={"arquivo": ("t.csv", csv_bytes)})
    assert r.status_code == 200, r.text
    linhas = r.json()["linhas"]
    assert len(linhas) == 2 and linhas[1]["valor"] == "1500.00" and linhas[1]["descricao"] == "honorários 09/2026"

    r = api.get("/api/tabela/exportar", params={"formato": "xlsx"})
    assert r.status_code == 200
    r2 = api.post("/api/tabela/importar", files={"arquivo": ("t.xlsx", r.content)})
    assert [ln["documento"] for ln in r2.json()["linhas"]] == ["11222333000181", "11222333000181"]

    r = api.post("/api/tabela/importar", files={"arquivo": ("t.pdf", b"x")})
    assert r.status_code == 400 and "Formato não suportado" in r.json()["mensagem"]


def test_competencia_e_informacoes_adicionais(api, sefin, pfx_bytes, nfse_exemplo_bytes):
    from datetime import date

    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    hoje = date.today()
    anterior = date(hoje.year - 1, 12, 1) if hoje.month == 1 else date(hoje.year, hoje.month - 1, 1)
    csv_bytes = (
        "Nome;CNPJ;Valor;Descrição;Competência;Informações adicionais\n"
        f"EMPRESA A;11.222.333/0001-81;100,00;mensalidade {{mes}};{anterior:%m/%Y};Contrato 12 {{competencia}}\n"
        "EMPRESA A;11.222.333/0001-81;200,00;avulso;;\n"
    ).encode("cp1252")
    r = api.post("/api/tabela/importar", files={"arquivo": ("t.csv", csv_bytes)})
    assert r.status_code == 200, r.text
    linhas = r.json()["linhas"]
    assert linhas[0]["competencia"] == f"{anterior:%m/%Y}" and linhas[0]["info_adicional"].startswith("Contrato 12")
    assert linhas[1]["competencia"] == "" and linhas[1]["info_adicional"] == ""

    # A exportação leva as colunas que alguma linha usa (e as pedidas).
    r = api.get("/api/tabela/exportar", params={"formato": "csv"})
    cabecalho = r.content.decode("utf-8-sig").splitlines()[0]
    assert "Competência" in cabecalho and "Informações adicionais" in cabecalho

    ids = [ln["id"] for ln in linhas]
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert not val["linhas"][0]["erros"]
    assert any("apuração de" in a for a in val["linhas"][0]["avisos"])

    # Competência depois da emissão: a Sefin recusaria (E0015).
    futura = api.put(
        "/api/tabela",
        json={"linhas": [linhas[0] | {"competencia": f"{date(hoje.year + 1, 1, 1):%d/%m/%Y}"}, linhas[1]]},
    ).json()["linhas"]
    val = api.post("/api/tabela/validar", json={"linha_ids": ids}).json()
    assert any("E0015" in e for e in val["linhas"][0]["erros"])
    api.put("/api/tabela", json={"linhas": [futura[0] | {"competencia": linhas[0]["competencia"]}, futura[1]]})

    lote = api.post("/api/lotes", json={"linha_ids": ids}).json()
    api.worker.processar_lote(lote["id"])
    assert api.get(f"/api/lotes/{lote['id']}").json()["contagem"] == {"autorizada": 2}
    com, sem = sefin.enviadas
    assert f"<dCompet>{anterior.isoformat()}</dCompet>".encode() in com
    assert f"Contrato 12 {anterior:%m/%Y}".encode() in com and b"<xInfComp>" in com
    assert f"<dCompet>{hoje.isoformat()}</dCompet>".encode() in sem and b"<xInfComp>" not in sem


def test_importar_relatorio_da_shopee_cadastra_clientes(api, pfx_bytes, nfse_exemplo_bytes, monkeypatch):
    from emissor.db import Cliente
    from emissor.services import clientes as clientes_service

    from .test_servicos import RELATORIO_SHOPEE

    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    r = api.post("/api/tabela/importar", files={"arquivo": ("shopee.csv", RELATORIO_SHOPEE.encode("cp1252"))})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["reconhecido"] == "shopee" and corpo["importadas"] == 2
    assert corpo["linhas"][0]["descricao"].startswith("Comissão Extra de afiliado Shopee")

    # O tomador do XML do onboarding já estava cadastrado: o relatório só completa o que faltava.
    a = api.get("/api/clientes/11222333000181").json()
    assert a["email"] == "contato@lojaa.com.br" and a["origem"] == "xml"
    b = api.get("/api/clientes/03017190000148").json()
    assert b["nome"] == "LOJA B" and b["origem"] == "planilha" and not b["endereco_completo"]

    # Sem endereço completo, a consulta automática ainda vai à Receita e só completa o que faltou.
    pedidos = []

    def consultar(doc, http=None):
        pedidos.append(doc)
        return clientes_service.ConsultaCnpj(
            True,
            "brasilapi",
            Cliente(
                documento=doc,
                nome="NOME DA RECEITA",
                cep="01001000",
                logradouro="Praça da Sé",
                bairro="Sé",
                c_mun="3550308",
                email="receita@x.com",
                origem="brasilapi",
            ),
        )

    monkeypatch.setattr(clientes_service, "consultar_cnpj", consultar)
    r = api.post("/api/clientes/consultar-pendentes", json={"documentos": ["11222333000181", "03017190000148"]})
    assert r.status_code == 200, r.text
    assert pedidos == ["03017190000148"]  # o outro já tem cadastro com endereço
    b = api.get("/api/clientes/03017190000148").json()
    assert b["nome"] == "LOJA B" and b["origem"] == "brasilapi" and b["endereco_completo"]  # o nome do relatório fica


def test_relatorio_de_comissoes_acha_o_cnpj_pelo_nome(api, pfx_bytes, nfse_exemplo_bytes):
    from .test_servicos import CAB_COMISSOES

    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    nome = api.get("/api/clientes/11222333000181").json()["nome"]
    csv_bytes = (
        CAB_COMISSOES + f"P1,Concluído,{nome.lower()},1,10,1,2.5,2.5,3.5,Concluído\n"
        "P2,Concluído,Loja Nova,2,10,1,1.25,1.25,2.25,Concluído\n"
    ).encode()
    r = api.post("/api/tabela/importar", files={"arquivo": ("AffiliateCommissionReport.csv", csv_bytes)})
    assert r.status_code == 200, r.text
    corpo = r.json()
    assert corpo["reconhecido"] == "shopee_comissoes"
    assert [(ln["documento"], ln["valor"]) for ln in corpo["linhas"]] == [("11222333000181", "2.50"), ("", "1.25")]
    assert "1 loja(s) sem CNPJ" in corpo["informacoes"][-1]


def test_config_invalida(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    r = api.put("/api/config", json={"serie": 70000})
    assert r.status_code == 400 and "Série" in r.json()["mensagem"]
    fiscal = api.get("/api/config").json()["fiscal"]
    r = api.put("/api/config", json={"fiscal": {**fiscal, "c_trib_nac": "12", "c_mun_emissor": "9999999"}})
    assert r.status_code == 400
    assert len(r.json()["detalhes"]) == 2


def test_diagnostico_sem_segredos(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    r = api.get("/api/diagnostico")
    assert r.status_code == 200
    z = zipfile.ZipFile(io.BytesIO(r.content))
    resumo = json.loads(z.read("resumo.json"))
    assert resumo["certificado"]["cnpj"] == "11444777000161"
    todo = b"".join(z.read(n) for n in z.namelist())
    assert SENHA_PFX.encode() not in todo


def test_rota_api_inexistente_retorna_json(api):
    r = api.get("/api/nao-existe")
    assert r.status_code == 404


def test_desfazer_exclusao_de_linha_religa_a_emissao(api):
    """Linha excluída que volta pelo "Desfazer" mantém o id e a última emissão (se a emissão for dela)."""
    from emissor.db import Emissao, LinhaTabela, sessao

    linha = {"nome": "Cliente", "documento": "11222333000181", "valor": "10,00", "descricao": "Serviço"}
    lid = api.put("/api/tabela", json={"linhas": [linha]}).json()["linhas"][0]["id"]
    with sessao() as s:
        em = Emissao(
            linha_id=lid,
            ambiente="2",
            status="autorizada",
            tomador_documento="11222333000181",
            tomador_nome="Cliente",
            valor="10.00",
            descricao="Serviço",
            numero_nfse="7",
        )
        alheia = Emissao(
            linha_id=lid + 999, ambiente="2", tomador_documento="1", tomador_nome="x", valor="1", descricao="x"
        )
        s.add(em)
        s.add(alheia)
        s.commit()
        ln = s.get(LinhaTabela, lid)
        ln.ultima_emissao_id = em.id
        s.add(ln)
        s.commit()
        em_id, alheia_id = em.id, alheia.id

    assert api.put("/api/tabela", json={"linhas": []}).json()["linhas"] == []
    r = api.put("/api/tabela", json={"linhas": [{**linha, "id": lid, "ultima_emissao_id": em_id}]}).json()["linhas"]
    assert r[0]["id"] == lid and r[0]["ultima_emissao"]["numero_nfse"] == "7"

    # Emissão de outra linha não é religada.
    api.put("/api/tabela", json={"linhas": []})
    r = api.put("/api/tabela", json={"linhas": [{**linha, "id": lid, "ultima_emissao_id": alheia_id}]}).json()["linhas"]
    assert r[0]["id"] == lid and r[0]["ultima_emissao"] is None


def test_endereco_com_caractere_nulo_responde_404(tmp_path, monkeypatch):
    from emissor.api import app as modulo

    (tmp_path / "assets").mkdir()
    (tmp_path / "index.html").write_text("<html></html>")
    monkeypatch.setattr(modulo, "FRONTEND_DIST", tmp_path)
    with TestClient(modulo.create_app(iniciar_worker=False)) as c:
        assert c.get("/admin/%00.env").status_code == 404  # robôs: antes dava erro 500
        assert c.get("/" + "a" * 300).status_code == 404  # nome longo demais: antes dava erro 500
        assert c.get("/ui/..%2F" + "b" * 300).status_code == 404
        assert c.get("/..%2F..%2Fetc%2Fpasswd").text == "<html></html>"  # fora da pasta: só a tela
        assert c.get("/qualquer").status_code == 200


def test_tabela_guarda_a_conta_do_valor(api, pfx_bytes, nfse_exemplo_bytes):
    _onboarding(api, pfx_bytes, nfse_exemplo_bytes)
    linhas = [
        {"nome": "A", "documento": "11222333000181", "valor": "375.00", "valor_conta": "=300+23+52", "descricao": "a"},
        {"nome": "B", "documento": "11222333000181", "valor": "abc", "valor_conta": "=abc", "descricao": "b"},
        {"nome": "C", "documento": "11222333000181", "valor": "10", "valor_conta": "10", "descricao": "c"},
    ]
    r = api.put("/api/tabela", json={"linhas": linhas}).json()["linhas"]
    assert [(ln["valor"], ln["valor_conta"]) for ln in r] == [("375.00", "=300+23+52"), ("abc", None), ("10.00", None)]
    assert api.get("/api/tabela").json()["linhas"][0]["valor_conta"] == "=300+23+52"


def test_lista_de_clientes_paginada(api):
    for doc, nome in (("11222333000181", "BETA LTDA"), ("11444777000161", "ALFA LTDA"), ("52998224725", "GAMA SILVA")):
        assert api.put(f"/api/clientes/{doc}", json={"nome": nome}).status_code == 200
    # Sem página: a lista inteira, como antes.
    assert [c["nome"] for c in api.get("/api/clientes").json()] == ["ALFA LTDA", "BETA LTDA", "GAMA SILVA"]
    r = api.get("/api/clientes", params={"pagina": 2, "por_pagina": 2}).json()
    assert r["total"] == 3 and r["pagina"] == 2 and [c["nome"] for c in r["itens"]] == ["GAMA SILVA"]
    # Página além da última volta para a última; a busca vale antes de paginar.
    r = api.get("/api/clientes", params={"q": "ltda", "pagina": 9, "por_pagina": 1}).json()
    assert r["total"] == 2 and r["pagina"] == 2 and [c["nome"] for c in r["itens"]] == ["BETA LTDA"]
    r = api.get("/api/clientes", params={"q": "nada", "pagina": 1}).json()
    assert r == {"itens": [], "total": 0, "pagina": 1, "por_pagina": 50}
