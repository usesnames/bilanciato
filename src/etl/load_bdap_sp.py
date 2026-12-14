"""Load the Comune's own stato patrimoniale (passivo) from the BDAP/RGS ZIPs.

Same source as ``load_bdap_rendiconto``: ``uploads/bdap_rendiconto/{year}_{REGION}.zip``
(openbdap.rgs.mef.gov.it, "Rendiconto - Schemi di bilancio"), member
``{year}_Rendiconto SDB Stato Patrimoniale Passivo_{REGION}.csv``. The figures are
those of the stato patrimoniale printed in the rendiconto (for 2025: All. n. 1
Rendiconto 2025, p. 58, identical to the cent).

It gives the *debiti da finanziamento* of the Comune, which include the
anticipazioni di liquidità (D.L. 35/2013 and later) on top of mutui and prestiti
obbligazionari: one of the three "debt" figures explained on the Debito page.

Check: the previous-year column of each year must equal the current-year column of
the year before, voce by voce. Differences (restatements) are reported, not hidden.

Full rebuild, idempotent.

Usage:
    python -m src.etl.load_bdap_sp
"""

from __future__ import annotations

import zipfile

from src.database.schema import connect, init_schema
from src.normalization import bdap_rendiconto as bdap
from src.utils.config import UPLOADS

BDAP_DIR = UPLOADS / "bdap_rendiconto"
YEARS = tuple(range(2016, 2026))
COMUNE, REGION = "TORINO", "PIEMONTE"
_MEMBER = "Stato Patrimoniale Passivo"
_EXCLUDE = "Conti di Ordine"


def read_year(year: int) -> list[dict[str, object]]:
    path = BDAP_DIR / f"{year}_{REGION}.zip"
    if not path.exists():
        return []
    with zipfile.ZipFile(path) as zf:
        member = min((n for n in zf.namelist() if _MEMBER in n and _EXCLUDE not in n
                      and n.lower().endswith(".csv")), key=len)
        header, rows = bdap.load_riepilogo(zf.read(member))
    sel = bdap.comune_rows(header, rows, COMUNE)
    source = f"BDAP/RGS, Rendiconto {year}, Stato patrimoniale passivo ({member})"
    return [dict(r, year=year, source=source)
            for r in bdap.normalize_stato_patrimoniale(header, sel)]


def main() -> int:
    by_year = {y: read_year(y) for y in YEARS}
    by_year = {y: rows for y, rows in by_year.items() if rows}
    for y, rows in by_year.items():
        prev = {r["codice"]: r["value"] for r in by_year.get(y - 1, [])}
        diffs = [(r["codice"], prev[r["codice"]], r["value_prev"])
                 for r in rows if r["codice"] in prev and prev[r["codice"]] != r["value_prev"]]
        status = "OK " if not diffs else "NOTE"
        print(f"    [{status}] {y}: {len(rows)} voci; prior-year column restated on "
              f"{len(diffs)} voci" + "".join(f"\n        {c}: {a} -> {b}" for c, a, b in diffs))
    con = connect()
    init_schema(con)
    con.execute("DELETE FROM sp_comune")
    con.executemany(
        "INSERT INTO sp_comune VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [(COMUNE, r["year"], r["sezione"], r["codice"], r["gruppo"], r["voce"],
          r["nome"], r["value"], r["value_prev"], r["source"])
         for rows in by_year.values() for r in rows])
    con.close()
    print(f"==> done: {sum(map(len, by_year.values()))} rows, years {sorted(by_year)}")
    return 0 if by_year else 1


if __name__ == "__main__":
    raise SystemExit(main())
