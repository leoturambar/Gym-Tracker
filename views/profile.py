"""
Profilo page — settings and data, tidy. Four tabs (only the open one runs):

  Profilo   athlete name, goal, weekly target, persistent notes for the coach,
            bodyweight log (views/profile_athlete.py)
  Schede    routine editor on library.* (views/profile_routines.py)
  Esercizi  exercise library, add / edit dialog, ExRx enrichment (views/profile_library.py)
  Dati      coach AI settings, backup, Hevy import + mapping (views/profile_data.py)

Hand-off: set st.session_state['nav_profile_tab'] to 'profilo' | 'schede' |
'esercizi' | 'dati' before st.switch_page("views/profile.py"), or link with
query_params={'sez': 'dati'}. Dialogs are opened through a session_state flag
(views/profile_common.py) and rendered after the tabs.
"""
import streamlit as st

import data_manager as dm
import llm
import ui
from views import profile_athlete, profile_data, profile_library, profile_routines
from views.profile_common import close_dialog, current_dialog, inject_page_css, show_flash

_TABS = [
    ("profilo",  ":material/person: Profilo"),
    ("schede",   ":material/event_note: Schede"),
    ("esercizi", ":material/menu_book: Esercizi"),
    ("dati",     ":material/database: Dati"),
]
_BY_SLUG = dict(_TABS)
_BY_LABEL = {label: slug for slug, label in _TABS}


def _on_tab_change() -> None:
    slug = _BY_LABEL.get(st.session_state.get("pf_tabs"), "profilo")
    st.session_state["pf_tab"] = slug
    st.session_state["pf_tab_qp"] = slug
    st.query_params["sez"] = slug


def _active_tab() -> str:
    """Active tab slug: hand-off key > new ?sez= query param > last tab > 'profilo'."""
    ss = st.session_state
    nav = ss.pop("nav_profile_tab", None)
    nav = str(nav).lower() if nav else None
    qp = st.query_params.get("sez")
    if nav in _BY_SLUG:
        ss["pf_tab"] = nav
    elif qp in _BY_SLUG and qp != ss.get("pf_tab_qp"):
        ss["pf_tab"] = qp
        ss["pf_tab_qp"] = qp
    slug = ss.get("pf_tab") if ss.get("pf_tab") in _BY_SLUG else "profilo"
    ss["pf_tab"] = slug
    return slug


inject_page_css()
show_flash()

settings = dm.load_settings()
athlete = str(settings.get("athlete_name") or "").strip()
ui.page_header("Profilo", eyebrow=athlete or "Il tuo spazio",
               subtitle="Chi sei, come ti alleni e i tuoi dati: profilo, schede, "
                        "libreria esercizi, importazioni e backup.")

goal = dm.load_goal()
backend, model = llm.get_backend_info()
try:
    target = int(settings.get("weekly_target") or 4)
except (TypeError, ValueError):
    target = 4
ui.chip_row([
    {"label": goal.split(" (")[0] if goal else "Obiettivo da scegliere", "icon": "flag",
     "tone": "accent" if goal else "neutral"},
    {"label": f"{target} allenamenti a settimana", "icon": "event_repeat"},
    {"label": f"Coach: {'Claude' if backend == 'claude' else 'Ollama'} · {model}",
     "icon": "psychology"},
])

active = _active_tab()
st.session_state["pf_tabs"] = _BY_SLUG[active]
tabs = st.tabs([label for _, label in _TABS], key="pf_tabs", on_change=_on_tab_change)
renderers = {
    "profilo":  lambda: profile_athlete.render(settings),
    "schede":   profile_routines.render,
    "esercizi": profile_library.render,
    "dati":     profile_data.render,
}
for (slug, _), tab in zip(_TABS, tabs):
    # Lazy tabs: only the open one runs (tab.open is None if state tracking is off).
    if tab.open is False:
        continue
    with tab:
        renderers[slug]()

# Pending dialog last: when it closes with st.rerun() every tab widget has already
# been drawn in this run, so none of their state is dropped as stale.
_dlg = current_dialog()
if _dlg:
    for _mod in (profile_athlete, profile_routines, profile_library):
        if _mod.render_dialog(_dlg):
            break
    else:
        close_dialog()
