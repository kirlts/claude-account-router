#!/usr/bin/env bash
# Tests for the PR watch (lib/pr_watch.py through claude-account-hooks run, and bin/claude-pr-wait):
# tracking from `gh pr create` output, `gh pr ready N`, `gh pr edit N`; a set-aside comment told once; a comment for an
# older head ignored; merged told and dropped; closed; ETag and 304; nothing tracked, no gh call; switch off;
# a failing gh adds nothing; claude-pr-wait returns on merge (0) and on set aside (1).
#
#   ./tests/test-pr-watch.sh
#
# Nothing here calls GitHub: gh is a fake script that answers from files, honors If-None-Match and counts its calls.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
WAIT="$ROOT/bin/claude-pr-wait"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }
has() { if printf '%s' "$2" | grep -qF -- "$3"; then ok "$1"; else no "$1 (no aparece '$3' en: ${2:0:400})"; fi; }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
mkdir -p "$TMP/config/claude-account-router" "$TMP/state"
export XDG_CONFIG_HOME="$TMP/config" XDG_STATE_HOME="$TMP/state" CUOTAS_DIR="$TMP/cuotas" EFICIENCIA_GUARD=0 ALERTAS=0 OKOS_ALERTAS=0
export PR_WATCH_GH="$TMP/fake-gh" PR_WATCH_DIR="$TMP/pw" PR_WATCH_MIN_INTERVAL=0 PR_WATCH_POLL_S=0.2 FAKE="$TMP"
unset PR_WATCH

cat > "$TMP/fake-gh" <<'X'
#!/usr/bin/env bash
echo "$*" >> "$FAKE/llamadas.log"
[ "$(cat "$FAKE/modo" 2>/dev/null)" = falla ] && { echo "error connecting to api.github.com" >&2; exit 1; }
case "$*" in
  *pulls/*) what=pull; n="$(printf '%s' "$*" | sed -E 's|.*pulls/([0-9]+).*|\1|')" ;;
  *issues/*/comments*) what=comments; n="$(printf '%s' "$*" | sed -E 's|.*issues/([0-9]+)/comments.*|\1|')" ;;
  *) echo "llamada inesperada: $*" >&2; exit 1 ;;
esac
etag="$(cat "$FAKE/etag-$what-$n" 2>/dev/null || echo '"v0"')"
if printf '%s' "$*" | grep -qF "If-None-Match: $etag"; then
  printf 'HTTP/2.0 304 Not Modified\nEtag: %s\n\n' "$etag"; exit 1
fi
printf 'HTTP/2.0 200 OK\nContent-Type: application/json; charset=utf-8\nEtag: %s\n\n' "$etag"
cat "$FAKE/$what-$n.json" 2>/dev/null || { [ "$what" = comments ] && echo '[]' || echo '{}'; }
X
chmod +x "$TMP/fake-gh"

