"""Minimal, dependency-free reader for the first sheet of an .xlsx file.

Used for small registry files (e.g. OpenCivitas ``Metadati_Enti``) so the
project does not need openpyxl. Reads shared strings, inline strings and plain
values; no formulas, dates or styles.
"""

from __future__ import annotations

import re
import xml.etree.ElementTree as ET
import zipfile
from pathlib import Path

_NS = "{http://schemas.openxmlformats.org/spreadsheetml/2006/main}"


def _col(ref: str) -> int:
    n = 0
    for ch in re.match(r"[A-Z]+", ref).group(0):
        n = n * 26 + ord(ch) - 64
    return n - 1


def read_first_sheet(path: Path) -> list[dict[str, str]]:
    """Rows of the first worksheet as dicts keyed by the header row."""
    with zipfile.ZipFile(path) as z:
        shared: list[str] = []
        if "xl/sharedStrings.xml" in z.namelist():
            for si in ET.fromstring(z.read("xl/sharedStrings.xml")).iter(f"{_NS}si"):
                shared.append("".join(t.text or "" for t in si.iter(f"{_NS}t")))
        sheets = sorted(n for n in z.namelist() if re.match(r"xl/worksheets/sheet\d+\.xml$", n))
        root = ET.fromstring(z.read(sheets[0]))
    table: list[list[str]] = []
    for row in root.iter(f"{_NS}row"):
        vals: dict[int, str] = {}
        for c in row.iter(f"{_NS}c"):
            t = c.get("t")
            if t == "inlineStr":
                val = "".join(x.text or "" for x in c.iter(f"{_NS}t"))
            else:
                v = c.find(f"{_NS}v")
                if v is None:
                    continue
                val = shared[int(v.text)] if t == "s" else (v.text or "")
            vals[_col(c.get("r"))] = val
        table.append([vals.get(j, "") for j in range(max(vals) + 1)] if vals else [])
    if not table:
        return []
    header = [h.strip() for h in table[0]]
    return [dict(zip(header, r + [""] * (len(header) - len(r)), strict=False)) for r in table[1:] if r]
