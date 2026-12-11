"""OKOS start-up context, loaded in a session from the first prompt that names OKOS, whatever its account or folder.

Martín, 2026-12-11: «cuando el primer mensaje mencione OKOS explícitamente […] ahí debería introducirse ese mecanismo que
va a durar por toda la sesión». A session can open in any folder of any profile, and the OKOS rules lived in per-folder
memories that do not cross: a session opened elsewhere started without them.

  UserPromptSubmit: the first prompt that matches the `activa` pattern marks the session and adds the block. Later
  prompts add nothing: the block is already in the transcript.
  SessionStart (compact, clear, resume) of a marked session: the block again, so it survives a compaction.

The block is one entry of the knowledge base, read from GitHub (`gh api`, the raw file on the default branch), stripped
of its metadata, plus one line with the time of the last commit under the base folder, so a stale base shows at start.
Declared in ~/.config/claude-account-router/okos-arranque.conf:

  repo OWNER/NAME
  base kb-okos/knowledge-base
  entrada kb-okos/knowledge-base/comprobado/<entry>.md
  tema <title of the entry, for the pointer to the full text>
  activa okos|ocos            # words, case-insensitive; «ocos» is how OKOS arrives by voice dictation

Without that file nothing happens. One fetch at most every 10 minutes for the whole machine (shared cache), 3 s at
most, both calls in parallel. On failure the last good copy is used and the block says how old it is; with no copy
at all, a two-line pointer to the entry. Fails open: never blocks the session.

Overrides: OKOS_ARRANQUE=0 or ~/.config/claude-account-router/no-okos-arranque switch it off. OKOS_ARRANQUE_CONF,
OKOS_ARRANQUE_DIR, OKOS_ARRANQUE_GH, OKOS_ARRANQUE_TTL, OKOS_ARRANQUE_TIMEOUT (tests).
"""
import json
import os
import re
import shutil
import signal
import subprocess
import time
import urllib.parse
from datetime import datetime

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
BLOCK_MAX = 4000  # Claude Code moves hook context over 10,000 characters to a file; the other hooks need room too
SESSION_MAX_AGE = 14 * 86400
LOG_MAX = 512 * 1024
TZ = "America/Santiago"


def _conf():
    conf = {}
    try:
        with open(os.environ.get("OKOS_ARRANQUE_CONF") or os.path.join(CONFIG, "okos-arranque.conf"), encoding="utf-8") as f:
            for line in f:
                line = line.split("#", 1)[0].strip()
                if " " in line:
                    key, value = line.split(None, 1)
                    if key in ("repo", "base", "entrada", "tema", "activa"):
                        conf[key] = value.strip()
    except OSError:
        pass
    return conf if all(conf.get(k) for k in ("repo", "base", "entrada", "activa")) else None


def _dir():
    return os.environ.get("OKOS_ARRANQUE_DIR") or os.path.join(HOME, ".cache", "claude-account-router", "okos-arranque")


def _log(line):
    path = os.path.join(_dir(), "okos-arranque.log")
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
    explicit = os.environ.get("OKOS_ARRANQUE_GH")
    if explicit:
        return explicit
    # A hook may run with a PATH that lacks ~/.local/bin, where gh lives on this machine.
    return shutil.which("gh") or shutil.which("gh", path=os.path.join(HOME, ".local", "bin"))


def _fetch(conf):
    """(entry text, ISO time of the last commit under the base) or None on any failure (logged)."""
    gh = _gh()
    if not gh:
        _log("gh falla: gh no está instalado")
        return None
    repo = conf["repo"]
    cmds = {
        "texto": [gh, "api", f"repos/{repo}/contents/{urllib.parse.quote(conf['entrada'])}",
                  "-H", "Accept: application/vnd.github.raw"],
        "ingreso": [gh, "api", f"repos/{repo}/commits?path={urllib.parse.quote(conf['base'])}&per_page=1",
                    "--jq", ".[0].commit.committer.date"],
    }
    timeout = float(os.environ.get("OKOS_ARRANQUE_TIMEOUT") or 3)
    t0 = time.time()
    procs = {}
    try:
        for key, cmd in cmds.items():
            # Own process group, so a timeout ends gh and anything it started, and nothing else.
            procs[key] = subprocess.Popen(cmd, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                          stderr=subprocess.PIPE, text=True, start_new_session=True)
    except OSError as e:
        _log(f"gh falla: {e}")
        for p in procs.values():
            _kill(p)
        return None
    out = {}
    for key, p in procs.items():
        try:
            o, err = p.communicate(timeout=max(0.1, timeout - (time.time() - t0)))
        except subprocess.TimeoutExpired:
            for q in procs.values():
                _kill(q)
            _log(f"gh falla: sin respuesta en {timeout:g} s ({key})")
            return None
        if p.returncode != 0:
            last = ((err or "").strip().splitlines() or [""])[-1][:200]
            _log(f"gh falla: {key}: código {p.returncode}: {last}")
            for q in procs.values():
                _kill(q)
            return None
        out[key] = o
    text = out["texto"].strip()
    if not text:
        _log("gh falla: entrada vacía")
        return None
    _log(f"gh ok: {len(text)} caracteres en {time.time() - t0:.1f} s")
    return text, out["ingreso"].strip()


def _kill(p):
    if p.poll() is None:
        try:
            os.killpg(p.pid, signal.SIGKILL)
        except OSError:
            pass
        p.communicate()


