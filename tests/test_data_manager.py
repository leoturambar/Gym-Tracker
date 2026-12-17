import io
import json
import os
import zipfile
from datetime import date, time

import pandas as pd
import pytest

from conftest import ROOT

OLD_9_COLS = ['session_id', 'date', 'day_id', 'day_name', 'exercise', 'type', 'value',
              'skipped', 'note']


def _ex(name, type_='weighted', value=40.0, **kw):
    d = {'name': name, 'type': type_, 'value': value, 'skipped': False}
    d.update(kw)
    return d


def test_paths_follow_env(data_dir):
    import paths
    import config
    import data_manager as dm
    import hevy_importer
    assert paths.data_dir() == str(data_dir)
    assert paths.DATA_DIR == str(data_dir)
    for p in (dm.SESSIONS_FILE, dm.BW_FILE, dm.MEMORY_FILE, dm.GOAL_FILE,
              config._EXERCISES_PATH, hevy_importer._HEVY_MAP_FILE, paths.data_path('x.json')):
        assert os.path.dirname(p) == str(data_dir)
        assert not os.path.normcase(p).startswith(os.path.normcase(os.path.join(ROOT, 'data')))


def test_init_files_creates_folder(tmp_path, monkeypatch):
    import data_manager as dm
    d = tmp_path / 'nested' / 'data'
    monkeypatch.setenv('GYM_DATA_DIR', str(d))
    dm.init_files()
    assert (d / 'sessions.csv').exists() and (d / 'bodyweight.csv').exists()
    assert (d / 'activities.csv').exists()
    assert list(pd.read_csv(d / 'sessions.csv').columns) == dm.SESSIONS_COLS


def test_old_schema_backfill(data_dir):
    import data_manager as dm
    pd.DataFrame([[1, '2026-01-05', 1, 'Upper Push', 'Chest press', 'weighted', 40, False, 'ok'],
                  [1, '2026-01-05', 1, 'Upper Push', 'Plank', 'timed', 60, True, 'ok']],
                 columns=OLD_9_COLS).to_csv(data_dir / 'sessions.csv', index=False)
    df = dm.load_sessions()
    assert set(dm.SESSIONS_COLS) <= set(df.columns)
    r = df.iloc[0]
    assert r['variant'] == '' and r['sets'] == 4 and r['reps'] == 10
    assert r['set_type'] == 'standard'
    assert pd.isna(r['duration_min']) and pd.isna(r['rpe'])
    assert df['skipped'].tolist() == [False, True]


def test_save_update_get_session(data_dir):
    import data_manager as dm
    # positional call, old signature
    dm.save_session(100, '2026-03-02', 1, 'Upper Push', [_ex('Chest press')], 'prima')
    dm.save_session(200, '2026-03-04', 2, 'Lower Quad', [_ex('Leg extension', value=25.0)],
                    note='', duration_min=55, rpe=7.5)
    df = dm.load_sessions()
    assert list(df['session_id']) == [100, 200]
    assert pd.isna(df.iloc[0]['duration_min'])
    assert df.iloc[1]['duration_min'] == 55 and df.iloc[1]['rpe'] == 7.5

    replaced = dm.update_session(100, '2026-03-03', 1, 'Upper Push',
                                 [_ex('Chest press', value=42.5), _ex('Pec fly', value=20.0)],
                                 note='corretta', duration_min='62', rpe=8)
    assert replaced is True
    df = dm.load_sessions()
    assert list(df['session_id']) == [100, 100, 200]          # kept in place, same id
    s = dm.get_session(100)
    assert list(s['exercise']) == ['Chest press', 'Pec fly']
    assert set(s['date']) == {'2026-03-03'} and set(s['note']) == {'corretta'}
    assert set(s['duration_min']) == {62.0} and set(s['rpe']) == {8.0}
    assert dm.get_session(999).empty
    assert dm.update_session(300, '2026-03-05', 3, 'Upper Pull', [_ex('Rematore')]) is False
    assert 300 in set(dm.load_sessions()['session_id'])
    dm.delete_session(300)
    assert 300 not in set(dm.load_sessions()['session_id'])


def test_save_on_old_file_upgrades_schema(data_dir):
    import data_manager as dm
    old_cols = dm.SESSIONS_COLS[:17]
    pd.DataFrame([{c: None for c in old_cols} | {
        'session_id': 1, 'date': '2026-01-05', 'day_id': 1, 'day_name': 'Upper Push',
        'exercise': 'Chest press', 'type': 'weighted', 'sets': 4, 'reps': 10, 'value': 40,
        'set_type': 'standard', 'skipped': False, 'note': ''}], columns=old_cols) \
        .to_csv(data_dir / 'sessions.csv', index=False)
    dm.save_session(2, '2026-01-07', 2, 'Lower Quad', [_ex('Leg extension')], duration_min=50, rpe=7)
    raw = pd.read_csv(data_dir / 'sessions.csv')
    assert list(raw.columns) == dm.SESSIONS_COLS
    assert len(raw) == 2 and raw.iloc[0]['exercise'] == 'Chest press'


