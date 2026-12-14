"""Normalization of the SIOPE open-data dumps (incassi/pagamenti di cassa).

SIOPE (Sistema informativo sulle operazioni degli enti pubblici, Banca d'Italia /
RGS) records every cash movement of every public body, coded on the *piano dei
conti finanziario* (D.Lgs 118/2011). The bulk files published at
``siope.it/documenti/siope2/open/last/`` are header-less, quoted CSVs:

    SIOPE_ENTRATE.<anno>.zip / SIOPE_USCITE.<anno>.zip
        "ente", "anno", "mese", "codice gestionale", "importo in centesimi"
    SIOPE_ANAGRAFICHE.zip / ANAG_ENTI_SIOPE.*.csv
        "codice ente", "valido dal", "valido al", "codice fiscale", "denominazione",
        "cod. comune ISTAT", "cod. provincia ISTAT", "popolazione", "sottocomparto"

The *ente* code of a comune has 9 digits; 15-digit codes beginning with it are its
istituzioni (e.g. Torino's ITER), which keep separate accounts and are therefore
NOT summed into the comune here (the rendiconto of the Comune excludes them too).

Only formatting transformations happen here: cents become euro, months are summed
into the year. No value is altered.
"""

from __future__ import annotations

import csv
import io
from collections.abc import Iterable, Iterator
from dataclasses import dataclass
from decimal import Decimal

# Titoli (I livello) of the piano dei conti finanziario.
TITOLI_USCITE: dict[str, str] = {
    "1": "Spese correnti",
    "2": "Spese in conto capitale",
    "3": "Spese per incremento di attività finanziarie",
    "4": "Rimborso prestiti",
    "5": "Chiusura anticipazioni da istituto tesoriere/cassiere",
    "7": "Uscite per conto terzi e partite di giro",
}
TITOLI_ENTRATE: dict[str, str] = {
    "1": "Entrate tributarie",
    "2": "Trasferimenti correnti",
    "3": "Entrate extratributarie",
    "4": "Entrate in conto capitale",
    "5": "Entrate da riduzione di attività finanziarie",
    "6": "Accensione prestiti",
    "7": "Anticipazioni da istituto tesoriere/cassiere",
    "9": "Entrate per conto terzi e partite di giro",
}

# II livello (macroaggregati / tipologie) of the piano dei conti finanziario.
MACRO_USCITE: dict[str, str] = {
    "1.01": "Redditi da lavoro dipendente",
    "1.02": "Imposte e tasse a carico dell'ente",
    "1.03": "Acquisto di beni e servizi",
    "1.04": "Trasferimenti correnti",
    "1.05": "Trasferimenti di tributi",
    "1.06": "Fondi perequativi",
    "1.07": "Interessi passivi",
    "1.08": "Altre spese per redditi da capitale",
    "1.09": "Rimborsi e poste correttive delle entrate",
    "1.10": "Altre spese correnti",
    "2.01": "Tributi in conto capitale a carico dell'ente",
    "2.02": "Investimenti fissi lordi e acquisto di terreni",
    "2.03": "Contributi agli investimenti",
    "2.04": "Altri trasferimenti in conto capitale",
    "2.05": "Altre spese in conto capitale",
    "3.01": "Acquisizioni di attività finanziarie",
    "3.02": "Concessione crediti di breve termine",
    "3.03": "Concessione crediti di medio-lungo termine",
    "3.04": "Altre spese per incremento di attività finanziarie",
    "4.01": "Rimborso di titoli obbligazionari",
    "4.02": "Rimborso prestiti a breve termine",
    "4.03": "Rimborso mutui e altri finanziamenti a medio-lungo termine",
    "4.04": "Rimborso di altre forme di indebitamento",
    "5.01": "Chiusura anticipazioni da istituto tesoriere/cassiere",
    "7.01": "Uscite per partite di giro",
    "7.02": "Uscite per conto terzi",
}
MACRO_ENTRATE: dict[str, str] = {
    "1.01": "Tributi",
    "1.03": "Fondi perequativi dalle Amministrazioni centrali",
    "1.04": "Fondi perequativi dalla Regione o Provincia autonoma",
    "2.01": "Trasferimenti correnti",
    "3.01": "Vendita di beni e servizi e proventi dalla gestione dei beni",
    "3.02": "Proventi da controllo e repressione di irregolarità e illeciti",
    "3.03": "Interessi attivi",
    "3.04": "Altre entrate da redditi da capitale",
    "3.05": "Rimborsi e altre entrate correnti",
    "4.01": "Tributi in conto capitale",
    "4.02": "Contributi agli investimenti",
    "4.03": "Altri trasferimenti in conto capitale",
    "4.04": "Entrate da alienazione di beni materiali e immateriali",
    "4.05": "Altre entrate in conto capitale",
    "5.01": "Alienazione di attività finanziarie",
    "5.02": "Riscossione crediti di breve termine",
    "5.03": "Riscossione crediti di medio-lungo termine",
    "5.04": "Altre entrate per riduzione di attività finanziarie",
    "6.01": "Emissione di titoli obbligazionari",
    "6.02": "Accensione prestiti a breve termine",
    "6.03": "Accensione mutui e altri finanziamenti a medio-lungo termine",
    "6.04": "Altre forme di indebitamento",
    "7.01": "Anticipazioni da istituto tesoriere/cassiere",
    "9.01": "Entrate per partite di giro",
    "9.02": "Entrate per conto terzi",
}


