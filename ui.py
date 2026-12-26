"""
Shared design system for every page of the app.

What lives here (and only here):
- inject_css(): the single <style> block that turns Streamlit into the product look
  (layout, cards, metrics, tabs, buttons, HTML components below).
- Colour tokens for the current light/dark mode: read them as module attributes at
  render time (`ui.ACCENT`, `ui.SERIES`, ...). They are resolved on every access from
  `st.context.theme.type`, so never copy them into module-level constants of a module
  that is imported once (`from ui import SERIES` is fine inside a page script, which
  re-runs every time).
- Chart helpers: style_fig() / plot() so every Plotly chart looks the same.
- Italian formatting: numbers with decimal comma, dates, relative times, durations.
- HTML components (page header, section, KPI tiles, badges, chips, empty state,
  progress ring, week strip, bar list, callout) rendered with st.html. Every
  user-supplied string is escaped with html.escape.

CSS class conventions: every custom class is prefixed `gt-`. Keyed containers get a
`st-key-<key>` class from Streamlit; the prefixes `card_`, `cardhero_`, `cardsubtle_`,
`gtempty_`, `desktoponly_` and `mobileonly_` are reserved for the helpers below.
"""
from __future__ import annotations

import hashlib
import html
import math
import numbers
import re
from datetime import date, datetime, timedelta
from pathlib import Path

import pandas as pd
import streamlit as st

STATIC_DIR = Path(__file__).resolve().parent / "static"
FAVICON = str(STATIC_DIR / "favicon.png")

FONT = "Inter, -apple-system, 'Segoe UI', Roboto, sans-serif"

# ── Colour tokens ─────────────────────────────────────────────────────────────
# Validated categorical palette, fixed order = config.MUSCLES order, never cycled. Eight
# hues are the most that stay distinguishable: the muscles in _SHARED_HUE reuse the hue of
# the group next to them plus a hatch (muscle_pattern), never a ninth colour.
# Same hues stepped for the dark surface. Status colours are mode-independent and
# must always be paired with an icon + label.

_STATUS = {
    "GOOD":    "#0aac23",
    "WARN":    "#fbb315",
    "SERIOUS": "#f18a59",
    "CRIT":    "#dc3c3d",
}
_SEQ_RAMP = ["#cce3fd", "#9dc8f7", "#6aabf1", "#338ced", "#2370cd", "#1757ac", "#0e3d7e"]

_LIGHT = {
    "ACCENT":      "#d9480f",
    "ACCENT_TEXT": "#b93a0a",   # accent for small text: >= 4.5:1 on the light surfaces
    "ON_ACCENT":   "#ffffff",   # text/icons drawn on an accent fill
    "BG":          "#f6f6f4",
    "SURFACE":     "#ffffff",   # cards, hover labels, gaps between stacked bars
    "SURFACE2":    "#eeeeea",
    "BORDER":      "#e3e3de",
    "TEXT":        "#16161a",
    "TEXT2":       "#5c5c63",
    "MUTED":       "#898781",   # comparison / previous-period marks
    "GRID":        "#e9e9e4",   # hairline chart grid
    "TRACK":       "#ebebe6",   # empty part of meters and rings, rest days
    "INFO":        "#257de0",
    "SPORT":       "#257de0",
    "SERIES": ["#257de0", "#f47230", "#00b894", "#f2a600",
               "#ee7fac", "#008a17", "#6a4ce2", "#ec4647"],
    "SEQ": list(_SEQ_RAMP),     # low → high values, light → dark
    "SHADOW": "0 1px 2px rgba(22,22,26,.05), 0 2px 10px rgba(22,22,26,.04)",
    **_STATUS,
}

_DARK = {
    "ACCENT":      "#ff6b35",
    "ACCENT_TEXT": "#ff7a47",
    "ON_ACCENT":   "#0c0c0e",
    "BG":          "#0c0c0e",
    "SURFACE":     "#151518",
    "SURFACE2":    "#1d1d21",
    "BORDER":      "#2a2a30",
    "TEXT":        "#f2f2f3",
    "TEXT2":       "#9d9da6",
    "MUTED":       "#898781",
    "GRID":        "#232328",
    "TRACK":       "#25252b",
    "INFO":        "#338ced",
    "SPORT":       "#338ced",
    "SERIES": ["#338ced", "#e76624", "#00a888", "#d28e05",
               "#e24d8b", "#0aac23", "#9887ef", "#eb6263"],
    "SEQ": list(reversed(_SEQ_RAMP)),   # low → high values: recedes into the dark surface
    "SHADOW": "none",
    **_STATUS,
}

# Old name kept as an alias: calendar "rest" cells.
_ALIASES = {"REST": "TRACK", "GYM": "ACCENT"}

# Fallback muscle order, identical to config.MUSCLES; used only when config has not
# been imported (e.g. the UI gallery), so ui.py never triggers a data read itself.
_FALLBACK_MUSCLES = ['Petto', 'Spalle', 'Tricipiti', 'Quadricipiti', 'Polpacci', 'Adduttori',
                     'Core', 'Femorali', 'Glutei', 'Schiena', 'Bicipiti']

# Muscle → (group whose hue it shares, Plotly pattern shape that tells it apart)
_SHARED_HUE = {'Polpacci': ('Quadricipiti', '/'), 'Adduttori': ('Quadricipiti', 'x'),
               'Glutei': ('Femorali', '/')}

IT_MONTHS = ['gennaio', 'febbraio', 'marzo', 'aprile', 'maggio', 'giugno', 'luglio',
             'agosto', 'settembre', 'ottobre', 'novembre', 'dicembre']
IT_MONTHS_SHORT = ['gen', 'feb', 'mar', 'apr', 'mag', 'giu',
                   'lug', 'ago', 'set', 'ott', 'nov', 'dic']
IT_WEEKDAYS = ['lunedì', 'martedì', 'mercoledì', 'giovedì', 'venerdì', 'sabato', 'domenica']
IT_WEEKDAYS_SHORT = ['lun', 'mar', 'mer', 'gio', 'ven', 'sab', 'dom']
IT_WEEKDAY_LETTERS = ['L', 'M', 'M', 'G', 'V', 'S', 'D']


def is_dark() -> bool:
    """True when the app is currently rendered with the dark theme."""
    try:
        return getattr(st.context.theme, "type", None) == "dark"
    except Exception:
        return False


def palette() -> dict:
    """All colour tokens for the current mode (a fresh copy, safe to mutate)."""
    base = _DARK if is_dark() else _LIGHT
    return {k: (list(v) if isinstance(v, list) else v) for k, v in base.items()}


def __getattr__(name: str):
    # Module-level colour tokens (ui.ACCENT, ui.SERIES, ...) resolved per access,
    # so they always follow the current light/dark mode.
    key = _ALIASES.get(name, name)
    # Only colour tokens read the theme: other lookups (e.g. Streamlit's file watcher
    # probing `__path__` outside any script run) must not touch st.context.
    if key not in _LIGHT:
        raise AttributeError(f"module 'ui' has no attribute {name!r}")
    base = _DARK if is_dark() else _LIGHT
    if key in base:
        v = base[key]
        return list(v) if isinstance(v, list) else v
    raise AttributeError(f"module 'ui' has no attribute {name!r}")


def __dir__():
    return sorted(list(globals()) + list(_LIGHT) + list(_ALIASES))


def rgba(hex_color: str, alpha: float) -> str:
    """'#rrggbb' + alpha → 'rgba(r,g,b,a)' (for Plotly fills and translucent marks)."""
    h = hex_color.lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    r, g, b = (int(h[i:i + 2], 16) for i in (0, 2, 4))
    return f"rgba({r},{g},{b},{alpha:g})"


