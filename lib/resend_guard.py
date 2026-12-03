"""Refuses a POST to the email provider's send API (api.resend.com/emails, /emails/batch) made from a session.

43 of 365 provider sends between 2026-11-18 and 2026-12-03 were session scripts mailing the inbound
domain to itself to act as a hospital writing to a test space. The inbound path is tested by delivering
a signed event straight to the function (scripts/simulate-inbound-email.mjs in the platform repository),
which uses no provider quota. A GET stays allowed: listing, reading and the quota watch need it.

Judged from the command text, and from the text of the script files the command runs, never by running
anything. A command that runs the simulator never names the provider's API, so it is not touched.

Exception for the end-to-end test: the command carries the marker RESEND_E2E_SEND=1 (an environment
assignment in front of the command), and the marker is honored once per session; the second marked
command is refused. RESEND_POST_GUARD=0 in the hook's environment switches the guard off.
"""
import os
import re
import shlex

STATE_DIR = os.environ.get("RESEND_GUARD_DIR") or os.path.expanduser("~/.cache/okos/resend-e2e")

API = re.compile(r"api\.resend\.com/+emails", re.I)
MARKER = re.compile(r"(?:^|[\s;&|(])RESEND_E2E_SEND=1(?=\s|$)")
# What turns a call to the API into a POST: curl and wget options with a body, an explicit method, the
# request libraries of python and node, and the provider's own SDK.
POST = re.compile(
    r"(?:-X\s*|--request[=\s]+|method['\"]?\s*[:=(]\s*['\"]?)POST\b"
    r"|--data(?:-\w+)?\b|--json\b|--form\b|--upload-file\b|--post-(?:data|file)\b"
    r"|(?<![\w-])-(?:d|F|T)(?=[\s='\"@\w])"
    r"|\bpost\s*\(|[,(]\s*(?:data|json|body)\s*=|\bbody\s*:"
    r"|\bresend\.emails\.send\b|\bemails\.send\s*\(|\bbatch\.send\s*\(|\bnew\s+Resend\s*\(",
    re.I,
)
GET_FLAG = re.compile(r"(?<![\w-])(?:-G|--get)(?![\w-])")
MAX_FILE = 400_000

MESSAGE = (
    "Blocked: this call is a POST to the email provider's send API ({where}).\n"
    "Sessions do not send through the provider: it spends the shared quota, and a mail from the inbound domain to "
    "itself tests nothing the function does not already test.\n"
    "To test the email channel: node scripts/simulate-inbound-email.mjs in the platform repository, which delivers a "
    "signed event straight to the function (--dry-run prints it).\n"
    "Only the end-to-end test may send, once per session: put RESEND_E2E_SEND=1 in front of that one command."
)


def _files(command):
    """Existing script files the command names, as text (a command that runs a script hides its body)."""
    try:
        words = shlex.split(command, comments=False, posix=True)
    except ValueError:
        words = command.split()
    out = []
    for w in words[:60]:
        p = os.path.expanduser(w)
        try:
            if os.path.isfile(p) and os.path.getsize(p) <= MAX_FILE:
                with open(p, encoding="utf-8", errors="replace") as fh:
                    out.append((w, fh.read()))
        except OSError:
            pass
    return out


def _is_post(text):
    if not API.search(text) or not POST.search(text):
        return False
    # curl -G turns -d into a query string: a GET.
    if GET_FLAG.search(text) and not re.search(r"-X\s*POST|--request[=\s]+POST|\.post\s*\(|method\W+POST", text, re.I):
        return False
    return True


def _claim(session):
    """True when this session has not used its one marked send yet; records the use."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session or "no-session")
    path = os.path.join(STATE_DIR, safe)
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def refuse(event):
    """(status, message) for a PreToolUse event: 2 for a Bash command that POSTs to the send API, else 0."""
    try:
        if os.environ.get("RESEND_POST_GUARD") == "0":
            return 0, ""
        if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") != "Bash":
            return 0, ""
        inp = event.get("tool_input") or {}
        command = str(inp.get("command") or "") if isinstance(inp, dict) else ""
        where = None
        if _is_post(command):
            where = "the command"
        else:
            for name, text in _files(command):
                if _is_post(text):
                    where = "the script " + name
                    break
        if not where:
            return 0, ""
        if MARKER.search(command):
            if _claim(str(event.get("session_id") or "")):
                return 0, ""
            return 2, MESSAGE.format(where=where) + "\nThis session already used its one marked send."
        return 2, MESSAGE.format(where=where)
    except Exception:
        return 0, ""
