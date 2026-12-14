"""Read-only data-access layer over the project DuckDB.

Shared by the Streamlit dashboard (interactive, human-facing) and the static
publisher (``src/publish``, which renders the LLM-readable data site). Nothing here
writes: ingestion (``src/etl``) is the only writer.

The connection is opened read-only and each query runs on a fresh cursor, so the
layer is safe to use from Streamlit's script threads (a single DuckDB connection is
not thread-safe to share, but ``connection.cursor()`` gives an isolated executor).

Every query that returns a financial value also returns its provenance
(``source_document`` + ``source_page``), because CLAUDE.md requires every value to
remain traceable back to a PDF page.
"""

from __future__ import annotations

import threading
from decimal import Decimal
from pathlib import Path
from typing import Any

import duckdb

from src.utils.config import DB_PATH


def _jsonable(value: Any) -> Any:
    """Make DuckDB scalar values JSON/pydantic-friendly (Decimal -> float)."""
    if isinstance(value, Decimal):
        return float(value)
    return value


class Repository:
    """Thin, read-only query surface over the bilanciaTo DuckDB."""

    def __init__(self, db_path: Path = DB_PATH) -> None:
        if not db_path.exists():
            raise FileNotFoundError(
                f"database not found at {db_path}; run `python -m src.etl.ingest` first"
            )
        self.db_path = db_path
        # One shared read-only connection; per-query cursors for thread-safety.
        self._con = duckdb.connect(str(db_path), read_only=True)
        self._lock = threading.Lock()

    def close(self) -> None:
        self._con.close()

    # -- low-level helpers --------------------------------------------------
    def _rows(self, sql: str, params: list[Any] | None = None) -> list[dict[str, Any]]:
        """Run a query and return a list of dicts with JSON-friendly scalars."""
        # cursor() is cheap and gives an isolated execution context per call.
        with self._lock:
            cur = self._con.cursor()
            cur.execute(sql, params or [])
            cols = [d[0] for d in cur.description]
            data = cur.fetchall()
        return [{c: _jsonable(v) for c, v in zip(cols, row)} for row in data]

    def _one(self, sql: str, params: list[Any] | None = None) -> dict[str, Any] | None:
        rows = self._rows(sql, params)
        return rows[0] if rows else None

    def _has_table(self, name: str) -> bool:
        """Whether a table exists. Lets newer code degrade gracefully against an
        older database (e.g. a deployed DB that lags the deployed code)."""
        return self._one(
            "SELECT 1 AS x FROM information_schema.tables WHERE table_name = ?", [name]
        ) is not None

    # -- documents ----------------------------------------------------------
    def documents(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT id, filename, document_type, year, page_count,
                      checksum, upload_timestamp
               FROM documents ORDER BY year DESC"""
        )

    def document(self, doc_id: int) -> dict[str, Any] | None:
        return self._one(
            """SELECT id, filename, document_type, year, page_count,
                      checksum, upload_timestamp
               FROM documents WHERE id = ?""",
            [doc_id],
        )

    # -- years --------------------------------------------------------------
    def years(self) -> list[int]:
        rows = self._rows("SELECT DISTINCT year FROM metrics ORDER BY year")
        return [int(r["year"]) for r in rows]

    # -- metrics ------------------------------------------------------------
    def metric_categories(self) -> list[str]:
        rows = self._rows("SELECT DISTINCT category FROM metrics ORDER BY category")
        return [r["category"] for r in rows]

    def metrics(
        self,
        *,
        year: int | None = None,
        category: str | None = None,
        code: str | None = None,
        query: str | None = None,
        limit: int = 200,
        offset: int = 0,
    ) -> list[dict[str, Any]]:
        """Filtered metric lines, each with its source document + page."""
        where: list[str] = []
        params: list[Any] = []
        if year is not None:
            where.append("m.year = ?")
            params.append(year)
        if category is not None:
            where.append("m.category = ?")
            params.append(category)
        if code is not None:
            where.append("m.code = ?")
            params.append(code)
        if query:
            where.append("lower(m.metric_name) LIKE ?")
            params.append(f"%{query.lower()}%")
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        params.extend([limit, offset])
        return self._rows(
            f"""SELECT m.id, m.year, m.category, m.code, m.metric_name,
                       m.value, m.unit, m.source_page,
                       d.id AS document_id, d.filename AS source_document
                FROM metrics m JOIN documents d ON d.id = m.document_id
                {clause}
                ORDER BY m.year DESC, m.category, m.id
                LIMIT ? OFFSET ?""",
            params,
        )

    def metric_timeseries(self, metric_name: str, category: str | None = None) -> list[dict[str, Any]]:
        """All years for a metric name (case-insensitive exact match), with provenance.

        Prefers, per year, the value from the document whose reporting year matches
        (the authoritative current-year figure) over a prior-year restatement.
        """
        params: list[Any] = [metric_name.lower()]
        cat = ""
        if category is not None:
            cat = "AND m.category = ?"
            params.append(category)
        return self._rows(
            f"""WITH ranked AS (
                    SELECT m.year, m.category, m.code, m.metric_name, m.value, m.unit,
                           m.source_page, d.filename AS source_document, d.year AS doc_year,
                           row_number() OVER (
                               PARTITION BY m.year, m.category
                               ORDER BY CASE WHEN d.year = m.year THEN 0 ELSE 1 END,
                                        d.year DESC
                           ) AS rk
                    FROM metrics m JOIN documents d ON d.id = m.document_id
                    WHERE lower(m.metric_name) = ? {cat}
                )
                SELECT year, category, code, metric_name, value, unit,
                       source_page, source_document
                FROM ranked WHERE rk = 1 ORDER BY year""",
            params,
        )

    # -- entities -----------------------------------------------------------
    def entities(self, *, year: int | None = None, slug: str | None = None) -> list[dict[str, Any]]:
        where: list[str] = []
        params: list[Any] = []
        if year is not None:
            where.append("e.year = ?")
            params.append(year)
        if slug is not None:
            where.append("e.canonical_slug = ?")
            params.append(slug)
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        return self._rows(
            f"""SELECT e.id, e.year, e.name, e.canonical_slug, e.canonical_name,
                       e.ownership_percentage, e.consolidation_method, e.entity_type,
                       e.source_page, d.filename AS source_document
                FROM entities e JOIN documents d ON d.id = e.document_id
                {clause}
                ORDER BY e.year DESC, e.canonical_name""",
            params,
        )

    def entity_metrics(self, slug: str, *, year: int | None = None) -> list[dict[str, Any]]:
        params: list[Any] = [slug]
        yr = ""
        if year is not None:
            yr = "AND em.year = ?"
            params.append(year)
        return self._rows(
            f"""SELECT em.year, em.entity_name, em.canonical_slug, em.canonical_name,
                       em.source, em.metric_name, em.value, em.unit, em.note,
                       em.source_page, d.filename AS source_document
                FROM entity_metrics em JOIN documents d ON d.id = em.document_id
                WHERE em.canonical_slug = ? {yr}
                ORDER BY em.year DESC, em.source, em.metric_name""",
            params,
        )

    def entity_metric_timeseries(self, slug: str, metric_name: str) -> list[dict[str, Any]]:
        """One entity's values for one metric across years, with provenance.

        Each entity_metrics row is tagged with its document's reporting year and
        profiles don't overlap, so there is exactly one value per year.
        """
        return self._rows(
            """SELECT em.year, em.value, em.unit, em.canonical_name, em.source,
                      em.source_page, d.filename AS source_document
               FROM entity_metrics em JOIN documents d ON d.id = em.document_id
               WHERE em.canonical_slug = ? AND em.metric_name = ?
               ORDER BY em.year""",
            [slug, metric_name],
        )

    def entity_metrics_multiyear(self, slug: str) -> list[str]:
        """Metric names this entity has for at least two distinct years."""
        rows = self._rows(
            """SELECT metric_name
               FROM entity_metrics
               WHERE canonical_slug = ?
               GROUP BY metric_name
               HAVING count(DISTINCT year) >= 2
               ORDER BY metric_name""",
            [slug],
        )
        return [r["metric_name"] for r in rows]

    def entities_with_metric(self, metric_name: str) -> list[dict[str, Any]]:
        """Distinct entities that report a given metric (for cross-entity compare)."""
        return self._rows(
            """SELECT canonical_slug, canonical_name, count(DISTINCT year) AS n_years
               FROM entity_metrics
               WHERE metric_name = ? AND canonical_slug IS NOT NULL
               GROUP BY canonical_slug, canonical_name
               ORDER BY canonical_name""",
            [metric_name],
        )

    def entity_directory(self) -> list[dict[str, Any]]:
        """Distinct canonical entities across all years (for the explorer index).

        Unions the GAP directory (``entities``, the Comune's *direct*
        participations) with the consolidation-perimeter entities that appear
        only in ``entity_metrics`` (personale/valutazione). The latter includes
        intermediary holdings such as FCT Holding — which controls GTT — that
        are not direct participations and so are absent from the GAP table, but
        the user still expects to find in the explorer.
        """
        return self._rows(
            """WITH all_ent AS (
                   SELECT canonical_slug, canonical_name, entity_type, year
                   FROM entities WHERE canonical_slug IS NOT NULL
                   UNION ALL
                   SELECT canonical_slug, canonical_name, NULL AS entity_type, year
                   FROM entity_metrics WHERE canonical_slug IS NOT NULL
                   UNION ALL
                   SELECT entity_slug AS canonical_slug, entity_name AS canonical_name,
                          NULL AS entity_type, year
                   FROM entity_statements
               )
               SELECT canonical_slug,
                      max(canonical_name) AS canonical_name,
                      max(entity_type) AS entity_type,
                      min(year) AS first_year, max(year) AS last_year,
                      count(DISTINCT year) AS n_years
               FROM all_ent
               GROUP BY canonical_slug
               ORDER BY canonical_name"""
        )

    # -- partecipate civil-code statements (SP + CE) ------------------------
    def entity_statement_years(self, slug: str) -> list[int]:
        """Years for which a fascicolo statement is loaded for this entity."""
        return [r["year"] for r in self._rows(
            "SELECT DISTINCT year FROM entity_statements WHERE entity_slug = ? "
            "ORDER BY year DESC", [slug])]

    def entity_statements(self, slug: str, *, category: str | None = None,
                          years: list[int] | None = None) -> list[dict[str, Any]]:
        """The civil-code statement rows of a partecipata, in printed order.

        Long-format (one row per voce x year); the dashboard pivots the years
        side by side. Optionally filtered to a category and/or a set of years.
        """
        where = ["entity_slug = ?"]
        params: list[Any] = [slug]
        if category is not None:
            where.append("category = ?")
            params.append(category)
        if years:
            where.append(f"year IN ({', '.join('?' * len(years))})")
            params.extend(years)
        return self._rows(
            f"""SELECT entity_slug, entity_name, year, category, seq, code, name,
                       value, unit, is_total, related_party,
                       source_document, source_page
                FROM entity_statements
                WHERE {' AND '.join(where)}
                ORDER BY category, seq, year DESC""",
            params,
        )

    # -- rendiconto della gestione ------------------------------------------
    def rendiconto_years(self) -> list[int]:
        rows = self._rows("SELECT DISTINCT year FROM rendiconto ORDER BY year")
        return [int(r["year"]) for r in rows]

    def rendiconto(
        self, *, kind: str, measure: str, year: int | None = None, level: str = "voce"
    ) -> list[dict[str, Any]]:
        """Rendiconto rows for one kind/measure (per-voce by default), with provenance."""
        params: list[Any] = [kind, measure, level]
        yr = ""
        if year is not None:
            yr = "AND r.year = ?"
            params.append(year)
        return self._rows(
            f"""SELECT r.year, r.kind, r.level, r.code, r.name, r.measure, r.value,
                       r.unit, r.source_page, d.filename AS source_document
                FROM rendiconto r JOIN documents d ON d.id = r.document_id
                WHERE r.kind = ? AND r.measure = ? AND r.level = ? {yr}
                ORDER BY r.year, r.code""",
            params,
        )

    def rendiconto_measures(self, kind: str) -> list[str]:
        rows = self._rows(
            "SELECT DISTINCT measure FROM rendiconto WHERE kind = ? ORDER BY measure",
            [kind],
        )
        return [r["measure"] for r in rows]

    def rendiconto_total(self, *, kind: str, measure: str, year: int) -> dict[str, Any] | None:
        """The printed grand total for one kind/measure/year (with provenance)."""
        return self._one(
            """SELECT r.year, r.value, r.source_page, d.filename AS source_document
               FROM rendiconto r JOIN documents d ON d.id = r.document_id
               WHERE r.kind = ? AND r.measure = ? AND r.level = 'totale' AND r.year = ?""",
            [kind, measure, year],
        )

    # -- cross-city comparison (città metropolitane, from BDAP) -------------
    def confronto_cities(self) -> list[dict[str, Any]]:
        """The comuni available for comparison, with their year span."""
        return self._rows(
            """SELECT comune, region, min(year) AS first_year, max(year) AS last_year,
                      count(DISTINCT year) AS n_years
               FROM rendiconto_comuni
               GROUP BY comune, region
               ORDER BY comune"""
        )

    def confronto_rendiconto(
        self, *, comune: str, kind: str, measure: str, year: int | None = None,
        level: str = "voce",
    ) -> list[dict[str, Any]]:
        """One comparison comune's rendiconto rows (per-voce by default) for a
        kind/measure — same missione/titolo breakdown as the Torino ``rendiconto``."""
        params: list[Any] = [comune, kind, measure, level]
        yr = ""
        if year is not None:
            yr = "AND year = ?"
            params.append(year)
        return self._rows(
            f"""SELECT comune, region, year, kind, level, code, name, measure, value, source
                FROM rendiconto_comuni
                WHERE comune = ? AND kind = ? AND measure = ? AND level = ? {yr}
                ORDER BY year, code""",
            params,
        )

    def all_rendiconto_comuni(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT comune, region, year, kind, level, code, name, measure,
                      value, unit, source
               FROM rendiconto_comuni
               ORDER BY comune, year DESC, kind, measure, code NULLS LAST"""
        )

    # -- search -------------------------------------------------------------
    def search(self, query: str, limit: int = 50) -> dict[str, list[dict[str, Any]]]:
        """Free-text search across metric names, entity names and note voci."""
        like = f"%{query.lower()}%"
        metrics = self._rows(
            """SELECT m.year, m.category, m.code, m.metric_name, m.value, m.unit,
                      m.source_page, d.filename AS source_document
               FROM metrics m JOIN documents d ON d.id = m.document_id
               WHERE lower(m.metric_name) LIKE ?
               ORDER BY m.year DESC, m.metric_name LIMIT ?""",
            [like, limit],
        )
        # Search both the consolidation list and the valuation/personnel figures:
        # some names (e.g. SMAT, valued at equity) appear only in entity_metrics.
        entities = self._rows(
            """SELECT canonical_slug, canonical_name,
                      max(entity_type) AS entity_type
               FROM (
                   SELECT canonical_slug, canonical_name, entity_type, name AS raw
                   FROM entities
                   UNION ALL
                   SELECT canonical_slug, canonical_name, NULL AS entity_type,
                          entity_name AS raw
                   FROM entity_metrics
               )
               WHERE canonical_slug IS NOT NULL
                 AND (lower(raw) LIKE ? OR lower(canonical_name) LIKE ?)
               GROUP BY canonical_slug, canonical_name
               ORDER BY canonical_name LIMIT ?""",
            [like, like, limit],
        )
        notes = self._rows(
            """SELECT ni.year, ni.heading, ni.kind, ni.voce, ni.period, ni.value,
                      ni.unit, ni.source_page, d.filename AS source_document
               FROM note_items ni JOIN documents d ON d.id = ni.document_id
               WHERE lower(ni.voce) LIKE ?
               ORDER BY ni.year DESC, ni.voce LIMIT ?""",
            [like, limit],
        )
        return {"metrics": metrics, "entities": entities, "notes": notes}

    # -- full exports (used by the static publisher) ------------------------
    def all_metrics(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT m.id, m.year, m.category, m.code, m.metric_name, m.value,
                      m.unit, m.source_page, d.filename AS source_document
               FROM metrics m JOIN documents d ON d.id = m.document_id
               ORDER BY m.year DESC, m.category, m.code NULLS LAST, m.metric_name"""
        )

    def all_entities(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT e.year, e.name, e.canonical_slug, e.canonical_name,
                      e.ownership_percentage, e.consolidation_method, e.entity_type,
                      e.source_page, d.filename AS source_document
               FROM entities e JOIN documents d ON d.id = e.document_id
               ORDER BY e.year DESC, e.canonical_name"""
        )

    def all_entity_metrics(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT em.year, em.entity_name, em.canonical_slug, em.canonical_name,
                      em.source, em.metric_name, em.value, em.unit, em.note,
                      em.source_page, d.filename AS source_document
               FROM entity_metrics em JOIN documents d ON d.id = em.document_id
               ORDER BY em.year DESC, em.canonical_name, em.source, em.metric_name"""
        )

    def all_rendiconto(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT r.year, r.kind, r.level, r.code, r.name, r.measure, r.value,
                      r.unit, r.source_page, d.filename AS source_document
               FROM rendiconto r JOIN documents d ON d.id = r.document_id
               ORDER BY r.year DESC, r.kind, r.measure, r.code NULLS LAST"""
        )

    def all_note_items(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT ni.year, ni.source_page, ni.table_index, ni.heading, ni.kind,
                      ni.voce, ni.period, ni.value, ni.unit,
                      d.filename AS source_document
               FROM note_items ni JOIN documents d ON d.id = ni.document_id
               ORDER BY ni.year DESC, ni.source_page, ni.table_index"""
        )

    # -- popolazione (resident series, for euro per-capita) -----------------
    def popolazione(self, comune: str = "TORINO") -> list[dict[str, Any]]:
        return self._rows(
            "SELECT comune, year, residenti, source FROM popolazione "
            "WHERE comune = ? ORDER BY year",
            [comune],
        )

    def popolazione_all(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT comune, year, residenti, source FROM popolazione "
            "ORDER BY comune, year"
        )

    def all_entity_statements(self) -> list[dict[str, Any]]:
        """Every partecipata civil-code statement row (for the open-data export)."""
        return self._rows(
            """SELECT entity_slug, entity_name, year, category, seq, code, name,
                      value, unit, is_total, related_party,
                      source_document, source_page
               FROM entity_statements
               ORDER BY entity_slug, category, seq, year DESC"""
        )

    # -- debito (curated municipal-debt series) -----------------------------
    def debito_years(self) -> list[int]:
        rows = self._rows("SELECT DISTINCT year FROM debito ORDER BY year")
        return [int(r["year"]) for r in rows]

    def debito_measures(self) -> list[str]:
        rows = self._rows("SELECT DISTINCT measure FROM debito")
        return [r["measure"] for r in rows]

    def debito(self, measure: str | None = None) -> list[dict[str, Any]]:
        """Debt rows (optionally one measure), each carrying its source relazione."""
        where, params = "", []
        if measure is not None:
            where = "WHERE measure = ?"
            params.append(measure)
        return self._rows(
            f"""SELECT year, measure, value, unit, source
                FROM debito {where} ORDER BY year, measure""",
            params,
        )

    def all_debito(self) -> list[dict[str, Any]]:
        return self._rows(
            "SELECT year, measure, value, unit, source FROM debito "
            "ORDER BY year, measure"
        )

    # -- the different "debt" perimeters -------------------------------------
    def sp_comune(self, year: int | None = None) -> list[dict[str, Any]]:
        """The Comune's stato patrimoniale passivo, leaf voci (BDAP/RGS)."""
        if not self._has_table("sp_comune"):
            return []
        where, params = "", []
        if year is not None:
            where, params = "WHERE year = ?", [year]
        return self._rows(
            f"""SELECT year, sezione, codice, gruppo, voce, nome, value, value_prev, source
                FROM sp_comune {where} ORDER BY year, sezione, codice""", params)

    def debito_perimetri(self) -> list[dict[str, Any]]:
        """Every figure that can be called "the debt", per year, with its source.

        - ``indebitamento_comune``: mutui + prestiti obbligazionari of the Comune
          (debt under art. 204 TUEL; Collegio dei revisori);
        - ``anticipazioni_liquidita``: the Comune's debiti da finanziamento v/ altre
          amministrazioni pubbliche (stato patrimoniale);
        - ``debiti_finanziamento_comune``: all the Comune's debiti da finanziamento;
        - ``debiti_totali_comune``: total D) DEBITI of the Comune (adds suppliers,
          transfers and other debts);
        - ``debiti_finanziamento_gruppo`` / ``debiti_totali_gruppo``: the same two
          lines in the Bilancio Consolidato (Comune + partecipate, net of
          intra-group balances).

        Stato patrimoniale years carrying BDAP "voci di squadratura" (the first
        year of the accrual scheme) are skipped: their subtotals are not meaningful.
        """
        out: list[dict[str, Any]] = []
        for r in self.debito("debito_fine_anno"):
            out.append({"year": int(r["year"]), "misura": "indebitamento_comune",
                        "value": r["value"], "source": r["source"], "source_page": None})
        if self._has_table("sp_comune"):
            sp = self._rows(
                """SELECT year, any_value(source) AS source,
                          sum(value) FILTER (codice = '04.01.02.00') AS aal,
                          sum(value) FILTER (codice LIKE '04.01.%') AS fin,
                          sum(value) FILTER (codice LIKE '04.%') AS tot
                   FROM sp_comune WHERE sezione = 'passivo'
                     AND year NOT IN (SELECT year FROM sp_comune
                                      WHERE nome ILIKE '%squadratura%')
                   GROUP BY year ORDER BY year""")
            for r in sp:
                for misura, col in (("anticipazioni_liquidita", "aal"),
                                    ("debiti_finanziamento_comune", "fin"),
                                    ("debiti_totali_comune", "tot")):
                    out.append({"year": int(r["year"]), "misura": misura,
                                "value": r[col] or 0.0, "source": r["source"],
                                "source_page": None})
        gruppo = self._rows(
            """SELECT m.year, m.metric_name, m.value, m.source_page, d.filename
               FROM metrics m JOIN documents d ON d.id = m.document_id
               WHERE d.document_type = 'bilancio_consolidato' AND m.year = d.year
                 AND m.category = 'balance_sheet_liabilities'
                 AND (m.metric_name = 'Debiti da finanziamento'
                      OR m.metric_name LIKE 'TOTALE DEBITI%')
               ORDER BY m.year""")
        for r in gruppo:
            misura = ("debiti_finanziamento_gruppo"
                      if r["metric_name"] == "Debiti da finanziamento"
                      else "debiti_totali_gruppo")
            out.append({"year": int(r["year"]), "misura": misura, "value": r["value"],
                        "source": f"{r['filename']} ({r['metric_name']})",
                        "source_page": r["source_page"]})
        return sorted(out, key=lambda d: (d["year"], d["misura"]))

    # -- rendiconto per capitoli (analytic detail) --------------------------
    def capitoli_years(self) -> list[int]:
        if not self._has_table("rendiconto_capitoli"):
            return []
        rows = self._rows("SELECT DISTINCT year FROM rendiconto_capitoli ORDER BY year")
        return [int(r["year"]) for r in rows]

    def capitoli_tree(self, *, kind: str, year: int, measure: str) -> list[dict[str, Any]]:
        """Aggregated liv1->liv2->liv3 sums for one kind/year/measure (treemap)."""
        return self._rows(
            """SELECT liv1_code, liv1_name, liv2_code, liv2_name,
                      liv3_code, liv3_name, sum(value) AS value
               FROM rendiconto_capitoli
               WHERE kind = ? AND year = ? AND measure = ?
               GROUP BY liv1_code, liv1_name, liv2_code, liv2_name, liv3_code, liv3_name""",
            [kind, year, measure],
        )

    # Deduplicated contract impegni for one year: when several DD declare the SAME
    # impegno (identical capitolo + esercizio + importo: prenotazione poi
    # aggiudicazione, atti collegati), only the most recent act is kept.
    _IMPEGNI_DEDUP = """
        SELECT * FROM (
            SELECT cc.capitolo_code, cc.anno_imp, cc.importo, c.dd_numero,
                   c.oggetto, c.id_ud, c.id_pubblicazione,
                   row_number() OVER (
                       PARTITION BY cc.capitolo_code, cc.anno_imp, cc.importo
                       ORDER BY c.data_atto DESC, c.id DESC) AS dup_rn
            FROM contratti c
            JOIN contratti_capitoli cc ON cc.contratto_id = c.id
            WHERE cc.anno_imp = ? AND cc.importo IS NOT NULL
        ) WHERE dup_rn = 1"""

    def capitoli_contratti(self, *, year: int) -> list[dict[str, Any]]:
        """Per-capitolo rollup of contract impegni for the treemap hover. The
        attribution is per-impegno, so multi-capitolo determinazioni contribute to
        each capitolo exactly the amount their imputazione assigns to it — no
        ambiguity. Same-impegno duplicates across acts are removed (see
        ``_IMPEGNI_DEDUP``); impegni whose amount was not machine-readable are
        counted (``n_senza_importo``) but not summed."""
        if not self._has_table("contratti_capitoli"):
            return []
        return self._rows(
            f"""WITH imp AS ({self._IMPEGNI_DEDUP}
                ), per_dd AS (
                   SELECT dd_numero, oggetto, capitolo_code, sum(importo) AS imp
                   FROM imp GROUP BY ALL
               ), nulls AS (
                   SELECT cc.capitolo_code, count(*) AS n_null
                   FROM contratti_capitoli cc
                   WHERE cc.anno_imp = ? AND cc.importo IS NULL
                   GROUP BY 1
               ), ranked AS (
                   SELECT *, row_number() OVER (PARTITION BY capitolo_code
                                                ORDER BY imp DESC NULLS LAST) AS rn
                   FROM per_dd
               )
               SELECT r.capitolo_code,
                      count(DISTINCT r.dd_numero) AS n_dd,
                      sum(r.imp) AS importo,
                      any_value(n.n_null) AS n_senza_importo,
                      string_agg(CASE WHEN r.rn <= 2 THEN r.dd_numero || ' — ' ||
                                 substr(r.oggetto, 1, 70) END, '||' ORDER BY r.rn) AS esempi
               FROM ranked r LEFT JOIN nulls n USING (capitolo_code)
               GROUP BY r.capitolo_code""",
            [year, year],
        )

    def capitoli_contratti_dettaglio(self, *, year: int) -> list[dict[str, Any]]:
        """One row per (capitolo, determinazione): the machine-readable impegni
        the act attributes to that capitolo in ``year``, same-impegno duplicates
        across acts removed. Feeds the contract tiles nested under each capitolo
        in the treemap."""
        if not self._has_table("contratti_capitoli"):
            return []
        return self._rows(
            f"""WITH imp AS ({self._IMPEGNI_DEDUP})
                SELECT capitolo_code, dd_numero,
                       any_value(substr(oggetto, 1, 80)) AS oggetto,
                       any_value(id_ud) AS id_ud,
                       any_value(id_pubblicazione) AS id_pubblicazione,
                       sum(importo) AS importo
                FROM imp
                GROUP BY capitolo_code, dd_numero
                HAVING sum(importo) > 0""",
            [year],
        )

    def capitoli_liv1(self, *, kind: str, year: int) -> list[dict[str, Any]]:
        """Distinct top-level voci (missione/titolo) for the drill-down selector."""
        return self._rows(
            """SELECT DISTINCT liv1_code, liv1_name FROM rendiconto_capitoli
               WHERE kind = ? AND year = ? ORDER BY liv1_code""",
            [kind, year],
        )

    def capitoli(
        self, *, kind: str, year: int, measure: str,
        liv1: str | None = None, liv2: str | None = None, limit: int = 5000,
    ) -> list[dict[str, Any]]:
        """Single capitoli (optionally within a missione/titolo and programma),
        ranked by value, each with its hierarchy and source page."""
        where = ["kind = ?", "year = ?", "measure = ?"]
        params: list[Any] = [kind, year, measure]
        if liv1 is not None:
            where.append("liv1_code = ?")
            params.append(liv1)
        if liv2 is not None:
            where.append("liv2_code = ?")
            params.append(liv2)
        params.append(limit)
        return self._rows(
            f"""SELECT liv1_code, liv1_name, liv2_code, liv2_name, liv3_code, liv3_name,
                       capitolo_code, denominazione, value, source_page, sezione
                FROM rendiconto_capitoli
                WHERE {' AND '.join(where)}
                ORDER BY value DESC LIMIT ?""",
            params,
        )

    def capitoli_timeseries(
        self, *, kind: str, measure: str, capitolo_code: str | None = None,
        liv1: str | None = None, liv2: str | None = None, liv3: str | None = None,
    ) -> list[dict[str, Any]]:
        """One value per year for a single capitolo or an aggregated level
        (filter by capitolo_code, or by liv1/liv2/liv3), for one measure."""
        where = ["kind = ?", "measure = ?"]
        params: list[Any] = [kind, measure]
        for col, val in (("capitolo_code", capitolo_code), ("liv1_code", liv1),
                         ("liv2_code", liv2), ("liv3_code", liv3)):
            if val is not None:
                where.append(f"{col} = ?")
                params.append(val)
        return self._rows(
            f"""SELECT year, sum(value) AS value, max(denominazione) AS denominazione
                FROM rendiconto_capitoli WHERE {' AND '.join(where)}
                GROUP BY year ORDER BY year""",
            params,
        )

    def capitoli_distinct(
        self, *, kind: str, liv1: str, liv2: str | None = None, level: str = "capitolo",
    ) -> list[dict[str, Any]]:
        """Distinct items (across all years) for the trend selector, within a
        missione/titolo (optionally a programma/tipologia). ``level`` is
        'capitolo' or 'liv3' (macroaggregato/categoria)."""
        where = ["kind = ?", "liv1_code = ?"]
        params: list[Any] = [kind, liv1]
        if liv2 is not None:
            where.append("liv2_code = ?")
            params.append(liv2)
        if level == "liv3":
            return self._rows(
                f"""SELECT liv3_code AS code, max(liv3_name) AS name
                    FROM rendiconto_capitoli
                    WHERE {' AND '.join(where)} AND liv3_code IS NOT NULL
                    GROUP BY liv3_code ORDER BY max(liv3_name)""",
                params,
            )
        return self._rows(
            f"""SELECT capitolo_code AS code, max(denominazione) AS name
                FROM rendiconto_capitoli WHERE {' AND '.join(where)}
                GROUP BY capitolo_code ORDER BY max(denominazione)""",
            params,
        )

    def all_capitoli(self) -> list[dict[str, Any]]:
        return self._rows(
            """SELECT year, kind, sezione, liv1_code, liv1_name, liv2_code, liv2_name,
                      liv3_code, liv3_name, capitolo_code, denominazione,
                      measure, value, unit, source_page
               FROM rendiconto_capitoli
               ORDER BY year, kind, liv1_code, liv2_code, liv3_code, capitolo_code, measure"""
        )

    # -- contratti (determinazioni dirigenziali con CIG, da pubatti) --------
    # One row per DD; the impegni (capitoli) live in contratti_capitoli and are
    # aggregated here via the capitolo -> missione lookup on rendiconto_capitoli.
    _CAP_MISSIONE = """
        SELECT capitolo_code, max(liv1_code) AS liv1_code, max(liv1_name) AS liv1_name
        FROM rendiconto_capitoli WHERE kind='spesa' GROUP BY capitolo_code"""

    def contratti_years(self) -> list[int]:
        if not self._has_table("contratti"):
            return []
        return [int(r["anno"]) for r in
                self._rows("SELECT DISTINCT anno FROM contratti ORDER BY anno")]

    def contratti(
        self, *, anno: int | None = None, search: str | None = None,
        limit: int = 500,
    ) -> list[dict[str, Any]]:
        """Determinazioni-contratto, ranked by importo, optionally filtered by
        year and a free-text match on oggetto/CIG/numero DD."""
        where, params = [], []
        if anno is not None:
            where.append("c.anno = ?")
            params.append(anno)
        if search:
            where.append("(c.oggetto ILIKE ? OR c.cig ILIKE ? OR c.dd_numero ILIKE ?)")
            params += [f"%{search}%"] * 3
        clause = f"WHERE {' AND '.join(where)}" if where else ""
        params.append(limit)
        return self._rows(
            f"""SELECT c.anno, c.dd_numero, c.data_atto, c.cig, c.oggetto, c.importo,
                       c.n_capitoli,
                       string_agg(DISTINCT cc.capitolo_code, ' | ') AS capitoli,
                       string_agg(DISTINCT cm.liv1_name, ' | ')     AS missioni
                FROM contratti c
                LEFT JOIN contratti_capitoli cc ON cc.contratto_id = c.id
                LEFT JOIN ({self._CAP_MISSIONE}) cm
                       ON cm.capitolo_code = cc.capitolo_code
                {clause}
                GROUP BY ALL
                ORDER BY c.importo DESC NULLS LAST LIMIT ?""",
            params,
        )

    def contratti_summary(self, *, anno: int | None = None) -> dict[str, Any]:
        """Headline totals for the contracts page."""
        where = "WHERE anno = ?" if anno is not None else ""
        params = [anno] if anno is not None else []
        r = self._rows(
            f"""SELECT count(*) AS n,
                       sum(importo) AS tot_importo,
                       count(*) FILTER (WHERE n_capitoli > 0) AS n_con_capitoli,
                       (SELECT count(DISTINCT cc.capitolo_code)
                        FROM contratti_capitoli cc
                        JOIN contratti c2 ON c2.id = cc.contratto_id
                        {'WHERE c2.anno = ?' if anno is not None else ''}
                       ) AS n_capitoli_distinti
                FROM contratti {where}""",
            params * 2 if anno is not None else params,
        )
        return r[0] if r else {}

    def contratti_per_missione(
        self, *, anno: int | None = None,
    ) -> list[dict[str, Any]]:
        """Importo impegnato dai contratti per missione di bilancio (il ponte
        DD -> capitolo -> treemap). Sums the impegni in contratti_capitoli."""
        where = "WHERE c.anno = ?" if anno is not None else ""
        params = [anno] if anno is not None else []
        return self._rows(
            f"""SELECT cm.liv1_code AS missione_code, cm.liv1_name AS missione,
                       count(DISTINCT c.id) AS n_contratti,
                       sum(cc.importo) AS importo
                FROM contratti_capitoli cc
                JOIN contratti c ON c.id = cc.contratto_id
                JOIN ({self._CAP_MISSIONE}) cm ON cm.capitolo_code = cc.capitolo_code
                {where}
                GROUP BY cm.liv1_code, cm.liv1_name
                ORDER BY importo DESC NULLS LAST""",
            params,
        )

    def all_contratti(self) -> list[dict[str, Any]]:
        return self._rows(
            f"""SELECT c.anno, c.dd_numero, c.data_atto, c.id_ud, c.cig, c.n_cig,
                       c.oggetto, c.importo, c.n_capitoli,
                       string_agg(DISTINCT cc.capitolo_code, ' | ') AS capitoli,
                       string_agg(DISTINCT cm.liv1_name, ' | ')     AS missioni,
                       c.source_document
                FROM contratti c
                LEFT JOIN contratti_capitoli cc ON cc.contratto_id = c.id
                LEFT JOIN ({self._CAP_MISSIONE}) cm
                       ON cm.capitolo_code = cc.capitolo_code
                GROUP BY ALL
                ORDER BY c.anno, c.importo DESC NULLS LAST"""
        )

    # -- SIOPE: cash flows of the large comuni (cross-city comparison) ------
    def siope_years(self) -> list[int]:
        """Years with a full SIOPE year (12 months) for Torino."""
        if not self._has_table("siope_comuni"):
            return []
        rows = self._rows(
            """SELECT year FROM siope_comuni WHERE comune = 'TORINO'
               GROUP BY year HAVING max(mesi) = 12 ORDER BY year""")
        return [int(r["year"]) for r in rows]

    def siope_enti(self) -> list[dict[str, Any]]:
        if not self._has_table("siope_enti"):
            return []
        return self._rows(
            """SELECT ente_code, comune, denominazione, istat, popolazione, source
               FROM siope_enti ORDER BY popolazione DESC""")

    def _siope_sums(self, year: int) -> dict[str, dict[str, float]]:
        """{comune: {"<kind>:<prefix>": euro}} for titoli and macroaggregati."""
        rows = self._rows(
            """SELECT comune, kind, titolo, macro, sum(value) AS v
               FROM siope_comuni WHERE year = ? GROUP BY ALL""", [year])
        out: dict[str, dict[str, float]] = {}
        for r in rows:
            d = out.setdefault(r["comune"], {})
            for key in (f"{r['kind']}:{r['titolo']}", f"{r['kind']}:{r['macro']}"):
                d[key] = d.get(key, 0.0) + float(r["v"])
        return out

    def siope_indicators(self, year: int) -> list[dict[str, Any]]:
        """Every SIOPE_INDICATORS indicator for every large comune in ``year``.

        One row per (comune, indicator) with the numerator, the denominator
        (euro or residents) and the source files, so each figure is re-derivable.
        """
        if not self._has_table("siope_comuni"):
            return []
        sums = self._siope_sums(year)
        pop = {e["comune"]: int(e["popolazione"]) for e in self.siope_enti()}
        files = self._rows(
            "SELECT DISTINCT source FROM siope_comuni WHERE year = ? ORDER BY source",
            [year])
        source = "SIOPE (siope.it), " + ", ".join(f["source"] for f in files)

        def total(d: dict[str, float], spec: tuple[str, tuple[str, ...]]) -> float:
            kind, prefixes = spec
            return sum(d.get(f"{kind}:{p}", 0.0) for p in prefixes)

        out: list[dict[str, Any]] = []
        for comune, d in sums.items():
            for ind in SIOPE_INDICATORS:
                num = total(d, ind["num"])
                if ind["den"] == "pop":
                    den = float(pop.get(comune) or 0)
                    value = num / den if den else None
                else:
                    den = total(d, ind["den"])
                    value = num / den * 100 if den else None
                out.append({
                    "comune": comune, "year": year, "indicator": ind["key"],
                    "label": ind["label"], "unit": ind["unit"], "value": value,
                    "numerator": num, "denominator": den,
                    "popolazione": pop.get(comune), "source": source,
                })
        return out

    def siope_macro(self, year: int, kind: str) -> list[dict[str, Any]]:
        """Cash flows per (comune, II livello) in ``year``, with residents."""
        if not self._has_table("siope_comuni"):
            return []
        return self._rows(
            """SELECT s.comune, s.titolo, s.macro, sum(s.value) AS value,
                      e.popolazione
               FROM siope_comuni s JOIN siope_enti e USING (ente_code)
               WHERE s.year = ? AND s.kind = ? AND s.titolo <> '0'
               GROUP BY ALL ORDER BY s.comune, s.macro""", [year, kind])

    def all_siope(self) -> list[dict[str, Any]]:
        if not self._has_table("siope_comuni"):
            return []
        return self._rows(
            """SELECT s.comune, s.ente_code, s.year, s.kind, s.code, s.titolo,
                      s.macro, c.descrizione, s.value, 'EUR' AS unit, s.mesi,
                      s.source
               FROM siope_comuni s
               LEFT JOIN siope_codici c ON c.kind = s.kind AND c.code = s.code
               ORDER BY s.comune, s.year, s.kind, s.code""")


    # -- OpenCivitas: spesa storica vs spesa standard ------------------------
    def opencivitas_years(self) -> list[int]:
        if not self._has_table("opencivitas_comuni"):
            return []
        rows = self._rows("SELECT DISTINCT year FROM opencivitas_comuni ORDER BY year")
        return [int(r["year"]) for r in rows]

    def opencivitas(self, *, year: int | None = None, funzione: str | None = None,
                    comune: str | None = None) -> list[dict[str, Any]]:
        """Long-format OpenCivitas rows (comune, year, funzione, indicatore, value)."""
        if not self._has_table("opencivitas_comuni"):
            return []
        where, params = ["1=1"], []
        for col, val in (("year", year), ("funzione", funzione), ("comune", comune)):
            if val is not None:
                where.append(f"{col} = ?")
                params.append(val)
        return self._rows(
            f"""SELECT comune, istat, year, funzione, indicatore, value, source
                FROM opencivitas_comuni WHERE {' AND '.join(where)}
                ORDER BY comune, year, funzione, indicatore""", params)

    def all_opencivitas(self) -> list[dict[str, Any]]:
        return self.opencivitas()

    # -- IRPEF per comune (MEF) ----------------------------------------------
    def irpef_years(self) -> list[int]:
        if not self._has_table("irpef_comuni"):
            return []
        rows = self._rows("SELECT DISTINCT year FROM irpef_comuni ORDER BY year")
        return [int(r["year"]) for r in rows]

    def irpef(self, *, year: int | None = None, comune: str | None = None,
              variabile: str | None = None) -> list[dict[str, Any]]:
        """Long-format IRPEF rows: frequenza (taxpayers) and ammontare (euro)."""
        if not self._has_table("irpef_comuni"):
            return []
        where, params = ["1=1"], []
        for col, val in (("year", year), ("comune", comune), ("variabile", variabile)):
            if val is not None:
                where.append(f"{col} = ?")
                params.append(val)
        return self._rows(
            f"""SELECT comune, istat, year, variabile, frequenza, ammontare, source
                FROM irpef_comuni WHERE {' AND '.join(where)}
                ORDER BY comune, year, variabile""", params)

    def all_irpef(self) -> list[dict[str, Any]]:
        return self.irpef()

# Cross-city indicators on SIOPE cash flows. ``num``/``den`` are
# (kind, prefixes of the piano dei conti); "pop" divides by residents.
_SPESA = ("uscita", ("1", "2", "3", "4"))
_ENTRATE_CORRENTI = ("entrata", ("1", "2", "3"))
SIOPE_INDICATORS: list[dict[str, Any]] = [
    {"key": "spesa_ab", "label": "Spesa per abitante", "unit": "EUR_AB",
     "num": _SPESA, "den": "pop",
     "help": "Pagamenti dei titoli 1-4 (corrente, capitale, attività finanziarie, "
             "rimborso prestiti) divisi per i residenti. Escluse partite di giro e "
             "chiusura delle anticipazioni di tesoreria, che non sono vera spesa."},
    {"key": "entrate_ab", "label": "Incassi per abitante", "unit": "EUR_AB",
     "num": ("entrata", ("1", "2", "3", "4", "5", "6")), "den": "pop",
     "help": "Incassi dei titoli 1-6 divisi per i residenti. Escluse partite di "
             "giro e anticipazioni di tesoreria."},
    {"key": "corrente_ab", "label": "Spesa corrente per abitante", "unit": "EUR_AB",
     "num": ("uscita", ("1",)), "den": "pop",
     "help": "Pagamenti per il funzionamento ordinario: personale, beni e servizi, "
             "trasferimenti, interessi."},
    {"key": "personale_ab", "label": "Personale per abitante", "unit": "EUR_AB",
     "num": ("uscita", ("1.01",)), "den": "pop",
     "help": "Redditi da lavoro dipendente (macroaggregato 1.01) pagati nell'anno."},
    {"key": "beni_servizi_ab", "label": "Beni e servizi per abitante",
     "unit": "EUR_AB", "num": ("uscita", ("1.03",)), "den": "pop",
     "help": "Acquisto di beni e servizi (macroaggregato 1.03): contratti di "
             "servizio, utenze, manutenzioni, appalti."},
    {"key": "investimenti_ab", "label": "Investimenti per abitante",
     "unit": "EUR_AB", "num": ("uscita", ("2.02",)), "den": "pop",
     "help": "Investimenti fissi lordi e acquisto di terreni (macroaggregato "
             "2.02): opere pubbliche, manutenzione straordinaria, mezzi."},
    {"key": "quota_investimenti", "label": "Quota della spesa in conto capitale",
     "unit": "PCT", "num": ("uscita", ("2",)), "den": _SPESA,
     "help": "Spese in conto capitale (titolo 2) sul totale della spesa dei "
             "titoli 1-4."},
    {"key": "interessi_ab", "label": "Interessi sul debito per abitante",
     "unit": "EUR_AB", "num": ("uscita", ("1.07",)), "den": "pop",
     "help": "Interessi passivi pagati (macroaggregato 1.07)."},
    {"key": "rimborso_su_correnti", "label": "Rimborso prestiti su entrate correnti",
     "unit": "PCT", "num": ("uscita", ("4",)), "den": _ENTRATE_CORRENTI,
     "help": "Quota capitale dei prestiti rimborsata (titolo 4) in rapporto alle "
             "entrate correnti incassate (titoli 1-3). Include i rimborsi delle "
             "anticipazioni di liquidità."},
    {"key": "tributi_ab", "label": "Entrate tributarie per abitante",
     "unit": "EUR_AB", "num": ("entrata", ("1",)), "den": "pop",
     "help": "Imposte e tasse incassate (IMU, TARI, addizionale IRPEF, ...) e "
             "fondi perequativi (titolo 1)."},
    {"key": "trasferimenti_ab", "label": "Trasferimenti correnti per abitante",
     "unit": "EUR_AB", "num": ("entrata", ("2",)), "den": "pop",
     "help": "Trasferimenti correnti da Stato, Regione e altri enti (titolo 2)."},
    {"key": "extratributarie_ab", "label": "Entrate extratributarie per abitante",
     "unit": "EUR_AB", "num": ("entrata", ("3",)), "den": "pop",
     "help": "Proventi di servizi e beni, multe, dividendi, interessi attivi "
             "(titolo 3)."},
    {"key": "autonomia", "label": "Autonomia finanziaria", "unit": "PCT",
     "num": ("entrata", ("1", "3")), "den": _ENTRATE_CORRENTI,
     "help": "Entrate proprie (tributarie + extratributarie) sul totale delle "
             "entrate correnti: quanto il Comune si finanzia da sé invece che con "
             "trasferimenti."},
]
