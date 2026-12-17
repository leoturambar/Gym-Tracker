"""
Analisi · Costanza (consistency calendars, gym + sport) and Carico (sRPE training
load and acute:chronic workload ratio) sections.
"""
from __future__ import annotations

import html

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import ui
from config import get_sport, get_sports
from metrics import (WEEKDAYS_IT, active_days, activity_load, acwr_series, consistency_kpis,
                     current_acwr, day_calendar, iso_week_counts, sport_totals, weekly_load)
from views.analysis_common import (Ctx, html_legend, insight, it_date_axis, it_table, keep,
                                   monday, num_fmt, remember, week_labels)

_VIEWS = {"days": "Giorni · 26 settimane", "weeks": "Settimane dell'anno"}
_CAL_WEEKS = 26
_WEEK_CAP = 4            # week view colour cap: 4+ trainings share the top step


def _units(n: int) -> str:
    return ui.plural(n, "allenamento", "allenamenti")


# ── Costanza ─────────────────────────────────────────────────────────────────

def _day_details(df: pd.DataFrame, acts: pd.DataFrame) -> tuple[dict, dict]:
    """{date: [gym day names]}, {date: [sport labels with duration]} for hover texts."""
    gym: dict = {}
    if not df.empty:
        s = df.drop_duplicates("session_id")[["date", "day_name"]]
        for d, g in s.groupby("date"):
            gym[d] = [html.escape(str(x)) if isinstance(x, str) and x else "allenamento"
                      for x in g["day_name"]]
    sport: dict = {}
    if not acts.empty:
        sports = get_sports()
        for _, r in acts.iterrows():
            label = html.escape(get_sport(r["sport"], sports)["label"])
            if pd.notna(r.get("duration_min")) and r["duration_min"] > 0:
                label += f" {ui.fmt_duration(r['duration_min'])}"
            sport.setdefault(r["date"], []).append(label)
    return gym, sport


def _month_ticks(starts: list) -> tuple[list, list]:
    """Category tick positions where a new month starts (labels 'nov', 'gen 2027')."""
    vals, text = [], []
    this_year = pd.Timestamp.today().year
    for i, s in enumerate(starts):
        if i == 0 or s.month != starts[i - 1].month:
            label = ui.IT_MONTHS_SHORT[s.month - 1]
            if s.year != this_year and (i == 0 or s.month == 1):
                label += f" {s.year}"
            vals.append(i)
            text.append(label)
    return vals, text


def _day_view(ctx: Ctx) -> None:
    cal = day_calendar(ctx.df, ctx.acts, n_weeks=_CAL_WEEKS, today=ctx.today)
    starts = [cal["week_start"].iloc[0] + pd.Timedelta(weeks=i) for i in range(_CAL_WEEKS)]
    xlab = [ui.fmt_date(s) for s in starts]
    gym_names, sport_names = _day_details(ctx.df, ctx.acts)
    z = [[None] * _CAL_WEEKS for _ in range(7)]
    txt = [[""] * _CAL_WEEKS for _ in range(7)]
    both_x, both_y, both_t = [], [], []
    for r in cal.itertuples():
        if r.future:
            continue
        key = r.date.strftime("%Y-%m-%d")
        g, s = int(r.gym) > 0, int(r.sport) > 0
        head = ui.fmt_date(r.date, "weekday") + (" (oggi)" if r.date == ctx.today else "")
        parts = []
        if g:
            parts.append("Palestra: " + ", ".join(gym_names.get(key, ["allenamento"])))
        if s:
            parts.append("Sport: " + ", ".join(sport_names.get(key, ["attività"])))
        text = f"<b>{head}</b><br>" + ("<br>".join(parts) if parts else "Riposo")
        z[r.weekday][r.week_index] = 1 if g else (2 if s else 0)
        txt[r.weekday][r.week_index] = text
        if g and s:
            both_x.append(xlab[r.week_index])
            both_y.append(WEEKDAYS_IT[r.weekday])
            both_t.append(text)

    fig = go.Figure(go.Heatmap(
        z=z, x=xlab, y=WEEKDAYS_IT, text=txt, hovertemplate="%{text}<extra></extra>",
        colorscale=ui.stepped_scale([ui.TRACK, ui.GYM, ui.SPORT]), zmin=-0.5, zmax=2.5,
        xgap=3, ygap=3, showscale=False))
    if both_x:
        # Days with gym AND sport: gym cell with a sport dot on top.
        fig.add_scatter(x=both_x, y=both_y, mode="markers", text=both_t, name="Entrambi",
                        showlegend=False, hovertemplate="%{text}<extra></extra>",
                        marker=dict(color=ui.SPORT, size=8, line=dict(color=ui.SURFACE, width=1.5)))
    ui.style_fig(fig, height=250, legend=False)
    tv, tt = _month_ticks(starts)
    fig.update_xaxes(showgrid=False, showline=False, type="category",
                     tickmode="array", tickvals=[xlab[i] for i in tv], ticktext=tt)
    fig.update_yaxes(showgrid=False, showline=False, type="category",
                     categoryorder="array", categoryarray=WEEKDAYS_IT, autorange="reversed")
    ui.plot(fig, key="an_cal_days")
    items = [(ui.TRACK, "Riposo")]
    if not ctx.df.empty:
        items.append((ui.GYM, "Palestra"))
    if not ctx.acts.empty:
        items.append((ui.SPORT, "Sport"))
    if both_x:
        items.append((f"radial-gradient(circle, {ui.SPORT} 0 38%, {ui.GYM} 42% 100%)",
                      "Palestra e sport"))
    html_legend(items)
    st.caption("Ogni casella è un giorno, ogni colonna una settimana (lunedì in alto). "
               "Passa sopra una casella per vedere cosa hai fatto.")


