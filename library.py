"""
Exercise library and routine (training days) I/O on exercises.json.

exercises.json format: {'exercises': [...records...], 'days': [...]}.
- exercises: one record per exercise (name, type, day_ids, muscles, set_type,
  no_amrap, variants, default, sets, reps, reference_load, ...). Built-in days
  (D1–D4) take their exercises from `day_ids`.
- days: overrides for built-in days ({id, name?, sub?, order?, hidden?}) and
  custom days ({id, name, sub, hidden?, exercises: [{name, type, set_type, ...}]}).

Every write goes through save_ex_file(), which calls config.reload_exercises()
so config.DAYS / metadata reflect the change immediately.
"""
import copy
import json
import os

import config
from paths import data_path, write_text_atomic

EXERCISE_TYPES = ['weighted', 'bodyweight', 'weighted_bw', 'timed', 'excluded']
SET_TYPES = ['standard', 'amrap', 'drop_inverse', 'fixed_plus', 'none']

# exercises.json muscle keys (fractional weights) and their Italian labels
MUSCLE_KEYS = ['chest', 'shoulders', 'triceps', 'back', 'biceps',
               'quads', 'hamstrings', 'glutes', 'adductors', 'calves', 'core']
MUSCLE_KEY_LABELS = {
    'chest':      'Petto',
    'shoulders':  'Spalle',
    'triceps':    'Tricipiti',
    'back':       'Schiena',
    'biceps':     'Bicipiti',
    'quads':      'Quadricipiti',
    'hamstrings': 'Femorali',
    'core':       'Core',
    'glutes':     'Glutei',
    'calves':     'Polpacci',
    'adductors':  'Adduttori',
}
TYPE_LABELS_IT = {
    'weighted':    'Sovraccarico (kg)',
    'bodyweight':  'Corpo libero',
    'weighted_bw': 'Corpo libero + zavorra / assistenza',
    'timed':       'A tempo (secondi)',
    'excluded':    'Riscaldamento (non conteggiato)',
}
SET_TYPE_LABELS_IT = {
    'standard':     'Serie standard',
    'amrap':        'Ultima a cedimento (AMRAP)',
    'drop_inverse': 'Drop inverso (ultima più pesante + drop)',
    'fixed_plus':   'Ultima più pesante',
    'none':         'Nessuna modalità',
}

# Italian muscle group → exercises.json key (to turn EX_MUSCLES fallbacks into weights)
_IT_TO_KEY = {'Petto': 'chest', 'Spalle': 'shoulders', 'Tricipiti': 'triceps',
              'Schiena': 'back', 'Bicipiti': 'biceps', 'Quadricipiti': 'quads',
              'Femorali': 'hamstrings', 'Core': 'core', 'Glutei': 'glutes',
              'Polpacci': 'calves', 'Adduttori': 'adductors'}


# ── File I/O ──────────────────────────────────────────────────────────────────

def _ex_path() -> str:
    return data_path('exercises.json')


def load_ex_file() -> dict:
    """Load exercises.json as {'exercises': [...], 'days': [...]}.
    Handles both the old flat-array format and the dict format transparently."""
    path = _ex_path()
    if not os.path.exists(path):
        return {'exercises': [], 'days': []}
    with open(path, 'r', encoding='utf-8') as f:
        raw = json.load(f)
    if isinstance(raw, list):
        return {'exercises': raw, 'days': []}
    raw.setdefault('exercises', [])
    raw.setdefault('days', [])
    return raw


def save_ex_file(data: dict):
    """Write exercises.json (atomically) and rebuild config's in-memory routine."""
    write_text_atomic(_ex_path(), json.dumps(data, ensure_ascii=False, indent=2))
    config.reload_exercises()


def load_exercises_json() -> list:
    return load_ex_file()['exercises']


def save_exercises_json(exercises: list):
    data = load_ex_file()
    data['exercises'] = exercises
    save_ex_file(data)


# ── Internal helpers ──────────────────────────────────────────────────────────

def _builtin_ids() -> set:
    return {int(d['id']) for d in config._DEFAULT_DAYS}


def _code(day_id) -> str:
    return f"D{int(day_id)}"


def _as_int(v):
    try:
        return int(v)
    except (TypeError, ValueError):
        return None


def _day_entry(data: dict, day_id: int, create: bool = False) -> dict | None:
    """The data['days'] entry for a day id (created as {'id': id} when asked)."""
    for d in data.setdefault('days', []):
        if _as_int(d.get('id')) == int(day_id):
            return d
    if not create:
        return None
    entry = {'id': int(day_id)}
    data['days'].append(entry)
    return entry


