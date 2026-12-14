"""Shared building blocks of the dashboard: data access, number formatting,
chart styling and small layout helpers.

Every page imports from here so that numbers, colours and source notes look the
same everywhere. Formatting conventions (Italian):

* tables show the exact value to the cent (``fmt_eur``) — never rounded away;
* headline cards and chart labels use a compact form (``fmt_compact``:
  "1,83 mld €", "245,3 mln €");
* charts plot millions of euro, or euro per resident.
"""

from __future__ import annotations

from typing import Any

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from src.database.queries import Repository

# -- colours ------------------------------------------------------------------
# Validated categorical palette (dataviz reference instance, light surface):
# fixed order, never cycled. Slot 1 is Torino / the single-series colour.
# The same eight hues, stepped for each surface (light / dark), as selected
# and validated in the dataviz reference palette.
PALETTE_LIGHT = ["#257de0", "#f47230", "#00b894", "#f2a600",
                 "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"]
PALETTE_DARK = ["#338ced", "#e76624", "#00a888", "#d28e05",
                "#e24d8b", "#0aac23", "#9887ef", "#eb6263"]
SURFACE = {"light": "#ffffff", "dark": "#0f1217"}  # must match .streamlit/config.toml
CONTEXT_COLOR = {"light": "#a3abb8", "dark": "#5f6876"}  # de-emphasised marks


def theme() -> str:
    """'dark' or 'light': the theme the reader's browser is showing (dark until
    the browser has reported it, as dark is the default)."""
    t = getattr(getattr(st.context, "theme", None), "type", None)
    return t if t in ("light", "dark") else "dark"


def palette() -> list[str]:
    return PALETTE_DARK if theme() == "dark" else PALETTE_LIGHT


def accent() -> str:
    """Slot 1 blue: Torino and every single-series chart."""
    return palette()[0]


def context() -> str:
    """Grey for de-emphasised marks (other cities, 'altre voci')."""
    return CONTEXT_COLOR[theme()]


def surface() -> str:
    """Chart surface colour: the 2px ring around overlapping marks."""
    return SURFACE[theme()]
GRID = "rgba(128,128,128,0.16)"
DELTA_UP_BAD = "inverse"  # st.metric delta colour when a rise is bad (debt)


# -- data access ----------------------------------------------------------------
@st.cache_resource
def get_repo() -> Repository:
    try:
        return Repository()
    except FileNotFoundError as exc:
        st.error(str(exc))
        st.stop()


@st.cache_data(ttl=600, show_spinner=False)
def q(method: str, *args: Any, **kwargs: Any) -> Any:
    """Cached call of a read-only ``Repository`` method by name."""
    return getattr(get_repo(), method)(*args, **kwargs)


# -- number formatting ------------------------------------------------------------
def _it(v: float, dec: int) -> str:
    return f"{v:,.{dec}f}".replace(",", "_").replace(".", ",").replace("_", ".")


def fmt_num(v: Any, dec: int = 0) -> str:
    return "–" if v is None else _it(float(v), dec)


def fmt_eur(v: Any) -> str:
    """Exact euro amount, to the cent: '1.825.035.843,95 €'."""
    return "–" if v is None else f"{_it(float(v), 2)} €"


def fmt_compact(v: Any, unit: str = "€") -> str:
    """Compact euro amount for cards and labels: '1,83 mld €', '245,3 mln €'."""
    if v is None:
        return "–"
    x = float(v)
    a = abs(x)
    if a >= 1e9:
        return f"{_it(x / 1e9, 2)} mld {unit}"
    if a >= 1e6:
        return f"{_it(x / 1e6, 1)} mln {unit}"
    if a >= 1e4:
        return f"{_it(x / 1e3, 0)} mila {unit}"
    return f"{_it(x, 0)} {unit}"


def fmt_eur_ab(v: Any) -> str:
    return "–" if v is None else f"{_it(float(v), 0)} € per abitante"


def fmt_pct(v: Any, dec: int = 1) -> str:
    return "–" if v is None else f"{_it(float(v), dec)}%"


def fmt_delta_pct(cur: Any, prev: Any) -> str | None:
    """'+3,2%' change between two values, or None when not computable."""
    if cur is None or prev in (None, 0):
        return None
    d = (float(cur) - float(prev)) / abs(float(prev)) * 100
    return f"{'+' if d >= 0 else ''}{_it(d, 1)}%"


def fmt_indicator(v: Any, unit: str) -> str:
    if unit == "PCT":
        return fmt_pct(v)
    if unit == "EUR_AB":
        return "–" if v is None else f"{_it(float(v), 0)} €"
    return fmt_compact(v)