def _muscle_order() -> list:
    import sys
    cfg = sys.modules.get("config")
    order = getattr(cfg, "MUSCLES", None)
    return list(order) if order else list(_FALLBACK_MUSCLES)


def muscle_color(muscle: str) -> str:
    """Fixed palette slot for a muscle (config.MUSCLES order); MUTED if unknown."""
    muscle = _SHARED_HUE.get(muscle, (muscle,))[0]
    order = [m for m in _muscle_order() if m not in _SHARED_HUE]
    series = palette()["SERIES"]
    try:
        return series[order.index(muscle) % len(series)]
    except ValueError:
        return palette()["MUTED"]


def muscle_pattern(muscle: str) -> dict:
    """Plotly marker.pattern of a muscle: a hatch when it shares its hue, else solid.
    Needed wherever colour is the only thing telling two muscles apart (stacked bars).
    "overlay" keeps the bar colour under the hatch: Plotly's default leaves it transparent."""
    shape = _SHARED_HUE.get(muscle, ("", ""))[1]
    return dict(shape=shape, fillmode="overlay", fgcolor=palette()["SURFACE"], fgopacity=1,
                size=6, solidity=0.3)


def muscle_colors() -> dict:
    """{muscle: colour} for every muscle — handy for Plotly color_discrete_map."""
    return {m: muscle_color(m) for m in _muscle_order()}


# Sports take palette slots by all-time minutes (rank 0 = most practised), the same on
# every page. Slot 1 (orange) is skipped: orange means "gym" across the app.
SPORT_SLOTS = (0, 2, 3, 4, 6, 5, 7)


def sport_color(rank: int | None) -> str:
    """Colour of the sport at this all-time rank; MUTED beyond the slots (or None)."""
    if rank is None or rank < 0 or rank >= len(SPORT_SLOTS):
        return palette()["MUTED"]
    return palette()["SERIES"][SPORT_SLOTS[rank]]


def tone_color(tone: str) -> str:
    """Hex colour for a tone name: good / warn / serious / crit / info / accent / neutral."""
    p = palette()
    return {
        "good": p["GOOD"], "warn": p["WARN"], "serious": p["SERIOUS"],
        "crit": p["CRIT"], "bad": p["CRIT"], "info": p["INFO"],
        "accent": p["ACCENT"],
    }.get(tone, p["MUTED"])


# ── CSS ───────────────────────────────────────────────────────────────────────

def _css_vars(p: dict) -> str:
    return (
        f"--gt-accent:{p['ACCENT']};--gt-accent-text:{p['ACCENT_TEXT']};"
        f"--gt-on-accent:{p['ON_ACCENT']};--gt-bg:{p['BG']};--gt-surface:{p['SURFACE']};"
        f"--gt-surface-2:{p['SURFACE2']};--gt-border:{p['BORDER']};--gt-text:{p['TEXT']};"
        f"--gt-text-2:{p['TEXT2']};--gt-muted:{p['MUTED']};--gt-track:{p['TRACK']};"
        f"--gt-info:{p['INFO']};--gt-sport:{p['SPORT']};--gt-good:{p['GOOD']};"
        f"--gt-warn:{p['WARN']};--gt-serious:{p['SERIOUS']};--gt-crit:{p['CRIT']};"
        f"--gt-shadow:{p['SHADOW']};"
    )


_CARD_KEYS = ('.stVerticalBlock[class*="st-key-card_"]',
              '.stVerticalBlock[class*="st-key-cardhero_"]',
              '.stVerticalBlock[class*="st-key-cardsubtle_"]')
_CARDS = ", ".join(_CARD_KEYS)

