"""
Analisi · Muscoli (muscle balance) and Trend (weekly RTV per muscle) sections.

The period maths is a faithful port of the old "Bilancio muscolare": scores are
RTV (or exercises) per calendar week, so periods of different length and the
weekly reference athlete are directly comparable.
"""
from __future__ import annotations

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from config import MUSCLES
from metrics import (compute_muscle_scores, entry_volume_kg, filter_by_period,
                     get_reference_rtv_weekly, period_weeks, weekly_muscle_rtv)
from views.analysis_common import (Ctx, bodyweight_warning, coach_button, fmt_change,
                                   insight, it_table, keep, legend_below,
                                   num_fmt, pct_change, range_text, remember, week_labels)

_METRICS = {"rtv": "Carico relativo (RTV)", "freq": "Frequenza esercizi"}
_PERIODS = {"week": "7 giorni", "month": "Mese", "year": "Anno"}
_ALL = "Tutti"
_PCT_MAX = 2.0     # % of reference: radar and bars stop at 200%, labels keep the real value


# ── Period labels ──────────────────────────────────────────────────────────────

def period_info(period: str, today: pd.Timestamp) -> dict:
    """Labels and date ranges of the current / previous period (same bounds as
    metrics.filter_by_period)."""
    if period == "week":
        cs, ps = today - pd.Timedelta(days=6), today - pd.Timedelta(days=13)
        pe = cs - pd.Timedelta(days=1)
        return {"cur": "Ultimi 7 giorni", "prev": "7 giorni precedenti",
                "cur_range": range_text(cs, today), "prev_range": range_text(ps, pe),
                "vs": "ai 7 giorni precedenti", "when": "negli ultimi 7 giorni"}
    if period == "month":
        cs = today.replace(day=1)
        pe = cs - pd.Timedelta(days=1)
        ps = pe.replace(day=1)
        cur_m, prev_m = ui.IT_MONTHS[cs.month - 1], ui.IT_MONTHS[ps.month - 1]
        return {"cur": f"{cur_m.capitalize()} (in corso)", "prev": prev_m.capitalize(),
                "cur_range": range_text(cs, today), "prev_range": range_text(ps, pe),
                "vs": f"a {prev_m}", "when": f"a {cur_m}"}
    cs = today.replace(month=1, day=1)
    ps = cs.replace(year=cs.year - 1)
    pe = cs - pd.Timedelta(days=1)
    return {"cur": f"{cs.year} (in corso)", "prev": str(ps.year),
            "cur_range": range_text(cs, today), "prev_range": range_text(ps, pe),
            "vs": f"al {ps.year}", "when": f"nel {cs.year}"}


# ── Muscoli ──────────────────────────────────────────────────────────────────

def _muscle_insights(metric: str, a: dict, b: dict, ref: dict, info: dict,
                     has_bw: bool) -> tuple[list, str]:
    total_a, total_b = sum(a.values()), sum(b.values())
    if total_a <= 0:
        return [f"Nessun allenamento registrato {info['when']}: il grafico mostra solo il "
                "periodo precedente."], "neutral"
    lines, tone = [], "info"
    if metric == "rtv" and has_bw and sum(ref.values()) > 0:
        pcts = {m: a[m] / ref[m] for m in MUSCLES if ref.get(m, 0) > 0}
        low = min(pcts, key=pcts.get)
        high = max(pcts, key=pcts.get)
        if pcts[low] >= 0.9:
            lines.append(f"Tutti i gruppi sono almeno al {ui.fmt_pct(pcts[low])} del riferimento: "
                         "equilibrio ottimo.")
            tone = "good"
        else:
            lines.append(f"{low} al {ui.fmt_pct(pcts[low])} del riferimento: "
                         "è il gruppo più indietro.")
            if pcts[low] < 0.5:
                tone = "warn"
        if high != low:
            lines.append(f"{high} è il più allenato ({ui.fmt_pct(pcts[high])}).")
    else:
        unit = "esercizi a settimana" if metric == "freq" else "RTV a settimana"
        hi = max(MUSCLES, key=lambda m: a[m])
        lo = min(MUSCLES, key=lambda m: a[m])
        lines.append(f"Alleni di più {hi} ({ui.fmt_num(a[hi], 1)} {unit}), "
                     f"di meno {lo} ({ui.fmt_num(a[lo], 1)}).")
    ch = pct_change(total_a, total_b)
    if ch is not None:
        what = "Volume" if metric == "rtv" else "Numero di esercizi"
        moves = {m: pct_change(a[m], b[m]) for m in MUSCLES}
        moves = {m: v for m, v in moves.items() if v is not None}
        tail = ""
        if moves:
            up = max(moves, key=moves.get)
            if moves[up] > 0.1:
                tail = f" Cresce di più {up} ({fmt_change(moves[up])})."
        lines.append(f"{what} settimanale {fmt_change(ch)} rispetto {info['vs']}.{tail}")
    return lines, tone


