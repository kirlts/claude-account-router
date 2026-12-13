#!/usr/bin/env bash
# Tests for the main lock (lib/main_guard.py through claude-account-hooks run): a session never pushes to main
# of conversio-connect and never merges a PR by hand. Off until ~/.config/claude-account-router/main-lock exists.
#
#   ./tests/test-main-guard.sh
#
# Nothing here pushes or merges anything. Each case hands the hook an event as text and reads its verdict, from
# temporary git clones whose remote URLs are only text. The lock file is MAIN_LOCK_FILE in a temporary directory.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }

TMP="$(mktemp -d)"; trap 'rm -rf "$TMP"' EXIT
export MAIN_LOCK_FILE="$TMP/main-lock"
CC="conversio""-connect"
mkrepo() {  # $1 dir, $2 remote url, $3 branch
  git init -q -b "$3" "$1" && git -C "$1" remote add origin "$2"
}
mkrepo "$TMP/cc-main" "git@github.com:alanberstein1/$CC.git" main
mkrepo "$TMP/cc-feat" "https://github.com/alanberstein1/$CC.git" feature
mkrepo "$TMP/other" "git@github.com:someone/otro-repo.git" main
mkdir "$TMP/norepo"

event() {  # $1 = cwd, $2 = command
  python3 - "$1" "$2" <<'PY'
import json, sys
print(json.dumps({"hook_event_name": "PreToolUse", "tool_name": "Bash", "tool_input": {"command": sys.argv[2]}, "cwd": sys.argv[1], "session_id": "t"}))
PY
}
verdict() { event "$@" | env EFICIENCIA_GUARD=0 "$HOOKS" run >/dev/null 2>&1; echo $?; }
expect() { local want="$1" name="$2"; shift 2; local got; got="$(verdict "$@")"; [ "$got" = "$want" ] && ok "$name" || no "$name (esperado $want, salió $got)"; }
F="$TMP/cc-feat"; M="$TMP/cc-main"; O="$TMP/other"; N="$TMP/norepo"

echo "Apagado por omisión (sin el archivo): no rechaza nada"
expect 0 "git push origin main pasa"                       "$M" "git push origin main"
expect 0 "gh pr merge pasa"                                "$F" "gh pr merge 12 --squash"
touch "$TMP/main-lock"

echo "git push a main de conversio-connect: se rechaza"
expect 2 "git push origin main"                            "$F" "git push origin main"
expect 2 "HEAD:main"                                       "$F" "git push origin HEAD:main"
expect 2 "refs/heads/main"                                 "$F" "git push origin refs/heads/main"
expect 2 "rama:refs/heads/main"                            "$F" "git push origin feature:refs/heads/main"
expect 2 "HEAD:refs/heads/main"                            "$F" "git push origin HEAD:refs/heads/main"
expect 2 "+main"                                           "$F" "git push origin +main"
expect 2 "--force"                                         "$F" "git push --force origin main"
expect 2 "--force-with-lease"                              "$F" "git push --force-with-lease=main:abc origin main"
expect 2 "-f al final"                                     "$F" "git push origin main -f"
expect 2 "git -C otra ruta"                                "$N" "git -C $F push origin main"
expect 2 "cd y push"                                       "$N" "cd $F && git push origin HEAD:main"
expect 2 "push en segunda línea"                           "$F" $'git add -A\ngit commit -qm x\ngit push origin main'
expect 2 "borrar main (:main)"                             "$F" "git push origin :main"
expect 2 "--delete main"                                   "$F" "git push origin --delete main"
expect 2 "URL del repositorio"                             "$N" "git push git@github.com:alanberstein1/$CC.git main"
expect 2 "push sin destino desde la rama main"             "$M" "git push"
expect 2 "push origin sin destino desde la rama main"      "$M" "git push origin"
expect 2 "push origin HEAD desde la rama main"             "$M" "git push origin HEAD"
expect 2 "--all"                                           "$F" "git push --all origin"
expect 2 "dentro de bash -c"                               "$F" "bash -c 'git push origin main'"
expect 2 "dentro de eval"                                  "$F" "eval 'git push origin main'"
expect 2 "dentro de una sustitución"                       "$F" 'echo $(git push origin main)'
expect 2 "con variable de entorno delante"                 "$F" "GIT_TERMINAL_PROMPT=0 git push origin main"
expect 2 "detrás de timeout"                               "$F" "timeout 60 git push origin main"
expect 2 "tras un pipe o ;"                                "$F" "echo ok; git push origin main | tail -1"
expect 2 "heredoc que alimenta a bash"                     "$F" $'bash <<EOF\ngit push origin main\nEOF'

