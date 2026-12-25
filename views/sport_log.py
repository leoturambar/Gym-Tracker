"""
Sport page — "Registra" view: log an activity in ~15 seconds (or edit one), plus the
custom sports manager dialog.

Form state: every widget key carries the form generation (sc.K_GEN), so a save,
a new edit or a preselected sport simply bumps the generation to get fresh widgets.
Defaults are written to st.session_state before each widget is created (never via
`value=`), so callbacks such as "Come l'ultima volta" can fill fields safely.
"""
from __future__ import annotations

from datetime import date, datetime, time as dtime

import pandas as pd
import streamlit as st

import data_manager as dm
import metrics
import ui
from config import FEELING_LABELS, SPORTS, get_sport, get_sports
from views import sport_common as sc
from views.sport_list import confirm_delete

MORE = "__more__"
TOP_N = 7
_PACE_MIN_KM = getattr(metrics, "_PACE_MIN_DISTANCE_KM",
                       {"min_km": 1.0, "min_100m": 0.1, "min_500m": 0.5, "kmh": 1.0})


def _init(key: str, value) -> None:
    if key not in st.session_state:
        st.session_state[key] = value


def _keyf(gen: int):
    return lambda name: f"sp_{name}_{gen}"


# ── Sport picker helpers ─────────────────────────────────────────────────────

def _top_sports(acts: pd.DataFrame, sports: list[dict], must: str | None, n: int = TOP_N) -> list[str]:
    """Most used sports (last 12 months first, then all time), padded with the catalogue."""
    ids = [s["id"] for s in sports]
    ranked: list[str] = []
    if acts is not None and not acts.empty:
        a = acts[acts["sport"].isin(ids)]
        if not a.empty:
            cutoff = (pd.Timestamp.today().normalize() - pd.Timedelta(days=365)).strftime("%Y-%m-%d")
            stats = (a.assign(_recent=(a["date"] >= cutoff).astype(int))
                      .groupby("sport").agg(recent=("_recent", "sum"), total=("date", "size"),
                                            last=("date", "max")))
            stats = stats.sort_values(["recent", "total", "last"], ascending=False)
            ranked = stats.index.tolist()
    top = ranked[:n]
    for sid in ids:
        if len(top) >= n:
            break
        if sid not in top:
            top.append(sid)
    if must and must in ids and must not in top:
        top[-1] = must
    return top


def _default_rpe(acts: pd.DataFrame, sport_id: str, edit) -> float:
    if edit is not None and sc.num(edit["rpe"]) is not None:
        return sc.snap_rpe(edit["rpe"])
    if acts is not None and not acts.empty:
        r = acts[acts["sport"] == sport_id]["rpe"].dropna().tail(5)
        if not r.empty:
            return sc.snap_rpe(float(r.median()))
    return 5.0


def _fill_like(gen: int, sport: dict, last: dict) -> None:
    """on_click: copy duration, distance, elevation and RPE of the last same-sport activity."""
    k = _keyf(gen)
    dur = sc.num(last.get("duration_min"))
    if dur:
        h, m = divmod(int(round(dur)), 60)
        st.session_state[k("h")] = h or None
        st.session_state[k("m")] = m
    dist = sc.num(last.get("distance_km"))
    if sport.get("has_distance") and dist:
        if sc.distance_unit(sport) == "m":
            st.session_state[k("dist_m")] = int(round(dist * 1000))
        else:
            st.session_state[k("dist_km")] = round(float(dist), 2)
    elev = sc.num(last.get("elevation_m"))
    if sport.get("has_elevation") and elev:
        st.session_state[k("elev")] = int(round(elev))
    if sc.num(last.get("rpe")) is not None:
        st.session_state[k(f"rpe_{sport['id']}")] = sc.snap_rpe(last.get("rpe"))


def _cancel_edit() -> None:
    sc.stop_edit()
    sc.set_view_now("attivita")


# ── Live preview ─────────────────────────────────────────────────────────────

