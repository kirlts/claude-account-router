"""Open production alerts in a session that named OKOS, checked at every user prompt and after every tool call.

Spec: DESPLIEGUE-ESPECIFICACION.md, section «Avisos e issues». A session working for an hour without messages
still learns of an alert, because PostToolUse asks too. Only sessions marked by okos_arranque (the first prompt
that named OKOS) are served; the detection is that module's own session mark, untouched.

  GET /repos/OWNER/NAME/issues?labels=alerta&state=open, through `gh api -i` with If-None-Match. The ETag and the
  body are cached; a 304 answer costs nothing against the API limit and the cached body is used.
  Each alert not yet shown to the session: number, title, since when, diagnostic command from the issue body.
  Alerts already shown and still open: one line with their numbers, only when the set of open alerts changed
  since the last injection to the session; an identical result is not injected.
  Issues labeled `aviso` (forgotten work: open PRs without movement, branches without PR, failed nightly
  tests; not urgent): a second request, same shape, and one more line with their numbers, apart from the
  alerts, under the same rule: injected when the set of open avisos changed since the last injection to that
  session (a new one, or one that closed), silent while identical. One session takes each aviso (agreement of
  2026-12-12: "Una sola sesión lo toma y lo cierra"): the first session that sees an aviso nobody holds posts one
  comment on the issue, `<!-- okos-aviso-taken session=ID host=HOST -->`, reads the comments oldest first and the
  first marker of a live session wins; the other sessions, on this or another machine, no longer get that aviso in
  their line. The comments of an aviso are read once per machine (cache in owners/N.json), never on every tool
  call; with nothing new there is no extra request. A marker of a session on this host is dead when its session
  file is gone or untouched for 24 h (each hook call touches it); a marker of another host is dead 24 h after
  its comment. A dead owner leaves the aviso takeable again. GitHub's `labels=a,b` is AND, not OR, and the search API has its own 30 per minute limit and
  no freshness guarantee, so the two labels go in two requests run at the same time (one latency, not two).
  Nothing open under either label: nothing is added.

`gh api` carries the credential itself; this module never reads or prints it. Fails open: no gh, no network, a
timeout or any error adds nothing and writes one line to okos-alertas.log. The session is never blocked.

Repository: `repo OWNER/NAME` of ~/.config/claude-account-router/okos-arranque.conf (the same file that
activates the session). Overrides: OKOS_ALERTAS=0 or ~/.config/claude-account-router/no-okos-alertas switch it
off; OKOS_ALERTAS_DIR (default ~/.cache/claude-tmp/okos-alertas), OKOS_ALERTAS_GH, OKOS_ALERTAS_REPO,
OKOS_ALERTAS_LABEL, OKOS_ALERTAS_AVISO_LABEL, OKOS_ALERTAS_TIMEOUT (tests).
"""
import json
import os
import re
import shutil
import socket
import signal
import subprocess
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone

import okos_arranque

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
TITLE_MAX = 140
COMMAND_MAX = 300
SESSION_MAX_AGE = 14 * 86400
LOG_MAX = 256 * 1024


def _dir():
    return os.environ.get("OKOS_ALERTAS_DIR") or os.path.join(HOME, ".cache", "claude-tmp", "okos-alertas")


def _log(line):
    path = os.path.join(_dir(), "okos-alertas.log")
    try:
        os.makedirs(_dir(), exist_ok=True)
        if os.path.exists(path) and os.path.getsize(path) > LOG_MAX:
            os.replace(path, path + ".1")
        with open(path, "a", encoding="utf-8") as f:
            f.write(f"{datetime.now().astimezone().isoformat(timespec='seconds')} {line}\n")
    except OSError:
        pass


def _gh():
    explicit = os.environ.get("OKOS_ALERTAS_GH")
    if explicit:
        return explicit
    return shutil.which("gh") or shutil.which("gh", path=os.path.join(HOME, ".local", "bin"))


def _repo():
    if os.environ.get("OKOS_ALERTAS_REPO"):
        return os.environ["OKOS_ALERTAS_REPO"]
    conf = okos_arranque._conf()
    return conf["repo"] if conf else None


def _kill(p):
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()


def _cache_path(label):
    return os.path.join(_dir(), "cache-" + re.sub(r"[^A-Za-z0-9_.-]", "_", label) + ".json")


