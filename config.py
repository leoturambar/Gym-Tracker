import copy
import json
import os

from paths import data_path

# Gruppi muscolari
MUSCLES = ['Petto', 'Spalle', 'Tricipiti', 'Quadricipiti', 'Core', 'Femorali', 'Schiena', 'Bicipiti']

# Tipi di esercizio
# weighted     → peso esterno (kg)
# bodyweight   → solo peso corporeo, RTV = quota di peso corporeo mossa (BODYWEIGHT_FRACTION)
# weighted_bw  → quota di peso corporeo + peso aggiunto (dips, trazioni zavorate)
# timed        → durata in secondi, RTV = durata / 120
# excluded     → non contato (stretching, attivazione)

DAYS = [
    {
        'id': 1,
        'name': 'Upper Push',
        'sub': 'Petto + Tricipiti',
        'exercises': [
            {'name': 'Band pull apart',             'type': 'excluded'},
            {'name': 'Face pull cavo',              'type': 'weighted',    'default': 15},
            {'name': 'Incline chest press manubri', 'type': 'weighted',    'default': 20},
            {'name': 'Chest press',                 'type': 'weighted',    'default': 40},
            {'name': 'Shoulder press',              'type': 'weighted',    'default': 25},
            {'name': 'Dips',                        'type': 'weighted_bw', 'default': -10},
            {'name': 'Pec fly',                     'type': 'weighted',    'default': 20},
            {'name': 'Lat machine presa larga',     'type': 'weighted',    'default': 35},
            {'name': 'Delts machine',               'type': 'weighted',    'default': 15},
            {'name': 'Tricipiti ai cavi',           'type': 'weighted',    'default': 10},
            {'name': 'Curl bicipiti cavo',          'type': 'weighted',    'default': 15},  # + pull component
            {'name': 'Hollow body hold',            'type': 'timed',       'default': 45},  # +
            {'name': 'Plank',                       'type': 'timed',       'default': 60},
        ]
    },
    {
        'id': 2,
        'name': 'Lower Quad',
        'sub': 'Quad dominant',
        'exercises': [
            {'name': 'Leg press piedi medi',             'type': 'weighted',    'default': 50},
            {'name': 'Hip thrust',                       'type': 'weighted',    'default': 50},
            {'name': 'Leg extension',                    'type': 'weighted',    'default': 20},
            {'name': 'Glute kickback',                   'type': 'weighted',    'default': 35},  # +
            {'name': 'Adduttori macchina',               'type': 'weighted',    'default': 35},
            {'name': 'Abduttori macchina',               'type': 'weighted',    'default': 35},
            {'name': 'Calf raise',                       'type': 'weighted',    'default': 35},
            {'name': 'Pallof press',                     'type': 'weighted',    'default': 13},  # +
            {'name': 'Addominali laterali panca romana', 'type': 'weighted_bw', 'default': 5},
            {'name': 'Hanging leg raise',                'type': 'bodyweight'},
        ]
    },
    {
        'id': 3,
        'name': 'Upper Pull',
        'sub': 'Schiena + Bicipiti',
        'exercises': [
            {'name': 'Scapular pull up',                          'type': 'excluded'},
            {'name': 'Trazioni assistite',                        'type': 'weighted_bw', 'default': -10},
            {'name': 'Rematore',                                  'type': 'weighted',    'default': 35},
            {'name': 'Pulley basso',                              'type': 'weighted',    'default': 35},
            {'name': 'Face pull cavo',                            'type': 'weighted',    'default': 15},
            {'name': 'Curl bicipiti panca inclinata 60° manubri', 'type': 'weighted',    'default': 15},
            {'name': 'Tricipiti ai cavi',                         'type': 'weighted',    'default': 10},
            {'name': 'Plank',                                     'type': 'timed',       'default': 120},
            {'name': 'Plank laterale',                            'type': 'timed',       'default': 120},
        ]
    },
    {
        'id': 4,
        'name': 'Lower Hip',
        'sub': 'Hamstring dominant',  # fixed typo
        'exercises': [
            {'name': 'Leg curl',                      'type': 'weighted',    'default': 36},
            {'name': 'Leg press piedi alti e larghi', 'type': 'weighted',    'default': 60},
            {'name': 'Iperestensioni lombari',        'type': 'weighted_bw', 'default': 15},
            {'name': 'Romanian deadlift',             'type': 'weighted',    'default': 12},  # +
            {'name': 'Adduttori macchina',            'type': 'weighted',    'default': 35},
            {'name': 'Abduttori macchina',            'type': 'weighted',    'default': 35},
            {'name': 'Calf raise',                    'type': 'weighted',    'default': 35},
            {'name': 'Russian twists',                'type': 'weighted_bw', 'default': 12},
            {'name': 'Abs machine',                   'type': 'weighted',    'default': 32},
            {'name': 'Abs wheel',                     'type': 'bodyweight'},                   # +
            {'name': 'Hanging knee raise',            'type': 'bodyweight'},
        ]
    },
]