def ordinal_f(n: int) -> str:
    """Italian feminine ordinal: 1 -> '1ª' (for 'città')."""
    return f"{n}ª"


def esc(text: Any) -> str:
    s = "" if text is None or (isinstance(text, float) and text != text) else str(text)
    return (s.replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;")
            .replace('"', "&quot;"))


# -- chart styling --------------------------------------------------------------
def style_fig(fig: go.Figure, height: int = 360, *, legend: bool = False,
              x_title: str = "", y_title: str = "") -> go.Figure:
    """One look for every chart: hairline grid, no chart title (the page heading
    says what it shows), Italian number separators, compact margins."""
    fig.update_layout(
        height=height,
        margin=dict(l=4, r=12, t=8 if not legend else 36, b=4),
        separators=",.",
        showlegend=legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, x=0, title_text=""),
        hoverlabel=dict(align="left"),
        barcornerradius=4,
        bargap=0.28,
        font=dict(size=14),
    )
    fig.update_xaxes(title_text=x_title, showgrid=False, zeroline=False,
                     linecolor=GRID, ticks="")
    fig.update_yaxes(title_text=y_title, gridcolor=GRID, zeroline=False, ticks="",
                     tickformat=",~f")
    return fig


def show_fig(fig: go.Figure, key: str | None = None) -> None:
    st.plotly_chart(fig, width="stretch", key=key,
                    config={"displaylogo": False, "modeBarButtonsToRemove": [
                        "select2d", "lasso2d", "autoScale2d", "toggleSpikelines"]})


def hbar(labels: list[str], values: list[float], *, text: list[str] | None = None,
         hover: list[str] | None = None, colors: list[str] | str | None = None,
         x_title: str = "", height: int | None = None,
         labels_above: bool = False) -> go.Figure:
    """Ranked horizontal bars (largest on top), one colour unless given.

    ``labels_above`` writes each category name above its bar instead of on the
    axis: long names (missioni, titoli) then keep the full width for the bars.
    """
    fig = go.Figure(go.Bar(
        x=values, y=list(range(len(labels))) if labels_above else labels,
        orientation="h", marker_color=colors or accent(), width=0.42 if labels_above else None,
        text=text, textposition="outside", cliponaxis=False,
        customdata=hover or labels,
        hovertemplate="%{customdata}<extra></extra>"))
    row_h = 46 if labels_above else 30
    style_fig(fig, height or max(240, row_h * len(labels) + 40), x_title=x_title)
    fig.update_yaxes(autorange="reversed", showgrid=False)
    fig.update_xaxes(showgrid=True, gridcolor=GRID, tickformat=",~f")
    if labels_above:
        fig.update_yaxes(showticklabels=False, range=[len(labels) - 0.5, -0.9])
        for i, lab in enumerate(labels):
            fig.add_annotation(x=0, y=i - 0.24, text=esc(lab), showarrow=False,
                               xanchor="left", yanchor="bottom", xref="x", yref="y",
                               font=dict(size=13.5))
    if text:
        # Leave room past the longest bar for its outside label.
        top = max((v for v in values if v is not None), default=0)
        fig.update_xaxes(range=[0, top * 1.16 if top > 0 else 1])
    return fig


# -- layout helpers -------------------------------------------------------------
def page_header(title: str, intro: str) -> None:
    st.title(title)
    st.markdown(f"<p style='font-size:1.08rem;opacity:.8;margin-top:-.4rem'>{intro}</p>",
                unsafe_allow_html=True)


def source_note(text: str) -> None:
    """The provenance line under a chart or table."""
    st.caption(f":material/description: **Fonte:** {text}")


def download_csv(rows: list[dict[str, Any]] | pd.DataFrame, filename: str,
                 key: str | None = None) -> None:
    df = rows if isinstance(rows, pd.DataFrame) else pd.DataFrame(rows)
    st.download_button("Scarica i dati (CSV)", df.to_csv(index=False).encode("utf-8"),
                       file_name=filename, mime="text/csv", icon=":material/download:",
                       key=key or f"dl_{filename}", type="tertiary")


def eur_column(label: str, help: str | None = None) -> Any:
    """Column config for an exact euro column in st.dataframe."""
    return st.column_config.NumberColumn(label, format="%.2f €", help=help)


# -- city comparisons -------------------------------------------------------------
def city_label(comune: str) -> str:
    return comune.title()


def median(values: list[float]) -> float | None:
    vals = sorted(v for v in values if v is not None)
    if not vals:
        return None
    m = len(vals) // 2
    return vals[m] if len(vals) % 2 else (vals[m - 1] + vals[m]) / 2


