import html
import json
import os
import re
from urllib.parse import urlsplit

import pandas as pd
import requests

from data_manager import get_bodyweight_on
from config import MUSCLES, EX_MUSCLES, get_bodyweight_fraction, get_exercise_meta

# ── LLM backend selection ─────────────────────────────────────────────────────
# Change this flag to switch between Claude and Ollama (default; settings.json
# llm_backend / ollama_model / claude_model override it at runtime)
LLM_BACKEND = "ollama"  # "claude" or "ollama"

OLLAMA_MODEL = "gemma4:12b-it-qat" #"qwen3.5:9b"
OLLAMA_BASE_URL = "http://localhost:11434/v1"
OLLAMA_HOST = "http://localhost:11434"

CLAUDE_MODEL = "claude-sonnet-5-5"
CLAUDE_MAX_TOKENS = 1500

BACKENDS = ("claude", "ollama")

# ── System prompt ─────────────────────────────────────────────────────────────

SYSTEM_PROMPT = """You are an expert strength and conditioning coach
analyzing personal training data.

SESSION HISTORY lists exercises in this format:
  EXERCISE: LOAD kg × SETS×REPS (X% of intermediate)

"X% of intermediate" is the working weight as a percentage of the
strengthlevel.com intermediate 1RM standard for that exercise,
adjusted for the athlete's bodyweight.
  - 100% = at intermediate standard
  - >100% = above intermediate
  - <100% = still developing toward intermediate
Use this figure to assess relative strength level per exercise.
Never penalize isolation exercises for low absolute kg — evaluate
them through the % figure. A lateral raise or curl at 80% of
intermediate is a solid result.

MUSCLE GROUP SCORES (0.0–1.0) are normalized within the analysis
period: 1.0 = most-trained group this period. Use these for muscle
balance analysis only. They are relative, not absolute.

OTHER SPORTS, when present, lists non-gym activities (running, padel,
cycling, ...) with duration, distance, pace and RPE. Their training
load is sRPE = minutes × RPE (arbitrary units); gym sessions that log
duration and RPE get the same sRPE, so the two are comparable. Use it
to judge total load, fatigue and recovery — never as muscle-group volume.

The athlete's persistent notes contain injuries and hard constraints —
treat them as absolute limits. Never suggest anything that conflicts.

Do not draw conclusions from a single session: a pattern needs at
least two data points. If an exercise appears only once, say so
explicitly instead of treating it as a trend or a weakness.

Be direct and specific. Every observation must cite an actual number
from the data. No generic advice. Max 500 words.

Write the whole answer in Italian, addressing the athlete informally
("tu"). Keep exercise names exactly as they appear in the data.

Always end your response with a short quote from the movie
"Dodgeball: A True Underdog Story" (2004), ideally one that fits the
analysis. This is mandatory.
"""


# ── Backend / model resolution ────────────────────────────────────────────────

def _settings() -> dict:
    try:
        from data_manager import load_settings
        return load_settings()
    except Exception:
        return {}


def get_backend_info() -> tuple[str, str]:
    """(backend, model) in use: settings.json overrides, else the module defaults."""
    s = _settings()
    backend = s.get('llm_backend') or LLM_BACKEND
    if backend not in BACKENDS:
        backend = LLM_BACKEND
    if backend == "claude":
        model = s.get('claude_model') or CLAUDE_MODEL
    else:
        model = s.get('ollama_model') or OLLAMA_MODEL
    return backend, model


def get_client():
    """Return the appropriate LLM client for the selected backend."""
    backend, _ = get_backend_info()
    if backend == "claude":
        import anthropic
        return anthropic.Anthropic()
    else:
        from openai import OpenAI
        return OpenAI(
            base_url=OLLAMA_BASE_URL,
            api_key="ollama"  # required by the OpenAI client but not verified by Ollama
        )


def _messages(prompt: str, system_prompt: str) -> list[dict]:
    messages = []
    if system_prompt:
        messages.append({"role": "system", "content": system_prompt})
    messages.append({"role": "user", "content": prompt})
    return messages


