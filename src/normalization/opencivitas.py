"""Normalization of the OpenCivitas open data (fabbisogni standard dei comuni).

OpenCivitas (SOSE / MEF, opencivitas.it) compares, for each comune and each
*funzione fondamentale*, the **spesa storica** (what the comune actually spent)
with the **spesa standard** (``FST_RIPROPORZIONATO_BI``: what a comune with its
characteristics would need) and measures the **livello dei servizi** offered
against the average of comuni in the same population band (``DIFF_OUT_PERC``).

Indicator files are long-format CSVs, ``;``-separated with decimal comma:
``USERNAME;Indicatore/Determinante;Valore;Anomalia[;Privacy]``. ``USERNAME`` is
a SOSE code mapped to the comune by ``Metadati_Enti_<anno>.xlsx``. The total
file names its indicators with a ``_TOT`` suffix; it is dropped here so the
same indicator name is used for every function.
"""

from __future__ import annotations

import csv
import io
import re
from decimal import Decimal, InvalidOperation

# File-name token -> canonical function code.
FUNZIONI: dict[str, str] = {
    "TOT": "TOT", "AMMIN": "AMMIN", "AMMINISTR": "AMMIN", "POLIZIA": "POLIZIA",
    "ISTRUZ": "ISTRUZ", "RIFIUTI": "RIFIUTI", "TERRVIAB": "TERRVIAB",
    "TERR_VIAB": "TERRVIAB", "SOCNID": "SOCNID",
}
FUNZIONI_LABEL: dict[str, str] = {
    "TOT": "Totale funzioni fondamentali",
    "AMMIN": "Amministrazione generale",
    "POLIZIA": "Polizia locale",
    "ISTRUZ": "Istruzione",
    "RIFIUTI": "Rifiuti",
    "TERRVIAB": "Viabilità e territorio",
    "SOCNID": "Sociale e asili nido",
}
# Indicators kept (after stripping the _TOT suffix).
INDICATORI: dict[str, str] = {
    "SPESA_STORICA": "Spesa storica (€)",
    "SPESA_STORICA_PROAB": "Spesa storica per abitante (€)",
    "FST_RIPROPORZIONATO_BI": "Spesa standard (€)",
    "FST_RIPROPORZIONATO_BI_PROAB": "Spesa standard per abitante (€)",
    "DIFF_OUT_PERC": "Livello dei servizi rispetto alla media della fascia (%)",
    "POSIZIONE_SPESA_PERC": "Posizione della spesa (0-10)",
    "POSIZIONE_OUTPUT_PERC": "Posizione dei servizi (0-10)",
    "SPESA_STORICA_SOC": "Spesa storica sociale (€)",
    "SPESA_STORICA_NID": "Spesa storica asili nido (€)",
    "FST_RIPR_BI_SOC": "Spesa standard sociale (€)",
    "FST_RIPR_BI_NID": "Spesa standard asili nido (€)",
}

_FILE_RE = re.compile(
    r"^(\d{4})_Ind_(?:FC\d{2})?_?([A-Z_]+?)_\d+(?:_IT)?\.csv$")


def parse_filename(name: str) -> tuple[int, str] | None:
    """'2022_Ind_FC80TOT_2.csv' -> (2022, 'TOT'); '2023_Ind_TERR_VIAB_01_IT.csv'
    -> (2023, 'TERRVIAB'). None for other files."""
    m = _FILE_RE.match(name)
    if not m or m.group(2) not in FUNZIONI:
        return None
    return int(m.group(1)), FUNZIONI[m.group(2)]


def parse_decimal(raw: str) -> Decimal | None:
    s = raw.strip()
    if not s:
        return None
    try:
        return Decimal(s.replace(".", "").replace(",", ".")) if "," in s else Decimal(s)
    except InvalidOperation:
        return None


def canonical_indicator(name: str) -> str:
    return name[:-4] if name.endswith("_TOT") else name


def read_indicators(text: str, usernames: set[str]) -> list[tuple[str, str, Decimal]]:
    """(username, indicator, value) for the selected enti and kept indicators."""
    out: list[tuple[str, str, Decimal]] = []
    for row in csv.reader(io.StringIO(text.lstrip("﻿")), delimiter=";"):
        if len(row) < 3 or row[0] not in usernames:
            continue
        ind = canonical_indicator(row[1].strip())
        if ind not in INDICATORI:
            continue
        value = parse_decimal(row[2])
        if value is not None:
            out.append((row[0], ind, value))
    return out
