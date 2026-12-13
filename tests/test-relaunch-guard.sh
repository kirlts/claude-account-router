#!/usr/bin/env bash
# Tests for the relaunch notice (lib/relaunch_guard.py through claude-account-hooks run). Nothing here runs a command:
# each case writes a small transcript, hands the hook a PostToolUse event as text and reads the context it adds.
#
#   ./tests/test-relaunch-guard.sh

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export UNATTENDED_GATE_FILE="$TMP/gate" UNATTENDED_STATE_DIR="$TMP/state"
SID="11111111-2222-3333-4444-555555555555"; T="$TMP/t.jsonl"

launch() {  # $1 = id, $2 = command, $3 = background (true|false)
  printf '{"type":"assistant","timestamp":"2026-12-13T21:00:00Z","message":{"content":[{"type":"tool_use","id":"%s","name":"Bash","input":{"command":"%s","run_in_background":%s}}]}}\n' "$1" "$2" "${3:-true}" >> "$T"
}
done_() {  # $1 = id, $2 = status, $3 = exit code
  printf '{"type":"user","message":{"content":"<task-notification><tool-use-id>%s</tool-use-id><status>%s</status><summary>Background command completed (exit code %s)</summary></task-notification>"}}\n' "$1" "$2" "$3" >> "$T"
}
after() {  # $1 = id, $2 = command, $3 = background; prints the hook output
  printf '{"hook_event_name":"PostToolUse","tool_name":"Bash","session_id":"%s","transcript_path":"%s","cwd":"%s","tool_use_id":"%s","tool_input":{"command":"%s","run_in_background":%s},"tool_response":{}}' \
    "$SID" "$T" "$TMP" "$1" "$2" "${3:-true}" | "$HOOKS" run 2>/dev/null
}
said() { grep -q "RELANZADO" <<<"$1"; }
yes_() { if said "$1"; then ok "$2"; else no "$2"; fi; }
not_() { if said "$1"; then no "$2"; else ok "$2"; fi; }

echo "$SID" > "$UNATTENDED_GATE_FILE"
: > "$T"; launch a1 "./e2e.sh"; done_ a1 failed 1; launch a2 "./e2e.sh"
not_ "$(after a2 ./e2e.sh)" "second launch: silent"
launch a3 "./e2e.sh"
yes_ "$(after a3 ./e2e.sh)" "third launch, none ended well: told to split it"
after a3 ./e2e.sh | grep -q "3 veces" && ok "the notice counts the launches" || no "the notice counts the launches"
: > "$T"; launch a1 "./e2e.sh"; launch a2 "./e2e.sh"
yes_ "$(after a3 ./e2e.sh)" "launches with no notification (stopped) count; the current one is added if the transcript lacks it"
: > "$T"; launch a1 "./e2e.sh"; done_ a1 completed 0; launch a2 "./e2e.sh"; done_ a2 failed 1; launch a3 "./e2e.sh"
not_ "$(after a3 ./e2e.sh)" "one earlier launch ended well: silent"
: > "$T"; launch a1 "./e2e.sh"; launch a2 "./other.sh"; launch a3 "./e2e.sh x"; launch a4 "./e2e.sh"
not_ "$(after a4 ./e2e.sh)" "different commands are not added together"
: > "$T"; launch a1 "./e2e.sh" false; launch a2 "./e2e.sh" false; launch a3 "./e2e.sh" false
not_ "$(after a3 ./e2e.sh false)" "foreground commands are never counted"
: > "$T"; launch a1 "./e2e.sh"; launch a2 "./e2e.sh"; launch a3 "./e2e.sh"
echo "other" > "$UNATTENDED_GATE_FILE"
not_ "$(after a3 ./e2e.sh)" "switch lists another session: silent"
rm -f "$UNATTENDED_GATE_FILE"
not_ "$(after a3 ./e2e.sh)" "no switch file: silent"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