echo "git commit sobre la rama main de conversio-connect: se rechaza"
expect 2 "git commit en la rama main"                       "$M" "git commit -m x"
expect 2 "git commit -am"                                  "$M" "git commit -am 'x'"
expect 2 "git commit --amend"                              "$M" "git commit --amend --no-edit"
expect 2 "git -C hacia el clon en main"                    "$N" "git -C $M commit -m x"
expect 2 "cd al clon en main y commit"                     "$N" "cd $M && git add -A && git commit -m x"
expect 2 "commit en bash -c"                               "$M" "bash -c 'git commit -m x'"
expect 0 "git commit en una rama de trabajo"               "$F" "git commit -m x"
expect 0 "git commit en main de otro repositorio"          "$O" "git commit -m x"
expect 0 "git commit fuera de un repositorio"              "$N" "git commit -m x"
expect 0 "crear la rama y luego commit, desde main"        "$M" "git checkout -b work && git commit -m x"
expect 0 "git switch -c y commit"                          "$M" "git switch -c work && git commit -m x"
expect 0 "git add en main"                                 "$M" "git add -A"
expect 0 "el texto de commit en un echo"                   "$M" "echo 'git commit -m x'"

echo "git push que no toca main: se permite"
expect 0 "rama de trabajo"                                 "$F" "git push -u origin feature"
expect 0 "HEAD desde una rama de trabajo"                  "$F" "git push origin HEAD"
expect 0 "push sin destino desde una rama de trabajo"      "$F" "git push"
expect 0 "rama que contiene main en el nombre"             "$F" "git push origin main-fix"
expect 0 "rama con barra"                                  "$F" "git push origin release/main"
expect 0 "HEAD:otra-rama"                                  "$F" "git push origin HEAD:release-line-x"
expect 0 "tags"                                            "$F" "git push origin --tags"
expect 0 "main de otro repositorio (cwd)"                  "$O" "git push origin main"
expect 0 "main de otro repositorio (-C)"                   "$F" "git -C $O push origin main"
expect 0 "main de otro repositorio (URL)"                  "$F" "git push git@github.com:someone/otro-repo.git main"
expect 0 "el texto en un mensaje de commit"                "$F" "git commit -m 'never git push origin main'"
expect 0 "el texto en un echo"                             "$F" "echo 'git push origin main'"
expect 0 "buscar el texto con grep"                        "$F" "grep -rn 'git push origin main' docs/"
expect 0 "un comentario"                                   "$F" $'ls # git push origin main'
expect 0 "heredoc de datos para cat"                       "$F" $'cat > nota.txt <<EOF\ngit push origin main\nEOF'
expect 0 "git status"                                      "$F" "git status"

echo "Fusionar una PR a mano: se rechaza"
expect 2 "gh pr merge"                                     "$F" "gh pr merge 4999"
expect 2 "gh pr merge --squash --delete-branch"            "$F" "gh pr merge 4999 --squash --delete-branch"
expect 2 "gh pr merge --auto"                              "$F" "gh pr merge --auto 4999"
expect 2 "gh pr merge con -R del repositorio"              "$N" "gh pr merge 4999 -R alanberstein1/$CC"
expect 2 "gh pr merge sin repositorio resoluble"           "$N" "gh pr merge 4999"
expect 2 "gh api PUT pulls/N/merge"                        "$N" "gh api -X PUT repos/alanberstein1/$CC/pulls/4999/merge -f merge_method=squash"
expect 2 "gh api con --method"                             "$N" "gh api --method PUT /repos/alanberstein1/$CC/pulls/4999/merge"
expect 2 "gh api con campos (método por omisión POST)"     "$N" "gh api repos/alanberstein1/$CC/pulls/4999/merge -f merge_method=squash"
expect 2 "gh api con {owner}/{repo} desde el clon"         "$F" "gh api -X PUT repos/{owner}/{repo}/pulls/4999/merge"
expect 2 "gh api merges (rama contra rama)"                "$N" "gh api repos/alanberstein1/$CC/merges -f base=main -f head=x"
expect 2 "gh api mover la referencia de main"              "$N" "gh api -X PATCH repos/alanberstein1/$CC/git/refs/heads/main -f sha=abc"
expect 2 "gh api graphql mergePullRequest"                 "$F" "gh api graphql -f query='mutation { mergePullRequest(input:{pullRequestId:\"x\"}) { clientMutationId } }'"
expect 2 "gh api graphql enablePullRequestAutoMerge"       "$F" "gh api graphql -f query='mutation { enablePullRequestAutoMerge(input:{pullRequestId:\"x\"}) { clientMutationId } }'"
expect 2 "curl PUT a la API"                               "$N" "curl -X PUT -H 'Authorization: Bearer \$T' https://api.github.com/repos/alanberstein1/$CC/pulls/4999/merge"
expect 2 "curl con cuerpo"                                 "$N" "curl -d '{\"merge_method\":\"squash\"}' https://api.github.com/repos/alanberstein1/$CC/pulls/4999/merge"
expect 2 "curl a graphql"                                  "$F" "curl -d '{\"query\":\"mutation { mergePullRequest(input:{}) {x} }\"}' https://api.github.com/graphql"
expect 2 "dentro de bash -c"                               "$F" "bash -c 'gh pr merge 5'"
expect 2 "detrás de &&"                                    "$F" "gh pr checks 5 && gh pr merge 5"

