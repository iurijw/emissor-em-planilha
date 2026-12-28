"""NFS-e de prévia: a DPS que seria enviada, embrulhada como a Sefin devolveria, para gerar o DANFSe antes de emitir.

Nada daqui vai para a Sefin. O que só ela dá (número, chave, data do processamento, descrições oficiais e valores
apurados) é preenchido como estimativa: a base e o ISSQN com a alíquota que vai na DPS ou a que a prefeitura cadastrou
(``aliquota_iss``, a mesma da prévia de valores da tela), as retenções e o valor líquido como a Sefin calcula
(``tributos.py``). O IBS/CBS fica sem valores: as alíquotas são da Sefin.
"""

from __future__ import annotations

import copy
from decimal import ROUND_HALF_UP, Decimal, InvalidOperation

from lxml import etree

from emissor.nfse import codes
from emissor.nfse.constants import NS_NFSE
from emissor.nfse.models import RETENCOES_PIS_COFINS

N = f"{{{NS_NFSE}}}"
CENTAVO = Decimal("0.01")


def _q(v: Decimal) -> str:
    return f"{v.quantize(CENTAVO, ROUND_HALF_UP):.2f}"


def _dec(v: str | None) -> Decimal | None:
    if v in (None, ""):
        return None
    try:
        return Decimal(str(v).replace(",", "."))
    except InvalidOperation:
        return None


def _sub(pai: etree._Element, tag: str, texto: str | None = None) -> etree._Element:
    el = etree.SubElement(pai, f"{N}{tag}")
    if texto is not None:
        el.text = texto
    return el


