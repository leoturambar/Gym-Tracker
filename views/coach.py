"""
Coach — AI analysis of the training data (Patches O'Houlihan).

Flow: backend status chip (llm.llm_status, cached briefly in session_state) →
focus cards (4 analysis modes + free question) → period (same semantics as the
old filter_by_period radio) → "Genera analisi" streams the answer with
st.write_stream(llm.stream_llm(prompt)) and saves it with
data_manager.add_coach_entry → history with copy / delete, plus a preview of
the exact prompt ("Cosa vede il coach"). The system prompt still ends with the
mandatory Dodgeball quote. Backend errors never surface a stack trace: they are
mapped to Italian hints (views/coach_logic.py).

LLM calls always go through the module attribute (llm.stream_llm /
llm.llm_status) so tests can monkeypatch them.
"""
from __future__ import annotations

import itertools
import time
from datetime import date

import streamlit as st

import data_manager as dm
import llm
import metrics
import ui
from views import coach_logic as cl

PROFILE_PAGE = "views/profile.py"
WORKOUT_PAGE = "views/workout.py"
STATUS_TTL_S = 60
HISTORY_PAGE = 8

# ── State ────────────────────────────────────────────────────────────────────

st.session_state.setdefault("coach_focus", "general")
st.session_state.setdefault("coach_period", "all")
st.session_state.setdefault("coach_hist_limit", HISTORY_PAGE)
_nav_focus = st.session_state.pop("nav_coach_focus", None)
if _nav_focus in cl.FOCUS_META:
    st.session_state["coach_focus"] = _nav_focus
    st.session_state["coach_focus_pills"] = _nav_focus

_toast = st.session_state.pop("coach_toast", None)
if _toast:
    st.toast(_toast, icon=":material/check_circle:")


def _set_focus(key: str) -> None:
    st.session_state["coach_focus"] = key
    st.session_state["coach_focus_pills"] = key


def _focus_from_pills() -> None:
    v = st.session_state.get("coach_focus_pills")
    if v:
        st.session_state["coach_focus"] = v


def _recheck() -> None:
    st.session_state.pop("coach_status", None)


def _status() -> dict:
    """Backend status, re-checked every STATUS_TTL_S or when backend/model change."""
    backend, model = llm.get_backend_info()
    cached = st.session_state.get("coach_status")
    if (not cached or cached["key"] != (backend, model)
            or time.time() - cached["t"] > STATUS_TTL_S):
        try:
            ok, detail = llm.llm_status()
        except Exception:                       # never let a status probe break the page
            ok, detail = False, "Non riesco a verificare il backend del coach."
        cached = {"key": (backend, model), "t": time.time(), "ok": bool(ok),
                  "detail": str(detail), "backend": backend, "model": model}
        st.session_state["coach_status"] = cached
    return cached


# ── Dialogs ──────────────────────────────────────────────────────────────────

def _ask_delete(entry_id) -> None:
    st.session_state["coach_delete"] = entry_id


def _close_delete() -> None:
    st.session_state.pop("coach_delete", None)


@st.dialog("Eliminare questa analisi?", icon=":material/delete:", on_dismiss=_close_delete)
def _delete_dialog(entry: dict) -> None:
    st.markdown(f"**{cl.entry_title(entry)}**")
    st.caption("L'analisi verrà rimossa dallo storico. L'operazione non si può annullare.")
    c1, c2 = st.columns(2)
    if c1.button("Annulla", key="coach_del_cancel", width="stretch"):
        _close_delete()
        st.rerun()
    if c2.button("Elimina", key="coach_del_ok", type="primary", width="stretch",
                 icon=":material/delete:"):
        dm.delete_coach_entry(entry["id"])
        if st.session_state.get("coach_current") == entry["id"]:
            st.session_state.pop("coach_current", None)
        _close_delete()
        st.session_state["coach_toast"] = "Analisi eliminata"
        st.rerun()


# ── Render helpers ───────────────────────────────────────────────────────────

def _copy_popover(text: str, key: str) -> None:
    with st.popover("Copia testo", icon=":material/content_copy:", key=key):
        st.caption("Usa l'icona in alto a destra del riquadro per copiare.")
        st.code(text, language=None, wrap_lines=True, height=320)


def _answer_header(entry: dict) -> None:
    st.html(cl.answer_header_html(entry))


def _render_saved_answer(entry: dict) -> None:
    with ui.card("coach_answer"):
        _answer_header(entry)
        if entry.get("question"):
            ui.callout(entry["question"], title="La tua domanda", tone="neutral", icon="chat")
        st.markdown(cl.md_safe(entry.get("text", "")))
        with st.container(horizontal=True, gap="small"):
            _copy_popover(entry.get("text", ""), key="coach_copy_current")
            if st.button("Chiudi", key="coach_close_current", icon=":material/close:",
                         type="tertiary"):
                st.session_state.pop("coach_current", None)
                st.rerun()


# ── Data ─────────────────────────────────────────────────────────────────────

