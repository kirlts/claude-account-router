#!/usr/bin/env bash
# Tests for the release line lock (lib/release_line_guard.py, decision 27 of the deployment spec).
#
#   ./tests/test-release-line-guard.sh
#
# Throwaway repositories and a throwaway state directory; nothing outside $WORK is touched. Each
# behavior runs against the real guard, and then against a copy with one line sabotaged, which must
# make that behavior fail ("goes red").

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }

WORK="$(mktemp -d)"
trap 'rm -rf "$WORK"' EXIT
export RELEASE_LINE_GUARD_DIR="$WORK/state"
export HOME="$WORK/home"; mkdir -p "$HOME"

mkrepo() {  # $1 = dir, $2 = remote url
  mkdir -p "$1/release-controller" "$1/scripts/release" "$1/src"
  git -C "$1" init -q . && git -C "$1" remote add origin "$2"
  echo one > "$1/release-controller/a.js"; echo one > "$1/scripts/release/r.sh"; echo one > "$1/src/x.js"
  git -C "$1" add -A && git -C "$1" -c user.email=t@t -c user.name=t commit -qm init
}
mkrepo "$WORK/cc" "https://github.com/alanberstein1/conversio-connect.git"
mkrepo "$WORK/other" "https://github.com/someone/else.git"
mkrepo "$WORK/cc-ssh" "git@github.com:alanberstein1/conversio-connect.git"
git -C "$WORK/cc" worktree add -q -b wt "$WORK/cc-wt" 2>/dev/null

TRANSCRIPT="$WORK/transcript.jsonl"
HOOKS=""  # set per run: the bin to test
MAIN="$(git -C "$WORK/cc" symbolic-ref --short HEAD)"
printf '#!/bin/sh\ncat "%s/ghstate" 2>/dev/null || echo OPEN\n' "$WORK" > "$WORK/gh"; chmod +x "$WORK/gh"
export RELEASE_LINE_GH="$WORK/gh" RELEASE_LINE_GH_TTL=0

# call <session> <tool> <cwd> <json tool_input>  -> exit code of the hook
# TR overrides the transcript path, AGENT sets agent_id (a subagent of that session)
call() {
  python3 - "$1" "$2" "$3" "$4" "${TR:-$TRANSCRIPT}" "${AGENT:-}" <<'PY' | "$HOOKS" run >"$WORK/err" 2>&1
import json, sys
s, tool, cwd, inp, tr, agent = sys.argv[1:7]
e = {"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd, "tool_input": json.loads(inp),
     "session_id": s, "transcript_path": tr}
if agent:
    e["agent_id"] = agent
print(json.dumps(e))
PY
  echo $?
}
# answer <label> [transcript]: append the user's structured AskUserQuestion answer
answer() {
  python3 - "$1" "${2:-$TRANSCRIPT}" <<'PY'
import json, sys, datetime
label, path = sys.argv[1:3]
q = "Cambiar release-controller/a.js para corregir el orden de publicacion?"
e = {"type": "user", "timestamp": datetime.datetime.now(datetime.timezone.utc).isoformat().replace("+00:00", "Z"),
     "message": {"role": "user", "content": [{"type": "tool_result", "content": "ok"}]},
     "toolUseResult": {"questions": [{"question": q, "header": "Linea", "multiSelect": False,
                                      "options": [{"label": "Aprobar", "description": "x"}, {"label": "Rechazar", "description": "y"}]}],
                       "answers": {q: label}}}
open(path, "a").write(json.dumps(e) + "\n")
PY
}
edit() { printf '{"file_path": "%s", "old_string": "a", "new_string": "b"}' "$1"; }
bash_in() { python3 -c 'import json,sys; print(json.dumps({"command": sys.argv[1]}))' "$1"; }
reset() {
  : > "$TRANSCRIPT"; rm -rf "$RELEASE_LINE_GUARD_DIR" "$WORK/proj" "$WORK/ghstate"; unset RELEASE_LINE_GUARD_NOW TR AGENT
  git -C "$WORK/cc" checkout -q -f "$MAIN"; git -C "$WORK/cc" clean -qfd; sleep 0.02
}
CCA="$WORK/cc/release-controller/a.js"
# approve <session>: refusal, the question, the answer
approve() { call "$1" Edit "$WORK" "$(edit "$CCA")" >/dev/null; sleep 0.05; answer Aprobar "${2:-}"; sleep 0.05; }

# --- behaviors: each returns 0 when the behavior holds ------------------------------------------

