"""Spese and Entrate pages: the Comune's rendiconto della gestione.

One function serves both pages (``kind`` = "spesa" | "entrata"). The default
view answers the citizen's question directly — where did the money go in the
latest year — and the deeper material (trend, comparison, single capitoli)
sits in tabs, so the first screen stays simple.
"""

from __future__ import annotations

import re
import textwrap

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import streamlit as st

from src.dashboard import glossary
from src.dashboard.common import (
    accent,
    context,
    download_csv,
    esc,
    fmt_compact,
    fmt_delta_pct,
    fmt_eur,
    fmt_num,
    fmt_pct,
    hbar,
    page_header,
    palette,
    q,
    show_fig,
    source_note,
    style_fig,
    surface,
)

MEASURES = {
    "spesa": {"pagamenti_totali": "Pagato (cassa)",
              "impegni": "Impegnato (competenza)",
              "previsioni": "Previsto"},
    "entrata": {"riscossioni_totali": "Incassato (cassa)",
                "accertamenti": "Accertato (competenza)",
                "previsioni": "Previsto"},
}
MEASURE_HELP = {
    "pagamenti_totali": "Denaro effettivamente uscito nell'anno, per spese dell'anno "
                        "o di anni precedenti.",
    "impegni": "Spese giuridicamente decise nell'anno (contratti, obbligazioni), "
               "anche se non ancora pagate.",
    "riscossioni_totali": "Denaro effettivamente incassato nell'anno, anche per "
                          "crediti di anni precedenti.",
    "accertamenti": "Entrate di cui è sorto il diritto a riscuotere nell'anno, anche "
                    "se non ancora incassate.",
    "previsioni": "Stanziamento definitivo: quanto il bilancio autorizzava.",
}
# Voci that inflate the totals without being real spending/revenue:
# anticipazioni di tesoreria (spesa 60 / entrata 7) and partite di giro
# (spesa 99 / entrata 9). Excluded by default, switchable.
TECHNICAL = {"spesa": {"60", "99"}, "entrata": {"7", "9"}}
TOP_N = 7  # stacked composition: 7 named voci + "Altre" = the 8 palette slots


def _label(code, name) -> str:
    return f"{name} ({code})" if code else str(name)


def _desc(kind: str, code) -> str:
    entry = glossary.missione_desc(code) if kind == "spesa" else glossary.titolo_desc(code)
    return entry[0] if entry else ""


def _wrap(text: str, width: int = 60) -> str:
    return "<br>".join(textwrap.wrap(esc(text), width))


def technical_codes(kind: str) -> set[str]:
    return TECHNICAL[kind]