_BASE_CSS = """
/* ── Layout ─────────────────────────────────────────────────────────── */
.stMainBlockContainer.block-container {
  max-width: 1280px; padding: 5rem 2rem 4rem 2rem;
}
.stApp { -webkit-font-smoothing: antialiased; -moz-osx-font-smoothing: grayscale; }
header.stAppHeader {
  background: color-mix(in srgb, var(--gt-bg) 84%, transparent);
  -webkit-backdrop-filter: saturate(1.6) blur(14px); backdrop-filter: saturate(1.6) blur(14px);
  border-bottom: 1px solid var(--gt-border);
}
[data-testid="stTopNavLink"] { font-weight: 500; }

/* clutter */
[data-testid="stAppDeployButton"], footer, #stDecoration,
[data-testid="stHeaderActionElements"] { display: none !important; }

/* headings */
.stHeading h1, .stHeading h2 { letter-spacing: -0.02em; }
.stHeading h3, .stHeading h4 { letter-spacing: -0.01em; }

/* ── Cards (ui.card) ────────────────────────────────────────────────── */
__CARDS__ { border-radius: var(--gt-radius); padding: 1.1rem 1.25rem; }
.stVerticalBlock[class*="st-key-card_"] { background: var(--gt-surface); box-shadow: var(--gt-shadow); }
.stVerticalBlock[class*="st-key-cardhero_"] {
  background: linear-gradient(140deg, color-mix(in srgb, var(--gt-accent) 12%, var(--gt-surface)) 0%,
              var(--gt-surface) 64%);
  border-color: color-mix(in srgb, var(--gt-accent) 30%, var(--gt-border));
  box-shadow: var(--gt-shadow);
}
.stVerticalBlock[class*="st-key-cardsubtle_"] { background: color-mix(in srgb, currentColor 3%, transparent); }

/* ── Metrics ────────────────────────────────────────────────────────── */
[data-testid="stMetricLabel"] p, [data-testid="stMetricLabel"] {
  font-size: .74rem; font-weight: 600; letter-spacing: .06em; text-transform: uppercase;
  color: var(--gt-text-2);
}
[data-testid="stMetricValue"] { font-variant-numeric: tabular-nums; letter-spacing: -0.02em; }
[data-testid="stMetricDelta"] { font-weight: 600; }

/* ── Tabs, segmented controls, pills ────────────────────────────────── */
[data-testid="stTabs"] [data-baseweb="tab-list"] { gap: 1.25rem; }
[data-testid="stTabs"] [data-baseweb="tab"] p { font-weight: 500; font-size: .95rem; }
[data-testid="stTabs"] [data-baseweb="tab"][aria-selected="true"] p { font-weight: 650; }
[data-testid="stTabs"] [data-baseweb="tab-highlight"] { height: 2px; border-radius: 2px; }
[data-testid="stButtonGroup"] button { min-height: 2.4rem; }
[data-testid="stButtonGroup"] button p { font-weight: 500; }
button[data-testid="stBaseButton-segmented_controlActive"] p,
button[data-testid="stBaseButton-pillsActive"] p { font-weight: 650; }

/* ── Buttons ────────────────────────────────────────────────────────── */
[data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button,
[data-testid="stDownloadButton"] button, [data-testid="stPopover"] button {
  min-height: 2.5rem; font-weight: 500;
}
button[data-testid="stBaseButton-primary"], button[data-testid="stBaseButton-primaryFormSubmit"],
button[data-testid="stBaseButton-primary"]:hover, button[data-testid="stBaseButton-primaryFormSubmit"]:hover,
button[data-testid="stBaseButton-primary"]:active, button[data-testid="stBaseButton-primaryFormSubmit"]:active,
button[data-testid="stBaseButton-primary"]:focus, button[data-testid="stBaseButton-primaryFormSubmit"]:focus {
  color: var(--gt-on-accent); font-weight: 600;
}
button[data-testid^="stBaseButton-primary"] p { color: inherit; font-weight: 600; }

/* ── Expanders, dialogs, alerts, toasts ─────────────────────────────── */
[data-testid="stExpander"] details { background: var(--gt-surface); border-radius: var(--gt-radius-sm); }
[data-testid="stExpander"] summary p { font-weight: 500; }
[data-testid="stExpander"] summary:hover p { color: var(--gt-accent-text); }
[data-testid="stAlertContainer"] { border-radius: var(--gt-radius-sm); }
[data-testid="stToast"] { border-radius: var(--gt-radius-sm); }
div[role="dialog"] { border-radius: var(--gt-radius); }
[data-testid="stDataFrame"] { border-radius: var(--gt-radius-sm); }

/* ── Icons ──────────────────────────────────────────────────────────── */
.gt-icon {
  font-family: 'Material Symbols Rounded'; font-weight: normal; font-style: normal;
  font-size: 1.15em; line-height: 1; letter-spacing: normal; text-transform: none;
  display: inline-block; white-space: nowrap; word-wrap: normal; direction: ltr;
  font-feature-settings: 'liga'; -webkit-font-feature-settings: 'liga';
  -webkit-font-smoothing: antialiased; vertical-align: middle; user-select: none; flex: none;
}
.gt-dot { display: inline-block; width: .6rem; height: .6rem; border-radius: 999px; flex: none; }

/* tones: set --gt-tone, consumers mix it with the text colour for legible text */
.gt-tone-neutral { --gt-tone: var(--gt-text-2); }
.gt-tone-accent  { --gt-tone: var(--gt-accent); }
.gt-tone-good    { --gt-tone: var(--gt-good); }
.gt-tone-warn    { --gt-tone: var(--gt-warn); }
.gt-tone-serious { --gt-tone: var(--gt-serious); }
.gt-tone-crit    { --gt-tone: var(--gt-crit); }
.gt-tone-info    { --gt-tone: var(--gt-info); }

/* ── Page header & section ──────────────────────────────────────────── */
.gt-page-header { margin: 0 0 .25rem 0; }
.gt-eyebrow {
  font-size: .75rem; font-weight: 650; letter-spacing: .08em; text-transform: uppercase;
  color: var(--gt-accent-text); margin-bottom: .35rem;
}
.gt-title {
  font-size: 2.15rem; font-weight: 750; letter-spacing: -0.03em; line-height: 1.12;
  color: var(--gt-text); margin: 0;
}
.gt-subtitle { font-size: 1.02rem; line-height: 1.5; color: var(--gt-text-2); margin-top: .45rem; max-width: 62ch; }

.gt-section { display: flex; align-items: center; gap: .65rem; margin-top: .75rem; }
__CARDS_FIRST__ { margin-top: 0; }
.gt-section-icon {
  width: 2rem; height: 2rem; border-radius: .6rem; display: grid; place-items: center; flex: none;
  background: color-mix(in srgb, var(--gt-accent) 12%, transparent); color: var(--gt-accent-text);
}
.gt-section-icon .gt-icon { font-size: 1.2rem; }
.gt-section-title { font-size: 1.15rem; font-weight: 650; letter-spacing: -0.01em; line-height: 1.3; color: var(--gt-text); }
.gt-section-caption { font-size: .875rem; line-height: 1.45; color: var(--gt-text-2); margin-top: .1rem; }

/* ── KPI tiles ──────────────────────────────────────────────────────── */
.gt-tiles { display: grid; grid-template-columns: repeat(auto-fit, minmax(150px, 1fr)); gap: .75rem; }
.gt-tile {
  background: var(--gt-surface); border: 1px solid var(--gt-border); border-radius: var(--gt-radius);
  padding: .95rem 1.1rem; min-width: 0; box-shadow: var(--gt-shadow);
}
.gt-tile-label {
  display: flex; align-items: center; gap: .35rem; font-size: .72rem; font-weight: 650;
  letter-spacing: .06em; text-transform: uppercase; color: var(--gt-text-2);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-tile-label .gt-icon { font-size: 1.05rem; color: var(--gt-accent-text); }
.gt-tile-value {
  font-size: 1.7rem; font-weight: 650; letter-spacing: -0.025em; line-height: 1.15; margin-top: .4rem;
  color: var(--gt-text); font-variant-numeric: tabular-nums;
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-tile-unit { font-size: .95rem; font-weight: 500; letter-spacing: 0; color: var(--gt-text-2); margin-left: .2rem; }
.gt-tile-foot { display: flex; flex-wrap: wrap; align-items: center; gap: .4rem; margin-top: .45rem; }
.gt-delta {
  display: inline-flex; align-items: center; gap: .1rem; font-size: .78rem; font-weight: 650;
  padding: .12rem .45rem .12rem .3rem; border-radius: 999px; font-variant-numeric: tabular-nums;
  background: color-mix(in srgb, var(--gt-tone) 14%, transparent);
  color: color-mix(in srgb, var(--gt-tone) 62%, var(--gt-text));
}
.gt-delta.gt-delta-plain { padding-left: .45rem; }
.gt-delta .gt-icon { font-size: 1rem; }
.gt-tile-sub { font-size: .8rem; color: var(--gt-text-2); line-height: 1.35; }

/* ── Badges & chips ─────────────────────────────────────────────────── */
.gt-badge {
  display: inline-flex; align-items: center; gap: .25rem; font-size: .75rem; font-weight: 600;
  line-height: 1.1; padding: .28rem .55rem; border-radius: 999px; white-space: nowrap; vertical-align: middle;
  background: color-mix(in srgb, var(--gt-tone) 14%, transparent);
  color: color-mix(in srgb, var(--gt-tone) 62%, var(--gt-text));
}
.gt-badge .gt-icon { font-size: .95rem; }
.gt-chips { display: flex; flex-wrap: wrap; gap: .4rem; }
.gt-chips .gt-badge { font-size: .8rem; padding: .38rem .72rem; }

/* ── Muscle dot ─────────────────────────────────────────────────────── */
.gt-mdot { display: inline-flex; align-items: center; gap: .4rem; white-space: nowrap; }

/* ── Empty state ────────────────────────────────────────────────────── */
.gt-empty, .stVerticalBlock[class*="st-key-gtempty_"] {
  border: 1px dashed color-mix(in srgb, var(--gt-text-2) 35%, transparent);
  border-radius: var(--gt-radius);
}
.gt-empty { display: flex; flex-direction: column; align-items: center; text-align: center; padding: 2rem 1.25rem; }
.stVerticalBlock[class*="st-key-gtempty_"] { padding: 0 1.25rem 1.5rem; }
.stVerticalBlock[class*="st-key-gtempty_"] .gt-empty { border: none; padding-bottom: .25rem; }
.gt-empty-icon {
  width: 3.25rem; height: 3.25rem; border-radius: 1rem; display: grid; place-items: center; margin-bottom: .85rem;
  background: color-mix(in srgb, var(--gt-accent) 12%, transparent); color: var(--gt-accent-text);
}
.gt-empty-icon .gt-icon { font-size: 1.65rem; }
.gt-empty-title { font-size: 1.1rem; font-weight: 650; color: var(--gt-text); letter-spacing: -0.01em; }
.gt-empty-body { font-size: .925rem; line-height: 1.5; color: var(--gt-text-2); margin-top: .35rem; max-width: 46ch; }

/* ── Progress ring ──────────────────────────────────────────────────── */
.gt-ring-wrap { display: flex; flex-direction: column; align-items: center; gap: .55rem; }
/* Drawn with a masked conic-gradient: st.html's sanitizer strips inline SVG.
   Never write a less-than sign followed by a letter anywhere in this stylesheet:
   DOMPurify then drops the whole style block. */
.gt-ring { position: relative; }
.gt-ring::before {
  content: ""; position: absolute; inset: 0; border-radius: 50%;
  background: conic-gradient(var(--gt-ring-c, var(--gt-accent)) var(--gt-ring-p, 0%), var(--gt-track) 0);
  -webkit-mask: radial-gradient(farthest-side, transparent calc(100% - var(--gt-ring-w, 10px)), #000 calc(100% - var(--gt-ring-w, 10px) + 1px));
          mask: radial-gradient(farthest-side, transparent calc(100% - var(--gt-ring-w, 10px)), #000 calc(100% - var(--gt-ring-w, 10px) + 1px));
}
.gt-ring-center {
  position: absolute; inset: 0; display: flex; flex-direction: column;
  align-items: center; justify-content: center; text-align: center;
}
.gt-ring-value { font-weight: 700; letter-spacing: -0.03em; line-height: 1; color: var(--gt-text); font-variant-numeric: tabular-nums; }
.gt-ring-sub { font-size: .72rem; font-weight: 500; color: var(--gt-text-2); margin-top: .25rem; }
.gt-ring-caption { font-size: .85rem; line-height: 1.4; color: var(--gt-text-2); text-align: center; max-width: 24ch; }

/* ── Week strip ─────────────────────────────────────────────────────── */
.gt-week { display: grid; grid-template-columns: repeat(7, minmax(0, 1fr)); gap: .35rem; }
.gt-day { display: flex; flex-direction: column; align-items: center; gap: .3rem; min-width: 0; }
.gt-day-label { font-size: .72rem; font-weight: 650; letter-spacing: .05em; text-transform: uppercase; color: var(--gt-text-2); }
.gt-day.is-today .gt-day-label { color: var(--gt-accent-text); }
.gt-day-dot {
  width: 2.15rem; height: 2.15rem; border-radius: 999px; display: grid; place-items: center;
  box-sizing: border-box; border: 2px solid transparent; color: #ffffff;
}
.gt-day-dot .gt-icon { font-size: 1.15rem; }
.gt-day-gym .gt-day-dot { background: var(--gt-accent); color: var(--gt-on-accent); }
.gt-day-sport .gt-day-dot { background: var(--gt-sport); }
.gt-day-both .gt-day-dot { background: linear-gradient(135deg, var(--gt-accent) 0 50%, var(--gt-sport) 50% 100%); }
.gt-day-rest .gt-day-dot { background: var(--gt-track); }
.gt-day-today .gt-day-dot { border: 2px dashed var(--gt-accent); background: color-mix(in srgb, var(--gt-accent) 8%, transparent); }
.gt-day-future .gt-day-dot { border: 2px dashed color-mix(in srgb, var(--gt-text-2) 30%, transparent); }
.gt-day.is-today:not(.gt-day-today) .gt-day-dot { box-shadow: 0 0 0 2px var(--gt-bg), 0 0 0 4px var(--gt-accent); }
.gt-day-sub { font-size: .72rem; color: var(--gt-text-2); font-variant-numeric: tabular-nums; }
.gt-legend { display: flex; flex-wrap: wrap; gap: .35rem 1rem; margin-top: .65rem; font-size: .78rem; color: var(--gt-text-2); }
.gt-legend span { display: inline-flex; align-items: center; gap: .35rem; }

/* ── Bar list (meters) ──────────────────────────────────────────────── */
.gt-bars { display: flex; flex-direction: column; gap: .75rem; }
.gt-bar-head { display: flex; justify-content: space-between; align-items: baseline; gap: .75rem; margin-bottom: .32rem; font-size: .875rem; }
.gt-bar-label {
  display: inline-flex; align-items: center; gap: .45rem; min-width: 0; font-weight: 500; color: var(--gt-text);
  white-space: nowrap; overflow: hidden; text-overflow: ellipsis;
}
.gt-bar-value { color: var(--gt-text-2); font-weight: 500; white-space: nowrap; font-variant-numeric: tabular-nums; }
.gt-list-rows .gt-bar-head { flex-wrap: wrap; row-gap: .1rem; }
.gt-list-rows .gt-bar-value { margin-left: auto; text-align: right; }
.gt-bar-track { position: relative; height: 6px; border-radius: 999px; background: var(--gt-track); }
.gt-bar-fill { position: absolute; left: 0; top: 0; bottom: 0; border-radius: 999px; background: var(--gt-accent); }
.gt-bar-marker {
  position: absolute; top: -4px; bottom: -4px; width: 2px; margin-left: -1px; border-radius: 1px;
  background: var(--gt-text-2);
}

/* ── Callout ────────────────────────────────────────────────────────── */
.gt-callout {
  display: flex; gap: .75rem; align-items: flex-start; padding: .85rem 1rem; border-radius: var(--gt-radius-sm);
  background: color-mix(in srgb, var(--gt-tone) 9%, transparent);
  border: 1px solid color-mix(in srgb, var(--gt-tone) 24%, transparent);
}
.gt-callout > .gt-icon { font-size: 1.3rem; margin-top: .05rem; color: color-mix(in srgb, var(--gt-tone) 70%, var(--gt-text)); }
.gt-callout-title { font-size: .95rem; font-weight: 650; color: var(--gt-text); }
.gt-callout-body { font-size: .9rem; line-height: 1.5; color: var(--gt-text-2); margin-top: .1rem; }
.gt-callout-title + .gt-callout-body { margin-top: .15rem; }

/* ── Responsive ─────────────────────────────────────────────────────── */
@media (max-width: 640px) {
  .stMainBlockContainer.block-container { padding: 4.5rem 1rem 3rem 1rem; }
  __CARDS__ { padding: .9rem 1rem; }
  .gt-title { font-size: 1.65rem; }
  .gt-subtitle { font-size: .95rem; }
  .gt-tiles { grid-template-columns: repeat(2, minmax(0, 1fr)); gap: .5rem; }
  .gt-tile { padding: .8rem .9rem; }
  .gt-tile-label { white-space: normal; align-items: flex-start; line-height: 1.25; }
  .gt-tile-value { font-size: 1.4rem; }
  .gt-day-dot { width: 1.95rem; height: 1.95rem; }
  [data-testid="stButton"] button, [data-testid="stFormSubmitButton"] button,
  [data-testid="stButtonGroup"] button { min-height: 2.75rem; }
  .gt-hide-mobile, .stVerticalBlock[class*="st-key-desktoponly_"] { display: none !important; }
}
@media (min-width: 641px) {
  .gt-only-mobile, .stVerticalBlock[class*="st-key-mobileonly_"] { display: none !important; }
}
"""


