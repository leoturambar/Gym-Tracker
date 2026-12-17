"""
Shared helpers for the Sport page (views/sport.py and views/sport_*.py).

- Session-state keys of the page and the view switch.
- Sport lookups, Italian formatting of distances / paces, RPE and feeling anchors.
- Fixed colour slot per sport (palette order by all-time minutes, max 7 + "Altri sport").
- Page CSS (classes prefixed `gt-sp-`) and the HTML of activity / sport cards.

Everything here is page-specific: domain maths stays in metrics.py, data I/O in
data_manager.py. Colour tokens are read from ui at call time (light/dark aware).
"""
from __future__ import annotations

import html
import re
import unicodedata
from datetime import date, datetime

import pandas as pd
import streamlit as st

import metrics
import ui
from config import FEELING_LABELS, get_sport

# ── Session-state keys ───────────────────────────────────────────────────────

K_VIEW = "vista"               # segmented control (bound to ?vista=)
K_VIEW_PENDING = "sp_view_next"  # view to apply at the next full run (set after widgets render)
K_FLASH = "sp_flash"           # {"msg", "icon", "celebrate"} shown once at the next run
K_GEN = "sp_gen"               # log-form generation: bumping it resets every form widget
K_EDIT = "sp_edit_id"          # activity being edited (None = new activity)
K_PRE = "sp_pre_sport"         # sport preselected for the current form generation
K_SAVED = "sp_saved_id"        # activity just saved (confirmation card, shown once)
K_LIST_N = "sp_list_n"         # activities shown in the list (pagination)

VIEWS = ["registra", "attivita", "statistiche"]
VIEW_LABELS = {
    "registra":    ":material/add_circle: Registra",
    "attivita":    ":material/format_list_bulleted: Attività",
    "statistiche": ":material/insights: Statistiche",
}


def go_to_view(view: str) -> None:
    """Switch view at the next full run (safe to call after the switch has rendered)."""
    st.session_state[K_VIEW_PENDING] = view


def set_view_now(view: str) -> None:
    """Switch view from a widget callback (runs before the switch is rendered)."""
    st.session_state[K_VIEW] = view


def flash(msg: str, icon: str = ":material/check_circle:", celebrate: bool = False) -> None:
    """Queue a toast (and balloons when celebrate) for the next run."""
    st.session_state[K_FLASH] = {"msg": msg, "icon": icon, "celebrate": celebrate}


def show_flash() -> None:
    f = st.session_state.pop(K_FLASH, None)
    if not f:
        return
    if f.get("celebrate"):
        ui.celebrate(f["msg"])
    else:
        st.toast(f["msg"], icon=f.get("icon") or ":material/check_circle:")


# ── Form state (shared by the list "Modifica" buttons and the log form) ──────

def new_form(sport_id: str | None = None) -> None:
    """Start a fresh log form (new widget keys), optionally preselecting a sport."""
    st.session_state[K_GEN] = int(st.session_state.get(K_GEN, 0)) + 1
    st.session_state[K_PRE] = sport_id


def start_edit(activity_id: int) -> None:
    """Open an activity in the log form (edit mode)."""
    st.session_state[K_EDIT] = int(activity_id)
    st.session_state.pop(K_SAVED, None)
    new_form(None)


def stop_edit() -> None:
    st.session_state[K_EDIT] = None
    new_form(None)


def edit_from_callback(activity_id: int) -> None:
    """on_click callback: edit an activity and jump to the log form."""
    start_edit(activity_id)
    set_view_now("registra")


# ── Anchors ──────────────────────────────────────────────────────────────────

RPE_OPTIONS = [x / 2 for x in range(2, 21)]          # 1.0 … 10.0 in half steps
RPE_ANCHORS = {
    1: "Molto leggero", 2: "Leggero", 3: "Moderato", 4: "Sostenuto", 5: "Impegnativo",
    6: "Duro", 7: "Molto duro", 8: "Durissimo", 9: "Quasi al limite", 10: "Massimale",
}

FEELING_ICONS = {1: "sentiment_very_dissatisfied", 2: "sentiment_dissatisfied",
                 3: "sentiment_neutral", 4: "sentiment_satisfied",
                 5: "sentiment_very_satisfied"}
FEELING_TONES = {1: "crit", 2: "serious", 3: "neutral", 4: "good", 5: "good"}


def rpe_anchor(v) -> str:
    """'Duro' for 6 or 6.5 (half steps take the lower anchor)."""
    try:
        return RPE_ANCHORS[min(10, max(1, int(float(v))))]
    except (TypeError, ValueError):
        return ""