def page(kind: str) -> None:
    noun = "Spese" if kind == "spesa" else "Entrate"
    lvl = "missione" if kind == "spesa" else "titolo"
    years = q("rendiconto_years")
    if not years:
        st.info("Nessun rendiconto caricato.")
        return
    page_header(
        f"{noun} del Comune",
        ("Dove vanno i soldi del Comune di Torino, divisi per <b>missione</b> "
         "(le grandi funzioni: scuola, trasporti, sociale…)." if kind == "spesa" else
         "Da dove arrivano i soldi del Comune di Torino, divisi per <b>titolo</b> "
         "(tributi, trasferimenti, proventi…).")
        + " Dati del rendiconto della gestione: il solo Comune, senza le partecipate.")

    measures = MEASURES[kind]
    c1, c2, c3 = st.columns([1, 2.2, 1], vertical_alignment="bottom")
    year = c1.selectbox("Anno", sorted(years, reverse=True), key=f"{kind}_year")
    measure = c2.segmented_control(
        "Cosa misurare", list(measures), format_func=measures.get,
        default=list(measures)[0], required=True, key=f"{kind}_measure",
        help=" · ".join(f"**{measures[m]}**: {MEASURE_HELP[m]}" for m in measures))
    with c3.popover("Opzioni", icon=":material/tune:", width="stretch"):
        incl_tech = st.toggle(
            "Includi voci tecniche", key=f"{kind}_tech",
            help="Partite di giro e anticipazioni di tesoreria: soldi che entrano ed "
                 "escono dalla cassa senza essere vere entrate o spese (es. ritenute "
                 "versate allo Stato). Escluse per default.")
        per_capita = st.toggle("Euro per abitante", key=f"{kind}_pc",
                               help="Divide gli importi per i residenti al 31/12.")

    rows = q("rendiconto", kind=kind, measure=measure)
    tech = set() if incl_tech else technical_codes(kind)
    pop = {int(p["year"]): int(p["residenti"]) for p in q("popolazione", "TORINO")}

    def scale(v: float, y: int) -> float | None:
        if per_capita:
            return v / pop[y] if pop.get(y) else None
        return v / 1e6

    unit = "€ per abitante" if per_capita else "milioni di €"

    def tot(y: int) -> float:
        return sum(float(r["value"] or 0) for r in rows
                   if r["year"] == y and str(r["code"]) not in tech)

    total, prev = tot(year), (tot(year - 1) if year - 1 in years else None)
    tech_amount = sum(float(r["value"] or 0) for r in rows if r["year"] == year
                      and str(r["code"]) in technical_codes(kind))

    m1, m2, m3 = st.columns(3)
    m1.metric(f"{measures[measure]} · {year}", fmt_compact(total),
              fmt_delta_pct(total, prev), delta_color="off", border=True,
              help=f"Totale {'escluse' if tech else 'incluse'} le voci tecniche. "
                   + (f"Variazione rispetto al {year - 1}." if prev else ""))
    m2.metric("Per abitante", f"{fmt_num(total / pop[year]) if pop.get(year) else '–'} €",
              border=True,
              help=f"Residenti al 31/12/{year}: {fmt_num(pop.get(year))} (anagrafe "
                   "del Comune).")
    m3.metric("Voci tecniche " + ("incluse" if incl_tech else "escluse"),
              fmt_compact(tech_amount), border=True,
              help="Partite di giro e anticipazioni di tesoreria del "
                   f"{year}. Si includono da «Opzioni».")

    t1, t2, t3, t4 = st.tabs([
        f":material/bar_chart: Per {lvl}",
        ":material/show_chart: Andamento negli anni",
        ":material/compare_arrows: Confronto con altre città",
        ":material/account_tree: Dettaglio per capitolo"])
    with t1:
        _tab_ranking(kind, rows, year, measure, tech, total, scale, unit)
    with t2:
        _tab_trend(kind, rows, years, measure, tech, scale, unit)
    with t3:
        _tab_compare(kind, rows, year, measure, tech, per_capita, pop)
    with t4:
        if measure in ("previsioni", "impegni", "pagamenti_totali", "accertamenti",
                       "riscossioni_totali") and q("capitoli_years"):
            _render_capitoli_detail(kind, measure, measures[measure])
        else:
            st.info("Il dettaglio per capitolo non è disponibile per questa misura.")


def _tab_ranking(kind, rows, year, measure, tech, total, scale, unit) -> None:
    yr = [r for r in rows if r["year"] == year and str(r["code"]) not in tech
          and float(r["value"] or 0) != 0]
    if not yr:
        st.info("Nessun dato per l'anno scelto.")
        return
    yr.sort(key=lambda r: -float(r["value"]))
    st.subheader(f"{MEASURES[kind][measure]} nel {year}, per "
                 f"{'missione' if kind == 'spesa' else 'titolo'}")
    labels = [r["name"] for r in yr]
    vals = [scale(float(r["value"]), year) for r in yr]
    shares = [float(r["value"]) / total * 100 if total else 0 for r in yr]
    hover = [f"<b>{esc(r['name'])}</b><br>{fmt_eur(r['value'])} · {fmt_pct(s)} del "
             f"totale<br><span style='font-size:11px'>{_wrap(_desc(kind, r['code']))}"
             f"</span>" for r, s in zip(yr, shares, strict=False)]
    show_fig(hbar(labels, vals, text=[fmt_pct(s) for s in shares], hover=hover, labels_above=True,
                  x_title=unit), key=f"{kind}_rank")
    df = pd.DataFrame([{
        "Codice": r["code"], "Voce": r["name"], "Importo (€)": float(r["value"]),
        "Quota": round(s, 2), "Pagina PDF": r["source_page"]} for r, s in zip(yr, shares, strict=False)])
    with st.expander("Tabella e fonti"):
        st.dataframe(df, hide_index=True, column_config={
            "Importo (€)": st.column_config.NumberColumn(format="localized"),
            "Quota": st.column_config.NumberColumn(format="%.2f%%")})
        download_csv([r for r in rows if r["year"] == year],
                     f"rendiconto_{kind}_{measure}_{year}.csv")
    pages = sorted({int(r["source_page"]) for r in yr if r["source_page"]})
    source_note(f"{yr[0]['source_document']}"
                + (f", pag. {', '.join(map(str, pages))}." if pages else "."))


