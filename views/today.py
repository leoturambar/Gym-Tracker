"""
Oggi — the daily dashboard (default page, app root).

Answers at a glance: what to do today (next workout from the routine rotation,
with the primary action), how the week is going (target ring + Mon–Sun strip),
what was achieved (streak, month, records, stalls, muscles, training load) and
the latest session / activity, closed by a compact consistency heatmap.

Hand-offs to other pages go through the shared session_state keys
(nav_workout_day_id, nav_progress_exercise) + st.switch_page. Pure helpers and
Italian copy live in views/today_logic.py.
"""
from __future__ import annotations

import html
from datetime import date, timedelta

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

import data_manager as dm
import library
import metrics
import ui
from config import FEELING_LABELS, get_sport, get_sports
from views import today_logic as tl

WORKOUT_PAGE = "views/workout.py"
SPORT_PAGE = "views/sport.py"
ANALYSIS_PAGE = "views/analysis.py"
PROFILE_PAGE = "views/profile.py"
HEATMAP_WEEKS = 18
PREVIEW_EXERCISES = 4
LIST_MAX = 4


def _esc(text) -> str:
    return html.escape("" if text is None else str(text))


# ── Navigation hand-offs ─────────────────────────────────────────────────────

def _go_workout(day_id: int | None = None) -> None:
    if day_id is not None:
        st.session_state["nav_workout_day_id"] = int(day_id)
    st.switch_page(WORKOUT_PAGE)


def _go_progress(exercise: str) -> None:
    st.session_state["nav_progress_exercise"] = exercise
    st.switch_page(ANALYSIS_PAGE)


# ── Quick bodyweight dialog ──────────────────────────────────────────────────

def _open_bw_dialog() -> None:
    st.session_state["today_bw_open"] = True


def _close_bw_dialog() -> None:
    st.session_state["today_bw_open"] = False


@st.dialog("Registra il peso", icon=":material/monitor_weight:", on_dismiss=_close_bw_dialog)
def _bodyweight_dialog(last: dict | None) -> None:
    if last:
        st.caption(f"Ultima misurazione: {ui.fmt_kg(last['value'], 1)} "
                   f"il {ui.fmt_date(last['date'])}.")
    else:
        st.caption("Serve per calcolare il volume relativo (RTV) degli esercizi con i pesi.")
    with st.form("today_bw_form", border=False):
        bw = st.number_input("Peso corporeo (kg)", min_value=30.0, max_value=250.0,
                             value=float(last["value"]) if last else 75.0,
                             step=0.1, format="%.1f")
        on = st.date_input("Data", value=date.today(), max_value=date.today(),
                           format="DD/MM/YYYY")
        if st.form_submit_button("Salva peso", type="primary", width="stretch",
                                 icon=":material/check:"):
            dm.save_bodyweight(round(float(bw), 1), str(on))
            st.session_state["today_bw_open"] = False
            st.session_state["today_toast"] = f"Peso registrato: {ui.fmt_kg(bw, 1)}"
            st.rerun()


# ── Small render helpers ─────────────────────────────────────────────────────

def _row_html(icon: str, title: str, lines: list[str], tone: str = "accent") -> str:
    """Icon tile + bold title + muted lines (strings are escaped, badges are not)."""
    tile_bg = f"color-mix(in srgb, {ui.tone_color(tone)} 14%, transparent)"
    body = "".join(f'<div style="font-size:.85rem;line-height:1.45;color:var(--gt-text-2);'
                   f'margin-top:.1rem">{ln}</div>' for ln in lines if ln)
    return (f'<div style="display:flex;gap:.7rem;align-items:flex-start;min-width:0">'
            f'<div class="gt-section-icon" style="width:2rem;height:2rem;background:{tile_bg}">'
            f'{ui.icon(icon)}</div><div style="min-width:0">'
            f'<div style="font-weight:600;color:var(--gt-text);line-height:1.3">{_esc(title)}</div>'
            f'{body}</div></div>')


def _link_row(key: str, row_html: str, on_click_exercise: str) -> None:
    """A list row with an 'Apri' button that opens the exercise in Analisi > Progressi."""
    with st.container(horizontal=True, vertical_alignment="center", gap="small",
                      key=f"today_row_{key}"):
        st.html(row_html, width="stretch")
        if st.button("Apri", key=f"today_open_{key}", type="tertiary",
                     icon=":material/arrow_forward:", icon_position="right",
                     help="Apri in Analisi › Progressi"):
            _go_progress(on_click_exercise)


