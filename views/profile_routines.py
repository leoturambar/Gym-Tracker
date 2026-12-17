"""
Profilo > Schede tab: routine editor built on library.* (day picker, rename,
hide/show, custom days, ordered exercise list with up/down/remove, add exercise).
"""
from __future__ import annotations

import html

import pandas as pd
import streamlit as st

import data_manager as dm
import library
import ui
from views.profile_common import (TYPE_SHORT_IT, close_dialog, data_changed, day_label, done,
                                  flash, ns_for, open_dialog)

_esc = html.escape

_SET_SHORT_IT = {
    'amrap':        'ultima a cedimento',
    'drop_inverse': 'drop inverso',
    'fixed_plus':   'ultima più pesante',
}


# ── Callbacks (run before the rerun, so the new order shows immediately) ─────

def _names(day_id) -> list[str]:
    day = library.get_day(day_id)
    return [e['name'] for e in day['exercises']] if day else []


def _move(day_id: int, name: str, delta: int) -> None:
    names = _names(day_id)
    if name not in names:
        return
    i = names.index(name)
    j = i + delta
    if 0 <= j < len(names):
        names[i], names[j] = names[j], names[i]
        library.set_day_exercises(day_id, names)
        data_changed()


def _remove(day_id: int, name: str, code: str) -> None:
    names = _names(day_id)
    if name in names:
        library.set_day_exercises(day_id, [n for n in names if n != name])
        data_changed()
        flash(f"«{name}» tolto da {code}. Resta nella libreria: puoi riaggiungerlo quando vuoi.",
              ":material/playlist_remove:")


def _toggle_visible(day_id: int, key: str) -> None:
    visible = bool(st.session_state.get(key, True))
    if not visible:
        shown = [d for d in library.get_effective_days() if d['id'] != day_id]
        if not shown:
            st.session_state[key] = True
            flash("Serve almeno un giorno visibile: mostrane un altro prima di nascondere questo.",
                  ":material/warning:")
            return
    library.update_day(day_id, hidden=not visible)
    data_changed()
    flash("Giorno visibile in Allenamento e Oggi." if visible
          else "Giorno nascosto: non compare più tra i giorni da allenare.",
          ":material/visibility:" if visible else ":material/visibility_off:")


# ── Dialogs ───────────────────────────────────────────────────────────────────

@st.dialog("Nuovo giorno", on_dismiss=close_dialog)
def day_new_dialog() -> None:
    st.caption("Un giorno personalizzato parte vuoto: poi aggiungi gli esercizi dalla libreria.")
    with st.form("pf_daynew_form", border=False):
        name = st.text_input("Nome", max_chars=40, placeholder="Es. Full body",
                             key="pf_daynew_name")
        sub = st.text_input("Descrizione (facoltativa)", max_chars=60,
                            placeholder="Es. Circuito leggero del venerdì", key="pf_daynew_sub")
        sub_ok = st.form_submit_button("Crea giorno", type="primary", icon=":material/add:")
    if sub_ok:
        new_id = library.add_custom_day((name or "").strip(), (sub or "").strip())
        st.session_state["pf_day_select"] = new_id
        day = library.get_day(new_id)
        done(f"Creato {day_label(day) if day else 'il nuovo giorno'}.")


@st.dialog("Eliminare il giorno?", on_dismiss=close_dialog)
def day_delete_dialog(day_id: int) -> None:
    day = library.get_day(day_id)
    if day is None:
        st.info("Questo giorno non esiste più.")
        if st.button("Chiudi", key="pf_daydel_close"):
            close_dialog()
            st.rerun()
        return
    st.markdown(f"**{day_label(day)}** e la sua lista di esercizi verranno eliminati.")
    st.caption("Gli esercizi restano nella libreria e le sessioni già registrate restano "
               "nello storico. L'operazione non si può annullare.")
    with st.container(horizontal=True, horizontal_alignment="right"):
        if st.button("Annulla", key="pf_daydel_cancel"):
            close_dialog()
            st.rerun()
        if st.button("Elimina giorno", type="primary", icon=":material/delete:",
                     key="pf_daydel_ok"):
            try:
                ok = library.delete_custom_day(day_id)
            except ValueError as e:
                st.error(str(e))
                return
            st.session_state.pop("pf_day_select", None)
            done(f"{day['code']} eliminato." if ok else "Il giorno era già stato eliminato.",
                 ":material/delete:")


# ── Rendering ─────────────────────────────────────────────────────────────────

