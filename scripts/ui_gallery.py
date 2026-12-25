"""
UI gallery — renders every ui.py component, the native widgets the CSS restyles and
sample charts with fake inline data, for visual QA of the design system.

Run:  streamlit run scripts/ui_gallery.py
Touches no data folder: it imports only ui.py (never config / data_manager).
"""
import sys
from datetime import date, datetime, timedelta
from pathlib import Path

import numpy as np
import pandas as pd
import plotly.graph_objects as go
import streamlit as st

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import ui  # noqa: E402

st.set_page_config(page_title="UI gallery · Gym Tracker", page_icon=ui.FAVICON, layout="wide")
ui.inject_css()
st.logo(ui.logo_path(), size="large")

MUSCLES = ['Petto', 'Spalle', 'Tricipiti', 'Quadricipiti', 'Core', 'Femorali', 'Schiena', 'Bicipiti']
today = date.today()

# ── Header ────────────────────────────────────────────────────────────────────
ui.page_header(
    f"{ui.greeting()}, atleta",
    subtitle="Galleria del design system: ogni componente di ui.py con dati finti.",
    eyebrow=ui.fmt_date(today, "long"),
)
ui.chip_row([
    {"label": f"Tema: {st.context.theme.type or 'sconosciuto'}", "icon": "contrast"},
    {"label": "Inter", "icon": "text_fields"},
    {"label": "Accento ember", "tone": "accent", "icon": "palette"},
])

# ── KPI tiles ─────────────────────────────────────────────────────────────────
ui.section("Indicatori", caption="stat_tiles: griglia responsive, 2 per riga su telefono.",
           icon="insights")
ui.stat_tiles([
    {"label": "Sessioni", "value": 14, "delta": "+3", "delta_tone": "good",
     "sub": "ultime 4 settimane", "icon": "fitness_center"},
    {"label": "Volume RTV", "value": 1234.56, "dec": 1, "delta": -4.2, "delta_tone": "bad",
     "sub": "vs mese scorso", "icon": "monitoring"},
    {"label": "Panca piana", "value": 82.5, "unit": "kg", "delta": "+2,5 kg",
     "delta_tone": "good", "icon": "emoji_events", "help": "Record personale"},
    {"label": "Durata media", "value": ui.fmt_duration(65), "sub": "per sessione",
     "icon": "schedule"},
    {"label": "Serie", "value": None, "delta": "stabile", "delta_tone": "neutral"},
])

# ── Week strip + ring ─────────────────────────────────────────────────────────
ui.section("Settimana", caption="week_strip + progress_ring.", icon="calendar_month")
c1, c2 = st.columns([2, 1])
with c1:
    with ui.card("week"):
        monday = today - timedelta(days=today.weekday())
        states = ["gym", "rest", "sport", "both", "today", "future", "future"]
        ui.week_strip([
            {"label": ui.IT_WEEKDAY_LETTERS[i], "state": s,
             "sub": (monday + timedelta(days=i)).day,
             "tooltip": f"{ui.fmt_date(monday + timedelta(days=i), 'weekday')}: {s}",
             "today": i == 4}
            for i, s in enumerate(states)
        ], legend=True)
with c2:
    with ui.card("ring", horizontal=True, horizontal_alignment="distribute"):
        ui.progress_ring(0.75, "3/4", caption="sessioni questa settimana", sub_text="obiettivo")
        ui.progress_ring(1.2, "5/4", caption="obiettivo superato", size=96)
        ui.progress_ring(0, "0/4", caption="ancora niente", size=96)

# ── Badges, dots, callouts ────────────────────────────────────────────────────
ui.section("Badge, chip e messaggi", icon="label")
with ui.card("badges"):
    st.html(" ".join([
        ui.badge("Neutro"), ui.badge("Accento", "accent", icon="bolt"),
        ui.badge("Record", "good", icon="emoji_events"), ui.badge("Stallo", "warn", icon="warning"),
        ui.badge("Calo", "serious", icon="trending_down"), ui.badge("Critico", "crit", icon="report"),
        ui.badge("Info", "info", icon="info"),
    ]))
    st.html(" &nbsp; ".join(ui.muscle_dot(m) for m in MUSCLES))
    ui.callout("Hai allenato le gambe 2 volte questa settimana: ottimo ritmo.",
               title="Ben fatto", tone="good")
    ui.callout("Il volume dei femorali è sotto il 50% del riferimento da 3 settimane.",
               title="Attenzione", tone="warn")
    ui.callout("ACWR a 1,6: rischio di sovraccarico, valuta una giornata leggera.",
               title="Carico elevato", tone="crit")
    ui.callout("Suggerimento: registra l'RPE per stimare meglio il carico.", tone="info")

