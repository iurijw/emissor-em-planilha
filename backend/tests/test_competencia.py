from datetime import date

import pytest

from emissor.services import competencia

HOJE = date(2026, 12, 10)


@pytest.mark.parametrize(
    ("texto", "esperado"),
    [
        ("", None),
        (None, None),
        ("15/11/2026", date(2026, 11, 15)),
        ("15/11/26", date(2026, 11, 15)),
        ("2026-11-15", date(2026, 11, 15)),
        ("11/2026", date(2026, 11, 1)),
        ("Nov/2026", date(2026, 11, 1)),
        ("março/26", date(2026, 3, 1)),
        ("5", date(2026, 12, 5)),
    ],
)
def test_interpretar(texto, esperado):
    assert competencia.interpretar(texto, HOJE) == esperado


@pytest.mark.parametrize("texto", ["31/02/2026", "abc", "13/2026", "40"])
def test_interpretar_invalida(texto):
    with pytest.raises(ValueError, match="não reconhecida"):
        competencia.interpretar(texto, HOJE)


def test_erros_e_avisos():
    assert competencia.erros_e_avisos("", HOJE) == (None, [], [])
    assert competencia.erros_e_avisos("01/12/2026", HOJE) == (date(2026, 12, 1), [], [])
    d, erros, avisos = competencia.erros_e_avisos("11/2026", HOJE)
    assert d == date(2026, 11, 1) and not erros and "11/2026" in avisos[0]
    _, erros, _ = competencia.erros_e_avisos("11/12/2026", HOJE)
    assert "E0015" in erros[0]
    _, erros, _ = competencia.erros_e_avisos("xx", HOJE)
    assert erros
