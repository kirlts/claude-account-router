"""Refuses tool calls that could send to, or configure a send to, a held real recipient.

A message that reaches a person cannot be undone with code. So the real addresses and
numbers of a client stay out of every command, script, seed and configuration a Claude
session writes or runs, until the person releases them by hand.

The list lives in ~/.config/okos/destinos-retenidos.txt, one recipient per line. A session
may read the list and may name the recipients in prose (.md, .txt, .docx via prose tools);
it may not put them in a command, in a file that code reads, in an MCP call, nor edit the
list. Judged from the tool input as text, never by running anything.
"""
import json
import os
import re

LIST = os.path.expanduser(os.environ.get("DESTINOS_RETENIDOS", "~/.config/okos/destinos-retenidos.txt"))
PROSE = (".md", ".txt")
READ_TOOLS = {"Read", "Grep", "Glob", "LS", "TodoWrite", "ToolSearch", "ListAgents"}
WRITE_TOOLS = {"Write", "Edit", "MultiEdit", "NotebookEdit"}
READ_COMMANDS = {"grep", "rg", "ugrep", "egrep", "fgrep", "cat", "head", "tail", "wc", "diff", "ls", "find", "less", "file", "stat"}

MESSAGE = (
    "Blocked: this call names a held real recipient ({why}).\n"
    "Nothing may be sent to it, and no command, script, seed or setting may carry it, until "
    "Martín releases it by hand in ~/.config/okos/destinos-retenidos.txt. A message that reaches "
    "a person cannot be undone.\n"
    "Use an address of ours for the test. To refer to the real one, name it by its role "
    "(«the escalation address of section 5 of the rules document») or write it only in a .md or .txt file. "
    "Do not work around this by reading the value from a file at run time: if a real send is needed, ask Martín."
)


def held():
    """(emails, phone digit strings) from the list; empty when there is no list."""
    emails, phones = [], []
    try:
        with open(LIST, encoding="utf-8") as fh:
            for line in fh:
                item = line.split("#", 1)[0].strip().lower()
                if not item:
                    continue
                if "@" in item:
                    emails.append(item)
                else:
                    digits = re.sub(r"\D", "", item)
                    if len(digits) >= 8:
                        phones.append(digits)
                        if len(digits) > 9:
                            phones.append(digits[-9:])  # the national number, without the country code
    except OSError:
        pass
    return emails, phones


def found(text, emails, phones):
    low = text.lower()
    for e in emails:
        if e in low:
            return e
    squeezed = re.sub(r"[\s+().\-\\]", "", low)
    for p in phones:
        if p in squeezed:
            return "+" + p if len(p) > 9 else p
    return None


def _only_reads(command):
    parts = re.split(r"\|\||&&|[;|\n]", command)
    for part in parts:
        words = part.strip().split()
        while words and re.match(r"^[A-Za-z_][A-Za-z0-9_]*=", words[0]):
            words = words[1:]
        if not words:
            continue
        if os.path.basename(words[0]) not in READ_COMMANDS:
            return False
        if any(w.startswith(">") or w in ("-delete", "-exec", "-execdir") for w in words):
            return False
    return True


def judge(event):
    tool = str(event.get("tool_name") or "")
    inp = event.get("tool_input") or {}
    text = json.dumps(inp, ensure_ascii=False) if not isinstance(inp, str) else inp
    path = str(inp.get("file_path") or inp.get("notebook_path") or "") if isinstance(inp, dict) else ""
    real_list = os.path.realpath(LIST)
    # The list itself: a session never edits it, by a file tool or by a command.
    if tool in WRITE_TOOLS and path and os.path.realpath(os.path.expanduser(path)) == real_list:
        return "editing the list of held recipients"
    if tool == "Bash":
        command = str(inp.get("command") or "") if isinstance(inp, dict) else text
        if ("destinos-retenidos" in command or "DESTINOS_RETENIDOS" in command) and not _only_reads(command):
            return "a command that touches the list of held recipients"
    emails, phones = held()
    if not emails and not phones:
        return None
    if tool in READ_TOOLS:
        return None
    hit = found(text, emails, phones)
    if hit is None:
        return None
    if tool in WRITE_TOOLS:
        return None if path.lower().endswith(PROSE) else "%s in a file that is not prose (%s)" % (hit, os.path.basename(path) or "no path")
    if tool == "Bash":
        command = str(inp.get("command") or "") if isinstance(inp, dict) else text
        return None if _only_reads(command) else "%s in a command" % hit
    return "%s in a %s call" % (hit, tool or "tool")


def refuse(event):
    """Exit status and message for the hook: 2 with the reason, or 0."""
    why = judge(event)
    if why is None:
        return 0, ""
    return 2, MESSAGE.format(why=why)
