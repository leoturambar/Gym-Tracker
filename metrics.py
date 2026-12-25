import pandas as pd
from config import (MUSCLES, EX_MUSCLES, REFERENCE_ADDED_LOAD, REFERENCE_BODYWEIGHT_REPS,
                    TIMED_REFERENCE, get_bodyweight_fraction, get_exercise_meta, _MUSCLE_KEY_MAP)
from data_manager import load_sessions, make_bodyweight_lookup

REFERENCE_BODYWEIGHT = 75.0  # kg, reference athlete

# ── RTV per singolo esercizio ─────────────────────────────────────────────────

def compute_rtv(ex_type: str, value: float, bw: float,
                sets: int = 1, reps: int = 10,
                set_type: str = 'standard',
                value2: float | None = None,
                reps_actual: int | None = None,
                value_drop: float | None = None,
                reps_drop: int | None = None,
                exercise_name: str | None = None) -> float:
    """
    Compute volume-weighted RTV for one exercise entry.

    Per-set formula by type:
      weighted:    (load / (coeff * bw)) × (reps / 10)  where coeff = reference_bw_coefficient
                   (coeff defaults to 1.0 when not set; RTV=1.0 means intermediate standard)
      bodyweight:  fraction × (reps / 10)
      weighted_bw: ((fraction × bw + added) / bw) × (reps / 10)  (added < 0 = assisted,
                   never below 0)
                   fraction = share of bodyweight moved (config.get_bodyweight_fraction):
                   1.0 for dips and pull-ups, less for core work such as Russian twists
      timed:       seconds per set / TIMED_REFERENCE
      excluded:    0.0

    Full entry: RTV_set × sets, except:
      amrap:        (sets-1) standard sets + 1 AMRAP set at reps_actual
                    (final set is included in sets count, not added on top)
      drop_inverse: (sets-1) base sets + 1 set at value2×(reps_actual or reps)
                    drop set stored but excluded from RTV; falls back to standard if value2 is None
      fixed_plus:   (sets-1) base sets + 1 set at value2×reps (final set is heavier,
                    same reps, not to failure); falls back to standard if value2 is None

    Default sets=1 preserves backward compatibility for callers that
    pre-date the schema extension and don't supply sets/reps.
    """
    if ex_type == 'excluded':
        return 0.0
    if ex_type == 'timed':
        return value / TIMED_REFERENCE * sets

    ref_coeff = 1.0
    if ex_type == 'weighted' and exercise_name:
        c = get_exercise_meta(exercise_name).get('reference_bw_coefficient')
        if c:
            ref_coeff = float(c)
    bw_fraction = (get_bodyweight_fraction(exercise_name)
                   if ex_type in ('bodyweight', 'weighted_bw') else 1.0)

    def _single_pass(load: float, n_sets: int, n_reps: int) -> float:
        rep_factor = n_reps / 10.0
        if ex_type == 'weighted':
            return (load / (ref_coeff * bw) * rep_factor * n_sets) if bw else 0.0
        elif ex_type == 'bodyweight':
            return bw_fraction * rep_factor * n_sets
        elif ex_type == 'weighted_bw':
            return (max(0.0, bw_fraction * bw + load) / bw * rep_factor * n_sets) if bw else 0.0
        return 0.0

    if set_type == 'amrap' and reps_actual is not None:
        # Final set is included within sets count: (sets-1) standard + 1 AMRAP
        return _single_pass(value, sets - 1, reps) + _single_pass(value, 1, reps_actual)

    if set_type == 'drop_inverse' and value2 is not None:
        # (sets-1) base sets + 1 up-set at value2; drop set logged but excluded from RTV per spec
        up_reps = reps_actual if reps_actual is not None else reps
        return _single_pass(value, sets - 1, reps) + _single_pass(value2, 1, up_reps)

    if set_type == 'fixed_plus' and value2 is not None:
        # (sets-1) base sets + 1 heavier final set at value2, same target reps
        return _single_pass(value, sets - 1, reps) + _single_pass(value2, 1, reps)

    return _single_pass(value, sets, reps)


# ── Per-row helpers ──────────────────────────────────────────────────────────

def _clean(row, col, default=None):
    """Read a row field, returning default for missing / None / NaN."""
    v = row.get(col, default)
    if v is None or (isinstance(v, float) and pd.isna(v)):
        return default
    return v


def row_rtv(row) -> float:
    """RTV of one session row. Requires a 'bodyweight' column (enrich_with_bodyweight)."""
    if row['type'] == 'excluded':
        return 0.0
    v2 = _clean(row, 'value2')
    ra = _clean(row, 'reps_actual')
    vd = _clean(row, 'value_drop')
    rd = _clean(row, 'reps_drop')
    sets = int(_clean(row, 'sets', 1))
    if row['type'] == 'timed' and int(_clean(row, 'reps', 0)) > 0:
        # Timed holds are always logged with reps = 0: reps > 0 means the row predates
        # the sets/reps columns and its 4×10 is only load_sessions' backfill.
        sets = 1
    return compute_rtv(
        row['type'], float(_clean(row, 'value', 0.0)), _valid_bw(row.get('bodyweight')),
        sets=sets, reps=int(_clean(row, 'reps', 10)),
        set_type=str(_clean(row, 'set_type', 'standard')),
        value2=float(v2) if v2 is not None else None,
        reps_actual=int(ra) if ra is not None else None,
        value_drop=float(vd) if vd is not None else None,
        reps_drop=int(rd) if rd is not None else None,
        exercise_name=row['exercise'],
    )


def muscle_split(ex_name: str, rtv: float) -> dict:
    """
    Split an exercise RTV across muscles using the fractional weights in
    exercises.json; falls back to an equal split over EX_MUSCLES.
    Weights that do not add up to 1 are rescaled, so an exercise never hands out
    more (or less) than its own RTV.
    """
    out: dict = {}
    muscles_raw = get_exercise_meta(ex_name).get('muscles', {})
    if muscles_raw:
        total = sum(muscles_raw.values())
        if total > 0 and abs(total - 1.0) > 0.01:      # 0.01: rounding of e.g. thirds
            rtv = rtv / total
        for eng_key, weight in muscles_raw.items():
            italian = _MUSCLE_KEY_MAP.get(eng_key)
            if italian and italian in MUSCLES:
                out[italian] = out.get(italian, 0.0) + rtv * weight
    else:
        binary = [m for m in EX_MUSCLES.get(ex_name, []) if m in MUSCLES]
        for m in binary:
            out[m] = out.get(m, 0.0) + rtv / len(binary)
    return out


# ── Muscle scores da una lista di sessioni ────────────────────────────────────

def compute_muscle_scores(df: pd.DataFrame, metric: str = 'freq',
                          period_weeks: float = 1.0) -> dict:
    """
    Compute per-muscle scores from a session DataFrame, normalised by weeks.

    metric:
        'freq' → exercises per week targeting each muscle
        'rtv'  → volume-weighted RTV per week per muscle, scaled by fractional
                 contribution weights from exercises.json via get_exercise_meta().
                 Falls back to EX_MUSCLES equal-weight split when meta is absent.

    period_weeks: calendar weeks covered by df (e.g. 1 for a 7-day slice,
        days_in_month/7 for a month). Returned values are **RTV per week**
        regardless of period length, making all periods directly comparable.
    Requires a 'bodyweight' column in df for the 'rtv' metric.
    """
    scores = {m: 0.0 for m in MUSCLES}

    if df.empty:
        return scores

    for _, row in df[~df['skipped'].astype(bool)].iterrows():
        ex_name = row['exercise']

        if metric == 'freq':
            for m in EX_MUSCLES.get(ex_name, []):
                scores[m] += 1.0
            continue

        if row['type'] == 'excluded':
            continue
        for m, v in muscle_split(ex_name, row_rtv(row)).items():
            scores[m] += v

    n = max(period_weeks, 1 / 7)
    return {m: v / n for m, v in scores.items()}


