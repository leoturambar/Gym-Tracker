"""
Data-folder resolution shared by every module.

All personal data lives in one folder: the GYM_DATA_DIR environment variable
when set (demo data, tests, screenshots), otherwise <project root>/data.
Paths are resolved at call time, so changing GYM_DATA_DIR (e.g. in tests)
takes effect immediately for every module.
"""
import os
import tempfile

PROJECT_ROOT = os.path.dirname(os.path.abspath(__file__))


def data_dir() -> str:
    """Absolute path of the active data folder (GYM_DATA_DIR or <project>/data)."""
    env = os.environ.get('GYM_DATA_DIR')
    if env and env.strip():
        return os.path.abspath(os.path.expanduser(env.strip()))
    return os.path.join(PROJECT_ROOT, 'data')


def data_path(name: str) -> str:
    """Absolute path of a file inside the active data folder."""
    return os.path.join(data_dir(), name)


def ensure_data_dir() -> str:
    """Create the data folder if missing and return its path."""
    d = data_dir()
    os.makedirs(d, exist_ok=True)
    return d


def write_text_atomic(path: str, text: str, encoding: str = 'utf-8'):
    """
    Write a text file atomically (temp file in the same folder + os.replace),
    so a crash mid-write never leaves a truncated data file behind.
    """
    folder = os.path.dirname(os.path.abspath(path))
    os.makedirs(folder, exist_ok=True)
    fd, tmp = tempfile.mkstemp(prefix='.tmp_', dir=folder)
    try:
        with os.fdopen(fd, 'w', encoding=encoding, newline='') as f:
            f.write(text)
        os.replace(tmp, path)
    except BaseException:
        try:
            os.remove(tmp)
        except OSError:
            pass
        raise


def __getattr__(name):
    # `paths.DATA_DIR` always reflects the current GYM_DATA_DIR
    # (note: `from paths import DATA_DIR` snapshots the value at import time).
    if name == 'DATA_DIR':
        return data_dir()
    raise AttributeError(f"module 'paths' has no attribute {name!r}")
