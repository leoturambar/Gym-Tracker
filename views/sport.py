"""
Sport page — every sport besides the gym (running, cycling, swimming, padel, custom sports…).

Views (segmented control bound to ?vista=): Registra (views/sport_log.py),
Attività (views/sport_list.py), Statistiche (views/sport_stats.py). Shared helpers,
session keys and CSS live in views/sport_common.py.

Hand-off keys honoured on arrival (set by other pages before st.switch_page):
- nav_sport_id (str): open the log form with that sport preselected.
- nav_edit_activity_id (int): open that activity in edit mode.
"""
import pandas as pd
import streamlit as st

import ui
from config import get_sports
from data_manager import load_activities
from views import sport_common as sc
from views import sport_list, sport_log, sport_stats

sc.inject_css()
acts = load_activities()
sports = get_sports()
sport_ids = {s["id"] for s in sports}

# ── Hand-off from other pages (before any widget renders) ────────────────────
nav_edit = st.session_state.pop("nav_edit_activity_id", None)
nav_sport = st.session_state.pop("nav_sport_id", None)
if nav_edit is not None:
    try:
        sc.start_edit(int(nav_edit))
        sc.set_view_now("registra")
    except (TypeError, ValueError):
        pass
elif nav_sport is not None:
    st.session_state[sc.K_EDIT] = None
    sc.new_form(nav_sport if nav_sport in sport_ids else None)
    sc.set_view_now("registra")

# Deep link (?vista=statistiche). Read by hand: a widget bound to query params writes its
# formatted label (icon markup included) to the URL, so plain ids would be rejected.
url_view = st.query_params.pop(sc.K_VIEW, None)
if url_view in sc.VIEWS and nav_edit is None and nav_sport is None:
    st.session_state[sc.K_VIEW] = url_view

pending = st.session_state.pop(sc.K_VIEW_PENDING, None)
if pending in sc.VIEWS:
    st.session_state[sc.K_VIEW] = pending
if st.session_state.get(sc.K_VIEW) not in sc.VIEWS:
    st.session_state[sc.K_VIEW] = "registra"


# ── Header ───────────────────────────────────────────────────────────────────
def _subtitle(a: pd.DataFrame) -> str:
    if a.empty:
        return ("Corsa, bici, nuoto, padel e ogni altro sport: registra le tue attività "
                "e segui passo, carico e record.")
    week = a[a["date"] >= sc.monday(sc.today()).strftime("%Y-%m-%d")]
    if not week.empty:
        minutes = float(week["duration_min"].fillna(0).sum())
        return (f"Questa settimana: {ui.plural(len(week), 'attività', 'attività')} "
                f"per {ui.fmt_duration(minutes)} di sport. Continua così!")
    last = sc.last_activity(a)
    title = str(last["title"] or "").strip() or sc.sport_of(last["sport"], sports)["label"]
    return (f"Ultima attività: {title}, {ui.fmt_relative(last['date'])}. "
            f"Che sport fai questa settimana?")


ui.page_header("Sport", subtitle=_subtitle(acts))
sc.show_flash()

view = st.segmented_control(
    "Sezione", sc.VIEWS, key=sc.K_VIEW, required=True,
    format_func=lambda v: sc.VIEW_LABELS[v], label_visibility="collapsed") or "registra"

if view == "attivita":
    sport_list.render(acts, sports)
elif view == "statistiche":
    sport_stats.render(acts, sports)
else:
    sport_log.render(acts, sports)
