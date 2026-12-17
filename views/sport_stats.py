"""
Sport page — "Statistiche" view: period pills, KPI tiles with deltas, weekly minutes
stacked by sport (fixed colour slot per sport), time split, per-sport cards with
totals and personal bests, pace / speed trend for the distance sports.
"""
from __future__ import annotations

import math

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import metrics
import ui
from views import sport_common as sc

K_PERIOD = "sp_stats_period"
K_PACE_SPORT = "sp_stats_pace_sport"
MONTHLY_AFTER_WEEKS = 60          # "Tutto" switches to monthly bars beyond this
_PACE_MIN_KM = getattr(metrics, "_PACE_MIN_DISTANCE_KM",
                       {"min_km": 1.0, "min_100m": 0.1, "min_500m": 0.5, "kmh": 1.0})


# ── Helpers ──────────────────────────────────────────────────────────────────

def _loads(df: pd.DataFrame) -> float:
    return float(sum(v for v in (metrics.activity_load(r) for _, r in df.iterrows()) if v))


def _signed_duration(minutes: float) -> str:
    if abs(minutes) < 0.5:
        return "="
    return ("+" if minutes > 0 else "−") + ui.fmt_duration(abs(minutes))


def _delta_tone(diff: float) -> str:
    return "good" if diff > 0 else "neutral"


def _mmss(seconds: float) -> str:
    m, s = divmod(int(round(seconds)), 60)
    return f"{m}:{s:02d}"


def _it_date_ticks(dmin: pd.Timestamp, dmax: pd.Timestamp) -> tuple[list, list]:
    """Italian tick positions/labels for a date axis (weeks, months or quarters)."""
    span = (dmax - dmin).days
    if span <= 70:
        vals = pd.date_range(sc.monday(dmin), dmax + pd.Timedelta(days=1), freq="7D")
        return list(vals), [f"{v.day} {ui.IT_MONTHS_SHORT[v.month - 1]}" for v in vals]
    freq = "MS" if span <= 400 else "QS"
    vals = pd.date_range(dmin.replace(day=1), dmax, freq=freq)
    if len(vals) == 0:
        vals = pd.DatetimeIndex([dmin.replace(day=1)])
    text = []
    for i, v in enumerate(vals):
        lab = ui.IT_MONTHS_SHORT[v.month - 1]
        if i == 0 or v.month == 1 or freq == "QS":
            lab += f" {v.year}"
        text.append(lab)
    return list(vals), text


# ── KPI tiles ────────────────────────────────────────────────────────────────

def _tiles(cur: pd.DataFrame, prev: pd.DataFrame | None, n_weeks: int, period: str) -> None:
    n, dur = len(cur), float(cur["duration_min"].fillna(0).sum())
    dist, load = float(cur["distance_km"].fillna(0).sum()), _loads(cur)
    tiles = [
        {"label": "Attività", "value": n, "dec": 0, "icon": "directions_run",
         "sub": f"{ui.fmt_num(n / n_weeks, 1)} a settimana"},
        {"label": "Tempo totale", "value": ui.fmt_duration(dur), "icon": "timer",
         "sub": f"{ui.fmt_duration(dur / n_weeks)} a settimana"},
        {"label": "Distanza", "value": dist if dist > 0 else None, "dec": 1,
         "unit": "km" if dist > 0 else None, "icon": "straighten",
         "sub": "sugli sport con distanza" if dist > 0 else "nessuno sport con distanza"},
        {"label": "Carico", "value": load if load > 0 else None, "dec": 0, "icon": "bolt",
         "sub": "sRPE · durata × RPE", "help": "Somma del carico di allenamento delle "
                                                "attività (durata in minuti × RPE)."},
    ]
    if prev is not None:
        p_n, p_dur = len(prev), float(prev["duration_min"].fillna(0).sum())
        p_dist, p_load = float(prev["distance_km"].fillna(0).sum()), _loads(prev)
        tiles[0].update(delta=ui.fmt_num(n - p_n, 0, sign=True) if n != p_n else "=",
                        delta_tone=_delta_tone(n - p_n))
        tiles[1].update(delta=_signed_duration(dur - p_dur), delta_tone=_delta_tone(dur - p_dur))
        if dist > 0 or p_dist > 0:
            tiles[2].update(delta=f"{ui.fmt_num(dist - p_dist, 1, sign=True)} km",
                            delta_tone=_delta_tone(dist - p_dist))
        if load > 0 or p_load > 0:
            tiles[3].update(delta=ui.fmt_num(load - p_load, 0, sign=True),
                            delta_tone=_delta_tone(load - p_load))
    ui.stat_tiles(tiles)
    if prev is not None:
        st.caption(f"Variazioni rispetto alle {sc.PERIOD_LONG[period]} precedenti "
                   f"(la settimana in corso è parziale).")


