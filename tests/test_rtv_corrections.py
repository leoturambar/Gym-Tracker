"""
Hand-computed numbers for the RTV corrections: share of bodyweight moved, sets of
timed holds, muscle weights, reference athlete and weeks per period.
"""
import json

import pandas as pd
import pytest


def _row(**kw):
    base = dict(session_id=1, date='2026-06-01', exercise='Chest press', type='weighted',
                sets=3, reps=10, value=0.0, value2=None, set_type='standard', reps_actual=None,
                value_drop=None, reps_drop=None, skipped=False, bodyweight=80.0)
    base.update(kw)
    return pd.Series(base)


def _library(data_dir, exercises, days=()):
    import config
    hidden = [{'id': i, 'hidden': True} for i in (1, 2, 3, 4)
              if not any(d['id'] == i for d in days)]
    (data_dir / 'exercises.json').write_text(
        json.dumps({'exercises': exercises, 'days': [*days, *hidden]}), encoding='utf-8')
    config.reload_exercises()


# ── share of bodyweight ──────────────────────────────────────────────────────

def test_core_exercises_count_only_the_bodyweight_they_move(data_dir):
    from metrics import row_rtv
    twist = _row(exercise='Russian twists', type='weighted_bw', value=12.0, reps=20)
    assert row_rtv(twist) == pytest.approx((0.15 * 80 + 12) / 80 * 2 * 3)
    raise_ = _row(exercise='Hanging knee raise', type='bodyweight', reps=12)
    assert row_rtv(raise_) == pytest.approx(0.25 * 1.2 * 3)
    # light core work is worth less than a real press
    assert row_rtv(_row(exercise='Russian twists', type='weighted_bw', value=12.0)) < \
        row_rtv(_row(value=40.0))


def test_dips_and_pull_ups_still_move_the_whole_body(data_dir):
    from metrics import row_rtv, session_e1rm
    dips = _row(exercise='Dips', type='weighted_bw', value=-10.0, reps=8)
    assert row_rtv(dips) == pytest.approx(70 / 80 * 0.8 * 3)
    assert session_e1rm(dips) == pytest.approx(70 * (1 + 8 / 30))


def test_tonnage_and_e1rm_use_the_same_share(data_dir):
    from metrics import entry_volume_kg, session_e1rm
    twist = _row(exercise='Russian twists', type='weighted_bw', value=12.0)
    assert entry_volume_kg(twist) == pytest.approx(24 * 10 * 3)
    assert session_e1rm(twist) == pytest.approx(24 * (1 + 10 / 30))


def test_assistance_never_gives_negative_rtv(data_dir):
    from metrics import row_rtv
    assert row_rtv(_row(exercise='Hanging leg raise', type='weighted_bw', value=-60.0)) == 0.0


def test_unlisted_core_exercises_get_the_core_share(data_dir):
    import config
    _library(data_dir, [
        {'name': 'Crunch inverso', 'type': 'bodyweight', 'day_ids': [], 'muscles': {'core': 0.9, 'quads': 0.1}},
        {'name': 'Muscle up', 'type': 'bodyweight', 'day_ids': [], 'muscles': {'back': 0.6, 'core': 0.4}},
    ])
    assert config.get_bodyweight_fraction('Crunch inverso') == config.CORE_BODYWEIGHT_FRACTION
    assert config.get_bodyweight_fraction('Muscle up') == 1.0
    assert config.get_bodyweight_fraction('Mai visto') == config.get_bodyweight_fraction(None) == 1.0


# ── timed holds and muscle weights ───────────────────────────────────────────

def test_timed_holds_count_every_set(data_dir):
    from metrics import row_rtv
    assert row_rtv(_row(exercise='Plank', type='timed', value=60.0, sets=3, reps=0)) == 1.5
    # rows older than the sets column: 4×10 is a backfill, the hold counts once
    assert row_rtv(_row(exercise='Plank', type='timed', value=60.0, sets=4, reps=10)) == 0.5


def test_muscle_weights_never_hand_out_more_than_the_rtv(data_dir):
    from metrics import muscle_split
    _library(data_dir, [
        {'name': 'Gonfiato', 'type': 'weighted', 'day_ids': [], 'muscles': {'core': 1.0, 'back': 1.0}},
        {'name': 'Terzi', 'type': 'weighted', 'day_ids': [],
         'muscles': {'chest': 0.333, 'triceps': 0.333, 'shoulders': 0.333}},
    ])
    assert muscle_split('Gonfiato', 3.0) == {'Core': 1.5, 'Schiena': 1.5}
    assert muscle_split('Terzi', 1.0)['Petto'] == 0.333


# ── reference athlete ────────────────────────────────────────────────────────

