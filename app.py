"""
Gym Tracker — Streamlit entry point (multipage shell).

Layout: top navigation (st.navigation position="top") with six pages, one file
each in views/:
  Oggi        views/today.py    (default page, app root URL) — daily dashboard
  Allenamento views/workout.py  /allenamento — session logging + history
  Sport       views/sport.py    /sport       — sport activities and training load
  Analisi     views/analysis.py /analisi     — muscle balance, trends, consistency, progression
  Coach       views/coach.py    /coach       — AI coaching
  Profilo     views/profile.py  /profilo     — bodyweight, goals, exercise library, import

This file only does the per-run setup shared by every page: page config, data
files, exercise library reload, global CSS, logo and navigation. All visual
building blocks live in ui.py; the theme lives in .streamlit/config.toml.
"""
import streamlit as st

import ui
from config import reload_exercises
from data_manager import init_files

st.set_page_config(page_title="Gym Tracker", page_icon=ui.FAVICON, layout="wide")

init_files()
# Rebuild DAYS / exercise metadata from exercises.json on every run, so routine
# sync and new exercises take effect without restarting the app.
reload_exercises()

ui.inject_css()
st.logo(ui.logo_path(), size="large")

pages = [
    # The default page is served at the app root (Streamlit ignores url_path for it).
    st.Page("views/today.py", title="Oggi", icon=":material/today:", default=True),
    st.Page("views/workout.py", title="Allenamento", icon=":material/fitness_center:",
            url_path="allenamento"),
    st.Page("views/sport.py", title="Sport", icon=":material/directions_run:",
            url_path="sport"),
    st.Page("views/analysis.py", title="Analisi", icon=":material/monitoring:",
            url_path="analisi"),
    st.Page("views/coach.py", title="Coach", icon=":material/psychology:",
            url_path="coach"),
    st.Page("views/profile.py", title="Profilo", icon=":material/person:",
            url_path="profilo"),
]

pg = st.navigation(pages, position="top")
st.set_page_config(page_title=f"{pg.title} · Gym Tracker")
pg.run()
