#!/usr/bin/env bash
# Tests for the open alerts in a session that named OKOS (lib/okos_alertas.py through claude-account-hooks run):
# a new alert shown in full once, then one line only when the set changed;
# issues labeled aviso as one more separate line, from a second request, under the same no-repeat rule; the ETag and the 304 path; no alerts, nothing; a failing,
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
  *issues/*/comments*)
    n="$(printf '%s\n' "$*" | head -n1 | sed -E 's|.*issues/([0-9]+)/comments.*|\1|')"
    f="$FAKE/comentarios-$n.json"
    if printf '%s' "$*" | grep -q -- '-f body='; then
      body="$(printf '%s\n' "$*" | sed -E '1s|.*-f body=||')"
      python3 - "$f" "$body" <<'PY'
import json, os, sys, datetime
f, body = sys.argv[1], sys.argv[2]
cur = json.load(open(f)) if os.path.exists(f) else []
cur.append({"body": body, "created_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")})
json.dump(cur, open(f, "w"))
PY
      echo '{}'
    else
      cat "$f" 2>/dev/null || echo '[]'
    fi ;;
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
check "resultado idéntico al anterior: no llega nada" "$out" ""
check "otro mensaje con el mismo conjunto: nada" "$(prompt s1 'más')" ""

echo "Cada sesión lleva su propio estado"
has "otra sesión recibe la alerta completa en su primer mensaje con OKOS" "$(prompt s2 'hablemos de ocos')" "Release line is stopped"
check "y después, con el mismo conjunto, nada" "$(tool s2)" ""

echo "ETag y 304"
before="$(alertas_calls)"
out="$(tool s1)"
check "con el mismo ETag la respuesta es 304 y no llega nada nuevo" "$out" ""
grep 'issues?labels=alerta' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "e1"' && ok "la consulta lleva If-None-Match con el ETag guardado" || no "falta If-None-Match"
check "cada mensaje y cada herramienta consulta (no hay caché de tiempo)" "$(( $(alertas_calls) - before ))" "1"
set_etag e2; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")" "$(issue 102 'Queue is blocked' "$SINCE" 'No command here')"
out="$(tool s1)"
has "ETag nuevo: la alerta 102 sale completa" "$out" "Queue is blocked"
has "sin comando en el cuerpo, lo dice" "$out" "el issue no declara comando"
has "la 101 queda en la línea" "$out" "#101"
hasnt "la 101 no se repite completa" "$out" "Release line is stopped"
check "tras mostrar la 102, el mismo conjunto no repite nada" "$(tool s1)" ""
set_etag e2b; set_issues "$(issue 102 'Queue is blocked' "$SINCE" 'No command here')"
check "se cerró la 101: llega la línea con las abiertas ya mostradas" "$(tool s1)" "Alertas ya mostradas y todavía abiertas: #102"
check "y después, nada" "$(tool s1)" ""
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
check "tras la falla, con el mismo conjunto, sigue sin repetir" "$(tool s1)" ""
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
L="Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #201, #202"
out="$(prompt s5 'OKOS')"
has "un aviso abierto llega como una línea con sus números" "$out" "$L"
hasnt "el título del aviso no se copia (solo números)" "$out" "without movement"
hasnt "sin alertas no aparece la línea de alertas" "$out" "Alertas ya mostradas"
check "dos llamadas seguidas con el mismo conjunto: la línea llegó una sola vez (herramienta)" "$(tool s5)" ""
check "y de nuevo (mensaje)" "$(prompt s5 'más')" ""
check "y de nuevo (herramienta)" "$(tool s5)" ""
before_a="$(avisos_calls)"; before_l="$(alertas_calls)"; tool s5 >/dev/null
check "cada turno hace una consulta por etiqueta aunque no inyecte" "$(( $(avisos_calls) - before_a )) $(( $(alertas_calls) - before_l ))" "1 1"
grep 'issues?labels=aviso' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "a1"' && ok "la consulta de avisos lleva su propio If-None-Match" || no "falta If-None-Match en avisos"
out="$(prompt s6 'OKOS')"
hasnt "otra sesión no recibe los avisos que ya tomó s5" "$out" "Avisos abiertos"
check "y después nada" "$(tool s6)" ""
echo "  cambia el conjunto: llega la línea nueva, una vez"
set_etag_aviso a2; set_avisos "$(issue 201 'PR 4511 without movement for 9 days' "$SINCE" 'x')" "$(issue 202 'Branch x has commits and no PR' "$SINCE" 'x')" "$(issue 203 'Nightly failed' "$SINCE" 'x')"
check "se abre un aviso: línea con los tres" "$(tool s5)" "Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #201, #202, #203"
check "el mismo conjunto: nada" "$(tool s5)" ""
set_etag_aviso a3; set_avisos "$(issue 202 'Branch x has commits and no PR' "$SINCE" 'x')"
check "se cierran dos: línea con el que queda" "$(tool s5)" "Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #202"
check "y después nada" "$(tool s5)" ""
set_etag_aviso a4; set_avisos
check "se cierra el último: no llega nada (sin avisos no se agrega)" "$(tool s5)" ""
set_etag_aviso a5; set_avisos "$(issue 202 'Branch x has commits and no PR' "$SINCE" 'x')"
check "reaparece el mismo número tras quedar vacío: llega otra vez" "$(tool s5)" "Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #202"
echo "  alerta y aviso juntos, separados"
set_etag f2; set_issues "$(issue 101 'Release line is stopped' "$SINCE" "$BODY")"
out="$(tool s5)"
has "la alerta nueva sale completa" "$out" "Release line is stopped"
hasnt "los avisos no cambiaron: su línea no se repite" "$out" "Avisos abiertos"
check "después, nada" "$(tool s5)" ""
set_etag_aviso a6; set_avisos "$(issue 202 'Branch x has commits and no PR' "$SINCE" 'x')" "$(issue 204 'Stale PR' "$SINCE" 'x')"
out="$(tool s5)"
has "cambian los avisos: su línea" "$out" "Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #202, #204"
hasnt "y la de alertas no se repite" "$out" "Alertas ya mostradas"
echo "  una consulta que falla no apaga la otra"
set_etag_aviso a7; set_avisos "$(issue 205 'Another stale PR' "$SINCE" 'x')"; set_etag f4; printf 'basura' > "$TMP/issues.json"
check "alertas ilegibles: los avisos llegan igual" "$(tool s5)" "Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra): #205"
set_etag f5; set_issues; set_etag_aviso a8; printf 'basura' > "$TMP/avisos.json"
check "avisos ilegibles: nada y el estado no se pisa" "$(tool s5)" ""
set_etag_aviso a9; set_avisos "$(issue 205 'Another stale PR' "$SINCE" 'x')"
check "al volver el mismo conjunto de antes de la falla: nada" "$(tool s5)" ""
t0=$(date +%s%N); tool s5 >/dev/null; t1=$(date +%s%N)
echo "  latencia con el gh simulado, dos consultas en paralelo: $(( (t1 - t0) / 1000000 )) ms (hook entero)"

echo "Una sola sesión toma cada aviso"
set_etag f6; set_issues; set_etag_aviso b0; set_avisos
export OKOS_ALERTAS_HOST=h1
prompt s7 'OKOS' >/dev/null; prompt s8 'OKOS' >/dev/null; prompt s9 'OKOS' >/dev/null
comment_calls() { grep -c 'issues/[0-9]*/comments' "$TMP/llamadas.log" || true; }
marcas() { grep -o 'session=[a-z0-9]*' "$TMP/comentarios-$1.json" 2>/dev/null | tr '\n' ' '; }
set_etag_aviso b1; set_avisos "$(issue 301 'Branch y has commits and no PR' "$SINCE" 'x')"
O="Avisos abiertos a cargo de esta sesión (trabajo olvidado, no urgentes; esta sesión los resuelve y los cierra)"
out="$(tool s7)"
has "la primera sesión que lo ve lo toma y le llega la línea" "$out" "$O: #301"
has "la línea dice que los resuelve y cierra esa sesión" "$out" "los resuelve y los cierra"
check "queda una sola marca, con su sesión" "$(marcas 301)" "session=s7 "
check "la segunda sesión no recibe el aviso" "$(tool s8)" ""
check "ni la tercera" "$(tool s9)" ""
c0="$(comment_calls)"
tool s7 >/dev/null; tool s8 >/dev/null; tool s9 >/dev/null; prompt s8 'más' >/dev/null; tool s7 >/dev/null
check "sin cambios no hay ninguna solicitud de comentarios más" "$(( $(comment_calls) - c0 ))" "0"
echo "  la dueña termina: otra lo toma"
rm "$TMP/arranque/sesiones/s7"
out="$(tool s8)"
has "al faltar el archivo de la sesión, la segunda lo toma" "$out" "$O: #301"
check "la marca nueva se agrega después de la primera" "$(marcas 301)" "session=s7 session=s8 "
check "la tercera sigue sin verlo" "$(tool s9)" ""
echo "  la dueña lleva 24 h sin actividad: otra lo toma"
touch -d '2 days ago' "$TMP/arranque/sesiones/s8"
has "una sesión inactiva más de 24 h pierde el aviso" "$(tool s9)" "$O: #301"
check "la tercera marca" "$(marcas 301)" "session=s7 session=s8 session=s9 "
echo "  sesiones de otra máquina"
fresh="$(date -u -d '-2 hours' +%Y-%m-%dT%H:%M:%SZ)"; old="$(date -u -d '-30 hours' +%Y-%m-%dT%H:%M:%SZ)"
printf '[{"body":"<!-- okos-aviso-taken session=zz host=otra-maquina -->","created_at":"%s"}]' "$fresh" > "$TMP/comentarios-302.json"
printf '[{"body":"<!-- okos-aviso-taken session=yy host=otra-maquina -->","created_at":"%s"}]' "$old" > "$TMP/comentarios-303.json"
set_etag_aviso b2; set_avisos "$(issue 301 'x' "$SINCE" 'x')" "$(issue 302 'y' "$SINCE" 'x')" "$(issue 303 'z' "$SINCE" 'x')"
check "toma el de marca vieja de otra máquina y no el de marca reciente" "$(tool s9)" "$O: #301, #303"
echo "  una aviso cerrado deja de leerse"
set_etag_aviso b3; set_avisos
tool s9 >/dev/null
[ -f "$TMP/alertas/owners/301.json" ] && no "el caché de un aviso cerrado se conserva" || ok "el caché de un aviso cerrado se borra"
unset OKOS_ALERTAS_HOST

echo; printf '%d pasaron, %d fallaron\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
