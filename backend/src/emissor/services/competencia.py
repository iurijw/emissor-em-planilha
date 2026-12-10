"""Data de competência digitada na tabela ou na nota avulsa (``dCompet`` da DPS).

Vazia = dia da emissão (como sempre foi). Aceita ``15/11/2026``, ``15/11/26``, ``2026-11-15``, ``11/2026`` e
``nov/2026`` (primeiro dia do mês) e ``15`` (dia do mês da emissão). A Sefin recusa competência depois da data da
emissão (E0015), então a validação acusa antes.
"""

from __future__ import annotations

import re
import unicodedata
from datetime import date

_MESES = ("jan", "fev", "mar", "abr", "mai", "jun", "jul", "ago", "set", "out", "nov", "dez")


def _ano(t: str) -> int:
    a = int(t)
    return a + 2000 if a < 100 else a


def interpretar(texto: str | None, hoje: date) -> date | None:
    """Data da competência; None = vazio (dia da emissão). ValueError se não der para ler."""
    t = unicodedata.normalize("NFKD", str(texto or "")).encode("ascii", "ignore").decode().strip().lower()
    if not t:
        return None
    t = re.sub(r"\s+", "", t).replace(".", "/").replace("-", "/")
    try:
        if m := re.fullmatch(r"(\d{4})/(\d{1,2})/(\d{1,2})(?:t.*)?", t):
            return date(int(m[1]), int(m[2]), int(m[3]))
        if m := re.fullmatch(r"(\d{1,2})/(\d{1,2})/(\d{2}|\d{4})", t):
            return date(_ano(m[3]), int(m[2]), int(m[1]))
        if m := re.fullmatch(r"(\d{1,2})/(\d{4})", t):
            return date(int(m[2]), int(m[1]), 1)
        if m := re.fullmatch(r"([a-z]{3})[a-z]*/(\d{2}|\d{4})", t):
            return date(_ano(m[2]), _MESES.index(m[1]) + 1, 1)
        if m := re.fullmatch(r"(\d{1,2})", t):
            return date(hoje.year, hoje.month, int(m[1]))
    except ValueError:
        pass
    raise ValueError(f"Competência {texto!r} não reconhecida. Use DD/MM/AAAA, MM/AAAA ou só o dia.")


def erros_e_avisos(texto: str | None, hoje: date) -> tuple[date | None, list[str], list[str]]:
    """(data, erros, avisos) para a validação antes de emitir."""
    try:
        d = interpretar(texto, hoje)
    except ValueError as exc:
        return None, [str(exc)], []
    if d is None:
        return None, [], []
    if d > hoje:
        return (
            d,
            [
                f"Competência {d:%d/%m/%Y} depois da data de emissão: a Sefin recusa (E0015). "
                "Deixe em branco para usar o dia da emissão, ou emita a nota nesse dia."
            ],
            [],
        )
    avisos = []
    if (d.year, d.month) != (hoje.year, hoje.month):
        avisos.append(f"Competência {d:%d/%m/%Y}: a nota entra na apuração de {d:%m/%Y} (ISS e Simples).")
    return d, [], avisos
