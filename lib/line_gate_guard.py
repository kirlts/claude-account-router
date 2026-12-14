"""Line gate: while the release line of conversio-connect is not stable, no session puts a PR into its queue.

A PR enters the controller's queue when it is open and not a draft. While the line still restarts tests
(a merge, an `urgent` label or a new head re-arms the others) and drops healthy PRs as red (full disk, a
retired guard that fails under load), every PR a session opens costs every other PR a full retest and can
come back red for nothing. So while ~/.local/share/linea/release-line-safe-for-prs.sh exits non-zero this refuses,
for conversio-connect only:

- `gh pr create` without --draft
- `gh pr ready` (not `--undo`)
- `gh pr edit ... --add-label urgent`

A draft PR is still allowed: the work is pushed and visible, and it enters the queue later with `gh pr ready`.
Sessions that repair the line itself are listed in ~/.config/claude-account-router/line-gate-allow (one session
id per line). The guard is on only while ~/.config/claude-account-router/line-gate exists; `LINE_GATE=0` turns it off.
"""
import os
import shlex
import subprocess
import time

HOME = os.path.expanduser("~")
CONFIG = os.path.join(HOME, ".config", "claude-account-router")
REPO = "alanberstein1/conversio-connect"
CACHE_S = 60

MESSAGE = (
    "Refused by the line gate: {what}. The release line of conversio-connect is not stable yet "
    "({why}); a PR in the queue now restarts the tests of every other PR and can be set aside as red without "
    "a fault of its own. Open it as a draft (`gh pr create --draft ...`): the work is pushed and nothing waits on "
    "you. Put it in the queue with `gh pr ready <n>` once `~/.local/share/linea/release-line-safe-for-prs.sh` exits 0. "
    "Sessions that repair the line itself go in {allow}."
)


def _gate_file():
    return os.environ.get("LINE_GATE_FILE") or os.path.join(CONFIG, "line-gate")


def _allow_file():
    return os.environ.get("LINE_GATE_ALLOW") or os.path.join(CONFIG, "line-gate-allow")


def _script():
    return os.environ.get("LINE_GATE_SCRIPT") or os.path.join(HOME, ".local", "share", "linea", "release-line-safe-for-prs.sh")


def _cache_path():
    return os.environ.get("LINE_GATE_CACHE") or os.path.join(HOME, ".cache", "claude-account-router", "line-gate.cache")


def _stable():
    """(stable, why). Cached for CACHE_S seconds; an error running the script counts as not stable."""
    path = _cache_path()
    try:
        if time.time() - os.path.getmtime(path) < CACHE_S:
            with open(path, encoding="utf-8") as f:
                code, why = f.read().split("\n", 1)
            return code == "0", why.strip()
    except (OSError, ValueError):
        pass
    try:
        p = subprocess.run(["bash", _script()], capture_output=True, text=True, timeout=40)
        code, why = p.returncode, " ".join((p.stdout or p.stderr).split())[:300]
    except (OSError, subprocess.TimeoutExpired) as e:
        code, why = 1, f"the check did not run: {e.__class__.__name__}"
    try:
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w", encoding="utf-8") as f:
            f.write(f"{code}\n{why}")
    except OSError:
        pass
    return code == 0, why


def _allowed(session):
    try:
        with open(_allow_file(), encoding="utf-8") as f:
            return any(line.split("#", 1)[0].strip() == session for line in f if line.strip())
    except OSError:
        return False


def _in_repo(directory):
    try:
        p = subprocess.run(["git", "-C", directory, "remote", "-v"], capture_output=True, text=True, timeout=5)
        return REPO in p.stdout
    except (OSError, subprocess.TimeoutExpired):
        return False


def _targets_repo(words, directory):
    for k, a in enumerate(words):
        if a in ("-R", "--repo") and k + 1 < len(words):
            return REPO in words[k + 1]
        if a.startswith("--repo="):
            return REPO in a.split("=", 1)[1]
    return _in_repo(directory)


def _segments(command):
    out, cur = [], []
    try:
        lex = shlex.shlex(command, posix=True, punctuation_chars=";&|")
        lex.whitespace_split = True
        for tok in lex:
            if tok and set(tok) <= set(";&|"):
                if cur:
                    out.append(cur)
                cur = []
            else:
                cur.append(tok)
    except ValueError:
        return [command.split()]
    if cur:
        out.append(cur)
    return out


def _what(words, directory):
    # find "gh pr <verb>" anywhere in the segment (after env assignments, timeout, etc.)
    for i in range(len(words) - 2):
        if os.path.basename(words[i]) == "gh" and words[i + 1] == "pr":
            verb, rest = words[i + 2], words[i + 3:]
            if verb == "create" and not any(a in ("--draft", "-d") or a.startswith("--draft=") for a in rest):
                return "gh pr create without --draft" if _targets_repo(rest, directory) else None
            if verb == "ready" and "--undo" not in rest:
                return "gh pr ready" if _targets_repo(rest, directory) else None
            if verb == "edit":
                for k, a in enumerate(rest):
                    val = rest[k + 1] if a == "--add-label" and k + 1 < len(rest) else (
                        a.split("=", 1)[1] if a.startswith("--add-label=") else None)
                    if val and "urgent" in [v.strip() for v in val.split(",")]:
                        return "gh pr edit --add-label urgent" if _targets_repo(rest, directory) else None
    return None


def refuse(event):
    """(status, message) for a PreToolUse event: 2 when the command would put a PR into the queue too early."""
    try:
        if os.environ.get("LINE_GATE", "1") == "0" or not os.path.exists(_gate_file()):
            return 0, ""
        if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") != "Bash":
            return 0, ""
        inp = event.get("tool_input") or {}
        command = str(inp.get("command") or "") if isinstance(inp, dict) else ""
        if "gh" not in command or " pr " not in f" {command} ":
            return 0, ""
        if _allowed(str(event.get("session_id") or "")):
            return 0, ""
        cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
        what = None
        for seg in _segments(command):
            what = _what(seg, cwd)
            if what:
                break
        if not what:
            return 0, ""
        stable, why = _stable()
        if stable:
            return 0, ""
        return 2, MESSAGE.format(what=what, why=why or "release-line-safe-for-prs.sh exits non-zero", allow=_allow_file())
    except Exception:
        return 0, ""
