"""
Profilo > Dati tab: AI coach backend settings, backup downloads, Hevy import
(full port of the old flow: upload, preview new / existing / unassigned, diffs,
import) and the Hevy → app exercise mapping editor.
"""
from __future__ import annotations

import functools
import io
import os
from datetime import date

import pandas as pd
import streamlit as st

import data_manager as dm
import hevy_importer as hi
import library
import llm
import ui
from paths import data_dir, data_path
from views.profile_common import done

_DAY_DEP = "__DAY_DEPENDENT__"
_BACKEND_LABELS = {"ollama": "Ollama (locale)", "claude": "Claude (API Anthropic)"}
_FILE_KEY = "pf_hevy_file"          # {'name', 'data'}: survives tab switches


# ── Coach AI settings ─────────────────────────────────────────────────────────

@st.cache_data(ttl=60, show_spinner=False)
def _ollama_models() -> list[str]:
    return llm.list_ollama_models()


def _ai_settings() -> None:
    with ui.card("pf_ai"):
        ui.section("Coach AI", caption="Il motore che scrive le analisi del coach e suggerisce "
                                       "i muscoli degli esercizi.", icon="psychology")
        backend, model = llm.get_backend_info()
        s = dm.load_settings()
        cur_ollama = s.get('ollama_model') or llm.OLLAMA_MODEL
        cur_claude = s.get('claude_model') or llm.CLAUDE_MODEL
        key_set = bool(os.environ.get("ANTHROPIC_API_KEY", "").strip())
        chips = [{"label": f"In uso: {_BACKEND_LABELS.get(backend, backend)} · {model}",
                  "icon": "memory", "tone": "accent"},
                 {"label": "Chiave API Claude impostata" if key_set
                  else "Chiave API Claude non impostata",
                  "icon": "key" if key_set else "key_off", "tone": "good" if key_set else "neutral"}]
        ui.chip_row(chips)

        models = _ollama_models()
        with st.form("pf_ai_form", border=False):
            be = st.segmented_control("Motore", ["ollama", "claude"], default=backend,
                                      required=True, format_func=_BACKEND_LABELS.get)
            if models:
                opts = list(models) + ([cur_ollama] if cur_ollama not in models else [])
                om = st.selectbox("Modello Ollama", opts, index=opts.index(cur_ollama),
                                  accept_new_options=True,
                                  help="Modelli installati nel tuo Ollama; puoi anche scriverne uno.")
            else:
                om = st.text_input("Modello Ollama", value=cur_ollama,
                                   help="Ollama non risponde ora: scrivi il nome del modello "
                                        "(es. gemma4:12b-it-qat).")
            cm = st.text_input("Modello Claude", value=cur_claude)
            saved = st.form_submit_button("Salva impostazioni", type="primary",
                                          icon=":material/save:")
        if saved:
            om = (om or "").strip() or llm.OLLAMA_MODEL
            cm = (cm or "").strip() or llm.CLAUDE_MODEL
            be = be or backend
            # Values equal to the code defaults are stored as None, so they follow llm.py.
            dm.save_settings({
                'llm_backend':  None if be == llm.LLM_BACKEND else be,
                'ollama_model': None if om == llm.OLLAMA_MODEL else om,
                'claude_model': None if cm == llm.CLAUDE_MODEL else cm,
            })
            done(f"Coach AI: {_BACKEND_LABELS.get(be, be)} · {om if be == 'ollama' else cm}.")

        with st.container(horizontal=True):
            check = st.button("Verifica connessione", icon=":material/network_check:",
                              key="pf_ai_check")
            if st.button("Aggiorna elenco modelli", icon=":material/refresh:", type="tertiary",
                         key="pf_ai_refresh"):
                _ollama_models.clear()
                st.rerun()
        if check:
            with st.spinner("Verifica del motore AI…"):
                ok, detail = llm.llm_status()
            ui.callout(detail, title="Coach pronto" if ok else "Coach non raggiungibile",
                       tone="good" if ok else "warn")
        st.caption("La chiave API di Claude non si inserisce qui: impostala nella variabile "
                   "d'ambiente ANTHROPIC_API_KEY (per esempio in launch.bat) e riavvia l'app. "
                   "Per sicurezza l'app non mostra né salva mai la chiave. Ollama invece gira sul "
                   "tuo computer: avvialo con «ollama serve».")


# ── Backup ────────────────────────────────────────────────────────────────────

def _read_bytes(path: str) -> bytes:
    with open(path, "rb") as f:
        return f.read()


