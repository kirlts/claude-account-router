"""Rechaza, antes de ejecutar, lo que empuja a main de conversio-connect o fusiona una PR a mano.

Plan de despliegue, decisión 25, candado 1: main no tiene protección de rama (plan Free, sin admin), así que
nada entra a main salvo el controlador de la línea de publicación. Se rechaza, en toda cuenta y carpeta:

  git push ... main | HEAD:main | refs/heads/main | +main | un push sin destino desde la rama main | --all | --mirror
  git commit mientras la rama actual de un clon o worktree de conversio-connect es main
  gh pr merge (con --auto, --squash...) | gh api .../pulls/N/merge | .../merges | graphql mergePullRequest
  curl / wget a esas rutas de api.github.com | .../git/refs/heads/main con un método que escribe

Solo cuenta el repositorio conversio-connect: el de `-R`, el de la URL o de la ruta, o el de los remotos del
directorio donde corre el comando (cwd, `cd`, `git -C`). Un push a main de otro repositorio no se toca. Si el
directorio no se puede resolver y el comando no nombra otro repositorio, se rechaza (falla cerrado).

Se juzga por el texto, nunca ejecutando nada: el comando se parte en segmentos respetando comillas y heredocs, de
modo que `git commit -m "gh pr merge"` o `grep 'git push origin main'` no cuentan. Se leen también `bash -c`,
`eval`, `$(...)` y los guiones que el comando corre (un guion de shell se vuelve a partir; uno de python o node se
revisa con patrones). Límite: una ruta armada en tiempo de ejecución con variables no se ve.

INTERRUPTOR: apagado por omisión. Se enciende con el archivo ~/.config/claude-account-router/main-lock
(MAIN_LOCK_FILE lo cambia, para pruebas). Mientras el archivo no exista no rechaza nada, porque la
herramienta de publicación actual todavía fusiona así. Falla abierto ante cualquier error propio.
"""
import os
import re
import shlex
import subprocess

REPO = "conversio-connect"
SHELLS = {"bash", "sh", "zsh", "dash", "ksh"}
INTERPRETERS = {"python", "python3", "node", "nodejs", "deno", "bun", "ruby", "perl"}
WRAPPERS = {"env", "command", "sudo", "nohup", "time", "exec", "builtin", "nice", "setsid", "stdbuf", "xargs"}
MAX_FILE = 400_000
MAX_DEPTH = 3

MESSAGE = (
    "Blocked: {what}.\n"
    "Main of conversio-connect has no branch protection; nothing enters it except the release controller "
    "(plan DESPLIEGUE-ESPECIFICACION.md, decision 25, lock 1). Push the branch, open the PR as ready for review "
    "(not draft) and the merge queue merges it. If a PR is stuck, the controller reports why; do not merge by hand.\n"
    "Lock file: {lock} (remove it to switch this guard off)."
)

MERGE_PATH = re.compile(r"/?repos/[^/\s]+/[^/\s]+/(?:pulls/\d+/merge|merges)/?(?:[?\s#]|$)")
REF_PATH = re.compile(r"/?repos/[^/\s]+/[^/\s]+/git/refs/heads/main(?:[?\s#]|$)")
GRAPHQL_MERGE = re.compile(r"mergePullRequest|enablePullRequestAutoMerge|mergeBranch|updateRef", re.I)
# Fallback for scripts in python, node, ruby...: the same actions as text.
SCRIPT_PATTERNS = [
    (re.compile(r"""gh\W{1,4}pr\W{1,4}merge"""), "gh pr merge in a script"),
    (re.compile(r"""pulls/[\w${}.+-]+/merge"""), "a PR merge call in a script"),
    (re.compile(r"""git\W{1,4}push\W.{0,120}?(?:HEAD:|\+|refs/heads/|\W)main\b"""), "git push to main in a script"),
    (re.compile(r"mergePullRequest|enablePullRequestAutoMerge"), "a PR merge mutation in a script"),
]


def lock_file():
    explicit = os.environ.get("MAIN_LOCK_FILE")
    if explicit:
        return explicit
    base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    return os.path.join(base, "claude-account-router", "main-lock")


# --- splitting a command into segments of words -------------------------------------------------------

