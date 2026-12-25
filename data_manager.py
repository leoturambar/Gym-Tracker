import io
import json
import os
import tempfile
import time
import zipfile
from datetime import date, datetime

import pandas as pd

from paths import data_dir, data_path, ensure_data_dir, write_text_atomic

# ── File names (resolved inside the active data folder at call time) ─────────

_SESSIONS_NAME   = 'sessions.csv'
_BW_NAME         = 'bodyweight.csv'
_MEMORY_NAME     = 'memory.txt'
_GOAL_NAME       = 'goal.txt'
_ACTIVITIES_NAME = 'activities.csv'
_SETTINGS_NAME   = 'settings.json'
_COACH_NAME      = 'coach_history.json'
_DRAFT_NAME      = 'workout_draft.json'

# Backward-compatible module attributes (data_manager.SESSIONS_FILE etc.)
_LEGACY_FILES = {
    'SESSIONS_FILE':   _SESSIONS_NAME,
    'BW_FILE':         _BW_NAME,
    'MEMORY_FILE':     _MEMORY_NAME,
    'GOAL_FILE':       _GOAL_NAME,
    'ACTIVITIES_FILE': _ACTIVITIES_NAME,
    'SETTINGS_FILE':   _SETTINGS_NAME,
    'COACH_FILE':      _COACH_NAME,
    'DRAFT_FILE':      _DRAFT_NAME,
}


def __getattr__(name):
    if name in _LEGACY_FILES:
        return data_path(_LEGACY_FILES[name])
    raise AttributeError(f"module 'data_manager' has no attribute {name!r}")


# ── Colonne del CSV sessioni ──────────────────────────────────────────────────
SESSIONS_COLS = [
    'session_id',    # timestamp unix, identificatore unico
    'date',          # YYYY-MM-DD
    'day_id',        # 1-4
    'day_name',      # es. "Upper 1"
    'exercise',      # nome esercizio
    'variant',       # grip/handle variant (e.g. "neutral", "parallel"); "" if not applicable
    'type',          # weighted / bodyweight / weighted_bw / timed / excluded
    'sets',          # number of working sets performed (int, default 4)
    'reps',          # target reps per set (int, default 10)
    'value',         # kg oppure secondi, a seconda del tipo
    'value2',        # second load for drop_inverse set type (float, nullable)
    'set_type',      # standard / amrap / drop_inverse / fixed_plus / none
    'reps_actual',   # actual reps on final set, only for amrap/drop_inverse (int, nullable)
    'value_drop',    # drop-set load for drop_inverse (float, nullable)
    'reps_drop',     # reps at drop-set load for drop_inverse (int, nullable)
    'skipped',       # True/False
    'note',          # nota libera sulla sessione (stessa per tutti gli esercizi della sessione)
    'duration_min',  # session duration in minutes (session-level, nullable)
    'rpe',           # session RPE 1-10 (session-level, nullable)
]

# ── Colonne del CSV peso corporeo ─────────────────────────────────────────────
BW_COLS = ['date', 'bodyweight']

# ── Sport activities CSV columns ──────────────────────────────────────────────
ACTIVITY_COLS = [
    'activity_id',   # unix timestamp at creation, unique
    'date',          # YYYY-MM-DD
    'start_time',    # HH:MM or ""
    'sport',         # sport id from config.get_sports() (e.g. "corsa")
    'title',         # free title
    'duration_min',  # float, minutes
    'distance_km',   # float, nullable
    'elevation_m',   # float, nullable (positive elevation gain)
    'avg_hr',        # float, nullable
    'max_hr',        # float, nullable
    'calories',      # float, nullable
    'rpe',           # float 1-10, nullable (session RPE → sRPE load = duration × rpe)
    'feeling',       # int 1-5, nullable (config.FEELING_LABELS)
    'note',          # free text
]
_ACTIVITY_NUM_COLS = ['duration_min', 'distance_km', 'elevation_m', 'avg_hr',
                      'max_hr', 'calories', 'rpe', 'feeling']
_ACTIVITY_STR_COLS = ['start_time', 'sport', 'title', 'note']

DEFAULT_SETTINGS = {
    'athlete_name':  '',
    'weekly_target': 4,
    'llm_backend':   None,   # None → llm.LLM_BACKEND
    'ollama_model':  None,   # None → llm.OLLAMA_MODEL
    'claude_model':  None,   # None → llm.CLAUDE_MODEL
    'custom_sports': [],
}