HEVY_CSV = '''title,start_time,end_time,description,exercise_title,superset_id,exercise_notes,set_index,set_type,weight_kg,reps,distance_km,duration_seconds,rpe
D1 Upper Push,"4 giu 2026, 15:43","4 giu 2026, 16:58",Buona,Chest Press (Machine),,,0,warmup,20,10,,,
D1 Upper Push,"4 giu 2026, 15:43","4 giu 2026, 16:58",Buona,Chest Press (Machine),,,1,normal,40,10,,,
D1 Upper Push,"4 giu 2026, 15:43","4 giu 2026, 16:58",Buona,Chest Press (Machine),,,2,normal,40,10,,,
D1 Upper Push,"4 giu 2026, 15:43","4 giu 2026, 16:58",Buona,Chest Press (Machine),,,3,failure,40,13,,,
D1 Upper Push,"4 giu 2026, 15:43","4 giu 2026, 16:58",Buona,Plank,,,0,normal,,,,60,
Corsetta extra,"6 Jun 2026, 18:00",,,Triceps Rope Pushdown,,,0,normal,15,12,,,
'''


def test_hevy_import_rewrites_old_file(data_dir):
    import data_manager as dm
    import hevy_importer as hi
    old_cols = dm.SESSIONS_COLS[:17]
    pd.DataFrame([{c: None for c in old_cols} | {
        'session_id': 1, 'date': '2026-05-01', 'day_id': 3, 'day_name': 'Upper Pull',
        'exercise': 'Rematore', 'type': 'weighted', 'sets': 4, 'reps': 10, 'value': 35,
        'set_type': 'standard', 'skipped': False, 'note': 'vecchia'}], columns=old_cols) \
        .to_csv(data_dir / 'sessions.csv', index=False)

    parsed = hi.parse_hevy_csv(io.StringIO(HEVY_CSV))
    sessions = hi.group_into_sessions(parsed)
    assert [s['duration_min'] for s in sessions] == [75.0, None]
    existing, new = hi.find_overlap(sessions, dm.get_session_dates())
    rows = hi.sessions_to_csv_rows(new, hi.load_exercise_map())
    assert dm.import_hevy_rows(rows) == len(rows) == 3

    raw = pd.read_csv(data_dir / 'sessions.csv')
    assert list(raw.columns) == dm.SESSIONS_COLS              # header upgraded, not corrupted
    df = dm.load_sessions()
    assert df.iloc[0]['exercise'] == 'Rematore' and df.iloc[0]['note'] == 'vecchia'
    chest = df[df['exercise'] == 'Chest press'].iloc[0]
    assert chest['sets'] == 3 and chest['set_type'] == 'amrap' and chest['reps_actual'] == 13
    assert chest['duration_min'] == 75.0
    unassigned = df[df['exercise'] == 'Tricipiti ai cavi'].iloc[0]
    assert unassigned['day_id'] == 0 and pd.isna(unassigned['duration_min'])
    assert dm.import_hevy_rows(rows) == 0                     # idempotent


def test_activities_crud(data_dir):
    import data_manager as dm
    assert dm.load_activities().empty
    assert list(dm.load_activities().columns) == dm.ACTIVITY_COLS
    a = dm.add_activity({'date': date(2026, 5, 3), 'start_time': time(9, 15), 'sport': 'corsa',
                         'title': 'Lungo', 'duration_min': '62,5', 'distance_km': 11.2,
                         'rpe': 7, 'feeling': 4, 'note': None})
    b = dm.add_activity({'date': '2026-05-01', 'sport': 'padel', 'duration_min': 90,
                         'activity_id': a})                   # id clash → bumped
    assert a != b
    df = dm.load_activities()
    assert list(df['activity_id']) == [b, a]                  # sorted by date
    r = df[df['activity_id'] == a].iloc[0]
    assert r['date'] == '2026-05-03' and r['start_time'] == '09:15'
    assert r['duration_min'] == 62.5 and r['distance_km'] == 11.2 and r['note'] == ''
    assert pd.isna(r['elevation_m'])
    assert df['duration_min'].dtype == 'float64'

    assert dm.update_activity(a, {'title': 'Lungo lento', 'distance_km': None}) is True
    r = dm.load_activities().set_index('activity_id').loc[a]
    assert r['title'] == 'Lungo lento' and pd.isna(r['distance_km']) and r['rpe'] == 7
    assert dm.update_activity(12345, {'title': 'x'}) is False
    assert dm.delete_activity(b) is True and dm.delete_activity(b) is False
    assert list(dm.load_activities()['activity_id']) == [a]


def test_settings_merge(data_dir):
    import data_manager as dm
    s = dm.load_settings()
    assert s == dm.DEFAULT_SETTINGS and s is not dm.DEFAULT_SETTINGS
    dm.save_settings({'athlete_name': 'Alex'})
    merged = dm.save_settings({'weekly_target': 5, 'extra': 1})
    assert merged['athlete_name'] == 'Alex' and merged['weekly_target'] == 5
    loaded = dm.load_settings()
    assert loaded['llm_backend'] is None and loaded['custom_sports'] == [] and loaded['extra'] == 1
    (data_dir / 'settings.json').write_text('{broken', encoding='utf-8')
    assert dm.load_settings() == dm.DEFAULT_SETTINGS