def _week_view(ctx: Ctx) -> None:
    wc = iso_week_counts(ctx.df, ctx.acts)
    today = ctx.today
    if wc.empty:
        st.caption("Nessun allenamento registrato.")
        return
    per_week = {(int(r.iso_year), int(r.iso_week)): r for r in wc.itertuples()}
    first_monday = monday(wc["week_start"].min())
    years = list(range(int(first_monday.isocalendar()[0]), int(today.isocalendar()[0]) + 1))
    zw, tw = [], []
    for y in years:
        row_z, row_t = [], []
        for w in range(1, 54):
            try:
                ws = pd.Timestamp.fromisocalendar(y, w, 1)
            except ValueError:           # year without ISO week 53
                row_z.append(None)
                row_t.append("")
                continue
            if ws > today or ws < first_monday:
                row_z.append(None)
                row_t.append("")
                continue
            r = per_week.get((y, w))
            n = int(r.total) if r is not None else 0
            row_z.append(min(n, _WEEK_CAP))
            detail = (f"<br>{int(r.gym)} palestra · {int(r.sport)} sport"
                      if r is not None and n else "")
            row_t.append(f"<b>{y} · sett. {w}</b> ({ui.fmt_date(ws)} – "
                         f"{ui.fmt_date(ws + pd.Timedelta(days=6))})<br>{_units(n)}{detail}")
        zw.append(row_z)
        tw.append(row_t)
    colors = [ui.TRACK] + ui.SEQ[2:2 + _WEEK_CAP]
    fig = go.Figure(go.Heatmap(
        z=zw, x=list(range(1, 54)), y=[str(y) for y in years], text=tw,
        hovertemplate="%{text}<extra></extra>",
        colorscale=ui.stepped_scale(colors), zmin=-0.5, zmax=_WEEK_CAP + 0.5,
        xgap=3, ygap=3,
        colorbar=dict(title=dict(text="Allenamenti", side="right"),
                      tickvals=list(range(_WEEK_CAP + 1)),
                      ticktext=[str(i) for i in range(_WEEK_CAP)] + [f"{_WEEK_CAP}+"])))
    ui.style_fig(fig, height=110 + 44 * len(years), legend=False)
    # a category y axis draws the first year at the bottom → newest on top
    fig.update_yaxes(showgrid=False, showline=False, type="category")
    fig.update_xaxes(showgrid=False, showline=False, title="Settimana", dtick=4)
    ui.plot(fig, key="an_cal_weeks")
    st.caption("Ogni casella è una settimana dell'anno (lunedì–domenica): più è intenso il blu, "
               "più allenamenti hai fatto, palestra e sport insieme.")