# ── Bar list ──────────────────────────────────────────────────────────────────
ui.section("Equilibrio muscolare", caption="bar_list con marker al 100% del riferimento.",
           icon="balance")
b1, b2 = st.columns(2)
rng = np.random.default_rng(7)
with b1:
    with ui.card("bars_ref"):
        pct = rng.uniform(0.3, 1.4, len(MUSCLES))
        ui.bar_list([{"label": m, "value": p, "max": 1.5, "marker": 1.0,
                      "dot": ui.muscle_color(m), "color": ui.muscle_color(m),
                      "right_text": ui.fmt_pct(p)} for m, p in zip(MUSCLES, pct)])
with b2:
    with ui.card("bars_plain"):
        vals = rng.uniform(1, 12, len(MUSCLES))
        ui.bar_list([{"label": m, "value": v, "max": vals.max()} for m, v in zip(MUSCLES, vals)])

# ── Cards ─────────────────────────────────────────────────────────────────────
ui.section("Card", caption="card(key, variant='default' | 'hero' | 'subtle').", icon="dashboard")
k1, k2, k3 = st.columns(3)
with k1:
    with ui.card("demo_hero", variant="hero"):
        st.markdown("**Prossimo allenamento**")
        st.caption("Upper 1 · 6 esercizi · circa 55 min")
        st.button("Inizia allenamento", type="primary", icon=":material/play_arrow:",
                  width="stretch")
with k2:
    with ui.card("demo_default"):
        st.metric("Peso corporeo", "78,4 kg", "-0,6 kg", delta_color="inverse",
                  chart_data=[79.4, 79.1, 79.0, 78.8, 78.9, 78.4], chart_type="area")
with k3:
    with ui.card("demo_subtle", variant="subtle"):
        st.markdown("**Card sobria** per elementi annidati.")
        st.html(ui.badge("2 serie", "neutral") + " " + ui.badge("AMRAP 12", "accent"))

# ── Empty states ──────────────────────────────────────────────────────────────
ui.section("Stati vuoti", icon="inbox")
e1, e2 = st.columns(2)
with e1:
    ui.empty_state("Nessuna attività sportiva", "Registra la tua prima corsa o partita "
                   "per vedere il carico di allenamento.", icon="directions_run")
with e2:
    # In the app action_page is a page file (e.g. "views/workout.py"); this standalone
    # gallery has no page registry, so the demo links to an external URL.
    ui.empty_state("Nessuna sessione", "Inizia un allenamento: i dati compariranno qui.",
                   icon="fitness_center", action_label="Sfoglia le icone Material",
                   action_page="https://fonts.google.com/icons", action_icon="arrow_forward")

# ── Native widgets (restyled by CSS) ──────────────────────────────────────────
ui.section("Widget nativi", caption="Pulsanti, tab, controlli segmentati, input.", icon="tune")
with ui.card("widgets"):
    t1, t2, t3 = st.tabs(["Riepilogo", "Dettagli", "Storico"])
    with t1:
        st.segmented_control("Periodo", ["4 sett.", "12 sett.", "26 sett.", "52 sett."],
                             default="12 sett.", key="seg")
        st.pills("Muscoli", MUSCLES[:4], selection_mode="multi", default=MUSCLES[:2], key="pills")
        bc1, bc2, bc3 = st.columns(3)
        bc1.button("Primario", type="primary", width="stretch")
        bc2.button("Secondario", width="stretch")
        bc3.button("Terziario", type="tertiary", icon=":material/close:")
        m1, m2, m3 = st.columns(3)
        m1.metric("Sessioni", 14, 3)
        m2.metric("Volume", "1.234", "-4%", border=True)
        m3.metric("e1RM", "102,5 kg", "+2,5 kg")
    with t2:
        i1, i2 = st.columns(2)
        i1.text_input("Nota", placeholder="Come è andata?")
        i2.number_input("Carico (kg)", value=22.5, step=2.5)
        i1.selectbox("Esercizio", ["Panca piana", "Squat", "Stacco"])
        i2.slider("RPE", 1, 10, 7)
        st.toggle("Mostra riferimento", value=True)
    with t3:
        df = pd.DataFrame({
            "Data": [ui.fmt_date(today - timedelta(days=d), "weekday") for d in (1, 3, 6, 8)],
            "Esercizio": ["Panca piana", "Squat", "Stacco", "Trazioni"],
            "Dettaglio": [ui.format_history_entry(r) for r in [
                {"type": "weighted", "sets": 4, "reps": 8, "value": 80, "set_type": "amrap",
                 "reps_actual": 11},
                {"type": "weighted", "sets": 4, "reps": 6, "value": 100, "set_type": "drop_inverse",
                 "value2": 110, "reps_actual": 4, "value_drop": 80, "reps_drop": 9},
                {"type": "weighted", "sets": 3, "reps": 5, "value": 140, "set_type": "fixed_plus",
                 "value2": 150},
                {"type": "weighted_bw", "sets": 4, "reps": 8, "value": -15, "set_type": "standard"},
            ]],
        })
        st.dataframe(df, hide_index=True, width="stretch")
    with st.expander("Espandi per i dettagli"):
        st.write("Contenuto dell'expander.")
    st.info("Messaggio informativo.", icon=":material/info:")
    st.success("Sessione salvata.", icon=":material/check_circle:")
    st.warning("Peso corporeo mancante.", icon=":material/warning:")
    st.error("Errore di esempio.", icon=":material/error:")
    if st.button("Festeggia un record", icon=":material/celebration:"):
        ui.celebrate("Nuovo record su panca piana: 85 kg!")

