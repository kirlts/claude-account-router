"""Live commitments: what the person asked of this session that must survive a compaction.

Martín, 2026-12-08: a session forgot what he had asked for after its context was compacted and he had to repeat it. A session that
keeps such a list writes it to ~/.cache/claude-tmp/compromisos/<session_id>.md (the short list, added at every prompt) and may keep the
full library of patterns in <session_id>.biblioteca.md (added when the session starts, resumes or is compacted: Claude Code fires
SessionStart with source "compact" after a compaction, so the session reads the whole library at least once before the next one).
Only that session receives them, so no other word space is contaminated. The files are the session's own text and are never judged here.
Fails open: a missing or unreadable file adds nothing.
"""
import os

DIR = os.path.join(os.path.expanduser("~"), ".cache", "claude-tmp", "compromisos")
SHORT_MAX = 4500


def _read(name, limit):
    try:
        with open(os.path.join(DIR, name), encoding="utf-8") as f:
            text = f.read(limit + 1).strip()
    except OSError:
        return ""
    return text[:limit] if text else ""


RELEVO_FLAG = "RELEVO-ACTIVO.txt"
RELEVO_MAX_AGE_S = 48 * 3600


def _relevo_pointer(cwd):
    """A new session has no file of its own. While the hand-over flag is fresh and the session opened in a folder the flag lists,
    it gets a one-time pointer to the hand-over document at SessionStart. The pointer is conditional, so a session that is not
    about the engagement ignores it."""
    flag = os.path.join(DIR, RELEVO_FLAG)
    try:
        import time
        if time.time() - os.path.getmtime(flag) > RELEVO_MAX_AGE_S:
            return ""
        with open(flag, encoding="utf-8") as f:
            lines = [ln.strip() for ln in f.read().splitlines() if ln.strip()]
    except OSError:
        return ""
    if not lines:
        return ""
    document, folders = lines[0], lines[1:]
    here = os.path.realpath(os.path.expanduser(str(cwd or "")))
    if not any(here == os.path.realpath(os.path.expanduser(x)) for x in folders):
        return ""
    return ("RELEVO DEL ENCARGO UCM (gestión y ejecución, cuenta compartida cerca de su límite semanal): si Martín te abrió esta sesión para "
            "retomar el encargo UCM como gestión o como ejecución, lo primero que haces, antes de responder, es leer COMPLETO con la herramienta "
            "Read " + document + " y seguir su sección «Lo urgente». Si tu tarea no es de UCM, ignora este aviso.")


def context(session_id, event_name="UserPromptSubmit", cwd=None):
    sid = "".join(c for c in str(session_id or "") if c.isalnum() or c == "-")
    if not sid:
        return ""
    own = _read(sid + ".md", SHORT_MAX)
    if not own and event_name == "SessionStart":
        return _relevo_pointer(cwd)
    parts = [own]
    library = os.path.join(DIR, sid + ".biblioteca.md")
    if event_name == "SessionStart" and os.path.exists(library):
        # Claude Code caps what a hook adds to the context (about 10,000 characters), so the library is not pasted: the session
        # is told to read it whole with its own file tool, which has no such cap.
        parts.append("AL INICIAR, RETOMAR O TRAS UNA COMPACTACIÓN: lo primero que haces, antes de responder, es leer COMPLETO con la herramienta Read "
                     + library + " (patrones que Martín ya tuvo que repetir, con su cuándo, su conducta y su prueba). Después sigues con lo que estabas haciendo.")
    return "\n\n".join(p for p in parts if p)
