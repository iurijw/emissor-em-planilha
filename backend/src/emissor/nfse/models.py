"""Estruturas de entrada para montar a DPS.

``ConfigFiscal`` guarda os padrões do prestador (preenchidos no onboarding a partir
dos XMLs atuais); ``Tomador`` vem do cadastro de clientes; valor e descrição vêm da
linha da tabela.
"""

from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass, field, replace
from datetime import datetime
from decimal import ROUND_HALF_UP, Decimal

from emissor.nfse.constants import Ambiente
from emissor.nfse.locacao import limpar as limpar_locacao


@dataclass
class Endereco:
    c_mun: str  # IBGE, 7 dígitos
    cep: str  # 8 dígitos
    logradouro: str
    numero: str
    bairro: str
    complemento: str | None = None


@dataclass
class EnderecoExterior:
    c_pais: str  # ISO2, diferente de BR (E0246)
    c_end_post: str  # código postal (até 11)
    cidade: str
    estado: str  # estado, província ou região
    logradouro: str
    numero: str
    bairro: str
    complemento: str | None = None


@dataclass
class ConfigFiscal:
    # Prestador
    cnpj: str
    c_mun_emissor: str  # cLocEmi
    fone: str | None = None
    email: str | None = None
    inscricao_municipal: str | None = None
    # Regime tributário
    op_simp_nac: str = "3"  # 1 não optante, 2 MEI, 3 ME/EPP
    reg_ap_trib_sn: str | None = "2"
    reg_esp_trib: str = "0"
    # Serviço
    c_loc_prestacao: str | None = None  # padrão = c_mun_emissor
    c_pais_prestacao: str | None = None  # serviço prestado no exterior (ISO2): vai no lugar do município
    c_trib_nac: str = "171901"
    c_trib_mun: str | None = None
    c_nbs: str | None = "113022100"
    # Tributação
    trib_issqn: str = "1"
    c_pais_result: str | None = None  # exportação (tribISSQN 3): país onde se deu o resultado (E0590)
    tp_imunidade: str | None = None  # obrigatório com tribISSQN 2 (E0592); 0 não é aceito (E0593)
    # Exigibilidade do ISSQN suspensa (exigSusp): 1 decisão judicial, 2 processo administrativo; nº com 30 dígitos
    tp_susp: str | None = None
    n_processo: str | None = None
    # Benefício municipal (BM): nº de 14 dígitos parametrizado pela prefeitura, com a redução da base em % ou R$
    n_bm: str | None = None
    p_red_bcbm: str | None = None
    v_red_bcbm: str | None = None
    tp_ret_issqn: str = "1"
    cst_pis_cofins: str | None = "00"  # None → não envia grupo tribFed
    tp_ret_pis_cofins: str | None = None
    p_tot_trib_sn: Decimal | None = Decimal("11.08")  # None → indTotTrib = 0
    # Alíquotas e retenções em % (texto "2.50"; None = não informar). Os valores em R$ saem de cada nota.
    p_aliq_iss: str | None = None  # pAliq: só com ISS retido e ISS apurado pelo Simples (E0621)
    p_aliq_iss_atualizada_em: str | None = None  # AAAA-MM-DD da última mudança (aviso na emissão)
    p_aliq_pis: str | None = None  # pAliqPis (base = valor do serviço)
    p_aliq_cofins: str | None = None  # pAliqCofins
    p_ret_irrf: str | None = None  # vRetIRRF = valor x %
    p_ret_csll: str | None = None  # vRetCSLL (só a CSLL; o PIS/COFINS retidos são somados, ver nfse/tributos.py)
    # Contribuições Sociais - Retidas (vRetCSLL) com PIS/COFINS retidos: True = CSLL + PIS + COFINS (padrão); False =
    # o percentual digitado em p_ret_contrib_sociais (o tomador pode reter só parte, ex.: isenção ou decisão judicial).
    somar_contrib_sociais: bool = True
    p_ret_contrib_sociais: str | None = None
    p_ret_cp: str | None = None  # vRetCP (INSS)
    # Tributos cujo valor em R$ é arredondado sempre para cima, no centavo (70,771 → 70,78; 70,770 fica 70,77), em vez
    # do arredondamento comum: chaves de ARREDONDAVEIS. Para quando o tomador calcula a retenção assim.
    arredondar_cima: list[str] = field(default_factory=list)
    # Total aproximado dos tributos (Lei 12.741) para não optante do Simples (pTotTrib)
    p_tot_trib_fed: str | None = None
    p_tot_trib_est: str | None = None
    p_tot_trib_mun: str | None = None
    # IBS/CBS (reforma tributária): grupo infDPS/IBSCBS, com destinatário = tomador (indDest 0)
    ibscbs: bool = False  # False → DPS sem o grupo (aceito sem rejeição até 31/12/2026)
    ibscbs_c_ind_op: str = "100301"
    ibscbs_c_class_trib: str = "000001"  # o CST vai como os 3 primeiros dígitos (E0959)
    ibscbs_ind_final: str | None = None  # opcional; será descontinuado pela NT 005
    # tpOper: obrigatório nos subitens de codes.SUBITENS_EXIGEM_TP_OPER (E0903) e proibido nos demais (E0904)
    ibscbs_tp_oper: str | None = None
    ibscbs_tp_ente_gov: str | None = None  # compra governamental (1 União, 2 Estado, 3 DF, 4 Município)
    # Grupos que a classificação exige: tributação regular (gTribRegular, E0965) e diferimento (gDif, E0972)
    ibscbs_c_class_trib_reg: str | None = None  # o CSTReg vai como os 3 primeiros dígitos
    ibscbs_p_dif_uf: str | None = None
    ibscbs_p_dif_mun: str | None = None
    ibscbs_p_dif_cbs: str | None = None
    # Comércio exterior (serv/comExt): obrigatório com exportação, tomador ou local no exterior (E0330). O valor na
    # moeda estrangeira e os nº de DI/RE são de cada nota (DadosNota).
    comex_md_prestacao: str | None = None
    comex_vinc_prest: str | None = None
    comex_tp_moeda: str | None = None  # código do Banco Central (3 dígitos)
    comex_mec_af_p: str | None = None
    comex_mec_af_t: str | None = None
    comex_mov_temp_bens: str | None = None
    comex_mdic: str | None = None
    # Emissão
    tp_emit: str = "1"


