"""Focus mode: a session works until a list of executable checks, approved once by the person, is green.

Martín, 2026-12-14: a plan on paper does not keep a session aligned through compactions and parallel work; a check that fails
today and would pass with the work done does. `/focus` turns the mode on in the middle of a conversation. The session turns the
plan into rows, each with the command that measures it, the section of the plan it serves and the literal sentence of the person
it comes from. He approves the list once. From then on the work is to turn the rows green, and the mode turns itself off when they
all are. What cannot be measured by a command enters as a question for him, never as an invented row.

State is one JSON file per session, ~/.local/state/focus/<session id>/state.json (FOCUS_STATE_DIR overrides it for tests), written
only by bin/claude-focus. This module reads it for the hooks:

  context(event)   UserPromptSubmit and SessionStart: how many rows are green, which are not, what waits for the person, and
                   whether the list differs from the one he approved.
  stop(event)      Stop: refuses the end of a turn while a red row has no declared wait or limit and the turn launched nothing in
                   the background. A session that works alone overnight and ends its turn with nothing running stays dead until
                   morning; that is the case this refuses. It reads state, never the text of the turn.

The approved list is held as a fingerprint of (id, kind, plan, sentence) of every row. The command of a row is not in it: a
command that stopped measuring the right thing is fixed by the session with a recorded reason. A row added, removed or re-worded is
a change of what was agreed; the session is told so and either goes back to the approved list or asks the person in one line.

Fails open: any error of its own adds nothing and refuses nothing.
"""
import hashlib
import json
import os

HOME = os.path.expanduser("~")


def root():
    return os.environ.get("FOCUS_STATE_DIR") or os.path.join(HOME, ".local", "state", "focus")


def sid_of(session_id):
    return "".join(c for c in str(session_id or "") if c.isalnum() or c == "-")


def path(session_id):
    return os.path.join(root(), sid_of(session_id), "state.json")


def load(session_id):
    try:
        with open(path(session_id), encoding="utf-8") as f:
            state = json.load(f)
    except (OSError, ValueError):
        return None
    return state if isinstance(state, dict) else None


def fingerprint(rows):
    body = sorted((r.get("id", ""), r.get("kind", "check"), r.get("plan", ""), r.get("frase", "")) for r in rows)
    return hashlib.sha256(json.dumps(body, ensure_ascii=False).encode("utf-8")).hexdigest()[:16]


def status_of(row):
    """green, red, wait, limit, never (a check not run yet); for a question: asked, answered."""
    if row.get("kind") == "pregunta":
        return "answered" if row.get("respuesta") else "asked"
    last = row.get("last")
    if not last:
        return "never"
    if last.get("rc") == 0:
        return "green"
    if row.get("limite"):
        return "limit"
    if row.get("espera"):
        return "wait"
    return "red"


def pending(state):
    return [r for r in state.get("rows", []) if status_of(r) not in ("green", "answered")]


def contract_changed(state):
    return bool(state.get("approved")) and state["approved"].get("fingerprint") != fingerprint(state.get("rows", []))


LABEL = {"green": "verde", "red": "ROJA", "wait": "espera", "limit": "límite ajeno", "never": "sin correr",
         "asked": "PREGUNTA A MARTÍN", "answered": "respondida"}


def context(event):
    state = load(event.get("session_id"))
    if not state or not state.get("on"):
        return ""
    rows = state.get("rows", [])
    left = pending(state)
    lines = [f"MODO FOCUS ENCENDIDO ({len(rows) - len(left)} de {len(rows)} filas cumplidas). Plan: {state.get('plan', '')}. "
             "Tu trabajo es llevar las filas a verde; el modo se apaga solo cuando lo están. Estado: `claude-focus status`; "
             "medir: `claude-focus run`."]
    if not state.get("approved"):
        lines.append("La lista todavía no está aprobada por Martín: muéstrasela una vez (fila, frase suya, sección del plan) y, "
                     "con su sí, corre `claude-focus aprobar`.")
    for r in left[:12]:
        st = status_of(r)
        extra = r.get("espera") or r.get("limite") or r.get("pregunta") or ""
        lines.append(f"- [{LABEL[st]}] {r.get('id')}: {r.get('titulo', '')}" + (f" ({extra})" if extra else ""))
    if len(left) > 12:
        lines.append(f"- y {len(left) - 12} más: `claude-focus status`")
    if contract_changed(state):
        lines.append("LA LISTA DIFIERE DE LA QUE MARTÍN APROBÓ (filas agregadas, quitadas o con otra frase o sección). Averigua por "
                     "qué con `claude-focus status --cambios`. Si es un cambio de lo acordado, vuelve a la lista aprobada o "
                     "pregúntale en una línea; si es un arreglo que no cambia lo acordado, déjalo anotado con su razón.")
    return "\n".join(lines)


def _launched_this_turn(transcript_path):
    """True when the assistant launched an agent or a background command since the last row that opened a turn."""
    launched = False
    try:
        with open(transcript_path, encoding="utf-8", errors="replace") as f:
            for line in f:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("isSidechain"):
                    continue
                kind = row.get("type")
                if kind == "user":
                    origin = (row.get("origin") or {}).get("kind")
                    if row.get("isCompactSummary") or origin in ("human", "task-notification", "peer"):
                        launched = False
                elif kind == "assistant":
                    for b in (row.get("message") or {}).get("content") or []:
                        if isinstance(b, dict) and b.get("type") == "tool_use" and (
                                b.get("name") in ("Agent", "Task") or (b.get("input") or {}).get("run_in_background")):
                            launched = True
    except OSError:
        return True      # cannot read the transcript: do not refuse
    return launched


def stop(event):
    """(refuse, reason). Refuses only in focus mode, with an approved list, a red row with no declared wait or limit, and a turn
    that launched nothing in the background."""
    state = load(event.get("session_id"))
    if not state or not state.get("on") or not state.get("approved"):
        return False, ""
    red = [r for r in state.get("rows", []) if status_of(r) in ("red", "never")]
    if not red:
        return False, ""
    if _launched_this_turn(event.get("transcript_path") or ""):
        return False, ""
    names = ", ".join(str(r.get("id")) for r in red[:8])
    return True, (f"Modo focus: quedan {len(red)} filas en rojo sin espera ni límite declarado ({names}) y este turno no dejó nada "
                  "corriendo. Si cierras el turno ahora, nadie te despierta. Sigue con la que no depende de nada. Si una fila espera "
                  "algo que ya corre, decláralo: `claude-focus espera <id> --por \"<qué corre>\"`. Si la frena un límite que otro "
                  "tiene que levantar y lo mediste: `claude-focus limite <id> --dato \"<qué corriste y qué contestó>\"`. Si necesita "
                  "el criterio de Martín: `claude-focus pregunta <id> --texto \"<pregunta de una línea>\"`. Para apagar el modo con "
                  "filas rojas: `claude-focus off --razon \"...\"`.")