def call_llm(prompt: str, system_prompt: str = SYSTEM_PROMPT) -> str:
    """Call the selected LLM backend and return the response text."""
    backend, model = get_backend_info()
    if backend == "claude":
        client = get_client()
        kwargs = {"system": system_prompt} if system_prompt else {}
        message = client.messages.create(
            model=model,
            max_tokens=CLAUDE_MAX_TOKENS,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        )
        return message.content[0].text
    else:
        from ollama import Client
        client = Client(host=OLLAMA_HOST)
        resp = client.chat(
            model=model,
            messages=_messages(prompt, system_prompt),
            think=False,
            options={"temperature": 0.4}
        )
        return resp.message.content


def stream_llm(prompt: str, system_prompt: str = SYSTEM_PROMPT):
    """
    Generator yielding the response text in chunks as the model writes it
    (same backend, model and settings as call_llm). Use with st.write_stream.
    """
    backend, model = get_backend_info()
    if backend == "claude":
        import anthropic
        client = anthropic.Anthropic()
        kwargs = {"system": system_prompt} if system_prompt else {}
        with client.messages.stream(
            model=model,
            max_tokens=CLAUDE_MAX_TOKENS,
            messages=[{"role": "user", "content": prompt}],
            **kwargs,
        ) as stream:
            for text in stream.text_stream:
                if text:
                    yield text
    else:
        from ollama import Client
        client = Client(host=OLLAMA_HOST)
        for chunk in client.chat(
            model=model,
            messages=_messages(prompt, system_prompt),
            think=False,
            stream=True,
            options={"temperature": 0.4}
        ):
            msg = getattr(chunk, 'message', None)
            piece = getattr(msg, 'content', None) if msg is not None else None
            if piece:
                yield piece


def _ollama_models() -> list[str] | None:
    """Model names pulled in the local Ollama, or None when Ollama is unreachable."""
    try:
        r = requests.get(f"{OLLAMA_HOST}/api/tags", timeout=1.5)
        r.raise_for_status()
        return [m.get('name') or m.get('model') for m in r.json().get('models', [])
                if m.get('name') or m.get('model')]
    except Exception:
        return None


def list_ollama_models() -> list[str]:
    """Models available in the local Ollama ([] when it is not running)."""
    return _ollama_models() or []


def _model_pulled(model: str, names: list[str]) -> bool:
    if model in names:
        return True
    if ':' not in model:
        return f"{model}:latest" in names
    return False


def llm_status() -> tuple[bool, str]:
    """
    (ok, detail in Italian) for the configured backend.
    ollama: localhost:11434 reachable (1.5 s timeout) and the model pulled;
    claude: ANTHROPIC_API_KEY set (its value is never read out).
    """
    backend, model = get_backend_info()
    if backend == "claude":
        if os.environ.get("ANTHROPIC_API_KEY", "").strip():
            return True, f"Claude pronto · modello {model}"
        return False, ("Chiave API mancante: imposta la variabile d'ambiente "
                       "ANTHROPIC_API_KEY e riavvia l'app.")
    names = _ollama_models()
    if names is None:
        return False, ("Ollama non risponde su localhost:11434: avvialo "
                       "(«ollama serve») e riprova.")
    if _model_pulled(model, names):
        return True, f"Ollama attivo · modello {model} pronto"
    return False, f"Il modello {model} non è installato: esegui «ollama pull {model}»."


# ── Context builders ──────────────────────────────────────────────────────────

def _safe_get(row, col, default=None):
    """Read a DataFrame row field, returning default for NaN / missing."""
    v = row.get(col, default)
    if v is None:
        return default
    if isinstance(v, float) and pd.isna(v):
        return default
    return v


def _fmt_kg(v: float) -> str:
    """Format a load without losing half-kilo steps: 22.5 → '22.5', 20.0 → '20'."""
    return f"{float(v):g}"


def _valid_bw(v) -> float:
    """Bodyweight as float, 0.0 for None/NaN (NaN is truthy, so `or 0` is not enough)."""
    if v is None or pd.isna(v):
        return 0.0
    return float(v)