# Campos de percentual guardados como texto (``Decimal`` só na montagem da DPS).
CAMPOS_PERCENTUAIS = (
    "p_aliq_iss",
    "p_aliq_pis",
    "p_aliq_cofins",
    "p_ret_irrf",
    "p_ret_csll",
    "p_ret_contrib_sociais",
    "p_ret_cp",
    "p_tot_trib_fed",
    "p_tot_trib_est",
    "p_tot_trib_mun",
    "p_red_bcbm",
    "ibscbs_p_dif_uf",
    "ibscbs_p_dif_mun",
    "ibscbs_p_dif_cbs",
)

# Tributos em % que podem ser arredondados sempre para cima (``ConfigFiscal.arredondar_cima``). PIS e COFINS: só a
# parte retida que vai nas Contribuições Sociais - Retidas; o vPis/vCofins do grupo piscofins continua base x
# alíquota (E0694/E0696 exigem a conta exata).
ARREDONDAVEIS = {
    "pis": "PIS retido",
    "cofins": "COFINS retida",
    "irrf": "IRRF",
    "csll": "CSLL",
    "contrib": "Contribuições Sociais - Retidas",
    "cp": "Contribuição Previdenciária",
}

# tpRetPisCofins → (PIS retido, COFINS retido, CSLL retida); None = o código não diz (CSLL opcional).
# "1" exige a CSLL: E0724 obriga vRetCSLL para todo código que não seja 0 ou 2.
RETENCOES_PIS_COFINS: dict[str, tuple[bool, bool, bool | None]] = {
    "0": (False, False, False),
    "1": (True, True, True),
    "2": (False, False, None),
    "3": (True, True, True),
    "4": (True, True, False),
    "5": (True, False, False),
    "6": (False, True, False),
    "7": (False, True, True),
    "8": (False, False, True),
    "9": (True, False, True),
}


