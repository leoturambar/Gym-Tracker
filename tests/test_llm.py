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
    # real answer of the local model: a repeated key, then a second "corrected" object
    monkeypatch.setattr(llm, 'call_llm', lambda p, system_prompt=None:
                        '```json\n{"back": 0.7, "chest": 0.2, "shoulders": 0.05, "back": 0.05}\n'
                        '```\n*Correction:*\n```json\n{"back": 0.6, "chest": 0.4}\n```')
    expected = {'back': 0.75, 'chest': 0.2, 'shoulders': 0.05}
    assert llm.enrich_from_page('Pullover', 'page') == expected
    assert llm.suggest_muscles('Pullover', 'weighted') == expected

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
    # requests cannot decode brotli without an extra package: asking for it returns garbage
    assert 'br' not in seen['headers']['Accept-Encoding'].replace(' ', '').split(',')


EXRX_PAGE = '''<html><head><script>var ad = "Muscles Target Ads";</script>
<style>.x { color: red }</style></head><body><!-- Muscles Target Old -->
<script>%s</script><h1>Bench Press</h1><p>Comments Target muscle &amp; grip.</p>
<h2>Muscles</h2><p><strong>Target</strong></p><ul><li>Pectoralis Major, Sternal</li></ul>
<p>Synergists</p><ul><li>Deltoid, Anterior</li><li>Triceps Brachii</li></ul>
<p>Dynamic Stabilizers</p><ul><li>Biceps Brachii</li></ul>
<p>Stabilizers</p><ul><li>Trapezius, Upper</li></ul>
<p><a>Exercise Directory</a> | Chest Exercises</p></body></html>''' % ('x();' * 5000)


@pytest.fixture
def exrx_page(monkeypatch):
    """Serve a page whose muscle list sits after 20,000 characters of ad scripts."""
    import llm
    page = types.SimpleNamespace(text=EXRX_PAGE, raise_for_status=lambda: None)
    monkeypatch.setattr(llm.requests, 'get', lambda url, headers=None, timeout=None: page)
    return page


def test_muscles_from_exrx_reads_only_the_muscle_list(exrx_page, monkeypatch):
    """Known muscles need no LLM; stabilizers get no share; weights sum to exactly 1."""
    import llm
    monkeypatch.setattr(llm, 'call_llm', lambda *a, **k: pytest.fail('LLM not needed'))
    muscles, status = llm.muscles_from_exrx('Panca', 'exrx.net/WeightExercises/X/BBBenchPress')
    assert status == 'ok'
    assert muscles == {'chest': 0.58, 'shoulders': 0.21, 'triceps': 0.21}


def test_unknown_target_falls_back_to_the_llm(exrx_page, monkeypatch):
    import llm
    prompts = []

    def fake_llm(prompt, system_prompt=None):
        prompts.append(prompt)
        return '{"back": 0.7, "shoulders": 0.2, "core": 0.05}'
    monkeypatch.setattr(llm, 'call_llm', fake_llm)
    exrx_page.text = EXRX_PAGE.replace('Pectoralis Major, Sternal', 'Splenius')
    muscles, status = llm.muscles_from_exrx('Collo', 'exrx.net/WeightExercises/X/Y')
    assert status == 'ok' and sum(muscles.values()) == pytest.approx(1.0)
    assert prompts[0].endswith('Muscle list:\nTarget Splenius; Synergists '
                               'Deltoid, Anterior; Triceps Brachii;')