settings = dm.load_settings()
df_raw = dm.load_sessions()
df_all = metrics.enrich_with_bodyweight(df_raw) if not df_raw.empty else df_raw
acts_all = dm.load_activities()
history = dm.load_coach_history()
status = _status()
has_data = not df_all.empty or not acts_all.empty

# ── Header + status ──────────────────────────────────────────────────────────

ui.page_header("Coach",
               subtitle="Patches O'Houlihan legge i tuoi allenamenti e ti risponde numeri alla "
                        "mano. E chiude sempre con una perla di Dodgeball.",
               eyebrow="Il tuo coach AI")

with st.container(horizontal=True, vertical_alignment="center", gap="small"):
    if status["ok"]:
        st.html(ui.badge(f"{cl.backend_label(status['backend'])} · {status['model']}", "good",
                         icon="check_circle") + f' <span class="gt-section-caption">'
                f'{cl.esc(status["detail"])}</span>', width="content")
    else:
        st.html(ui.badge(f"{cl.backend_label(status['backend'])} non raggiungibile", "warn",
                         icon="warning"), width="content")
    st.button("Ricontrolla", key="coach_recheck", on_click=_recheck, type="tertiary",
              icon=":material/refresh:")

if not status["ok"]:
    ui.callout(f"{status['detail']} Puoi cambiare backend e modello in Profilo › Dati.",
               title="Il coach non è raggiungibile", tone="warn")
    st.page_link(PROFILE_PAGE, label="Impostazioni AI in Profilo", icon=":material/settings:")

# ── Ask the coach ────────────────────────────────────────────────────────────

if not has_data:
    ui.empty_state("Il coach ha bisogno di dati",
                   "Registra qualche allenamento (o un'attività sportiva): Patches potrà "
                   "analizzare carichi, equilibrio muscolare e progressi.",
                   icon="psychology", action_label="Registra un allenamento",
                   action_page=WORKOUT_PAGE, action_icon="arrow_forward", key="coach_no_data")