def split_segments(text):
    """[(words, heredoc_bodies)] for each simple command; quotes keep their text inside one word."""
    segs, words, cur, have = [], [], [], False
    bodies, pending = [], []  # pending heredoc delimiters to read at the next newline
    i, n, q = 0, len(text), None

    def flush_word():
        nonlocal cur, have
        if have:
            words.append("".join(cur))
        cur, have = [], False

    def end_segment():
        nonlocal words, bodies
        flush_word()
        if words:
            segs.append((words, bodies))
        words, bodies = [], []

    while i < n:
        c = text[i]
        if q:
            if c == q:
                q = None
            elif c == "\\" and q == '"' and i + 1 < n:
                i += 1
                cur.append(text[i])
            else:
                cur.append(c)
            i += 1
            continue
        if c in "'\"":
            q, have = c, True
        elif c == "\\" and i + 1 < n:
            i += 1
            if text[i] != "\n":
                cur.append(text[i]); have = True
        elif c == "<" and text.startswith("<<", i) and not text.startswith("<<<", i):
            m = re.match(r"<<-?\s*(['\"]?)([\w.-]+)\1", text[i:])
            if m:
                pending.append(m.group(2))
                i += m.end()
                continue
            cur.append(c); have = True
        elif c == "\n":
            if pending:
                j = i + 1
                for delim in pending:
                    body = []
                    while j < n:
                        k = text.find("\n", j)
                        line = text[j:k if k != -1 else n]
                        j = (k + 1) if k != -1 else n
                        if line.strip() == delim:
                            break
                        body.append(line)
                    bodies.append("\n".join(body))
                pending = []
                end_segment()
                i = j
                continue
            end_segment()
        elif c in ";&|(){}" and not (c in "{}" and (cur or have)):
            end_segment()
        elif c == "#" and not (cur or have):
            k = text.find("\n", i)
            i = k if k != -1 else n
            continue
        elif c in " \t":
            flush_word()
        else:
            cur.append(c); have = True
        i += 1
    end_segment()
    return segs