def _list_rows(rows: list[tuple[str, str]]) -> str:
    """Two-column rows (label left, value right) reusing the bar-list head styles."""
    cells = "".join(
        f'<div class="gt-bar-head" style="margin:0"><span class="gt-bar-label">{label}</span>'
        f'<span class="gt-bar-value">{_esc(value)}</span></div>'
        for label, value in rows)
    return f'<div class="gt-bars gt-list-rows" style="gap:.55rem">{cells}</div>'


def _legend(items: list[tuple[str, str]]) -> str:
    return ('<div class="gt-legend">' + "".join(
        f'<span><i class="gt-dot" style="background:{c}"></i>{_esc(lbl)}</span>'
        for lbl, c in items) + "</div>")


# ── Data ─────────────────────────────────────────────────────────────────────

_toast = st.session_state.pop("today_toast", None)
if _toast:
    st.toast(_toast, icon=":material/check_circle:")

today = date.today()
settings = dm.load_settings()
target = int(settings.get("weekly_target") or 4)
athlete = str(settings.get("athlete_name") or "").strip()

df_raw = dm.load_sessions()
df = metrics.enrich_with_bodyweight(df_raw) if not df_raw.empty else df_raw
acts = dm.load_activities()
bw_info = tl.bodyweight_summary(dm.load_bodyweight(), today)
draft = dm.load_draft()
days = library.get_effective_days()
sports = get_sports()

has_gym, has_acts = not df.empty, not acts.empty
sessions = metrics.session_table(df) if has_gym else pd.DataFrame(columns=metrics.SESSION_TABLE_COLS)
week = metrics.week_overview(df, acts, target=target)
active = metrics.active_days(df, acts)
streak, best_streak = metrics.weekly_streak(df, acts)
prs30 = metrics.recent_prs(df, 30) if has_gym else []
records = metrics.exercise_records(df) if has_gym else pd.DataFrame()
last_vals = dm.get_last_exercise_values(df_raw) if has_gym else {}

today_key, yday_key = today.isoformat(), (today - timedelta(days=1)).isoformat()
today_cell = next((d for d in week["days"] if d["is_today"]), {"gym": 0, "sport": 0})

# ── Header ───────────────────────────────────────────────────────────────────

ui.page_header(
    f"{ui.greeting()}, {athlete}" if athlete else ui.greeting(),
    subtitle=tl.headline({
        "has_data": has_gym or has_acts,
        "trained_today": bool(today_cell["gym"] or today_cell["sport"]),
        "prs_today": [p for p in prs30 if p["date"] == today_key],
        "prs_yesterday": [p for p in prs30 if p["date"] == yday_key],
        "done": week["done"], "target": week["target"], "remaining": week["remaining"],
        "days_left": 7 - today.weekday(),
        "days_since": tl.days_since_last(active, today),
        "streak": streak,
    }),
    eyebrow=ui.fmt_date(today, "long"),
)

# ── In-progress workout banner ───────────────────────────────────────────────

if draft:
    d_label = tl.draft_day_label(draft, library.get_day(draft.get("day_id"))
                                 if str(draft.get("day_id", "")).lstrip("-").isdigit() else None)
    d_bits = [tl.draft_elapsed_text(draft)]
    n_ex = tl.draft_exercise_count(draft)
    if n_ex:
        d_bits.append(ui.plural(n_ex, "esercizio", "esercizi"))
    with ui.card("today_draft"):
        with st.container(horizontal=True, vertical_alignment="center", gap="small"):
            st.html(_row_html("timer", f"Allenamento in corso · {d_label}",
                              [_esc(" · ".join(b for b in d_bits if b)
                                    or "I dati inseriti sono al sicuro: riprendi da dove eri rimasto.")]),
                    width="stretch")
            if st.button("Riprendi", key="today_resume", type="primary",
                         icon=":material/play_arrow:"):
                _go_workout()

# ── Hero: next workout + this week ───────────────────────────────────────────

col_next, col_week = st.columns([1.35, 1], gap="medium")

