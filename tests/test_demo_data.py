import filecmp
import json
import os
from datetime import date

import pandas as pd
import pytest

from conftest import DEMO_END, load_generator


def test_library_matches_builtin_days(demo_dir):
    import config
    with open(demo_dir / 'exercises.json', encoding='utf-8') as f:
        data = json.load(f)
    by_day = {}
    for rec in data['exercises']:
        assert abs(sum(rec['muscles'].values()) - 1.0) < 1e-9, rec['name']
        assert set(rec['muscles']) <= set(config._MUSCLE_KEY_MAP), rec['name']
        for did in rec['day_ids']:
            by_day.setdefault(did, set()).add(rec['name'])
    for day in config._DEFAULT_DAYS:
        assert by_day[f"D{day['id']}"] == {e['name'] for e in day['exercises']}
    set_types = {r['set_type'] for r in data['exercises']}
    assert {'standard', 'amrap', 'drop_inverse', 'fixed_plus', 'none'} <= set_types
    assert sum(1 for r in data['exercises'] if r.get('reference_bw_coefficient')) >= 3


def test_dataset_shape(demo_dir):
    import data_manager as dm
    s = dm.load_sessions()
    d = pd.to_datetime(s['date'])
    assert d.max() <= pd.Timestamp(DEMO_END) and (pd.Timestamp(DEMO_END) - d.min()).days >= 280
    per_week = s.drop_duplicates('session_id').groupby(d.dt.to_period('W'))['session_id'].count()
    assert per_week.median() >= 3
    assert s['skipped'].any() and s['note'].fillna('').ne('').any()
    assert s['reps_actual'].notna().any()
    recent = s[d >= pd.Timestamp(DEMO_END) - pd.Timedelta(days=56)]
    old = s[d < pd.Timestamp(DEMO_END) - pd.Timedelta(days=70)]
    assert recent['rpe'].notna().any() and old['rpe'].isna().all()
    acts = dm.load_activities()
    assert {'corsa', 'padel', 'ciclismo', 'escursionismo'} <= set(acts['sport'])
    assert acts['activity_id'].is_unique
    assert len(dm.load_bodyweight()) >= 25
    assert dm.load_settings()['athlete_name'] == 'Alex'
    assert dm.load_goal() and dm.load_memory()


def test_deterministic(tmp_path):
    gen = load_generator()
    before = os.environ.get('GYM_DATA_DIR')
    try:
        a = gen.generate(str(tmp_path / 'a'), seed=3, end=date(2026, 6, 30))
        b = gen.generate(str(tmp_path / 'b'), seed=3, end=date(2026, 6, 30))
    finally:
        os.environ['GYM_DATA_DIR'] = before
    for name in ('sessions.csv', 'activities.csv', 'bodyweight.csv', 'exercises.json'):
        assert filecmp.cmp(os.path.join(a, name), os.path.join(b, name), shallow=False), name


def test_refuses_unsafe_targets(tmp_path, monkeypatch):
    gen = load_generator()
    fake_root = tmp_path / 'project'
    (fake_root / 'data').mkdir(parents=True)
    monkeypatch.setattr(gen, 'ROOT', str(fake_root))
    with pytest.raises(SystemExit):
        gen.generate(str(fake_root / 'data'))
    assert os.listdir(fake_root / 'data') == []
    busy = tmp_path / 'busy'
    busy.mkdir()
    (busy / 'keep.txt').write_text('x')
    with pytest.raises(SystemExit):
        gen.generate(str(busy))
    assert os.listdir(busy) == ['keep.txt']
