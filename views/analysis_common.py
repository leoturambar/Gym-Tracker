"""
Shared helpers for the Analisi page (views/analysis.py and its section modules).

Page-specific only: filter persistence, insight callouts, Italian date ticks on
Plotly date axes, week labels, Italian-formatted tables and the bodyweight
warning. Every chart still goes through ui.style_fig / ui.plot.
"""
from __future__ import annotations

import html
import math
from dataclasses import dataclass

import pandas as pd
import streamlit as st

import ui

_KEEP = "_an_keep_"


@dataclass
class Ctx:
    """Data loaded once per run and shared by every section."""
    df: pd.DataFrame          # sessions enriched with bodyweight (may be empty)
    acts: pd.DataFrame        # activities (may be empty)
    has_bw: bool              # at least one session has a bodyweight
    today: pd.Timestamp       # normalised today


# ── Filter persistence ───────────────────────────────────────────────────────

def keep(key: str, default, options=None) -> None:
    """Seed widget `key` before it is created so its value survives section and
    page switches (Streamlit drops the state of widgets that are not rendered).

    Create the widget WITHOUT default / index / value afterwards (no duplicated
    default warning) and call remember(key) once it has returned.
    """
    if key in st.session_state:
        if options is not None and st.session_state[key] not in options:
            st.session_state[key] = default
        return
    val = st.session_state.get(_KEEP + key, default)
    if options is not None and val not in options:
        val = default
    st.session_state[key] = val


def kept(key: str, default=None):
    """Current value of a kept widget, or its shadow copy when the widget is not live."""
    if key in st.session_state:
        return st.session_state[key]
    return st.session_state.get(_KEEP + key, default)


def remember(key: str) -> None:
    """Store the current widget value in a shadow key (see keep())."""
    st.session_state[_KEEP + key] = st.session_state.get(key)


def preset(key: str, value) -> None:
    """Pre-select a widget value from another page / section (hand-off)."""
    st.session_state[key] = value
    st.session_state[_KEEP + key] = value


# ── Text helpers ─────────────────────────────────────────────────────────────

def insight(lines: list, tone: str = "info", icon: str = "insights") -> None:
    """Short plain-Italian insight above a chart: first line bold, the rest below."""
    lines = [s for s in lines if s]
    if not lines:
        return
    if len(lines) == 1:
        ui.callout(lines[0], tone=tone, icon=icon)
    else:
        ui.callout(" ".join(lines[1:]), title=lines[0], tone=tone, icon=icon)


def pct_change(new, old):
    """Relative change new/old - 1, None when the old value is not positive."""
    try:
        new, old = float(new), float(old)
    except (TypeError, ValueError):
        return None
    if old <= 0 or math.isnan(old) or math.isnan(new):
        return None
    return new / old - 1


def fmt_change(frac) -> str:
    """+12% / −8% (Italian format, typographic minus)."""
    if frac is None or pd.isna(frac):
        return "—"
    return f"{ui.fmt_num(frac * 100, 0, sign=True)}%"


def range_text(start, end) -> str:
    """Italian date range: '1–14 dic', '24 nov – 6 dic', '1 gen – 31 dic 2025'."""
    s, e = pd.Timestamp(start), pd.Timestamp(end)
    if s.normalize() == e.normalize():
        return ui.fmt_date(s)
    if s.year == e.year and s.month == e.month:
        return f"{s.day}–{ui.fmt_date(e)}"
    if s.year == e.year:
        return f"{ui.fmt_date(s).replace(f' {s.year}', '')} – {ui.fmt_date(e)}"
    return f"{ui.fmt_date(s)} – {ui.fmt_date(e)}"


def week_labels(index) -> list[str]:
    """Category labels for Monday-based weeks; the last (current) one is marked partial."""
    labels = [ui.fmt_date(d, "short") for d in index]
    if labels:
        labels[-1] += " (in corso)"
    return labels


def monday(ts) -> pd.Timestamp:
    ts = pd.Timestamp(ts).normalize()
    return ts - pd.Timedelta(days=ts.weekday())


