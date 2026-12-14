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
.block-container {max-width: 1200px; padding-top: 3.2rem;}
h1 {letter-spacing: -0.01em;}
[data-testid="stMetricValue"] {font-variant-numeric: tabular-nums;}
[data-testid="stCaptionContainer"] {font-size: 0.92rem;}

/* Tabs: a clearly visible bar, the active tab filled with the accent colour.
   Role-based selectors: they survive Streamlit's tab implementation changes. */
.stTabs [role="tablist"] {
  gap: 0.4rem; padding: 0.3rem; border-radius: 0.75rem;
  background: rgba(128,128,128,0.12);
  border: 1px solid rgba(128,128,128,0.22); margin-bottom: 0.6rem;
  border-bottom: 1px solid rgba(128,128,128,0.22);
}
.stTabs [role="tab"] {
  height: auto; padding: 0.55rem 1.05rem; border-radius: 0.55rem;
  background: transparent; transition: background .15s ease;
}
.stTabs [role="tab"] p {font-size: 1.02rem; font-weight: 600;}
.stTabs [role="tab"]:hover {background: rgba(128,128,128,0.16);}
.stTabs [role="tab"][aria-selected="true"] {
  background: #1f6fcc;  /* white text on it: 5:1 contrast */
}
.stTabs [role="tab"][aria-selected="true"] p,
.stTabs [role="tab"][aria-selected="true"] span {color: #ffffff;}
.stTabs .react-aria-SelectionIndicator,
.stTabs [data-baseweb="tab-highlight"],
.stTabs [data-baseweb="tab-border"] {display: none;}
</style>
""", unsafe_allow_html=True)

# Dark theme by default, light on request. Streamlit follows the OS setting
# until the reader picks a theme in ⋮ › Settings, and remembers that choice per
# page path in localStorage ("stActiveTheme-<path>-v2" = "Dark" | "Light" |
# "System"). On a first visit we store "Dark" for every page and reload once;
# afterwards the reader's explicit choice (Light or Dark) is kept and copied to
# the other pages. "System" is what Streamlit stores before any choice, so it
# counts as no choice.
_PAGE_PATHS = ["", "spese", "entrate", "debito", "contratti", "citta", "opencivitas",
               "irpef", "partecipate", "consolidato", "dati"]
_THEME_JS = """
<script>
(() => {
  const segs = %s;
  const ls = window.localStorage;
  let path = window.location.pathname;
  let base = path;
  for (const s of segs) {
    if (s && (path.endsWith("/" + s) || path.endsWith("/" + s + "/"))) {
      base = path.slice(0, path.lastIndexOf("/" + s) + 1); break;
    }
  }
  if (!base.endsWith("/")) base += "/";
  const key = p => `stActiveTheme-${p}-v2`;
  const DARK = JSON.stringify("Dark"), SYSTEM = JSON.stringify("System");
  // Streamlit writes "System" before any choice: treat it as "not chosen".
  const chosen = v => v && v !== SYSTEM;
  const current = ls.getItem(key(path));
  const saved = ls.getItem("bilanciato-theme");
  // All pages are kept equal to the saved preference, so a page whose value
  // differs is the one where the reader just picked a theme from the menu.
  const changed = [path, ...segs.map(s => base + s)]
    .map(p => ls.getItem(key(p))).find(v => chosen(v) && v !== saved);
  const pref = changed || (chosen(saved) ? saved : DARK);
  ls.setItem("bilanciato-theme", pref);
  for (const s of segs) ls.setItem(key(base + s), pref);
  // Reload at most once per (page, theme) in a session: no loop is possible.
  const guard = `bilanciato-reload:${path}:${pref}`;
  if (current !== pref && !sessionStorage.getItem(guard)) {
    sessionStorage.setItem(guard, "1");
    window.location.reload();
  }
})();
</script>
""" % str(_PAGE_PATHS).replace("'", '"')


def main() -> None:
    get_repo()  # fail fast with a clear message if the database is missing
    st.html(_THEME_JS, unsafe_allow_javascript=True)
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