def _radar(a: dict, b: dict, ref: dict | None, info: dict, unit: str) -> go.Figure:
    """
    Muscle radar of the current (a) and previous (b) period.

    With a reference every axis is the % of that muscle's reference volume, so the
    reference athlete is a regular ring at 100%. Raw RTV is not comparable between
    muscles (the routine gives each one a different amount of work): drawn as is,
    the reference would look unbalanced.
    """
    theta = MUSCLES + [MUSCLES[0]]

    def pct(d: dict, m: str) -> float | None:
        return d.get(m, 0.0) / ref[m] if ref.get(m, 0) > 0 else None

    def radius(d: dict, m: str) -> float:
        return min(pct(d, m) or 0.0, _PCT_MAX) if ref else d.get(m, 0.0)

    def hover(d: dict, m: str) -> str:
        raw = f"{ui.fmt_num(d.get(m, 0.0), 2)} {unit}"
        if not ref:
            return raw
        p = pct(d, m)
        return f"{ui.fmt_pct(p) if p is not None else 'nessun riferimento'} · {raw}"

    def series(d: dict) -> dict:
        return dict(r=[radius(d, m) for m in theta], theta=theta,
                    customdata=[hover(d, m) for m in theta])

    fig = go.Figure()
    fig.add_scatterpolar(
        **series(b), name=info["prev"], fill="toself",
        line=dict(color=ui.MUTED, dash="dash", width=2), fillcolor=ui.rgba(ui.MUTED, 0.10),
        hovertemplate=f"%{{theta}}: %{{customdata}}<extra>{info['prev']}</extra>")
    fig.add_scatterpolar(
        **series(a), name=info["cur"], fill="toself",
        line=dict(color=ui.INFO, width=2), fillcolor=ui.rgba(ui.INFO, 0.15),
        hovertemplate=f"%{{theta}}: %{{customdata}}<extra>{info['cur']}</extra>")
    values = [radius(d, m) for d in (a, b) for m in MUSCLES]
    if ref:
        fig.add_scatterpolar(
            r=[1.0] * len(theta), theta=theta, name="Riferimento (100%)", mode="lines",
            customdata=[f"{ui.fmt_num(ref.get(m, 0.0), 2)} {unit}" for m in theta],
            line=dict(color=ui.TEXT2, dash="dot", width=1.5),
            hovertemplate="%{theta}: %{customdata}<extra>Riferimento</extra>")
        values.append(1.0)
    axis_max = (max(values) if any(values) else 1.0) * 1.15
    # Rotated by half a sector: no muscle label sits straight above or below the
    # chart, so the legend under it never collides with an axis label.
    fig.update_polars(radialaxis=dict(range=[0, axis_max], angle=90),
                      angularaxis=dict(direction="clockwise", rotation=90 - 180 / len(MUSCLES)))
    if ref:
        fig.update_polars(radialaxis=dict(tickformat=".0%", dtick=0.25 if axis_max <= 1.5 else 0.5))
    ui.style_fig(fig, height=460, margin=dict(l=56, r=56, t=32, b=76))
    legend_below(fig, y=-0.1)
    return fig


