# Gym Tracker — Claude Code Context

## What this is
Personal training and sport log with AI-powered workout analysis. Tracks gym
sessions and sport activities, computes Relative Training Volume (RTV) per muscle
group and sRPE training load, and generates narrative coaching via LLM. Built as a
portfolio project demonstrating structured AI integration with real, personal data.

## Stack
Python · Streamlit (multipage) · Pandas · Plotly · Anthropic API · Ollama · pytest

## Project structure
- app.py — multipage shell only: page config, init_files, reload_exercises, CSS,
  logo, `st.navigation(position="top")`
- views/ — one Streamlit page per file (see Pages); helpers for a page live in
  views/<page>_*.py
- ui.py — design system: global CSS (`inject_css`), colour tokens, chart helpers
  (`style_fig`/`plot`), Italian formatters, HTML components (tiles, badges, rings…)
- .streamlit/config.toml — theme (light + dark), fonts, static serving
- static/ — logo and favicon
- paths.py — data folder resolution (`GYM_DATA_DIR` env var, else ./data)
- config.py — exercise library loader, muscle mapping, SPORTS catalog
- library.py — exercises.json I/O: effective days, routine editing and sync,
  exercise CRUD/rename
- data_manager.py — sessions, activities, bodyweight, settings, coach history,
  workout draft, backup; schema defaults
- metrics.py — RTV, muscle scoring, period filtering, 1RM, records, sport stats,
  training load / ACWR, consistency, dashboard aggregates
- llm.py — LLM backends (call + stream), prompt building, ExRx/muscle suggestion
- hevy_importer.py — Hevy CSV import
- scripts/make_demo_data.py — synthetic demo dataset; scripts/ui_gallery.py — design
  system gallery
- tests/ — pytest suite (golden RTV/e1RM tests, data layer, library, metrics)
- launch.bat — Windows one-click launcher
- data/ — personal training data (gitignored, never touch)
- data/exercises.json — exercise library with muscle weights, set types, metadata
- assets/ — screenshots for README

## Pages (top navigation)
1. Oggi (views/today.py, default) — daily dashboard: next suggested workout, week
   progress vs weekly target, streak, recent records and stalls, muscles last 7 days
   vs reference, load status, last session/activity, mini consistency heatmap
2. Allenamento (views/workout.py) — Registra: card-based session logging (draft
   persisted to disk), PR summary on save, edit mode; Storico: filtered, paginated
   history with edit/delete
3. Sport (views/sport.py) — log/edit sport activities, activity list, per-sport stats
   and personal bests, custom sports
4. Analisi (views/analysis.py) — Muscoli (radar + bar list vs reference athlete) ·
   Trend (weekly RTV per muscle) · Costanza (day/week calendars, gym + sport) ·
   Progressi (records/stalls, load + e1RM, RTV) · Carico (weekly sRPE, ACWR)
5. Coach (views/coach.py) — AI coaching: four focus modes + free question, streamed
   answer, saved history
6. Profilo (views/profile.py) — Profilo (name, goal, weekly target, notes,
   bodyweight) · Schede (routine editor) · Esercizi (exercise library, AI muscle
   suggestion, ExRx) · Dati (Hevy import + mapping, backup, AI backend settings)

Cross-page hand-off uses `nav_*` session_state keys + `st.switch_page`, because
Streamlit wipes a page's widget state when you leave it. The target page pops the key
on arrival: `nav_workout_day_id` (0 = free workout; opens a draft for that day),
`nav_edit_session_id`, `nav_sport_id`, `nav_edit_activity_id`, `nav_progress_exercise`,
`nav_coach_focus`, `nav_profile_tab`. Deep links: Analisi `?sez=muscoli|trend|costanza|
progressi|carico`, Sport `?vista=registra|attivita|statistiche`, Profilo
`?sez=profilo|schede|esercizi|dati`. Pages read these query params by hand before the
widget renders: never use `bind="query-params"` on a widget with `format_func` or icons,
because Streamlit writes the formatted label to the URL and drops plain ids.