def weekly_muscle_rtv(df: pd.DataFrame, n_weeks: int = 12) -> pd.DataFrame:
    """
    RTV per muscle for each of the last n_weeks calendar weeks (Monday-based,
    current week included even if partial). Weeks without training are 0.
    Returns a DataFrame indexed by week start, one column per muscle in MUSCLES.
    Requires a 'bodyweight' column (enrich_with_bodyweight).
    """
    today = pd.Timestamp.today().normalize()
    this_monday = today - pd.Timedelta(days=today.weekday())
    weeks = pd.DatetimeIndex(
        [this_monday - pd.Timedelta(weeks=i) for i in range(n_weeks - 1, -1, -1)]
    )
    out = pd.DataFrame(0.0, index=weeks, columns=MUSCLES)
    if df.empty:
        return out

    d = df[~df['skipped'].astype(bool) & (df['type'] != 'excluded')]
    dates = pd.to_datetime(d['date'])
    week_start = dates - pd.to_timedelta(dates.dt.weekday, unit='D')
    for (_, row), wk in zip(d.iterrows(), week_start):
        if wk not in out.index:
            continue
        for m, v in muscle_split(row['exercise'], row_rtv(row)).items():
            out.at[wk, m] += v
    return out


def daily_session_counts(df: pd.DataFrame) -> pd.Series:
    """Number of distinct sessions per date ('YYYY-MM-DD' index)."""
    if df.empty:
        return pd.Series(dtype=int)
    return df.groupby('date')['session_id'].nunique()


def _reference_load(ex: dict) -> float:
    """
    Load (kg or seconds) the reference athlete uses on a routine exercise:
    reference_load from exercises.json, else REFERENCE_ADDED_LOAD for weighted_bw,
    else the athlete's own default load. The last fallback is neutral: at 0 the
    exercise would count for the athlete but not for the reference.
    """
    load = float(get_exercise_meta(ex['name']).get('reference_load') or 0)
    if load:
        return load
    if ex['type'] == 'weighted_bw':
        return REFERENCE_ADDED_LOAD.get(ex['name'], 0.0)
    return float(ex.get('default') or 0)


def _reference_reps(ex: dict) -> int:
    """Planned reps, at least REFERENCE_BODYWEIGHT_REPS on pure bodyweight exercises."""
    return max(ex['reps'], REFERENCE_BODYWEIGHT_REPS) if ex['type'] == 'bodyweight' else ex['reps']


def get_reference_rtv_weekly(sessions_per_week: int = 4) -> dict:
    """
    Weekly RTV per muscle of the reference athlete: 75 kg, following the same
    routine as the athlete (visible days, built-in and custom) at reference loads.

    Sets and reps are the ones set on each exercise in the library (4×10 when not
    set, as in the logger), with more reps on pure bodyweight work. RTV and muscle
    split come from compute_rtv / muscle_split, so athlete and reference always
    share the same formula. Every day is trained sessions_per_week / number of
    days times a week.
    Returns {italian_muscle_name: weekly_rtv}; all zeros without exercises.json.
    """
    from library import get_effective_days, load_exercises_json

    scores = {m: 0.0 for m in MUSCLES}
    if not load_exercises_json():
        return scores
    days = [d for d in get_effective_days() if d['exercises']]
    if not days:
        return scores

    frequency = sessions_per_week / len(days)
    for day in days:
        for ex in day['exercises']:
            rtv = compute_rtv(ex['type'], _reference_load(ex), REFERENCE_BODYWEIGHT,
                              sets=ex['sets'], reps=_reference_reps(ex),
                              exercise_name=ex['name'])
            for m, v in muscle_split(ex['name'], rtv).items():
                scores[m] += v * frequency
    return scores


def estimate_1rm(load: float, reps: int) -> float:
    """Estimate 1RM using Epley formula: load × (1 + reps/30).
    Returns 0.0 if inputs are invalid."""
    if load <= 0 or reps <= 0:
        return 0.0
    return load * (1 + reps / 30.0)


# ── Aggiunge colonna bodyweight al DataFrame ──────────────────────────────────

def enrich_with_bodyweight(df: pd.DataFrame) -> pd.DataFrame:
    """
    Aggiunge una colonna 'bodyweight' al DataFrame delle sessioni,
    usando il peso corporeo valido per la data di ogni sessione.
    Questo garantisce che il passato non venga mai ricalcolato con il peso attuale.
    """
    df = df.copy()
    lookup = make_bodyweight_lookup()  # reads bodyweight.csv once, not per row
    df['bodyweight'] = df['date'].apply(lookup)
    return df


def _valid_bw(v) -> float:
    """Return bodyweight as float, or 0.0 for None/NaN (NaN is truthy, so `or 0` is not enough)."""
    if v is None or pd.isna(v):
        return 0.0
    return float(v)


def _moved_bodyweight(row) -> float:
    """Kg of bodyweight moved by a weighted_bw row (0.0 without a valid bodyweight)."""
    return _valid_bw(row.get('bodyweight')) * get_bodyweight_fraction(row.get('exercise'))


# ── Filtraggio per periodo ────────────────────────────────────────────────────

def filter_by_period(df: pd.DataFrame, period: str) -> tuple[pd.DataFrame, pd.DataFrame]:
    """
    Divide il DataFrame in due periodi: corrente e precedente.

    period: 'week' | 'month' | 'year' | 'all'

    Restituisce (df_current, df_previous).
    """
    today = pd.Timestamp.today().normalize()

    if period == 'week':
        # 7 days each, today included: [today-6, today] vs [today-13, today-7]
        start_cur = today - pd.Timedelta(days=6)
        start_prev = today - pd.Timedelta(days=13)
        end_prev = start_cur
    elif period == 'month':
        start_cur = today.replace(day=1)
        start_prev = (start_cur - pd.Timedelta(days=1)).replace(day=1)
        end_prev = start_cur
    elif period == 'year':
        start_cur = today.replace(month=1, day=1)
        start_prev = start_cur.replace(year=start_cur.year - 1)
        end_prev = start_cur
    else:  # all
        return df, pd.DataFrame(columns=df.columns)

    dates = pd.to_datetime(df['date'])
    df_cur = df[dates >= start_cur]
    df_prev = df[(dates >= start_prev) & (dates < end_prev)]

    return df_cur, df_prev


def period_weeks(period: str, df: pd.DataFrame | None = None, today=None) -> tuple[float, float]:
    """
    Calendar weeks covered by the (current, previous) period of filter_by_period,
    used to turn RTV totals into RTV per week.

    Weeks before the first session in df (the whole history) are not counted:
    starting in October must not dilute the year over the empty months. At least
    1 week, so one workout on the 1st of the month is not projected to seven.
    """
    today = _today(today)
    first = None if _is_empty(df) else pd.Timestamp(df['date'].min())

    def weeks(start, end) -> float:            # end excluded
        if first is not None:
            start = max(start, first)
        return max((end - start).days / 7.0, 1.0)

    tomorrow = today + pd.Timedelta(days=1)
    if period == 'week':
        return 1.0, 1.0
    if period == 'month':
        cur = today.replace(day=1)
        prev = (cur - pd.Timedelta(days=1)).replace(day=1)
    elif period == 'year':
        cur = today.replace(month=1, day=1)
        prev = cur.replace(year=cur.year - 1)
    else:  # all
        return weeks(first if first is not None else today, tomorrow), 1.0
    return weeks(cur, tomorrow), weeks(prev, cur)


