import math

import pandas as pd
import pytest

from conftest import DEMO_END

NAN = float('nan')


def _row(**kw):
    base = dict(session_id=1, date='2026-06-01', day_id=1, day_name='X', exercise='Pec fly',
                variant='', type='weighted', sets=4, reps=10, value=40.0, value2=None,
                set_type='standard', reps_actual=None, value_drop=None, reps_drop=None,
                skipped=False, note='', bodyweight=80.0)
    base.update(kw)
    return pd.Series(base)


def _acts(rows):
    import data_manager as dm
    df = pd.DataFrame(rows)
    for c in dm.ACTIVITY_COLS:
        if c not in df.columns:
            df[c] = None
    return df[dm.ACTIVITY_COLS]


# ── tonnage ──────────────────────────────────────────────────────────────────

def test_entry_volume_kg(data_dir):
    from metrics import entry_volume_kg as V
    assert V(_row()) == 40 * 10 * 4
    assert V(_row(set_type='amrap', reps_actual=13)) == 40 * 10 * 3 + 40 * 13
    assert V(_row(set_type='amrap', reps_actual=NAN)) == 40 * 10 * 4
    assert V(_row(set_type='drop_inverse', value2=45.0, reps_actual=6, value_drop=30.0,
                  reps_drop=9)) == 40 * 10 * 3 + 45 * 6 + 30 * 9
    assert V(_row(set_type='fixed_plus', value2=50.0)) == 40 * 10 * 3 + 50 * 10
    assert V(_row(type='weighted_bw', value=-10.0, sets=3, reps=8)) == 70 * 8 * 3
    assert V(_row(type='weighted_bw', value=5.0, sets=3, reps=8, bodyweight=NAN)) == 0.0
    assert V(_row(type='timed', value=60.0)) == 0.0
    assert V(_row(type='bodyweight', value=0.0)) == 0.0
    assert V(_row(skipped=True)) == 0.0


# ── sessions / PRs on demo data ──────────────────────────────────────────────

def test_session_table(demo_df):
    import metrics as M
    st = M.session_table(demo_df)
    assert list(st.columns) == M.SESSION_TABLE_COLS
    assert len(st) == demo_df['session_id'].nunique()
    assert st['date'].is_monotonic_increasing
    with_effort = st.dropna(subset=['duration_min', 'rpe'])
    assert len(with_effort) > 0 and st['duration_min'].isna().sum() > 0   # only recent ones
    assert (with_effort['srpe'] == with_effort['duration_min'] * with_effort['rpe']).all()
    assert st['srpe'].isna().sum() == st['duration_min'].isna().sum()
    assert st['n_prs'].sum() == int(M.pr_flags(demo_df).sum())
    assert st['n_skipped'].sum() == int(demo_df['skipped'].sum())
    # rtv column is the sum of row_rtv over non-skipped rows
    sid = st['session_id'].iloc[-1]
    rows = demo_df[(demo_df['session_id'] == sid) & ~demo_df['skipped']]
    assert st['rtv'].iloc[-1] == pytest.approx(sum(M.row_rtv(r) for _, r in rows.iterrows()))
    # demo muscle weights sum to 1 → the split adds up to the session RTV
    split = M.session_muscle_split(demo_df[demo_df['session_id'] == sid])
    assert set(split) == set(M.MUSCLES)
    assert sum(split.values()) == pytest.approx(st['rtv'].iloc[-1])


def test_pr_flags_consistent_with_records(demo_df):
    import metrics as M
    flags = M.pr_flags(demo_df)
    rec = M.exercise_records(demo_df).set_index('exercise')
    ev = M._pr_events(demo_df)
    for ex, g in ev.groupby('exercise'):
        g = g.sort_values(['date', 'session_id'])
        assert not bool(g['is_pr'].iloc[0])                           # first entry never a PR
        last_pr = g[g['is_pr']]
        expected = last_pr['date'].iloc[-1] if len(last_pr) else g['date'].iloc[0]
        assert rec.loc[ex, 'pr_date'] == expected
        assert flags.loc[(g['session_id'].iloc[0], ex)] == False  # noqa: E712
    sid = M.session_table(demo_df).query('n_prs > 0')['session_id'].iloc[-1]
    prs = M.new_prs_for_session(demo_df, sid)
    assert prs and all(p['value'] > p['previous'] for p in prs)
    assert all(p['kind'] in ('e1rm', 'load') for p in prs)


