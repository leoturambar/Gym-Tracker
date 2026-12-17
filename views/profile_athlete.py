"""
Profilo > Profilo tab: athlete name, goal, weekly target, persistent notes for the
AI coach, bodyweight log (quick add, KPI tiles, chart, history with delete).
"""
from __future__ import annotations

from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data_manager as dm
import ui
from views.profile_common import GOAL_OPTIONS, close_dialog, done, open_dialog

_BW_PAGE = 8          # history rows shown at first
_BW_MORE = 20         # rows added by "Mostra altre"
_RANGES = {"3m": ("3 mesi", 91), "6m": ("6 mesi", 182), "1y": ("1 anno", 365), "all": ("Tutto", None)}


# ── Data ──────────────────────────────────────────────────────────────────────

def bodyweight_frame() -> pd.DataFrame:
    """Bodyweight history as typed rows (date Timestamp, bodyweight float), oldest first."""
    df = dm.load_bodyweight()
    if df.empty:
        return pd.DataFrame({"date": pd.Series(dtype="datetime64[ns]"),
                             "bodyweight": pd.Series(dtype="float64")})
    df = df[["date", "bodyweight"]].copy()
    df["date"] = pd.to_datetime(df["date"].astype(str).str[:10], errors="coerce")
    df["bodyweight"] = pd.to_numeric(df["bodyweight"], errors="coerce")
    df = df.dropna().sort_values("date").drop_duplicates("date", keep="last")
    return df.reset_index(drop=True)


def bodyweight_kpis(bw: pd.DataFrame) -> dict:
    """{current, current_date, delta30, ref_date, min, min_date, max, max_date} (None when unknown)."""
    out = dict.fromkeys(["current", "current_date", "delta30", "ref_date",
                         "min", "min_date", "max", "max_date"])
    if bw.empty:
        return out
    last = bw.iloc[-1]
    out["current"], out["current_date"] = float(last["bodyweight"]), last["date"]
    if len(bw) > 1:
        # Same reference as Oggi: the last reading on or before today − 30 days.
        before = bw[bw["date"] <= pd.Timestamp.today().normalize() - pd.Timedelta(days=30)]
        ref = before.iloc[-1] if not before.empty else bw.iloc[0]
        out["delta30"] = float(last["bodyweight"]) - float(ref["bodyweight"])
        out["ref_date"] = ref["date"]
    i_min, i_max = bw["bodyweight"].idxmin(), bw["bodyweight"].idxmax()
    out["min"], out["min_date"] = float(bw.at[i_min, "bodyweight"]), bw.at[i_min, "date"]
    out["max"], out["max_date"] = float(bw.at[i_max, "bodyweight"]), bw.at[i_max, "date"]
    return out


def _date_ticks(start: pd.Timestamp, end: pd.Timestamp) -> tuple[list, list]:
    """Italian tick values/labels for a date axis (weekly for short spans, monthly otherwise)."""
    span = (end - start).days
    if span <= 62:
        first = start - pd.Timedelta(days=start.weekday())
        vals = list(pd.date_range(first, end + pd.Timedelta(days=1), freq="7D"))
        vals = [v for v in vals if v >= start - pd.Timedelta(days=3)] or [start]
        return vals, [ui.fmt_date(v, "short") for v in vals]
    months = list(pd.date_range(start.to_period("M").to_timestamp(), end, freq="MS"))
    step = 1 if len(months) <= 8 else 2 if len(months) <= 16 else 3 if len(months) <= 30 else 6
    vals = months[::step]
    texts = []
    for i, v in enumerate(vals):
        m = ui.IT_MONTHS_SHORT[v.month - 1]
        texts.append(f"{m} {str(v.year)[2:]}" if (i == 0 or v.month == 1 or step >= 6) else m)
    return vals, texts


# ── Dialogs ───────────────────────────────────────────────────────────────────

@st.dialog("Eliminare la misurazione?", on_dismiss=close_dialog)
def bw_delete_dialog(date_str: str, kg: float) -> None:
    st.markdown(f"Stai per eliminare il peso del **{ui.fmt_date(date_str, 'long')}** "
                f"({ui.fmt_kg(kg, 1)}). L'operazione non si può annullare.")
    st.caption("Per gli allenamenti di quel periodo l'app userà la misurazione più vicina.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Annulla", key="pf_bwdel_cancel"):
            close_dialog()
            st.rerun()
        if st.button("Elimina", type="primary", icon=":material/delete:", key="pf_bwdel_ok"):
            if dm.delete_bodyweight(date_str):
                done(f"Misurazione del {ui.fmt_date(date_str)} eliminata.", ":material/delete:")
            done("La misurazione non esiste più.", ":material/info:")


# ── Sections ──────────────────────────────────────────────────────────────────

