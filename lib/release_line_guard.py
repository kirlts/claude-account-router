"""Release line lock: a change to release-controller/ or scripts/release/ waits for Martín's approval.

Decision 27 of the deployment specification (2026-12-12): the release line lives in those two
folders of alanberstein1/conversio-connect (any clone or worktree). A session that hits a problem
there must not rewrite it in a way Martín cannot follow. Every write into them is refused unless the
session transcript holds an AskUserQuestion answer from Martín, "Aprobar", given after the last
refusal this rule issued for that session, and the folders are still in the state the question was
about. No free text is read: only `toolUseResult.answers`, the structured answer Claude Code records
as a `"type": "user"` entry.

Flow:
  1. A write is refused. The refusal records (session, worktree, hash of the two folders, time).
  2. The session asks with AskUserQuestion, options "Aprobar" / "Rechazar", and retries.
  3. The retry passes if the latest "Aprobar" answer is newer than the last refusal and the hash
     still equals the one recorded at that refusal. The approval is stored under
     ~/.cache/claude-tmp/release-line-guard/ keyed by session + worktree, with that hash.
  4. PostToolUse of a call this rule let through re-records the hash, so the approved work can take
     several edits; any change made by something else in between changes the hash and asks again.

The hash is over the content of every file of the two folders in the working tree (tracked and
untracked, ignored files left out), so a commit of the same content keeps the approval and a
checkout of other content does not.

Covered: Edit, Write, MultiEdit, NotebookEdit on a path inside the folders. Bash: `>`, `>>`, `>|`
redirections, tee, sed -i, cp, mv, install, ln, rsync, rm, rmdir, mkdir, touch, truncate, chmod,
chown, dd of=, patch, `git apply`, `git checkout|restore|rm|mv|clean` with a path in the folders,
`bash -c '...'` bodies, `cd` and `git -C` before them. Not covered: a script, interpreter one-liner
(`python -c`, `node -e`), editor or build step that writes there by itself; a write whose path is
only known at run time; branch operations (checkout of a branch, merge, rebase, pull, stash pop)
that change the folders as a side effect. The CI-side notice of the specification covers what enters
that way.

Fails closed: for a path inside the folders, a missing or unreadable transcript, a git error or any
exception refuses. Everything else passes, whatever happens inside this module.
"""
import hashlib
import json
import os
import re
import shlex
import subprocess
import time
from datetime import datetime, timezone

HOME = os.path.expanduser("~")
REMOTE = "alanberstein1/conversio-connect"
DIRS = ("release-controller", "scripts/release")
WRITE_TOOLS = {"Edit", "Write", "MultiEdit", "NotebookEdit"}
ENV = dict(os.environ, LC_ALL="C")
APPROVE = "Aprobar"
NAMES = ("release-controller", "scripts/release")


def state_dir():
    return os.environ.get("RELEASE_LINE_GUARD_DIR") or os.path.join(HOME, ".cache", "claude-tmp", "release-line-guard")


MESSAGE = (
    "Blocked: {what} changes the release line ({dirs} in {worktree}). A change there needs Martín's "
    "approval in this conversation.\n"
    "Do this now: call AskUserQuestion with the options \"Aprobar\" and \"Rechazar\" (those exact labels). "
    "The question states what changes in the release line and why, and quotes Martín's own earlier "
    "message if he already asked for it. Then retry this call. Do not paraphrase the options and do not "
    "ask in plain text: only the structured answer \"Aprobar\" counts.\n"
    "{why}"
)


# --- locating the repository -------------------------------------------------------------------

def _git(cwd, *args):
    p = subprocess.run(["git", "-C", cwd] + list(args), capture_output=True, text=True, timeout=10, env=ENV)
    if p.returncode != 0:
        raise RuntimeError("git %s: %s" % (" ".join(args), p.stderr.strip()))
    return p.stdout


def _existing_ancestor(path):
    while path and not os.path.isdir(path):
        parent = os.path.dirname(path)
        if parent == path:
            break
        path = parent
    return path


def _worktree_of(path):
    """(toplevel, True) when path is in a clone or worktree of the platform repository,
    (None, False) when it is in another repository or in none. Raises when git cannot say."""
    base = _existing_ancestor(path)
    p = subprocess.run(["git", "-C", base, "rev-parse", "--show-toplevel"], capture_output=True, text=True, timeout=10, env=ENV)
    if p.returncode != 0:
        if "not a git repository" in p.stderr.lower():
            return None, False
        raise RuntimeError(p.stderr.strip())
    top = os.path.realpath(p.stdout.strip())
    remotes = _git(top, "remote", "-v").lower()
    return top, bool(re.search(re.escape(REMOTE) + r"(\.git)?(\s|$)", remotes))