## Design system
All visuals go through ui.py: `ui.page_header`, `ui.section`, `ui.stat_tiles`,
`ui.card`, `ui.bar_list`, `ui.badge`, `ui.empty_state`, `ui.style_fig` + `ui.plot`.
Chart colours: `ui.SERIES` (validated colour-blind-safe palette, fixed order, light/dark
variants via `st.context.theme`). Eight hues for 11 muscles: Polpacci and Adduttori share the
hue of Quadricipiti, Glutei that of Femorali, so stacked muscle charts must also pass
`marker_pattern=ui.muscle_pattern(m)`; never add a ninth hue;
status colours (`ui.GOOD/WARN/SERIOUS/CRIT`) always paired with icon + label.
Orange (`ui.ACCENT`) means gym everywhere; sports get `ui.sport_color(rank)` (rank by
all-time minutes, orange slot skipped) on every page, so a sport keeps its colour.
Custom CSS classes are prefixed `gt-`. `st.html` sanitises with DOMPurify: inline SVG
is stripped, and a style block whose text contains `<` followed by a letter is
dropped entirely. UI text is Italian (decimal comma via `ui.fmt_num`), code English.

## Key logic

### RTV (Relative Training Volume)
The core metric. Implemented in metrics.py. Formula by exercise type:
- weighted: `(load / (coeff × bodyweight)) × (reps / 10) × sets` — coeff is the
  optional per-exercise `reference_bw_coefficient` (default 1.0)
- bodyweight: `fraction × (reps / 10) × sets`
- weighted_bw: `((fraction × bodyweight + added_weight) / bodyweight) × (reps / 10) × sets`
  (never below 0)
- timed: `seconds per set / 120 × sets`. Timed rows are always logged with `reps = 0`; a
  timed row with reps > 0 predates the sets column (its 4×10 is a backfill) and counts 1 set
- excluded: always 0.0

`fraction` is the share of bodyweight the exercise really moves
(`config.get_bodyweight_fraction`): 1.0 for dips and pull-ups, `BODYWEIGHT_FRACTION` in
config.py for core work (e.g. Russian twists 0.15), `CORE_BODYWEIGHT_FRACTION` for any
unlisted exercise that is at least 50% core. These are biomechanical estimates and live in
the code, not in exercises.json. Without them light core work outscored a chest press.
Tonnage (`entry_volume_kg`) and `session_e1rm` use the same fraction.

For AMRAP set type: `sets` includes the AMRAP set; formula is `(sets-1)` standard
sets + 1 set at `reps_actual`. The final AMRAP set is within the `sets` count, not
added on top.
For drop_inverse set type: `sets` includes the up-set; formula is `(sets-1)` base
sets + 1 set at `value2 × (reps_actual or reps)`. The drop set (value_drop/reps_drop)
is stored but explicitly excluded from RTV.
For fixed_plus set type: `sets` includes the heavier final set; formula is `(sets-1)`
base sets + 1 set at `value2 × reps`. Falls back to standard when value2 is missing.

Muscle contribution is fractional, not binary. Each exercise has a `muscles`
dict in exercises.json mapping muscle group → weight (summing to 1.0).
RTV is multiplied by these weights when accumulating per-muscle scores; `muscle_split`
rescales weights that do not sum to 1.
The 11 keys (`library.MUSCLE_KEYS`) map one to one to the analysis groups
(`config._MUSCLE_KEY_MAP` → `config.MUSCLES`). The lower back (erector spinae) is core.

Period comparison scores are normalized by calendar weeks (RTV per week),
not session count — this makes different period lengths directly comparable
and scales correctly with the reference athlete. `metrics.period_weeks(period, df)` is the
single source for the weeks (Analisi and Coach): weeks before the first logged session are
not counted, minimum 1 week.

Do not simplify or replace RTV without explicit instruction.

### Exercise library
Defined in data/exercises.json. Loaded at startup by config.py, which merges
with hardcoded fallback defaults. Schema per exercise:
- name, type, day_ids, muscles (dict), set_type, no_amrap, variants, default,
  reference_load, source, exrx_url

