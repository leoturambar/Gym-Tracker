"""
Shared state, prefill and formatting helpers of the Allenamento page
(views/workout.py, views/workout_logger.py, views/workout_history.py).

The workout being logged is one plain dict ("state"):

    kind            'preview' (nothing typed yet, lives in session_state only),
                    'draft' (in progress, persisted to workout_draft.json on every
                    change) or 'edit' (an existing session, kept in session_state)
    gen             random token that is part of every widget key of this state,
                    so a new workout never inherits widget values of an old one
    seq             counter for the uid of exercises added during the workout
    day_id, day_name, day_code
    date            'YYYY-MM-DD'
    started_at      'YYYY-MM-DDTHH:MM:SS' (draft only; drives the elapsed time)
    entries         [{uid, name, type, scheduled, hidden, skipped, variant, sets,
                      reps, value, set_type, value2, reps_actual, value_drop,
                      reps_drop}] in logger order; `hidden` rows (warm-ups of an
                    edited session) are kept and saved but never shown
    note, duration_min, duration_touched, rpe, sync_routine, dirty,
    edit_session_id, built_on

The draft on disk is the source of truth for widgets: Streamlit drops the widget
state of a page when the athlete navigates away, so every widget is seeded from
the state (session_state[key] = value before the widget is created) and every run
writes the widget values back to the state.
"""
from __future__ import annotations

import copy
import secrets
from datetime import date, datetime

import pandas as pd
import streamlit as st

import config
import data_manager as dm
import library

FREE_DAY_ID = 0
FREE_DAY_NAME = "Allenamento libero"

EDIT_KEY = "wk_edit"          # edit-mode state (session_state only)
PREVIEW_KEY = "wk_preview"    # not-yet-started state (session_state only)
DIALOG_KEY = "wk_dlg"         # {'kind': ..., ...}: which logger dialog is open
SUMMARY_KEY = "wk_summary"    # post-save summary dialog payload
VIEW_KEY = "wk_view"          # segmented control widget key
VIEW_NEXT_KEY = "wk_view_next"  # requested view for the next full run
TOAST_KEY = "wk_toast"        # (message, icon) shown on the next full run

SET_TYPES = list(library.SET_TYPES)
SET_TYPE_SHORT = {
    'standard':     'Standard',
    'amrap':        'AMRAP',
    'drop_inverse': 'Drop inverso',
    'fixed_plus':   'Ultima più pesante',
    'none':         'Nessuna',
}
SET_TYPE_HELP = (
    "Standard: serie tutte uguali. AMRAP: l'ultima serie a cedimento, stesso peso. "
    "Drop inverso: l'ultima più pesante a cedimento, poi subito un drop più leggero. "
    "Ultima più pesante: l'ultima serie con più peso, ripetizioni fisse."
)
RPE_ANCHORS = {
    1: 'Riposo', 2: 'Molto facile', 3: 'Facile', 4: 'Moderato', 5: 'Impegnativo',
    6: 'Duro', 7: 'Molto duro', 8: 'Durissimo', 9: 'Quasi al limite', 10: 'Massimale',
}
MAX_AUTO_DURATION = 300       # minutes: above this the timer is surely stale
MIN_AUTO_DURATION = 15        # minutes: below this the log was typed in after training

FIELDS = ('skipped', 'variant', 'sets', 'reps', 'value', 'set_type',
          'value2', 'reps_actual', 'value_drop', 'reps_drop')
_INT_FIELDS = ('sets', 'reps', 'reps_actual', 'reps_drop')
_FLOAT_FIELDS = ('value', 'value2', 'value_drop')

SETS_MAX = 30
REPS_MAX = 200


# ── Small converters ─────────────────────────────────────────────────────────

def now_iso() -> str:
    return datetime.now().strftime('%Y-%m-%dT%H:%M:%S')


def today_iso() -> str:
    return date.today().isoformat()


def new_gen() -> str:
    return secrets.token_hex(3)


def missing(v) -> bool:
    if v is None:
        return True
    if isinstance(v, str):
        return v.strip() == ''
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def as_float(v):
    """float, or None for missing / non-numeric values."""
    if missing(v):
        return None
    try:
        f = float(str(v).replace(',', '.')) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def as_int(v):
    f = as_float(v)
    return None if f is None else int(round(f))


def clamp(v, lo=None, hi=None):
    if v is None:
        return None
    if lo is not None and v < lo:
        v = lo
    if hi is not None and v > hi:
        v = hi
    return v