def inject_css() -> None:
    """Inject the app-wide stylesheet (one <style> block, no layout space).

    Call once per run, before any page content (app.py does it for every page).
    Mode-specific values come from st.context.theme.type; when the mode is not
    known yet (first run of a session) the dark tokens are applied through
    prefers-color-scheme, which matches Streamlit's default "system" theme.
    """
    mode = None
    try:
        mode = getattr(st.context.theme, "type", None)
    except Exception:
        pass
    common = "--gt-radius:14px;--gt-radius-sm:10px;"
    if mode == "dark":
        root = f":root{{{common}{_css_vars(_DARK)}}}"
    elif mode == "light":
        root = f":root{{{common}{_css_vars(_LIGHT)}}}"
    else:
        root = (f":root{{{common}{_css_vars(_LIGHT)}}}"
                f"@media (prefers-color-scheme: dark){{:root{{{_css_vars(_DARK)}}}}}")
    first = ", ".join(f"{sel} > div:first-child .gt-section" for sel in _CARD_KEYS)
    css = (_BASE_CSS.replace("__CARDS_FIRST__", first)
           .replace("__CARDS__", _CARDS))
    st.html(f"<style>{root}{css}</style>")


# ── Chart helpers ─────────────────────────────────────────────────────────────

def padded_range(series, pad: float = 0.15) -> list:
    """Y-axis range with padding that also works for negative (assisted) values."""
    s = pd.Series(series).dropna()
    if s.empty:
        return [0.0, 1.0]
    lo, hi = float(s.min()), float(s.max())
    span = hi - lo
    margin = span * pad if span > 0 else max(abs(hi) * pad, 1.0)
    return [lo - margin, hi + margin]