# ── activities ───────────────────────────────────────────────────────────────

def test_pace_text():
    from metrics import pace_text
    assert pace_text('corsa', 26, 5) == '5:12 /km'
    assert pace_text('nuoto', 23, 1.2) == '1:55 /100m'
    assert pace_text('ciclismo', 120, 54.8) == '27,4 km/h'
    assert pace_text('vogatore', 8, 2) == '2:00 /500m'
    assert pace_text('padel', 90, None) is None
    assert pace_text('corsa', 30, 0) is None
    assert pace_text('corsa', NAN, 5) is None


def test_sport_bests_and_activity_best():
    import metrics as M
    acts = _acts([
        dict(activity_id=1, date='2026-03-01', start_time='09:00', sport='corsa',
             duration_min=30, distance_km=5, rpe=6),
        dict(activity_id=2, date='2026-03-08', start_time='09:00', sport='corsa',
             duration_min=55, distance_km=10, elevation_m=80, rpe=7),
        dict(activity_id=3, date='2026-03-15', start_time='09:00', sport='corsa',
             duration_min=24, distance_km=5, rpe=8),
        dict(activity_id=4, date='2026-03-16', start_time='20:00', sport='padel',
             duration_min=90, rpe=7),
        dict(activity_id=5, date='2026-03-20', start_time='07:00', sport='corsa',
             duration_min=3, distance_km=0.8, rpe=9),            # too short for a pace best
    ])
    b = M.sport_bests(acts)
    assert b['corsa']['longest_distance']['activity_id'] == 2
    assert b['corsa']['longest_distance']['text'] == '10,0 km'
    assert b['corsa']['best_pace']['activity_id'] == 3
    assert b['corsa']['best_pace']['text'] == '4:48 /km'
    assert b['padel'] == {'longest_duration': {'value': 90.0, 'text': '1 h 30 min',
                                               'date': '2026-03-16', 'activity_id': 4}}
    assert M.is_activity_best(acts, 1) == []                          # first ever
    assert M.is_activity_best(acts, 2) == ['Distanza più lunga', 'Durata più lunga',
                                           'Passo migliore']
    assert M.is_activity_best(acts, 3) == ['Passo migliore']
    assert M.is_activity_best(acts, 5) == []
    assert M.is_activity_best(acts, 999) == []

    tot = M.sport_totals(acts)
    assert tot.iloc[0]['sport'] == 'corsa' and tot.iloc[0]['n'] == 4
    assert tot.set_index('sport').loc['padel', 'load'] == 630
    assert M.sport_totals(acts, since='2026-03-15')['n'].sum() == 3
    wk = M.sports_weekly(acts, n_weeks=4, today='2026-03-22')
    assert list(wk.columns) == ['corsa', 'padel'] and len(wk) == 4
    assert wk.loc[pd.Timestamp('2026-03-16'), 'corsa'] == 3
    assert M.activity_load(acts.iloc[0]) == 180
    no_rpe = acts.iloc[0].copy()
    no_rpe['rpe'] = NAN
    assert M.activity_load(no_rpe) is None


# ── training load ────────────────────────────────────────────────────────────