with col_next:
    sugg, reason = metrics.next_day_suggestion(df, days)
    if sugg is None:
        ui.empty_state("Nessun giorno nella scheda",
                       "Aggiungi o mostra un giorno di allenamento dal Profilo per avere "
                       "qui il prossimo allenamento.", icon="event_busy",
                       action_label="Apri la scheda", action_page=PROFILE_PAGE,
                       action_icon="arrow_forward", key="today_no_days")
    else:
        code = sugg.get("code") or f"D{sugg['id']}"
        main_ex = [e for e in sugg.get("exercises", []) if e.get("type") != "excluded"]
        # Last session of this day (same-day prefill, like the logger) + typical duration
        same_vals, durations = {}, pd.Series(dtype=float)
        if has_gym:
            dd = df_raw[pd.to_numeric(df_raw["day_id"], errors="coerce") == int(sugg["id"])]
            if not dd.empty:
                dd = dd.sort_values(["date", "session_id"])
                last = dd[(dd["session_id"] == dd.iloc[-1]["session_id"])
                          & ~dd["skipped"].astype(bool)]
                same_vals = {r["exercise"]: r.to_dict() for _, r in last.iterrows()}
                durations = pd.to_numeric(dd.drop_duplicates("session_id")["duration_min"],
                                          errors="coerce").dropna()

        with ui.card("today_next", variant="hero"):
            st.html(f'<div class="gt-eyebrow">Prossimo allenamento</div>'
                    f'<div class="gt-title" role="heading" aria-level="2" '
                    f'style="font-size:1.7rem">{_esc(code)} · {_esc(sugg["name"])}</div>'
                    + (f'<div class="gt-subtitle" style="margin-top:.2rem">{_esc(sugg["sub"])}</div>'
                       if sugg.get("sub") else ""))
            chips = [{"label": ui.plural(len(main_ex), "esercizio", "esercizi"),
                      "icon": "fitness_center"}]
            if len(durations):
                chips.append({"label": f"circa {ui.fmt_duration(durations.tail(5).median())}",
                              "icon": "schedule"})
            if sugg.get("last_done"):
                chips.append({"label": f"Ultima volta {ui.fmt_relative(sugg['last_done'])}",
                              "icon": "history"})
            else:
                chips.append({"label": "Mai fatto finora", "icon": "new_releases",
                              "tone": "accent"})
            ui.chip_row(chips)
            st.caption(reason)

            rows = []
            for e in main_ex[:PREVIEW_EXERCISES]:
                name = e["name"]
                if name in same_vals:
                    value = tl.entry_text(e["type"], same_vals[name])
                elif name in last_vals:
                    value = tl.entry_text(e["type"], last_vals[name])
                elif e.get("default") is not None:
                    value = tl.entry_text(e["type"], {"value": e["default"], "sets": e.get("sets"),
                                                      "reps": e.get("reps")}) + " · predefinito"
                else:
                    value = f"{e.get('sets', 4)}×{e.get('reps', 10)}"
                groups = e.get("muscle_groups") or []
                dot = (f'<i class="gt-dot" style="background:{ui.muscle_color(groups[0])}"></i>'
                       if groups else '<i class="gt-dot" style="background:var(--gt-muted)"></i>')
                rows.append((f"{dot}<span>{_esc(name)}</span>", value))
            if rows:
                st.html(_list_rows(rows))
            if len(main_ex) > PREVIEW_EXERCISES:
                st.caption(f"+ {ui.plural(len(main_ex) - PREVIEW_EXERCISES, 'altro esercizio', 'altri esercizi')}")
            elif not main_ex:
                st.caption("Questo giorno non ha ancora esercizi: li aggiungi mentre ti alleni.")

            if st.button(f"Inizia {code} · {sugg['name']}", key="today_start",
                         type="secondary" if draft else "primary",
                         icon=":material/play_arrow:", width="stretch"):
                _go_workout(int(sugg["id"]))

            with st.container(horizontal=True, gap="small"):
                with st.popover("Altro giorno", icon=":material/swap_horiz:"):
                    options = [int(d["id"]) for d in days] + [0]
                    labels = {int(d["id"]): f"{d['code']} · {d['name']}" for d in days}
                    labels[0] = "Libero"
                    pick = st.pills("Scegli il giorno", options, key="today_pick_day",
                                    format_func=lambda i: labels.get(i, str(i)))
                    st.caption("«Libero» apre un allenamento senza scheda.")
                    if pick is not None:
                        _go_workout(int(pick))
                if st.button("Registra attività", key="today_log_activity",
                             icon=":material/directions_run:"):
                    st.switch_page(SPORT_PAGE)
                st.button("Registra peso", key="today_log_bw", on_click=_open_bw_dialog,
                          icon=":material/monitor_weight:")

