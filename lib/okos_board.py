"""OKOS board: one shared file where every OKOS session says what it is doing, and reads what the others said.

Martín, 2026-12-14 02:5x: two sessions on different accounts were working on the same platform without
knowing of each other (one building a write path that already existed, the other writing production by SQL).
«necesito que conversen, que las dos estén enteradas de lo que están haciendo cada una».

The board is ~/.local/share/okos-board/board.jsonl, one JSON line per entry: at, session, name, kind, text.
`okos-board post` writes; the hook injects into every session that is in OKOS (the okos_arranque marker) the
entries other sessions wrote since that session last saw the board, on UserPromptSubmit, SessionStart and
PostToolUse. A session never misses an entry because it was compacted: the cursor is per session, on disk.
Off with OKOS_BOARD=0 or ~/.config/claude-account-router/no-okos-board.
"""
import json
import os
import time

HOME = os.path.expanduser("~")
CONFIG = os.path.join(HOME, ".config", "claude-account-router")
MAX_INJECT = 12
MAX_TEXT = 900


def board_dir():
    return os.environ.get("OKOS_BOARD_DIR") or os.path.join(HOME, ".local", "share", "okos-board")


def board_file():
    return os.path.join(board_dir(), "board.jsonl")


def _cursor_path(session):
    return os.path.join(board_dir(), "seen", f"{session}.json")


def disabled():
    return os.environ.get("OKOS_BOARD", "1") == "0" or os.path.exists(os.path.join(CONFIG, "no-okos-board"))


def entries():
    out = []
    try:
        with open(board_file(), encoding="utf-8") as f:
            for n, line in enumerate(f):
                try:
                    e = json.loads(line)
                    e["_n"] = n
                    out.append(e)
                except ValueError:
                    continue
    except OSError:
        pass
    return out


def post(session, name, kind, text):
    os.makedirs(board_dir(), exist_ok=True)
    e = {"at": time.strftime("%Y-%m-%d %H:%M"), "session": session or "", "name": name or "", "kind": kind or "note",
         "text": " ".join(str(text).split())[:4000]}
    with open(board_file(), "a", encoding="utf-8") as f:
        f.write(json.dumps(e, ensure_ascii=False) + "\n")
    return e


def _in_okos(session):
    try:
        import okos_arranque
        return os.path.exists(okos_arranque._session_path(session))
    except Exception:
        return False


def _seen(session):
    try:
        with open(_cursor_path(session), encoding="utf-8") as f:
            return int(json.load(f).get("n", -1))
    except (OSError, ValueError):
        return None


def _set_seen(session, n):
    os.makedirs(os.path.dirname(_cursor_path(session)), exist_ok=True)
    with open(_cursor_path(session), "w", encoding="utf-8") as f:
        json.dump({"n": n, "at": time.time()}, f)


def context(event):
    """Entries other sessions wrote since this session last looked. A session new to the board gets the last ones."""
    if disabled():
        return ""
    session = str(event.get("session_id") or "")
    if not session or not (_in_okos(session) or os.environ.get("OKOS_BOARD_ALL") == "1"):
        return ""
    es = entries()
    if not es:
        return ""
    seen = _seen(session)
    last = es[-1]["_n"]
    if seen is None:
        new = [e for e in es if e.get("session") != session][-MAX_INJECT:]
    else:
        new = [e for e in es if e["_n"] > seen and e.get("session") != session]
    _set_seen(session, last)
    if not new:
        return ""
    lines = [f"OKOS BOARD — {len(new)} new from other sessions (shared file {board_file()}; "
             f"reply or say what you are doing with `okos-board post \"...\"`; read all with `okos-board read`):"]
    for e in new[-MAX_INJECT:]:
        t = e.get("text", "")
        t = t if len(t) <= MAX_TEXT else t[:MAX_TEXT] + " …"
        lines.append(f"- {e.get('at','')} [{e.get('name') or e.get('session','')[:8]}] {e.get('kind','note')}: {t}")
    if len(new) > MAX_INJECT:
        lines.append(f"  ({len(new) - MAX_INJECT} older not shown: `okos-board read`)")
    return "\n".join(lines)
