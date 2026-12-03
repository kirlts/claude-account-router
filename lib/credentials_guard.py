"""Two locks in one hook: personal credentials of the person, and real calls to an AI provider.

(a) Personal credentials. A session never reads or uses the person's own credentials: the Supabase
    personal token, the GitHub CLI hosts file, the held-recipients list, the SSH directory (keys
    included) and the profiles of the installed browsers (cookies, saved logins, keys). The tokens
    that live in ~/.claude/ exist for sessions and are not covered. Judged from the command text
    (quotes and backslashes folded away, so "~/.ss""h" is seen as ~/.ssh) and from the text of the
    scripts the command runs. The Read, Grep, Glob and LS tools are judged by their path. No exception.

(b) Real AI calls. A command or a script that calls api.openai.com, api.anthropic.com or the platform's
    /functions/v1/model-provider-bridge spends money on the person's account. A segment that only
    searches, prints or versions text (grep, cat, echo, git...) is not a call. Exception: the command
    carries the marker AI_REAL_CALL=1 (an environment assignment in front of the command), honored
    once per session like RESEND_E2E_SEND in resend_guard; the second marked command is refused.

Nothing is run. CREDENTIALS_GUARD=0 and AI_CALL_GUARD=0 in the hook's environment switch each lock off.
"""
import os
import re
import shlex

STATE_DIR = os.environ.get("AI_CALL_GUARD_DIR") or os.path.expanduser("~/.cache/okos/ai-real-call")
MAX_FILE = 400_000

# ---------------------------------------------------------------- (a) credentials
_BROWSERS = (
    r"google-chrome[\w-]*|chromium[\w-]*|BraveSoftware|microsoft-edge[\w-]*|vivaldi[\w-]*|opera[\w-]*|"
    r"Google/Chrome|Mozilla/Firefox"
)
CREDENTIALS = re.compile(
    r"(?<![\w.-])\.supabase(?![\w-])"                                   # directory of access-token
    r"|\.config/gh(?![\w-])"                                 # hosts.yml
    r"|destinos-reten" r"idos"                               # the held-recipients list
    r"|(?<![\w.-])\.ssh(?![\w-])"                                       # keys, config, known_hosts
    r"|(?<![\w-])id_(?:rsa|ed25519|ecdsa|dsa)(?![\w-])"      # a key named without its directory
    r"|\.config/(?:" + _BROWSERS + r")(?![\w-])"
    r"|(?<![\w.-])\.mozilla(?![\w-])"
    r"|snap/(?:chromium|firefox|brave)(?![\w-])"
    r"|\.var/app/(?:org\.mozilla\.firefox|com\.google\.Chrome|org\.chromium\.Chromium|com\.brave\.Browser)"
    r"|Login Data|cookies\.sqlite|logins\.json|key4\.db"
    # a glob that reaches a protected directory: ~/.ss*, $HOME/.supa?*
    r"|(?:~|\$\{?HOME\}?|/home/[^/\s]+|/root)/\.(?:s|ss|su|sup|supa|supab|supaba|supabas|g|c|ch|chr|m|moz)?[*?\[]"
    # commands that print a credential without naming a path
    r"|\bgh\s+auth\s+token\b|\bgh\s+auth\s+status\b[^;&|\n]*\s(?:-t|--show-token)\b",
    re.I,
)
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "NotebookRead"}

MESSAGE_CREDENTIALS = (
    "Blocked: this call reads or uses a personal credential of Martín ({what}).\n"
    "Sessions work with the tokens of ~/.claude/ (watchdog-supabase-token, vercel-project-token, ...), which exist "
    "for them. The Supabase personal token, the GitHub CLI login, the SSH keys, the held-recipients list and the "
    "browser profiles are his and do not leave his hands.\n"
    "If the task needs one of them, say which and why in the report and Martín runs it himself."
)

# ---------------------------------------------------------------- (b) real AI calls
AI_HOST = re.compile(
    r"api\.openai\.com|api\.anthropic\.com|functions/v1/model-provider-bridge"
    r"|functions\s+invoke\s+['\"]?model-provider-bridge"
    r"|functions\.invoke\(\s*['\"]model-provider-bridge",
    re.I,
)
MARKER = re.compile(r"(?:^|[\s;&|(])AI_REAL_CALL=1(?=\s|$)")
# Commands whose segment only searches, prints, versions or lists text: naming the host there is no call.
NONCALL = {
    "grep", "egrep", "fgrep", "rg", "ugrep", "ag", "cat", "bat", "echo", "printf", "head", "tail", "less", "more",
    "wc", "ls", "find", "diff", "file", "stat", "git", "sed", "awk", "tee", "cp", "mv", "rm", "mkdir", "touch",
    "chmod", "test", "[", "true", "false", "cd", "export", "set", "unset", "read", "sort", "uniq", "cut", "tr",
    "jq", "yq", "xxd", "md5sum", "sha256sum", "gh", "dig", "nslookup", "host",
}
WRAPPERS = {"env", "sudo", "time", "nohup", "command", "exec", "nice", "stdbuf", "setsid", "builtin"}
INTERPRETERS = re.compile(
    r"^(?:bash|sh|zsh|dash|ksh|python[\d.]*|pypy[\d]*|node|nodejs|deno|bun|ruby|perl|php|tsx|ts-node|source|\.)$"
)