def _record_hints(acts, sport: dict, edit_id, dur, dist_km, elev) -> list[str]:
    """Best kinds this entry would beat (vs every other activity of the sport)."""
    if acts is None or acts.empty:
        return []
    others = acts if edit_id is None else acts[acts["activity_id"] != edit_id]
    others = others[others["sport"] == sport["id"]]
    if others.empty:
        return []
    recs = metrics.sport_bests(others).get(sport["id"], {})
    hits = []
    if dist_km and "longest_distance" in recs and dist_km > recs["longest_distance"]["value"] + 1e-9:
        hits.append("longest_distance")
    if dur and "longest_duration" in recs and dur > recs["longest_duration"]["value"] + 1e-9:
        hits.append("longest_duration")
    kind, pace = metrics.pace_value(sport["id"], dur, dist_km)
    if pace is not None and "best_pace" in recs and dist_km >= _PACE_MIN_KM.get(kind, 0):
        best = recs["best_pace"]["value"]
        if (kind == "kmh" and pace > best + 1e-9) or (kind != "kmh" and pace < best - 1e-9):
            hits.append("best_pace")
    if elev and "most_elevation" in recs and elev > recs["most_elevation"]["value"] + 1e-9:
        hits.append("most_elevation")
    return hits


def _preview(acts, sport: dict, edit_id, dur, dist_km, elev, rpe) -> None:
    if not dur or dur <= 0:
        st.html('<div class="gt-sp-hint">Inserisci la durata: qui vedrai passo, '
                'velocità e carico di allenamento.</div>')
        return
    chips = [ui.badge(ui.fmt_duration(dur), "neutral", icon="timer")]
    if dist_km:
        chips.append(ui.badge(sc.fmt_distance(dist_km, sport), "neutral", icon="straighten"))
        pace = metrics.pace_text(sport["id"], dur, dist_km)
        if pace:
            chips.append(ui.badge(f"{sc.pace_label(sport)} {pace}", "info", icon="speed"))
    if elev:
        chips.append(ui.badge(f"+{sc.fmt_elevation(elev)}", "neutral", icon="terrain"))
    if rpe:
        chips.append(ui.badge(f"Carico {ui.fmt_num(dur * rpe, 0)}", "accent", icon="bolt"))
    for kind in _record_hints(acts, sport, edit_id, dur, dist_km, elev):
        chips.append(ui.badge(sc.best_label(kind, sport, short=True), "good", icon="emoji_events"))
    if acts is not None and (acts.empty or not (acts["sport"] == sport["id"]).any()):
        chips.append(ui.badge(f"Prima volta: {sport['label']}", "good", icon="celebration"))
    st.html(f'<div class="gt-sp-preview">{"".join(chips)}</div>')
    if rpe:
        st.caption(f"Carico di allenamento (sRPE) = durata × RPE = "
                   f"{ui.fmt_num(dur, 0)} min × {ui.fmt_num(rpe, 1)}.")


# ── Saved confirmation ───────────────────────────────────────────────────────

def _saved_card(acts: pd.DataFrame, sports: list[dict]) -> None:
    sid = st.session_state.pop(sc.K_SAVED, None)
    if sid is None or acts.empty:
        return
    m = acts[acts["activity_id"] == int(sid)]
    if m.empty:
        return
    row = m.iloc[0]
    sport = sc.sport_of(row["sport"], sports)
    records = sc.records_by_activity(metrics.sport_bests(acts)).get(int(sid), [])
    with ui.card("sp_saved", variant="subtle"):
        st.html(ui.badge("Attività salvata", "good", icon="check_circle"))
        st.html(sc.activity_html(row, sport, sc.sport_color(row["sport"], sc.sport_slots(acts)),
                                 records))
        with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
            st.button("Modifica", icon=":material/edit:", type="tertiary", key="sp_saved_edit",
                      on_click=sc.edit_from_callback, args=(int(sid),))
            st.button("Vedi tutte", icon=":material/format_list_bulleted:", type="tertiary",
                      key="sp_saved_list", on_click=sc.set_view_now, args=("attivita",))


# ── Save ─────────────────────────────────────────────────────────────────────

