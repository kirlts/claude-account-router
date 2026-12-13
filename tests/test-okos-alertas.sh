#!/usr/bin/env bash
# Tests for the open alerts in a session that named OKOS (lib/okos_alertas.py through claude-account-hooks run):
# a new alert shown in full once, then one line on EVERY turn (never suppressed when the set is unchanged);
# issues labeled aviso as one more separate line on every turn, from a second request; the ETag and the 304 path; no alerts, nothing; a failing,
# slow or missing gh adds nothing and does not break the hook; sessions that never named OKOS are not served.
#
#   ./tests/test-okos-alertas.sh
#
# Nothing here calls GitHub: gh is a fake script that answers from files, honors If-None-Match and counts its calls.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }
has() { if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no aparece '$3' en: ${2:0:400})"; fi; }
hasnt() { if printf '%s' "$2" | grep -qF -- "$3"; then no "$1 (aparece '$3')"; else ok "$1"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/config/claude-account-router" "$TMP/state"
export XDG_CONFIG_HOME="$TMP/config" XDG_STATE_HOME="$TMP/state" CUOTAS_DIR="$TMP/cuotas" EFICIENCIA_GUARD=0 ALERTAS=0
export OKOS_ARRANQUE_DIR="$TMP/arranque" OKOS_ARRANQUE_GH="$TMP/fake-gh" OKOS_ALERTAS_GH="$TMP/fake-gh"
export OKOS_ALERTAS_DIR="$TMP/alertas" FAKE="$TMP"
cat > "$TMP/config/claude-account-router/okos-arranque.conf" <<'X'
repo dueno/repo
base kb-okos/knowledge-base
entrada kb-okos/knowledge-base/comprobado/Arranque.md
activa okos|ocos
X
cat > "$TMP/fake-gh" <<'X'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/llamadas.log"
case "$(cat "$FAKE/modo" 2>/dev/null)" in
  falla) echo "error connecting to api.github.com" >&2; exit 1 ;;
  lento) sleep 10; exit 0 ;;