def _athlete_card(settings: dict) -> None:
    with ui.card("pf_athlete"):
        ui.section("Atleta", caption="Come ti saluta l'app, cosa insegui e quanto ti alleni.",
                   icon="badge")
        goal_saved = dm.load_goal()
        options = list(GOAL_OPTIONS)
        if goal_saved and goal_saved not in options:
            options.append(goal_saved)          # keep a custom goal instead of overwriting it
        try:
            target_saved = int(settings.get("weekly_target") or 4)
        except (TypeError, ValueError):
            target_saved = 4
        target_saved = min(max(target_saved, 2), 7)
        with st.form("pf_athlete_form", border=False):
            name = st.text_input("Nome", value=str(settings.get("athlete_name") or ""),
                                 max_chars=40, placeholder="Come vuoi che ti chiami l'app?")
            goal = st.selectbox("Obiettivo principale", options,
                                index=options.index(goal_saved) if goal_saved in options else 0)
            target = st.segmented_control(
                "Allenamenti a settimana", list(range(2, 8)), default=target_saved,
                required=True, help="Palestra e sport contano entrambi nell'obiettivo settimanale.")
            sub = st.form_submit_button("Salva profilo", type="primary", icon=":material/save:")
        if sub:
            dm.save_settings({"athlete_name": (name or "").strip(),
                              "weekly_target": int(target or target_saved)})
            dm.save_goal(goal)
            done("Profilo salvato.")


def _notes_card() -> None:
    with ui.card("pf_notes"):
        ui.section("Note persistenti",
                   caption="Infortuni cronici, limitazioni, obiettivi a lungo termine. "
                           "Il coach AI le legge sempre, a ogni analisi, e le rispetta come limiti.",
                   icon="sticky_note_2")
        memory = dm.load_memory()
        with st.form("pf_notes_form", border=False):
            text = st.text_area(
                "Note", value=memory, height=196, label_visibility="collapsed",
                placeholder="Es: spalla sinistra fragile, evitare sovraccarico overhead. "
                            "Obiettivo: trazioni non assistite entro 6 mesi.")
            sub = st.form_submit_button("Salva note", type="primary", icon=":material/save:")
        if sub:
            if (text or "").strip() == memory:
                st.toast("Nessuna modifica alle note.", icon=":material/info:")
            else:
                dm.save_memory((text or "").strip())
                done("Note salvate: il coach le userà dalla prossima analisi.")


def _bw_add_form(bw: pd.DataFrame) -> None:
    last = float(bw.iloc[-1]["bodyweight"]) if not bw.empty else 75.0
    with st.form("pf_bw_form", border=False):
        d = st.date_input("Data", value=date.today(), max_value=date.today() + timedelta(days=1),
                          format="DD/MM/YYYY")
        kg = st.number_input("Peso (kg)", min_value=30.0, max_value=250.0, step=0.1,
                             value=round(last, 1), format="%.1f")
        sub = st.form_submit_button("Salva peso", type="primary", icon=":material/add:",
                                    width="stretch")
    st.caption("Una misurazione per giorno: se la data esiste già, il valore viene aggiornato.")
    if sub:
        ds = d.isoformat()
        existed = bool((bw["date"] == pd.Timestamp(ds)).any()) if not bw.empty else False
        dm.save_bodyweight(round(float(kg), 1), ds)
        verb = "aggiornato" if existed else "salvato"
        done(f"Peso {ui.fmt_kg(kg, 1)} {verb} per il {ui.fmt_date(ds)}.")


def _bw_chart(bw: pd.DataFrame) -> None:
    span = (bw["date"].iloc[-1] - bw["date"].iloc[0]).days if len(bw) > 1 else 0
    default = "1y" if span > 400 else "all"
    # Mirror key: a save in the form above reruns before this widget is drawn,
    # which would otherwise reset the chosen range.
    keep = st.session_state.get("pf_bw_range_keep")
    rng = st.segmented_control("Periodo", list(_RANGES), default=keep if keep in _RANGES else default,
                               required=True, format_func=lambda k: _RANGES[k][0],
                               key="pf_bw_range", label_visibility="collapsed")
    st.session_state["pf_bw_range_keep"] = rng
    days = _RANGES.get(rng or default, _RANGES["all"])[1]
    data = bw if days is None else bw[bw["date"] >= bw["date"].iloc[-1] - pd.Timedelta(days=days)]
    if data.empty:
        data = bw.tail(1)
    fig = go.Figure(go.Scatter(
        x=data["date"], y=data["bodyweight"], mode="lines+markers", name="Peso",
        line=dict(color=ui.SERIES[0], width=2, shape="spline", smoothing=0.4),
        marker=dict(size=8, color=ui.SERIES[0], line=dict(color=ui.SURFACE, width=1.5)),
        customdata=[ui.fmt_date(d, "weekday") for d in data["date"]],
        hovertemplate="%{customdata}<br><b>%{y:.1f} kg</b><extra></extra>"))
    tickvals, ticktext = _date_ticks(data["date"].iloc[0], data["date"].iloc[-1])
    pad = pd.Timedelta(days=max(2, int(((data["date"].iloc[-1] - data["date"].iloc[0]).days) * 0.03)))
    fig.update_xaxes(tickvals=tickvals, ticktext=ticktext,
                     range=[data["date"].iloc[0] - pad, data["date"].iloc[-1] + pad])
    fig.update_yaxes(range=ui.padded_range(data["bodyweight"], pad=0.25), title="kg",
                     tickformat=".1f")
    ui.plot(ui.style_fig(fig, height=280, legend=False), key="pf_bw_chart")