def _save(data: dict, sport: dict, edit_id) -> None:
    if edit_id is None:
        aid = dm.add_activity(data)
        labels = metrics.is_activity_best(dm.load_activities(), aid)
        if labels:
            sc.flash(f"Nuovo record personale! {sport['label']}: "
                     f"{', '.join(lbl.lower() for lbl in labels)}.", celebrate=True)
        else:
            sc.flash(f"Attività salvata: {data['title']}.")
        st.session_state[sc.K_SAVED] = aid
        sc.new_form(sport["id"])
    else:
        dm.update_activity(edit_id, data)
        sc.flash("Modifiche salvate.")
        st.session_state[sc.K_EDIT] = None
        sc.new_form(None)
        sc.go_to_view("attivita")
    st.rerun()


# ── Form ─────────────────────────────────────────────────────────────────────

@st.fragment
def _form(acts: pd.DataFrame, sports: list[dict], edit) -> None:
    gen = int(st.session_state.get(sc.K_GEN, 0))
    k = _keyf(gen)
    edit_id = None if edit is None else int(edit["activity_id"])

    sports_all = list(sports)
    if edit is not None and edit["sport"] not in {s["id"] for s in sports_all}:
        sports_all.append(get_sport(edit["sport"], sports_all))   # deleted custom sport
    by_id = {s["id"]: s for s in sports_all}

    if edit is not None:
        title = str(edit["title"] or "").strip() or by_id[edit["sport"]]["label"]
        ui.callout(f"Stai modificando «{title}» di {ui.fmt_date(edit['date'], 'long')}.",
                   title="Modifica attività", tone="info", icon="edit")

    with ui.card("sp_form"):
        # ── sport ──
        pre = st.session_state.get(sc.K_PRE)
        if edit is not None:
            default_sport = edit["sport"]
        elif pre in by_id:
            default_sport = pre
        else:
            last = sc.last_activity(acts)
            default_sport = (last["sport"] if last is not None and last["sport"] in by_id
                             else sports_all[0]["id"])
        top = _top_sports(acts, sports_all, default_sport)
        others = [s["id"] for s in sports_all if s["id"] not in top]
        _init(k("sport"), default_sport if default_sport in top else MORE)
        if default_sport not in top:
            _init(k("more"), default_sport)
        options = top + ([MORE] if others else [])
        choice = st.pills(
            "Sport", options, key=k("sport"), required=True,
            format_func=lambda s: ":material/more_horiz: Altri sport" if s == MORE
            else sc.sport_pill(by_id[s]))
        sport_id = choice
        if choice == MORE:
            sport_id = st.pills("Altri sport", others, key=k("more"),
                                format_func=lambda s: sc.sport_pill(by_id[s]))

        sport = by_id.get(sport_id) if sport_id else None
        last_same = (sc.last_activity(acts, sport_id, exclude_id=edit_id)
                     if sport is not None and edit is None else None)
        with st.container(horizontal=True, gap="small"):
            if last_same is not None:
                bits = []
                if sc.num(last_same["distance_km"]) and sport.get("has_distance"):
                    bits.append(sc.fmt_distance(last_same["distance_km"], sport))
                bits.append(ui.fmt_duration(last_same["duration_min"]))
                st.button(f"Come l'ultima volta · {' in '.join(bits)}",
                          icon=":material/history:", type="tertiary", key=k("like_last"),
                          on_click=_fill_like,
                          args=(gen, sport, last_same.to_dict()),
                          help=f"Copia durata, distanza e RPE da «{last_same['title']}» "
                               f"({ui.fmt_date(last_same['date'], 'weekday')}).")
            if st.button("Gestisci sport", icon=":material/tune:", type="tertiary",
                         key=k("manage"), help="Crea o modifica i tuoi sport personalizzati."):
                manage_sports_dialog()

        if sport is None:
            st.html('<div class="gt-sp-hint">Scegli uno sport dall\'elenco per continuare.</div>')
            return

        # ── when ──
        today = date.today()
        _init(k("date"), (pd.Timestamp(edit["date"]).date() if edit is not None else today))
        start = None
        if edit is not None and str(edit["start_time"] or "").strip():
            try:
                start = datetime.strptime(str(edit["start_time"])[:5], "%H:%M").time()
            except ValueError:
                start = None
        _init(k("time"), start)
        c1, c2 = st.columns(2)
        d = c1.date_input("Data", value=None, key=k("date"), max_value=max(today, st.session_state[k("date")] or today),
                          format="DD/MM/YYYY")
        t = c2.time_input("Ora di inizio", value=None, key=k("time"), step=300,
                          help="Facoltativa: ordina le attività dello stesso giorno e "
                               "suggerisce il titolo.")
        d = d or today

        # ── duration, distance, elevation ──
        if edit is not None:
            h0, m0 = divmod(int(round(sc.num(edit["duration_min"]) or 0)), 60)
            _init(k("h"), h0 or None)
            _init(k("m"), m0 if (h0 or m0) else None)
        has_dist = bool(sport.get("has_distance"))
        has_elev = bool(sport.get("has_elevation"))
        cols = st.columns(2 + int(has_dist) + int(has_elev))
        hours = cols[0].number_input("Ore", min_value=0, max_value=48, step=1, value=None,
                                     key=k("h"), placeholder="0")
        minutes = cols[1].number_input("Minuti", min_value=0, max_value=999, step=5, value=None,
                                       key=k("m"), placeholder="45")
        dur = float((hours or 0) * 60 + (minutes or 0))

        dist_km = None
        col = 2
        if has_dist:
            e_dist = sc.num(edit["distance_km"]) if edit is not None else None
            if sc.distance_unit(sport) == "m":
                _init(k("dist_m"), int(round(e_dist * 1000)) if e_dist else None)
                v = cols[col].number_input("Distanza (m)", min_value=0, max_value=100000, step=50,
                                           value=None, key=k("dist_m"), placeholder="1500")
                dist_km = (v / 1000.0) if v else None
            else:
                _init(k("dist_km"), round(e_dist, 2) if e_dist else None)
                v = cols[col].number_input("Distanza (km)", min_value=0.0, max_value=1000.0,
                                           step=0.1, format="%.2f", value=None,
                                           key=k("dist_km"), placeholder="5,00")
                dist_km = float(v) if v else None
            col += 1
        elev = None
        if has_elev:
            e_elev = sc.num(edit["elevation_m"]) if edit is not None else None
            _init(k("elev"), int(round(e_elev)) if e_elev else None)
            v = cols[col].number_input("Dislivello (m)", min_value=0, max_value=20000, step=10,
                                       value=None, key=k("elev"), placeholder="0",
                                       help="Dislivello positivo totale.")
            elev = float(v) if v else None

        # ── effort and feeling ──
        rpe = None
        show_rpe = True
        if edit is not None and sc.num(edit["rpe"]) is None:
            show_rpe = st.toggle("Indica lo sforzo percepito (RPE)", value=False, key=k("rpe_on"),
                                 help="Senza RPE l'attività non entra nel carico di allenamento.")
        if show_rpe:
            rpe_key = k(f"rpe_{sport_id}")
            _init(rpe_key, _default_rpe(acts, sport_id, edit))
            rpe = st.select_slider(
                "Sforzo percepito (RPE)", options=sc.RPE_OPTIONS, key=rpe_key,
                format_func=sc.rpe_label,
                help="Quanto è stata dura nel complesso, da 1 (molto leggero) a 10 (massimale). "
                     "Serve per il carico di allenamento: durata × RPE.")

        if edit is not None and sc.num(edit["feeling"]) is not None:
            _init(k("feel"), int(min(5, max(1, round(edit["feeling"])))) - 1)
        st.html('<div class="gt-sp-label">Come ti sei sentito?</div>')
        with st.container(horizontal=True, vertical_alignment="center", gap="medium"):
            fb = st.feedback("faces", key=k("feel"))
            if fb is not None:
                st.html(f'<span class="gt-sp-feel">{sc.esc(FEELING_LABELS.get(fb + 1, ""))}</span>')

        # ── title and note ──
        suggestion = sc.suggest_title(sport, d, t, dist_km)
        _init(k("title"), str(edit["title"] or "") if edit is not None else "")
        _init(k("note"), str(edit["note"] or "") if edit is not None else "")
        title = st.text_input("Titolo", key=k("title"), placeholder=suggestion, max_chars=80,
                              help="Lascia vuoto per usare il titolo suggerito.")
        note = st.text_area("Note", key=k("note"), height=80,
                            placeholder="Com'è andata? Percorso, compagni, sensazioni…")

        # ── optional details ──
        details = {"avg_hr": None, "max_hr": None, "calories": None}
        if edit is not None:
            details = {c: sc.num(edit[c]) for c in details}
            _init(k("hr"), int(details["avg_hr"]) if details["avg_hr"] else None)
            _init(k("hrmax"), int(details["max_hr"]) if details["max_hr"] else None)
            _init(k("kcal"), int(details["calories"]) if details["calories"] else None)
        with st.expander("Dettagli: frequenza cardiaca e calorie",
                         icon=":material/monitor_heart:",
                         expanded=any(v for v in details.values())):
            e1, e2, e3 = st.columns(3)
            avg_hr = e1.number_input("FC media (bpm)", min_value=30, max_value=240, step=1,
                                     value=None, key=k("hr"))
            max_hr = e2.number_input("FC max (bpm)", min_value=30, max_value=240, step=1,
                                     value=None, key=k("hrmax"))
            kcal = e3.number_input("Calorie (kcal)", min_value=0, max_value=20000, step=10,
                                   value=None, key=k("kcal"))

        # ── preview + save ──
        _preview(acts, sport, edit_id, dur, dist_km, elev, rpe)

        label = "Salva modifiche" if edit is not None else "Salva attività"
        save = st.button(label, type="primary", icon=":material/check:", width="stretch",
                         key=k("save"))
        if edit is not None:
            with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                st.button("Annulla", icon=":material/close:", type="tertiary", key=k("cancel"),
                          on_click=_cancel_edit)
                if st.button("Elimina", icon=":material/delete:", type="tertiary",
                             key=k("delete")):
                    confirm_delete(edit_id)

        if save:
            if dur <= 0:
                st.error("Inserisci la durata dell'attività (ore e/o minuti).",
                         icon=":material/error:")
                return
            if avg_hr and max_hr and max_hr < avg_hr:
                st.error("La FC max non può essere più bassa della FC media.",
                         icon=":material/error:")
                return
            data = {
                "date": d.isoformat(),
                "start_time": t.strftime("%H:%M") if isinstance(t, dtime) else "",
                "sport": sport_id,
                "title": (title or "").strip() or suggestion,
                "duration_min": dur,
                "distance_km": dist_km if has_dist else None,
                "elevation_m": elev if has_elev else None,
                "avg_hr": float(avg_hr) if avg_hr else None,
                "max_hr": float(max_hr) if max_hr else None,
                "calories": float(kcal) if kcal else None,
                "rpe": float(rpe) if rpe else None,
                "feeling": float(fb + 1) if fb is not None else None,
                "note": (note or "").strip(),
            }
            _save(data, sport, edit_id)


