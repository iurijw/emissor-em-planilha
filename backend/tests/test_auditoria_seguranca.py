"""Regressões da auditoria de segurança de 2026-10-11."""

from __future__ import annotations

import io
import zipfile

from openpyxl import load_workbook

from emissor.db import Configuracao
from emissor.nfse.constants import Ambiente
from emissor.services import clientes, tabela


def test_exportacao_nao_gera_formula():
    linhas = [
        {
            "nome": '=HYPERLINK("http://x.invalid";"a")',
            "documento": "11222333000181",
            "valor": "10",
            "descricao": "@SUM(1)",
        },
        {"nome": "B", "documento": "=1+1", "valor": "10", "descricao": "x"},
    ]
    ws = load_workbook(io.BytesIO(tabela.exportar_xlsx(linhas))).active
    assert ws["A2"].data_type == "s" and ws["D2"].data_type == "s"
    assert ws["B3"].data_type == "s" and ws["B3"].value == "=1+1"
    csv = tabela.exportar_csv(linhas).decode("utf-8-sig").splitlines()[1]
    assert csv.startswith("\"'=HYPERLINK") and csv.endswith(";'@SUM(1)")
    # Reimportar o CSV devolve o texto original.
    res = tabela.importar("t.csv", tabela.exportar_csv(linhas))
    assert res.linhas[0].nome == linhas[0]["nome"] and res.linhas[0].descricao == "@SUM(1)"


def test_planilha_das_notas_sem_formula_em_nenhuma_coluna():
    """Relato de 04/12/2026: nome da tributação e da empresa viravam fórmula na planilha das notas."""
    from decimal import Decimal

    from emissor.services.relatorio import LinhaRelatorio, xlsx_bytes

    zero = Decimal("0")
    r = LinhaRelatorio(
        competencia="12/2026", numero="1", emissao="01/12/2026", situacao="Autorizada",
        tomador="=1+1", documento="=1+1", municipio_tomador="=1+1", servico="=1+1",
        descricao="=1+1", valor=Decimal("100"), base_iss=Decimal("100"), aliquota_iss=Decimal("2"),
        iss=Decimal("2"), iss_retido=False, irrf=zero, csll=zero, inss=zero, pis=zero, cofins=zero,
        total_retido=zero, liquido=Decimal("100"), valor_operacao=None, copropriedade=None,
        desconto_incondicionado=None, ajustes_ibscbs=None, base_ibscbs=None, ibs=None, cbs=None,
        c_class_trib="=1+1", tributacao='=HYPERLINK("http://x.invalid","a")', ambiente="Homologacao",
        chave="=1+1", conta=True, ordem="202612", empresa="=1+1", empresa_cnpj="=1+1",
    )  # fmt: skip
    dados = xlsx_bytes([r], com_empresa=True)
    with zipfile.ZipFile(io.BytesIO(dados)) as z:
        assert b"<f>" not in z.read("xl/worksheets/sheet1.xml")
    ws = load_workbook(io.BytesIO(dados)).active
    assert '=HYPERLINK("http://x.invalid","a")' in [c.value for c in ws[2]]


def test_importacao_limita_linhas(monkeypatch):
    monkeypatch.setattr(tabela, "MAX_LINHAS", 3)
    csv = "Nome;CNPJ/CPF;Valor;Descrição\n" + "A;11222333000181;1;x\n" * 4
    try:
        tabela.importar("t.csv", csv.encode())
    except tabela.ImportacaoError as exc:
        assert "linhas" in str(exc)
    else:
        raise AssertionError("deveria recusar")


def test_zip_de_xmls_tem_limite_somado(monkeypatch):
    monkeypatch.setattr(clientes, "MAX_ZIP_DESCOMPACTADO", 2_500_000)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        z.writestr("a.xml", b"<a>" + b" " * 1_000_000 + b"</a>")
    um_zip = buf.getvalue()
    res = clientes.ResultadoImportacaoXml()
    saida = clientes._expandir_arquivos([(f"z{i}.zip", um_zip) for i in range(4)], res)
    assert len(saida) == 2 and len(res.ignorados) == 2


def test_ndps_usa_o_ambiente_do_lote():
    cfg = Configuracao(ambiente=Ambiente.HOMOLOGACAO.value, proximo_ndps_homologacao=5, proximo_ndps_producao=40)
    assert cfg.proximo_ndps(Ambiente.PRODUCAO) == 40
    cfg.avancar_ndps(40, Ambiente.PRODUCAO)
    assert (cfg.proximo_ndps_producao, cfg.proximo_ndps_homologacao) == (41, 5)
