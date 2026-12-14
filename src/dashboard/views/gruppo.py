"""The Gruppo Città di Torino: partecipate and the consolidated statements."""

from __future__ import annotations

import re

import pandas as pd
import streamlit as st

from src.dashboard import glossary
from src.dashboard.common import (
    download_csv,
    esc,
    fmt_compact,
    fmt_eur,
    fmt_pct,
    page_header,
    q,
    source_note,
)

CATEGORY_LABELS = {
    "balance_sheet_assets": "Stato patrimoniale · Attivo",
    "balance_sheet_liabilities": "Stato patrimoniale · Passivo",
    "income_statement": "Conto economico",
    "aggregate_balance_sheet_assets": "Attivo aggregato (prima delle elisioni)",
    "aggregate_balance_sheet_liabilities": "Passivo aggregato (prima delle elisioni)",
    "aggregate_income_statement": "Conto economico aggregato (prima delle elisioni)",
}
CATEGORY_DESCRIPTIONS = {
    "income_statement": (
        "Ricavi e costi dell'intero Gruppo (Comune + circa 38 partecipate come Iren, "
        "GTT, SMAT) in un unico prospetto, per **competenza economica**: i valori "
        "sono registrati quando maturano, non quando il denaro si muove."),
    "aggregate_income_statement": (
        "Somma dei conti economici del Comune e delle partecipate **prima** di "
        "eliminare le operazioni interne al gruppo: per questo i totali sono più "
        "alti di quelli consolidati."),
    "balance_sheet_assets": (
        "Tutto ciò che il Gruppo possiede o controlla a fine anno: immobili, "
        "infrastrutture, crediti, liquidità, al netto di ammortamenti e "
        "partecipazioni interne."),
    "balance_sheet_liabilities": (
        "Le fonti di finanziamento del Gruppo: debiti, fondi rischi, TFR e patrimonio "
        "netto. Pareggia esattamente l'attivo."),
    "aggregate_balance_sheet_assets": (
        "Somma degli attivi del Comune e delle partecipate prima delle rettifiche "
        "di consolidamento."),
    "aggregate_balance_sheet_liabilities": (
        "Somma dei passivi del Comune e delle partecipate prima delle rettifiche "
        "di consolidamento."),
}
ENTITY_METRIC_LABELS = {
    "spesa_personale": "Spesa per il personale",
    "perc_consolidamento": "Percentuale di consolidamento",
    "incidenza_ricavi_comune": "Incidenza dei ricavi imputabili al Comune",
    "perdite_ripianate_comune": "Perdite ripianate dal Comune (ultimi 3 anni)",
    "quota_posseduta": "Quota posseduta",
    "valore_iscrizione_partecipazione": "Valore di iscrizione della partecipazione",
    "patrimonio_netto": "Patrimonio netto dell'organismo",
    "frazione_patrimonio_netto": "Frazione del patrimonio netto",
    "differenza_elisione": "Differenza di elisione",
}
STATEMENT_CATEGORIES = [
    ("stato_patrimoniale_attivo", "Stato patrimoniale · Attivo"),
    ("stato_patrimoniale_passivo", "Stato patrimoniale · Passivo"),
    ("conto_economico", "Conto economico"),
]
SCHEMA = {  # entity slug -> (heading, scheme note)
    "iren": ("Bilancio consolidato di gruppo", "schema IAS/IFRS"),
    "smat": ("Bilancio consolidato di gruppo", "schema IAS/IFRS"),
    "fct_holding": ("Bilancio consolidato di gruppo", "schema civilistico, D.Lgs 127/91"),
    "amiat": ("Bilancio d'esercizio", "schema IAS/IFRS"),
    "cit": ("Rendiconto della gestione", "schema armonizzato D.Lgs 118/2011"),
}
_RP_BADGE = {
    "socio": ("Comune", "Rapporto con il socio Città di Torino"),
    "gruppo_socio": ("gruppo", "Imprese controllate dal socio (gruppo Città di Torino)"),
    "controllate": ("controllate", "Imprese controllate / collegate"),
}
_TABLE_CSS = """
<style>
.bt-tab{width:100%;border-collapse:collapse;font-size:.9rem}
.bt-tab th{text-align:right;border-bottom:1px solid rgba(128,128,128,.45);padding:6px 10px;
  font-weight:600}
.bt-tab th.v{text-align:left}
.bt-tab td{border-bottom:1px solid rgba(128,128,128,.14);padding:5px 10px;vertical-align:top}
.bt-tab td.num{text-align:right;font-variant-numeric:tabular-nums;white-space:nowrap}
.bt-tab td.mut{text-align:right;opacity:.6;white-space:nowrap;font-variant-numeric:tabular-nums}
.bt-tab tr.tot td{font-weight:650;background:rgba(128,128,128,.07)}
.bt-tab tr.rp td{background:rgba(37,125,224,.08)}
.bt-badge{display:inline-block;margin-left:6px;padding:0 7px;border-radius:9px;
  background:#257de0;color:#fff;font-size:10px;font-weight:600;vertical-align:middle}
.bt-help{display:inline-block;margin-left:6px;width:16px;height:16px;line-height:16px;
  text-align:center;border-radius:50%;border:1px solid #257de0;color:#257de0;font-size:11px;
  font-weight:700;cursor:help;position:relative}
.bt-help .bt-tip{visibility:hidden;opacity:0;transition:opacity .12s;position:absolute;
  z-index:1000;left:22px;top:-6px;width:320px;background:#1f2937;color:#f9fafb;
  text-align:left;padding:10px 12px;border-radius:8px;font-size:12px;font-weight:400;
  line-height:1.45;box-shadow:0 6px 18px rgba(0,0,0,.3);white-space:normal}
.bt-help:hover .bt-tip{visibility:visible;opacity:1}
.bt-tip .src{display:block;margin-top:6px;font-size:11px;opacity:.7}
</style>
"""