def _format_exercise_line(row, bw: float) -> str | None:
    """
    Format one exercise row for the session history block.
    Returns None for excluded-type exercises (they are silently skipped).
    """
    name = row['exercise']

    if row['skipped']:
        return f"  - {name}: SKIPPED"
    if row['type'] == 'excluded':
        return None

    sets        = int(_safe_get(row, 'sets',        1))
    reps        = int(_safe_get(row, 'reps',        10))
    set_type    = str(_safe_get(row, 'set_type',    'standard'))
    v2_raw      = _safe_get(row, 'value2',      None)
    value2      = float(v2_raw) if v2_raw is not None else None
    ra_raw      = _safe_get(row, 'reps_actual', None)
    reps_actual = int(ra_raw) if ra_raw is not None else None
    vd_raw      = _safe_get(row, 'value_drop',  None)
    value_drop  = float(vd_raw) if vd_raw is not None else None
    rd_raw      = _safe_get(row, 'reps_drop',   None)
    reps_drop   = int(rd_raw) if rd_raw is not None else None

    if row['type'] == 'timed':
        # reps > 0: row older than the sets column, its sets are only a backfill
        prefix = f"{sets}×" if sets > 1 and not int(_safe_get(row, 'reps', 0)) else ''
        return f"  - {name}: {prefix}{int(row['value'])}s"

    load    = row['value']
    ex_type = row['type']

    # For amrap/drop_inverse/fixed_plus the special final set is counted within sets,
    # so base_sets = sets - 1 are the plain straight sets.
    base_sets = sets - 1 if set_type in ('amrap', 'drop_inverse', 'fixed_plus') else sets

    if ex_type == 'bodyweight':
        label = f"  - {name}: BW × {base_sets}×{reps}"
    elif ex_type == 'weighted_bw':
        sign = '+' if load >= 0 else ''
        label = f"  - {name}: BW {sign}{_fmt_kg(load)} kg × {base_sets}×{reps}"
    else:
        label = f"  - {name}: {_fmt_kg(load)} kg × {base_sets}×{reps}"

    # Append final-set detail for each special set type
    if set_type == 'amrap' and reps_actual is not None:
        label += f" + AMRAP {reps_actual} reps"
    elif set_type == 'drop_inverse' and value2 is not None:
        up_reps = reps_actual if reps_actual is not None else reps
        label += f" + {_fmt_kg(value2)} kg × {up_reps} reps"
        if value_drop is not None:
            dr = reps_drop if reps_drop is not None else reps
            label += f" → drop {_fmt_kg(value_drop)} kg × {dr} reps"
    elif set_type == 'fixed_plus' and value2 is not None:
        label += f" + {_fmt_kg(value2)} kg (final)"
    elif set_type not in ('standard', 'none', ''):
        label += f" [{set_type}]"

    if ex_type in ('bodyweight', 'weighted_bw'):
        fraction = get_bodyweight_fraction(name)
        if fraction < 1:
            label += f" (moves ~{fraction:.0%} of BW)"

    if ex_type == 'weighted' and bw:
        meta = get_exercise_meta(name)
        coeff = meta.get('reference_bw_coefficient')
        if coeff:
            perf_pct = int((load / (float(coeff) * bw)) * 100)
            label += f" ({perf_pct}% of intermediate)"

    return label


def _session_effort_line(first_row) -> str | None:
    """'Duration: 62 min · Session RPE: 8 · sRPE load: 496 AU' when logged."""
    dur = _safe_get(first_row, 'duration_min')
    rpe = _safe_get(first_row, 'rpe')
    parts = []
    if dur is not None:
        parts.append(f"Duration: {float(dur):g} min")
    if rpe is not None:
        parts.append(f"Session RPE: {float(rpe):g}/10")
    if dur is not None and rpe is not None:
        parts.append(f"sRPE load: {float(dur) * float(rpe):.0f} AU")
    return " · ".join(parts) if parts else None