def render_muscles(ctx: Ctx) -> None:
    ui.section("Equilibrio muscolare",
               caption="Quanto lavora ogni gruppo, normalizzato per settimana.",
               icon="accessibility_new")
    df = ctx.df
    if df.empty:
        ui.empty_state("Ancora nessun allenamento in palestra",
                       "Registra il primo allenamento: qui vedrai come si distribuisce il "
                       "lavoro tra i gruppi muscolari.", icon="accessibility_new",
                       action_label="Vai ad Allenamento", action_page="views/workout.py",
                       action_icon="fitness_center", key="an_mus_empty")
        return

    c1, c2, c3 = st.columns([1.15, 1, 1], vertical_alignment="bottom")
    keep("an_metric", "rtv", list(_METRICS))
    metric = c1.segmented_control("Metrica", list(_METRICS), format_func=_METRICS.get,
                                  key="an_metric", required=True) or "rtv"
    remember("an_metric")
    keep("an_period", "week", list(_PERIODS))
    period = c2.segmented_control("Periodo", list(_PERIODS), format_func=_PERIODS.get,
                                  key="an_period", required=True) or "week"
    remember("an_period")
    # Scores are per week, so the weekly reference applies to every period as is.
    ref = get_reference_rtv_weekly()
    can_compare = metric == "rtv" and ctx.has_bw and sum(ref.values()) > 0
    keep("an_ref", True)
    show_ref = c3.toggle("Confronta con il riferimento", key="an_ref",
                         disabled=not can_compare,
                         help="Atleta di riferimento di 75 kg: disponibile solo con la metrica RTV e "
                              "il peso corporeo registrato.")
    remember("an_ref")
    show_ref = bool(show_ref) and can_compare

    if metric == "rtv" and not ctx.has_bw:
        bodyweight_warning()

    today = ctx.today
    info = period_info(period, today)
    cur_w, prev_w = period_weeks(period, df, today)
    df_cur, df_prev = filter_by_period(df, period)
    a = compute_muscle_scores(df_cur, metric, period_weeks=cur_w)
    b = compute_muscle_scores(df_prev, metric, period_weeks=prev_w)
    unit = "RTV/sett." if metric == "rtv" else "esercizi/sett."

    lines, tone = _muscle_insights(metric, a, b, ref, info, ctx.has_bw)
    insight(lines, tone=tone)

    with ui.card("an_mus_main"):
        st.caption(f"{info['cur']}: {info['cur_range']} · {info['prev']}: {info['prev_range']}")
        left, right = st.columns([3, 2], gap="large")
        with left:
            fig = _radar(a, b, ref if show_ref else None, info, unit)
            ui.plot(fig, key="an_mus_radar")
            if show_ref:
                st.caption("Ogni asse è la % del volume di riferimento di quel muscolo: "
                           "l'anello tratteggiato è il 100%.")
        with right:
            if show_ref:
                pcts = {m: (a[m] / ref[m]) if ref.get(m, 0) > 0 else None for m in MUSCLES}
                known = [p for p in pcts.values() if p is not None]
                vmax = min(max(1.25, (max(known) if known else 0) * 1.05), _PCT_MAX)
                order = sorted(MUSCLES, key=lambda m: -(pcts[m] or 0))
                st.markdown("**% del riferimento** · RTV a settimana")
                ui.bar_list([{
                    "label": m, "value": pcts[m] or 0.0, "max": vmax, "marker": 1.0,
                    "color": ui.muscle_color(m), "dot": ui.muscle_color(m),
                    "right_text": ui.fmt_pct(pcts[m]) if pcts[m] is not None
                    else "nessun riferimento"} for m in order])
                st.caption("La tacca segna il 100%: il volume settimanale dell'atleta di "
                           "riferimento (75 kg, livello intermedio, sulla tua stessa scheda).")
            else:
                vmax = max(list(a.values()) + list(b.values())) or 1.0
                order = sorted(MUSCLES, key=lambda m: -a[m])
                st.markdown(f"**{info['cur']}** · {unit}")
                ui.bar_list([{
                    "label": m, "value": a[m], "max": vmax, "marker": b[m],
                    "color": ui.muscle_color(m), "dot": ui.muscle_color(m),
                    "right_text": ui.fmt_num(a[m], 2)} for m in order])
                st.caption(f"La tacca segna il valore del periodo precedente ({info['prev'].lower()}).")

    with st.expander("Dati per muscolo"):
        rows = []
        for m in MUSCLES:
            r = ref.get(m, 0.0) if metric == "rtv" else None
            rows.append({"Muscolo": m, info["cur"]: a[m], info["prev"]: b[m],
                         "Variazione": pct_change(a[m], b[m]),
                         "Riferimento": r,
                         "% riferimento": (a[m] / r) if r else None})
        tbl = pd.DataFrame(rows)
        if metric != "rtv":
            tbl = tbl.drop(columns=["Riferimento", "% riferimento"])
        it_table(tbl, {info["cur"]: num_fmt(2), info["prev"]: num_fmt(2),
                       "Variazione": fmt_change, "Riferimento": num_fmt(2),
                       "% riferimento": lambda v: ui.fmt_pct(v)})
        st.caption(f"Valori in {unit.rstrip('.')}. Il periodo in corso è normalizzato sulle settimane "
                   "già trascorse, quindi è confrontabile con quello precedente.")

    coach_button("Chiedi al coach come riequilibrare", "balance", key="an_mus_coach")