# ── Chart helpers ────────────────────────────────────────────────────────────

def it_date_axis(fig, dates, max_ticks: int = 7) -> None:
    """Italian tick labels on a Plotly date x-axis (Plotly's own month names are English).

    Spans over ~10 weeks get month ticks ('nov', 'gen 2026'), shorter spans get
    day ticks ('3 nov'). The unified-hover header uses a numeric date format.
    """
    d = pd.to_datetime(pd.Series(list(dates)), errors="coerce").dropna()
    if d.empty:
        return
    lo, hi = d.min().normalize(), d.max().normalize()
    span = (hi - lo).days
    multi_year = lo.year != hi.year or lo.year != pd.Timestamp.today().year
    if span > 70:
        months = [m for m in pd.date_range(lo.replace(day=1), hi, freq="MS") if m >= lo]
        if not months:
            months = [lo]
        step = max(1, math.ceil(len(months) / max_ticks))
        ticks = months[::step]
        text = []
        for i, t in enumerate(ticks):
            label = ui.IT_MONTHS_SHORT[t.month - 1]
            if multi_year and (i == 0 or t.month == 1 or t.year != ticks[i - 1].year):
                label += f" {t.year}"
            text.append(label)
    else:
        n = min(max_ticks, span + 1)
        ticks = list(pd.DatetimeIndex(pd.date_range(lo, hi, periods=n)).normalize().unique())
        text = [ui.fmt_date(t) for t in ticks]
    fig.update_xaxes(tickmode="array", tickvals=list(ticks), ticktext=text,
                     hoverformat="%d/%m/%Y")


def legend_below(fig, y: float = -0.12) -> None:
    """Horizontal legend centred under the plot (e.g. radar charts, whose top
    axis label would collide with the default top legend)."""
    fig.update_layout(legend=dict(orientation="h", yanchor="top", y=y,
                                  xanchor="center", x=0.5))


def html_legend(items: list[tuple[str, str]]) -> None:
    """Compact legend under a chart: [(css background, label)] with the ui dot style."""
    spans = "".join(f'<span><i class="gt-dot" style="background:{bg}"></i>{html.escape(str(label))}</span>'
                    for bg, label in items)
    st.html(f'<div class="gt-legend">{spans}</div>')


# ── Tables ───────────────────────────────────────────────────────────────────

def it_table(df: pd.DataFrame, formats: dict, **kwargs) -> None:
    """st.dataframe with Italian number formatting through a pandas Styler
    (display values only: sorting still uses the raw numbers)."""
    fmt = {c: f for c, f in formats.items() if c in df.columns}
    kwargs.setdefault("width", "stretch")
    kwargs.setdefault("hide_index", True)
    st.dataframe(df.style.format(fmt, na_rep="—"), **kwargs)


def num_fmt(dec: int = 1, unit: str = ""):
    """Formatter for it_table: Italian number with optional unit."""
    suffix = f" {unit}" if unit else ""
    return lambda v: "—" if v is None or pd.isna(v) else f"{ui.fmt_num(v, dec)}{suffix}"


# ── Warnings / links ─────────────────────────────────────────────────────────

def bodyweight_warning(body: str | None = None) -> None:
    """RTV needs the bodyweight: explain it and link to the Profilo page."""
    ui.callout(body or ("Senza peso corporeo l'RTV degli esercizi con carico vale zero: "
                        "registralo nel Profilo per vedere volumi e confronti corretti."),
               title="Manca il peso corporeo", tone="warn")
    st.page_link("views/profile.py", label="Registra il peso nel Profilo",
                 icon=":material/monitor_weight:")


def coach_button(label: str, focus: str, key: str) -> None:
    """Tertiary button that opens the Coach page on a given focus."""
    if st.button(label, icon=":material/psychology:", type="tertiary", key=key):
        st.session_state["nav_coach_focus"] = focus
        st.switch_page("views/coach.py")