def _last_done(day_id: int, sessions: pd.DataFrame) -> str | None:
    if sessions.empty:
        return None
    ids = pd.to_numeric(sessions['day_id'], errors='coerce')
    d = sessions.loc[ids == int(day_id), 'date']
    return None if d.empty else str(d.max())


def _exercise_meta(e: dict) -> str:
    parts = [TYPE_SHORT_IT.get(e['type'], e['type'])]
    if e['type'] == 'timed':
        default = e.get('default')
        parts.append(f"{e['sets']} × {ui.fmt_num(default, 0)} s" if default else f"{e['sets']} serie")
    elif e['type'] != 'excluded':
        parts.append(f"{e['sets']}×{e['reps']}")
        st_label = _SET_SHORT_IT.get(e.get('set_type'))
        if st_label:
            parts.append(st_label)
        default = e.get('default')
        if default not in (None, '') and e['type'] in ('weighted', 'weighted_bw'):
            parts.append(f"{ui.fmt_num(default, 2)} kg")
    text = _esc(" · ".join(parts))
    dots = "".join(ui.muscle_dot(m) for m in e.get('muscle_groups') or [])
    return f"{text}&nbsp;&nbsp;{dots}" if dots else text


def row_key(day_id: int, name: str) -> str:
    """Widget-key suffix of one exercise row of a day."""
    return ns_for(name, f"day{day_id}")[4:]


def _exercise_rows(day: dict) -> None:
    exs = day['exercises']
    n = len(exs)
    for i, e in enumerate(exs):
        # Keys follow the exercise, not the position: a late second click can never
        # hit the exercise that moved into this slot.
        rk = row_key(day['id'], e['name'])
        muted = e['type'] == 'excluded'
        badge = ui.badge("Riscaldamento · non conteggiato", "neutral", icon="self_improvement") \
            if muted else ""
        with st.container(horizontal=True, vertical_alignment="center",
                          key=f"pfrow_{rk}"):
            st.html(
                f'<div class="gt-pf-item{" is-muted" if muted else ""}">'
                f'<span class="gt-pf-idx">{i + 1}</span><div class="gt-pf-main">'
                f'<div class="gt-pf-name">{_esc(e["name"])}{badge}</div>'
                f'<div class="gt-pf-meta">{_exercise_meta(e)}</div></div></div>',
                width="stretch")
            with st.container(horizontal=True, gap=None, width="content"):
                st.button("", icon=":material/arrow_upward:", type="tertiary",
                          key=f"pf_up_{rk}", disabled=i == 0, help="Sposta su",
                          on_click=_move, args=(day['id'], e['name'], -1))
                st.button("", icon=":material/arrow_downward:", type="tertiary",
                          key=f"pf_dn_{rk}", disabled=i == n - 1, help="Sposta giù",
                          on_click=_move, args=(day['id'], e['name'], 1))
                st.button("", icon=":material/close:", type="tertiary",
                          key=f"pf_rm_{rk}", help="Togli dalla scheda",
                          on_click=_remove, args=(day['id'], e['name'], day['code']))


def _add_exercise(day: dict) -> None:
    current = {e['name'] for e in day['exercises']}
    lib = [r for r in library.all_exercises() if r['name'] not in current]
    types = {r['name']: r['type'] for r in lib}
    with st.form(f"pf_addex_{day['id']}", border=False, clear_on_submit=True):
        with st.container(horizontal=True, vertical_alignment="bottom"):
            choice = st.selectbox(
                "Aggiungi un esercizio", list(types), index=None,
                placeholder="Cerca nella libreria…",
                format_func=lambda n: f"{n} · {TYPE_SHORT_IT.get(types.get(n), '')}",
                key=f"pf_addex_sel_{day['id']}", width=380)
            sub = st.form_submit_button("Aggiungi", icon=":material/add:")
    if sub:
        if not choice:
            st.toast("Scegli prima un esercizio dall'elenco.", icon=":material/info:")
        else:
            library.set_day_exercises(day['id'], [e['name'] for e in day['exercises']] + [choice])
            done(f"«{choice}» aggiunto in fondo a {day['code']}.", ":material/playlist_add:")
    with st.container(horizontal=True):
        if st.button("Crea un nuovo esercizio", icon=":material/add_circle:", type="tertiary",
                     key=f"pf_newex_{day['id']}"):
            open_dialog("exercise", name=None, days=[day['code']])
            st.rerun()


