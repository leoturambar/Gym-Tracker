"""
Golden tests: the RTV / e1RM / record formulas must give exactly the same
numbers as the pre-refactor metrics.py (commit f093920).
"""
import importlib.util
import math
import os
import shutil
import subprocess

import pandas as pd
import pytest

from conftest import ROOT

BASELINE_COMMIT = 'f093920'


def _load_from_git(module_file: str, mod_name: str, tmp_path):
    try:
        src = subprocess.run(['git', 'show', f'{BASELINE_COMMIT}:{module_file}'], cwd=ROOT,
                             capture_output=True, check=True).stdout
    except (OSError, subprocess.CalledProcessError):
        pytest.skip(f'baseline {BASELINE_COMMIT}:{module_file} not available')
    path = tmp_path / f'{mod_name}.py'
    path.write_bytes(src)
    spec = importlib.util.spec_from_file_location(mod_name, str(path))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


@pytest.fixture
def old_metrics(tmp_path):
    return _load_from_git('metrics.py', 'old_metrics_baseline', tmp_path)


def _rows():
    """Representative rows: every exercise type and set type, NaN/None edge cases."""
    nan = float('nan')
    base = dict(session_id=1, date='2026-06-01', day_id=1, day_name='X', variant='',
                value2=None, reps_actual=None, value_drop=None, reps_drop=None,
                skipped=False, note='')
    specs = [
        # weighted, coefficient exercise (Chest press 0.75 in the demo library)
        dict(exercise='Chest press', type='weighted', sets=4, reps=10, value=40.0, set_type='standard'),
        dict(exercise='Chest press', type='weighted', sets=4, reps=10, value=42.5, set_type='amrap', reps_actual=13),
        dict(exercise='Chest press', type='weighted', sets=4, reps=10, value=42.5, set_type='amrap', reps_actual=nan),
        # weighted, no coefficient
        dict(exercise='Pec fly', type='weighted', sets=3, reps=12, value=22.5, set_type='standard'),
        dict(exercise='Shoulder press', type='weighted', sets=4, reps=10, value=25.0, set_type='drop_inverse',
             value2=30.0, reps_actual=7, value_drop=15.0, reps_drop=11),
        dict(exercise='Shoulder press', type='weighted', sets=4, reps=10, value=25.0, set_type='drop_inverse',
             value2=30.0, reps_actual=None),
        dict(exercise='Shoulder press', type='weighted', sets=4, reps=10, value=25.0, set_type='drop_inverse',
             value2=nan),
        dict(exercise='Hip thrust', type='weighted', sets=4, reps=10, value=60.0, set_type='fixed_plus', value2=70.0),
        dict(exercise='Hip thrust', type='weighted', sets=4, reps=10, value=60.0, set_type='fixed_plus', value2=None),
        dict(exercise='Unknown machine', type='weighted', sets=nan, reps=nan, value=30.0, set_type=nan),
        # bodyweight / weighted_bw / timed / excluded
        dict(exercise='Hanging leg raise', type='bodyweight', sets=3, reps=12, value=0.0, set_type='standard'),
        dict(exercise='Dips', type='weighted_bw', sets=3, reps=8, value=-10.0, set_type='standard'),
        dict(exercise='Trazioni assistite', type='weighted_bw', sets=4, reps=8, value=-7.5, set_type='amrap',
             reps_actual=10),
        dict(exercise='Russian twists', type='weighted_bw', sets=3, reps=20, value=12.0, set_type='fixed_plus',
             value2=16.0),
        dict(exercise='Plank', type='timed', sets=3, reps=0, value=90.0, set_type='none'),
        dict(exercise='Band pull apart', type='excluded', sets=2, reps=15, value=0.0, set_type='none'),
        dict(exercise='Chest press', type='weighted', sets=0, reps=0, value=0.0, set_type='standard', skipped=True),
    ]
    rows = []
    for bw in (75.0, 81.3, nan, None):
        for s in specs:
            r = dict(base)
            r.update(s)
            r['bodyweight'] = bw
            rows.append(pd.Series(r))
    return rows


def _same(a, b):
    if a is None or b is None:
        return a is b
    if isinstance(a, float) and math.isnan(a):
        return isinstance(b, float) and math.isnan(b)
    return a == b


def test_row_rtv_and_e1rm_match_baseline(demo_dir, old_metrics):
    import metrics
    for row in _rows():
        assert _same(metrics.row_rtv(row), old_metrics.row_rtv(row)), row.to_dict()
        assert _same(metrics.session_e1rm(row), old_metrics.session_e1rm(row)), row.to_dict()


def test_compute_rtv_matches_baseline(demo_dir, old_metrics):
    import metrics
    cases = [
        ('weighted', 40.0, 75.0, dict(sets=4, reps=10, exercise_name='Chest press')),
        ('weighted', 40.0, 0.0, dict(sets=4, reps=10)),
        ('weighted', 40.0, 75.0, dict(sets=4, reps=10, set_type='amrap', reps_actual=12)),
        ('weighted', 25.0, 70.0, dict(sets=4, reps=10, set_type='drop_inverse', value2=30.0,
                                      reps_actual=6, value_drop=15.0, reps_drop=10)),
        ('weighted', 60.0, 70.0, dict(sets=4, reps=10, set_type='fixed_plus', value2=70.0)),
        ('bodyweight', 0.0, 70.0, dict(sets=3, reps=15)),
        ('weighted_bw', -10.0, 70.0, dict(sets=3, reps=8)),
        ('timed', 75.0, 70.0, dict(sets=3)),
        ('excluded', 0.0, 70.0, dict()),
        ('weighted', 20.0, 70.0, dict()),       # legacy default sets=1
    ]
    for t, v, bw, kw in cases:
        assert metrics.compute_rtv(t, v, bw, **kw) == old_metrics.compute_rtv(t, v, bw, **kw)


def test_records_scores_and_trend_match_baseline(demo_df, old_metrics):
    import metrics
    pd.testing.assert_frame_equal(metrics.exercise_records(demo_df),
                                  old_metrics.exercise_records(demo_df))
    for metric in ('rtv', 'freq'):
        assert metrics.compute_muscle_scores(demo_df, metric, 2.5) == \
            old_metrics.compute_muscle_scores(demo_df, metric, 2.5)
    pd.testing.assert_frame_equal(metrics.weekly_muscle_rtv(demo_df, 26),
                                  old_metrics.weekly_muscle_rtv(demo_df, 26))
    for ex in ('Chest press', 'Trazioni assistite', 'Leg extension'):
        pd.testing.assert_frame_equal(metrics.exercise_progression(ex, demo_df),
                                      old_metrics.exercise_progression(ex, demo_df))
    for period in ('week', 'month', 'year'):
        a = metrics.filter_by_period(demo_df, period)
        b = old_metrics.filter_by_period(demo_df, period)
        pd.testing.assert_frame_equal(a[0], b[0])
        pd.testing.assert_frame_equal(a[1], b[1])


def test_reference_athlete_matches_baseline(demo_dir, old_metrics, tmp_path, monkeypatch):
    """The baseline reads 'data/exercises.json' relative to the cwd: run it from a
    scratch folder holding a copy of the demo library (never the real data/)."""
    import metrics
    sandbox = tmp_path / 'cwd'
    (sandbox / 'data').mkdir(parents=True)
    shutil.copy(os.path.join(str(demo_dir), 'exercises.json'), sandbox / 'data' / 'exercises.json')
    new = metrics.get_reference_rtv_weekly()
    monkeypatch.chdir(sandbox)
    old = old_metrics.get_reference_rtv_weekly()
    assert new == old
    assert sum(new.values()) > 0