with col_week:
    with ui.card("today_week"):
        ui.section("Questa settimana",
                   caption=f"{ui.fmt_date(week['week_start'])} – {ui.fmt_date(week['week_end'])}",
                   icon="calendar_month")
        done, tgt = week["done"], week["target"]
        with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
            with st.container(width=128):
                ui.progress_ring(week["pct"], f"{done}/{tgt}" if tgt else str(done),
                                 sub_text="obiettivo" if tgt else "allenamenti", size=118,
                                 color=ui.GOOD if tgt and done >= tgt else None)
            with st.container():
                st.html(f'<div class="gt-section-title">{_esc(tl.week_status_line(done, tgt))}</div>'
                        f'<div class="gt-section-caption">Palestra e sport contano entrambi.</div>')
                wk_chips = [
                    {"label": ui.plural(week["sessions"], "in palestra", "in palestra"),
                     "icon": "fitness_center"},
                    {"label": ui.plural(week["activities"], "attività sportiva",
                                        "attività sportive"),
                     "icon": "directions_run"},
                ]
                if week["minutes"] > 0:
                    wk_chips.append({"label": ui.fmt_duration(week["minutes"]), "icon": "schedule"})
                if week["rtv"] > 0:
                    wk_chips.append({"label": f"RTV {ui.fmt_num(week['rtv'], 1)}", "icon": "monitoring"})
                if week["volume_kg"] > 0:
                    wk_chips.append({"label": f"{ui.fmt_num(week['volume_kg'], 0)} kg sollevati",
                                     "icon": "weight"})
                ui.chip_row(wk_chips)

        strip = []
        for i, d in enumerate(week["days"]):
            if d["gym"] and d["sport"]:
                state = "both"
            elif d["gym"]:
                state = "gym"
            elif d["sport"]:
                state = "sport"
            elif d["is_today"]:
                state = "today"
            elif d["is_future"]:
                state = "future"
            else:
                state = "rest"
            what = []
            if d["gym"]:
                what.append(ui.plural(d["gym"], "sessione in palestra", "sessioni in palestra"))
            for sp in d["sports"]:
                what.append(get_sport(sp, sports)["label"])
            tip = (f"{ui.fmt_date(d['date'], 'weekday')}: "
                   + (", ".join(what) if what else ("da fare" if d["is_future"] or d["is_today"]
                                                     else "riposo")))
            strip.append({"label": ui.IT_WEEKDAY_LETTERS[i], "state": state, "sub": d["day_num"],
                          "tooltip": tip, "today": d["is_today"]})
        ui.week_strip(strip, legend=True)

if st.session_state.get("today_bw_open"):
    _bodyweight_dialog(bw_info)

# ── KPI tiles ────────────────────────────────────────────────────────────────

month = tl.month_counts(active, today)
m_delta = month["cur"] - month["prev"]
pr_ex = {p["exercise"] for p in prs30}
tiles = [
    {"label": "Serie attiva", "value": streak, "dec": 0,
     "unit": "sett.", "icon": "local_fire_department",
     "sub": ("il tuo record!" if streak and streak >= best_streak and best_streak > 1
             else f"record {best_streak} sett." if best_streak else "allenati per iniziarla"),
     "help": "Settimane consecutive con almeno un allenamento (palestra o sport)."},
    {"label": "Allenamenti del mese", "value": month["cur"], "dec": 0, "icon": "event_available",
     "delta": ((f"{m_delta:+d}".replace("-", "−") if m_delta else "pari")
               if month["cur"] or month["prev"] else None),
     "delta_tone": "good" if m_delta > 0 else "neutral",
     "sub": (f"vs stesso punto di {ui.IT_MONTHS[month['prev_month']]}"
             if month["cur"] or month["prev"] else "il primo è il più importante"),
     "help": "Sessioni in palestra + attività sportive dal 1° del mese."},
    {"label": "Record in 30 giorni", "value": len(prs30), "dec": 0, "icon": "emoji_events",
     "sub": (f"su {ui.plural(len(pr_ex), 'esercizio', 'esercizi')}" if prs30
             else "il prossimo può essere oggi"),
     "help": "Nuovi massimi di 1RM stimato (o carico) negli ultimi 30 giorni."},
]
if bw_info:
    tiles.append({"label": "Peso corporeo", "value": bw_info["value"], "dec": 1, "unit": "kg",
                  "icon": "monitor_weight",
                  "delta": (f"{ui.fmt_num(bw_info['delta'], 1, sign=True)} kg"
                            if bw_info["delta"] is not None else None),
                  "delta_tone": "neutral",
                  "sub": bw_info["delta_label"] or f"il {ui.fmt_date(bw_info['date'])}"})