def _tab_trend(kind, rows, years, measure, tech, scale, unit) -> None:
    mode = st.segmented_control(
        "Vista", ["Totale", "Composizione"], default="Totale", required=True,
        key=f"{kind}_trend_mode", label_visibility="collapsed")
    data = [r for r in rows if str(r["code"]) not in tech]
    if mode == "Totale":
        names = {str(r["code"]): r["name"] for r in data}
        opts = ["__tot__"] + sorted(names, key=lambda c: names[c])
        pick = st.selectbox(
            "Voce", opts, key=f"{kind}_trend_voce",
            format_func=lambda c: "Totale" if c == "__tot__" else _label(c, names[c]))
        series: dict[int, float] = {}
        for r in data:
            if pick == "__tot__" or str(r["code"]) == pick:
                series[r["year"]] = series.get(r["year"], 0.0) + float(r["value"] or 0)
        ys = sorted(series)
        fig = go.Figure(go.Bar(
            x=ys, y=[scale(series[y], y) for y in ys], marker_color=accent(),
            customdata=[fmt_eur(series[y]) for y in ys],
            hovertemplate="<b>%{x}</b><br>%{customdata}<extra></extra>"))
        style_fig(fig, 340, y_title=unit)
        fig.update_xaxes(dtick=1)
        show_fig(fig, key=f"{kind}_trend_tot")
        if len(ys) > 1:
            st.caption(f"Da {fmt_compact(series[ys[0]])} nel {ys[0]} a "
                       f"{fmt_compact(series[ys[-1]])} nel {ys[-1]} "
                       f"({fmt_delta_pct(series[ys[-1]], series[ys[0]])}).")
        return
    # Composition: the 7 largest voci of the latest year + "Altre voci".
    last = max(r["year"] for r in data)
    top = [str(r["code"]) for r in sorted(
        (r for r in data if r["year"] == last), key=lambda r: -float(r["value"] or 0))][:TOP_N]
    names = {str(r["code"]): r["name"] for r in data}
    fig = go.Figure()
    for i, code in enumerate(top + ["__altre__"]):
        pts: dict[int, float] = {}
        for r in data:
            c = str(r["code"])
            if (c == code) or (code == "__altre__" and c not in top):
                pts[r["year"]] = pts.get(r["year"], 0.0) + float(r["value"] or 0)
        ys = sorted(pts)
        name = "Altre voci" if code == "__altre__" else names[code]
        fig.add_trace(go.Bar(
            x=ys, y=[scale(pts[y], y) for y in ys], name=name,
            marker_color=context() if code == "__altre__" else palette()[i],
            marker_line=dict(width=1, color=surface()),
            customdata=[fmt_eur(pts[y]) for y in ys],
            hovertemplate=f"<b>{esc(name)}</b><br>%{{x}}: %{{customdata}}<extra></extra>"))
    style_fig(fig, 460, legend=True, y_title=unit)
    fig.update_layout(barmode="stack", barcornerradius=0)
    fig.update_xaxes(dtick=1)
    show_fig(fig, key=f"{kind}_trend_comp")
    st.caption(f"Le {TOP_N} voci più grandi del {last}; le altre sono raggruppate.")


