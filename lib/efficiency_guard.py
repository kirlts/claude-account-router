"""Ready steps of the session's route, and the efficiency question, handed to the session as context. It blocks nothing.

The model waits for what it does not need; on 2026-11-18 a round of judges waited about 45 minutes
for a battery it did not need. bin/ruta records each step, what it depends on and the datum it
takes; when Martín writes, the session is told which steps are ready. Judgment stays with it.
"""
import glob
import json
import os
import re
import sys
import time
from datetime import datetime, timedelta

HOME = os.path.expanduser("~")
sys.path.insert(0, os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bin"))


def _now():
    return float(os.environ.get("RUTA_AHORA") or time.time())


def _route(session):
    import importlib.machinery, importlib.util
    p = os.path.join(os.path.dirname(os.path.dirname(os.path.realpath(__file__))), "bin", "ruta")
    loader = importlib.machinery.SourceFileLoader("ruta_mod", p)
    spec = importlib.util.spec_from_loader("ruta_mod", loader)
    m = importlib.util.module_from_spec(spec)
    loader.exec_module(m)
    return m, m.load(session)










READY_MSG = ("Blocked: {steps} has every dependency done and did not start. It does not depend on what you are "
             "waiting for: start it now (`ruta inicia <id>`). If a real limit stops it, declare it with the measurement: "
             "`ruta limite <id> --dato \"<free memory or quota reset, with the number>\"`.")


def check(event):
    """Never blocks. Kept so the dispatcher's call stays valid.

    2026-11-18: refusing the end of a turn because a declared step was ready is a hook for a
    preference, not for a rule without exceptions (Claude Code best practices: «if you have hooks
    for things that are only preferences, delete them and let Claude decide»; Anthropic's
    constitution: rules make sense when errors are severe, judgment is not robust or there is room
    for manipulation). Ready steps now reach the session as context (`ready_context`)."""
    return 0, ""


def ready_context(session):
    """One line for the prompt context: the steps of this session's route that are ready to start."""
    try:
        mod, d = _route(session)
        r = mod.ready(d)
    except SystemExit:
        return ""
    return ("Pasos de tu ruta listos para arrancar (sus dependencias terminaron): " + ", ".join(r) + ".") if r else ""


# --- The efficiency question -------------------------------------------------------------------------------------------------
# Martín, 2026-12-13: «si este modo de fallo es tan común, donde la inteligencia artificial simplemente no está pensando en si
# es que está trabajando de forma eficiente o no, y deja que pasen horas con una forma de trabajo súper estúpida y en serie…
# ¿qué tal un hook?… una pregunta casi retórica… ¿estás trabajando de manera eficiente? Justifícalo».
# That day his own question («¿existe una forma más eficiente?») produced three shortcuts in two minutes, twice, from sessions
# that had the parallelism rule loaded for hours. The rule in the context did not make them look; the question did.
#
# The fact read here, from the transcript and never from a counter: the session is being woken by something that is not Martín
# (a task notification or a message from another session), and its previous turn launched nothing new (no agent, no background
# command): it is waiting. The question is asked once per stretch of waiting: a message from Martín, a compaction or a new
# launch opens a new stretch. It is also asked after every compaction. It judges no text and blocks nothing.
#
# SWITCH: ~/.config/claude-account-router/efficiency-question (session ids, one per line, or `*`). Fails open.

QUESTION_MARK = "¿ESTÁS TRABAJANDO DE LA FORMA MÁS EFICIENTE?"
QUESTION = (
    QUESTION_MARK + " Justifícalo antes de seguir, con hechos de esta sesión. {why} Contesta estas cuatro para ti, no para Martín: "
    "(1) ¿Qué de lo que falta no depende de lo que estás esperando? Eso se lanza en este turno. "
    "(2) ¿Qué tienes en fila que puede ir junto: varios arreglos en una sola entrega, varias pruebas a la vez, una espera que "
    "puede vigilar un guion de fondo? "
    "(3) ¿Qué paso que espera la salida de otro se puede probar ya con esa salida armada a mano? "
    "(4) Mientras esperas, ¿qué puedes revisar para asegurar que lo que esperas va según el plan y según la intención "
    "original del encargo? Relee el encargo con las palabras de Martín y contrasta contra eso el plan, el código y los "
    "guiones: lo que se ordenó y no se hizo, lo que se agregó sin que él lo dijera, la hora que diste y la que de verdad sale. "
    "Si alguna da algo, hazlo ahora y no lo anuncies. Si las cuatro dan nada, nombra de qué depende cada cosa pendiente y sigue. "
    "A Martín solo le llega la hora si cambió."
)
WHY_WAIT = "Tu turno anterior no lanzó nada nuevo y te despierta un resultado, no Martín: estás esperando."
WHY_COMPACT = "Acabas de compactar: el plan de trabajo que traías se resumió y conviene mirarlo de nuevo entero."
QUESTION_SWITCH = os.environ.get("EFFICIENCY_QUESTION_SWITCH") or os.path.join(
    HOME, ".config", "claude-account-router", "efficiency-question")


def question_enabled(session):
    try:
        ids = [l.strip() for l in open(QUESTION_SWITCH, encoding="utf-8") if l.strip() and not l.startswith("#")]
    except OSError:
        return False
    return "*" in ids or (bool(session) and session in ids)


def waiting(transcript_path, replay=False):
    """(should ask now, hours at which it would have been asked).

    Live: «asked» is read from the injected contexts recorded in the transcript. Replay: it is simulated, to measure the
    question against a past session."""
    asked = launched = had_assistant = False
    prev_launched, fired = True, []
    with open(transcript_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("isSidechain"):
                continue
            kind = row.get("type")
            if kind == "attachment":
                if not replay and QUESTION_MARK in line:
                    asked = True
                continue
            if kind == "assistant":
                had_assistant = True
                for b in (row.get("message") or {}).get("content") or []:
                    if isinstance(b, dict) and b.get("type") == "tool_use" and (
                            b.get("name") in ("Agent", "Task") or (b.get("input") or {}).get("run_in_background")):
                        launched, asked = True, False
                continue
            if kind != "user":
                continue
            origin = (row.get("origin") or {}).get("kind")
            if row.get("isCompactSummary") or origin == "human":
                asked, launched, had_assistant, prev_launched = False, False, False, True
                continue
            if origin not in ("task-notification", "peer"):
                continue
            if had_assistant:
                prev_launched, launched, had_assistant = launched, False, False
            if replay and not prev_launched and not asked:
                asked = True
                fired.append(row.get("timestamp", ""))
    if had_assistant:
        prev_launched = launched
    return (not prev_launched and not asked), fired


def question_context(event):
    """The question, when the session is waiting or has just compacted. Empty otherwise."""
    session = str(event.get("session_id") or "")
    if not question_enabled(session):
        return ""
    name = event.get("hook_event_name")
    if name == "SessionStart":
        return QUESTION.format(why=WHY_COMPACT) if event.get("source") == "compact" else ""
    if name != "UserPromptSubmit":
        return ""
    prompt = str(event.get("prompt") or "").lstrip()
    if not (prompt.startswith("<task-notification>") or "<cross-session-message" in prompt[:400]
            or prompt.startswith("Another Claude session sent a message")):
        return ""
    path = event.get("transcript_path") or ""
    if not path or not os.path.exists(path):
        return ""
    ask, _ = waiting(path)
    return QUESTION.format(why=WHY_WAIT) if ask else ""