else:
    ui.section("Su cosa vuoi un parere?", icon="psychology",
               caption="Scegli il focus dell'analisi e il periodo da esaminare.")
    focus = st.session_state["coach_focus"]

    # Desktop: focus cards. Phones: compact pills (same state).
    with ui.desktop_only("coach_focus_cards"):
        cols = st.columns(len(cl.FOCUS_ORDER), gap="small")
        for col, key in zip(cols, cl.FOCUS_ORDER):
            icon, title, desc = cl.FOCUS_META[key]
            selected = key == focus
            with col:
                with ui.card(f"coach_focus_{key}", variant="hero" if selected else "default",
                             height="stretch"):
                    st.html(cl.focus_card_html(icon, title, desc))
                    st.button("Selezionato" if selected else "Scegli", key=f"coach_pick_{key}",
                              on_click=_set_focus, args=(key,), width="stretch",
                              type="primary" if selected else "secondary",
                              icon=":material/check:" if selected else None,
                              disabled=selected)
    with ui.mobile_only("coach_focus_pills_box"):
        st.session_state.setdefault("coach_focus_pills", focus)
        st.pills("Focus", cl.FOCUS_ORDER, key="coach_focus_pills", required=True,
                 format_func=lambda k: cl.FOCUS_META[k][1], on_change=_focus_from_pills)
        st.caption(cl.FOCUS_META[focus][2])

    question = ""
    if focus == "question":
        question = st.text_area(
            "La tua domanda", key="coach_question", max_chars=600,
            placeholder="Es. Sto progredendo abbastanza sulla panca? Come incastro la corsa "
                        "con l'allenamento delle gambe?")

    period = st.segmented_control("Periodo", list(cl.PERIODS), key="coach_period",
                                  format_func=lambda k: cl.PERIODS[k], required=True)
    period = period or "all"
    st.caption(cl.PERIOD_HELP[period])

    # Same semantics as the old Analisi AI radio: 'all' → no previous period.
    if period == "all":
        df_cur, df_prev = df_all, None
        acts_cur = acts_all
    else:
        df_cur, df_prev = metrics.filter_by_period(df_all, period)
        acts_cur = metrics.filter_by_period(acts_all, period)[0] if not acts_all.empty else acts_all

    bw_today = dm.get_bodyweight_on(str(date.today()))
    goal = dm.load_goal()
    profile = {
        "bodyweight": round(float(bw_today), 1) if bw_today is not None else "not available",
        "goal": goal or "non specificato",
        "memory": dm.load_memory() or "none",
        "name": str(settings.get("athlete_name") or "").strip(),
    }
    q = question.strip() if focus == "question" else ""
    prompt = llm.build_analysis_prompt(profile, df_cur, df_prev, focus,
                                       acts_cur if len(acts_cur) else None,
                                       question=q or None,
                                       weeks=metrics.period_weeks(period, df_all))

    n_sess = int(df_cur["session_id"].nunique()) if not df_cur.empty else 0
    n_acts = int(len(acts_cur))
    st.caption(cl.context_line(n_sess, n_acts, bw_today, goal))

    reason = None
    if n_sess == 0 and n_acts == 0:
        reason = "Nessun allenamento nel periodo scelto: prova «Tutto» o un periodo più lungo."
    elif focus == "question" and not q:
        reason = "Scrivi la tua domanda per chiedere a Patches."
    if reason:
        ui.callout(reason, tone="info")

    label = "Chiedi a Patches" if focus == "question" else "Genera analisi"
    clicked = st.button(label, key="coach_generate", type="primary",
                        icon=":material/auto_awesome:", disabled=reason is not None)

    if clicked:
        backend, model = llm.get_backend_info()
        chunks: list[str] = []
        errors: list[BaseException] = []
        pending = {"id": 0, "created_at": "", "focus": focus, "period": period,
                   "backend": backend, "model": model, "question": q or None}
        with ui.card("coach_answer"):
            _answer_header(pending)
            if q:
                ui.callout(q, title="La tua domanda", tone="neutral", icon="chat")
            gen = cl.guarded_stream(lambda: llm.stream_llm(prompt), chunks, errors)
            with st.spinner("Patches O'Houlihan sta analizzando i tuoi allenamenti…"):
                first = next(gen, None)
            if first is not None:
                st.write_stream(itertools.chain([first], gen))
            text = "".join(chunks).strip()
            if errors:
                title, hint = cl.error_hint(errors[0], backend, model)
                ui.callout(hint, title=title, tone="crit")
                with st.expander("Dettagli tecnici"):
                    st.caption(cl.error_detail(errors[0]))
                if text:
                    st.caption("La risposta si è interrotta: non è stata salvata nello storico.")
            elif not text:
                ui.callout("Il modello non ha restituito testo. Riprova tra poco o cambia modello "
                           "in Profilo › Dati.", title="Risposta vuota", tone="warn")
            else:
                entry = dm.add_coach_entry(focus, period, backend, model, text,
                                           question=q or None)
                st.session_state["coach_current"] = entry["id"]
                history = dm.load_coach_history()
                with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                    _copy_popover(text, key="coach_copy_new")
                    st.html(ui.badge("Salvata nello storico", "good", icon="bookmark_added"),
                            width="content")
    else:
        current = next((e for e in history if e["id"] == st.session_state.get("coach_current")),
                       None)
        if current:
            _render_saved_answer(current)

    with st.expander("Cosa vede il coach", icon=":material/visibility:"):
        st.caption("Il messaggio esatto inviato al modello (in inglese, i nomi degli esercizi "
                   "restano i tuoi). Le istruzioni di sistema chiedono risposte concrete, "
                   "in italiano, e una citazione finale di Dodgeball.")
        st.code(prompt, language=None, wrap_lines=True, height=380)
        if st.toggle("Mostra anche le istruzioni di sistema", key="coach_show_system"):
            st.code(llm.SYSTEM_PROMPT, language=None, wrap_lines=True)

# ── History ──────────────────────────────────────────────────────────────────

ui.section("Analisi precedenti",
           caption=(f"{ui.plural(len(history), 'analisi salvata', 'analisi salvate')}, "
                    "le più recenti in alto" if history else None),
           icon="history")
if not history:
    ui.empty_state("Ancora nessuna analisi",
                   "Le risposte del coach vengono salvate qui, così puoi rileggerle e "
                   "confrontarle nel tempo.", icon="history")
else:
    current_id = st.session_state.get("coach_current")
    limit = int(st.session_state["coach_hist_limit"])
    for e in history[:limit]:
        icon = cl.FOCUS_META.get(e.get("focus"), cl.FOCUS_META["general"])[0]
        with st.expander(cl.entry_title(e), icon=f":material/{icon}:",
                         key=f"coach_hist_{e['id']}"):
            st.html(cl.entry_badges_html(e))
            if e.get("question"):
                ui.callout(e["question"], title="La tua domanda", tone="neutral", icon="chat")
            if e["id"] == current_id:
                st.caption("È l'analisi aperta qui sopra.")
            else:
                st.markdown(cl.md_safe(e.get("text", "")))
            with st.container(horizontal=True, gap="small"):
                _copy_popover(e.get("text", ""), key=f"coach_copy_{e['id']}")
                st.button("Elimina", key=f"coach_del_{e['id']}", type="tertiary",
                          icon=":material/delete:", on_click=_ask_delete, args=(e["id"],))
    if len(history) > limit:
        if st.button(f"Mostra altre ({len(history) - limit})", key="coach_more",
                     icon=":material/expand_more:"):
            st.session_state["coach_hist_limit"] = limit + HISTORY_PAGE
            st.rerun()

_to_delete = st.session_state.get("coach_delete")
if _to_delete is not None:
    _entry = next((e for e in history if e["id"] == _to_delete), None)
    if _entry is None:
        _close_delete()
    else:
        _delete_dialog(_entry)