@dataclass(frozen=True)
class Ente:
    code: str  # 9-digit SIOPE ente code
    name: str  # denominazione, e.g. "COMUNE DI TORINO"
    comune: str  # short uppercase name, e.g. "TORINO"
    istat: str  # 6-digit ISTAT comune code (provincia + comune)
    popolazione: int


def comune_short_name(denominazione: str) -> str:
    """'COMUNE DI TORINO' -> 'TORINO'; 'ROMA CAPITALE' -> 'ROMA'."""
    name = denominazione.strip().upper()
    if name.startswith("COMUNE DI "):
        name = name[len("COMUNE DI "):]
    if name == "ROMA CAPITALE":
        name = "ROMA"
    return name


def large_comuni(anag_csv: str, min_population: int) -> list[Ente]:
    """Currently valid comuni (sottocomparto COMUNE) at or above a population.

    ``anag_csv`` is the decoded text of ANAG_ENTI_SIOPE. Istituzioni (15-digit
    codes) and expired records (valid-to before 9999) are skipped.
    """
    out: list[Ente] = []
    for row in csv.reader(io.StringIO(anag_csv)):
        if len(row) < 9:
            continue
        code, _from, valid_to, _cf, name, com, prov, pop, sub = row[:9]
        if sub != "COMUNE" or len(code) != 9 or not valid_to.startswith("9999"):
            continue
        try:
            popolazione = int(pop)
        except ValueError:
            continue
        if popolazione >= min_population:
            out.append(Ente(code, name.strip(), comune_short_name(name),
                            prov + com, popolazione))
    return sorted(out, key=lambda e: -e.popolazione)


def cents_to_euro(raw: str) -> Decimal:
    """'2275069' (cents) -> Decimal('22750.69'). Exact, no float rounding."""
    return Decimal(int(raw.strip())) / 100


def aggregate_flows(
    lines: Iterable[str], ente_codes: set[str]
) -> dict[tuple[str, int, str], tuple[Decimal, set[int]]]:
    """Sum the monthly movements of the selected enti per (ente, year, code).

    Returns ``{(ente, year, code): (euro, {months seen})}``. ``lines`` are the raw
    CSV lines of an ENTRATE/USCITE file; rows of other enti are skipped cheaply on
    their first field before any parsing.
    """
    prefixes = tuple(f'"{c}",' for c in ente_codes)
    acc: dict[tuple[str, int, str], tuple[Decimal, set[int]]] = {}
    for line in lines:
        if not line.startswith(prefixes):
            continue
        ente, year, month, code, cents = next(csv.reader([line]))
        key = (ente, int(year), code.strip())
        total, months = acc.get(key, (Decimal(0), set()))
        months.add(int(month))
        acc[key] = (total + cents_to_euro(cents), months)
    return acc


def code_levels(code: str) -> tuple[str, str]:
    """'1.03.02.09.008' -> ('1', '1.03'). Non piano-dei-conti codes -> ('', '')."""
    parts = code.split(".")
    if len(parts) < 2 or not parts[0].isdigit():
        return "", ""
    return parts[0], f"{parts[0]}.{parts[1]}"


def iter_text_lines(raw: io.BufferedIOBase, encoding: str = "latin-1") -> Iterator[str]:
    """Stream decoded lines from a binary file object (e.g. a zip member)."""
    yield from io.TextIOWrapper(raw, encoding=encoding, newline="")
