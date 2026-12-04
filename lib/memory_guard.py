"""Refuses a memory-heavy command while the machine is short of memory.

On 2026-12-04 at 00:58 the notebook froze and had to be restarted. Measured in the journal of that
boot: the batch merge queue was running its full battery (its own unit, capped at 9 GB), six agents
were working at once, and 8 `npm exec tsc` processes started straight from agents' shells died of
out-of-memory in four minutes before the kernel OOM killer fired. `npm run type-check` and builds
already wait for a heavy seat (`scripts/with-heavy-seat.sh` in conversio-connect); a bare `npx tsc`,
a test battery or a headless browser test does not. Martín: «no puede volver a pasar».

A heavy command runs when the machine has at least MEMORY_GUARD_MIN_GB of available memory (6 by
default), or when it already goes through the heavy seat. Otherwise it is refused before it starts,
with the measured number, so the agent waits or routes it through the seat.

Judged from the command text and /proc/meminfo, never by running anything. Fails open.
"""
import os
import re

HEAVY = re.compile(
    r"(^|[\s;&|(])("
    r"(npx|bunx|pnpm\s+exec|npm\s+exec)\s+(-y\s+|--yes\s+)?(tsc|vitest|playwright|vite\s+build|jest)\b"
    r"|tsc\s+(--noEmit|-p|--build|-b)\b"
    r"|vitest(\s+run)?\b"
    r"|playwright\s+test\b"
    r"|vite\s+build\b"
    r"|npm\s+(run\s+)?(test|build|ci:local|type-check|e2e)\b"
    r"|deno\s+test\b"
    r")"
)
SEAT = re.compile(r"with-heavy-seat\.sh|pesado\.sh|OKOS_HEAVY_SEAT_HELD=1")


def available_gb():
    try:
        with open("/proc/meminfo") as f:
            for line in f:
                if line.startswith("MemAvailable:"):
                    return int(line.split()[1]) / 1024 / 1024
    except OSError:
        return None
    return None


def refuse(event):
    if os.environ.get("MEMORY_GUARD", "1") == "0":
        return 0, ""
    if event.get("hook_event_name") != "PreToolUse" or event.get("tool_name") != "Bash":
        return 0, ""
    command = str((event.get("tool_input") or {}).get("command") or "")
    if not HEAVY.search(command) or SEAT.search(command):
        return 0, ""
    avail = available_gb()
    try:
        minimum = float(os.environ.get("MEMORY_GUARD_MIN_GB", "6"))
    except ValueError:
        minimum = 6.0
    if avail is None or avail >= minimum:
        return 0, ""
    return 2, (
        f"Blocked: this machine has {avail:.1f} GB of memory available and a heavy command "
        f"(type check, build, test battery or browser test) needs at least {minimum:g} GB. "
        "On 2026-12-04 00:58 the notebook froze from exactly this.\n"
        "Instead: wait until other heavy work ends (check with `free -g`), or run it through the "
        "heavy seat: `bash scripts/with-heavy-seat.sh <label> -- <command>` from conversio-connect."
    )