def _backup() -> None:
    with ui.card("pf_backup"):
        ui.section("Backup", caption="Scarica una copia dei tuoi dati e conservala al sicuro.",
                   icon="cloud_download")
        st.download_button(
            "Scarica backup completo (.zip)", data=dm.export_backup_zip,
            file_name=f"gym-tracker-backup-{date.today().isoformat()}.zip",
            mime="application/zip", on_click="ignore", type="primary",
            icon=":material/folder_zip:", width="stretch", key="pf_dl_zip")
        st.caption("Sessioni, peso, attività, esercizi, impostazioni, note e storico del coach.")
        sessions = dm.load_sessions()
        n_sess = int(sessions['session_id'].nunique()) if not sessions.empty else 0
        n_acts = len(dm.load_activities())
        n_bw = len(dm.load_bodyweight())
        files = [("sessions.csv", "Allenamenti", ui.plural(n_sess, "allenamento", "allenamenti")),
                 ("activities.csv", "Attività sportive", ui.plural(n_acts, "attività", "attività")),
                 ("bodyweight.csv", "Peso corporeo", ui.plural(n_bw, "misurazione", "misurazioni"))]
        st.markdown("**File singoli (CSV)**")
        with st.container(horizontal=True):
            for fname, label, sub in files:
                path = data_path(fname)
                st.download_button(
                    f"{label} · {sub}", data=functools.partial(_read_bytes, path),
                    file_name=fname, mime="text/csv", on_click="ignore",
                    icon=":material/download:", disabled=not os.path.exists(path),
                    key=f"pf_dl_{fname}")
        st.caption(f"Cartella dati: {data_dir()}")


# ── Hevy import ───────────────────────────────────────────────────────────────

def _app_exercise_names() -> list[str]:
    return [r['name'] for r in library.all_exercises()]


def _n_mapped(session: dict) -> int:
    return len({e['app_name'] for e in session['exercises']
                if e['app_name'] and not e['is_warmup']})


def _unmapped_names(raw: pd.DataFrame, mapping: dict) -> dict:
    """{hevy exercise name: number of sets in the file} for names with no mapping."""
    if 'exercise_title' not in raw.columns:
        return {}
    names = raw['exercise_title'].dropna().astype(str).str.strip()
    counts = names[~names.isin(set(mapping))].value_counts()
    return {str(k): int(v) for k, v in counts.items() if k}


def _session_line(s: dict) -> str:
    day = s['day_id']
    day_txt = f"{day} · {hi.UNASSIGNED_DAY_NAME}" if day == hi.UNASSIGNED_DAY_ID else day
    parts = [ui.fmt_date(s['date'], 'weekday'), day_txt, s.get('title') or '']
    n = _n_mapped(s)
    parts.append(ui.plural(n, "esercizio", "esercizi"))
    if s.get('duration_min'):
        parts.append(ui.fmt_duration(s['duration_min']))
    line = " · ".join(p for p in parts if p)
    if n == 0:
        line += " · :orange[nessun esercizio mappato: verrà saltata]"
    return line


