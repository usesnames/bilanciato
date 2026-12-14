"""Dati e metodo: sources, methodology, open data and LLM access."""

from __future__ import annotations

import pandas as pd
import streamlit as st

from src.dashboard.common import page_header, q

SOURCES = [
    ("Rendiconto della gestione del Comune (2016-2025)",
     "Allegati ufficiali al rendiconto, PDF del Comune di Torino; per il 2019 i CSV "
     "in formato aperto. Spese per missione, entrate per titolo, capitoli.",
     "Spese, Entrate"),
    ("Bilancio consolidato del Gruppo (2020-2025)",
     "Allegato 1 alle deliberazioni di approvazione, PDF del Comune di Torino.",
     "Bilancio consolidato, Partecipate"),
    ("Relazioni del Collegio dei revisori dei conti",
     "Tabelle sull'evoluzione dell'indebitamento.", "Debito"),
    ("Bilanci delle partecipate", "Fascicoli di bilancio depositati dalle società.",
     "Partecipate"),
    ("Determinazioni dirigenziali", "Albo pretorio, pubatti.comune.torino.it.",
     "Appalti e contratti"),
    ("BDAP – Banca dati delle amministrazioni pubbliche (RGS/MEF)",
     "Rendiconti armonizzati delle altre città metropolitane; stato patrimoniale "
     "del Comune di Torino.",
     "Spese, Entrate (confronto), Debito"),
    ("SIOPE (Banca d'Italia / RGS), siope.it",
     "Incassi e pagamenti di cassa di tutti i comuni, per voce del piano dei conti.",
     "Torino e le grandi città, Debito"),
    ("OpenCivitas (SOSE / MEF), opencivitas.it",
     "Spesa storica, spesa standard e livello dei servizi per funzione.",
     "Spesa standard"),
    ("MEF – Dipartimento delle Finanze",
     "Redditi e principali variabili IRPEF su base comunale.", "Redditi e IRPEF"),
    ("Popolazione", "Anagrafe del Comune di Torino; ISTAT per le altre città.",
     "valori per abitante"),
]


def page() -> None:
    page_header(
        "Dati e metodo",
        "Da dove vengono i numeri, come sono trattati e come scaricarli o farli leggere "
        "a un assistente AI.")
    t1, t2, t3, t4 = st.tabs([":material/menu_book: Fonti",
                              ":material/rule: Metodo",
                              ":material/smart_toy: Per assistenti AI",
                              ":material/folder_open: Documenti caricati"])
    with t1:
        st.dataframe(pd.DataFrame(SOURCES, columns=["Fonte", "Contenuto", "Dove si usa"]),
                     hide_index=True)
        st.caption("Solo documenti e banche dati ufficiali. Nessun valore è inserito o "
                   "corretto a mano: tutto è estratto in modo automatico e riproducibile.")
    with t2:
        st.markdown(
            "- **Tracciabilità.** Ogni numero riporta il documento e la pagina del PDF "
            "da cui proviene, o il file della banca dati pubblica.\n"
            "- **Cassa e competenza.** *Cassa* = soldi effettivamente incassati o "
            "pagati nell'anno. *Competenza* = obbligazioni sorte nell'anno (impegni, "
            "accertamenti), anche se pagate dopo.\n"
            "- **Voci tecniche.** Partite di giro e anticipazioni di tesoreria entrano "
            "ed escono dalla cassa senza essere vere entrate o spese: nelle pagine "
            "Spese ed Entrate sono escluse per default (si includono da «Opzioni»).\n"
            "- **Verifiche incrociate.** I totali SIOPE di Torino coincidono al "
            "centesimo con incassi e pagamenti del rendiconto 2024 e 2025; il "
            "consolidato pareggia attivo e passivo; i capitoli sommano ai totali per "
            "missione.\n"
            "- **Confronti fra città.** Il gruppo è formato dai comuni con più di 250 "
            "mila abitanti (anagrafica SIOPE). I valori per abitante delle pagine di "
            "confronto usano la stessa popolazione ISTAT per tutte le città.\n"
            "- **Limiti.** OpenCivitas non copre i comuni delle regioni a statuto "
            "speciale (Palermo, Catania). L'IRPEF è per anno d'imposta: il 2024 è "
            "dichiarato nel 2025.")
    with t3:
        st.markdown(
            "Tutti i dati sono pubblicati anche come **sito statico** (HTML, JSON, "
            "CSV e un indice `llms.txt`), che qualunque assistente AI può leggere.\n\n"
            "1. Genera il sito con `make publish` e pubblica la cartella `site/`.\n"
            "2. Chiedi all'assistente: *«Leggi i dati del bilancio di Torino su "
            "&lt;indirizzo&gt;/llms.txt e rispondi citando anno, documento e pagina.»*\n"
            "3. Ogni valore riporta la sua fonte, così la risposta resta verificabile.")
        st.code("make publish        # genera site/\nmake serve-site     # anteprima "
                "locale su :8000", language="bash")
    with t4:
        docs = q("documents")
        st.dataframe(pd.DataFrame(docs)[["year", "document_type", "filename",
                                         "page_count"]].rename(columns={
            "year": "Anno", "document_type": "Tipo", "filename": "File",
            "page_count": "Pagine"}), hide_index=True)
