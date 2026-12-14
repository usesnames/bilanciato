"""Appalti e contratti: determinazioni dirigenziali with a CIG, linked to the
budget capitoli they commit."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.dashboard.common import (
    download_csv,
    fmt_compact,
    fmt_num,
    hbar,
    page_header,
    q,
    show_fig,
    source_note,
)


def page() -> None:
    page_header(
        "Appalti e contratti",
        "Gli affidamenti del Comune ricostruiti dalle <b>determinazioni "
        "dirigenziali</b> pubblicate all'Albo: per ognuna, il codice CIG (che rimanda "
        "ad ANAC), l'importo e i capitoli di bilancio su cui è impegnata la spesa.")
    yrs = q("contratti_years")
    if not yrs:
        st.info("Nessun contratto caricato.")
        return
    c1, c2 = st.columns([1, 3])
    anno = c1.selectbox("Anno", ["Tutti"] + [str(y) for y in sorted(yrs, reverse=True)],
                        key="contr_year")
    anno_val = None if anno == "Tutti" else int(anno)
    query = c2.text_input("Cerca", placeholder="oggetto, CIG o numero di determinazione",
                          key="contr_q")

    s = q("contratti_summary", anno=anno_val)
    if s and s.get("n"):
        n, ncap = int(s["n"]), int(s.get("n_con_capitoli") or 0)
        m1, m2, m3 = st.columns(3)
        m1.metric("Determinazioni con CIG", fmt_num(n), border=True)
        m2.metric("Importo dichiarato negli atti", fmt_compact(s.get("tot_importo") or 0),
                  border=True, help="Importo letto dall'oggetto delle determinazioni.")
        m3.metric("Collegate a capitoli di bilancio", f"{100 * ncap // n}%", border=True,
                  help=f"{fmt_num(ncap)} determinazioni su {fmt_num(n)}, per "
                       f"{fmt_num(s.get('n_capitoli_distinti') or 0)} capitoli distinti.")

    rows = q("contratti", anno=anno_val, search=query.strip() or None, limit=500)
    st.subheader("Determinazioni, dalla più grande")
    if rows:
        df = pd.DataFrame(rows)
        st.dataframe(
            df[["anno", "dd_numero", "oggetto", "cig", "importo", "missioni"]],
            hide_index=True, height=440, column_config={
                "anno": st.column_config.NumberColumn("Anno", format="%d"),
                "dd_numero": "Atto", "oggetto": st.column_config.TextColumn(
                    "Oggetto", width="large"),
                "cig": "CIG",
                "importo": st.column_config.NumberColumn("Importo (€)", format="localized"),
                "missioni": "Missioni di bilancio"})
        st.caption(f"{len(rows)} determinazioni mostrate (massimo 500).")
        download_csv(rows, f"contratti_torino_{anno}.csv")
    else:
        st.info("Nessuna determinazione trovata.")

    miss = q("contratti_per_missione", anno=anno_val)
    if miss:
        st.subheader("Spesa impegnata dalle determinazioni, per missione")
        show_fig(hbar([m["missione"] or "?" for m in miss],
                      [float(m["importo"] or 0) / 1e6 for m in miss],
                      hover=[f"<b>{m['missione']}</b><br>{fmt_compact(m['importo'])} · "
                             f"{m['n_contratti']} determinazioni" for m in miss],
                      x_title="milioni di €", labels_above=True), key="contr_miss")
        st.caption("Somma degli impegni di spesa delle sole determinazioni collegate a "
                   "capitoli di bilancio.")
    st.warning("Sono catturate solo le determinazioni il cui oggetto pubblicato cita "
               "un CIG: gli affidamenti senza CIG nell'estratto non compaiono.",
               icon=":material/info:")
    source_note("Albo pretorio del Comune di Torino (pubatti.comune.torino.it), "
                "determinazioni dirigenziali.")