def _hevy_preview(data: bytes) -> dict | None:
    """Render the import preview; returns {'unmapped': {...}} or None on parse errors."""
    try:
        raw = hi.parse_hevy_csv(io.BytesIO(data))
        sessions = hi.group_into_sessions(raw)
    except Exception as e:  # noqa: BLE001 — any malformed export
        st.error(f"Errore durante la lettura del CSV: {e}", icon=":material/error:")
        return None
    mapping = hi.load_exercise_map()
    unmapped = _unmapped_names(raw, mapping)
    existing, new = hi.find_overlap(sessions, dm.get_session_dates())
    n_all, n_new, n_old = len(sessions), len(new), len(existing)

    ui.stat_tiles([
        {"label": "Nel file", "value": n_all, "dec": 0, "icon": "description",
         "sub": "sessioni trovate"},
        {"label": "Nuove", "value": n_new, "dec": 0, "icon": "add_circle", "sub": "da importare"},
        {"label": "Già presenti", "value": n_old, "dec": 0, "icon": "event_available",
         "sub": "stessa data nell'app"},
        {"label": "Non mappati", "value": len(unmapped), "dec": 0, "icon": "link_off",
         "sub": "esercizi ignorati"},
    ])
    if unmapped:
        verb = "è collegato" if len(unmapped) == 1 else "sono collegati"
        ui.callout(f"{ui.plural(len(unmapped), 'esercizio', 'esercizi')} del file non {verb} "
                   "a un esercizio dell'app e verranno ignorati: collegali nella sezione "
                   "«Mappatura esercizi Hevy» qui sotto.",
                   title="Esercizi non mappati", tone="warn")

    unassigned = [s for s in new if s['day_id'] == hi.UNASSIGNED_DAY_ID]
    if unassigned:
        st.warning(
            f"{len(unassigned)} sessioni senza prefisso D1–D4 nel titolo: verranno importate "
            f"come «{hi.UNASSIGNED_DAY_NAME}» (contano nell'analisi, ma non precompilano nessun "
            "giorno). La Leg press di queste sessioni viene saltata, perché la variante dipende "
            "dal giorno.\n\n"
            + "\n".join(f"- {s['date']} · {s['title']}" for s in unassigned),
            icon=":material/warning:")

    app_df = dm.load_sessions()
    compares = []
    for s in existing:
        rows = app_df[app_df['date'] == s['date']] if not app_df.empty else pd.DataFrame()
        compares.append((s, hi.compare_session(s, rows)))

    c_new, c_old = st.columns(2, gap="medium")
    with c_new:
        st.markdown(f"**:green[Nuove ({n_new})]**")
        if new:
            st.markdown("\n".join(f"- {_session_line(s)}" for s in new))
        else:
            st.caption("Nessuna sessione nuova.")
    with c_old:
        st.markdown(f"**:orange[Già presenti ({n_old})]**")
        if existing:
            lines = []
            for s, cmp_ in compares:
                if cmp_['is_clean']:
                    lines.append(f"- :material/check_circle: {ui.fmt_date(s['date'], 'weekday')} "
                                 f"· {s['day_id']} · identica")
                else:
                    n = len(cmp_['only_in_hevy']) + len(cmp_['only_in_app']) + len(cmp_['load_diffs'])
                    lines.append(f"- :material/warning: {ui.fmt_date(s['date'], 'weekday')} · "
                                 f"{s['day_id']} · {ui.plural(n, 'differenza', 'differenze')}")
            st.markdown("\n".join(lines))
        else:
            st.caption("Nessuna sessione in comune con l'app.")

    for s, cmp_ in compares:
        if cmp_['is_clean']:
            continue
        n = len(cmp_['only_in_hevy']) + len(cmp_['only_in_app']) + len(cmp_['load_diffs'])
        with st.expander(f"{ui.fmt_date(s['date'], 'weekday')} {s['day_id']} — "
                         f"{ui.plural(n, 'differenza', 'differenze')}"):
            if cmp_['only_in_hevy']:
                st.markdown("**Solo in Hevy**\n" + "\n".join(f"- {x}" for x in cmp_['only_in_hevy']))
            if cmp_['only_in_app']:
                st.markdown("**Solo nell'app**\n" + "\n".join(f"- {x}" for x in cmp_['only_in_app']))
            if cmp_['load_diffs']:
                st.markdown("**Carichi diversi**")
                st.dataframe(pd.DataFrame([{'Esercizio': d['exercise'], 'App (kg)': d['app_value'],
                                            'Hevy (kg)': d['hevy_value']}
                                           for d in cmp_['load_diffs']]),
                             hide_index=True, width="stretch")

    if n_new > 0:
        if st.button(f"Importa {ui.plural(n_new, 'sessione nuova', 'sessioni nuove')}",
                     type="primary", icon=":material/download:", key="pf_hevy_import"):
            rows = hi.sessions_to_csv_rows(new, hi.load_exercise_map())
            written = dm.import_hevy_rows(rows)
            if written:
                n_sess = int(rows['session_id'].nunique()) if not rows.empty else 0
                done(f"Importate {ui.plural(written, 'riga', 'righe')} "
                     f"({ui.plural(n_sess, 'sessione', 'sessioni')}) da Hevy.",
                     ":material/download_done:")
            st.info("Nessuna riga da importare: gli esercizi di queste sessioni non sono mappati.",
                    icon=":material/info:")
    elif n_old > 0:
        st.info("Tutte le sessioni sono già presenti.", icon=":material/check_circle:")
    return {"unmapped": unmapped}