def _weekday_counts(ctx: Ctx) -> pd.DataFrame:
    ad = active_days(ctx.df, ctx.acts)
    out = pd.DataFrame({"gym": 0, "sport": 0}, index=range(7))
    if ad.empty:
        return out
    wd = pd.to_datetime(ad.index).weekday
    g = ad.groupby(wd)[["gym", "sport"]].sum()
    return g.reindex(range(7), fill_value=0).astype(int)


def render_consistency(ctx: Ctx) -> None:
    ui.section("Costanza", caption="Palestra e sport insieme: ogni allenamento conta.",
               icon="calendar_month")
    if ctx.df.empty and ctx.acts.empty:
        ui.empty_state("Ancora nessun allenamento", "Registra un allenamento o un'attività "
                       "sportiva per iniziare la tua serie.", icon="calendar_month",
                       action_label="Vai ad Allenamento", action_page="views/workout.py",
                       action_icon="fitness_center", key="an_cons_empty")
        return

    k = consistency_kpis(ctx.df, ctx.acts, today=ctx.today)
    year = ctx.today.year
    last_year = k["last_year_same_period"]
    year_tile = {"label": f"Nel {year}", "value": k["this_year"], "dec": 0, "icon": "event",
                 "sub": f"{k['this_year_gym']} palestra · {k['this_year_sport']} sport"}
    if last_year > 0:
        diff = k["this_year"] - last_year
        year_tile.update(delta=f"{ui.fmt_num(diff, 0, sign=True)} vs {year - 1}",
                         delta_tone="good" if diff > 0 else "bad" if diff < 0 else "neutral")
    ui.stat_tiles([
        {"label": "Ultime 4 settimane", "value": k["last4"], "dec": 0, "icon": "event_available",
         "sub": f"{k['last4_gym']} palestra · {k['last4_sport']} sport"},
        {"label": "Media settimanale", "value": k["avg12"], "dec": 1, "icon": "insights",
         "sub": "ultime 12 settimane"},
        {"label": "Serie attiva", "value": k["streak"], "dec": 0, "unit": "sett.",
         "icon": "local_fire_department", "sub": f"record: {k['best_streak']} sett.",
         "help": "Settimane consecutive con almeno un allenamento (palestra o sport)."},
        year_tile,
    ])

    wd = _weekday_counts(ctx)
    lines = []
    if k["streak"] > 0 and k["streak"] >= k["best_streak"]:
        lines.append(f"Sei a {ui.plural(k['streak'], 'settimana', 'settimane')} di fila con "
                     "almeno un allenamento: è il tuo record.")
    elif k["streak"] > 0:
        lines.append(f"Serie attiva: {ui.plural(k['streak'], 'settimana', 'settimane')} di fila "
                     f"(record {k['best_streak']}).")
    else:
        lines.append("Nessun allenamento nelle ultime settimane: basta una sessione per "
                     "ripartire con una nuova serie.")
    tot = wd.sum(axis=1)
    if tot.sum() > 0:
        best = int(tot.idxmax())
        article = "la" if best == 6 else "il"
        lines.append(f"Il tuo giorno più attivo è {article} {ui.IT_WEEKDAYS[best]} "
                     f"({ui.fmt_pct(tot[best] / tot.sum())} degli allenamenti).")
    insight(lines, tone="good" if k["streak"] > 0 else "neutral",
            icon="local_fire_department" if k["streak"] > 0 else "insights")

    keep("an_cal_view", "days", list(_VIEWS))
    view = st.segmented_control("Vista", list(_VIEWS), format_func=_VIEWS.get,
                                key="an_cal_view", required=True) or "days"
    remember("an_cal_view")
    with ui.card("an_calendar"):
        if view == "days":
            _day_view(ctx)
        else:
            _week_view(ctx)

    with ui.card("an_weekdays"):
        st.markdown("**Giorni della settimana** · tutto lo storico")
        fig = go.Figure()
        if wd["gym"].sum() > 0:
            fig.add_bar(x=WEEKDAYS_IT, y=wd["gym"], name="Palestra", marker_color=ui.GYM,
                        hovertemplate="%{x} · Palestra: %{y}<extra></extra>")
        if wd["sport"].sum() > 0:
            fig.add_bar(x=WEEKDAYS_IT, y=wd["sport"], name="Sport", marker_color=ui.SPORT,
                        hovertemplate="%{x} · Sport: %{y}<extra></extra>")
        fig.update_layout(barmode="stack")
        fig.update_yaxes(title="Allenamenti", rangemode="tozero")
        ui.plot(ui.style_fig(fig, height=260), key="an_weekday_fig")