def _find_record(records: list, name: str) -> dict | None:
    return next((r for r in records if r.get('name') == name), None)


def _hardcoded_slot(name: str) -> dict | None:
    """First hardcoded (config.py) day entry for an exercise name."""
    for d in config._DEFAULT_DAYS:
        for e in d['exercises']:
            if e['name'] == name:
                return e
    return None


def _current_slot(name: str) -> dict | None:
    """First entry for a name in the current config.DAYS (JSON already applied)."""
    for d in config.DAYS:
        for e in d['exercises']:
            if e['name'] == name:
                return e
    return _hardcoded_slot(name)


def _fallback_muscles(name: str) -> dict:
    """Equal-weight muscles dict from the hardcoded EX_MUSCLES fallback ({} if none)."""
    groups = [g for g in config._DEFAULT_EX_MUSCLES.get(name, []) if g in _IT_TO_KEY]
    if not groups:
        return {}
    w = round(1.0 / len(groups), 3)
    return {_IT_TO_KEY[g]: w for g in groups}


def _record_from_slot(name: str, day_ids: list, slot: dict | None = None) -> dict:
    """JSON record for an exercise known only from config.py fallbacks (or unknown)."""
    slot = slot if slot is not None else (_current_slot(name) or {})
    rec = {
        'name':     name,
        'type':     slot.get('type', 'weighted'),
        'day_ids':  list(day_ids),
        'muscles':  {},
        'set_type': slot.get('set_type', 'standard'),
        'no_amrap': slot.get('no_amrap', False),
        'variants': slot.get('variants', []),
    }
    if 'default' in slot:
        rec['default'] = slot['default']
    return rec


def _builtin_days_with(name: str, exclude_id: int | None = None) -> list:
    """Codes of the built-in days whose current list contains the exercise."""
    return [_code(d['id']) for d in config.DAYS
            if d['id'] != exclude_id and any(e['name'] == name for e in d['exercises'])]


def _apply_order(exercises: list, order) -> list:
    """Sort day exercises by an optional `order` list; unknown names keep their place after."""
    if not order:
        return exercises
    pos = {n: i for i, n in enumerate(order)}
    ranked = sorted(enumerate(exercises),
                    key=lambda ie: (pos.get(ie[1]['name'], len(pos)), ie[0]))
    return [e for _, e in ranked]


def _enrich(entry: dict) -> dict:
    """Day exercise dict with metadata from exercises.json (JSON wins)."""
    name = entry['name']
    meta = config.get_exercise_meta(name)
    out = dict(entry)
    out['type'] = meta.get('type') or entry.get('type') or 'weighted'
    out['set_type'] = meta.get('set_type') or entry.get('set_type') or 'standard'
    out['no_amrap'] = bool(meta.get('no_amrap', entry.get('no_amrap', False)))
    out['variants'] = list(meta.get('variants', entry.get('variants', [])) or [])
    if 'default' in meta:
        out['default'] = meta['default']
    out['sets'] = int(meta.get('sets') or entry.get('sets') or 4)
    out['reps'] = int(meta.get('reps') or entry.get('reps') or 10)
    out['muscles'] = dict(meta.get('muscles') or {})
    out['muscle_groups'] = list(config.EX_MUSCLES.get(name, []))
    out['in_library'] = bool(meta)
    return out


# ── Days ──────────────────────────────────────────────────────────────────────

