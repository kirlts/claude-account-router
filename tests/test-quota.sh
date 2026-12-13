#!/usr/bin/env bash
# Tests for the quota watch: thresholds 50, 80 and 95 with a simulated state, the hook that
# refuses test-mail commands over 80 %, and fail-open behavior.
#
#   ./tests/test-quota.sh
#
# Nothing here measures a real service, sends mail or raises a desktop notice: the state is
# simulated (CUOTAS_SIMULADO) and the destinations are fake commands that append to a file.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"; WATCH="$ROOT/bin/claude-quota-watch"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export CUOTAS_DIR="$TMP/estado" CUOTAS_APAGADO="$TMP/no-cuotas" CUOTAS_PATRONES="$TMP/no-existe.txt"
export CUOTAS_SIMULADO="$TMP/sim.json"
cat > "$TMP/fake-notify" <<'X'
#!/usr/bin/env bash
printf '%s | %s\n' "$1" "$2" >> "$FAKE_LOG_DIR/escritorio.log"
X
cat > "$TMP/fake-mail" <<'X'
#!/usr/bin/env bash
printf '%s | %s\n' "$1" "$2" >> "$FAKE_LOG_DIR/correo.log"
X
chmod +x "$TMP/fake-notify" "$TMP/fake-mail"
export FAKE_LOG_DIR="$TMP" CUOTAS_NOTIFY_CMD="$TMP/fake-notify" CUOTAS_MAIL_CMD="$TMP/fake-mail"

sim() { printf '%s' "$1" > "$TMP/sim.json"; }
lines() { [ -f "$TMP/$1" ] && wc -l < "$TMP/$1" || echo 0; }
reset() { rm -rf "$TMP/estado" "$TMP/escritorio.log" "$TMP/correo.log" "$TMP/no-cuotas"; }
flag() { python3 -c "import json;print(json.load(open('$CUOTAS_DIR/estado.json'))['captura_pruebas'])"; }
hook() {  # $1 = Bash command; prints the exit status of the hook
  python3 - "$1" <<'PY' | EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?
import json, sys
print(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": sys.argv[1]}, "session_id": "t", "cwd": "/tmp"}))
PY
}
prompt() {
  echo '{"hook_event_name":"UserPromptSubmit","prompt":"x","session_id":"t","cwd":"/tmp"}' | EFICIENCIA_GUARD=0 "$HOOKS" run 2>/dev/null
}
SEND='python3 -I /home/x/ucm-30-11/C/ficha-correo.py t1 ficha.txt'

echo "Umbral 50"
reset; sim '{"resend_mes": 40}'; "$WATCH" >/dev/null
check "40 %: sin aviso" "$(lines escritorio.log)$(lines correo.log)" "00"
check "40 %: captura apagada" "$(flag)" "False"
sim '{"resend_mes": 55}'; "$WATCH" >/dev/null
check "55 %: un aviso de escritorio" "$(lines escritorio.log)" "1"
check "55 %: un correo (Resend bajo 80 %)" "$(lines correo.log)" "1"
check "55 %: captura apagada" "$(flag)" "False"
"$WATCH" >/dev/null
check "55 % repetido: no avisa otra vez" "$(lines escritorio.log)$(lines correo.log)" "11"
check "55 %: el hook deja pasar el envío" "$(hook "$SEND")" "0"

echo "Umbral 80"
sim '{"resend_mes": 85}'; "$WATCH" >/dev/null
check "85 %: aviso de escritorio" "$(lines escritorio.log)" "2"
check "85 %: sin correo (Resend sobre 80 %)" "$(lines correo.log)" "1"
check "85 %: captura encendida" "$(flag)" "True"
check "85 %: el hook rechaza ficha-correo.py" "$(hook "$SEND")" "2"
check "85 %: rechaza curl POST a Resend" "$(hook "curl -s -X POST https://api.resend.com/emails -d '{}'")" "2"
check "85 %: rechaza una invitación por la API de auth" "$(hook "curl https://x.supabase.co/auth/v1/invite -d '{}'")" "2"
echo "Falsos positivos con el estado sobre 80 %"
check "grep del nombre del script" "$(hook "grep -n ficha-correo.py notas.txt")" "0"
check "cat del script" "$(hook "cat /home/x/C/ficha-correo.py")" "0"
check "lectura de Resend (mail.py de A2)" "$(hook "python3 -I /home/x/A2/mail.py palabra 60")" "0"
check "curl GET a Resend" "$(hook "curl -s https://api.resend.com/emails?limit=2")" "0"
check "comando ajeno" "$(hook "git status && ls")" "0"
check "Python sin envío" "$(hook "python3 -c 'print(1)'")" "0"
msg="$(python3 - <<PY | EFICIENCIA_GUARD=0 "$HOOKS" run 2>&1 >/dev/null
import json
print(json.dumps({"hook_event_name":"PreToolUse","tool_name":"Bash","tool_input":{"command":"$SEND"},"session_id":"t","cwd":"/tmp"}))
PY
)"
case "$msg" in *"Resend, envíos del mes al 85 %"*"80 %"*) ok "el mensaje nombra recurso y umbral";; *) no "mensaje: $msg";; esac
check "una herramienta que no es Bash no se toca" "$(echo '{"hook_event_name":"PreToolUse","tool_name":"Write","tool_input":{"file_path":"/tmp/x","content":"ficha-correo.py"},"session_id":"t","cwd":"/tmp"}' | EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?)" "0"
case "$(prompt)" in *"Cuotas de servicio"*"85 %"*"Sobre 80 %"*) ok "el aviso entra en el prompt";; *) no "aviso del prompt ausente";; esac