# ── Progressione di un esercizio nel tempo ────────────────────────────────────

def session_e1rm(row) -> float | None:
    """
    Best estimated 1RM (Epley) across the sets logged in one row, in kg.

    weighted:    external load. weighted_bw: total load (share of bodyweight moved
    + added), None without a bodyweight. Other types: None.
    Candidates: base load × reps; AMRAP final set × reps_actual;
    drop_inverse up-set value2 × (reps_actual or reps); fixed_plus value2 × reps.
    The drop part of drop_inverse is ignored (fatigued, not a strength signal).
    """
    ex_type = row['type']
    if ex_type not in ('weighted', 'weighted_bw'):
        return None
    offset = 0.0
    if ex_type == 'weighted_bw':
        offset = _moved_bodyweight(row)
        if offset <= 0:
            return None

    value    = float(_clean(row, 'value', 0.0))
    reps     = int(_clean(row, 'reps', 10))
    set_type = str(_clean(row, 'set_type', 'standard'))
    value2   = _clean(row, 'value2')
    ra       = _clean(row, 'reps_actual')

    cands = [estimate_1rm(value + offset, reps)]
    if set_type == 'amrap' and ra is not None:
        cands.append(estimate_1rm(value + offset, int(ra)))
    elif set_type == 'drop_inverse' and value2 is not None:
        cands.append(estimate_1rm(float(value2) + offset,
                                  int(ra) if ra is not None else reps))
    elif set_type == 'fixed_plus' and value2 is not None:
        cands.append(estimate_1rm(float(value2) + offset, reps))
    best = max(cands)
    return best if best > 0 else None


_PROG_COLS = ['date', 'session_id', 'value', 'rtv', 'e1rm',
              'sets', 'reps', 'set_type', 'reps_actual', 'value2']


def exercise_progression(exercise: str, df: pd.DataFrame | None = None) -> pd.DataFrame:
    """
    Progression of one exercise over time, one row per logged entry.
    Columns: date, session_id, value, rtv, e1rm, sets, reps, set_type, reps_actual, value2.
    Pass an already enriched df (with 'bodyweight') to avoid reloading.
    """
    if df is None:
        df = load_sessions()
        if df.empty:
            return pd.DataFrame(columns=_PROG_COLS)
        df = enrich_with_bodyweight(df)

    df_ex = df[(df['exercise'] == exercise) & (~df['skipped'].astype(bool))].copy()
    if df_ex.empty:
        return pd.DataFrame(columns=_PROG_COLS)

    df_ex['rtv'] = df_ex.apply(row_rtv, axis=1)
    df_ex['e1rm'] = df_ex.apply(session_e1rm, axis=1)
    return df_ex[_PROG_COLS].sort_values(['date', 'session_id']).reset_index(drop=True)


STALL_SESSIONS = 3  # sessions without a new best before an exercise counts as stalled


def exercise_records(df: pd.DataFrame) -> pd.DataFrame:
    """
    Personal records and stall detection for weighted / weighted_bw exercises.

    Strength signal per session = best e1RM (falls back to load when e1RM is
    unavailable, e.g. weighted_bw without bodyweight). 'since_pr' counts the
    sessions logged after the last one that set a new best; >= STALL_SESSIONS
    means stalled. Requires a 'bodyweight' column.
    Columns: exercise, type, sessions, max_load, best_e1rm, pr_date, last_date, since_pr.
    """
    cols = ['exercise', 'type', 'sessions', 'max_load', 'best_e1rm',
            'pr_date', 'last_date', 'since_pr']
    if df.empty:
        return pd.DataFrame(columns=cols)
    d = df[~df['skipped'].astype(bool)
           & df['type'].isin(['weighted', 'weighted_bw'])].copy()
    if d.empty:
        return pd.DataFrame(columns=cols)
    d['e1rm'] = d.apply(session_e1rm, axis=1)
    d['signal'] = d['e1rm'].where(d['e1rm'].notna(), d['value'].astype(float))

    rows = []
    for ex, g in d.groupby('exercise'):
        per_sess = (g.groupby(['date', 'session_id'])
                     .agg(signal=('signal', 'max'), value=('value', 'max'),
                          e1rm=('e1rm', 'max'))
                     .reset_index()
                     .sort_values(['date', 'session_id']))
        best, pr_idx = None, 0
        for i, sig in enumerate(per_sess['signal']):
            if best is None or sig > best + 1e-9:
                best, pr_idx = sig, i
        has_e1rm = per_sess['e1rm'].notna().any()
        rows.append({
            'exercise':  ex,
            'type':      g['type'].iloc[-1],
            'sessions':  len(per_sess),
            'max_load':  float(per_sess['value'].max()),
            'best_e1rm': float(per_sess['e1rm'].max()) if has_e1rm else None,
            'pr_date':   per_sess['date'].iloc[pr_idx],
            'last_date': per_sess['date'].iloc[-1],
            'since_pr':  len(per_sess) - 1 - pr_idx,
        })
    return pd.DataFrame(rows, columns=cols)


# ══════════════════════════════════════════════════════════════════════════════
# v3 additions — tonnage, session table, PRs, sports, training load,
# consistency and dashboard helpers. They reuse row_rtv / muscle_split /
# session_e1rm and never re-derive RTV.
# ══════════════════════════════════════════════════════════════════════════════

WEEKDAYS_IT = ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']

ACWR_LABELS_IT = {
    'insufficient': 'Dati insufficienti',
    'low':          'Carico in calo',
    'optimal':      'Zona ottimale',
    'high':         'Carico alto',
    'very_high':    'Rischio sovraccarico',
}

_STRENGTH_TYPES = ('weighted', 'weighted_bw')


def _today(today=None) -> pd.Timestamp:
    """Normalised 'today' (overridable for tests and what-if views)."""
    return (pd.Timestamp(today) if today is not None else pd.Timestamp.today()).normalize()


def _monday(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts).normalize()
    return ts - pd.Timedelta(days=ts.weekday())


def _is_empty(df) -> bool:
    return df is None or len(df) == 0


def _truthy(v) -> bool:
    """bool() that treats None / NaN as False (NaN is truthy)."""
    if v is None:
        return False
    try:
        if pd.isna(v):
            return False
    except (TypeError, ValueError):
        pass
    return bool(v)


def _skipped_mask(df: pd.DataFrame) -> pd.Series:
    """Boolean skipped mask (missing / NaN count as not skipped)."""
    if 'skipped' not in df.columns:
        return pd.Series(False, index=df.index)
    return df['skipped'].map(_truthy).astype(bool)


def _ensure_bw(df: pd.DataFrame) -> pd.DataFrame:
    """Add the 'bodyweight' column when the caller passed a non-enriched frame."""
    if _is_empty(df) or 'bodyweight' in df.columns:
        return df
    return enrich_with_bodyweight(df)


def _num(v):
    """float, or None for missing / NaN / non-numeric values."""
    if v is None:
        return None
    try:
        f = float(v)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(f) else f


def _fmt_dec(v: float, decimals: int = 1) -> str:
    """Italian decimal comma with fixed decimals: 27.43 → '27,4'."""
    return f"{float(v):.{decimals}f}".replace('.', ',')


def _fmt_duration(minutes: float) -> str:
    """'45 min', '1 h 05 min'."""
    m = int(round(float(minutes)))
    if m < 60:
        return f"{m} min"
    return f"{m // 60} h {m % 60:02d} min"


# ── Tonnage ──────────────────────────────────────────────────────────────────

