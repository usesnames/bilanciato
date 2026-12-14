"""Comparison pages: Torino vs the other large Italian cities.

* ``page_citta``       — SIOPE cash indicators (12 comuni ≥ 250k residents)
* ``page_opencivitas`` — spesa storica vs spesa standard and service levels
* ``page_irpef``       — taxpayers' incomes and the addizionale comunale
"""

from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.dashboard.common import (
    GRID,
    accent,
    city_label,
    context,
    download_csv,
    fmt_compact,
    fmt_indicator,
    fmt_num,
    fmt_pct,
    ordinal_f,
    page_header,
    q,
    rank_of,
    ranking_fig,
    show_fig,
    source_note,
    strip_fig,
    style_fig,
    surface,
)
from src.database.queries import SIOPE_INDICATORS
from src.normalization.irpef import CLASSI, CONTRIBUENTI
from src.normalization.opencivitas import FUNZIONI_LABEL

_IND = {i["key"]: i for i in SIOPE_INDICATORS}
GROUPS = {
    "Spesa": ["spesa_ab", "corrente_ab", "personale_ab", "beni_servizi_ab",
              "investimenti_ab", "quota_investimenti"],
    "Entrate": ["entrate_ab", "tributi_ab", "trasferimenti_ab",
                "extratributarie_ab", "autonomia"],
    "Debito": ["interessi_ab", "rimborso_su_correnti"],
}


def _by_indicator(rows: list[dict]) -> dict[str, dict[str, float]]:
    out: dict[str, dict[str, float]] = {}
    for r in rows:
        out.setdefault(r["indicator"], {})[r["comune"]] = r["value"]
    return out


# -- SIOPE ----------------------------------------------------------------------
def page_citta() -> None:
    page_header(
        "Torino e le grandi città",
        "Come spende e incassa Torino rispetto agli altri comuni italiani con più di "
        "250 mila abitanti. Dati di cassa SIOPE: i pagamenti e gli incassi "
        "registrati dalla tesoreria, uguali per tutti i comuni.")
    years = q("siope_years")
    if not years:
        st.info("Dati SIOPE non caricati (`python -m src.etl.load_siope`).")
        return
    year = st.segmented_control("Anno", years[::-1], default=years[-1], required=True,
                                key="siope_year")
    rows = q("siope_indicators", year)
    by = _by_indicator(rows)
    n = len({r["comune"] for r in rows})

    st.subheader(f"Torino rispetto alle altre {n - 1} città, {year}")
    st.caption("Ogni punto è una città; il punto blu è Torino, la tacca grigia è la "
               "mediana delle altre. Passa il mouse sui punti per i valori. "
               "La posizione («ª su 12») va dal valore più alto al più basso.")
    tabs = st.tabs(list(GROUPS))
    for tab, (_group, keys) in zip(tabs, GROUPS.items(), strict=False):
        with tab:
            strip = [{"label": _IND[k]["label"], "values": by.get(k, {}),
                      "fmt": (lambda u: (lambda v: fmt_indicator(v, u)))(_IND[k]["unit"]),
                      "ticksuffix": "%" if _IND[k]["unit"] == "PCT" else " €"}
                     for k in keys]
            show_fig(strip_fig(strip), key=f"strip_{_group}_{year}")
            with st.expander("Come sono calcolati"):
                for k in keys:
                    st.markdown(f"**{_IND[k]['label']}** — {_IND[k]['help']}")

    st.subheader("Esplora un indicatore")
    keys = [i["key"] for i in SIOPE_INDICATORS]
    pick = st.selectbox("Indicatore", keys, index=keys.index("rimborso_su_correnti"),
                        format_func=lambda k: _IND[k]["label"], key="siope_pick")
    ind = _IND[pick]
    vals = by.get(pick, {})
    st.markdown(ind["help"])
    show_fig(ranking_fig(vals, lambda v: fmt_indicator(v, ind["unit"]),
                         x_title="€ per abitante" if ind["unit"] == "EUR_AB" else "%"),
             key=f"rank_{pick}_{year}")
    rk = rank_of(vals)
    if rk:
        st.caption(f"Torino è {ordinal_f(rk)} su {len(vals)} città per questo indicatore.")
    with st.expander("Tabella e fonti"):
        sel = [r for r in rows if r["indicator"] == pick]
        df = pd.DataFrame([{
            "Città": city_label(r["comune"]), "Valore": r["value"],
            "Numeratore (€)": r["numerator"],
            "Denominatore": r["denominator"], "Residenti": r["popolazione"]}
            for r in sorted(sel, key=lambda r: -(r["value"] or 0))])
        st.dataframe(df, hide_index=True, column_config={
            "Valore": st.column_config.NumberColumn(format="%.2f"),
            "Numeratore (€)": st.column_config.NumberColumn(format="localized"),
            "Denominatore": st.column_config.NumberColumn(
                format="localized", help="Euro, oppure residenti per gli indicatori "
                                         "«per abitante»."),
            "Residenti": st.column_config.NumberColumn(format="localized")})
        download_csv(sel, f"siope_{pick}_{year}.csv")
    source_note(
        f"{rows[0]['source'] if rows else 'SIOPE'}; residenti: anagrafica enti SIOPE "
        "(ISTAT, 31/12/2023), uguale per tutte le città. Verifica: per Torino i "
        "totali SIOPE coincidono al centesimo con incassi e pagamenti del "
        "rendiconto 2024 e 2025.")


