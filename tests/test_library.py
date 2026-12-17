import json

import pytest


def _names(day):
    return [e['name'] for e in day['exercises']]


def _shown(day):
    return [(e['name'], e['set_type']) for e in day['exercises'] if e['type'] != 'excluded']


def _ex_json(folder):
    with open(folder / 'exercises.json', encoding='utf-8') as f:
        return json.load(f)


def test_effective_days_fallback_only(data_dir):
    import library as L
    days = L.get_effective_days()
    assert [d['code'] for d in days] == ['D1', 'D2', 'D3', 'D4']
    d1 = days[0]
    assert d1['builtin'] and not d1['hidden'] and d1['name'] == 'Upper Push'
    assert _names(d1)[0] == 'Band pull apart'                 # warm-ups stay in the list
    ex = d1['exercises'][1]
    assert {'type', 'set_type', 'no_amrap', 'variants', 'sets', 'reps', 'in_library'} <= set(ex)
    assert ex['in_library'] is False and ex['sets'] == 4 and ex['reps'] == 10


def test_sync_reorder_keeps_warmups(demo_dir):
    import library as L
    d1 = L.get_day(1)
    shown = _shown(d1)
    msgs = L.sync_routine(1, list(reversed(shown)))
    assert msgs == ['ordine aggiornato']
    d1b = L.get_day(1)
    assert _names(d1b)[0] == 'Band pull apart'
    assert _shown(d1b) == list(reversed(shown))
    assert L.sync_routine(1, list(reversed(shown))) == []     # idempotent


def test_sync_add_remove_settype(demo_dir):
    import library as L
    import config
    d2 = _shown(L.get_day(2))
    sub = [(n, 'standard' if n == 'Hip thrust' else st) for n, st in d2 if n != 'Pallof press']
    sub.insert(1, ('Panca piana bilanciere', 'amrap'))
    msgs = L.sync_routine(2, sub)
    assert msgs[0] == 'aggiunto Panca piana bilanciere'
    assert msgs[1] == 'rimosso Pallof press'
    assert msgs[2] == 'tipo di serie modificato per Hip thrust'
    d2b = L.get_day(2)
    assert [n for n, _ in _shown(d2b)] == [n for n, _ in sub]
    assert config.get_exercise_meta('Hip thrust')['set_type'] == 'standard'
    recs = {r['name']: r for r in _ex_json(demo_dir)['exercises']}
    assert 'D2' in recs['Panca piana bilanciere']['day_ids']
    assert 'D2' not in recs['Pallof press']['day_ids']


def test_hardcoded_only_removal_sticks(data_dir):
    import library as L
    import config
    d1 = L.get_day(1)
    sub = [(n, st) for n, st in _shown(d1) if n != 'Plank']
    assert L.sync_routine(1, sub) == ['rimosso Plank']
    config.reload_exercises()                                 # as on the next Streamlit run
    assert 'Plank' not in _names(L.get_day(1))
    assert 'Plank' in _names(L.get_day(3))                    # other day untouched
    assert 'Band pull apart' in _names(L.get_day(1))          # warm-up survived
    rec = next(r for r in _ex_json(data_dir)['exercises'] if r['name'] == 'Plank')
    assert rec['day_ids'] == ['D3'] and rec['type'] == 'timed'


def test_hardcoded_only_settype_change_sticks(data_dir):
    import library as L
    sub = [(n, 'amrap' if n == 'Chest press' else st) for n, st in _shown(L.get_day(1))]
    assert L.sync_routine(1, sub) == ['tipo di serie modificato per Chest press']
    ex = next(e for e in L.get_day(1)['exercises'] if e['name'] == 'Chest press')
    assert ex['set_type'] == 'amrap'


def test_custom_day_lifecycle(demo_dir):
    import library as L
    new_id = L.add_custom_day('Full body', 'Total body')
    assert new_id == 5
    day = L.get_day(5)
    assert day['code'] == 'D5' and not day['builtin'] and day['exercises'] == []
    L.set_day_exercises(5, ['Panca piana bilanciere', 'Rematore', 'Plank'])
    assert _names(L.get_day(5)) == ['Panca piana bilanciere', 'Rematore', 'Plank']
    msgs = L.sync_routine(5, [('Rematore', 'standard'), ('Panca piana bilanciere', 'standard'),
                              ('Affondi manubri', 'standard')])
    assert 'aggiunto Affondi manubri' in msgs and 'rimosso Plank' in msgs
    assert 'tipo di serie modificato per Rematore' in msgs and 'ordine aggiornato' in msgs
    assert _names(L.get_day(5)) == ['Rematore', 'Panca piana bilanciere', 'Affondi manubri']
    L.update_day(5, name='Total', hidden=True)
    assert 5 not in [d['id'] for d in L.get_effective_days()]
    assert L.get_day(5)['name'] == 'Total'
    assert L.delete_custom_day(5) is True and L.get_day(5) is None
    with pytest.raises(ValueError):
        L.delete_custom_day(1)