def entry_volume_kg(row) -> float:
    """
    Tonnage (kg × reps) of one session row.

    weighted:    external load. weighted_bw: share of bodyweight moved + added load
    (0 without a valid bodyweight). bodyweight / timed / excluded / skipped rows: 0.
    Special final sets mirror compute_rtv: amrap (sets-1)×reps + reps_actual,
    drop_inverse (sets-1)×reps + value2 × (reps_actual or reps) **plus the drop
    set** (value_drop × reps_drop: real work, even if RTV ignores it),
    fixed_plus (sets-1)×reps + value2 × reps.
    """
    if _truthy(row.get('skipped', False)):
        return 0.0
    ex_type = row.get('type')
    if ex_type not in _STRENGTH_TYPES:
        return 0.0
    offset = 0.0
    if ex_type == 'weighted_bw':
        offset = _moved_bodyweight(row)
        if offset <= 0:
            return 0.0

    def load(v) -> float:
        return max(0.0, float(v) + offset)

    value    = float(_clean(row, 'value', 0.0))
    sets     = int(_clean(row, 'sets', 1))
    reps     = int(_clean(row, 'reps', 10))
    set_type = str(_clean(row, 'set_type', 'standard'))
    v2 = _clean(row, 'value2')
    ra = _clean(row, 'reps_actual')
    vd = _clean(row, 'value_drop')
    rd = _clean(row, 'reps_drop')
    base_sets = max(sets - 1, 0)

    if set_type == 'amrap' and ra is not None:
        return load(value) * reps * base_sets + load(value) * int(ra)
    if set_type == 'drop_inverse' and v2 is not None:
        up = int(ra) if ra is not None else reps
        vol = load(value) * reps * base_sets + load(v2) * up
        if vd is not None:
            vol += load(vd) * (int(rd) if rd is not None else reps)
        return vol
    if set_type == 'fixed_plus' and v2 is not None:
        return load(value) * reps * base_sets + load(v2) * reps
    return load(value) * reps * max(sets, 0)


# ── Personal records ─────────────────────────────────────────────────────────

_PR_COLS = ['session_id', 'exercise', 'date', 'signal', 'previous', 'kind', 'is_pr']


def _pr_events(df: pd.DataFrame) -> pd.DataFrame:
    """
    One row per (exercise, session) with the strength signal used by
    exercise_records (best e1RM, falling back to load), the best signal of all
    earlier sessions ('previous', NaN for the first) and whether it is a PR.
    """
    if _is_empty(df):
        return pd.DataFrame(columns=_PR_COLS)
    df = _ensure_bw(df)
    d = df[~_skipped_mask(df) & df['type'].isin(list(_STRENGTH_TYPES))].copy()
    if d.empty:
        return pd.DataFrame(columns=_PR_COLS)
    d['e1rm'] = d.apply(session_e1rm, axis=1)
    d['signal'] = d['e1rm'].where(d['e1rm'].notna(), d['value'].astype(float))

    rows = []
    for ex, g in d.groupby('exercise'):
        per_sess = (g.groupby(['date', 'session_id'])
                     .agg(signal=('signal', 'max'), e1rm=('e1rm', 'max'))
                     .reset_index()
                     .sort_values(['date', 'session_id']))
        best = None
        for _, r in per_sess.iterrows():
            sig = r['signal']
            is_pr = best is not None and sig > best + 1e-9
            rows.append({
                'session_id': r['session_id'],
                'exercise':   ex,
                'date':       r['date'],
                'signal':     _num(sig) if _num(sig) is not None else float('nan'),
                'previous':   _num(best) if _num(best) is not None else float('nan'),
                'kind':       'e1rm' if _num(r['e1rm']) is not None else 'load',
                'is_pr':      bool(is_pr),
            })
            if best is None or sig > best + 1e-9:
                best = sig
    return pd.DataFrame(rows, columns=_PR_COLS)


def pr_flags(df: pd.DataFrame) -> pd.Series:
    """
    Bool Series indexed by (session_id, exercise): True when that entry beat the
    best signal of every earlier session of the exercise (same signal as
    exercise_records). The first-ever entry of an exercise is never a PR.
    Only weighted / weighted_bw, non-skipped rows appear in the index.
    """
    ev = _pr_events(df)
    if ev.empty:
        return pd.Series(dtype=bool, index=pd.MultiIndex.from_arrays(
            [[], []], names=['session_id', 'exercise']), name='is_pr')
    return ev.set_index(['session_id', 'exercise'])['is_pr'].astype(bool)


def new_prs_for_session(df: pd.DataFrame, session_id) -> list[dict]:
    """
    PRs set in one session: [{exercise, kind ('e1rm'|'load'), value, previous}],
    value/previous in kg (e1RM or load, depending on kind).
    """
    ev = _pr_events(df)
    if ev.empty:
        return []
    hit = ev[(ev['session_id'].astype('int64') == int(session_id)) & ev['is_pr']]
    return [{'exercise': r['exercise'], 'kind': r['kind'],
             'value': float(r['signal']), 'previous': float(r['previous'])}
            for _, r in hit.iterrows()]


# ── Per-session table ────────────────────────────────────────────────────────

SESSION_TABLE_COLS = ['session_id', 'date', 'day_id', 'day_name', 'note',
                      'duration_min', 'rpe', 'n_exercises', 'n_skipped',
                      'rtv', 'volume_kg', 'srpe', 'n_prs']


def session_table(df: pd.DataFrame) -> pd.DataFrame:
    """
    One row per session, oldest first: session_id, date, day_id, day_name, note,
    duration_min, rpe, n_exercises (logged, not skipped, not warm-up),
    n_skipped, rtv, volume_kg, srpe (duration × RPE, NaN when unknown), n_prs.
    Adds bodyweight itself when the frame is not enriched.
    """
    if _is_empty(df):
        return pd.DataFrame(columns=SESSION_TABLE_COLS)
    df = _ensure_bw(df)
    d = df.copy()
    skipped = _skipped_mask(d)
    d['_skipped'] = skipped
    d['_counted'] = (~skipped) & (d['type'] != 'excluded')
    d['_rtv'] = [0.0 if s else row_rtv(r) for (_, r), s in zip(d.iterrows(), skipped)]
    d['_vol'] = [entry_volume_kg(r) for _, r in d.iterrows()]
    for c in ('duration_min', 'rpe'):
        if c not in d.columns:
            d[c] = float('nan')
        d[c] = pd.to_numeric(d[c], errors='coerce').astype('float64')
    if 'note' not in d.columns:
        d['note'] = ''

    out = (d.groupby('session_id', sort=False)
            .agg(date=('date', 'first'), day_id=('day_id', 'first'),
                 day_name=('day_name', 'first'), note=('note', 'first'),
                 duration_min=('duration_min', 'first'), rpe=('rpe', 'first'),
                 n_exercises=('_counted', 'sum'), n_skipped=('_skipped', 'sum'),
                 rtv=('_rtv', 'sum'), volume_kg=('_vol', 'sum'))
            .reset_index())
    out['note'] = out['note'].map(lambda v: '' if not _truthy(v) and not isinstance(v, str)
                                  else str(v))
    out['srpe'] = (out['duration_min'] * out['rpe']).astype('float64')
    prs = pr_flags(df)
    if len(prs):
        n_prs = prs.groupby(level=0).sum()
        out['n_prs'] = out['session_id'].map(n_prs).fillna(0).astype(int)
    else:
        out['n_prs'] = 0
    out['n_exercises'] = out['n_exercises'].astype(int)
    out['n_skipped'] = out['n_skipped'].astype(int)
    out = out.sort_values(['date', 'session_id']).reset_index(drop=True)
    return out[SESSION_TABLE_COLS]