COACH_HISTORY_MAX = 100


# ── Low-level helpers ─────────────────────────────────────────────────────────

def _write_csv_atomic(df: pd.DataFrame, path: str):
    """Write a CSV through a temp file + os.replace (never leaves a half-written file)."""
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.tmp_', suffix='.csv', dir=folder)
    os.close(fd)
    try:
        df.to_csv(tmp, index=False)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def _json_default(o):
    """json.dump fallback for dates, numpy scalars, sets and pandas NA."""
    if isinstance(o, (datetime, date, pd.Timestamp)):
        return o.isoformat()
    if isinstance(o, set):
        return sorted(o)
    if hasattr(o, 'item'):          # numpy scalar
        return o.item()
    if o is pd.NA or o is pd.NaT:
        return None
    return str(o)


def _read_json(name: str, default):
    path = data_path(name)
    if not os.path.exists(path):
        return default
    try:
        with open(path, 'r', encoding='utf-8') as f:
            return json.load(f)
    except (OSError, ValueError):
        return default


def _write_json(name: str, obj):
    write_text_atomic(data_path(name),
                      json.dumps(obj, ensure_ascii=False, indent=2, default=_json_default))


def _none_if_nan(v):
    """None for None / NaN / NA / empty string, the value otherwise."""
    if v is None:
        return None
    if isinstance(v, str):
        return v if v.strip() != '' else None
    try:
        if pd.isna(v):
            return None
    except (TypeError, ValueError):
        pass
    return v


def _num_or_none(v):
    """float(v), or None for missing / non-numeric values."""
    v = _none_if_nan(v)
    if v is None:
        return None
    try:
        f = float(str(v).replace(',', '.')) if isinstance(v, str) else float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _date_str(v) -> str:
    """'YYYY-MM-DD' from a date / datetime / Timestamp / string."""
    if v is None or (isinstance(v, str) and not v.strip()):
        return str(date.today())
    if isinstance(v, (datetime, pd.Timestamp)):
        return v.strftime('%Y-%m-%d')
    if isinstance(v, date):
        return v.isoformat()
    return pd.Timestamp(str(v)).strftime('%Y-%m-%d')


def _to_bool(v) -> bool:
    """Robust bool for CSV values; missing values are False."""
    if isinstance(v, str):
        return v.strip().lower() in ('true', '1', 'yes', 'si', 'sì')
    if v is None:
        return False
    try:
        if pd.isna(v):
            return False
    except (TypeError, ValueError):
        pass
    return bool(v)


# ── Inizializzazione file ─────────────────────────────────────────────────────

def init_files():
    """Create the data folder and the core CSVs if they do not exist yet."""
    ensure_data_dir()
    if not os.path.exists(data_path(_SESSIONS_NAME)):
        _write_csv_atomic(pd.DataFrame(columns=SESSIONS_COLS), data_path(_SESSIONS_NAME))
    if not os.path.exists(data_path(_BW_NAME)):
        _write_csv_atomic(pd.DataFrame(columns=BW_COLS), data_path(_BW_NAME))
    if not os.path.exists(data_path(_ACTIVITIES_NAME)):
        _write_csv_atomic(pd.DataFrame(columns=ACTIVITY_COLS), data_path(_ACTIVITIES_NAME))


# ── Peso corporeo ─────────────────────────────────────────────────────────────

def save_bodyweight(bw: float, on_date: str = None):
    """Salva una nuova misurazione del peso corporeo."""
    if on_date is None:
        on_date = str(date.today())
    on_date = str(on_date)
    df = load_bodyweight()
    # sostituisce se esiste già una misurazione per quella data
    df = df[df['date'].astype(str).str[:10] != on_date[:10]]
    new_row = pd.DataFrame([{'date': on_date, 'bodyweight': bw}])
    df = new_row if df.empty else pd.concat([df, new_row], ignore_index=True)
    _write_csv_atomic(df[BW_COLS], data_path(_BW_NAME))


def load_bodyweight() -> pd.DataFrame:
    """Carica la storia del peso corporeo."""
    path = data_path(_BW_NAME)
    if not os.path.exists(path):
        return pd.DataFrame(columns=BW_COLS)
    try:
        df = pd.read_csv(path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=BW_COLS)
    for c in BW_COLS:
        if c not in df.columns:
            df[c] = None
    return df


