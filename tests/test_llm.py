import re
import types

import pandas as pd
import pytest

from test_golden_metrics import _load_from_git


def _profile():
    return {'bodyweight': 76.4, 'goal': 'Ipertrofia', 'memory': 'Spalla sinistra sensibile.'}


def test_system_prompt_rules():
    import llm
    sp = llm.SYSTEM_PROMPT.rstrip()
    assert sp.endswith('This is mandatory.')
    assert 'Dodgeball: A True Underdog Story' in sp.split('\n\n')[-1]
    assert 'Do not draw conclusions from a single session' in sp
    assert llm.OLLAMA_MODEL == 'gemma4:12b-it-qat'


def _outside_muscle_block(prompt, start):
    """(before, after) the muscle summary, without the notes added since the baseline:
    share of bodyweight moved and sets of timed holds."""
    head, rest = prompt.split(start)
    head = re.sub(r' \(moves ~\d+% of BW\)', '', head)
    head = re.sub(r': \d+×(\d+s)$', r': \1', head, flags=re.M)
    return head, rest[rest.index('ANALYSIS FOCUS:'):]


def test_prompt_matches_baseline_outside_muscle_block(demo_df, tmp_path, monkeypatch):
    """Without activities / duration / RPE only the muscle comparison differs from the old one."""
    import llm
    import metrics
    old_llm = _load_from_git('llm.py', 'old_llm_baseline', tmp_path)
    # removed since, still imported by the baseline (only for the muscle block)
    monkeypatch.setattr(metrics, 'normalize_scores', lambda scores: scores, raising=False)
    captured = {}
    monkeypatch.setattr(old_llm, 'call_llm', lambda prompt, system_prompt=None:
                        captured.setdefault('p', prompt))
    old_rows = demo_df[demo_df['duration_min'].isna()]          # sessions before RPE logging
    cur, prev = metrics.filter_by_period(old_rows, 'all')
    cur = cur[cur['date'] < '2026-09-01']
    prev = old_rows[old_rows['date'] < '2026-06-01']
    for focus in ('general', 'balance', 'progression', 'next_session'):
        captured.clear()
        old_llm.get_llm_analysis(_profile(), cur, prev, focus)
        new = llm.build_analysis_prompt(_profile(), cur, prev, focus)
        assert _outside_muscle_block(new, 'Weekly muscle load') == \
            _outside_muscle_block(captured['p'], 'Muscle load distribution')


def test_muscle_summary_compares_with_reference(demo_df):
    """The coach sees RTV per week, the % of reference and the weekly change."""
    import llm
    import metrics
    cur, prev = metrics.filter_by_period(demo_df, 'all')[0], demo_df[demo_df['date'] < '2026-06-01']
    text = llm.build_muscle_summary(cur, prev, (10.0, 5.0))
    core = metrics.compute_muscle_scores(cur, 'rtv', 10.0)['Core']
    core_prev = metrics.compute_muscle_scores(prev, 'rtv', 5.0)['Core']
    ref = metrics.get_reference_rtv_weekly()['Core']
    line = next(ln for ln in text.splitlines() if ln.strip().startswith('Core'))
    assert line.split() == ['Core', f'{core:.1f}', '|', 'reference', f'{ref:.1f}', '|',
                            f'{core / ref:.0%}', 'of', 'reference']
    assert f'(from {core_prev:.1f} to {core:.1f})' in text
    assert 'averaged over 10.0 weeks' in text and 'previous: 5.0 weeks' in text


def test_muscle_summary_without_library_or_sessions(data_dir):
    import data_manager as dm
    import llm
    empty = pd.DataFrame(columns=dm.SESSIONS_COLS)
    text = llm.build_muscle_summary(empty, None)
    assert 'reference' not in text and 'Change vs' not in text


def test_prompt_with_activities_effort_and_question(demo_dir, demo_df):
    import data_manager as dm
    import llm
    acts = dm.load_activities()
    recent = demo_df[demo_df['date'] >= '2026-11-15']
    p = llm.build_analysis_prompt(dict(_profile(), name='Alex'), recent, None, 'question',
                                  acts[acts['date'] >= '2026-11-15'],
                                  question='Recupero abbastanza tra corsa e palestra?')
    assert '- Name: Alex' in p
    assert 'Session RPE:' in p and 'sRPE load:' in p
    assert 'OTHER SPORTS IN THE PERIOD:' in p and 'Corsa' in p and '/km' in p
    assert 'Recupero abbastanza tra corsa e palestra?' in p
    assert p.rstrip().endswith('Stay focused on the question.')
    p2 = llm.build_analysis_prompt(_profile(), recent, None, 'question', None, question='  ')
    assert llm._FOCUS_INSTRUCTIONS['general'] in p2            # empty question → general
    assert 'OTHER SPORTS' not in p2
    assert llm.build_activities_summary(None) == ''