def contrib_sociais_digitadas(cfg: ConfigFiscal) -> bool:
    """Contribuições Sociais - Retidas pelo percentual digitado (e não CSLL + PIS + COFINS retidos).

    Só vale com PIS ou COFINS retidos e ``tpRetPisCofins`` diferente de 1 (ali o ``vRetCSLL`` é só a CSLL).
    """
    if cfg.somar_contrib_sociais is not False or not cfg.cst_pis_cofins or cfg.tp_ret_pis_cofins == "1":
        return False
    pis, cofins, _ = RETENCOES_PIS_COFINS.get(cfg.tp_ret_pis_cofins or "", (False, False, None))
    return pis or cofins


def csll_sem_pis_cofins(
    v_ret_csll: Decimal | None, tp_ret: str | None, v_pis: Decimal | None, v_cofins: Decimal | None
) -> Decimal | None:
    """Só a CSLL de um ``vRetCSLL`` (Contribuições Sociais - Retidas), que soma o PIS e a COFINS retidos.

    Com ``tpRetPisCofins`` 1 o ``vRetCSLL`` já é só a CSLL (ver ``nfse/tributos.py``). Notas emitidas por este sistema
    até a 0.17.0 levavam só a CSLL: quando o ``vRetCSLL`` é menor que o PIS + COFINS retidos, ele fica como está.
    """
    if v_ret_csll is None or tp_ret == "1":
        return v_ret_csll
    pis, cofins, _ = RETENCOES_PIS_COFINS.get(tp_ret or "", (False, False, None))
    soma = (v_pis or Decimal("0") if pis else Decimal("0")) + (v_cofins or Decimal("0") if cofins else Decimal("0"))
    if soma and v_ret_csll >= soma:
        return v_ret_csll - soma
    return v_ret_csll


def exige_comext(cfg: ConfigFiscal, tomador_no_exterior: bool) -> bool:
    """Grupo de comércio exterior obrigatório (E0330): exportação, prestação ou tomador no exterior."""
    return cfg.trib_issqn == "3" or bool(cfg.c_pais_prestacao) or tomador_no_exterior


def iss_exige_aliquota(cfg: ConfigFiscal) -> bool:
    """A Sefin exige ``pAliq`` (E0621/E0628): ME/EPP com ISS pelo Simples e ISS retido.

    Nos demais casos a alíquota é a parametrizada pelo município e informá-la rejeita a nota (E0617/E0625/E0635)
    — este sistema não trata município de incidência fora do Sistema Nacional.
    """
    return cfg.op_simp_nac == "3" and cfg.reg_ap_trib_sn == "1" and cfg.tp_ret_issqn in ("2", "3")


# Campos que mudam de uma tributação para outra (abas e nota avulsa). Os demais (prestador, regime,
# tpEmit) valem sempre os das configurações.
CAMPOS_TRIBUTACAO = (
    "c_loc_prestacao",
    "c_pais_prestacao",
    "c_pais_result",
    "comex_md_prestacao",
    "comex_vinc_prest",
    "comex_tp_moeda",
    "comex_mec_af_p",
    "comex_mec_af_t",
    "comex_mov_temp_bens",
    "comex_mdic",
    "c_trib_nac",
    "c_trib_mun",
    "c_nbs",
    "trib_issqn",
    "tp_imunidade",
    "tp_susp",
    "n_processo",
    "n_bm",
    "p_red_bcbm",
    "v_red_bcbm",
    "tp_ret_issqn",
    "cst_pis_cofins",
    "tp_ret_pis_cofins",
    "p_tot_trib_sn",
    "p_aliq_iss",
    "p_aliq_iss_atualizada_em",
    "p_aliq_pis",
    "p_aliq_cofins",
    "p_ret_irrf",
    "p_ret_csll",
    "somar_contrib_sociais",
    "p_ret_contrib_sociais",
    "p_ret_cp",
    "arredondar_cima",
    "p_tot_trib_fed",
    "p_tot_trib_est",
    "p_tot_trib_mun",
    "ibscbs",
    "ibscbs_c_ind_op",
    "ibscbs_c_class_trib",
    "ibscbs_ind_final",
    "ibscbs_tp_oper",
    "ibscbs_tp_ente_gov",
    "ibscbs_c_class_trib_reg",
    "ibscbs_p_dif_uf",
    "ibscbs_p_dif_mun",
    "ibscbs_p_dif_cbs",
)


