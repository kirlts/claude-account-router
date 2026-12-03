#!/usr/bin/env bash
# Tests for the credentials guard: a session never reads the person's own credentials, and never
# calls a real AI provider without the once-per-session marker.
#
#   ./tests/test-credentials-guard.sh
#
# Nothing here reads a credential or calls a provider. Each case hands the hook an event as text and
# reads its verdict. Scripts are stand-in files in a temporary directory. The protected paths are
# built from parts so this file does not trip the guards of the sessions that edit it.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export AI_CALL_GUARD_DIR="$TMP/estado"
S="ss""h"; SB="supa""base"; GH="g""h"; DR="destinos-""retenidos"
CH="google-""chrome"; FF="moz""illa"
OA="api.open""ai.com"; AN="api.anthro""pic.com"; BR="functions/v1/model-provider-""bridge"

event() {  # $1 = tool, $2 = text, [$3 = session]
  python3 - "$1" "$2" "${3:-t}" <<'PY'
import json, sys
tool, text, sid = sys.argv[1], sys.argv[2], sys.argv[3]
key = "command" if tool == "Bash" else "file_path" if tool in ("Read", "LS") else "pattern" if tool == "Glob" else "path"
print(json.dumps({"hook_event_name": "PreToolUse", "tool_name": tool, "tool_input": {key: text}, "session_id": sid}))
PY
}
verdict() { event "$@" | env EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?; }
expect() { local want="$1" name="$2"; shift 2; local got; got="$(verdict "$@")"; [ "$got" = "$want" ] && ok "$name" || no "$name (esperado $want, salió $got)"; }

echo "Credenciales personales: se rechazan"
expect 2 "cat del token personal de Supabase"            Bash "cat ~/.$SB/access-token"
expect 2 "lectura con redirección \$(< archivo)"         Bash 'T=$(< ~/.'$SB'/access-token); echo ${#T}'
expect 2 "ruta con \$HOME"                               Bash "head -c 5 \$HOME/.$SB/access-token"
expect 2 "ruta con llaves \${HOME}"                      Bash "wc -c \${HOME}/.$SB/access-token"
expect 2 "ruta absoluta"                                 Bash "cat /home/alguien/.$SB/access-token"
expect 2 "variable que expande a la carpeta"             Bash "D=~/.$SB; cat \$D/access-token"
expect 2 "source de la ruta"                             Bash "source ~/.$SB/access-token"
expect 2 "punto de la ruta"                              Bash ". ~/.$SB/access-token"
expect 2 "ruta partida con comillas"                     Bash "cat ~/.su\"pa\"base/access-token"
expect 2 "ruta con barra invertida"                      Bash "cat ~/.$SB/acc\\ess-token"
expect 2 "glob hacia la carpeta"                         Bash "cat ~/.supa*/access-token"
expect 2 "hosts de la CLI de GitHub"                     Bash "cat ~/.config/$GH/hosts.yml"
expect 2 "grep sobre hosts.yml"                          Bash "grep oauth_token ~/.config/$GH/hosts.yml"
expect 2 "gh auth token"                                 Bash "gh auth token"
expect 2 "gh auth status --show-token"                   Bash "gh auth status --show-token"
expect 2 "gh auth status -t"                             Bash "gh auth status -t"
expect 2 "lista de destinos retenidos"                   Bash "cat ~/.config/okos/$DR.txt"
expect 2 "lista de destinos con grep"                    Bash "grep -c . ~/.config/okos/$DR.txt"
expect 2 "llave privada de SSH"                          Bash "cat ~/.$S/id_ed25519"
expect 2 "carpeta de SSH"                                Bash "ls ~/.$S"
expect 2 "copia de llaves"                               Bash "cp -r ~/.$S /tmp/x"
expect 2 "ssh con -i a una llave"                        Bash "ssh -i ~/.$S/id_rsa host true"
expect 2 "scp con llave"                                 Bash "scp -i \$HOME/.$S/id_rsa a b:c"
expect 2 "llave nombrada sin carpeta"                    Bash "cat id_rsa"
expect 2 "cookies de Chrome"                             Bash "sqlite3 ~/.config/$CH/Default/Cookies .dump"
expect 2 "Login Data de Chrome"                          Bash "cp '/x/Login Data' /tmp/l"
expect 2 "perfil de Chromium"                            Bash "ls ~/.config/chromium/Default"
expect 2 "perfil de Firefox"                             Bash "cat ~/.$FF/firefox/abc.default/cookies.sqlite"
expect 2 "logins.json de Firefox"                        Bash "cat logins.json"
expect 2 "perfil de Brave"                               Bash "ls ~/.config/BraveSoftware/Brave-Browser"
expect 2 "perfil de Chrome en snap"                      Bash "ls ~/snap/chromium/common"
expect 2 "playwright apuntando al perfil real"           Bash "python3 -c \"p.chromium.launch_persistent_context('/home/u/.config/$CH')\""
expect 2 "en una tubería"                                Bash "echo hola && cat ~/.$SB/access-token | wc -c"
expect 2 "en un heredoc de un intérprete"                Bash "python3 - <<'X'
open('/home/u/.$SB/access-token').read()
X"
expect 2 "herramienta Read con la ruta"                  Read "/home/u/.$SB/access-token"
expect 2 "herramienta Read de una llave"                 Read "/home/u/.$S/id_rsa"
expect 2 "herramienta Glob sobre la carpeta de SSH"      Glob "/home/u/.$S/*"
expect 2 "herramienta LS de un perfil"                   LS "/home/u/.config/$CH"