# Mappatura esercizio → gruppi muscolari stimolati
EX_MUSCLES = {
    'Chest press':                  ['Petto', 'Tricipiti'],
    'Pec fly':                      ['Petto'],
    'Dips':                         ['Tricipiti', 'Petto'],
    'Tricipiti ai cavi':            ['Tricipiti'],
    'Shoulder press':               ['Spalle', 'Tricipiti'],
    'Lat machine':                  ['Schiena', 'Bicipiti'],
    'Delts machine':                ['Spalle'],
    'Plank':                        ['Core'],
    'Leg press (piedi medi)':       ['Quadricipiti'],
    'Leg extension':                ['Quadricipiti'],
    'Glute machine':                ['Femorali'],
    'Adduttori':                    ['Quadricipiti'],
    'Abduttori':                    ['Femorali'],
    'Calf raise':                   ['Quadricipiti'],
    'Addominali laterali':          ['Core'],
    'Abs machine':                  ['Core'],
    'Hanging leg raise':            ['Core'],
    'Plank con rotazione':          ['Core'],
    'Scapular pull up':             ['Schiena', 'Spalle'],
    'Trazioni':                     ['Schiena', 'Bicipiti'],
    'Rematore':                     ['Schiena', 'Bicipiti'],
    'Pulley basso':                 ['Schiena', 'Bicipiti'],
    'Curl':                         ['Bicipiti'],
    'Plank laterale':               ['Core'],
    'Leg curl':                     ['Femorali'],
    'Leg press (piedi alti/larghi)':['Femorali', 'Quadricipiti'],
    'Iperestensioni lombari':       ['Femorali', 'Core'],
    'Hanging knee raise':           ['Core'],
    'Russian twists':               ['Core'],
}

# Riferimento temporale per esercizi timed (secondi per serie)
# RTV = durata_serie / TIMED_REFERENCE × serie
TIMED_REFERENCE = 120

# Share of bodyweight actually moved by bodyweight / weighted_bw exercises.
# Estimates from body-segment masses (each leg ~16%, head + arms + trunk ~65%),
# reduced when only part of the segment travels. Dips and pull-ups move the whole
# body, so anything not listed counts 1.0 unless it is mainly a core exercise.
BODYWEIGHT_FRACTION = {
    'Russian twists':                   0.15,
    'Hanging knee raise':               0.25,
    'Hanging leg raise':                0.35,
    'Addominali laterali':              0.40,
    'Addominali laterali panca romana': 0.40,
    'Abs wheel':                        0.40,
    'Iperestensioni lombari':           0.50,
}
# Unlisted (custom or renamed) exercises whose main muscle is the core
CORE_BODYWEIGHT_FRACTION = 0.35