def coerce(field: str, v):
    """Widget value → state value for one entry field."""
    if field == 'skipped':
        return bool(v)
    if field == 'variant':
        return '' if missing(v) else str(v)
    if field == 'set_type':
        return str(v) if v in SET_TYPES else 'standard'
    if field in _INT_FIELDS:
        return as_int(v)
    if field in _FLOAT_FIELDS:
        return as_float(v)
    return v


def iso_date(v) -> str:
    if isinstance(v, datetime):
        return v.date().isoformat()
    if isinstance(v, date):
        return v.isoformat()
    try:
        return pd.Timestamp(str(v)).strftime('%Y-%m-%d')
    except (TypeError, ValueError):
        return today_iso()


def to_date(v) -> date:
    try:
        return pd.Timestamp(str(v)).date()
    except (TypeError, ValueError):
        return date.today()


# ── Days ─────────────────────────────────────────────────────────────────────

def day_code(day_id) -> str:
    did = as_int(day_id) or 0
    return "Libero" if did == FREE_DAY_ID else f"D{did}"


def day_title(day_id, name) -> str:
    did = as_int(day_id) or 0
    name = '' if missing(name) else str(name)
    if did == FREE_DAY_ID:
        return name or FREE_DAY_NAME
    return f"D{did} · {name}" if name else f"D{did}"


def find_day(days: list, day_id) -> dict | None:
    did = as_int(day_id)
    return next((d for d in days if int(d['id']) == did), None)


# ── Prefill ──────────────────────────────────────────────────────────────────

def fill_defaults(e: dict) -> dict:
    """Fill the final-set fields the chosen set type needs (old app defaults:
    final reps = target reps, heavier load = load + 5, drop = load − 5)."""
    st_ = e.get('set_type')
    reps = e.get('reps') or 10
    value = e.get('value') or 0.0
    if st_ == 'amrap' and e.get('reps_actual') is None:
        e['reps_actual'] = reps
    elif st_ == 'fixed_plus' and e.get('value2') is None:
        e['value2'] = float(value) + 5.0
    elif st_ == 'drop_inverse':
        if e.get('reps_actual') is None:
            e['reps_actual'] = reps
        if e.get('value2') is None:
            e['value2'] = float(value) + 5.0
        if e.get('reps_drop') is None:
            e['reps_drop'] = reps
        if e.get('value_drop') is None:
            e['value_drop'] = max(0.0, float(value) - 5.0)
    return e


def _valid_variant(name: str, variant) -> str:
    variant = '' if missing(variant) else str(variant)
    variants = list(config.get_exercise_meta(name).get('variants') or [])
    return variant if variant in variants else ''


def prefill_entry(uid: str, name: str, ex_type: str, *, scheduled: bool,
                  slot: dict | None = None, same_meta: dict | None = None,
                  same_value=None, last_any: dict | None = None) -> dict:
    """
    One logger entry pre-populated like the old app: values of the last session
    of the same day (get_last_values / get_last_session_meta), then — new — the
    last time the exercise was logged on any day, then the exercise defaults.
    """
    meta = config.get_exercise_meta(name) or {}
    slot = slot or {}
    lm = same_meta or {}
    la = last_any or {}
    src = lm if lm else la

    sets = as_int(src.get('sets')) or as_int(meta.get('sets')) or as_int(slot.get('sets')) or 4
    reps = as_int(src.get('reps')) or as_int(meta.get('reps')) or as_int(slot.get('reps')) or 10

    if as_float(same_value) is not None:
        value = as_float(same_value)
    elif as_float(la.get('value')) is not None:
        value = as_float(la.get('value'))
    else:
        default = slot.get('default', meta.get('default'))
        value = as_float(default)
        if value is None:
            value = 60.0 if ex_type == 'timed' else 0.0
    if ex_type == 'bodyweight':
        value = 0.0
    elif ex_type in ('weighted', 'timed'):
        value = max(0.0, value or 0.0)

    if ex_type == 'timed':
        set_type = 'none'
    else:
        cand = lm.get('set_type') if lm else None
        if cand not in SET_TYPES:
            cand = slot.get('set_type') or meta.get('set_type')
        if cand not in SET_TYPES and not lm:
            cand = la.get('set_type')
        set_type = cand if cand in SET_TYPES else 'standard'

    e = {
        'uid': uid, 'name': name, 'type': ex_type, 'scheduled': bool(scheduled),
        'hidden': False, 'skipped': False,
        'variant': _valid_variant(name, src.get('variant')),
        'sets': clamp(sets, 1, SETS_MAX), 'reps': clamp(reps, 1, REPS_MAX),
        'value': float(value), 'set_type': set_type,
        'value2': as_float(src.get('value2')),
        'reps_actual': clamp(as_int(src.get('reps_actual')), 0, REPS_MAX),
        'value_drop': as_float(src.get('value_drop')),
        'reps_drop': clamp(as_int(src.get('reps_drop')), 0, REPS_MAX),
    }
    return fill_defaults(e)


