"""
Oggi + Coach pages: pure helpers (views/today_logic.py, views/coach_logic.py),
metrics.recent_prs, and AppTest click-throughs on an empty folder and the demo
dataset. The LLM is always faked (llm.stream_llm / llm.llm_status patched).
"""
import json
import os
from datetime import date, datetime, timedelta

import pandas as pd
import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
APP = os.path.join(ROOT, 'app.py')


# ── Pure helpers ─────────────────────────────────────────────────────────────

def _ctx(**kw):
    base = dict(has_data=True, trained_today=False, prs_today=[], prs_yesterday=[],
                done=1, target=4, remaining=3, days_left=5, days_since=1, streak=5)
    base.update(kw)
    return base


def test_headline_variants():
    from views import today_logic as tl
    assert tl.headline(_ctx(has_data=False)).startswith('Benvenuto')
    assert 'record su Panca' in tl.headline(_ctx(trained_today=True,
                                                 prs_today=[{'exercise': 'Panca'}]))
    assert tl.headline(_ctx(trained_today=True, done=4, remaining=0)).startswith(
        'Settimana completata: 4 su 4')
    assert 'ne mancano 2' in tl.headline(_ctx(trained_today=True, done=2, remaining=2))
    assert tl.headline(_ctx(prs_yesterday=[{'exercise': 'Squat'}])).startswith('Ieri')
    assert '6 giorni' in tl.headline(_ctx(days_since=6))
    line = tl.headline(_ctx(done=0, remaining=4, days_left=7, streak=3))
    assert line.startswith('Ancora 4 allenamenti') and '4 settimane di fila' in line
    assert 'uno al giorno' in tl.headline(_ctx(remaining=3, days_left=3))


def test_unlock_hints_are_concrete():
    from views import today_logic as tl
    assert '42,5 kg' in tl.unlock_hint('weighted', 3, {'value': 40, 'reps': 10,
                                                       'set_type': 'standard'})
    assert "All'AMRAP arrivi a 13" in tl.unlock_hint(
        'weighted', 4, {'value': 40, 'reps': 10, 'set_type': 'amrap', 'reps_actual': 13})
    assert 'assistenza a 7,5 kg' in tl.unlock_hint('weighted_bw', 3, {'value': -10, 'reps': 8})
    assert 'settimana leggera a 35 kg' in tl.unlock_hint('weighted', 9, {'value': 40, 'reps': 10})
    assert tl.unlock_hint('weighted', 3, None)


def test_month_counts_and_bodyweight():
    from views import today_logic as tl
    active = pd.DataFrame({'gym': [1, 1, 1, 0], 'sport': [0, 1, 0, 1]},
                          index=['2026-11-02', '2026-11-20', '2026-12-03', '2026-12-10'])
    m = tl.month_counts(active, date(2026, 12, 14))
    assert (m['cur'], m['prev'], m['cur_gym'], m['cur_sport']) == (2, 1, 1, 1)
    assert m['prev_month'] == 10                                  # novembre
    assert tl.month_counts(None, date(2026, 3, 31))['cur'] == 0
    bw = pd.DataFrame({'date': ['2026-11-01', '2026-12-10'], 'bodyweight': [78.0, 76.5]})
    s = tl.bodyweight_summary(bw, date(2026, 12, 14))
    assert s['value'] == 76.5 and s['delta'] == pytest.approx(-1.5)
    assert s['delta_label'] == 'in 30 giorni'
    assert tl.bodyweight_summary(pd.DataFrame(columns=['date', 'bodyweight']), date.today()) is None
    assert tl.days_since_last(active, date(2026, 12, 14)) == 4


def test_draft_helpers():
    from views import today_logic as tl
    now = datetime(2026, 12, 14, 18, 0)
    d = {'day_id': 2, 'started_at': '2026-12-14T17:18:00', 'entries': [{}, {}, {}]}
    assert tl.draft_elapsed_text(d, now) == 'in corso da 42 min'
    assert tl.draft_elapsed_text({'started_at': '2026-12-13T08:00:00'}, now) == 'iniziato ieri'
    assert tl.draft_elapsed_text({'started_at': 'garbage'}, now) is None
    assert tl.draft_elapsed_text({'started_at': now.timestamp() - 600}, now) == 'in corso da 10 min'
    assert tl.draft_day_label({'day_id': 0}, None) == 'Allenamento libero'
    assert tl.draft_day_label(d, {'id': 2, 'code': 'D2', 'name': 'Lower'}) == 'D2 · Lower'
    assert tl.draft_exercise_count(d) == 3


def test_recent_prs_matches_session_prs(demo_df):
    import metrics
    prs = metrics.recent_prs(demo_df, 30, today='2026-12-14')
    assert prs and all(p['date'] >= '2026-11-15' for p in prs)
    assert [p['date'] for p in prs] == sorted((p['date'] for p in prs), reverse=True)
    sid = prs[0]['session_id']
    expected = {(p['exercise'], round(p['value'], 6))
                for p in metrics.new_prs_for_session(demo_df, sid)}
    got = {(p['exercise'], round(p['value'], 6)) for p in prs if p['session_id'] == sid}
    assert got == expected
    assert metrics.recent_prs(demo_df.iloc[0:0], 30) == []


