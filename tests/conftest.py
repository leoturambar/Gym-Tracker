"""
Shared fixtures. GYM_DATA_DIR is pointed at a throw-away folder BEFORE any
project module is imported, so the tests never read or write the real data/.
"""
import importlib.util
import os
import shutil
import sys
import tempfile

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
_BOOT_DIR = tempfile.mkdtemp(prefix='gymtracker_boot_')
os.environ['GYM_DATA_DIR'] = _BOOT_DIR
if ROOT not in sys.path:
    sys.path.insert(0, ROOT)

import pytest  # noqa: E402

DEMO_END = '2026-12-14'   # fixed end date: the demo dataset is fully deterministic


def load_generator():
    """scripts/make_demo_data.py as a module (scripts/ is not a package)."""
    path = os.path.join(ROOT, 'scripts', 'make_demo_data.py')
    spec = importlib.util.spec_from_file_location('make_demo_data', path)
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _use(monkeypatch, folder):
    monkeypatch.setenv('GYM_DATA_DIR', str(folder))
    import config
    config.reload_exercises()


@pytest.fixture
def data_dir(tmp_path, monkeypatch):
    """Empty data folder for one test (no exercises.json: config.py fallbacks only)."""
    d = tmp_path / 'data'
    d.mkdir()
    _use(monkeypatch, d)
    return d


@pytest.fixture(scope='session')
def demo_root(tmp_path_factory):
    """Demo dataset generated once per test session (treat as read-only)."""
    from datetime import date
    out = tmp_path_factory.mktemp('demo_root')
    before = os.environ.get('GYM_DATA_DIR')
    load_generator().generate(str(out), seed=7, end=date.fromisoformat(DEMO_END))
    os.environ['GYM_DATA_DIR'] = before
    return out


@pytest.fixture
def demo_dir(demo_root, tmp_path, monkeypatch):
    """Private copy of the demo dataset for one test (safe to modify)."""
    d = tmp_path / 'demo'
    shutil.copytree(demo_root, d)
    _use(monkeypatch, d)
    return d


@pytest.fixture
def demo_df(demo_dir):
    """Demo sessions enriched with bodyweight."""
    import data_manager as dm
    import metrics
    return metrics.enrich_with_bodyweight(dm.load_sessions())


# Page file → url_path given in app.py's st.navigation. AppTest.switch_page hashes the
# FILE name ("analysis"), but pages with an Italian url_path are registered under that
# path ("analisi"), so a plain switch_page silently keeps running the default page (Oggi).
PAGE_URLS = {
    'views/today.py': '',
    'views/workout.py': 'allenamento',
    'views/sport.py': 'sport',
    'views/analysis.py': 'analisi',
    'views/coach.py': 'coach',
    'views/profile.py': 'profilo',
}


def open_page(at, page_path: str):
    """Point an AppTest at a page of app.py (call .run() afterwards)."""
    from streamlit.util import calc_md5
    at.switch_page(page_path)
    url = PAGE_URLS.get(page_path)
    if url:
        at._page_hash = calc_md5(url)
    return at