def test_load_and_acwr():
    import metrics as M
    days = pd.date_range('2026-01-01', '2026-02-09', freq='D')
    acts = _acts([dict(activity_id=i, date=d.strftime('%Y-%m-%d'), sport='corsa',
                       duration_min=60, rpe=5) for i, d in enumerate(days)])
    gym = pd.DataFrame({'session_id': [10, 10, 11], 'date': ['2026-02-02'] * 2 + ['2026-02-03'],
                        'duration_min': [50, 50, NAN], 'rpe': [8, 8, 7]})
    daily = M.daily_load(gym, acts, today='2026-02-09')
    assert list(daily.columns) == ['gym', 'corsa']
    assert daily.loc['2026-02-02', 'gym'] == 400 and daily.loc['2026-02-03', 'gym'] == 0
    assert daily['corsa'].eq(300).all()
    s = M.acwr_series(None, acts, today='2026-02-09')
    assert s['ratio'].iloc[-1] == pytest.approx(1.0)
    assert s['history_days'].iloc[-1] == 40
    cur = M.current_acwr(None, acts, today='2026-02-09')
    assert cur['status'] == 'optimal' and cur['label'] == M.ACWR_LABELS_IT['optimal']
    assert M.current_acwr(None, acts, today='2026-01-10')['status'] == 'insufficient'
    wl = M.weekly_load(gym, acts, n_weeks=2, today='2026-02-09')
    assert list(wl.columns) == ['gym', 'corsa']
    assert wl.iloc[0]['gym'] == 400 and wl.iloc[0]['corsa'] == 2100 and wl.iloc[1]['corsa'] == 300
    assert M.acwr_status(None) == 'insufficient'
    assert M.acwr_status(NAN) == 'insufficient'
    assert M.acwr_status(0.7) == 'low'
    assert M.acwr_status(0.8) == 'optimal' and M.acwr_status(1.3) == 'optimal'
    assert M.acwr_status(1.4) == 'high' and M.acwr_status(1.6) == 'very_high'
    assert M.acwr_status(1.0, history_days=10) == 'insufficient'


# ── consistency / dashboard ──────────────────────────────────────────────────

def _gym(dates, day_ids=None):
    rows = []
    for i, d in enumerate(dates):
        rows.append({'session_id': 1000 + i, 'date': d, 'day_id': (day_ids or [1] * len(dates))[i],
                     'day_name': 'X', 'exercise': 'Pec fly', 'type': 'weighted', 'sets': 3,
                     'reps': 10, 'value': 20.0, 'skipped': False, 'note': '',
                     'duration_min': 60.0, 'rpe': 7.0, 'bodyweight': 75.0})
    return pd.DataFrame(rows)


def test_streak_and_kpis():
    import metrics as M
    today = '2026-03-25'                                      # Wednesday
    # five weeks in a row in Jan, gap, then the last three weeks (not this one)
    dates = ['2026-01-05', '2026-01-12', '2026-01-19', '2026-01-26', '2026-02-02',
             '2026-03-02', '2026-03-09', '2026-03-16', '2026-03-17']
    df = _gym(dates)
    acts = _acts([dict(activity_id=1, date='2025-03-10', sport='corsa', duration_min=30)])
    assert M.weekly_streak(df, acts, today=today) == (3, 5)
    df2 = pd.concat([df, _gym(['2026-03-23'])], ignore_index=True)
    assert M.weekly_streak(df2, acts, today=today) == (4, 5)
    k = M.consistency_kpis(df, acts, today=today)
    assert k['last4'] == 4 and k['streak'] == 3 and k['best_streak'] == 5
    assert k['avg12'] == pytest.approx(9 / 12)
    assert k['this_year'] == 9 and k['last_year_same_period'] == 1
    ad = M.active_days(df, acts)
    assert ad.loc['2025-03-10'].tolist() == [0, 1] and ad.loc['2026-03-16'].tolist() == [1, 0]
    cal = M.day_calendar(df, acts, n_weeks=4, today=today)
    assert len(cal) == 28 and cal['future'].sum() == 4
    assert cal[cal['date'] == '2026-03-16']['gym'].iloc[0] == 1
    iso = M.iso_week_counts(df, acts)
    assert iso['total'].sum() == 10 and iso.iloc[0]['iso_year'] == 2025


def test_week_overview():
    import metrics as M
    df = _gym(['2026-03-23', '2026-03-25', '2026-03-16'])
    acts = _acts([dict(activity_id=1, date='2026-03-24', sport='corsa', duration_min=40, rpe=6)])
    wo = M.week_overview(df, acts, target=4, today='2026-03-25')
    assert wo['week_start'] == '2026-03-23' and wo['week_end'] == '2026-03-29'
    assert wo['sessions'] == 2 and wo['activities'] == 1 and wo['done'] == 3
    assert wo['remaining'] == 1 and wo['pct'] == pytest.approx(0.75)
    assert wo['gym_minutes'] == 120 and wo['sport_minutes'] == 40 and wo['minutes'] == 160
    assert [d['label'] for d in wo['days']] == ['Lun', 'Mar', 'Mer', 'Gio', 'Ven', 'Sab', 'Dom']
    assert wo['days'][1]['sports'] == ['corsa'] and wo['days'][2]['is_today']
    assert wo['days'][3]['is_future'] and wo['active_days'] == 3
    assert wo['rtv'] > 0 and wo['volume_kg'] == 2 * 20 * 10 * 3