# ── Charts ────────────────────────────────────────────────────────────────────
ui.section("Grafici", caption="style_fig + plot: barre impilate, linee, radar, heatmap.",
           icon="bar_chart")
weeks = pd.date_range(end=pd.Timestamp(today) - pd.Timedelta(days=today.weekday()),
                      periods=12, freq="W-MON")
x = [ui.fmt_date(w, "short") for w in weeks]
x[-1] += " (in corso)"
with ui.card("chart_stack"):
    fig = go.Figure()
    for m in MUSCLES:
        fig.add_bar(x=x, y=rng.uniform(0.5, 3.0, len(x)), name=m,
                    marker_color=ui.muscle_color(m),
                    hovertemplate=f"{m}: %{{y:.2f}}<extra></extra>")
    fig.update_layout(barmode="stack", yaxis_title="RTV / settimana")
    ui.ref_line(fig, 16.0, "Riferimento", ui.fmt_num(16.0))
    ui.plot(ui.style_fig(fig, height=360, hovermode="x unified"), key="g_stack")

g1, g2 = st.columns(2)
with g1:
    with ui.card("chart_line"):
        sessions = pd.date_range(end=pd.Timestamp(today), periods=10, freq="5D")
        load = 70 + np.cumsum(rng.choice([0, 0, 2.5], len(sessions)))
        e1rm = load * (1 + 8 / 30)
        fig = go.Figure()
        fig.add_scatter(x=[ui.fmt_date(d) for d in sessions], y=load, name="Carico",
                        mode="lines+markers", line_color=ui.SERIES[0],
                        hovertemplate="%{x}: %{y:.1f} kg<extra>Carico</extra>")
        fig.add_scatter(x=[ui.fmt_date(d) for d in sessions], y=e1rm, name="1RM stimato",
                        mode="lines+markers", line=dict(color=ui.SERIES[1], dash="dot"),
                        hovertemplate="%{x}: %{y:.1f} kg<extra>1RM stimato</extra>")
        fig.update_yaxes(range=ui.padded_range(pd.concat([pd.Series(load), pd.Series(e1rm)])),
                         title="kg")
        ui.plot(ui.style_fig(fig, height=300), key="g_line")
with g2:
    with ui.card("chart_radar"):
        cur = rng.uniform(2, 9, len(MUSCLES))
        prev = rng.uniform(2, 9, len(MUSCLES))
        theta = MUSCLES + [MUSCLES[0]]
        fig = go.Figure()
        fig.add_scatterpolar(r=list(prev) + [prev[0]], theta=theta, name="Precedente",
                             fill="toself", line=dict(color=ui.MUTED, dash="dash"),
                             fillcolor=ui.rgba(ui.MUTED, 0.10))
        fig.add_scatterpolar(r=list(cur) + [cur[0]], theta=theta, name="Corrente",
                             fill="toself", line=dict(color=ui.SERIES[0]),
                             fillcolor=ui.rgba(ui.SERIES[0], 0.15))
        ui.plot(ui.style_fig(fig, height=300), key="g_radar")

h1, h2 = st.columns(2)
with h1:
    with ui.card("chart_hbar"):
        vals = rng.uniform(1, 10, len(MUSCLES))
        fig = go.Figure(go.Bar(x=vals, y=MUSCLES, orientation="h", name="RTV",
                               marker_color=[ui.muscle_color(m) for m in MUSCLES],
                               hovertemplate="%{y}: %{x:.2f}<extra></extra>"))
        fig.update_yaxes(autorange="reversed")
        ui.plot(ui.style_fig(fig, height=300, legend=False), key="g_hbar")