def _strip_prefix(words):
    """Drop env assignments and wrapper commands in front of the real command word."""
    w = list(words)
    while w:
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w[0]):
            w = w[1:]
        elif os.path.basename(w[0]) in WRAPPERS:
            name = os.path.basename(w[0])
            w = w[1:]
            while w and (w[0].startswith("-") or re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", w[0])):
                w = w[1:]
            if name == "timeout" and w:
                w = w[1:]
        elif os.path.basename(w[0]) == "timeout" and len(w) > 1:
            w = w[1:]
            while w and w[0].startswith("-"):
                w = w[1:]
            w = w[1:]
        else:
            break
    return w


# --- repositories -------------------------------------------------------------------------------------

def _git(directory, *args):
    try:
        r = subprocess.run(["git", "-C", directory, *args], capture_output=True, text=True, timeout=3,
                           stdin=subprocess.DEVNULL)
        return r.stdout if r.returncode == 0 else None
    except (OSError, subprocess.SubprocessError):
        return None


def _remote_urls(directory):
    out = _git(directory, "config", "--get-regexp", r"^remote\..*\.url$")
    if out is None:
        return None
    return [line.split(None, 1)[1] for line in out.splitlines() if " " in line]


def _in_repo(directory):
    """True/False when the directory's remotes say, None when it cannot be told (fail closed by the caller)."""
    urls = _remote_urls(directory)
    if urls is None:
        return None
    return any(REPO in u for u in urls)


def _current_branch(directory):
    out = _git(directory, "symbolic-ref", "--short", "-q", "HEAD")
    return out.strip() if out else None


def _expand(path, base):
    path = os.path.expanduser(path)
    return path if os.path.isabs(path) else os.path.join(base, path)


# --- the judgments ------------------------------------------------------------------------------------

def _is_main(ref, directory):
    ref = ref.lstrip("+")
    if ref == "HEAD":
        ref = _current_branch(directory) or ""
    return re.sub(r"^refs/heads/", "", ref) == "main"


def _git_push(args, directory):
    """Reason when `git <args>` (after `push`) writes main of conversio-connect, else None."""
    positional, i, all_refs = [], 0, False
    value_opts = {"-o", "--push-option", "--receive-pack", "--exec", "--repo", "--signed"}
    repo_opt = None
    while i < len(args):
        a = args[i]
        if a in ("--all", "--mirror"):
            all_refs = True
        elif a in value_opts:
            if a == "--repo" and i + 1 < len(args):
                repo_opt = args[i + 1]
            i += 1
        elif a.startswith("--repo="):
            repo_opt = a.split("=", 1)[1]
        elif a.startswith("-"):
            pass
        else:
            positional.append(a)
        i += 1
    remote = repo_opt or (positional[0] if positional else None)
    refspecs = positional[1:] if not repo_opt else positional
    if remote and ("/" in remote or ":" in remote or remote.endswith(".git")):
        if REPO not in remote:
            return None
    else:
        in_repo = _in_repo(directory)
        if in_repo is False:
            return None
        if remote and in_repo:
            url = (_git(directory, "config", "--get", f"remote.{remote}.url") or "").strip()
            if url and REPO not in url:
                return None
    if all_refs:
        return "git push --all/--mirror from a conversio-connect clone includes main"
    for spec in refspecs:
        dst = spec.split(":", 1)[1] if ":" in spec else spec
        if spec.startswith(":"):
            dst = spec[1:]
        if _is_main(dst, directory) or (":" not in spec and _is_main(spec, directory)):
            return f"git push of `{spec}` writes main of conversio-connect"
    if not refspecs and _current_branch(directory) == "main":
        return "git push from the main branch of conversio-connect"
    return None


def _repo_of_gh(args, directory):
    """True when the gh command targets conversio-connect, False for another repo, None if unknown."""
    for k, a in enumerate(args):
        if a in ("-R", "--repo") and k + 1 < len(args):
            return REPO in args[k + 1]
        if a.startswith("--repo="):
            return REPO in a.split("=", 1)[1]
    return _in_repo(directory)


def _method(args):
    method, has_body = None, False
    for k, a in enumerate(args):
        if a in ("-X", "--method", "--request") and k + 1 < len(args):
            method = args[k + 1].upper()
        elif a.startswith("-X") and len(a) > 2:
            method = a[2:].upper()
        elif a.startswith(("--method=", "--request=")):
            method = a.split("=", 1)[1].upper()
        elif a in ("-f", "-F", "--field", "--raw-field", "--input", "-d", "--data", "--json", "--form", "-T",
                   "--upload-file") or a.startswith(("--data-", "-d", "--field=", "--raw-field=", "--input=")) \
                and a not in ("-G",):
            has_body = True
    return method or ("POST" if has_body else "GET")


def _api_reason(text_args, directory, in_repo_hint=None):
    """Reason for a GitHub REST or GraphQL call that merges or writes main, else None."""
    method = _method(text_args)
    for a in text_args:
        if "graphql" in a and any(GRAPHQL_MERGE.search(b) for b in text_args):
            if in_repo_hint is not False:
                return "a GraphQL call that merges or moves a ref"
        if MERGE_PATH.search(a + " ") or REF_PATH.search(a + " "):
            if method == "GET":
                continue
            names_repo = REPO in a
            placeholder = "{owner}" in a or "{repo}" in a
            if names_repo or (placeholder and (in_repo_hint if in_repo_hint is not None else _in_repo(directory)) is not False):
                kind = "writes main" if REF_PATH.search(a + " ") else "merges a PR by hand"
                return f"a {method} call that {kind}"
    return None


def _segment_reason(words, directory, depth, state):
    w = _strip_prefix(words)
    if not w:
        return None, directory
    cmd = os.path.basename(w[0])
    rest = w[1:]
    if cmd in ("cd", "pushd") and rest:
        return None, _expand(rest[0], directory)
    if cmd == "git":
        d, k = directory, 0
        while k < len(rest) and rest[k].startswith("-"):
            if rest[k] == "-C" and k + 1 < len(rest):
                d = _expand(rest[k + 1], d); k += 2
            elif rest[k] in ("-c", "--git-dir", "--work-tree", "--namespace") and k + 1 < len(rest):
                k += 2
            else:
                k += 1
        if k < len(rest) and rest[k] == "push":
            return _git_push(rest[k + 1:], d), directory
        if k < len(rest) and rest[k] in ("checkout", "switch"):
            state["switched"] = True  # a later commit in this command may land on another branch
        if k < len(rest) and rest[k] == "commit" and not state.get("switched"):
            if _in_repo(d) and _current_branch(d) == "main":
                return "git commit on the main branch of conversio-connect (work happens on a branch, never on main)", directory
        return None, directory
    if cmd == "gh":
        pos = [a for a in rest if not a.startswith("-")]
        flat = [a for a in rest]
        if pos[:2] == ["pr", "merge"]:
            repo = _repo_of_gh(flat, directory)
            if repo is not False:
                return "gh pr merge merges a PR by hand", directory
        if pos[:1] == ["api"]:
            repo = _repo_of_gh(flat, directory)
            reason = _api_reason(flat[flat.index("api") + 1:] if "api" in flat else flat, directory,
                                 None if repo is None else repo)
            if reason:
                return reason, directory
        return None, directory
    if cmd in ("curl", "wget", "http", "https", "xh"):
        if any("api.github.com" in a for a in rest):
            reason = _api_reason(rest, directory, True)
            if reason:
                return reason, directory
        return None, directory
    if cmd in SHELLS and "-c" in rest[:3]:
        k = rest.index("-c")
        if k + 1 < len(rest):
            return _reason(rest[k + 1], directory, depth + 1), directory
        return None, directory
    if cmd == "eval":
        return _reason(" ".join(rest), directory, depth + 1), directory
    # A script the command runs.
    script = None
    if cmd in SHELLS or cmd in INTERPRETERS or re.match(r"python[\d.]*$", cmd):
        script = next((a for a in rest if not a.startswith("-")), None)
        if cmd in INTERPRETERS or re.match(r"python[\d.]*$", cmd):
            inline = rest[rest.index("-c") + 1] if "-c" in rest[:4] and len(rest) > rest.index("-c") + 1 else None
            if inline is None and "-e" in rest[:4] and len(rest) > rest.index("-e") + 1:
                inline = rest[rest.index("-e") + 1]
            if inline is not None:
                for pat, why in SCRIPT_PATTERNS:
                    if pat.search(inline):
                        return why, directory
                return None, directory
    elif cmd in ("source", ".") and rest:
        script = rest[0]
    elif "/" in w[0]:
        script = w[0]
    if script and depth < MAX_DEPTH:
        path = _expand(script, directory)
        try:
            if os.path.isfile(path) and os.path.getsize(path) <= MAX_FILE:
                with open(path, encoding="utf-8", errors="replace") as fh:
                    body = fh.read()
                if cmd in INTERPRETERS or re.match(r"python[\d.]*$", cmd) or path.endswith((".py", ".js", ".mjs", ".ts", ".rb")):
                    for pat, why in SCRIPT_PATTERNS:
                        if pat.search(body):
                            return f"{why} ({script})", directory
                else:
                    reason = _reason(body, directory, depth + 1)
                    if reason:
                        return f"{reason} (in {script})", directory
        except OSError:
            pass
    return None, directory


def _reason(command, directory, depth=0):
    if depth > MAX_DEPTH:
        return None
    directory = directory or os.getcwd()
    # Command substitutions run too: judge their text as commands.
    for m in re.finditer(r"\$\(([^()]*)\)|`([^`]*)`", command):
        sub = _reason(m.group(1) or m.group(2), directory, depth + 1)
        if sub:
            return sub
    state = {}
    for words, bodies in split_segments(command):
        reason, directory = _segment_reason(words, directory, depth, state)
        if reason:
            return reason
        stripped = _strip_prefix(words)
        if bodies and stripped and (os.path.basename(stripped[0]) in SHELLS):
            for body in bodies:
                reason = _reason(body, directory, depth + 1)
                if reason:
                    return reason
    return None


def refuse(event):
    """(status, message) for a PreToolUse event: 2 when the command writes main or merges by hand, else 0."""
    try:
        lock = lock_file()
        if not os.path.exists(lock):
            return 0, ""
        if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") != "Bash":
            return 0, ""
        inp = event.get("tool_input") or {}
        command = str(inp.get("command") or "") if isinstance(inp, dict) else ""
        if not command.strip():
            return 0, ""
        cwd = event.get("cwd") if isinstance(event.get("cwd"), str) and event.get("cwd") else os.getcwd()
        what = _reason(command, cwd)
        if not what:
            return 0, ""
        return 2, MESSAGE.format(what=what, lock=lock)
    except Exception:
        return 0, ""
