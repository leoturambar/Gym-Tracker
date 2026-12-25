"""
Pure helpers for the Oggi page (views/today.py): Italian copy computed from the
numbers, small date maths and in-progress draft parsing. No Streamlit calls
here, so every function is unit-testable.
"""
from __future__ import annotations

import re
from datetime import date, datetime, timedelta

import pandas as pd

import ui

STALL_RECENT_DAYS = 45      # stalled exercises older than this are no longer in the routine
DRAFT_FRESH_HOURS = 12      # past this an in-progress draft shows its start date, not a timer


# ── Formatting ───────────────────────────────────────────────────────────────

_DEC_RE = re.compile(r"(\d)\.(\d)")


def it_decimals(text: str) -> str:
    """Turn '22.5 kg' into '22,5 kg' (only dots between digits are touched)."""
    return _DEC_RE.sub(r"\1,\2", str(text))


def entry_text(ex_type: str, values: dict) -> str:
    """'40 kg · 3×10 + AMRAP 12 rip.' for a logged entry or a default (Italian decimals)."""
    row = {"type": ex_type, "sets": 4, "reps": 10, "set_type": "standard", "value": 0.0}
    row.update({k: v for k, v in (values or {}).items() if v is not None})
    try:
        return it_decimals(ui.format_history_entry(row))
    except (TypeError, ValueError, KeyError):
        return "—"


def _to_date(d) -> date | None:
    if d is None or d == "":
        return None
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    try:
        ts = pd.Timestamp(d)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(ts) else ts.date()


# ── Header line ──────────────────────────────────────────────────────────────

def _n_more(n: int) -> str:
    return "ne manca 1" if n == 1 else f"ne mancano {n}"


def headline(c: dict) -> str:
    """
    One motivating line for the page header, computed from real numbers.

    c keys: has_data, trained_today, prs_today (list of PR dicts), prs_yesterday,
    done, target, remaining, days_left (days left in the week, today included),
    days_since (days since the last gym session / activity, None if never),
    streak (current weekly streak).
    """
    if not c.get("has_data"):
        return ("Benvenuto! Registra il primo allenamento: da qui seguirai settimana, "
                "record e progressi.")
    done, target = int(c.get("done", 0)), int(c.get("target", 0) or 0)
    remaining = int(c.get("remaining", 0))
    streak = int(c.get("streak", 0))
    prs_today, prs_yday = c.get("prs_today") or [], c.get("prs_yesterday") or []

    if c.get("trained_today"):
        if prs_today:
            n = len(prs_today)
            if n == 1:
                return f"Oggi hai battuto il record su {prs_today[0]['exercise']}: giornata da incorniciare."
            return f"Oggi hai battuto {n} record: giornata da incorniciare."
        if target and done >= target:
            return f"Settimana completata: {done} su {target}. Ottimo lavoro, ora recupera bene."
        if target:
            return (f"Allenamento di oggi fatto: {done} su {target} questa settimana, "
                    f"{_n_more(remaining)}.")
        return "Allenamento di oggi fatto: ottimo lavoro."

    if prs_yday:
        n = len(prs_yday)
        if n == 1:
            return f"Ieri hai battuto il record su {prs_yday[0]['exercise']}: la forza sta salendo."
        return (f"Ieri hai battuto {n} record, tra cui {prs_yday[0]['exercise']}: "
                "la forza sta salendo.")

    if target and done >= target:
        return f"Settimana completata: {done} su {target}. Tutto quello che fai in più è un bonus."

    days_since = c.get("days_since")
    if days_since is not None and days_since >= 4:
        return (f"Sono {days_since} giorni dall'ultimo allenamento: "
                "oggi è il giorno giusto per ripartire.")

    if target and remaining > 0:
        days_left = int(c.get("days_left", 7))
        line = f"Ancora {ui.plural(remaining, 'allenamento', 'allenamenti')} per chiudere la settimana"
        if remaining == days_left:
            line += ": uno al giorno e ci sei"
        elif remaining < days_left:
            line += f" e {ui.plural(days_left, 'giorno', 'giorni')} per farlo"
        line += "."
        if done == 0 and streak >= 2:
            line += f" Allenati per portare la serie a {streak + 1} settimane di fila."
        elif streak >= 3:
            line += f" Serie attiva: {streak} settimane di fila."
        return line
    return "Ogni allenamento conta: scegli il tuo e inizia."


# ── Week / month numbers ─────────────────────────────────────────────────────

def week_status_line(done: int, target: int) -> str:
    """Short status next to the week ring."""
    if target <= 0:
        return f"{ui.plural(done, 'allenamento', 'allenamenti')} questa settimana"
    if done == 0:
        return "La settimana è tutta da scrivere"
    if done < target:
        return f"Ancora {ui.plural(target - done, 'allenamento', 'allenamenti')} all'obiettivo"
    if done == target:
        return "Obiettivo raggiunto"
    return f"Obiettivo superato di {done - target}"


