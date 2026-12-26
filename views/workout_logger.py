"""
Registra — the workout logger of the Allenamento page (mobile first).

Everything interactive lives in one @st.fragment (logger_fragment), so typing a
value reruns only the cards. The workout itself is the state dict described in
views/workout_common.py: widgets are seeded from it and written back to it at the
end of every run; draft changes go straight to workout_draft.json.
Dialogs are driven by a session_state flag (wc.DIALOG_KEY) so they survive the
fragment reruns and close cleanly on dismiss.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import config
import data_manager as dm
import library
import llm
import metrics
import ui
from views import workout_common as wc

NEW_EXERCISE = "__new_exercise__"


def _esc(v) -> str:
    return html.escape("" if v is None else str(v))


# ── Context (data loaded once per full run) ──────────────────────────────────

def build_ctx() -> dict:
    """Everything the logger needs from disk, computed once per full app run."""
    ss = st.session_state
    df = dm.load_sessions()
    edit = ss.get(wc.EDIT_KEY)
    hist = df
    if edit and not df.empty:
        # "last time" and records of an edited session: only what came before it
        sid = pd.to_numeric(df['session_id'], errors='coerce')
        d = str(edit.get('date'))
        hist = df[(df['date'] < d) | ((df['date'] == d) & (sid < int(edit['edit_session_id'])))]
    last_any = dm.get_last_exercise_values(hist) if not hist.empty else {}
    records = {}
    if not hist.empty:
        rec = metrics.exercise_records(metrics.enrich_with_bodyweight(hist))
        for _, r in rec.iterrows():
            best = r['best_e1rm']
            records[r['exercise']] = {
                'max_load': float(r['max_load']),
                'best_e1rm': None if wc.missing(best) else float(best),
                'sessions': int(r['sessions']),
            }
    days = library.get_effective_days()
    all_days = library.get_effective_days(include_hidden=True)
    lib = {r['name']: r for r in library.all_exercises()}
    sugg, reason = metrics.next_day_suggestion(df, days)
    default_day = wc.find_day(days, sugg['id']) if sugg else (days[0] if days else None)
    day_last = {}
    if not df.empty:
        s = df.drop_duplicates('session_id')
        ids = pd.to_numeric(s['day_id'], errors='coerce')
        for did, dmax in s.assign(_d=ids).dropna(subset=['_d']).groupby('_d')['date'].max().items():
            day_last[int(did)] = dmax
    return {
        'df': df, 'last_any': last_any, 'records': records, 'days': days,
        'all_days': all_days, 'lib': lib, 'default_day': default_day,
        'suggestion_reason': reason, 'day_last': day_last,
        'bw': dm.make_bodyweight_lookup(),
    }


def handle_nav_day(day_id: int, ctx: dict):
    """Hand-off from another page (nav_workout_day_id): open the logger on a day."""
    ss = st.session_state
    if ss.pop(wc.EDIT_KEY, None):
        ss[wc.TOAST_KEY] = ("Modifica annullata: riparti dal nuovo allenamento.", ":material/info:")
    day = wc.find_day(ctx['all_days'], day_id) if day_id else None
    if day_id and day is None:
        ss[wc.TOAST_KEY] = ("Giorno non trovato nella scheda.", ":material/error:")
        return
    draft = wc.draft_on_disk()
    if draft is None:
        wc.store_state(wc.build_day_state(day, ctx, kind='draft', started_at=wc.now_iso()))
        ss.pop(wc.PREVIEW_KEY, None)
        return
    if int(draft['day_id']) == int(day_id):
        return                                   # same day: just resume
    if not draft.get('dirty'):
        wc.store_state(wc.build_day_state(day, ctx, kind='draft', date_str=draft['date'],
                                          started_at=draft.get('started_at') or wc.now_iso()))
        return
    ss[wc.DIALOG_KEY] = {'kind': 'switch', 'day_id': int(day_id)}


# ── Callbacks (run before the fragment rerun) ────────────────────────────────

def _mutate(ctx: dict, fn, promote: bool = True):
    """Load the state, apply pending widget values, run fn(state), persist."""
    state = wc.load_state(ctx)
    wc.sync_from_widgets(state)
    if fn(state) is False:
        return
    state['dirty'] = True
    wc.store_state(state, promote=promote)


def _cb_dialog(payload: dict):
    st.session_state[wc.DIALOG_KEY] = payload


def _clear_dialog():
    st.session_state.pop(wc.DIALOG_KEY, None)
    st.session_state.pop('wk_nx_ai', None)


def _cb_start(ctx: dict):
    state = wc.load_state(ctx)
    wc.sync_from_widgets(state)
    if state['kind'] == 'preview':
        wc.store_state(state)


def _cb_day(ctx: dict, key: str):
    ss = st.session_state
    new = ss.get(key)
    state = wc.load_state(ctx)
    before = wc.signature(state)
    wc.sync_from_widgets(state)
    if new is None or int(new) == int(state['day_id']):
        ss[key] = state['day_id']
        return
    new = int(new)
    day = wc.find_day(ctx['all_days'], new) if new else None
    dirty = bool(state.get('dirty')) or wc.signature(state) != before
    if not dirty:
        if state['kind'] == 'preview':
            wc.store_state(wc.build_day_state(day, ctx, kind='preview', date_str=state['date']),
                           promote=False)
        else:
            wc.store_state(wc.build_day_state(day, ctx, kind='draft', date_str=state['date'],
                                              started_at=state.get('started_at')))
        return
    state['dirty'] = True
    wc.store_state(state)                        # keep what was typed, then ask
    ss[key] = state['day_id']
    ss[wc.DIALOG_KEY] = {'kind': 'switch', 'day_id': new}


def _cb_move(ctx: dict, uid: str, delta: int):
    def fn(state):
        ents = state['entries']
        i = next((k for k, e in enumerate(ents) if e['uid'] == uid), None)
        if i is None:
            return False
        j = i + delta
        while 0 <= j < len(ents) and ents[j].get('hidden'):
            j += delta
        if not 0 <= j < len(ents):
            return False
        ents[i], ents[j] = ents[j], ents[i]
    _mutate(ctx, fn)


def _cb_remove(ctx: dict, uid: str):
    state = wc.load_state(ctx)
    e = wc.find_entry(state, uid)
    if e is None:
        return
    if e.get('scheduled'):
        st.session_state[wc.DIALOG_KEY] = {'kind': 'remove', 'uid': uid}
        return
    _mutate(ctx, lambda s: s.__setitem__('entries', [x for x in s['entries'] if x['uid'] != uid]))


def _cb_quick_last(ctx: dict, uid: str):
    def fn(state):
        e = wc.find_entry(state, uid)
        last = ctx['last_any'].get(e['name']) if e else None
        if not e or not last:
            return False
        e['sets'] = wc.clamp(wc.as_int(last.get('sets')) or e['sets'], 1, wc.SETS_MAX)
        e['reps'] = wc.clamp(wc.as_int(last.get('reps')) or e['reps'], 1, wc.REPS_MAX)
        v = wc.as_float(last.get('value'))
        if v is not None and e['type'] != 'bodyweight':
            e['value'] = max(0.0, v) if e['type'] in ('weighted', 'timed') else v
        if e['type'] != 'timed' and last.get('set_type') in wc.SET_TYPES:
            e['set_type'] = last['set_type']
        e['value2'] = wc.as_float(last.get('value2'))
        e['value_drop'] = wc.as_float(last.get('value_drop'))
        e['reps_actual'] = wc.clamp(wc.as_int(last.get('reps_actual')), 0, wc.REPS_MAX)
        e['reps_drop'] = wc.clamp(wc.as_int(last.get('reps_drop')), 0, wc.REPS_MAX)
        variants = list(config.get_exercise_meta(e['name']).get('variants') or [])
        if last.get('variant') in variants:
            e['variant'] = last['variant']
        e['skipped'] = False
        wc.fill_defaults(e)
        wc.drop_entry_keys(state, e)
    _mutate(ctx, fn)


def _bump_label(ex_type: str) -> str:
    return {'timed': "+5 s", 'bodyweight': "+1 rip."}.get(ex_type, "+2,5 kg")


def _cb_bump(ctx: dict, uid: str):
    def fn(state):
        e = wc.find_entry(state, uid)
        if not e:
            return False
        if e['type'] == 'timed':
            e['value'] = float(e.get('value') or 0.0) + 5.0
        elif e['type'] == 'bodyweight':
            e['reps'] = wc.clamp(int(e.get('reps') or 0) + 1, 1, wc.REPS_MAX)
        else:
            e['value'] = float(e.get('value') or 0.0) + 2.5
        wc.drop_entry_keys(state, e)
    _mutate(ctx, fn)


def _cb_add(ctx: dict, key: str):
    ss = st.session_state
    name = ss.get(key)
    ss[key] = None
    if not name:
        return
    if name == NEW_EXERCISE:
        ss[wc.DIALOG_KEY] = {'kind': 'new_ex'}
        return
    _mutate(ctx, lambda s: s['entries'].append(wc.new_entry(s, name, ctx)))


def _cb_duration(ctx: dict, key: str):
    def fn(state):
        state['duration_touched'] = True
        state['duration_min'] = wc.as_float(st.session_state.get(key))
    _mutate(ctx, fn)


# ── Rendering helpers ────────────────────────────────────────────────────────

def _muscles_html(name: str) -> str:
    split = metrics.muscle_split(name, 1.0)
    top = sorted(((m, v) for m, v in split.items() if v > 0), key=lambda mv: -mv[1])[:3]
    return "".join(ui.muscle_dot(m) for m, _ in top)


def _record_badge(e: dict, rec: dict | None) -> str:
    if not rec or e['type'] not in ('weighted', 'weighted_bw'):
        return ""
    if e['type'] == 'weighted_bw':
        txt = f"Max {ui.fmt_num(rec['max_load'], 2, sign=True)} kg"
    else:
        txt = f"Max {ui.fmt_kg(rec['max_load'])}"
    if rec.get('best_e1rm'):
        txt += f" · e1RM {ui.fmt_kg(rec['best_e1rm'], 1)}"
    return ui.badge(txt, "neutral", "emoji_events")


def _header_html(state: dict, e: dict, i: int, rec: dict | None) -> str:
    extra = ""
    if not e.get('scheduled') and state['kind'] != 'edit' and state['day_id']:
        extra = ui.badge("Extra", "info", "add")
    meta = "".join(p for p in (_muscles_html(e['name']), _record_badge(e, rec), extra) if p)
    meta_div = f'<div class="gt-wk-meta">{meta}</div>' if meta else ""
    return (f'<div class="gt-wk-name"><span class="gt-wk-idx">{i + 1}</span>{_esc(e["name"])}</div>'
            f'{meta_div}')


def _current_row(state: dict, e: dict, ctx: dict) -> dict:
    """The entry as a session row (for metrics.session_e1rm / row_rtv)."""
    row = wc.entry_to_row(e)
    row['exercise'] = e['name']
    row['bodyweight'] = ctx['bw'](state['date'])
    return row


def _live_badge(state: dict, e: dict, ctx: dict, last: dict | None, rec: dict | None) -> str:
    t = e['type']
    if t in ('weighted', 'weighted_bw'):
        row = _current_row(state, e, ctx)
        e1rm = metrics.session_e1rm(row)
        sig = e1rm if e1rm is not None else float(e.get('value') or 0.0)
        if rec:
            best = rec['best_e1rm'] if rec.get('best_e1rm') is not None else rec['max_load']
            if sig > best + 1e-9:
                return ui.badge("Record in vista", "good", "emoji_events")
        lv = wc.as_float(last.get('value')) if last else None
        if lv is not None and float(e.get('value') or 0.0) > lv + 1e-9:
            return ui.badge(f"+{ui.fmt_num(float(e['value']) - lv, 2)} kg vs ultima", "accent",
                            "arrow_upward")
    elif t == 'bodyweight' and last:
        lr = wc.as_int(last.get('reps'))
        if lr is not None and int(e.get('reps') or 0) > lr:
            return ui.badge(f"+{int(e['reps']) - lr} rip. vs ultima", "accent", "arrow_upward")
    elif t == 'timed' and last:
        lv = wc.as_float(last.get('value'))
        if lv is not None and float(e.get('value') or 0.0) > lv + 1e-9:
            return ui.badge(f"+{ui.fmt_num(float(e['value']) - lv, 0)} s vs ultima", "accent",
                            "arrow_upward")
    return ""


def _last_html(e: dict, last: dict | None, live: str) -> str:
    if last:
        txt = ui.format_history_entry(dict(last, type=e['type']))
        if last.get('variant'):
            txt += f" · {last['variant']}"
        body = (f'<span>{ui.icon("history")} Ultima volta · {_esc(ui.fmt_date(last.get("date")))}: '
                f'<b>{_esc(txt)}</b></span>')
    else:
        body = f'<span>{ui.icon("fiber_new")} Prima volta: nessun dato precedente.</span>'
    return f'<div class="gt-wk-last">{body}{live}</div>'


def _num(label: str, key: str, *, kind: str, value, min_value=None, max_value=None,
         step=None, help: str | None = None, on_change=None, args=None):
    """Seeded number input. kind 'int' or 'float' keeps all arguments one type."""
    if kind == 'int':
        v = wc.as_int(value)
        v = wc.clamp(v, min_value, max_value)
        wc.seed(key, v)
        return st.number_input(label, min_value=min_value, max_value=max_value,
                               step=step or 1, key=key, help=help,
                               on_change=on_change, args=args)
    v = wc.as_float(value)
    v = wc.clamp(v, min_value, max_value)
    wc.seed(key, v)
    return st.number_input(label, min_value=min_value, max_value=max_value,
                           step=step or 0.5, format="%g", key=key, help=help,
                           on_change=on_change, args=args)


def _render_card(state: dict, e: dict, i: int, n: int, ctx: dict):
    ss = st.session_state
    gen, uid, t, name = state['gen'], e['uid'], e['type'], e['name']

    def K(f):
        return wc.wkey(state, e, f)

    meta = config.get_exercise_meta(name)
    last = ctx['last_any'].get(name)
    rec = ctx['records'].get(name)

    with ui.card(f"wk{gen}{uid}"):
        with st.container(key=f"wkhead_{gen}_{uid}"):
            c1, c2, c3 = st.columns([6, 2.6, 1.1], vertical_alignment="center", gap="small")
            with c1:
                st.html(_header_html(state, e, i, rec))
            with c2:
                wc.seed(K('skipped'), bool(e.get('skipped')))
                st.toggle("Salta", key=K('skipped'), help="Salta l'esercizio oggi: resta nella scheda.")
            with c3:
                with st.popover("", icon=":material/more_vert:", help="Sposta, sostituisci o rimuovi"):
                    st.button("Sposta su", icon=":material/arrow_upward:", key=K('up'),
                              disabled=i == 0, on_click=_cb_move, args=(ctx, uid, -1),
                              width="stretch")
                    st.button("Sposta giù", icon=":material/arrow_downward:", key=K('down'),
                              disabled=i == n - 1, on_click=_cb_move, args=(ctx, uid, 1),
                              width="stretch")
                    st.button("Sostituisci…", icon=":material/swap_horiz:", key=K('swap'),
                              on_click=_cb_dialog, args=({'kind': 'replace', 'uid': uid},),
                              width="stretch")
                    st.button("Rimuovi", icon=":material/delete:", key=K('rm'),
                              on_click=_cb_remove, args=(ctx, uid), width="stretch")

        if ss.get(K('skipped')):
            st.html('<div class="gt-wk-muted">Saltato: resta nella scheda ma non conta '
                    'nel volume di oggi.</div>')
            return

        variants = list(meta.get('variants') or [])
        if e.get('variant') and e['variant'] not in variants:
            variants.append(e['variant'])
        if variants:
            wc.seed(K('variant'), e.get('variant') or None)
            st.pills("Variante", variants, key=K('variant'), label_visibility="collapsed")

        last_ph = st.empty()
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            if last:
                st.button("Come l'ultima volta", icon=":material/history:", type="tertiary",
                          key=K('qa_last'), on_click=_cb_quick_last, args=(ctx, uid))
            st.button(_bump_label(t), icon=":material/add:", type="tertiary", key=K('qa_bump'),
                      on_click=_cb_bump, args=(ctx, uid))

        # ── sets | reps or seconds | kg ──
        with st.container(key=f"wkrow_{gen}_{uid}_v"):
            c1, c2, c3 = st.columns(3, gap="small")
            with c1:
                _num("Serie", K('sets'), kind='int', value=e.get('sets') or 4,
                     min_value=1, max_value=wc.SETS_MAX)
            with c2:
                if t == 'timed':
                    _num("Secondi", K('value'), kind='float', value=e.get('value') or 0.0,
                         min_value=0.0, step=5.0)
                else:
                    _num("Ripetizioni", K('reps'), kind='int', value=e.get('reps') or 10,
                         min_value=1, max_value=wc.REPS_MAX)
            with c3:
                if t == 'weighted':
                    _num("Kg", K('value'), kind='float', value=e.get('value') or 0.0,
                         min_value=0.0)
                elif t == 'weighted_bw':
                    _num("Kg (±)", K('value'), kind='float', value=e.get('value') or 0.0,
                         help="Zavorra in positivo, assistenza in negativo (es. −10 kg).")
                elif t == 'bodyweight':
                    st.html('<div class="gt-wk-drop">Corpo libero</div>')

        cur = dict(e)
        for f in ('sets', 'reps', 'value'):
            if K(f) in ss:
                cur[f] = wc.coerce(f, ss[K(f)])

        # ── set type + final-set fields ──
        if t != 'timed':
            set_type = e.get('set_type') if e.get('set_type') in wc.SET_TYPES else 'standard'
            with st.container(key=f"wkrow_{gen}_{uid}_s"):
                c1, c2, c3 = st.columns(3, gap="small")
                with c1:
                    wc.seed(K('set_type'), set_type)
                    st.selectbox("Tipo di serie", wc.SET_TYPES, format_func=wc.SET_TYPE_SHORT.get,
                                 key=K('set_type'), help=wc.SET_TYPE_HELP)
                stype = ss.get(K('set_type'), set_type)
                tmp = wc.fill_defaults(dict(cur, set_type=stype))
                kg_min = 0.0 if t == 'weighted' else None
                if stype == 'amrap':
                    with c2:
                        _num("Rip. ultima", K('reps_actual'), kind='int', value=tmp['reps_actual'],
                             min_value=0, max_value=wc.REPS_MAX,
                             help="Ripetizioni fatte nell'ultima serie, a cedimento tecnico.")
                elif stype == 'fixed_plus':
                    with c3:
                        _num("Kg ultima", K('value2'), kind='float', value=tmp['value2'],
                             min_value=kg_min, help="Carico dell'ultima serie, più pesante.")
                elif stype == 'drop_inverse':
                    with c2:
                        _num("Rip. +peso", K('reps_actual'), kind='int', value=tmp['reps_actual'],
                             min_value=0, max_value=wc.REPS_MAX,
                             help="Ripetizioni della serie più pesante, a cedimento.")
                    with c3:
                        _num("Kg +peso", K('value2'), kind='float', value=tmp['value2'],
                             min_value=kg_min)
            if stype == 'drop_inverse':
                with st.container(key=f"wkrow_{gen}_{uid}_d"):
                    c1, c2, c3 = st.columns(3, gap="small")
                    with c1:
                        st.html('<div class="gt-wk-drop">Drop</div>')
                    with c2:
                        _num("Rip. drop", K('reps_drop'), kind='int', value=tmp['reps_drop'],
                             min_value=0, max_value=wc.REPS_MAX)
                    with c3:
                        _num("Kg drop", K('value_drop'), kind='float', value=tmp['value_drop'],
                             min_value=kg_min,
                             help="Registrato ma escluso dall'RTV (serie in affaticamento).")

        for f in wc.FIELDS:
            if K(f) in ss:
                cur[f] = wc.coerce(f, ss[K(f)])
        last_ph.html(_last_html(e, last, _live_badge(state, cur, ctx, last, rec)))

        if not meta.get('muscles'):
            with st.container(horizontal=True, gap="small", vertical_alignment="center"):
                st.html('<span class="gt-wk-muted">Muscoli non definiti: l\'analisi usa una stima.'
                        '</span>')
                if st.button("Cerca su ExRx", icon=":material/travel_explore:", type="tertiary",
                             key=K('exrx')):
                    _exrx_lookup(name)


def _exrx_lookup(name: str):
    """Read the muscle split from the exercise's saved ExRx link, or from a web search."""
    with st.spinner(f"Cerco {name} su ExRx…"):
        url = config.get_exercise_meta(name).get('exrx_url') or llm.search_exrx_url(name)
        muscles = llm.muscles_from_exrx(name, url)[0] if url else None
    if not muscles:
        st.warning("Dati muscolari non trovati su ExRx: incolla il link dell'esercizio in "
                   "Profilo › Esercizi.")
        return
    library.upsert_exercise({'name': name, 'muscles': muscles, 'source': 'exrx',
                             'exrx_url': url or ''})
    st.session_state[wc.TOAST_KEY] = (f"Muscoli aggiornati per {name}.", ":material/check_circle:")
    st.rerun()