def render(acts: pd.DataFrame, sports: list[dict]) -> None:
    edit = None
    edit_id = st.session_state.get(sc.K_EDIT)
    if edit_id is not None:
        m = acts[acts["activity_id"] == int(edit_id)] if not acts.empty else acts
        if m.empty:
            st.session_state[sc.K_EDIT] = None
        else:
            edit = m.iloc[0]
    if edit is None:
        _saved_card(acts, sports)
    _form(acts, sports, edit)


# ── Custom sports manager ────────────────────────────────────────────────────

ICON_CHOICES = [
    "sports", "directions_run", "directions_bike", "pedal_bike", "pool", "hiking",
    "nordic_walking", "sports_soccer", "sports_tennis", "sports_handball", "sports_rugby",
    "sports_hockey", "sports_golf", "sports_mma", "sports_gymnastics", "skateboarding",
    "surfing", "kayaking", "rowing", "sailing", "snowboarding", "downhill_skiing",
    "ice_skating", "roller_skating", "scuba_diving", "paragliding", "self_improvement",
    "landscape",
]
PACE_CHOICES = ["none", "min_km", "kmh", "min_100m", "min_500m"]
PACE_LABELS = {"none": "Nessuno (solo tempo)", "min_km": "Passo · min/km",
               "kmh": "Velocità · km/h", "min_100m": "Passo · min/100 m (nuoto)",
               "min_500m": "Passo · min/500 m (remo)"}