def exercise_type(name: str, lib: dict | None = None) -> str:
    meta = config.get_exercise_meta(name)
    if meta.get('type'):
        return meta['type']
    rec = (lib or {}).get(name)
    if rec and rec.get('type'):
        return rec['type']
    for d in config.DAYS:
        for e in d['exercises']:
            if e['name'] == name:
                return e.get('type', 'weighted')
    return 'weighted'


def _same_day_history(day_id: int) -> tuple[dict, dict]:
    if not day_id:
        return {}, {}
    try:
        return dm.get_last_values(day_id), dm.get_last_session_meta(day_id)
    except Exception:
        return {}, {}


def new_entry(state: dict, name: str, ctx: dict) -> dict:
    """Entry for an exercise added during the workout (not in the routine)."""
    uid = f"x{int(state.get('seq', 0))}"
    state['seq'] = int(state.get('seq', 0)) + 1
    ex_type = exercise_type(name, ctx.get('lib'))
    same_vals, same_meta = ({}, {}) if state['kind'] == 'edit' \
        else _same_day_history(int(state.get('day_id') or 0))
    return prefill_entry(uid, name, ex_type, scheduled=False,
                         same_meta=same_meta.get(name), same_value=same_vals.get(name),
                         last_any=ctx.get('last_any', {}).get(name))


def build_day_state(day: dict | None, ctx: dict, kind: str = 'preview',
                    date_str: str | None = None, started_at: str | None = None) -> dict:
    """Fresh state for a training day (day None → free workout, day 0)."""
    day_id = int(day['id']) if day else FREE_DAY_ID
    day_name = day['name'] if day else FREE_DAY_NAME
    same_vals, same_meta = _same_day_history(day_id)
    last_any = ctx.get('last_any', {})
    entries = []
    if day:
        for slot in day.get('exercises', []):
            if slot.get('type') == 'excluded':
                continue
            n = slot['name']
            entries.append(prefill_entry(
                f"e{len(entries)}", n, slot.get('type') or exercise_type(n, ctx.get('lib')),
                scheduled=True, slot=slot, same_meta=same_meta.get(n),
                same_value=same_vals.get(n), last_any=last_any.get(n)))
    return {
        'version': 1, 'kind': kind, 'gen': new_gen(), 'seq': len(entries),
        'day_id': day_id, 'day_name': day_name, 'day_code': day_code(day_id),
        'date': date_str or today_iso(), 'started_at': started_at,
        'entries': entries, 'note': '', 'duration_min': None,
        'duration_touched': False, 'rpe': None, 'sync_routine': True,
        'dirty': False, 'edit_session_id': None, 'built_on': today_iso(),
    }


