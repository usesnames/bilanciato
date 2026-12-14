"""Tests for the cross-city comparison sources: SIOPE, OpenCivitas, IRPEF.

Synthetic fragments exercise the normalizers (format quirks of each source);
database tests check the loaded values against the official reference figures
for Torino and the SIOPE <-> rendiconto reconciliation.
"""

from __future__ import annotations

from decimal import Decimal

import pytest

from src.normalization import irpef, opencivitas, siope
from src.utils.config import DB_PATH

# -- SIOPE --------------------------------------------------------------------------
_ANAG = (
    '"000098618","2005-01-01","9999-12-31","00514490010","COMUNE DI TORINO",'
    '"272","001","00851199","COMUNE"\n'
    '"000098618000068","2017-01-01","9999-12-31","00514490010","ITER","272","001",'
    '"N.A.","ISTITUZ_COMUNI"\n'
    '"800000047","2005-01-01","9999-12-31","02438750586","ROMA CAPITALE","091","058",'
    '"02751747","COMUNE"\n'
    '"000000001","2005-01-01","9999-12-31","1","COMUNE DI PICCOLO","001","001",'
    '"00001000","COMUNE"\n'
    '"000000002","2005-01-01","2019-12-31","2","COMUNE DI SOPPRESSO","002","001",'
    '"00900000","COMUNE"\n'
)


def test_large_comuni_selection():
    enti = siope.large_comuni(_ANAG, 250_000)
    assert [e.comune for e in enti] == ["ROMA", "TORINO"]  # by population, desc
    to = enti[1]
    assert (to.code, to.istat, to.popolazione) == ("000098618", "001272", 851199)


def test_aggregate_flows_excludes_istituzioni_and_sums_months():
    lines = [
        '"000098618","2025","01","1.03.02.09.008","12345"\n',
        '"000098618","2025","02","1.03.02.09.008","55"\n',
        '"000098618000068","2025","01","1.03.02.09.008","999999"\n',  # istituzione
        '"800000013","2025","01","1.01.01.01.002","100"\n',  # not selected
    ]
    acc = siope.aggregate_flows(lines, {"000098618"})
    assert acc == {("000098618", 2025, "1.03.02.09.008"): (Decimal("124.00"), {1, 2})}


def test_code_levels_and_cents():
    assert siope.code_levels("1.03.02.09.008") == ("1", "1.03")
    assert siope.code_levels("5507") == ("", "")
    assert siope.cents_to_euro("2275069") == Decimal("22750.69")


# -- OpenCivitas ---------------------------------------------------------------------
def test_opencivitas_filenames_across_years():
    assert opencivitas.parse_filename("2022_Ind_FC80TOT_2.csv") == (2022, "TOT")
    assert opencivitas.parse_filename("2021_Ind_FC70SOCNID_1.csv") == (2021, "SOCNID")
    assert opencivitas.parse_filename("2023_Ind_TERR_VIAB_01_IT.csv") == (2023, "TERRVIAB")
    assert opencivitas.parse_filename("2023_Ind_AMMINISTR_01_IT.csv") == (2023, "AMMIN")
    assert opencivitas.parse_filename("Metadati_Enti_2022.xlsx") is None


def test_opencivitas_indicators_quoted_and_bom():
    text = (
        "﻿USERNAME;Indicatore/Determinante;Valore;Anomalia;Privacy\n"
        'TO272SIF11NB;SPESA_STORICA;879837794,64;;\n'
        '"TO272SIF11NB";"DIFF_OUT_PERC_TOT";"2,7243001327";"";""\n'
        'TO272SIF11NB;DESCR_NON_VALUTABILE_OUT_TOT;;;\n'
        'MI146SIF11NB;SPESA_STORICA;1;;\n'
    )
    rows = opencivitas.read_indicators(text, {"TO272SIF11NB"})
    assert rows == [("TO272SIF11NB", "SPESA_STORICA", Decimal("879837794.64")),
                    ("TO272SIF11NB", "DIFF_OUT_PERC", Decimal("2.7243001327"))]