def _code(c) -> str:
    return "" if c is None or (isinstance(c, float) and c != c) else str(c).strip()


# -- consolidated statements -----------------------------------------------------
def page_consolidato() -> None:
    page_header(
        "Bilancio consolidato",
        "I conti dell'intero <b>Gruppo Città di Torino</b>: il Comune insieme alle "
        "società e agli enti che controlla o partecipa, come se fossero un'unica "
        "azienda. Ogni riga riporta la pagina del PDF ufficiale.")
    docs = q("documents")
    doc_year = {d["filename"]: d["year"] for d in docs}
    c1, c2 = st.columns([1, 2.5])
    year = c1.selectbox("Anno", sorted(q("years"), reverse=True), key="cons_year")
    cats = [c for c in CATEGORY_LABELS if c in q("metric_categories")]
    category = c2.segmented_control(
        "Prospetto", cats[:3], format_func=CATEGORY_LABELS.get, default=cats[0],
        required=True, key="cons_cat")
    with st.popover("Prospetti aggregati", icon=":material/stacks:"):
        st.caption("Le somme del Comune e delle partecipate prima di eliminare le "
                   "operazioni interne al gruppo.")
        agg = st.radio("Mostra invece", ["—"] + cats[3:], key="cons_agg",
                       format_func=lambda c: "Nessuno (prospetto consolidato)"
                       if c == "—" else CATEGORY_LABELS[c])
        if agg != "—":
            category = agg
    rows = q("metrics", year=year, category=category, limit=2000)
    if not rows:
        st.info("Nessuna riga per questa selezione.")
        return
    authoritative = [r for r in rows if doc_year.get(r["source_document"]) == year]
    rows = authoritative or rows
    st.markdown(CATEGORY_DESCRIPTIONS.get(category, ""))
    html = ["<table class='bt-tab'><thead><tr><th class='v'>Voce</th><th>Valore</th>"
            "<th>Pag.</th></tr></thead><tbody>"]
    for r in rows:
        code = _code(r["code"])
        name = str(r["metric_name"] or "")
        depth = 2 if (len(code) == 1 and code.islower()) else (1 if "." in code else 0)
        low = name.lower()
        tot = low.startswith("totale") or "risultato" in low or low.startswith("differenza")
        cell = f"<span style='padding-left:{depth * 16}px'>{esc(name)}</span>"
        entry = glossary.lookup(name) if category.endswith("income_statement") else None
        if entry:
            cell += (f"<span class='bt-help'>?<span class='bt-tip'>{esc(entry[0])}"
                     f"<span class='src'>Fonte: {esc(entry[1])}</span></span></span>")
        html.append(f"<tr class='{'tot' if tot else ''}'><td>{cell}</td>"
                    f"<td class='num'>{esc(fmt_eur(r['value']))}</td>"
                    f"<td class='mut'>{esc(r['source_page'])}</td></tr>")
    html.append("</tbody></table>")
    if category.endswith("income_statement"):
        st.caption("Passa il mouse sul «?» accanto a una voce per la spiegazione.")
    st.markdown(_TABLE_CSS + "".join(html), unsafe_allow_html=True)
    download_csv(rows, f"{category}_{year}.csv")
    source_note(f"{rows[0]['source_document']} (Bilancio consolidato {year}).")


