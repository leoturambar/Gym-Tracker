"""
Profilo > Esercizi tab: exercise library browser (search + filters, muscle split
mini bars, source badge, logged sessions), the add / edit exercise dialog (every
field, rename with history warning, muscles read from a pasted ExRx link, AI muscle
suggestion, live sum badge, delete with archive explanation) and the ExRx enrichment
tool with its status table.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import data_manager as dm
import library
import llm
import ui
from views.profile_common import (SOURCE_LABELS_IT, TYPE_SHORT_IT, close_dialog, data_changed,
                                  day_options, done, flash, muscle_key_color, ns_for,
                                  open_dialog, reset_keys)

_esc = html.escape
_PAGE = 30
_IT_TO_KEY = {v: k for k, v in library.MUSCLE_KEY_LABELS.items()}


# ── Helpers ───────────────────────────────────────────────────────────────────

def exercise_usage(sessions: pd.DataFrame) -> tuple[dict, dict]:
    """({exercise: logged sessions}, {exercise: last date}) from non-skipped rows."""
    if sessions.empty:
        return {}, {}
    s = sessions[~sessions['skipped'].astype(bool)]
    g = s.groupby('exercise')
    return g['session_id'].nunique().to_dict(), g['date'].max().to_dict()


def effective_weights(rec: dict) -> dict:
    """Muscle weights by key; exercises without weights get an equal split of their groups."""
    m = {k: float(v) for k, v in (rec.get('muscles') or {}).items()
         if k in library.MUSCLE_KEYS and v}
    if m:
        return m
    groups = [g for g in rec.get('muscle_groups') or [] if g in _IT_TO_KEY]
    return {_IT_TO_KEY[g]: round(1.0 / len(groups), 3) for g in groups} if groups else {}


def _split_html(weights: dict) -> str:
    total = sum(weights.values())
    if total <= 0:
        return ""
    segs = "".join(
        f'<i style="width:{weights[k] / total * 100:.2f}%;background:{muscle_key_color(k)}" '
        f'title="{_esc(library.MUSCLE_KEY_LABELS[k])}"></i>'
        for k in library.MUSCLE_KEYS if weights.get(k))
    return f'<div class="gt-pf-split" role="img" aria-label="Ripartizione muscolare">{segs}</div>'


def _split_text(weights: dict) -> str:
    items = sorted(((k, v) for k, v in weights.items() if v), key=lambda kv: -kv[1])
    total = sum(v for _, v in items) or 1.0
    return " · ".join(f"{library.MUSCLE_KEY_LABELS[k]} {ui.fmt_pct(v / total)}" for k, v in items)


def _same_weights(a: dict, b: dict) -> bool:
    keys = set(a) | set(b)
    return all(abs(float(a.get(k, 0) or 0) - float(b.get(k, 0) or 0)) < 0.005 for k in keys)


def _source_badge(rec: dict) -> str:
    src = rec.get('source')
    if src in SOURCE_LABELS_IT:
        label, tone, icon = SOURCE_LABELS_IT[src]
        return ui.badge(label, tone, icon=icon)
    if not rec.get('in_library'):
        return ui.badge("Predefinito", "neutral", icon="lock")
    return ""


def _clamp(v, lo, hi):
    """v clamped into [lo, hi] (None stays None) — keeps number inputs valid."""
    if v is None:
        return None
    try:
        return min(max(type(lo)(v), lo), hi)
    except (TypeError, ValueError):
        return None


# Number-input ranges per exercise type: (default load, reference load)
_DEFAULT_RANGE = {'weighted': (0.0, 500.0), 'weighted_bw': (-100.0, 200.0), 'timed': (0.0, 3600.0)}
_REF_RANGE = (-100.0, 3600.0)
_COEFF_RANGE = (0.05, 5.0)


def _find(name: str) -> dict | None:
    return next((r for r in library.all_exercises(include_archived=True) if r['name'] == name),
                None)


# llm.muscles_from_exrx failure reason → message
_EXRX_ERRORS = {
    'url':      "Questo non è il link di una pagina ExRx: deve iniziare con https://exrx.net/…",
    'download': "Non riesco ad aprire la pagina ExRx: controlla il link e la connessione.",
    'page':     "In questa pagina ExRx non c'è l'elenco dei muscoli: usa il link di un "
                "singolo esercizio.",
    'llm':      "Pagina ExRx letta, ma l'AI non ha restituito i muscoli: controlla il motore "
                "AI in Profilo › Dati e riprova.",
}


# ── Callbacks ─────────────────────────────────────────────────────────────────

def open_editor(name: str | None = None, days: list | None = None) -> None:
    """Open the add / edit dialog with fresh state (usable as an on_click callback)."""
    reset_keys(ns_for(name, "edit"))
    open_dialog("exercise", name=name, days=list(days or []))


def _restore(name: str) -> None:
    library.upsert_exercise({'name': name})
    data_changed()
    flash(f"«{name}» ripristinato nella libreria: aggiungilo a un giorno da Schede.",
          ":material/unarchive:")


# ── Add / edit dialog ─────────────────────────────────────────────────────────

def _init_state(k, rec: dict | None, preset_days: list, codes: list) -> None:
    ss = st.session_state
    rec = rec or {}
    ss[k("name")] = rec.get('name', '')
    ss[k("type")] = rec.get('type') if rec.get('type') in library.EXERCISE_TYPES else 'weighted'
    ss[k("set_type")] = rec.get('set_type') if rec.get('set_type') in library.SET_TYPES \
        else 'standard'
    ss[k("sets")] = _clamp(int(rec.get('sets') or 4), 1, 10)
    ss[k("reps")] = _clamp(int(rec.get('reps') or 10), 1, 50)
    default = rec.get('default')
    ss[k("default")] = float(default) if default not in (None, '') else None
    ss[k("no_amrap")] = bool(rec.get('no_amrap', False))
    ss[k("variants")] = [str(v) for v in rec.get('variants') or []]
    days = rec.get('days') if rec else preset_days
    ss[k("days")] = [c for c in (days or []) if c in codes]
    for f, src in (("ref_load", 'reference_load'), ("ref_coeff", 'reference_bw_coefficient')):
        v = rec.get(src)
        ss[k(f)] = float(v) if v not in (None, '') else None
    ss[k("ref_coeff")] = _clamp(ss[k("ref_coeff")], *_COEFF_RANGE)
    ss[k("ref_load")] = _clamp(ss[k("ref_load")], *_REF_RANGE)
    ss[k("exrx_url")] = rec.get('exrx_url') or ''
    # last link read: a saved one is not read again just because the dialog opens
    ss[k("exrx")] = {'url': ss[k("exrx_url")].strip(), 'status': None, 'muscles': None,
                     'pending': False}
    ss[k("archived")] = bool(rec.get('archived', False))
    weights = effective_weights(rec) if rec else {}
    for m in library.MUSCLE_KEYS:
        ss[k(f"mw_{m}")] = _clamp(round(float(weights.get(m, 0.0)), 2), 0.0, 1.0)
    ss[k("orig_muscles")] = {m: round(float(v), 2) for m, v in weights.items()}
    ss[k("init")] = True


def _exrx_link(k, name: str) -> None:
    """ExRx link field: a new link fills the muscle weights (call before their widgets)."""
    ss = st.session_state
    with st.container(horizontal=True, vertical_alignment="bottom"):
        url = (st.text_input("Link ExRx", key=k("exrx_url"),
                             placeholder="https://exrx.net/WeightExercises/…",
                             help="Incolla il link dell'esercizio e premi Invio: i muscoli si "
                                  "compilano dalla pagina.") or "").strip()
        again = st.button("Rileggi", icon=":material/refresh:", key=k("exrx_btn"),
                          type="tertiary", disabled=not url,
                          help="Legge di nuovo la pagina e sostituisce i valori qui sotto.")
    box = ss[k("exrx")]
    if not url:
        box.update(url='', status=None)
    elif again or url != box['url']:
        with st.spinner("Lettura dei muscoli da ExRx…"):
            muscles, status = llm.muscles_from_exrx(name, url)
            # Mutated in place, before any other st call: a click made while the page was
            # being read (e.g. "Crea esercizio") reruns the script right after this line,
            # and that run must find the result instead of an empty form.
            box.update(url=url, status=status, muscles=muscles, pending=bool(muscles))
    if box['pending']:
        for m in library.MUSCLE_KEYS:
            ss[k(f"mw_{m}")] = float(box['muscles'].get(m, 0.0))
        box['pending'] = False
        st.toast("Muscoli compilati da ExRx: controlla i valori e salva.",
                 icon=":material/travel_explore:")
    if box['status'] in _EXRX_ERRORS:
        st.warning(_EXRX_ERRORS[box['status']], icon=":material/warning:")


def _muscle_block(k, name: str, ex_type: str) -> dict:
    ss = st.session_state
    st.markdown("**Muscoli coinvolti**")
    st.caption("Quota di lavoro di ogni muscolo: la somma deve fare 1.")
    _exrx_link(k, name)
    with st.container(horizontal=True, vertical_alignment="center"):
        badge_slot = st.empty()
        ai = st.button("Suggerisci con AI", icon=":material/auto_awesome:", key=k("ai_btn"),
                       disabled=not (name or "").strip(),
                       help="Il coach AI stima i muscoli coinvolti dal nome dell'esercizio.")
        norm = st.button("Normalizza a 1", icon=":material/balance:", key=k("norm_btn"),
                         type="tertiary")
    if ai:
        with st.spinner("Calcolo dei contributi muscolari…"):
            res = llm.suggest_muscles(name.strip(), ex_type)
        if res:
            vals = {m: round(float(res.get(m, 0.0)), 2) for m in library.MUSCLE_KEYS}
            for m, v in vals.items():
                ss[k(f"mw_{m}")] = v
            ss[k("ai_values")] = {m: v for m, v in vals.items() if v > 0}
            st.toast("Suggerimento applicato: controlla i valori e salva.",
                     icon=":material/auto_awesome:")
        else:
            st.warning("Impossibile ottenere suggerimenti. Inserisci i pesi manualmente "
                       "(o controlla il motore AI in Profilo › Dati).", icon=":material/warning:")
    if norm:
        cur = {m: float(ss.get(k(f"mw_{m}")) or 0.0) for m in library.MUSCLE_KEYS}
        total = sum(cur.values())
        if total > 0:
            vals = {m: round(v / total, 2) for m, v in cur.items()}
            top = max(vals, key=vals.get)
            vals[top] = round(vals[top] + 1.0 - sum(vals.values()), 2)
            for m, v in vals.items():
                ss[k(f"mw_{m}")] = v
    weights = {}
    with st.container(horizontal=True, gap="small"):
        for m in library.MUSCLE_KEYS:
            weights[m] = float(st.number_input(
                library.MUSCLE_KEY_LABELS[m], min_value=0.0, max_value=1.0, step=0.05,
                format="%.2f", key=k(f"mw_{m}"), width=128) or 0.0)
    total = sum(weights.values())
    if total <= 0:
        b = ui.badge("Nessun muscolo: non conterà nell'analisi muscolare", "neutral", icon="info")
    elif abs(total - 1.0) < 0.05:
        b = ui.badge(f"Somma {ui.fmt_num(total, 2)} · corretta", "good", icon="check_circle")
    else:
        b = ui.badge(f"Somma {ui.fmt_num(total, 2)} · deve essere 1", "warn", icon="warning")
    badge_slot.html(b)
    return {m: round(v, 3) for m, v in weights.items() if v > 0}


def _editor(name: str | None, preset_days: list) -> None:
    ss = st.session_state
    rec = _find(name) if name else None
    if name and rec is None:
        st.info("Questo esercizio non esiste più.")
        if st.button("Chiudi", key="pf_ex_missing_close"):
            close_dialog()
            st.rerun()
        return
    ns = ns_for(name, "edit")

    def k(field: str) -> str:
        return f"{ns}_{field}"

    codes, labels = day_options()
    if not ss.get(k("init")):
        _init_state(k, rec, preset_days, codes)
    sessions = dm.load_sessions()
    counts, _ = exercise_usage(sessions)
    logged = int(counts.get(name, 0)) if name else 0

    if rec is not None:
        head = [_source_badge(rec), ui.badge(ui.plural(logged, "sessione registrata",
                                                       "sessioni registrate"), "neutral",
                                             icon="history")]
        if rec.get('archived'):
            head.append(ui.badge("Archiviato", "warn", icon="inventory_2"))
        st.html(" ".join(h for h in head if h))

    st.text_input("Nome", key=k("name"), max_chars=60, placeholder="Es. Panca piana bilanciere")
    new_name = (ss.get(k("name")) or "").strip()
    if name and new_name and new_name != name:
        ui.callout(f"Anche lo storico passa al nuovo nome: {ui.plural(logged, 'sessione', 'sessioni')} "
                   f"registrate con «{name}» e le voci della mappatura Hevy verranno aggiornate.",
                   title="Rinomina", tone="warn")

    c1, c2 = st.columns(2)
    with c1:
        ex_type = st.selectbox("Tipo", library.EXERCISE_TYPES, key=k("type"),
                               format_func=lambda t: library.TYPE_LABELS_IT.get(t, t))
    with c2:
        st.selectbox("Modalità serie predefinita", library.SET_TYPES, key=k("set_type"),
                     format_func=lambda t: library.SET_TYPE_LABELS_IT.get(t, t))

    if ex_type in _DEFAULT_RANGE:
        ss[k("default")] = _clamp(ss.get(k("default")), *_DEFAULT_RANGE[ex_type])
    c1, c2, c3 = st.columns(3)
    with c1:
        st.number_input("Serie", min_value=1, max_value=10, step=1, key=k("sets"))
    with c2:
        if ex_type != 'timed':
            st.number_input("Ripetizioni", min_value=1, max_value=50, step=1, key=k("reps"))
    with c3:
        if ex_type == 'weighted':
            st.number_input("Carico predefinito (kg)", min_value=0.0, max_value=500.0, step=0.5,
                            value=None, key=k("default"), placeholder="—")
        elif ex_type == 'weighted_bw':
            st.number_input("Zavorra predefinita (kg)", min_value=-100.0, max_value=200.0,
                            step=0.5, value=None, key=k("default"), placeholder="—",
                            help="Negativa = assistenza (es. −10 per le trazioni assistite).")
        elif ex_type == 'timed':
            st.number_input("Durata predefinita (s)", min_value=0.0, max_value=3600.0, step=5.0,
                            value=None, key=k("default"), placeholder="—")
    st.checkbox("Niente serie a cedimento (disattiva AMRAP)", key=k("no_amrap"))
    st.multiselect("Varianti", options=list(ss.get(k("variants")) or []), key=k("variants"),
                   accept_new_options=True, placeholder="Es. presa neutra, presa larga…",
                   help="Scrivi una variante e premi Invio per aggiungerla.")
    st.multiselect("Giorni della scheda", codes, key=k("days"),
                   format_func=lambda c: labels.get(c, c),
                   placeholder="Nessun giorno: resta solo in libreria")

    muscles = _muscle_block(k, new_name, ex_type)

    if ex_type in ('weighted', 'weighted_bw', 'timed'):
        with st.expander("Valori di riferimento", icon=":material/tune:"):
            st.number_input(
                "Durata di riferimento (s)" if ex_type == 'timed' else "Carico di riferimento (kg)",
                min_value=_REF_RANGE[0], max_value=_REF_RANGE[1], step=0.5, value=None,
                key=k("ref_load"), placeholder="—",
                help="Carico (o durata) tipico di un atleta di riferimento da 75 kg: "
                     "serve a calcolare l'atleta di riferimento nell'analisi. "
                     "0 per le varianti a corpo libero senza zavorra.")
            if ex_type == 'weighted':
                st.number_input(
                    "Coefficiente peso corporeo", min_value=_COEFF_RANGE[0],
                    max_value=_COEFF_RANGE[1], step=0.05, value=None, key=k("ref_coeff"),
                    placeholder="1 (predefinito)",
                    help="Nell'RTV il carico viene diviso per coefficiente × peso corporeo. "
                         "Lascia vuoto per usare 1.")
    if rec is not None and rec.get('archived'):
        st.toggle("Archiviato", key=k("archived"),
                  help="Gli esercizi archiviati non compaiono in libreria e schede, "
                       "ma lo storico resta.")

    confirm = bool(ss.get(k("confirm_del")))
    with st.container(horizontal=True, horizontal_alignment="right", vertical_alignment="center"):
        if rec is not None and not confirm:
            if st.button("Elimina", icon=":material/delete:", type="tertiary", key=k("del_btn")):
                ss[k("confirm_del")] = True
                confirm = True
        if st.button("Annulla", key=k("cancel")):
            # widget state is reset by open_editor() on the next open
            close_dialog()
            st.rerun()
        save = st.button("Salva" if rec is not None else "Crea esercizio", type="primary",
                         icon=":material/save:", key=k("save"), disabled=confirm)

    if confirm and rec is not None:
        if logged:
            msg = (f"«{name}» ha {ui.plural(logged, 'sessione registrata', 'sessioni registrate')}: "
                   "verrà archiviato, non cancellato. Sparisce da libreria e schede, ma lo storico "
                   "e l'analisi restano intatti.")
        else:
            msg = (f"«{name}» verrà tolto dalla libreria e da tutte le schede. Se è un esercizio "
                   "predefinito dell'app viene archiviato, così non ricompare.")
        ui.callout(msg, title="Eliminare l'esercizio?", tone="crit")
        with st.container(horizontal=True, horizontal_alignment="right"):
            if st.button("No, tienilo", key=k("del_no")):
                ss[k("confirm_del")] = False
                st.rerun()
            if st.button("Sì, elimina", type="primary", icon=":material/delete:", key=k("del_ok")):
                res = library.delete_exercise(name)
                # (state reset on next open)
                if res == 'archived':
                    why = (f"ha {ui.plural(logged, 'sessione registrata', 'sessioni registrate')}, "
                           "quindi lo storico resta intatto" if logged
                           else "è un esercizio predefinito dell'app, così non ricompare")
                    done(f"«{name}» archiviato: {why}. Lo ritrovi attivando «Mostra archiviati».",
                         ":material/inventory_2:")
                if res == 'deleted':
                    done(f"«{name}» eliminato dalla libreria.", ":material/delete:")
                done("Esercizio non trovato.", ":material/info:")

    if save:
        _save(k, name, rec, new_name, ex_type, muscles)


def _save(k, name, rec, new_name, ex_type, muscles) -> None:
    ss = st.session_state
    if not new_name:
        st.error("Inserisci il nome dell'esercizio.")
        return
    existing = {r['name']: r for r in library.all_exercises(include_archived=True)}
    if new_name != name and new_name in existing:
        if existing[new_name].get('archived') and name is None:
            st.info(f"«{new_name}» era archiviato: lo ripristino con questi dati.")
        else:
            st.error(f"Esiste già un esercizio chiamato «{new_name}».")
            return

    url = (ss.get(k("exrx_url")) or "").strip()
    exrx = ss[k("exrx")]
    out = {
        'name':     new_name,
        'type':     ex_type,
        'set_type': ss.get(k("set_type")) or 'standard',
        'sets':     int(ss.get(k("sets")) or 4),
        'reps':     int(ss.get(k("reps")) or 10),
        'no_amrap': bool(ss.get(k("no_amrap"))),
        'variants': [str(v).strip() for v in ss.get(k("variants")) or [] if str(v).strip()],
        'day_ids':  list(ss.get(k("days")) or []),
        'muscles':  muscles,
        'exrx_url': llm.normalize_exrx_url(url) or url or None,
    }
    default = ss.get(k("default"))
    out['default'] = (float(default) if default is not None
                      and ex_type in ('weighted', 'weighted_bw', 'timed') else None)
    if ex_type in ('weighted', 'weighted_bw', 'timed'):
        out['reference_load'] = ss.get(k("ref_load"))
    if ex_type == 'weighted':
        out['reference_bw_coefficient'] = ss.get(k("ref_coeff"))
    if exrx['muscles'] and url == exrx['url'] and _same_weights(muscles, exrx['muscles']):
        out['source'] = 'exrx'
    elif not _same_weights(muscles, ss.get(k("orig_muscles")) or {}):
        ai_vals = ss.get(k("ai_values"))
        out['source'] = 'ai' if ai_vals and _same_weights(muscles, ai_vals) else 'manual'
    if rec is not None and rec.get('archived') and ss.get(k("archived"), True):
        out['archived'] = True

    renamed = None
    if name and new_name != name:
        try:
            renamed = library.rename_exercise(name, new_name)
        except (ValueError, KeyError) as e:
            st.error(str(e).strip("'\""))
            return
    try:
        library.upsert_exercise(out)
    except ValueError as e:
        st.error(str(e))
        return
    # (state reset on next open)
    if renamed is not None:
        parts = []
        if renamed.get('sessions'):
            parts.append(f"{ui.plural(renamed['sessions'], 'riga', 'righe')} dello storico")
        if renamed.get('hevy'):
            parts.append(f"{ui.plural(renamed['hevy'], 'voce', 'voci')} della mappatura Hevy")
        extra = f" Aggiornati anche: {' e '.join(parts)}." if parts else ""
        done(f"Rinominato in «{new_name}».{extra}", ":material/drive_file_rename_outline:")
    saved = f"«{new_name}» salvato" if rec is not None else f"«{new_name}» aggiunto alla libreria"
    if not muscles and exrx['status'] in _EXRX_ERRORS:
        done(f"{saved}, ma senza muscoli: il link ExRx non è stato letto.", ":material/warning:")
    done(f"{saved}.")


@st.dialog("Modifica esercizio", width="large", on_dismiss=close_dialog)
def edit_dialog(name: str) -> None:
    _editor(name, [])


@st.dialog("Nuovo esercizio", width="large", on_dismiss=close_dialog)
def new_dialog(preset_days: list) -> None:
    _editor(None, preset_days)


# ── ExRx enrichment ───────────────────────────────────────────────────────────

def _exrx_tool() -> None:
    with st.expander("Arricchimento da ExRx", icon=":material/travel_explore:"):
        st.caption("Seleziona un esercizio, incolla l'URL ExRx corrispondente e avvia "
                   "l'estrazione: i pesi muscolari si aggiornano dall'elenco della pagina.")
        recs = [r for r in library.load_exercises_json() if r.get('name')]
        if not recs:
            st.info("La libreria non ha ancora esercizi salvati: crea o modifica un esercizio "
                    "per poterlo arricchire.", icon=":material/info:")
            return
        names = [r['name'] for r in recs]
        by_name = {r['name']: r for r in recs}
        sel = st.selectbox("Esercizio", names, key="pf_exrx_sel",
                           format_func=lambda n: f"{n} ({by_name[n].get('source') or 'manual'})")
        rec = by_name[sel]
        url_key = f"pf_exrx_url_{ns_for(sel)}"
        pending = st.session_state.pop("pf_exrx_found", None)
        if pending:
            st.session_state[url_key] = pending
        elif url_key not in st.session_state:
            st.session_state[url_key] = rec.get('exrx_url', '') or ''
        url = st.text_input("URL ExRx", key=url_key,
                            placeholder="https://exrx.net/WeightExercises/...")
        with st.container(horizontal=True):
            run = st.button("Arricchisci", icon=":material/search:", type="primary",
                            disabled=not (url or "").strip(), key="pf_exrx_run")
            find = st.button("Trova l'URL", icon=":material/travel_explore:", type="tertiary",
                             key="pf_exrx_find",
                             help="Cerca la pagina ExRx dell'esercizio (ricerca web).")
        if find:
            with st.spinner("Ricerca della pagina ExRx…"):
                found = llm.search_exrx_url(sel)
            if found:
                st.session_state["pf_exrx_found"] = found
                st.rerun()
            st.warning("Nessuna pagina ExRx trovata: incolla l'URL a mano.", icon=":material/warning:")
        if run:
            url = url.strip()
            with st.spinner("Lettura dei muscoli da ExRx…"):
                muscles, status = llm.muscles_from_exrx(sel, url)
            if muscles:
                library.upsert_exercise({'name': sel, 'muscles': muscles, 'source': 'exrx',
                                         'exrx_url': llm.normalize_exrx_url(url)})
                done("Muscoli aggiornati: " + ", ".join(
                    f"{library.MUSCLE_KEY_LABELS.get(m, m)} {ui.fmt_num(v, 2)}"
                    for m, v in muscles.items()), ":material/travel_explore:")
            st.error(_EXRX_ERRORS[status])

        st.markdown("**Stato arricchimento**")
        st.dataframe(
            pd.DataFrame([{'Esercizio': r['name'], 'Fonte': r.get('source') or '—',
                           'URL ExRx': r.get('exrx_url') or None} for r in recs]),
            hide_index=True, width="stretch",
            column_config={"URL ExRx": st.column_config.LinkColumn("URL ExRx")})


# ── Library list ──────────────────────────────────────────────────────────────

def row_key(name: str) -> str:
    """Widget-key suffix of one library row (follows the exercise, not the position)."""
    return ns_for(name, "row")[4:]


def _row(rec: dict, n_logged: int, last: str | None) -> None:
    weights = effective_weights(rec)
    badges = [_source_badge(rec)]
    if rec.get('archived'):
        badges.append(ui.badge("Archiviato", "warn", icon="inventory_2"))
    badges += [ui.badge(c, "neutral") for c in rec.get('days') or []]
    split = _split_html(weights)
    muscles_txt = (_esc(_split_text(weights)) if weights
                   else ("Riscaldamento: non conta nel volume" if rec['type'] == 'excluded'
                         else "Nessun muscolo assegnato"))
    meta = [TYPE_SHORT_IT.get(rec['type'], rec['type'])]
    if rec['type'] not in ('excluded',):
        sets, reps = rec.get('sets') or 4, rec.get('reps') or 10
        meta.append(f"{sets} serie" if rec['type'] == 'timed' else f"{sets}×{reps}")
    meta.append(ui.plural(n_logged, "sessione", "sessioni") if n_logged else "mai registrato")
    if last:
        meta.append(f"ultima {ui.fmt_date(last)}")
    muted = rec['type'] == 'excluded' or rec.get('archived')
    rk = row_key(rec['name'])
    with st.container(horizontal=True, vertical_alignment="center", key=f"pfrow_ex_{rk}"):
        st.html(f'<div class="gt-pf-item{" is-muted" if muted else ""}"><div class="gt-pf-main">'
                f'<div class="gt-pf-name">{_esc(rec["name"])}{"".join(b for b in badges if b)}</div>'
                f'{split}<div class="gt-pf-meta">{muscles_txt}</div>'
                f'<div class="gt-pf-meta">{_esc(" · ".join(meta))}</div></div></div>',
                width="stretch")
        if rec.get('archived'):
            st.button("Ripristina", icon=":material/unarchive:", type="tertiary",
                      key=f"pf_exrest_{rk}", on_click=_restore, args=(rec['name'],))
        st.button("Modifica", icon=":material/edit:", key=f"pf_exedit_{rk}",
                  on_click=open_editor, args=(rec['name'],))


def _matches(rec: dict, q: str, ftype, fmuscle, fday) -> bool:
    if q and q not in rec['name'].casefold():
        return False
    if ftype and rec['type'] != ftype:
        return False
    if fmuscle:
        w = rec.get('muscles') or {}
        if w:
            if not float(w.get(fmuscle) or 0) > 0:
                return False
        elif library.MUSCLE_KEY_LABELS[fmuscle] not in (rec.get('muscle_groups') or []):
            return False
    if fday == "__none__":
        return not rec.get('days')
    if fday and fday not in (rec.get('days') or []):
        return False
    return True


def render() -> None:
    """Render the Esercizi tab."""
    sessions = dm.load_sessions()
    counts, lasts = exercise_usage(sessions)
    codes, labels = day_options()

    with st.container(horizontal=True, vertical_alignment="center"):
        ui.section("Libreria esercizi",
                   caption="Tipo, serie, muscoli e fonte di ogni esercizio: da qui modifichi tutto.",
                   icon="menu_book")
        st.button("Nuovo esercizio", type="primary", icon=":material/add:", key="pf_ex_new",
                  on_click=open_editor)

    c1, c2, c3, c4 = st.columns([3, 2, 2, 2])
    with c1:
        q = st.text_input("Cerca", key="pf_ex_q", placeholder="Cerca per nome…",
                          icon=":material/search:", label_visibility="collapsed")
    with c2:
        ftype = st.selectbox("Tipo", [None] + library.EXERCISE_TYPES, key="pf_ex_type",
                             format_func=lambda t: "Tutti i tipi" if t is None
                             else TYPE_SHORT_IT.get(t, t), label_visibility="collapsed")
    with c3:
        fmuscle = st.selectbox("Muscolo", [None] + library.MUSCLE_KEYS, key="pf_ex_muscle",
                               format_func=lambda m: "Tutti i muscoli" if m is None
                               else library.MUSCLE_KEY_LABELS[m], label_visibility="collapsed")
    with c4:
        fday = st.selectbox("Giorno", [None] + codes + ["__none__"], key="pf_ex_day",
                            format_func=lambda c: "Tutti i giorni" if c is None
                            else "Senza giorno" if c == "__none__" else labels.get(c, c),
                            label_visibility="collapsed")
    with st.container(horizontal=True, vertical_alignment="center"):
        sort = st.segmented_control("Ordina", ["name", "used"], default="name", required=True,
                                    key="pf_ex_sort", label_visibility="collapsed",
                                    format_func={"name": "A–Z", "used": "Più usati"}.get)
        show_arch = st.toggle("Mostra archiviati", key="pf_ex_arch")

    allx = library.all_exercises(include_archived=bool(show_arch))
    query = (q or "").strip().casefold()
    rows = [r for r in allx if _matches(r, query, ftype, fmuscle, fday)]
    if sort == "used":
        rows.sort(key=lambda r: (-int(counts.get(r['name'], 0)), r['name'].casefold()))

    sig = (query, ftype, fmuscle, fday, sort, bool(show_arch))
    if st.session_state.get("pf_ex_sig") != sig:
        st.session_state["pf_ex_sig"] = sig
        st.session_state["pf_ex_show"] = _PAGE
    shown = int(st.session_state.get("pf_ex_show", _PAGE))

    with ui.card("pf_exlist"):
        n_arch = sum(1 for r in rows if r.get('archived'))
        cap = ui.plural(len(rows), "esercizio", "esercizi")
        if n_arch:
            cap += f" · {n_arch} archiviati"
        st.caption(cap)
        if not rows:
            ui.empty_state("Nessun esercizio trovato",
                           "Cambia i filtri o crea un nuovo esercizio.", icon="search_off")
        for rec in rows[:shown]:
            _row(rec, int(counts.get(rec['name'], 0)), lasts.get(rec['name']))
        if len(rows) > shown:
            if st.button(f"Mostra altri ({len(rows) - shown})", icon=":material/expand_more:",
                         type="tertiary", key="pf_ex_more"):
                st.session_state["pf_ex_show"] = shown + _PAGE
                st.rerun()

    _exrx_tool()


def render_dialog(d: dict) -> bool:
    if d.get("kind") != "exercise":
        return False
    if d.get("name"):
        edit_dialog(d["name"])
    else:
        new_dialog(list(d.get("days") or []))
    return True