def rpe_label(v) -> str:
    """Select-slider label: '6 · Duro', '6,5 · Duro'."""
    return f"{ui.fmt_num(v, 1)} · {rpe_anchor(v)}"


def snap_rpe(v, default: float = 5.0) -> float:
    """Round a stored RPE to the nearest slider option (half steps, 1–10)."""
    f = num(v)
    if f is None:
        return default
    return min(10.0, max(1.0, round(f * 2) / 2))


# ── Small helpers ────────────────────────────────────────────────────────────

def num(v):
    """float, or None for missing / NaN / non-numeric values."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def esc(text) -> str:
    return html.escape("" if text is None else str(text))


def slugify(text: str) -> str:
    """Lowercase ASCII id for a custom sport label ('Sci di fondo' → 'sci_di_fondo')."""
    t = unicodedata.normalize("NFKD", str(text)).encode("ascii", "ignore").decode()
    t = re.sub(r"[^a-zA-Z0-9]+", "_", t).strip("_").lower()
    return t or "sport"


def icon_name(icon: str | None) -> str:
    """':material/pool:' → 'pool'."""
    n = str(icon or ":material/sports:")
    if n.startswith(":material/"):
        n = n[len(":material/"):]
    return n.strip(":") or "sports"


def sport_of(sport_id: str, sports: list[dict]) -> dict:
    return get_sport(sport_id, sports)


def sport_pill(sport: dict) -> str:
    """Markdown label with icon for pills: ':material/pool: Nuoto'."""
    return f":material/{icon_name(sport.get('icon'))}: {sport.get('label', '')}"


def distance_unit(sport: dict) -> str:
    """'m' for pool / rowing sports (pace per 100 m or 500 m), 'km' otherwise."""
    return "m" if sport.get("pace") in ("min_100m", "min_500m") else "km"


def fmt_distance(km, sport: dict) -> str:
    """'5,58 km', '12,4 km', '1.750 m' (metres for swimming / rowing)."""
    v = num(km)
    if v is None:
        return "—"
    if distance_unit(sport) == "m":
        return f"{ui.fmt_num(v * 1000, 0)} m"
    return f"{ui.fmt_num(v, 2 if v < 10 else 1)} km"


def fmt_elevation(m) -> str:
    v = num(m)
    return "—" if v is None else f"{ui.fmt_num(v, 0)} m"


def pace_label(sport: dict) -> str:
    return "Velocità" if sport.get("pace") == "kmh" else "Passo"


def fmt_load(v) -> str:
    f = num(v)
    return "—" if f is None else ui.fmt_num(f, 0)


def today() -> date:
    return date.today()


def monday(d) -> pd.Timestamp:
    ts = pd.Timestamp(d).normalize()
    return ts - pd.Timedelta(days=ts.weekday())


# ── Periods (Monday-based weeks, current partial week included) ──────────────

PERIODS = ["4", "12", "52", "all"]
PERIOD_LABELS = {"4": "4 sett.", "12": "12 sett.", "52": "52 sett.", "all": "Tutto"}
PERIOD_LONG = {"4": "4 settimane", "12": "12 settimane", "52": "52 settimane", "all": "sempre"}


def period_weeks(key: str, acts: pd.DataFrame | None = None) -> int:
    """Number of Monday weeks in a period ('all' → since the first activity, min 4)."""
    if key != "all":
        return int(key)
    if acts is None or acts.empty:
        return 4
    first = monday(acts["date"].min())
    return max(4, int((monday(today()) - first).days // 7) + 1)


def period_start(key: str) -> str | None:
    """'YYYY-MM-DD' of the first day of the period (Monday), None for 'all'."""
    if key == "all":
        return None
    start = monday(today()) - pd.Timedelta(weeks=int(key) - 1)
    return start.strftime("%Y-%m-%d")


def filter_since(acts: pd.DataFrame, start: str | None, end: str | None = None) -> pd.DataFrame:
    """Activities with start <= date (< end)."""
    if acts is None or acts.empty:
        return acts
    a = acts
    if start is not None:
        a = a[a["date"] >= start]
    if end is not None:
        a = a[a["date"] < end]
    return a


def last_activity(acts: pd.DataFrame, sport_id: str | None = None,
                  exclude_id: int | None = None):
    """Most recent activity row (optionally of one sport, excluding one id) or None."""
    if acts is None or acts.empty:
        return None
    a = acts
    if sport_id is not None:
        a = a[a["sport"] == sport_id]
    if exclude_id is not None:
        a = a[a["activity_id"] != int(exclude_id)]
    if a.empty:
        return None
    return a.sort_values(["date", "start_time", "activity_id"]).iloc[-1]


# ── Title suggestion ─────────────────────────────────────────────────────────

# sport id → (noun, feminine)
_TITLE_NOUNS = {
    "corsa": ("Corsa", True), "ciclismo": ("Giro in bici", False),
    "nuoto": ("Nuotata", True), "camminata": ("Camminata", True),
    "escursionismo": ("Escursione", True), "calcio": ("Partita di calcio", True),
    "padel": ("Partita di padel", True), "tennis": ("Partita di tennis", True),
    "basket": ("Partita di basket", True), "pallavolo": ("Partita di pallavolo", True),
    "arrampicata": ("Arrampicata", True), "yoga": ("Yoga", False),
    "arti_marziali": ("Allenamento di arti marziali", False),
    "vogatore": ("Sessione al vogatore", True), "sci": ("Sciata", True),
    "hiit": ("Allenamento HIIT", False), "mobilita": ("Sessione di mobilità", True),
    "altro": ("Allenamento", False),
}


def _time_slot(hour: int) -> str:
    if 5 <= hour < 12:
        return "morning"
    if 12 <= hour < 14:
        return "lunch"
    if 14 <= hour < 18:
        return "afternoon"
    if 18 <= hour < 22:
        return "evening"
    return "night"


def suggest_title(sport: dict, when_date: date | None, start=None, distance_km=None) -> str:
    """Auto title: 'Corsa mattutina', 'Giro in bici serale', 'Lungo domenicale', 'Padel della sera'."""
    sid = sport.get("id")
    noun, fem = _TITLE_NOUNS.get(sid, (sport.get("label") or "Allenamento", None))
    d = when_date or today()
    if sid == "corsa" and (num(distance_km) or 0) >= 15:
        return "Lungo domenicale" if d.weekday() == 6 else "Lungo"
    hour = None
    if start is not None and hasattr(start, "hour"):
        hour = start.hour
    elif d == today():
        hour = datetime.now().hour
    if hour is None:
        return noun
    slot = _time_slot(hour)
    if fem is None:      # custom sport: wording that needs no gender agreement
        tail = {"morning": "del mattino", "lunch": "in pausa pranzo",
                "afternoon": "del pomeriggio", "evening": "della sera",
                "night": "di notte"}[slot]
    else:
        tail = {"morning": "mattutina" if fem else "mattutino",
                "lunch": "in pausa pranzo",
                "afternoon": "pomeridiana" if fem else "pomeridiano",
                "evening": "serale",
                "night": "notturna" if fem else "notturno"}[slot]
    return f"{noun} {tail}"


# ── Colours: fixed slot per sport ────────────────────────────────────────────

MAX_SLOTS = len(ui.SPORT_SLOTS)
OTHER_KEY = "__altri__"
OTHER_LABEL = "Altri sport"


def sport_slots(acts: pd.DataFrame) -> list[str]:
    """Sport ids owning a palette slot: the top 7 by all-time minutes (never by period)."""
    if acts is None or acts.empty:
        return []
    tot = metrics.sport_totals(acts)
    return tot["sport"].tolist()[:MAX_SLOTS]


def sport_color(sport_id: str, slots: list[str]) -> str:
    """Palette colour of a sport (shared rule: ui.sport_color); others share MUTED."""
    return ui.sport_color(slots.index(sport_id) if sport_id in slots else None)


# ── Bests ────────────────────────────────────────────────────────────────────

BEST_ORDER = ["longest_distance", "longest_duration", "best_pace", "most_elevation"]
BEST_ICONS = {"longest_distance": "straighten", "longest_duration": "timer",
              "best_pace": "speed", "most_elevation": "terrain"}


def best_label(kind: str, sport: dict, short: bool = False) -> str:
    if kind == "best_pace":
        fast = sport.get("pace") == "kmh"
        if short:
            return "Record velocità" if fast else "Record passo"
        return "Velocità più alta" if fast else "Passo migliore"
    if short:
        return {"longest_distance": "Record distanza", "longest_duration": "Record durata",
                "most_elevation": "Record dislivello"}[kind]
    return {"longest_distance": "Distanza più lunga", "longest_duration": "Durata più lunga",
            "most_elevation": "Dislivello maggiore"}[kind]


def best_value_text(kind: str, rec: dict, sport: dict) -> str:
    """Best value formatted for the page (metres for pool sports)."""
    if kind == "longest_distance":
        return fmt_distance(rec.get("value"), sport)
    if kind == "longest_duration":
        return ui.fmt_duration(rec.get("value"))
    if kind == "most_elevation":
        return fmt_elevation(rec.get("value"))
    return rec.get("text") or "—"


def records_by_activity(bests: dict) -> dict[int, list[str]]:
    """{activity_id: [best kinds it currently holds]} from metrics.sport_bests()."""
    out: dict[int, list[str]] = {}
    for _sport, recs in (bests or {}).items():
        for kind in BEST_ORDER:
            rec = recs.get(kind)
            if rec:
                out.setdefault(int(rec["activity_id"]), []).append(kind)
    return out


# ── CSS ──────────────────────────────────────────────────────────────────────
# Never write a less-than sign followed by a letter or "/" in here: st.html's
# sanitizer would drop the whole style block.

_CSS = """
.gt-sp-head { display: flex; gap: .85rem; align-items: flex-start; }
.gt-sp-ico {
  width: 2.6rem; height: 2.6rem; border-radius: .8rem; display: grid; place-items: center; flex: none;
  background: color-mix(in srgb, var(--gt-c, var(--gt-accent)) 16%, transparent);
  color: color-mix(in srgb, var(--gt-c, var(--gt-accent)) 72%, var(--gt-text));
}
.gt-sp-ico .gt-icon { font-size: 1.45rem; }
.gt-sp-main { min-width: 0; flex: 1; }
.gt-sp-title {
  font-size: 1.02rem; font-weight: 650; color: var(--gt-text); line-height: 1.3; letter-spacing: -0.01em;
  overflow: hidden; text-overflow: ellipsis; white-space: nowrap;
}
.gt-sp-meta { font-size: .82rem; color: var(--gt-text-2); margin-top: .12rem; line-height: 1.4; }
.gt-sp-badges { display: flex; flex-wrap: wrap; gap: .35rem; margin-top: .5rem; }
.gt-sp-stats {
  display: grid; grid-template-columns: repeat(auto-fill, minmax(96px, 1fr));
  gap: .65rem .9rem; margin-top: .85rem;
}
.gt-sp-stat-l {
  font-size: .68rem; font-weight: 650; letter-spacing: .06em; text-transform: uppercase;
  color: var(--gt-text-2); white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-sp-stat-v {
  font-size: 1.02rem; font-weight: 600; color: var(--gt-text); margin-top: .1rem;
  font-variant-numeric: tabular-nums; white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-sp-note {
  margin-top: .75rem; font-size: .88rem; line-height: 1.45; color: var(--gt-text-2);
  border-left: 2px solid var(--gt-border); padding-left: .65rem; white-space: pre-line;
}
.gt-sp-month {
  display: flex; justify-content: space-between; align-items: baseline; gap: 1rem; flex-wrap: wrap;
  margin: 1rem 0 .1rem; font-size: .78rem; font-weight: 650; letter-spacing: .06em;
  text-transform: uppercase; color: var(--gt-text-2);
}
.gt-sp-month span:last-child { font-weight: 500; letter-spacing: .02em; text-transform: none; }
.gt-sp-grid { display: grid; grid-template-columns: repeat(auto-fill, minmax(290px, 1fr)); gap: .75rem; }
.gt-sp-card {
  background: var(--gt-surface); border: 1px solid var(--gt-border); border-radius: var(--gt-radius);
  padding: 1rem 1.1rem; box-shadow: var(--gt-shadow); min-width: 0;
}
.gt-sp-bests {
  margin-top: .9rem; border-top: 1px solid var(--gt-border); padding-top: .75rem;
  display: flex; flex-direction: column; gap: .45rem;
}
.gt-sp-bests-h {
  font-size: .68rem; font-weight: 650; letter-spacing: .06em; text-transform: uppercase; color: var(--gt-text-2);
}
.gt-sp-best { display: flex; justify-content: space-between; align-items: baseline; gap: .75rem; font-size: .86rem; }
.gt-sp-best-l { color: var(--gt-text-2); display: inline-flex; align-items: center; gap: .35rem; min-width: 0; }
.gt-sp-best-l .gt-icon { color: var(--gt-accent-text); font-size: 1rem; }
.gt-sp-best-v { font-weight: 600; color: var(--gt-text); font-variant-numeric: tabular-nums; white-space: nowrap; }
.gt-sp-best-d { color: var(--gt-text-2); font-weight: 400; margin-left: .3rem; }
.gt-sp-label { font-size: .875rem; color: var(--gt-text); line-height: 1.4; }
.gt-sp-feel { font-size: .875rem; font-weight: 600; color: var(--gt-text-2); }
.gt-sp-preview { display: flex; flex-wrap: wrap; gap: .4rem; }
.gt-sp-preview .gt-badge { font-size: .8rem; padding: .38rem .72rem; }
.gt-sp-hint { font-size: .85rem; color: var(--gt-text-2); }
@media (max-width: 640px) {
  .gt-sp-stats { grid-template-columns: repeat(3, minmax(0, 1fr)); gap: .55rem .6rem; }
  .gt-sp-grid { grid-template-columns: 1fr; }
}
"""


def inject_css() -> None:
    """Page-specific stylesheet (no layout space)."""
    st.html(f"<style>{_CSS}</style>")


# ── HTML builders ────────────────────────────────────────────────────────────

def icon_tile(sport: dict, color: str) -> str:
    return (f'<div class="gt-sp-ico" style="--gt-c:{color}">'
            f'{ui.icon(icon_name(sport.get("icon")))}</div>')


def stat_cell(label: str, value: str) -> str:
    return (f'<div><div class="gt-sp-stat-l">{esc(label)}</div>'
            f'<div class="gt-sp-stat-v">{esc(value)}</div></div>')


def feeling_badge(feeling) -> str:
    f = num(feeling)
    if f is None:
        return ""
    f = int(min(5, max(1, round(f))))
    return ui.badge(FEELING_LABELS.get(f, ""), FEELING_TONES[f], icon=FEELING_ICONS[f])


def activity_html(row, sport: dict, color: str, records=(), relative: bool = True) -> str:
    """Card body of one activity: icon, title, meta line, badges, stats grid, note."""
    title = (str(row.get("title") or "").strip()) or sport.get("label", "")
    meta = [sport.get("label", ""), ui.fmt_date(row.get("date"), "weekday")]
    if str(row.get("start_time") or "").strip():
        meta.append(str(row.get("start_time")))
    if relative:
        meta.append(ui.fmt_relative(row.get("date")))
    badges = [ui.badge(best_label(k, sport, short=True), "good", icon="emoji_events")
              for k in records]
    fb = feeling_badge(row.get("feeling"))
    if fb:
        badges.append(fb)

    dur, dist = num(row.get("duration_min")), num(row.get("distance_km"))
    cells = [stat_cell("Durata", ui.fmt_duration(dur))]
    if dist and dist > 0:
        cells.append(stat_cell("Distanza", fmt_distance(dist, sport)))
        pace = metrics.pace_text(row.get("sport"), dur, dist)
        if pace:
            cells.append(stat_cell(pace_label(sport), pace))
    elev = num(row.get("elevation_m"))
    if elev and elev > 0:
        cells.append(stat_cell("Dislivello", fmt_elevation(elev)))
    hr, hr_max = num(row.get("avg_hr")), num(row.get("max_hr"))
    if hr:
        cells.append(stat_cell("FC media", f"{ui.fmt_num(hr, 0)} bpm"))
    elif hr_max:
        cells.append(stat_cell("FC max", f"{ui.fmt_num(hr_max, 0)} bpm"))
    kcal = num(row.get("calories"))
    if kcal:
        cells.append(stat_cell("Calorie", f"{ui.fmt_num(kcal, 0)} kcal"))
    rpe = num(row.get("rpe"))
    if rpe:
        cells.append(stat_cell("RPE", ui.fmt_num(rpe, 1)))
    load = metrics.activity_load(row)
    if load:
        cells.append(stat_cell("Carico", fmt_load(load)))

    note = str(row.get("note") or "").strip()
    note_html = f'<div class="gt-sp-note">{esc(note)}</div>' if note else ""
    badges_html = f'<div class="gt-sp-badges">{"".join(badges)}</div>' if badges else ""
    return (f'<div class="gt-sp-head">{icon_tile(sport, color)}<div class="gt-sp-main">'
            f'<div class="gt-sp-title">{esc(title)}</div>'
            f'<div class="gt-sp-meta">{esc(" · ".join(m for m in meta if m))}</div>'
            f'{badges_html}</div></div>'
            f'<div class="gt-sp-stats">{"".join(cells)}</div>{note_html}')