def _relation(top, path, ancestors):
    """'in' when path is one of the folders or inside one, 'above' (only when ancestors is true)
    when path contains one of them, else None."""
    try:
        rel = os.path.relpath(path, top)
    except ValueError:
        return None
    if rel.startswith(".."):
        return None
    for d in DIRS:
        if rel == d or rel.startswith(d + "/"):
            return "in"
        if ancestors and (rel == "." or d.startswith(rel.rstrip("/") + "/")):
            return "above"
    return None


def _abs(token, cwd):
    t = token.replace("$HOME", HOME).replace("${HOME}", HOME)
    t = os.path.expanduser(t)
    if not os.path.isabs(t):
        t = os.path.join(cwd, t)
    t = os.path.normpath(t)
    # realpath of the part that exists, so a symlink into the folders is seen
    base = _existing_ancestor(t)
    tail = os.path.relpath(t, base) if t != base else ""
    real = os.path.realpath(base)
    return os.path.normpath(os.path.join(real, tail)) if tail else real


# --- the state of the two folders --------------------------------------------------------------

def tree_hash(top):
    files = _git(top, "ls-files", "-z", "-c", "-o", "--exclude-standard", "--", *DIRS).split("\0")
    h = hashlib.sha256()
    for f in sorted(set(x for x in files if x)):
        full = os.path.join(top, f)
        try:
            data = open(full, "rb").read() if os.path.isfile(full) and not os.path.islink(full) else (
                os.readlink(full).encode() if os.path.islink(full) else None)
        except OSError:
            data = None
        if data is None:
            continue  # deleted in the working tree
        h.update(f.encode() + b"\0" + hashlib.sha256(data).digest())
    return h.hexdigest()


# --- state files -------------------------------------------------------------------------------

def _path(session, name):
    safe = re.sub(r"[^A-Za-z0-9_.-]", "_", session or "none")
    return os.path.join(state_dir(), "%s.%s.json" % (safe, name))


def _load(session, name, default):
    try:
        return json.load(open(_path(session, name)))
    except (OSError, ValueError):
        return default


def _save(session, name, data):
    os.makedirs(state_dir(), exist_ok=True)
    tmp = _path(session, name) + ".tmp"
    with open(tmp, "w") as f:
        json.dump(data, f)
    os.replace(tmp, _path(session, name))


def _now():
    return datetime.now(timezone.utc).timestamp()


def _ts(text):
    try:
        return datetime.fromisoformat(str(text).replace("Z", "+00:00")).timestamp()
    except ValueError:
        return None


# --- the transcript ----------------------------------------------------------------------------

def last_approval(transcript_path):
    """Timestamp of the latest structured AskUserQuestion answer "Aprobar", or None.
    Reads only user entries with a toolUseResult holding questions and answers."""
    best = None
    with open(transcript_path, errors="replace") as f:
        for line in f:
            if '"answers"' not in line or APPROVE not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            r = d.get("toolUseResult") if d.get("type") == "user" else None
            if not isinstance(r, dict) or not isinstance(r.get("questions"), list):
                continue
            answers = r.get("answers")
            if isinstance(answers, dict) and any(v == APPROVE for v in answers.values()):
                t = _ts(d.get("timestamp"))
                if t is not None and (best is None or t > best):
                    best = t
    return best


# --- reading a Bash command ---------------------------------------------------------------------

OPERATORS = {"&&", "||", ";", "|", "&", "\n", "|&", ";;"}


def _tokens(command):
    lexer = shlex.shlex(command, posix=True, punctuation_chars=";&|()<>")
    lexer.whitespace_split = True
    lexer.commenters = ""
    return list(lexer)


def _segments(command):
    segs, cur = [], []
    for tok in _tokens(command):
        if tok in OPERATORS or (set(tok) <= set(";&|()") and tok):
            if cur:
                segs.append(cur)
            cur = []
        else:
            cur.append(tok)
    if cur:
        segs.append(cur)
    return segs


def _opts_split(args):
    opts = [a for a in args if a.startswith("-") and a != "-"]
    rest = [a for a in args if not (a.startswith("-") and a != "-")]
    return opts, rest


WRITERS_ALL = {"rm", "rmdir", "mkdir", "touch", "truncate", "chmod", "chown", "chgrp", "mv", "unlink", "shred"}
WRITERS_LAST = {"cp", "install", "ln", "rsync", "scp"}


