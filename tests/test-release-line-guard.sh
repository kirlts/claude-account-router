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

# call <session> <tool> <cwd> <json tool_input>  -> exit code of the hook
call() {
  python3 - "$1" "$2" "$3" "$4" "$TRANSCRIPT" <<'PY' | "$HOOKS" run >"$WORK/err" 2>&1
import json, sys
s, tool, cwd, inp, tr = sys.argv[1:6]
print(json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "cwd": cwd, "tool_input": json.loads(inp),
                  "session_id": s, "transcript_path": tr}))
PY
  echo $?
}
post() {  # <session>: PostToolUse after an allowed call
  python3 - "$1" <<'PY' | "$HOOKS" run >/dev/null 2>&1
import json, sys
print(json.dumps({"hook_event_name": "PostToolUse", "tool_name": "Edit", "cwd": "/", "tool_input": {}, "session_id": sys.argv[1]}))
PY
}
# answer <label>: append the user's structured AskUserQuestion answer to the transcript
answer() {
  python3 - "$1" "$TRANSCRIPT" <<'PY'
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
reset() { : > "$TRANSCRIPT"; rm -rf "$RELEASE_LINE_GUARD_DIR"; git -C "$WORK/cc" checkout -q -- . ; git -C "$WORK/cc" clean -qfd; sleep 0.02; }

# --- behaviors: each returns 0 when the behavior holds ------------------------------------------

b_blocks_without_approval() {
  reset
  [ "$(call s1 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 2 ] || return 1
  [ "$(call s1 Write "$WORK" "$(edit "$WORK/cc/scripts/release/new.sh")")" = 2 ] || return 1
  [ "$(call s1 NotebookEdit "$WORK" "{\"notebook_path\": \"$WORK/cc/release-controller/n.ipynb\"}")" = 2 ] || return 1
  grep -q 'AskUserQuestion' "$WORK/err" && grep -q 'Aprobar' "$WORK/err" || return 1
  # an "Aprobar" given before the refusal does not count
  reset; answer Aprobar; sleep 0.05
  [ "$(call s1 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 2 ]
}

b_passes_with_approval() {
  reset
  call s2 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")" >/dev/null
  sleep 0.05; answer Aprobar; sleep 0.05
  [ "$(call s2 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 0 ] || return 1
  # the worktree too, and a repository cloned over ssh
  call s2 Edit "$WORK" "$(edit "$WORK/cc-wt/scripts/release/r.sh")" >/dev/null
  sleep 0.05; answer Aprobar; sleep 0.05
  [ "$(call s2 Edit "$WORK" "$(edit "$WORK/cc-wt/scripts/release/r.sh")")" = 0 ]
}

b_rechazar_does_not_pass() {
  reset
  call s3 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")" >/dev/null
  sleep 0.05; answer Rechazar; sleep 0.05
  [ "$(call s3 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 2 ]
}

b_reblocks_after_change() {
  reset
  call s4 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")" >/dev/null
  sleep 0.05; answer Aprobar; sleep 0.05
  [ "$(call s4 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 0 ] || return 1
  echo two > "$WORK/cc/release-controller/a.js"   # the approved edit lands
  post s4
  [ "$(call s4 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 0 ] || return 1   # still the approved work
  echo three-by-someone-else >> "$WORK/cc/scripts/release/r.sh"                                # not through a call of this session
  [ "$(call s4 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")")" = 2 ]
}

b_approval_follows_approved_edits() {
  reset
  call s5 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")" >/dev/null
  sleep 0.05; answer Aprobar; sleep 0.05
  call s5 Edit "$WORK" "$(edit "$WORK/cc/release-controller/a.js")" >/dev/null
  echo two > "$WORK/cc/release-controller/a.js"; post s5
  [ "$(call s5 Write "$WORK" "$(edit "$WORK/cc/release-controller/b.js")")" = 0 ]
}

b_ignores_other_repos_and_paths() {
  reset
  [ "$(call s6 Edit "$WORK" "$(edit "$WORK/other/release-controller/a.js")")" = 0 ] || return 1
  [ "$(call s6 Edit "$WORK" "$(edit "$WORK/cc/src/x.js")")" = 0 ] || return 1
  [ "$(call s6 Write "$WORK" "$(edit "$WORK/cc/release-controller-notes.md")")" = 0 ] || return 1
  [ "$(call s6 Bash "$WORK/other" "$(bash_in "echo x > release-controller/a.js")")" = 0 ] || return 1
  [ "$(call s6 Bash "$WORK/cc" "$(bash_in "cat release-controller/a.js | grep one > /dev/null; ls scripts/release")")" = 0 ] || return 1
  [ "$(call s6 Edit "$WORK" "$(edit "/tmp/release-controller/zzz.js")")" = 0 ]
}

b_blocks_shell_writes() {
  reset
  local cc="$WORK/cc" c
  printf -- '--- a/release-controller/a.js\n+++ b/release-controller/a.js\n' > "$WORK/p.diff"
  while IFS= read -r c; do
    [ -z "$c" ] && continue
    reset
    [ "$(call s7 Bash "$cc" "$(bash_in "$c")")" = 2 ] || { echo "   not blocked: $c" >&2; return 1; }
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
  [ "$(call s7 Bash "$cc" "$(bash_in "echo hi > src/y.js && sed -i s/one/two/ src/x.js && git status && cp src/x.js /tmp/zz")")" = 0 ]
}

# --- running ------------------------------------------------------------------------------------

BEHAVIORS=(b_blocks_without_approval b_passes_with_approval b_rechazar_does_not_pass b_reblocks_after_change
           b_approval_follows_approved_edits b_ignores_other_repos_and_paths b_blocks_shell_writes)
LABELS=("blocks a write without approval" "passes with a recorded Aprobar" "Rechazar does not pass"
        "blocks again after the folders change" "the approval follows the approved edits"
        "ignores other repositories and paths" "blocks shell writes into the folders")
# one sabotage per behavior: file, sed expression
SAB_FILE=lib/release_line_guard.py
SAB=('s/^def refuse(event):/def refuse(event):\n    return 0, ""/'
     's/^def last_approval(transcript_path):/def last_approval(transcript_path):\n    return None/'
     's/any(v == APPROVE for v in answers.values())/any(True for v in answers.values())/'
     's/^def tree_hash(top):/def tree_hash(top):\n    return "x"/'
     's/^def after(event):/def after(event):\n    return/'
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