else:
    tiles.append({"label": "Peso corporeo", "value": None, "icon": "monitor_weight",
                  "sub": "registralo per un RTV preciso"})
ui.stat_tiles(tiles)

# ── Records / stalls ─────────────────────────────────────────────────────────

col_rec, col_stall = st.columns(2, gap="medium")

with col_rec:
    with ui.card("today_records"):
        ui.section("Record recenti", caption="Ultimi 30 giorni", icon="emoji_events")
        grouped = tl.group_prs(prs30)
        if not grouped:
            ui.empty_state("Nessun record negli ultimi 30 giorni",
                           "Aggiungi un po' di carico o una ripetizione: qui festeggeremo "
                           "ogni miglioramento." if has_gym else
                           "Registra qualche allenamento: qui festeggeremo i tuoi miglioramenti.",
                           icon="emoji_events")
        for i, p in enumerate(grouped[:LIST_MAX]):
            gain = (p["value"] - p["previous"]) if pd.notna(p.get("previous")) else None
            lines = [_esc(tl.pr_text(p))]
            meta = ui.fmt_relative(p["date"]).capitalize()
            if p["count"] > 1:
                meta += f" · {p['count']} record in 30 giorni"
            badge = ui.badge(f"+{ui.fmt_num(gain, 1)} kg", "good", icon="trending_up") if gain else ""
            lines.append(f"{_esc(meta)} {badge}")
            _link_row(f"pr_{i}", _row_html("emoji_events", p["exercise"], lines, tone="good"),
                      p["exercise"])
        if len(grouped) > LIST_MAX:
            st.caption(f"…e altri {len(grouped) - LIST_MAX} esercizi con un record.")

with col_stall:
    with ui.card("today_stalls"):
        ui.section("Da sbloccare",
                   caption=f"Esercizi senza record da {metrics.STALL_SESSIONS}+ sedute",
                   icon="lock_open")
        stalled = tl.stalled_rows(records, metrics.STALL_SESSIONS, today)
        if not has_gym or records is None or records.empty:
            ui.empty_state("Ancora niente da sbloccare",
                           "Quando un esercizio si ferma per qualche seduta, qui trovi "
                           "un consiglio concreto per ripartire.", icon="lock_open")
        elif stalled.empty:
            ui.callout("Nessun esercizio fermo: stai progredendo su tutto quello che fai.",
                       title="Tutto in movimento", tone="good")
        for i, (_, r) in enumerate(stalled.head(LIST_MAX).iterrows()):
            best = r["best_e1rm"] if pd.notna(r["best_e1rm"]) else r["max_load"]
            what = "1RM stimato" if pd.notna(r["best_e1rm"]) else "carico"
            lines = [
                _esc(f"Fermo da {int(r['since_pr'])} sedute · record {what} "
                     f"{ui.fmt_kg(best, 1)} il {ui.fmt_date(r['pr_date'])}"),
                f'<span style="color:var(--gt-text)">'
                f'{_esc(tl.unlock_hint(r["type"], int(r["since_pr"]), last_vals.get(r["exercise"])))}'
                f'</span>',
            ]
            _link_row(f"stall_{i}", _row_html("lock_open", r["exercise"], lines, tone="warn"),
                      r["exercise"])
        if len(stalled) > LIST_MAX:
            st.caption(f"…e altri {len(stalled) - LIST_MAX} esercizi fermi: li trovi in Analisi.")

# ── Muscles (7 days) / training load ─────────────────────────────────────────

col_mus, col_load = st.columns(2, gap="medium")

