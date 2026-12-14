"""Load OpenCivitas fabbisogni standard of the large comuni (``opencivitas_comuni``).

Source files (official, SOSE / MEF), downloaded into ``uploads/opencivitas/``
from the catalogue https://www.opencivitas.it/portale/open-data (direct links
of the form https://www.opencivitas.it/portale/documents/20118/0/<file>/<uuid>):

* ``<anno>_Ind_*<FUNZIONE>*.csv`` — indicators per comune and function;
* ``Metadati_Enti_<anno>*.xlsx`` — SOSE USERNAME -> comune (ISTAT code).

The comuni are the same peer group as the SIOPE comparison (``load_siope``).
Full rebuild, idempotent.

Usage:
    python -m src.etl.load_opencivitas
"""

from __future__ import annotations

from src.database.schema import connect, init_schema
from src.etl.load_siope import peer_comuni
from src.normalization import opencivitas as oc
from src.utils.config import UPLOADS
from src.utils.xlsx import read_first_sheet

OC_DIR = UPLOADS / "opencivitas"


def _usernames(year: int, istat: set[str]) -> dict[str, str]:
    """{SOSE USERNAME: ISTAT} for the selected comuni, from Metadati_Enti."""
    files = [p for p in OC_DIR.glob(f"Metadati_Enti_{year}*.xlsx")]
    if not files:
        raise FileNotFoundError(f"Metadati_Enti_{year}*.xlsx missing in {OC_DIR}")
    out: dict[str, str] = {}
    for row in read_first_sheet(files[0]):
        code = str(row.get("COMUNE_ISTAT_COD", "")).strip()
        code = code.split(".")[0].zfill(6) if code else ""
        # The column is ENTE_TIPOLOGIA up to 2022, TIPOLOGIA_ENTE from 2023.
        tipo = row.get("ENTE_TIPOLOGIA") or row.get("TIPOLOGIA_ENTE")
        if tipo == "COMUNE" and code in istat:
            out[row["USERNAME"].strip()] = code
    return out


def main() -> int:
    peers = {e.istat: e.comune for e in peer_comuni()}
    con = connect()
    init_schema(con)
    con.execute("DELETE FROM opencivitas_comuni")
    total = 0
    for path in sorted(OC_DIR.glob("*_Ind_*.csv")):
        parsed = oc.parse_filename(path.name)
        if not parsed:
            print(f"    skip {path.name}")
            continue
        year, funzione = parsed
        users = _usernames(year, set(peers))
        text = path.read_text(encoding="utf-8-sig", errors="replace")
        rows = [(peers[users[u]], users[u], year, funzione, ind, float(v), path.name)
                for u, ind, v in oc.read_indicators(text, set(users))]
        if rows:
            con.executemany(
                "INSERT INTO opencivitas_comuni VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        total += len(rows)
        print(f"    {path.name}: {year} {funzione} -> {len(rows)} rows")
    covered = con.execute(
        "SELECT DISTINCT comune FROM opencivitas_comuni ORDER BY 1").fetchall()
    con.close()
    missing = sorted(set(peers.values()) - {c for (c,) in covered})
    print(f"==> done: {total} rows; comuni: {', '.join(c.title() for (c,) in covered)}")
    if missing:
        print(f"    not covered by OpenCivitas: {', '.join(m.title() for m in missing)}")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