def _render_top(state: dict, ctx: dict):
    """Day pills, date and the status line (returned as a placeholder filled last)."""
    ss = st.session_state
    if state['kind'] == 'edit':
        with ui.card("wk_edit_head", variant="hero"):
            st.html(f'<div class="gt-eyebrow">Modifica</div><div class="gt-wk-htitle">'
                    f'Modifica allenamento del {_esc(ui.fmt_date(state["date"], "long"))}</div>'
                    f'<div class="gt-wk-muted">{_esc(wc.day_title(state["day_id"], state["day_name"]))}'
                    f' · le modifiche sostituiscono la sessione salvata, la scheda del giorno '
                    f'non cambia.</div>')
            if st.button("Annulla modifica", icon=":material/close:", key=wc.wkey(state, None, 'cancel')):
                ss.pop(wc.EDIT_KEY, None)
                ss[wc.VIEW_NEXT_KEY] = 'Storico'
                st.rerun()
        k = wc.wkey(state, None, 'date')
        wc.seed(k, wc.to_date(state['date']))
        st.date_input("Data", key=k, format="DD/MM/YYYY")
        if wc.draft_on_disk() is not None:
            ui.callout("Hai anche un allenamento in corso: lo ritrovi quando chiudi la modifica.",
                       tone="info")
        return None

    days = ctx['days']
    labels = {int(d['id']): f"{d['code']} · {d['name']}" for d in ctx['all_days']}
    labels[wc.FREE_DAY_ID] = "Libero"
    options = [int(d['id']) for d in days]
    if int(state['day_id']) not in options and int(state['day_id']) != wc.FREE_DAY_ID:
        options.append(int(state['day_id']))
        labels.setdefault(int(state['day_id']), wc.day_title(state['day_id'], state['day_name']))
    options.append(wc.FREE_DAY_ID)
    k = wc.wkey(state, None, 'day')
    wc.seed(k, int(state['day_id']))
    st.pills("Giorno", options, format_func=lambda i: labels.get(i, wc.day_code(i)),
             required=True, key=k, on_change=_cb_day, args=(ctx, k),
             label_visibility="collapsed")

    day = wc.find_day(ctx['all_days'], state['day_id'])
    bits = []
    if day:
        if day.get('sub'):
            bits.append(day['sub'])
        n_ex = sum(1 for e in day['exercises'] if e.get('type') != 'excluded')
        bits.append(ui.plural(n_ex, 'esercizio', 'esercizi'))
        last_done = ctx['day_last'].get(int(state['day_id']))
        bits.append(f"ultima volta {ui.fmt_relative(last_done)}" if last_done else "mai fatto finora")
    else:
        bits.append("Scegli tu gli esercizi: niente scheda, nessuna modifica alla routine.")
    st.html(f'<div class="gt-wk-muted">{_esc(" · ".join(bits))}</div>')

    c1, c2 = st.columns([1, 2], vertical_alignment="bottom")
    with c1:
        kd = wc.wkey(state, None, 'date')
        wc.seed(kd, wc.to_date(state['date']))
        st.date_input("Data", key=kd, format="DD/MM/YYYY")
    with c2:
        status = st.empty()
    if state['kind'] == 'draft' and state['date'] != wc.today_iso():
        ui.callout(f"Questo allenamento è del {ui.fmt_date(state['date'], 'long')} e non è ancora "
                   "stato salvato: salvalo o scartalo.", tone="warn")
    return status