def test_coach_error_hints_and_redaction():
    from views import coach_logic as cl
    t, h = cl.error_hint(ConnectionError('Connection refused'), 'ollama', 'gemma4')
    assert t == 'Ollama non risponde' and 'ollama serve' in h
    t, _ = cl.error_hint(RuntimeError('model "x" not found, try pulling it'), 'ollama', 'x')
    assert t == 'Modello non installato'
    t, h = cl.error_hint(RuntimeError('401 authentication_error invalid x-api-key'),
                         'claude', 'claude-x')
    assert 'ANTHROPIC_API_KEY' in h
    detail = cl.error_detail(RuntimeError('bad api_key=sk-ant-abc123 Bearer tok'))
    assert 'sk-ant-abc123' not in detail and 'tok' not in detail.split('Bearer')[-1]
    chunks, errors = [], []

    def boom():
        yield 'Ciao $5 '
        raise ValueError('stream broken')

    out = list(cl.guarded_stream(boom, chunks, errors))
    assert out == ['Ciao \\$5 '] and chunks == ['Ciao $5 '] and isinstance(errors[0], ValueError)


# ── AppTest click-throughs ───────────────────────────────────────────────────

def _open(page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=90)
    at.run()
    from conftest import open_page
    open_page(at, page).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.fixture
def fake_llm(monkeypatch):
    import llm
    calls = {'prompts': [], 'mode': 'ok'}

    def stream(prompt, system_prompt=llm.SYSTEM_PROMPT):
        calls['prompts'].append(prompt)
        if calls['mode'] == 'refused':
            raise ConnectionError('Connection refused')
        yield 'Analisi finta: panca a 80 kg. '
        yield '«Se riesci a schivare una chiave inglese, puoi schivare una palla.»'

    monkeypatch.setattr(llm, 'stream_llm', stream)
    monkeypatch.setattr(llm, 'llm_status', lambda: (True, 'Ollama attivo'))
    return calls


def test_today_page_empty_folder(data_dir):
    at = _open('views/today.py')
    assert at.button(key='today_start').label.startswith('Inizia D1')
    at.button(key='today_start').click().run()
    assert not at.exception, [e.value for e in at.exception]
    # Allenamento consumed the hand-off and opened a draft on D1.
    import data_manager as dm
    assert 'nav_workout_day_id' not in at.session_state
    draft = dm.load_draft()
    assert draft is not None and int(draft['day_id']) == 1


def test_today_page_demo_clicks(demo_dir):
    at = _open('views/today.py')
    keys = [b.key for b in at.button]
    assert 'today_open_pr_0' in keys and 'today_open_stall_0' in keys
    at.button(key='today_open_stall_0').click().run()
    assert not at.exception
    # left Oggi for Analisi (which consumes nav_progress_exercise on load)
    assert 'today_open_stall_0' not in [b.key for b in at.button]
    at = _open('views/today.py')
    at.button(key='today_log_bw').click().run()
    at.number_input[0].set_value(74.2)
    next(b for b in at.button if b.label == 'Salva peso').click().run()
    assert not at.exception
    bw = pd.read_csv(demo_dir / 'bodyweight.csv')
    assert bw.iloc[-1]['bodyweight'] == 74.2


def test_today_draft_banner(demo_dir):
    draft = {'day_id': 3, 'started_at': (datetime.now() - timedelta(minutes=30)).isoformat(),
             'entries': []}
    (demo_dir / 'workout_draft.json').write_text(json.dumps(draft), encoding='utf-8')
    at = _open('views/today.py')
    assert at.button(key='today_resume')
    assert at.button(key='today_start').proto.type == 'secondary'


def test_coach_generate_and_errors(demo_dir, fake_llm):
    import data_manager as dm
    at = _open('views/coach.py')
    at.button(key='coach_generate').click().run()
    assert not at.exception
    hist = dm.load_coach_history()
    assert len(hist) == 1 and hist[0]['focus'] == 'general' and hist[0]['period'] == 'all'
    assert 'ATHLETE PROFILE' in fake_llm['prompts'][-1]
    at.button(key='coach_pick_question').click().run()
    assert at.button(key='coach_generate').disabled
    at.text_area(key='coach_question').input('Recupero abbastanza?').run()
    at.button_group(key='coach_period').set_value('month').run()
    at.button(key='coach_generate').click().run()
    assert 'Recupero abbastanza?' in fake_llm['prompts'][-1]
    assert dm.load_coach_history()[0]['question'] == 'Recupero abbastanza?'
    fake_llm['mode'] = 'refused'
    at.button(key='coach_generate').click().run()
    assert not at.exception and len(dm.load_coach_history()) == 2
    eid = dm.load_coach_history()[-1]['id']
    at.button(key=f'coach_del_{eid}').click().run()
    at.button(key='coach_del_ok').click().run()
    assert len(dm.load_coach_history()) == 1


def test_coach_empty_folder(data_dir, fake_llm):
    at = _open('views/coach.py')
    assert not [b for b in at.button if b.key == 'coach_generate']