def delete_bodyweight(date_str: str) -> bool:
    """Delete the bodyweight measurement of one date. Returns True if a row was removed."""
    df = load_bodyweight()
    if df.empty:
        return False
    keep = df['date'].astype(str).str[:10] != str(date_str)[:10]
    if keep.all():
        return False
    _write_csv_atomic(df[keep][BW_COLS], data_path(_BW_NAME))
    return True


def make_bodyweight_lookup():
    """
    Load the bodyweight history once and return a function date_str → kg | None.

    Uses the latest measurement on or before the date. For dates before the
    first measurement it falls back to the earliest measurement (closest known
    value) instead of returning None, so historical sessions (e.g. Hevy imports)
    still get a usable RTV. Returns None only when no measurement exists at all.
    """
    import bisect

    df = load_bodyweight()
    df = df.dropna(subset=['date', 'bodyweight'])
    if df.empty:
        return lambda on_date: None
    df = df.assign(date=pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d'))
    df = df.sort_values('date')
    dates = df['date'].tolist()
    values = [float(v) for v in df['bodyweight']]

    def _lookup(on_date) -> float | None:
        i = bisect.bisect_right(dates, str(on_date)[:10]) - 1
        return values[max(i, 0)]

    return _lookup


def get_bodyweight_on(on_date: str) -> float | None:
    """Restituisce il peso corporeo valido per una data specifica.
    Usa l'ultima misurazione registrata prima o uguale a quella data; per date
    precedenti alla prima misurazione usa la prima disponibile."""
    return make_bodyweight_lookup()(on_date)


# ── Sessioni ──────────────────────────────────────────────────────────────────

def _session_rows(session_id: int, date_str: str, day_id: int, day_name: str,
                  exercises: list[dict], note: str = '',
                  duration_min=None, rpe=None) -> pd.DataFrame:
    """Build the sessions.csv rows (full schema) for one session."""
    dur = _num_or_none(duration_min)
    rpe_v = _num_or_none(rpe)
    rows = []
    for ex in exercises:
        rows.append({
            'session_id':   session_id,
            'date':         date_str,
            'day_id':       day_id,
            'day_name':     day_name,
            'exercise':     ex['name'],
            'variant':      ex.get('variant', ''),
            'type':         ex['type'],
            'sets':         ex.get('sets', 4),
            'reps':         ex.get('reps', 10),
            'value':        ex['value'],
            'value2':       ex.get('value2', None),
            'set_type':     ex.get('set_type', 'standard'),
            'reps_actual':  ex.get('reps_actual', None),
            'value_drop':   ex.get('value_drop', None),
            'reps_drop':    ex.get('reps_drop', None),
            'skipped':      ex['skipped'],
            'note':         note,
            'duration_min': dur,
            'rpe':          rpe_v,
        })
    return pd.DataFrame(rows, columns=SESSIONS_COLS)


def _write_sessions(df: pd.DataFrame):
    """Rewrite sessions.csv with the full schema (extra unknown columns kept at the end)."""
    df = df.copy()
    for c in SESSIONS_COLS:
        if c not in df.columns:
            df[c] = None
    extra = [c for c in df.columns if c not in SESSIONS_COLS]
    _write_csv_atomic(df[SESSIONS_COLS + extra], data_path(_SESSIONS_NAME))


def _sid(df: pd.DataFrame) -> pd.Series:
    """session_id as numbers; a blank or broken id becomes NaN (matches nothing)."""
    return pd.to_numeric(df['session_id'], errors='coerce')


def _concat(a: pd.DataFrame, b: pd.DataFrame) -> pd.DataFrame:
    """Concatenate two frames without the empty-frame dtype pitfalls."""
    if a is None or a.empty:
        return b.reset_index(drop=True)
    if b is None or b.empty:
        return a.reset_index(drop=True)
    return pd.concat([a, b], ignore_index=True)


def save_session(session_id: int, date_str: str, day_id: int, day_name: str,
                 exercises: list[dict], note: str = '',
                 duration_min: float | None = None, rpe: float | None = None):
    """
    Salva una sessione di allenamento.
    exercises: lista di dict con chiavi name, type, value, skipped e, opzionalmente,
               variant, sets, reps, value2, set_type, reps_actual, value_drop, reps_drop.
    duration_min / rpe: session-level values, stored on every row of the session.
    """
    df = load_sessions()
    new_rows = _session_rows(session_id, date_str, day_id, day_name,
                             exercises, note, duration_min, rpe)
    _write_sessions(_concat(df, new_rows))


def update_session(session_id: int, date_str: str, day_id: int, day_name: str,
                   exercises: list[dict], note: str = '',
                   duration_min: float | None = None, rpe: float | None = None) -> bool:
    """
    Replace every row of an existing session (same session_id, rows kept in
    place in the file). Appends as a new session when the id does not exist.
    Returns True when an existing session was replaced.
    """
    df = load_sessions()
    new_rows = _session_rows(session_id, date_str, day_id, day_name,
                             exercises, note, duration_min, rpe)
    if df.empty:
        _write_sessions(new_rows)
        return False
    mask = _sid(df) == int(session_id)
    if not mask.any():
        _write_sessions(_concat(df, new_rows))
        return False
    first = int(mask.to_numpy().nonzero()[0][0])
    before = df.iloc[:first]
    after = df.iloc[first:]
    after = after[_sid(after) != int(session_id)]
    _write_sessions(_concat(_concat(before, new_rows), after))
    return True


def get_session(session_id: int) -> pd.DataFrame:
    """All rows of one session (empty frame with the full schema if not found)."""
    df = load_sessions()
    if df.empty:
        return df
    return df[_sid(df) == int(session_id)].reset_index(drop=True)


def load_sessions() -> pd.DataFrame:
    """
    Carica tutte le sessioni da sessions.csv.

    Schema corrente (colonne in ordine):
      session_id, date, day_id, day_name, exercise,
      variant (str, "" if none),
      type, sets (int, default 4), reps (int, default 10),
      value (float, kg or seconds),
      value2 (float|None, increased load for drop_inverse / fixed-plus final set),
      set_type (standard|amrap|drop_inverse|fixed_plus|none),
      reps_actual (int|None, final-set reps for amrap/drop_inverse),
      value_drop (float|None, drop-set load for drop_inverse),
      reps_drop (int|None, reps at drop-set load for drop_inverse),
      skipped (bool), note (str),
      duration_min (float|NaN, session minutes), rpe (float|NaN, session RPE)

    Rows from older CSV files that lack the new columns are backfilled
    with safe defaults so all callers can rely on the full schema.
    """
    path = data_path(_SESSIONS_NAME)
    if not os.path.exists(path):
        return pd.DataFrame(columns=SESSIONS_COLS)
    try:
        df = pd.read_csv(path)
        if df.empty:
            return pd.DataFrame(columns=SESSIONS_COLS)
        df['date'] = pd.to_datetime(df['date']).dt.strftime('%Y-%m-%d')
        df['skipped'] = df['skipped'].map(_to_bool).astype(bool)
        # backfill columns added after the initial schema
        if 'variant' not in df.columns:
            df['variant'] = ''
        if 'sets' not in df.columns:
            df['sets'] = 4
        if 'reps' not in df.columns:
            df['reps'] = 10
        if 'value2' not in df.columns:
            df['value2'] = None
        if 'set_type' not in df.columns:
            df['set_type'] = 'standard'
        if 'reps_actual' not in df.columns:
            df['reps_actual'] = None
        if 'value_drop' not in df.columns:
            df['value_drop'] = None
        if 'reps_drop' not in df.columns:
            df['reps_drop'] = None
        if 'note' not in df.columns:
            df['note'] = ''
        # session-level duration / RPE (added in v3): numeric, NaN when unknown
        for c in ('duration_min', 'rpe'):
            if c not in df.columns:
                df[c] = float('nan')
            df[c] = pd.to_numeric(df[c], errors='coerce').astype('float64')
        return df
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=SESSIONS_COLS)


