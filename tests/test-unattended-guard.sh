#!/usr/bin/env bash
# Tests for the unattended gate (lib/unattended_guard.py through claude-account-hooks run, and bin/claude-e2e).
#
#   ./tests/test-unattended-guard.sh
#
# Nothing here launches an agent. Each case writes a small transcript, hands the hook an event as text and reads its verdict.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export UNATTENDED_GATE_FILE="$TMP/gate" UNATTENDED_STATE_DIR="$TMP/state"
SID="11111111-2222-3333-4444-555555555555"

transcript() {  # $1 = file, rest = rows: H human, N notification, C compaction, S sidechain human
  local f="$1"; shift; : > "$f"
  for r in "$@"; do
    case "$r" in
      H) echo '{"type":"user","origin":{"kind":"human"},"message":{"content":"hola"}}' >> "$f" ;;
      N) echo '{"type":"user","message":{"content":"<task-notification>x</task-notification>"}}' >> "$f" ;;
      C) echo '{"type":"user","isCompactSummary":true,"message":{"content":"This session is being continued"}}' >> "$f" ;;
      S) echo '{"type":"user","isSidechain":true,"origin":{"kind":"human"},"message":{"content":"sub"}}' >> "$f" ;;
    esac
  done
}
agent() {  # $1 = transcript, $2 = tool name; prints the hook's exit status
  printf '{"hook_event_name":"PreToolUse","tool_name":"%s","session_id":"%s","transcript_path":"%s","cwd":"%s","tool_input":{"prompt":"x"}}' \
    "${2:-Agent}" "$SID" "$1" "$TMP" | "$HOOKS" run >/dev/null 2>"$TMP/err"; echo $?
}
expect() {  # $1 = wanted status, $2 = got, $3 = name
  if [ "$1" = "$2" ]; then ok "$3"; else no "$3 (wanted $1, got $2: $(head -c 200 "$TMP/err"))"; fi
}

T="$TMP/t.jsonl"

echo "switch off"
transcript "$T" H C N C N
expect 0 "$(agent "$T")" "armed transcript, no switch file: allowed"

echo "$SID" > "$UNATTENDED_GATE_FILE"
echo "when it arms"
transcript "$T" H N N;            expect 0 "$(agent "$T")" "no compaction yet: allowed"
transcript "$T" H N C N;          expect 0 "$(agent "$T")" "first compaction, the person wrote before it: allowed"
transcript "$T" H C H N C N;      expect 0 "$(agent "$T")" "the person wrote between the two compactions: allowed"
transcript "$T" H C N N C N;      expect 2 "$(agent "$T")" "a whole window without the person: refused"
grep -q "claude-e2e" "$TMP/err" && ok "the refusal names the command to record" || no "the refusal names the command to record"
transcript "$T" H C N C N H;      expect 0 "$(agent "$T")" "the person wrote after the last compaction: allowed"
transcript "$T" H C S N C N;      expect 2 "$(agent "$T")" "a subagent's own prompt does not count as the person: refused"
transcript "$T" N C N;            expect 2 "$(agent "$T")" "a session with no message of the person at all, compacted: refused"
transcript "$T" H C N N C N;      expect 0 "$(agent "$T" Bash)" "other tools are never refused"
echo "other-session" > "$UNATTENDED_GATE_FILE"
expect 0 "$(agent "$T")" "switch lists another session: allowed"
echo "*" > "$UNATTENDED_GATE_FILE"
expect 2 "$(agent "$T")" "switch with *: refused"

echo "the recorded test"
export CLAUDE_CODE_SESSION_ID="$SID"
"$ROOT/bin/claude-e2e" -- true >/dev/null 2>&1
expect 2 "$(agent "$T")" "a test that passed on its first run: still refused"
grep -q "never failed" "$TMP/err" && ok "and it says why" || no "and it says why"
"$ROOT/bin/claude-e2e" -- 'echo falta-publicar; exit 3' >/dev/null 2>&1; st=$?
[ "$st" = 3 ] && ok "claude-e2e returns the command's exit code" || no "claude-e2e returns the command's exit code ($st)"
expect 0 "$(agent "$T")" "a failing run on record: allowed"
"$ROOT/bin/claude-e2e" >/dev/null 2>&1; st=$?
[ "$st" = 3 ] && ok "claude-e2e with no arguments re-runs the recorded command" || no "re-run ($st)"

echo "after a compaction"
ctx() { printf '{"hook_event_name":"SessionStart","source":"%s","session_id":"%s","transcript_path":"%s","cwd":"%s"}' "$1" "$SID" "$T" "$TMP" | "$HOOKS" run 2>/dev/null; }
ctx compact | grep -q "falta-publicar" && ok "the test and the tail of its last failing run come back" || no "the test comes back after a compaction"
ctx startup | grep -q "END-TO-END" && no "nothing on an ordinary start" || ok "nothing on an ordinary start"
rm -rf "$UNATTENDED_STATE_DIR"
ctx compact | grep -q "claude-e2e -- <command>" && ok "armed and nothing recorded: the session is told what is owed" || no "armed and nothing recorded"
transcript "$T" H C H C
ctx compact | grep -q "claude-e2e" && no "not armed, nothing recorded: silent" || ok "not armed, nothing recorded: silent"

echo "fails open"
transcript "$T" H C N C N
printf '{"hook_event_name":"PreToolUse","tool_name":"Agent","session_id":"%s","transcript_path":"%s/missing.jsonl","cwd":"%s","tool_input":{}}' "$SID" "$TMP" "$TMP" | "$HOOKS" run >/dev/null 2>&1
expect 0 "$?" "missing transcript: allowed"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