# -- OpenCivitas ------------------------------------------------------------------
def _oc_table(rows: list[dict]) -> dict[tuple[str, str], dict[str, float]]:
    """{(comune, funzione): {indicatore: value}}."""
    out: dict[tuple[str, str], dict[str, float]] = {}
    for r in rows:
        out.setdefault((r["comune"], r["funzione"]), {})[r["indicatore"]] = r["value"]
    return out


def _signed_pct(v) -> str:
    return "–" if v is None else ("+" if v > 0 else "") + fmt_pct(v)


def page_opencivitas() -> None:
    page_header(
        "Spesa standard",
        "Quanto spende Torino rispetto a quanto <b>dovrebbe</b> spendere un comune con "
        "le sue caratteristiche (la <i>spesa standard</i> stimata dal Ministero "
        "dell'Economia), e quanti servizi offre rispetto ai comuni di dimensione "
        "simile. Fonte: OpenCivitas (SOSE / MEF).")
    years = q("opencivitas_years")
    if not years:
        st.info("Dati OpenCivitas non caricati (`python -m src.etl.load_opencivitas`).")
        return
    year = st.segmented_control("Anno", years[::-1], default=years[-1], required=True,
                                key="oc_year")
    rows = q("opencivitas", year=year)
    t = _oc_table(rows)
    to = t.get(("TORINO", "TOT"), {})
    stor, std = to.get("SPESA_STORICA"), to.get("FST_RIPROPORZIONATO_BI")
    stor_ab, std_ab = to.get("SPESA_STORICA_PROAB"), to.get("FST_RIPROPORZIONATO_BI_PROAB")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Spesa effettiva", fmt_compact(stor), border=True,
              help="Spesa storica per le funzioni fondamentali (amministrazione, "
                   "polizia locale, istruzione, rifiuti, viabilità e territorio, "
                   "sociale e nidi).")
    m2.metric("Spesa standard", fmt_compact(std), border=True,
              help="Il fabbisogno stimato per un comune con le caratteristiche di "
                   "Torino (popolazione, territorio, contesto socio-economico).")
    if stor is not None and std:
        m3.metric("Differenza", fmt_compact(stor - std),
                  f"{fmt_num(stor_ab - std_ab)} € per abitante", delta_color="off",
                  border=True, help="Spesa effettiva meno spesa standard.")
    m4.metric("Livello dei servizi", _signed_pct(to.get("DIFF_OUT_PERC")), border=True,
              help="Quantità di servizi offerti rispetto alla media dei comuni della "
                   "stessa fascia di popolazione (0% = in media).")

    st.subheader(f"Funzione per funzione, Torino {year}")
    st.caption("Euro per abitante: il pallino blu è quanto Torino ha speso, il cerchio "
               "vuoto la spesa standard. A destra il livello dei servizi rispetto alla "
               "media della fascia.")
    funcs = [f for f in FUNZIONI_LABEL if f != "TOT" and ("TORINO", f) in t]
    funcs.sort(key=lambda f: -(t[("TORINO", f)].get("SPESA_STORICA_PROAB") or 0))
    labels = [FUNZIONI_LABEL[f] for f in funcs]
    s_ab = [t[("TORINO", f)].get("SPESA_STORICA_PROAB") for f in funcs]
    f_ab = [t[("TORINO", f)].get("FST_RIPROPORZIONATO_BI_PROAB") for f in funcs]
    serv = [t[("TORINO", f)].get("DIFF_OUT_PERC") for f in funcs]
    fig = go.Figure()
    for lab, a, b in zip(labels, s_ab, f_ab, strict=False):
        fig.add_trace(go.Scatter(x=[a, b], y=[lab, lab], mode="lines",
                                 line=dict(color=GRID.replace("0.16", "0.5"), width=3),
                                 hoverinfo="skip", showlegend=False))
    fig.add_trace(go.Scatter(
        x=f_ab, y=labels, mode="markers", name="Spesa standard",
        marker=dict(size=13, color=surface(), line=dict(width=2.5, color=context())),
        hovertemplate="%{y}<br>Spesa standard: %{x:,.0f} € per abitante<extra></extra>"))
    fig.add_trace(go.Scatter(
        x=s_ab, y=labels, mode="markers", name="Spesa effettiva",
        marker=dict(size=13, color=accent(), line=dict(width=2, color=surface())),
        hovertemplate="%{y}<br>Spesa effettiva: %{x:,.0f} € per abitante<extra></extra>"))
    style_fig(fig, 60 * len(funcs) + 70, legend=True, x_title="€ per abitante")
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=True, gridcolor=GRID)
    c1, c2 = st.columns([3, 1])
    with c1:
        show_fig(fig, key=f"oc_dumbbell_{year}")
    with c2:
        st.markdown("**Livello dei servizi**")
        for lab, v in zip(labels, serv, strict=False):
            if v is None:
                st.markdown(f"{lab}: –")
                continue
            arrow = ":material/arrow_upward:" if v > 0 else ":material/arrow_downward:"
            st.markdown(f"{arrow} **{_signed_pct(v)}** · {lab}")
        st.caption("Amministrazione generale non ha un livello proprio: OpenCivitas "
                   "le attribuisce quello complessivo.")
    st.caption("Le spese standard per funzione non sommano esattamente al totale: "
               "OpenCivitas riproporziona il totale separatamente.")

    st.subheader(f"Spesa e servizi nelle grandi città, {year}")
    st.caption("A destra chi spende più della propria spesa standard, in alto chi "
               "offre più servizi della media. Palermo e Catania non sono coperte "
               "(OpenCivitas esclude le regioni a statuto speciale).")
    pts = []
    for (cm, f), d in t.items():
        if f != "TOT" or not d.get("FST_RIPROPORZIONATO_BI"):
            continue
        gap = (d["SPESA_STORICA"] / d["FST_RIPROPORZIONATO_BI"] - 1) * 100
        pts.append((cm, gap, d.get("DIFF_OUT_PERC")))
    fig2 = go.Figure()
    fig2.add_hline(y=0, line_width=1, line_color="rgba(120,120,120,0.7)")
    fig2.add_vline(x=0, line_width=1, line_color="rgba(120,120,120,0.7)")
    for focus in (False, True):
        sel = [p for p in pts if (p[0] == "TORINO") == focus]
        fig2.add_trace(go.Scatter(
            x=[p[1] for p in sel], y=[p[2] for p in sel], mode="markers+text",
            text=[city_label(p[0]) for p in sel], textposition="top center",
            marker=dict(size=15 if focus else 11, color=accent() if focus else context(),
                        line=dict(width=2, color=surface())),
            customdata=[city_label(p[0]) for p in sel],
            hovertemplate="<b>%{customdata}</b><br>Spesa vs standard: %{x:+.1f}%"
                          "<br>Servizi vs media: %{y:+.1f}%<extra></extra>"))
    style_fig(fig2, 460, x_title="Spesa effettiva rispetto alla standard (%)",
              y_title="Servizi rispetto alla media della fascia (%)")
    fig2.update_xaxes(showgrid=True, gridcolor=GRID, ticksuffix="%")
    fig2.update_yaxes(ticksuffix="%")
    show_fig(fig2, key=f"oc_scatter_{year}")

    with st.expander("Tabella e fonti"):
        df = pd.DataFrame([{
            "Città": city_label(cm), "Funzione": FUNZIONI_LABEL.get(f, f),
            "Spesa effettiva (€)": d.get("SPESA_STORICA"),
            "Spesa standard (€)": d.get("FST_RIPROPORZIONATO_BI"),
            "Effettiva per ab. (€)": d.get("SPESA_STORICA_PROAB"),
            "Standard per ab. (€)": d.get("FST_RIPROPORZIONATO_BI_PROAB"),
            "Servizi vs media (%)": d.get("DIFF_OUT_PERC")}
            for (cm, f), d in sorted(t.items())])
        st.dataframe(df, hide_index=True, column_config={
            c: st.column_config.NumberColumn(format="localized")
            for c in df.columns if c not in ("Città", "Funzione")})
        download_csv(rows, f"opencivitas_{year}.csv")
    files = sorted({r["source"] for r in rows})
    source_note(f"OpenCivitas (opencivitas.it, SOSE/MEF), questionari dei fabbisogni "
                f"standard {year}: {', '.join(files[:2])}{' …' if len(files) > 2 else ''}.")


