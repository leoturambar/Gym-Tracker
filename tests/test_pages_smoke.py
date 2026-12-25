"""
Smoke test: every page of app.py renders without an exception, on the demo dataset
and on an empty data folder, and really is the page asked for (see conftest.open_page).
"""
import pytest

from conftest import open_page

APP = 'app.py'
PAGES = [
    ('views/today.py', None),          # title is the greeting
    ('views/workout.py', 'Allenamento'),
    ('views/sport.py', 'Sport'),
    ('views/analysis.py', 'Analisi'),
    ('views/coach.py', 'Coach'),
    ('views/profile.py', 'Profilo'),
]


@pytest.fixture
def no_llm(monkeypatch):
    """The Coach page checks the LLM backend: never reach a real one in tests."""
    import llm
    monkeypatch.setattr(llm, 'llm_status', lambda *a, **k: (False, 'test: backend spento'))
    monkeypatch.setattr(llm, 'list_ollama_models', lambda *a, **k: [])


def _html_text(at) -> str:
    return ' '.join(getattr(n.proto, 'body', '') for n in at.get('html'))


def _render(page):
    from streamlit.testing.v1 import AppTest
    at = AppTest.from_file(APP, default_timeout=120)
    at.run()
    open_page(at, page).run()
    assert not at.exception, [e.value for e in at.exception]
    return at


@pytest.mark.parametrize('page,title', PAGES)
def test_page_renders_on_demo_data(demo_dir, no_llm, page, title):
    at = _render(page)
    if title:
        assert f'aria-level="1">{title}<' in _html_text(at)


@pytest.mark.parametrize('page,title', PAGES)
def test_page_renders_on_empty_folder(data_dir, no_llm, page, title):
    at = _render(page)
    if title:
        assert f'aria-level="1">{title}<' in _html_text(at)


def test_analysis_compares_with_reference_by_default(demo_dir):
    """The % of reference is on when Analisi opens, off when there is no bodyweight."""
    from streamlit.testing.v1 import AppTest
    for has_bw in (True, False):
        if not has_bw:
            (demo_dir / 'bodyweight.csv').unlink()
        at = AppTest.from_file('app.py', default_timeout=60)
        at.run()
        open_page(at, 'views/analysis.py').run()
        assert not at.exception
        assert at.toggle(key='an_ref').value is True
        assert at.toggle(key='an_ref').disabled is not has_bw
        assert any('% del riferimento' in m.value for m in at.markdown) is has_bw