def _fill_status(ph, state: dict, ctx: dict):
    if ph is None:
        return
    with ph.container():
        with st.container(horizontal=True, gap="small", vertical_alignment="center"):
            if state['kind'] == 'preview':
                st.html(f'<div class="gt-wk-status">{ui.badge("Non ancora iniziato", "neutral", "schedule")}'
                        f'<span class="gt-wk-muted">Il timer parte alla prima modifica.</span></div>')
                st.button("Inizia ora", icon=":material/play_arrow:", type="primary",
                          key=wc.wkey(state, None, 'start'), on_click=_cb_start, args=(ctx,))
            else:
                m = wc.elapsed_minutes(state)
                txt = "In corso" if m is None else f"In corso da {ui.fmt_duration(m)}"
                st.html(f'<div class="gt-wk-status">{ui.badge(txt, "accent", "timer")}</div>')
                st.button("Scarta", icon=":material/delete:", type="tertiary",
                          key=wc.wkey(state, None, 'discard'), on_click=_cb_dialog,
                          args=({'kind': 'discard'},))


def _render_add(state: dict, ctx: dict):
    present = {e['name'] for e in state['entries']}
    names = [r['name'] for r in ctx['lib'].values()
             if r.get('type') != 'excluded' and not r.get('archived') and r['name'] not in present]
    options = names + [NEW_EXERCISE]
    k = wc.wkey(state, None, 'add')
    wc.seed(k, None)
    st.selectbox("Aggiungi esercizio", options, index=None, key=k,
                 format_func=lambda n: "+ Nuovo esercizio…" if n == NEW_EXERCISE else n,
                 placeholder="Aggiungi un esercizio: cerca per nome…",
                 on_change=_cb_add, args=(ctx, k), label_visibility="collapsed")


