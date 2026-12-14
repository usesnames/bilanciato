"""The three "debt" perimeters: the Comune's stato patrimoniale (BDAP) and how it
reconciles with the revisori's debt and the Bilancio Consolidato."""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.normalization.bdap_rendiconto import normalize_stato_patrimoniale
from src.utils.config import DB_PATH

_HEADER = ["Descrizione Comune", "Descrizione I Livello",
           "Codice II Livello", "Descrizione II Livello",
           "Codice III Livello", "Descrizione III Livello",
           "Codice IV Livello", "Descrizione IV Livello",
           "Codice V Livello", "Descrizione V Livello",
           "Consistenza Anno Corrente", "Consistenza Anno Precedente"]


def test_normalize_stato_patrimoniale_levels_and_values():
    rows = [
        ["TORINO", "STATO PATRIMONIALE (PASSIVO)", "04", "D) DEBITI", "02",
         "Debiti verso fornitori", "00", "Debiti verso fornitori", "00",
         "Debiti verso fornitori", "212812643.64", "198127469.12"],
        ["TORINO", "STATO PATRIMONIALE (PASSIVO)", "04", "D) DEBITI", "01",
         "Debiti da finanziamento", "02", "v/ altre amministrazioni pubbliche", "00",
         "v/ altre amministrazioni pubbliche", "535751875.93", "555815915.26"],
    ]
    out = normalize_stato_patrimoniale(_HEADER, rows)
    assert [r["codice"] for r in out] == ["04.01.02.00", "04.02.00.00"]  # sorted
    aal = out[0]
    assert (aal["sezione"], aal["gruppo"], aal["voce"], aal["nome"]) == (
        "passivo", "D) DEBITI", "Debiti da finanziamento",
        "v/ altre amministrazioni pubbliche")
    assert aal["value"] == Decimal("535751875.93")
    assert aal["value_prev"] == Decimal("555815915.26")
    assert out[1]["nome"] == "Debiti verso fornitori"


db = pytest.mark.skipif(not DB_PATH.exists(), reason="database not built")


@pytest.fixture(scope="module")
def perimetri():
    from src.database.queries import Repository

    r = Repository()
    rows = r.debito_perimetri()
    r.close()
    by: dict[int, dict[str, float]] = {}
    for row in rows:
        by.setdefault(row["year"], {})[row["misura"]] = row["value"]
    if "debiti_finanziamento_comune" not in by.get(2025, {}):
        pytest.skip("stato patrimoniale not loaded")
    return by


@db
def test_comune_2025_matches_rendiconto_pdf(perimetri):
    # All. n. 1 Rendiconto 2025, stato patrimoniale passivo, p. 58.
    y = perimetri[2025]
    assert y["debiti_finanziamento_comune"] == pytest.approx(2610497726.97, abs=0.005)
    assert y["anticipazioni_liquidita"] == pytest.approx(535751875.93, abs=0.005)
    assert y["debiti_totali_comune"] == pytest.approx(3074598783.12, abs=0.005)
    # Bilancio Consolidato 2025, p. 17.
    assert y["debiti_finanziamento_gruppo"] == pytest.approx(4061546739.68, abs=0.005)


@db
def test_perimeters_are_nested(perimetri):
    keys = ("indebitamento_comune", "debiti_finanziamento_comune",
            "debiti_finanziamento_gruppo")
    years = [y for y, m in perimetri.items() if all(k in m for k in keys)]
    assert years
    for y in years:
        a, b, c = (perimetri[y][k] for k in keys)
        assert a < b < c, y


@db
def test_revisori_debt_plus_anticipazioni_reconciles_with_stato_patrimoniale(perimetri):
    # Since 2021 the only gap is a residual of a few million at most (8.932,45 € in
    # 2025); before, the stato patrimoniale also carried "verso banche e tesoriere".
    for y, m in perimetri.items():
        if y < 2021 or "indebitamento_comune" not in m:
            continue
        gap = (m["debiti_finanziamento_comune"] - m["anticipazioni_liquidita"]
               - m["indebitamento_comune"])
        assert abs(gap) < 5e6, (y, gap)


@db
def test_first_accrual_year_with_squaring_entries_is_skipped(perimetri):
    assert "debiti_finanziamento_comune" not in perimetri.get(2016, {})