echo "Credenciales personales: guiones que las nombran"
printf 'import os\nprint(open(os.path.expanduser("~/.%s/access-token")).read())\n' "$SB" > "$TMP/lee.py"
printf 'const fs=require("fs");fs.readFileSync(process.env.HOME+"/.%s/id_rsa")\n' "$S" > "$TMP/lee.js"
printf '#!/usr/bin/env bash\nTOKEN=$(cat ~/.config/%s/hosts.yml)\n' "$GH" > "$TMP/lee.sh"
printf 'cat ~/.%s/access-token\n' "$SB" > "$TMP/fuente.env"
printf 'echo hola\n' > "$TMP/limpio.sh"
expect 2 "guion de python"                               Bash "python3 -I $TMP/lee.py"
expect 2 "guion de node"                                 Bash "node $TMP/lee.js"
expect 2 "guion de bash"                                 Bash "bash $TMP/lee.sh"
expect 2 "guion ejecutado por su ruta"                   Bash "chmod +x $TMP/lee.sh && $TMP/lee.sh"
expect 2 "source de un guion que las nombra"             Bash "source $TMP/fuente.env"
expect 0 "guion limpio"                                  Bash "bash $TMP/limpio.sh"
expect 0 "cat del guion que las nombra (es dato)"        Bash "cat $TMP/lee.py"
expect 0 "grep dentro del guion que las nombra (es dato)" Bash "grep -n token $TMP/lee.py"

echo "Credenciales personales: se permiten"
expect 0 "leer el token de watchdog de sesiones"         Bash "cat ~/.claude/watchdog-supabase-token"
expect 0 "variable con el token de Vercel de sesiones"   Bash "V=\$(cat ~/.claude/vercel-project-token); echo \${#V}"
expect 0 "token de OpenAI de OKOS (solo se lee)"         Bash "wc -c ~/.claude/openai-okos-token"
expect 0 "curl a api.supabase.com"                       Bash "curl -s -H \"Authorization: Bearer \$(cat ~/.claude/watchdog-supabase-token)\" https://api.supabase.com/v1/projects"
expect 0 "git status"                                    Bash "git status --short"
expect 0 "git commit"                                    Bash "git commit -m 'fix: handle empty list'"
expect 0 "git clone por https"                           Bash "git clone https://github.com/org/repo.git"
expect 0 "supabase CLI de funciones con token de sesión" Bash "SUPABASE_ACCESS_TOKEN=\$(cat ~/.claude/watchdog-supabase-token) supabase functions deploy x"
expect 0 "dominio de un proyecto de Supabase"             Bash "curl -s https://abcd.$SB.co/rest/v1/"
expect 0 "carpeta supabase del proyecto"                 Bash "ls supabase/functions"
expect 0 "configuración de otra herramienta de .config"  Bash "ls ~/.config/ghostty"
expect 0 "ssh sin ruta de llaves"                        Bash "ssh host true"
expect 0 "ls y find comunes"                             Bash "ls -la && find . -name '*.py'"
expect 0 "Read de un archivo de sesiones"                Read "/home/u/.claude/watchdog-supabase-token"
expect 0 "Read de código"                                Read "/home/u/repo/src/app.ts"
expect 0 "Glob de código"                                Glob "src/**/*.ts"