def _totals_html(state: dict, ctx: dict) -> str:
    bw = ctx['bw'](state['date'])
    n = skipped = 0
    vol = rtv = 0.0
    for e in state['entries']:
        if e.get('hidden') or not e.get('name'):
            continue
        if e.get('skipped'):
            skipped += 1
            continue
        n += 1
        row = _current_row(state, e, ctx)
        vol += metrics.entry_volume_kg(row)
        rtv += metrics.row_rtv(row)
    parts = [ui.plural(n, 'esercizio', 'esercizi')]
    if skipped:
        parts.append(ui.plural(skipped, 'saltato', 'saltati'))
    if vol > 0:
        parts.append(f"volume {ui.fmt_num(vol, 0)} kg")
    if bw:
        parts.append(f"RTV {ui.fmt_num(rtv, 1)}")
    return f'<div class="gt-wk-muted">{_esc(" · ".join(parts))}</div>'


def _render_finish(state: dict, ctx: dict) -> bool:
    ss = st.session_state
    edit = state['kind'] == 'edit'
    with ui.card("wk_finish"):
        ui.section("Salva le modifiche" if edit else "Chiudi l'allenamento",
                   "Note, durata e fatica percepita completano il quadro del carico.",
                   icon="flag")
        st.html(_totals_html(state, ctx))
        kn = wc.wkey(state, None, 'note')
        wc.seed(kn, state.get('note') or '')
        st.text_area("Note", key=kn, height=90,
                     placeholder="Come ti sei sentito, variazioni, dolori…")

        c1, c2 = st.columns(2, gap="medium")
        with c1:
            kdur = wc.wkey(state, None, 'duration')
            if state.get('duration_touched'):
                d = state.get('duration_min')
                wc.seed(kdur, None if d is None else wc.clamp(int(round(d)), 1, 600))
            else:
                ss[kdur] = wc.auto_duration(state)
            st.number_input("Durata (min)", min_value=1, max_value=600, step=5, key=kdur,
                            on_change=_cb_duration, args=(ctx, kdur),
                            placeholder="—",
                            help="Calcolata dall'inizio dell'allenamento: correggila se serve. Se registri tutto a fine seduta resta vuota: inseriscila tu, serve per il carico (sRPE).")
        with c2:
            kr = wc.wkey(state, None, 'rpe')
            wc.seed(kr, int(state.get('rpe') or 0))
            st.select_slider("Fatica percepita (RPE)", options=list(range(0, 11)),
                             format_func=lambda v: "—" if v == 0 else str(v), key=kr,
                             help="Quanto è stato duro l'allenamento nel complesso, da 1 (riposo) "
                                  "a 10 (massimale). Con durata e RPE calcoliamo il carico (sRPE).")
            v = int(ss.get(kr) or 0)
            st.html(f'<div class="gt-wk-muted">'
                    f'{_esc(f"{v} · {wc.RPE_ANCHORS[v]}" if v else "Non indicata: 1 riposo … 10 massimale")}'
                    f'</div>')

        if not edit and int(state['day_id']) != wc.FREE_DAY_ID:
            day = wc.find_day(ctx['all_days'], state['day_id'])
            changes = wc.routine_changes(day, wc.submitted_structure(state, day))
            if changes:
                ks = wc.wkey(state, None, 'sync')
                wc.seed(ks, bool(state.get('sync_routine', True)))
                st.toggle("Aggiorna la scheda del giorno", key=ks,
                          help="Applica alla scheda del giorno le modifiche di oggi, così la "
                               "prossima volta le ritrovi già pronte.")
                items = "".join(f"<li>{_esc(c[:1].upper() + c[1:])}</li>" for c in changes)
                st.html(f'<ul class="gt-wk-changes">{items}</ul>')

        return st.button("Salva modifiche" if edit else "Salva allenamento", type="primary",
                         icon=":material/check:", key=wc.wkey(state, None, 'save'), width="stretch")