echo "Umbral 95"
sim '{"resend_mes": 96}'; "$WATCH" >/dev/null
check "96 %: tercer aviso de escritorio" "$(lines escritorio.log)" "3"
check "96 %: sigue sin correo" "$(lines correo.log)" "1"
case "$(tail -1 "$TMP/escritorio.log")" in *"95 %"*) ok "el aviso dice 95 %";; *) no "texto del aviso";; esac

echo "Supabase sobre 80 % con Resend bajo: el correo sale"
reset; sim '{"resend_mes": 10, "supabase_prod_conexiones": {"usado": 75, "limite": 90}}'; "$WATCH" >/dev/null
check "aviso de escritorio" "$(lines escritorio.log)" "1"
check "correo permitido" "$(lines correo.log)" "1"
check "captura encendida por Supabase" "$(flag)" "True"
check "el hook rechaza" "$(hook "$SEND")" "2"

echo "Bajada"
sim '{"resend_mes": 10, "supabase_prod_conexiones": {"usado": 30, "limite": 90}}'; "$WATCH" >/dev/null
check "captura apagada al bajar" "$(flag)" "False"
check "el hook deja pasar de nuevo" "$(hook "$SEND")" "0"
check "sin aviso al bajar" "$(lines escritorio.log)" "1"
sim '{"resend_mes": 10, "supabase_prod_conexiones": {"usado": 75, "limite": 90}}'; "$WATCH" >/dev/null
check "conexiones: vuelve a avisar al re-cruzar tras bajar" "$(lines escritorio.log)" "2"
reset; sim '{"resend_mes": 85}'; "$WATCH" >/dev/null; sim '{"resend_mes": 20}'; "$WATCH" >/dev/null; sim '{"resend_mes": 85}'; "$WATCH" >/dev/null
check "Resend del mes: una sola vez por ventana aunque baje y suba" "$(lines escritorio.log)" "1"

echo "Mes de Resend sobre 50.000"
reset; sim '{"resend_mes": {"usado": 40000, "limite": 50000}}'; "$WATCH" >/dev/null
check "40.000 de 50.000 = 80 %: captura encendida" "$(flag)" "True"
check "80 %: sin correo" "$(lines correo.log)" "0"

echo "Ritmo de envíos"
reset; sim '{"resend_mes": 10, "resend_ritmo": 3}'; "$WATCH" >/dev/null
check "ritmo 3/s: sin aviso" "$(lines escritorio.log)" "0"
sim '{"resend_mes": 10, "resend_ritmo": 9}'; "$WATCH" >/dev/null
check "ritmo 9/s sostenido: aviso de escritorio" "$(lines escritorio.log)" "1"
check "ritmo alto: sin correo" "$(lines correo.log)" "0"
check "ritmo alto: el hook solo avisa, no rechaza" "$(hook "$SEND")" "0"
case "$(prompt)" in *"ritmo de 9 envíos por segundo"*) ok "el aviso de ritmo entra en el prompt";; *) no "aviso de ritmo ausente";; esac
"$WATCH" >/dev/null
check "ritmo alto repetido: un solo aviso" "$(lines escritorio.log)" "1"
sim '{"resend_mes": 10, "resend_ritmo": 2}'; "$WATCH" >/dev/null; sim '{"resend_mes": 10, "resend_ritmo": 9}'; "$WATCH" >/dev/null
check "ritmo: vuelve a avisar en un episodio nuevo" "$(lines escritorio.log)" "2"