def write_targets(command, cwd, depth=0):
    """[(path, ancestors_count)] the command writes to, best effort."""
    out = []
    if depth > 3:
        return out
    cur = cwd
    for seg in _segments(command):
        words = list(seg)
        # redirections: ">", ">>", ">|" followed by a target (also "&>" forms)
        i = 0
        plain = []
        while i < len(words):
            w = words[i]
            if re.fullmatch(r"[0-9&]*>{1,2}\|?", w) or w in (">", ">>", ">|", "&>", "&>>"):
                if i + 1 < len(words) and not re.fullmatch(r"&?[0-9-]+", words[i + 1]) \
                        and words[i + 1] != "/dev/null":
                    out.append((_abs(words[i + 1], cur), False))
                i += 2
                continue
            m = re.fullmatch(r"[0-9&]*>{1,2}(.+)", w)
            if m and not m.group(1).startswith("&") and m.group(1) != "/dev/null":
                out.append((_abs(m.group(1), cur), False))
                i += 1
                continue
            if w in (">&", "&>&") or re.fullmatch(r"[0-9]*>&", w):
                i += 2 if i + 1 < len(words) else 1
                continue
            if w in ("<", "<<", "<<<") or re.fullmatch(r"[0-9]*<+", w):
                i += 2 if i + 1 < len(words) else 1
                continue
            plain.append(w)
            i += 1
        words = plain
        while words and re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*=.*", words[0]):
            words = words[1:]
        while words and os.path.basename(words[0]) in ("sudo", "env", "nohup", "command", "time", "nice", "exec", "xargs"):
            words = words[1:]
            while words and (words[0].startswith("-") or re.fullmatch(r"[A-Za-z_]\w*=.*", words[0])):
                words = words[1:]
        if not words:
            continue
        name = os.path.basename(words[0])
        args = words[1:]
        opts, rest = _opts_split(args)
        if name == "cd" and rest:
            cur = _abs(rest[0], cur)
        elif name == "tee":
            out += [(_abs(a, cur), False) for a in rest]
        elif name == "sed":
            if any(o == "--in-place" or o.startswith("--in-place=") or (not o.startswith("--") and "i" in o) for o in opts):
                out += [(_abs(a, cur), False) for a in rest]
        elif name in WRITERS_ALL:
            out += [(_abs(a, cur), True) for a in rest]
        elif name in WRITERS_LAST:
            tdir = [args[j + 1] for j, a in enumerate(args[:-1]) if a in ("-t", "--target-directory")]
            targets = tdir or rest[-1:]
            out += [(_abs(a, cur), False) for a in targets]
            if name == "rsync" and any("--remove-source-files" in o or "--delete" in o for o in opts):
                out += [(_abs(a, cur), True) for a in rest]
        elif name == "dd":
            out += [(_abs(a[3:], cur), False) for a in args if a.startswith("of=")]
        elif name == "patch":
            out += [(_abs(a, cur), False) for a in rest[:1]] if not any(o in ("-i", "--input") for o in opts) else []
            out.append((cur, "patch"))
        elif name in ("bash", "sh", "zsh", "dash") and "-c" in args:
            j = args.index("-c")
            if j + 1 < len(args):
                out += write_targets(args[j + 1], cur, depth + 1)
        elif name == "git":
            out += _git_targets(args, cur)
    return out


def _git_targets(args, cwd):
    out = []
    i = 0
    cur = cwd
    while i < len(args) and args[i].startswith("-"):
        if args[i] == "-C" and i + 1 < len(args):
            cur = _abs(args[i + 1], cur)
            i += 2
        elif args[i] in ("-c", "--git-dir", "--work-tree", "--namespace"):
            i += 2
        else:
            i += 1
    if i >= len(args):
        return out
    sub, rest = args[i], args[i + 1:]
    if sub in ("apply", "am"):
        out.append((cur, "patch"))
        out += [(_abs(a, cur), "patchfile") for a in rest if not a.startswith("-")]
    elif sub in ("checkout", "restore", "rm", "mv", "clean", "add"):
        if sub == "add":
            return out
        paths = rest[rest.index("--") + 1:] if "--" in rest else \
            ([a for a in rest if not a.startswith("-")] if sub in ("rm", "mv", "clean", "restore") else [])
        if sub == "checkout" and "--" not in rest:
            # `git checkout <path>` without `--`: a path only when it names something in the folders
            paths = [a for a in rest if not a.startswith("-") and any(n in a for n in NAMES)]
        out += [(_abs(a, cur), True) for a in paths]
    return out


def _patch_mentions(path_or_cwd, command):
    """True when the patch (file or the command text for a heredoc) touches the folders."""
    texts = [command]
    if os.path.isfile(path_or_cwd):
        try:
            texts.append(open(path_or_cwd, errors="replace").read())
        except OSError:
            return True
    return any(n in t for t in texts for n in NAMES)


# --- the verdict -------------------------------------------------------------------------------