# ── Weekly / monthly minutes by sport ────────────────────────────────────────

def _monthly_minutes(acts: pd.DataFrame) -> pd.DataFrame:
    a = acts.assign(_m=pd.to_datetime(acts["date"]).dt.to_period("M"),
                    _min=acts["duration_min"].fillna(0.0))
    pt = a.pivot_table(index="_m", columns="sport", values="_min", aggfunc="sum", fill_value=0.0)
    full = pd.period_range(pt.index.min(), pd.Timestamp(sc.today()).to_period("M"), freq="M")
    pt = pt.reindex(full, fill_value=0.0)
    pt.index = pt.index.to_timestamp()
    return pt.astype(float)


def _time_chart(acts: pd.DataFrame, n_weeks: int, period: str, slots: list[str],
                sports: list[dict]) -> None:
    monthly = period == "all" and n_weeks > MONTHLY_AFTER_WEEKS
    if monthly:
        table = _monthly_minutes(acts)
        x = [f"{ui.IT_MONTHS_SHORT[t.month - 1]} {str(t.year)[2:]}" for t in table.index]
        unit_word = "mese"
    else:
        table = metrics.sports_weekly(acts, n_weeks=n_weeks)
        x = [ui.fmt_date(w, "short") for w in table.index]
        if n_weeks <= 12 and x:
            x[-1] += " (in corso)"
        unit_word = "settimana"
    if table.empty or not len(table.columns) or table.to_numpy().sum() <= 0:
        st.html('<div class="gt-sp-hint">Nessun minuto registrato nel periodo.</div>')
        return

    groups: dict[str, pd.Series] = {}
    for col in table.columns:
        key = col if col in slots else sc.OTHER_KEY
        groups[key] = groups.get(key, 0.0) + table[col]
    order = [s for s in slots if s in groups] + ([sc.OTHER_KEY] if sc.OTHER_KEY in groups else [])

    fig = go.Figure()
    for key in order:
        minutes = groups[key]
        label = sc.OTHER_LABEL if key == sc.OTHER_KEY else sc.sport_of(key, sports)["label"]
        color = sc.sport_color(key, slots)
        fig.add_bar(x=x, y=[(m / 60.0) if m > 0 else None for m in minutes], name=label,
                    marker_color=color,
                    customdata=[ui.fmt_duration(m) for m in minutes],
                    hovertemplate=f"{sc.esc(label)}: %{{customdata}}<extra></extra>")
    total = table.sum(axis=1)
    fig.add_scatter(x=x, y=total / 60.0, mode="markers", name="Totale", showlegend=False,
                    marker=dict(size=1, opacity=0, color=ui.TEXT2),
                    customdata=[ui.fmt_duration(m) for m in total],
                    hovertemplate="<b>Totale: %{customdata}</b><extra></extra>")
    full = total.iloc[:-1] if len(total) > 1 else total       # skip the partial current unit
    avg = float(full.mean()) if len(full) else 0.0
    if avg > 0:
        ui.ref_line(fig, avg / 60.0, "Media", ui.fmt_duration(avg))
    fig.update_layout(barmode="stack")
    fig.update_yaxes(title=f"ore / {unit_word}", rangemode="tozero")
    fig.update_xaxes(type="category")
    ui.plot(ui.style_fig(fig, height=340, hovermode="x unified"), key="sp_time_chart")
    st.caption("Ogni sport ha sempre lo stesso colore (ordine per minuti totali di sempre); "
               "oltre il settimo finiscono in «Altri sport». La media esclude la "
               f"{unit_word} in corso.")