def tributacao_de(cfg: ConfigFiscal) -> dict:
    """Campos de tributação de uma configuração, prontos para JSON."""
    d = {k: getattr(cfg, k) for k in CAMPOS_TRIBUTACAO}
    d["p_tot_trib_sn"] = str(cfg.p_tot_trib_sn) if cfg.p_tot_trib_sn is not None else None
    return d


def aplicar_tributacao(cfg: ConfigFiscal, tributacao: dict | None) -> ConfigFiscal:
    """Configuração do prestador com os campos de tributação trocados pelos de ``tributacao``."""
    if not tributacao:
        return cfg
    novos = {k: v for k, v in tributacao.items() if k in CAMPOS_TRIBUTACAO}
    # Tributações gravadas antes da opção somavam sempre (e não herdam a escolha das configurações).
    novos["somar_contrib_sociais"] = novos.get("somar_contrib_sociais") is not False
    # Idem para o arredondamento para cima: tributação sem a chave arredonda do jeito comum.
    novos["arredondar_cima"] = [c for c in novos.get("arredondar_cima") or [] if c in ARREDONDAVEIS]
    if "p_tot_trib_sn" in novos:
        p = novos["p_tot_trib_sn"]
        novos["p_tot_trib_sn"] = Decimal(str(p)) if p not in (None, "") else None
    return replace(cfg, **novos)


@dataclass
class Tomador:
    documento: str  # CNPJ (14) ou CPF (11), só dígitos/letras; no exterior, o NIF (ou vazio com c_nao_nif)
    nome: str
    endereco: Endereco | None = None
    fone: str | None = None
    email: str | None = None
    inscricao_municipal: str | None = None
    exterior: EnderecoExterior | None = None  # tomador no exterior: identificado pelo NIF ou pelo motivo de não ter
    c_nao_nif: str | None = None  # 1 dispensado, 2 não exigência (sem NIF)

    @property
    def tipo_documento(self) -> str:
        return "CPF" if len(self.documento) == 11 else "CNPJ"


@dataclass
class DpsInput:
    ambiente: Ambiente
    serie: str
    n_dps: int
    dh_emi: datetime  # timezone-aware
    config: ConfigFiscal
    tomador: Tomador | None
    valor: Decimal
    descricao: str
    nota: DadosNota = field(default_factory=lambda: DadosNota())


