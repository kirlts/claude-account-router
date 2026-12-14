"""Memory guard: no session starts a heavy command while the machine is short of memory.

When memory runs out the kernel's OOM killer picks the biggest process, which on this desktop is VS Code, and
every Claude session dies with it. Most of the memory at night goes to type checks, builds, browser tests and
subagents started by sessions. This refuses, in every session, a new one of those while MemAvailable (from
/proc/meminfo) is under the threshold:

- Bash commands that run a type check, a build, a test runner, a browser or a container build;
- the Agent tool (a subagent is another full process with its own tools).

It never stops or signals anything that already runs: a signal only goes to a pid the command itself started.
Thresholds: MEMORY_GUARD_MIN_MB (default 4096) for Bash, MEMORY_GUARD_AGENT_MIN_MB (default 3072) for agents.
`MEMORY_GUARD=0` or the file ~/.config/claude-account-router/no-memory-guard turns it off.
"""
import os
import re

HOME = os.path.expanduser("~")
CONFIG = os.path.join(HOME, ".config", "claude-account-router")

HEAVY = re.compile(
    r"(^|[\s/;&|(])("
    r"tsc\b|vite\s+build|vitest|jest\b|playwright|chromium|"
    r"(npm|pnpm|yarn|bun)\s+(run\s+)?(build|test|typecheck|lint|e2e)|npx\s+(tsc|vite|vitest|playwright|eslint)|"
    r"deno\s+(test|check|bundle|compile)|docker\s+(build|compose\s+up|buildx)|docker-compose\s+up|"
    r"cargo\s+(build|test)|pytest|pesado\.sh"
    r")"
)

MESSAGE = (
    "Refused by the memory guard: {what} while the machine has {avail} MB available (threshold {min} MB, "
    "swap used {swap} MB). If memory runs out the kernel kills VS Code and every Claude session with it. "
    "Wait until memory frees up (`free -m`), or run it later; nothing else was stopped."
)


def meminfo(path="/proc/meminfo"):
    """(available_mb, swap_used_mb)."""
    vals = {}
    with open(os.environ.get("MEMORY_GUARD_MEMINFO") or path, encoding="utf-8") as f:
        for line in f:
            k, v = line.split(":", 1)
            vals[k] = int(v.split()[0])
    return vals["MemAvailable"] // 1024, (vals.get("SwapTotal", 0) - vals.get("SwapFree", 0)) // 1024


def _off():
    return os.environ.get("MEMORY_GUARD") == "0" or os.path.exists(os.path.join(CONFIG, "no-memory-guard"))


def refuse(event):
    """(status, message) for a PreToolUse event: 2 when a heavy command would start while memory is short."""
    if _off():
        return 0, ""
    tool = event.get("tool_name") or ""
    inp = event.get("tool_input") or {}
    if tool == "Bash":
        m = HEAVY.search(inp.get("command") or "")
        if not m:
            return 0, ""
        what, minimum = f"`{m.group(2).strip()}`", int(os.environ.get("MEMORY_GUARD_MIN_MB") or 4096)
    elif tool in ("Agent", "Task"):
        what, minimum = "a new subagent", int(os.environ.get("MEMORY_GUARD_AGENT_MIN_MB") or 3072)
    else:
        return 0, ""
    try:
        avail, swap = meminfo()
    except (OSError, KeyError, ValueError):
        return 0, ""
    if avail >= minimum:
        return 0, ""
    return 2, MESSAGE.format(what=what, avail=avail, min=minimum, swap=swap)
