"""
Profilo > Esercizi: a link pasted in the exercise dialog fills the muscle weights.
llm.muscles_from_exrx is always replaced, so no test reaches ExRx or an LLM.
"""
import pytest

from conftest import open_page

URL = 'https://exrx.net/WeightExercises/PectoralSternal/BBBenchPress'
MUSCLES = {'chest': 0.7, 'shoulders': 0.2, 'triceps': 0.1}


@pytest.fixture
def exrx(monkeypatch):
    """Fake ExRx lookup: records the calls, `result` is what it returns."""
    import types

    import llm
    monkeypatch.setattr(llm, 'llm_status', lambda *a, **k: (False, 'test: backend spento'))
    monkeypatch.setattr(llm, 'list_ollama_models', lambda *a, **k: [])
    fake = types.SimpleNamespace(calls=[], result=(dict(MUSCLES), 'ok'))

    def lookup(name, url):
        fake.calls.append((name, url))
        return fake.result
    monkeypatch.setattr(llm, 'muscles_from_exrx', lookup)
    return fake


class Dialog:
    """The add / edit dialog, driven through app.py."""

    def __init__(self, name=None):
        from streamlit.testing.v1 import AppTest
        from views.profile_common import ns_for
        self.ns = ns_for(name, 'edit')
        self.at = AppTest.from_file('app.py', default_timeout=60)
        self.at.run()
        open_page(self.at, 'views/profile.py')
        self.at.query_params['sez'] = 'esercizi'
        self.at.session_state['pf_dialog'] = {'kind': 'exercise', 'name': name, 'days': []}
        self.run()

    def run(self):
        self.at.run()
        assert not self.at.exception, [e.value for e in self.at.exception]

    def field(self, kind, name):
        return getattr(self.at, kind)(key=f'{self.ns}_{name}')

    def weights(self):
        import library
        w = {m: self.field('number_input', f'mw_{m}').value for m in library.MUSCLE_KEYS}
        return {m: v for m, v in w.items() if v}

    def warnings(self):
        return ' '.join(w.value for w in self.at.warning)


def _record(name):
    import library
    return next((r for r in library.load_exercises_json() if r['name'] == name), None)


def test_pasted_link_fills_the_weights_once(demo_dir, exrx):
    d = Dialog()
    assert d.weights() == {} and exrx.calls == []
    d.field('text_input', 'name').set_value('Panca test')
    d.field('text_input', 'exrx_url').set_value(URL)
    d.run()
    assert d.weights() == MUSCLES
    d.run()
    assert exrx.calls == [('Panca test', URL)]      # not read again on every rerun

    d.field('button', 'save').click()
    d.run()
    rec = _record('Panca test')
    assert rec['muscles'] == MUSCLES
    assert (rec['source'], rec['exrx_url']) == ('exrx', URL)


def test_link_and_save_in_the_same_run(demo_dir, exrx):
    """Pasting the link and clicking "Crea esercizio" straight away still saves the muscles."""
    d = Dialog()
    d.field('text_input', 'name').set_value('Panca test')
    d.field('text_input', 'exrx_url').set_value(URL)
    d.field('button', 'save').click()
    d.run()
    assert _record('Panca test')['muscles'] == MUSCLES


def test_weights_edited_after_the_link_are_kept(demo_dir, exrx):
    d = Dialog()
    d.field('text_input', 'name').set_value('Panca test')
    d.field('text_input', 'exrx_url').set_value(URL)
    d.run()
    d.field('number_input', 'mw_chest').set_value(0.6)
    d.field('number_input', 'mw_triceps').set_value(0.2)
    d.field('button', 'save').click()
    d.run()
    rec = _record('Panca test')
    assert rec['muscles'] == {'chest': 0.6, 'shoulders': 0.2, 'triceps': 0.2}
    assert rec['source'] == 'manual'


def test_failed_read_keeps_the_weights_and_explains(demo_dir, exrx):
    exrx.result = (None, 'page')
    d = Dialog()
    d.field('number_input', 'mw_back').set_value(1.0)
    d.field('text_input', 'exrx_url').set_value(URL)
    d.run()
    d.run()
    assert d.weights() == {'back': 1.0}
    assert "elenco dei muscoli" in d.warnings()     # still there after another rerun
    assert len(exrx.calls) == 1

    exrx.result = (dict(MUSCLES), 'ok')
    d.field('button', 'exrx_btn').click()           # "Rileggi" retries
    d.run()
    assert d.weights() == MUSCLES
    assert "elenco dei muscoli" not in d.warnings()


def test_saved_link_is_read_again_only_on_request(demo_dir, exrx):
    import config
    import library
    library.upsert_exercise({'name': 'Panca test', 'muscles': {'chest': 1.0}, 'source': 'ai',
                             'exrx_url': URL})
    config.reload_exercises()
    d = Dialog('Panca test')
    assert d.weights() == {'chest': 1.0} and exrx.calls == []
    d.field('button', 'exrx_btn').click()
    d.run()
    assert d.weights() == MUSCLES
    d.field('button', 'save').click()
    d.run()
    assert _record('Panca test')['source'] == 'exrx'


@pytest.mark.parametrize('ex_type', ['weighted', 'bodyweight', 'weighted_bw', 'timed', 'excluded'])
def test_link_field_is_there_for_every_type(demo_dir, exrx, ex_type):
    d = Dialog()
    d.field('selectbox', 'type').set_value(ex_type)
    d.run()
    assert d.field('text_input', 'exrx_url').value == ''


@pytest.mark.parametrize('saved,expected', [(URL, URL), ('', 'https://exrx.net/found')])
def test_logger_lookup_prefers_the_saved_link(demo_dir, exrx, monkeypatch, saved, expected):
    import config
    import library
    import llm
    from views import workout_logger
    library.upsert_exercise({'name': 'Panca test', 'exrx_url': saved})
    config.reload_exercises()
    monkeypatch.setattr(llm, 'search_exrx_url', lambda name: 'https://exrx.net/found')
    monkeypatch.setattr(workout_logger.st, 'rerun', lambda: None)
    workout_logger._exrx_lookup('Panca test')
    assert exrx.calls == [('Panca test', expected)]
    assert _record('Panca test')['muscles'] == MUSCLES
    assert _record('Panca test')['exrx_url'] == expected