def session_muscle_split(df_session: pd.DataFrame) -> dict:
    """{muscle: RTV} for the rows of one session (every MUSCLES key present)."""
    out = {m: 0.0 for m in MUSCLES}
    if _is_empty(df_session):
        return out
    d = _ensure_bw(df_session)
    d = d[~_skipped_mask(d) & (d['type'] != 'excluded')]
    for _, row in d.iterrows():
        for m, v in muscle_split(row['exercise'], row_rtv(row)).items():
            out[m] += v
    return out


# ── Sports / activities ──────────────────────────────────────────────────────

_PACE_MIN_DISTANCE_KM = {'min_km': 1.0, 'min_100m': 0.1, 'min_500m': 0.5, 'kmh': 1.0}


def _acts_frame(acts) -> pd.DataFrame:
    """Activities frame with every ACTIVITY_COLS column (None → empty frame)."""
    from data_manager import ACTIVITY_COLS
    if acts is None:
        return pd.DataFrame(columns=ACTIVITY_COLS)
    a = acts.copy()
    for c in ACTIVITY_COLS:
        if c not in a.columns:
            a[c] = None
    for c in ('duration_min', 'distance_km', 'elevation_m', 'rpe'):
        a[c] = pd.to_numeric(a[c], errors='coerce').astype('float64')
    if len(a):
        a['date'] = pd.to_datetime(a['date']).dt.strftime('%Y-%m-%d')
        a['start_time'] = a['start_time'].map(lambda v: str(v) if _truthy(v) else '')
        a['sport'] = a['sport'].map(lambda v: str(v) if _truthy(v) else 'altro')
    return a


def _pace_kind(sport_id: str):
    from config import SPORTS, get_sport
    for s in SPORTS:
        if s['id'] == sport_id:
            return s['pace']
    return get_sport(sport_id).get('pace')


def activity_load(row) -> float | None:
    """Session-RPE training load (Foster): duration_min × RPE; None when either is missing."""
    dur = _num(row.get('duration_min'))
    rpe = _num(row.get('rpe'))
    if dur is None or rpe is None or dur <= 0 or rpe <= 0:
        return None
    return dur * rpe


def pace_value(sport_id: str, duration_min, distance_km):
    """
    (kind, value) for a sport's pace: seconds per km / 100 m / 500 m, or km/h.
    (kind, None) when it cannot be computed; kind is None for time-only sports.
    """
    kind = _pace_kind(sport_id)
    dur, dist = _num(duration_min), _num(distance_km)
    if kind is None or not dur or not dist or dur <= 0 or dist <= 0:
        return kind, None
    if kind == 'kmh':
        return kind, dist / (dur / 60.0)
    unit_km = {'min_km': 1.0, 'min_100m': 0.1, 'min_500m': 0.5}[kind]
    return kind, dur * 60.0 / (dist / unit_km)


def _pace_str(kind: str, value: float) -> str:
    if kind == 'kmh':
        return f"{_fmt_dec(value, 1)} km/h"
    m, s = divmod(int(round(value)), 60)
    unit = {'min_km': '/km', 'min_100m': '/100m', 'min_500m': '/500m'}[kind]
    return f"{m}:{s:02d} {unit}"


def pace_text(sport_id: str, duration_min, distance_km) -> str | None:
    """Italian pace string for the sport ('5:12 /km', '1:55 /100m', '27,4 km/h') or None."""
    kind, value = pace_value(sport_id, duration_min, distance_km)
    if value is None:
        return None
    return _pace_str(kind, value)


def _week_index(n_weeks: int, today=None) -> pd.DatetimeIndex:
    mon = _monday(_today(today))
    return pd.DatetimeIndex([mon - pd.Timedelta(weeks=i) for i in range(n_weeks - 1, -1, -1)])


def _sport_order(ids) -> list:
    """Sport ids in catalog order, unknown ones after (alphabetical)."""
    from config import SPORTS
    order = [s['id'] for s in SPORTS]
    ids = list(dict.fromkeys(ids))
    known = [i for i in order if i in ids]
    return known + sorted(i for i in ids if i not in order)


def sports_weekly(acts, n_weeks: int = 12, today=None) -> pd.DataFrame:
    """
    Minutes per sport for each of the last n_weeks Monday-based weeks (current
    week included, partial). Index: week start; one column per sport present
    in the window (catalog order); no columns when there is nothing to show.
    """
    weeks = _week_index(n_weeks, today)
    a = _acts_frame(acts)
    if a.empty:
        return pd.DataFrame(index=weeks)
    dates = pd.to_datetime(a['date'])
    a = a.assign(_wk=dates - pd.to_timedelta(dates.dt.weekday, unit='D'),
                 _min=a['duration_min'].fillna(0.0))
    a = a[a['_wk'].isin(weeks)]
    if a.empty:
        return pd.DataFrame(index=weeks)
    pt = a.pivot_table(index='_wk', columns='sport', values='_min',
                       aggfunc='sum', fill_value=0.0)
    pt = pt.reindex(index=weeks, fill_value=0.0)
    pt = pt[_sport_order(pt.columns)]
    pt.columns.name = None
    pt.index.name = None
    return pt.astype(float)


def sport_totals(acts, since=None) -> pd.DataFrame:
    """
    Per-sport totals (optionally only activities on/after `since`), most minutes first.
    Columns: sport, label, icon, n, duration_min, distance_km, elevation_m, load, last_date.
    """
    from config import get_sport, get_sports
    cols = ['sport', 'label', 'icon', 'n', 'duration_min', 'distance_km',
            'elevation_m', 'load', 'last_date']
    a = _acts_frame(acts)
    if not a.empty and since is not None:
        a = a[pd.to_datetime(a['date']) >= pd.Timestamp(since).normalize()]
    if a.empty:
        return pd.DataFrame(columns=cols)
    a = a.assign(_load=[activity_load(r) for _, r in a.iterrows()])
    sports = get_sports()
    rows = []
    for sp, g in a.groupby('sport'):
        info = get_sport(sp, sports)
        rows.append({
            'sport': sp, 'label': info['label'], 'icon': info['icon'], 'n': len(g),
            'duration_min': float(g['duration_min'].fillna(0).sum()),
            'distance_km':  float(g['distance_km'].fillna(0).sum()),
            'elevation_m':  float(g['elevation_m'].fillna(0).sum()),
            'load':         float(pd.to_numeric(g['_load'], errors='coerce').fillna(0).sum()),
            'last_date':    g['date'].max(),
        })
    return (pd.DataFrame(rows, columns=cols)
              .sort_values(['duration_min', 'n'], ascending=False)
              .reset_index(drop=True))


def _best_record(value, text, row) -> dict:
    return {'value': float(value), 'text': text, 'date': row['date'],
            'activity_id': int(row['activity_id'])}


def _pace_candidates(g: pd.DataFrame, kind: str) -> list:
    """[(row, pace_value)] for the activities long enough to count for pace bests."""
    out = []
    for _, r in g.iterrows():
        if (_num(r['distance_km']) or 0.0) < _PACE_MIN_DISTANCE_KM[kind]:
            continue
        _, v = pace_value(r['sport'], r['duration_min'], r['distance_km'])
        if v is not None:
            out.append((r, v))
    return out