with h2:
    with ui.card("chart_heat"):
        cap = 4
        weeks_n = 26
        z = rng.integers(0, cap + 1, size=(3, weeks_n)).tolist()
        fig = go.Figure(go.Heatmap(
            z=z, x=list(range(1, weeks_n + 1)), y=["2024", "2025", "2026"],
            colorscale=ui.stepped_scale([ui.TRACK] + ui.SEQ[2:2 + cap]),
            zmin=-0.5, zmax=cap + 0.5, xgap=3, ygap=3,
            colorbar=dict(title=dict(text="Sessioni", side="right"),
                          tickvals=list(range(cap + 1)),
                          ticktext=[str(i) for i in range(cap)] + [f"{cap}+"]),
            hovertemplate="%{y} · sett. %{x}: %{z} sessioni<extra></extra>"))
        fig.update_yaxes(type="category", showgrid=False)
        fig.update_xaxes(showgrid=False, showline=False, title="Settimana")
        ui.plot(ui.style_fig(fig, height=220, legend=False), key="g_heat")

# ── Formatting ────────────────────────────────────────────────────────────────
ui.section("Formattazione italiana", icon="translate")
with ui.card("fmt"):
    now = datetime.now()
    rows = [
        ("fmt_num(1234.5)", ui.fmt_num(1234.5)),
        ("fmt_num(22.0)", ui.fmt_num(22.0)),
        ("fmt_num(-3.25, 2)", ui.fmt_num(-3.25, 2)),
        ("fmt_num(2.5, sign=True)", ui.fmt_num(2.5, sign=True)),
        ("fmt_kg(22.5)", ui.fmt_kg(22.5)),
        ("fmt_kg(61.25)", ui.fmt_kg(61.25)),
        ("fmt_pct(0.824)", ui.fmt_pct(0.824)),
        ("fmt_date(oggi, 'short')", ui.fmt_date(today, "short")),
        ("fmt_date(oggi, 'long')", ui.fmt_date(today, "long")),
        ("fmt_date(oggi, 'weekday')", ui.fmt_date(today, "weekday")),
        ("fmt_date(oggi, 'day_month')", ui.fmt_date(today, "day_month")),
        ("fmt_date('2025-03-02', 'short')", ui.fmt_date("2025-03-02", "short")),
        ("fmt_relative(-1 g / -3 g / -15 g / -100 g / -400 g)",
         " · ".join(ui.fmt_relative(today - timedelta(days=d)) for d in (1, 3, 15, 100, 400))),
        ("fmt_duration(45 / 65 / 120)", " · ".join(ui.fmt_duration(m) for m in (45, 65, 120))),
        ("plural(1 / 3, 'sessione', 'sessioni')",
         f"{ui.plural(1, 'sessione', 'sessioni')} · {ui.plural(3, 'sessione', 'sessioni')}"),
        ("greeting(now)", ui.greeting(now)),
    ]
    st.dataframe(pd.DataFrame(rows, columns=["Chiamata", "Risultato"]), hide_index=True,
                 width="stretch")

# ── Responsive helpers ────────────────────────────────────────────────────────
ui.section("Responsive", caption="desktop_only / mobile_only.", icon="devices")
with ui.desktop_only("demo"):
    ui.callout("Visibile solo su schermi larghi (> 640px).", tone="neutral", icon="computer")
with ui.mobile_only("demo"):
    ui.callout("Visibile solo su telefono (≤ 640px).", tone="neutral", icon="smartphone")

# ── Palette ───────────────────────────────────────────────────────────────────
ui.section("Palette", caption="Serie categoriali (ordine muscoli), stati e scala sequenziale.",
           icon="palette")
with ui.card("palette"):
    sw = lambda c, label: (f'<span style="display:inline-flex;align-items:center;gap:.4rem;'
                           f'margin:0 1rem .4rem 0"><i class="gt-dot" style="background:{c};'
                           f'width:1rem;height:1rem;border-radius:4px"></i>{label}</span>')
    st.html("".join(sw(c, m) for c, m in zip(ui.SERIES, MUSCLES)))
    st.html("".join(sw(getattr(ui, k), k.title()) for k in ("GOOD", "WARN", "SERIOUS", "CRIT",
                                                            "MUTED", "ACCENT", "SPORT")))
    st.html("".join(sw(c, f"SEQ {i}") for i, c in enumerate(ui.SEQ)))