def delete_session(session_id: int):
    """Elimina una sessione completa dal CSV."""
    df = load_sessions()
    if df.empty:
        return
    df = df[_sid(df) != int(session_id)]
    _write_sessions(df)


def rename_exercise_in_sessions(old: str, new: str) -> int:
    """Rename an exercise in every sessions.csv row. Returns the number of rows changed."""
    df = load_sessions()
    if df.empty:
        return 0
    mask = df['exercise'] == old
    n = int(mask.sum())
    if n:
        df.loc[mask, 'exercise'] = new
        _write_sessions(df)
    return n


def get_last_values(day_id: int) -> dict:
    """
    Restituisce l'ultimo valore registrato per ogni esercizio di un dato giorno.
    Usato per pre-popolare il form con i valori della sessione precedente.
    """
    df = load_sessions()
    if df.empty:
        return {}
    df_day = df[(df['day_id'] == day_id) & (~df['skipped'])]
    if df_day.empty:
        return {}
    last_session = df_day.sort_values('date', ascending=False).iloc[0]['session_id']
    df_last = df_day[df_day['session_id'] == last_session]
    return dict(zip(df_last['exercise'], df_last['value']))


def get_last_session_meta(day_id: int) -> dict:
    """
    Returns {exercise_name: {sets, reps, set_type, variant, value2}} from the
    most recent session for the given day. Used to pre-populate the extended
    Log form fields. Returns {} if no prior session exists for that day.
    """
    df = load_sessions()
    if df.empty:
        return {}
    df_day = df[(df['day_id'] == day_id) & (~df['skipped'])]
    if df_day.empty:
        return {}
    last_session = df_day.sort_values('date', ascending=False).iloc[0]['session_id']
    df_last = df_day[df_day['session_id'] == last_session]

    result = {}
    for _, row in df_last.iterrows():
        def _get(col, default=None):
            v = row.get(col, default)
            if v is None or (isinstance(v, float) and pd.isna(v)):
                return default
            return v

        result[row['exercise']] = {
            'sets':      int(_get('sets', 4)),
            'reps':      int(_get('reps', 10)),
            'set_type':  str(_get('set_type', 'standard')),
            'variant':   str(_get('variant', '')),
            'value2':      _get('value2', None),
            'reps_actual': _get('reps_actual', None),
            'value_drop':  _get('value_drop', None),
            'reps_drop':   _get('reps_drop', None),
        }
    return result