def _split(cur_tot: pd.DataFrame, slots: list[str], sports: list[dict]) -> None:
    total = float(cur_tot["duration_min"].sum()) or 1.0
    top = float(cur_tot["duration_min"].max()) or 1.0
    rows = []
    for _, r in cur_tot.iterrows():
        c = sc.sport_color(r["sport"], slots)
        rows.append({"label": sc.sport_of(r["sport"], sports)["label"], "value": r["duration_min"],
                     "max": top, "color": c, "dot": c,
                     "right_text": f"{ui.fmt_duration(r['duration_min'])} · "
                                   f"{ui.fmt_pct(r['duration_min'] / total)}"})
    ui.bar_list(rows)


# ── Per-sport cards ──────────────────────────────────────────────────────────

def _sport_cards(cur: pd.DataFrame, cur_tot: pd.DataFrame, bests: dict, slots: list[str],
                 sports: list[dict]) -> None:
    cards = []
    for _, t in cur_tot.iterrows():
        sid = t["sport"]
        sport = sc.sport_of(sid, sports)
        g = cur[cur["sport"] == sid]
        meta = (f"{ui.plural(int(t['n']), 'attività', 'attività')} · "
                f"ultima {ui.fmt_relative(t['last_date'])}")
        cells = [sc.stat_cell("Tempo", ui.fmt_duration(t["duration_min"])),
                 sc.stat_cell("Durata media", ui.fmt_duration(t["duration_min"] / max(t["n"], 1)))]
        if t["distance_km"] > 0:
            cells.append(sc.stat_cell("Distanza", sc.fmt_distance(t["distance_km"], sport)))
            both = g[(g["distance_km"] > 0) & (g["duration_min"] > 0)]
            pace = (metrics.pace_text(sid, both["duration_min"].sum(), both["distance_km"].sum())
                    if not both.empty else None)
            if pace:
                cells.append(sc.stat_cell(f"{sc.pace_label(sport)} medio"
                                          if sport.get("pace") != "kmh" else "Velocità media",
                                          pace))
        if t["elevation_m"] > 0:
            cells.append(sc.stat_cell("Dislivello", sc.fmt_elevation(t["elevation_m"])))
        if t["load"] > 0:
            cells.append(sc.stat_cell("Carico", sc.fmt_load(t["load"])))

        recs = bests.get(sid, {})
        best_rows = []
        for kind in sc.BEST_ORDER:
            rec = recs.get(kind)
            if not rec:
                continue
            best_rows.append(
                f'<div class="gt-sp-best"><span class="gt-sp-best-l">'
                f'{ui.icon(sc.BEST_ICONS[kind])}{sc.esc(sc.best_label(kind, sport))}</span>'
                f'<span class="gt-sp-best-v">{sc.esc(sc.best_value_text(kind, rec, sport))}'
                f'<span class="gt-sp-best-d">{sc.esc(ui.fmt_date(rec["date"]))}</span></span></div>')
        bests_html = (f'<div class="gt-sp-bests"><div class="gt-sp-bests-h">Record personali'
                      f'</div>{"".join(best_rows)}</div>') if best_rows else ""
        cards.append(
            f'<div class="gt-sp-card"><div class="gt-sp-head">'
            f'{sc.icon_tile(sport, sc.sport_color(sid, slots))}<div class="gt-sp-main">'
            f'<div class="gt-sp-title">{sc.esc(sport["label"])}</div>'
            f'<div class="gt-sp-meta">{sc.esc(meta)}</div></div></div>'
            f'<div class="gt-sp-stats">{"".join(cells)}</div>{bests_html}</div>')
    st.html(f'<div class="gt-sp-grid">{"".join(cards)}</div>')


# ── Pace / speed trend ───────────────────────────────────────────────────────

def _pace_points(cur: pd.DataFrame, sport: dict) -> pd.DataFrame:
    g = cur[cur["sport"] == sport["id"]]
    rows = []
    for _, r in g.iterrows():
        kind, v = metrics.pace_value(sport["id"], r["duration_min"], r["distance_km"])
        if v is None or (sc.num(r["distance_km"]) or 0) < _PACE_MIN_KM.get(kind, 0):
            continue
        rows.append({"date": pd.Timestamp(r["date"]), "pace": v, "kind": kind,
                     "title": str(r["title"] or sport["label"]),
                     "dist": r["distance_km"], "dur": r["duration_min"]})
    return pd.DataFrame(rows).sort_values("date").reset_index(drop=True) if rows else pd.DataFrame()


