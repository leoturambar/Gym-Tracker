# Gym Tracker

This started as a frustration with spreadsheets. I was tracking loads in Excel, manually computing whether I was getting stronger, and periodically realizing I had no idea whether my quad volume last month was actually more than the month before — or whether that meant anything relative to my bodyweight at the time. Gym Tracker is what replaced that. It's a Streamlit app that logs gym sessions and sport activities, computes muscle load over time using a bodyweight-normalized metric I call RTV, and feeds the data to an LLM for coaching analysis. The interesting question wasn't "can I track workouts" — it was "what can a language model actually do when it has real, structured, personal data to work with?"

![Oggi: the daily dashboard](assets/oggi.png)

*Screenshots use the synthetic demo dataset (`scripts/make_demo_data.py`), not real training data.*

## Relative Training Volume

The core metric the app is built around is Relative Training Volume (RTV). Raw volume — kilograms lifted, sets completed — is almost meaningless without context. A 60 kg bench press means something very different to a 60 kg athlete than to a 90 kg one. Training is fundamentally relative to who is doing it.

RTV normalizes load by bodyweight and incorporates volume, producing a dimensionless number comparable across time and across people. The formula depends on exercise type. For a weighted exercise: `(load / bodyweight) × (reps / 10) × sets` — using 10 as the reference rep count. A standard 4×10 session at any load produces the same per-set RTV as a simple load/bodyweight ratio would, but a 4×15 leg extension scores 50% higher, and an AMRAP set where you grind out 14 reps scores proportionally more than a controlled 10. For pure bodyweight exercises, the load term is the share of your body the exercise actually moves: 1.0 when it lifts all of you, about 0.25 for a hanging knee raise. For weighted bodyweight movements like pull-ups or dips — where you can add weight or use a band for assistance — the formula is `(share × bodyweight + added_weight) / bodyweight`, and the added weight can be negative when a band is helping. The share is 1.0 for dips and pull-ups and much lower for core work: counting the whole body made a light Russian twist worth twice a chest press, and the app kept insisting that the core was overtrained. The shares are estimates and live in config.py. For timed exercises like planks, RTV is `seconds per set / 120 × sets`, using 120 seconds as the reference.

Muscle contribution is fractional, not binary. Each exercise has a muscles dictionary mapping muscle group to a fractional weight summing to 1.0 — a chest press contributes 0.60 to chest, 0.20 to shoulders, 0.20 to triceps, not equally to all three. These weights are sourced from ExRx.net and stored in the exercise database.

Bodyweight measurements matter because they're in the denominator. `get_bodyweight_on()` in data_manager.py always retrieves the most recent measurement on or before a session's date — historical sessions are never retroactively recalculated with current weight. If you weighed 78 kg in February and 75 kg today, your February data reflects 78 kg.

Period comparison scores are normalized by calendar weeks (RTV per week), not session count. This makes all periods directly comparable regardless of length, and aligns with the reference athlete benchmark which is also expressed in weekly terms.

![Analisi › Muscoli: muscle balance against the previous week and the reference athlete](assets/analisi.png)

## Training Intensity Model

Beyond basic load tracking, the app models different intensity strategies on the final set of each exercise:

**AMRAP** (As Many Reps As Possible) — the final set is taken to technical failure at the same weight as the working sets. The actual reps achieved are logged. The set count already includes the AMRAP set, so a logged set count of 4 means 3 straight sets plus 1 AMRAP. Applied to exercises like hip thrust, calf raise, leg curl, and bicep curls. The logged rep count feeds directly into RTV and into 1RM estimation.

**Drop inverse** — the final set uses an increased weight taken to failure, then immediately drops to a lower weight and continues to failure. Two additional data points are logged: the increased weight with its reps, and the drop weight with its reps. The set count includes the up-set; the drop set is stored for the LLM context but excluded from RTV. Applied to incline chest press, pec fly, tricep cables, leg extension, and bicep curls.

**Fixed plus** — the final set uses an increased weight but for a fixed, predetermined rep count. Not taken to failure. Applied to leg press variations.

**No modifier** — straight sets only. Some exercises are kept this way by choice (chest press, shoulder press, dips for shoulder health; leg press and leg extension for knee health; lower back extensions for spinal load management).

1RM is estimated on demand using the Epley formula: `load × (1 + reps / 30)`. For AMRAP sets where actual reps are logged, this gives a meaningful strength estimate without ever testing a true maximum.