with col_mus:
    with ui.card("today_muscles"):
        ui.section("Muscoli negli ultimi 7 giorni",
                   caption="% del volume settimanale dell'atleta di riferimento (tacca = 100%)",
                   icon="accessibility_new")
        mw = metrics.muscle_week_vs_reference(df) if has_gym else []
        trained = [m for m in mw if m["value"] > 0]
        if not trained:
            ui.empty_state("Nessun allenamento in palestra negli ultimi 7 giorni",
                           "Fai una sessione e vedrai quali muscoli hai lavorato e quanto.",
                           icon="fitness_center", action_label="Vai ad Allenamento",
                           action_page=WORKOUT_PAGE, action_icon="arrow_forward",
                           key="today_muscles_empty")
        else:
            with_ref = [m for m in mw if m["pct"] is not None]
            vmax = max(1.2, min(2.0, max((m["pct"] for m in with_ref), default=1.0) * 1.05))
            ui.bar_list([{
                "label": m["muscle"],
                "value": m["pct"] if m["pct"] is not None else 0.0,
                "max": vmax, "marker": 1.0 if m["pct"] is not None else None,
                "dot": ui.muscle_color(m["muscle"]), "color": ui.muscle_color(m["muscle"]),
                "right_text": (ui.fmt_pct(m["pct"]) if m["pct"] is not None
                               else f"RTV {ui.fmt_num(m['value'], 1)}"),
            } for m in mw])
            if with_ref:
                top = max(with_ref, key=lambda m: m["pct"])
                low = min(with_ref, key=lambda m: m["pct"])
                if top["muscle"] != low["muscle"]:
                    ui.callout(f"{top['muscle']} è il più allenato ({ui.fmt_pct(top['pct'])}); "
                               f"{low['muscle']} è il più indietro ({ui.fmt_pct(low['pct'])}): "
                               "tienilo presente nei prossimi allenamenti.", tone="neutral",
                               icon="balance")
            if bw_info is None:
                ui.callout("Senza peso corporeo gli esercizi con i pesi valgono zero: "
                           "registralo per vedere il volume reale.", title="Manca il peso",
                           tone="warn")
                st.button("Registra il peso", key="today_log_bw_muscles",
                          on_click=_open_bw_dialog, icon=":material/monitor_weight:")
        st.page_link(ANALYSIS_PAGE, label="Equilibrio muscolare completo",
                     icon=":material/arrow_forward:", query_params={"sez": "muscoli"})

with col_load:
    with ui.card("today_load"):
        ui.section("Carico", caption="Rapporto acuto:cronico (7 giorni vs media di 28)",
                   icon="speed")
        acwr = metrics.current_acwr(df, acts)
        if acwr["status"] == "insufficient":
            if acwr["history_days"] == 0:
                ui.callout("Registra durata e RPE (fatica percepita da 1 a 10) alla fine di ogni "
                           "allenamento in palestra e di ogni attività sportiva: qui vedrai se "
                           "stai caricando troppo o troppo poco.",
                           title="Attiva il monitoraggio del carico", tone="info", icon="speed")
            else:
                left = max(28 - int(acwr["history_days"]), 1)
                ui.stat_tiles([{"label": "Carico 7 giorni", "value": acwr["acute"], "dec": 0,
                                "unit": "UA", "icon": "speed",
                                "help": "Somma di durata × RPE degli ultimi 7 giorni."}])
                ui.callout(f"Ancora {ui.plural(left, 'giorno', 'giorni')} di dati e potrai "
                           "confrontare il carico della settimana con la tua media del mese. "
                           "Continua a registrare durata e RPE.",
                           title="Quasi pronto", tone="info", icon="hourglass_top")
        else:
            ui.stat_tiles([
                {"label": "Rapporto", "value": acwr["ratio"], "dec": 2, "icon": "speed",
                 "sub": "zona ideale 0,8–1,3",
                 "help": "Carico degli ultimi 7 giorni diviso la media settimanale degli ultimi 28."},
                {"label": "Carico 7 giorni", "value": acwr["acute"], "dec": 0, "unit": "UA",
                 "icon": "bolt", "sub": f"media {ui.fmt_num(acwr['chronic'], 0)} UA/sett."},
            ])
            ui.callout(tl.acwr_message(acwr["status"]), title=acwr["label"],
                       tone=tl.ACWR_TONES.get(acwr["status"], "info"),
                       icon=tl.ACWR_ICONS.get(acwr["status"]))
        st.page_link(ANALYSIS_PAGE, label="Andamento del carico", icon=":material/arrow_forward:",
                     query_params={"sez": "carico"})

# ── Last session / last activity ─────────────────────────────────────────────

col_last, col_act = st.columns(2, gap="medium")