# -- IRPEF -------------------------------------------------------------------------
def _irpef_get(rows, comune, var, field="ammontare"):
    for r in rows:
        if r["comune"] == comune and r["variabile"] == var:
            return r[field]
    return None


def page_irpef() -> None:
    page_header(
        "Redditi e IRPEF",
        "I redditi dichiarati dai contribuenti residenti a Torino e quanto rende "
        "l'addizionale comunale IRPEF, confrontati con le altre grandi città. Fonte: "
        "Ministero dell'Economia, Dipartimento delle Finanze.")
    years = q("irpef_years")
    if not years:
        st.info("Dati IRPEF non caricati (`python -m src.etl.load_irpef`).")
        return
    year = st.segmented_control("Anno d'imposta", years[::-1], default=years[-1],
                                required=True, key="irpef_year")
    rows = q("irpef", year=year)
    contr = _irpef_get(rows, "TORINO", CONTRIBUENTI, "frequenza")
    imp_a = _irpef_get(rows, "TORINO", "Reddito imponibile")
    imp_f = _irpef_get(rows, "TORINO", "Reddito imponibile", "frequenza")
    add_a = _irpef_get(rows, "TORINO", "Addizionale comunale dovuta")
    add_f = _irpef_get(rows, "TORINO", "Addizionale comunale dovuta", "frequenza")
    net = _irpef_get(rows, "TORINO", "Imposta netta")

    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Contribuenti", fmt_num(contr), border=True,
              help="Persone che hanno presentato la dichiarazione dei redditi.")
    m2.metric("Reddito imponibile medio",
              f"{fmt_num(imp_a / imp_f) if imp_a and imp_f else '–'} €", border=True,
              help="Reddito imponibile totale diviso il numero di chi lo dichiara.")
    m3.metric("IRPEF netta totale", fmt_compact(net), border=True,
              help="Imposta netta dovuta dai contribuenti torinesi (va allo Stato).")
    m4.metric("Addizionale comunale", fmt_compact(add_a), border=True,
              help=f"Dovuta da {fmt_num(add_f)} contribuenti, in media "
                   f"{fmt_num(add_a / add_f) if add_a and add_f else '–'} € a testa. "
                   "È l'unica parte dell'IRPEF che va al Comune.")

    st.subheader(f"Come si distribuiscono i redditi a Torino, {year}")
    st.caption("Per ogni fascia di reddito complessivo: la quota di contribuenti e la "
               "quota del reddito totale che dichiarano.")
    fr = [(_irpef_get(rows, "TORINO", k, "frequenza") or 0) for k, _ in CLASSI]
    am = [max(_irpef_get(rows, "TORINO", k) or 0, 0) for k, _ in CLASSI]
    tf, ta = sum(fr) or 1, sum(am) or 1
    labs = [lab for _, lab in CLASSI]
    fig = go.Figure()
    fig.add_trace(go.Bar(x=labs, y=[f / tf * 100 for f in fr], name="Contribuenti",
                         marker_color=context(),
                         hovertemplate="%{x}<br>%{y:.1f}% dei contribuenti<extra></extra>"))
    fig.add_trace(go.Bar(x=labs, y=[a / ta * 100 for a in am], name="Reddito dichiarato",
                         marker_color=accent(),
                         hovertemplate="%{x}<br>%{y:.1f}% del reddito<extra></extra>"))
    style_fig(fig, 360, legend=True, y_title="% del totale")
    fig.update_layout(barmode="group", bargroupgap=0.08)
    fig.update_yaxes(ticksuffix="%")
    show_fig(fig, key=f"irpef_classi_{year}")
    top = (fr[-1] + fr[-2]) / tf * 100
    top_inc = (am[-1] + am[-2]) / ta * 100
    st.caption(f"Chi dichiara più di 75 mila € è il {fmt_pct(top)} dei contribuenti e "
               f"dichiara il {fmt_pct(top_inc)} del reddito totale.")

    c1, c2 = st.columns(2)
    allrows = q("irpef", comune="TORINO")
    ys = sorted({r["year"] for r in allrows})

    def serie(var, field="ammontare"):
        return [_irpef_get([r for r in allrows if r["year"] == y], "TORINO", var, field)
                for y in ys]

    with c1:
        st.markdown("##### Reddito imponibile medio")
        a, f = serie("Reddito imponibile"), serie("Reddito imponibile", "frequenza")
        vals = [x / y if x and y else None for x, y in zip(a, f, strict=False)]
        fg = go.Figure(go.Bar(x=ys, y=vals, marker_color=accent(),
                              hovertemplate="%{x}: %{y:,.0f} €<extra></extra>"))
        style_fig(fg, 260, y_title="€ per contribuente")
        fg.update_xaxes(dtick=1)
        show_fig(fg, key="irpef_trend_imp")
    with c2:
        st.markdown("##### Addizionale comunale dovuta")
        v = serie("Addizionale comunale dovuta")
        fg = go.Figure(go.Bar(x=ys, y=[x / 1e6 if x else None for x in v],
                              marker_color=accent(),
                              hovertemplate="%{x}: %{y:,.1f} mln €<extra></extra>"))
        style_fig(fg, 260, y_title="milioni di €")
        fg.update_xaxes(dtick=1)
        show_fig(fg, key="irpef_trend_add")

    st.subheader(f"Confronto con le grandi città, {year}")
    metrics = {
        "imp_medio": ("Reddito imponibile medio per contribuente", "€"),
        "add_medio": ("Addizionale comunale media per contribuente che la paga", "€"),
        "add_quota": ("Addizionale comunale sul reddito imponibile", "%"),
    }
    pick = st.selectbox("Indicatore", list(metrics), format_func=lambda k: metrics[k][0],
                        key="irpef_pick")
    vals: dict[str, float] = {}
    for cm in sorted({r["comune"] for r in rows}):
        ia, ifr = (_irpef_get(rows, cm, "Reddito imponibile"),
                   _irpef_get(rows, cm, "Reddito imponibile", "frequenza"))
        aa, af = (_irpef_get(rows, cm, "Addizionale comunale dovuta"),
                  _irpef_get(rows, cm, "Addizionale comunale dovuta", "frequenza"))
        v = {"imp_medio": ia / ifr if ia and ifr else None,
             "add_medio": aa / af if aa and af else None,
             "add_quota": aa / ia * 100 if aa and ia else None}[pick]
        vals[cm] = v
    unit = metrics[pick][1]
    fmt = (lambda x: f"{fmt_num(x)} €") if unit == "€" else (lambda x: fmt_pct(x, 2))
    show_fig(ranking_fig(vals, fmt, x_title=unit), key=f"irpef_rank_{pick}_{year}")
    if pick != "imp_medio":
        st.caption("L'addizionale dipende dall'aliquota e dalla soglia di esenzione "
                   "decise da ciascun comune (es. Firenze esenta i redditi più bassi).")
    with st.expander("Tabella e fonti"):
        df = pd.DataFrame(rows)
        st.dataframe(df[["comune", "variabile", "frequenza", "ammontare"]],
                     hide_index=True, height=360, column_config={
                         "frequenza": st.column_config.NumberColumn(
                             "Contribuenti", format="localized"),
                         "ammontare": st.column_config.NumberColumn(
                             "Ammontare (€)", format="localized")})
        download_csv(rows, f"irpef_{year}.csv")
    source_note(f"MEF – Dipartimento delle Finanze, «Redditi e principali variabili "
                f"IRPEF su base comunale», anno d'imposta {year} "
                f"({rows[0]['source'] if rows else ''}).")