def get_last_exercise_values(df: pd.DataFrame | None = None) -> dict:
    """
    Most recent non-skipped entry of every exercise, across all days:
    {exercise: {date, session_id, day_id, variant, sets, reps, value, value2,
    set_type, reps_actual, value_drop, reps_drop}} (None for missing values).
    Useful to pre-fill an exercise added to a day it was never logged in.
    """
    if df is None:
        df = load_sessions()
    if df.empty:
        return {}
    d = df[~df['skipped'].astype(bool)].sort_values(['date', 'session_id'])
    last = d.drop_duplicates('exercise', keep='last')
    keys = ['date', 'session_id', 'day_id', 'variant', 'sets', 'reps', 'value', 'value2',
            'set_type', 'reps_actual', 'value_drop', 'reps_drop']
    out = {}
    for _, row in last.iterrows():
        out[row['exercise']] = {k: _none_if_nan(row.get(k)) for k in keys}
    return out


# ── Memoria ───────────────────────────────────────────────────────────────────

def load_memory() -> str:
    """Carica le note persistenti del profilo atleta."""
    path = data_path(_MEMORY_NAME)
    if not os.path.exists(path):
        return ''
    with open(path, 'r', encoding='utf-8') as f:
        return f.read().strip()

def save_memory(text: str):
    """Salva le note persistenti del profilo atleta."""
    write_text_atomic(data_path(_MEMORY_NAME), text)


def load_goal() -> str:
    """Carica l'obiettivo di allenamento salvato."""
    path = data_path(_GOAL_NAME)
    if not os.path.exists(path):
        return ''
    with open(path, 'r', encoding='utf-8') as f:
        return f.read().strip()

def save_goal(goal: str):
    """Salva l'obiettivo di allenamento."""
    write_text_atomic(data_path(_GOAL_NAME), goal)


# ── Hevy import ───────────────────────────────────────────────────────────────

def get_session_dates() -> set:
    """Return the set of unique date strings ('YYYY-MM-DD') across all sessions."""
    if not os.path.exists(data_path(_SESSIONS_NAME)):
        return set()
    df = load_sessions()
    if df.empty:
        return set()
    return set(df['date'].unique())


def import_hevy_rows(df: pd.DataFrame) -> int:
    """
    Add imported rows to sessions.csv, skipping any whose session_id already exists.
    The whole file is rewritten through load_sessions() so files written with an
    older column set are upgraded instead of corrupted by header-less appends.
    Returns the number of rows actually written.
    """
    if df is None or df.empty:
        return 0

    df = df.copy()
    existing = load_sessions()
    if not existing.empty:
        existing_ids = set(existing['session_id'].astype('int64').tolist())
        df = df[~df['session_id'].astype('int64').isin(existing_ids)]

    if df.empty:
        return 0

    for c in SESSIONS_COLS:
        if c not in df.columns:
            df[c] = None
    _write_sessions(_concat(existing, df[SESSIONS_COLS]))
    return len(df)