with col_last:
    with ui.card("today_last_session"):
        ui.section("Ultimo allenamento", icon="fitness_center")
        if sessions.empty:
            ui.empty_state("Ancora nessun allenamento",
                           "Registra la prima sessione: in un minuto sei operativo.",
                           icon="fitness_center", action_label="Inizia ad allenarti",
                           action_page=WORKOUT_PAGE, action_icon="play_arrow",
                           key="today_no_sessions")
        else:
            s = sessions.iloc[-1]
            did = int(pd.to_numeric(s["day_id"], errors="coerce") or 0)
            title = (f"D{did} · {s['day_name']}" if did > 0 and s["day_name"]
                     else str(s["day_name"] or "Allenamento libero"))
            st.html(_row_html("event_available", title,
                              [_esc(f"{ui.fmt_date(s['date'], 'weekday')} · "
                                    f"{ui.fmt_relative(s['date'])}")]))
            chips = [{"label": ui.plural(int(s["n_exercises"]), "esercizio", "esercizi"),
                      "icon": "list"}]
            if pd.notna(s["duration_min"]):
                chips.append({"label": ui.fmt_duration(s["duration_min"]), "icon": "schedule"})
            if pd.notna(s["rpe"]):
                chips.append({"label": f"RPE {ui.fmt_num(s['rpe'], 1)}", "icon": "monitor_heart"})
            if s["rtv"] > 0:
                chips.append({"label": f"RTV {ui.fmt_num(s['rtv'], 1)}", "icon": "monitoring"})
            if s["volume_kg"] > 0:
                chips.append({"label": f"{ui.fmt_num(s['volume_kg'], 0)} kg", "icon": "weight"})
            ui.chip_row(chips)
            sess_prs = [p for p in prs30 if p["session_id"] == int(s["session_id"])]
            if sess_prs:
                st.html('<div class="gt-chips">' + "".join(
                    ui.badge(f"{p['exercise']} · {'1RM ' if p['kind'] == 'e1rm' else ''}"
                             f"{ui.fmt_kg(p['value'], 1)}", "good",
                             icon="emoji_events") for p in sess_prs) + "</div>")
            elif int(s["n_prs"]) > 0:
                ui.chip_row([{"label": ui.plural(int(s["n_prs"]), "record", "record"),
                              "tone": "good", "icon": "emoji_events"}])
            if s["note"]:
                st.caption(f"Nota: {s['note']}")
            st.page_link(WORKOUT_PAGE, label="Vai allo storico", icon=":material/history:")

with col_act:
    with ui.card("today_last_activity"):
        ui.section("Ultima attività sportiva", icon="directions_run")
        if not has_acts:
            ui.empty_state("Nessuna attività sportiva",
                           "Corsa, padel, bici, nuoto: registrale e contano per la settimana "
                           "e per il carico.", icon="directions_run",
                           action_label="Registra un'attività", action_page=SPORT_PAGE,
                           action_icon="add", key="today_no_acts")
        else:
            a = acts.iloc[-1]
            sp = get_sport(a["sport"], sports)
            title = a["title"] or sp["label"]
            st.html(_row_html(sp["icon"], title,
                              [_esc(f"{sp['label']} · {ui.fmt_date(a['date'], 'weekday')} · "
                                    f"{ui.fmt_relative(a['date'])}")], tone="info"))
            chips = []
            if pd.notna(a["duration_min"]):
                chips.append({"label": ui.fmt_duration(a["duration_min"]), "icon": "schedule"})
            if pd.notna(a["distance_km"]) and a["distance_km"] > 0:
                chips.append({"label": f"{ui.fmt_num(a['distance_km'], 2)} km", "icon": "route"})
            pace = metrics.pace_text(a["sport"], a["duration_min"], a["distance_km"])
            if pace:
                chips.append({"label": tl.it_decimals(pace), "icon": "speed"})
            if pd.notna(a["elevation_m"]) and a["elevation_m"] > 0:
                chips.append({"label": f"+{ui.fmt_num(a['elevation_m'], 0)} m", "icon": "landscape"})
            if pd.notna(a["avg_hr"]):
                chips.append({"label": f"{ui.fmt_num(a['avg_hr'], 0)} bpm medi", "icon": "favorite"})
            if pd.notna(a["rpe"]):
                chips.append({"label": f"RPE {ui.fmt_num(a['rpe'], 1)}", "icon": "monitor_heart"})
            load = metrics.activity_load(a)
            if load:
                chips.append({"label": f"carico {ui.fmt_num(load, 0)} UA", "icon": "bolt"})
            if pd.notna(a["feeling"]):
                chips.append({"label": f"Sensazione: {FEELING_LABELS.get(int(a['feeling']), '—').lower()}",
                              "icon": "mood"})
            if chips:
                ui.chip_row(chips)
            if a["note"]:
                st.caption(f"Nota: {a['note']}")
            st.page_link(SPORT_PAGE, label="Vai a Sport", icon=":material/arrow_forward:")