def stepped_scale(colors: list) -> list:
    """Plotly colorscale with one flat band per integer value 0..len(colors)-1.

    Use with zmin=-0.5, zmax=len(colors)-0.5 so each integer lands in its band.
    """
    n = len(colors)
    scale = []
    for i, c in enumerate(colors):
        scale += [[i / n, c], [(i + 1) / n, c]]
    return scale


def seq_scale() -> list:
    """Continuous Plotly colorscale from the sequential blue ramp (low → high)."""
    seq = palette()["SEQ"]
    n = len(seq) - 1
    return [[i / n, c] for i, c in enumerate(seq)]


def _auto_bargap(fig, height: int) -> float | None:
    """Bargap that keeps bars around 24px thick (assumed ~820px plot width)."""
    bars = [t for t in fig.data if t.type == "bar"]
    if not bars:
        return None
    horizontal = all((t.orientation or "v") == "h" for t in bars)

    def _n_categories(t) -> int:
        cats = t.y if horizontal else t.x
        if cats is None:                      # positions default to 0..n-1
            cats = t.x if horizontal else t.y
        return 0 if cats is None else len(cats)

    n_cat = max(_n_categories(t) for t in bars)
    if n_cat <= 0:
        return None
    grouped = (fig.layout.barmode or "group") == "group" and len(bars) > 1
    per_slot = len(bars) if grouped else 1
    extent = max(height - 60, 80) if horizontal else 820
    slot = extent / n_cat
    return min(max(1 - (24 * per_slot) / slot, 0.15), 0.85)


_POLAR_TRACES = frozenset({"scatterpolar", "scatterpolargl", "barpolar"})
_NON_AXIS_TRACES = frozenset({"pie", "sunburst", "treemap", "icicle", "funnelarea",
                              "indicator", "table", "sankey", "parcoords", "parcats"})


def style_fig(fig, height: int = 320, legend: bool = True, hovermode: str | None = None,
              margin: dict | None = None):
    """Apply the app chart spec to a Plotly figure (in place) and return it.

    Transparent background, Inter, Italian number separators, hairline grid,
    recessive axes, styled hover labels, horizontal legend on top (shown only when
    the figure has >= 2 legend entries and `legend` is True), no drag-zoom.
    Line traces default to 2px with 8px markers, stacked bars get 2px surface gaps,
    bar thickness is kept near 24px. Explicit trace settings are never overridden.
    """
    p = palette()
    entries = [t for t in fig.data if t.showlegend is not False and t.name]
    show_legend = bool(legend) and len(entries) >= 2
    top = 40 if show_legend else 10
    fig.update_layout(
        height=height,
        paper_bgcolor="rgba(0,0,0,0)",
        plot_bgcolor="rgba(0,0,0,0)",
        font=dict(family=FONT, size=12, color=p["TEXT2"]),
        colorway=p["SERIES"],
        separators=",.",
        margin=margin if margin is not None else dict(l=4, r=8, t=top, b=4),
        showlegend=show_legend,
        legend=dict(orientation="h", yanchor="bottom", y=1.0, xanchor="left", x=0,
                    font=dict(family=FONT, size=12, color=p["TEXT"]),
                    bgcolor="rgba(0,0,0,0)", title=dict(text=""),
                    itemsizing="constant"),
        hoverlabel=dict(bgcolor=p["SURFACE"], bordercolor=p["BORDER"], align="left",
                        font=dict(family=FONT, size=12, color=p["TEXT"])),
        dragmode=False,
    )
    if hovermode is not None:
        fig.update_layout(hovermode=hovermode)

    bars = [t for t in fig.data if t.type == "bar"]
    horizontal = bool(bars) and all((t.orientation or "v") == "h" for t in bars)
    has_polar = any(t.type in _POLAR_TRACES for t in fig.data)
    has_cartesian = any(t.type not in _POLAR_TRACES | _NON_AXIS_TRACES for t in fig.data)
    if has_cartesian or not fig.data:
        axis_common = dict(zeroline=False, ticks="", automargin=True,
                           tickfont=dict(family=FONT, size=11, color=p["TEXT2"]),
                           title_font=dict(family=FONT, size=12, color=p["TEXT2"]),
                           linecolor=p["BORDER"], gridcolor=p["GRID"], gridwidth=1)
        fig.update_xaxes(showgrid=horizontal, showline=not horizontal, **axis_common)
        fig.update_yaxes(showgrid=not horizontal, showline=horizontal, **axis_common)
    if has_polar:
        fig.update_polars(
            bgcolor="rgba(0,0,0,0)",
            radialaxis=dict(gridcolor=p["GRID"], linecolor=p["GRID"], showline=False,
                            tickfont=dict(family=FONT, size=10, color=p["TEXT2"]), ticks=""),
            angularaxis=dict(gridcolor=p["GRID"], linecolor=p["BORDER"], ticks="",
                             tickfont=dict(family=FONT, size=12, color=p["TEXT"])),
        )

    stacked = (fig.layout.barmode or "") in ("stack", "relative")
    for t in fig.data:
        if t.type in ("scatter", "scattergl"):
            if t.line.width is None:
                t.line.width = 2
            if t.marker.size is None:
                t.marker.size = 8
        elif t.type == "scatterpolar":
            if t.line.width is None:
                t.line.width = 2
        elif t.type == "bar":
            if stacked and t.marker.line.width is None:
                t.marker.line.width = 1
                t.marker.line.color = p["SURFACE"]
        elif t.type == "heatmap":
            t.update(colorbar=dict(outlinewidth=0, thickness=10,
                                   tickfont=dict(family=FONT, size=11, color=p["TEXT2"]),
                                   title_font=dict(family=FONT, size=11, color=p["TEXT2"])))
    if bars and fig.layout.bargap is None:
        gap = _auto_bargap(fig, height)
        if gap is not None:
            fig.update_layout(bargap=gap)
    return fig


def ref_line(fig, value: float, label: str, value_text: str | None = None, axis: str = "y"):
    """Add a reference line (1.5px dashed, secondary text colour) labelled 'name value'.

    axis='y' draws a horizontal line at y=value, axis='x' a vertical one.
    """
    p = palette()
    text = f"{label} {value_text if value_text is not None else fmt_num(value)}".strip()
    kw = dict(line=dict(color=p["TEXT2"], dash="dash", width=1.5),
              annotation_text=html.escape(text, quote=False),
              annotation_font=dict(family=FONT, color=p["TEXT2"], size=11))
    if axis == "x":
        fig.add_vline(x=value, annotation_position="top right", **kw)
    else:
        fig.add_hline(y=value, annotation_position="top left", **kw)
    return fig