# ── Trend ────────────────────────────────────────────────────────────────────

def _trend_insights(weekly: pd.DataFrame, muscles: list, ref_total: float) -> list:
    totals = weekly[muscles].sum(axis=1)
    complete = totals.iloc[:-1]            # the current week is partial
    lines = []
    if len(complete) >= 4 and complete.iloc[-4:].sum() > 0:
        last4 = complete.iloc[-4:].mean()
        head = f"Ultime 4 settimane complete: {ui.fmt_num(last4, 1)} RTV a settimana"
        if ref_total > 0:
            head += f" ({ui.fmt_pct(last4 / ref_total)} del riferimento)"
        if len(complete) >= 8:
            ch = pct_change(last4, complete.iloc[-8:-4].mean())
            if ch is not None:
                head += f", {fmt_change(ch)} rispetto alle 4 precedenti"
        lines.append(head + ".")
        if len(muscles) > 1 and len(complete) >= 8:
            moves = {m: pct_change(weekly[m].iloc[:-1].iloc[-4:].mean(),
                                   weekly[m].iloc[:-1].iloc[-8:-4].mean()) for m in muscles}
            moves = {m: v for m, v in moves.items() if v is not None}
            if moves:
                up, down = max(moves, key=moves.get), min(moves, key=moves.get)
                parts = []
                if moves[up] > 0.1:
                    parts.append(f"in crescita {up} ({fmt_change(moves[up])})")
                if moves[down] < -0.1:
                    parts.append(f"in calo {down} ({fmt_change(moves[down])})")
                if parts:
                    text = "; ".join(parts)
                    lines.append(text[0].upper() + text[1:] + ".")
    cur = totals.iloc[-1]
    if cur > 0:
        lines.append(f"Settimana in corso: {ui.fmt_num(cur, 1)} RTV finora.")
    elif not lines:
        lines.append("Nessun volume registrato nella finestra scelta.")
    return lines


def _weekly_gym(df: pd.DataFrame, weeks: pd.DatetimeIndex) -> pd.DataFrame:
    """Gym sessions and tonnage (kg) per Monday week, aligned to `weeks`."""
    start = weeks[0].strftime("%Y-%m-%d")
    d = df[df["date"] >= start]
    out = pd.DataFrame({"sessions": 0, "volume": 0.0}, index=weeks)
    if d.empty:
        return out
    dates = pd.to_datetime(d["date"])
    wk = dates - pd.to_timedelta(dates.dt.weekday, unit="D")
    sess = d.assign(_wk=wk.values).groupby("_wk")["session_id"].nunique()
    vol = pd.Series([entry_volume_kg(r) for _, r in d.iterrows()], index=d.index)
    vol = vol.groupby(wk.values).sum()
    out["sessions"] = sess.reindex(weeks, fill_value=0).astype(int).values
    out["volume"] = vol.reindex(weeks, fill_value=0.0).astype(float).values
    return out


def _small_line(x: list, y: list, name: str, color: str, hover: str, avg: float,
                avg_text: str, integer: bool = False) -> go.Figure:
    n = len(x)
    fig = go.Figure()
    fig.add_scatter(x=x, y=y, name=name, mode="lines+markers", line=dict(color=color),
                    marker=dict(color=color, symbol=["circle"] * (n - 1) + ["circle-open"]),
                    hovertemplate=hover)
    if avg > 0:
        ui.ref_line(fig, avg, "Media", avg_text)
    if integer:
        fig.update_yaxes(rangemode="tozero", dtick=1 if max(y or [0]) <= 8 else None)
    else:
        fig.update_yaxes(rangemode="tozero")
    return ui.style_fig(fig, height=240, legend=False)