def sport_bests(acts) -> dict:
    """
    Personal bests per sport: {sport_id: {key: {value, text, date, activity_id}}}
    with keys 'longest_distance', 'longest_duration', 'most_elevation' and
    'best_pace' (fastest pace / highest speed, only over a minimum distance),
    each present only when the data exists. Texts are Italian ('12,4 km',
    '1 h 05 min', '850 m', '5:12 /km').
    """
    a = _acts_frame(acts)
    out: dict = {}
    if a.empty:
        return out
    for sp, g in a.groupby('sport'):
        rec: dict = {}
        dist = g[g['distance_km'] > 0]
        if not dist.empty:
            r = dist.loc[dist['distance_km'].idxmax()]
            rec['longest_distance'] = _best_record(r['distance_km'],
                                                   f"{_fmt_dec(r['distance_km'], 1)} km", r)
        dur = g[g['duration_min'] > 0]
        if not dur.empty:
            r = dur.loc[dur['duration_min'].idxmax()]
            rec['longest_duration'] = _best_record(r['duration_min'],
                                                   _fmt_duration(r['duration_min']), r)
        ele = g[g['elevation_m'] > 0]
        if not ele.empty:
            r = ele.loc[ele['elevation_m'].idxmax()]
            rec['most_elevation'] = _best_record(r['elevation_m'],
                                                 f"{int(round(r['elevation_m']))} m", r)
        kind = _pace_kind(sp)
        if kind is not None:
            cands = _pace_candidates(g, kind)
            if cands:
                pick = max if kind == 'kmh' else min
                r, v = pick(cands, key=lambda rv: rv[1])
                rec['best_pace'] = _best_record(v, _pace_str(kind, v), r)
        if rec:
            out[sp] = rec
    return out


def is_activity_best(acts, activity_id) -> list[str]:
    """
    Italian labels of the bests this activity set when it was done, i.e. it
    beat every earlier activity of the same sport (the first-ever is not a best):
    'Distanza più lunga', 'Durata più lunga', 'Dislivello maggiore',
    'Passo migliore' (or 'Velocità più alta' for km/h sports).
    """
    a = _acts_frame(acts)
    if a.empty:
        return []
    a = a.sort_values(['date', 'start_time', 'activity_id']).reset_index(drop=True)
    hit = a.index[a['activity_id'].astype('int64') == int(activity_id)]
    if len(hit) == 0:
        return []
    pos = int(hit[0])
    me = a.loc[pos]
    prev = a.iloc[:pos]
    prev = prev[prev['sport'] == me['sport']]
    if prev.empty:
        return []
    labels = []
    for col, label in (('distance_km', 'Distanza più lunga'),
                       ('duration_min', 'Durata più lunga'),
                       ('elevation_m', 'Dislivello maggiore')):
        v = _num(me[col])
        earlier = prev[col].dropna()
        earlier = earlier[earlier > 0]
        if v and v > 0 and not earlier.empty and v > float(earlier.max()) + 1e-9:
            labels.append(label)
    kind, v = pace_value(me['sport'], me['duration_min'], me['distance_km'])
    if v is not None and (_num(me['distance_km']) or 0.0) >= _PACE_MIN_DISTANCE_KM[kind]:
        earlier = [pv for _, pv in _pace_candidates(prev, kind)]
        if earlier:
            if kind == 'kmh' and v > max(earlier) + 1e-9:
                labels.append('Velocità più alta')
            elif kind != 'kmh' and v < min(earlier) - 1e-9:
                labels.append('Passo migliore')
    return labels


# ── Training load (sRPE) and ACWR ────────────────────────────────────────────

def _empty_daily() -> pd.DataFrame:
    return pd.DataFrame({'gym': pd.Series(dtype='float64')},
                        index=pd.DatetimeIndex([], name='date'))


def _gym_session_loads(df) -> pd.DataFrame:
    """[date, load] per gym session with both duration_min and rpe."""
    if _is_empty(df) or 'duration_min' not in df.columns or 'rpe' not in df.columns:
        return pd.DataFrame(columns=['date', 'load'])
    s = df.drop_duplicates(subset='session_id')[['date', 'duration_min', 'rpe']].copy()
    s['load'] = (pd.to_numeric(s['duration_min'], errors='coerce')
                 * pd.to_numeric(s['rpe'], errors='coerce'))
    s = s[s['load'] > 0]
    return s[['date', 'load']]


def daily_load(df_sessions, acts, today=None) -> pd.DataFrame:
    """
    Daily sRPE load (AU), continuous from the first day with a load to today.
    Columns: 'gym' (sessions with duration and RPE) + one per sport (activities
    with duration and RPE). Use .sum(axis=1) for the total. Empty frame if no load.
    """
    end = _today(today)
    parts = []
    g = _gym_session_loads(df_sessions)
    if not g.empty:
        parts.append(g.assign(src='gym'))
    a = _acts_frame(acts)
    if not a.empty:
        a = a.assign(load=[activity_load(r) for _, r in a.iterrows()])
        a['load'] = pd.to_numeric(a['load'], errors='coerce')
        a = a[a['load'] > 0]
        if not a.empty:
            parts.append(a[['date', 'load']].assign(src=a['sport']))
    if not parts:
        return _empty_daily()
    allp = pd.concat(parts, ignore_index=True)
    allp['date'] = pd.to_datetime(allp['date'])
    allp['load'] = allp['load'].astype('float64')
    allp = allp[allp['date'] <= end]
    if allp.empty:
        return _empty_daily()
    pt = allp.pivot_table(index='date', columns='src', values='load',
                          aggfunc='sum', fill_value=0.0)
    idx = pd.date_range(pt.index.min(), end, freq='D', name='date')
    pt = pt.reindex(idx, fill_value=0.0)
    if 'gym' not in pt.columns:
        pt['gym'] = 0.0
    sports = [c for c in pt.columns if c != 'gym']
    pt = pt[['gym'] + _sport_order(sports)]
    pt.columns.name = None
    return pt.astype(float)


def weekly_load(df_sessions, acts, n_weeks: int = 12, today=None) -> pd.DataFrame:
    """
    sRPE load per Monday-based week (last n_weeks, current partial week included).
    Columns: 'gym' + one per sport with load in the window. Sum the columns for totals.
    """
    weeks = _week_index(n_weeks, today)
    daily = daily_load(df_sessions, acts, today=today)
    if daily.empty:
        return pd.DataFrame({'gym': 0.0}, index=weeks)
    wk = daily.index - pd.to_timedelta(daily.index.weekday, unit='D')
    out = daily.groupby(wk).sum().reindex(weeks, fill_value=0.0)
    keep = ['gym'] + [c for c in out.columns if c != 'gym' and out[c].sum() > 0]
    out = out[keep].astype(float)
    out.index.name = None
    return out


def acwr_series(df_sessions, acts, n_days: int | None = None, today=None) -> pd.DataFrame:
    """
    Acute:chronic workload ratio per day (rolling, no future data).
    Columns: load (daily total sRPE), acute (7-day sum), chronic (28-day sum / 4),
    ratio (acute / chronic, NaN when chronic is 0), history_days (days since the
    first load, 1-based). Optionally only the last n_days rows.
    """
    cols = ['load', 'acute', 'chronic', 'ratio', 'history_days']
    daily = daily_load(df_sessions, acts, today=today)
    if daily.empty:
        return pd.DataFrame({c: pd.Series(dtype='float64') for c in cols},
                            index=pd.DatetimeIndex([], name='date'))
    load = daily.sum(axis=1)
    acute = load.rolling(7, min_periods=1).sum()
    chronic = load.rolling(28, min_periods=1).sum() / 4.0
    ratio = (acute / chronic).where(chronic > 0)
    out = pd.DataFrame({'load': load, 'acute': acute, 'chronic': chronic, 'ratio': ratio,
                        'history_days': range(1, len(load) + 1)}, index=daily.index)
    if n_days:
        out = out.iloc[-int(n_days):]
    return out