def build_edit_state(session_id: int) -> dict | None:
    """Edit-mode state from the rows of an existing session (None if not found)."""
    rows = dm.get_session(int(session_id))
    if rows is None or rows.empty:
        return None
    first = rows.iloc[0]
    entries = []
    for i, (_, r) in enumerate(rows.iterrows()):
        ex_type = str(r.get('type') or 'weighted')
        set_type = r.get('set_type')
        set_type = set_type if set_type in SET_TYPES else 'standard'
        e = {
            'uid': f"r{i}", 'name': str(r['exercise']), 'type': ex_type,
            'scheduled': True, 'hidden': ex_type == 'excluded',
            'skipped': bool(r.get('skipped')),
            'variant': '' if missing(r.get('variant')) else str(r.get('variant')),
            'sets': clamp(as_int(r.get('sets')) or 4, 1, SETS_MAX),
            'reps': clamp(as_int(r.get('reps')) or 10, 1, REPS_MAX),
            'value': as_float(r.get('value')) or 0.0,
            'set_type': set_type,
            'value2': as_float(r.get('value2')),
            'reps_actual': clamp(as_int(r.get('reps_actual')), 0, REPS_MAX),
            'value_drop': as_float(r.get('value_drop')),
            'reps_drop': clamp(as_int(r.get('reps_drop')), 0, REPS_MAX),
        }
        if e['skipped']:
            # skipped rows are stored as zeros: start from the exercise defaults
            meta = config.get_exercise_meta(e['name'])
            e['sets'] = as_int(meta.get('sets')) or 4
            e['reps'] = as_int(meta.get('reps')) or 10
            e['set_type'] = meta.get('set_type') if meta.get('set_type') in SET_TYPES else 'standard'
        if ex_type == 'timed':
            e['set_type'] = 'none'
        entries.append(fill_defaults(e) if not e['hidden'] else e)
    day_id = as_int(first.get('day_id')) or 0
    rpe = as_int(first.get('rpe'))
    return {
        'version': 1, 'kind': 'edit', 'gen': new_gen(), 'seq': 0,
        'day_id': day_id,
        'day_name': '' if missing(first.get('day_name')) else str(first.get('day_name')),
        'day_code': day_code(day_id), 'date': iso_date(first.get('date')),
        'started_at': None, 'entries': entries,
        'note': '' if missing(first.get('note')) else str(first.get('note')),
        'duration_min': as_float(first.get('duration_min')), 'duration_touched': True,
        'rpe': clamp(rpe, 1, 10) if rpe else None, 'sync_routine': False, 'dirty': False,
        'edit_session_id': int(session_id), 'built_on': today_iso(),
    }


# ── State storage ────────────────────────────────────────────────────────────

def _normalise_draft(d: dict) -> dict | None:
    """Make a draft read from disk safe to use (missing keys, uids, types)."""
    if not isinstance(d, dict) or not isinstance(d.get('entries'), list):
        return None
    d = dict(d)
    d['kind'] = 'draft'
    d.setdefault('version', 1)
    d['gen'] = str(d.get('gen') or new_gen())
    d['day_id'] = as_int(d.get('day_id')) or 0
    d['day_name'] = str(d.get('day_name') or (FREE_DAY_NAME if not d['day_id'] else ''))
    d['day_code'] = day_code(d['day_id'])
    d['date'] = iso_date(d.get('date') or today_iso())
    d.setdefault('started_at', now_iso())
    for k, v in (('note', ''), ('duration_min', None), ('duration_touched', False),
                 ('rpe', None), ('sync_routine', True), ('dirty', bool(d['entries'])),
                 ('edit_session_id', None), ('built_on', today_iso())):
        d.setdefault(k, v)
    entries, seen = [], set()
    for i, e in enumerate(d['entries']):
        if not isinstance(e, dict) or not e.get('name'):
            continue
        e = dict(e)
        uid = str(e.get('uid') or f"d{i}")
        while uid in seen:
            uid += "_"
        seen.add(uid)
        e['uid'] = uid
        e.setdefault('type', exercise_type(e['name']))
        e.setdefault('scheduled', False)
        e.setdefault('hidden', False)
        for f in FIELDS:
            e[f] = coerce(f, e.get(f)) if f in e else (False if f == 'skipped' else
                                                        '' if f == 'variant' else
                                                        'standard' if f == 'set_type' else None)
        e['sets'] = e['sets'] or 4
        e['reps'] = e['reps'] or 10
        e['value'] = e['value'] if e['value'] is not None else 0.0
        entries.append(e)
    d['entries'] = entries
    d['seq'] = max(as_int(d.get('seq')) or 0, len(entries))
    return d


def draft_on_disk() -> dict | None:
    """The in-progress workout from workout_draft.json (normalised), or None.
    A draft written elsewhere (no `gen` yet) is normalised and saved back once,
    so its widget keys stay stable from one run to the next."""
    raw = dm.load_draft()
    d = _normalise_draft(raw)
    if d is not None and not (isinstance(raw, dict) and raw.get('gen')):
        day = library.get_day(d['day_id']) if d['day_id'] else None
        if day is not None:
            d['day_name'] = d['day_name'] or day['name']
            if not d['entries']:
                # bare draft ({day_id, started_at}): fill it with the day's routine
                ctx = {'last_any': dm.get_last_exercise_values(), 'lib': {}}
                d = build_day_state(day, ctx, kind='draft', date_str=d['date'],
                                    started_at=d.get('started_at') or now_iso())
        dm.save_draft(d)
    return d