def montar_nfse_previa(
    dps: etree._Element,
    *,
    emitente: etree._Element | None = None,
    nome_prestador: str | None = None,
    aliquota_iss: str | None = None,
) -> tuple[bytes, list[str]]:
    """NFS-e (XML) com a ``dps`` dentro e os avisos do que ficou para a Sefin calcular.

    ``emitente``: o grupo ``emit`` de uma NFS-e já autorizada da empresa (nome e endereço que a Sefin põe na nota); sem
    ele, vão o CNPJ/CPF, ``nome_prestador`` e o município.
    """
    inf_dps = dps.find(f"{N}infDPS")

    def t(caminho: str) -> str | None:
        el = inf_dps.find("/".join(f"{N}{p}" for p in caminho.split("/")))
        return el.text if el is not None and el.text else None

    pendencias: list[str] = []
    c_mun = t("cLocEmi") or ""
    c_loc = t("serv/locPrest/cLocPrestacao") or c_mun
    nome_emi = (codes.municipio(c_mun) or ("",))[0] or None
    nome_loc = (codes.municipio(c_loc) or ("",))[0] or None

    v_serv = _dec(t("valores/vServPrest/vServ")) or Decimal(0)
    desc_incond = _dec(t("valores/vDescCondIncond/vDescIncond")) or Decimal(0)
    desc_cond = _dec(t("valores/vDescCondIncond/vDescCond")) or Decimal(0)
    tributavel = t("valores/trib/tribMun/tribISSQN") == "1"
    retido = t("valores/trib/tribMun/tpRetISSQN") in ("2", "3")
    aliq = _dec(t("valores/trib/tribMun/pAliq")) or _dec(aliquota_iss)

    # Base do ISSQN (E1295): serviço - desconto incondicionado - dedução/redução - benefício municipal
    v_bc = v_serv - desc_incond
    for pr, vr in (("vDedRed/pDR", "vDedRed/vDR"), ("vAjusteBC/pAjusteBCISSQN", "vAjusteBC/vAjusteBCISSQN")):
        if t(f"valores/{vr}"):
            v_bc -= _dec(t(f"valores/{vr}")) or 0
        elif t(f"valores/{pr}"):
            v_bc -= (v_bc * (_dec(t(f"valores/{pr}")) or 0) / 100).quantize(CENTAVO, ROUND_HALF_UP)
    if t("valores/trib/tribMun/BM/vRedBCBM"):
        v_bc -= _dec(t("valores/trib/tribMun/BM/vRedBCBM")) or 0
    elif t("valores/trib/tribMun/BM/pRedBCBM"):
        v_bc -= (v_bc * (_dec(t("valores/trib/tribMun/BM/pRedBCBM")) or 0) / 100).quantize(CENTAVO, ROUND_HALF_UP)
    v_bc = max(v_bc, Decimal(0))
    v_iss = None
    if tributavel and aliq is not None:
        v_iss = (v_bc * aliq / 100).quantize(CENTAVO, ROUND_HALF_UP)
    elif tributavel:
        pendencias.append(
            "o ISSQN retido, que sai do líquido, é calculado pela Sefin com a alíquota da prefeitura"
            if retido
            else "o ISSQN é calculado pela Sefin com a alíquota da prefeitura"
        )

    # Retenções como a Sefin soma (tributos.py): IRRF + CP + Contribuições Sociais (+ PIS/COFINS no tpRetPisCofins 1)
    fed = sum(
        (_dec(t(f"valores/trib/tribFed/{c}")) or Decimal(0) for c in ("vRetCP", "vRetIRRF", "vRetCSLL")), Decimal(0)
    )
    tp_ret_pc = t("valores/trib/tribFed/piscofins/tpRetPisCofins") or ""
    pis_ret, cofins_ret, _ = RETENCOES_PIS_COFINS.get(tp_ret_pc, (False, False, None))
    if tp_ret_pc == "1":
        fed += (_dec(t("valores/trib/tribFed/piscofins/vPis")) or 0) if pis_ret else 0
        fed += (_dec(t("valores/trib/tribFed/piscofins/vCofins")) or 0) if cofins_ret else 0
    v_total_ret = fed + (v_iss if retido and v_iss is not None else 0)
    v_liq = v_serv - desc_incond - desc_cond - v_total_ret

    nfse = etree.Element(f"{N}NFSe", nsmap={None: NS_NFSE}, versao=dps.get("versao", "1.01"))
    inf = etree.SubElement(nfse, f"{N}infNFSe", Id="NFSPREVIA")
    if nome_emi:
        _sub(inf, "xLocEmi", nome_emi)
    if nome_loc:
        _sub(inf, "xLocPrestacao", nome_loc)
    if tributavel:
        _sub(inf, "cLocIncid", c_loc)
        if nome_loc:
            _sub(inf, "xLocIncid", nome_loc)
    servico = codes.servico(t("serv/cServ/cTribNac"))
    if servico:
        _sub(inf, "xTribNac", servico["descricao"])
    _sub(inf, "ambGer", "2")
    if emitente is not None:
        inf.append(copy.deepcopy(emitente))
    else:
        emit = _sub(inf, "emit")
        doc = t("prest/CNPJ") or t("prest/CPF")
        if doc:
            _sub(emit, "CNPJ" if len(doc) == 14 else "CPF", doc)
        if t("prest/IM"):
            _sub(emit, "IM", t("prest/IM"))
        if nome_prestador:
            _sub(emit, "xNome", nome_prestador)
        end = _sub(emit, "enderNac")
        _sub(end, "cMun", c_mun)
        _sub(end, "UF", (codes.municipio(c_mun) or ("", ""))[1])
        for tag in ("fone", "email"):
            if t(f"prest/{tag}"):
                _sub(emit, tag, t(f"prest/{tag}"))
    val = _sub(inf, "valores")
    if tributavel and v_iss is not None:
        _sub(val, "vBC", _q(v_bc))
        _sub(val, "pAliqAplic", _q(aliq))
        _sub(val, "vISSQN", _q(v_iss))
    if v_total_ret:
        _sub(val, "vTotalRet", _q(v_total_ret))
    _sub(val, "vLiq", _q(v_liq))
    if inf_dps.find(f"{N}IBSCBS") is not None:
        pendencias.append("os valores do IBS e da CBS são apurados pela Sefin")
    inf.append(copy.deepcopy(dps))
    return etree.tostring(nfse, xml_declaration=True, encoding="UTF-8"), pendencias


def aviso_previa(pendencias: list[str]) -> str:
    """Texto que abre as informações complementares da prévia."""
    aviso = "PRÉVIA SEM VALOR FISCAL, antes do envio à Sefin."
    if pendencias:
        lista = pendencias[0] if len(pendencias) == 1 else ", ".join(pendencias[:-1]) + " e " + pendencias[-1]
        aviso += f" Na emissão, {lista}."
    return aviso