## The App

The app is a multipage Streamlit app with a top navigation bar, a custom light/dark theme and one design system shared by every page. It is built to be used at the gym on a phone as much as at a desk.

**Oggi** is the daily dashboard and the default page. It suggests the next workout by rotating through the training days, with a one-click start. It shows the week against your weekly target (gym sessions and sport activities both count), your streak of active weeks, the records set in the last 30 days, the exercises that have stalled, the muscles trained in the last seven days against the reference athlete, the training-load status, and a compact consistency heatmap. If a workout is in progress, it offers to resume it.

**Allenamento** is where gym sessions are logged and reviewed. You pick the training day and each exercise appears as a card with a consistent column layout: series count, reps and weight on one line, with set type and final-set fields below, so the grid never shifts. Every card shows what you did last time. The form is pre-filled from it and offers quick actions to repeat it or add 2.5 kg. The in-progress workout is saved to disk on every change, so it survives reloads, page switches and a locked phone. When you finish you log duration and RPE. Saving shows a summary with the session's RTV, volume and muscles, and celebrates any new record. Structural changes (exercises added, removed or reordered, set type changes) can be written back to the routine. The history tab lists every session with filters and lets you edit or delete it.

**Sport** covers everything outside the gym: running, cycling, swimming, padel, football, climbing, yoga and custom sports. Each sport shows only the fields it needs (distance, elevation, heart rate, RPE, how it felt), computes pace or speed, and tracks personal bests. Statistics show weekly minutes by sport and per-sport totals.

**Analisi** goes deep. Muscoli has the muscle balance radar and bar list, comparing the current period with the previous one and with the auto-computed reference athlete; with the comparison on, each radar axis is the percentage of that muscle's reference volume, so the reference is a regular ring at 100%. Trend has weekly RTV per muscle. Costanza has day and week-of-year calendars. Progressi has the records and stalls table plus load, e1RM and RTV charts per exercise. Carico has the weekly session-RPE load across gym and sport and the acute:chronic workload ratio.

**Coach** runs the AI analysis: four focus modes plus a free question, with the answer streamed as it is written and every analysis saved in a history.

**Profilo** manages the athlete context that feeds the AI (name, goal, weekly target, persistent notes, bodyweight log). It also has the routine editor (days, exercise order, custom days), the exercise library (muscle weights with AI suggestion and ExRx enrichment) and the data tools (Hevy import with exercise mapping, backup download, AI backend settings).

| | |
|---|---|
| ![Allenamento: the workout logger](assets/allenamento.png) | ![Analisi › Progressi: records and stalls](assets/progressi.png) |
| ![Sport: statistics by sport](assets/sport.png) | ![Coach: AI analysis with four focus modes](assets/coach.png) |

## Sport and training load

Sport activities use session-RPE load (Foster): `duration in minutes × RPE`. Gym sessions contribute the same way when duration and RPE are logged. The acute:chronic workload ratio compares the last 7 days with the 28-day weekly average: between 0.8 and 1.3 is the sweet spot, above 1.5 is a spike worth noticing.

## Exercise Database

The exercise library lives in `data/exercises.json` rather than hardcoded configuration. Each entry carries the exercise name, type, day assignments, muscle contribution weights, default set type, safety flags, a `reference_load` value, and ExRx URL if enriched. This means the library is a real data artifact — it grows as you add exercises, persists across code changes, and can be enriched with reference data without touching the codebase.

`reference_load` is the representative load (kg or seconds) used to auto-compute the reference athlete benchmark. The reference athlete is not hardcoded anywhere — `get_reference_rtv_weekly()` in metrics.py derives it at runtime as a 75 kg intermediate athlete following your own routine: same days, sets and reps, at reference loads, with more reps on pure bodyweight exercises.

Muscle weights come from ExRx.net, the most comprehensive publicly available database of exercise biomechanics. Pasting an ExRx link while creating or editing an exercise in the Profilo tab fetches the page, reads the target and synergist muscles from its list, and fills in the weights for review before saving. ExRx names the muscles but not how much each one works, so a fixed rule does that part: a synergist that really drives the movement (triceps in a press, biceps in a row) gets about a third of the target's score, any other only a trace. It used to be the LLM's job, but the local model kept giving shares to muscles that only hold the position, or that the page didn't list at all. Now it only steps in when the rule doesn't know the target muscle. Exercises enriched this way are flagged with `"source": "exrx"`.