# ── Save ─────────────────────────────────────────────────────────────────────

def _save(state: dict, ctx: dict):
    ss = st.session_state
    named = [e for e in state['entries'] if e.get('name')]
    if not any(not e.get('hidden') and not e.get('skipped') for e in named):
        st.error("Non c'è niente da salvare: registra almeno un esercizio non saltato.")
        return
    rows = [wc.entry_to_row(e) for e in named]
    duration = wc.as_float(ss.get(wc.wkey(state, None, 'duration')))
    rpe = state.get('rpe') or None
    note = (state.get('note') or '').strip()
    day_name = state.get('day_name') or (wc.FREE_DAY_NAME if not state['day_id'] else '')

    if state['kind'] == 'edit':
        dm.update_session(int(state['edit_session_id']), state['date'], int(state['day_id']),
                          day_name, rows, note, duration, rpe)
        ss.pop(wc.EDIT_KEY, None)
        ss[wc.VIEW_NEXT_KEY] = 'Storico'
        ss[wc.TOAST_KEY] = ("Allenamento aggiornato.", ":material/check_circle:")
        st.rerun()

    sid = wc.unique_session_id(dm.load_sessions())
    dm.save_session(sid, state['date'], int(state['day_id']), day_name, rows, note, duration, rpe)
    routine_msg = None
    if int(state['day_id']) != wc.FREE_DAY_ID and state.get('sync_routine', True) \
            and wc.find_day(ctx['all_days'], state['day_id']):
        try:
            day = wc.find_day(ctx['all_days'], state['day_id'])
            phrases = library.sync_routine(int(state['day_id']), wc.submitted_structure(state, day))
        except Exception as exc:                 # never lose the saved session over this
            phrases, routine_msg = [], f"Scheda non aggiornata: {exc}"
        if phrases:
            routine_msg = "Routine aggiornata: " + "; ".join(phrases) + "."
    dm.clear_draft()
    ss.pop(wc.PREVIEW_KEY, None)
    prs = []
    try:
        prs = metrics.new_prs_for_session(metrics.enrich_with_bodyweight(dm.load_sessions()), sid)
    except Exception:
        prs = []
    ss.pop(wc.DIALOG_KEY, None)
    ss[wc.SUMMARY_KEY] = {'sid': sid, 'routine': routine_msg, 'prs': prs, 'celebrated': False}
    st.rerun()