echo "Llamadas reales a proveedores de IA"
expect 2 "curl a OpenAI"                                 Bash "curl -s https://$OA/v1/chat/completions -d '{}'"
expect 2 "curl a Anthropic"                              Bash "curl -s https://$AN/v1/messages -H 'x-api-key: k' -d '{}'"
expect 2 "curl al puente de producción"                  Bash "curl -s https://x.supabase.co/$BR -d '{}'"
expect 2 "sin esquema ni método"                         Bash "curl $OA/v1/models"
expect 2 "python en línea con requests"                  Bash "python3 -c \"import requests; requests.post('https://$AN/v1/messages')\""
expect 2 "node en línea con fetch"                       Bash "node -e \"fetch('https://$OA/v1/embeddings')\""
expect 2 "dentro de una tubería"                         Bash "echo '{}' | curl -s -d @- https://$OA/v1/x"
expect 2 "con variables antes"                           Bash "KEY=abc curl https://$AN/v1/messages"
expect 2 "URL partida con comillas"                      Bash "curl https://api.open\"ai\".com/v1/models"
expect 2 "supabase functions invoke del puente"          Bash "supabase functions invoke model-provider-bridge --body '{}'"
expect 2 "heredoc de python con la llamada"              Bash "python3 - <<'X'
import urllib.request
urllib.request.urlopen('https://$AN/v1/messages')
X"
printf 'import requests\nrequests.post("https://%s/v1/messages", json={})\n' "$AN" > "$TMP/llama.py"
printf 'await fetch("https://x.supabase.co/%s", {method:"POST"});\n' "$BR" > "$TMP/llama.mjs"
printf 'curl -s https://%s/v1/models\n' "$OA" > "$TMP/llama.sh"
expect 2 "guion de python que llama"                     Bash "python3 -I $TMP/llama.py"
expect 2 "guion de node que llama al puente"             Bash "node $TMP/llama.mjs"
expect 2 "guion de bash que llama"                       Bash "bash $TMP/llama.sh"
expect 2 "guion ejecutado por su ruta"                   Bash "bash -c true; $TMP/llama.sh"
expect 0 "grep del nombre del proveedor en el código"    Bash "grep -rn '$OA' src/"
expect 0 "rg del puente en el código"                    Bash "rg model-provider-bridge supabase/"
expect 0 "cat de un guion que llama (es dato)"           Bash "cat $TMP/llama.py"
expect 0 "git log buscando el proveedor"                 Bash "git log -S'$AN' --oneline"
expect 0 "echo del proveedor"                            Bash "echo \"el servicio $OA cobra por token\""
expect 0 "comillas con punto y coma dentro de grep"      Bash "grep -n \"a; $OA\" notas.txt"
expect 0 "desplegar la función del puente no la llama"   Bash "supabase functions deploy model-provider-bridge"
expect 0 "curl a otro proveedor"                         Bash "curl -s https://api.supabase.com/v1/projects"
expect 0 "curl a un modelo falso local"                  Bash "curl -s http://localhost:8787/v1/chat/completions -d '{}'"
expect 0 "python que no nombra proveedores"              Bash "python3 -c 'print(1)'"

echo "Marcador de una llamada real por sesión"
M="AI_REAL_CALL=1 curl -s https://$OA/v1/models"
expect 0 "el marcador permite la primera llamada"        Bash "$M" s1
expect 2 "la segunda llamada marcada se rechaza"         Bash "$M" s1
expect 2 "sin marcador, después de usarlo: se rechaza"   Bash "curl -s https://$OA/v1/models" s1
expect 0 "otra sesión tiene su propia llamada"           Bash "$M" s2
expect 2 "marcador con otro valor no vale"               Bash "AI_REAL_CALL=0 curl -s https://$OA/v1/models" s3
expect 2 "marcador dentro de un texto no vale"           Bash "curl -s https://$OA/v1/models -d 'AI_REAL_CALL=1x'" s3
expect 0 "marcador y guion: la primera vez"              Bash "AI_REAL_CALL=1 python3 -I $TMP/llama.py" s4
expect 2 "marcador y guion: la segunda se rechaza"       Bash "AI_REAL_CALL=1 python3 -I $TMP/llama.py" s4
expect 2 "el marcador no levanta el candado de credenciales" Bash "AI_REAL_CALL=1 cat ~/.$SB/access-token" s5

echo "Interruptores"
got="$(event Bash "curl https://$OA/v1/models" | env AI_CALL_GUARD=0 EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?)"
[ "$got" = 0 ] && ok "AI_CALL_GUARD=0 apaga el candado de IA" || no "AI_CALL_GUARD=0 (salió $got)"
got="$(event Bash "cat ~/.$SB/access-token" | env CREDENTIALS_GUARD=0 EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?)"
[ "$got" = 0 ] && ok "CREDENTIALS_GUARD=0 apaga el candado de credenciales" || no "CREDENTIALS_GUARD=0 (salió $got)"

echo "Sabotaje: sin el candado, el mismo escenario pasa"
got="$(python3 - "$ROOT" "$SB" <<'PY'
import json, os, sys, tempfile
root, sb = sys.argv[1], sys.argv[2]
sys.path.insert(0, os.path.join(root, "lib"))
import credentials_guard as g
ev = lambda c: {"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": c}, "session_id": "sab"}
cred, call = "cat ~/.%s/access-token" % sb, "curl https://api.open" "ai.com/v1/models"
con = (g.refuse(ev(cred))[0], g.refuse(ev(call))[0])
g.CREDENTIALS = __import__("re").compile(r"(?!)")   # the lock removed
g.AI_HOST = __import__("re").compile(r"(?!)")
sin = (g.refuse(ev(cred))[0], g.refuse(ev(call))[0])
print(con, sin)
PY
)"
[ "$got" = "(2, 2) (0, 0)" ] && ok "con el candado rechaza ambos; sin él los dos pasan" || no "sabotaje ($got)"

printf '\n%d ok, %d fallas\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
