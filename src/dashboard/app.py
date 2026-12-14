"""Streamlit dashboard for bilanciaTo (human-facing, interactive).

Reads the DuckDB database directly through ``src.database.queries`` (no HTTP API).
Designed for citizens, journalists and researchers: every figure carries its
source document and page, so any number can be traced back to the official
report (CLAUDE.md "Explainability").

Structure: this file only sets up the page and the navigation; each page lives
in ``src/dashboard/views/``, shared formatting and charts in ``common.py``.

Run:
    streamlit run src/dashboard/app.py        # dashboard on :8501
"""

from __future__ import annotations

import streamlit as st

from src.dashboard.common import get_repo
from src.dashboard.views import (
    confronti,
    contratti,
    dati,
    debito,
    gruppo,
    home,
    rendiconto,
)

st.set_page_config(page_title="bilanciaTo · Il bilancio di Torino", page_icon="📊",
                   layout="wide", initial_sidebar_state="collapsed")

st.markdown("""
<style>
/* Readable line length and calmer spacing on wide screens. */
.block-container {max-width: 1180px; padding-top: 3.2rem;}
h1 {letter-spacing: -0.01em;}
[data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
</style>
""", unsafe_allow_html=True)


def main() -> None:
    get_repo()  # fail fast with a clear message if the database is missing
    links: dict[str, st.Page] = {}

    def add(key: str, fn, title: str, icon: str, **kw) -> st.Page:
        links[key] = st.Page(fn, title=title, icon=icon, url_path=key, **kw)
        return links[key]

    pages = {
        "": [add("home", lambda: home.page(links), "Panoramica", ":material/home:",
                 default=True)],
        "Il Comune": [
            add("spese", lambda: rendiconto.page("spesa"), "Spese", ":material/shopping_cart:"),
            add("entrate", lambda: rendiconto.page("entrata"), "Entrate", ":material/savings:"),
            add("debito", debito.page, "Debito", ":material/account_balance:"),
            add("contratti", contratti.page, "Appalti e contratti", ":material/handshake:"),
        ],
        "Confronti": [
            add("citta", confronti.page_citta, "Torino e le grandi città",
                ":material/location_city:"),
            add("opencivitas", confronti.page_opencivitas, "Spesa standard",
                ":material/balance:"),
            add("irpef", confronti.page_irpef, "Redditi e IRPEF", ":material/payments:"),
        ],
        "Il Gruppo": [
            add("partecipate", gruppo.page_partecipate, "Partecipate",
                ":material/corporate_fare:"),
            add("consolidato", gruppo.page_consolidato, "Bilancio consolidato",
                ":material/stacks:"),
        ],
        "Dati": [add("dati", dati.page, "Dati e metodo", ":material/description:")],
    }
    st.navigation(pages, position="top").run()


main()
