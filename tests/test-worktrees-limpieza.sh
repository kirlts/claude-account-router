#!/usr/bin/env bash
# Tests for lib/worktrees_limpieza.py: removes worktrees whose branch is in origin/main, never with --force, never
# with a process inside, never a young one, in the background and once per interval.
#
#   ./tests/test-worktrees-limpieza.sh
#
# Throwaway HOME, a local bare "origin" whose URL names dueno/repo. Nothing touches a real clone.

set -uo pipefail
ROOT="$(cd "$(dirname "$(readlink -f "$0")")/.." && pwd)"
HOOKS="$ROOT/bin/claude-account-hooks"
pass=0; fail=0
ok() { printf '  \033[32mok\033[0m   %s\n' "$*"; pass=$((pass + 1)); }
no() { printf '  \033[31mFAIL\033[0m %s\n' "$*"; fail=$((fail + 1)); }
check() { if [ "$2" = "$3" ]; then ok "$1"; else no "$1 (esperado '$3', obtuve '$2')"; fi; }

TMP="$(mktemp -d)"; trap 'kill $(jobs -p) 2>/dev/null; rm -rf "$TMP"' EXIT
H="$TMP/home"; mkdir -p "$H" "$TMP/config/claude-account-router" "$TMP/state" "$TMP/origin/dueno"
export XDG_CONFIG_HOME="$TMP/config" XDG_STATE_HOME="$TMP/state" CUOTAS_DIR="$TMP/cuotas" EFICIENCIA_GUARD=0 ALERTAS=0 OKOS_ARRANQUE=0
export WORKTREES_LIMPIEZA_HOME="$H" WORKTREES_LIMPIEZA_DIR="$TMP/wl" WORKTREES_LIMPIEZA_GRACIA=0
export GIT_AUTHOR_NAME=t GIT_AUTHOR_EMAIL=t@t GIT_COMMITTER_NAME=t GIT_COMMITTER_EMAIL=t@t
printf 'repo dueno/repo\n' > "$TMP/config/claude-account-router/worktrees-limpieza.conf"
LIM="python3 $ROOT/lib/worktrees_limpieza.py --run"

git init -q --bare -b main "$TMP/origin/dueno/repo.git"
git clone -q "$TMP/origin/dueno/repo.git" "$H/repo" 2>/dev/null
cd "$H/repo"
echo a > a; git add a; git commit -qm base; git push -q origin main
git init -q "$H/otro"; git -C "$H/otro" remote add origin https://example.com/otro/otro.git
git -C "$H/otro" commit -q --allow-empty -m x
git -C "$H/otro" worktree add -q "$H/otro-wt" -b ajeno

mk() { git -C "$H/repo" worktree add -q "$H/wt-$1" -b "$1" origin/main 2>/dev/null; }
# commit in the worktree and make it part of origin/main (rebasing first when main moved)
cm() { echo "$2" > "$H/wt-$1/f-$2"; git -C "$H/wt-$1" add .; git -C "$H/wt-$1" commit -qm "$2"; }
fusiona() {
  git -C "$H/wt-$1" pull -q --rebase origin main 2>/dev/null
  git -C "$H/wt-$1" push -q origin HEAD:main; git -C "$H/repo" fetch -q origin
}
existe() { [ -d "$H/wt-$1" ] && echo si || echo no; }

for n in fusionada sucia sinfusion enuso bloqueada; do mk $n; cm $n $n; done
for n in fusionada sucia enuso bloqueada; do fusiona $n; done
echo x > "$H/wt-sucia/sucio.txt"
git -C "$H/repo" worktree lock "$H/wt-bloqueada"
(cd "$H/wt-enuso" && exec sleep 600) & ENUSO=$!
sleep 0.3

echo "Pasada"
before=$(git -C "$H/repo" worktree list | wc -l)
$LIM >/dev/null
check "rama en origin/main, sin cambios, nadie dentro: se quita" "$(existe fusionada)" "no"
check "rama con commits fuera de origin/main: se queda" "$(existe sinfusion)" "si"
check "rama en origin/main con archivo sin commit: se queda (git se niega)" "$(existe sucia)" "si"
check "un proceso tiene su cwd dentro: se queda" "$(existe enuso)" "si"
check "bloqueada: se queda" "$(existe bloqueada)" "si"
check "el clon principal sigue" "$(test -d "$H/repo/.git" && echo si)" "si"
check "clon de otro repositorio: no se toca" "$(git -C "$H/otro" worktree list | wc -l)" "2"
after=$(git -C "$H/repo" worktree list | wc -l)
check "worktrees $before antes, $after después" "$(( before - after ))" "1"
grep -q 'wt-fusionada' "$TMP/wl/limpieza.log" && ok "el log registra el quitado" || no "el log no registra el quitado"
check "el archivo sucio sigue en disco" "$(test -f "$H/wt-sucia/sucio.txt" && echo si)" "si"

echo "Proceso sale: ya se puede quitar"
kill $ENUSO; wait $ENUSO 2>/dev/null; sleep 0.3
$LIM >/dev/null
check "sin proceso dentro: se quita" "$(existe enuso)" "no"
check "la sucia sigue" "$(existe sucia)" "si"