def _pace_ticks(lo: float, hi: float) -> tuple[list, list]:
    span = max(hi - lo, 1.0)
    step = next((s for s in (5, 10, 15, 20, 30, 60, 120, 300) if span / s <= 6), 600)
    start = math.floor(lo / step) * step
    vals = [start + i * step for i in range(int((hi - start) / step) + 2)]
    return vals, [_mmss(v) for v in vals]


def _pace_trend(cur: pd.DataFrame, sports: list[dict], slots: list[str]) -> None:
    candidates = []
    for sid in cur["sport"].value_counts().index:
        sport = sc.sport_of(sid, sports)
        if sport.get("pace"):
            pts = _pace_points(cur, sport)
            if len(pts) >= 2:
                candidates.append((sid, pts))
    if not candidates:
        return
    fast = {sid: sc.sport_of(sid, sports).get("pace") == "kmh" for sid, _ in candidates}
    only_speed = all(fast.values())
    ui.section("Andamento della velocità" if only_speed else "Andamento del passo",
               caption="Ogni punto è un'attività; la linea è la media delle ultime 5. "
                       "Più in alto = più veloce.", icon="speed")
    with ui.card("sp_pace"):
        ids = [sid for sid, _ in candidates]
        sid = ids[0]
        if len(ids) > 1:
            if st.session_state.get(K_PACE_SPORT) not in ids:
                st.session_state[K_PACE_SPORT] = ids[0]
            sid = st.pills("Sport", ids, key=K_PACE_SPORT, required=True,
                           format_func=lambda s: sc.sport_pill(sc.sport_of(s, sports)),
                           label_visibility="collapsed")
        sport = sc.sport_of(sid, sports)
        pts = dict(candidates)[sid]
        kind = pts["kind"].iloc[0]
        is_speed = kind == "kmh"
        color = sc.sport_color(sid, slots)
        pace_txt = [metrics.pace_text(sid, r.dur, r.dist) for r in pts.itertuples()]
        hover = [f"<b>{sc.esc(r.title)}</b><br>{ui.fmt_date(r.date, 'weekday')}<br>"
                 f"{sc.esc(sc.fmt_distance(r.dist, sport))} in {ui.fmt_duration(r.dur)}<br>"
                 f"{sc.pace_label(sport)}: {p}"
                 for r, p in zip(pts.itertuples(), pace_txt)]
        roll = pts["pace"].rolling(5, min_periods=1).mean()
        roll_txt = [f"{ui.fmt_num(v, 1)} km/h" if is_speed else _mmss(v) for v in roll]

        fig = go.Figure()
        fig.add_scatter(x=pts["date"], y=pts["pace"], mode="markers", name="Attività",
                        marker=dict(color=ui.rgba(color, 0.55), size=9,
                                    line=dict(width=1, color=color)),
                        customdata=hover, hovertemplate="%{customdata}<extra></extra>")
        fig.add_scatter(x=pts["date"], y=roll, mode="lines", name="Media ultime 5",
                        line=dict(color=color, width=2, shape="spline", smoothing=0.6),
                        customdata=roll_txt,
                        hovertemplate="Media ultime 5: %{customdata}<extra></extra>")
        lo, hi = float(pts["pace"].min()), float(pts["pace"].max())
        pad = max((hi - lo) * 0.12, 2.0 if is_speed else 8.0)
        if is_speed:
            fig.update_yaxes(title="km/h", range=[max(0.0, lo - pad), hi + pad])
        else:
            tv, tt = _pace_ticks(lo - pad, hi + pad)
            unit = {"min_km": "min/km", "min_100m": "min/100 m", "min_500m": "min/500 m"}[kind]
            fig.update_yaxes(title=unit, range=[hi + pad, lo - pad], tickvals=tv, ticktext=tt)
        dmin, dmax = pts["date"].min(), pts["date"].max()
        tv, tt = _it_date_ticks(dmin, dmax)
        fig.update_xaxes(tickvals=tv, ticktext=tt,
                         range=[dmin - pd.Timedelta(days=3), dmax + pd.Timedelta(days=3)])
        ui.plot(ui.style_fig(fig, height=320, hovermode="closest"), key="sp_pace_chart")

        # one-line insight: last 4 vs the 4 before
        if len(pts) >= 6:
            last4, prev4 = pts["pace"].iloc[-4:].mean(), pts["pace"].iloc[-8:-4].mean()
            diff = (last4 - prev4) if is_speed else (prev4 - last4)    # > 0 = faster
            if is_speed:
                now_txt, d_txt = f"{ui.fmt_num(last4, 1)} km/h", f"{ui.fmt_num(abs(diff), 1)} km/h"
            else:
                now_txt = metrics.pace_text(sid, last4 / 60.0, {"min_km": 1.0, "min_100m": 0.1,
                                                               "min_500m": 0.5}[kind])
                d_txt = f"{int(round(abs(diff)))} s"
            if abs(diff) < (0.2 if is_speed else 2):
                ui.callout(f"Nelle ultime 4 uscite: {now_txt} di media, in linea con le "
                           f"4 precedenti.", tone="neutral", icon="trending_flat")
            elif diff > 0:
                ui.callout(f"Nelle ultime 4 uscite: {now_txt} di media, {d_txt} più "
                           f"veloce delle 4 precedenti. Bel progresso!",
                           tone="good", icon="trending_up")
            else:
                ui.callout(f"Nelle ultime 4 uscite: {now_txt} di media, {d_txt} più lento "
                           f"delle 4 precedenti: normale se hai fatto uscite più lunghe o "
                           f"tranquille.", tone="neutral", icon="trending_down")