def acwr_status(ratio, history_days: int | None = None) -> str:
    """'insufficient' | 'low' (<0.8) | 'optimal' (0.8–1.3) | 'high' (1.3–1.5) | 'very_high' (>1.5).
    Also 'insufficient' when fewer than 28 days of load history are available."""
    r = _num(ratio)
    if r is None or (history_days is not None and history_days < 28):
        return 'insufficient'
    if r < 0.8:
        return 'low'
    if r <= 1.3:
        return 'optimal'
    if r <= 1.5:
        return 'high'
    return 'very_high'


def current_acwr(df_sessions, acts, today=None) -> dict:
    """Today's {acute, chronic, ratio, history_days, status, label} (label in Italian)."""
    s = acwr_series(df_sessions, acts, today=today)
    if s.empty:
        return {'acute': 0.0, 'chronic': 0.0, 'ratio': None, 'history_days': 0,
                'status': 'insufficient', 'label': ACWR_LABELS_IT['insufficient']}
    last = s.iloc[-1]
    ratio = _num(last['ratio'])
    status = acwr_status(ratio, int(last['history_days']))
    return {'acute': float(last['acute']), 'chronic': float(last['chronic']),
            'ratio': ratio, 'history_days': int(last['history_days']),
            'status': status, 'label': ACWR_LABELS_IT[status]}


# ── Consistency (gym sessions + activities) ──────────────────────────────────

def active_days(df, acts) -> pd.DataFrame:
    """
    Days with training, oldest first. Index: 'YYYY-MM-DD'; columns 'gym'
    (distinct sessions) and 'sport' (activities). Days without training are absent.
    """
    gym = (df.groupby('date')['session_id'].nunique()
           if not _is_empty(df) else pd.Series(dtype='int64'))
    a = _acts_frame(acts)
    sport = a.groupby('date')['activity_id'].count() if not a.empty else pd.Series(dtype='int64')
    out = pd.DataFrame({'gym': gym, 'sport': sport}).fillna(0).astype(int)
    out.index = out.index.astype(str)
    out.index.name = 'date'
    return out.sort_index()


def _weekly_units(df, acts, today=None) -> pd.DataFrame:
    """gym / sport / total per Monday week, continuous from the first active week to today."""
    t = _today(today)
    end = _monday(t)
    ad = active_days(df, acts)
    if not ad.empty:
        ad = ad[pd.to_datetime(ad.index) <= t]
    if ad.empty:
        return pd.DataFrame({'gym': [0], 'sport': [0], 'total': [0]},
                            index=pd.DatetimeIndex([end]))
    dates = pd.to_datetime(ad.index)
    wk = dates - pd.to_timedelta(dates.weekday, unit='D')
    w = ad.groupby(wk).sum()
    idx = pd.date_range(min(w.index.min(), end), end, freq='7D')
    w = w.reindex(idx, fill_value=0)
    w['total'] = w['gym'] + w['sport']
    return w.astype(int)


def weekly_streak(df, acts, today=None) -> tuple[int, int]:
    """
    (current, best) streak of consecutive Monday weeks with at least one gym
    session or activity. The current week may still be empty: then counting
    starts from last week (same rule as the old Costanza tiles).
    """
    w = _weekly_units(df, acts, today)['total'].tolist()
    seq = w[:-1] if w and w[-1] == 0 else w
    current = 0
    for v in reversed(seq):
        if v == 0:
            break
        current += 1
    best = run = 0
    for v in w:
        run = run + 1 if v > 0 else 0
        best = max(best, run)
    return current, best


def consistency_kpis(df, acts, today=None) -> dict:
    """
    Consistency tiles (units = gym sessions + activities):
    last4 (last 4 Monday weeks incl. current), avg12 (per week over 12 weeks),
    streak, best_streak, this_year (since 1 Jan), last_year_same_period (1 Jan →
    same day last year); plus last4_gym / last4_sport / this_year_gym / this_year_sport.
    """
    t = _today(today)
    w = _weekly_units(df, acts, today)
    last4 = w.iloc[-4:]
    last12 = w.iloc[-12:]
    streak, best = weekly_streak(df, acts, today)

    ad = active_days(df, acts)
    y0 = t.replace(month=1, day=1)
    try:
        same_last = t.replace(year=t.year - 1)
    except ValueError:              # 29 Feb
        same_last = t.replace(year=t.year - 1, day=28)
    ly0 = y0.replace(year=y0.year - 1)
    if ad.empty:
        this_year = last_year = ad
    else:
        dates = pd.to_datetime(ad.index)
        this_year = ad[(dates >= y0) & (dates <= t)]
        last_year = ad[(dates >= ly0) & (dates <= same_last)]
    return {
        'last4':                 int(last4['total'].sum()),
        'avg12':                 float(last12['total'].sum()) / 12.0,
        'streak':                int(streak),
        'best_streak':           int(best),
        'this_year':             int(this_year[['gym', 'sport']].to_numpy().sum()),
        'last_year_same_period': int(last_year[['gym', 'sport']].to_numpy().sum()),
        'last4_gym':             int(last4['gym'].sum()),
        'last4_sport':           int(last4['sport'].sum()),
        'this_year_gym':         int(this_year['gym'].sum()),
        'this_year_sport':       int(this_year['sport'].sum()),
    }