# Minimum reps per set of the reference athlete on pure bodyweight exercises. With no
# load to raise, a stronger athlete does more reps: at the athlete's own planned reps
# these exercises (mostly core) would always sit near 100% of the reference.
REFERENCE_BODYWEIGHT_REPS = 15

# Weight (kg) the 75 kg reference athlete adds on weighted_bw exercises that are
# normally done with a plate or dumbbell. Used when reference_load is 0 or missing:
# with a small bodyweight fraction, "no added weight" would be far too low a bar.
REFERENCE_ADDED_LOAD = {
    'Russian twists':                   10.0,
    'Addominali laterali':              10.0,
    'Addominali laterali panca romana': 10.0,
    'Iperestensioni lombari':           10.0,
}

# ── Exercise metadata store (populated from data/exercises.json) ──────────────

def _exercises_path() -> str:
    """Absolute path of exercises.json in the active data folder (resolved per call)."""
    return data_path('exercises.json')


_EXERCISE_META: dict = {}

# JSON muscle key → Italian MUSCLES name used throughout the app
_MUSCLE_KEY_MAP = {
    'chest':      'Petto',
    'shoulders':  'Spalle',
    'triceps':    'Tricipiti',
    'back':       'Schiena',
    'biceps':     'Bicipiti',
    'quads':      'Quadricipiti',
    'hamstrings': 'Femorali',
    'core':       'Core',
    'glutes':     'Femorali',    # closest existing group
    'calves':     'Quadricipiti',  # matches existing Calf raise mapping
}

_DAY_ID_MAP = {'D1': 1, 'D2': 2, 'D3': 3, 'D4': 4}

# Pristine copies of the hardcoded fallbacks, used to rebuild on every reload
_DEFAULT_DAYS = copy.deepcopy(DAYS)
_DEFAULT_EX_MUSCLES = copy.deepcopy(EX_MUSCLES)


def get_exercise_meta(name: str) -> dict:
    """Return the full exercises.json metadata dict for an exercise, or {} if not found."""
    return _EXERCISE_META.get(name, {})


def get_bodyweight_fraction(name: str | None) -> float:
    """Share of bodyweight (0-1] that a bodyweight / weighted_bw exercise moves."""
    if not name:
        return 1.0
    if name in BODYWEIGHT_FRACTION:
        return BODYWEIGHT_FRACTION[name]
    muscles = get_exercise_meta(name).get('muscles')
    if muscles:
        mainly_core = float(muscles.get('core') or 0) >= 0.5
    else:
        mainly_core = EX_MUSCLES.get(name) == ['Core']
    return CORE_BODYWEIGHT_FRACTION if mainly_core else 1.0


def _load_exercise_records() -> list:
    """Read the exercise list from exercises.json (flat-array or dict format)."""
    path = _exercises_path()
    if not os.path.exists(path):
        return []
    with open(path, 'r', encoding='utf-8') as f:
        data = json.load(f)
    if isinstance(data, dict):
        data = data.get('exercises', [])
    return data