def plot(fig, key: str | None = None, **kwargs):
    """Render a Plotly figure full-width, without the mode bar (call style_fig first)."""
    config = {"displayModeBar": False, "displaylogo": False, "scrollZoom": False}
    config.update(kwargs.pop("config", {}) or {})
    return st.plotly_chart(fig, width="stretch", config=config, key=key, **kwargs)


# ── Italian formatting ───────────────────────────────────────────────────────

def _is_missing(v) -> bool:
    if v is None:
        return True
    try:
        return bool(pd.isna(v))
    except (TypeError, ValueError):
        return False


def fmt_num(v, dec: int = 1, strip: bool = True, sign: bool = False) -> str:
    """Italian number: thousands dot, decimal comma, trailing zeros stripped.

    fmt_num(1234.5) → '1.234,5'; fmt_num(22.0) → '22'; fmt_num(3, sign=True) → '+3'.
    Missing values → '—'. Negative numbers use the typographic minus.
    """
    if _is_missing(v):
        return "—"
    try:
        x = round(float(v), dec)
    except (TypeError, ValueError):
        return str(v)
    if x == 0:
        x = 0.0
    body = f"{abs(x):,.{dec}f}".replace(",", " ").replace(".", ",").replace(" ", ".")
    if strip and "," in body:
        body = body.rstrip("0").rstrip(",")
    if x < 0:
        return "−" + body
    return ("+" + body) if (sign and x > 0) else body


def fmt_kg(v, dec: int = 2) -> str:
    """Load in kg, Italian format: 22.5 → '22,5 kg', 61.25 → '61,25 kg'."""
    return "—" if _is_missing(v) else f"{fmt_num(v, dec)} kg"


def fmt_pct(fraction, dec: int = 0) -> str:
    """Fraction as a percentage: 0.824 → '82%'."""
    return "—" if _is_missing(fraction) else f"{fmt_num(float(fraction) * 100, dec)}%"


def _to_date(d) -> date | None:
    if _is_missing(d) or d == "":
        return None
    if isinstance(d, datetime):
        return d.date()
    if isinstance(d, date):
        return d
    try:
        ts = pd.Timestamp(d)
    except (TypeError, ValueError):
        return None
    return None if pd.isna(ts) else ts.date()


def fmt_date(d, style: str = "short") -> str:
    """Italian date.

    style: 'short' → '14 dic' · 'weekday' → 'lun 14 dic' (both add the year when it
    is not the current one) · 'long' → 'lunedì 14 dicembre 2026' · 'day_month' →
    '14 dicembre' · 'month_year' → 'dicembre 2026' · 'numeric' → '14/12/2026'.
    Accepts date, datetime, pandas Timestamp or ISO string; missing → '—'.
    """
    dd = _to_date(d)
    if dd is None:
        return "—"
    year = "" if dd.year == date.today().year else f" {dd.year}"
    if style == "long":
        return f"{IT_WEEKDAYS[dd.weekday()]} {dd.day} {IT_MONTHS[dd.month - 1]} {dd.year}"
    if style == "weekday":
        return f"{IT_WEEKDAYS_SHORT[dd.weekday()]} {dd.day} {IT_MONTHS_SHORT[dd.month - 1]}{year}"
    if style == "day_month":
        return f"{dd.day} {IT_MONTHS[dd.month - 1]}"
    if style == "month_year":
        return f"{IT_MONTHS[dd.month - 1]} {dd.year}"
    if style == "numeric":
        return dd.strftime("%d/%m/%Y")
    return f"{dd.day} {IT_MONTHS_SHORT[dd.month - 1]}{year}"


def plural(n, singular: str, plural: str) -> str:  # noqa: shadowing is intentional
    """'1 sessione' / '3 sessioni' (number formatted the Italian way)."""
    is_one = not _is_missing(n) and float(n) == 1
    num = fmt_num(n, 1) if not _is_missing(n) else "0"
    return f"{num} {singular if is_one else plural}"


def fmt_relative(d, today=None) -> str:
    """Relative Italian date: 'oggi', 'ieri', '3 giorni fa', '2 settimane fa',
    '3 mesi fa', '1 anno fa' (and 'domani' / 'tra 3 giorni' for future dates)."""
    dd = _to_date(d)
    if dd is None:
        return "—"
    ref = _to_date(today) or date.today()
    delta = (ref - dd).days
    if delta == 0:
        return "oggi"
    if delta == 1:
        return "ieri"
    if delta == -1:
        return "domani"
    if delta < 0:
        n = -delta
        if n < 7:
            return f"tra {plural(n, 'giorno', 'giorni')}"
        if n < 30:
            return f"tra {plural(n // 7, 'settimana', 'settimane')}"
        return f"tra {plural(max(n // 30, 1), 'mese', 'mesi')}"
    if delta < 7:
        return f"{plural(delta, 'giorno', 'giorni')} fa"
    if delta < 30:
        return f"{plural(delta // 7, 'settimana', 'settimane')} fa"
    if delta < 365:
        return f"{plural(max(delta // 30, 1), 'mese', 'mesi')} fa"
    return f"{plural(delta // 365, 'anno', 'anni')} fa"


def fmt_duration(minutes) -> str:
    """Duration from minutes: 45 → '45 min', 65 → '1 h 05 min', 120 → '2 h'."""
    if _is_missing(minutes):
        return "—"
    m = int(round(float(minutes)))
    if m < 60:
        return f"{m} min"
    h, mm = divmod(m, 60)
    return f"{h} h" if mm == 0 else f"{h} h {mm:02d} min"


def greeting(now: datetime | None = None) -> str:
    """'Buongiorno' (5–12), 'Buon pomeriggio' (12–18), 'Buonasera' otherwise."""
    hour = (now or datetime.now()).hour
    if 5 <= hour < 12:
        return "Buongiorno"
    if 12 <= hour < 18:
        return "Buon pomeriggio"
    return "Buonasera"


def format_history_entry(row) -> str:
    """One-line Italian summary of a logged exercise for the session history."""
    def _g(col, default=None):
        v = row.get(col, default)
        return default if v is None or (isinstance(v, float) and pd.isna(v)) else v

    ex_type  = row['type']
    sets     = int(_g('sets', 1) or 1)
    reps     = int(_g('reps', 10) or 0)
    set_type = str(_g('set_type', 'standard'))
    value    = float(_g('value', 0.0))
    v2, ra   = _g('value2'), _g('reps_actual')
    vd, rd   = _g('value_drop'), _g('reps_drop')

    if ex_type == 'timed':
        return f"{sets} × {int(value)} s" if sets > 1 else f"{int(value)} s"

    special  = set_type in ('amrap', 'drop_inverse', 'fixed_plus')
    base     = sets - 1 if special and (set_type == 'amrap' and ra is not None
                                        or set_type != 'amrap' and v2 is not None) else sets
    if ex_type == 'bodyweight':
        load = "corpo libero"
    elif ex_type == 'weighted_bw':
        load = (f"assistito {abs(value):g} kg" if value < 0
                else f"zavorra {value:g} kg" if value > 0 else "corpo libero")
    else:
        load = f"{value:g} kg"

    text = f"{load} · {base}×{reps}"
    if set_type == 'amrap' and ra is not None:
        text += f" + AMRAP {int(ra)} rip."
    elif set_type == 'drop_inverse' and v2 is not None:
        text += f" + {float(v2):g} kg × {int(ra) if ra is not None else reps}"
        if vd is not None:
            text += f" → drop {float(vd):g} kg × {int(rd) if rd is not None else reps}"
    elif set_type == 'fixed_plus' and v2 is not None:
        text += f" + ultima a {float(v2):g} kg"
    # Italian decimal comma ("22,5 kg"); only dots between digits are touched.
    return re.sub(r"(\d)\.(\d)", r"\1,\2", text)


