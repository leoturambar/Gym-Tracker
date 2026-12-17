"""
Allenamento page — fast, forgiving workout logging (Registra) and the session
history (Storico).

Hand-off keys honoured (set by other pages before st.switch_page):
  nav_workout_day_id   (int, 0 = free workout) → open the logger on that day
  nav_edit_session_id  (int)                   → open that session in edit mode
The in-progress workout lives in workout_draft.json (data_manager.save_draft),
so it survives page switches, reloads and the phone locking. Logic is split in
views/workout_common.py (state), workout_logger.py and workout_history.py.
"""
from datetime import date

import streamlit as st

import ui
from views import workout_common as wc
from views import workout_history as wh
from views import workout_logger as wl

VIEWS = ["Registra", "Storico"]
VIEW_LABELS = {"Registra": ":material/edit_note: Registra", "Storico": ":material/history: Storico"}

ss = st.session_state
wc.inject_css()

# ── Hand-off from other pages ────────────────────────────────────────────────
nav_day = ss.pop('nav_workout_day_id', None)
nav_edit = ss.pop('nav_edit_session_id', None)

if nav_edit is not None:
    edit_state = wc.build_edit_state(wc.as_int(nav_edit) or 0)
    if edit_state is None:
        ss[wc.TOAST_KEY] = ("Allenamento non trovato: forse è stato eliminato.", ":material/error:")
    else:
        ss[wc.EDIT_KEY] = edit_state
        ss[wc.VIEW_NEXT_KEY] = "Registra"
        nav_day = None
if nav_day is not None:
    ss[wc.VIEW_NEXT_KEY] = "Registra"

if wc.VIEW_NEXT_KEY in ss:
    ss[wc.VIEW_KEY] = ss.pop(wc.VIEW_NEXT_KEY)
if ss.get(wc.VIEW_KEY) not in VIEWS:
    ss[wc.VIEW_KEY] = "Registra"
view = ss[wc.VIEW_KEY]

ctx = None
if view == "Registra":
    if nav_day is not None:
        ss.pop(wc.EDIT_KEY, None)
    ctx = wl.build_ctx()
    if nav_day is not None:
        wl.handle_nav_day(wc.as_int(nav_day) or 0, ctx)

# ── Header ───────────────────────────────────────────────────────────────────
if view == "Registra":
    draft = wc.draft_on_disk()
    if ss.get(wc.EDIT_KEY):
        subtitle = "Stai modificando un allenamento già salvato."
    elif draft is not None:
        subtitle = (f"In corso: {wc.day_title(draft['day_id'], draft['day_name'])}. "
                    "Tutto viene salvato mentre scrivi.")
    else:
        subtitle = ctx['suggestion_reason'] if ctx else None
else:
    subtitle = "Tutte le tue sessioni, con dettagli, volume e record."
ui.page_header("Allenamento", subtitle=subtitle,
               eyebrow=ui.fmt_date(date.today(), "long").capitalize())

st.segmented_control("Sezione", VIEWS, format_func=VIEW_LABELS.get, required=True,
                     key=wc.VIEW_KEY, label_visibility="collapsed")

toast = ss.pop(wc.TOAST_KEY, None)
if toast:
    st.toast(toast[0], icon=toast[1])

summary = ss.get(wc.SUMMARY_KEY)
if summary:
    wl.celebrate_if_needed(summary)
    wl.summary_dialog(summary)

# ── Body ─────────────────────────────────────────────────────────────────────
if view == "Registra":
    wl.render(ctx)
else:
    wh.render(wh.build_ctx())