# -- partecipate ------------------------------------------------------------------
def _statement_table(rows, years) -> str:
    by: dict[int, dict] = {}
    for r in rows:
        s = by.setdefault(int(r["seq"]), {"name": r["name"], "code": r["code"],
                                          "tot": bool(r["is_total"]),
                                          "rp": r["related_party"], "v": {}})
        s["v"][int(r["year"])] = r["value"]
    cur, prev = years[0], (years[1] if len(years) > 1 else None)
    out = [f"<table class='bt-tab'><thead><tr><th class='v'>Voce</th><th>{cur}</th>"
           + (f"<th>{prev}</th><th>Var.</th>" if prev else "") + "</tr></thead><tbody>"]
    for seq in sorted(by):
        s = by[seq]
        c = (s["code"] or "").strip()
        depth = 0 if s["tot"] or not c or re.match(r"^[A-E][.\)]$", c) else (
            1 if re.match(r"^[A-E]\.[IVX]", c) else 3 if re.match(r"^[a-z]", c) else 2)
        a, b = s["v"].get(cur), (s["v"].get(prev) if prev else None)
        delta = "–"
        if a is not None and b not in (None, 0):
            d = (float(a) - float(b)) / abs(float(b)) * 100
            delta = fmt_pct(d) if d < 0 else "+" + fmt_pct(d)
        badge = ""
        if s["rp"] in _RP_BADGE:
            short, full = _RP_BADGE[s["rp"]]
            badge = f"<span class='bt-badge' title='{esc(full)}'>{short}</span>"
        cls = "tot" if s["tot"] else ("rp" if s["rp"] == "socio" else "")
        cells = f"<td class='num'>{esc(fmt_eur(a))}</td>"
        if prev:
            cells += f"<td class='num'>{esc(fmt_eur(b))}</td><td class='mut'>{delta}</td>"
        out.append(f"<tr class='{cls}'><td><span style='padding-left:{depth * 14}px'>"
                   f"{esc(s['name'])}</span>{badge}</td>{cells}</tr>")
    return _TABLE_CSS + "".join(out) + "</tbody></table>"


