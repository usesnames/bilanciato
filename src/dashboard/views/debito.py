"""Debito page: the Comune's debt stock, flows and cost."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.common import (
    ACCENT,
    PALETTE,
    download_csv,
    fmt_compact,
    fmt_delta_pct,
    fmt_eur,
    fmt_num,
    fmt_pct,
    page_header,
    q,
    ranking_fig,
    show_fig,
    source_note,
    style_fig,
)
from src.normalization.debito import DEBITO_MEASURES


def page() -> None:
    page_header(
        "Debito del Comune",
        "Quanto deve il Comune di Torino a banche e obbligazionisti, quanto rimborsa "
        "ogni anno e quanto paga di interessi.")
    if not q("debito_years"):
        st.info("Nessun dato sul debito caricato.")
        return
    rows = q("debito")
    by: dict[int, dict[str, float]] = {}
    src: dict[int, str] = {}
    for r in rows:
        by.setdefault(int(r["year"]), {})[r["measure"]] = r["value"]
        src[int(r["year"])] = r["source"]
    years = sorted(by)
    first, latest = years[0], years[-1]

    def col(m):
        return [by[y].get(m) for y in years]

    d_now, d_first = by[latest].get("debito_fine_anno"), by[first].get("debito_fine_anno")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric(f"Debito a fine {latest}", fmt_compact(d_now), border=True)
    m2.metric(f"Variazione dal {first}",
              fmt_compact(d_now - d_first) if d_now is not None and d_first else "–",
              fmt_delta_pct(d_now, d_first), delta_color="inverse", border=True,
              help="Un calo del debito è positivo per i conti del Comune.")
    pc = by[latest].get("debito_pro_capite")
    m3.metric("Debito per abitante", f"{fmt_num(pc)} €" if pc is not None else "–",
              border=True, help="Debito a fine anno diviso i residenti al 31/12.")
    on = by[latest].get("oneri_finanziari")
    m4.metric(f"Interessi pagati nel {latest}", fmt_compact(on), border=True,
              help="Oneri finanziari: interessi passivi su mutui e prestiti.")

    t1, t2, t3 = st.tabs([":material/trending_down: Debito residuo",
                          ":material/swap_vert: Prestiti e rimborsi",
                          ":material/compare_arrows: Confronto con le grandi città"])
    with t1:
        stock = [(y, by[y].get("debito_fine_anno")) for y in years
                 if by[y].get("debito_fine_anno") is not None]
        fig = go.Figure(go.Bar(
            x=[y for y, _ in stock], y=[v / 1e6 for _, v in stock], marker_color=ACCENT,
            customdata=[fmt_eur(v) for _, v in stock],
            hovertemplate="<b>%{x}</b><br>%{customdata}<extra></extra>"))
        style_fig(fig, 360, y_title="milioni di €")
        fig.update_xaxes(dtick=1)
        show_fig(fig, key="debt_stock")
        if stock:
            st.caption(f"Da {fmt_compact(stock[0][1])} ({stock[0][0]}) a "
                       f"{fmt_compact(stock[-1][1])} ({stock[-1][0]}).")
        pcs = [(y, by[y].get("debito_pro_capite")) for y in years
               if by[y].get("debito_pro_capite") is not None]
        if pcs:
            st.markdown("##### Debito per abitante")
            fig = go.Figure(go.Bar(
                x=[y for y, _ in pcs], y=[float(v) for _, v in pcs], marker_color=ACCENT,
                hovertemplate="<b>%{x}</b><br>%{y:,.0f} € per abitante<extra></extra>"))
            style_fig(fig, 260, y_title="€ per abitante")
            fig.update_xaxes(dtick=1)
            show_fig(fig, key="debt_pc")
    with t2:
        nuovi, rimb, oneri = col("nuovi_prestiti"), col("prestiti_rimborsati"), col("oneri_finanziari")
        st.markdown("##### Nuovi prestiti e rimborsi")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in nuovi],
                             name="Nuovi prestiti", marker_color=PALETTE[1],
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Nuovi prestiti</extra>"))
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in rimb],
                             name="Rimborsi (quota capitale)", marker_color=ACCENT,
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Rimborsi</extra>"))
        style_fig(fig, 340, legend=True, y_title="milioni di €")
        fig.update_layout(barmode="group", bargroupgap=0.08)
        fig.update_xaxes(dtick=1)
        show_fig(fig, key="debt_flows")
        st.caption("Quando i rimborsi superano i nuovi prestiti il debito scende.")
        st.markdown("##### Quanto costa il debito ogni anno")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in oneri],
                             name="Interessi", marker_color=PALETTE[1],
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Interessi</extra>"))
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in rimb],
                             name="Quota capitale", marker_color=ACCENT,
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Quota capitale</extra>"))
        style_fig(fig, 340, legend=True, y_title="milioni di €")
        fig.update_layout(barmode="stack", barcornerradius=0)
        fig.update_xaxes(dtick=1)
        show_fig(fig, key="debt_service")
        st.caption("Servizio del debito = interessi + quota capitale rimborsata: "
                   "l'esborso annuo complessivo per il debito.")
        with st.expander("Perché i rimborsi qui sono più bassi della missione 50 del rendiconto?"):
            st.markdown(
                "Qui i rimborsi sono la quota capitale di **mutui e prestiti "
                "obbligazionari**. Nel rendiconto la missione 50 è più alta (circa 20 "
                "mln/anno in più) perché comprende anche il **rimborso delle "
                "anticipazioni di liquidità** (D.L. 35/2013 e D.L. 34/2020), che per "
                "legge non sono indebitamento (art. 204 TUEL). Identità verificata al "
                "centesimo per il 2023-2025: rimborsi = pagamenti della missione 50 "
                "programma 02 − rimborso delle anticipazioni di liquidità.")
    with t3:
        sy = q("siope_years")
        if not sy:
            st.info("Dati SIOPE non caricati.")
        else:
            year = sy[-1]
            ind = {}
            for r in q("siope_indicators", year):
                ind.setdefault(r["indicator"], {})[r["comune"]] = r["value"]
            st.markdown(f"##### Rimborso prestiti sulle entrate correnti, {year}")
            st.caption("Quota capitale rimborsata (compresi i rimborsi delle "
                       "anticipazioni di liquidità) in rapporto alle entrate correnti "
                       "incassate. Dati di cassa SIOPE.")
            show_fig(ranking_fig(ind.get("rimborso_su_correnti", {}), fmt_pct, x_title="%"),
                     key="debt_cmp_rimb")
            st.markdown(f"##### Interessi pagati per abitante, {year}")
            show_fig(ranking_fig(ind.get("interessi_ab", {}),
                                 lambda v: f"{fmt_num(v)} €", x_title="€ per abitante"),
                     key="debt_cmp_int")
            source_note(f"SIOPE {year}; residenti ISTAT (anagrafica SIOPE).")

    with st.expander("Tutti i dati e le fonti"):
        table = {"Misura": [DEBITO_MEASURES[m][0] for m in DEBITO_MEASURES]}
        for y in years:
            table[str(y)] = [
                (fmt_eur(by[y].get(m)) if DEBITO_MEASURES[m][1] == "EUR"
                 else f"{fmt_num(by[y].get(m), 2)} €" if DEBITO_MEASURES[m][1] == "EUR_AB"
                 else fmt_num(by[y].get(m))) if by[y].get(m) is not None else "–"
                for m in DEBITO_MEASURES]
        st.dataframe(pd.DataFrame(table), hide_index=True)
        download_csv(rows, "debito_comune_torino.csv")
        for y in years:
            st.markdown(f"- **{y}** — {src[y]}")
    source_note("Relazioni del Collegio dei revisori dei conti sui rendiconti del "
                f"Comune di Torino, {first}-{latest} (tabelle sull'indebitamento).")