echo "Gracia"
mk joven; cm joven j1; fusiona joven
WORKTREES_LIMPIEZA_GRACIA=24 $LIM >/dev/null
check "recién creado y con gracia de 24 h: se queda" "$(existe joven)" "si"
$LIM >/dev/null
check "gracia 0: se quita" "$(existe joven)" "no"

echo "Directorio borrado a mano"
mk huerfana; rm -rf "$H/wt-huerfana"
$LIM >/dev/null
check "entrada sin directorio: prune la limpia" "$(git -C "$H/repo" worktree list | grep -c huerfana)" "0"

echo "Gancho de SessionStart"
mk g1; cm g1 g11; fusiona g1
rm -f "$TMP/wl/ultima.json"
ev='{"hook_event_name":"SessionStart","session_id":"s1","source":"startup","cwd":"/tmp"}'
t0=$(date +%s%N); out="$(printf '%s' "$ev" | "$HOOKS" run 2>/dev/null)"; rc=$?; ms=$(( ($(date +%s%N) - t0) / 1000000 ))
check "el gancho no agrega contexto" "$out" ""
check "código 0" "$rc" "0"
for i in $(seq 1 50); do [ -f "$TMP/wl/ultima.json" ] && break; sleep 0.1; done
check "el proceso de fondo quitó la rama fusionada" "$(existe g1)" "no"
if [ "$ms" -lt 1000 ]; then ok "gancho bajo 1 s ($ms ms)"; else no "gancho lento: $ms ms"; fi
mk g2; cm g2 g22; fusiona g2
printf '%s' "$ev" | "$HOOKS" run >/dev/null 2>&1; sleep 1
check "segundo arranque dentro del intervalo: no corre" "$(existe g2)" "si"
printf '%s' '{"hook_event_name":"UserPromptSubmit","session_id":"s1","prompt":"x","cwd":"/tmp"}' | "$HOOKS" run >/dev/null 2>&1; sleep 1
check "un prompt no lo dispara" "$(existe g2)" "si"
printf '%s' "$ev" | WORKTREES_LIMPIEZA_INTERVALO=0 "$HOOKS" run >/dev/null 2>&1
for i in $(seq 1 50); do [ "$(existe g2)" = no ] && break; sleep 0.1; done
check "con intervalo 0 vuelve a correr" "$(existe g2)" "no"

echo "Candado y apagado"
mk g3; cm g3 g33; fusiona g3
( exec 9>"$TMP/wl/lock"; flock -n 9 && sleep 2 ) & LK=$!; sleep 0.3
$LIM >/dev/null
check "otra pasada tiene el candado: no corre" "$(existe g3)" "si"
wait $LK
WORKTREES_LIMPIEZA=0 $LIM >/dev/null
check "WORKTREES_LIMPIEZA=0: no corre" "$(existe g3)" "si"
$LIM >/dev/null
check "sin candado ni apagado: corre" "$(existe g3)" "no"

echo "Presupuesto de tiempo"
for n in p1 p2 p3; do mk $n; cm $n $n; fusiona $n; done
WORKTREES_LIMPIEZA_PRESUPUESTO=0 $LIM >/dev/null
check "presupuesto 0: no quita nada" "$(ls -d "$H"/wt-p* 2>/dev/null | wc -l)" "3"
$LIM >/dev/null
check "presupuesto normal: quita las tres" "$(ls -d "$H"/wt-p* 2>/dev/null | wc -l)" "0"

echo "Sabotaje: sin los candados, las mismas pruebas fallan"
mkdir -p "$TMP/sab"
sed -e 's/_git(clone, "worktree", "remove", path)/_git(clone, "worktree", "remove", "--force", path)/' \
    -e 's/elif cwds is None or _inside(path, cwds):/elif False:/' \
    -e 's/elif _git(clone, "merge-base", "--is-ancestor", head, tip)\[0\] != 0:/elif False:/' \
    "$ROOT/lib/worktrees_limpieza.py" > "$TMP/sab/worktrees_limpieza.py"
cmp -s "$ROOT/lib/worktrees_limpieza.py" "$TMP/sab/worktrees_limpieza.py" && no "el sabotaje no cambió el módulo"
mk s1; cm s1 s11; fusiona s1
mk s2; cm s2 s22; fusiona s2; echo x > "$H/wt-s2/sucio"
mk s3; cm s3 s33
(cd "$H/wt-s1" && exec sleep 600) & SB=$!; sleep 0.3
python3 "$TMP/sab/worktrees_limpieza.py" --run >/dev/null
check "sabotaje: con --force quita la sucia" "$(existe s2)" "no"
check "sabotaje: sin la prueba de cwd quita la que tiene un proceso" "$(existe s1)" "no"
check "sabotaje: sin la prueba de ancestro quita la no fusionada" "$(existe s3)" "no"
kill $SB 2>/dev/null

echo; echo "$pass pasaron, $fail fallaron"
[ "$fail" = 0 ]