def page_partecipate() -> None:
    page_header(
        "Partecipate",
        "Le società e gli enti del Gruppo Città di Torino: quote del Comune, bilanci "
        "e rapporti di credito e debito con il Comune.")
    directory = q("entity_directory")
    if not directory:
        st.info("Nessuna entità disponibile.")
        return
    names = {e["canonical_name"]: e["canonical_slug"] for e in directory}
    with_stmt = [n for n in names if q("entity_statement_years", names[n])]
    choice = st.selectbox(
        "Scegli una partecipata", with_stmt + [n for n in names if n not in with_stmt],
        key="ent_pick",
        help="In cima quelle di cui è caricato anche il bilancio della società.")
    slug = names[choice]

    ent = q("entities", slug=slug)
    em = q("entity_metrics", slug)
    if ent:
        last = max(ent, key=lambda r: r["year"])
        c1, c2, c3 = st.columns(3)
        c1.metric("Quota del Comune", fmt_pct(last["ownership_percentage"], 2)
                  if last["ownership_percentage"] is not None else "–", border=True,
                  help=f"Area di consolidamento {last['year']}.")
        c2.metric("Tipo", str(last["entity_type"] or "–"), border=True)
        pers = [m for m in em if m["metric_name"] == "spesa_personale"]
        if pers:
            p = max(pers, key=lambda m: m["year"])
            c3.metric(f"Spesa per il personale {p['year']}", fmt_compact(p["value"]),
                      border=True)

    syrs = q("entity_statement_years", slug)
    if syrs:
        years = syrs[:2]
        head, scheme = SCHEMA.get(slug, ("Bilancio d'esercizio",
                                         "schema civilistico, artt. 2424/2425 c.c."))
        st.subheader(f"{head} {years[0]}")
        st.caption(f"{scheme}. Le righe evidenziate sono rapporti con il socio Città "
                   "di Torino.")
        socio = [r for r in q("entity_statements", slug, years=years)
                 if r["related_party"] == "socio" and int(r["year"]) == years[0]]
        cred = sum(float(r["value"]) for r in socio if r["category"] == "stato_patrimoniale_attivo")
        deb = sum(float(r["value"]) for r in socio if r["category"] == "stato_patrimoniale_passivo")
        if cred or deb:
            c1, c2, c3 = st.columns(3)
            c1.metric("Crediti verso il Comune", fmt_compact(cred), border=True)
            c2.metric("Debiti verso il Comune", fmt_compact(deb), border=True)
            c3.metric("Posizione netta", fmt_compact(cred - deb), border=True,
                      help="Crediti meno debiti verso il Comune. Positivo = il Comune "
                           "deve alla società.")
        hide_zero = st.toggle("Nascondi voci a zero", value=True, key=f"zero_{slug}")
        tabs = st.tabs([lbl for _, lbl in STATEMENT_CATEGORIES])
        src_doc, pages = None, set()
        for tab, (cat, _lbl) in zip(tabs, STATEMENT_CATEGORIES, strict=False):
            rows = q("entity_statements", slug, category=cat, years=years)
            if hide_zero:
                keep = {int(r["seq"]) for r in rows if r["value"] not in (None, 0)}
                rows = [r for r in rows if int(r["seq"]) in keep]
            with tab:
                if not rows:
                    st.info("Nessuna voce.")
                    continue
                st.markdown(_statement_table(rows, years), unsafe_allow_html=True)
                download_csv(rows, f"{slug}_{cat}.csv", key=f"dl_{slug}_{cat}")
                src_doc = rows[0]["source_document"]
                pages |= {int(r["source_page"]) for r in rows}
        if src_doc:
            source_note(f"{src_doc}, pagg. {', '.join(str(p) for p in sorted(pages))}.")

    if em:
        with st.expander("Dati dal bilancio consolidato del Comune"):
            st.caption("Personale, valutazione della partecipazione e percentuale di "
                       "consolidamento, dagli allegati al bilancio consolidato del "
                       "Comune (non dal bilancio della società).")
            df = pd.DataFrame(em)
            df["Indicatore"] = df["metric_name"].map(
                lambda n: ENTITY_METRIC_LABELS.get(n, n.replace("_", " ").capitalize()))
            df["Valore"] = [fmt_pct(v, 2) if u == "PCT" else fmt_eur(v)
                            for v, u in zip(df["value"], df["unit"], strict=False)]
            st.dataframe(df[["year", "Indicatore", "Valore", "note", "source_page"]].rename(
                columns={"year": "Anno", "note": "Nota", "source_page": "Pagina PDF"}),
                hide_index=True)
    if ent:
        with st.expander("Presenza nell'area di consolidamento, anno per anno"):
            df = pd.DataFrame(ent)
            st.dataframe(df[["year", "name", "entity_type", "ownership_percentage",
                             "source_page"]].rename(columns={
                                 "year": "Anno", "name": "Denominazione",
                                 "entity_type": "Tipo", "ownership_percentage": "Quota %",
                                 "source_page": "Pagina PDF"}), hide_index=True)