## LLM Backend

The default backend is set by the `LLM_BACKEND` flag in llm.py, and can be switched from the app in Profilo → Dati along with the model names. `"claude"` uses the Anthropic API (`CLAUDE_MODEL` in llm.py). `"ollama"` uses a local Ollama instance through the `ollama` Python client (`OLLAMA_MODEL` in llm.py). The prompt and response handling are identical for both backends, and the Coach page streams the answer as it is generated. The API key is never stored by the app: it stays in the `ANTHROPIC_API_KEY` environment variable.

The prompt ends with an instruction to always close with a Dodgeball quote. This is load-bearing for morale.

## Data Model

Sessions are stored flat in `data/sessions.csv`. Each row is one exercise from one session — sessions are identified by a Unix timestamp used as `session_id`. The schema carries: `session_id, date, day_id, day_name, exercise, variant, type, sets, reps, value, value2, set_type, reps_actual, value_drop, reps_drop, skipped, note, duration_min, rpe`. Older rows missing newer columns are backfilled with safe defaults at load time. Sport activities are in `data/activities.csv` (sport, date, duration, distance, elevation, heart rate, calories, RPE, feeling, note). Bodyweight history is in `data/bodyweight.csv`, one measurement per date. Persistent profile notes are plain text in `data/memory.txt` and the goal in `data/goal.txt`. App settings, saved AI analyses and the in-progress workout live in `settings.json`, `coach_history.json` and `workout_draft.json`. The exercise library is in `data/exercises.json`. All of them are local files excluded from git, and Profilo → Dati downloads a zip backup of the whole folder.

The data folder can be moved with the `GYM_DATA_DIR` environment variable, which is also how the demo mode below works.

## Setup

```bash
git clone https://github.com/leoturambar/Gym-Tracker.git
cd Gym-Tracker

conda create -n gymtracker python=3.11
conda activate gymtracker
pip install -r requirements.txt

streamlit run app.py
```

If you want to use the Claude backend, set your API key as a persistent environment variable on Windows:

```bash
setx ANTHROPIC_API_KEY "sk-ant-..."
```

Reopen the terminal after running `setx`.

If you want to use Ollama instead, pull a model (for example `ollama pull gemma4:12b-it-qat`, the default in `llm.py`) and make sure the Ollama server is running before launching the app. Switch backend from Profilo → Dati, or change the `LLM_BACKEND` default in `llm.py`.

On Windows, double-clicking `launch.bat` starts the app without a terminal.

### Demo mode

To try the app, or take screenshots, without touching your own data, generate a synthetic dataset and point the app at it:

```bash
python scripts/make_demo_data.py --out demo-data
GYM_DATA_DIR=demo-data streamlit run app.py      # PowerShell: $env:GYM_DATA_DIR="demo-data"
```

### Tests

```bash
python -m pytest tests -q -p no:cacheprovider
```

Golden tests pin the RTV and e1RM numbers, so a refactor can't silently change them.

## Project Structure

```
gym-tracker/
├── app.py              # Multipage shell: theme, navigation
├── views/              # One file per page: today, workout, sport, analysis, coach, profile
├── ui.py               # Design system: CSS, colours, chart helpers, formatters, components
├── .streamlit/         # Theme (light + dark)
├── static/             # Logo and favicon
├── paths.py            # Data folder resolution (GYM_DATA_DIR)
├── config.py           # Exercise library loader, muscle mapping, sports catalog
├── library.py          # Routine and exercise library editing (exercises.json)
├── data_manager.py     # Sessions, activities, bodyweight, settings, drafts, backup
├── metrics.py          # RTV, muscle scoring, 1RM, records, sport stats, load, consistency
├── llm.py              # Prompt building, LLM backends (streaming), ExRx extraction
├── hevy_importer.py    # Hevy CSV import
├── scripts/            # Demo data generator, design-system gallery
├── tests/              # pytest suite
├── launch.bat          # Windows one-click launcher
├── data/               # Local data (gitignored)
│   ├── sessions.csv    # Training log, one row per exercise per session
│   ├── activities.csv  # Sport activities
│   ├── bodyweight.csv  # Bodyweight history
│   ├── memory.txt      # Persistent profile notes
│   └── exercises.json  # Exercise library with muscle weights and metadata
└── assets/             # Screenshots
```

## License

MIT — see [LICENSE](LICENSE)