def get_effective_days(include_hidden: bool = False) -> list:
    """
    Training days as shown to the athlete: config.DAYS (D1–D4, JSON applied)
    with name / sub / order / hidden overrides, followed by the custom days.

    Each day: {id, code ('D1'), name, sub, builtin, hidden, exercises: [...]}.
    Each exercise: {name, type, set_type, no_amrap, variants, default?, sets,
    reps, muscles, muscle_groups, in_library}. Warm-up ('excluded') exercises
    stay in the list: the logger is expected to hide them.
    """
    data = load_ex_file()
    overrides = {}
    for d in data.get('days', []):
        did = _as_int(d.get('id'))
        if did is not None:
            overrides[did] = d

    days = []
    for day in copy.deepcopy(config.DAYS):
        ov = overrides.get(int(day['id']), {})
        days.append({
            'id':        int(day['id']),
            'code':      _code(day['id']),
            'name':      ov.get('name') or day['name'],
            'sub':       ov['sub'] if ov.get('sub') is not None else day.get('sub', ''),
            'builtin':   True,
            'hidden':    bool(ov.get('hidden', False)),
            'exercises': [_enrich(e) for e in _apply_order(day['exercises'], ov.get('order'))],
        })

    builtin = _builtin_ids()
    for d in data.get('days', []):
        did = _as_int(d.get('id'))
        if did is None or did in builtin:
            continue
        code = _code(did)
        entries = [dict(e) for e in d.get('exercises', []) if e.get('name')]
        names = {e['name'] for e in entries}
        # exercises assigned to the custom day through their day_ids
        for rec in data.get('exercises', []):
            if code in rec.get('day_ids', []) and rec['name'] not in names \
                    and not rec.get('archived'):
                entries.append({'name': rec['name'], 'type': rec.get('type', 'weighted')})
                names.add(rec['name'])
        days.append({
            'id':        did,
            'code':      code,
            'name':      d.get('name') or f"Giorno {did}",
            'sub':       d.get('sub', '') or '',
            'builtin':   False,
            'hidden':    bool(d.get('hidden', False)),
            'exercises': [_enrich(e) for e in entries],
        })

    if not include_hidden:
        days = [d for d in days if not d['hidden']]
    return days


def get_day(day_id) -> dict | None:
    """One effective day (hidden ones included), or None."""
    did = _as_int(day_id)
    return next((d for d in get_effective_days(include_hidden=True) if d['id'] == did), None)


def _set_members(data: dict, day: dict, names: list, set_types: dict | None = None):
    """
    Make `names` (ordered) the exercise list of a day, editing `data` in place.
    Built-in days: day_ids of the records + an `order` override; hardcoded-only
    exercises get a JSON record so additions / removals stick.
    Custom days: the day's own `exercises` list.
    """
    set_types = set_types or {}
    code, did = day['code'], int(day['id'])
    records = data.setdefault('exercises', [])
    current = [e['name'] for e in day['exercises']]
    added = [n for n in names if n not in current]
    removed = [n for n in current if n not in names]

    if day['builtin']:
        for n in added:
            rec = _find_record(records, n)
            if rec is not None:
                if code not in rec.setdefault('day_ids', []):
                    rec['day_ids'].append(code)
                rec.pop('archived', None)
            else:
                records.append(_record_from_slot(n, _builtin_days_with(n) + [code]))
        for n in removed:
            rec = _find_record(records, n)
            if rec is not None:
                rec['day_ids'] = [x for x in rec.get('day_ids', []) if x != code]
            else:
                # Hardcoded-only exercise: create a JSON record so the
                # removal sticks (JSON wins over config.py fallbacks).
                slot = next((e for e in day['exercises'] if e['name'] == n), None)
                records.append(_record_from_slot(n, _builtin_days_with(n, exclude_id=did),
                                                 slot=_current_slot(n) or slot))
        _day_entry(data, did, create=True)['order'] = list(names)
    else:
        entry = _day_entry(data, did, create=True)
        old = {e['name']: e for e in entry.get('exercises', []) if e.get('name')}
        new_entries = []
        for n in names:
            if n in old:
                new_entries.append(old[n])
                continue
            em = _find_record(records, n) or _current_slot(n) or {}
            new_entries.append({
                'name':     n,
                'type':     em.get('type', 'weighted'),
                'set_type': set_types.get(n, em.get('set_type', 'standard')),
                'no_amrap': em.get('no_amrap', False),
                'variants': em.get('variants', []),
            })
        entry['exercises'] = new_entries
        for n in removed:
            rec = _find_record(records, n)
            if rec is not None and code in rec.get('day_ids', []):
                rec['day_ids'] = [x for x in rec['day_ids'] if x != code]