`reload_exercises()` in config.py rebuilds DAYS, EX_MUSCLES and the metadata store
in place from the JSON; app.py calls it at the top of every Streamlit run, so
JSON changes apply without restarting. A hardcoded built-in day exercise is
dropped when its JSON record no longer lists that day in `day_ids`.

`get_exercise_meta(name)` in config.py returns the full metadata dict for any
exercise. Used by app.py for UI pre-population and by metrics.py for fractional
RTV per muscle.

`reference_load` is the representative load (kg or seconds) for a 75 kg reference
athlete. Used by `get_reference_rtv_weekly()` to auto-compute the reference athlete
benchmark without any hardcoded per-muscle values. Set to 0 for bodyweight/excluded
exercises and for weighted_bw exercises where 0 added weight is the reference point; when
it is 0 or missing, weighted_bw exercises in `config.REFERENCE_ADDED_LOAD` use that added
weight, and weighted/timed ones use the exercise's `default` load (neutral comparison).

### Reference athlete
Auto-computed by `get_reference_rtv_weekly()` in metrics.py: a 75 kg intermediate athlete
following the same routine (`library.get_effective_days()`: visible days, built-in and
custom) 4 times a week, at `reference_load`, with the sets and reps set on each exercise
(4×10 when not set) and at least `REFERENCE_BODYWEIGHT_REPS` on pure bodyweight exercises,
where a stronger athlete can only do more reps. It calls `compute_rtv` and `muscle_split`,
so athlete and reference always share one formula. Returns weekly RTV per muscle in Italian
muscle names. There is no hardcoded `REFERENCE_ATHLETE` in config.py.
Because it follows the athlete's own routine, compare muscles by % of reference: raw RTV
differs between groups by design. The Muscoli radar therefore plots % of reference when the
comparison is on (the reference is a regular ring at 100%) and raw RTV when it is off.
Never cap the reference's weekly sets per muscle: the athlete's own sets would not be capped,
so whoever follows the routine in full would show a core at 130-200% while the rest stays
below 100%.

### Routine sync on save
When a new session is saved with "Aggiorna la scheda" on, views/workout.py calls
`library.sync_routine(day_id, [(name, set_type), …])`, which compares the submitted
exercises against the day's list and writes structural changes back to exercises.json:
- Added exercises: append their `day_ids` entry for this day
- Removed exercises: remove this day from their `day_ids`
- Changed set_type: update `set_type` on the exercise record
- Order: stored as the day's `order` override in exercises.json `days`
Excluded warm-up exercises are hidden in the logger and never removed by the sync.
Editing a past session never syncs the routine.

Removing a hardcoded-only exercise (no JSON record) creates a JSON record with
the remaining days, so the removal sticks.

Built-in days (D1–D4) use `day_ids` on exercises (plus optional `order`/`hidden`
entries in `days`); custom days have a `days[i].exercises` list and are handled
separately. Built-in days can be hidden, never deleted. Day 0 is "Non assegnato"
(Hevy) / free workout: no prefill, no sync.

### Hevy import
Workouts whose title has no D1–D4 prefix are imported as day 0 "Non assegnato"
(`UNASSIGNED_DAY_ID` in hevy_importer.py): they count in muscle analysis but
never pre-populate a real day's form. The import preview lists them.

### Session data model
sessions.csv columns (one row per exercise per session):
`session_id, date, day_id, day_name, exercise, variant, type, sets, reps,
value, value2, set_type, reps_actual, value_drop, reps_drop, skipped, note,
duration_min, rpe` (the last two are session-level, nullable)

Old rows missing new columns are backfilled with safe defaults by load_sessions().
Writes always rewrite the whole file with the full schema (never append rows to a
file that may have an older column set).

### Other data files (all in the data folder, see paths.py)
- activities.csv — sport activities: `activity_id, date, start_time, sport, title,
  duration_min, distance_km, elevation_m, avg_hr, max_hr, calories, rpe, feeling, note`
  (sport ids from `config.SPORTS` or custom sports in settings)
