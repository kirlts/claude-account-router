#!/usr/bin/env bash
# Tests for the efficiency question: a session woken by a result, whose previous turn launched nothing, is asked once per
# stretch of waiting to justify how it works; also after a compaction. It blocks nothing and is off without its switch.
#
#   ./tests/test-efficiency-question.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
T=$(mktemp -d "${CLAUDE_CODE_TMPDIR:-$HOME/.cache/claude-tmp}/prueba-pregunta.XXXX"); trap 'rm -rf "$T"' EXIT
export EFFICIENCY_QUESTION_SWITCH="$T/switch" RUTA_DIR="$T/ruta"
MARK="ESTÁS TRABAJANDO DE LA FORMA MÁS EFICIENTE"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
# transcript rows: h (Martín), n (task notification), p (peer), c (compaction), t (assistant text), g (assistant launches an
# agent), b (assistant launches a background command), f (assistant runs a foreground command), q (the question was injected)
tr() { local f="$T/$1.jsonl"; shift; : > "$f"; for l in "$@"; do
  case "$l" in
    h) echo '{"type":"user","origin":{"kind":"human"},"message":{"content":"hola"}}' ;;
    n) echo '{"type":"user","origin":{"kind":"task-notification"},"message":{"content":"<task-notification>x</task-notification>"}}' ;;
    p) echo '{"type":"user","origin":{"kind":"peer"},"message":{"content":"Another Claude session sent a message"}}' ;;
    c) echo '{"type":"user","isCompactSummary":true,"message":{"content":"summary"}}' ;;
    t) echo '{"type":"assistant","message":{"content":[{"type":"text","text":"Sin cambios."}]}}' ;;
    g) echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Agent","id":"a1","input":{"prompt":"x"}}]}}' ;;
    b) echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","id":"b1","input":{"command":"x","run_in_background":true}}]}}' ;;
    f) echo '{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","id":"f1","input":{"command":"ls"}}]}}' ;;
    q) echo '{"type":"attachment","attachment":{"type":"hook_additional_context","content":["¿ESTÁS TRABAJANDO DE LA FORMA MÁS EFICIENTE? ..."]}}' ;;
  esac >> "$f"; done; echo "$f"; }
ask() { jq -nc --arg t "$1" --arg p "${2:-<task-notification>x</task-notification>}" --arg e "${3:-UserPromptSubmit}" --arg s "${4:-}" \
  '{hook_event_name:$e,session_id:"s1",transcript_path:$t,prompt:$p,source:$s,cwd:"/home/kirlts"}' | "$HOOKS" run 2>/dev/null | jq -r '.hookSpecificOutput.additionalContext // ""' | grep -c "$MARK"; }
asked() { [ "$(ask "${@:2}")" -ge 1 ] && ok "asks: $1" || no "silent: $1"; }
quiet() { [ "$(ask "${@:2}")" = 0 ] && ok "silent: $1" || no "asks: $1"; }

f=$(tr wait h g n t)
quiet "switch absent" "$f"
echo "otra" > "$T/switch"; quiet "switch names another session" "$f"
echo "s1" > "$T/switch"
asked "a result arrives after a turn that launched nothing" "$f"
asked "a message from another session arrives after an idle turn" "$f" "Another Claude session sent a message: x"
quiet "Martín writes: he is the control" "$f" "¿cómo va?"
quiet "the previous turn launched an agent" "$(tr l1 h t n g)"
quiet "the previous turn launched a background command" "$(tr l2 h t n b)"
asked "a foreground command is not a launch" "$(tr l3 h g n f)"
quiet "first result after Martín's message, nothing to compare yet" "$(tr first h)"
quiet "already asked in this stretch of waiting" "$(tr once h g n t q n t)"
asked "a new launch followed by idle turns opens a new stretch" "$(tr again h g n t q n g n t)"
quiet "asked, then Martín wrote, then the session launched" "$(tr hum h g n t q h b)"
asked "asked before a compaction, idle again after it" "$(tr comp h g n t q c t n t)"
asked "after a compaction, whatever the transcript" "$f" "" SessionStart compact
quiet "a session that starts fresh" "$f" "" SessionStart startup
echo "*" > "$T/switch"; asked "switch with a star covers every session" "$f"
printf '{"type":"user"\nnot json\n' > "$T/bad.jsonl"; quiet "a broken transcript fails open" "$T/bad.jsonl"
quiet "a missing transcript fails open" "$T/none.jsonl"
jq -nc --arg t "$f" '{hook_event_name:"PreToolUse",tool_name:"Agent",session_id:"s1",transcript_path:$t,tool_input:{prompt:"x"}}' | "$HOOKS" run >/dev/null 2>&1
[ $? = 0 ] && ok "it never blocks a tool" || no "blocked a tool"
q=$(jq -nc --arg t "$f" '{hook_event_name:"SessionStart",session_id:"s1",transcript_path:$t,source:"compact",cwd:"/home/kirlts"}' | "$HOOKS" run 2>/dev/null | jq -r '.hookSpecificOutput.additionalContext // ""')
echo "$q" | grep -q "probablemente estás haciendo algo mal" && ok "it states the premise that something is probably wrong" || no "the premise is missing"
echo "$q" | grep -q "(4) Mientras esperas" && echo "$q" | grep -q "intención" && ok "it asks what to check against the plan and the original intent" || no "the fourth question is missing"

printf '\n%d passed, %d failed\n' "$pass" "$fail"
[ "$fail" = 0 ]