def sync_routine(day_id, submitted: list) -> list[str]:
    """
    Write the structure of a just-saved session back to the routine
    ("Routine sync on save"): exercises added to / removed from the day,
    changed set types, and the submitted order.

    submitted: [(exercise_name, set_type), ...] in logger order.
    Warm-up ('excluded') exercises are never removed (the logger does not show
    them); they keep their position. Returns short Italian change descriptions
    (empty list = nothing changed), e.g. ['aggiunto Hip thrust', 'rimosso Plank',
    'tipo di serie modificato per Leg curl', 'ordine aggiornato'].
    """
    day = get_day(day_id)
    if day is None:
        return []
    sub_st: dict = {}
    for name, st in submitted:
        if name:
            sub_st[name] = st or 'standard'
    full = [e['name'] for e in day['exercises']]
    warmups = {e['name'] for e in day['exercises'] if e['type'] == 'excluded'}
    shown = [n for n in full if n not in warmups]
    sub = [n for n in dict.fromkeys(n for n, _ in submitted if n) if n not in warmups]

    added = [n for n in sub if n not in full]
    removed = [n for n in shown if n not in sub]
    cur_st = {e['name']: e.get('set_type', 'standard') for e in day['exercises']}
    changed = {n: sub_st[n] for n in sub if n in shown and sub_st[n] != cur_st.get(n, 'standard')}

    # Target list: submitted order, warm-ups re-inserted at their original index
    target = list(sub)
    for i, n in enumerate(full):
        if n in warmups:
            target.insert(min(i, len(target)), n)
    common_old = [n for n in full if n in target]
    common_new = [n for n in target if n in full]
    reordered = common_old != common_new

    if not (added or removed or changed or reordered):
        return []

    data = load_ex_file()
    if added or removed or reordered:
        _set_members(data, day, target, set_types=sub_st)
    if changed:
        records = data.setdefault('exercises', [])
        entry = None if day['builtin'] else _day_entry(data, day['id'])
        for n, st in changed.items():
            rec = _find_record(records, n)
            if rec is not None:
                rec['set_type'] = st
            elif day['builtin']:
                rec = _record_from_slot(n, _builtin_days_with(n))
                rec['set_type'] = st
                records.append(rec)
            if entry is not None:
                for e in entry.get('exercises', []):
                    if e.get('name') == n:
                        e['set_type'] = st
    save_ex_file(data)

    parts = []
    if added:
        parts.append(f"aggiunto {', '.join(added)}")
    if removed:
        parts.append(f"rimosso {', '.join(removed)}")
    if changed:
        parts.append(f"tipo di serie modificato per {', '.join(sorted(changed))}")
    if reordered:
        parts.append("ordine aggiornato")
    return parts


def set_day_exercises(day_id, names: list):
    """Set the exact ordered exercise list of a day (warm-ups included: what is
    not listed is removed). Works for built-in and custom days."""
    day = get_day(day_id)
    if day is None:
        raise KeyError(f"Giorno {day_id} inesistente.")
    names = list(dict.fromkeys(n for n in names if n))
    data = load_ex_file()
    _set_members(data, day, names)
    save_ex_file(data)


def add_custom_day(name: str, sub: str = '') -> int:
    """Create an empty custom day and return its id (never reuses an id seen in sessions)."""
    data = load_ex_file()
    ids = [int(d['id']) for d in get_effective_days(include_hidden=True)]
    ids += [i for i in (_as_int(d.get('id')) for d in data.get('days', [])) if i is not None]
    try:
        from data_manager import load_sessions
        s = load_sessions()
        if not s.empty:
            import pandas as pd
            m = pd.to_numeric(s['day_id'], errors='coerce').max()
            if pd.notna(m):
                ids.append(int(m))
    except Exception:
        pass
    new_id = max(ids + list(_builtin_ids())) + 1
    data.setdefault('days', []).append({
        'id': new_id, 'name': (name or '').strip() or f"Giorno {new_id}",
        'sub': (sub or '').strip(), 'exercises': [],
    })
    save_ex_file(data)
    return new_id


def update_day(day_id, name: str | None = None, sub: str | None = None,
               hidden: bool | None = None):
    """Rename / re-describe / hide or show a day (built-in days get an override entry)."""
    if get_day(day_id) is None:
        raise KeyError(f"Giorno {day_id} inesistente.")
    data = load_ex_file()
    entry = _day_entry(data, int(day_id), create=True)
    if name is not None and name.strip():
        entry['name'] = name.strip()
    if sub is not None:
        entry['sub'] = sub.strip()
    if hidden is not None:
        entry['hidden'] = bool(hidden)
    save_ex_file(data)


def delete_custom_day(day_id) -> bool:
    """Delete a custom day. Built-in days cannot be deleted (hide them instead)."""
    did = int(day_id)
    if did in _builtin_ids():
        raise ValueError("I giorni predefiniti non si possono eliminare: puoi nasconderli.")
    data = load_ex_file()
    before = len(data.get('days', []))
    data['days'] = [d for d in data.get('days', []) if _as_int(d.get('id')) != did]
    if len(data['days']) == before:
        return False
    code = _code(did)
    for rec in data.get('exercises', []):
        if code in rec.get('day_ids', []):
            rec['day_ids'] = [x for x in rec['day_ids'] if x != code]
    save_ex_file(data)
    return True