def month_counts(active: pd.DataFrame | None, today: date) -> dict:
    """
    Training units (gym sessions + activities) this month up to today and last
    month up to the same day: {cur, prev, cur_gym, cur_sport, prev_month (index 0–11)}.
    `active` is metrics.active_days() (index 'YYYY-MM-DD', columns gym, sport).
    """
    m0 = today.replace(day=1)
    prev_m0 = (m0 - timedelta(days=1)).replace(day=1)
    prev_last = (m0 - timedelta(days=1)).day
    prev_end = prev_m0.replace(day=min(today.day, prev_last))
    out = {"cur": 0, "prev": 0, "cur_gym": 0, "cur_sport": 0, "prev_month": prev_m0.month - 1}
    if active is None or len(active) == 0:
        return out
    idx = pd.Index(active.index.astype(str))
    cur = (idx >= m0.isoformat()) & (idx <= today.isoformat())
    prev = (idx >= prev_m0.isoformat()) & (idx <= prev_end.isoformat())
    out["cur_gym"] = int(active["gym"][cur].sum())
    out["cur_sport"] = int(active["sport"][cur].sum())
    out["cur"] = out["cur_gym"] + out["cur_sport"]
    out["prev"] = int(active["gym"][prev].sum() + active["sport"][prev].sum())
    return out


def bodyweight_summary(bw: pd.DataFrame | None, today: date) -> dict | None:
    """
    Latest bodyweight and its change: {value, date, delta, delta_label} (delta None
    when there is a single measurement). Compares with the latest measurement on or
    before 30 days ago, else with the first one ('dal 3 nov').
    """
    if bw is None or len(bw) == 0:
        return None
    d = bw.dropna(subset=["date", "bodyweight"]).copy()
    if d.empty:
        return None
    d["date"] = pd.to_datetime(d["date"], errors="coerce")
    d = d.dropna(subset=["date"])
    d = d[d["date"] <= pd.Timestamp(today)].sort_values("date")
    if d.empty:
        return None
    last = d.iloc[-1]
    out = {"value": float(last["bodyweight"]), "date": last["date"].date(),
           "delta": None, "delta_label": None}
    ref_day = pd.Timestamp(today - timedelta(days=30))
    before = d[d["date"] <= ref_day]
    if not before.empty:
        ref, label = before.iloc[-1], "in 30 giorni"
    elif len(d) > 1:
        ref, label = d.iloc[0], f"dal {ui.fmt_date(d.iloc[0]['date'])}"
    else:
        return out
    out["delta"] = float(last["bodyweight"]) - float(ref["bodyweight"])
    out["delta_label"] = label
    return out


def days_since_last(active: pd.DataFrame | None, today: date) -> int | None:
    """Days since the most recent training day on or before today (None if never)."""
    if active is None or len(active) == 0:
        return None
    keys = [k for k in active.index.astype(str) if k <= today.isoformat()]
    if not keys:
        return None
    return (today - date.fromisoformat(max(keys))).days


# ── Records / stalls ─────────────────────────────────────────────────────────

def group_prs(prs: list[dict]) -> list[dict]:
    """Newest PR per exercise (input newest first) + 'count' of PRs in the window."""
    out: dict = {}
    for p in prs:
        ex = p["exercise"]
        if ex not in out:
            out[ex] = dict(p, count=0)
        out[ex]["count"] += 1
    return list(out.values())


def pr_text(p: dict) -> str:
    """'1RM stimato 92,5 kg · prima 90 kg' / 'Carico 40 kg · prima 37,5 kg'."""
    what = "1RM stimato" if p.get("kind") == "e1rm" else "Carico"
    text = f"{what} {ui.fmt_kg(p['value'], 1)}"
    prev = p.get("previous")
    if prev is not None and not pd.isna(prev):
        text += f" · prima {ui.fmt_kg(prev, 1)}"
    return text


def load_step(value: float) -> float:
    """Smallest sensible load jump: 2,5 kg from 10 kg up, 1 kg for light loads."""
    return 2.5 if abs(float(value)) >= 10 else 1.0


def _round_to(v: float, step: float) -> float:
    return round(round(v / step) * step, 2)