# ── Carico ───────────────────────────────────────────────────────────────────

_STATUS_UI = {
    "insufficient": ("neutral", "hourglass_empty"),
    "low":          ("info", "trending_down"),
    "optimal":      ("good", "check_circle"),
    "high":         ("warn", "warning"),
    "very_high":    ("crit", "report"),
}
_STATUS_TEXT = {
    "low": ("Negli ultimi 7 giorni ti sei allenato meno della tua media delle ultime 4 "
            "settimane. Va bene per scaricare; se dura a lungo perdi condizione."),
    "optimal": ("Il carico dell'ultima settimana è in linea con quello a cui sei abituato: è la "
                "zona in cui si progredisce con il rischio di infortunio più basso."),
    "high": ("Stai facendo più del solito (dal 30 al 50% sopra la tua media): cura recupero e "
             "sonno e non aumentare ancora."),
    "very_high": ("Il carico degli ultimi 7 giorni supera di oltre il 50% la tua media: è la "
                  "zona a più alto rischio di sovraccarico, valuta un giorno di scarico."),
}
def _sport_colors(acts: pd.DataFrame) -> dict:
    """Same rule as the Sport page (ui.sport_color): slots by all-time minutes."""
    order = sport_totals(acts)["sport"].tolist() if not acts.empty else []
    return {sp: ui.sport_color(i) for i, sp in enumerate(order)}


def _coverage(ctx: Ctx, start: pd.Timestamp) -> tuple[int, int]:
    """(gym sessions, activities) since `start` without duration or RPE."""
    key = start.strftime("%Y-%m-%d")
    miss_gym = miss_act = 0
    if not ctx.df.empty:
        s = ctx.df[ctx.df["date"] >= key].drop_duplicates("session_id")
        dur = pd.to_numeric(s["duration_min"], errors="coerce")
        rpe = pd.to_numeric(s["rpe"], errors="coerce")
        miss_gym = int((~((dur > 0) & (rpe > 0))).sum())
    if not ctx.acts.empty:
        a = ctx.acts[ctx.acts["date"] >= key]
        miss_act = int(sum(activity_load(r) is None for _, r in a.iterrows()))
    return miss_gym, miss_act


def _coverage_note(miss_gym: int, miss_act: int, n_weeks: int | None) -> None:
    if not (miss_gym or miss_act):
        return
    parts = []
    if miss_gym:
        parts.append(f"{_units(miss_gym)} in palestra")
    if miss_act:
        parts.append(ui.plural(miss_act, "attività sportiva", "attività sportive"))
    when = f"Nelle ultime {n_weeks} settimane, " if n_weeks else ""
    verb = "non entra" if miss_gym + miss_act == 1 else "non entrano"
    ui.callout(f"{when}{' e '.join(parts)} senza durata o RPE {verb} nel carico: registrali "
               "per un calcolo più preciso.", tone="info", icon="info")


def _load_insights(weekly: pd.DataFrame, labels: dict) -> list:
    tot = weekly.sum(axis=1)
    lines = []
    prev4 = tot.iloc[-5:-1]
    if len(prev4) == 4 and prev4.mean() > 0 and tot.iloc[-1] > 0:
        lines.append(f"Settimana in corso: {ui.fmt_num(tot.iloc[-1], 0)} UA finora, il "
                     f"{ui.fmt_pct(tot.iloc[-1] / prev4.mean())} della media delle 4 settimane "
                     "precedenti.")
    last4 = weekly.iloc[-4:].sum()
    sports = last4.drop(labels="gym", errors="ignore")
    sports = sports[sports > 0]
    if last4.sum() > 0 and not sports.empty:
        top = sports.idxmax()
        top_label = labels.get(top, top)
        gym = float(last4.get("gym", 0.0))
        if gym > 0:
            lines.append(f"Ultime 4 settimane: {ui.fmt_pct(gym / last4.sum())} del carico dalla "
                         f"palestra; lo sport che pesa di più è {top_label}.")
        else:
            lines.append(f"Ultime 4 settimane: lo sport che pesa di più è {top_label} "
                         f"({ui.fmt_pct(sports[top] / last4.sum())} del carico).")
    return lines


