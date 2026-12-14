"""Load the SIOPE cash flows of Italy's large comuni (tables ``siope_*``).

Reads the bulk files already downloaded into ``uploads/siope/``:

* ``SIOPE_ANAGRAFICHE.zip`` — registry of enti (code, name, ISTAT, population)
  and descriptions of the codici gestionali;
* ``SIOPE_ENTRATE.<anno>.zip`` / ``SIOPE_USCITE.<anno>.zip`` — monthly incassi /
  pagamenti of every public body, in cents.

Download (no UI needed; the server redirects to http):
    http://www.siope.it/documenti/siope2/open/last/SIOPE_USCITE.<anno>.zip  (+ .md5)

The peer group is every comune with at least ``MIN_POPULATION`` residents in the
SIOPE registry (Torino + the other large cities). Full rebuild, idempotent.

Usage:
    python -m src.etl.load_siope

Note: stop any running Streamlit/dashboard first (DuckDB write lock).
"""

from __future__ import annotations

import csv
import io
import re
import zipfile
from pathlib import Path

from src.database.schema import connect, init_schema
from src.normalization import siope
from src.utils.config import UPLOADS

SIOPE_DIR = UPLOADS / "siope"
MIN_POPULATION = 250_000
_FLOW_RE = re.compile(r"^SIOPE_(ENTRATE|USCITE)\.(\d{4})\.zip$")
_POP_SOURCE = ("SIOPE, anagrafica enti (ANAG_ENTI_SIOPE): popolazione ISTAT "
               "al 31/12/2023")


def _member(zf: zipfile.ZipFile, prefix: str) -> str:
    for name in zf.namelist():
        if name.startswith(prefix):
            return name
    raise FileNotFoundError(f"{prefix}* not found in {zf.filename}")


def _read_anagrafiche(path: Path) -> tuple[str, dict[str, dict[str, str]]]:
    """Return (ANAG_ENTI text, {kind: {code: description}}) for comparto PRO."""
    descr: dict[str, dict[str, str]] = {"entrata": {}, "uscita": {}}
    with zipfile.ZipFile(path) as zf:
        enti = zf.read(_member(zf, "ANAG_ENTI_SIOPE")).decode("latin-1")
        for kind, prefix in (("entrata", "ANAG_CODGEST_ENTRATE"),
                             ("uscita", "ANAG_CODGEST_USCITE")):
            text = zf.read(_member(zf, prefix)).decode("latin-1")
            for row in csv.reader(io.StringIO(text)):
                if len(row) >= 3 and row[1] == "PRO":
                    # Later validity windows overwrite earlier ones: keep the latest.
                    descr[kind][row[0].strip()] = " ".join(row[2].split())
    return enti, descr


def peer_comuni() -> list[siope.Ente]:
    """The comparison group: comuni with at least MIN_POPULATION residents in the
    SIOPE registry. Shared by the SIOPE, OpenCivitas and IRPEF loaders."""
    enti_text, _ = _read_anagrafiche(SIOPE_DIR / "SIOPE_ANAGRAFICHE.zip")
    return siope.large_comuni(enti_text, MIN_POPULATION)


def main() -> int:
    anag = SIOPE_DIR / "SIOPE_ANAGRAFICHE.zip"
    if not anag.exists():
        print(f"missing {anag}")
        return 1
    enti_text, descr = _read_anagrafiche(anag)
    enti = siope.large_comuni(enti_text, MIN_POPULATION)
    by_code = {e.code: e for e in enti}
    print(f"==> {len(enti)} comuni ≥ {MIN_POPULATION:,}: "
          + ", ".join(e.comune.title() for e in enti))

    flows = sorted(p for p in SIOPE_DIR.glob("SIOPE_*.zip") if _FLOW_RE.match(p.name))
    con = connect()
    init_schema(con)
    con.execute("DELETE FROM siope_comuni")
    con.execute("DELETE FROM siope_enti")
    con.execute("DELETE FROM siope_codici")
    con.executemany(
        "INSERT INTO siope_enti VALUES (?, ?, ?, ?, ?, ?)",
        [(e.code, e.comune, e.name, e.istat, e.popolazione, _POP_SOURCE) for e in enti])

    next_id = 1
    used: dict[str, set[str]] = {"entrata": set(), "uscita": set()}
    for path in flows:
        m = _FLOW_RE.match(path.name)
        kind = "entrata" if m.group(1) == "ENTRATE" else "uscita"
        with zipfile.ZipFile(path) as zf, zf.open(zf.namelist()[0]) as raw:
            acc = siope.aggregate_flows(siope.iter_text_lines(raw), set(by_code))
        rows = []
        for (ente, year, code), (value, months) in sorted(acc.items()):
            titolo, macro = siope.code_levels(code)
            rows.append((next_id, ente, by_code[ente].comune, year, kind, code,
                         titolo, macro, value, len(months), path.name))
            next_id += 1
            used[kind].add(code)
        con.executemany(
            "INSERT INTO siope_comuni VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", rows)
        print(f"    {path.name}: {len(rows)} rows")

    con.executemany(
        "INSERT INTO siope_codici VALUES (?, ?, ?)",
        [(k, c, descr[k][c]) for k in used for c in sorted(used[k]) if c in descr[k]])
    total = con.execute("SELECT count(*) FROM siope_comuni").fetchone()[0]
    con.close()
    print(f"==> done: {total} rows")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
