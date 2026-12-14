"""Home: the answers a citizen looks for first, then the way into each section."""

from __future__ import annotations

import streamlit as st

from src.dashboard.common import (
    esc,
    fmt_compact,
    fmt_delta_pct,
    fmt_indicator,
    fmt_num,
    fmt_pct,
    hbar,
    median,
    ordinal_f,
    q,
    rank_of,
    show_fig,
)
from src.dashboard.views.rendiconto import TECHNICAL


def _net_total(kind: str, measure: str, year: int) -> tuple[float, list[dict]]:
    rows = [r for r in q("rendiconto", kind=kind, measure=measure, year=year)
            if str(r["code"]) not in TECHNICAL[kind]]
    return sum(float(r["value"] or 0) for r in rows), rows


def _compare_card(col, title: str, value: str, med: str, rank: int | None, n: int,
                  note: str) -> None:
    with col.container(border=True, height="stretch"):
        st.caption(title)
        st.markdown(f"<div style='font-size:1.7rem;font-weight:600;line-height:1.2'>"
                    f"{esc(value)}</div>", unsafe_allow_html=True)
        st.markdown(f"Mediana delle grandi città: **{esc(med)}**"
                    + (f"  \n{ordinal_f(rank)} su {n}" if rank else ""))
        st.caption(note)