check "rate_of: dos segundos seguidos sobre 7 es sostenido; uno aislado no" "$(ROOT="$ROOT" python3 -c 'import os,sys;sys.path.insert(0,os.environ["ROOT"]+"/lib");import quota;print(quota.rate_of({100:9,101:9})["sostenido"],quota.rate_of({100:9,105:9})["sostenido"])')" "True False"
echo "Falla abierta"
reset; sim '{"resend_mes": 90}'; "$WATCH" >/dev/null
check "estado vigente: rechaza" "$(hook "$SEND")" "2"
CUOTAS_AHORA=$(( $(date +%s) + 3600 )) bash -c 'echo' >/dev/null
check "estado viejo (más de 20 min): deja pasar" "$(CUOTAS_AHORA=$(( $(date +%s) + 3600 )) hook "$SEND")" "0"
touch "$TMP/no-cuotas"
check "archivo de desactivación: deja pasar" "$(hook "$SEND")" "0"
check "archivo de desactivación: el vigía no mide" "$("$WATCH")" "apagado (existe $TMP/no-cuotas)"
rm -f "$TMP/no-cuotas"
printf 'no es json' > "$CUOTAS_DIR/estado.json"
check "estado corrupto: deja pasar" "$(hook "$SEND")" "0"
rm -f "$CUOTAS_DIR/estado.json"
check "sin estado: deja pasar" "$(hook "$SEND")" "0"
check "sin estado: el prompt no lleva aviso" "$(prompt | grep -c 'Cuotas de servicio')" "0"
check "CUOTAS_GUARD=0 deja pasar" "$(sim '{"resend_mes": 90}'; "$WATCH" >/dev/null; CUOTAS_GUARD=0 hook "$SEND")" "0"

echo "Patrones editables"
printf '# propio\nmi-envio-raro\n' > "$TMP/patrones.txt"
check "con archivo propio, el patrón nuevo rechaza" "$(CUOTAS_PATRONES="$TMP/patrones.txt" hook "bash mi-envio-raro.sh")" "2"
check "con archivo propio, el de fábrica ya no" "$(CUOTAS_PATRONES="$TMP/patrones.txt" hook "$SEND")" "0"

echo "Candado de POST a Resend (no depende de la cuota)"
export RESEND_GUARD_DIR="$TMP/e2e"
reset; rm -rf "$RESEND_GUARD_DIR"
cat > "$TMP/envio.py" <<'X'
import urllib.request, json
req = urllib.request.Request("https://api.resend.com/emails", data=json.dumps({"to": "a@b.test"}).encode(), method="POST")
urllib.request.urlopen(req)
X
cat > "$TMP/envio.mjs" <<'X'
await fetch('https://api.resend.com/emails/batch', { method: 'POST', body: '[]' });
X
cat > "$TMP/lee.py" <<'X'
import urllib.request
urllib.request.urlopen("https://api.resend.com/emails?limit=2")
X
check "sin cuota: rechaza curl POST a /emails" "$(hook "curl -s -X POST https://api.resend.com/emails -H 'Authorization: Bearer k' -d '{}'")" "2"
check "rechaza curl con -d sin -X" "$(hook "curl -s https://api.resend.com/emails -d '{}'")" "2"
check "rechaza curl POST a /emails/batch" "$(hook "curl -s --request POST https://api.resend.com/emails/batch --data @lote.json")" "2"
check "rechaza python con api.resend.com/emails" "$(hook "python3 -c \"import requests; requests.post('https://api.resend.com/emails', json={})\"")" "2"
check "rechaza node con api.resend.com/emails" "$(hook "node -e \"fetch('https://api.resend.com/emails', {method: 'POST', body: '{}'})\"")" "2"
check "rechaza un guion que envía por dentro" "$(hook "python3 -I $TMP/envio.py")" "2"
check "rechaza un guion de node con /emails/batch" "$(hook "node $TMP/envio.mjs")" "2"
check "permite GET con curl" "$(hook "curl -s -H 'Authorization: Bearer k' https://api.resend.com/emails?limit=2")" "0"
check "permite curl -G con -d (es GET)" "$(hook "curl -s -G https://api.resend.com/emails -d limit=2")" "0"
check "permite GET leído por python con data=" "$(hook "curl -s https://api.resend.com/emails?limit=2 | python3 -c 'import json,sys; data=json.load(sys.stdin); print(len(data))'")" "0"
check "permite un guion que solo lee" "$(hook "python3 -I $TMP/lee.py")" "0"
check "permite la herramienta de simulación" "$(hook "node scripts/simulate-inbound-email.mjs --from 'H <h@example.test>' --to c@inbox.example.test --subject S --body B")" "0"
check "permite la herramienta con --dry-run" "$(hook "node scripts/simulate-inbound-email.mjs --dry-run --from h@example.test --to c@inbox.example.test --subject S")" "0"
E2E="RESEND_E2E_SEND=1 curl -s -X POST https://api.resend.com/emails -d '{}'"
check "la marca de punta a punta permite el primer envío" "$(hook "$E2E")" "0"
check "la marca permite solo uno por sesión: el segundo se rechaza" "$(hook "$E2E")" "2"
check "sin marca, después de usar la excepción: rechaza" "$(hook "curl -s -X POST https://api.resend.com/emails -d '{}'")" "2"
check "RESEND_POST_GUARD=0 en el entorno del hook lo apaga" "$(RESEND_POST_GUARD=0 hook "curl -s -X POST https://api.resend.com/emails -d '{}'")" "0"