# ── Sport activities ──────────────────────────────────────────────────────────

def _clean_activity(data: dict, base: dict | None = None) -> dict:
    """Normalise an activity dict to ACTIVITY_COLS types (base = existing row for updates)."""
    row = {c: None for c in ACTIVITY_COLS}
    if base:
        row.update({k: base.get(k) for k in ACTIVITY_COLS})
    row.update({k: v for k, v in (data or {}).items() if k in ACTIVITY_COLS})

    row['date'] = _date_str(row.get('date'))
    st = _none_if_nan(row.get('start_time'))
    if st is None:
        row['start_time'] = ''
    elif hasattr(st, 'strftime'):
        row['start_time'] = st.strftime('%H:%M')
    else:
        row['start_time'] = str(st).strip()[:5]
    row['sport'] = str(_none_if_nan(row.get('sport')) or 'altro')
    row['title'] = str(_none_if_nan(row.get('title')) or '')
    row['note'] = str(_none_if_nan(row.get('note')) or '')
    for c in _ACTIVITY_NUM_COLS:
        row[c] = _num_or_none(row.get(c))
    if row['feeling'] is not None:
        row['feeling'] = float(min(5, max(1, round(row['feeling']))))
    return row


def load_activities() -> pd.DataFrame:
    """
    Load activities.csv with typed columns, oldest first (date, start_time, id).
    Numeric columns are float64 (NaN when unknown); text columns are "" when empty.
    """
    path = data_path(_ACTIVITIES_NAME)
    empty = pd.DataFrame({c: pd.Series(dtype='float64') if c in _ACTIVITY_NUM_COLS
                          else pd.Series(dtype='int64') if c == 'activity_id'
                          else pd.Series(dtype='object') for c in ACTIVITY_COLS})
    if not os.path.exists(path):
        return empty
    try:
        df = pd.read_csv(path, dtype={'start_time': str, 'sport': str,
                                      'title': str, 'note': str})
    except pd.errors.EmptyDataError:
        return empty
    if df.empty:
        return empty
    for c in ACTIVITY_COLS:
        if c not in df.columns:
            df[c] = None
    df = df[df['activity_id'].notna()].copy()
    df['activity_id'] = pd.to_numeric(df['activity_id'], errors='coerce')
    df = df[df['activity_id'].notna()]
    df['activity_id'] = df['activity_id'].astype('int64')
    df['date'] = pd.to_datetime(df['date'], errors='coerce').dt.strftime('%Y-%m-%d')
    df = df[df['date'].notna()]
    for c in _ACTIVITY_NUM_COLS:
        df[c] = pd.to_numeric(df[c], errors='coerce').astype('float64')
    for c in _ACTIVITY_STR_COLS:
        df[c] = df[c].map(lambda v: '' if _none_if_nan(v) is None else str(v)).astype(object)
    df.loc[df['sport'] == '', 'sport'] = 'altro'
    df = df[ACTIVITY_COLS + [c for c in df.columns if c not in ACTIVITY_COLS]]
    return df.sort_values(['date', 'start_time', 'activity_id']).reset_index(drop=True)


def _write_activities(df: pd.DataFrame):
    extra = [c for c in df.columns if c not in ACTIVITY_COLS]
    _write_csv_atomic(df[ACTIVITY_COLS + extra], data_path(_ACTIVITIES_NAME))


def add_activity(data: dict) -> int:
    """
    Add one activity (dict with ACTIVITY_COLS keys; missing ones default to empty).
    Returns the new unique activity_id (unix time, bumped if already taken).
    """
    df = load_activities()
    ids = set(df['activity_id'].tolist()) if not df.empty else set()
    new_id = int(data.get('activity_id') or time.time())
    while new_id in ids:
        new_id += 1
    row = _clean_activity(data)
    row['activity_id'] = new_id
    new = pd.DataFrame([row], columns=ACTIVITY_COLS)
    _write_activities(_concat(df, new))
    return new_id


