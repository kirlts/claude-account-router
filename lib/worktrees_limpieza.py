"""Removes the git worktrees whose branch is already in origin/main, at session start.

A clone of the repository named in ~/.config/claude-account-router/worktrees-limpieza.conf
(`repo OWNER/NAME`, optional `raiz <dir>` lines for extra search roots, optional
`gracia_horas N`) accumulates one worktree per task. On 2026-12-12 one clone held 631. Work that
reached origin/main is recoverable from the merge, so its worktree is removed by itself.

What is removed: a linked worktree on a local branch whose tip is an ancestor of the clone's
`origin/main` (as last fetched; nothing is fetched here), with `git worktree remove` and never
`--force`, so git refuses when there are uncommitted changes or untracked files. What is never
removed: the clone's main worktree, a detached one, a locked one, one younger than the grace
period (default 24 h, so a worktree just created from main is not taken before its owner enters
it), and one inside which any process has its working directory (/proc/*/cwd). After the removals
`git worktree prune` clears entries whose directory is gone.

The hook returns at once: the work runs in a detached process under a lock (one run on the
machine at a time), at most once per hour, with a time budget of 120 s per run. Each removal is
logged to ~/.cache/claude-account-router/worktrees/limpieza.log. The session is never blocked and
the hook adds nothing to its context.

Clones are found under HOME to a depth of 2 and under the `raiz` directories, by the origin URL.

Overrides (tests): WORKTREES_LIMPIEZA=0 or ~/.config/claude-account-router/no-worktrees-limpieza
switch it off. WORKTREES_LIMPIEZA_CONF, _DIR, _HOME, _GRACIA (hours), _PRESUPUESTO (s), _INTERVALO (s).
"""
import fcntl
import json
import os
import subprocess
import sys
import time

HOME = os.path.expanduser("~")
CONFIG = os.path.join(os.environ.get("XDG_CONFIG_HOME", os.path.join(HOME, ".config")), "claude-account-router")
GIT_TIMEOUT = 30
LOG_MAX = 512 * 1024


def _conf():
    conf = {"raiz": []}
    try:
        with open(os.environ.get("WORKTREES_LIMPIEZA_CONF") or os.path.join(CONFIG, "worktrees-limpieza.conf"),
                  encoding="utf-8") as f:
            for line in f:
                p = line.split("#", 1)[0].split()
                if len(p) == 2 and p[0] == "repo":
                    conf["repo"] = p[1]
                elif len(p) == 2 and p[0] == "raiz":
                    conf["raiz"].append(os.path.expanduser(p[1]))
                elif len(p) == 2 and p[0] == "gracia_horas":
                    conf["gracia_horas"] = p[1]
    except OSError:
        pass
    return conf


def _dir():
    return os.environ.get("WORKTREES_LIMPIEZA_DIR") or os.path.join(HOME, ".cache", "claude-account-router", "worktrees")


def _off():
    return (os.environ.get("WORKTREES_LIMPIEZA", "1") == "0"
            or os.path.exists(os.path.join(CONFIG, "no-worktrees-limpieza")))


def _log(msg):
    try:
        d = _dir()
        os.makedirs(d, exist_ok=True)
        p = os.path.join(d, "limpieza.log")
        if os.path.exists(p) and os.path.getsize(p) > LOG_MAX:
            os.replace(p, p + ".1")
        with open(p, "a", encoding="utf-8") as f:
            f.write(time.strftime("%Y-%m-%dT%H:%M:%S ") + msg + "\n")
    except OSError:
        pass


def _git(clone, *args):
    try:
        r = subprocess.run(["git", "-C", clone, *args], capture_output=True, text=True, timeout=GIT_TIMEOUT)
        return r.returncode, r.stdout, r.stderr
    except (OSError, subprocess.TimeoutExpired) as e:
        return 99, "", str(e)


def find_clones(repo, extra_roots=()):
    """Directories with a .git directory (not a file: a linked worktree has a file) whose origin is `repo`."""
    home = os.environ.get("WORKTREES_LIMPIEZA_HOME") or HOME
    found, seen = [], set()

    def check(d):
        g = os.path.join(d, ".git")
        if os.path.isdir(g) and d not in seen:
            seen.add(d)
            rc, out, _ = _git(d, "remote", "get-url", "origin")
            if rc == 0 and repo.lower() in out.strip().lower():
                found.append(d)

    def children(d):
        try:
            return [e.path for e in os.scandir(d) if e.is_dir(follow_symlinks=False)]
        except OSError:
            return []

    for root in [home] + list(extra_roots):
        check(root)
        for c in children(root):
            check(c)
            for cc in children(c):
                check(cc)
    return found


def cwd_dirs():
    """Real paths of the working directory of every process this user can read."""
    out = []
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return None
    for p in pids:
        try:
            out.append(os.path.realpath(os.readlink("/proc/%s/cwd" % p)).removesuffix(" (deleted)"))
        except OSError:
            continue
    return out