esac
case "$*" in
  *contents/*) echo "# Arranque"; echo "Regla de prueba." ;;
  *commits\?path=*) echo "2026-12-12T10:00:00Z" ;;
  *issues\?labels=aviso\&state=open*)
    etag="$(cat "$FAKE/etag-aviso" 2>/dev/null || echo '"a0"')"
    if printf '%s' "$*" | grep -qF "If-None-Match: $etag"; then
      printf 'HTTP/2.0 304 Not Modified\nEtag: %s\n\n' "$etag"; exit 1
    fi
    printf 'HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\nEtag: %s\n\n' "$etag"
    cat "$FAKE/avisos.json" 2>/dev/null || echo '[]' ;;
  *issues\?labels=alerta\&state=open*)
    etag="$(cat "$FAKE/etag")"
    if printf '%s' "$*" | grep -qF "If-None-Match: $etag"; then
      printf 'HTTP/2.0 304 Not Modified\nEtag: %s\n\n' "$etag"; exit 1
    fi
    printf 'HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\nEtag: %s\n\n' "$etag"
    cat "$FAKE/issues.json" ;;
  *) echo "llamada inesperada: $*" >&2; exit 1 ;;
esac
X
chmod +x "$TMP/fake-gh"

issue() { python3 -c 'import json,sys
print(json.dumps({"number":int(sys.argv[1]),"title":sys.argv[2],"created_at":sys.argv[3],"body":sys.argv[4]}))' "$@"; }
SINCE="$(date -u -d '-2 hours' +%Y-%m-%dT%H:%M:%SZ)"
BODY=$'<!-- cause: x -->\n\nLine is not publishing since 12:00.\n\nDiagnostic command: `bash scripts/release/diagnose.sh --line`\n\nFix command: none'
set_issues() { printf '[%s]' "$(IFS=,; echo "$*")" > "$TMP/issues.json"; }
set_avisos() { printf '[%s]' "$(IFS=,; echo "$*")" > "$TMP/avisos.json"; }
set_etag_aviso() { printf '%s' "\"$1\"" > "$TMP/etag-aviso"; }
set_etag() { printf '%s' "\"$1\"" > "$TMP/etag"; }
modo() { printf '%s' "$1" > "$TMP/modo"; }
alertas_calls() { [ -f "$TMP/llamadas.log" ] && grep -c 'issues?labels=alerta' "$TMP/llamadas.log" || echo 0; }
avisos_calls() { [ -f "$TMP/llamadas.log" ] && grep -c 'issues?labels=aviso' "$TMP/llamadas.log" || echo 0; }
contexto() { python3 -c 'import json,sys
t=sys.stdin.read().strip()
print(json.loads(t)["hookSpecificOutput"]["additionalContext"] if t else "")'; }
evento() {  # $1 event, $2 session, $3 prompt
  python3 -c 'import json,sys; print(json.dumps({"hook_event_name":sys.argv[1],"session_id":sys.argv[2],"prompt":sys.argv[3],"tool_name":"Bash","tool_input":{"command":"ls"},"cwd":"/tmp"}))' \
    "$1" "$2" "$3" | "$HOOKS" run 2>/dev/null
}
prompt() { evento UserPromptSubmit "$1" "$2" | contexto; }
tool() { evento PostToolUse "$1" "" | contexto; }

modo ok; set_etag e1; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")"

echo "Sesiones que no nombraron OKOS"
check "un mensaje sin OKOS: nada" "$(prompt s0 'revisa el correo')" ""
check "una herramienta sin OKOS: nada" "$(tool s0)" ""
check "sin mención, GitHub no se consulta" "$(alertas_calls)" "0"

echo "Una alerta nueva"
out="$(prompt s1 'seguimos con OKOS')"
has "el mensaje que nombra OKOS trae el contexto de arranque" "$out" "Contexto de OKOS"
has "la alerta nueva sale completa: número" "$out" "#101"
has "título" "$out" "Release line is stopped"
has "desde cuándo" "$out" "hace 2 h"
has "comando de diagnóstico del cuerpo" "$out" "bash scripts/release/diagnose.sh --line"
hasnt "no copia el comando de arreglo" "$out" "Fix command"
out="$(tool s1)"
hasnt "después de una herramienta ya no sale completa" "$out" "Release line is stopped"
check "conjunto idéntico: la línea con su número llega igual, en cada turno" "$out" "Alertas ya mostradas y todavía abiertas: #101"
check "otro mensaje con el mismo conjunto: la línea otra vez" "$(prompt s1 'más')" "Alertas ya mostradas y todavía abiertas: #101"
check "y otra herramienta: la línea otra vez" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #101"

echo "Cada sesión lleva su propio estado"
has "otra sesión recibe la alerta completa en su primer mensaje con OKOS" "$(prompt s2 'hablemos de ocos')" "Release line is stopped"
check "y después, con el mismo conjunto, la línea" "$(tool s2)" "Alertas ya mostradas y todavía abiertas: #101"

echo "ETag y 304"
before="$(alertas_calls)"
out="$(tool s1)"
check "con el mismo ETag la respuesta es 304: sin alerta completa nueva, solo la línea" "$out" "Alertas ya mostradas y todavía abiertas: #101"
grep 'issues?labels=alerta' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "e1"' && ok "la consulta lleva If-None-Match con el ETag guardado" || no "falta If-None-Match"
check "cada mensaje y cada herramienta consulta (no hay caché de tiempo)" "$(( $(alertas_calls) - before ))" "1"
set_etag e2; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")" "$(issue 102 'Queue is blocked' "$SINCE" 'No command here')"
out="$(tool s1)"
has "ETag nuevo: la alerta 102 sale completa" "$out" "Queue is blocked"
has "sin comando en el cuerpo, lo dice" "$out" "el issue no declara comando"
has "la 101 queda en la línea" "$out" "#101"
hasnt "la 101 no se repite completa" "$out" "Release line is stopped"
check "tras mostrar la 102, el mismo conjunto repite solo la línea con los dos números" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #101, #102"
set_etag e2b; set_issues "$(issue 102 'Queue is blocked' "$SINCE" 'No command here')"
check "se cerró la 101: llega la línea con las abiertas ya mostradas" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #102"
check "y después, la línea otra vez" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #102"
set_etag e2c; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")" "$(issue 102 'Queue is blocked' "$SINCE" 'No command here')"
tool s1 >/dev/null

echo "Sin alertas"
set_etag e3; set_issues
check "sin alertas abiertas no agrega nada (mensaje)" "$(prompt s1 'ya')" ""
check "sin alertas abiertas no agrega nada (herramienta)" "$(tool s1)" ""
set_etag e4; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")"
has "una alerta que se cerró y reabrió sale completa otra vez" "$(tool s1)" "Release line is stopped"

echo "Fallas"
set_etag e5
modo falla
check "gh falla: nada y el hook termina bien" "$(tool s1)" ""
evento PostToolUse s1 "" >/dev/null; check "gh falla: código de salida 0" "$?" "0"
modo ok
check "tras la falla, con el mismo conjunto, sigue la línea de las ya mostradas" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #101"
modo lento
t0=$(date +%s); out="$(OKOS_ALERTAS_TIMEOUT=1 tool s1)"; t1=$(date +%s)
check "gh lento: nada" "$out" ""
[ $((t1 - t0)) -lt 6 ] && ok "gh lento: corta a tiempo ($((t1 - t0)) s)" || no "gh lento tardó $((t1 - t0)) s"
modo ok
printf 'basura' > "$TMP/issues.json"; set_etag e6
check "respuesta ilegible: nada" "$(tool s1)" ""
set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")"
OKOS_ALERTAS_GH=/no/existe check "sin gh: nada" "$(OKOS_ALERTAS_GH=/no/existe tool s1)" ""
check "OKOS_ALERTAS=0 apaga el aviso" "$(OKOS_ALERTAS=0 tool s1)" ""
hasnt "el registro no contiene credenciales" "$(cat "$TMP/alertas/okos-alertas.log")" "ghp_"

echo "Avisos (trabajo olvidado)"
set_etag f1; set_issues
set_etag_aviso a1; set_avisos "$(issue 201 'PR 4511 without movement for 9 days' "$SINCE" 'x')" "$(issue 202 'Branch x has commits and no PR' "$SINCE" 'x')"
out="$(prompt s5 'OKOS')"
has "un aviso abierto llega como línea con sus números" "$out" "Avisos abiertos (trabajo olvidado, no urgentes): #201, #202"
hasnt "el título del aviso no se copia (solo números)" "$out" "without movement"
hasnt "sin alertas no aparece la línea de alertas" "$out" "Alertas ya mostradas"
check "en cada turno, otra vez la misma línea" "$(tool s5)" "Avisos abiertos (trabajo olvidado, no urgentes): #201, #202"
check "y en el siguiente" "$(tool s5)" "Avisos abiertos (trabajo olvidado, no urgentes): #201, #202"
before_a="$(avisos_calls)"; before_l="$(alertas_calls)"; tool s5 >/dev/null
check "cada turno hace una consulta por etiqueta" "$(( $(avisos_calls) - before_a )) $(( $(alertas_calls) - before_l ))" "1 1"
grep 'issues?labels=aviso' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "a1"' && ok "la consulta de avisos lleva su propio If-None-Match" || no "falta If-None-Match en avisos"
echo "  alerta y aviso juntos, separados"
set_etag f2; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")"
out="$(tool s5)"
has "la alerta nueva sale completa" "$out" "Release line is stopped"
has "los avisos van en su propia línea" "$out" "Avisos abiertos (trabajo olvidado, no urgentes): #201, #202"
hasnt "los avisos no entran en la línea de alertas" "$(printf '%s' "$out" | grep 'Alerta')" "#201"
out="$(tool s5)"
has "después: línea de alertas" "$out" "Alertas ya mostradas y todavía abiertas: #101"
has "y línea de avisos" "$out" "Avisos abiertos (trabajo olvidado, no urgentes): #201, #202"
set_etag_aviso a2; set_avisos
check "se cierran los avisos: queda solo la línea de alertas" "$(tool s5)" "Alertas ya mostradas y todavía abiertas: #101"
set_etag_aviso a3; set_avisos "$(issue 203 'Nightly failed' "$SINCE" 'x')"; set_etag f3; set_issues
check "solo avisos y sin alertas: solo la línea de avisos" "$(tool s5)" "Avisos abiertos (trabajo olvidado, no urgentes): #203"
echo "  una consulta que falla no apaga la otra"
set_etag_aviso a4; set_avisos "$(issue 204 'Stale PR' "$SINCE" 'x')"; set_etag f4; printf 'basura' > "$TMP/issues.json"
check "alertas ilegibles: los avisos llegan igual" "$(tool s5)" "Avisos abiertos (trabajo olvidado, no urgentes): #204"
set_etag f5; set_issues; set_etag_aviso a5; printf 'basura' > "$TMP/avisos.json"
check "avisos ilegibles y sin alertas: nada" "$(tool s5)" ""
set_etag_aviso a6; set_avisos
check "sin alertas ni avisos: nada" "$(tool s5)" ""
t0=$(date +%s%N); tool s5 >/dev/null; t1=$(date +%s%N)
echo "  latencia con el gh simulado, dos consultas en paralelo: $(( (t1 - t0) / 1000000 )) ms (hook entero)"

echo; printf '%d pasaron, %d fallaron\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