def _tab_compare(kind, rows, year, measure, tech, per_capita, pop) -> None:
    cities = [c["comune"] for c in q("confronto_cities") if c["comune"] != "TORINO"]
    if not cities:
        st.info("Nessun'altra città caricata.")
        return
    st.markdown(
        "Stessa suddivisione per "
        f"{'missione' if kind == 'spesa' else 'titolo'} di altre città metropolitane "
        "(dati BDAP/RGS). Per il confronto su 12 grandi città vedi "
        "**Confronti › Torino e le grandi città**.")
    c1, c2 = st.columns([2, 1], vertical_alignment="bottom")
    pick = c1.multiselect("Città", cities, default=cities, format_func=str.title,
                          key=f"{kind}_cmp_cities")
    basis = c2.segmented_control("Scala", ["% sul totale", "€ per abitante"],
                                 default="% sul totale", required=True,
                                 key=f"{kind}_cmp_basis")
    pops: dict[str, dict[int, int]] = {}
    for p in q("popolazione_all"):
        pops.setdefault(p["comune"], {})[int(p["year"])] = int(p["residenti"])
    series = [("TORINO", {str(r["code"]): float(r["value"] or 0) for r in rows
                          if r["year"] == year and str(r["code"]) not in tech})]
    names = {str(r["code"]): r["name"] for r in rows}
    for cm in pick:
        cr = q("confronto_rendiconto", comune=cm, kind=kind, measure=measure)
        series.append((cm, {str(r["code"]): float(r["value"] or 0) for r in cr
                            if r["year"] == year and str(r["code"]) not in tech}))
        names.update({str(r["code"]): r["name"] for r in cr})
    order = sorted(series[0][1], key=lambda c: -series[0][1][c])
    order += sorted({c for _, d in series for c in d} - set(order))
    order = [c for c in order if any(d.get(c) for _, d in series)]
    fig = go.Figure()
    missing = []
    for i, (cm, d) in enumerate(series):
        base = sum(d.values()) or 1
        if basis.startswith("%"):
            xs = [d.get(c, 0) / base * 100 for c in order]
            fmt = "%{x:.1f}% del totale"
        else:
            p = pops.get(cm, {}).get(year)
            if not p:
                missing.append(cm.title())
                continue
            xs = [d.get(c, 0) / p for c in order]
            fmt = "%{x:,.0f} € per abitante"
        fig.add_trace(go.Bar(
            y=[names.get(c, c) for c in order], x=xs, orientation="h", name=cm.title(),
            marker_color=palette()[i],
            hovertemplate=f"<b>%{{y}}</b><br>{cm.title()}: {fmt}<extra></extra>"))
    style_fig(fig, max(380, 44 * len(order)), legend=True,
              x_title="% sul totale della città" if basis.startswith("%")
              else "€ per abitante")
    fig.update_layout(barmode="group", bargap=0.2, bargroupgap=0.05)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=True)
    show_fig(fig, key=f"{kind}_cmp")
    if missing:
        st.caption("Senza popolazione caricata, quindi esclusi: " + ", ".join(missing))
    source_note(f"BDAP Rendiconto SDB {year} (RGS/MEF) per le altre città; "
                "rendiconto del Comune di Torino per Torino. Popolazione: anagrafe "
                "(Torino), ISTAT (altre città).")