- bodyweight.csv, memory.txt (persistent notes), goal.txt
- settings.json — athlete_name, weekly_target, llm_backend/ollama_model/claude_model
  overrides, custom_sports
- coach_history.json — saved AI analyses (newest first, max 100)
- workout_draft.json — the in-progress workout, so it survives reloads and page switches
- hevy_exercise_map.json — Hevy → app exercise names

### Sport and training load
Sport training load is session-RPE: `duration_min × rpe` (Foster). Gym sessions
contribute only when both duration_min and rpe are logged. ACWR = acute (7-day load) /
chronic (28-day load / 4); zones: <0.8 low, 0.8–1.3 optimal, 1.3–1.5 high, >1.5 very
high. Weekly target and streaks count gym sessions and sport activities together.

Bodyweight per session comes from `make_bodyweight_lookup()` in data_manager.py:
latest measurement on or before the date; sessions before the first measurement
use the earliest one. Always guard bodyweight against NaN (NaN is truthy).
Never add new columns without updating load_sessions() defaults.

### Set types
- standard — straight sets, no special final set
- amrap — final set to technical failure at same weight; logs reps_actual;
  sets count includes the AMRAP set
- drop_inverse — final set at increased weight (value2) to failure, then
  immediate drop to lower weight (value_drop) to failure; logs reps_actual + reps_drop;
  sets count includes the up-set; drop set excluded from RTV
- fixed_plus — final set at increased weight (value2), fixed reps, not to failure;
  sets count includes the final set
- none — no intensity modifier (warmup exercises, timed holds)

### 1RM estimation, records and stalls
`estimate_1rm(load, reps)` in metrics.py uses Epley formula: `load × (1 + reps/30)`.
Never used inside RTV calculations.
`session_e1rm(row)` takes the best e1RM of a logged row: base load × reps, AMRAP
final set × reps_actual, drop_inverse up-set, fixed_plus final set (drop part
ignored). weighted_bw uses total load (share of bodyweight moved + added).
`exercise_records(df)` returns per-exercise max load, best e1RM, PR date and
`since_pr` (sessions since the last new best); `>= STALL_SESSIONS` (3) = stalled.

### Other analysis helpers (metrics.py)
- `row_rtv(row)` / `muscle_split(name, rtv)` — single source for per-row RTV and its
  fractional split across muscles; reuse them instead of re-deriving RTV.
- `weekly_muscle_rtv(df, n_weeks)` — Monday-based weekly RTV per muscle.
- `daily_session_counts(df)` — sessions per date for the calendar.
- `session_table(df)` — one row per session (RTV, volume, duration, RPE, sRPE, PRs);
  `pr_flags` / `new_prs_for_session` — PR detection with the same signal as
  `exercise_records` (first-ever entry is not a PR).
- Sport: `pace_text`, `sports_weekly`, `sport_totals`, `sport_bests`, `is_activity_best`.
- Load: `daily_load`, `weekly_load`, `acwr_series`, `current_acwr`.
- Consistency/dashboard: `active_days`, `weekly_streak`, `consistency_kpis`,
  `day_calendar`, `iso_week_counts`, `week_overview`, `next_day_suggestion`,
  `muscle_week_vs_reference`.

### LLM backend
Default from the `LLM_BACKEND` flag in llm.py; settings.json (Profilo > Dati) can
override backend and model names (`get_backend_info()`).
- "claude" — Anthropic API (`CLAUDE_MODEL`), uses system parameter; the API key stays
  in the ANTHROPIC_API_KEY env var, never in settings
- "ollama" — local Ollama via the `ollama` Python client, system message in messages array
Both backends receive the same system prompt and user message structure, via
`call_llm` or `stream_llm` (the Coach page streams). `llm_status()` checks reachability.
The prompt always ends with a Dodgeball quote. This is load-bearing for morale.

