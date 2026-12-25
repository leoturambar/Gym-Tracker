"""
Pure helpers for the Coach page (views/coach.py): focus / period metadata,
small HTML snippets, the guarded stream wrapper and the mapping of backend
errors to Italian hints. No Streamlit calls here (unit-testable).
"""
from __future__ import annotations

import html
import re
from datetime import datetime

import llm
import ui

FOCUS_ORDER = list(llm.FOCUS_OPTIONS)      # general, balance, progression, next_session, question

# focus → (material icon, Italian title, one-line description)
FOCUS_META = {
    "general": ("insights", llm.FOCUS_LABELS_IT["general"],
                "Schemi ricorrenti, costanza e volume rispetto al tuo obiettivo."),
    "balance": ("balance", llm.FOCUS_LABELS_IT["balance"],
                "Muscoli sovra o sotto allenati e una correzione concreta."),
    "progression": ("trending_up", llm.FOCUS_LABELS_IT["progression"],
                    "Esercizio per esercizio: cosa sale, cosa è fermo e perché."),
    "next_session": ("event_upcoming", llm.FOCUS_LABELS_IT["next_session"],
                     "Il piano del prossimo allenamento, con i carichi da usare."),
    "question": ("chat", llm.FOCUS_LABELS_IT["question"],
                 "Chiedi quello che vuoi: risponde citando i tuoi dati."),
}

# Same options and semantics as the old "Analisi AI" radio (metrics.filter_by_period).
PERIODS = {"all": "Tutto", "week": "Settimana", "month": "Mese", "year": "Anno"}
PERIOD_HELP = {
    "all": "Tutti i dati registrati: le ultime 10 sessioni nel dettaglio, il volume su tutto lo storico.",
    "week": "Ultimi 7 giorni (oggi compreso), confrontati con i 7 precedenti.",
    "month": "Dal 1° del mese, confrontato con tutto il mese scorso.",
    "year": "Dal 1° gennaio, confrontato con tutto l'anno scorso.",
}

BACKEND_LABELS = {"ollama": "Ollama", "claude": "Claude"}


def esc(text) -> str:
    return html.escape("" if text is None else str(text))


def backend_label(backend: str) -> str:
    return BACKEND_LABELS.get(backend, str(backend or "LLM").capitalize())


def md_safe(text: str) -> str:
    """Markdown from the model with '$' escaped (Streamlit would render it as LaTeX)."""
    return str(text or "").replace("$", "\\$")


def _created(entry: dict) -> datetime | None:
    try:
        return datetime.fromisoformat(str(entry.get("created_at") or ""))
    except ValueError:
        return None


def entry_when(entry: dict) -> str:
    """'lun 14 dic, 18:05' (or '—')."""
    dt = _created(entry)
    if dt is None:
        return "—"
    return f"{ui.fmt_date(dt, 'weekday')}, {dt:%H:%M}"


def entry_title(entry: dict) -> str:
    """Expander label: 'Progressione carichi · Mese — lun 14 dic, 18:05'."""
    focus = FOCUS_META.get(entry.get("focus"), (None, str(entry.get("focus") or "Analisi"), ""))[1]
    period = PERIODS.get(entry.get("period"), str(entry.get("period") or ""))
    head = f"{focus} · {period}" if period else focus
    return f"{head} — {entry_when(entry)}"


def entry_badges_html(entry: dict) -> str:
    """Badges row for a saved answer: focus, period, backend · model."""
    icon, focus, _ = FOCUS_META.get(entry.get("focus"), ("insights", "Analisi", ""))
    parts = [ui.badge(focus, "accent", icon=icon),
             ui.badge(PERIODS.get(entry.get("period"), str(entry.get("period") or "—")),
                      "neutral", icon="date_range")]
    if entry.get("model"):
        parts.append(ui.badge(f"{backend_label(entry.get('backend'))} · {entry['model']}",
                              "neutral", icon="memory"))
    return f'<div class="gt-chips">{"".join(parts)}</div>'


def answer_header_html(entry: dict) -> str:
    """Card header for an answer: coach name + when + badges."""
    when = entry_when(entry) if entry.get("created_at") else "adesso"
    return (f'<div style="display:flex;gap:.7rem;align-items:center;margin-bottom:.55rem">'
            f'<div class="gt-section-icon">{ui.icon("sports_handball")}</div>'
            f'<div><div class="gt-section-title">Patches O&#39;Houlihan</div>'
            f'<div class="gt-section-caption">{esc(when)}</div></div></div>'
            + entry_badges_html(entry))