HEAD1=1111111aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa
HEAD2=2222222bbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbbb
version=0
# set_pull N state head [merged_at]
set_pull() { version=$((version + 1)); printf '"p%s"' "$version" > "$TMP/etag-pull-$1"
  python3 -c 'import json,sys
n,state,head,merged=sys.argv[1:5]
print(json.dumps({"number":int(n),"title":"Arregla la cosa","state":state,"merged":bool(merged),"merged_at":merged or None,"draft":False,"head":{"sha":head}}))' "$1" "$2" "$3" "${4:-}" > "$TMP/pull-$1.json"; }
# set_comments N sha:reason ...  (each a queue comment; a "plain:" prefix is an ordinary comment)
set_comments() { version=$((version + 1)); local n="$1"; shift; printf '"c%s"' "$version" > "$TMP/etag-comments-$n"
  python3 -c 'import json,sys
out=[]
for a in sys.argv[1:]:
    k,_,v=a.partition(":")
    out.append({"body": v if k=="plain" else f"Merge queue: set aside at {k}. {v} Push a new commit to enter the queue again."})
print(json.dumps(out))' "$@" > "$TMP/comments-$n.json"; }
gh_calls() { [ -f "$TMP/llamadas.log" ] && wc -l < "$TMP/llamadas.log" || echo 0; }
contexto() { python3 -c 'import json,sys
t=sys.stdin.read().strip()
print(json.loads(t)["hookSpecificOutput"]["additionalContext"] if t else "")'; }
# bash_event SESSION COMMAND OUTPUT: PostToolUse of Bash
bash_event() { python3 -c 'import json,sys
print(json.dumps({"hook_event_name":"PostToolUse","session_id":sys.argv[1],"tool_name":"Bash","tool_input":{"command":sys.argv[2]},"tool_response":{"stdout":sys.argv[3],"stderr":""},"cwd":"/tmp"}))' "$1" "$2" "$3" | "$HOOKS" run 2>/dev/null | contexto; }
prompt() { python3 -c 'import json,sys
print(json.dumps({"hook_event_name":sys.argv[2],"session_id":sys.argv[1],"prompt":"sigamos","tool_name":"Bash","tool_input":{"command":"ls"},"cwd":"/tmp"}))' "$1" "${2:-UserPromptSubmit}" | "$HOOKS" run 2>/dev/null | contexto; }
tool() { bash_event "$1" "ls" ""; }
tracked() { python3 -c 'import json,sys
try: print(" ".join(sorted(json.load(open(sys.argv[1]))["prs"])))
except OSError: print("")' "$TMP/pw/sesiones/$1.json"; }

echo "Sin nada seguido"
check "un mensaje sin PR: nada" "$(prompt s0)" ""
check "una herramienta cualquiera: nada" "$(tool s0)" ""
check "sin PR seguidas no se llama a gh" "$(gh_calls)" "0"

echo "Seguimiento"
set_pull 12 open $HEAD1; set_comments 12
out="$(bash_event s1 'gh pr create --fill' $'Creating pull request\nhttps://github.com/dueno/repo/pull/12')"
check "gh pr create con la URL en la salida: sigue la PR" "$(tracked s1)" "dueno/repo#12"
check "una PR abierta sin novedad: nada" "$out" ""
set_pull 13 open $HEAD1; set_comments 13
bash_event s1 'cd /tmp && gh pr ready 13 --repo otro/repo' 'ok' >/dev/null
check "gh pr ready N --repo: sigue esa PR en ese repo" "$(tracked s1)" "dueno/repo#12 otro/repo#13"
bash_event s1 'gh pr edit 14 --repo dueno/repo --title x' 'https://github.com/dueno/repo/pull/14' >/dev/null
check "gh pr edit N: sigue la PR" "$(tracked s1)" "dueno/repo#12 dueno/repo#14 otro/repo#13"
bash_event s1 'gh pr view 99' 'https://github.com/dueno/repo/pull/99' >/dev/null
bash_event s1 'echo gh pr list' '' >/dev/null
check "gh pr view y otros comandos no siguen nada" "$(tracked s1)" "dueno/repo#12 dueno/repo#14 otro/repo#13"
check "otra sesión no ve las PR de s1" "$(tracked s2)" ""

echo "Apartada por la cola"
for n in 14; do set_pull $n open $HEAD1; set_comments $n; done
python3 - "$TMP" <<'PY'
import json,sys,os
p=os.path.join(sys.argv[1],"pw","sesiones","s1.json"); s=json.load(open(p))
s["prs"]={k:v for k,v in s["prs"].items() if k=="dueno/repo#12"}; json.dump(s,open(p,"w"))
PY
set_comments 12 "1111111:Test failed at images: red caída."
out="$(prompt s1)"
has "dice que la cola la apartó" "$out" "apartada por la cola de publicación en 1111111"
has "con el título" "$out" "(Arregla la cosa)"
has "con el motivo" "$out" "Test failed at images: red caída."
has "indica volver con un commit nuevo" "$out" "Vuelve a la cola con un commit nuevo."
has "y leer el detalle" "$out" "puede ser una falla del entorno y no de tu cambio"
has "el repo distinto del de plataforma se nombra" "$out" "PR dueno/repo#12"
check "la misma situación no se repite en el siguiente mensaje" "$(prompt s1)" ""
check "ni tras una herramienta" "$(tool s1)" ""
check "ni en SessionStart" "$(prompt s1 SessionStart)" ""
check "sigue en seguimiento (puede volver a la cola)" "$(tracked s1)" "dueno/repo#12"

echo "ETag y 304"
before="$(gh_calls)"; tool s1 >/dev/null
check "una lectura sin cambios son dos consultas" "$(( $(gh_calls) - before ))" "2"
grep 'pulls/12' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "p' && ok "la consulta lleva If-None-Match" || no "falta If-None-Match"

echo "Comentario de un commit anterior"
set_pull 12 open $HEAD2
check "con un commit nuevo, el comentario del anterior se ignora" "$(tool s1)" ""
set_comments 12 "1111111:Test failed at images: red caída." "plain:gracias"
check "un comentario común tampoco cuenta" "$(tool s1)" ""
set_comments 12 "1111111:Test failed at images: red caída." "2222222:Otro motivo distinto." "plain:ok"
out="$(tool s1)"
has "apartada de nuevo en el commit nuevo: se avisa otra vez" "$out" "en 2222222: Otro motivo distinto."
check "y una sola vez" "$(tool s1)" ""

echo "Fusionada"
set_pull 12 closed $HEAD2 "2026-12-14T15:42:00Z"
out="$(prompt s1)"
has "se avisa la fusión con la hora de Chile" "$out" "PR dueno/repo#12 (Arregla la cosa): fusionada a main a las 12:42."
check "se deja de seguir" "$(tracked s1)" ""
check "y no se repite" "$(prompt s1)" ""

echo "Cerrada sin fusionar"
set_pull 20 open $HEAD1; set_comments 20
bash_event s3 'gh pr create' 'https://github.com/dueno/repo/pull/20' >/dev/null
set_pull 20 closed $HEAD1
check "se avisa" "$(prompt s3)" "PR dueno/repo#20: cerrada sin fusionar."
check "se deja de seguir" "$(tracked s3)" ""

echo "PostToolUse no consulta más seguido que el ciclo del controlador"
set_pull 30 open $HEAD1; set_comments 30
bash_event s4 'gh pr create' 'https://github.com/dueno/repo/pull/30' >/dev/null
before="$(gh_calls)"
PR_WATCH_MIN_INTERVAL=3600 tool s4 >/dev/null
check "dentro del intervalo no hay llamadas" "$(( $(gh_calls) - before ))" "0"
before="$(gh_calls)"
PR_WATCH_MIN_INTERVAL=3600 prompt s4 >/dev/null
check "un mensaje del usuario sí consulta" "$(( $(gh_calls) - before > 0 ))" "1"

echo "Interruptor y fallas"
set_pull 40 open $HEAD1; set_comments 40
bash_event s5 'gh pr create' 'https://github.com/dueno/repo/pull/40' >/dev/null
set_comments 40 "1111111:Motivo."
check "PR_WATCH=0 no dice nada" "$(PR_WATCH=0 prompt s5)" ""
touch "$TMP/config/claude-account-router/no-pr-watch"
check "el archivo no-pr-watch tampoco" "$(prompt s5)" ""
check "con el interruptor, tampoco se sigue" "$(bash_event s6 'gh pr create' 'https://github.com/dueno/repo/pull/41'; tracked s6)" ""
rm "$TMP/config/claude-account-router/no-pr-watch"
printf falla > "$TMP/modo"
check "gh que falla: nada y sin romper el hook" "$(prompt s5)" ""
printf ok > "$TMP/modo"
has "al volver gh, el aviso pendiente llega" "$(prompt s5)" "apartada por la cola"
check "sin gh: nada" "$(PR_WATCH_GH=/no/existe prompt s5)" ""

echo "claude-pr-wait"
set_pull 50 open $HEAD1; set_comments 50
( sleep 1; set_pull 50 closed $HEAD1 "2026-12-14T15:42:00Z" ) &
out="$(timeout 20 "$WAIT" 50 --repo dueno/repo)"; rc=$?
wait
check "vuelve cuando se fusiona: salida 0" "$rc" "0"
has "e imprime la línea" "$out" "fusionada a main a las 12:42"
set_pull 51 open $HEAD1; set_comments 51
( sleep 1; set_comments 51 "1111111:Test failed at images." ) &
out="$(timeout 20 "$WAIT" 52 51 --repo dueno/repo)"; rc=$?
wait
check "vuelve cuando la apartan: salida 1" "$rc" "1"
has "con la línea de la PR apartada" "$out" "PR dueno/repo#51 (Arregla la cosa): apartada por la cola de publicación en 1111111"
set_pull 53 closed $HEAD1
out="$(timeout 20 "$WAIT" 53 --repo dueno/repo)"; rc=$?
check "una PR cerrada sin fusionar: salida 1" "$rc" "1"
set_pull 54 open $HEAD1; set_comments 54
printf '"idle"' > "$TMP/etag-pull-54"
timeout 2 "$WAIT" 54 --repo dueno/repo >/dev/null; rc=$?
check "una PR que sigue abierta sigue esperando" "$rc" "124"
grep 'pulls/54' "$TMP/llamadas.log" | tail -1 | grep -qF 'If-None-Match: "idle"' && ok "las consultas ociosas llevan If-None-Match" || no "falta If-None-Match en la espera"
"$WAIT" >/dev/null 2>&1; check "sin número: error de uso" "$?" "2"

echo
echo "$pass pasaron, $fail fallaron"
[ "$fail" -eq 0 ]