### LLM session context format
`_format_exercise_line()` in llm.py renders each exercise row for the LLM prompt.
For set types that have a special final set, `base_sets = sets - 1` is used for
the standard portion display, then the final set is appended:
- amrap: `{load} kg × {base_sets}×{reps} + AMRAP {reps_actual} reps`
- drop_inverse: `{load} kg × {base_sets}×{reps} + {value2} kg × {up_reps} reps → drop {value_drop} kg × {reps_drop} reps`
- fixed_plus: `{load} kg × {base_sets}×{reps} + {value2} kg (final)`
- unknown set types: appended as `[set_type]`
- timed: `{sets}×{seconds}s`; bodyweight work with a fraction below 1 gets
  `(moves ~15% of BW)`
`build_muscle_summary()` gives RTV per week and % of the reference athlete for each muscle,
plus the weekly change vs the previous period. Never send scores normalised to the top
muscle: the model reads them as overtraining of that muscle.

### AI coaching modes (llm.py)
Four focus modes, each with a full paragraph of instructions, plus a free question:
- general — patterns, consistency, RTV distribution vs. goal
- balance — structural vs. recent muscle imbalances, one corrective action
- progression — per-exercise trend analysis, AMRAP reps_actual as progression signal
- next_session — concrete next session plan with specific load suggestions
- question — the athlete's own question, answered with the same data context
`build_analysis_prompt()` also adds the period's sport activities (with sRPE load)
and session duration/RPE when present.

### ExRx enrichment
Pasting an ExRx link in the add / edit exercise dialog (Profilo > Esercizi) fills the muscle
weights straight away; the user reviews them and saves (source: "exrx", "manual" if edited).
A link already saved is read again only with "Rileggi". "Arricchimento da ExRx" does the same
for one existing exercise and saves directly; "Cerca su ExRx" in the logger uses the saved
link, else a web search (often blocked by a CAPTCHA: never try to get around it).
All of them go through `llm.muscles_from_exrx(name, url)` → (weights summing to 1, 'ok') or
(None, reason). Only the page's Target and Synergists lists count (`exrx_muscle_section`):
stabilizers get no share. `exrx_scores` turns them into weights with a fixed rule, no LLM:
target 1, synergists that drive the movement with it 0.35 (`_HELPERS`, e.g. triceps in
presses, biceps in pulls), any other 0.1, then rescaled to sum to 1. ExRx names muscles
without quantities; about a third is a bit less than the half set usually credited to
indirect work. `enrich_from_page` (LLM) is the fallback when the target is not in
`_EXRX_MUSCLES`; without those lists nothing is called, or the LLM would guess from the
exercise name. HTTP requests use browser-like headers to avoid bot detection, but never
accept brotli: requests cannot decode it without an extra package.

## Testing and demo data
- `python -m pytest tests -q -p no:cacheprovider` (golden tests pin the RTV/e1RM numbers)
- Never run or test against the real data/: generate a synthetic dataset with
  `python scripts/make_demo_data.py --out <dir>` and set `GYM_DATA_DIR=<dir>` for
  `streamlit run app.py`, AppTest or screenshots
- Pages are tested through app.py: `AppTest.from_file("app.py")`, `at.run()`, then
  `conftest.open_page(at, "views/<page>.py").run()`. Plain `at.switch_page` hashes the
  file name, but pages are registered under Italian url_paths (`allenamento`,
  `analisi`, `profilo`), so it silently keeps running Oggi.
- tests/test_pages_smoke.py renders every page on demo data and on an empty folder.
- The Streamlit server does not reload modules outside the page scripts (ui.py,
  metrics.py…) on save: restart it after changing them.

## Rules
- Write all code and docstrings in English; all UI text in Italian
- Never modify or read anything in data/ — personal training data, gitignored
- Never modify config files that contain API keys or credentials
- Do not push sensitive data, keys, or personal preferences to git
- When adding features, follow existing module separation:
  UI → views/*.py (shared visuals in ui.py, shell in app.py), data I/O →
  data_manager.py / library.py, metrics → metrics.py, LLM → llm.py
- Never add a column to the session schema without updating load_sessions() defaults
- exercises.json is the source of truth for exercise metadata — config.py hardcoded
  dicts are fallback only; JSON wins on conflict
- Ask before restructuring the page navigation or the exercise card layout