# ── Dialogs ──────────────────────────────────────────────────────────────────

def _dialog_buttons():
    return st.container(horizontal=True, gap="small")


@st.dialog("Rimuovere l'esercizio?", on_dismiss=_clear_dialog)
def _remove_dialog(ctx: dict, uid: str):
    state = wc.load_state(ctx)
    e = wc.find_entry(state, uid)
    if e is None:
        _clear_dialog()
        st.rerun()
    if state['kind'] == 'edit':
        body = (f"{e['name']} verrà tolto da questo allenamento salvato quando salvi le modifiche.")
    else:
        body = (f"{e['name']} fa parte della scheda di {wc.day_code(state['day_id'])}. Lo togli da "
                "questo allenamento; se salvi con «Aggiorna la scheda» attivo, sparisce anche "
                "dalla scheda del giorno.")
    st.html(f'<div class="gt-wk-muted">{_esc(body)}</div>')
    with _dialog_buttons():
        if st.button("Rimuovi", type="primary", icon=":material/delete:", key="wk_dlg_rm_ok"):
            def fn(s):
                s['entries'] = [x for x in s['entries'] if x['uid'] != uid]
            _mutate(ctx, fn)
            _clear_dialog()
            st.rerun()
        if st.button("Annulla", key="wk_dlg_rm_no"):
            _clear_dialog()
            st.rerun()


@st.dialog("Sostituisci esercizio", on_dismiss=_clear_dialog)
def _replace_dialog(ctx: dict, uid: str):
    state = wc.load_state(ctx)
    e = wc.find_entry(state, uid)
    if e is None:
        _clear_dialog()
        st.rerun()
    present = {x['name'] for x in state['entries']}
    names = [r['name'] for r in ctx['lib'].values()
             if r.get('type') != 'excluded' and not r.get('archived') and r['name'] not in present]
    st.html(f'<div class="gt-wk-muted">Al posto di <b>{_esc(e["name"])}</b> (macchina occupata? '
            'nessun problema). I valori partono dall\'ultima volta che hai fatto il nuovo esercizio.'
            '</div>')
    choice = st.selectbox("Nuovo esercizio", names, index=None, key="wk_dlg_rep_sel",
                          placeholder="Cerca per nome…")
    with _dialog_buttons():
        if st.button("Sostituisci", type="primary", icon=":material/swap_horiz:",
                     key="wk_dlg_rep_ok", disabled=not choice):
            def fn(s):
                i = next((k for k, x in enumerate(s['entries']) if x['uid'] == uid), None)
                if i is None:
                    return False
                s['entries'][i] = wc.new_entry(s, choice, ctx)
            _mutate(ctx, fn)
            _clear_dialog()
            st.rerun()
        if st.button("Annulla", key="wk_dlg_rep_no"):
            _clear_dialog()
            st.rerun()


@st.dialog("Cambiare giorno?", on_dismiss=_clear_dialog)
def _switch_dialog(ctx: dict, day_id: int):
    state = wc.load_state(ctx)
    new_day = wc.find_day(ctx['all_days'], day_id) if day_id else None
    new_title = wc.day_title(day_id, new_day['name'] if new_day else wc.FREE_DAY_NAME)
    cur_title = wc.day_title(state['day_id'], state['day_name'])
    m = wc.elapsed_minutes(state)
    since = f", iniziato {ui.fmt_duration(m)} fa" if m is not None else ""
    st.html(f'<div class="gt-wk-muted">Hai un allenamento in corso ({_esc(cur_title)}{_esc(since)}) '
            f'con valori già inseriti. Passando a {_esc(new_title)} la bozza viene scartata.</div>')
    with _dialog_buttons():
        if st.button(f"Scarta e passa a {wc.day_code(day_id)}", type="primary",
                     icon=":material/swap_horiz:", key="wk_dlg_sw_ok"):
            wc.discard_current(state)
            wc.store_state(wc.build_day_state(new_day, ctx, kind='draft', started_at=wc.now_iso()))
            _clear_dialog()
            st.rerun()
        if st.button(f"Continua {wc.day_code(state['day_id'])}", key="wk_dlg_sw_no"):
            _clear_dialog()
            st.rerun()