def unlock_hint(ex_type: str, since_pr: int, last: dict | None) -> str:
    """Concrete next step for a stalled exercise, from its last logged entry."""
    if not last:
        return "Prova ad aggiungere un po' di carico o una ripetizione per serie."
    v = float(last.get("value") or 0.0)
    reps = int(last.get("reps") or 10)
    set_type = str(last.get("set_type") or "standard")
    ra = last.get("reps_actual")
    step = load_step(v)
    long_stall = since_pr >= 8
    if ex_type == "weighted_bw":
        if long_stall:
            return ("Fermo da tempo: fai una settimana con una ripetizione in meno per serie, "
                    "poi riparti cercando di batterti.")
        if v < 0:
            left = abs(v) - step
            if left <= 0:
                return "Prova senza assistenza, anche con qualche ripetizione in meno."
            return f"Riduci l'assistenza a {ui.fmt_kg(left)}, anche con qualche ripetizione in meno."
        return f"Prova con {ui.fmt_kg(v + step)} di zavorra, anche con qualche ripetizione in meno."
    if long_stall and v > 0:
        light = _round_to(v * 0.9, step)
        if 0 < light < v:
            return (f"Fermo da tempo: fai una settimana leggera a {ui.fmt_kg(light)}, "
                    f"poi riparti puntando a {ui.fmt_kg(v + step)}.")
    if set_type == "amrap" and ra is not None and not pd.isna(ra) and int(ra) >= reps + 2:
        return f"All'AMRAP arrivi a {int(ra)} ripetizioni: è ora di salire a {ui.fmt_kg(v + step)}."
    if set_type in ("amrap", "drop_inverse", "fixed_plus"):
        return f"Prova {ui.fmt_kg(v + step)}, anche a costo di qualche ripetizione in meno."
    return f"Prova {ui.fmt_kg(v + step)} oppure chiudi l'ultima serie in AMRAP."


def stalled_rows(records: pd.DataFrame, stall: int, today: date,
                 recent_days: int = STALL_RECENT_DAYS) -> pd.DataFrame:
    """Stalled exercises still in use (logged in the last `recent_days`), most stalled first."""
    if records is None or len(records) == 0:
        return pd.DataFrame(columns=getattr(records, "columns", []))
    since = (today - timedelta(days=recent_days)).isoformat()
    r = records[(records["since_pr"] >= stall) & (records["last_date"].astype(str) >= since)]
    return r.sort_values(["since_pr", "exercise"], ascending=[False, True])


# ── In-progress workout draft ────────────────────────────────────────────────

def draft_started(draft: dict | None) -> datetime | None:
    """Start time of a draft (started_at as ISO string or unix seconds/ms), naive local."""
    if not draft:
        return None
    v = draft.get("started_at")
    if v is None or v == "":
        return None
    try:
        if isinstance(v, (int, float)):
            ts = float(v) / (1000.0 if float(v) > 1e12 else 1.0)
            return datetime.fromtimestamp(ts)
        dt = datetime.fromisoformat(str(v).strip().replace("Z", "+00:00"))
    except (TypeError, ValueError, OverflowError, OSError):
        return None
    if dt.tzinfo is not None:
        dt = dt.astimezone().replace(tzinfo=None)
    return dt


def draft_elapsed_text(draft: dict | None, now: datetime | None = None) -> str | None:
    """'in corso da 42 min' / 'iniziato ieri' / None when the start is unknown."""
    start = draft_started(draft)
    if start is None:
        return None
    now = now or datetime.now()
    minutes = (now - start).total_seconds() / 60.0
    if minutes < 0:
        return None
    if minutes < 1:
        return "iniziato ora"
    if minutes < DRAFT_FRESH_HOURS * 60:
        return f"in corso da {ui.fmt_duration(minutes)}"
    return f"iniziato {ui.fmt_relative(start.date(), today=now.date())}"


def draft_day_label(draft: dict | None, day: dict | None) -> str:
    """'D2 · Lower Quad', 'Allenamento libero' or the draft's own day name."""
    if not draft:
        return "Allenamento"
    did = draft.get("day_id")
    try:
        did = int(did) if did is not None and did != "" else None
    except (TypeError, ValueError):
        did = None
    if did == 0:
        return "Allenamento libero"
    if day:
        return f"{day.get('code') or 'D' + str(day['id'])} · {day['name']}"
    return str(draft.get("day_name") or "Allenamento")


def draft_exercise_count(draft: dict | None) -> int | None:
    """Number of exercises in the draft (entries / exercises list), None if unknown."""
    if not draft:
        return None
    for key in ("entries", "exercises"):
        v = draft.get(key)
        if isinstance(v, (list, dict)):
            return len(v)
    return None


# ── Training load ────────────────────────────────────────────────────────────

ACWR_TONES = {"low": "info", "optimal": "good", "high": "warn", "very_high": "crit"}
ACWR_ICONS = {"low": "trending_down", "optimal": "check_circle", "high": "warning",
              "very_high": "report"}


def acwr_message(status: str) -> str:
    """Plain-Italian meaning of an ACWR status."""
    return {
        "low": ("Negli ultimi 7 giorni hai caricato meno della tua media del mese: "
                "se non è una settimana di scarico, è il momento di ripartire."),
        "optimal": ("Il carico degli ultimi 7 giorni è in linea con il tuo mese: "
                    "puoi spingere come previsto."),
        "high": ("Il carico sta salendo più in fretta della tua media: "
                 "tieni d'occhio sonno, dolori e recupero."),
        "very_high": ("Picco di carico rispetto alla tua media: valuta una seduta "
                      "leggera o un giorno di riposo."),
    }.get(status, "Registra durata e RPE per stimare il carico.")