K_CS_EDIT = "sp_cs_edit"     # custom sport id being edited in the dialog ('' = new)
K_CS_DEL = "sp_cs_del"       # custom sport id waiting for delete confirmation
K_CS_NONCE = "sp_cs_nonce"   # bumps the dialog form keys after a save


def _raw_id(entry) -> str | None:
    """Id of a settings.custom_sports entry (dict or plain label), like config does."""
    if isinstance(entry, str):
        return sc.slugify(entry) if entry.strip() else None
    if isinstance(entry, dict):
        label = str(entry.get("label") or entry.get("id") or "").strip()
        if not label:
            return None
        return str(entry.get("id") or sc.slugify(label))
    return None


def _cs_edit(sport_id: str) -> None:
    st.session_state[K_CS_EDIT] = sport_id
    st.session_state[K_CS_DEL] = None
    st.session_state[K_CS_NONCE] = int(st.session_state.get(K_CS_NONCE, 0)) + 1


def _cs_ask_delete(sport_id: str | None) -> None:
    st.session_state[K_CS_DEL] = sport_id


def _cs_delete(sport_id: str) -> None:
    raw = list(dm.load_settings().get("custom_sports") or [])
    dm.save_settings({"custom_sports": [e for e in raw if _raw_id(e) != sport_id]})
    st.session_state[K_CS_DEL] = None
    if st.session_state.get(K_CS_EDIT) == sport_id:
        st.session_state[K_CS_EDIT] = ""