# ── HTML components ───────────────────────────────────────────────────────────

_ICON_RE = re.compile(r"^[a-z0-9_]+$")
_COLOR_RE = re.compile(r"^(#[0-9a-fA-F]{3,8}|rgba?\([\d\s.,%]+\)|var\(--gt-[a-z0-9-]+\))$")
_TONES = {"neutral", "accent", "good", "warn", "serious", "crit", "info"}


def _esc(text) -> str:
    return html.escape("" if text is None else str(text))


def _icon_name(icon: str | None) -> str | None:
    if not icon:
        return None
    name = str(icon).strip()
    if name.startswith(":material/"):
        name = name[len(":material/"):]
    name = name.strip(":")
    return name if _ICON_RE.match(name) else None


def _icon_html(name: str | None, extra_class: str = "") -> str:
    n = _icon_name(name)
    if not n:
        return ""
    cls = f"gt-icon {extra_class}".strip()
    return f'<span class="{cls}" translate="no" aria-hidden="true">{n}</span>'


def icon(name: str | None, extra_class: str = "") -> str:
    """Material Symbols icon as an HTML span string ('today' or ':material/today:')."""
    return _icon_html(name, extra_class)


def _color(c, default: str) -> str:
    return c if isinstance(c, str) and _COLOR_RE.match(c.strip()) else default


def _is_number(v) -> bool:
    return isinstance(v, numbers.Real) and not isinstance(v, bool) and not _is_missing(v)


def _tone(tone: str | None) -> str:
    t = "crit" if tone == "bad" else (tone or "neutral")
    return t if t in _TONES else "neutral"


def page_header(title: str, subtitle: str | None = None, eyebrow: str | None = None) -> None:
    """Large page title with optional muted subtitle and a small overline (e.g. the date)."""
    parts = ['<div class="gt-page-header">']
    if eyebrow:
        parts.append(f'<div class="gt-eyebrow">{_esc(eyebrow)}</div>')
    parts.append(f'<div class="gt-title" role="heading" aria-level="1">{_esc(title)}</div>')
    if subtitle:
        parts.append(f'<div class="gt-subtitle">{_esc(subtitle)}</div>')
    parts.append("</div>")
    st.html("".join(parts))


def section(title: str, caption: str | None = None, icon: str | None = None) -> None:
    """Section heading: optional icon tile, title and a one-line muted caption."""
    ic = _icon_html(icon)
    head = f'<div class="gt-section-icon">{ic}</div>' if ic else ""
    cap = f'<div class="gt-section-caption">{_esc(caption)}</div>' if caption else ""
    st.html(f'<div class="gt-section">{head}<div><div class="gt-section-title" role="heading" '
            f'aria-level="2">{_esc(title)}</div>{cap}</div></div>')


def _delta_html(delta, tone: str | None) -> str:
    if _is_missing(delta) or delta == "":
        return ""
    if _is_number(delta):
        text, sgn = fmt_num(delta, 1, sign=True), (1 if delta > 0 else -1 if delta < 0 else 0)
    else:
        text = str(delta)
        s = text.lstrip()
        sgn = 1 if s.startswith("+") else -1 if s[:1] in ("-", "−") else 0
    arrow = {1: "arrow_upward", -1: "arrow_downward"}.get(sgn)
    cls = "gt-delta" + ("" if arrow else " gt-delta-plain")
    return (f'<span class="{cls} gt-tone-{_tone(tone)}">'
            f'{_icon_html(arrow) if arrow else ""}{_esc(text)}</span>')


def stat_tiles(tiles: list[dict]) -> None:
    """Responsive grid of KPI tiles (auto-fit on desktop, 2 per row on phones).

    Each tile: label, value (number → Italian format, or preformatted str),
    optional unit ('kg'), delta (str like '+2,5 kg' or number), delta_tone
    ('good' | 'bad' | 'neutral' | any tone), sub (small caption), icon, help (tooltip).
    """
    cells = []
    for t in tiles:
        value = t.get("value")
        value_txt = (fmt_num(value, t.get("dec", 1)) if _is_number(value)
                     else _esc("—" if _is_missing(value) else value))
        unit = f'<span class="gt-tile-unit">{_esc(t["unit"])}</span>' if t.get("unit") else ""
        delta = _delta_html(t.get("delta"), t.get("delta_tone", "neutral"))
        sub = f'<span class="gt-tile-sub">{_esc(t["sub"])}</span>' if t.get("sub") else ""
        foot = f'<div class="gt-tile-foot">{delta}{sub}</div>' if (delta or sub) else ""
        title = f' title="{_esc(t["help"])}"' if t.get("help") else ""
        cells.append(
            f'<div class="gt-tile"{title}><div class="gt-tile-label">{_icon_html(t.get("icon"))}'
            f'<span>{_esc(t.get("label", ""))}</span></div>'
            f'<div class="gt-tile-value">{value_txt}{unit}</div>{foot}</div>')
    st.html(f'<div class="gt-tiles">{"".join(cells)}</div>')


def badge(text: str, tone: str = "neutral", icon: str | None = None) -> str:
    """Pill badge HTML string (compose it inside st.html / other components).

    tone: neutral | accent | good | warn | serious | crit | info.
    """
    return (f'<span class="gt-badge gt-tone-{_tone(tone)}">{_icon_html(icon)}'
            f'{_esc(text)}</span>')


def chip_row(items: list) -> None:
    """Row of chips. Items are strings or dicts(label, tone='neutral', icon=None)."""
    chips = []
    for it in items:
        if isinstance(it, dict):
            chips.append(badge(it.get("label", ""), it.get("tone", "neutral"), it.get("icon")))
        else:
            chips.append(badge(str(it)))
    st.html(f'<div class="gt-chips">{"".join(chips)}</div>')


def muscle_dot(muscle: str, label: str | None = None) -> str:
    """Small muscle-colour dot + name, as an HTML string."""
    return (f'<span class="gt-mdot"><i class="gt-dot" style="background:{muscle_color(muscle)}">'
            f'</i>{_esc(label if label is not None else muscle)}</span>')


def empty_state(title: str, body: str | None = None, icon: str | None = None, *,
                action_label: str | None = None, action_page=None,
                action_icon: str | None = None, key: str | None = None) -> None:
    """Friendly empty state (dashed panel, icon, title, body).

    icon=None shows a generic 'inbox' icon; pass icon="" for none.
    With action_label + action_page (a page path like 'views/workout.py', a
    StreamlitPage or a URL) a centred st.page_link call to action is added below.
    """
    ic = _icon_html("inbox" if icon is None else icon)
    icon_div = f'<div class="gt-empty-icon">{ic}</div>' if ic else ""
    body_div = f'<div class="gt-empty-body">{_esc(body)}</div>' if body else ""
    inner = (f'<div class="gt-empty">{icon_div}'
             f'<div class="gt-empty-title">{_esc(title)}</div>{body_div}</div>')
    if not (action_label and action_page):
        st.html(inner)
        return
    k = key or hashlib.md5(f"{title}|{body}".encode("utf-8")).hexdigest()[:10]
    with st.container(key=f"gtempty_{k}", horizontal_alignment="center"):
        st.html(inner)
        st.page_link(action_page, label=action_label,
                     icon=f":material/{_icon_name(action_icon)}:" if _icon_name(action_icon) else None)