# -- IRPEF ---------------------------------------------------------------------------
def test_irpef_reads_by_header_with_trailing_fields_and_privacy_blanks():
    text = (
        "Anno di imposta;Codice catastale;Codice Istat Comune;Denominazione Comune;"
        "Numero contribuenti;Reddito imponibile - Frequenza;"
        "Reddito imponibile - Ammontare in euro;Addizionale comunale dovuta - Frequenza;"
        "Addizionale comunale dovuta - Ammontare in euro;\n"
        "2024;L219;001272;TORINO;643012;606052;17490525903;456224;149222367;;;\n"
        "2024;A001;001001;ALTRO;10;;;;;;\n"
    )
    rows = irpef.read_comuni(text, {"001272"})
    by = {r["variabile"]: r for r in rows}
    assert by["Numero contribuenti"]["frequenza"] == 643012
    assert by["Reddito imponibile"]["ammontare"] == 17490525903
    assert by["Addizionale comunale dovuta"]["frequenza"] == 456224
    assert all(r["istat"] == "001272" for r in rows)


# -- database (real loaded data) ------------------------------------------------------
db = pytest.mark.skipif(not DB_PATH.exists(), reason="database not built")


@pytest.fixture(scope="module")
def repo():
    from src.database.queries import Repository

    r = Repository()
    yield r
    r.close()


@db
def test_siope_torino_reconciles_with_rendiconto_to_the_cent(repo):
    if not repo.siope_years():
        pytest.skip("SIOPE not loaded")
    for year in repo.siope_years():
        for kind, measure in (("uscita", "pagamenti_totali"),
                              ("entrata", "riscossioni_totali")):
            siope_tot = repo._one(
                "SELECT sum(value) AS v FROM siope_comuni "
                "WHERE comune = 'TORINO' AND year = ? AND kind = ?", [year, kind])["v"]
            rend = repo.rendiconto_total(
                kind="spesa" if kind == "uscita" else "entrata",
                measure=measure, year=year)
            assert rend is not None
            assert siope_tot == pytest.approx(rend["value"], abs=0.005), (year, kind)


@db
def test_siope_indicators_shape_and_reference(repo):
    if 2025 not in repo.siope_years():
        pytest.skip("SIOPE 2025 not loaded")
    rows = repo.siope_indicators(2025)
    comuni = {r["comune"] for r in rows}
    assert "TORINO" in comuni and len(comuni) >= 10
    rimb = {r["comune"]: r["value"] for r in rows if r["indicator"] == "rimborso_su_correnti"}
    assert rimb["TORINO"] == pytest.approx(10.0, abs=0.05)
    assert all(r["source"].startswith("SIOPE") for r in rows)


@db
def test_opencivitas_torino_2022_reference(repo):
    rows = {(r["funzione"], r["indicatore"]): r["value"]
            for r in repo.opencivitas(year=2022, comune="TORINO")}
    if not rows:
        pytest.skip("OpenCivitas not loaded")
    assert rows[("TOT", "SPESA_STORICA")] == pytest.approx(879837794.64, abs=0.01)
    assert rows[("TOT", "FST_RIPROPORZIONATO_BI")] == pytest.approx(801771804.92, abs=0.01)
    assert rows[("TOT", "DIFF_OUT_PERC")] == pytest.approx(2.7243, abs=1e-4)
    # Per-function spesa storica sums to the total.
    funcs = sum(v for (f, i), v in rows.items() if i == "SPESA_STORICA" and f != "TOT")
    assert funcs == pytest.approx(rows[("TOT", "SPESA_STORICA")], rel=1e-9)


@db
def test_irpef_torino_2024_reference(repo):
    rows = {r["variabile"]: r for r in repo.irpef(year=2024, comune="TORINO")}
    if not rows:
        pytest.skip("IRPEF not loaded")
    assert rows["Numero contribuenti"]["frequenza"] == 643012
    assert rows["Reddito complessivo"]["ammontare"] == 18708066883
    assert rows["Imposta netta"]["ammontare"] == 3769960869
    assert rows["Addizionale comunale dovuta"]["ammontare"] == 149222367