@dataclass
class DadosNota:
    """O que vale só para uma nota (nota avulsa): informações complementares e descontos."""

    x_inf_comp: str | None = None  # infoCompl/xInfComp, até 2000 caracteres
    x_ped: str | None = None  # infoCompl/xPed: número do pedido/ordem de compra
    itens_pedido: list[str] = field(default_factory=list)  # infoCompl/gItemPed/xItemPed (até 99)
    v_desc_incond: Decimal | None = None  # desconto incondicionado: reduz a base do ISSQN (vBC)
    v_desc_cond: Decimal | None = None  # desconto condicionado: só sai do valor líquido
    # Tomador no exterior (só na nota avulsa): nif ou c_nao_nif, nome, email, fone e os campos de EnderecoExterior
    tomador_exterior: dict | None = None
    v_serv_moeda: Decimal | None = None  # comExt/vServMoeda: valor na moeda da tributação
    n_di: str | None = None  # comExt/nDI
    n_re: str | None = None  # comExt/nRE
    # Dedução/redução da base do ISSQN (vDedRed no v1_01, vAjusteBC na NT 009): percentual ou valor, sem documentos
    ajuste_bc_p: Decimal | None = None
    ajuste_bc_v: Decimal | None = None
    # Obra (serv/obra): insc_imob_fisc e um de c_obra, c_cib ou o endereço (cep ou c_end_post/cidade/estado no
    # exterior, logradouro, numero, complemento, bairro)
    obra: dict | None = None
    # Atividade/evento (serv/atvEvento, item 12): nome, dt_ini, dt_fim e id_atv_evt ou o endereço (como o da obra)
    evento: dict | None = None
    # Intermediário (infDPS/interm) e destinatário do IBS/CBS diferente do tomador (IBSCBS/dest): documento, nome, im
    # (só o intermediário), c_mun, cep, logradouro, numero, complemento, bairro, email, fone
    intermediario: dict | None = None
    destinatario: dict | None = None
    ref_nfse: list[str] = field(default_factory=list)  # IBSCBS/gRefNFSe: chaves das NFS-e referenciadas (tpOper 2/3)
    # Locação de imóvel (99.03): imóvel, copropriedade, vencimento e parcelas fora da base (ver nfse/locacao.py)
    locacao: dict | None = None
    # Nota sem tomador (infDPS/toma é opcional no leiaute): escolhido na nota avulsa e na API; na tabela, linha sem
    # CNPJ/CPF e sem nome. Retenção pelo tomador e IBS/CBS no domicílio do adquirente o exigem (E0204, E0234/E0243).
    sem_tomador: bool = False
    # Data de competência (dCompet, AAAA-MM-DD); None = dia da emissão
    d_compet: str | None = None

    @classmethod
    def de_dict(cls, d: dict | None) -> DadosNota:
        d = d or {}

        def dec(v):
            return Decimal(str(v)) if v not in (None, "") else None

        return cls(
            x_inf_comp=d.get("x_inf_comp") or None,
            x_ped=d.get("x_ped") or None,
            itens_pedido=[str(i) for i in d.get("itens_pedido") or [] if str(i).strip()],
            v_desc_incond=dec(d.get("v_desc_incond")),
            v_desc_cond=dec(d.get("v_desc_cond")),
            tomador_exterior=d.get("tomador_exterior") or None,
            v_serv_moeda=dec(d.get("v_serv_moeda")),
            n_di=d.get("n_di") or None,
            n_re=d.get("n_re") or None,
            ajuste_bc_p=dec(d.get("ajuste_bc_p")),
            ajuste_bc_v=dec(d.get("ajuste_bc_v")),
            obra=d.get("obra") or None,
            evento=d.get("evento") or None,
            intermediario=d.get("intermediario") or None,
            destinatario=d.get("destinatario") or None,
            ref_nfse=[str(c) for c in d.get("ref_nfse") or [] if str(c).strip()],
            locacao=limpar_locacao(d.get("locacao")),
            sem_tomador=bool(d.get("sem_tomador")),
            d_compet=d.get("d_compet") or None,
        )

    def para_dict(self) -> dict:
        d = {
            "x_inf_comp": self.x_inf_comp,
            "x_ped": self.x_ped,
            "itens_pedido": self.itens_pedido or None,
            "v_desc_incond": f"{self.v_desc_incond:.2f}" if self.v_desc_incond is not None else None,
            "v_desc_cond": f"{self.v_desc_cond:.2f}" if self.v_desc_cond is not None else None,
            "tomador_exterior": self.tomador_exterior or None,
            "v_serv_moeda": f"{self.v_serv_moeda:.2f}" if self.v_serv_moeda is not None else None,
            "n_di": self.n_di,
            "n_re": self.n_re,
            "ajuste_bc_p": f"{self.ajuste_bc_p:.2f}" if self.ajuste_bc_p is not None else None,
            "ajuste_bc_v": f"{self.ajuste_bc_v:.2f}" if self.ajuste_bc_v is not None else None,
            "obra": self.obra or None,
            "evento": self.evento or None,
            "intermediario": self.intermediario or None,
            "destinatario": self.destinatario or None,
            "ref_nfse": self.ref_nfse or None,
            "locacao": self.locacao or None,
            "sem_tomador": True if self.sem_tomador else None,
            "d_compet": self.d_compet,
        }
        return {k: v for k, v in d.items() if v is not None}

    @property
    def vazia(self) -> bool:
        return not self.para_dict()

    def ajuste_bc(self, valor: Decimal) -> Decimal | None:
        """Dedução/redução da base em R$: o percentual vale sobre o valor menos o desconto incondicionado."""
        if self.ajuste_bc_v is not None:
            return self.ajuste_bc_v
        if self.ajuste_bc_p is None:
            return None
        base = valor - (self.v_desc_incond or 0)
        return (base * self.ajuste_bc_p / 100).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)

    @staticmethod
    def _pessoa(d: dict | None, com_im: bool) -> Tomador | None:
        if not d:
            return None
        partes = [d.get(k) for k in ("c_mun", "cep", "logradouro", "bairro")]
        endereco = (
            Endereco(
                c_mun=d.get("c_mun") or "",
                cep=d.get("cep") or "",
                logradouro=d.get("logradouro") or "",
                numero=d.get("numero") or "",
                bairro=d.get("bairro") or "",
                complemento=d.get("complemento") or None,
            )
            if all(partes)
            else None
        )
        return Tomador(
            documento=normalizar_documento(d.get("documento")) or "",
            nome=d.get("nome") or "",
            endereco=endereco,
            email=d.get("email") or None,
            fone=d.get("fone") or None,
            inscricao_municipal=(d.get("im") or None) if com_im else None,
        )

    def intermediario_pessoa(self) -> Tomador | None:
        return self._pessoa(self.intermediario, com_im=True)

    def destinatario_pessoa(self) -> Tomador | None:
        return self._pessoa(self.destinatario, com_im=False)

    def tomador(self) -> Tomador | None:
        """Tomador no exterior da nota, ou None."""
        t = self.tomador_exterior
        if not t:
            return None
        return Tomador(
            documento=(t.get("nif") or "").strip(),
            nome=t.get("nome") or "",
            email=t.get("email") or None,
            fone=t.get("fone") or None,
            c_nao_nif=None if (t.get("nif") or "").strip() else t.get("c_nao_nif") or None,
            exterior=EnderecoExterior(
                c_pais=(t.get("c_pais") or "").upper(),
                c_end_post=t.get("c_end_post") or "",
                cidade=t.get("cidade") or "",
                estado=t.get("estado") or "",
                logradouro=t.get("logradouro") or "",
                numero=t.get("numero") or "",
                bairro=t.get("bairro") or "",
                complemento=t.get("complemento") or None,
            ),
        )