@st.dialog("Gestisci sport", width="medium", icon=":material/tune:")
def manage_sports_dialog() -> None:
    """Add, edit and delete custom sports (settings.custom_sports)."""
    sports = get_sports()
    custom = [s for s in sports if s.get("custom")]
    builtin_ids = {s["id"] for s in SPORTS}
    acts = dm.load_activities()
    counts = acts["sport"].value_counts().to_dict() if not acts.empty else {}
    _init(K_CS_EDIT, "")
    _init(K_CS_DEL, None)
    editing = st.session_state[K_CS_EDIT]
    if editing and editing not in {s["id"] for s in custom}:
        editing = st.session_state[K_CS_EDIT] = ""

    st.html('<div class="gt-sp-hint">Gli sport personalizzati compaiono tra gli sport da '
            'registrare insieme a quelli predefiniti.</div>')
    ui.section("I tuoi sport", icon="star")
    if not custom:
        st.html('<div class="gt-sp-hint">Non hai ancora creato sport personalizzati.</div>')
    for s in custom:
        n = int(counts.get(s["id"], 0))
        flags = []
        if s.get("has_distance"):
            flags.append("distanza")
        if s.get("has_elevation"):
            flags.append("dislivello")
        if s.get("pace"):
            flags.append(PACE_LABELS[s["pace"]].split(" · ")[-1])
        meta = " · ".join([ui.plural(n, "attività", "attività")] + flags)
        with ui.card(f"sp_cs_{s['id']}", variant="subtle"):
            st.html(f'<div class="gt-sp-head">{sc.icon_tile(s, ui.ACCENT)}<div class="gt-sp-main">'
                    f'<div class="gt-sp-title">{sc.esc(s["label"])}</div>'
                    f'<div class="gt-sp-meta">{sc.esc(meta)}</div></div></div>')
            if st.session_state.get(K_CS_DEL) == s["id"]:
                warn = (f"Hai {ui.plural(n, 'attività registrata', 'attività registrate')} con "
                        f"questo sport: resteranno salvate, ma senza icona né impostazioni."
                        if n else "Lo sport verrà rimosso dall'elenco.")
                ui.callout(warn, title=f"Eliminare «{s['label']}»?", tone="warn")
                with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                    st.button("Annulla", key=f"sp_cs_del_no_{s['id']}", type="tertiary",
                              on_click=_cs_ask_delete, args=(None,))
                    if st.button("Elimina", key=f"sp_cs_del_yes_{s['id']}", type="primary",
                                 icon=":material/delete:"):
                        _cs_delete(s["id"])
                        sc.flash(f"Sport «{s['label']}» eliminato.", icon=":material/delete:")
                        sc.new_form(None)
                        st.rerun()
            else:
                with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
                    st.button("Modifica", key=f"sp_cs_ed_{s['id']}", icon=":material/edit:",
                              type="tertiary", on_click=_cs_edit, args=(s["id"],))
                    st.button("Elimina", key=f"sp_cs_rm_{s['id']}", icon=":material/delete:",
                              type="tertiary", on_click=_cs_ask_delete, args=(s["id"],))

    # ── add / edit form ──
    current = next((s for s in custom if s["id"] == editing), None)
    ui.section(f"Modifica «{current['label']}»" if current else "Nuovo sport",
               icon="edit" if current else "add")
    nonce = int(st.session_state.get(K_CS_NONCE, 0))
    fk = lambda n: f"sp_cs_{n}_{editing or 'new'}_{nonce}"  # noqa: E731
    _init(fk("label"), current["label"] if current else "")
    _init(fk("icon"), sc.icon_name(current["icon"]) if current else "sports")
    _init(fk("dist"), bool(current["has_distance"]) if current else False)
    _init(fk("elev"), bool(current["has_elevation"]) if current else False)
    _init(fk("pace"), (current.get("pace") or "none") if current else "none")
    if st.session_state[fk("icon")] not in ICON_CHOICES:
        st.session_state[fk("icon")] = "sports"

    label = st.text_input("Nome", key=fk("label"), max_chars=40,
                          placeholder="Es. Sci di fondo, Canoa, Crossfit")
    icon = st.pills("Icona", ICON_CHOICES, key=fk("icon"), required=True,
                    format_func=lambda n: f":material/{n}:")
    has_dist = st.toggle("Ha una distanza", key=fk("dist"),
                         help="Mostra il campo distanza quando registri questo sport.")
    pace = "none"
    if has_dist:
        pace = st.selectbox("Passo o velocità", PACE_CHOICES, key=fk("pace"),
                            format_func=lambda p: PACE_LABELS[p])
    has_elev = st.toggle("Ha un dislivello", key=fk("elev"))

    with st.container(horizontal=True, horizontal_alignment="right", gap="small"):
        if current:
            st.button("Annulla modifica", type="tertiary", key=fk("cancel"),
                      on_click=_cs_edit, args=("",))
        submit = st.button("Salva sport" if current else "Aggiungi sport", type="primary",
                           icon=":material/check:", key=fk("save"))
    if not submit:
        return

    name = (label or "").strip()
    if not name:
        st.error("Dai un nome allo sport.", icon=":material/error:")
        return
    taken_labels = {s["label"].strip().lower() for s in sports
                    if not current or s["id"] != current["id"]}
    if name.lower() in taken_labels:
        st.error(f"Esiste già uno sport chiamato «{name}».", icon=":material/error:")
        return
    entry = {"label": name, "icon": f":material/{icon or 'sports'}:",
             "has_distance": bool(has_dist), "has_elevation": bool(has_elev),
             "pace": None if (not has_dist or pace == "none") else pace}
    raw = list(dm.load_settings().get("custom_sports") or [])
    if current:
        entry["id"] = current["id"]
        raw = [entry if _raw_id(e) == current["id"] else e for e in raw]
        msg = f"Sport «{name}» aggiornato."
    else:
        taken_ids = builtin_ids | {s["id"] for s in sports}
        base = sc.slugify(name)
        new_id, i = base, 2
        while new_id in taken_ids:
            new_id, i = f"{base}_{i}", i + 1
        entry["id"] = new_id
        raw.append(entry)
        msg = f"Sport «{name}» aggiunto: lo trovi già selezionato."
    dm.save_settings({"custom_sports": raw})
    st.session_state[K_CS_EDIT] = ""
    st.session_state[K_CS_NONCE] = nonce + 1
    if not current and st.session_state.get(sc.K_EDIT) is None:
        sc.new_form(entry["id"])        # preselect the new sport in the log form
    sc.flash(msg)
    st.rerun()
