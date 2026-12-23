"""Locação de bens móveis (código 99.04.01, leiaute da NT 009).

Na DPS vai o grupo ``IBSCBS/bensMoveis``, uma ocorrência por bem (até 1.000): NCM (8 dígitos), descrição (até 150
caracteres) e quantidade (1 a 999). Regras do Anexo VI v1.04.02 (NT 009 v1.02), aba RN DPS_NFS-e: E0963 (grupo
obrigatório com 99.04.01), E0967 (proibido nos outros códigos), E0973 (NCM inexistente), E0974 (quantidade maior que
zero) e E0532 (sem ISSQN). Vigência (cronograma das releases da NT 009, gov.br): Release 1, na Produção Restrita desde
20/10/2026 e na Produção desde 08/12/2026; a nota de locação de bens móveis é obrigatória a partir de 01/01/2027.

Os dados ficam no mesmo dicionário da locação de imóvel (``DadosNota.locacao`` e ``LinhaTabela.locacao_json``) com as
chaves de ``CAMPOS``, iguais às colunas da planilha. Vários bens na mesma nota: os valores separados por ";" nas três
colunas, na mesma ordem (``84295190; 84294000`` / ``Escavadeira; Rolo compactador`` / ``1; 2``).
"""

from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass
from functools import lru_cache
from pathlib import Path

MAX_BENS = 1000
MAX_QUANTIDADE = 999
MAX_DESCRICAO = 150

# Chave → rótulo (colunas da planilha e mensagens), na ordem das colunas.
CAMPOS = {
    "ncm": "NCM do bem",
    "bem": "Descrição do bem",
    "quantidade": "Quantidade",
}
# Cabeçalhos aceitos na importação, além do rótulo (comparados sem acento e sem caixa).
SINONIMOS = {
    "ncm": ("ncm", "codigo ncm", "ncm do bem movel", "ncm dos bens"),
    "bem": ("bem", "bens", "bem locado", "bens locados", "equipamento", "descricao do bem movel", "descricao dos bens"),
    "quantidade": ("quantidade", "qtd", "qtde", "quantidade de bens", "quantidade do bem"),
}

_DADOS = Path(__file__).resolve().parents[1] / "data"


@lru_cache(maxsize=1)
def _tabela() -> dict:
    """Tabela NCM vigente (``data/ncm.json``, gerada por ``scripts/ncm.py`` a partir do Portal Único Siscomex)."""
    return json.loads((_DADOS / "ncm.json").read_text(encoding="utf-8"))


def fonte_ncm() -> str:
    return _tabela().get("fonte", "")


def descricao_ncm(ncm: str | None) -> str | None:
    return _tabela()["ncm"].get(re.sub(r"\D", "", ncm or ""))