echo "Fusionar una PR a mano: lo que no, se permite"
expect 0 "gh pr view"                                      "$F" "gh pr view 4999"
expect 0 "gh pr list"                                      "$F" "gh pr list --state open"
expect 0 "gh pr create"                                    "$F" "gh pr create -R alanberstein1/$CC --title t --body b"
expect 0 "gh pr edit --add-label"                          "$F" "gh pr edit 4999 --add-label ready-to-merge"
expect 0 "gh pr checks"                                    "$F" "gh pr checks 4999"
expect 0 "gh pr merge de otro repositorio (-R)"            "$F" "gh pr merge 5 -R someone/otro-repo"
expect 0 "gh pr merge desde otro repositorio (cwd)"        "$O" "gh pr merge 5"
expect 0 "gh api GET de la PR"                             "$F" "gh api repos/alanberstein1/$CC/pulls/4999"
expect 0 "gh api GET de merge (¿está fusionada?)"          "$F" "gh api repos/alanberstein1/$CC/pulls/4999/merge"
expect 0 "gh api issues"                                   "$F" "gh api 'repos/alanberstein1/$CC/issues?labels=alerta&state=open'"
expect 0 "gh api graphql de lectura"                       "$F" "gh api graphql -f query='{ viewer { login } }'"
expect 0 "merge de otro repositorio por API"               "$N" "gh api -X PUT repos/someone/otro-repo/pulls/5/merge"
expect 0 "curl GET"                                        "$N" "curl -s https://api.github.com/repos/alanberstein1/$CC/pulls/4999"
expect 0 "git merge local (no es una PR)"                  "$F" "git merge origin/main"
expect 0 "el texto en un commit"                           "$F" "git commit -m 'document gh pr merge lock'"
expect 0 "grep del texto"                                  "$F" "grep -rn 'gh pr merge' scripts/"

echo "Guiones que el comando corre"
printf '#!/usr/bin/env bash\ngh pr merge "$1" --squash\n' > "$TMP/fusiona.sh"
printf '#!/usr/bin/env bash\necho "usage: gh pr merge N"\n' > "$TMP/ayuda.sh"
printf 'import subprocess\nsubprocess.run(["gh", "pr", "merge", "5", "--squash"])\n' > "$TMP/fusiona.py"
printf 'import subprocess\nprint("hola")\n' > "$TMP/limpio.py"
expect 2 "guion de shell que fusiona"                      "$F" "bash $TMP/fusiona.sh 5"
expect 2 "guion de shell ejecutado por ruta"               "$F" "$TMP/fusiona.sh 5"
expect 2 "guion de shell con source"                       "$F" "source $TMP/fusiona.sh"
expect 2 "guion de python que fusiona"                     "$F" "python3 $TMP/fusiona.py"
expect 2 "python -c que fusiona"                           "$F" "python3 -c 'import subprocess; subprocess.run([\"gh\",\"pr\",\"merge\",\"5\"])'"
expect 0 "guion de shell que solo imprime el uso"          "$F" "bash $TMP/ayuda.sh"
expect 0 "guion de python limpio"                          "$F" "python3 $TMP/limpio.py"
expect 0 "cat del guion que fusiona (es un dato)"          "$F" "cat $TMP/fusiona.sh"

echo "El mensaje y el interruptor"
msg="$(event "$F" "git push origin main" | env EFICIENCIA_GUARD=0 "$HOOKS" run 2>&1 >/dev/null)"
printf '%s' "$msg" | grep -qF "merge queue" && ok "el mensaje explica qué hacer" || no "mensaje sin guía: $msg"
printf '%s' "$msg" | grep -qF "$TMP/main-lock" && ok "el mensaje nombra el archivo del interruptor" || no "mensaje sin interruptor"
rm "$TMP/main-lock"
expect 0 "al borrar el archivo vuelve a estar apagado"     "$F" "git push origin main"
touch "$TMP/main-lock"
expect 2 "al crearlo de nuevo, activo"                     "$F" "git push origin main"

echo; printf '%d pasaron, %d fallaron\n' "$pass" "$fail"
[ "$fail" -eq 0 ]
