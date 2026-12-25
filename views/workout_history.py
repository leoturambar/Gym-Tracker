"""
Storico — session history of the Allenamento page: filters (day, exercise,
period), paginated session cards with badges, full detail, edit and delete.
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import data_manager as dm
import metrics
import ui
from views import workout_common as wc

PAGE_SIZE = 15
DEL_KEY = "wk_h_del"
LIMIT_KEY = "wk_h_limit"
SIG_KEY = "wk_h_sig"
PERIODS = {
    'all': ("Sempre", None),
    '30':  ("Ultimi 30 giorni", 30),
    '91':  ("Ultimi 3 mesi", 91),
    '365': ("Ultimi 12 mesi", 365),
}


def _esc(v) -> str:
    return html.escape("" if v is None else str(v))


def build_ctx() -> dict:
    """Sessions, per-session numbers and PR flags, computed once per full run."""
    df = dm.load_sessions()
    if df.empty:
        return {'empty': True}
    dfe = metrics.enrich_with_bodyweight(df)
    table = metrics.session_table(dfe)
    table['session_id'] = table['session_id'].astype('int64')
    table = table.sort_values(['date', 'session_id'], ascending=False).reset_index(drop=True)
    flags = metrics.pr_flags(dfe)
    prs = {(int(s), e) for (s, e), v in flags.items() if bool(v)} if len(flags) else set()
    d = df.assign(_sid=pd.to_numeric(df['session_id'], errors='coerce').astype('int64'))
    rows = {int(sid): g for sid, g in d.groupby('_sid', sort=False)}
    logged = d[~d['skipped'].astype(bool)]
    ex_sessions: dict = {}
    for ex, g in logged.groupby('exercise'):
        ex_sessions[str(ex)] = set(int(s) for s in g['_sid'])
    day_names = {}
    for _, r in table.iloc[::-1].iterrows():
        did = wc.as_int(r['day_id']) or 0
        day_names[did] = '' if wc.missing(r['day_name']) else str(r['day_name'])
    return {'empty': False, 'table': table, 'prs': prs, 'rows': rows,
            'ex_sessions': ex_sessions, 'day_names': day_names}


def _cb_more():
    st.session_state[LIMIT_KEY] = int(st.session_state.get(LIMIT_KEY, PAGE_SIZE)) + PAGE_SIZE


def _cb_set(key: str, value):
    st.session_state[key] = value


def _clear_del():
    st.session_state.pop(DEL_KEY, None)


def _badges_html(r) -> str:
    out = []
    if not wc.missing(r['duration_min']):
        out.append(ui.badge(ui.fmt_duration(r['duration_min']), "neutral", "timer"))
    if not wc.missing(r['rpe']):
        out.append(ui.badge(f"RPE {int(r['rpe'])}", "neutral", "speed"))
    out.append(ui.badge(ui.plural(int(r['n_exercises']), 'esercizio', 'esercizi'), "neutral",
                        "fitness_center"))
    if float(r['rtv'] or 0) > 0:
        out.append(ui.badge(f"RTV {ui.fmt_num(r['rtv'], 1)}", "neutral", "monitoring"))
    if float(r['volume_kg'] or 0) > 0:
        out.append(ui.badge(f"{ui.fmt_num(r['volume_kg'], 0)} kg", "neutral", "scale"))
    n_prs = int(r['n_prs'] or 0)
    if n_prs:
        out.append(ui.badge(ui.plural(n_prs, 'record', 'record'), "good", "emoji_events"))
    return f'<div class="gt-chips">{"".join(out)}</div>'


def _detail_html(h: dict, sid: int, note: str) -> str:
    g = h['rows'].get(sid)
    lines = []
    if g is not None:
        for _, row in g.iterrows():
            if row['type'] == 'excluded':
                continue
            name = _esc(row['exercise'])
            if bool(row['skipped']):
                lines.append(f'<div class="gt-wk-line is-skipped"><span class="gt-wk-ex">{name}</span>'
                             f'<span class="gt-wk-det">saltato</span></div>')
                continue
            txt = ui.format_history_entry(row)
            if not wc.missing(row.get('variant')):
                txt += f" · {row['variant']}"
            pr = (f'<span class="gt-wk-pr">{ui.icon("emoji_events")}Record</span>'
                  if (sid, row['exercise']) in h['prs'] else "")
            lines.append(f'<div class="gt-wk-line"><span class="gt-wk-ex">{name}</span>'
                         f'<span class="gt-wk-det">{_esc(txt)}</span>{pr}</div>')
    if not lines:
        lines.append('<div class="gt-wk-muted">Nessun esercizio registrato.</div>')
    note_html = (f'<div class="gt-wk-note">{ui.icon("sticky_note_2")}<span>{_esc(note)}</span></div>'
                 if note else "")
    return f'<div class="gt-wk-lines">{"".join(lines)}</div>{note_html}'


def _session_card(h: dict, r):
    ss = st.session_state
    sid = int(r['session_id'])
    title = wc.day_title(r['day_id'], r['day_name'])
    note = '' if wc.missing(r['note']) else str(r['note']).strip()
    with ui.card(f"wkh_{sid}"):
        st.html(f'<div class="gt-wk-hdate">{_esc(ui.fmt_date(r["date"], "weekday"))} · '
                f'{_esc(ui.fmt_relative(r["date"]))}</div>'
                f'<div class="gt-wk-htitle">{_esc(title)}</div>{_badges_html(r)}')
        n_rows = int(r['n_exercises']) + int(r['n_skipped'])
        with st.expander(f"Dettagli · {ui.plural(n_rows, 'esercizio', 'esercizi')}"
                         + (" · nota" if note else "")):
            st.html(_detail_html(h, sid, note))
        with st.container(horizontal=True, gap="small"):
            if st.button("Modifica", icon=":material/edit:", key=f"wk_h_edit_{sid}"):
                state = wc.build_edit_state(sid)
                if state is None:
                    st.error("Allenamento non trovato: forse è stato eliminato.")
                else:
                    ss[wc.EDIT_KEY] = state
                    ss[wc.VIEW_NEXT_KEY] = 'Registra'
                    st.rerun()
            st.button("Elimina", icon=":material/delete:", type="tertiary", key=f"wk_h_del_{sid}",
                      on_click=_cb_set, args=(DEL_KEY, sid))


@st.dialog("Eliminare l'allenamento?", on_dismiss=_clear_del)
def _delete_dialog(h: dict, sid: int):
    ss = st.session_state
    t = h['table']
    hit = t[t['session_id'] == int(sid)]
    if hit.empty:
        _clear_del()
        st.rerun()
    r = hit.iloc[0]
    st.html(f'<div class="gt-wk-muted">{_esc(wc.day_title(r["day_id"], r["day_name"]))} del '
            f'{_esc(ui.fmt_date(r["date"], "long"))}, '
            f'{_esc(ui.plural(int(r["n_exercises"]), "esercizio", "esercizi"))}. '
            f'L\'operazione non si può annullare.</div>')
    with st.container(horizontal=True, gap="small"):
        if st.button("Elimina", type="primary", icon=":material/delete:", key="wk_h_del_ok"):
            dm.delete_session(int(sid))
            edit = ss.get(wc.EDIT_KEY)
            if edit and int(edit.get('edit_session_id') or 0) == int(sid):
                ss.pop(wc.EDIT_KEY, None)
            _clear_del()
            ss[wc.TOAST_KEY] = ("Allenamento eliminato.", ":material/delete:")
            st.rerun()
        if st.button("Annulla", key="wk_h_del_no"):
            _clear_del()
            st.rerun()


@st.fragment
def history_fragment(h: dict):
    ss = st.session_state
    if h.get('empty'):
        ui.empty_state("Nessun allenamento registrato",
                       "Registra la tua prima sessione: la ritrovi qui subito dopo il salvataggio, "
                       "con volume, RTV e record.", icon="history")
        with st.container(horizontal_alignment="center"):
            if st.button("Registra un allenamento", icon=":material/edit_note:", type="primary",
                         key="wk_h_go"):
                ss[wc.VIEW_NEXT_KEY] = 'Registra'
                st.rerun()
        return

    t = h['table']
    day_ids = sorted({wc.as_int(x) or 0 for x in t['day_id']}, key=lambda d: (d == 0, d))
    c1, c2, c3 = st.columns(3, gap="small")
    with c1:
        day = st.selectbox("Giorno", ['all'] + day_ids, key="wk_h_day",
                           format_func=lambda d: "Tutti i giorni" if d == 'all'
                           else wc.day_title(d, h['day_names'].get(d, '')))
    with c2:
        ex = st.selectbox("Esercizio", sorted(h['ex_sessions'], key=str.casefold), index=None,
                          key="wk_h_ex", placeholder="Tutti gli esercizi")
    with c3:
        period = st.selectbox("Periodo", list(PERIODS), key="wk_h_period",
                              format_func=lambda p: PERIODS[p][0])

    f = t
    if day != 'all':
        f = f[f['day_id'].map(lambda v: (wc.as_int(v) or 0) == day)]
    if ex:
        f = f[f['session_id'].isin(h['ex_sessions'].get(ex, set()))]
    days_back = PERIODS[period][1]
    if days_back:
        cutoff = (pd.Timestamp.today().normalize() - pd.Timedelta(days=days_back - 1)).strftime('%Y-%m-%d')
        f = f[f['date'] >= cutoff]

    sig = (day, ex, period)
    if ss.get(SIG_KEY) != sig:
        ss[SIG_KEY] = sig
        ss[LIMIT_KEY] = PAGE_SIZE
    limit = int(ss.get(LIMIT_KEY, PAGE_SIZE))

    if f.empty:
        ui.empty_state("Nessun allenamento con questi filtri",
                       "Prova ad allargare il periodo o a scegliere un altro giorno.",
                       icon="filter_alt_off")
    else:
        minutes = f['duration_min'].sum(min_count=1)
        parts = [ui.plural(len(f), 'allenamento', 'allenamenti')]
        if not wc.missing(minutes):
            parts.append(f"{ui.fmt_duration(minutes)} registrati")
        n_prs = int(f['n_prs'].sum())
        if n_prs:
            parts.append(ui.plural(n_prs, 'record', 'record'))
        st.html(f'<div class="gt-wk-muted">{_esc(" · ".join(parts))}</div>')
        for _, r in f.head(limit).iterrows():
            _session_card(h, r)
        if len(f) > limit:
            st.button(f"Mostra altri ({min(limit, len(f))} di {len(f)})",
                      icon=":material/expand_more:", key="wk_h_more", on_click=_cb_more,
                      width="stretch")

    sid = ss.get(DEL_KEY)
    if sid is not None and not ss.get(wc.SUMMARY_KEY):
        _delete_dialog(h, int(sid))


def render(h: dict):
    history_fragment(h)