def reload_exercises():
    """
    Rebuild DAYS, EX_MUSCLES and the metadata store from data/exercises.json.

    Objects are mutated in place, so names imported elsewhere (`from config
    import DAYS`) always see the current state. Call this at the start of every
    Streamlit run so changes written to the JSON (routine sync, new exercises)
    take effect without restarting the app.

    JSON wins on conflict: a hardcoded built-in day exercise is dropped when its
    JSON record exists but no longer lists that day in day_ids.
    """
    DAYS[:] = copy.deepcopy(_DEFAULT_DAYS)
    EX_MUSCLES.clear()
    EX_MUSCLES.update(copy.deepcopy(_DEFAULT_EX_MUSCLES))
    _EXERCISE_META.clear()

    try:
        records = _load_exercise_records()
    except Exception as e:
        print(f"[config] Warning: could not load {_exercises_path()} — {e}")
        return

    for ex in records:
        name = ex['name']
        _EXERCISE_META[name] = ex

        # Update EX_MUSCLES with mapped Italian muscle names (skip excluded)
        if ex.get('muscles') and ex.get('type') != 'excluded':
            mapped = list(dict.fromkeys(
                _MUSCLE_KEY_MAP[k]
                for k in ex['muscles']
                if k in _MUSCLE_KEY_MAP and _MUSCLE_KEY_MAP[k] in MUSCLES
            ))
            if mapped:
                EX_MUSCLES[name] = mapped

    # Drop hardcoded exercises the JSON has removed from a built-in day
    for day in DAYS:
        did = f"D{day['id']}"
        day['exercises'] = [
            e for e in day['exercises']
            if e['name'] not in _EXERCISE_META
            or did in _EXERCISE_META[e['name']].get('day_ids', [])
        ]

    # Update or append each JSON exercise in its target days
    for ex in records:
        name = ex['name']
        for did in ex.get('day_ids', []):
            day_num = _DAY_ID_MAP.get(did)
            if day_num is None:
                continue
            day = next((d for d in DAYS if d['id'] == day_num), None)
            if day is None:
                continue

            existing = next((e for e in day['exercises'] if e['name'] == name), None)
            if existing is not None:
                existing['type'] = ex['type']
                if 'default' in ex:
                    existing['default'] = ex['default']
                elif ex['type'] in ('bodyweight', 'excluded') and 'default' in existing:
                    del existing['default']
                existing['set_type'] = ex.get('set_type', 'standard')
                existing['no_amrap'] = ex.get('no_amrap', False)
                existing['variants'] = ex.get('variants', [])
            else:
                new_entry: dict = {
                    'name':     name,
                    'type':     ex['type'],
                    'set_type': ex.get('set_type', 'standard'),
                    'no_amrap': ex.get('no_amrap', False),
                    'variants': ex.get('variants', []),
                }
                if 'default' in ex:
                    new_entry['default'] = ex['default']
                day['exercises'].append(new_entry)


reload_exercises()


def __getattr__(name):
    # Backward compatibility: `config._EXERCISES_PATH` resolves to the active data folder
    if name == '_EXERCISES_PATH':
        return _exercises_path()
    raise AttributeError(f"module 'config' has no attribute {name!r}")


# ── Sports catalog (activities other than gym sessions) ──────────────────────
#
# pace: how speed is shown for the sport
#   'min_km'   → minutes per km      ('5:12 /km')
#   'min_100m' → minutes per 100 m   ('1:55 /100m')
#   'min_500m' → minutes per 500 m   ('2:05 /500m', rowing)
#   'kmh'      → km per hour         ('27,4 km/h')
#   None       → no pace (time-based sports)

