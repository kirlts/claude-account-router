"""A session that works a whole context window without the person must have its end-to-end test before it launches more agents.

Martín, 2026-12-13: a session worked unattended for nine hours on a plan that had lost two steps of what he had dictated. Each stage
was checked against its own row and never against the whole route; the gap showed at 08:54. While he is in the conversation he is the
control, so nothing here acts then. The guard arms itself in one case, read from the transcript and never from a counter:

  the session's last compaction happened with no message of the person since the compaction before it (or since the start),
  and he has not written since.

That means the session worked a full window alone and has just forgotten it. While armed, PreToolUse refuses the Agent tool until the
session has recorded a run of its end-to-end test with `claude-e2e -- <command>`, and the first recorded run must have failed: a test
that passes before the work is done does not check what is missing. The session writes the test and goes on; it does not wait for
anyone. A message of the person disarms the guard.

After every compaction the recorded test and its last result go back into the context, armed or not.

What counts as the person: a transcript row of type user with origin.kind == "human". Agent notifications, hook feedback and
compaction summaries are user rows too and do not count. A compaction is a row with isCompactSummary.

SWITCH: off by default. ~/.config/claude-account-router/unattended-gate holds one session id per line, or `*` for every session
(UNATTENDED_GATE_FILE overrides it for tests). Fails open on any error of its own.
"""
import json
import os
import time

HOME = os.path.expanduser("~")
STATE_DIR = os.environ.get("UNATTENDED_STATE_DIR") or os.path.join(HOME, ".cache", "claude-tmp", "unattended")
AGENT_TOOLS = {"Agent", "Task"}

MESSAGE = (
    "Blocked: this session has worked a full context window without a message from the person and has no end-to-end test on record.\n"
    "{why}\n"
    "Before launching more agents: write ONE command that walks the whole route the person asked for, from the first step to the "
    "last, against what exists now, and exits non-zero while any step is missing. Take the route from what the person said in this "
    "session (read the transcript: {transcript}), not from the plan's stage table. Then record a run:\n"
    "    claude-e2e -- <command>\n"
    "It must fail on its first recorded run. After that, agents launch again. The work is finished when that command passes; "
    "any time you give the person comes from what the command still fails on. Do not wait for the person: write it and go on."
)


def _switch_file():
    return os.environ.get("UNATTENDED_GATE_FILE") or os.path.join(HOME, ".config", "claude-account-router", "unattended-gate")


def enabled(session_id):
    try:
        with open(_switch_file(), encoding="utf-8") as f:
            ids = {ln.strip() for ln in f if ln.strip() and not ln.startswith("#")}
    except OSError:
        return False
    return "*" in ids or str(session_id or "") in ids


def _sid(session_id):
    return "".join(c for c in str(session_id or "") if c.isalnum() or c == "-")


def record_path(session_id):
    return os.path.join(STATE_DIR, _sid(session_id) + ".json")


def record(session_id):
    try:
        with open(record_path(session_id), encoding="utf-8") as f:
            data = json.load(f)
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("runs") else None


def markers(transcript_path):
    """The session's rows that matter, in order: 'H' for a message of the person, 'C' for a compaction."""
    out = []
    with open(transcript_path, encoding="utf-8", errors="replace") as f:
        for line in f:
            if '"isCompactSummary"' not in line and '"human"' not in line:
                continue
            try:
                row = json.loads(line)
            except ValueError:
                continue
            if row.get("type") != "user" or row.get("isSidechain"):
                continue
            if row.get("isCompactSummary"):
                out.append("C")
            elif (row.get("origin") or {}).get("kind") == "human":
                out.append("H")
    return out


def armed(transcript_path):
    seq = markers(transcript_path)
    if "C" not in seq:
        return False
    last = len(seq) - 1 - seq[::-1].index("C")
    if "H" in seq[last + 1:]:  # the person wrote after the last compaction
        return False
    before = seq[:last]
    prev = len(before) - 1 - before[::-1].index("C") if "C" in before else -1
    return "H" not in before[prev + 1:]


def _verdict(rec):
    """'' when the record lets agents through, else why not."""
    if not rec:
        return "No run is recorded for this session."
    if not rec.get("failed_once") and not any(r.get("exit") for r in rec["runs"]):
        return ("The recorded test (`%s`) has never failed: it passed on its first run, so it does not check what is missing."
                % str(rec.get("command", ""))[:200])
    return ""


def refuse(event):
    if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") not in AGENT_TOOLS:
        return 0, ""
    sid = event.get("session_id")
    if not enabled(sid):
        return 0, ""
    path = event.get("transcript_path") or ""
    if not path or not armed(path):
        return 0, ""
    why = _verdict(record(sid))
    if not why:
        return 0, ""
    return 2, MESSAGE.format(why=why, transcript=path)


def context(event):
    """After a compaction: the recorded test and its last result; and, when armed with nothing recorded, what is owed."""
    if event.get("hook_event_name") != "SessionStart" or event.get("source") != "compact":
        return ""
    sid = event.get("session_id")
    if not enabled(sid):
        return ""
    rec = record(sid)
    if rec:
        last = rec["runs"][-1]
        when = time.strftime("%d-%m %H:%M", time.localtime(last.get("at", 0)))
        state = "PASSES" if last.get("exit") == 0 else "FAILS (exit %s)" % last.get("exit")
        tail = str(last.get("tail", "")).strip()[-400:]
        return ("END-TO-END TEST OF THIS SESSION (survives compactions): `%s`. Last run %s: %s.%s The work is finished when it passes; "
                "run it with `claude-e2e` (no arguments re-runs the recorded command)."
                % (str(rec.get("command", ""))[:300], when, state, ("\n" + tail) if tail and last.get("exit") else ""))
    path = event.get("transcript_path") or ""
    try:
        if path and armed(path):
            return MESSAGE.format(why="No run is recorded for this session.", transcript=path).replace("Blocked: this", "This", 1)
    except OSError:
        pass
    return ""