def test_next_day_suggestion(data_dir):
    import metrics as M
    import library as L
    days = L.get_effective_days()
    day, why = M.next_day_suggestion(_gym(['2026-03-02', '2026-03-04'], [1, 2]), days)
    assert day['code'] == 'D3' and day['last_done'] is None and 'D2' in why
    day, _ = M.next_day_suggestion(_gym(['2026-03-02', '2026-03-09'], [4, 1]), days)
    assert day['code'] == 'D2'
    day, _ = M.next_day_suggestion(_gym(['2026-03-02', '2026-03-03'], [4, 0]), days)
    assert day['code'] == 'D1'                                 # day 0 never counts
    L.update_day(2, hidden=True)
    vis = L.get_effective_days()
    day, _ = M.next_day_suggestion(_gym(['2026-03-02', '2026-03-03'], [3, 1]), vis)
    assert day['code'] == 'D3' and day['last_done'] == '2026-03-02'
    day, _ = M.next_day_suggestion(_gym(['2026-03-02'], [2]), vis)
    assert day['code'] == 'D1'                                 # last day hidden → never done first
    day, why = M.next_day_suggestion(None, vis)
    assert day['code'] == 'D1' and 'Inizia' in why
    assert M.next_day_suggestion(None, [])[0] is None


def test_muscle_week_vs_reference(demo_df):
    import metrics as M
    out = M.muscle_week_vs_reference(demo_df, today=DEMO_END)
    assert [r['muscle'] for r in out] == M.MUSCLES
    assert all(r['reference'] > 0 and r['pct'] == pytest.approx(r['value'] / r['reference'])
               for r in out)
    assert sum(r['value'] for r in out) > 0


def test_demo_dashboard_numbers(demo_dir, demo_df):
    import data_manager as dm
    import metrics as M
    acts = dm.load_activities()
    k = M.consistency_kpis(demo_df, acts, today=DEMO_END)
    assert k['streak'] >= 10 and k['last4'] >= 10
    cur = M.current_acwr(demo_df, acts, today=DEMO_END)
    assert cur['status'] != 'insufficient' and cur['ratio'] > 0
    assert set(M.sport_bests(acts)) >= {'corsa', 'padel'}


# ── robustness ───────────────────────────────────────────────────────────────

def test_empty_inputs(data_dir):
    import data_manager as dm
    import metrics as M
    E = pd.DataFrame(columns=dm.SESSIONS_COLS)
    EA = dm.load_activities()
    for acts in (None, EA):
        assert M.session_table(E).empty and len(M.pr_flags(E)) == 0
        assert M.new_prs_for_session(E, 1) == []
        assert sum(M.session_muscle_split(E).values()) == 0
        assert M.sports_weekly(acts, 4).shape == (4, 0)
        assert M.sport_totals(acts).empty and M.sport_bests(acts) == {}
        assert M.is_activity_best(acts, 1) == []
        assert M.daily_load(E, acts).empty and M.acwr_series(E, acts).empty
        assert M.weekly_load(E, acts, 3)['gym'].sum() == 0
        assert M.current_acwr(E, acts)['status'] == 'insufficient'
        assert M.active_days(E, acts).empty and M.weekly_streak(E, acts) == (0, 0)
        assert M.consistency_kpis(E, acts)['last4'] == 0
        assert len(M.day_calendar(E, acts, 2)) == 14 and M.iso_week_counts(E, acts).empty
        assert M.week_overview(E, acts, 4)['remaining'] == 4
        assert M.muscle_week_vs_reference(E)[0]['value'] == 0


def test_nan_bodyweight_is_safe(data_dir):
    import metrics as M
    df = _gym(['2026-03-02', '2026-03-04'])
    df.loc[:, 'type'] = 'weighted_bw'
    df['bodyweight'] = NAN
    st = M.session_table(df)
    assert (st['rtv'] == 0).all() and (st['volume_kg'] == 0).all()
    assert M.new_prs_for_session(df, 1001) == []              # load-signal fallback, not a PR
    assert M.session_muscle_split(df)['Petto'] == 0