def update_activity(activity_id: int, data: dict) -> bool:
    """Update the given fields of one activity. Returns False if the id does not exist."""
    df = load_activities()
    if df.empty:
        return False
    mask = df['activity_id'] == int(activity_id)
    if not mask.any():
        return False
    base = df[mask].iloc[0].to_dict()
    row = _clean_activity({k: v for k, v in data.items() if k != 'activity_id'}, base=base)
    row['activity_id'] = int(activity_id)
    idx = df.index[mask][0]
    for c in ACTIVITY_COLS:
        df.at[idx, c] = row[c]
    _write_activities(df)
    return True


def delete_activity(activity_id: int) -> bool:
    """Delete one activity. Returns False if the id does not exist."""
    df = load_activities()
    if df.empty:
        return False
    mask = df['activity_id'] == int(activity_id)
    if not mask.any():
        return False
    _write_activities(df[~mask])
    return True


# ── Settings ──────────────────────────────────────────────────────────────────

def load_settings() -> dict:
    """Settings from settings.json merged over DEFAULT_SETTINGS (unknown keys kept)."""
    import copy
    out = copy.deepcopy(DEFAULT_SETTINGS)
    raw = _read_json(_SETTINGS_NAME, {})
    if isinstance(raw, dict):
        out.update(raw)
    return out


def save_settings(partial: dict) -> dict:
    """Merge `partial` into the saved settings and write them. Returns the merged dict."""
    merged = load_settings()
    merged.update(partial or {})
    _write_json(_SETTINGS_NAME, merged)
    return merged


# ── Storico coach AI ──────────────────────────────────────────────────────────

def load_coach_history() -> list[dict]:
    """Saved AI coach answers, newest first."""
    raw = _read_json(_COACH_NAME, [])
    if not isinstance(raw, list):
        return []
    entries = [e for e in raw if isinstance(e, dict) and 'id' in e]
    return sorted(entries, key=lambda e: (str(e.get('created_at', '')), e['id']), reverse=True)


def add_coach_entry(focus: str, period: str, backend: str, model: str,
                    text: str, question: str | None = None) -> dict:
    """Save one AI coach answer (keeps the newest COACH_HISTORY_MAX). Returns the entry."""
    entries = load_coach_history()
    ids = [int(e['id']) for e in entries if str(e.get('id', '')).lstrip('-').isdigit()]
    new_id = max([int(time.time() * 1000)] + [i + 1 for i in ids])   # unique and increasing
    entry = {
        'id':         new_id,
        'created_at': datetime.now().strftime('%Y-%m-%dT%H:%M:%S'),
        'focus':      focus,
        'period':     period,
        'backend':    backend,
        'model':      model,
        'text':       text,
        'question':   question,
    }
    entries = [entry] + entries
    _write_json(_COACH_NAME, entries[:COACH_HISTORY_MAX])
    return entry


def delete_coach_entry(entry_id: int) -> bool:
    """Delete one coach answer by id. Returns False if not found."""
    entries = load_coach_history()
    kept = [e for e in entries if e['id'] != int(entry_id)]
    if len(kept) == len(entries):
        return False
    _write_json(_COACH_NAME, kept)
    return True


# ── Bozza allenamento in corso ────────────────────────────────────────────────

def save_draft(draft: dict):
    """Persist the in-progress workout (any JSON-able dict) so it survives reloads."""
    payload = dict(draft or {})
    payload['_saved_at'] = datetime.now().strftime('%Y-%m-%dT%H:%M:%S')
    _write_json(_DRAFT_NAME, payload)


def load_draft() -> dict | None:
    """The saved in-progress workout, or None when there is none (or it is unreadable)."""
    raw = _read_json(_DRAFT_NAME, None)
    return raw if isinstance(raw, dict) else None


def clear_draft():
    """Remove the saved in-progress workout."""
    path = data_path(_DRAFT_NAME)
    if os.path.exists(path):
        os.remove(path)


# ── Backup ────────────────────────────────────────────────────────────────────

def export_backup_zip() -> bytes:
    """Zip of every file in the data folder (sub-folders included), as bytes."""
    root = data_dir()
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w', compression=zipfile.ZIP_DEFLATED) as zf:
        if os.path.isdir(root):
            for folder, _dirs, files in os.walk(root):
                for fn in sorted(files):
                    if fn.startswith('.tmp_'):
                        continue
                    full = os.path.join(folder, fn)
                    zf.write(full, arcname=os.path.relpath(full, root))
    return buf.getvalue()