# --- normalização de dados ------------------------------------------------------

_TRADUCOES = str.maketrans(
    {
        "‘": "'",
        "’": "'",
        "‚": "'",
        "‛": "'",
        "“": '"',
        "”": '"',
        "„": '"',
        "–": "-",
        "—": "-",
        "−": "-",
        "…": "...",
        " ": " ",
        "•": "-",
        "º": "o",
        "ª": "a",
    }
)


def limpar_texto(valor: str | None, *, multilinha: bool = False, max_len: int | None = None) -> str | None:
    """Ajusta texto às restrições do leiaute (``TSString``: só Latin-1, sem espaço
    nas pontas; quebras de linha só onde o tipo permite)."""
    if valor is None:
        return None
    s = unicodedata.normalize("NFC", str(valor)).translate(_TRADUCOES)
    # Remove caracteres fora do Latin-1 (emoji etc.), tentando transliterar antes.
    out = []
    for ch in s:
        if ord(ch) <= 0xFF:
            out.append(ch)
        else:
            base = unicodedata.normalize("NFKD", ch).encode("latin-1", "ignore").decode("latin-1")
            out.append(base)
    s = "".join(out)
    if multilinha:
        s = "\n".join(re.sub(r"[ \t\r\f\v]+", " ", ln).strip() for ln in s.splitlines())
        s = re.sub(r"\n{3,}", "\n\n", s).strip()
    else:
        s = re.sub(r"\s+", " ", s).strip()
    # Controles restantes (exceto \n no modo multilinha)
    s = "".join(ch for ch in s if ch == "\n" or ord(ch) >= 0x20)
    if max_len is not None and len(s) > max_len:
        s = s[:max_len].rstrip()
    return s or None


def somente_digitos(valor: str | None) -> str | None:
    if valor is None:
        return None
    d = re.sub(r"\D", "", str(valor))
    return d or None


def normalizar_documento(valor: str | None) -> str | None:
    """CNPJ (inclusive alfanumérico) ou CPF sem máscara, em maiúsculas."""
    if valor is None:
        return None
    s = re.sub(r"[^0-9A-Za-z]", "", str(valor)).upper()
    return s or None


def formatar_decimal(valor: Decimal | float | str) -> str:
    """Decimal com 2 casas no formato do leiaute (ponto decimal, sem milhar)."""
    d = Decimal(str(valor)).quantize(Decimal("0.01"), rounding=ROUND_HALF_UP)
    return f"{d:.2f}"