@st.dialog("Scartare l'allenamento?", on_dismiss=_clear_dialog)
def _discard_dialog(ctx: dict):
    state = wc.load_state(ctx)
    st.html(f'<div class="gt-wk-muted">Perdi i valori inseriti per '
            f'{_esc(wc.day_title(state["day_id"], state["day_name"]))}. Gli allenamenti già salvati '
            'restano dove sono.</div>')
    with _dialog_buttons():
        if st.button("Scarta", type="primary", icon=":material/delete:", key="wk_dlg_dc_ok"):
            wc.discard_current(state)
            _clear_dialog()
            st.session_state[wc.TOAST_KEY] = ("Bozza scartata.", ":material/delete:")
            st.rerun()
        if st.button("Annulla", key="wk_dlg_dc_no"):
            _clear_dialog()
            st.rerun()


@st.dialog("Nuovo esercizio", on_dismiss=_clear_dialog)
def _new_ex_dialog(ctx: dict):
    ss = st.session_state
    name = st.text_input("Nome", key="wk_nx_name", placeholder="Es. Panca inclinata bilanciere")
    types = [t for t in library.EXERCISE_TYPES if t != 'excluded']
    ex_type = st.selectbox("Tipo", types, format_func=library.TYPE_LABELS_IT.get, key="wk_nx_type")
    load = None
    if ex_type in ('weighted', 'weighted_bw'):
        load = st.number_input("Carico di partenza (kg)", value=0.0, step=0.5, format="%g",
                               key="wk_nx_load",
                               help="Con zavorra/assistenza: negativo = assistito.")
    elif ex_type == 'timed':
        load = st.number_input("Durata di partenza (s)", value=60.0, min_value=0.0, step=5.0,
                               format="%g", key="wk_nx_load")

    if st.button("Suggerisci i muscoli con AI", icon=":material/auto_awesome:", key="wk_nx_ai_btn",
                 disabled=not (name or '').strip()):
        with st.spinner("Il coach sta studiando l'esercizio…"):
            weights = llm.suggest_muscles(name.strip(), ex_type)
        if weights:
            ss['wk_nx_ai'] = weights
            ss['wk_nx_muscles'] = [k for k in library.MUSCLE_KEYS if k in weights]
        else:
            st.warning("Nessun suggerimento disponibile: scegli i muscoli a mano.")
    selected = st.multiselect("Muscoli coinvolti", library.MUSCLE_KEYS,
                              format_func=library.MUSCLE_KEY_LABELS.get, key="wk_nx_muscles",
                              help="Senza suggerimento AI il lavoro viene diviso in parti uguali.")
    ai = ss.get('wk_nx_ai')
    use_ai = bool(ai) and set(ai) == set(selected)
    if use_ai:
        txt = " · ".join(f"{library.MUSCLE_KEY_LABELS[k]} {ui.fmt_pct(v)}"
                         for k, v in sorted(ai.items(), key=lambda kv: -kv[1]))
        st.html(f'<div class="gt-wk-muted">Ripartizione suggerita: {_esc(txt)}</div>')

    with _dialog_buttons():
        create = st.button("Crea e aggiungi", type="primary", icon=":material/add:", key="wk_nx_ok")
        cancel = st.button("Annulla", key="wk_nx_no")
    if cancel:
        _clear_dialog()
        st.rerun()
    if not create:
        return
    n = (name or '').strip()
    if not n:
        st.error("Dai un nome all'esercizio.")
        return
    known = {r['name'].casefold() for r in library.all_exercises(include_archived=True)}
    if n.casefold() in known:
        st.error(f"Esiste già un esercizio chiamato «{n}»: cercalo in «Aggiungi esercizio».")
        return
    if use_ai:
        muscles = {k: float(v) for k, v in ai.items()}
    else:
        muscles = {k: round(1.0 / len(selected), 3) for k in selected} if selected else {}
    rec = {'name': n, 'type': ex_type, 'muscles': muscles,
           'set_type': 'none' if ex_type == 'timed' else 'standard',
           'source': 'ai' if use_ai else 'manual'}
    if load is not None and ex_type != 'bodyweight':
        rec['default'] = float(load)
    library.upsert_exercise(rec)
    _mutate(ctx, lambda s: s['entries'].append(wc.new_entry(s, n, ctx)))
    _clear_dialog()
    ss[wc.TOAST_KEY] = (f"{n} aggiunto alla libreria e all'allenamento.", ":material/add_circle:")
    st.rerun()


def _render_dialogs(ctx: dict):
    ss = st.session_state
    d = ss.get(wc.DIALOG_KEY)
    if not d or ss.get(wc.SUMMARY_KEY):
        return
    kind = d.get('kind')
    if kind == 'remove':
        _remove_dialog(ctx, d.get('uid'))
    elif kind == 'replace':
        _replace_dialog(ctx, d.get('uid'))
    elif kind == 'switch':
        _switch_dialog(ctx, int(d.get('day_id') or 0))
    elif kind == 'discard':
        _discard_dialog(ctx)
    elif kind == 'new_ex':
        _new_ex_dialog(ctx)
    else:
        ss.pop(wc.DIALOG_KEY, None)


# ── Post-save summary ────────────────────────────────────────────────────────

def _clear_summary():
    st.session_state.pop(wc.SUMMARY_KEY, None)


def celebrate_if_needed(info: dict):
    """Balloons + toast once for the PRs of a just-saved session."""
    prs = info.get('prs') or []
    if prs and not info.get('celebrated'):
        info['celebrated'] = True
        if len(prs) == 1:
            ui.celebrate(f"Nuovo record su {prs[0]['exercise']}!")
        else:
            ui.celebrate(f"{len(prs)} nuovi record oggi!")


@st.dialog("Allenamento salvato", width="large", icon=":material/check_circle:",
           on_dismiss=_clear_summary)