def build_session_summary(df: pd.DataFrame, n_sessions: int = 10) -> str:
    """
    Build a text summary of the most recent N sessions for LLM context.
    Requires a 'bodyweight' column in df (via enrich_with_bodyweight).
    Includes sets, reps, set_type, and reps_actual where available, plus the
    session duration / RPE when logged.
    """
    if df.empty:
        return "No sessions recorded yet."

    recent_ids = (
        df[['session_id', 'date']]
        .drop_duplicates()
        .sort_values('date', ascending=False)
        .head(n_sessions)['session_id']
        .tolist()
    )
    df_recent = df[df['session_id'].isin(recent_ids)]

    lines = []
    for sid in recent_ids:
        sess = df_recent[df_recent['session_id'] == sid]
        date = sess.iloc[0]['date']
        day_name = sess.iloc[0]['day_name']
        note = sess.iloc[0]['note'] if pd.notna(sess.iloc[0]['note']) else ''
        bw = _valid_bw(sess.iloc[0].get('bodyweight')
                       if 'bodyweight' in sess.columns
                       else get_bodyweight_on(date))

        lines.append(f"\n--- {date} | {day_name} ---")
        if bw:
            lines.append(f"Bodyweight: {bw} kg")
        effort = _session_effort_line(sess.iloc[0])
        if effort:
            lines.append(effort)
        if note:
            lines.append(f"Note: {note}")

        for _, row in sess.iterrows():
            line = _format_exercise_line(row, bw)
            if line is not None:
                lines.append(line)

    return '\n'.join(lines)


def build_muscle_summary(df_current, df_previous=None, weeks=None) -> str:
    """
    Weekly RTV per muscle, compared with the reference athlete and with the
    previous period. weeks: (current, previous) calendar weeks covered, from
    metrics.period_weeks; the span of each DataFrame when missing.
    """
    from metrics import compute_muscle_scores, get_reference_rtv_weekly, period_weeks

    if weeks is None:
        weeks = tuple(period_weeks('all', d, None if d is None or d.empty else d['date'].max())[0]
                      for d in (df_current, df_previous))
    cur = compute_muscle_scores(df_current, 'rtv', weeks[0])
    ref = get_reference_rtv_weekly()
    has_ref = sum(ref.values()) > 0

    lines = [f"\nWeekly muscle load (RTV per week, averaged over {weeks[0]:.1f} weeks):"]
    if has_ref:
        lines += ["The reference is a 75 kg intermediate athlete following this same routine in full.",
                  "Compare muscle groups by % of reference, not by raw RTV: the routine gives each",
                  "group a different amount of work. RTV measures training volume, not strength."]
    for m in MUSCLES:
        line = f"  {m:<15} {cur[m]:.1f}"
        if ref[m] > 0:
            line += f" | reference {ref[m]:.1f} | {cur[m] / ref[m]:.0%} of reference"
        lines.append(line)

    if df_previous is not None and not df_previous.empty:
        prev = compute_muscle_scores(df_previous, 'rtv', weeks[1])
        lines.append(f"\nChange vs previous period (RTV per week, previous: {weeks[1]:.1f} weeks):")
        for m in MUSCLES:
            delta = cur[m] - prev[m]
            threshold = 0.05 * max(prev[m], cur[m])      # under 5% is noise
            arrow = '▲' if delta > threshold else ('▼' if delta < -threshold else '=')
            lines.append(f"  {m:<15} {arrow} {delta:+.1f} (from {prev[m]:.1f} to {cur[m]:.1f})")

    return '\n'.join(lines)