def focus_card_html(icon: str, title: str, desc: str) -> str:
    return (f'<div class="gt-section-icon" style="margin-bottom:.55rem">{ui.icon(icon)}</div>'
            f'<div style="font-weight:650;color:var(--gt-text);line-height:1.3">{esc(title)}</div>'
            f'<div style="font-size:.84rem;line-height:1.45;color:var(--gt-text-2);'
            f'margin-top:.25rem;min-height:3.7em">{esc(desc)}</div>')


def context_line(n_sessions: int, n_activities: int, bodyweight, goal: str) -> str:
    """What the coach will read, in one Italian sentence."""
    parts = [ui.plural(n_sessions, "sessione in palestra", "sessioni in palestra")
             + (" (le ultime 10 nel dettaglio)" if n_sessions > 10 else "")]
    parts.append(ui.plural(n_activities, "attività sportiva", "attività sportive"))
    parts.append(f"peso {ui.fmt_kg(bodyweight, 1)}" if bodyweight is not None
                 else "peso non registrato")
    if goal:
        parts.append(f"obiettivo «{goal}»")
    return "Il coach leggerà: " + ", ".join(parts) + "."


# ── Streaming and errors ─────────────────────────────────────────────────────

def guarded_stream(gen, chunks: list, errors: list):
    """
    Wrap an LLM text stream: collect raw chunks, yield them with '$' escaped for
    st.write_stream, and turn any exception (also one raised when the stream is
    created, if `gen` is a zero-argument callable) into an entry of `errors`
    instead of propagating it.
    """
    try:
        if callable(gen):
            gen = gen()
        for piece in gen:
            if not piece:
                continue
            piece = str(piece)
            chunks.append(piece)
            yield md_safe(piece)
    except Exception as exc:          # noqa: BLE001 — every backend error becomes a hint
        errors.append(exc)


_SECRET_RES = [
    re.compile(r"sk-ant-[A-Za-z0-9_\-]+"),
    re.compile(r"(?i)((?:api[_-]?key|x-api-key|authorization)\s*[=:]\s*)\S+"),
    re.compile(r"(?i)(bearer\s+)\S+"),
]


def redact(text: str) -> str:
    """Remove anything that looks like a credential from an error message."""
    out = str(text or "")
    for rx in _SECRET_RES:
        out = rx.sub(lambda m: (m.group(1) if m.groups() else "") + "***", out)
    return out


def error_detail(exc: BaseException) -> str:
    """'ConnectionError: …' (short, redacted) for the 'Dettagli tecnici' expander."""
    msg = redact(str(exc)).strip()
    if len(msg) > 300:
        msg = msg[:300] + "…"
    return f"{type(exc).__name__}: {msg}" if msg else type(exc).__name__


def error_hint(exc: BaseException, backend: str, model: str) -> tuple[str, str]:
    """(title, hint) in Italian for an exception raised while asking the coach."""
    low = f"{type(exc).__name__} {exc}".lower()
    if isinstance(exc, ImportError) or "no module named" in low:
        pkg = "anthropic" if backend == "claude" else "ollama"
        return ("Libreria mancante",
                f"Installa il pacchetto Python «{pkg}» nell'ambiente dell'app e riavviala.")
    if backend == "claude":
        if any(k in low for k in ("authentication", "api key", "api_key", "x-api-key", "401",
                                  "permission")):
            return ("Chiave API non valida o mancante",
                    "Controlla la variabile d'ambiente ANTHROPIC_API_KEY e riavvia l'app.")
        if any(k in low for k in ("rate", "429", "overloaded", "529")):
            return ("Claude è sovraccarico",
                    "Troppe richieste in questo momento: riprova tra qualche minuto.")
        if any(k in low for k in ("not_found", "not found", "404")):
            return ("Modello non disponibile",
                    f"Il modello {model} non è disponibile: controllalo in Profilo › Dati.")
        if any(k in low for k in ("connect", "timeout", "timed out", "network")):
            return ("Connessione non riuscita",
                    "Non riesco a raggiungere Claude: controlla la connessione a internet e riprova.")
    else:
        if any(k in low for k in ("not found", "404", "pull")):
            return ("Modello non installato",
                    f"Esegui «ollama pull {model}» oppure scegli un altro modello in Profilo › Dati.")
        if any(k in low for k in ("connect", "refused", "timeout", "timed out", "unreachable",
                                  "failed to establish", "network")):
            return ("Ollama non risponde",
                    "Avvia Ollama («ollama serve») e riprova: deve essere in ascolto su "
                    "localhost:11434. In alternativa passa a Claude in Profilo › Dati.")
    return ("Il coach non ha risposto",
            "Qualcosa è andato storto durante la generazione. Verifica il backend in "
            "Profilo › Dati e riprova.")