def page(links: dict) -> None:
    st.title("Il bilancio di Torino, in chiaro")
    st.markdown(
        "<p style='font-size:1.12rem;opacity:.85;margin-top:-.4rem;max-width:52rem'>"
        "Quanto incassa e quanto spende il Comune di Torino, per cosa, quanto debito ha "
        "e come si colloca rispetto alle altre grandi città. Solo dati ufficiali: ogni "
        "numero rimanda al documento e alla pagina da cui viene.</p>",
        unsafe_allow_html=True)

    years = q("rendiconto_years")
    if not years:
        st.info("Nessun dato caricato.")
        return
    y = max(years)
    inc, inc_rows = _net_total("entrata", "riscossioni_totali", y)
    pag, pag_rows = _net_total("spesa", "pagamenti_totali", y)
    inc_p, _ = _net_total("entrata", "riscossioni_totali", y - 1)
    pag_p, _ = _net_total("spesa", "pagamenti_totali", y - 1)
    pop = {int(p["year"]): int(p["residenti"]) for p in q("popolazione", "TORINO")}
    deb = {}
    for r in q("debito"):
        deb.setdefault(int(r["year"]), {})[r["measure"]] = r["value"]
    dy = max(deb) if deb else None

    st.subheader(f"Il {y} in quattro numeri")
    m1, m2, m3, m4 = st.columns(4)
    m1.metric("Incassato", fmt_compact(inc), fmt_delta_pct(inc, inc_p), delta_color="off",
              border=True, help="Riscossioni di cassa del Comune, escluse partite di giro "
                                f"e anticipazioni di tesoreria. Variazione sul {y - 1}.")
    m2.metric("Speso", fmt_compact(pag), fmt_delta_pct(pag, pag_p), delta_color="off",
              border=True, help="Pagamenti di cassa del Comune, escluse partite di giro "
                                f"e anticipazioni di tesoreria. Variazione sul {y - 1}.")
    if dy:
        d_now, d_prev = deb[dy].get("debito_fine_anno"), deb.get(dy - 1, {}).get("debito_fine_anno")
        m3.metric(f"Debito a fine {dy}", fmt_compact(d_now), fmt_delta_pct(d_now, d_prev),
                  delta_color="inverse", border=True,
                  help="Mutui e prestiti obbligazionari ancora da rimborsare. Con le "
                       "anticipazioni di liquidità o con le partecipate la cifra sale: "
                       "le tre misure sono spiegate nella pagina Debito.")
        pc = deb[dy].get("debito_pro_capite")
        m4.metric("Debito per abitante", f"{fmt_num(pc)} €" if pc else "–", border=True,
                  help=f"Residenti al 31/12/{dy}: {fmt_num(pop.get(dy))}.")

    c1, c2 = st.columns(2, gap="large")
    with c1:
        st.subheader("Dove vanno i soldi")
        top = sorted(pag_rows, key=lambda r: -float(r["value"] or 0))[:6]
        show_fig(hbar([r["name"] for r in top], [float(r["value"]) / 1e6 for r in top],
                      text=[fmt_pct(float(r["value"]) / pag * 100) for r in top],
                      hover=[f"<b>{esc(r['name'])}</b><br>{fmt_compact(r['value'])}"
                             for r in top], x_title="milioni di €", labels_above=True),
                 key="home_spese")
        st.page_link(links["spese"], label="Tutte le spese, per missione e capitolo",
                     icon=":material/arrow_forward:")
    with c2:
        st.subheader("Da dove arrivano")
        top = sorted(inc_rows, key=lambda r: -float(r["value"] or 0))[:6]
        show_fig(hbar([r["name"] for r in top], [float(r["value"]) / 1e6 for r in top],
                      text=[fmt_pct(float(r["value"]) / inc * 100) for r in top],
                      hover=[f"<b>{esc(r['name'])}</b><br>{fmt_compact(r['value'])}"
                             for r in top], x_title="milioni di €", labels_above=True),
                 key="home_entrate")
        st.page_link(links["entrate"], label="Tutte le entrate, per titolo e capitolo",
                     icon=":material/arrow_forward:")
    st.caption(f"Pagamenti e riscossioni di cassa {y}, escluse le voci tecniche. "
               f"Fonte: rendiconto della gestione {y}.")

    sy = q("siope_years")
    if sy:
        sy = sy[-1]
        by: dict[str, dict[str, float]] = {}
        for r in q("siope_indicators", sy):
            by.setdefault(r["indicator"], {})[r["comune"]] = r["value"]
        st.subheader("Torino e le altre grandi città")
        st.caption(f"Confronto con gli 11 comuni italiani sopra i 250 mila abitanti, "
                   f"dati di cassa SIOPE {sy}. Posizione dal valore più alto.")
        cols = st.columns(3)
        for col, key, title, note in [
            (cols[0], "rimborso_su_correnti", "Rimborso prestiti sulle entrate correnti",
             "Quanta parte delle entrate correnti va a restituire il capitale dei prestiti."),
            (cols[1], "investimenti_ab", "Investimenti per abitante",
             "Opere pubbliche, manutenzione straordinaria, mezzi."),
            (cols[2], "spesa_ab", "Spesa per abitante",
             "Tutti i pagamenti, escluse partite di giro e anticipazioni."),
        ]:
            vals = by.get(key, {})
            unit = "PCT" if key == "rimborso_su_correnti" else "EUR_AB"
            _compare_card(col, title, fmt_indicator(vals.get("TORINO"), unit)
                          + ("" if unit == "PCT" else " per abitante"),
                          fmt_indicator(median([v for c, v in vals.items() if c != "TORINO"]),
                                        unit),
                          rank_of(vals), len(vals), note)
        cols = st.columns(3)
        oc_years = q("opencivitas_years")
        if oc_years:
            oy = oc_years[-1]
            t = {(r["comune"], r["indicatore"]): r["value"]
                 for r in q("opencivitas", year=oy, funzione="TOT")}
            gaps = {c: (t[(c, "SPESA_STORICA")] / t[(c, "FST_RIPROPORZIONATO_BI")] - 1) * 100
                    for (c, i) in t if i == "SPESA_STORICA" and t.get((c, "FST_RIPROPORZIONATO_BI"))}
            g = gaps.get("TORINO")
            _compare_card(cols[0], f"Spesa rispetto alla spesa standard ({oy})",
                          ("+" if g and g > 0 else "") + fmt_pct(g),
                          fmt_pct(median([v for c, v in gaps.items() if c != "TORINO"])),
                          rank_of(gaps), len(gaps),
                          "Quanto Torino spende in più del fabbisogno stimato dal MEF "
                          "per le funzioni fondamentali.")
        ir_years = q("irpef_years")
        if ir_years:
            iy = ir_years[-1]
            amm, frq = {}, {}
            for r in q("irpef", year=iy, variabile="Reddito imponibile"):
                amm[r["comune"]], frq[r["comune"]] = r["ammontare"], r["frequenza"]
            avg = {c: amm[c] / frq[c] for c in amm if amm[c] and frq.get(c)}
            _compare_card(cols[1], f"Reddito imponibile medio ({iy})",
                          f"{fmt_num(avg.get('TORINO'))} €",
                          f"{fmt_num(median([v for c, v in avg.items() if c != 'TORINO']))} €",
                          rank_of(avg), len(avg),
                          "Per contribuente, dalle dichiarazioni dei redditi.")
        a = by.get("autonomia", {})
        _compare_card(cols[2], "Autonomia finanziaria", fmt_pct(a.get("TORINO")),
                      fmt_pct(median([v for c, v in a.items() if c != "TORINO"])),
                      rank_of(a), len(a),
                      "Entrate proprie (tributi e proventi) sul totale delle entrate "
                      "correnti.")
        st.page_link(links["citta"], label="Tutti i confronti con le grandi città",
                     icon=":material/arrow_forward:")

    st.subheader("Esplora")
    cards = [
        ("debito", ":material/account_balance:", "Debito",
         "Debito residuo, nuovi prestiti, rimborsi e interessi dal 2018."),
        ("partecipate", ":material/corporate_fare:", "Partecipate",
         "GTT, Iren, SMAT, AMIAT e le altre: quote e bilanci."),
        ("contratti", ":material/handshake:", "Appalti e contratti",
         "Le determinazioni con CIG e i capitoli su cui pesano."),
        ("opencivitas", ":material/balance:", "Spesa standard",
         "Spesa effettiva contro fabbisogno, funzione per funzione."),
        ("irpef", ":material/payments:", "Redditi e IRPEF",
         "Redditi dichiarati e addizionale comunale."),
        ("consolidato", ":material/stacks:", "Bilancio consolidato",
         "I conti del Gruppo Città di Torino."),
    ]
    for row in (cards[:3], cards[3:]):
        cols = st.columns(3)
        for col, (key, icon, title, desc) in zip(cols, row, strict=False):
            with col.container(border=True, height="stretch"):
                st.page_link(links[key], label=f"**{title}**", icon=icon)
                st.caption(desc)
    st.divider()
    st.caption("bilanciaTo è un progetto open source. I dati provengono dai documenti "
               "ufficiali del Comune di Torino e da banche dati pubbliche (BDAP, SIOPE, "
               "OpenCivitas, MEF). Dettagli in **Dati e metodo**.")