def build_activities_summary(activities: pd.DataFrame | None, max_items: int = 30) -> str:
    """
    Text block with the non-gym activities (pass them already filtered to the
    analysis period): one line per activity, newest first, plus totals.
    Returns '' when there are none.
    """
    if activities is None or len(activities) == 0:
        return ''
    from config import get_sport, get_sports
    from metrics import activity_load, pace_text

    sports = get_sports()
    acts = activities.copy()
    if 'start_time' not in acts.columns:
        acts['start_time'] = ''
    acts['start_time'] = acts['start_time'].fillna('').astype(str)
    acts = acts.sort_values(['date', 'start_time'], ascending=False)

    lines = []
    total_min = total_load = 0.0
    for _, r in acts.iterrows():
        sport = str(_safe_get(r, 'sport', 'altro'))
        info = get_sport(sport, sports)
        dur = _safe_get(r, 'duration_min')
        dist = _safe_get(r, 'distance_km')
        parts = [str(r['date']), info['label']]
        title = _safe_get(r, 'title', '')
        if title:
            parts.append(f'"{title}"')
        if dur is not None:
            parts.append(f"{float(dur):g} min")
            total_min += float(dur)
        if dist is not None and float(dist) > 0:
            parts.append(f"{float(dist):g} km")
        pace = pace_text(sport, dur, dist)
        if pace:
            parts.append(pace)
        elev = _safe_get(r, 'elevation_m')
        if elev is not None and float(elev) > 0:
            parts.append(f"+{float(elev):.0f} m")
        hr = _safe_get(r, 'avg_hr')
        if hr is not None:
            parts.append(f"avg HR {float(hr):.0f}")
        rpe = _safe_get(r, 'rpe')
        if rpe is not None:
            parts.append(f"RPE {float(rpe):g}")
        load = activity_load(r)
        if load is not None:
            parts.append(f"sRPE {load:.0f} AU")
            total_load += load
        note = _safe_get(r, 'note', '')
        if note:
            parts.append(f"note: {note}")
        lines.append("  - " + " | ".join(parts))

    shown = lines[:max_items]
    head = (f"{len(lines)} activities, {total_min:.0f} min total, "
            f"sRPE load {total_load:.0f} AU")
    if len(lines) > max_items:
        shown.append(f"  ... and {len(lines) - max_items} older activities")
    return head + "\n" + "\n".join(shown)


# ── Main analysis ─────────────────────────────────────────────────────────────

_FOCUS_INSTRUCTIONS = {
    'general': """\
Identify the 2-3 most meaningful patterns in the recent session data. Comment on
training consistency, load trends, and whether RTV distribution across muscle groups
reflects the stated goal. Flag anything that looks like stagnation or imbalance.""",

    'balance': """\
Analyze the muscle load distribution in detail. Identify which groups are over or
undertrained relative to the others and relative to the stated goal. Distinguish
between structural imbalances (persistent across periods) and recent ones (last 1-2
sessions). Suggest one concrete corrective action.""",

    'progression': """\
For each major exercise in the recent history, assess whether load and RTV are
trending upward, flat, or declining. Flag any exercise where progress has stalled
for 3 or more sessions. Note whether the athlete is progressing faster on compounds
or isolations. Consider set_type context — an AMRAP set with increasing reps_actual
over time is valid evidence of progression even without load increases.""",

    'next_session': """\
Based on the most recent session, the current muscle load distribution, and any
limitations in the persistent notes, recommend a specific approach for the next
training session. Name the day type. For each exercise, suggest whether to maintain,
increase, or reduce load, and whether to push the final set to failure. Be concrete —
give actual numbers where the data supports it.""",
}

_QUESTION_INSTRUCTION = """\
The athlete asks: "{question}"
Answer this question directly, using the data above as evidence and citing the
numbers that support your answer. If the data cannot answer it, say what is
missing instead of guessing. Stay focused on the question."""

FOCUS_OPTIONS = ['general', 'balance', 'progression', 'next_session', 'question']
FOCUS_LABELS_IT = {
    'general':      'Analisi generale',
    'balance':      'Equilibrio muscolare',
    'progression':  'Progressione carichi',
    'next_session': 'Prossima sessione',
    'question':     'Domanda libera',
}