def test_backend_from_settings(data_dir, monkeypatch):
    import data_manager as dm
    import llm
    assert llm.get_backend_info() == (llm.LLM_BACKEND, llm.OLLAMA_MODEL
                                      if llm.LLM_BACKEND == 'ollama' else llm.CLAUDE_MODEL)
    dm.save_settings({'llm_backend': 'claude', 'claude_model': 'claude-x'})
    assert llm.get_backend_info() == ('claude', 'claude-x')
    dm.save_settings({'llm_backend': 'ollama', 'ollama_model': None})
    assert llm.get_backend_info() == ('ollama', llm.OLLAMA_MODEL)
    dm.save_settings({'llm_backend': 'bogus'})
    assert llm.get_backend_info()[0] == llm.LLM_BACKEND


class _Resp:
    def __init__(self, payload):
        self._payload = payload

    def raise_for_status(self):
        pass

    def json(self):
        return self._payload


def test_llm_status(data_dir, monkeypatch):
    import data_manager as dm
    import llm
    dm.save_settings({'llm_backend': 'ollama', 'ollama_model': 'gemma4:12b-it-qat'})
    monkeypatch.setattr(llm.requests, 'get', lambda url, timeout: _Resp(
        {'models': [{'name': 'gemma4:12b-it-qat'}, {'name': 'llama3:latest'}]}))
    ok, msg = llm.llm_status()
    assert ok and 'gemma4:12b-it-qat' in msg
    assert llm.list_ollama_models() == ['gemma4:12b-it-qat', 'llama3:latest']
    dm.save_settings({'ollama_model': 'llama3'})
    assert llm.llm_status()[0] is True                         # ':latest' implied
    dm.save_settings({'ollama_model': 'mistral:7b'})
    ok, msg = llm.llm_status()
    assert not ok and 'ollama pull mistral:7b' in msg

    def boom(url, timeout):
        raise ConnectionError('down')
    monkeypatch.setattr(llm.requests, 'get', boom)
    ok, msg = llm.llm_status()
    assert not ok and 'Ollama non risponde' in msg

    dm.save_settings({'llm_backend': 'claude'})
    monkeypatch.setenv('ANTHROPIC_API_KEY', 'sk-test-not-real')
    ok, msg = llm.llm_status()
    assert ok and 'sk-test' not in msg
    monkeypatch.delenv('ANTHROPIC_API_KEY')
    assert llm.llm_status()[0] is False


def test_stream_llm_both_backends(data_dir, monkeypatch):
    import sys
    import data_manager as dm
    import llm

    class FakeOllama:
        def __init__(self, host):
            self.host = host

        def chat(self, model, messages, think, stream, options):
            assert stream is True and messages[0]['role'] == 'system'
            return iter([types.SimpleNamespace(message=types.SimpleNamespace(content=c))
                         for c in ('Ciao', '', ' Alex')])
    monkeypatch.setitem(sys.modules, 'ollama', types.SimpleNamespace(Client=FakeOllama))
    dm.save_settings({'llm_backend': 'ollama'})
    assert ''.join(llm.stream_llm('x')) == 'Ciao Alex'

    class FakeStream:
        text_stream = iter(['Forza', ' ', 'Alex'])

        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    class FakeAnthropic:
        def __init__(self):
            self.messages = types.SimpleNamespace(stream=lambda **kw: FakeStream())
    monkeypatch.setitem(sys.modules, 'anthropic', types.SimpleNamespace(Anthropic=FakeAnthropic))
    dm.save_settings({'llm_backend': 'claude'})
    assert ''.join(llm.stream_llm('x')) == 'Forza Alex'


def test_library_helpers(monkeypatch):
    import llm
    monkeypatch.setattr(llm, 'call_llm', lambda p, system_prompt=None:
                        'Ecco: {"chest": 0.6, "triceps": 0.35, "core": 0.02, "foo": 0.5}')
    assert llm.suggest_muscles('Dips', 'weighted_bw') == {'chest': 0.6, 'triceps': 0.35}
    assert llm.enrich_from_page('Dips', 'page') == {'chest': 0.6, 'triceps': 0.35}
    monkeypatch.setattr(llm, 'call_llm', lambda p, system_prompt=None: '{"chest": 0.3}')
    assert llm.enrich_from_page('Dips', 'page') is None          # sum < 0.5
    monkeypatch.setattr(llm, 'call_llm', lambda p, system_prompt=None: 'nessun json')
    assert llm.suggest_muscles('Dips', 'weighted_bw') is None

    seen = {}

    class R:
        text = '<html><body><h1>Dip</h1>\n<p>Target   Triceps</p></body></html>'

        def raise_for_status(self):
            pass

    def fake_get(url, headers=None, timeout=None):
        seen['headers'] = headers
        return R()
    monkeypatch.setattr(llm.requests, 'get', fake_get)
    assert llm.fetch_page_text('https://example.org', max_chars=12) == 'Dip Target T'
    assert 'Chrome' in seen['headers']['User-Agent']
