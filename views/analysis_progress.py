"""
Analisi · Progressi: personal records / stalls table and the per-exercise view
(load, estimated 1RM, RTV, AMRAP reps and the full list of logged entries).
Records, e1RM and RTV come from metrics (exercise_records, session_e1rm,
row_rtv, pr_flags): nothing is re-derived here.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from library import get_effective_days
from metrics import (STALL_SESSIONS, exercise_progression, exercise_records, pr_flags,
                     row_rtv, session_e1rm)
from views.analysis_common import (Ctx, bodyweight_warning, coach_button, fmt_change, insight,
                                   it_date_axis, it_table, keep, kept, num_fmt, pct_change, preset,
                                   remember)

_STRENGTH = ("weighted", "weighted_bw")
_FILTERS = ("all", "stalled", "active")
_GLYPH = {"good": "★", "info": "✓", "warn": "‖", "neutral": "•"}


def _status(sessions: int, since_pr: int) -> tuple[str, str]:
    """(Italian status label, tone) for a records row."""
    if sessions <= 1:
        return "Prima sessione", "neutral"
    if since_pr >= STALL_SESSIONS:
        return f"Fermo da {since_pr} sessioni", "warn"
    if since_pr == 0:
        return "Record all'ultima sessione", "good"
    return f"Record {ui.plural(since_pr, 'sessione', 'sessioni')} fa", "info"


def _signal_series(df: pd.DataFrame) -> dict:
    """{exercise: [strength signal per session, oldest first]} — same signal as
    exercise_records (best e1RM of the session, load when e1RM is unavailable)."""
    d = df[~df["skipped"].astype(bool) & df["type"].isin(_STRENGTH)].copy()
    if d.empty:
        return {}
    d["e1rm"] = d.apply(session_e1rm, axis=1)
    d["signal"] = pd.to_numeric(d["e1rm"], errors="coerce").fillna(d["value"].astype(float))
    per = (d.groupby(["exercise", "date", "session_id"])["signal"].max()
            .reset_index().sort_values(["date", "session_id"]))
    return {ex: [round(float(v), 1) for v in g["signal"].tolist()[-20:]]
            for ex, g in per.groupby("exercise")}


def _recent_prs(df: pd.DataFrame, prs: pd.Series, today: pd.Timestamp, days: int = 30) -> int:
    if prs.empty:
        return 0
    dates = df.drop_duplicates("session_id").set_index("session_id")["date"]
    hit = prs[prs]
    since = (today - pd.Timedelta(days=days - 1)).strftime("%Y-%m-%d")
    sids = hit.index.get_level_values(0)
    return int(sum(1 for sid in sids if str(dates.get(sid, "")) >= since))


def _records_block(ctx: Ctx, rec: pd.DataFrame, prs: pd.Series) -> None:
    statuses = [_status(int(r.sessions), int(r.since_pr)) for r in rec.itertuples()]
    rec = rec.assign(status=[s for s, _ in statuses], tone=[t for _, t in statuses])
    stalled = rec[(rec["sessions"] > 1) & (rec["since_pr"] >= STALL_SESSIONS)]
    fresh = rec[(rec["sessions"] > 1) & (rec["since_pr"] == 0)]

    ui.stat_tiles([
        {"label": "Esercizi monitorati", "value": len(rec), "dec": 0, "icon": "fitness_center",
         "sub": "con carico"},
        {"label": "Record in 30 giorni", "value": _recent_prs(ctx.df, prs, ctx.today), "dec": 0,
         "icon": "emoji_events", "sub": "nuovi massimi"},
        {"label": "Record all'ultima", "value": len(fresh), "dec": 0, "icon": "trending_up",
         "sub": "esercizi in crescita"},
        {"label": "Da sbloccare", "value": len(stalled), "dec": 0, "icon": "lock_clock",
         "sub": f"fermi da {STALL_SESSIONS}+ sessioni"},
    ])

    if not stalled.empty:
        worst = stalled.sort_values("since_pr", ascending=False).iloc[0]
        lines = [f"{ui.plural(len(stalled), 'esercizio fermo', 'esercizi fermi')} da almeno "
                 f"{STALL_SESSIONS} sessioni: il più lungo è {worst['exercise']} "
                 f"({int(worst['since_pr'])} sessioni).",
                 "Per sbloccarli prova +2,5 kg, una serie AMRAP o una variante."]
        insight(lines, tone="warn", icon="lock_clock")
    elif not fresh.empty:
        insight([f"Nessun esercizio fermo e {ui.plural(len(fresh), 'record', 'record')} "
                 "all'ultima sessione: stai progredendo."], tone="good", icon="emoji_events")

    counts = {"all": len(rec), "stalled": len(stalled), "active": len(rec) - len(stalled)}
    names = {"all": "Tutti", "stalled": "Da sbloccare", "active": "In progresso"}
    keep("an_rec_filter", "all", list(_FILTERS))
    flt = st.segmented_control("Mostra", list(_FILTERS), key="an_rec_filter", required=True,
                               format_func=lambda k: f"{names[k]} ({counts[k]})") or "all"
    remember("an_rec_filter")
    view = rec.sort_values(["since_pr", "exercise"], ascending=[False, True])
    if flt == "stalled":
        view = view[view.index.isin(stalled.index)]
    elif flt == "active":
        view = view[~view.index.isin(stalled.index)]
    if view.empty:
        st.caption("Nessun esercizio in questo filtro.")
        return

    spark = _signal_series(ctx.df)
    labels = list(dict.fromkeys(view["status"]))
    tone_of = dict(zip(rec["status"], rec["tone"]))
    table = pd.DataFrame({
        "Esercizio":     view["exercise"].tolist(),
        "Stato":         [[s] for s in view["status"]],
        "Andamento":     [spark.get(ex, []) for ex in view["exercise"]],
        "1RM stimato":   [ui.fmt_kg(v, 1) for v in view["best_e1rm"]],
        "Carico max":    [ui.fmt_kg(v, 1) for v in view["max_load"]],
        "Sessioni":      view["sessions"].astype(int).tolist(),
        "Ultimo record": [ui.fmt_date(d) for d in view["pr_date"]],
        "Ultima volta":  [ui.fmt_date(d) for d in view["last_date"]],
    })
    ex_names = table["Esercizio"].tolist()

    def _pick() -> None:
        state = st.session_state.get("an_rec_table")
        rows = getattr(getattr(state, "selection", None), "rows", None) or []
        if rows and rows[0] < len(ex_names):
            preset("an_ex", ex_names[rows[0]])

    st.dataframe(
        table, hide_index=True, width="stretch", key="an_rec_table",
        on_select=_pick, selection_mode="single-row",
        column_config={
            "Esercizio": st.column_config.TextColumn(pinned=True, width="medium"),
            "Stato": st.column_config.MultiselectColumn(
                options=labels, width="medium",
                color=[ui.rgba(ui.tone_color(tone_of[s]), 0.28) for s in labels],
                format_func=lambda s: f"{_GLYPH.get(tone_of.get(s, 'neutral'), '•')} {s}"),
            "Andamento": st.column_config.LineChartColumn(
                width="small", help="1RM stimato sessione per sessione (ultime 20)."),
            "1RM stimato": st.column_config.TextColumn(alignment="right"),
            "Carico max": st.column_config.TextColumn(alignment="right"),
            "Sessioni": st.column_config.NumberColumn(format="%d"),
            "Ultimo record": st.column_config.TextColumn(alignment="right"),
            "Ultima volta": st.column_config.TextColumn(alignment="right"),
        })
    st.caption(f"Record = miglior 1RM stimato (Epley; include AMRAP e serie finali più pesanti). "
               f"«Fermo» = {STALL_SESSIONS} o più sessioni senza superarlo. Per gli esercizi con "
               "zavorra o assistenza il 1RM include la quota di peso corporeo che muovi. "
               "Seleziona una riga per aprire l'esercizio qui sotto.")


def _exercise_options(df: pd.DataFrame, rec: pd.DataFrame) -> list:
    """Exercises with logged data first, then the weighted ones of the routine."""
    logged = sorted(rec["exercise"]) if not rec.empty else []
    routine = {e["name"] for d in get_effective_days() for e in d["exercises"]
               if e.get("type") in _STRENGTH}
    options = logged + sorted(routine - set(logged), key=str.casefold)
    pre = kept("an_ex")
    if pre and pre not in options and pre in set(df["exercise"]):
        options.append(pre)
    return options


def _line(x, y, name: str, color: str, hover: str, dash: str | None = None):
    return go.Scatter(x=x, y=y, name=name, mode="lines+markers",
                      line=dict(color=color, dash=dash), marker=dict(color=color),
                      hovertemplate=hover)


def _exercise_view(ctx: Ctx, rec: pd.DataFrame, prs: pd.Series) -> None:
    df = ctx.df
    ui.section("Dettaglio esercizio", caption="Carico, 1RM stimato e volume nel tempo.",
               icon="query_stats")
    options = _exercise_options(df, rec)
    if not options:
        st.caption("Nessun esercizio con carico nella scheda.")
        return
    # default: the most logged exercise (usually a main lift)
    default = (rec.sort_values(["sessions", "exercise"], ascending=[False, True])["exercise"].iloc[0]
               if not rec.empty else options[0])
    keep("an_ex", default, options)
    logged = set(rec["exercise"]) if not rec.empty else set()
    ex = st.selectbox("Esercizio", options, key="an_ex",
                      format_func=lambda n: n if n in logged or n in set(df["exercise"])
                      else f"{n} · nessun dato")
    remember("an_ex")

    prog = exercise_progression(ex, df)
    if prog.empty:
        ui.empty_state("Nessun dato per questo esercizio",
                       "Registralo in un allenamento: qui vedrai carico, 1RM stimato e volume "
                       "nel tempo.", icon="query_stats", action_label="Vai ad Allenamento",
                       action_page="views/workout.py", action_icon="fitness_center",
                       key="an_ex_empty")
        return

    types = df.loc[df["exercise"] == ex, "type"]
    ex_type = types.iloc[-1] if not types.empty else "weighted"
    is_bw = ex_type == "weighted_bw"
    e = pd.to_numeric(prog["e1rm"], errors="coerce").dropna()
    r = rec[rec["exercise"] == ex].iloc[0] if ex in logged else None
    first, last = float(prog["value"].iloc[0]), float(prog["value"].iloc[-1])
    load_label = "Zavorra" if is_bw else "Carico"

    tiles = [
        {"label": "Sessioni", "value": len(prog), "dec": 0, "icon": "event_repeat",
         "sub": f"dal {ui.fmt_date(prog['date'].iloc[0])}"},
        {"label": f"{load_label} attuale", "value": last, "dec": 2, "unit": "kg",
         "icon": "fitness_center",
         "delta": f"{ui.fmt_num(last - first, 1, sign=True)} kg dall'inizio" if len(prog) > 1
         else None, "delta_tone": "neutral"},
        {"label": f"{load_label} massimo", "value": float(prog["value"].max()), "dec": 2,
         "unit": "kg", "icon": "vertical_align_top"},
    ]
    if not e.empty:
        de = float(e.iloc[-1] - e.iloc[0])
        tiles.append({"label": "1RM stimato", "value": float(e.iloc[-1]), "dec": 1, "unit": "kg",
                      "icon": "speed",
                      "delta": f"{ui.fmt_num(de, 1, sign=True)} kg dall'inizio" if len(e) > 1
                      else None,
                      "delta_tone": "good" if de > 0 else "bad" if de < 0 else "neutral",
                      "help": "Epley: carico × (1 + ripetizioni / 30)"
                              + (" · include la quota di peso corporeo mossa" if is_bw else "")})
    else:
        tiles.append({"label": "1RM stimato", "value": None, "icon": "speed",
                      "sub": "serve il peso corporeo" if is_bw else None})
    if r is not None:
        status, tone = _status(int(r["sessions"]), int(r["since_pr"]))
        tiles.append({"label": "Ultimo record", "value": ui.fmt_date(r["pr_date"]),
                      "icon": "emoji_events", "delta": status,
                      "delta_tone": tone if tone != "info" else "neutral"})
    ui.stat_tiles(tiles)

    # insight
    lines, tone = [], "info"
    if r is not None and int(r["sessions"]) > 1:
        n = int(r["since_pr"])
        if n >= STALL_SESSIONS:
            lines.append(f"Nessun nuovo record da {n} sessioni (l'ultimo il "
                         f"{ui.fmt_date(r['pr_date'])}).")
            lines.append("Cambia stimolo: prova +2,5 kg, una serie AMRAP o una variante.")
            tone = "warn"
        elif n == 0:
            lines.append(f"Record all'ultima sessione ({ui.fmt_date(r['last_date'])}): continua così.")
            tone = "good"
        else:
            lines.append(f"Ultimo record {ui.fmt_relative(r['pr_date'])} "
                         f"({ui.plural(n, 'sessione', 'sessioni')} fa).")
    if len(e) >= 2:
        ch = pct_change(e.iloc[-1], e.iloc[0])
        lines.append(f"Dalla prima sessione il 1RM stimato è passato da {ui.fmt_kg(e.iloc[0], 1)} "
                     f"a {ui.fmt_kg(e.iloc[-1], 1)} ({fmt_change(ch)}).")
    amrap = prog[(prog["set_type"] == "amrap") & prog["reps_actual"].notna()]
    if not amrap.empty:
        a_last = amrap.iloc[-1]
        lines.append(f"Ultimo AMRAP: {int(a_last['reps_actual'])} ripetizioni a "
                     f"{ui.fmt_kg(a_last['value'])} (obiettivo {int(a_last['reps'])}).")
    insight(lines, tone=tone, icon="insights")

    dates = pd.to_datetime(prog["date"])
    show_e1rm = bool(len(e)) and not is_bw     # weighted_bw e1RM includes bodyweight: other scale
    c1, c2 = st.columns(2)
    with c1:
        with ui.card("an_ex_load"):
            st.markdown(f"**{load_label} e 1RM stimato**" if show_e1rm else f"**{load_label}**")
            fig = go.Figure()
            fig.add_trace(_line(dates, prog["value"], load_label, ui.SERIES[0],
                                f"{load_label}: %{{y:.1f}} kg<extra></extra>"))
            y_all = prog["value"].astype(float)
            if show_e1rm:
                fig.add_trace(_line(dates, prog["e1rm"], "1RM stimato", ui.SERIES[1],
                                    "1RM stimato: %{y:.1f} kg<extra></extra>", dash="dot"))
                y_all = pd.concat([y_all, e])
            fig.update_yaxes(range=ui.padded_range(y_all), title="kg")
            it_date_axis(fig, dates)
            ui.plot(ui.style_fig(fig, height=300, hovermode="x unified"), key="an_ex_load_fig")
    with c2:
        with ui.card("an_ex_rtv"):
            st.markdown("**RTV per sessione**")
            if float(prog["rtv"].sum()) > 0:
                fig = go.Figure()
                fig.add_trace(_line(dates, prog["rtv"], "RTV", ui.SERIES[2],
                                    "RTV: %{y:.2f}<extra></extra>"))
                fig.update_yaxes(range=ui.padded_range(prog["rtv"]), title="RTV")
                it_date_axis(fig, dates)
                ui.plot(ui.style_fig(fig, height=300, hovermode="x unified", legend=False),
                        key="an_ex_rtv_fig")
            elif not ctx.has_bw:
                bodyweight_warning("Senza peso corporeo l'RTV di questo esercizio vale zero: "
                                   "registralo nel Profilo per vederne il grafico.")
            else:
                st.caption("Nessun volume RTV registrato per questo esercizio.")

    if not amrap.empty:
        with ui.card("an_ex_amrap"):
            st.markdown("**Ripetizioni nella serie AMRAP**")
            ad = pd.to_datetime(amrap["date"])
            fig = go.Figure()
            fig.add_scatter(x=ad, y=amrap["reps_actual"].astype(int), name="AMRAP",
                            mode="lines+markers", line=dict(color=ui.SERIES[3]),
                            marker=dict(color=ui.SERIES[3]),
                            customdata=[ui.fmt_kg(v) for v in amrap["value"]],
                            hovertemplate="AMRAP: %{y} rip. a %{customdata}<extra></extra>")
            target = int(amrap["reps"].mode().iloc[0])
            ui.ref_line(fig, target, "Obiettivo", f"{target} rip.")
            fig.update_yaxes(title="Ripetizioni", rangemode="tozero")
            it_date_axis(fig, ad)
            ui.plot(ui.style_fig(fig, height=260, hovermode="x unified", legend=False),
                    key="an_ex_amrap_fig")
            st.caption("Più ripetizioni allo stesso carico = più forza: quando superi "
                       "l'obiettivo di 2–3 ripetizioni è il momento di aumentare il peso.")

    rows = df[(df["exercise"] == ex) & ~df["skipped"].astype(bool)]
    rows = rows.sort_values(["date", "session_id"], ascending=False)
    with st.expander(f"Tutte le sessioni ({len(rows)})"):
        flags = prs.to_dict() if not prs.empty else {}
        tbl = pd.DataFrame({
            "Data":        [ui.fmt_date(d, "weekday") for d in rows["date"]],
            "Giorno":      [str(v) if isinstance(v, str) else "" for v in rows["day_name"]],
            "Dettaglio":   [ui.format_history_entry(rr) for _, rr in rows.iterrows()],
            "1RM stimato": [session_e1rm(rr) for _, rr in rows.iterrows()],
            "RTV":         [row_rtv(rr) for _, rr in rows.iterrows()],
            "Record":      [bool(flags.get((sid, ex), False)) for sid in rows["session_id"]],
        })
        it_table(tbl, {"1RM stimato": num_fmt(1, "kg"), "RTV": num_fmt(2)},
                 column_config={"Record": st.column_config.CheckboxColumn(
                     help="Nuovo 1RM stimato migliore di tutte le sessioni precedenti")})

    coach_button("Chiedi al coach un piano di progressione", "progression", key="an_prog_coach")


def render_progress(ctx: Ctx) -> None:
    ui.section("Record e stalli", caption="Miglior 1RM stimato di ogni esercizio con carico e "
               "sessioni passate dall'ultimo record.", icon="emoji_events")
    df = ctx.df
    if df.empty:
        ui.empty_state("Ancora nessun allenamento in palestra",
                       "Registra i tuoi esercizi: qui vedrai record personali, stalli e "
                       "progressi nel tempo.", icon="trending_up",
                       action_label="Vai ad Allenamento", action_page="views/workout.py",
                       action_icon="fitness_center", key="an_prog_empty")
        return
    rec = exercise_records(df)
    prs = pr_flags(df)
    if rec.empty:
        st.caption("Nessun esercizio con carico registrato: record e stalli compaiono qui "
                   "appena registri esercizi con pesi.")
    else:
        _records_block(ctx, rec, prs)
    _exercise_view(ctx, rec, prs)
