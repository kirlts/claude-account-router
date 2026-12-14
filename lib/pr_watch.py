"""The fate of the pull requests a session opened, told to the session by a hook, never left to its memory.

The platform repository publishes through a release controller: a PR that is open and not a draft enters a merge
queue; the controller tests it on a cloud machine and either merges it (merge commit by the controller's token) or
sets it aside with a PR comment that starts with

  Merge queue: set aside at <sha>. <reason text> Push a new commit to enter the queue again.

Nothing tells the session that opened the PR, and an unattended session forgets to look (Martín's rule: never rely on a
session remembering). This module does both halves.

Tracking (PostToolUse of Bash). The command or its output shows the session created or pushed a PR: `gh pr create`
printing a https://github.com/OWNER/NAME/pull/N URL, `gh pr ready N`, `gh pr edit N` (number or URL; with neither, the URL
in the output; the repository from --repo/-R, else the URL, else the origin remote of the call's cwd). The pair
(repo, number) goes to the session's state file, ~/.cache/claude-tmp/pr-watch/<session_id>.json. No other module of this
repository detects PRs (captura-gancho.py of kb-okos reads transcripts after the fact, for another purpose).

Reading (UserPromptSubmit, SessionStart, PostToolUse). For each tracked PR, two `gh api -i` reads with If-None-Match, the
ETag and body cached per PR (a 304 costs nothing against the API limit): GET repos/R/pulls/N (state, merged, merged_at,
draft, head sha, title) and GET repos/R/issues/N/comments (the latest «Merge queue: set aside at <sha>.» comment whose sha
is the current head; a comment for an older sha is ignored, because a new commit re-enters the queue). With nothing
tracked there is no gh call at all. PostToolUse reads at most once every POLL_S seconds per session: the controller
decides once per tick (POLL_S = 20 in release-controller/relctl/controller.py), so asking more often finds nothing new.

Telling. Once per change, as additionalContext: set aside at a head sha, merged, closed without merging. A merged or
closed PR is dropped from tracking after it is told. Nothing new, nothing added.

Fails open: no gh, no network, a timeout or any error adds nothing and writes one line to pr-watch.log.
Switch off: PR_WATCH=0 or the file ~/.config/claude-account-router/no-pr-watch.
Overrides (tests): PR_WATCH_DIR, PR_WATCH_GH, PR_WATCH_TIMEOUT, PR_WATCH_MIN_INTERVAL.
`gh api` carries the credential; this module never reads or prints it.
"""
import json
import os
import re
import shutil
import subprocess
import time
from datetime import datetime

from okos_arranque import _chile
from okos_alertas import _kill, _parse, _write_json

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
POLL_S = 20  # the controller's own tick: release-controller/relctl/controller.py
DEFAULT_REPO = "alanberstein1/conversio-connect"
TITLE_MAX = 100
SESSION_MAX_AGE = 14 * 86400
LOG_MAX = 256 * 1024
PULL_URL = re.compile(r"https://github\.com/([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)/pull/(\d+)")
ASIDE = re.compile(r"\A\s*Merge queue: set aside at (\w+)\.\s*(.*?)\s*Push a new commit to enter the queue again\.",
                   re.S)


def _dir():
    return os.environ.get("PR_WATCH_DIR") or os.path.join(HOME, ".cache", "claude-tmp", "pr-watch")