def load_state(ctx: dict) -> dict:
    """The workout currently shown by the logger (a private copy)."""
    ss = st.session_state
    if ss.get(EDIT_KEY):
        return copy.deepcopy(ss[EDIT_KEY])
    d = draft_on_disk()
    if d is not None:
        return d
    p = ss.get(PREVIEW_KEY)
    if p and p.get('built_on') == today_iso():
        return copy.deepcopy(p)
    p = build_day_state(ctx.get('default_day'), ctx, kind='preview')
    ss[PREVIEW_KEY] = p
    return copy.deepcopy(p)


def store_state(state: dict, promote: bool = True):
    """Persist a state: edit → session_state; preview → draft on disk (started
    now) unless promote=False; draft → workout_draft.json."""
    ss = st.session_state
    kind = state.get('kind')
    if kind == 'edit':
        ss[EDIT_KEY] = copy.deepcopy(state)
        return
    if kind == 'preview' and not promote:
        ss[PREVIEW_KEY] = copy.deepcopy(state)
        return
    if kind == 'preview':
        state['kind'] = 'draft'
        state['started_at'] = state.get('started_at') or now_iso()
        ss.pop(PREVIEW_KEY, None)
    dm.save_draft(state)


def discard_current(state: dict):
    """Throw away the shown workout (draft file, preview or edit)."""
    ss = st.session_state
    if state.get('kind') == 'edit':
        ss.pop(EDIT_KEY, None)
        return
    if state.get('kind') == 'draft':
        dm.clear_draft()
    ss.pop(PREVIEW_KEY, None)


# ── Widget keys and sync ─────────────────────────────────────────────────────

def wkey(state: dict, e: dict | None, field: str) -> str:
    if e is None:
        return f"wk_{state['gen']}_{field}"
    return f"wk_{state['gen']}_{e['uid']}_{field}"


def seed(key: str, value):
    """Initialise a widget's value from the state (only when Streamlit has none)."""
    if key not in st.session_state:
        st.session_state[key] = value


def drop_entry_keys(state: dict, e: dict):
    """Forget the widget values of one entry so they are re-seeded from the state."""
    for f in FIELDS:
        st.session_state.pop(wkey(state, e, f), None)


def sync_from_widgets(state: dict) -> dict:
    """Copy the current widget values (when present) into the state, in place."""
    ss = st.session_state
    for e in state['entries']:
        if e.get('hidden'):
            continue
        for f in FIELDS:
            k = wkey(state, e, f)
            if k in ss:
                e[f] = coerce(f, ss[k])
    k = wkey(state, None, 'date')
    if k in ss and ss[k] is not None:
        state['date'] = iso_date(ss[k])
    k = wkey(state, None, 'note')
    if k in ss:
        state['note'] = ss[k] or ''
    k = wkey(state, None, 'rpe')
    if k in ss:
        state['rpe'] = as_int(ss[k]) or None
    k = wkey(state, None, 'sync')
    if k in ss:
        state['sync_routine'] = bool(ss[k])
    k = wkey(state, None, 'duration')
    if state.get('duration_touched') and k in ss:
        state['duration_min'] = as_float(ss[k])
    return state


def signature(state: dict) -> tuple:
    """What counts as a user change (the auto duration does not)."""
    rows = tuple((e['uid'], e['name'], e.get('hidden'), *(e.get(f) for f in FIELDS))
                 for e in state['entries'])
    return (state.get('day_id'), state.get('date'), rows, state.get('note') or '',
            state.get('rpe'), bool(state.get('sync_routine')),
            state.get('duration_min') if state.get('duration_touched') else None)


def find_entry(state: dict, uid: str) -> dict | None:
    return next((e for e in state['entries'] if e['uid'] == uid), None)