def _bw_history(bw: pd.DataFrame) -> None:
    rows = bw.iloc[::-1].reset_index(drop=True)       # newest first
    shown = int(st.session_state.get("pf_bw_show", _BW_PAGE))
    for i, r in rows.head(shown).iterrows():
        ds = r["date"].strftime("%Y-%m-%d")
        kg = float(r["bodyweight"])
        delta = ""
        if i + 1 < len(rows):
            dv = kg - float(rows.iloc[i + 1]["bodyweight"])
            if abs(dv) >= 0.05:
                delta = ui.badge(f"{ui.fmt_num(dv, 1, sign=True)} kg", "neutral",
                                 icon="arrow_upward" if dv > 0 else "arrow_downward")
            else:
                delta = ui.badge("stabile", "neutral")
        with st.container(horizontal=True, vertical_alignment="center", key=f"pfrow_bw_{ds}"):
            st.html(
                f'<div class="gt-pf-item"><div class="gt-pf-main">'
                f'<div class="gt-pf-name">{ui.fmt_date(ds, "weekday")}</div>'
                f'<div class="gt-pf-meta">{ui.fmt_relative(ds)}</div></div>'
                f'<div class="gt-pf-sum"><span class="gt-pf-kg">{ui.fmt_kg(kg, 1)}</span>'
                f'{delta}</div></div>', width="stretch")
            if st.button("", icon=":material/delete:", type="tertiary", key=f"pf_bwdel_{ds}",
                         help="Elimina questa misurazione"):
                open_dialog("bw_delete", date=ds, kg=kg)
                st.rerun()
    if len(rows) > shown:
        if st.button(f"Mostra altre ({len(rows) - shown})", icon=":material/expand_more:",
                     type="tertiary", key="pf_bw_more"):
            st.session_state["pf_bw_show"] = shown + _BW_MORE
            st.rerun()


def _bodyweight_section() -> None:
    bw = bodyweight_frame()
    ui.section("Peso corporeo",
               caption="Serve a calcolare il volume relativo (RTV) degli esercizi con i pesi: "
                       "aggiornalo ogni settimana o due.", icon="monitor_weight")
    if not bw.empty:
        k = bodyweight_kpis(bw)
        tiles = [{"label": "Attuale", "value": k["current"], "unit": "kg", "icon": "monitor_weight",
                  "sub": f"{ui.fmt_date(k['current_date'])} · {ui.fmt_relative(k['current_date'])}"}]
        if k["delta30"] is not None:
            tiles.append({"label": "30 giorni", "value": ui.fmt_num(k["delta30"], 1, sign=True),
                          "unit": "kg", "icon": "trending_flat",
                          "sub": f"rispetto al {ui.fmt_date(k['ref_date'])}"})
        else:
            tiles.append({"label": "30 giorni", "value": None, "icon": "trending_flat",
                          "sub": "serve un'altra misurazione"})
        tiles += [{"label": "Minimo", "value": k["min"], "unit": "kg", "icon": "south",
                   "sub": ui.fmt_date(k["min_date"])},
                  {"label": "Massimo", "value": k["max"], "unit": "kg", "icon": "north",
                   "sub": ui.fmt_date(k["max_date"])}]
        ui.stat_tiles(tiles)

    c_form, c_chart = st.columns([1, 2], gap="medium")
    with c_form:
        with ui.card("pf_bw_add"):
            st.markdown("**Nuova misurazione**")
            _bw_add_form(bw)
    with c_chart:
        with ui.card("pf_bw_chart"):
            if bw.empty:
                ui.empty_state("Nessuna misurazione",
                               "Registra il tuo peso: il grafico e i calcoli del volume "
                               "relativo partono da qui.", icon="monitor_weight")
            else:
                _bw_chart(bw)
    if not bw.empty:
        with ui.card("pf_bw_hist"):
            st.markdown(f"**Storico** · {ui.plural(len(bw), 'misurazione', 'misurazioni')}")
            _bw_history(bw)


def render(settings: dict) -> None:
    """Render the Profilo tab."""
    c1, c2 = st.columns(2, gap="medium")
    with c1:
        _athlete_card(settings)
    with c2:
        _notes_card()
    _bodyweight_section()


def render_dialog(d: dict) -> bool:
    """Show this tab's dialog for the pending dialog state; True if handled."""
    if d.get("kind") == "bw_delete":
        bw_delete_dialog(d["date"], float(d.get("kg") or 0))
        return True
    return False