# ── View ─────────────────────────────────────────────────────────────────────

def render(acts: pd.DataFrame, sports: list[dict]) -> None:
    if acts.empty:
        ui.empty_state("Le statistiche arrivano con la prima attività",
                       "Registra corse, partite e uscite: qui vedrai tempo, distanza, carico, "
                       "record personali e l'andamento del tuo passo.", icon="insights")
        with st.container(horizontal=True, horizontal_alignment="center"):
            st.button("Registra un'attività", type="primary", icon=":material/add:",
                      on_click=sc.set_view_now, args=("registra",), key="sp_stats_empty_cta")
        return

    if st.session_state.get(K_PERIOD) not in sc.PERIODS:
        st.session_state[K_PERIOD] = "12"
    period = st.segmented_control("Periodo", sc.PERIODS, key=K_PERIOD, required=True,
                                  format_func=lambda p: sc.PERIOD_LABELS[p]) or "12"
    n_weeks = sc.period_weeks(period, acts)
    start = sc.period_start(period)
    cur = sc.filter_since(acts, start)
    prev = None
    if start is not None:
        prev_start = (pd.Timestamp(start) - pd.Timedelta(weeks=n_weeks)).strftime("%Y-%m-%d")
        prev = sc.filter_since(acts, prev_start, end=start)

    _tiles(cur, prev, n_weeks, period)
    if cur.empty:
        ui.empty_state(f"Nessuna attività nelle ultime {sc.PERIOD_LONG[period]}",
                       "Scegli un periodo più lungo o registra una nuova attività.",
                       icon="event_busy")
        return

    slots = sc.sport_slots(acts)              # all-time ranking: colours never move with the filter
    cur_tot = metrics.sport_totals(cur)
    c1, c2 = st.columns([5, 3], gap="medium")
    with c1:
        with ui.card("sp_time"):
            ui.section("Tempo per settimana" if not (period == "all"
                                                     and n_weeks > MONTHLY_AFTER_WEEKS)
                       else "Tempo per mese", icon="bar_chart")
            _time_chart(cur if period != "all" else acts, n_weeks, period, slots, sports)
    with c2:
        with ui.card("sp_split"):
            ui.section("Ripartizione", caption="Tempo per sport nel periodo.", icon="donut_small")
            _split(cur_tot, slots, sports)

    ui.section("Per sport", caption="Totali del periodo e record personali di sempre.",
               icon="emoji_events")
    _sport_cards(cur, cur_tot, metrics.sport_bests(acts), slots, sports)

    _pace_trend(cur, sports, slots)