# ── Mini consistency heatmap ─────────────────────────────────────────────────

with ui.card("today_consistency"):
    ui.section("Costanza", caption=f"Ultime {HEATMAP_WEEKS} settimane, giorno per giorno",
               icon="grid_view")
    cal = metrics.day_calendar(df, acts, n_weeks=HEATMAP_WEEKS)
    both_c = ui.SERIES[6]
    colors = [ui.TRACK, ui.ACCENT, ui.SPORT, both_c]
    z = [[None] * HEATMAP_WEEKS for _ in range(7)]
    hover = [[""] * HEATMAP_WEEKS for _ in range(7)]
    future_cells = []
    for r in cal.itertuples(index=False):
        wi, wd = int(r.week_index), int(r.weekday)
        if r.future:
            future_cells.append((wi, wd))
            continue
        v = 3 if (r.gym and r.sport) else 1 if r.gym else 2 if r.sport else 0
        z[wd][wi] = v
        what = {0: "riposo", 1: "palestra", 2: "sport", 3: "palestra + sport"}[v]
        hover[wd][wi] = f"{ui.fmt_date(r.date, 'weekday')} · {what}"
    week_starts = list(dict.fromkeys(cal["week_start"]))
    tickvals, ticktext, prev_month = [], [], None
    for i, ws in enumerate(week_starts):
        if ws.month != prev_month:
            tickvals.append(i)
            ticktext.append(ui.IT_MONTHS_SHORT[ws.month - 1])
            prev_month = ws.month
    fig = go.Figure(go.Heatmap(
        z=z, x=list(range(HEATMAP_WEEKS)), y=list(range(7)), text=hover,
        colorscale=ui.stepped_scale(colors), zmin=-0.5, zmax=3.5, showscale=False,
        xgap=3, ygap=3, hovertemplate="%{text}<extra></extra>", hoverongaps=False))
    # Days still to come this week: dashed outline, so the current column reads as a
    # week in progress instead of a stray cell. Today: solid outline around the cell.
    def _cell_rect(wi, wd, **line):
        fig.add_shape(type="rect", x0=wi - 0.44, x1=wi + 0.44, y0=wd - 0.38, y1=wd + 0.38,
                      line=line, fillcolor="rgba(0,0,0,0)", layer="above")
    for wi, wd in future_cells:
        _cell_rect(wi, wd, color=ui.BORDER, width=1, dash="dot")
    t_row = cal[cal["date"] == pd.Timestamp(today)]
    if not t_row.empty:
        _cell_rect(int(t_row.iloc[0]["week_index"]), int(t_row.iloc[0]["weekday"]),
                   color=ui.TEXT, width=2)
    ui.style_fig(fig, height=200, legend=False, margin=dict(l=4, r=4, t=4, b=4))
    fig.update_xaxes(tickmode="array", tickvals=tickvals, ticktext=ticktext, showgrid=False,
                     showline=False, range=[-0.5, HEATMAP_WEEKS - 0.5])
    fig.update_yaxes(tickmode="array", tickvals=list(range(7)), ticktext=metrics.WEEKDAYS_IT,
                     autorange="reversed", showgrid=False, showline=False)
    ui.plot(fig, key="today_heatmap")
    k = metrics.consistency_kpis(df, acts)
    st.html(_legend([("Palestra", ui.ACCENT), ("Sport", ui.SPORT),
                     ("Palestra + sport", both_c), ("Riposo", ui.TRACK)]))
    st.caption(f"Ultime 4 settimane: {ui.plural(k['last4'], 'allenamento', 'allenamenti')} · "
               f"media {ui.fmt_num(k['avg12'], 1)} a settimana nelle ultime 12 · "
               f"{ui.plural(k['this_year'], 'allenamento', 'allenamenti')} quest'anno.")
    st.page_link(ANALYSIS_PAGE, label="Tutta la costanza", icon=":material/arrow_forward:",
                 query_params={"sez": "costanza"})
