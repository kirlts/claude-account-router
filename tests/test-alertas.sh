#!/usr/bin/env bash
# Tests for the production alerts in the session context (lib/alertas.py through claude-account-hooks run):
# with and without alerts, a new alert between two prompts, a compaction, gh that fails, is slow or
# is missing, and the shared cache.
#
#   ./tests/test-alertas.sh
#
# Nothing here calls GitHub: gh is a fake script that answers from a file and counts its calls.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }
has() { if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no aparece '$3' en: $2)"; fi; }
hasnt() { if printf '%s' "$2" | grep -qF -- "$3"; then no "$1 (aparece '$3')"; else ok "$1"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/config" "$TMP/state"
# Isolated from the real routes, quota state and alerts cache of this machine.
export XDG_CONFIG_HOME="$TMP/config" XDG_STATE_HOME="$TMP/state" CUOTAS_DIR="$TMP/cuotas" EFICIENCIA_GUARD=0
export ALERTAS_DIR="$TMP/alertas" ALERTAS_GH="$TMP/fake-gh" FAKE="$TMP"
mkdir -p "$TMP/config/claude-account-router"
printf '# repositorio de las alertas\nrepo dueno/repo  # comentario\nlabel alerta\n' > "$TMP/config/claude-account-router/alertas.conf"
cat > "$TMP/fake-gh" <<'X'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/llamadas.log"
case "$(cat "$FAKE/modo" 2>/dev/null)" in
  falla) echo "error connecting to api.github.com" >&2; exit 1 ;;
  lento) sleep 10; exit 0 ;;
esac
cat "$FAKE/respuesta.json"
X
chmod +x "$TMP/fake-gh"