def render_trend(ctx: Ctx) -> None:
    ui.section("Trend settimanale",
               caption="Volume RTV per gruppo muscolare, settimana per settimana (lunedì–domenica).",
               icon="stacked_bar_chart")
    df = ctx.df
    if df.empty:
        ui.empty_state("Ancora nessun allenamento in palestra",
                       "Dopo qualche settimana di allenamenti qui vedrai come cresce il tuo volume.",
                       icon="stacked_bar_chart", action_label="Vai ad Allenamento",
                       action_page="views/workout.py", action_icon="fitness_center",
                       key="an_trend_empty")
        return

    c1, c2 = st.columns([1.2, 1], vertical_alignment="bottom")
    keep("an_trend_weeks", 12, [12, 26, 52])
    n_weeks = c1.segmented_control("Finestra", [12, 26, 52], format_func=lambda n: f"{n} settimane",
                                   key="an_trend_weeks", required=True) or 12
    remember("an_trend_weeks")
    keep("an_trend_muscle", _ALL, [_ALL] + MUSCLES)
    focus = c2.selectbox("Gruppo muscolare", [_ALL] + MUSCLES, key="an_trend_muscle",
                         format_func=lambda m: "Tutti i muscoli" if m == _ALL else m)
    remember("an_trend_muscle")

    if not ctx.has_bw:
        bodyweight_warning()

    weekly = weekly_muscle_rtv(df, n_weeks=n_weeks)
    ref = get_reference_rtv_weekly()
    muscles = MUSCLES if focus == _ALL else [focus]
    ref_total = float(sum(ref.get(m, 0.0) for m in muscles))
    insight(_trend_insights(weekly, muscles, ref_total), icon="trending_up")

    x = week_labels(weekly.index)
    totals = weekly[muscles].sum(axis=1)
    opacity = [1.0] * (len(x) - 1) + [0.55]
    with ui.card("an_trend_chart"):
        fig = go.Figure()
        if len(muscles) > 1:
            # invisible carrier of the weekly total for the unified hover
            fig.add_scatter(x=x, y=totals, name="Totale", mode="markers", showlegend=False,
                            marker=dict(size=1, opacity=0, color=ui.TEXT2),
                            hovertemplate="<b>Totale: %{y:.2f}</b><extra></extra>")
        for m in muscles:
            fig.add_bar(x=x, y=weekly[m], name=m, marker_color=ui.muscle_color(m),
                        marker_pattern=ui.muscle_pattern(m) if len(muscles) > 1 else None,
                        marker_opacity=opacity,
                        hovertemplate=f"{m}: %{{y:.2f}}<extra></extra>")
        if ref_total > 0:
            label = "Riferimento" if len(muscles) > 1 else f"Riferimento {focus}"
            ui.ref_line(fig, ref_total, label, ui.fmt_num(ref_total, 1))
        fig.update_layout(barmode="stack")
        fig.update_yaxes(title="RTV / settimana", rangemode="tozero")
        ui.plot(ui.style_fig(fig, height=380, hovermode="x unified"), key="an_trend_fig")
        st.caption("Ogni barra è una settimana; l'ultima, più chiara, è quella in corso e quindi "
                   "parziale. La linea tratteggiata è il volume settimanale dell'atleta di "
                   "riferimento.")

    with st.expander("Tabella trend"):
        tbl = weekly[muscles].copy()
        tbl.index = x
        if len(muscles) > 1:
            tbl["Totale"] = tbl.sum(axis=1)
        tbl = tbl.iloc[::-1].reset_index(names="Settimana dal")
        it_table(tbl, {c: num_fmt(2) for c in tbl.columns if c != "Settimana dal"})

    # Frequency and tonnage below the RTV chart: two small charts, no dual axes.
    gym = _weekly_gym(df, weekly.index)
    complete = gym.iloc[:-1]
    ui.section("Frequenza e tonnellaggio", caption="Allenamenti in palestra e kg sollevati "
               "a settimana (l'ultimo punto, vuoto, è la settimana in corso).", icon="timeline")
    g1, g2 = st.columns(2)
    with g1:
        with ui.card("an_trend_sessions"):
            st.markdown("**Allenamenti a settimana**")
            avg = float(complete["sessions"].mean()) if len(complete) else 0.0
            fig = _small_line(x, gym["sessions"].tolist(), "Allenamenti", ui.ACCENT,
                              "%{x}: %{y} allenamenti<extra></extra>", avg,
                              ui.fmt_num(avg, 1), integer=True)
            ui.plot(fig, key="an_trend_sess_fig")
    with g2:
        with ui.card("an_trend_volume"):
            st.markdown("**Tonnellaggio a settimana**")
            avg = float(complete["volume"].mean()) if len(complete) else 0.0
            fig = _small_line(x, gym["volume"].tolist(), "Tonnellaggio", ui.INFO,
                              "%{x}: %{y:,.0f} kg<extra></extra>", avg,
                              f"{ui.fmt_num(avg, 0)} kg")
            fig.update_yaxes(title="kg")
            ui.plot(fig, key="an_trend_vol_fig")
    st.caption("Tonnellaggio = carico × ripetizioni degli esercizi con pesi (a corpo libero "
               "con zavorra conta anche la quota di peso corporeo che muovi). Le medie "
               "escludono la settimana in corso.")