def rank_of(values: dict[str, float], key: str = "TORINO") -> int | None:
    """1-based position of ``key`` when sorted from the highest value."""
    if values.get(key) is None:
        return None
    ordered = sorted((v for v in values.values() if v is not None), reverse=True)
    return ordered.index(values[key]) + 1


def ranking_fig(values: dict[str, float], fmt, *, x_title: str = "",
                focus: str = "TORINO", show_median: bool = True) -> go.Figure:
    """Ranked horizontal bars of cities: the focus city in the accent colour,
    the others de-emphasised, the median of the OTHER cities as a reference."""
    items = sorted(((c, v) for c, v in values.items() if v is not None),
                   key=lambda cv: -cv[1])
    labels = [city_label(c) for c, _ in items]
    vals = [v for _, v in items]
    fig = hbar(labels, vals, text=[fmt(v) for v in vals],
               hover=[f"<b>{city_label(c)}</b><br>{fmt(v)}" for c, v in items],
               colors=[accent() if c == focus else context() for c, _ in items],
               x_title=x_title, height=34 * len(items) + 60)
    med = median([v for c, v in values.items() if c != focus])
    if show_median and med is not None:
        fig.add_vline(x=med, line_width=1, line_color="rgba(120,120,120,0.8)")
        fig.add_annotation(x=med, y=1.0, yref="paper", yanchor="bottom",
                           text=f"mediana altre città: {fmt(med)}", showarrow=False,
                           font=dict(size=12), xanchor="left", xshift=4)
        fig.update_layout(margin=dict(t=28))
    return fig


def strip_fig(rows: list[dict[str, Any]], focus: str = "TORINO") -> go.Figure:
    """One horizontal strip per indicator: every city a dot, the focus city
    highlighted and labelled, the median of the others as a tick.

    ``rows``: ``[{label, values: {comune: v}, fmt}]``.
    """
    from plotly.subplots import make_subplots

    titles = []
    for r in rows:
        v = r["values"].get(focus)
        med = median([x for c, x in r["values"].items() if c != focus])
        rk = rank_of(r["values"], focus)
        titles.append(f"<b>{esc(r['label'])}</b>  ·  Torino {r['fmt'](v)}  ·  mediana "
                      f"{r['fmt'](med)}  ·  {ordinal_f(rk) if rk else '–'} su "
                      f"{sum(1 for x in r['values'].values() if x is not None)}")
    fig = make_subplots(rows=len(rows), cols=1, subplot_titles=titles,
                        vertical_spacing=0.62 / max(len(rows), 1))
    for i, r in enumerate(rows, start=1):
        others = [(c, v) for c, v in r["values"].items() if c != focus and v is not None]
        fig.add_trace(go.Scatter(
            x=[v for _, v in others], y=[0] * len(others), mode="markers",
            marker=dict(size=11, color=context(), line=dict(width=2, color=surface())),
            customdata=[f"{city_label(c)}: {r['fmt'](v)}" for c, v in others],
            hovertemplate="%{customdata}<extra></extra>"), row=i, col=1)
        med = median([v for _, v in others])
        if med is not None:
            fig.add_trace(go.Scatter(
                x=[med, med], y=[-0.5, 0.5], mode="lines",
                line=dict(width=1.5, color="rgba(120,120,120,0.9)"),
                hovertemplate=f"mediana altre città: {r['fmt'](med)}<extra></extra>"),
                row=i, col=1)
        v = r["values"].get(focus)
        if v is not None:
            fig.add_trace(go.Scatter(
                x=[v], y=[0], mode="markers+text", text=["Torino"],
                textposition="top center", textfont=dict(size=12),
                marker=dict(size=15, color=accent(), line=dict(width=2, color=surface())),
                hovertemplate=f"Torino: {r['fmt'](v)}<extra></extra>"), row=i, col=1)
        fig.update_yaxes(visible=False, range=[-0.8, 1.2], row=i, col=1)
        fig.update_xaxes(showgrid=True, gridcolor=GRID, zeroline=False, ticks="",
                         tickformat=r.get("tickformat", ",.0f"),
                         ticksuffix=r.get("ticksuffix", ""), row=i, col=1)
    for ann in fig.layout.annotations:
        ann.update(x=0, xanchor="left", font=dict(size=14), yshift=6)
    style_fig(fig, 118 * len(rows) + 20)
    for i, r in enumerate(rows, start=1):
        fig.update_xaxes(showgrid=True, gridcolor=GRID,
                         tickformat=r.get("tickformat", ",.0f"),
                         ticksuffix=r.get("ticksuffix", ""), row=i, col=1)
    fig.update_yaxes(visible=False, range=[-0.8, 1.2])
    fig.update_layout(margin=dict(t=30, b=4, l=4, r=12))
    return fig