def test_builtin_day_rename_and_hide(demo_dir):
    import library as L
    L.update_day(2, name='Gambe A', sub='Quadricipiti')
    L.update_day(4, hidden=True)
    days = L.get_effective_days()
    assert [d['code'] for d in days] == ['D1', 'D2', 'D3']
    assert days[1]['name'] == 'Gambe A' and days[1]['sub'] == 'Quadricipiti'
    assert len(L.get_effective_days(include_hidden=True)) == 4


def test_set_day_exercises_builtin(demo_dir):
    import library as L
    L.set_day_exercises(3, ['Rematore', 'Trazioni assistite', 'Curl bicipiti cavo'])
    assert _names(L.get_day(3)) == ['Rematore', 'Trazioni assistite', 'Curl bicipiti cavo']
    assert 'Curl bicipiti cavo' in _names(L.get_day(1))       # still on its other day


def test_rename_propagates(demo_dir):
    import library as L
    import data_manager as dm
    import hevy_importer as hi
    hi.save_exercise_map({'Chest Press (Machine)': 'Chest press', 'Face Pull': 'Face pull cavo'})
    cid = L.add_custom_day('Spinta')
    L.set_day_exercises(cid, ['Chest press', 'Pec fly'])
    L.sync_routine(1, list(reversed(_shown(L.get_day(1)))))  # creates a D1 order override
    n_before = int((dm.load_sessions()['exercise'] == 'Chest press').sum())
    assert n_before > 0

    out = L.rename_exercise('Chest press', 'Chest press macchina')
    assert out == {'sessions': n_before, 'hevy': 1}
    s = dm.load_sessions()
    assert (s['exercise'] == 'Chest press').sum() == 0
    assert (s['exercise'] == 'Chest press macchina').sum() == n_before
    d1 = _names(L.get_day(1))
    assert 'Chest press macchina' in d1 and 'Chest press' not in d1   # fallback suppressed
    assert _names(L.get_day(cid))[0] == 'Chest press macchina'
    data = _ex_json(demo_dir)
    order = next(d['order'] for d in data['days'] if d['id'] == 1)
    assert 'Chest press macchina' in order and 'Chest press' not in order
    assert hi.load_exercise_map()['Chest Press (Machine)'] == 'Chest press macchina'
    import config
    assert config.get_exercise_meta('Chest press macchina')['reference_bw_coefficient'] == 0.75
    with pytest.raises(ValueError):
        L.rename_exercise('Pec fly', 'Chest press macchina')


def test_rename_hardcoded_only_keeps_muscles(data_dir):
    import library as L
    import metrics
    L.rename_exercise('Plank', 'Plank frontale')
    assert 'Plank frontale' in _names(L.get_day(1)) and 'Plank' not in _names(L.get_day(1))
    assert 'Plank frontale' in _names(L.get_day(3))
    assert metrics.muscle_split('Plank frontale', 1.0) == {'Core': 1.0}


def test_upsert_delete_and_all_exercises(demo_dir):
    import library as L
    rec = L.upsert_exercise({'name': 'Croci ai cavi', 'type': 'weighted', 'day_ids': ['D1'],
                             'muscles': {'chest': 0.9, 'shoulders': 0.1, 'bogus': 1},
                             'default': 10, 'sets': 3, 'reps': 12})
    assert rec['muscles'] == {'chest': 0.9, 'shoulders': 0.1}
    assert 'Croci ai cavi' in _names(L.get_day(1))
    L.upsert_exercise({'name': 'Croci ai cavi', 'default': None, 'reps': 15})
    meta = next(e for e in L.all_exercises() if e['name'] == 'Croci ai cavi')
    assert meta['reps'] == 15 and meta['default'] is None and meta['sets'] == 3
    assert meta['in_library'] and meta['days'] == ['D1']
    assert L.delete_exercise('Croci ai cavi') == 'deleted'
    assert 'Croci ai cavi' not in _names(L.get_day(1))

    assert L.delete_exercise('Chest press') == 'archived'      # has history
    assert 'Chest press' not in _names(L.get_day(1))
    assert 'Chest press' not in [e['name'] for e in L.all_exercises()]
    arch = [e for e in L.all_exercises(include_archived=True) if e['name'] == 'Chest press']
    assert arch and arch[0]['archived'] and arch[0]['muscles']
    assert L.delete_exercise('Does not exist') == 'missing'
    with pytest.raises(ValueError):
        L.upsert_exercise({'name': ' '})


def test_all_exercises_includes_fallbacks(data_dir):
    import library as L
    allx = {e['name']: e for e in L.all_exercises()}
    assert allx['Plank']['in_library'] is False
    assert allx['Plank']['days'] == ['D1', 'D3'] and allx['Plank']['type'] == 'timed'
    assert allx['Plank']['muscle_groups'] == ['Core']