def test_coach_history(data_dir):
    import data_manager as dm
    assert dm.load_coach_history() == []
    e1 = dm.add_coach_entry('general', 'month', 'ollama', 'm', 'testo 1')
    e2 = dm.add_coach_entry('question', 'all', 'claude', 'c', 'testo 2', question='Domanda?')
    h = dm.load_coach_history()
    assert [e['id'] for e in h] == [e2['id'], e1['id']] and h[0]['question'] == 'Domanda?'
    assert dm.delete_coach_entry(e1['id']) is True and dm.delete_coach_entry(e1['id']) is False
    for i in range(105):
        dm.add_coach_entry('general', 'all', 'ollama', 'm', f't{i}')
    h = dm.load_coach_history()
    assert len(h) == dm.COACH_HISTORY_MAX and h[0]['text'] == 't104'


def test_draft_roundtrip(data_dir):
    import data_manager as dm
    assert dm.load_draft() is None
    dm.save_draft({'day_id': 2, 'date': date(2026, 5, 4), 'exercises': [{'name': 'Hip thrust',
                                                                         'value': 60.0}]})
    d = dm.load_draft()
    assert d['day_id'] == 2 and d['date'] == '2026-05-04' and d['exercises'][0]['value'] == 60.0
    assert '_saved_at' in d
    dm.clear_draft()
    assert dm.load_draft() is None
    dm.clear_draft()                                           # no error when missing


def test_bodyweight_delete_and_backup(data_dir):
    import data_manager as dm
    dm.save_bodyweight(78.2, '2026-01-01')
    dm.save_bodyweight(77.9, '2026-02-01')
    dm.save_bodyweight(77.5, '2026-02-01')                     # replaces same date
    assert len(dm.load_bodyweight()) == 2
    assert dm.get_bodyweight_on('2026-02-15') == 77.5
    assert dm.delete_bodyweight('2026-02-01') is True
    assert dm.delete_bodyweight('2026-02-01') is False
    assert dm.get_bodyweight_on('2026-02-15') == 78.2
    dm.save_memory('nota')
    blob = dm.export_backup_zip()
    names = zipfile.ZipFile(io.BytesIO(blob)).namelist()
    assert 'bodyweight.csv' in names and 'memory.txt' in names


def test_rename_in_sessions(data_dir):
    import data_manager as dm
    dm.save_session(1, '2026-03-02', 1, 'Upper Push', [_ex('Chest press'), _ex('Pec fly')])
    assert dm.rename_exercise_in_sessions('Chest press', 'Chest press macchina') == 1
    assert set(dm.load_sessions()['exercise']) == {'Chest press macchina', 'Pec fly'}
    assert dm.rename_exercise_in_sessions('Nope', 'X') == 0


def test_sports_catalog_and_custom_sports(data_dir):
    import config
    import data_manager as dm
    from metrics import pace_text
    ids = [s['id'] for s in config.SPORTS]
    for sid in ('corsa', 'ciclismo', 'nuoto', 'camminata', 'escursionismo', 'calcio', 'padel',
                'tennis', 'basket', 'pallavolo', 'arrampicata', 'yoga', 'arti_marziali',
                'vogatore', 'sci', 'hiit', 'mobilita', 'altro'):
        assert sid in ids
    assert all(s['icon'].startswith(':material/') and s['icon'].endswith(':') for s in config.SPORTS)
    dm.save_settings({'custom_sports': ['Sci di fondo', {'label': 'Canoa', 'pace': 'kmh',
                                                         'icon': ':material/kayaking:'},
                                       {'id': 'corsa', 'label': 'Doppione'}, 42]})
    sports = config.get_sports()
    extra = [s for s in sports if s['custom']]
    assert [s['id'] for s in extra] == ['sci_di_fondo', 'canoa']
    assert config.get_sport('canoa')['icon'] == ':material/kayaking:'
    assert config.get_sport('corsa')['label'] == 'Corsa'
    assert config.get_sport('boh')['label'] == 'Boh'
    assert pace_text('canoa', 60, 9.5) == '9,5 km/h'


def test_last_exercise_values(data_dir):
    import data_manager as dm
    assert dm.get_last_exercise_values() == {}
    dm.save_session(1, '2026-03-02', 1, 'Upper Push', [_ex('Chest press', value=40.0),
                                                       _ex('Pec fly', value=20.0)])
    dm.save_session(2, '2026-03-09', 3, 'Upper Pull', [_ex('Chest press', value=42.5, reps=8,
                                                           set_type='amrap', reps_actual=11),
                                                       _ex('Pec fly', value=0.0, skipped=True)])
    last = dm.get_last_exercise_values()
    assert last['Chest press']['value'] == 42.5 and last['Chest press']['day_id'] == 3
    assert last['Chest press']['reps_actual'] == 11 and last['Chest press']['value2'] is None
    assert last['Pec fly']['value'] == 20.0                   # skipped entry ignored