def _render_capitoli_detail(kind: str, measure: str, measure_label: str) -> None:
    """Drill-down from a missione/titolo to single capitoli: a zoomable treemap
    plus a filtered table and a multi-year view of one capitolo."""
    cap_years = q("capitoli_years")
    year = st.selectbox(
        "Anno", sorted(cap_years, reverse=True), key=f"cap_year_{kind}",
        help="Disponibile per gli anni di cui è caricato il rendiconto per capitoli.")
    root = "Spese" if kind == "spesa" else "Entrate"
    lab1 = "Missione" if kind == "spesa" else "Titolo"
    lab2 = "Programma" if kind == "spesa" else "Tipologia"
    lab3 = "Macroaggregato" if kind == "spesa" else "Categoria"
    st.caption(
        f"Ogni {lab1.lower()} esplosa fino al singolo capitolo di bilancio "
        f"({measure_label.lower()}, {year}). **Clicca un riquadro** per scendere di "
        "livello. I capitoli sommano esattamente ai totali per "
        f"{lab1.lower()}."
        + (" Con la misura *Impegnato*, dentro i capitoli compaiono le "
           "determinazioni-contratto (🔗) che vi hanno impegnato spesa."
           if kind == "spesa" else ""))
    leaf = q("capitoli", kind=kind, year=year, measure=measure, limit=100000)
    df = pd.DataFrame(leaf)
    if not df.empty:
        df = df[df["value"].astype(float) > 0].copy()
    if df.empty:
        st.info("Nessun importo positivo per questa misura.")
        return
    df[lab1] = df["liv1_name"].astype(str)
    df[lab2] = df["liv2_name"].fillna("—").astype(str)
    df[lab3] = df["liv3_name"].fillna("—").astype(str)
    df["Capitolo"] = df["capitolo_code"].astype(str) + " · " + df["denominazione"].astype(str)
    df["val"] = df["value"].astype(float) / 1e6
    df["_note_hover"] = [
        ("<br><span style='font-size:11px'>" + _wrap(r[0], 55) + "</span>")
        if (r := glossary.capitolo_note(dn)) else "" for dn in df["denominazione"]]
    contr: dict[str, str] = {}
    if kind == "spesa":
        for c in q("capitoli_contratti", year=year):
            esempi = "".join(f"<br>· {esc(e[:80])}" for e in (c["esempi"] or "").split("||") if e)
            nn = int(c["n_senza_importo"] or 0)
            caveat = f" (+{nn} impegni con importo non leggibile)" if nn else ""
            contr[c["capitolo_code"]] = (
                "<br><span style='font-size:11px'>"
                f"🔗 {int(c['n_dd'])} determinazioni-contratto, impegni {year} su "
                f"questo capitolo: {fmt_compact(c['importo'] or 0)}{caveat}{esempi}</span>")
    df["_contr_hover"] = [contr.get(str(cc), "") for cc in df["capitolo_code"]]
    df["Contratto"] = None
    if kind == "spesa" and measure == "impegni":
        by_cap: dict[str, list] = {}
        for d in q("capitoli_contratti_dettaglio", year=year):
            by_cap.setdefault(str(d["capitolo_code"]), []).append(d)
        extra, replaced = [], []
        for i, row in df.iterrows():
            dds = by_cap.get(str(row["capitolo_code"]))
            if not dds:
                continue
            vals = [float(d["importo"]) / 1e6 for d in dds]
            resid = row["val"] - sum(vals)
            if resid < -row["val"] * 0.001:
                continue  # contracts exceed the official value: hover-only summary
            for d, v in zip(dds, vals, strict=False):
                r = row.copy()
                url = ("https://pubatti.comune.torino.it/coto/attistorico/atto/"
                       f"{d['id_ud']}/{d['id_pubblicazione']}")
                r["Contratto"] = (f'<a href="{url}" target="_blank">🔗 '
                                  f'{d["dd_numero"]} · {esc(d["oggetto"])}</a>')
                r["val"], r["_note_hover"] = v, ""
                r["_contr_hover"] = ("<br><span style='font-size:11px'>impegno della "
                                     "determinazione su questo capitolo — clic sul "
                                     "testo per aprire l'atto</span>")
                extra.append(r)
            if resid > row["val"] * 0.001:
                r = row.copy()
                r["Contratto"] = "resto del capitolo (non da contratti censiti)"
                r["val"], r["_note_hover"], r["_contr_hover"] = max(resid, 0.0), "", ""
                extra.append(r)
            replaced.append(i)
        if extra:
            df = pd.concat([df.drop(index=replaced), pd.DataFrame(extra)], ignore_index=True)
    # One colour for every tile: the labels carry identity, and 20+ missioni
    # would otherwise need a cycled palette.
    fig = px.treemap(
        df, path=[px.Constant(root), lab1, lab2, lab3, "Capitolo", "Contratto"],
        values="val", maxdepth=3, custom_data=["_note_hover", "_contr_hover"],
        color_discrete_sequence=[accent()])
    tr = fig.data[0]
    if tr.customdata is not None:
        cd = [[c if isinstance(c, str) else "" for c in row] for row in tr.customdata]
        if kind == "spesa" and contr:
            for i, lab in enumerate(tr.labels):
                m = re.match(r"^(\d{6,12}) · ", str(lab))
                if m and not cd[i][1]:
                    cd[i][1] = contr.get(m.group(1), "")
        tr.customdata = cd
    fig.update_traces(
        root_color="rgba(128,128,128,0.08)", textfont_size=15,
        marker=dict(line=dict(width=2, color=surface())),
        hovertemplate="<b>%{label}</b><br>%{value:,.1f} mln € · %{percentRoot:.1%} del "
                      "totale%{customdata[0]}%{customdata[1]}<extra></extra>")
    fig.update_layout(height=560, margin=dict(t=24, b=4, l=4, r=4), separators=",.")
    show_fig(fig, key=f"cap_tree_{kind}")

    st.markdown(f"##### Capitoli di una {lab1.lower()}")
    opts = {r["liv1_name"]: r["liv1_code"] for r in q("capitoli_liv1", kind=kind, year=year)}
    c1, c2 = st.columns(2)
    pick1 = c1.selectbox(lab1, list(opts), key=f"cap_liv1_{kind}")
    l1code = opts[pick1]
    sub = sorted({(r["liv2_code"], r["liv2_name"]) for r in leaf
                  if r["liv1_code"] == l1code and r["liv2_code"]}, key=lambda x: x[0] or "")
    sub_opts = {"Tutti": None} | {n: c for c, n in sub}
    pick2 = c2.selectbox(lab2, list(sub_opts), key=f"cap_liv2_{kind}")
    rows = q("capitoli", kind=kind, year=year, measure=measure, liv1=l1code,
             liv2=sub_opts[pick2])
    if not rows:
        st.info("Nessun capitolo per questa selezione.")
        return
    d = pd.DataFrame(rows)
    d["_note"] = [(glossary.capitolo_note(dn) or (None,))[0] for dn in d["denominazione"]]
    d["Nota"] = ["regolarizzazione contabile (art. 195 TUEL)" if isinstance(n, str) else ""
                 for n in d["_note"]]
    view = d[["capitolo_code", "denominazione", "liv2_name", "liv3_name", "value",
              "Nota", "source_page"]].rename(columns={
                  "capitolo_code": "Capitolo", "denominazione": "Descrizione",
                  "liv2_name": lab2, "liv3_name": lab3, "value": "Importo (€)",
                  "source_page": "Pagina PDF"})
    st.caption(f"{len(d)} capitoli · {measure_label.lower()} {year}")
    st.dataframe(view, hide_index=True, height=380, column_config={
        "Importo (€)": st.column_config.NumberColumn(format="localized")})
    for note in dict.fromkeys(n for n in d["_note"] if isinstance(n, str)):
        st.info(note, icon=":material/info:")
    download_csv(d.drop(columns=["_note"]), f"capitoli_{kind}_{measure}_{year}.csv",
                 key=f"dl_cap_{kind}")

    if len(cap_years) > 1:
        st.markdown("##### Un capitolo negli anni")
        gran = st.segmented_control(
            "Livello", ["Singolo capitolo", f"{lab3} (aggregato)"],
            default="Singolo capitolo", required=True, key=f"cap_gran_{kind}")
        level = "capitolo" if gran == "Singolo capitolo" else "liv3"
        items = q("capitoli_distinct", kind=kind, liv1=l1code, liv2=sub_opts[pick2],
                  level=level)
        if not items:
            st.info("Nessuna voce per questa selezione.")
            return
        choice = st.selectbox("Voce", items, key=f"cap_item_{kind}",
                              format_func=lambda it: f"{it['code']} · {it['name']}")
        if level == "capitolo":
            ts = q("capitoli_timeseries", kind=kind, measure=measure,
                   capitolo_code=choice["code"])
        else:
            ts = q("capitoli_timeseries", kind=kind, measure=measure, liv1=l1code,
                   liv2=sub_opts[pick2], liv3=choice["code"])
        pts = sorted((t for t in ts if t["value"] is not None), key=lambda t: t["year"])
        if not pts:
            st.info("Nessun importo per questa voce.")
            return
        fig2 = go.Figure(go.Bar(
            x=[t["year"] for t in pts], y=[float(t["value"]) / 1e6 for t in pts],
            marker_color=accent(), customdata=[fmt_eur(t["value"]) for t in pts],
            hovertemplate="<b>%{x}</b><br>%{customdata}<extra></extra>"))
        style_fig(fig2, 300, y_title="milioni di €")
        fig2.update_xaxes(dtick=1)
        show_fig(fig2, key=f"cap_ts_{kind}")
        if len(pts) > 1:
            st.caption(f"{pts[0]['year']} → {pts[-1]['year']}: "
                       f"{fmt_compact(pts[0]['value'])} → {fmt_compact(pts[-1]['value'])} "
                       f"({fmt_delta_pct(pts[-1]['value'], pts[0]['value'])}).")
