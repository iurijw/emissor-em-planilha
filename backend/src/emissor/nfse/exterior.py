"""Tomador no exterior nas linhas da tabela (planilha).

Na nota avulsa o tomador estrangeiro vem pronto em ``DadosNota.tomador_exterior``; na tabela ele vem das colunas abaixo,
guardadas como texto em ``LinhaTabela.exterior_json`` (chaves de ``CAMPOS``, como digitadas). O nome é o da coluna
"Nome do cliente" e o CNPJ/CPF fica vazio. O valor na moeda estrangeira (``comExt``) também é por nota e vem daqui; a
moeda e o resto do comércio exterior continuam na tributação da aba.
"""

from __future__ import annotations

import re
import unicodedata
from decimal import Decimal, InvalidOperation

from emissor.nfse import codes

# Chave → título (colunas da planilha e da tela, mensagens). Títulos próprios: "Número", "Bairro" e "Cidade" sozinhos
# já são colunas do endereço do cadastro na importação.
CAMPOS = {
    "c_pais": "País do tomador",
    "nif": "NIF do tomador",
    "c_nao_nif": "Motivo sem NIF",
    "v_serv_moeda": "Valor na moeda estrangeira",
    "logradouro": "Endereço no exterior",
    "numero": "Número no exterior",
    "complemento": "Complemento no exterior",
    "bairro": "Bairro no exterior",
    "cidade": "Cidade no exterior",
    "estado": "Estado/província",
    "c_end_post": "Código postal",
}
# Cabeçalhos aceitos na importação, além do título (comparados sem acento e sem caixa).
SINONIMOS = {
    "c_pais": ("pais", "pais do cliente", "pais do tomador", "codigo do pais", "country"),
    "nif": ("nif", "tax id", "nif do cliente", "numero de identificacao fiscal"),
    "c_nao_nif": ("sem nif", "motivo de nao ter nif", "motivo sem nif"),
    "v_serv_moeda": (
        "valor na moeda",
        "valor em moeda estrangeira",
        "valor na moeda estrangeira",
        "valor moeda estrangeira",
        "valor em dolar",
        "valor em usd",
        "valor em euro",
    ),
    "logradouro": ("endereco no exterior", "endereco do exterior", "logradouro no exterior"),
    "numero": ("numero no exterior", "numero do exterior"),
    "complemento": ("complemento no exterior",),
    "bairro": ("bairro no exterior", "bairro/distrito"),
    "cidade": ("cidade no exterior", "cidade do exterior", "city"),
    "estado": ("estado/provincia", "provincia", "estado no exterior", "estado/provincia/regiao", "state"),
    "c_end_post": ("codigo postal", "cep no exterior", "zip", "zip code", "postal code"),
}
CAMPOS_TOMADOR = tuple(c for c in CAMPOS if c != "v_serv_moeda")

# Nomes comuns que não são o do Anexo A (sem acento e sem caixa).
_APELIDOS_PAIS = {
    "eua": "US",
    "usa": "US",
    "estados unidos da america": "US",
    "united states": "US",
    "inglaterra": "GB",
    "reino unido": "GB",
    "uk": "GB",
    "holanda": "NL",
}


def _norm(s: str) -> str:
    s = unicodedata.normalize("NFKD", str(s or "")).encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", s).strip()


def limpar(d: dict | None) -> dict | None:
    """Só as chaves conhecidas, como texto sem espaço nas pontas; None se não sobrou nada."""
    if not d:
        return None
    res = {}
    for k in CAMPOS:
        v = d.get(k)
        if v is None:
            continue
        v = str(v).strip()[:200]
        if v:
            res[k] = v
    return res or None


def tem_tomador(d: dict | None) -> bool:
    """A linha tem algum dado do tomador no exterior (o valor na moeda sozinho não basta)."""
    return bool(d) and any((d.get(c) or "").strip() for c in CAMPOS_TOMADOR)


def pais(texto: str | None) -> str | None:
    """Código ISO2 do país a partir do código ("US") ou do nome ("Estados Unidos"); None se não reconhecido."""
    t = (texto or "").strip()
    if not t:
        return None
    lista = codes.paises()
    if t.upper() in lista:
        return t.upper()
    n = _norm(t)
    if n in _APELIDOS_PAIS:
        return _APELIDOS_PAIS[n]
    for cod, nome in lista.items():
        if _norm(nome) == n:
            return cod
    return None


def motivo_sem_nif(texto: str | None) -> str | None:
    """cNaoNIF: 1 (dispensado do NIF) ou 2 (não exigência do NIF), pelo código ou pelo texto."""
    n = _norm(texto or "")
    if not n:
        return None
    if n in ("1", "2"):
        return n
    if n.startswith("dispens"):
        return "1"
    if "exig" in n:
        return "2"
    return None


def valor(texto: str | None) -> Decimal | None:
    """ "1.234,56", "1234.56", "US$ 90" → Decimal; None se vazio ou inválido."""
    t = re.sub(r"[^0-9,.\-]", "", str(texto or ""))
    if not t:
        return None
    if "," in t:
        t = t.replace(".", "").replace(",", ".")
    elif t.count(".") > 1:
        t = t.replace(".", "")
    try:
        return Decimal(t).quantize(Decimal("0.01"))
    except InvalidOperation:
        return None


def da_linha(d: dict | None, nome: str) -> tuple[dict | None, Decimal | None, list[str]]:
    """``(tomador_exterior, v_serv_moeda, erros)`` das colunas do exterior de uma linha da tabela.

    ``tomador_exterior`` vem no formato de ``DadosNota.tomador_exterior`` (None quando a linha é de tomador no Brasil);
    os erros são só os de leitura (país ou valor que não se entende): o que falta é conferido com a nota avulsa.
    """
    d = d or {}
    erros = []
    moeda = None
    if (d.get("v_serv_moeda") or "").strip():
        moeda = valor(d["v_serv_moeda"])
        if moeda is None or moeda <= 0:
            erros.append(f"Valor na moeda estrangeira inválido: {d['v_serv_moeda']!r}.")
            moeda = None
    if not tem_tomador(d):
        return None, moeda, erros
    texto_pais = (d.get("c_pais") or "").strip()
    c_pais = pais(texto_pais)
    if texto_pais and c_pais is None:
        if _norm(texto_pais) in ("br", "brasil", "brazil"):
            erros.append("Tomador no Brasil: apague as colunas do exterior e informe o CNPJ/CPF.")
        else:
            erros.append(f"País do tomador não reconhecido: {texto_pais!r}. Use o nome ou o código de 2 letras (US).")
    nif = (d.get("nif") or "").strip()
    sem_nif = motivo_sem_nif(d.get("c_nao_nif"))
    if not nif and (d.get("c_nao_nif") or "").strip() and sem_nif is None:
        erros.append("Motivo sem NIF: use 1 (dispensado do NIF) ou 2 (não exigência do NIF).")
    tomador = {
        "nif": nif,
        "c_nao_nif": None if nif else sem_nif,
        "nome": (nome or "").strip(),
        "c_pais": c_pais or "",
        **{c: (d.get(c) or "").strip() for c in ("c_end_post", "cidade", "estado", "logradouro", "numero", "bairro")},
        "complemento": (d.get("complemento") or "").strip() or None,
    }
    return {k: v for k, v in tomador.items() if v is not None}, moeda, erros