def build_analysis_prompt(user_profile: dict, df_current, df_previous=None,
                          focus: str = 'general', activities=None,
                          question: str | None = None, weeks=None) -> str:
    """
    User message for the coach: athlete profile, recent sessions, muscle
    distribution, other sports (when given) and the focus instruction.
    focus: 'general' | 'balance' | 'progression' | 'next_session' | 'question'
    ('question' needs `question`, the athlete's free question).
    user_profile keys: bodyweight, goal, memory, optional name.
    weeks: (current, previous) weeks covered, see build_muscle_summary.
    """
    session_summary = build_session_summary(df_current)
    muscle_summary = build_muscle_summary(df_current, df_previous, weeks)
    if focus == 'question' and question and question.strip():
        focus_instruction = _QUESTION_INSTRUCTION.format(question=question.strip())
    else:
        focus_instruction = _FOCUS_INSTRUCTIONS.get(focus, _FOCUS_INSTRUCTIONS['general'])

    name_line = (f"- Name: {user_profile['name']}\n"
                 if user_profile.get('name') else '')
    activities_block = build_activities_summary(activities)
    sports_section = (f"\n\nOTHER SPORTS IN THE PERIOD:\n{activities_block}"
                      if activities_block else '')

    prompt = f"""ATHLETE PROFILE:
{name_line}- Current body weight: {user_profile.get('bodyweight', 'not available')} kg
- Goal: {user_profile.get('goal', 'not specified')}
- Persistent notes (injuries, limitations, long-term goals): {user_profile.get('memory', 'none')}

RECENT SESSION HISTORY:
{session_summary}

{muscle_summary}{sports_section}

ANALYSIS FOCUS:
{focus_instruction}"""
    return prompt


def get_llm_analysis(user_profile: dict, df_current, df_previous=None,
                     focus: str = 'general', activities=None,
                     question: str | None = None) -> str:
    """
    Generate training analysis via LLM (blocking; see stream_llm +
    build_analysis_prompt for streaming).
    focus: 'general' | 'balance' | 'progression' | 'next_session' | 'question'
    """
    return call_llm(build_analysis_prompt(user_profile, df_current, df_previous,
                                          focus, activities, question))


# ── Exercise library helpers (muscle weights via LLM / ExRx) ─────────────────

_MUSCLE_KEYS = ['chest', 'shoulders', 'triceps', 'back', 'biceps',
                'quads', 'hamstrings', 'glutes', 'adductors', 'calves', 'core']

_JSON_SYSTEM = 'You are a biomechanics expert. Respond with valid JSON only.'


def _parse_weights(response: str) -> dict:
    """
    {muscle key: weight >= 0.05} from the first JSON object of an LLM answer, {} if none.
    Models repeat a key ("back" for the lats, "back" again for the rhomboids) and append
    corrected objects after the first: repeated keys are added up (json alone would keep
    only the last one) and whatever follows the first object is ignored.
    """
    def add_up(pairs):
        out: dict = {}
        for k, v in pairs:
            if k in _MUSCLE_KEYS:
                out[k] = out.get(k, 0.0) + float(v)
        return out

    start = response.find('{')
    if start == -1:
        return {}
    data, _ = json.JSONDecoder(object_pairs_hook=add_up).raw_decode(response, start)
    return {k: round(v, 3) for k, v in data.items() if v >= 0.05}


def suggest_muscles(name: str, ex_type: str) -> dict | None:
    """Ask the LLM for fractional muscle weights of an exercise ({key: weight} or None)."""
    prompt = (
        f'You are a biomechanics expert. For the exercise "{name}" (type: {ex_type}), '
        'return the primary muscle contributions as a JSON object.\n'
        f'Use only these keys: {", ".join(_MUSCLE_KEYS)}.\n'
        'Muscles that assist the main one (triceps in presses, biceps in rows and pulldowns) '
        'get about a third of its share; muscles that only stabilise get nothing.\n'
        'Values must be floats that sum to exactly 1.0. Include only muscles with weight >= 0.05.\n'
        'Return ONLY the JSON object, no explanation, no markdown. Example:\n'
        '{"chest": 0.5, "shoulders": 0.3, "triceps": 0.2}'
    )
    try:
        response = call_llm(prompt, system_prompt=_JSON_SYSTEM)
        filtered = _parse_weights(response)
        return filtered or None
    except Exception:
        return None