def _candidates(event):
    """[(path, ancestors, label)] the call writes to."""
    tool, inp = event.get("tool_name"), event.get("tool_input")
    cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
    if tool in WRITE_TOOLS:
        if not isinstance(inp, dict):
            return []
        p = inp.get("file_path") or inp.get("notebook_path")
        if not isinstance(p, str) or not p:
            return []
        return [(_abs(p, cwd), False, "%s on %s" % (tool, p))]
    if tool == "Bash" and isinstance(inp, dict) and isinstance(inp.get("command"), str):
        command = inp["command"]
        found = []
        for path, kind in write_targets(command, cwd):
            if kind == "patch":
                found.append((path, "patch", "a patch applied in %s" % path))
            elif kind == "patchfile":
                continue
            else:
                found.append((path, bool(kind), "a shell command writing to %s" % path))
        # patch files named on a `git apply` line: judge their contents
        patchfiles = [p for p, k in write_targets(command, cwd) if k == "patchfile"]
        return [(p, a, l) for p, a, l in found] + [(pf, "patchfile", "git apply " + pf) for pf in patchfiles]
    return []


def _judge(event):
    """(top, what) for the first write into the folders of a platform worktree, else (None, None)."""
    seen = {}
    for path, flag, label in _candidates(event):
        if flag == "patchfile":
            continue
        base = path if flag != "patch" else path
        top, ours = seen.get(base) or _worktree_of(base)
        seen[base] = (top, ours)
        if not ours:
            continue
        if flag == "patch":
            command = (event.get("tool_input") or {}).get("command", "")
            pf = [p for p, f, _ in _candidates(event) if f == "patchfile"]
            if any(_patch_mentions(p, "") for p in pf) or (not pf and _patch_mentions("", command)):
                return top, label
            continue
        if _relation(top, path, flag is True):
            return top, label
    return None, None


def _mentions(event):
    text = json.dumps(event.get("tool_input") or {}, ensure_ascii=False)
    return any(n in text for n in NAMES)


def refuse(event):
    """(status, message) for a PreToolUse event: 2 for a write into the release line without approval."""
    if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") not in WRITE_TOOLS | {"Bash"}:
        return 0, ""
    try:
        top, what = _judge(event)
    except Exception as e:  # cannot tell: refuse only when the call names the folders
        if _mentions(event):
            return 2, MESSAGE.format(what="this call", dirs=" and ".join(DIRS), worktree="an unknown worktree",
                                     why="The guard could not read the target (%s), so it refuses." % e)
        return 0, ""
    if not top:
        return 0, ""
    try:
        return _decide(event, top, what)
    except Exception as e:
        return 2, MESSAGE.format(what=what, dirs=" and ".join(DIRS), worktree=top,
                                 why="The guard failed while checking the approval (%s), so it refuses." % e)


def _decide(event, top, what):
    session = str(event.get("session_id") or "")
    current = tree_hash(top)
    approvals = _load(session, "approvals", {})
    denials = _load(session, "denials", {"last": 0, "by_worktree": {}})
    stored = approvals.get(top)
    if stored and stored.get("hash") == current:
        _save(session, "inflight", {"worktree": top, "ts": _now()})
        return 0, ""
    transcript = event.get("transcript_path")
    why = "First refusal for this state of the folders."
    answered = None
    if isinstance(transcript, str) and transcript:
        answered = last_approval(transcript)
    else:
        why = "The hook input has no transcript_path, so no approval can be found."
    rec = denials["by_worktree"].get(top)
    if answered is not None and rec and answered > denials["last"]:
        if rec["hash"] == current:
            approvals[top] = {"hash": current, "answered": answered}
            _save(session, "approvals", approvals)
            _save(session, "inflight", {"worktree": top, "ts": _now()})
            return 0, ""
        why = "The folders changed after the approval was requested; ask again."
    elif answered is not None and rec and stored:
        why = "The folders changed since the last approval; ask again."
    elif answered is not None and rec:
        why = "The last \"Aprobar\" answer is older than the last refusal; ask again."
    now = _now()
    denials["last"] = now
    denials["by_worktree"][top] = {"hash": current, "ts": now}
    _save(session, "denials", denials)
    return 2, MESSAGE.format(what=what, dirs=" and ".join(DIRS), worktree=top, why=why)


def after(event):
    """PostToolUse: the call this rule let through changed the folders; the approval follows its result."""
    try:
        if event.get("hook_event_name") != "PostToolUse":
            return
        session = str(event.get("session_id") or "")
        flight = _load(session, "inflight", None)
        if not flight:
            return
        os.remove(_path(session, "inflight"))
        top = flight["worktree"]
        approvals = _load(session, "approvals", {})
        if top in approvals:
            approvals[top]["hash"] = tree_hash(top)
            _save(session, "approvals", approvals)
    except Exception:
        pass