# Muscle lists copied from ExRx pages: 1 target, 0.35 helpers of the movement, 0.1 the others
@pytest.mark.parametrize('section,expected', [
    ('Target Latissimus Dorsi; Synergists Brachialis; Biceps Brachii; Teres Major; '
     'Deltoid, Posterior; Coracobrachialis; Trapezius, Lower; Pectoralis Minor;',
     {'back': 1.0, 'biceps': 0.35, 'shoulders': 0.1}),
    ('Target Quadriceps; Synergists Gluteus Maximus; Adductor Magnus; Soleus;',
     {'quads': 1.0, 'glutes': 0.35, 'adductors': 0.35, 'calves': 0.1}),
    ('Target Hamstrings; Synergists Gastrocnemius; Gracilis; Sartorius; Popliteus;',
     {'hamstrings': 1.0, 'calves': 0.1}),
    ('Target Adductors, Hip; Synergists Pectineus; Gracilis;', {'adductors': 1.0}),
    ('Target Hip Abductors (listed below); Synergists Gluteus Medius; Piriformis;',
     {'glutes': 1.0}),
    # rear delts are helped by the back, the other heads by the triceps
    ('Target Deltoid, Posterior; Synergists Infraspinatus; Deltoid, Lateral; Brachialis;',
     {'shoulders': 1.0, 'back': 0.35, 'biceps': 0.1}),
    ('Target Deltoid, Anterior; Synergists Triceps Brachii; Trapezius, Middle;',
     {'shoulders': 1.0, 'triceps': 0.35, 'back': 0.1}),
    # the hips help the lower back, not the obliques
    ('Target Erector Spinae; Synergists Gluteus Maximus; Hamstrings; Adductor Magnus;',
     {'core': 1.0, 'glutes': 0.35, 'hamstrings': 0.35, 'adductors': 0.1}),
    ('Target (see comments) Obliques; Synergists Gluteus medius; Iliocastalis lumborum;',
     {'core': 1.0, 'glutes': 0.1}),
    ('Target Triceps Brachii; Synergists None;', {'triceps': 1.0}),
    ('Target Splenius; Synergists Trapezius, Upper;', {}),
])
def test_exrx_scores(section, expected):
    import llm
    assert llm.exrx_scores(section) == expected


def test_to_weights_shares_out_what_it_drops():
    import llm
    scores = llm.exrx_scores('Target Erector Spinae; Synergists Gluteus Maximus; Adductor '
                             'Magnus; Quadriceps; Hamstrings (top half); Soleus;')
    assert llm._to_weights(scores) == {'core': 0.49, 'glutes': 0.17, 'quads': 0.17,
                                       'hamstrings': 0.17}


def test_muscle_keys_and_groups_agree():
    """Every key has a label, an analysis group of its own and a way back from the group."""
    import config
    import library
    import llm
    import ui
    assert set(llm._MUSCLE_KEYS) == set(library.MUSCLE_KEYS) == set(library.MUSCLE_KEY_LABELS)
    assert library.MUSCLE_KEY_LABELS == config._MUSCLE_KEY_MAP
    assert library._IT_TO_KEY == {v: k for k, v in config._MUSCLE_KEY_MAP.items()}
    assert set(config._MUSCLE_KEY_MAP.values()) == set(config.MUSCLES)
    assert ui._FALLBACK_MUSCLES == config.MUSCLES
    assert {g for gs in config._DEFAULT_EX_MUSCLES.values() for g in gs} <= set(config.MUSCLES)
    # colour + hatch tells every muscle apart; no more hues than the validated palette has
    looks = {(ui.muscle_color(m), ui.muscle_pattern(m)['shape']) for m in config.MUSCLES}
    assert len(looks) == len(config.MUSCLES)
    assert len(config.MUSCLES) - len(ui._SHARED_HUE) == len(ui._LIGHT['SERIES'])
    # Plotly's default fillmode would draw a hatched bar without its own colour
    assert all(ui.muscle_pattern(m)['fillmode'] == 'overlay' for m in ui._SHARED_HUE)


def test_muscles_from_exrx_never_guesses(exrx_page, monkeypatch):
    """Without a readable muscle list the LLM is not called: it would guess from the name."""
    import llm
    url = 'https://exrx.net/WeightExercises/X/Y'
    calls = []
    monkeypatch.setattr(llm, 'call_llm', lambda p, system_prompt=None: calls.append(p) or 'boh')
    assert llm.muscles_from_exrx('Panca', 'https://example.org/x') == (None, 'url')
    exrx_page.text = '<h1>Page Not Found</h1>'
    assert llm.muscles_from_exrx('Panca', url) == (None, 'page')
    exrx_page.text = ''
    assert llm.muscles_from_exrx('Panca', url) == (None, 'download')
    assert calls == []
    exrx_page.text = EXRX_PAGE.replace('Pectoralis Major, Sternal', 'Splenius')
    assert llm.muscles_from_exrx('Panca', url) == (None, 'llm')
    assert len(calls) == 1


@pytest.mark.parametrize('url,expected', [
    (' https://exrx.net/WeightExercises/A/B ', 'https://exrx.net/WeightExercises/A/B'),
    ('www.exrx.net/WeightExercises/A/B', 'https://www.exrx.net/WeightExercises/A/B'),
    ('https://exrx.net/', None), ('https://notexrx.net/a', None),
    ('https://exrx.net.example.org/a', None), ('ftp://exrx.net/a', None),
    ('panca piana', None), ('http://[bad', None), ('', None), (None, None),
])
def test_normalize_exrx_url(url, expected):
    import llm
    assert llm.normalize_exrx_url(url) == expected