# ── Exercises ─────────────────────────────────────────────────────────────────

_RECORD_DEFAULTS = {
    'type': 'weighted', 'day_ids': [], 'muscles': {}, 'set_type': 'standard',
    'no_amrap': False, 'variants': [], 'default': None, 'sets': None, 'reps': None,
    'reference_load': None, 'reference_bw_coefficient': None, 'source': None,
    'exrx_url': '',
}


def all_exercises(include_archived: bool = False) -> list[dict]:
    """
    Every known exercise, sorted by name: exercises.json records (in_library
    True) plus exercises known only from config.py fallbacks or custom days
    (in_library False). Each dict carries the full metadata with defaults
    (None = not set), 'days' (codes of the days that currently list it, hidden
    days included), 'muscle_groups' (Italian groups) and 'archived'.
    """
    data = load_ex_file()
    eff = get_effective_days(include_hidden=True)
    membership: dict = {}
    for d in eff:
        for e in d['exercises']:
            membership.setdefault(e['name'], []).append(d['code'])

    out, seen = [], set()
    for rec in data.get('exercises', []):
        name = rec.get('name')
        if not name or name in seen:
            continue
        seen.add(name)
        if rec.get('archived') and not include_archived:
            continue
        r = copy.deepcopy(_RECORD_DEFAULTS)
        r.update(copy.deepcopy(rec))
        r['in_library'] = True
        r['archived'] = bool(rec.get('archived', False))
        r['days'] = membership.get(name, [])
        r['muscle_groups'] = list(config.EX_MUSCLES.get(name, []))
        out.append(r)

    for d in eff:
        for e in d['exercises']:
            name = e['name']
            if name in seen:
                continue
            seen.add(name)
            r = copy.deepcopy(_RECORD_DEFAULTS)
            r.update({
                'name': name, 'type': e.get('type', 'weighted'),
                'day_ids': [c for c in membership.get(name, []) if _as_int(c[1:]) in _builtin_ids()],
                'set_type': e.get('set_type', 'standard'), 'no_amrap': e.get('no_amrap', False),
                'variants': e.get('variants', []), 'default': e.get('default'),
            })
            r['in_library'] = False
            r['archived'] = False
            r['days'] = membership.get(name, [])
            r['muscle_groups'] = list(config.EX_MUSCLES.get(name, []))
            out.append(r)
    return sorted(out, key=lambda r: r['name'].casefold())


def _clean_muscles(m) -> dict:
    out = {}
    for k, v in (m or {}).items():
        if k in MUSCLE_KEYS:
            try:
                f = float(v)
            except (TypeError, ValueError):
                continue
            if f > 0:
                out[k] = round(f, 3)
    return out


def upsert_exercise(record: dict) -> dict:
    """
    Create or update an exercises.json record (merged over the existing one;
    keys set to None are removed). When 'day_ids' is given it also drives
    custom-day membership. Returns the saved record.
    """
    name = str(record.get('name', '')).strip()
    if not name:
        raise ValueError("Il nome dell'esercizio è obbligatorio.")
    clean = {k: v for k, v in record.items()
             if k not in ('in_library', 'muscle_groups', 'days', 'archived')}
    clean['name'] = name

    data = load_ex_file()
    records = data.setdefault('exercises', [])
    existing = _find_record(records, name)
    if existing is not None:
        merged = {**existing, **clean}
    else:
        base = _record_from_slot(name, _builtin_days_with(name)) if _current_slot(name) else {}
        merged = {'type': 'weighted', 'day_ids': [], 'muscles': {}, 'set_type': 'standard',
                  'no_amrap': False, 'variants': [], **base, **clean}
    if record.get('archived'):
        merged['archived'] = True
    else:
        merged.pop('archived', None)
    merged = {k: v for k, v in merged.items() if v is not None}

    if merged.get('type') not in EXERCISE_TYPES:
        raise ValueError(f"Tipo esercizio non valido: {merged.get('type')}")
    if merged.get('set_type') not in SET_TYPES:
        merged['set_type'] = 'standard'
    merged['muscles'] = _clean_muscles(merged.get('muscles'))
    merged['day_ids'] = list(dict.fromkeys(str(x) for x in (merged.get('day_ids') or []) if x))
    merged['no_amrap'] = bool(merged.get('no_amrap', False))
    merged['variants'] = list(merged.get('variants') or [])

    if existing is not None:
        records[records.index(existing)] = merged
    else:
        records.append(merged)

    if 'day_ids' in record:
        wanted = set(merged['day_ids'])
        builtin = _builtin_ids()
        for d in data.get('days', []):
            did = _as_int(d.get('id'))
            if did is None or did in builtin:
                continue
            exs = d.setdefault('exercises', [])
            present = any(e.get('name') == name for e in exs)
            if _code(did) in wanted and not present:
                exs.append({'name': name, 'type': merged['type'],
                            'set_type': merged['set_type'],
                            'no_amrap': merged['no_amrap'], 'variants': merged['variants']})
            elif _code(did) not in wanted and present:
                d['exercises'] = [e for e in exs if e.get('name') != name]
    save_ex_file(data)
    return merged