def elapsed_minutes(state: dict) -> int | None:
    s = state.get('started_at')
    if not s:
        return None
    try:
        start = datetime.fromisoformat(str(s))
    except ValueError:
        return None
    return max(0, int((datetime.now() - start).total_seconds() // 60))


def auto_duration(state: dict) -> int | None:
    m = elapsed_minutes(state)
    # Outside a plausible range the timer did not track the workout (logged afterwards,
    # or a stale draft): leave the field empty rather than save a wrong sRPE load.
    if m is None or m < MIN_AUTO_DURATION or m > MAX_AUTO_DURATION:
        return None
    return m


# ── Saving ───────────────────────────────────────────────────────────────────

def entry_to_row(e: dict) -> dict:
    """Entry → exercise dict for data_manager.save_session (old app semantics)."""
    base = {'name': e['name'], 'type': e['type'], 'variant': e.get('variant') or '',
            'value2': None, 'reps_actual': None, 'value_drop': None, 'reps_drop': None}
    if e.get('hidden'):
        base.update({'skipped': bool(e.get('skipped')), 'value': e.get('value') or 0.0,
                     'sets': e.get('sets') or 0, 'reps': e.get('reps') or 0,
                     'set_type': e.get('set_type') or 'standard',
                     'value2': e.get('value2'), 'reps_actual': e.get('reps_actual'),
                     'value_drop': e.get('value_drop'), 'reps_drop': e.get('reps_drop')})
        return base
    if e.get('skipped'):
        base.update({'skipped': True, 'value': 0.0, 'sets': 0, 'reps': 0,
                     'set_type': 'standard'})
        return base
    sets = int(e.get('sets') or 1)
    if e['type'] == 'timed':
        base.update({'skipped': False, 'value': float(e.get('value') or 0.0),
                     'sets': sets, 'reps': 0, 'set_type': 'none'})
        return base
    value = 0.0 if e['type'] == 'bodyweight' else float(e.get('value') or 0.0)
    st_ = e.get('set_type') or 'standard'
    base.update({'skipped': False, 'value': value, 'sets': sets,
                 'reps': int(e.get('reps') or 1), 'set_type': st_})
    if st_ == 'amrap':
        base['reps_actual'] = e.get('reps_actual')
    elif st_ == 'fixed_plus':
        base['value2'] = e.get('value2')
    elif st_ == 'drop_inverse':
        base.update({'reps_actual': e.get('reps_actual'), 'value2': e.get('value2'),
                     'value_drop': e.get('value_drop'), 'reps_drop': e.get('reps_drop')})
    return base


def submitted_structure(state: dict, day: dict | None = None) -> list:
    """[(name, set_type)] in logger order, for library.sync_routine.
    Timed holds have no set type in the logger: they keep the one the day
    already has, so they never show up as a set-type change."""
    current = {e['name']: e.get('set_type') for e in (day or {}).get('exercises', [])}
    out = []
    for e in state['entries']:
        if e.get('hidden') or not e.get('name'):
            continue
        if e['type'] == 'timed':
            st_ = current.get(e['name']) or 'none'
        else:
            st_ = e.get('set_type') or 'standard'
        out.append((e['name'], st_))
    return out


def routine_changes(day: dict | None, submitted: list) -> list[str]:
    """Preview of library.sync_routine (same comparison, no write): Italian phrases."""
    if not day:
        return []
    full = [e['name'] for e in day['exercises']]
    warmups = {e['name'] for e in day['exercises'] if e.get('type') == 'excluded'}
    shown = [n for n in full if n not in warmups]
    sub_st = {}
    for n, st_ in submitted:
        if n:
            sub_st[n] = st_ or 'standard'
    sub = [n for n in dict.fromkeys(n for n, _ in submitted if n) if n not in warmups]
    added = [n for n in sub if n not in full]
    removed = [n for n in shown if n not in sub]
    cur_st = {e['name']: e.get('set_type', 'standard') for e in day['exercises']}
    changed = sorted(n for n in sub if n in shown and sub_st[n] != cur_st.get(n, 'standard'))
    target = list(sub)
    for i, n in enumerate(full):
        if n in warmups:
            target.insert(min(i, len(target)), n)
    reordered = [n for n in full if n in target] != [n for n in target if n in full]
    parts = []
    if added:
        parts.append(f"aggiunto {', '.join(added)}")
    if removed:
        parts.append(f"rimosso {', '.join(removed)}")
    if changed:
        parts.append(f"tipo di serie modificato per {', '.join(changed)}")
    if reordered:
        parts.append("ordine aggiornato")
    return parts


def unique_session_id(df: pd.DataFrame) -> int:
    import time
    sid = int(time.time())
    if df is not None and not df.empty:
        used = set(pd.to_numeric(df['session_id'], errors='coerce').dropna().astype('int64'))
        while sid in used:
            sid += 1
    return sid


# ── Page CSS ─────────────────────────────────────────────────────────────────

_CSS = """
@media (max-width: 640px) {
  .stVerticalBlock[class*="st-key-wkrow_"] [data-testid="stHorizontalBlock"] {
    flex-wrap: nowrap; gap: .5rem;
  }
  .stVerticalBlock[class*="st-key-wkrow_"] [data-testid="stColumn"] { min-width: 0 !important; }
  /* Card header: name takes the room, "Salta" and the menu keep their natural width. */
  .stVerticalBlock[class*="st-key-wkhead_"] [data-testid="stHorizontalBlock"] { flex-wrap: nowrap; gap: .4rem; }
  .stVerticalBlock[class*="st-key-wkhead_"] [data-testid="stColumn"] {
    min-width: 0 !important; width: auto !important; flex: 0 0 auto !important;
  }
  .stVerticalBlock[class*="st-key-wkhead_"] [data-testid="stColumn"]:first-child { flex: 1 1 0 !important; }
  /* Tighter select padding so "AMRAP" fits a third of a phone screen. */
  .stVerticalBlock[class*="st-key-wkrow_"] [data-baseweb="select"] > div > div:first-child { padding-right: 0; padding-left: 6px; font-size: .875rem; }
  .stVerticalBlock[class*="st-key-wkrow_"] [data-baseweb="select"] > div > div:last-child { padding-right: 2px; }
}
.stVerticalBlock[class*="st-key-wkhead_"] [data-testid="stCheckbox"] label * { white-space: nowrap; }
.gt-wk-name { font-size: 1.04rem; font-weight: 650; letter-spacing: -0.01em; line-height: 1.3; color: var(--gt-text); }
.gt-wk-idx { color: var(--gt-text-2); font-weight: 600; font-variant-numeric: tabular-nums; margin-right: .35rem; }
.gt-wk-meta { display: flex; flex-wrap: wrap; align-items: center; gap: .3rem .8rem; margin-top: .35rem;
  font-size: .8rem; color: var(--gt-text-2); }
.gt-wk-meta .gt-badge { font-size: .72rem; padding: .2rem .5rem; }
.gt-wk-last { display: flex; flex-wrap: wrap; align-items: center; gap: .35rem .6rem; font-size: .85rem;
  line-height: 1.45; color: var(--gt-text-2); }
.gt-wk-last b { font-weight: 600; color: var(--gt-text); }
.gt-wk-muted { font-size: .875rem; line-height: 1.45; color: var(--gt-text-2); }
.gt-wk-drop { font-size: .875rem; font-weight: 600; color: var(--gt-text-2); padding-top: 2.1rem; }
.gt-wk-status { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem .75rem; min-height: 2.5rem; }
.gt-wk-changes { margin: .25rem 0 0 0; padding-left: 1.1rem; font-size: .875rem; line-height: 1.5; color: var(--gt-text-2); }
.gt-wk-hdate { font-size: .78rem; font-weight: 650; letter-spacing: .05em; text-transform: uppercase; color: var(--gt-text-2); }
.gt-wk-htitle { font-size: 1.1rem; font-weight: 650; letter-spacing: -0.01em; color: var(--gt-text); margin: .15rem 0 .55rem 0; }
.gt-wk-lines { display: flex; flex-direction: column; gap: .45rem; font-size: .9rem; line-height: 1.4; }
.gt-wk-line { display: flex; flex-wrap: wrap; gap: .15rem .5rem; align-items: baseline; }
.gt-wk-line .gt-wk-ex { font-weight: 600; color: var(--gt-text); }
.gt-wk-line .gt-wk-det { color: var(--gt-text-2); font-variant-numeric: tabular-nums; }
.gt-wk-line.is-skipped .gt-wk-ex { text-decoration: line-through; color: var(--gt-text-2); font-weight: 500; }
.gt-wk-pr { color: var(--gt-accent-text); font-size: .8rem; font-weight: 650; display: inline-flex; align-items: center; gap: .15rem; }
.gt-wk-note { margin-top: .6rem; font-size: .875rem; line-height: 1.5; color: var(--gt-text-2); display: flex; gap: .4rem; }
.gt-wk-prs { display: flex; flex-direction: column; gap: .35rem; margin-top: .4rem; font-size: .9rem; }
"""


def inject_css():
    """Page-specific styles (no less-than sign anywhere: st.html would drop the block)."""
    st.html(f"<style>{_CSS}</style>")