def test_reference_follows_the_visible_routine(data_dir):
    import metrics
    _library(data_dir, [
        {'name': 'Panca', 'type': 'weighted', 'day_ids': [], 'muscles': {'chest': 1.0},
         'reference_load': 60, 'sets': 3, 'reps': 8},
        {'name': 'Russian twists', 'type': 'weighted_bw', 'day_ids': [], 'muscles': {'core': 1.0},
         'reference_load': 0},
        {'name': 'Hanging knee raise', 'type': 'bodyweight', 'day_ids': [], 'muscles': {'quads': 1.0}},
        {'name': 'Plank', 'type': 'timed', 'day_ids': [], 'muscles': {'shoulders': 1.0},
         'reference_load': 90, 'sets': 3},
        {'name': 'Curl', 'type': 'weighted', 'day_ids': [], 'muscles': {'biceps': 1.0}, 'default': 15},
    ], days=[
        {'id': 5, 'name': 'A', 'exercises': [{'name': 'Panca'}, {'name': 'Russian twists'},
                                             {'name': 'Hanging knee raise'}]},
        {'id': 6, 'name': 'B', 'exercises': [{'name': 'Plank'}, {'name': 'Curl'}]},
        {'id': 7, 'name': 'C', 'hidden': True, 'exercises': [{'name': 'Panca'}]},
    ])
    ref = metrics.get_reference_rtv_weekly(sessions_per_week=4)      # 2 visible days → twice each
    assert ref['Petto'] == pytest.approx(2 * 60 / 75 * 0.8 * 3)
    assert ref['Core'] == pytest.approx(2 * (0.15 * 75 + 10) / 75 * 4)        # added load from code
    assert ref['Quadricipiti'] == pytest.approx(2 * 0.25 * 1.5 * 4)          # at least 15 reps
    assert ref['Spalle'] == pytest.approx(2 * 90 / 120 * 3)
    assert ref['Bicipiti'] == pytest.approx(2 * 15 / 75 * 4)                 # own load: neutral
    assert ref['Schiena'] == 0


def test_reference_is_zero_without_library(data_dir):
    import metrics
    assert set(metrics.get_reference_rtv_weekly().values()) == {0.0}


def test_core_is_in_line_with_the_other_muscles_on_demo_data(demo_df):
    """The bug that started this: light core work far ahead of everything else."""
    import metrics
    scores = metrics.compute_muscle_scores(demo_df, 'rtv')
    ref = metrics.get_reference_rtv_weekly()
    pct = {m: scores[m] / ref[m] for m in metrics.MUSCLES}
    others = [v for m, v in pct.items() if m != 'Core']
    assert pct['Core'] < 1.25 * max(others)
    # the muscles that move the hips together; with the bug the core was well above them
    assert scores['Core'] < scores['Femorali'] + scores['Glutei'] + scores['Adduttori']


def test_radar_plots_percent_of_reference(data_dir):
    """Raw RTV made the reference athlete look unbalanced: it must be a regular ring."""
    from config import MUSCLES
    from views.analysis_muscles import _PCT_MAX, _radar
    info = {'cur': 'Ora', 'prev': 'Prima'}
    ref = {m: 5.0 for m in MUSCLES} | {'Core': 30.0, 'Polpacci': 0.0}
    cur = {m: 2.5 for m in MUSCLES} | {'Core': 15.0, 'Petto': 50.0}
    prev = {m: 0.0 for m in MUSCLES}

    before, now, ring = _radar(cur, prev, ref, info, 'RTV/sett.').data
    r, hover = dict(zip(now.theta, now.r)), dict(zip(now.theta, now.customdata))
    assert set(ring.r) == {1.0}
    assert r['Core'] == r['Spalle'] == pytest.approx(0.5)      # same %, very different RTV
    assert r['Petto'] == _PCT_MAX and hover['Petto'] == '1.000% · 50 RTV/sett.'
    assert r['Polpacci'] == 0 and hover['Polpacci'].startswith('nessun riferimento')

    before, now = _radar(cur, prev, None, info, 'RTV/sett.').data          # comparison off
    assert dict(zip(now.theta, now.r))['Core'] == 15.0


# ── weeks per period ─────────────────────────────────────────────────────────

def test_period_weeks():
    from metrics import period_weeks
    old = pd.DataFrame({'date': ['2024-01-01', '2026-12-20']})
    assert period_weeks('week', old, '2026-12-25') == (1.0, 1.0)
    assert period_weeks('month', old, '2026-12-25') == (25 / 7, 30 / 7)
    assert period_weeks('month', old, '2026-12-02') == (1.0, 30 / 7)          # never below 1 week
    assert period_weeks('year', old, '2026-12-25') == (359 / 7, 365 / 7)
    # weeks before the first workout do not dilute the average
    recent = pd.DataFrame({'date': ['2026-12-20', '2026-11-16']})
    assert period_weeks('year', recent, '2026-12-25') == (40 / 7, 1.0)
    assert period_weeks('month', recent, '2026-12-25') == (25 / 7, 15 / 7)
    assert period_weeks('all', recent, '2026-12-25')[0] == 40 / 7
    assert period_weeks('all', None, '2026-12-25') == (1.0, 1.0)