def _sem_acento(txt: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", txt.lower()) if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _indice() -> list[tuple[str, str, str]]:
    return [(c, d, _sem_acento(d)) for c, d in _tabela()["ncm"].items()]


def descricao_curta(ncm: str | None) -> str:
    """Descrição da tabela NCM no tamanho que a nota aceita (vazia se o NCM não existe)."""
    d = descricao_ncm(ncm) or ""
    return (d if len(d) <= MAX_DESCRICAO else d[: MAX_DESCRICAO - 3].rstrip() + "...").replace(";", ",")


def buscar_ncm(termo: str, limite: int = 30) -> list[dict[str, str]]:
    """NCM pelo código (prefixo, com ou sem pontos) ou por palavras da descrição (todas presentes, sem acento)."""
    termo = (termo or "").strip()
    if not termo:
        return []
    digitos = re.sub(r"[\s.]", "", termo)
    if digitos.isdigit():
        return [{"codigo": c, "descricao": d} for c, d, _ in _indice() if c.startswith(digitos)][:limite]
    palavras = _sem_acento(termo).split()
    res = [{"codigo": c, "descricao": d} for c, d, n in _indice() if all(p in n for p in palavras)]
    return res[:limite]


def formatar_ncm(ncm: str) -> str:
    """``84295190`` → ``8429.51.90`` (como no DANFSe e na tabela da Receita)."""
    return f"{ncm[:4]}.{ncm[4:6]}.{ncm[6:]}" if len(ncm) == 8 else ncm


@dataclass
class Bem:
    ncm: str
    descricao: str
    quantidade: int


def _partes(txt) -> list[str]:
    txt = "" if txt is None else str(txt)
    return [p.strip() for p in re.split(r"[;\n]", txt)] if txt.strip() else []


def bens(loc: dict | None) -> tuple[list[Bem], list[str]]:
    """Bens da nota (colunas ``ncm``, ``bem`` e ``quantidade``) e os erros (o que a Sefin recusaria ou o que falta).

    Descrição vazia usa a da tabela NCM; quantidade vazia é 1.
    """
    loc = loc or {}
    ncms, descs, qtds = (_partes(loc.get(k)) for k in CAMPOS)
    erros: list[str] = []
    n = max(len(ncms), len(descs), len(qtds))
    if not n:
        return [], ["Locação de bens móveis: informe o NCM do bem locado (grupo obrigatório no 99.04.01, E0963)."]
    if n > MAX_BENS:
        erros.append(f"No máximo {MAX_BENS} bens por nota.")
    if len(descs) > 1 and len(descs) != len(ncms) or len(qtds) > 1 and len(qtds) != len(ncms):
        erros.append(
            "Vários bens na mesma nota: separe o NCM, a descrição e a quantidade com ponto e vírgula, na mesma ordem "
            f"(veio {len(ncms)} NCM, {len(descs)} descrição(ões) e {len(qtds)} quantidade(s))."
        )
        return [], erros
    res = []
    for i in range(n):
        ncm_txt = ncms[i] if i < len(ncms) else ""
        ncm = re.sub(r"[\s.-]", "", ncm_txt)
        rotulo = f"Bem {i + 1}: " if n > 1 else ""
        if not ncm:
            erros.append(f"{rotulo}NCM do bem não informado.")
            continue
        if not re.fullmatch(r"\d{8}", ncm):
            erros.append(f"{rotulo}NCM {ncm_txt!r} inválido: são 8 dígitos (ex.: 8429.51.90).")
            continue
        if descricao_ncm(ncm) is None:
            erros.append(f"{rotulo}NCM {formatar_ncm(ncm)} não existe na tabela NCM vigente (E0973).")
            continue
        desc = descs[i] if len(descs) > 1 else descs[0] if descs else ""
        if not desc:  # sem descrição digitada: a da tabela NCM, encurtada
            desc = descricao_curta(ncm)
        if len(desc) > MAX_DESCRICAO:
            erros.append(f"{rotulo}descrição do bem com {len(desc)} caracteres (máximo {MAX_DESCRICAO}).")
            continue
        q_txt = (qtds[i] if len(qtds) > 1 else qtds[0] if qtds else "") or "1"
        q_txt = re.sub(r"[,.]0+$", "", q_txt.strip())
        if not q_txt.isdigit() or not 1 <= int(q_txt) <= MAX_QUANTIDADE:
            erros.append(f"{rotulo}quantidade {q_txt!r} inválida: um número inteiro de 1 a {MAX_QUANTIDADE} (E0974).")
            continue
        res.append(Bem(ncm, desc, int(q_txt)))
    return res, erros


def de_nfse(d) -> dict | None:
    """Bens de uma NFS-e de locação de bens móveis já emitida (``NFSeDoc``), com as chaves de ``CAMPOS``."""
    ibscbs = d.el("DPS/infDPS/IBSCBS")
    if ibscbs is None:
        return None
    ncms, descs, qtds = [], [], []
    for g in ibscbs.iterchildren():
        if not isinstance(g.tag, str) or not g.tag.endswith("bensMoveis"):
            continue
        campos = {c.tag.rsplit("}", 1)[-1]: (c.text or "").strip() for c in g.iterchildren() if isinstance(c.tag, str)}
        ncms.append(campos.get("cNCMBemMovel", ""))
        descs.append(campos.get("xNCMBemMovel", "").replace(";", ","))
        qtds.append(campos.get("qtdNCMBemMovel", ""))
    if not ncms:
        return None
    return {"ncm": "; ".join(ncms), "bem": "; ".join(descs), "quantidade": "; ".join(qtds)}
