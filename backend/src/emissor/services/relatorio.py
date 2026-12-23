"""Planilha das emissões filtradas: uma linha por nota, com ISS, retenções e líquido lidos do XML da NFS-e.

Os valores vêm do XML autorizado (o que a Sefin calculou), não da tabela. Notas canceladas ou substituídas aparecem
com a situação, em cinza.
"""

from __future__ import annotations

import csv
import io
import logging
from dataclasses import dataclass
from decimal import Decimal, InvalidOperation

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill
from openpyxl.utils import get_column_letter

from emissor.db import Emissao
from emissor.nfse import bens_moveis, codes
from emissor.nfse.documentos import formatar_documento
from emissor.nfse.models import RETENCOES_PIS_COFINS, csll_sem_pis_cofins
from emissor.nfse.xml_reader import NFSeDoc, NfseXmlError
from emissor.services import arquivos
from emissor.services.tabela import _texto_csv, sem_formulas

log = logging.getLogger(__name__)

MAX_NOTAS = 20_000

SITUACAO = {"autorizada": "Autorizada", "cancelada": "Cancelada", "substituida": "Substituída"}
ZERO = Decimal("0")


@dataclass
class LinhaRelatorio:
    competencia: str  # MM/AAAA
    numero: str
    emissao: str  # dd/mm/aaaa
    situacao: str
    tomador: str
    documento: str
    municipio_tomador: str
    servico: str  # cTribNac
    descricao: str
    valor: Decimal
    base_iss: Decimal | None
    aliquota_iss: Decimal | None
    iss: Decimal | None
    iss_retido: bool
    irrf: Decimal
    csll: Decimal
    inss: Decimal
    pis: Decimal
    cofins: Decimal
    total_retido: Decimal
    liquido: Decimal
    # IBS/CBS (o que a Sefin calculou) e locação de imóvel (99.03)
    valor_operacao: Decimal | None  # gLocacao/vTotOper: valor total do aluguel (sem a proporção do coproprietário)
    copropriedade: Decimal | None
    desconto_incondicionado: Decimal | None
    ajustes_ibscbs: Decimal | None  # vCalcAjusteBCLocImoveis (locação) ou vCalcAjusteBCIBSCBS
    base_ibscbs: Decimal | None
    ibs: Decimal | None
    cbs: Decimal | None
    c_class_trib: str
    tributacao: str
    ambiente: str
    chave: str
    conta: bool  # autorizada (canceladas e substituídas saem em cinza)
    ordem: str  # AAAAMM, para ordenar
    # Pesquisa em várias empresas: a empresa emitente de cada nota (colunas no fim da planilha)
    empresa: str = ""
    empresa_cnpj: str = ""
    # Locação de bens móveis (99.04.01): "NCM x quantidade" de cada bem, separados por "; "
    bens_moveis: str = ""

    @property
    def iss_retido_valor(self) -> Decimal:
        return (self.iss or ZERO) if self.iss_retido else ZERO


def _dec(v: str | None) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(v)
    except InvalidOperation:
        return None