MESSAGE_AI = (
    "Blocked: this call reaches a real AI provider ({where}).\n"
    "Each call spends money on the person's account (the local script that called the production bridge spent about "
    "9 USD). Tests use a fake model or a recorded response; no session needs the real one to check its own code.\n"
    "Only a deliberate real-model check may call, once per session: put AI_REAL_CALL=1 in front of that one command."
)


def _fold(text):
    """The text without quotes and backslashes, so concatenated strings read as one."""
    return re.sub(r"[\\'\"]", "", text)


def _segments(command):
    """Command segments split on ; & | and newlines outside quotes; a here-document body stays with its command."""
    lines, i, joined = command.split("\n"), 0, []
    while i < len(lines):
        line = lines[i]
        i += 1
        m = re.search(r"<<-?\s*['\"]?([A-Za-z_]\w*)['\"]?", line)
        if m:
            end, body = m.group(1), []
            while i < len(lines) and lines[i].strip() != end:
                body.append(lines[i])
                i += 1
            i += 1
            line = line + " " + " ".join(body)
        joined.append(line)
    out, buf, quote, esc = [], [], None, False
    for line in joined:
        for ch in line + "\n":
            if esc:
                buf.append(ch)
                esc = False
            elif ch == "\\" and quote != "'":
                buf.append(ch)
                esc = True
            elif quote:
                buf.append(ch)
                if ch == quote:
                    quote = None
            elif ch in "'\"":
                quote = ch
                buf.append(ch)
            elif ch in ";&|\n":
                out.append("".join(buf))
                buf = []
            else:
                buf.append(ch)
    out.append("".join(buf))
    return [s.strip() for s in out if s.strip()]


def _words(segment):
    try:
        return shlex.split(segment, comments=False, posix=True)
    except ValueError:
        return segment.split()


def _command_word(words):
    """Index of the command word: past assignments, wrappers and their options."""
    i = 0
    while i < len(words):
        w = words[i]
        if re.match(r"^[A-Za-z_]\w*=", w) or os.path.basename(w) in WRAPPERS or (w.startswith("-") and i):
            i += 1
            continue
        return i
    return None


def _executed_files(command):
    """(name, text) of the existing script files the command runs: an interpreter's file arguments, a sourced
    file, or a path used as the command. A file given to cat or grep is data, not something that runs."""
    out = []
    for seg in _segments(command):
        words = _words(seg)
        idx = _command_word(words)
        if idx is None:
            continue
        cmd = words[idx]
        cands = []
        if INTERPRETERS.match(os.path.basename(cmd)):
            cands = [w for w in words[idx + 1:idx + 8] if not w.startswith("-")]
        elif "/" in cmd or cmd.startswith("."):
            cands = [cmd]
        for w in cands:
            p = os.path.expanduser(w)
            try:
                if os.path.isfile(p) and os.path.getsize(p) <= MAX_FILE:
                    with open(p, encoding="utf-8", errors="replace") as fh:
                        out.append((w, fh.read()))
            except OSError:
                pass
    return out


def _credential_in(text):
    m = CREDENTIALS.search(text) or CREDENTIALS.search(_fold(text))
    return m.group(0) if m else None


def _is_ai_call(command):
    """True when a segment of the command, outside the read-only commands, names a provider endpoint."""
    for seg in _segments(command):
        if not (AI_HOST.search(seg) or AI_HOST.search(_fold(seg))):
            continue
        words = _words(seg)
        idx = _command_word(words)
        if idx is not None and os.path.basename(words[idx]) in NONCALL:
            continue
        return True
    return False


def _claim(session):
    """True when this session has not used its one marked call yet; records the use."""
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session or "no-session")
    path = os.path.join(STATE_DIR, safe)
    os.makedirs(STATE_DIR, exist_ok=True)
    try:
        fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
    except FileExistsError:
        return False
    os.close(fd)
    return True


def _tool_path_text(inp):
    return " ".join(str(inp.get(k) or "") for k in ("file_path", "path", "notebook_path", "pattern", "glob"))


def refuse(event):
    """(status, message) for a PreToolUse event: 2 for a credential or an unmarked real AI call, else 0."""
    try:
        if event.get("hook_event_name") != "PreToolUse":
            return 0, ""
        tool = event.get("tool_name")
        inp = event.get("tool_input") or {}
        if not isinstance(inp, dict):
            return 0, ""
        if tool in READ_TOOLS:
            if os.environ.get("CREDENTIALS_GUARD") == "0":
                return 0, ""
            what = _credential_in(_tool_path_text(inp))
            return (2, MESSAGE_CREDENTIALS.format(what=what)) if what else (0, "")
        if tool != "Bash":
            return 0, ""
        command = str(inp.get("command") or "")
        files = _executed_files(command)
        if os.environ.get("CREDENTIALS_GUARD") != "0":
            what = _credential_in(command)
            if not what:
                for name, text in files:
                    hit = _credential_in(text)
                    if hit:
                        what = "%s, in the script %s" % (hit, name)
                        break
            if what:
                return 2, MESSAGE_CREDENTIALS.format(what=what)
        if os.environ.get("AI_CALL_GUARD") != "0":
            where = None
            if _is_ai_call(command):
                where = "the command"
            else:
                for name, text in files:
                    if AI_HOST.search(text):
                        where = "the script " + name
                        break
            if where:
                if MARKER.search(command):
                    if _claim(str(event.get("session_id") or "")):
                        return 0, ""
                    return 2, MESSAGE_AI.format(where=where) + "\nThis session already used its one marked call."
                return 2, MESSAGE_AI.format(where=where)
        return 0, ""
    except Exception:
        return 0, ""