def search_exrx_url(exercise_name: str) -> str | None:
    """First exrx.net/WeightExercises URL found for an exercise (DuckDuckGo HTML), or None."""
    try:
        query = f"site:exrx.net/WeightExercises {exercise_name}"
        url   = f"https://html.duckduckgo.com/html/?q={requests.utils.quote(query)}"
        resp  = requests.get(url, headers={'User-Agent': 'Mozilla/5.0'}, timeout=8)
        resp.raise_for_status()
        matches = re.findall(r'https?://(?:www\.)?exrx\.net/WeightExercises[^\s"<>&]+', resp.text)
        return matches[0] if matches else None
    except Exception:
        return None


def fetch_page_text(url: str, max_chars: int = 4000) -> str:
    """Visible text of a web page (scripts, styles and tags stripped), '' on failure.

    Browser-like headers avoid bot detection, but never advertise an encoding requests
    cannot decode: with "br" and no brotli package the text is binary garbage.
    """
    try:
        headers = {
            "User-Agent":      "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
            "Accept":          "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
            "Accept-Language": "en-US,en;q=0.5",
            "Accept-Encoding": "gzip, deflate",
            "Connection":      "keep-alive",
        }
        resp = requests.get(url, headers=headers, timeout=10)
        resp.raise_for_status()
        text = re.sub(r'(?is)<(script|style|noscript)\b.*?</\1\s*>', ' ', resp.text)
        text = re.sub(r'(?s)<!--.*?-->', ' ', text)
        text = re.sub(r'(?i)</li\s*>', '; ', text)      # keep list items apart
        text = re.sub(r'<[^>]+>', ' ', text)
        text = re.sub(r'\s+', ' ', html.unescape(text)).replace(' ;', ';').strip()
        return text[:max_chars]
    except Exception:
        return ''


# ExRx muscle name → muscle key. Small muscles that would only add noise (coracobrachialis,
# pectoralis minor, serratus, sartorius, gracilis…) are left out on purpose.
_EXRX_MUSCLES = [(re.compile(p), k) for p, k in (
    (r'\bpectoralis major\b', 'chest'),
    (r'\bdeltoid', 'shoulders'),
    (r'\btriceps\b', 'triceps'),
    (r'\b(biceps brachii|brachialis|brachioradialis)\b', 'biceps'),
    (r'\b(latissimus|trapezius|rhomboids?|teres|infraspinatus|back)\b', 'back'),
    (r'\b(quadriceps|rectus femoris|vastus)\b', 'quads'),
    (r'\b(hamstrings?|biceps femoris|semitendinosus|semimembranosus)\b', 'hamstrings'),
    (r'\b(gluteus|hip abductors)\b', 'glutes'),
    (r'\b(adductors|adductor magnus)\b', 'adductors'),
    (r'\b(gastrocnemius|soleus)\b', 'calves'),
    (r'\b(abdominis|obliques|iliopsoas|psoas|hip flexors|erector spinae|quadratus lumborum'
     r'|ilioc[ao]stalis)\b', 'core'),
)]
# How much a synergist works compared with the target (1.0). ExRx lists muscles without
# quantities: a helper that really drives the movement gets about a third, a bit less than the
# half set usually credited to indirect work; the others only a trace.
_HELPER_SCORE, _MINOR_SCORE = 0.35, 0.1
_HELPERS = {
    'chest':      ('shoulders', 'triceps'),
    'shoulders':  ('triceps',),
    'triceps':    ('chest', 'shoulders'),
    'back':       ('biceps',),
    'quads':      ('glutes', 'adductors'),
    'hamstrings': ('glutes', 'adductors'),
    'glutes':     ('quads', 'hamstrings'),
    # Single target muscles whose helpers differ from the rest of their group
    'deltoid, posterior': ('back',),
    'erector spinae':     ('glutes', 'hamstrings', 'quads'),
}


def exrx_scores(section: str) -> dict:
    """
    {muscle key: score} from an ExRx muscle list ("Target …; Synergists …; …;"), {} when no
    target is recognised. Fixed names and a fixed rule: same list, same result, no LLM.
    """
    def keys(text: str) -> list:
        return [k for name in text.lower().split(';') for p, k in _EXRX_MUSCLES if p.search(name)]

    target, _, synergists = section.partition('Synergists')
    scores = {k: 1.0 for k in keys(target)}
    single = [m for m in ('deltoid, posterior', 'erector spinae') if m in target.lower()]
    helpers = {h for k in single or scores for h in _HELPERS.get(k, ())}
    if scores:
        for k in keys(synergists):
            scores.setdefault(k, _HELPER_SCORE if k in helpers else _MINOR_SCORE)
    return scores