echo "Conexiones de Supabase: correo desde 80 %, el 50 % solo avisa en el escritorio"
T() { date -u -d "$1" +%s; }
DAY1="$(T '2026-12-03 15:00')"; LATE1="$(T '2026-12-04 02:00')"; DAY2="$(T '2026-12-04 03:30')"; DAY3="$(T '2026-12-05 15:00')"
cx() { printf '{"resend_mes": 10, "supabase_prod_conexiones": {"usado": %s, "limite": 90}}' "$1"; }
run_at() { sim "$2"; CUOTAS_AHORA="$1" "$WATCH" >/dev/null; }
reset; run_at "$DAY1" "$(cx 46)"
check "cruza 50 %: un aviso de escritorio y 0 correos" "$(lines escritorio.log)|$(lines correo.log)" "1|0"
check "50 % sin correo: el día no queda marcado" "$(python3 -c "import json;print(json.load(open('$CUOTAS_DIR/avisos.json'))['supabase_prod_conexiones']['correo'])")" "{}"
case "$(tail -1 "$TMP/escritorio.log")" in *"50 %"*) ok "el aviso de escritorio dice 50 %";; *) no "texto del aviso";; esac
check "el aviso a sesiones sigue" "$(CUOTAS_AHORA="$DAY1" prompt | grep -c 'Cuotas de servicio')" "1"
check "conexiones oscilan alrededor de 50 %: 0 correos y los avisos de escritorio siguen" "$(reset; for u in 36 46 36 47 36 48; do run_at "$DAY1" "$(cx $u)"; done; echo "$(lines correo.log)|$(lines escritorio.log)")" "0|3"
reset; run_at "$DAY1" "$(cx 73)"
check "conexiones cruzan 80 %: 1 correo" "$(lines correo.log)" "1"
case "$(cat "$TMP/correo.log")" in "Cuota de servicio al 80 %: Supabase producción, conexiones |"*) ok "el asunto nombra el recurso";; *) no "asunto: $(cat "$TMP/correo.log")";; esac
check "la fecha del último correo queda en el archivo de avisos" "$(python3 -c "import json;print(json.load(open('$CUOTAS_DIR/avisos.json'))['supabase_prod_conexiones']['correo'])")" "{'80': '2026-12-03'}"
echo "Un correo por umbral y por día (día de Santiago), con el umbral de 80 %"
osc() {  # oscillation around 80 % on a continuous resource, same day; prints the mail count
  reset
  for u in 36 73 36 74 36 75; do run_at "$DAY1" "$(cx $u)"; done
  lines correo.log
}
check "oscila 36/73/36/74 el mismo día: sigue en 1 correo" "$(osc)" "1"
check "oscilar sí vuelve a avisar en escritorio (el aviso a sesiones no cambia)" "$(lines escritorio.log)" "3"
run_at "$DAY1" "$(cx 86)"
check "cruza 95 % el mismo día: segundo correo (umbral distinto)" "$(lines correo.log)" "2"
run_at "$DAY1" "$(cx 36)"
run_at "$DAY1" "$(cx 73)"
check "vuelve a 80 % tras haber mandado 95 %: sin correo nuevo" "$(lines correo.log)" "2"
run_at "$LATE1" "$(cx 36)"
run_at "$LATE1" "$(cx 73)"
check "23:00 de Santiago (02:00 UTC) sigue siendo el mismo día" "$(lines correo.log)" "2"
run_at "$DAY2" "$(cx 36)"
run_at "$DAY2" "$(cx 73)"
check "00:30 de Santiago (03:30 UTC): día nuevo, vuelve a mandar" "$(lines correo.log)" "3"
run_at "$DAY3" "$(cx 36)"
run_at "$DAY3" "$(cx 73)"
check "otro día: vuelve a mandar" "$(lines correo.log)" "4"
reset; sim '{"resend_mes": 55}'; "$WATCH" >/dev/null; "$WATCH" >/dev/null
check "un recurso sin mínimo (resend_mes) manda correo desde 50 %, una vez" "$(lines correo.log)" "1"