def day_calendar(df, acts, n_weeks: int = 26, today=None) -> pd.DataFrame:
    """
    Day grid for the consistency heatmap: one row per day from the Monday
    (n_weeks-1) weeks ago to the Sunday of the current week.
    Columns: date (Timestamp), week_index (0 = oldest), weekday (0 = Mon),
    week_start, gym, sport, future (True after today).
    """
    t = _today(today)
    start = _monday(t) - pd.Timedelta(weeks=n_weeks - 1)
    days = pd.date_range(start, _monday(t) + pd.Timedelta(days=6), freq='D')
    ad = active_days(df, acts)
    keys = days.strftime('%Y-%m-%d')
    zeros = [0] * len(days)
    gym = ad['gym'].reindex(keys, fill_value=0).to_numpy() if not ad.empty else zeros
    sport = ad['sport'].reindex(keys, fill_value=0).to_numpy() if not ad.empty else zeros
    week_idx = [(d - start).days // 7 for d in days]
    return pd.DataFrame({
        'date':       days,
        'week_index': week_idx,
        'weekday':    days.weekday,
        'week_start': [start + pd.Timedelta(weeks=i) for i in week_idx],
        'gym':        gym,
        'sport':      sport,
        'future':     days > t,
    })


def iso_week_counts(df, acts) -> pd.DataFrame:
    """
    Training units per ISO week (only weeks with training), oldest first.
    Columns: iso_year, iso_week, week_start (Monday), gym, sport, total.
    """
    cols = ['iso_year', 'iso_week', 'week_start', 'gym', 'sport', 'total']
    ad = active_days(df, acts)
    if ad.empty:
        return pd.DataFrame(columns=cols)
    dates = pd.to_datetime(ad.index)
    iso = dates.isocalendar()
    d = pd.DataFrame({'iso_year': iso['year'].to_numpy(), 'iso_week': iso['week'].to_numpy(),
                      'gym': ad['gym'].to_numpy(), 'sport': ad['sport'].to_numpy()})
    out = d.groupby(['iso_year', 'iso_week'], as_index=False)[['gym', 'sport']].sum()
    out['week_start'] = [pd.Timestamp.fromisocalendar(int(y), int(w), 1)
                         for y, w in zip(out['iso_year'], out['iso_week'])]
    out['total'] = out['gym'] + out['sport']
    return out[cols].astype({'iso_year': int, 'iso_week': int, 'gym': int,
                             'sport': int, 'total': int})


# ── Dashboard helpers ────────────────────────────────────────────────────────

def week_overview(df, acts, target: int = 4, today=None) -> dict:
    """
    Current Monday-based week for the dashboard:
    {week_start, week_end, days: [7 × {date, label ('Lun'), day_num, gym, sport,
    sports (ids), is_today, is_future}], sessions, activities, done (sessions +
    activities: what the weekly target counts), active_days, gym_minutes
    (sessions with a duration), sport_minutes, minutes, rtv, volume_kg, target,
    remaining, pct (0–1)}.
    """
    t = _today(today)
    start = _monday(t)
    end = start + pd.Timedelta(days=6)
    s_key, e_key = start.strftime('%Y-%m-%d'), end.strftime('%Y-%m-%d')

    dw = df[(df['date'] >= s_key) & (df['date'] <= e_key)] if not _is_empty(df) else None
    a = _acts_frame(acts)
    aw = a[(a['date'] >= s_key) & (a['date'] <= e_key)] if not a.empty else a

    days = []
    for i in range(7):
        d = start + pd.Timedelta(days=i)
        key = d.strftime('%Y-%m-%d')
        n_gym = int(dw[dw['date'] == key]['session_id'].nunique()) if not _is_empty(dw) else 0
        sp = aw[aw['date'] == key]['sport'].tolist() if not aw.empty else []
        days.append({'date': key, 'label': WEEKDAYS_IT[i], 'day_num': int(d.day),
                     'gym': n_gym, 'sport': len(sp), 'sports': sp,
                     'is_today': bool(d == t), 'is_future': bool(d > t)})

    sessions = int(dw['session_id'].nunique()) if not _is_empty(dw) else 0
    activities = int(len(aw))
    gym_min = rtv = vol = 0.0
    if not _is_empty(dw):
        if 'duration_min' in dw.columns:
            gym_min = float(pd.to_numeric(dw.drop_duplicates('session_id')['duration_min'],
                                          errors='coerce').fillna(0).sum())
        st_ = session_table(dw)
        rtv = float(st_['rtv'].sum())
        vol = float(st_['volume_kg'].sum())
    sport_min = float(aw['duration_min'].fillna(0).sum()) if not aw.empty else 0.0
    done = sessions + activities
    target = int(target or 0)
    return {
        'week_start': s_key, 'week_end': e_key, 'days': days,
        'sessions': sessions, 'activities': activities, 'done': done,
        'active_days': sum(1 for d in days if d['gym'] or d['sport']),
        'gym_minutes': gym_min, 'sport_minutes': sport_min, 'minutes': gym_min + sport_min,
        'rtv': rtv, 'volume_kg': vol,
        'target': target, 'remaining': max(0, target - done),
        'pct': min(1.0, done / target) if target > 0 else 0.0,
    }


def _day_label(day: dict) -> str:
    return f"{day.get('code') or 'D' + str(day['id'])} · {day['name']}"


def next_day_suggestion(df, days: list[dict], today=None) -> tuple[dict | None, str]:
    """
    Suggest the next training day by rotation over the visible days (in the
    given order): the day after the most recently logged real day (day 0 /
    unassigned never counts). If that day is not in the list, the visible day
    done least recently (never-done first). Returns (day, reason_it) where day
    is a copy with an extra 'last_done' ('YYYY-MM-DD' or None); (None, reason)
    when there are no visible days.
    """
    days = [d for d in (days or []) if not d.get('hidden')]
    if not days:
        return None, "Nessun giorno visibile nella scheda: aggiungine uno dal Profilo."

    last_done: dict = {}
    last_id = None
    last_date = None
    if not _is_empty(df):
        s = df.drop_duplicates('session_id')[['session_id', 'date', 'day_id']].copy()
        if today is not None:
            s = s[s['date'] <= _today(today).strftime('%Y-%m-%d')]
        s['day_id'] = pd.to_numeric(s['day_id'], errors='coerce')
        s = s[s['day_id'].notna() & (s['day_id'] != 0)]
        if not s.empty:
            s = s.sort_values(['date', 'session_id'])
            last_done = {int(k): v for k, v in s.groupby('day_id')['date'].max().items()}
            last_id, last_date = int(s.iloc[-1]['day_id']), s.iloc[-1]['date']

    def _fmt(d: str) -> str:
        return pd.Timestamp(d).strftime('%d/%m')

    ids = [int(d['id']) for d in days]
    prev = None
    if last_id is None:
        sugg = days[0]
        reason = f"Inizia da {_day_label(sugg)}: è il primo giorno della tua scheda."
    elif last_id in ids:
        prev = days[ids.index(last_id)]
        sugg = days[(ids.index(last_id) + 1) % len(days)]
        reason = (f"L'ultima volta ({_fmt(last_date)}) hai fatto {_day_label(prev)}: "
                  f"ora tocca a {_day_label(sugg)}.")
    else:
        never = [d for d in days if int(d['id']) not in last_done]
        if never:
            sugg = never[0]
            reason = f"Non hai ancora mai fatto {_day_label(sugg)}: è il suo turno."
        else:
            sugg = min(days, key=lambda d: last_done[int(d['id'])])
            reason = f"{_day_label(sugg)} è il giorno che non fai da più tempo."
    out = dict(sugg)
    out['last_done'] = last_done.get(int(sugg['id']))
    if out['last_done'] and sugg is not prev:
        reason += f" L'ultima volta l'hai fatto il {_fmt(out['last_done'])}."
    return out, reason


def muscle_week_vs_reference(df, today=None) -> list[dict]:
    """
    RTV per muscle over the last 7 days (today included) vs the weekly
    reference athlete: [{muscle, value, reference, pct}] in MUSCLES order;
    pct (value / reference) is None when the muscle has no reference volume.
    """
    t = _today(today)
    ref = get_reference_rtv_weekly()
    values = {m: 0.0 for m in MUSCLES}
    if not _is_empty(df):
        start = (t - pd.Timedelta(days=6)).strftime('%Y-%m-%d')
        end = t.strftime('%Y-%m-%d')
        d = df[(df['date'] >= start) & (df['date'] <= end)]
        if not d.empty:
            values = compute_muscle_scores(_ensure_bw(d), 'rtv', period_weeks=1.0)
    out = []
    for m in MUSCLES:
        r = float(ref.get(m, 0.0) or 0.0)
        v = float(values.get(m, 0.0))
        out.append({'muscle': m, 'value': v, 'reference': r,
                    'pct': (v / r) if r > 0 else None})
    return out


# ── today helpers ──

def recent_prs(df, days: int = 30, today=None) -> list[dict]:
    """
    Personal records set in the last `days` days (today included), newest first:
    [{exercise, date, session_id, kind ('e1rm'|'load'), value, previous}] in kg.
    Same strength signal as exercise_records / pr_flags (the first-ever entry of
    an exercise is never a PR). One item per (session, exercise).
    """
    ev = _pr_events(df)
    if ev.empty:
        return []
    t = _today(today)
    start = (t - pd.Timedelta(days=max(int(days), 1) - 1)).strftime('%Y-%m-%d')
    end = t.strftime('%Y-%m-%d')
    hit = ev[ev['is_pr'] & (ev['date'] >= start) & (ev['date'] <= end)]
    hit = hit.sort_values(['date', 'session_id'], ascending=False)
    return [{'exercise': r['exercise'], 'date': r['date'],
             'session_id': int(r['session_id']), 'kind': r['kind'],
             'value': float(r['signal']), 'previous': float(r['previous'])}
            for _, r in hit.iterrows()]