def _logged_names() -> set:
    try:
        from data_manager import load_sessions
        s = load_sessions()
        return set(s['exercise'].dropna().astype(str)) if not s.empty else set()
    except Exception:
        return set()


def delete_exercise(name: str) -> str:
    """
    Remove an exercise from the library and from every day.
    Exercises with logged sessions or with a config.py fallback are archived
    instead (record kept with no days, so history keeps its muscle weights and
    the fallback does not come back). Returns 'deleted' | 'archived' | 'missing'.
    """
    data = load_ex_file()
    records = data.setdefault('exercises', [])
    rec = _find_record(records, name)
    known = rec is not None or _current_slot(name) is not None or any(
        e.get('name') == name for d in data.get('days', []) for e in d.get('exercises', []))
    if not known:
        return 'missing'

    for d in data.get('days', []):
        if 'exercises' in d:
            d['exercises'] = [e for e in d['exercises'] if e.get('name') != name]
        if d.get('order'):
            d['order'] = [n for n in d['order'] if n != name]

    if name in _logged_names() or _hardcoded_slot(name) is not None:
        if rec is None:
            rec = _record_from_slot(name, [])
            records.append(rec)
        rec['day_ids'] = []
        rec['archived'] = True
        result = 'archived'
    else:
        if rec is not None:
            records.remove(rec)
        result = 'deleted'
    save_ex_file(data)
    return result


def rename_exercise(old: str, new: str) -> dict:
    """
    Rename an exercise everywhere: exercises.json record, custom days, day
    orders, sessions.csv history and Hevy map values. A config.py fallback
    under the old name is archived so it does not reappear.
    Returns {'sessions': rows renamed, 'hevy': map entries renamed}.
    """
    new = (new or '').strip()
    if not new or new == old:
        raise ValueError("Scegli un nome nuovo diverso da quello attuale.")
    names = {e['name'] for e in all_exercises(include_archived=True)}
    if new in names:
        raise ValueError(f"Esiste già un esercizio chiamato «{new}».")
    logged = _logged_names()
    if old not in names and old not in logged:
        raise KeyError(f"Esercizio «{old}» non trovato.")

    data = load_ex_file()
    records = data.setdefault('exercises', [])
    rec = _find_record(records, old)
    if rec is None:
        rec = _record_from_slot(old, _builtin_days_with(old))
        records.append(rec)
    rec['name'] = new
    rec.pop('archived', None)
    if not rec.get('muscles'):
        fb = _fallback_muscles(old)
        if fb:
            rec['muscles'] = fb
    if _hardcoded_slot(old) is not None:
        stub = _record_from_slot(old, [], slot=_hardcoded_slot(old))
        stub['archived'] = True
        records.append(stub)

    for d in data.get('days', []):
        for e in d.get('exercises', []):
            if e.get('name') == old:
                e['name'] = new
        if d.get('order'):
            d['order'] = [new if n == old else n for n in d['order']]
    save_ex_file(data)

    from data_manager import rename_exercise_in_sessions
    n_sessions = rename_exercise_in_sessions(old, new)

    n_hevy = 0
    try:
        from hevy_importer import load_exercise_map, save_exercise_map
        mapping = load_exercise_map()
        for k, v in mapping.items():
            if v == old:
                mapping[k] = new
                n_hevy += 1
        if n_hevy:
            save_exercise_map(mapping)
    except Exception:
        pass
    return {'sessions': n_sessions, 'hevy': n_hevy}
