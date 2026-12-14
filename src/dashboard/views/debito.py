"""Debito page: the Comune's debt stock, flows and cost."""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.common import (
    accent,
    download_csv,
    fmt_compact,
    fmt_delta_pct,
    fmt_eur,
    fmt_num,
    fmt_pct,
    page_header,
    palette,
    q,
    ranking_fig,
    show_fig,
    source_note,
    style_fig,
    surface,
)
from src.normalization.debito import DEBITO_MEASURES


def page() -> None:
    page_header(
        "Debito del Comune",
        "Quanto deve il Comune di Torino, quanto rimborsa ogni anno e quanto paga di "
        "interessi. «Il debito» si può contare in più modi: sotto trovi le tre cifre "
        "che circolano, cosa comprende ciascuna e quando usarla.")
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
    m1.metric(f"Mutui e obbligazioni, {latest}", fmt_compact(d_now), border=True,
              help="Il debito del Comune in senso stretto (art. 204 TUEL): mutui e "
                   "prestiti obbligazionari ancora da rimborsare. Le altre misure del "
                   "debito sono spiegate subito sotto.")
    m2.metric(f"Variazione dal {first}",
              fmt_compact(d_now - d_first) if d_now is not None and d_first else "–",
              fmt_delta_pct(d_now, d_first), delta_color="inverse", border=True,
              help="Un calo del debito è positivo per i conti del Comune.")
    pc = by[latest].get("debito_pro_capite")
    m3.metric("Per abitante", f"{fmt_num(pc)} €" if pc is not None else "–",
              border=True, help="Debito a fine anno diviso i residenti al 31/12.")
    on = by[latest].get("oneri_finanziari")
    m4.metric(f"Interessi pagati nel {latest}", fmt_compact(on), border=True,
              help="Oneri finanziari: interessi passivi su mutui e prestiti.")

    perimetri = q("debito_perimetri")
    _perimetri_section(perimetri)

    t1, t2, t3 = st.tabs([":material/trending_down: Debito residuo",
                          ":material/swap_vert: Prestiti e rimborsi",
                          ":material/compare_arrows: Confronto con le grandi città"])
    with t1:
        stock = [(y, by[y].get("debito_fine_anno")) for y in years
                 if by[y].get("debito_fine_anno") is not None]
        fig = go.Figure(go.Bar(
            x=[y for y, _ in stock], y=[v / 1e6 for _, v in stock], marker_color=accent(),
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
            st.markdown("##### Mutui e obbligazioni per abitante")
            fig = go.Figure(go.Bar(
                x=[y for y, _ in pcs], y=[float(v) for _, v in pcs], marker_color=accent(),
                hovertemplate="<b>%{x}</b><br>%{y:,.0f} € per abitante<extra></extra>"))
            style_fig(fig, 260, y_title="€ per abitante")
            fig.update_xaxes(dtick=1)
            show_fig(fig, key="debt_pc")
        _perimetri_trend(perimetri)
    with t2:
        nuovi, rimb, oneri = col("nuovi_prestiti"), col("prestiti_rimborsati"), col("oneri_finanziari")
        st.markdown("##### Nuovi prestiti e rimborsi")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in nuovi],
                             name="Nuovi prestiti", marker_color=palette()[1],
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Nuovi prestiti</extra>"))
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in rimb],
                             name="Rimborsi (quota capitale)", marker_color=accent(),
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Rimborsi</extra>"))
        style_fig(fig, 340, legend=True, y_title="milioni di €")
        fig.update_layout(barmode="group", bargroupgap=0.08)
        fig.update_xaxes(dtick=1)
        show_fig(fig, key="debt_flows")
        st.caption("Quando i rimborsi superano i nuovi prestiti il debito scende.")
        st.markdown("##### Quanto costa il debito ogni anno")
        fig = go.Figure()
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in oneri],
                             name="Interessi", marker_color=palette()[1],
                             hovertemplate="%{x}: %{y:,.1f} mln €<extra>Interessi</extra>"))
        fig.add_trace(go.Bar(x=years, y=[v / 1e6 if v is not None else None for v in rimb],
                             name="Quota capitale", marker_color=accent(),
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


# -- three ways of counting "the debt" ------------------------------------------------
# Each perimeter contains the previous one; the order and colours are fixed.
PERIMETRI = {
    "indebitamento_comune": (
        "Mutui e obbligazioni del Comune",
        "Il debito in senso stretto (art. 204 TUEL): prestiti di banche, Cassa depositi "
        "e prestiti e obbligazionisti. È la cifra su cui si calcolano i limiti di legge "
        "all'indebitamento e su cui il Comune paga gli interessi."),
    "debiti_finanziamento_comune": (
        "Debiti finanziari del Comune",
        "Aggiunge le **anticipazioni di liquidità** avute dallo Stato (D.L. 35/2013 e "
        "successivi) per pagare i fornitori arretrati. Per legge non sono "
        "indebitamento, ma sono soldi da restituire a rate, con gli interessi."),
    "debiti_finanziamento_gruppo": (
        "Debiti finanziari del Gruppo",
        "Il Comune più le società e gli enti del perimetro di consolidamento, al netto "
        "dei prestiti interni al gruppo. Misura il debito dell'intero «sistema Torino», "
        "non quello che pesa sul bilancio del Comune."),
}
SEGMENTI = [  # stacked composition: (label, how to compute it from the measures)
    ("Mutui e obbligazioni del Comune", "indebitamento_comune"),
    ("Anticipazioni di liquidità", "anticipazioni_liquidita"),
    ("Debiti finanziari delle partecipate", None),  # Gruppo - Comune
]


def _by_year(perimetri: list[dict]) -> dict[int, dict[str, dict]]:
    out: dict[int, dict[str, dict]] = {}
    for r in perimetri:
        out.setdefault(int(r["year"]), {})[r["misura"]] = r
    return out


def _src(r: dict) -> str:
    page = f", pag. {r['source_page']}" if r.get("source_page") else ""
    return f"{r['source']}{page}"


def _perimetri_section(perimetri: list[dict]) -> None:
    by = _by_year(perimetri)
    full = [y for y, m in by.items() if all(k in m for k in PERIMETRI)
            and "anticipazioni_liquidita" in m]
    if not full:
        return
    y = max(full)
    m = by[y]
    val = {k: float(m[k]["value"]) for k in m}

    st.subheader("Quale debito? Tre cifre, tre perimetri")
    st.markdown(
        f"Al 31 dicembre {y} il debito di Torino si può misurare in tre modi, tutti "
        "corretti ma per domande diverse. Ogni cifra **contiene la precedente**: "
        "cambia quello che si mette dentro, non il modo di contare.")
    cols = st.columns(3)
    for col, (key, (label, text)) in zip(cols, PERIMETRI.items()):
        with col.container(border=True, height="stretch"):
            st.markdown(f"<div style='font-size:.95rem;opacity:.75'>{label}</div>"
                        f"<div style='font-size:2rem;font-weight:650;line-height:1.25'>"
                        f"{fmt_compact(val[key])}</div>", unsafe_allow_html=True)
            st.markdown(text)
            st.caption(f":material/description: {_src(m[key])}")

    # How one figure becomes the next: stacked composition, one bar per perimeter.
    comune_fin = val["debiti_finanziamento_comune"]
    seg_vals = {
        "Mutui e obbligazioni del Comune": val["indebitamento_comune"],
        "Anticipazioni di liquidità": val["anticipazioni_liquidita"],
        "Debiti finanziari delle partecipate": val["debiti_finanziamento_gruppo"] - comune_fin,
    }
    # Residual between the two Comune sources (revisori vs stato patrimoniale).
    residuo = comune_fin - val["anticipazioni_liquidita"] - val["indebitamento_comune"]
    rows = [label for label, _ in PERIMETRI.values()]
    included = {rows[0]: 1, rows[1]: 2, rows[2]: 3}  # segments shown in each bar
    fig = go.Figure()
    colors = [accent(), palette()[1], palette()[2]]
    for i, (seg, _) in enumerate(SEGMENTI):
        xs = [seg_vals[seg] / 1e9 if included[r] > i else None for r in rows]
        fig.add_trace(go.Bar(
            y=rows, x=xs, orientation="h", name=seg, marker_color=colors[i],
            customdata=[fmt_compact(seg_vals[seg])] * 3,
            hovertemplate=f"<b>{seg}</b><br>%{{customdata}}<extra></extra>"))
    totals = [val[k] for k in PERIMETRI]
    for r, t in zip(rows, totals):
        fig.add_annotation(x=t / 1e9, y=r, text=f"<b>{fmt_compact(t)}</b>",
                           showarrow=False, xanchor="left", xshift=8)
    style_fig(fig, 250, legend=True, x_title="miliardi di €")
    fig.update_layout(barmode="stack", barcornerradius=0, bargap=0.38,
                      legend_traceorder="normal")
    fig.update_yaxes(autorange="reversed")
    fig.update_xaxes(range=[0, max(totals) / 1e9 * 1.18], tickformat=",.1f")
    st.markdown(f"##### Da una cifra all'altra, {y}")
    show_fig(fig, key="debt_perimetri")

    tot_c, tot_g = m.get("debiti_totali_comune"), m.get("debiti_totali_gruppo")
    if tot_c and tot_g:
        st.caption(
            "Contando anche i debiti che non sono prestiti (fatture dei fornitori, "
            "trasferimenti e contributi dovuti, tributi e contributi previdenziali da "
            f"versare) si arriva a {fmt_compact(tot_c['value'])} per il Comune e "
            f"{fmt_compact(tot_g['value'])} per il Gruppo: è il totale «D) Debiti» dello "
            "stato patrimoniale, ma non è debito nel senso usuale.")

    with st.expander("Quale cifra usare, e i dati esatti"):
        st.markdown(
            "| Se la domanda è… | usa |\n|---|---|\n"
            "| Il Comune rispetta i limiti di legge? Quanto gli costa in interessi? "
            f"| {rows[0]} |\n"
            "| Quanto deve restituire il Comune a chi gli ha prestato denaro? "
            f"| {rows[1]} |\n"
            "| Quanto è indebitato il sistema Comune + partecipate? "
            f"| {rows[2]} |")
        table = pd.DataFrame([
            {"Misura": label, "Valore (€)": fmt_eur(val[k]), "Fonte": _src(m[k])}
            for k, (label, _) in PERIMETRI.items()]
            + [{"Misura": "di cui anticipazioni di liquidità",
                "Valore (€)": fmt_eur(val["anticipazioni_liquidita"]),
                "Fonte": _src(m["anticipazioni_liquidita"]) + " — voce «Debiti da "
                "finanziamento v/ altre amministrazioni pubbliche»"}]
            + [{"Misura": f"Totale debiti, {'Comune' if k.endswith('comune') else 'Gruppo'}",
                "Valore (€)": fmt_eur(m[k]["value"]), "Fonte": _src(m[k])}
               for k in ("debiti_totali_comune", "debiti_totali_gruppo") if k in m])
        st.dataframe(table, hide_index=True)
        st.markdown(
            f"- Mutui e obbligazioni: la relazione dei revisori e lo stato patrimoniale "
            f"differiscono di {fmt_eur(abs(residuo))}"
            f" ({'più' if residuo >= 0 else 'meno'} nello stato patrimoniale): "
            "nel grafico la differenza, trascurabile, non è rappresentata.\n"
            "- Le anticipazioni di liquidità coincidono al centesimo con il «fondo "
            "anticipazione di liquidità» accantonato nel risultato di amministrazione "
            "(verificato sui rendiconti 2024 e 2025).\n"
            "- «Debiti finanziari delle partecipate» = debiti da finanziamento del Gruppo "
            "meno quelli del Comune: i debiti delle società e degli enti consolidati verso "
            "terzi, nella quota consolidata.")
        download_csv(perimetri, "debito_perimetri_torino.csv", key="dl_perimetri")


def _perimetri_trend(perimetri: list[dict]) -> None:
    by = _by_year(perimetri)
    series = {k: [(y, float(by[y][k]["value"])) for y in sorted(by) if k in by[y]]
              for k in PERIMETRI}
    if sum(1 for s in series.values() if len(s) > 1) < 2:
        return
    st.markdown("##### Le tre misure nel tempo")
    fig = go.Figure()
    colors = [accent(), palette()[1], palette()[2]]
    for (k, (label, _)), c in zip(PERIMETRI.items(), colors):
        pts = series[k]
        fig.add_trace(go.Scatter(
            x=[y for y, _ in pts], y=[v / 1e9 for _, v in pts], name=label,
            mode="lines+markers", line=dict(color=c, width=2),
            marker=dict(size=8, color=c, line=dict(width=2, color=surface())),
            customdata=[fmt_compact(v) for _, v in pts],
            hovertemplate=f"<b>{label}</b><br>%{{x}}: %{{customdata}}<extra></extra>"))
    style_fig(fig, 320, legend=True, y_title="miliardi di €")
    fig.update_yaxes(rangemode="tozero", tickformat=",.1f")
    fig.update_xaxes(dtick=1)
    show_fig(fig, key="debt_perimetri_trend")
    g = series["debiti_finanziamento_gruppo"]
    if g:
        st.caption(f"Il Gruppo parte dal {g[0][0]}: è il primo bilancio consolidato "
                   "caricato in bilanciaTo.")