def summary_dialog(info: dict):
    ss = st.session_state
    sid = int(info['sid'])
    df = dm.load_sessions()
    sids = pd.to_numeric(df['session_id'], errors='coerce') if not df.empty else None
    if df.empty or not (sids == sid).any():
        st.html('<div class="gt-wk-muted">Allenamento salvato.</div>')
        if st.button("Chiudi", type="primary", key="wk_sum_close0"):
            _clear_summary()
            st.rerun()
        return
    dfe = metrics.enrich_with_bodyweight(df)
    cur = dfe[sids == sid]
    first = cur.iloc[0]
    day_id = wc.as_int(first['day_id']) or 0
    prev_sid = None
    if day_id:
        same = dfe[(pd.to_numeric(dfe['day_id'], errors='coerce') == day_id) & (sids != sid)]
        same = same[(same['date'] < first['date'])
                    | ((same['date'] == first['date']) & (pd.to_numeric(same['session_id']) < sid))]
        if not same.empty:
            prev_sid = int(same.sort_values(['date', 'session_id'])['session_id'].iloc[-1])
    keep = [sid] + ([prev_sid] if prev_sid else [])
    tab = metrics.session_table(dfe[sids.isin(keep)])
    row = tab[tab['session_id'].astype('int64') == sid].iloc[0]
    prow = tab[tab['session_id'].astype('int64') == prev_sid].iloc[0] if prev_sid else None

    title = wc.day_title(day_id, first['day_name'])
    prs = info.get('prs') or []
    if prs:
        lines = []
        for p in prs:
            what = "e1RM" if p['kind'] == 'e1rm' else "carico"
            lines.append(f'<div>{ui.icon("emoji_events")} <b>{_esc(p["exercise"])}</b>: {what} '
                         f'{_esc(ui.fmt_kg(p["value"], 1))} '
                         f'<span class="gt-wk-muted">(prima {_esc(ui.fmt_kg(p["previous"], 1))})</span></div>')
        head = "Nuovo record!" if len(prs) == 1 else f"{len(prs)} nuovi record!"
        st.html(f'<div class="gt-wk-htitle">{_esc(head)}</div><div class="gt-wk-prs">{"".join(lines)}</div>')
    else:
        st.html(f'<div class="gt-wk-htitle">Fatto: {_esc(title)} è nel registro.</div>'
                f'<div class="gt-wk-muted">Ogni sessione registrata rende l\'analisi più precisa. '
                f'Alla prossima!</div>')

    def delta(key, dec):
        if prow is None:
            return None, "neutral"
        d = float(row[key]) - float(prow[key])
        if abs(d) < 10 ** -dec / 2:
            return "=", "neutral"
        return ui.fmt_num(d, dec, sign=True), ("good" if d > 0 else "neutral")

    d_rtv, t_rtv = delta('rtv', 1)
    d_vol, t_vol = delta('volume_kg', 0)
    tiles = [
        {'label': 'Durata', 'value': ui.fmt_duration(row['duration_min']), 'icon': 'timer',
         'sub': f"RPE {int(row['rpe'])}" if not wc.missing(row['rpe']) else None},
        {'label': 'RTV', 'value': float(row['rtv']), 'dec': 1, 'icon': 'monitoring',
         'delta': d_rtv, 'delta_tone': t_rtv},
        {'label': 'Volume', 'value': float(row['volume_kg']), 'dec': 0, 'unit': 'kg',
         'icon': 'fitness_center', 'delta': d_vol, 'delta_tone': t_vol},
        {'label': 'Esercizi', 'value': int(row['n_exercises']), 'dec': 0, 'icon': 'list',
         'sub': ui.plural(int(row['n_skipped']), 'saltato', 'saltati') if row['n_skipped'] else None},
    ]
    ui.stat_tiles(tiles)
    if prow is not None:
        st.html(f'<div class="gt-wk-muted">Confronto con {_esc(title)} del '
                f'{_esc(ui.fmt_date(prow["date"]))}.</div>')

    split = metrics.session_muscle_split(cur)
    bars = sorted(((m, v) for m, v in split.items() if v > 0), key=lambda mv: -mv[1])
    if bars:
        ui.section("Muscoli allenati", "RTV della sessione per gruppo muscolare.", icon="accessibility_new")
        top = bars[0][1]
        ui.bar_list([{'label': m, 'value': v, 'max': top, 'color': ui.muscle_color(m),
                      'dot': ui.muscle_color(m), 'right_text': ui.fmt_num(v, 2)} for m, v in bars])
    if wc.missing(first.get('bodyweight')):
        ui.callout("Registra il peso corporeo nel Profilo: senza, l'RTV degli esercizi con "
                   "sovraccarico resta a zero.", tone="info", icon="monitor_weight")

    if info.get('routine'):
        ui.callout(info['routine'], tone="info", icon="sync")

    with _dialog_buttons():
        if st.button("Chiudi", type="primary", key="wk_sum_close"):
            _clear_summary()
            st.rerun()
        if st.button("Vai allo storico", icon=":material/history:", key="wk_sum_hist"):
            _clear_summary()
            ss[wc.VIEW_NEXT_KEY] = 'Storico'
            st.rerun()


# ── The fragment ─────────────────────────────────────────────────────────────

@st.fragment
def logger_fragment(ctx: dict):
    state = wc.load_state(ctx)
    before = wc.signature(state)
    status_ph = _render_top(state, ctx)

    visible = [e for e in state['entries'] if not e.get('hidden')]
    if not visible:
        ui.empty_state("Nessun esercizio",
                       "Aggiungi gli esercizi che fai oggi dal menu qui sotto: i valori partono "
                       "dall'ultima volta che li hai registrati.", icon="add_circle")
    for i, e in enumerate(visible):
        _render_card(state, e, i, len(visible), ctx)
    _render_add(state, ctx)

    wc.sync_from_widgets(state)
    save_clicked = _render_finish(state, ctx)
    wc.sync_from_widgets(state)
    if wc.signature(state) != before:
        state['dirty'] = True
        wc.store_state(state)
    _fill_status(status_ph, state, ctx)

    if save_clicked:
        _save(state, ctx)
    _render_dialogs(ctx)


def render(ctx: dict):
    logger_fragment(ctx)
