#!/usr/bin/env bash
# Tests for the recipients guard: a held real recipient never enters a command, a seed, a
# setting or an outgoing call, and a session never edits the list.
#
#   ./tests/test-recipients-guard.sh
#
# Nothing here sends anything. Each case hands the hook an event as text and reads its verdict,
# against a temporary list. The recipients are built from parts so this file does not trip the guard.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
MAIL="persona""@""cliente-real.example"; TEL="+56 9 1234"" 5678"
LISTA="$TMP/destinos-rete""nidos.txt"
VAR="DESTINOS_RETE""NIDOS"
printf '%s  # correo\n%s  # teléfono\n' "$MAIL" "$TEL" > "$LISTA"

verdict() {  # $1 = tool, $2 = text, [$3 = file path]
  python3 - "$1" "$2" "${3:-}" <<'PY' | env "$VAR=$LISTA" EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1
import json, sys
tool, text, path = sys.argv[1], sys.argv[2], sys.argv[3]
key = "command" if tool == "Bash" else ("content" if tool == "Write" else "new_string" if tool == "Edit" else "body")
inp = {key: text}
if path: inp["file_path"] = path
print(json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": inp, "session_id": "t"}))
PY
  echo $?
}
expect() { local want="$1" name="$2"; shift 2; local got; got="$(verdict "$@")"; [ "$got" = "$want" ] && ok "$name" || no "$name (esperado $want, salió $got)"; }

expect 2 "un comando que envía a un correo retenido se rechaza"      Bash "curl -X POST https://api.example/send -d to=$MAIL"
expect 2 "un guion en línea con el correo se rechaza"                Bash "python3 -c \"enviar('$MAIL')\""
expect 0 "buscar el correo en un archivo se permite"                 Bash "grep -rn '$MAIL' docs/"
expect 2 "buscar y redirigir a un archivo se rechaza"                Bash "grep -rn '$MAIL' docs/ > semilla.json"
expect 2 "el correo en una semilla JSON se rechaza"                  Write "{\"aviso\": \"$MAIL\"}" "/tmp/x/semilla.json"
expect 2 "el correo en un guion se rechaza"                          Write "TO='$MAIL'" "/tmp/x/enviar.py"
expect 0 "el correo en un documento .md se permite"                  Write "UCM escala a $MAIL" "/tmp/x/notas.md"
expect 2 "el teléfono con espacios en un comando se rechaza"         Bash "node enviar.mjs --to '$TEL'"
expect 2 "el teléfono sin código de país en un comando se rechaza"   Bash "node enviar.mjs --to 912345678"
expect 2 "el teléfono en una llamada MCP se rechaza"                 mcp__whatsapp__send "para ${TEL// /}"
expect 2 "el correo en mayúsculas se rechaza"                        Bash "mail -s hola $(printf '%s' "$MAIL" | tr a-z A-Z)"
expect 0 "un comando sin destinos retenidos se permite"              Bash "echo hola && ls"
expect 0 "otro correo se permite"                                    Bash "curl -d to=prueba@nuestra.example https://api.example/send"
expect 0 "leer la lista se permite"                                  Bash "cat $LISTA"
expect 2 "editar la lista con un comando se rechaza"                 Bash "sed -i '1d' $LISTA"
expect 2 "vaciar la lista con una redirección se rechaza"            Bash "cat /dev/null > $LISTA"
expect 2 "editar la lista con Edit se rechaza"                       Edit "" "$LISTA"
expect 2 "sobrescribir la lista con Write se rechaza"                Write "" "$LISTA"

printf '\n%d ok, %d fallas\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