def render_load(ctx: Ctx) -> None:
    ui.section("Carico di allenamento",
               caption="sRPE = durata × RPE (scala 1–10), palestra e sport sulla stessa scala.",
               icon="speed")
    s_all = acwr_series(ctx.df, ctx.acts, today=ctx.today)
    if s_all.empty or float(s_all["load"].sum()) <= 0:
        ui.empty_state("Ancora nessun dato di carico",
                       "Il carico si calcola da durata e fatica percepita (RPE): inseriscili "
                       "alla fine di ogni allenamento in palestra o attività sportiva.",
                       icon="speed", action_label="Vai ad Allenamento",
                       action_page="views/workout.py", action_icon="fitness_center",
                       key="an_load_empty")
        _coverage_note(*_coverage(ctx, pd.Timestamp("1900-01-01")), None)
        return

    keep("an_load_weeks", 12, [12, 26, 52])
    n_weeks = st.segmented_control("Finestra", [12, 26, 52], key="an_load_weeks",
                                   format_func=lambda n: f"{n} settimane", required=True) or 12
    remember("an_load_weeks")

    cur = current_acwr(ctx.df, ctx.acts, today=ctx.today)
    weekly = weekly_load(ctx.df, ctx.acts, n_weeks=n_weeks, today=ctx.today)
    status = cur["status"]
    tone, icon = _STATUS_UI.get(status, ("neutral", "info"))
    if status == "insufficient":
        days = int(cur["history_days"])
        body = (f"Servono almeno 28 giorni di carico registrato per un rapporto affidabile: "
                f"ne hai {days}. Continua a registrare durata e RPE.")
        title = cur["label"]
    else:
        body = _STATUS_TEXT[status]
        title = f"{cur['label']} · ACWR {ui.fmt_num(cur['ratio'], 2)}"
    ui.callout(body, title=title, tone=tone, icon=icon)

    this_week = float(weekly.iloc[-1].sum())
    ui.stat_tiles([
        {"label": "ACWR", "value": cur["ratio"] if status != "insufficient" else None,
         "dec": 2, "icon": "speed", "sub": "ottimale 0,8–1,3",
         "help": "Rapporto tra carico acuto (7 giorni) e cronico (media settimanale su 28 giorni)."},
        {"label": "Carico 7 giorni", "value": cur["acute"], "dec": 0, "unit": "UA",
         "icon": "bolt", "sub": "acuto"},
        {"label": "Media settimanale", "value": cur["chronic"], "dec": 0, "unit": "UA",
         "icon": "equalizer", "sub": "cronico, ultimi 28 giorni"},
        {"label": "Questa settimana", "value": this_week, "dec": 0, "unit": "UA",
         "icon": "calendar_today", "sub": "da lunedì"},
    ])

    sports = get_sports()
    labels = {c: ("Palestra" if c == "gym" else get_sport(c, sports)["label"])
              for c in weekly.columns}
    insight(_load_insights(weekly, labels), icon="insights")

    colors = _sport_colors(ctx.acts)
    x = week_labels(weekly.index)
    opacity = [1.0] * (len(x) - 1) + [0.55]
    with ui.card("an_load_weekly"):
        st.markdown("**Carico settimanale** · UA (unità arbitrarie)")
        fig = go.Figure()
        cols = [c for c in weekly.columns if weekly[c].sum() > 0] or ["gym"]
        if len(cols) > 1:
            fig.add_scatter(x=x, y=weekly[cols].sum(axis=1), name="Totale", mode="markers",
                            showlegend=False, marker=dict(size=1, opacity=0, color=ui.TEXT2),
                            hovertemplate="<b>Totale: %{y:,.0f} UA</b><extra></extra>")
        for c in cols:
            color = ui.GYM if c == "gym" else colors.get(c, ui.MUTED)
            fig.add_bar(x=x, y=weekly[c], name=labels[c], marker_color=color,
                        marker_opacity=opacity,
                        hovertemplate=f"{html.escape(labels[c])}: %{{y:,.0f}} UA<extra></extra>")
        fig.update_layout(barmode="stack")
        fig.update_yaxes(title="UA / settimana", rangemode="tozero")
        ui.plot(ui.style_fig(fig, height=340, hovermode="x unified"), key="an_load_fig")
        st.caption("L'ultima barra, più chiara, è la settimana in corso.")

    with ui.card("an_load_acwr"):
        st.markdown("**Rapporto carico acuto / cronico (ACWR)**")
        s = s_all.iloc[-n_weeks * 7:]
        ratio = s["ratio"].where(s["history_days"] >= 28)
        if ratio.notna().sum() == 0:
            st.caption("L'ACWR compare dopo 28 giorni di carico registrato.")
        else:
            custom = list(zip([ui.fmt_date(d, "weekday") for d in s.index],
                              s["acute"].tolist(), s["chronic"].tolist()))
            fig = go.Figure()
            fig.add_hrect(y0=0.8, y1=1.3, fillcolor=ui.rgba(ui.GOOD, 0.12), line_width=0,
                          layer="below", annotation_text="Zona ottimale 0,8–1,3",
                          annotation_position="top left",
                          annotation_font=dict(color=ui.TEXT2, size=11))
            fig.add_scatter(x=s.index, y=ratio, name="ACWR", mode="lines",
                            line=dict(color=ui.INFO), customdata=custom, connectgaps=False,
                            hovertemplate="<b>%{customdata[0]}</b><br>ACWR %{y:.2f}<br>"
                                          "Acuto %{customdata[1]:,.0f} UA · "
                                          "cronico %{customdata[2]:,.0f} UA<extra></extra>")
            ui.ref_line(fig, 1.5, "Sovraccarico", ui.fmt_num(1.5, 1))
            top = max(1.8, float(ratio.max()) * 1.1)
            fig.update_yaxes(range=[0, top], title="ACWR")
            it_date_axis(fig, s.index)
            ui.plot(ui.style_fig(fig, height=280, legend=False), key="an_acwr_fig")
            st.caption("La fascia verde è la zona ottimale (0,8–1,3); sopra 1,5 il rischio di "
                       "sovraccarico aumenta. Ogni punto confronta gli ultimi 7 giorni con la "
                       "media settimanale degli ultimi 28.")

    start = monday(ctx.today) - pd.Timedelta(weeks=n_weeks - 1)
    _coverage_note(*_coverage(ctx, start), n_weeks)
    st.page_link("views/workout.py", label="Completa durata e RPE nello storico",
                 icon=":material/edit_note:")

    with st.expander("Tabella carico settimanale"):
        tbl = weekly.rename(columns=labels).copy()
        tbl["Totale"] = tbl.sum(axis=1)
        tbl.index = x
        tbl = tbl.iloc[::-1].reset_index(names="Settimana dal")
        it_table(tbl, {c: num_fmt(0) for c in tbl.columns if c != "Settimana dal"})

    with st.expander("Come si calcola"):
        st.markdown(
            "- **Carico di una seduta (sRPE)** = durata in minuti × RPE (1 = riposo, "
            "10 = sforzo massimo). Esempio: 60 min a RPE 7 = 420 UA.\n"
            "- **Carico acuto** = somma degli ultimi 7 giorni.\n"
            "- **Carico cronico** = somma degli ultimi 28 giorni divisa per 4 "
            "(la tua settimana tipo).\n"
            "- **ACWR** = acuto / cronico. Tra 0,8 e 1,3 il carico cresce in modo sostenibile; "
            "sopra 1,5 aumenta il rischio di infortunio; sotto 0,8 stai scaricando.\n"
            "- Contano solo gli allenamenti con durata **e** RPE.")