def progress_ring(fraction: float, center_text: str, caption: str | None = None,
                  size: int = 120, sub_text: str | None = None, color: str | None = None) -> None:
    """Circular progress in the accent colour, value text in the centre.

    Drawn with a masked CSS conic-gradient (st.html strips inline SVG).
    fraction is clamped to 0..1 for drawing (pass e.g. done/target);
    sub_text sits under the value inside the ring, caption below the ring.
    """
    f = 0.0 if _is_missing(fraction) else min(max(float(fraction), 0.0), 1.0)
    size = int(max(64, size))
    stroke = max(6, round(size * 0.085))
    ring_color = f"--gt-ring-c:{_color(color, 'var(--gt-accent)')};" if color else ""
    sub = f'<div class="gt-ring-sub">{_esc(sub_text)}</div>' if sub_text else ""
    cap = f'<div class="gt-ring-caption">{_esc(caption)}</div>' if caption else ""
    st.html(
        f'<div class="gt-ring-wrap"><div class="gt-ring" style="width:{size}px;height:{size}px;'
        f'--gt-ring-p:{f * 100:.1f}%;--gt-ring-w:{stroke}px;{ring_color}" '
        f'role="img" aria-label="{_esc(center_text)} {_esc(caption or "")}">'
        f'<div class="gt-ring-center"><div class="gt-ring-value" style="font-size:{size * 0.22:.1f}px">'
        f'{_esc(center_text)}</div>{sub}</div></div>{cap}</div>')


_DAY_ICONS = {"gym": "fitness_center", "sport": "directions_run", "both": "bolt"}


def week_strip(days: list[dict], legend: bool = False) -> None:
    """Mon–Sun strip of day dots.

    Each day: label ('L'), state ('gym' | 'sport' | 'both' | 'rest' | 'today' |
    'future'), optional tooltip, sub (e.g. day number) and today=True to ring the
    current day when it already has an activity. Activity dots carry an icon, so
    the meaning never relies on colour alone.
    """
    cells = []
    for d in days:
        state = d.get("state", "rest")
        state = state if state in ("gym", "sport", "both", "rest", "today", "future") else "rest"
        cls = f"gt-day gt-day-{state}" + (" is-today" if d.get("today") or state == "today" else "")
        tip = f' title="{_esc(d["tooltip"])}"' if d.get("tooltip") else ""
        sub = f'<span class="gt-day-sub">{_esc(d["sub"])}</span>' if d.get("sub") is not None else ""
        cells.append(f'<div class="{cls}"{tip}><span class="gt-day-label">{_esc(d.get("label", ""))}'
                     f'</span><span class="gt-day-dot">{_icon_html(_DAY_ICONS.get(state))}</span>{sub}</div>')
    leg = ""
    if legend:
        leg = ('<div class="gt-legend">'
               '<span><i class="gt-dot" style="background:var(--gt-accent)"></i>Palestra</span>'
               '<span><i class="gt-dot" style="background:var(--gt-sport)"></i>Sport</span>'
               '<span><i class="gt-dot" style="background:var(--gt-track)"></i>Riposo</span></div>')
    st.html(f'<div class="gt-week">{"".join(cells)}</div>{leg}')


def bar_list(rows: list[dict]) -> None:
    """Thin horizontal meters with a lighter track (replaces st.progress lists).

    Each row: label, value, max (the full-track value), optional color (fill,
    default accent), right_text (default: Italian-formatted value), dot (colour of
    a small dot before the label, e.g. muscle_color(m)) and marker (value where a
    thin reference tick is drawn, e.g. 100% of the reference athlete).
    """
    out = []
    for r in rows:
        value = 0.0 if _is_missing(r.get("value")) else float(r.get("value"))
        vmax = r.get("max")
        vmax = 0.0 if _is_missing(vmax) else float(vmax)
        pct = 0.0 if vmax <= 0 else min(max(value / vmax, 0.0), 1.0) * 100
        fill = _color(r.get("color"), "var(--gt-accent)")
        right = r.get("right_text")
        right = fmt_num(value, 2) if right is None else right
        dot = (f'<i class="gt-dot" style="background:{_color(r["dot"], "var(--gt-muted)")}"></i>'
               if r.get("dot") else "")
        marker = ""
        if not _is_missing(r.get("marker")) and vmax > 0:
            mp = min(max(float(r["marker"]) / vmax, 0.0), 1.0) * 100
            marker = f'<div class="gt-bar-marker" style="left:{mp:.2f}%"></div>'
        out.append(
            f'<div class="gt-bar-row"><div class="gt-bar-head"><span class="gt-bar-label">{dot}'
            f'<span>{_esc(r.get("label", ""))}</span></span><span class="gt-bar-value">{_esc(right)}</span></div>'
            f'<div class="gt-bar-track" role="meter" aria-valuenow="{value:g}" aria-valuemin="0" '
            f'aria-valuemax="{vmax:g}" aria-label="{_esc(r.get("label", ""))}">'
            f'<div class="gt-bar-fill" style="width:{pct:.2f}%;background:{fill}"></div>{marker}</div></div>')
    st.html(f'<div class="gt-bars">{"".join(out)}</div>')


def callout(body: str, title: str | None = None, tone: str = "info", icon: str | None = None) -> None:
    """Tinted inline message (insight, tip, warning) in the app style.

    tone: neutral | accent | good | warn | serious | crit | info. Default icons
    follow the tone, so the status is never conveyed by colour alone.
    """
    t = _tone(tone)
    default_icon = {"good": "check_circle", "warn": "warning", "serious": "error",
                    "crit": "report", "info": "info", "accent": "bolt",
                    "neutral": "lightbulb"}[t]
    ic = _icon_html(icon or default_icon)
    head = f'<div class="gt-callout-title">{_esc(title)}</div>' if title else ""
    st.html(f'<div class="gt-callout gt-tone-{t}">{ic}<div>{head}'
            f'<div class="gt-callout-body">{_esc(body)}</div></div></div>')


# ── Containers & moments ─────────────────────────────────────────────────────

def card(key: str, variant: str = "default", **kwargs):
    """Bordered card container (white surface, radius, soft shadow).

    variant: 'default' | 'hero' (accent-tinted highlight) | 'subtle' (flat, for
    nested items). Extra kwargs go to st.container (height, horizontal, gap, ...).
    Use as `with ui.card("today_plan"):`. Keys must be unique on the page.
    """
    prefix = {"hero": "cardhero", "subtle": "cardsubtle"}.get(variant, "card")
    return st.container(border=True, key=f"{prefix}_{key}", **kwargs)


def desktop_only(key: str, **kwargs):
    """Container hidden on phones (≤640px). Its content still runs: use unique widget keys."""
    return st.container(key=f"desktoponly_{key}", **kwargs)


def mobile_only(key: str, **kwargs):
    """Container shown only on phones (≤640px). Its content still runs: use unique widget keys."""
    return st.container(key=f"mobileonly_{key}", **kwargs)


def celebrate(message: str, icon: str = ":material/emoji_events:") -> None:
    """Celebration moment (PRs, streaks, targets hit): toast + balloons."""
    st.toast(message, icon=icon)
    st.balloons()


def logo_path() -> str:
    """Path of the wordmark SVG matching the current light/dark mode (for st.logo)."""
    return str(STATIC_DIR / ("logo_dark.svg" if is_dark() else "logo_light.svg"))