def _linha(e: Emissao, doc: NFSeDoc) -> LinhaRelatorio:
    d, v = doc.dps, doc.t
    tp_ret_iss = d("valores/trib/tribMun/tpRetISSQN")
    pc = "valores/trib/tribFed/piscofins"
    pis_ret, cofins_ret, _ = RETENCOES_PIS_COFINS.get(d(f"{pc}/tpRetPisCofins") or "", (False, False, None))
    irrf = _dec(d("valores/trib/tribFed/vRetIRRF")) or ZERO
    inss = _dec(d("valores/trib/tribFed/vRetCP")) or ZERO
    pis = (_dec(d(f"{pc}/vPis")) or ZERO) if pis_ret else ZERO
    cofins = (_dec(d(f"{pc}/vCofins")) or ZERO) if cofins_ret else ZERO
    # vRetCSLL = Contribuições Sociais - Retidas (CSLL + PIS/COFINS retidos); a coluna CSLL mostra só a CSLL.
    tp_ret = d(f"{pc}/tpRetPisCofins")
    csll = csll_sem_pis_cofins(_dec(d("valores/trib/tribFed/vRetCSLL")), tp_ret, pis, cofins) or ZERO
    valor = doc.valor_servico
    iss = _dec(v("valores/vISSQN"))
    iss_retido = tp_ret_iss in ("2", "3")
    total_ret = _dec(v("valores/vTotalRet"))
    if total_ret is None:
        total_ret = irrf + csll + inss + pis + cofins + ((iss or ZERO) if iss_retido else ZERO)
    liquido = _dec(v("valores/vLiq"))
    if liquido is None:
        liquido = valor - total_ret
    compet = d("dCompet") or ""  # AAAA-MM-DD
    dh = d("dhEmi") or ""
    c_mun = d("toma/end/endNac/cMun")
    bens = bens_moveis.de_nfse(doc) or {}
    bens_txt = "; ".join(
        f"{bens_moveis.formatar_ncm(n)} x{q}"
        for n, q in zip(_partes(bens.get("ncm")), _partes(bens.get("quantidade")), strict=False)
    )
    return LinhaRelatorio(
        bens_moveis=bens_txt,
        competencia=f"{compet[5:7]}/{compet[:4]}" if len(compet) >= 7 else "",
        numero=doc.numero or "",
        emissao=f"{dh[8:10]}/{dh[5:7]}/{dh[:4]}" if len(dh) >= 10 else "",
        situacao=SITUACAO.get(e.status, e.status),
        tomador=doc.tomador_nome or e.tomador_nome,
        documento=formatar_documento(doc.tomador_documento or e.tomador_documento),
        municipio_tomador=(codes.municipio_uf(c_mun) or c_mun) if c_mun else "",
        servico=d("serv/cServ/cTribNac") or "",
        descricao=d("serv/cServ/xDescServ") or e.descricao,
        valor=valor,
        base_iss=_dec(v("valores/vBC")),
        aliquota_iss=_dec(v("valores/pAliqAplic")),
        iss=iss,
        iss_retido=iss_retido,
        irrf=irrf,
        csll=csll,
        inss=inss,
        pis=pis,
        cofins=cofins,
        total_retido=total_ret,
        liquido=liquido,
        valor_operacao=_dec(d("IBSCBS/imovel/gLocacao/vTotOper")),
        copropriedade=_dec(d("IBSCBS/imovel/gLocacao/pCopropriedade")),
        desconto_incondicionado=_dec(d("valores/vDescCondIncond/vDescIncond")),
        ajustes_ibscbs=_dec(v("IBSCBS/valores/vCalcAjusteBCLocImoveis"))
        or _dec(v("IBSCBS/valores/vCalcAjusteBCIBSCBS"))
        or _dec(v("IBSCBS/valores/vCalcReeRepRes")),
        base_ibscbs=_dec(v("IBSCBS/valores/vBC")),
        ibs=_dec(v("IBSCBS/totCIBS/gIBS/vIBSTot")),
        cbs=_dec(v("IBSCBS/totCIBS/gCBS/vCBS")),
        c_class_trib=d("IBSCBS/valores/trib/cClassTrib") or d("IBSCBS/valores/trib/gIBSCBS/cClassTrib") or "",
        tributacao=e.tributacao_nome or ("Só desta nota" if e.tributacao_json else "Padrão"),
        ambiente="Produção" if e.ambiente == "1" else "Homologação",
        chave=e.chave_acesso or doc.chave,
        conta=e.status == "autorizada",
        ordem=compet[:4] + compet[5:7],
    )


def linhas(emissoes: list[Emissao], empresas: dict[int, tuple[str, str]] | None = None) -> list[LinhaRelatorio]:
    """Uma linha por nota; com ``empresas`` (id → nome, CNPJ), cada linha leva a empresa emitente."""
    res = []
    for e in emissoes:
        p = arquivos.absoluto(e.xml_path)
        if not p or not p.is_file():
            log.warning("relatório: XML da nota não encontrado", extra={"emissao_id": e.id})
            continue
        try:
            r = _linha(e, NFSeDoc.from_bytes(p.read_bytes()))
            if empresas and e.empresa_id in empresas:
                r.empresa, r.empresa_cnpj = empresas[e.empresa_id]
            res.append(r)
        except (NfseXmlError, OSError):
            log.exception("relatório: XML da nota ilegível", extra={"emissao_id": e.id})
    res.sort(key=lambda r: (r.ordem, int(r.numero) if r.numero.isdigit() else 0))
    return res