def enrich_from_page(exercise_name: str, page_text: str) -> dict | None:
    """Muscle weights the LLM reads in an ExRx muscle list ({key: weight} or None): the
    fallback for lists whose target is not in _EXRX_MUSCLES."""
    prompt = (
        f'You are a biomechanics expert. Below is the muscle list of the exercise "{exercise_name}" '
        'from its ExRx page. Turn it into fractional weights as a JSON object.\n'
        'Target muscles get the largest share. A synergist that drives the movement together '
        'with the target gets about a third of its share, the others 0.05. '
        'Never add a muscle that is not listed. Use each key once, adding up its muscles.\n'
        f'Use only these keys: {", ".join(_MUSCLE_KEYS)}. Muscles without a key count towards '
        'the closest one; erector spinae and hip flexors are core.\n'
        'Values must be floats that sum to exactly 1.0. Include only muscles with weight >= 0.05.\n'
        'Return ONLY the JSON object, no explanation, no markdown.\n\n'
        f'Muscle list:\n{page_text}'
    )
    try:
        response = call_llm(prompt, system_prompt=_JSON_SYSTEM)
        filtered = _parse_weights(response)
        if not filtered or sum(filtered.values()) < 0.5:
            return None
        return filtered
    except Exception:
        return None


def normalize_exrx_url(url: str | None) -> str | None:
    """ExRx page URL with its scheme (a pasted "exrx.net/…" works too), None if not ExRx."""
    url = (url or '').strip()
    if url and '://' not in url:
        url = f'https://{url}'
    try:
        parts = urlsplit(url)
        host = (parts.hostname or '').lower()
    except ValueError:
        return None
    is_exrx = host == 'exrx.net' or host.endswith('.exrx.net')
    return url if is_exrx and parts.scheme in ('http', 'https') and parts.path.strip('/') else None


def exrx_muscle_section(page_text: str) -> str:
    """The "Muscles: Target / Synergists" lists of an ExRx page, '' if missing.

    Stabilizers are left out: they only hold the position, yet the LLM gives them a share
    (a hammer curl came out 25% shoulders and back).
    """
    m = re.search(r'\bMuscles\s+(Target\b.*?)'
                  r'(?=\s*\b(?:(?:Dynamic |Antagonist )?Stabilizers|Exercise Directory)\b|$)',
                  page_text)
    return m.group(1)[:1500].strip() if m else ''


def _to_weights(scores: dict) -> dict:
    """Scores → weights with two decimals that sum to 1, without shares under 5%."""
    total = sum(scores.values())
    kept = {k: v for k, v in scores.items() if v / total >= 0.05}
    total = sum(kept.values())
    weights = {k: round(v / total, 2) for k, v in kept.items()}
    top = max(weights, key=weights.get)
    weights[top] = round(weights[top] + 1.0 - sum(weights.values()), 2)
    return weights


def muscles_from_exrx(exercise_name: str, url: str) -> tuple[dict | None, str]:
    """
    Muscle weights read from an ExRx exercise page: ({key: weight} summing to 1, 'ok') or
    (None, reason), reason being 'url' (not an ExRx link), 'download', 'page' (no muscle
    list on it) or 'llm'. The LLM is asked only about a list with an unknown target, and only
    ever sees that list: without one it would guess from the exercise name and the guess
    would be stored as ExRx data.
    """
    url = normalize_exrx_url(url)
    if not url:
        return None, 'url'
    page = fetch_page_text(url, max_chars=20000)
    if not page:
        return None, 'download'
    section = exrx_muscle_section(page)
    if not section:
        return None, 'page'
    muscles = exrx_scores(section) or enrich_from_page(exercise_name or 'this exercise', section)
    if not muscles:
        return None, 'llm'
    return _to_weights(muscles), 'ok'