alertas() {  # number:minutes ago ... -> the fake gh answer
  python3 - "$@" > "$TMP/respuesta.json" <<'PY'
import json, sys, time
from datetime import datetime, timezone
out = []
for a in sys.argv[1:]:
    n, m = a.split(":")
    t = datetime.fromtimestamp(time.time() - int(m) * 60, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    out.append({"number": int(n), "title": f"[vigía] alerta {n}", "createdAt": t})
print(json.dumps(out))
PY
}
modo() { printf '%s' "$1" > "$TMP/modo"; }
expira() { rm -f "$ALERTAS_DIR/cache.json"; }
llamadas() { [ -f "$TMP/llamadas.log" ] && wc -l < "$TMP/llamadas.log" || echo 0; }
contexto() { python3 -c 'import json,sys
t=sys.stdin.read().strip()
print(json.loads(t)["hookSpecificOutput"]["additionalContext"] if t else "")'; }
evento() {  # $1 event, $2 session, [$3 source]
  printf '{"hook_event_name":"%s","session_id":"%s","source":"%s","prompt":"x","cwd":"/tmp"}' "$1" "$2" "${3:-startup}" \
    | "$HOOKS" run 2>/dev/null
}
inicio() { evento SessionStart "$1" "${2:-startup}" | contexto; }
prompt() { evento UserPromptSubmit "$1" | contexto; }

echo "Con alertas"
modo ok; alertas 101:200 102:30 103:3000; expira
out="$(inicio sa)"
has "SessionStart: conteo" "$out" "Alertas de producción abiertas: 3"
has "SessionStart: número y título" "$out" "#102 [vigía] alerta 102"
has "SessionStart: antigüedad en minutos" "$out" "(hace 30 min)"
has "SessionStart: antigüedad en horas" "$out" "(hace 3 h)"
has "SessionStart: antigüedad en días" "$out" "(hace 2 d)"
has "SessionStart: comando para verlas" "$out" "Ver: gh issue list -R dueno/repo --label alerta"
ev="$(evento SessionStart sa | python3 -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["hookEventName"])')"
check "SessionStart: la respuesta dice SessionStart" "$ev" "SessionStart"
check "prompt siguiente sin novedad: nada" "$(prompt sa)" ""

echo "Más de 10"
alertas $(seq -f '%g:5' 201 212); expira
out="$(inicio sm)"
has "12 abiertas: conteo" "$out" "Alertas de producción abiertas: 12"
check "12 abiertas: 10 filas de issue" "$(printf '%s\n' "$out" | grep -c '^#')" "10"
has "12 abiertas: resto contado" "$out" "y 2 más"

echo "Sin alertas"
alertas; expira
check "SessionStart sin alertas: nada" "$(inicio sv)" ""
check "prompt sin alertas: nada" "$(prompt sv)" ""
check "sin alertas: código 0" "$(evento SessionStart sv >/dev/null; echo $?)" "0"

echo "Alerta nueva entre dos prompts"
alertas 301:60 302:50; expira
inicio sn >/dev/null
check "primer prompt: nada nuevo" "$(prompt sn)" ""
alertas 301:60 302:50 303:1; expira
out="$(prompt sn)"
has "segundo prompt: la nueva" "$out" "Alerta de producción nueva. Abiertas en total: 3"
has "segundo prompt: su número" "$out" "#303 [vigía] alerta 303"
hasnt "segundo prompt: no repite las ya vistas" "$out" "#301"
expira
check "tercer prompt: no la repite" "$(prompt sn)" ""
alertas 302:50 303:1 304:0 305:0; expira
has "dos nuevas a la vez" "$(prompt sn)" "Alertas de producción nuevas: 2"

echo "Compactación y sesiones anteriores"
expira
has "SessionStart tras compactar: lista completa otra vez" "$(inicio sn compact)" "Alertas de producción abiertas: 4"
has "sesión sin estado propio: lista completa en su primer prompt" "$(prompt vieja)" "Alertas de producción abiertas: 4"
check "esa sesión, segundo prompt: nada" "$(prompt vieja)" ""

echo "Caché compartido"
expira; rm -f "$TMP/llamadas.log"
inicio c1 >/dev/null; inicio c2 >/dev/null; prompt c1 >/dev/null; prompt c3 >/dev/null
check "cuatro eventos de tres sesiones en 2 min: una llamada a gh" "$(llamadas)" "1"
rm -f "$TMP/llamadas.log"
ALERTAS_TTL=0 inicio c1 >/dev/null; ALERTAS_TTL=0 inicio c2 >/dev/null
check "sin caché (TTL 0): una llamada por evento" "$(llamadas)" "2"

echo "gh falla"
modo falla; expira; rm -f "$TMP/llamadas.log"
check "falla: nada inyectado" "$(inicio sf)" ""
check "falla: código 0" "$(evento UserPromptSubmit sf >/dev/null; echo $?)" "0"
has "falla: línea en el log" "$(cat "$ALERTAS_DIR/alertas.log")" "gh falla: código 1: error connecting to api.github.com"
check "falla en caché: el prompt siguiente no vuelve a llamar" "$(llamadas)" "1"
modo ok; expira
has "vuelve la red: la sesión ve la lista en su prompt" "$(prompt sf)" "Alertas de producción abiertas: 4"

echo "gh tarda"
modo lento; expira
t0=$(date +%s); out="$(inicio sl)"; rc=$?; dt=$(( $(date +%s) - t0 ))
check "lento: nada inyectado" "$out" ""
check "lento: código 0" "$rc" "0"
if [ "$dt" -le 5 ]; then ok "lento: el hook vuelve en $dt s (tope 3 s de gh)"; else no "lento: tardó $dt s"; fi
has "lento: línea en el log" "$(cat "$ALERTAS_DIR/alertas.log")" "gh falla: sin respuesta en 3 s"
sleep 0.2
check "lento: no queda un gh vivo" "$(pgrep -f "$TMP/fake-gh" | wc -l)" "0"
modo ok

echo "Sin gh y apagado"
expira
check "gh inexistente: nada" "$(ALERTAS_GH="$TMP/no-existe" inicio sg)" ""
check "gh inexistente: código 0" "$(evento SessionStart sg >/dev/null; echo $?)" "0"
expira
check "ALERTAS=0: nada" "$(ALERTAS=0 inicio so)" ""
touch "$TMP/config/claude-account-router/no-alertas"
check "archivo no-alertas: nada" "$(inicio so)" ""
rm -f "$TMP/config/claude-account-router/no-alertas"
expira; rm -f "$TMP/llamadas.log"
check "sin alertas.conf: nada" "$(ALERTAS_CONF="$TMP/no-existe" inicio sc)" ""
check "sin alertas.conf: gh no se llama" "$(llamadas)" "0"
check "módulo roto: la sesión sigue" "$(ALERTAS_DIR=/proc/no-se-puede evento SessionStart sr >/dev/null; echo $?)" "0"

printf '\n%d ok, %d fallan\n' "$pass" "$fail"; [ "$fail" = 0 ]
