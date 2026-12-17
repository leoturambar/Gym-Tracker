"""
Analisi page — deep but readable analytics on the training log.

Segmented navigation (state mirrored in the ?sez= query parameter, so links
work, and remembered when you come back to the page):
  Muscoli   muscle balance vs previous period and reference athlete
  Trend     weekly RTV per muscle + weekly sessions / tonnage
  Costanza  day / week-of-year calendars, gym and sport together
  Progressi records and stalls table + per-exercise progression
  Carico    weekly sRPE load (gym + sports) and ACWR

Hand-off: st.session_state['nav_progress_exercise'] = <exercise> opens
Progressi on that exercise. Sections live in views/analysis_*.py.
"""
import pandas as pd
import streamlit as st

import ui
from data_manager import load_activities, load_sessions
from metrics import enrich_with_bodyweight
from views.analysis_common import Ctx, keep, preset, remember
from views.analysis_consistency import render_consistency, render_load
from views.analysis_muscles import render_muscles, render_trend
from views.analysis_progress import render_progress

SECTIONS = {
    "muscoli":   ("Muscoli", "accessibility_new", render_muscles),
    "trend":     ("Trend", "stacked_bar_chart", render_trend),
    "costanza":  ("Costanza", "calendar_month", render_consistency),
    "progressi": ("Progressi", "trending_up", render_progress),
    "carico":    ("Carico", "speed", render_load),
}
_DEFAULT = "muscoli"

# ── Data (loaded once per run) ────────────────────────────────────────────────
df = load_sessions()
if not df.empty:
    df = enrich_with_bodyweight(df)
acts = load_activities()
has_bw = bool(not df.empty and df["bodyweight"].notna().any())
ctx = Ctx(df=df, acts=acts, has_bw=has_bw, today=pd.Timestamp.today().normalize())

# ── Header ────────────────────────────────────────────────────────────────────
n_sess = int(df["session_id"].nunique()) if not df.empty else 0
n_acts = int(len(acts))
dates = ([df["date"].min()] if n_sess else []) + ([acts["date"].min()] if n_acts else [])
if dates:
    parts = []
    if n_sess:
        parts.append(ui.plural(n_sess, "allenamento in palestra", "allenamenti in palestra"))
    if n_acts:
        parts.append(ui.plural(n_acts, "attività sportiva", "attività sportive"))
    subtitle = f"Dal {ui.fmt_date(min(dates))}: {' e '.join(parts)}."
else:
    subtitle = "Equilibrio muscolare, trend, costanza, progressi e carico."
ui.page_header("Analisi", subtitle=subtitle)

if df.empty and acts.empty:
    ui.empty_state("Niente da analizzare, per ora",
                   "Registra il primo allenamento o la prima attività sportiva: qui troverai "
                   "equilibrio muscolare, trend, costanza, record e carico.",
                   icon="monitoring", action_label="Inizia un allenamento",
                   action_page="views/workout.py", action_icon="fitness_center",
                   key="an_page_empty")
    st.page_link("views/sport.py", label="Oppure registra un'attività sportiva",
                 icon=":material/directions_run:")
else:
    # ── Section navigation ────────────────────────────────────────────────────
    # The section lives in the ?sez= query parameter (shareable links, e.g.
    # /analisi?sez=carico from Oggi) and in a shadow key (remembered when you come
    # back from another page). Not bound with bind="query-params": Streamlit would
    # write the formatted icon label into the URL instead of the plain id.
    nav_ex = st.session_state.pop("nav_progress_exercise", None)
    url_sec = st.query_params.get("sez")
    if nav_ex:
        preset("an_sec", "progressi")
        preset("an_ex", str(nav_ex))
    elif url_sec in SECTIONS and ("an_sec" not in st.session_state
                                  or url_sec != st.session_state.get("_an_sec_url")):
        # a ?sez= this page did not write itself (deep link): it wins
        preset("an_sec", url_sec)
    keep("an_sec", _DEFAULT, list(SECTIONS))
    section = st.segmented_control(
        "Sezione", list(SECTIONS), key="an_sec", required=True,
        format_func=lambda k: f":material/{SECTIONS[k][1]}: {SECTIONS[k][0]}",
        label_visibility="collapsed") or _DEFAULT
    remember("an_sec")
    st.session_state["_an_sec_url"] = section
    if url_sec != section:
        st.query_params["sez"] = section
    SECTIONS[section][2](ctx)