def _log(line):
    path = os.path.join(_dir(), "pr-watch.log")
    try:
        os.makedirs(_dir(), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def _gh():
    explicit = os.environ.get("PR_WATCH_GH")
    if explicit:
        return explicit
    return shutil.which("gh") or shutil.which("gh", path=os.path.join(HOME, ".local", "bin"))


def disabled():
    return os.environ.get("PR_WATCH", "1") == "0" or os.path.exists(os.path.join(CONFIG, "no-pr-watch"))


# ---------------------------------------------------------------- reads with ETag

def _cache_path(repo, number, what):
    return os.path.join(_dir(), "cache", f"{re.sub(r'[^A-Za-z0-9_.-]', '_', repo)}-{int(number)}-{what}.json")


def _read_cache(path):
    try:
        with open(path, encoding="utf-8") as f:
            c = json.load(f)
        return c if c.get("etag") and "body" in c else {}
    except (OSError, ValueError, AttributeError):
        return {}


def _get(path_api, cache_file, timeout):
    """(status, headers, parsed JSON) of `gh api -i` with If-None-Match; a 304 answers with the cached body. None on failure."""
    gh = _gh()
    if not gh:
        _log("gh falla: gh no está instalado")
        return None
    cache = _read_cache(cache_file) if cache_file else {}
    cmd = [gh, "api", "-i", path_api]
    if cache:
        cmd += ["-H", f"If-None-Match: {cache['etag']}"]
    try:
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
    except OSError as e:
        _log(f"gh falla: {e}")
        return None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(p)
        _log(f"gh falla: {path_api}: sin respuesta en {timeout:g} s")
        return None
    parsed = _parse(out or "")
    if not parsed:
        last = ((err or "").strip().splitlines() or [""])[-1][:200]
        _log(f"gh falla: {path_api}: código {p.returncode}: {last}")
        return None
    status, headers, body = parsed
    if status == 304 and cache:
        return 200, headers, cache["body"]
    if status != 200:
        _log(f"gh falla: {path_api}: HTTP {status}")
        return None
    try:
        data = json.loads(body)
    except ValueError as e:
        _log(f"gh falla: {path_api}: respuesta ilegible ({e})")
        return None
    if cache_file and headers.get("etag"):
        try:
            _write_json(cache_file, {"etag": headers["etag"], "body": data})
        except OSError:
            pass
    return status, headers, data


def _timeout():
    return float(os.environ.get("PR_WATCH_TIMEOUT") or 3)


def comments(repo, number, timeout):
    """The PR's issue comments (the last page when there are more than 100), or None on failure."""
    r = _get(f"repos/{repo}/issues/{number}/comments?per_page=100", _cache_path(repo, number, "comments"), timeout)
    if r is None or not isinstance(r[2], list):
        return None
    last = re.search(r'<[^>]*[?&]page=(\d+)[^>]*>;\s*rel="last"', r[1].get("link", ""))
    if last and int(last.group(1)) > 1:  # comments are oldest first: the newest are on the last page
        page = _get(f"repos/{repo}/issues/{number}/comments?per_page=100&page={last.group(1)}", None, timeout)
        if page is not None and isinstance(page[2], list):
            return page[2]
    return r[2]


def status(repo, number, timeout=None):
    """The PR's present fact: {title, state: open|merged|closed, merged_at, draft, head, aside: reason|None}, or None on failure."""
    timeout = timeout or _timeout()
    r = _get(f"repos/{repo}/pulls/{number}", _cache_path(repo, number, "pull"), timeout)
    if r is None or not isinstance(r[2], dict):
        return None
    pr = r[2]
    head = ((pr.get("head") or {}).get("sha") or "")
    state = "merged" if pr.get("merged") or pr.get("merged_at") else ("closed" if pr.get("state") == "closed" else "open")
    out = {"title": " ".join((pr.get("title") or "").split())[:TITLE_MAX], "state": state,
           "merged_at": pr.get("merged_at") or "", "draft": bool(pr.get("draft")), "head": head, "aside": None}
    if state == "open" and head:
        cs = comments(repo, number, timeout)
        if cs is None:
            return None
        for c in reversed(cs):  # the latest comment for the current head wins
            m = ASIDE.search(c.get("body") or "") if isinstance(c, dict) else None
            if m and len(m.group(1)) >= 7 and (head.startswith(m.group(1)) or m.group(1).startswith(head)):
                out["aside"] = " ".join(m.group(2).split())
                break
    return out


def key_of(st):
    """What changed, as a string: told once per distinct value."""
    if st["state"] != "open":
        return st["state"]
    return f"aside:{st['head']}" if st["aside"] is not None else "open"


def _label(repo, number):
    return f"PR {number}" if repo == DEFAULT_REPO else f"PR {repo}#{number}"


def _hhmm(iso):
    try:
        return f"{_chile(datetime.fromisoformat(iso.replace('Z', '+00:00')).timestamp()):%H:%M}"
    except ValueError:
        return "hora desconocida"


def line_of(repo, number, st):
    """The sentence for a PR whose key is not «open», or None."""
    who = _label(repo, number)
    title = f" ({st['title']})" if st["title"] else ""
    if st["state"] == "merged":
        return f"{who}{title}: fusionada a main a las {_hhmm(st['merged_at'])}."
    if st["state"] == "closed":
        return f"{who}: cerrada sin fusionar."
    if st["aside"] is not None:
        reason = st["aside"].rstrip(".") or "sin detalle"
        return (f"{who}{title}: apartada por la cola de publicación en {st['head'][:7]}: {reason}. "
                "Vuelve a la cola con un commit nuevo. Lee el detalle antes de arreglar: puede ser una falla del "
                "entorno y no de tu cambio.")
    return None


# ---------------------------------------------------------------- session state and tracking

def _state_path(session):
    return os.path.join(_dir(), "sesiones", re.sub(r"[^A-Za-z0-9_.-]", "_", session) + ".json")


def _load(session):
    try:
        with open(_state_path(session), encoding="utf-8") as f:
            s = json.load(f)
        if isinstance(s.get("prs"), dict):
            return s
    except (OSError, ValueError, AttributeError):
        pass
    return {"prs": {}, "last_read": 0}


def _save(session, state):
    _write_json(_state_path(session), state)


def _prune():
    d = os.path.join(_dir(), "sesiones")
    try:
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if time.time() - os.path.getmtime(p) > SESSION_MAX_AGE:
                os.remove(p)
    except OSError:
        pass


def _origin_repo(cwd):
    try:
        url = subprocess.run(["git", "-C", cwd, "remote", "get-url", "origin"], capture_output=True, text=True,
                             timeout=3).stdout.strip()
    except (OSError, subprocess.SubprocessError):
        return None
    m = re.search(r"github\.com[:/]([^/\s]+/[^/\s]+?)(?:\.git)?$", url)
    return m.group(1) if m else None


def _output_of(event):
    resp = event.get("tool_response")
    if isinstance(resp, dict):
        return "\n".join(str(resp.get(k) or "") for k in ("stdout", "output", "stderr", "content"))
    return resp if isinstance(resp, str) else ""


def detect(event):
    """[(repo, number)] of the PRs this Bash call created or touched, from its command and output."""
    command = (event.get("tool_input") or {}).get("command")
    if event.get("tool_name") != "Bash" or not isinstance(command, str):
        return []
    found = []
    output_urls = PULL_URL.findall(_output_of(event))
    for m in re.finditer(r"\bgh\s+pr\s+(create|ready|edit)\b([^;&|\n]*)", command):
        verb, rest = m.group(1), m.group(2)
        repo_flag = re.search(r"(?:--repo|-R)[=\s]+([A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+)", rest)
        arg = re.search(r"(?:^|\s)(?:https://github\.com/([^/\s]+/[^/\s]+)/pull/)?(\d+)(?=\s|$)", rest) if verb != "create" else None
        if arg:
            repo = (arg.group(1) or (repo_flag.group(1) if repo_flag else None)
                    or (output_urls[-1][0] if output_urls else None) or _origin_repo(event.get("cwd") or "."))
            if repo:
                found.append((repo, int(arg.group(2))))
        elif output_urls:
            found.append((output_urls[-1][0], int(output_urls[-1][1])))
    return list(dict.fromkeys(found))


def track(session, event):
    pairs = detect(event)
    if not pairs:
        return
    state = _load(session)
    for repo, n in pairs:
        state["prs"].setdefault(f"{repo}#{n}", {"repo": repo, "number": n, "told": ""})
        # A new push or `ready` can follow a told set-aside: the head sha in the key tells them apart.
    _save(session, state)
    _log(f"sigue {', '.join(f'{r}#{n}' for r, n in pairs)} (sesión {session[:8]})")


def context(event):
    """Text to add to the session's context, or None."""
    try:
        if disabled():
            return None
        name = event.get("hook_event_name")
        session = str(event.get("session_id") or "")
        if not session or name not in ("UserPromptSubmit", "SessionStart", "PostToolUse"):
            return None
        if name == "PostToolUse":
            track(session, event)
        state = _load(session)
        if not state["prs"]:
            return None
        interval = float(os.environ.get("PR_WATCH_MIN_INTERVAL") or POLL_S)
        if name == "PostToolUse" and time.time() - state.get("last_read", 0) < interval:
            return None
        state["last_read"] = time.time()
        lines = []
        for k, rec in list(state["prs"].items()):
            st = status(rec["repo"], rec["number"])
            if st is None:
                continue  # unknown: neither told nor dropped
            key = key_of(st)
            if key != "open" and key != rec.get("told"):
                lines.append(line_of(rec["repo"], rec["number"], st))
                rec["told"] = key
            if st["state"] != "open":
                del state["prs"][k]
        _save(session, state)
        _prune()
        return "\n".join(l for l in lines if l) or None
    except Exception as e:  # a hook never blocks the session
        _log(f"error: {e!r}")
        return None
