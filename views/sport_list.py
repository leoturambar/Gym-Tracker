"""
Sport page — "Attività" view: filterable, paginated list of activity cards grouped
by month, with Modifica / Elimina (confirmation dialog) on every card.
"""
from __future__ import annotations

import pandas as pd
import streamlit as st

import data_manager as dm
import metrics
import ui
from config import get_sports
from views import sport_common as sc

PAGE_SIZE = 15
K_PERIOD = "sp_list_period"
K_SPORTS = "sp_list_sports"


def _reset_page() -> None:
    st.session_state[sc.K_LIST_N] = PAGE_SIZE


def _more() -> None:
    st.session_state[sc.K_LIST_N] = int(st.session_state.get(sc.K_LIST_N, PAGE_SIZE)) + PAGE_SIZE


def _clear_filters() -> None:
    st.session_state[K_PERIOD] = "all"
    st.session_state[K_SPORTS] = []
    _reset_page()


@st.dialog("Eliminare l'attività?", icon=":material/delete:")
def confirm_delete(activity_id: int) -> None:
    """Confirmation dialog; deletes the activity and reruns the app on confirm."""
    acts = dm.load_activities()
    match = acts[acts["activity_id"] == int(activity_id)] if not acts.empty else acts
    if match.empty:
        st.write("Questa attività non esiste più.")
        if st.button("Chiudi", width="stretch", key="sp_del_gone"):
            st.rerun()
        return
    row = match.iloc[0]
    sports = get_sports()
    sport = sc.sport_of(row["sport"], sports)
    color = sc.sport_color(row["sport"], sc.sport_slots(acts))
    with ui.card("sp_del_preview", variant="subtle"):
        st.html(sc.activity_html(row, sport, color, relative=False))
    st.html('<div class="gt-sp-hint">L\'attività verrà eliminata definitivamente: '
            'l\'operazione non si può annullare.</div>')
    c1, c2 = st.columns(2)
    if c1.button("Annulla", width="stretch", key="sp_del_no"):
        st.rerun()
    if c2.button("Elimina", type="primary", icon=":material/delete:", width="stretch",
                 key="sp_del_yes"):
        ok = dm.delete_activity(int(activity_id))
        if st.session_state.get(sc.K_EDIT) == int(activity_id):
            sc.stop_edit()
            sc.go_to_view("attivita")
        sc.flash("Attività eliminata." if ok else "L'attività era già stata eliminata.",
                 icon=":material/delete:")
        st.rerun()


def _empty_cta(key: str) -> None:
    with st.container(horizontal=True, horizontal_alignment="center"):
        st.button("Registra un'attività", type="primary", icon=":material/add:",
                  on_click=sc.set_view_now, args=("registra",), key=key)


def _summary_chips(df: pd.DataFrame) -> None:
    n = len(df)
    dur = float(df["duration_min"].fillna(0).sum())
    dist = float(df["distance_km"].fillna(0).sum())
    load = sum(v for v in (metrics.activity_load(r) for _, r in df.iterrows()) if v)
    items = [{"label": ui.plural(n, "attività", "attività"), "icon": "format_list_bulleted"},
             {"label": ui.fmt_duration(dur), "icon": "timer"}]
    if dist > 0:
        items.append({"label": f"{ui.fmt_num(dist, 1)} km", "icon": "straighten"})
    if load > 0:
        items.append({"label": f"Carico {ui.fmt_num(load, 0)}", "icon": "bolt"})
    ui.chip_row(items)


def _month_header(key: str, month_df: pd.DataFrame) -> None:
    ts = pd.Timestamp(key + "-01")
    title = f"{ui.IT_MONTHS[ts.month - 1]} {ts.year}"
    n = len(month_df)
    dur = float(month_df["duration_min"].fillna(0).sum())
    right = f"{ui.plural(n, 'attività', 'attività')} · {ui.fmt_duration(dur)}"
    st.html(f'<div class="gt-sp-month"><span>{sc.esc(title)}</span>'
            f'<span>{sc.esc(right)}</span></div>')


def render(acts: pd.DataFrame, sports: list[dict]) -> None:
    if acts.empty:
        ui.empty_state("Ancora nessuna attività",
                       "Registra la tua prima corsa, partita o uscita in bici: qui troverai "
                       "lo storico completo, con passo, carico e record.",
                       icon="directions_run")
        _empty_cta("sp_list_empty_cta")
        return

    slots = sc.sport_slots(acts)
    present = list(dict.fromkeys(
        slots + metrics.sport_totals(acts)["sport"].tolist()))
    by_id = {s: sc.sport_of(s, sports) for s in present}

    if K_PERIOD not in st.session_state:
        st.session_state[K_PERIOD] = "all"
    if K_SPORTS not in st.session_state:
        st.session_state[K_SPORTS] = []
    st.session_state[K_SPORTS] = [s for s in st.session_state[K_SPORTS] if s in present]

    period = st.segmented_control(
        "Periodo", sc.PERIODS, format_func=lambda p: sc.PERIOD_LABELS[p],
        key=K_PERIOD, required=True, on_change=_reset_page)
    chosen = []
    if len(present) > 1:
        chosen = st.pills("Sport", present, selection_mode="multi",
                          format_func=lambda s: sc.sport_pill(by_id[s]),
                          key=K_SPORTS, on_change=_reset_page,
                          help="Nessuna selezione = tutti gli sport.")

    df = sc.filter_since(acts, sc.period_start(period or "all"))
    if chosen:
        df = df[df["sport"].isin(chosen)]
    if df.empty:
        ui.empty_state("Nessuna attività con questi filtri",
                       "Prova un periodo più lungo o seleziona altri sport.",
                       icon="filter_alt_off")
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.button("Mostra tutto", icon=":material/restart_alt:", on_click=_clear_filters,
                      key="sp_list_reset")
        return

    _summary_chips(df)

    df = df.sort_values(["date", "start_time", "activity_id"], ascending=False)
    df = df.assign(_month=df["date"].str[:7])
    month_groups = {m: g for m, g in df.groupby("_month")}
    records = sc.records_by_activity(metrics.sport_bests(acts))

    limit = int(st.session_state.get(sc.K_LIST_N, PAGE_SIZE))
    current_month = None
    for _, row in df.head(limit).iterrows():
        if row["_month"] != current_month:
            current_month = row["_month"]
            _month_header(current_month, month_groups[current_month])
        aid = int(row["activity_id"])
        sport = by_id.get(row["sport"]) or sc.sport_of(row["sport"], sports)
        with ui.card(f"sp_act_{aid}"):
            st.html(sc.activity_html(row, sport, sc.sport_color(row["sport"], slots),
                                     records.get(aid, [])))
            with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                st.button("Modifica", icon=":material/edit:", type="tertiary",
                          key=f"sp_edit_{aid}", on_click=sc.edit_from_callback, args=(aid,))
                if st.button("Elimina", icon=":material/delete:", type="tertiary",
                             key=f"sp_del_{aid}"):
                    confirm_delete(aid)

    remaining = len(df) - limit
    if remaining > 0:
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.button(f"Mostra altre ({remaining})", icon=":material/expand_more:",
                      on_click=_more, key="sp_list_more")