echo "Estado viejo y casos de borde del correo"
corr() { python3 -c "import json;print(json.load(open('$CUOTAS_DIR/avisos.json'))['supabase_prod_conexiones']['correo'])"; }
reset; mkdir -p "$CUOTAS_DIR"; printf '{"supabase_prod_conexiones": {"ventana": "continuo", "nivel": 0}, "resend_dia": {"ventana": "x", "nivel": 95}}' > "$CUOTAS_DIR/avisos.json"
run_at "$DAY1" "$(cx 73)"
check "avisos.json sin el campo nuevo: no rompe y manda el correo del día" "$(lines correo.log)" "1"
check "...y escribe el campo" "$(corr)" "{'80': '2026-12-03'}"
reset; mkdir -p "$CUOTAS_DIR"; printf '{"supabase_prod_conexiones": {"ventana": "continuo", "nivel": 0, "correo": "basura"}}' > "$CUOTAS_DIR/avisos.json"
run_at "$DAY1" "$(cx 73)"
check "campo con forma inesperada: se trata como ningún correo" "$(lines correo.log)" "1"
reset; run_at "$DAY1" '{"resend_mes": 85}'
check "Resend sobre 80 %: sin correo, y no cuenta como enviado" "$(lines correo.log)|$(python3 -c "import json;print(json.load(open('$CUOTAS_DIR/avisos.json'))['resend_mes']['correo'])")" "0|{}"
check "el bloqueo de envíos de prueba sobre 80 % sigue igual" "$(CUOTAS_AHORA="$DAY1" hook "$SEND")" "2"
reset; run_at "$DAY1" "$(cx 73)"
check "conexiones sobre 80 %: el bloqueo sigue y el correo sale" "$(CUOTAS_AHORA="$DAY1" hook "$SEND")$(lines correo.log)" "21"

echo "Sabotaje: sin la fecha del último correo, la oscilación manda más de uno"
SAB="$TMP/sab"; rm -rf "$SAB"; mkdir -p "$SAB"; cp -r "$ROOT/lib" "$ROOT/bin" "$SAB/"
sed -i "s/days\[str(lvl)\] = today  # MARK:last-mail-day/pass  # MARK:last-mail-day/" "$SAB/lib/quota.py"
grep -q "today  # MARK" "$SAB/lib/quota.py" && no "el sabotaje no se aplicó"
WATCH_REAL="$WATCH"; WATCH="$SAB/bin/claude-quota-watch"
sab="$(osc)"; WATCH="$WATCH_REAL"
if [ "$sab" -gt 1 ]; then ok "sin la fecha: $sab correos en el mismo día (el caso real)"; else no "el sabotaje no se nota: $sab correo"; fi
check "con el código real el mismo caso da 1" "$(osc)" "1"
rm -rf "$SAB"

echo "Sabotaje: sin la constante, el cruce de 50 % de conexiones manda correo"
SAB="$TMP/sab"; rm -rf "$SAB"; mkdir -p "$SAB"; cp -r "$ROOT/lib" "$ROOT/bin" "$SAB/"
sed -i 's/^MAIL_MIN_LEVEL = .*/MAIL_MIN_LEVEL = {}/' "$SAB/lib/quota.py"
grep -q '^MAIL_MIN_LEVEL = {}' "$SAB/lib/quota.py" || no "el sabotaje no se aplicó"
WATCH_REAL="$WATCH"; WATCH="$SAB/bin/claude-quota-watch"
reset; run_at "$DAY1" "$(cx 46)"; sab="$(lines correo.log)"; WATCH="$WATCH_REAL"
if [ "$sab" -ge 1 ]; then ok "sin la constante: $sab correo al cruzar 50 %"; else no "el sabotaje no se nota"; fi
rm -rf "$SAB"

echo "Sin envíos reales"
reset; sim '{"resend_mes": 60}'
unset CUOTAS_NOTIFY_CMD CUOTAS_MAIL_CMD
"$WATCH" >/dev/null
check "simulado sin destino inyectado: todo va al registro simulado" "$(lines estado/notificaciones-simuladas.log)" "2"

printf '\n%d ok, %d fallan\n' "$pass" "$fail"; [ "$fail" = 0 ]