SPORTS = [
    {'id': 'corsa',         'label': 'Corsa',              'icon': ':material/directions_run:',
     'has_distance': True,  'has_elevation': True,  'pace': 'min_km'},
    {'id': 'ciclismo',      'label': 'Ciclismo',           'icon': ':material/directions_bike:',
     'has_distance': True,  'has_elevation': True,  'pace': 'kmh'},
    {'id': 'nuoto',         'label': 'Nuoto',              'icon': ':material/pool:',
     'has_distance': True,  'has_elevation': False, 'pace': 'min_100m'},
    {'id': 'camminata',     'label': 'Camminata',          'icon': ':material/directions_walk:',
     'has_distance': True,  'has_elevation': True,  'pace': 'min_km'},
    {'id': 'escursionismo', 'label': 'Escursionismo',      'icon': ':material/hiking:',
     'has_distance': True,  'has_elevation': True,  'pace': 'min_km'},
    {'id': 'calcio',        'label': 'Calcio',             'icon': ':material/sports_soccer:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'padel',         'label': 'Padel',              'icon': ':material/sports_tennis:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'tennis',        'label': 'Tennis',             'icon': ':material/sports_tennis:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'basket',        'label': 'Basket',             'icon': ':material/sports_basketball:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'pallavolo',     'label': 'Pallavolo',          'icon': ':material/sports_volleyball:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'arrampicata',   'label': 'Arrampicata',        'icon': ':material/landscape:',
     'has_distance': False, 'has_elevation': True,  'pace': None},
    {'id': 'yoga',          'label': 'Yoga',               'icon': ':material/self_improvement:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'arti_marziali', 'label': 'Arti marziali',      'icon': ':material/sports_martial_arts:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'vogatore',      'label': 'Vogatore',           'icon': ':material/rowing:',
     'has_distance': True,  'has_elevation': False, 'pace': 'min_500m'},
    {'id': 'sci',           'label': 'Sci',                'icon': ':material/downhill_skiing:',
     'has_distance': True,  'has_elevation': True,  'pace': None},
    {'id': 'hiit',          'label': 'HIIT / Funzionale',  'icon': ':material/local_fire_department:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'mobilita',      'label': 'Mobilità / Stretching', 'icon': ':material/accessibility_new:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
    {'id': 'altro',         'label': 'Altro',              'icon': ':material/sports:',
     'has_distance': False, 'has_elevation': False, 'pace': None},
]

PACE_KINDS = ('min_km', 'min_100m', 'min_500m', 'kmh')
DEFAULT_SPORT_ICON = ':material/sports:'

# Post-activity feeling, 1–5 (activities.csv `feeling` column)
FEELING_LABELS = {1: 'Pessima', 2: 'Scarsa', 3: 'Normale', 4: 'Buona', 5: 'Ottima'}


def _slug(text: str) -> str:
    """Lowercase ASCII-ish id for a custom sport label ('Sci di fondo' → 'sci_di_fondo')."""
    import re
    import unicodedata
    t = unicodedata.normalize('NFKD', str(text)).encode('ascii', 'ignore').decode()
    t = re.sub(r'[^a-zA-Z0-9]+', '_', t).strip('_').lower()
    return t or 'sport'


def _normalize_sport(raw) -> dict | None:
    """Turn a custom-sport entry (dict or plain label string) into a full sport dict."""
    if isinstance(raw, str):
        raw = {'label': raw}
    if not isinstance(raw, dict):
        return None
    label = str(raw.get('label') or raw.get('id') or '').strip()
    if not label:
        return None
    pace = raw.get('pace')
    return {
        'id':            str(raw.get('id') or _slug(label)),
        'label':         label,
        'icon':          raw.get('icon') or DEFAULT_SPORT_ICON,
        'has_distance':  bool(raw.get('has_distance', pace is not None)),
        'has_elevation': bool(raw.get('has_elevation', False)),
        'pace':          pace if pace in PACE_KINDS else None,
        'custom':        True,
    }


def get_sports() -> list[dict]:
    """
    Built-in SPORTS plus the custom sports saved in settings.json
    (settings['custom_sports']: list of dicts or plain labels).
    Custom sports never override a built-in id; each dict gets 'custom' True/False.
    """
    sports = [dict(s, custom=False) for s in SPORTS]
    try:
        from data_manager import load_settings
        custom = load_settings().get('custom_sports') or []
    except Exception:
        custom = []
    seen = {s['id'] for s in sports}
    for raw in custom:
        s = _normalize_sport(raw)
        if s and s['id'] not in seen:
            sports.append(s)
            seen.add(s['id'])
    return sports


def get_sport(sport_id: str, sports: list[dict] | None = None) -> dict:
    """Sport dict for an id; unknown ids get a generic entry labelled with the id."""
    for s in (sports if sports is not None else get_sports()):
        if s['id'] == sport_id:
            return s
    label = str(sport_id or 'Altro').replace('_', ' ').strip().capitalize() or 'Altro'
    return {'id': sport_id, 'label': label, 'icon': DEFAULT_SPORT_ICON,
            'has_distance': False, 'has_elevation': False, 'pace': None, 'custom': True}