def _hevy_import() -> dict | None:
    with ui.card("pf_hevy"):
        ui.section("Importa da Hevy",
                   caption="Carica l'export CSV di Hevy: vedi cosa è nuovo, cosa c'è già e cosa "
                           "cambia prima di importare.", icon="upload_file")
        nonce = int(st.session_state.get("pf_hevy_nonce", 0))
        up = st.file_uploader("Carica CSV Hevy", type="csv", key=f"pf_hevy_up_{nonce}")
        if up is not None:
            st.session_state[_FILE_KEY] = {"name": up.name, "data": up.getvalue()}
        stored = st.session_state.get(_FILE_KEY)
        if not stored:
            st.caption("In Hevy: Profilo › Impostazioni › Esporta dati › Esporta allenamenti. "
                       "I titoli che iniziano con D1–D4 finiscono nel giorno corrispondente.")
            return None
        if up is None:
            with st.container(horizontal=True, vertical_alignment="center"):
                st.caption(f"File in anteprima: {stored['name']}")
                if st.button("Rimuovi", icon=":material/close:", type="tertiary",
                             key="pf_hevy_clear"):
                    st.session_state.pop(_FILE_KEY, None)
                    st.session_state["pf_hevy_nonce"] = nonce + 1
                    st.rerun()
        return _hevy_preview(stored["data"])


# ── Hevy mapping editor ───────────────────────────────────────────────────────

def _mapping_editor(unmapped: dict) -> None:
    with ui.card("pf_hevymap"):
        ui.section("Mappatura esercizi Hevy",
                   caption="Collega i nomi di Hevy agli esercizi dell'app: quelli senza "
                           "collegamento vengono ignorati durante l'importazione.", icon="link")
        mapping = hi.load_exercise_map()
        app_names = _app_exercise_names()

        if unmapped:
            st.markdown(f"**Trovati nel file e non mappati ({len(unmapped)})**")
            with st.form("pf_hevy_unmapped_form", border=False):
                choices = {}
                for i, (hname, n_sets) in enumerate(sorted(unmapped.items())):
                    choices[hname] = st.selectbox(
                        f"{hname} · {ui.plural(n_sets, 'serie', 'serie')}", app_names, index=None,
                        placeholder="Non importare", key=f"pf_hevy_um_{i}")
                sub = st.form_submit_button("Salva collegamenti", type="primary",
                                            icon=":material/link:")
            if sub:
                chosen = {h: a for h, a in choices.items() if a}
                if not chosen:
                    st.toast("Scegli almeno un esercizio da collegare.", icon=":material/info:")
                else:
                    mapping.update(chosen)
                    hi.save_exercise_map(mapping)
                    done(f"{ui.plural(len(chosen), 'esercizio collegato', 'esercizi collegati')}: "
                         "l'anteprima è aggiornata.", ":material/link:")

        known = set(app_names) | {r['name'] for r in library.all_exercises(include_archived=True)}
        broken = sorted(h for h, a in mapping.items() if a != _DAY_DEP and a not in known)
        if broken:
            ui.callout("Questi collegamenti puntano a esercizi che non sono nella libreria: "
                       + ", ".join(f"{h} → {mapping[h]}" for h in broken), tone="warn",
                       title="Collegamenti da controllare")

        with st.expander(f"Tutti i collegamenti ({len(mapping)})", icon=":material/table:"):
            options = sorted(set(app_names) | {a for a in mapping.values() if a}) + [_DAY_DEP]
            options = list(dict.fromkeys(o for o in options if o))
            df = pd.DataFrame(sorted(mapping.items()), columns=["Hevy", "App"])
            with st.form("pf_hevymap_form", border=False):
                edited = st.data_editor(
                    df, num_rows="dynamic", hide_index=True, width="stretch", key="pf_hevymap_ed",
                    column_config={
                        "Hevy": st.column_config.TextColumn("Nome in Hevy", required=True),
                        "App": st.column_config.SelectboxColumn(
                            "Esercizio dell'app", options=options, required=True,
                            format_func=lambda v: "Leg press: dipende dal giorno (D2/D4)"
                            if v == _DAY_DEP else v),
                    })
                sub = st.form_submit_button("Salva mappatura", type="primary",
                                            icon=":material/save:")
            st.caption("Aggiungi una riga in fondo alla tabella; selezionane una e premi il "
                       "cestino per toglierla.")
            if sub:
                new_map = {}
                for _, r in edited.iterrows():
                    h = str(r.get("Hevy") or "").strip()
                    a = str(r.get("App") or "").strip()
                    if h and a and h.lower() != "nan" and a.lower() != "nan":
                        new_map[h] = a
                hi.save_exercise_map(new_map)
                done(f"Mappatura salvata: {ui.plural(len(new_map), 'collegamento', 'collegamenti')}.",
                     ":material/link:")


def render() -> None:
    """Render the Dati tab."""
    c1, c2 = st.columns(2, gap="medium")
    with c1:
        _ai_settings()
    with c2:
        _backup()
    preview = _hevy_import()
    _mapping_editor((preview or {}).get("unmapped") or {})