b_blocks_without_approval() {
  reset
  [ "$(call s1 Edit "$WORK" "$(edit "$CCA")")" = 2 ] || return 1
  [ "$(call s1 Write "$WORK" "$(edit "$WORK/cc/scripts/release/new.sh")")" = 2 ] || return 1
  [ "$(call s1 NotebookEdit "$WORK" "{\"notebook_path\": \"$WORK/cc/release-controller/n.ipynb\"}")" = 2 ] || return 1
  grep -q 'AskUserQuestion' "$WORK/err" && grep -q 'Aprobar' "$WORK/err" || return 1
  reset; answer Aprobar; sleep 0.05      # an "Aprobar" given before the refusal does not count
  [ "$(call s1 Edit "$WORK" "$(edit "$CCA")")" = 2 ]
}

b_task_scope() {
  reset; approve s2
  [ "$(call s2 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  echo two > "$CCA"; echo two >> "$WORK/cc/scripts/release/r.sh"     # the folders change, no new question
  [ "$(call s2 Write "$WORK" "$(edit "$WORK/cc/release-controller/b.js")")" = 0 ] || return 1
  [ "$(call s2 Bash "$WORK/cc" "$(bash_in "echo x >> scripts/release/r.sh")")" = 0 ] || return 1
  [ "$(call s2 Edit "$WORK" "$(edit "$WORK/cc/scripts/release/r.sh")")" = 0 ]
}

b_rechazar_does_not_pass() {
  reset
  call s3 Edit "$WORK" "$(edit "$CCA")" >/dev/null
  sleep 0.05; answer Rechazar; sleep 0.05
  [ "$(call s3 Edit "$WORK" "$(edit "$CCA")")" = 2 ]
}

b_other_branch_asks_again() {
  reset; approve s4
  [ "$(call s4 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  git -C "$WORK/cc" checkout -q -b other-task
  [ "$(call s4 Edit "$WORK" "$(edit "$CCA")")" = 2 ] || return 1
  [ "$(call s4 Edit "$WORK" "$(edit "$WORK/cc-wt/scripts/release/r.sh")")" = 2 ]   # another worktree, its own branch
}

b_subagent_inherits() {
  reset; approve s5
  AGENT=a1 call s5 Edit "$WORK" "$(edit "$CCA")" | grep -qx 0 || return 1             # same session_id, agent_id set
  mkdir -p "$WORK/proj/s5/subagents"; : > "$WORK/proj/s5.jsonl"; cp "$TRANSCRIPT" "$WORK/proj/s5.jsonl"
  TR="$WORK/proj/s5/subagents/agent-a1.jsonl" AGENT=a1 call s5-agent Edit "$WORK" "$(edit "$CCA")" | grep -qx 0 || return 1   # parent from the path
  # a subagent before any approval is told to report to its parent
  reset; mkdir -p "$WORK/proj/s5b/subagents"; : > "$WORK/proj/s5b.jsonl"
  [ "$(TR="$WORK/proj/s5b/subagents/agent-a2.jsonl" AGENT=a2 call s5b Edit "$WORK" "$(edit "$CCA")")" = 2 ] || return 1
  grep -q 'subagent' "$WORK/err"
}

b_other_session_blocked() {
  reset; approve s6
  [ "$(call s6 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  : > "$WORK/other-transcript.jsonl"
  [ "$(TR="$WORK/other-transcript.jsonl" call s6-other Edit "$WORK" "$(edit "$CCA")")" = 2 ]
}

b_approval_expires() {
  reset; approve s7
  [ "$(call s7 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  export RELEASE_LINE_GUARD_NOW="$(python3 -c 'import time; print(time.time() + 11 * 3600)')"
  [ "$(call s7 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1                       # 11 h: still valid
  export RELEASE_LINE_GUARD_NOW="$(python3 -c 'import time; print(time.time() + 13 * 3600)')"
  [ "$(call s7 Edit "$WORK" "$(edit "$CCA")")" = 2 ]
}

b_ends_with_the_pull_request() {
  reset; approve s8
  [ "$(call s8 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  echo OPEN > "$WORK/ghstate"
  [ "$(call s8 Edit "$WORK" "$(edit "$CCA")")" = 0 ] || return 1
  echo MERGED > "$WORK/ghstate"
  [ "$(call s8 Edit "$WORK" "$(edit "$CCA")")" = 2 ]
}

b_ignores_other_repos_and_paths() {
  reset
  [ "$(call s9 Edit "$WORK" "$(edit "$WORK/other/release-controller/a.js")")" = 0 ] || return 1
  [ "$(call s9 Edit "$WORK" "$(edit "$WORK/cc/src/x.js")")" = 0 ] || return 1
  [ "$(call s9 Write "$WORK" "$(edit "$WORK/cc/release-controller-notes.md")")" = 0 ] || return 1
  [ "$(call s9 Bash "$WORK/other" "$(bash_in "echo x > release-controller/a.js")")" = 0 ] || return 1
  [ "$(call s9 Bash "$WORK/cc" "$(bash_in "cat release-controller/a.js | grep one > /dev/null; ls scripts/release")")" = 0 ] || return 1
  [ "$(call s9 Edit "$WORK" "$(edit "/tmp/release-controller/zzz.js")")" = 0 ]
}

b_blocks_shell_writes() {
  reset
  local cc="$WORK/cc" c
  printf -- '--- a/release-controller/a.js\n+++ b/release-controller/a.js\n' > "$WORK/p.diff"
  while IFS= read -r c; do
    [ -z "$c" ] && continue
    reset
    [ "$(call s10 Bash "$cc" "$(bash_in "$c")")" = 2 ] || { echo "   not blocked: $c" >&2; return 1; }
  done <<EOF
echo x > release-controller/a.js
echo x >> scripts/release/r.sh
echo x | tee scripts/release/r.sh
sed -i s/one/two/ release-controller/a.js
cp src/x.js release-controller/a.js
mv src/x.js scripts/release/x.js
rm release-controller/a.js
rm -rf scripts/release
cd release-controller && echo x > a.js
cd $WORK && git -C cc checkout HEAD~0 -- release-controller/a.js
git restore scripts/release/r.sh
bash -c 'echo x > release-controller/a.js'
touch $cc/release-controller/new.js
git apply $WORK/p.diff
EOF
  [ "$(call s10 Bash "$cc" "$(bash_in "echo hi > src/y.js && sed -i s/one/two/ src/x.js && git status && cp src/x.js /tmp/zz")")" = 0 ]
}

# --- running ------------------------------------------------------------------------------------

BEHAVIORS=(b_blocks_without_approval b_task_scope b_rechazar_does_not_pass b_other_branch_asks_again
           b_subagent_inherits b_other_session_blocked b_approval_expires b_ends_with_the_pull_request
           b_ignores_other_repos_and_paths b_blocks_shell_writes)
LABELS=("blocks a write without approval" "one Aprobar covers the task" "Rechazar does not pass"
        "another branch asks again" "a subagent inherits the approval" "another session is blocked"
        "the approval expires after 12 hours" "the approval ends with the pull request"
        "ignores other repositories and paths" "blocks shell writes into the folders")
# one sabotage per behavior: sed expression on lib/release_line_guard.py
SAB_FILE=lib/release_line_guard.py
SAB=('s/^def refuse(event):/def refuse(event):\n    return 0, ""/'
     's/^        if _now() - stored\["answered"\] >= TTL:/        if False:/; s/^    if answered is not None and rec and answered > rec\["ts"\] and/    if False and/'
     's/any(v == APPROVE for v in answers.values())/any(True for v in answers.values())/'
     's/^    key = top + "\\0" + branch$/    key = top/'
     's/^    sub = bool(event.get("agent_id"))$/    return str(event.get("session_id") or ""), transcript, bool(event.get("agent_id"))/'
     's/^    session, transcript, sub = parent_of(event)$/    session, transcript, sub = "shared", str(event.get("transcript_path") or ""), False/'
     's/^        if _now() - stored\["answered"\] >= TTL:/        if False:/'
     's/^def pr_ended(top, branch):/def pr_ended(top, branch):\n    return False/'
     's/^def _worktree_of(path):/def _worktree_of(path):\n    return (_git(_existing_ancestor(path), "rev-parse", "--show-toplevel").strip(), True)/'
     's/^def write_targets(command, cwd, depth=0):/def write_targets(command, cwd, depth=0):\n    return []/')

HOOKS="$ROOT/bin/claude-account-hooks"
printf '\n\033[1mBehaviors, against the real guard\033[0m\n'
for i in "${!BEHAVIORS[@]}"; do
  "${BEHAVIORS[$i]}" && ok "${LABELS[$i]}" || no "${LABELS[$i]}"
done

printf '\n\033[1mSabotage: each behavior goes red with its guard line broken\033[0m\n'
for i in "${!BEHAVIORS[@]}"; do
  copy="$WORK/sab$i"; mkdir -p "$copy/bin" "$copy/lib"
  cp "$ROOT"/bin/claude-account-hooks "$copy/bin/"; cp "$ROOT"/lib/*.py "$copy/lib/"
  sed -i "${SAB[$i]}" "$copy/$SAB_FILE"
  if cmp -s "$ROOT/$SAB_FILE" "$copy/$SAB_FILE"; then no "sabotage did not change the guard: ${LABELS[$i]}"; continue; fi
  HOOKS="$copy/bin/claude-account-hooks"
  if "${BEHAVIORS[$i]}" 2>/dev/null; then no "still green when sabotaged: ${LABELS[$i]}"; else ok "red when sabotaged: ${LABELS[$i]}"; fi
done

printf '\n%d ok, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
