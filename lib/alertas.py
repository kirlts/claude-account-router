"""Production alerts in the context of every session, whatever its account or folder.

The alerts are open GitHub issues with a label (default `alerta`) in the repository named in
~/.config/claude-account-router/alertas.conf (`repo OWNER/NAME`, optional `label NAME`). Without
that file nothing is shown. On 2026-12-10 one stayed open 3 h without any session seeing it,
because none read them.

  SessionStart (also after a compaction): the count and, for up to 10 issues, number, title and
  age, plus the command to list them. Nothing when there are none.
  UserPromptSubmit: only the issues this session has not seen yet. A session with no state of
  its own (started before this existed) gets the full list on its first prompt.

One `gh` call at most every 2 minutes for the whole machine (shared cache in ~/.cache), 3 s at
most. Fails open: no gh, no network, a timeout or any error adds nothing and leaves one line in
alertas.log. The session is never blocked.

Overrides: ALERTAS=0 or ~/.config/claude-account-router/no-alertas switch it off. ALERTAS_CONF,
ALERTAS_DIR, ALERTAS_GH, ALERTAS_REPO, ALERTAS_ETIQUETA, ALERTAS_TTL, ALERTAS_TIMEOUT (tests).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import time
from datetime import datetime

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
SHOWN_MAX = 10
TITLE_MAX = 140
SESSION_MAX_AGE = 14 * 86400
LOG_MAX = 512 * 1024


def _conf():
    """`repo OWNER/NAME` and `label NAME` from alertas.conf. No file, no repo: nothing to show."""
    conf = {}
    try:
        with open(os.environ.get("ALERTAS_CONF") or os.path.join(CONFIG, "alertas.conf"), encoding="utf-8") as f:
            for line in f:
                parts = line.split("#", 1)[0].split()
                if len(parts) == 2 and parts[0] in ("repo", "label"):
                    conf[parts[0]] = parts[1]
    except OSError:
        pass
    return conf


def _repo():
    return os.environ.get("ALERTAS_REPO") or _conf().get("repo")


def _label():
    return os.environ.get("ALERTAS_ETIQUETA") or _conf().get("label") or "alerta"


def _dir():
    return os.environ.get("ALERTAS_DIR") or os.path.join(HOME, ".cache", "claude-account-router", "alertas")


def _log(line):
    path = os.path.join(_dir(), "alertas.log")
    try:
        os.makedirs(_dir(), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _gh():
    explicit = os.environ.get("ALERTAS_GH")
    if explicit:
        return explicit
    # A hook may run with a PATH that lacks ~/.local/bin, where gh lives on this machine.
    return shutil.which("gh") or shutil.which("gh", path=os.path.join(HOME, ".local", "bin"))


def _fetch():
    """Open alert issues as a list of dicts, or None on any failure (logged)."""
    gh = _gh()
    if not gh:
        _log("gh falla: gh no está instalado")
        return None
    timeout = float(os.environ.get("ALERTAS_TIMEOUT") or 3)
    cmd = [gh, "issue", "list", "-R", _repo(), "--label", _label(), "--state", "open",
           "--json", "number,title,createdAt", "--limit", "100"]
    t0 = time.time()
    try:
        # Own process group, so a timeout ends gh and anything it started, and nothing else.
        p = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                             text=True, start_new_session=True)
    except OSError as e:
        _log(f"gh falla: {e}")
        return None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()
        _log(f"gh falla: sin respuesta en {timeout:g} s")
        return None
    if p.returncode != 0:
        last = ((err or "").strip().splitlines() or [""])[-1][:200]
        _log(f"gh falla: código {p.returncode}: {last}")
        return None
    try:
        issues = json.loads(out)
        issues = [{"number": int(i["number"]), "title": str(i.get("title") or ""),
                   "createdAt": str(i.get("createdAt") or "")} for i in issues]
    except (ValueError, TypeError, KeyError) as e:
        _log(f"gh falla: respuesta ilegible ({e})")
        return None
    _log(f"gh ok: {len(issues)} abiertas en {time.time() - t0:.1f} s")
    return issues


def open_alerts():
    """The shared cache when it is younger than the TTL, else one gh call. None on failure."""
    path = os.path.join(_dir(), "cache.json")
    ttl = float(os.environ.get("ALERTAS_TTL") or 120)
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
        if time.time() - float(cache["ts"]) < ttl:
            return cache.get("issues") if cache.get("ok") else None
    except (OSError, ValueError, KeyError, TypeError):
        pass
    issues = _fetch()
    try:
        # A failure is cached too: without network every prompt would otherwise wait the full timeout.
        _write_json(path, {"ts": time.time(), "ok": issues is not None, "issues": issues or []})
    except OSError:
        pass
    return issues


def _age(created):
    try:
        t = datetime.fromisoformat(created.replace("Z", "+00:00")).timestamp()
    except ValueError:
        return "antigüedad sin dato"
    m = max(0, int((time.time() - t) // 60))
    if m < 60:
        return f"hace {m} min"
    if m < 48 * 60:
        return f"hace {m // 60} h"
    return f"hace {m // 1440} d"


def _short(title):
    title = " ".join(title.split())
    return title if len(title) <= TITLE_MAX else title[:TITLE_MAX - 1].rstrip() + "…"


def _lines(issues):
    issues = sorted(issues, key=lambda i: i["number"], reverse=True)
    out = [f"#{i['number']} {_short(i['title'])} ({_age(i['createdAt'])})" for i in issues[:SHOWN_MAX]]
    if len(issues) > SHOWN_MAX:
        out.append(f"y {len(issues) - SHOWN_MAX} más")
    out.append(f"Ver: gh issue list -R {_repo()} --label {_label()}")
    return out


def _session_path(session):
    return os.path.join(_dir(), "sesiones", re.sub(r"[^A-Za-z0-9_.-]", "_", session) + ".json")


def _prune_sessions():
    d = os.path.join(_dir(), "sesiones")
    try:
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if time.time() - os.path.getmtime(p) > SESSION_MAX_AGE:
                os.remove(p)
    except OSError:
        pass


def context(event):
    """Text to add to the session's context, or None."""
    if os.environ.get("ALERTAS", "1") == "0" or os.path.exists(os.path.join(CONFIG, "no-alertas")):
        return None
    name = event.get("hook_event_name")
    if name not in ("SessionStart", "UserPromptSubmit") or not _repo():
        return None
    issues = open_alerts()
    if issues is None:
        return None
    session = str(event.get("session_id") or "")
    state = _session_path(session) if session else None
    seen = None
    if state and name == "UserPromptSubmit":
        try:
            with open(state, encoding="utf-8") as f:
                seen = set(json.load(f))
        except (OSError, ValueError, TypeError):
            seen = None
    current = {i["number"] for i in issues}
    if state:
        try:
            _write_json(state, sorted(current | (seen or set())))
            if name == "SessionStart":
                _prune_sessions()
        except OSError:
            pass
    if seen is None:  # SessionStart, or a prompt of a session that has not seen any list yet
        if not issues:
            return None
        return "\n".join([f"Alertas de producción abiertas: {len(issues)} (issues con etiqueta {_label()} en {_repo()})."]
                         + _lines(issues))
    new = [i for i in issues if i["number"] not in seen]
    if not new:
        return None
    head = "Alerta de producción nueva" if len(new) == 1 else f"Alertas de producción nuevas: {len(new)}"
    return "\n".join([f"{head}. Abiertas en total: {len(issues)} (issues con etiqueta {_label()} en {_repo()})."]
                     + _lines(new))


if __name__ == "__main__":
    import sys
    if not _repo():
        print(f"Sin repositorio: falta {os.path.join(CONFIG, 'alertas.conf')}")
        sys.exit(1)
    text = context({"hook_event_name": "SessionStart", "session_id": ""})
    print(text or "Sin alertas de producción abiertas.")
    sys.exit(0)
