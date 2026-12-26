"""
Generate a deterministic, realistic synthetic dataset for demos, tests and
screenshots (nothing personal): exercise library for D1–D4, ~10 months of gym
sessions ending today, weekly bodyweight, sports activities, notes, goal and
settings.

Usage:
    python scripts/make_demo_data.py --out C:/path/to/demo [--seed 42] [--end 2026-12-14]

Then run the app on it:
    $env:GYM_DATA_DIR = "C:/path/to/demo"; streamlit run app.py
"""
import argparse
import json
import os
import random
import sys
from datetime import date, datetime, timedelta, timezone

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
MARKER = '.demo_data'

# ── Exercise library ──────────────────────────────────────────────────────────
# Keys starting with '_' drive the generator and are not written to the JSON:
#   _inc  load step (kg, or seconds for timed)
#   _stall freeze progression in the last part of the timeline

LIBRARY = [
    # D1 · Upper Push
    {'name': 'Band pull apart', 'type': 'excluded', 'day_ids': ['D1'],
     'muscles': {'shoulders': 0.6, 'back': 0.4}, 'set_type': 'none', 'sets': 2, 'reps': 15,
     'reference_load': 0},
    {'name': 'Face pull cavo', 'type': 'weighted', 'day_ids': ['D1', 'D3'],
     'muscles': {'shoulders': 0.6, 'back': 0.4}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 15, 'reference_load': 20, '_inc': 2.5},
    {'name': 'Incline chest press manubri', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'chest': 0.6, 'shoulders': 0.25, 'triceps': 0.15}, 'set_type': 'amrap',
     'sets': 4, 'reps': 10, 'default': 20, 'reference_load': 22,
     'reference_bw_coefficient': 0.3, '_inc': 2},
    {'name': 'Chest press', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'chest': 0.65, 'triceps': 0.2, 'shoulders': 0.15}, 'set_type': 'amrap',
     'sets': 4, 'reps': 10, 'default': 40, 'reference_load': 55,
     'reference_bw_coefficient': 0.75, '_inc': 2.5},
    {'name': 'Shoulder press', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'shoulders': 0.7, 'triceps': 0.3}, 'set_type': 'drop_inverse',
     'sets': 4, 'reps': 10, 'default': 25, 'reference_load': 35, '_inc': 2.5, '_stall': True},
    {'name': 'Dips', 'type': 'weighted_bw', 'day_ids': ['D1'],
     'muscles': {'triceps': 0.5, 'chest': 0.35, 'shoulders': 0.15}, 'set_type': 'standard',
     'sets': 3, 'reps': 8, 'default': -10, 'reference_load': 0, '_inc': 2.5},
    {'name': 'Pec fly', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'chest': 0.85, 'shoulders': 0.15}, 'set_type': 'standard', 'sets': 3,
     'reps': 12, 'default': 20, 'reference_load': 40, '_inc': 2.5},
    {'name': 'Lat machine presa larga', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'back': 0.7, 'biceps': 0.3}, 'set_type': 'amrap', 'sets': 4, 'reps': 10,
     'default': 35, 'reference_load': 55, '_inc': 2.5},
    {'name': 'Delts machine', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'shoulders': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 15, 'reference_load': 25, 'no_amrap': True, '_inc': 2.5},
    {'name': 'Tricipiti ai cavi', 'type': 'weighted', 'day_ids': ['D1', 'D3'],
     'muscles': {'triceps': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 10, 'reference_load': 25, '_inc': 2.5},
    {'name': 'Curl bicipiti cavo', 'type': 'weighted', 'day_ids': ['D1'],
     'muscles': {'biceps': 0.85, 'back': 0.15}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 15, 'reference_load': 20, '_inc': 2.5},
    {'name': 'Hollow body hold', 'type': 'timed', 'day_ids': ['D1'],
     'muscles': {'core': 1.0}, 'set_type': 'none', 'sets': 3, 'reps': 1,
     'default': 45, 'reference_load': 45, '_inc': 5},
    {'name': 'Plank', 'type': 'timed', 'day_ids': ['D1', 'D3'],
     'muscles': {'core': 0.9, 'shoulders': 0.1}, 'set_type': 'none', 'sets': 3, 'reps': 1,
     'default': 60, 'reference_load': 90, '_inc': 5},
    # D2 · Lower Quad
    {'name': 'Leg press piedi medi', 'type': 'weighted', 'day_ids': ['D2'],
     'muscles': {'quads': 0.56, 'glutes': 0.19, 'adductors': 0.19, 'calves': 0.06}, 'set_type': 'amrap',
     'sets': 4, 'reps': 10, 'default': 50, 'reference_load': 120,
     'reference_bw_coefficient': 1.5, '_inc': 5},
    {'name': 'Hip thrust', 'type': 'weighted', 'day_ids': ['D2'],
     'muscles': {'glutes': 0.7, 'hamstrings': 0.2, 'quads': 0.1}, 'set_type': 'fixed_plus',
     'sets': 4, 'reps': 10, 'default': 50, 'reference_load': 80, '_inc': 5},
    {'name': 'Leg extension', 'type': 'weighted', 'day_ids': ['D2'],
     'muscles': {'quads': 1.0}, 'set_type': 'drop_inverse', 'sets': 4, 'reps': 12,
     'default': 20, 'reference_load': 45, '_inc': 2.5},
    {'name': 'Glute kickback', 'type': 'weighted', 'day_ids': ['D2'],
     'muscles': {'glutes': 0.8, 'hamstrings': 0.2}, 'set_type': 'standard', 'sets': 3,
     'reps': 12, 'default': 35, 'reference_load': 40, '_inc': 2.5},
    {'name': 'Adduttori macchina', 'type': 'weighted', 'day_ids': ['D2', 'D4'],
     'muscles': {'adductors': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 35, 'reference_load': 50, 'no_amrap': True, '_inc': 2.5},
    {'name': 'Abduttori macchina', 'type': 'weighted', 'day_ids': ['D2', 'D4'],
     'muscles': {'glutes': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 35, 'reference_load': 50, 'no_amrap': True, '_inc': 2.5},
    {'name': 'Calf raise', 'type': 'weighted', 'day_ids': ['D2', 'D4'],
     'muscles': {'calves': 1.0}, 'set_type': 'standard', 'sets': 4, 'reps': 15,
     'default': 35, 'reference_load': 60, 'no_amrap': True, '_inc': 5},
    {'name': 'Pallof press', 'type': 'weighted', 'day_ids': ['D2'],
     'muscles': {'core': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 13, 'reference_load': 15, '_inc': 1},
    {'name': 'Addominali laterali panca romana', 'type': 'weighted_bw', 'day_ids': ['D2'],
     'muscles': {'core': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'default': 5, 'reference_load': 0, '_inc': 2.5},
    {'name': 'Hanging leg raise', 'type': 'bodyweight', 'day_ids': ['D2'],
     'muscles': {'core': 0.85, 'quads': 0.15}, 'set_type': 'standard', 'sets': 3, 'reps': 10,
     'reference_load': 0},
    # D3 · Upper Pull
    {'name': 'Scapular pull up', 'type': 'excluded', 'day_ids': ['D3'],
     'muscles': {'back': 0.7, 'shoulders': 0.3}, 'set_type': 'none', 'sets': 2, 'reps': 10,
     'reference_load': 0},
    {'name': 'Trazioni assistite', 'type': 'weighted_bw', 'day_ids': ['D3'],
     'muscles': {'back': 0.65, 'biceps': 0.3, 'core': 0.05}, 'set_type': 'amrap',
     'sets': 4, 'reps': 8, 'default': -10, 'reference_load': 0, '_inc': 2.5},
    {'name': 'Rematore', 'type': 'weighted', 'day_ids': ['D3'],
     'muscles': {'back': 0.7, 'biceps': 0.2, 'shoulders': 0.1}, 'set_type': 'amrap',
     'sets': 4, 'reps': 10, 'default': 35, 'reference_load': 50, '_inc': 2.5},
    {'name': 'Pulley basso', 'type': 'weighted', 'day_ids': ['D3'],
     'muscles': {'back': 0.7, 'biceps': 0.25, 'shoulders': 0.05}, 'set_type': 'fixed_plus',
     'sets': 4, 'reps': 10, 'default': 35, 'reference_load': 50,
     'variants': ['triangolo', 'barra'], '_inc': 2.5},
    {'name': 'Curl bicipiti panca inclinata 60° manubri', 'type': 'weighted', 'day_ids': ['D3'],
     'muscles': {'biceps': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 10,
     'default': 12, 'reference_load': 12, 'reference_bw_coefficient': 0.15, '_inc': 1},
    {'name': 'Plank laterale', 'type': 'timed', 'day_ids': ['D3'],
     'muscles': {'core': 1.0}, 'set_type': 'none', 'sets': 3, 'reps': 1,
     'default': 60, 'reference_load': 60, '_inc': 5},
    # D4 · Lower Hip
    {'name': 'Leg curl', 'type': 'weighted', 'day_ids': ['D4'],
     'muscles': {'hamstrings': 1.0}, 'set_type': 'amrap', 'sets': 4, 'reps': 10,
     'default': 36, 'reference_load': 45, '_inc': 2.5, '_stall': True},
    {'name': 'Leg press piedi alti e larghi', 'type': 'weighted', 'day_ids': ['D4'],
     'muscles': {'glutes': 0.35, 'quads': 0.3, 'adductors': 0.2, 'hamstrings': 0.1,
                 'calves': 0.05}, 'set_type': 'standard',
     'sets': 4, 'reps': 10, 'default': 60, 'reference_load': 120,
     'reference_bw_coefficient': 1.5, '_inc': 5},
    {'name': 'Iperestensioni lombari', 'type': 'weighted_bw', 'day_ids': ['D4'],
     'muscles': {'hamstrings': 0.4, 'glutes': 0.3, 'core': 0.3}, 'set_type': 'standard',
     'sets': 3, 'reps': 12, 'default': 15, 'reference_load': 0, '_inc': 2.5},
    {'name': 'Romanian deadlift', 'type': 'weighted', 'day_ids': ['D4'],
     'muscles': {'hamstrings': 0.58, 'glutes': 0.21, 'adductors': 0.21}, 'set_type': 'standard',
     'sets': 3, 'reps': 10, 'default': 12, 'reference_load': 20,
     'reference_bw_coefficient': 0.25, '_inc': 2},
    {'name': 'Russian twists', 'type': 'weighted_bw', 'day_ids': ['D4'],
     'muscles': {'core': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 20,
     'default': 12, 'reference_load': 0, '_inc': 2},
    {'name': 'Abs machine', 'type': 'weighted', 'day_ids': ['D4'],
     'muscles': {'core': 1.0}, 'set_type': 'standard', 'sets': 3, 'reps': 15,
     'default': 32, 'reference_load': 40, '_inc': 2.5},
    {'name': 'Abs wheel', 'type': 'bodyweight', 'day_ids': ['D4'],
     'muscles': {'core': 0.85, 'shoulders': 0.1, 'back': 0.05}, 'set_type': 'standard',
     'sets': 3, 'reps': 10, 'reference_load': 0},
    {'name': 'Hanging knee raise', 'type': 'bodyweight', 'day_ids': ['D4'],
     'muscles': {'core': 0.9, 'quads': 0.1}, 'set_type': 'standard', 'sets': 3, 'reps': 12,
     'reference_load': 0},
    # Library only (not in any day)
    {'name': 'Panca piana bilanciere', 'type': 'weighted', 'day_ids': [],
     'muscles': {'chest': 0.65, 'triceps': 0.2, 'shoulders': 0.15}, 'set_type': 'standard',
     'sets': 4, 'reps': 8, 'default': 50, 'reference_load': 60,
     'reference_bw_coefficient': 0.9},
    {'name': 'Affondi manubri', 'type': 'weighted', 'day_ids': [],
     'muscles': {'quads': 0.56, 'glutes': 0.19, 'adductors': 0.19, 'calves': 0.06}, 'set_type': 'standard',
     'sets': 3, 'reps': 10, 'default': 12, 'reference_load': 16,
     'reference_bw_coefficient': 0.2},
]

SESSION_NOTES = [
    "Ottima energia, carichi saliti senza problemi.",
    "Poco sonno: ho tenuto i carichi della volta scorsa.",
    "Spalla sinistra un po' rigida, riscaldamento più lungo.",
    "Palestra affollata, ho cambiato l'ordine di un paio di esercizi.",
    "Allenamento veloce in pausa pranzo.",
    "Ultima serie a cedimento vero, sensazioni ottime.",
    "Gambe ancora stanche dalla corsa di domenica.",
    "Rientro dopo la pausa: carichi un po' ridotti.",
]

MEMORY_TEXT = (
    "Spalla sinistra sensibile: niente carichi massimali sopra la testa e "
    "riscaldamento specifico prima delle spinte.\n"
    "Ginocchio destro ok, ma attenzione agli affondi profondi.\n"
    "Obiettivi a lungo termine: trazioni senza assistenza entro l'estate e "
    "mezza maratona sotto 1h55."
)
GOAL_TEXT = "Ipertrofia (aumento massa muscolare)"


def _r(x: float, step: float) -> float:
    """Round to the nearest multiple of step (loads are set in plate steps)."""
    return round(round(x / step) * step, 2)


def _uid(day: date, hour: int, minute: int, second: int = 0) -> int:
    return int(datetime(day.year, day.month, day.day, hour, minute, second,
                        tzinfo=timezone.utc).timestamp())


def build_library() -> dict:
    """exercises.json content (generator keys stripped)."""
    exercises = []
    for ex in LIBRARY:
        rec = {k: v for k, v in ex.items() if not k.startswith('_')}
        rec.setdefault('set_type', 'standard')
        rec.setdefault('no_amrap', False)
        rec.setdefault('variants', [])
        rec['source'] = 'manual'
        exercises.append(rec)
    return {'exercises': exercises, 'days': []}


# ── Gym sessions ──────────────────────────────────────────────────────────────

def _plan(ex: dict, frac: float) -> float:
    """Planned working value (kg / seconds / reps for bodyweight) at timeline fraction."""
    t = ex['type']
    d = float(ex.get('default', 0) or 0)
    inc = float(ex.get('_inc', 2.5))
    if ex.get('_stall'):
        frac = min(frac, 0.72)
    f = frac ** 0.7
    if t == 'weighted':
        start = d * 0.8
        end = start + max(d * 0.35, 4 * inc)
        return max(inc, _r(start + (end - start) * f, inc))
    if t == 'weighted_bw':
        start, end = (d - 10, d + 2.5) if d < 0 else (max(0.0, d - 5), d + 5)
        return _r(start + (end - start) * f, inc)
    if t == 'timed':
        start, end = d * 0.7, d * 1.15
        return _r(start + (end - start) * f, inc)
    if t == 'bodyweight':
        return float(round(ex['reps'] + 5 * f))
    return 0.0


def _session_rows(rng, day, day_name: str, sid: int, d: date, frac: float,
                  deload: bool, recent: bool, last_vals: dict) -> list[dict]:
    exs = [e for e in LIBRARY if day['code'] in e['day_ids'] and e['type'] != 'excluded']
    note = rng.choice(SESSION_NOTES) if rng.random() < 0.12 else ''
    if deload:
        note = SESSION_NOTES[7]
    dur = rpe = None
    if recent and rng.random() < 0.9:
        dur = float(int(42 + 3 * len(exs) + rng.gauss(0, 6)))
        rpe = float(rng.choice([6, 6.5, 7, 7, 7.5, 8, 8, 8.5, 9]))
    rows = []
    for ex in exs:
        name, t = ex['name'], ex['type']
        base = {
            'session_id': sid, 'date': d.isoformat(), 'day_id': day['id'],
            'day_name': day_name, 'exercise': name, 'variant': '', 'type': t,
            'sets': ex['sets'], 'reps': ex['reps'], 'value': 0.0, 'value2': None,
            'set_type': ex.get('set_type', 'standard'), 'reps_actual': None,
            'value_drop': None, 'reps_drop': None, 'skipped': False, 'note': note,
            'duration_min': dur, 'rpe': rpe,
        }
        if rng.random() < 0.03:
            base.update({'value': 0.0, 'sets': 0, 'reps': 0, 'set_type': 'standard',
                         'skipped': True})
            rows.append(base)
            continue
        inc = float(ex.get('_inc', 2.5))
        plan = _plan(ex, frac)
        stalled = ex.get('_stall') and frac >= 0.72
        if t in ('weighted', 'weighted_bw'):
            value = plan
            if deload:
                value = _r(value - abs(value) * 0.1 - inc, inc) if t == 'weighted' else value - inc
            elif not stalled and rng.random() < 0.1:
                value = value - inc                      # bad day: one step lower
            if t == 'weighted':
                value = max(inc, value)
            prev, prev_bonus = last_vals.get(name, (None, 0))
            same_load = prev is not None and abs(prev - value) < 1e-9
            st = ex.get('set_type', 'standard')
            reps = ex['reps']
            # Double progression on straight sets: same load → add a rep (max +2)
            bonus = 0
            if same_load and not stalled and st in ('standard', 'fixed_plus'):
                bonus = min(prev_bonus + (1 if rng.random() < 0.6 else 0), 2)
            last_vals[name] = (value, bonus)
            base['value'] = float(value)
            base['reps'] = reps + bonus
            if st == 'amrap':
                base['reps_actual'] = reps if stalled else reps + rng.randint(0, 2) + (1 if same_load else 0)
            elif st == 'drop_inverse':
                base['value2'] = float(value + 2 * inc)
                base['reps_actual'] = reps - 4 if stalled else rng.randint(max(3, reps - 5), reps - 2)
                base['value_drop'] = float(max(inc, value - 4 * inc))
                base['reps_drop'] = rng.randint(reps - 2, reps + 3)
            elif st == 'fixed_plus':
                base['value2'] = float(value + 2 * inc)
        elif t == 'timed':
            base['value'] = float(plan if not deload else plan - inc)
            base['reps'] = 0
            base['set_type'] = 'none'
        elif t == 'bodyweight':
            base['value'] = 0.0
            base['reps'] = int(plan)
        rows.append(base)
    return rows


def _gap_weeks(n_weeks: int) -> tuple[set, set]:
    """(holiday weeks, sick week) as week indexes counted from the first week."""
    holiday = {n_weeks - 19, n_weeks - 18}
    sick = {n_weeks - 32}
    return holiday, sick


def generate(out_dir: str, seed: int = 42, end: date | None = None,
             force: bool = False) -> str:
    """Write the demo dataset into out_dir and return its absolute path."""
    out_dir = os.path.abspath(out_dir)
    real = os.path.abspath(os.path.join(ROOT, 'data'))
    if os.path.normcase(out_dir) == os.path.normcase(real):
        raise SystemExit("Rifiuto: la cartella indicata è quella dei dati reali (data/).")
    if os.path.isdir(out_dir) and os.listdir(out_dir) and \
            not os.path.exists(os.path.join(out_dir, MARKER)) and not force:
        raise SystemExit(f"Rifiuto: {out_dir} non è vuota e non contiene dati demo "
                         "(usa --force per sovrascriverla).")
    os.makedirs(out_dir, exist_ok=True)

    # Point every module at the demo folder before importing them
    os.environ['GYM_DATA_DIR'] = out_dir
    if ROOT not in sys.path:
        sys.path.insert(0, ROOT)
    import pandas as pd
    import config
    from data_manager import SESSIONS_COLS, ACTIVITY_COLS, DEFAULT_SETTINGS

    rng = random.Random(seed)
    end = end or date.today()
    start = end - timedelta(days=300)
    start_monday = start - timedelta(days=start.weekday())
    end_monday = end - timedelta(days=end.weekday())
    n_weeks = (end_monday - start_monday).days // 7 + 1
    span = (end - start_monday).days or 1
    holiday, sick = _gap_weeks(n_weeks)

    with open(os.path.join(out_dir, MARKER), 'w', encoding='utf-8') as f:
        f.write("Synthetic demo data generated by scripts/make_demo_data.py\n")
    with open(os.path.join(out_dir, 'exercises.json'), 'w', encoding='utf-8') as f:
        json.dump(build_library(), f, ensure_ascii=False, indent=2)
    config.reload_exercises()
    day_info = [{'id': d['id'], 'code': f"D{d['id']}", 'name': d['name']} for d in config.DAYS]

    # ── sessions ──
    rows, last_vals = [], {}
    rot = 0
    deload_left = 0
    for w in range(n_weeks):
        monday = start_monday + timedelta(weeks=w)
        if w in holiday or w in sick:
            if w in holiday:
                deload_left = 2
            continue
        n = 4 if rng.random() < 0.55 else 3
        pattern = rng.choice([[0, 1, 3, 4], [0, 2, 4, 5], [0, 1, 3, 5]] if n == 4
                             else [[0, 2, 4], [1, 3, 5], [0, 3, 5]])
        for wd in pattern:
            d = monday + timedelta(days=wd)
            if d > end or d < start:
                continue
            day = day_info[rot % len(day_info)]
            rot += 1
            frac = (d - start_monday).days / span
            sid = _uid(d, 17, rng.randint(0, 59), rng.randint(0, 59))
            recent = (end - d).days <= 56
            rows += _session_rows(rng, day, day['name'], sid, d, frac,
                                  deload_left > 0, recent, last_vals)
            deload_left = max(0, deload_left - 1)
    sessions = pd.DataFrame(rows, columns=SESSIONS_COLS)
    sessions.to_csv(os.path.join(out_dir, 'sessions.csv'), index=False)

    # ── bodyweight (weekly, gentle downward trend) ──
    bw_rows = []
    for w in range(n_weeks):
        d = start_monday + timedelta(weeks=w, days=rng.choice([0, 0, 1, 6]))
        if d > end or rng.random() < 0.15:
            continue
        frac = (d - start_monday).days / span
        bw = 78.6 - 2.4 * frac + rng.gauss(0, 0.25)
        bw_rows.append({'date': d.isoformat(), 'bodyweight': round(bw, 1)})
    pd.DataFrame(bw_rows, columns=['date', 'bodyweight']).drop_duplicates('date') \
        .to_csv(os.path.join(out_dir, 'bodyweight.csv'), index=False)

    # ── sports activities ──
    acts = []

    def add(d: date, hh: int, mm: int, sport: str, title: str, dur: float,
            dist=None, elev=None, hr=None, rpe=None, feeling=None, note='', cal=None):
        if d > end:
            return
        acts.append({
            'activity_id': _uid(d, hh, mm), 'date': d.isoformat(),
            'start_time': f"{hh:02d}:{mm:02d}", 'sport': sport, 'title': title,
            'duration_min': round(dur, 1),
            'distance_km': round(dist, 2) if dist is not None else None,
            'elevation_m': round(elev) if elev is not None else None,
            'avg_hr': round(hr) if hr is not None else None,
            'max_hr': round(hr + rng.randint(18, 28)) if hr is not None else None,
            'calories': round(cal) if cal is not None else None,
            'rpe': rpe, 'feeling': feeling, 'note': note,
        })

    for w in range(n_weeks):
        monday = start_monday + timedelta(weeks=w)
        frac = (monday - start_monday).days / span
        if w in sick:
            continue
        if w in holiday:
            for k, wd in enumerate((1, 4)):
                d = monday + timedelta(days=wd)
                dist = rng.uniform(11, 18)
                add(d, 8, 30, 'escursionismo', 'Escursione in montagna' if k == 0
                    else 'Giro dei laghi', dist * rng.uniform(15, 19), dist,
                    rng.uniform(650, 1300), rng.randint(112, 125), 6.0, 5,
                    'Vista spettacolare dalla cima.' if k == 0 else '', dist * 75)
            for wd in (2, 5):
                d = monday + timedelta(days=wd)
                dist = rng.uniform(1.5, 2.0)
                pace = rng.uniform(128, 142)      # s / 100 m
                add(d, 10, 0, 'nuoto', 'Nuoto in mare', dist * 10 * pace / 60, dist,
                    None, None, 6.0, 4, '', dist * 260)
            continue
        # Sunday run (long every 4th week)
        if rng.random() < 0.82:
            long_run = w % 4 == 3
            dist = (10 + 4 * frac + rng.uniform(-0.5, 1.5)) if long_run else \
                   (5 + 3 * frac + rng.uniform(-0.5, 1.0))
            pace = 375 - 60 * frac + rng.gauss(0, 7) + (18 if long_run else 0)   # s / km
            add(monday + timedelta(days=6), 9, 15, 'corsa',
                'Lungo domenicale' if long_run else 'Corsa facile',
                dist * pace / 60, dist, dist * rng.uniform(6, 14),
                (146 if long_run else 150) - 8 * frac + rng.gauss(0, 3),
                7.0 if long_run else float(rng.choice([5, 5.5, 6])),
                rng.choice([3, 4, 4, 5]), '', dist * 68)
        # Midweek intervals
        if rng.random() < 0.3:
            dist = 6.5 + rng.uniform(0, 1.5)
            pace = 350 - 60 * frac + rng.gauss(0, 6)
            add(monday + timedelta(days=2), 18, 45, 'corsa', 'Ripetute 6×800 m',
                dist * pace / 60, dist, dist * rng.uniform(3, 8),
                160 - 6 * frac + rng.gauss(0, 3), 8.0, rng.choice([3, 4, 5]),
                'Ultima ripetuta la più veloce.' if rng.random() < 0.3 else '', dist * 70)
        # Padel
        if rng.random() < 0.35:
            add(monday + timedelta(days=3), 20, 30, 'padel', 'Padel con amici',
                rng.choice([60, 90, 90]), None, None, rng.randint(128, 138),
                float(rng.choice([6, 6.5, 7])), rng.choice([4, 5]), '',
                rng.uniform(550, 700))
        # Cycling in the warm months
        if 4 <= monday.month <= 10 and rng.random() < 0.3:
            dist = rng.uniform(40, 75)
            speed = 24 + 4 * frac + rng.gauss(0, 1)
            add(monday + timedelta(days=5), 8, 0, 'ciclismo', 'Giro in bici collinare',
                dist / speed * 60, dist, rng.uniform(300, 950), rng.randint(128, 142),
                float(rng.choice([6, 6.5, 7])), rng.choice([4, 5]), '', dist * 26)
        # Monthly hike
        if rng.random() < 0.12:
            dist = rng.uniform(9, 15)
            add(monday + timedelta(days=5), 8, 45, 'escursionismo', 'Escursione',
                dist * rng.uniform(15, 19), dist, rng.uniform(500, 1100),
                rng.randint(112, 124), 5.5, rng.choice([4, 5]), '', dist * 72)

    acts_df = pd.DataFrame(acts, columns=ACTIVITY_COLS).drop_duplicates('activity_id')
    acts_df.to_csv(os.path.join(out_dir, 'activities.csv'), index=False)

    # ── profile files ──
    with open(os.path.join(out_dir, 'memory.txt'), 'w', encoding='utf-8') as f:
        f.write(MEMORY_TEXT)
    with open(os.path.join(out_dir, 'goal.txt'), 'w', encoding='utf-8') as f:
        f.write(GOAL_TEXT)
    settings = dict(DEFAULT_SETTINGS)
    settings.update({'athlete_name': 'Alex', 'weekly_target': 4})
    with open(os.path.join(out_dir, 'settings.json'), 'w', encoding='utf-8') as f:
        json.dump(settings, f, ensure_ascii=False, indent=2)
    for stale in ('coach_history.json', 'workout_draft.json'):
        p = os.path.join(out_dir, stale)
        if os.path.exists(p):
            os.remove(p)
    return out_dir


def main(argv=None):
    ap = argparse.ArgumentParser(description="Genera un dataset demo sintetico per Gym Tracker.")
    ap.add_argument('--out', required=True, help="Cartella di destinazione (verrà creata).")
    ap.add_argument('--seed', type=int, default=42, help="Seme casuale (default 42).")
    ap.add_argument('--end', default=None, help="Ultimo giorno dei dati, YYYY-MM-DD (default oggi).")
    ap.add_argument('--force', action='store_true',
                    help="Sovrascrivi anche una cartella non vuota senza dati demo.")
    args = ap.parse_args(argv)
    end = date.fromisoformat(args.end) if args.end else None
    out = generate(args.out, seed=args.seed, end=end, force=args.force)
    print(out)


if __name__ == '__main__':
    main()