def _inside(path, cwds):
    path = os.path.realpath(path)
    return any(c == path or c.startswith(path + os.sep) for c in cwds)


def worktrees(clone):
    rc, out, _ = _git(clone, "worktree", "list", "--porcelain")
    if rc != 0:
        return []
    items, cur = [], {}
    for line in out.splitlines() + [""]:
        if not line:
            if cur:
                items.append(cur)
            cur = {}
            continue
        k, _, v = line.partition(" ")
        cur[k] = v
    return items[1:]  # the first entry is the main worktree


def clean_clone(clone, grace_s, deadline, cwds):
    """Returns (removed, kept_by_reason dict)."""
    kept = {}
    removed = 0
    rc, tip, _ = _git(clone, "rev-parse", "--verify", "-q", "origin/main")
    if rc != 0:
        return 0, {"sin origin/main": 1}
    tip = tip.strip()
    for w in worktrees(clone):
        if time.monotonic() > deadline:
            kept["presupuesto agotado"] = kept.get("presupuesto agotado", 0) + 1
            continue
        path, branch = w.get("worktree", ""), w.get("branch", "")
        why = None
        if "bare" in w or not branch.startswith("refs/heads/"):
            why = "sin rama"
        elif "locked" in w:
            why = "bloqueado"
        elif not os.path.isdir(path):
            why = "directorio ausente"
        else:
            try:
                age = time.time() - os.stat(os.path.join(path, ".git")).st_mtime
                if os.path.isdir(os.path.join(path, ".git")):
                    age = 0  # not a linked worktree layout: leave alone
            except OSError:
                age = 0
            head = w.get("HEAD", "")
            if age < grace_s:
                why = "reciente"
            elif _git(clone, "merge-base", "--is-ancestor", head, tip)[0] != 0:
                why = "rama fuera de origin/main"
            elif cwds is None or _inside(path, cwds):
                why = "en uso"
        if why:
            kept[why] = kept.get(why, 0) + 1
            continue
        rc, _, err = _git(clone, "worktree", "remove", path)  # never --force
        if rc == 0:
            removed += 1
            _log("quitado %s (%s)" % (path, branch))
        else:
            kept["git se niega"] = kept.get("git se niega", 0) + 1
            _log("git se niega %s: %s" % (path, err.strip().splitlines()[-1] if err.strip() else ""))
    _git(clone, "worktree", "prune")
    return removed, kept


def run():
    """The whole pass. Returns a summary dict, or None when another run holds the lock or it is off."""
    if _off():
        return None
    conf = _conf()
    repo = os.environ.get("WORKTREES_LIMPIEZA_REPO") or conf.get("repo")
    if not repo:
        return None
    os.makedirs(_dir(), exist_ok=True)
    lock = open(os.path.join(_dir(), "lock"), "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except OSError:
        return None
    t0 = time.monotonic()
    budget = float(os.environ.get("WORKTREES_LIMPIEZA_PRESUPUESTO") or 120)
    grace = float(os.environ.get("WORKTREES_LIMPIEZA_GRACIA") or conf.get("gracia_horas") or 24) * 3600
    summary = {"clones": {}, "quitados": 0}
    for clone in find_clones(repo, conf["raiz"]):
        n_before = len(worktrees(clone))
        removed, kept = clean_clone(clone, grace, t0 + budget, cwd_dirs())
        summary["clones"][clone] = {"antes": n_before, "quitados": removed, "se_quedan": kept}
        summary["quitados"] += removed
    summary["segundos"] = round(time.monotonic() - t0, 2)
    try:
        with open(os.path.join(_dir(), "ultima.json"), "w", encoding="utf-8") as f:
            json.dump(summary, f, ensure_ascii=False)
    except OSError:
        pass
    _log("pasada: %d quitados en %s s" % (summary["quitados"], summary["segundos"]))
    return summary


def context(event):
    """SessionStart hook entry: start the pass in a detached process and return at once, adding no context."""
    try:
        if event.get("hook_event_name") != "SessionStart" or _off() or not (
                os.environ.get("WORKTREES_LIMPIEZA_REPO") or _conf().get("repo")):
            return None
        interval = float(os.environ.get("WORKTREES_LIMPIEZA_INTERVALO") or 3600)
        stamp = os.path.join(_dir(), "ultima.json")
        if os.path.exists(stamp) and time.time() - os.path.getmtime(stamp) < interval:
            return None
        subprocess.Popen([sys.executable, os.path.abspath(__file__), "--run"], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except Exception:
        pass
    return None


if __name__ == "__main__":
    if "--run" in sys.argv:
        s = run()
        if sys.stdout.isatty():
            print(json.dumps(s, ensure_ascii=False, indent=1))
    else:
        print(__doc__)
