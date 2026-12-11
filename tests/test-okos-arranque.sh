#!/usr/bin/env bash
# Tests for the OKOS start-up context (lib/okos_arranque.py through claude-account-hooks run): it loads from the first
# prompt that names OKOS, only once, again after a compaction, from a shared cache, and survives a failing, slow or
# missing gh.
#
#   ./tests/test-okos-arranque.sh
#
# Nothing here calls GitHub: gh is a fake script that answers from files and counts its calls.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }
has() { if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no aparece '$3' en: ${2:0:300})"; fi; }
hasnt() { if printf '%s' "$2" | grep -qF -- "$3"; then no "$1 (aparece '$3')"; else ok "$1"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/config/claude-account-router" "$TMP/state"
# Isolated from the real routes, alerts, quotas and caches of this machine.
export XDG_CONFIG_HOME="$TMP/config" XDG_STATE_HOME="$TMP/state" CUOTAS_DIR="$TMP/cuotas" EFICIENCIA_GUARD=0 ALERTAS=0
export OKOS_ARRANQUE_DIR="$TMP/cache" OKOS_ARRANQUE_GH="$TMP/fake-gh" FAKE="$TMP"
CONF="$TMP/config/claude-account-router/okos-arranque.conf"
cat > "$TMP/fake-gh" <<'X'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/llamadas.log"
case "$(cat "$FAKE/modo" 2>/dev/null)" in
  falla) echo "error connecting to api.github.com" >&2; exit 1 ;;
  lento) sleep 10; exit 0 ;;
