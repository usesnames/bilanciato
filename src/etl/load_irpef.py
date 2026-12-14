"""Load the MEF IRPEF statistics of the large comuni (``irpef_comuni``).

Source (official, Dipartimento delle Finanze), one zip per anno d'imposta,
downloaded into ``uploads/irpef/``:

    https://www1.finanze.gov.it/finanze/analisi_stat/public/v_4_0_0/contenuti/
        Redditi_e_principali_variabili_IRPEF_su_base_comunale_CSV_<ANNO>.zip

(index: https://www1.finanze.gov.it/finanze/analisi_stat/public/index.php?
search_class%5B0%5D=cCOMUNE&opendata=yes). The CSV is read from inside the zip.
Same peer group as the SIOPE comparison. Full rebuild, idempotent.

Usage:
    python -m src.etl.load_irpef
"""

from __future__ import annotations

import re
import zipfile

from src.database.schema import connect, init_schema
from src.etl.load_siope import peer_comuni
from src.normalization import irpef
from src.utils.config import UPLOADS

IRPEF_DIR = UPLOADS / "irpef"
_ZIP_RE = re.compile(r"_CSV_(\d{4})\.zip$")


def main() -> int:
    peers = {e.istat: e.comune for e in peer_comuni()}
    con = connect()
    init_schema(con)
    con.execute("DELETE FROM irpef_comuni")
    total = 0
    for path in sorted(IRPEF_DIR.glob("*.zip")):
        if not _ZIP_RE.search(path.name):
            continue
        with zipfile.ZipFile(path) as zf:
            member = next(n for n in zf.namelist() if n.lower().endswith(".csv"))
            text = zf.read(member).decode("latin-1")
        rows = [(peers[r["istat"]], r["istat"], r["year"], r["variabile"],
                 r["frequenza"], r["ammontare"], path.name)
                for r in irpef.read_comuni(text, set(peers))]
        con.executemany("INSERT INTO irpef_comuni VALUES (?, ?, ?, ?, ?, ?, ?)", rows)
        total += len(rows)
        print(f"    {path.name}: {len(rows)} rows")
    con.close()
    print(f"==> done: {total} rows")
    return 0 if total else 1


if __name__ == "__main__":
    raise SystemExit(main())