def _day_header(day: dict, sessions: pd.DataFrame) -> None:
    n_warm = sum(1 for e in day['exercises'] if e['type'] == 'excluded')
    n_work = len(day['exercises']) - n_warm
    badges = [ui.badge(day['code'], "accent"),
              ui.badge("Predefinito" if day['builtin'] else "Personalizzato", "neutral",
                       icon="lock" if day['builtin'] else "tune"),
              ui.badge(ui.plural(n_work, "esercizio", "esercizi"), "neutral", icon="fitness_center")]
    if n_warm:
        badges.append(ui.badge(ui.plural(n_warm, "riscaldamento", "riscaldamenti"), "neutral",
                               icon="self_improvement"))
    if day['hidden']:
        badges.append(ui.badge("Nascosto", "warn", icon="visibility_off"))
    last = _last_done(day['id'], sessions)
    last_txt = (f"Ultimo allenamento {ui.fmt_relative(last)} ({ui.fmt_date(last)})" if last
                else "Mai allenato finora")
    sub = f"{_esc(day['sub'])} · {last_txt}" if day.get('sub') else last_txt
    st.html(f'<div class="gt-pf-daycard-title">{_esc(day["name"])}</div>'
            f'<div class="gt-pf-daycard-sub">{sub}</div>'
            f'<div class="gt-pf-badges">{"".join(badges)}</div>')


def _day_controls(day: dict) -> None:
    with st.container(horizontal=True, vertical_alignment="center"):
        with st.popover("Rinomina", icon=":material/edit:"):
            with st.form(f"pf_dayren_{day['id']}", border=False):
                name = st.text_input("Nome", value=day['name'], max_chars=40,
                                     key=f"pf_dayren_name_{day['id']}")
                sub = st.text_input("Descrizione", value=day.get('sub') or '', max_chars=60,
                                    key=f"pf_dayren_sub_{day['id']}")
                ok = st.form_submit_button("Salva", type="primary", icon=":material/save:")
            st.caption("Le sessioni già registrate mantengono il nome con cui sono state salvate.")
            if ok:
                if not (name or "").strip():
                    st.error("Il nome non può essere vuoto.")
                else:
                    library.update_day(day['id'], name=name, sub=sub or "")
                    done(f"{day['code']} aggiornato.")
        vis_key = f"pf_dayvis_{day['id']}"
        st.session_state[vis_key] = not day['hidden']
        st.toggle("Visibile negli allenamenti", key=vis_key,
                  on_change=_toggle_visible, args=(day['id'], vis_key),
                  help="I giorni nascosti non compaiono in Allenamento e Oggi; "
                       "lo storico resta intatto.")
        if not day['builtin']:
            if st.button("Elimina giorno", icon=":material/delete:", type="tertiary",
                         key=f"pf_daydel_{day['id']}"):
                open_dialog("day_delete", day_id=day['id'])
                st.rerun()


def render() -> None:
    """Render the Schede tab."""
    days = library.get_effective_days(include_hidden=True)
    sessions = dm.load_sessions()
    ids = [d['id'] for d in days]
    pending = st.session_state.pop("pf_day_select", None)
    if pending in ids:
        st.session_state["pf_day"] = pending
    if st.session_state.get("pf_day") not in ids:
        visible = [d['id'] for d in days if not d['hidden']]
        st.session_state["pf_day"] = (visible or ids)[0]
    by_id = {d['id']: d for d in days}

    ui.section("Le tue schede",
               caption="Ordine, esercizi e giorni che vedi quando inizi un allenamento.",
               icon="event_note")
    with st.container(horizontal=True, vertical_alignment="center"):
        sel = st.pills("Giorno", ids, key="pf_day", required=True, label_visibility="collapsed",
                       format_func=lambda i: day_label(by_id[i]))
        if st.button("Nuovo giorno", icon=":material/add:", key="pf_day_new"):
            open_dialog("day_new")
            st.rerun()
    day = by_id.get(sel) or days[0]

    with ui.card(f"pf_daycard_{day['id']}"):
        _day_header(day, sessions)
        _day_controls(day)
        if day['exercises']:
            _exercise_rows(day)
        else:
            ui.empty_state("Nessun esercizio",
                           "Questo giorno è vuoto: aggiungi il primo esercizio qui sotto.",
                           icon="playlist_add")
        _add_exercise(day)
    st.caption("Le modifiche valgono dal prossimo allenamento. Anche quando salvi un allenamento "
               "con esercizi diversi puoi scegliere di aggiornare la scheda. I giorni "
               "predefiniti non si eliminano: puoi nasconderli.")


def render_dialog(d: dict) -> bool:
    kind = d.get("kind")
    if kind == "day_new":
        day_new_dialog()
        return True
    if kind == "day_delete":
        day_delete_dialog(int(d["day_id"]))
        return True
    return False