esac
case "$*" in
  *contents/*) cat "$FAKE/entrada.md" ;;
  *commits\?path=*) cat "$FAKE/ingreso.txt" ;;
  *) echo "llamada inesperada: $*" >&2; exit 1 ;;
esac
X
chmod +x "$TMP/fake-gh"
cat > "$TMP/entrada.md" <<'X'
---
estado: vigente
tipo: contexto
---
# Arranque de una sesión de OKOS

- **Estado:** vigente
- **Tipo:** contexto

Parte de [[OKOS]].

## Dónde se trabaja

Repositorio de la plataforma, ver [[Línea de publicación|la línea]] y [[Motor de mensajes]].


Regla de prueba: nunca X.
X
date -u -d '-3 hours' +%Y-%m-%dT%H:%M:%SZ > "$TMP/ingreso.txt"

modo() { printf '%s' "$1" > "$TMP/modo"; }
expira() { rm -f "$OKOS_ARRANQUE_DIR/cache.json"; }
llamadas() { [ -f "$TMP/llamadas.log" ] && wc -l < "$TMP/llamadas.log" || echo 0; }
contexto() { python3 -c 'import json,sys
t=sys.stdin.read().strip()
print(json.loads(t)["hookSpecificOutput"]["additionalContext"] if t else "")'; }
evento() {  # $1 event, $2 session, $3 prompt, [$4 source]
  python3 -c 'import json,sys; print(json.dumps({"hook_event_name":sys.argv[1],"session_id":sys.argv[2],"prompt":sys.argv[3],"source":sys.argv[4],"cwd":"/tmp"}))' \
    "$1" "$2" "$3" "${4:-startup}" | "$HOOKS" run 2>/dev/null
}
prompt() { evento UserPromptSubmit "$1" "$2" | contexto; }
inicio() { evento SessionStart "$1" "" "${2:-startup}" | contexto; }

echo "Sin configuración"
modo ok
check "sin archivo: un mensaje con OKOS no agrega nada" "$(prompt s0 'trabajemos en OKOS')" ""
check "sin archivo: gh no se llama" "$(llamadas)" "0"
printf 'repo dueno/repo\nbase kb-okos/knowledge-base\n' > "$CONF"
check "archivo incompleto: nada" "$(prompt s0 'trabajemos en OKOS')" ""

cat > "$CONF" <<'X'
# contexto de OKOS
repo dueno/repo
base kb-okos/knowledge-base
entrada kb-okos/knowledge-base/comprobado/Arranque de una sesión de OKOS.md
tema Arranque de una sesión de OKOS
activa okos|ocos   # «ocos» es como llega OKOS por dictado
X

echo "Activación"
check "mensaje sin OKOS: nada" "$(prompt s1 'hola, revisa el correo')" ""
check "okostec.ai no cuenta como mención" "$(prompt s1 'escríbele a alguien@okostec.ai')" ""
check "inicio de una sesión sin marcar: nada" "$(inicio s1)" ""
check "compactación de una sesión sin marcar: nada" "$(inicio s1 compact)" ""
check "sin mención, gh no se llama" "$(llamadas)" "0"
out="$(prompt s1 'ya, ahora sigamos con ocos')"
has "«ocos» por dictado activa" "$out" "Contexto de OKOS"
has "trae el cuerpo de la entrada" "$out" "Regla de prueba: nunca X."
has "título de la entrada" "$out" "# Arranque de una sesión de OKOS"
hasnt "sin la cabecera YAML" "$out" "tipo: contexto"
hasnt "sin la ficha" "$out" "- **Estado:**"
hasnt "sin «Parte de»" "$out" "Parte de"
has "enlace simple a nombre" "$out" "y Motor de mensajes."
has "enlace con alias al alias" "$out" "ver la línea y"
check "sin dos líneas vacías seguidas" "$(printf '%s' "$out" | python3 -c 'import sys; print("\n\n\n" in sys.stdin.read())')" "False"
has "último ingreso con antigüedad" "$out" "(hace 3 h)"
has "puntero al texto completo" "$out" 'leer(tema="Arranque de una sesión de OKOS")'
check "dos llamadas a gh" "$(llamadas)" "2"
notas="$(python3 -c 'import sys; sys.path.insert(0, sys.argv[1]); import okos_arranque as o
print(o._clean("# T\n\nParte de [[OKOS]].\n\n## Qué es\n\nDescribe la entrada.\n\n## Contexto\n\n### Nota uno\n\n- **Estado:** vigente\n\nTexto uno.\n\n### Nota dos\n\nTexto dos."))' "$(dirname "$HOOKS")/../lib")"
check "con notas: solo el texto de las notas" "$notas" "$(printf 'Texto uno.\n\nTexto dos.')"
check "segundo mensaje con OKOS: nada (ya está en la sesión)" "$(prompt s1 'más de OKOS')" ""
has "compactación: vuelve" "$(inicio s1 compact)" "Regla de prueba: nunca X."
has "clear: vuelve" "$(inicio s1 clear)" "Regla de prueba: nunca X."
has "mayúsculas: OKOS activa" "$(prompt s2 'Sesión de OKOS.')" "Contexto de OKOS"
has "minúsculas: okos activa" "$(prompt s3 '¿qué hizo okos ayer?')" "Contexto de OKOS"
check "con caché vigente, sesiones nuevas no llaman a gh" "$(llamadas)" "2"
ev="$(evento SessionStart s1 '' compact | python3 -c 'import json,sys; print(json.load(sys.stdin)["hookSpecificOutput"]["hookEventName"])')"
check "la respuesta de SessionStart dice SessionStart" "$ev" "SessionStart"

echo "Fallas de gh"
expira; modo falla
out="$(prompt s4 'OKOS')"
has "gh falla sin copia previa: puntero" "$out" "No se pudo leer la entrada de arranque"
modo ok
out="$(inicio s4 compact)"
hasnt "falla cacheada: no reintenta dentro del TTL" "$out" "Regla de prueba"
expira; prompt s5 'OKOS' >/dev/null
python3 - "$OKOS_ARRANQUE_DIR/cache.json" <<'PY'
import json, sys, time
p = sys.argv[1]; c = json.load(open(p)); c["ts"] = 0; c["leido"] = time.time() - 7200; json.dump(c, open(p, "w"))
PY
modo falla
out="$(prompt s6 'OKOS')"
has "gh falla con copia previa: usa la copia" "$out" "Regla de prueba: nunca X."
has "y dice su antigüedad" "$out" "esta copia se leyó hace 2 h"
expira; modo lento
t0=$(date +%s); out="$(prompt s7 'OKOS')"; t1=$(date +%s)
has "gh lento: puntero" "$out" "No se pudo leer la entrada de arranque"
if [ $((t1 - t0)) -le 6 ]; then ok "gh lento: corta antes de 6 s ($((t1 - t0)) s)"; else no "gh lento tardó $((t1 - t0)) s"; fi
modo ok

echo "Tope de largo"
expira
python3 -c 'print("# Arranque\n"); [print(f"Línea {i} con texto de relleno para medir el tope del bloque de arranque.") for i in range(400)]' > "$TMP/entrada.md"
out="$(prompt s8 'OKOS')"
n=${#out}
if [ "$n" -le 4000 ]; then ok "entrada larga: el bloque queda en $n caracteres (tope 4000)"; else no "bloque de $n caracteres"; fi
has "entrada larga: conserva el puntero" "$out" 'leer(tema="Arranque de una sesión de OKOS")'

echo "Apagado"
check "OKOS_ARRANQUE=0" "$(OKOS_ARRANQUE=0 prompt s9 'OKOS')" ""
touch "$TMP/config/claude-account-router/no-okos-arranque"
check "archivo no-okos-arranque" "$(prompt s10 'OKOS')" ""
rm -f "$TMP/config/claude-account-router/no-okos-arranque"

echo
echo "$pass ok, $fail fallas"
[ "$fail" -eq 0 ]