COLUNAS = [
    ("Competência", 12),
    ("Nº NFS-e", 10),
    ("Emissão", 12),
    ("Situação", 12),
    ("Tomador", 40),
    ("CNPJ/CPF", 20),
    ("Município do tomador", 24),
    ("Código do serviço", 12),
    ("Descrição", 50),
    ("Valor do serviço", 15),
    ("Base do ISS", 15),
    ("Alíquota do ISS (%)", 12),
    ("ISS", 13),
    ("ISS retido pelo tomador", 13),
    ("IRRF retido", 13),
    ("CSLL retida", 13),
    ("INSS retido", 13),
    ("PIS retido", 13),
    ("COFINS retido", 13),
    ("Total retido", 13),
    ("Valor líquido", 15),
    ("Valor total da operação (imóvel)", 15),
    ("Copropriedade (%)", 12),
    ("Desconto incondicionado", 14),
    ("Ajustes da base do IBS/CBS", 15),
    ("Base do IBS/CBS", 15),
    ("IBS", 13),
    ("CBS", 13),
    ("cClassTrib", 11),
    ("Tributação", 18),
    ("Ambiente", 13),
    ("Chave de acesso", 54),
]
COLUNAS_EMPRESA = [("Empresa", 36), ("CNPJ da empresa", 20)]
COLUNAS_MOEDA = {10, 11, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 24, 25, 26, 27, 28}  # 1 = primeira coluna


def _valores(r: LinhaRelatorio) -> list:
    return [
        r.competencia,
        r.numero,
        r.emissao,
        r.situacao,
        r.tomador,
        r.documento,
        r.municipio_tomador,
        r.servico,
        r.descricao,
        r.valor,
        r.base_iss,
        r.aliquota_iss,
        r.iss,
        r.iss_retido_valor,
        r.irrf,
        r.csll,
        r.inss,
        r.pis,
        r.cofins,
        r.total_retido,
        r.liquido,
        r.valor_operacao,
        r.copropriedade,
        r.desconto_incondicionado,
        r.ajustes_ibscbs,
        r.base_ibscbs,
        r.ibs,
        r.cbs,
        r.c_class_trib,
        r.tributacao,
        r.ambiente,
        r.chave,
    ]


def _partes(txt: str | None) -> list[str]:
    return [p.strip() for p in (txt or "").split(";")] if txt else []


def _cabecalho(ws, colunas: list[tuple[str, int]]) -> None:
    ws.append([c for c, _ in colunas])
    for c in ws[1]:
        c.font = Font(bold=True, color="FFFFFF")
        c.fill = PatternFill("solid", fgColor="0098D7")
        c.alignment = Alignment(vertical="center", wrap_text=True)
    for i, (_, larg) in enumerate(colunas, start=1):
        ws.column_dimensions[get_column_letter(i)].width = larg
    ws.freeze_panes = "A2"


MOEDA = '"R$" #,##0.00'


# Só quando alguma nota é de locação de bens móveis, e no fim: quem lê a planilha pela posição não é afetado.
COLUNA_BENS = ("Bens móveis locados (NCM x quantidade)", 24)


def _colunas(com_empresa: bool, com_bens: bool) -> list[tuple[str, int]]:
    return COLUNAS + (COLUNAS_EMPRESA if com_empresa else []) + ([COLUNA_BENS] if com_bens else [])


def _valores_linha(r: LinhaRelatorio, com_empresa: bool, com_bens: bool) -> list:
    return _valores(r) + ([r.empresa, r.empresa_cnpj] if com_empresa else []) + ([r.bens_moveis] if com_bens else [])


def _tem_bens(rs: list[LinhaRelatorio]) -> bool:
    return any(r.bens_moveis for r in rs)


def xlsx_bytes(rs: list[LinhaRelatorio], com_empresa: bool = False) -> bytes:
    com_bens = _tem_bens(rs)
    colunas = _colunas(com_empresa, com_bens)
    wb = Workbook()
    wn = wb.active
    wn.title = "Notas"
    _cabecalho(wn, colunas)
    for r in rs:
        wn.append(_valores_linha(r, com_empresa, com_bens))
        linha = wn.max_row
        sem_formulas(wn, linha)
        for col in COLUNAS_MOEDA:
            wn.cell(row=linha, column=col).number_format = MOEDA
        wn.cell(row=linha, column=12).number_format = "0.00"
        wn.cell(row=linha, column=23).number_format = "0.00"
        if not r.conta:
            for c in wn[linha]:
                c.font = Font(color="8A8F94")
    if rs:
        wn.auto_filter.ref = f"A1:{get_column_letter(len(colunas))}{wn.max_row}"
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def _br(v) -> str:
    if v is None:
        return ""
    if isinstance(v, Decimal):
        return f"{v:.2f}".replace(".", ",")
    return _texto_csv(v)


def csv_bytes(rs: list[LinhaRelatorio], com_empresa: bool = False) -> bytes:
    buf = io.StringIO()
    w = csv.writer(buf, delimiter=";")
    com_bens = _tem_bens(rs)
    w.writerow([c for c, _ in _colunas(com_empresa, com_bens)])
    for r in rs:
        w.writerow([_br(x) for x in _valores_linha(r, com_empresa, com_bens)])
    return buf.getvalue().encode("utf-8-sig")
