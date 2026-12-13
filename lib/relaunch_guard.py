"""The same background command launched again and again without ever ending well: the session is told to split it.

Martín, 2026-12-13: his standing rule is that parts with no order between them run in parallel, and the rule in the context did
not prevent it once more. That day a session launched its full end-to-end rehearsal five times (17:53 to 19:05); each run showed
one failure and cost about 30 minutes. The night before, the same watcher failed five times in a row on one PR (04:37 to 05:10),
one rejected check per round. Building was parallel; finding the failures was serial.

The fact read here, from the transcript and never from a counter: a Bash call with run_in_background whose exact command was already
launched twice or more in this session, and none of those launches came back as completed with exit code 0 (the task notification
carries status and exit code; a launch with no notification was stopped or is still running, and does not count as a success).
On that launch PostToolUse adds one paragraph to the context. It blocks nothing.

SWITCH: the same file as the unattended gate, ~/.config/claude-account-router/unattended-gate (session ids, or `*`).
Fails open on any error of its own.
"""
import json
import re
import time
from datetime import datetime

import unattended_guard

NOTICE = (
    "MISMO COMANDO RELANZADO SIN TERMINAR BIEN: este comando en segundo plano ya se lanzó {n} veces en esta sesión ({when}) y "
    "ninguna terminó con salida 0. Relanzarlo entero muestra una falla por vuelta. Antes de la próxima vuelta: parte lo que "
    "recorre en tramos que no dependan entre sí y córrelos a la vez (por destino, por capa, por comprobación), para que todas las "
    "fallas que quedan salgan juntas. Si de verdad cada tramo depende del anterior, dile a Martín cuál depende de cuál. "
    "Regla suya del 2026-09-21: si no hay orden entre las partes, va en paralelo."
)
_ID = re.compile(r"<tool-use-id>([^<]+)</tool-use-id>")
_STATUS = re.compile(r"<status>([^<]+)</status>")
_EXIT = re.compile(r"exit code (\d+)")


def _local(ts):
    try:
        return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().strftime("%H:%M")
    except ValueError:
        return "?"


def history(transcript_path, command):
    """Earlier background launches of exactly this command: [(tool_use_id, hour, ended_well)] in order."""
    launches, good = [], set()
    with open(transcript_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if "run_in_background" not in line and "<task-notification>" not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("isSidechain"):
                continue
            content = (row.get("message") or {}).get("content")
            if row.get("type") == "assistant" and isinstance(content, list):
                for b in content:
                    if (b.get("type") == "tool_use" and b.get("name") == "Bash" and (b.get("input") or {}).get("run_in_background")
                            and str((b.get("input") or {}).get("command", "")).strip() == command):
                        launches.append((b.get("id"), _local(row.get("timestamp", ""))))
            elif row.get("type") == "user":
                text = content if isinstance(content, str) else " ".join(
                    b.get("text", "") for b in content or [] if isinstance(b, dict) and b.get("type") == "text")
                if "<task-notification>" in text:
                    i, s, e = _ID.search(text), _STATUS.search(text), _EXIT.search(text)
                    if i and s and s.group(1) == "completed" and (not e or e.group(1) == "0"):
                        good.add(i.group(1))
    return [(i, when, i in good) for i, when in launches]


def context(event):
    if event.get("hook_event_name") != "PostToolUse" or event.get("tool_name") != "Bash":
        return ""
    tool_input = event.get("tool_input") or {}
    if not tool_input.get("run_in_background"):
        return ""
    if not unattended_guard.enabled(event.get("session_id")):
        return ""
    command = str(tool_input.get("command", "")).strip()
    path = event.get("transcript_path") or ""
    if not command or not path:
        return ""
    past = history(path, command)
    current = event.get("tool_use_id")
    if current and not any(i == current for i, _, _ in past):
        past.append((current, time.strftime("%H:%M"), False))
    if len(past) < 3 or any(ok for _, _, ok in past):
        return ""
    return NOTICE.format(n=len(past), when=", ".join(w for _, w, _ in past[-6:]))
