#!/usr/bin/env bash
# Tests for focus mode (lib/focus_guard.py through claude-account-hooks run, and bin/claude-focus).
#
#   ./tests/test-focus.sh
set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"; F="$ROOT/bin/claude-focus"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export FOCUS_STATE_DIR="$TMP/state" CLAUDE_CODE_SESSION_ID="11111111-2222-3333-4444-555555555555" EFICIENCIA_GUARD=0
SID="$CLAUDE_CODE_SESSION_ID"; T="$TMP/t.jsonl"; PLAN="$TMP/plan.md"; echo "# plan" > "$PLAN"
hook() {  # $1 = event name; prints the hook's stdout
  printf '{"hook_event_name":"%s","session_id":"%s","transcript_path":"%s","cwd":"%s","prompt":"hola"}' "$1" "$SID" "$T" "$TMP" | "$HOOKS" run 2>/dev/null
}
has() { if grep -q -- "$2" <<<"$1"; then ok "$3"; else no "$3 (got: $(head -c 200 <<<"$1"))"; fi; }
hasnt() { if grep -q -- "$2" <<<"$1"; then no "$3"; else ok "$3"; fi; }
human='{"type":"user","origin":{"kind":"human"},"message":{"content":"hola"}}'
bg='{"type":"assistant","message":{"content":[{"type":"tool_use","name":"Bash","input":{"command":"x","run_in_background":true}}]}}'
plain='{"type":"assistant","message":{"content":[{"type":"text","text":"listo"}]}}'

echo "off: nothing is added and nothing is refused"
printf '%s\n%s\n' "$human" "$plain" > "$T"
hasnt "$(hook UserPromptSubmit)" "FOCUS" "no context without a focus"
hasnt "$(hook Stop)" '"block"' "stop allowed without a focus"

echo "on needs a plan; a row needs its command, plan section and sentence"
"$F" on --plan "$TMP/none.md" >/dev/null 2>&1 && no "on without a plan file" || ok "on refuses a missing plan"
"$F" on --plan "$PLAN" >/dev/null && ok "on with a plan" || no "on with a plan"
"$F" add a --titulo "A exists" --cmd "test -e $TMP/a" >/dev/null 2>&1 && no "row without sentence" || ok "row without plan and sentence refused"
"$F" add a --titulo "A exists" --cmd "test -e $TMP/a" --plan "plan.md, 1" --frase "«quiero A» (Martín, 14-12)" >/dev/null; ok "row a added"
touch "$TMP/b"
"$F" add b --titulo "B exists" --cmd "test -e $TMP/b" --plan "plan.md, 2" --frase "«y B» (Martín, 14-12)" >/dev/null
"$F" pregunta q --texto "¿Vale el recorrido X?" --plan "plan.md, 3" --frase "«eso lo decido yo» (Martín, 14-12)" >/dev/null

echo "approval needs a measured list; a row green at the start is kept and says so"
"$F" aprobar >/dev/null 2>&1 && no "approved without running" || ok "approval refused before the first run"
"$F" run >/dev/null
out="$("$F" status)"
has "$out" "| a | A exists | ROJA" "a is red"
has "$out" "| verde | «y B»" "b is recorded as green at the start"
has "$(hook UserPromptSubmit)" "todavía no está aprobada" "context asks for the approval"
hasnt "$(hook Stop)" '"block"' "stop allowed before the approval (the person is in the conversation)"
"$F" aprobar >/dev/null

echo "after the approval: context lists what is left; stop is refused with a red row and nothing running"
ctx="$(hook UserPromptSubmit)"
has "$ctx" "MODO FOCUS ENCENDIDO (1 de 3" "context counts the rows"
has "$ctx" "PREGUNTA A MARTÍN" "context shows the open question"
has "$(hook Stop)" '"block"' "stop refused: a is red, nothing in the background"
printf '%s\n%s\n' "$human" "$bg" > "$T"
hasnt "$(hook Stop)" '"block"' "stop allowed: the turn launched background work"
printf '%s\n%s\n' "$human" "$plain" > "$T"
"$F" espera a --por "PR en la cola" >/dev/null
hasnt "$(hook Stop)" '"block"' "stop allowed: the red row declares what it waits for"
"$F" run a >/dev/null
has "$(hook Stop)" '"block"' "a run clears the wait: refused again"
"$F" limite a --dato "gh api dio 403 con las dos credenciales" >/dev/null
hasnt "$(hook Stop)" '"block"' "stop allowed: a measured limit of someone else"

echo "the command of a row may change with a reason; the list may not change silently"
"$F" cmd a --cmd "test -e $TMP/a2" --razon "el archivo cambió de nombre" >/dev/null
hasnt "$(hook UserPromptSubmit)" "DIFIERE" "a fixed command is not a change of the agreement"
"$F" add c --titulo "C" --cmd "false" --plan "plan.md, 9" --frase "inventada" >/dev/null
has "$(hook UserPromptSubmit)" "DIFIERE DE LA QUE MARTÍN APROBÓ" "an added row is reported"
"$F" quitar c --razon "no la pidió" >/dev/null
hasnt "$(hook UserPromptSubmit)" "DIFIERE" "back to the approved list"

echo "it turns itself off when every check is green and every question is answered"
touch "$TMP/a2"; "$F" run >/dev/null
has "$("$F" status)" "Focus ENCENDIDO" "still on: the question is open"
"$F" responder q --texto "sí, vale" >/dev/null; "$F" run >/dev/null
has "$("$F" status)" "Focus APAGADO: 3 de 3" "off by itself"
hasnt "$(hook UserPromptSubmit)" "FOCUS" "no context once off"
has "$(env -u CLAUDE_CODE_SESSION_ID "$F")" "todas las filas en verde" "the bare command prints the latest report"

echo "off by the session leaves its reason; another session takes it over"
export CLAUDE_CODE_SESSION_ID="22222222-2222-3333-4444-555555555555"
"$F" on --plan "$PLAN" >/dev/null; "$F" add z --titulo Z --cmd false --plan "plan.md, 1" --frase "«Z» (Martín)" >/dev/null; "$F" run >/dev/null
"$F" off >/dev/null 2>&1 && no "off without a reason" || ok "off needs a reason"
export CLAUDE_CODE_SESSION_ID="33333333-2222-3333-4444-555555555555"
has "$("$F" retomar 22222222-2222-3333-4444-555555555555)" "| z | Z | ROJA" "taken over with its rows"
has "$("$F" off --razon "Martín lo detuvo")" "quedaban 1 filas" "off records what was left"

printf '\n%d passed, %d failed\n' "$pass" "$fail"; [ "$fail" = 0 ]
