"""Normalization of the MEF IRPEF statistics per comune.

Source: Dipartimento delle Finanze, «Redditi e principali variabili IRPEF su
base comunale» (one CSV per anno d'imposta). ``;``-separated, integer euro,
one header row; data rows carry extra empty trailing fields, so columns are
mapped by header name. Each variable has a ``- Frequenza`` (number of
taxpayers) and a ``- Ammontare in euro`` column; ``Numero contribuenti`` is a
bare count. Empty cells are values suppressed for privacy and stay NULL.
"""

from __future__ import annotations

import csv
import io

_FREQ = " - Frequenza"
_AMM = " - Ammontare in euro"
CONTRIBUENTI = "Numero contribuenti"

# Income brackets (reddito complessivo), in order.
CLASSI: list[tuple[str, str]] = [
    ("Reddito complessivo minore o uguale a zero euro", "≤ 0 €"),
    ("Reddito complessivo da 0 a 10000 euro", "0–10 mila €"),
    ("Reddito complessivo da 10000 a 15000 euro", "10–15 mila €"),
    ("Reddito complessivo da 15000 a 26000 euro", "15–26 mila €"),
    ("Reddito complessivo da 26000 a 55000 euro", "26–55 mila €"),
    ("Reddito complessivo da 55000 a 75000 euro", "55–75 mila €"),
    ("Reddito complessivo da 75000 a 120000 euro", "75–120 mila €"),
    ("Reddito complessivo oltre 120000 euro", "oltre 120 mila €"),
]


def _int(raw: str | None) -> int | None:
    s = (raw or "").strip()
    return int(s) if s.lstrip("-").isdigit() else None


def read_comuni(text: str, istat_codes: set[str]) -> list[dict[str, object]]:
    """Long-format rows for the selected comuni (6-digit ISTAT codes):
    ``{istat, comune, year, variabile, frequenza, ammontare}``."""
    reader = csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";")
    header = [h.strip() for h in next(reader)]
    idx = {h: i for i, h in enumerate(header) if h}
    variables = sorted({h[: -len(_FREQ)] for h in idx if h.endswith(_FREQ)})
    out: list[dict[str, object]] = []
    for row in reader:
        if len(row) <= idx["Codice Istat Comune"]:
            continue
        istat = row[idx["Codice Istat Comune"]].strip().zfill(6)
        if istat not in istat_codes:
            continue
        base = {"istat": istat, "comune": row[idx["Denominazione Comune"]].strip(),
                "year": int(row[idx["Anno di imposta"]])}
        out.append(base | {"variabile": CONTRIBUENTI,
                           "frequenza": _int(row[idx[CONTRIBUENTI]]), "ammontare": None})
        for var in variables:
            f = _int(row[idx[var + _FREQ]]) if var + _FREQ in idx else None
            a = _int(row[idx[var + _AMM]]) if var + _AMM in idx else None
            out.append(base | {"variabile": var, "frequenza": f, "ammontare": a})
    return out
