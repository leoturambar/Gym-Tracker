"""
Shared helpers for the Profilo page (views/profile.py and views/profile_*.py).

- Flash messages: a toast queued in session_state and shown on the next run, so a
  confirmation survives the st.rerun() that follows every write.
- Dialog state: dialogs are opened through a session_state flag (not through the
  return value of a button), so they survive full reruns and can be driven by
  AppTest; dismissing a dialog clears the flag.
- Page-scoped CSS for the list rows used by the Schede / Esercizi / Peso lists.
- Small Italian labels shared by the tabs.
"""
from __future__ import annotations

import hashlib

import streamlit as st

import library

FLASH_KEY = "pf_flash"
DIALOG_KEY = "pf_dialog"

# Short Italian labels for exercise types (library.TYPE_LABELS_IT are the long ones)
TYPE_SHORT_IT = {
    'weighted':    'Sovraccarico',
    'bodyweight':  'Corpo libero',
    'weighted_bw': 'Corpo libero + zavorra',
    'timed':       'A tempo',
    'excluded':    'Riscaldamento',
}

SOURCE_LABELS_IT = {
    'exrx':   ('ExRx', 'info', 'travel_explore'),
    'manual': ('Manuale', 'neutral', 'edit'),
    'ai':     ('AI', 'accent', 'auto_awesome'),
}

GOAL_OPTIONS = [
    "Ipertrofia (aumento massa muscolare)",
    "Forza (aumento carichi)",
    "Resistenza muscolare",
    "Ricomposizione corporea",
    "Mantenimento",
]


# ── Flash / writes ────────────────────────────────────────────────────────────

def flash(message: str, icon: str = ":material/check_circle:") -> None:
    """Queue a toast for the next run (use before st.rerun or inside callbacks)."""
    st.session_state[FLASH_KEY] = (message, icon)


def show_flash() -> None:
    """Show the queued toast, if any (call once at the top of the page)."""
    item = st.session_state.pop(FLASH_KEY, None)
    if item:
        st.toast(item[0], icon=item[1])


def data_changed() -> None:
    """Invalidate every st.cache_data cache after a write (other pages may cache data)."""
    st.cache_data.clear()


def done(message: str | None = None, icon: str = ":material/check_circle:") -> None:
    """After a write outside callbacks: clear caches, queue the toast, close dialogs, rerun."""
    data_changed()
    if message:
        flash(message, icon)
    close_dialog()
    st.rerun()


# ── Dialog state ──────────────────────────────────────────────────────────────

def open_dialog(kind: str, **payload) -> None:
    """Ask the page to show a dialog of `kind` (rendered at the end of the run)."""
    st.session_state[DIALOG_KEY] = {"kind": kind, **payload}


def close_dialog() -> None:
    st.session_state.pop(DIALOG_KEY, None)


def current_dialog() -> dict | None:
    d = st.session_state.get(DIALOG_KEY)
    return d if isinstance(d, dict) else None


def reset_keys(prefix: str) -> None:
    """Drop every session_state key starting with prefix (fresh form state)."""
    for k in [k for k in st.session_state.keys() if str(k).startswith(prefix)]:
        del st.session_state[k]


def ns_for(name: str | None, extra: str = "") -> str:
    """Stable, key-safe namespace for widgets that edit one object."""
    h = hashlib.md5(f"{name or '__new__'}|{extra}".encode("utf-8")).hexdigest()[:10]
    return f"pfx_{h}"


# ── Labels ────────────────────────────────────────────────────────────────────

def day_label(day: dict) -> str:
    """'D1 · Upper Push' (+ ' · nascosto' for hidden days)."""
    label = f"{day['code']} · {day['name']}"
    return label + " · nascosto" if day.get('hidden') else label


def day_options() -> tuple[list[str], dict]:
    """(day codes, {code: label}) for every day, hidden ones included."""
    days = library.get_effective_days(include_hidden=True)
    return [d['code'] for d in days], {d['code']: day_label(d) for d in days}


def muscle_key_color(key: str) -> str:
    """Colour of a muscle key = colour of the analysis group it counts towards."""
    import ui
    from config import _MUSCLE_KEY_MAP
    return ui.muscle_color(_MUSCLE_KEY_MAP.get(key, ''))


# ── Page CSS ──────────────────────────────────────────────────────────────────
# Never write a less-than sign followed by a letter or "/" in this stylesheet:
# st.html's sanitiser would drop the whole block.

_CSS = """
[class*="st-key-pfrow_"] {
  border-bottom: 1px solid var(--gt-border); padding: .55rem 0 .6rem 0;
}
[class*="st-key-pfrow_"]:last-child { border-bottom: none; }
.gt-pf-item { display: flex; align-items: flex-start; gap: .75rem; min-width: 0; }
.gt-pf-idx {
  flex: none; width: 1.75rem; height: 1.75rem; border-radius: 999px; display: grid; place-items: center;
  font-size: .8rem; font-weight: 650; font-variant-numeric: tabular-nums;
  background: var(--gt-surface-2); color: var(--gt-text-2); margin-top: .1rem;
}
.gt-pf-main { min-width: 0; flex: 1 1 auto; }
.gt-pf-name {
  display: flex; flex-wrap: wrap; align-items: center; gap: .4rem;
  font-weight: 600; font-size: .95rem; color: var(--gt-text); line-height: 1.35;
}
.gt-pf-meta { font-size: .82rem; color: var(--gt-text-2); line-height: 1.45; margin-top: .15rem; }
.gt-pf-meta .gt-mdot { margin-right: .6rem; }
.gt-pf-item.is-muted .gt-pf-name { color: var(--gt-text-2); font-weight: 500; }
.gt-pf-item.is-muted .gt-pf-idx { opacity: .6; }
.gt-pf-split {
  display: flex; gap: 2px; height: 6px; border-radius: 999px; overflow: hidden;
  background: var(--gt-track); margin-top: .45rem; max-width: 420px;
}
.gt-pf-split i { display: block; height: 100%; }
.gt-pf-kg { font-weight: 650; font-variant-numeric: tabular-nums; color: var(--gt-text); }
.gt-pf-sum { display: flex; flex-wrap: wrap; align-items: center; gap: .5rem; }
.gt-pf-daycard-title { font-size: 1.2rem; font-weight: 700; letter-spacing: -0.015em; color: var(--gt-text); }
.gt-pf-daycard-sub { font-size: .9rem; color: var(--gt-text-2); margin-top: .1rem; }
.gt-pf-badges { display: flex; flex-wrap: wrap; gap: .35rem; margin-top: .5rem; }
"""


def inject_page_css() -> None:
    st.html(f"<style>{_CSS}</style>")