def _read_cache(repo, label):
    try:
        with open(_cache_path(label), encoding="utf-8") as f:
            cache = json.load(f)
        if cache.get("repo") == repo and isinstance(cache.get("issues"), list) and cache.get("etag"):
            return cache
    except (OSError, ValueError, AttributeError):
        pass
    return {}


def _write_json(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    tmp = f"{path}.{os.getpid()}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False)
    os.replace(tmp, path)


def _parse(raw):
    """(status, headers lower-cased, body) from `gh api -i` output."""
    head, _, body = raw.replace("\r\n", "\n").partition("\n\n")
    lines = head.splitlines()
    m = re.match(r"HTTP/\S+\s+(\d+)", lines[0]) if lines else None
    if not m:
        return None
    headers = {}
    for line in lines[1:]:
        if ":" in line:
            k, v = line.split(":", 1)
            headers[k.strip().lower()] = v.strip()
    return int(m.group(1)), headers, body


def open_alerts(repo, label=None):
    """Open issues with the label, as a list of dicts, or None on failure. A 304 reuses the cached body."""
    gh = _gh()
    if not gh:
        _log("gh falla: gh no está instalado")
        return None
    label = label or os.environ.get("OKOS_ALERTAS_LABEL") or "alerta"
    cache = _read_cache(repo, label)
    cmd = [gh, "api", "-i", f"repos/{repo}/issues?labels={label}&state=open&per_page=100"]
    if cache:
        cmd += ["-H", f"If-None-Match: {cache['etag']}"]
    timeout = float(os.environ.get("OKOS_ALERTAS_TIMEOUT") or 3)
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
        _kill(p)
        _log(f"gh falla: sin respuesta en {timeout:g} s")
        return None
    parsed = _parse(out or "")
    if not parsed:
        last = ((err or "").strip().splitlines() or [""])[-1][:200]
        _log(f"gh falla: código {p.returncode}: {last}")
        return None
    status, headers, body = parsed
    if status == 304 and cache:
        _log(f"304 {label}: copia local vigente")
        return cache["issues"]
    if status != 200:
        _log(f"gh falla: HTTP {status}")
        return None
    try:
        issues = json.loads(body)
        if not isinstance(issues, list):
            raise ValueError("no es una lista")
    except ValueError as e:
        _log(f"gh falla: respuesta ilegible ({e})")
        return None
    issues = [{"number": i["number"], "title": i.get("title") or "", "created_at": i.get("created_at") or "",
               "body": i.get("body") or ""} for i in issues if isinstance(i, dict) and "number" in i
              and "pull_request" not in i]
    if headers.get("etag"):
        try:
            _write_json(_cache_path(label), {"repo": repo, "etag": headers["etag"], "issues": issues})
        except OSError:
            pass
    _log(f"200 {label}: {len(issues)} abiertas")
    return issues


def diagnostic(body):
    """The diagnostic command of an issue body: a «Diagnostic…» line with inline code or text, or the code block
    or first line under a «Diagnostic…» heading. None when the body declares none."""
    lines = (body or "").replace("\r\n", "\n").split("\n")
    for n, line in enumerate(lines):
        m = re.match(r"^\s*(?:#+\s*|[-*]\s*)?\**diagnostic(?:\s+command)?\**\s*:?\**\s*(.*)$", line, re.I)
        if not m:
            continue
        rest = m.group(1).strip()
        if rest:
            code = re.search(r"`([^`]+)`", rest)
            return (code.group(1) if code else rest)[:COMMAND_MAX]
        for nxt in lines[n + 1:]:
            nxt = nxt.strip()
            if not nxt or nxt.startswith("```"):
                continue
            return nxt.strip("`")[:COMMAND_MAX]
        return None
    return None


def _since(iso):
    try:
        t = datetime.fromisoformat(iso.replace("Z", "+00:00"))
    except ValueError:
        return "sin fecha"
    local = okos_arranque._chile(t.timestamp())
    return f"{local:%d-%m %H:%M} hora de Chile ({okos_arranque._ago(datetime.now(timezone.utc).timestamp() - t.timestamp())})"


def _state_path(session):
    return os.path.join(_dir(), "sesiones", re.sub(r"[^A-Za-z0-9_.-]", "_", session) + ".json")


def _shown(session):
    try:
        with open(_state_path(session), encoding="utf-8") as f:
            return {int(n) for n in json.load(f)}
    except (OSError, ValueError, TypeError):
        return set()


MARKER = re.compile(r"<!--\s*okos-aviso-taken\s+session=(\S+?)(?:\s+host=(\S+?))?\s*-->")
ALIVE_S = 24 * 3600


def _host():
    return os.environ.get("OKOS_ALERTAS_HOST") or socket.gethostname()


def _gh_call(args, what):
    """stdout of `gh api ...` or None; same limits as the issue reads (own process group, timeout)."""
    gh = _gh()
    if not gh:
        return None
    timeout = float(os.environ.get("OKOS_ALERTAS_TIMEOUT") or 3)
    try:
        p = subprocess.Popen([gh, "api", *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        _log(f"gh falla ({what}): {e}")
        return None
    try:
        out, err = p.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        _kill(p)
        _log(f"gh falla ({what}): sin respuesta en {timeout:g} s")
        return None
    if p.returncode != 0:
        _log(f"gh falla ({what}): código {p.returncode}: {((err or '').strip().splitlines() or [''])[-1][:200]}")
        return None
    return out


def _owners_path(number):
    return os.path.join(_dir(), "owners", f"{int(number)}.json")


def _read_markers(repo, number):
    """Markers of the issue's comments, oldest first, as [{session, host, created_at}], or None on failure."""
    out = _gh_call([f"repos/{repo}/issues/{number}/comments?per_page=100"], f"comentarios #{number}")
    try:
        comments = json.loads(out) if out is not None else None
        if not isinstance(comments, list):
            return None
    except ValueError:
        return None
    markers = []
    for c in comments:
        m = MARKER.search(c.get("body") or "") if isinstance(c, dict) else None
        if m:
            markers.append({"session": m.group(1), "host": m.group(2) or "", "created_at": c.get("created_at") or ""})
    try:
        _write_json(_owners_path(number), {"markers": markers})
    except OSError:
        pass
    _log(f"comentarios #{number}: {len(markers)} marcas")
    return markers


def _cached_markers(number):
    try:
        with open(_owners_path(number), encoding="utf-8") as f:
            m = json.load(f).get("markers")
        return m if isinstance(m, list) else None
    except (OSError, ValueError, AttributeError):
        return None


def _alive(marker):
    if marker.get("host") == _host():
        try:
            return time.time() - os.path.getmtime(okos_arranque._session_path(marker["session"])) < ALIVE_S
        except OSError:
            return False
    try:
        t = datetime.fromisoformat(marker["created_at"].replace("Z", "+00:00"))
        return time.time() - t.timestamp() < ALIVE_S
    except (ValueError, KeyError, AttributeError):
        return False


def _winner(markers):
    return next((m["session"] for m in markers if _alive(m)), None)


def mine(repo, session, avisos):
    """The avisos this session holds: the ones it already owns and the ones nobody holds (it takes them)."""
    keep = []
    for i in avisos:
        n = i["number"]
        markers = _cached_markers(n)
        if markers is None:  # first sight on this machine: the only read of this aviso's comments
            markers = _read_markers(repo, n)
            if markers is None:
                continue  # unknown: neither shown nor taken
        owner = _winner(markers)
        if owner is None:
            body = f"<!-- okos-aviso-taken session={session} host={_host()} -->\nTaken by a session, which resolves and closes it."
            if _gh_call([f"repos/{repo}/issues/{n}/comments", "-f", f"body={body}"], f"tomar #{n}") is None:
                continue
            markers = _read_markers(repo, n)  # the first marker of a live session wins, whoever posted first
            if markers is None:
                continue
            owner = _winner(markers)
        if owner == session:
            keep.append(i)
    return keep


def _forget_owners(open_numbers):
    d = os.path.join(_dir(), "owners")
    try:
        for name in os.listdir(d):
            if name.endswith(".json") and name[:-5].isdigit() and int(name[:-5]) not in open_numbers:
                os.remove(os.path.join(d, name))
    except OSError:
        pass


def _avisos_path(session):
    return os.path.join(_dir(), "sesiones", re.sub(r"[^A-Za-z0-9_.-]", "_", session) + ".avisos.json")


def _avisos_shown(session):
    """Numbers of the avisos of the last injection to this session, or None when there was none yet."""
    try:
        with open(_avisos_path(session), encoding="utf-8") as f:
            return {int(n) for n in json.load(f)}
    except (OSError, ValueError, TypeError):
        return None


def _prune_sessions():
    d = os.path.join(_dir(), "sesiones")
    try:
        for name in os.listdir(d):
            p = os.path.join(d, name)
            if time.time() - os.path.getmtime(p) > SESSION_MAX_AGE:
                os.remove(p)
    except OSError:
        pass


def open_both(repo):
    """(alerts, avisos), each a list or None on failure, fetched at the same time."""
    aviso_label = os.environ.get("OKOS_ALERTAS_AVISO_LABEL") or "aviso"
    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(open_alerts, repo)
        v = pool.submit(open_alerts, repo, aviso_label)
        return a.result(), v.result()


def render(issues, shown, avisos=None, avisos_changed=True):
    new = [i for i in issues or [] if i["number"] not in shown]
    # The repeat line only appears when the set of open alerts differs from the last injection to this
    # session (a new one, or one that closed); an identical result adds nothing.
    changed = {i["number"] for i in issues or []} != set(shown)
    old = [i for i in issues or [] if i["number"] in shown] if changed else []
    out = []
    for i in new:
        title = " ".join(i["title"].split())[:TITLE_MAX]
        cmd = diagnostic(i["body"])
        out.append(f"Alerta abierta #{i['number']}: {title}\n  Desde: {_since(i['created_at'])}\n"
                   f"  Diagnóstico: {cmd or 'el issue no declara comando'}")
    if old:
        out.append("Alertas ya mostradas y todavía abiertas: " + ", ".join(f"#{i['number']}" for i in old))
    if avisos and avisos_changed:
        out.append("Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): " + ", ".join(f"#{i['number']}" for i in avisos))
    return "\n".join(out)


def context(event):
    """Text to add to the session's context, or None."""
    try:
        if os.environ.get("OKOS_ALERTAS", "1") == "0" or os.path.exists(os.path.join(CONFIG, "no-okos-alertas")):
            return None
        if event.get("hook_event_name") not in ("UserPromptSubmit", "PostToolUse"):
            return None
        session = str(event.get("session_id") or "")
        # Same detection as okos_arranque: the session is marked by the first prompt that named OKOS.
        if not session or not os.path.exists(okos_arranque._session_path(session)):
            return None
        repo = _repo()
        if not repo:
            return None
        issues, avisos = open_both(repo)
        if issues is None and avisos is None:
            return None
        try:  # activity: a session that keeps working keeps its avisos
            os.utime(okos_arranque._session_path(session))
        except OSError:
            pass
        if avisos is not None:
            _forget_owners({i["number"] for i in avisos})
            avisos = mine(repo, session, avisos)
        shown = _shown(session)
        last_avisos = _avisos_shown(session)
        now_avisos = {i["number"] for i in avisos or []}
        # An empty set that was never injected is not a change; any other difference is.
        avisos_changed = now_avisos != (last_avisos if last_avisos is not None else set())
        text = render(issues, shown, avisos, avisos_changed)
        if avisos is not None:
            try:
                _write_json(_avisos_path(session), sorted(now_avisos))
            except OSError as e:
                _log(f"no se pudo guardar el estado de avisos: {e}")
        if issues is not None:  # a failed alerts read keeps what the session already saw
            try:  # only still-open alerts stay marked: one that closes and reopens shows in full again
                _write_json(_state_path(session), sorted({i["number"] for i in issues}))
                _prune_sessions()
            except OSError as e:
                _log(f"no se pudo guardar el estado de la sesión: {e}")
        return text or None  # nothing open: empty text, nothing added
    except Exception as e:  # a hook never blocks the session
        _log(f"error: {e!r}")
        return None


if __name__ == "__main__":
    repo = _repo()
    found, avisos = open_both(repo) if repo else (None, None)
    print(render(found, set(), avisos) if (found or avisos) else "Sin alertas ni avisos abiertos (o sin lectura posible; ver okos-alertas.log)")