def _cached(conf):
    """The cache dict {ts, ok, texto, ingreso, leido}: refreshed when older than the TTL."""
    path = os.path.join(_dir(), "cache.json")
    ttl = float(os.environ.get("OKOS_ARRANQUE_TTL") or 600)
    cache = {}
    try:
        with open(path, encoding="utf-8") as f:
            cache = json.load(f)
        if time.time() - float(cache["ts"]) < ttl and cache.get("entrada") == conf["entrada"]:
            return cache
    except (OSError, ValueError, KeyError, TypeError):
        cache = {}
    if cache.get("entrada") != conf["entrada"]:
        cache = {}
    got = _fetch(conf)
    if got:
        cache = {"ts": time.time(), "ok": True, "entrada": conf["entrada"], "texto": got[0], "ingreso": got[1],
                 "leido": time.time()}
    else:
        # A failure is cached too, keeping the last good copy: offline, every prompt would otherwise wait 3 s.
        cache = {**cache, "ts": time.time(), "ok": False, "entrada": conf["entrada"]}
    try:
        _write_json(path, cache)
    except OSError:
        pass
    return cache


def _clean(md):
    """The entry as the model should read it: no front matter, no metadata bullets, wiki links as plain names."""
    md = re.sub(r"\A---\n.*?\n---\n", "", md, flags=re.S)
    # An entry with notes: only the notes reach the session. The title, «Qué es» and
    # «Por qué existe» describe the entry for the knowledge base, not for the work.
    if re.search(r"(?m)^### ", md):
        md = "\n".join(l for l in md[re.search(r"(?m)^### ", md).start():].splitlines()
                       if not l.startswith("### ") and not l.startswith("## "))
    out = []
    for line in md.splitlines():
        if re.match(r"^\s*- \*\*[^*]+:\*\*", line) or re.match(r"^Parte de \[\[", line):
            continue
        out.append(re.sub(r"\[\[([^\]|]+)\|([^\]]+)\]\]", r"\2", re.sub(r"\[\[([^\]|]+)\]\]", r"\1", line)))
    return re.sub(r"\n{3,}", "\n\n", "\n".join(out)).strip()


def _chile(ts):
    try:
        from zoneinfo import ZoneInfo
        return datetime.fromtimestamp(ts, ZoneInfo(TZ))
    except Exception:
        return datetime.fromtimestamp(ts).astimezone()


def _ago(seconds):
    m = max(0, int(seconds // 60))
    if m < 60:
        return f"hace {m} min"
    if m < 48 * 60:
        return f"hace {m // 60} h"
    return f"hace {m // 1440} d"


def block(conf):
    cache = _cached(conf)
    tema = conf.get("tema") or os.path.splitext(os.path.basename(conf["entrada"]))[0]
    head = "Contexto de OKOS (lo carga el enrutador porque un mensaje de la sesión nombró OKOS; vuelve tras cada compactación)."
    if not cache.get("texto"):
        return "\n".join([head, f"No se pudo leer la entrada de arranque. Antes de trabajar: leer(tema=\"{tema}\") en okos-kb, "
                                f"y novedades de los últimos 7 días."])
    lines = [head]
    ingreso = cache.get("ingreso") or ""
    try:
        t = datetime.fromisoformat(ingreso.replace("Z", "+00:00")).timestamp()
        lines.append(f"Último ingreso a la base de conocimiento: {_chile(t):%d-%m %H:%M} hora de Chile ({_ago(time.time() - t)}).")
    except ValueError:
        lines.append("Último ingreso a la base de conocimiento: sin dato.")
    if not cache.get("ok"):
        lines.append(f"No se pudo leer la versión actual; esta copia se leyó {_ago(time.time() - float(cache.get('leido') or 0))}.")
    body = _clean(cache["texto"])
    tail = f"Texto completo y vigente: leer(tema=\"{tema}\") en okos-kb."
    room = BLOCK_MAX - len("\n".join(lines)) - len(tail) - 4
    if len(body) > room:
        body = body[:body.rfind("\n", 0, room)].rstrip() + "\n…"
    return "\n".join(lines + ["", body, "", tail])


def _session_path(session):
    return os.path.join(_dir(), "sesiones", re.sub(r"[^A-Za-z0-9_.-]", "_", session))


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
    if os.environ.get("OKOS_ARRANQUE", "1") == "0" or os.path.exists(os.path.join(CONFIG, "no-okos-arranque")):
        return None
    name = event.get("hook_event_name")
    session = str(event.get("session_id") or "")
    if name not in ("SessionStart", "UserPromptSubmit") or not session:
        return None
    conf = _conf()
    if not conf:
        return None
    state = _session_path(session)
    active = os.path.exists(state)
    if name == "UserPromptSubmit":
        if active:
            return None
        try:
            pattern = re.compile(rf"\b(?:{conf['activa']})\b", re.I)
        except re.error as e:
            _log(f"patrón activa inválido: {e}")
            return None
        if not pattern.search(str(event.get("prompt") or "")):
            return None
        try:
            os.makedirs(os.path.dirname(state), exist_ok=True)
            with open(state, "w", encoding="utf-8") as f:
                f.write(datetime.now().astimezone().isoformat(timespec="seconds") + "\n")
            _prune_sessions()
        except OSError as e:
            _log(f"no se pudo marcar la sesión: {e}")
        return block(conf)
    if not active:  # SessionStart
        return None
    try:
        os.utime(state)
    except OSError:
        pass
    return block(conf)


if __name__ == "__main__":
    import sys
    conf = _conf()
    if not conf:
        print(f"Sin configuración: falta {os.path.join(CONFIG, 'okos-arranque.conf')} (repo, base, entrada, activa)")
        sys.exit(1)
    text = block(conf)
    print(text)
    print(f"\n[{len(text)} caracteres]", file=sys.stderr)
    sys.exit(0)
