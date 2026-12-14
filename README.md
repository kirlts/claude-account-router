# claude-account-router

Use a different Claude Code account per folder, in the VS Code extension, without logging in and out.

Open a folder, click the Claude icon, work. Folders you declare as work use the work account. Everything else uses your personal account. Both sessions stay logged in at the same time.

If the account does not match the folder, Claude does not start. That is the point: an indicator you can trust, because a running panel proves the account is the expected one.

## The problem

The Claude Code CLI supports several accounts through `CLAUDE_CONFIG_DIR`. The VS Code extension has no account picker and no per-workspace setting: it uses whatever account you logged in with last. Switching means logout, login, and remembering which account you are on ([anthropics/claude-code#55621](https://github.com/anthropics/claude-code/issues/55621)).

Workarounds exist for switching by hand. This project routes automatically, by folder, and verifies the result.

## How it works

The extension exposes a setting called `claudeCode.claudeProcessWrapper`: an executable it runs instead of the Claude binary. This project installs a small wrapper there. On every launch the wrapper:

1. Reads the folder the editor opened.
2. Finds the profile that owns it, by path or by git repository, so worktrees route with their repo wherever they live on disk.
3. Reads the email of the account currently logged into that profile.
4. Blocks the launch if the account does not match what the profile declares, in either direction.
5. Sets `CLAUDE_CONFIG_DIR` and execs the real Claude process.

Step 4 is what makes the rest trustworthy. Nothing falls back to another account quietly.

## Install

```bash
git clone https://github.com/kirlts/claude-account-router.git
cd claude-account-router
./install.sh
```

Requires bash, git, python3, and `~/.local/bin` on your PATH.

Then point the editor at the router, in VS Code **user** settings (JSON):

```json
"claudeCode.claudeProcessWrapper": "/home/YOU/.local/bin/claude-account-router"
```

This setting has `machine` scope, so a workspace `.vscode/settings.json` cannot hold it. One global setting plus one config file is why routing is decided by the wrapper rather than by per-project settings.

## Configure

`~/.config/claude-account-router/routes.conf`:

```
profile default ~/.claude
profile work    ~/.claude-work  *@example.com

route ~/code/work-project  work
route ~/code/work-notes    work
```

| Directive | Meaning |
|---|---|
| `profile <name> <config-dir> [email-glob] [color]` | An account. `config-dir` is what Claude Code reads through `CLAUDE_CONFIG_DIR`. The optional glob is the account allowed to live there. The optional hex color is used by `claude-account mark`. Fields are positional, so a color needs a glob before it. |
| `route <path> <profile>` | That path and everything under it uses the profile: every subfolder, at any depth, and paths reached through a symlink. Every git worktree of the same repository routes the same way, wherever it lives. |

One route per repository is enough. Opening `~/code/work-project/src/deep/folder` uses the work account without declaring anything else.

**Order matters: the first matching route wins.** To carve an exception out of a broader route, put the narrower path above it:

```
route ~/code/work-project/scratch  default    # exception, must come first
route ~/code/work-project          work
```

A route on a subfolder routes that subfolder and everything under it, and deliberately does not claim its repository's identity, so the repository's own worktrees keep following the repository's route.

Keep the `default` profile at `~/.claude`. Claude Code runs with the variable unset there, and the router preserves that, because the keychain service name is derived from the config dir and exporting it would strand your existing session.

Folders no route claims use `default`.

## Log in

```bash
claude-account login work        # opens Claude, type /login
claude-account                   # which account is in each profile
```

Or leave the profile empty and open that folder in the editor: the panel asks for a login and the session lands in the right place.

## Verify

```bash
claude-account-check
```

It checks effective state, not the presence of files: it runs the router for every declared route, reads the real account identity of every profile, and reports whether the editor has actually gone through the router. A setup that only looks installed fails here.

```
1. Editor wiring
  PASS router present and executable
  PASS claudeCode.claudeProcessWrapper points at the router (Code)
3. Routing (running the router for real)
  PASS /home/you/code/work-project -> profile 'work'
  PASS /home/you -> profile 'default'
4. Account identity
  PASS profile 'default': me@personal.example
  PASS profile 'work': me@example.com
```

Run it after every extension update. See "Known limits" for why.

## Mark the window

The router decides the account. It cannot color the editor. To see at a glance which account a window is on:

```bash
claude-account mark          # marks the current folder
claude-account mark <dir>    # marks another folder
claude-account unmark        # removes it
```

It colors the title bar with the profile's color and puts the profile name in the window title. It merges into an existing `.vscode/settings.json` instead of overwriting it, refuses to touch a file it cannot parse, and adds `.vscode/` to `.git/info/exclude` so a shared repository stays clean. `unmark` removes only the keys it added. Text colors are derived from the profile color, so a light color gets dark text and a dark one gets light text.

**The marker tracks the account, not a snapshot of the folder.** On every launch the router recomputes an existing marker against the profile it just resolved, and removes it when the folder now resolves to the default profile. So a marker cannot survive a routing change and keep claiming the old account: add a narrower route today and the color follows tomorrow, with no command to remember. Because the router only gets that far after the identity check passed, the profile it resolved and the live account are the same thing.

It only touches files carrying its own signature, a `window.title` starting with `[` plus its color keys. A title bar you customized by hand is never rewritten, and never synced either.

**Markers do not inherit; routing does.** VS Code reads `.vscode/settings.json` from the folder you opened and never from a parent, so opening a subfolder of a marked repository gives you the right account with no color. That is a display gap, not a routing gap: run `claude-account mark` in the subfolders you open often. If a folder is routed but unmarked and you want to be sure, `claude-account` prints the accounts and `claude-account routes` prints where folders go.

**If the marker is committed, it is not a marker: it is repository content.** Git does not consult
`info/exclude` for a file that is already in the index, so adding the ignore rule changes nothing
and two things follow. The marker ships to whoever clones the repository, who inherits your title
bar and your profile name. And it lives or dies by the branch: checking out a branch that does not
carry the file deletes it from disk, silently, and the bar disappears with no error to read.
Re-marking looks like it worked until the next branch switch.

`mark` now detects that case and takes the file out of the index, leaving it on disk. It tells you
to commit that removal, because until you do, the deletion is still one checkout away.
`claude-account-check` reports it as its own failure, separate from a merely un-ignored marker,
and prints the command.

This cost an afternoon on 2026-08-30, in a repository whose marker had been committed since its
first commit. What surfaced it was renaming the project folder — the route stopped matching, and
fixing the route did not bring the bar back, because by then a branch switch had removed the file.

On Linux you may also need `"window.titleBarStyle": "custom"` for the color to apply.

Be precise about what this marker claims. A settings file cannot observe a session, so the color is not a live readout. What makes it trustworthy is the pair of mechanisms behind it: the router refuses to launch on a mismatched account, and it rewrites the marker to the profile it just resolved. So the color is never older than the last launch, and a launch never happens on the wrong account. Between those two, the window you are looking at is showing the account it is using.

The gap that remains: a folder whose routing changed and that you have not opened since. Its marker is still describing the previous profile, and will correct itself the moment Claude starts there. `claude-account` reads the accounts directly if you want to know without opening anything.

## Commands

| Command | What it does |
|---|---|
| `claude-account` | Which account is in each profile |
| `claude-account routes` | Which folders route where |
| `claude-account check` | Full verification |
| `claude-account login <profile>` | Start a session in one profile |
| `claude-account logout <profile>` | End a session, keeping a timestamped backup |
| `claude-account mark [dir]` | Color a folder's title bar for its profile |
| `claude-account unmark [dir]` | Remove that marker |
| `claude-account isolate [--apply]` | Give each profile its own memory and history, and keep each folder's history visible |
| `claude-account-router --init` | Write a starter config |
| `claude-session on-end`, `detach`, `status` | Bind work to the session, or release it from it |

`logout` never deletes without a backup. Credentials move to `~/.config/claude-account-router/backups/`.

## Isolate memory and history

Creating a second profile usually means symlinking the shared pieces of the first, and it is easy to include `projects/` without noticing. That directory holds per-project memory and every session transcript, so sharing it lets each account read the others'.

```bash
claude-account isolate            # shows the plan
claude-account isolate --apply    # performs it
```

Each project directory moves to the profile that owns its folder. Ownership comes from the working directory recorded inside the session files, not from decoding the directory name, which is ambiguous because slashes and literal dashes both become dashes. History left behind by deleted agent worktrees is matched by the encoded origin folder inside its own name, since neither path nor git can resolve a folder that no longer exists.

Three rules it follows, each learned the hard way:

- **Nothing is deleted or overwritten.** If both profiles hold the same session, an identical copy is removed and a differing one goes to quarantine under `~/.config/claude-account-router/orphaned/`.
- **Unknown ownership means untouched.** A directory whose owner cannot be established stays where it is. Defaulting it would move history out of a restricted account into the least restricted one.
- **It unshares before planning.** While a profile's `projects/` is still a symlink, source and destination are the same directory and every project looks correctly placed, so nothing would ever be planned.

It also keeps each folder's history visible in the editor, which isolation alone breaks. The editor process never sees `CLAUDE_CONFIG_DIR`: it lists a folder's past sessions from `~/.claude/projects` whatever account that folder routes to. So a symlink named for the folder lives there, pointing at the profile that owns it. History then belongs to the folder it was produced in, which is what the panel means by "this folder's sessions", while the transcripts stay in the account that produced them. The router keeps that link current on every launch, so a folder opened for the first time is covered too, and it is removed when a folder returns to the default profile.

A project whose folder no longer exists gets no link. Its history still belongs to its account; no editor window can ask for it by folder.

Note the boundary: this isolates data at rest, and the name that makes history reachable sits in the default profile. MCP servers, skills and instructions are shared or separated by how you build each config dir.

## Hooks follow the work, not the folder

Claude Code runs a project's `.claude/settings.json` hooks only in a session opened in that project. A session opened anywhere else, for example a relief session on another account taking over when the first one ran out of quota, can edit files of a repository whose guards never run. Remembering to run them by hand is exactly what hooks exist to avoid.

```bash
claude-account-hooks install    # registers it in every profile's settings.json
claude-account-hooks check      # exit 0 if every profile has it
```

Once registered, it runs as a hook of its own on every event and applies the hooks of the repositories the session is working on:

- A tool call that touches a declared repository (a file path inside it, the call's working directory, or a `cd` or `git -C` into it) runs that repository's hooks for that call. A block passes through unchanged.
- A session that wrote into a repository, or ran a command from inside it, is marked as working there. From then on, prompts, session start, stop and every tool call also run that repository's hooks, so reminders and guards behave as if the session had been opened there. Reading a file does not mark a session. Neither does a Bash line that only reads, whatever it `cd`s into: `cd <repo> && cat`, `grep`, `git show`, `git log`, `git status`, pipes, loops and `$(...)` made of read-only commands. Every command on the line has to be on the read-only list (`cat`, `ls`, `grep`, `head`, `sed` without `-i`, `find` without `-exec` or `-delete`, `git` read-only subcommands, and similar), with no write redirection and no heredoc; a command not on the list counts as writing. A `cd` inside a heredoc body is text, not a `cd`. A `git -C <repo>` that writes (`commit`, `checkout`) marks too.
- The repository the session was opened in is skipped, since Claude Code already runs its hooks.

Only repositories claimed by a `route` in `routes.conf` are trusted. Looking at a repository you never declared never executes its hooks. `install --replace <command>` removes an older hook entry in the same pass. It keeps a backup of each settings file it changes and does nothing when everything is already registered.

## What a session starts dies with it

The router launches Claude as the main process of a transient systemd user unit, `claude-session-<pid>-<time>.service`. A process that leaves its parent with `setsid`, `nohup` or a double fork loses its parent but not its cgroup, so when the Claude process ends, for any reason, systemd stops everything the session started. Nothing watches for it and nothing has to be kept running. Measured with a real session that left a detached `sleep` behind through its Bash tool: alive after a direct launch, gone after a launch in a unit.

Two things need more than the cgroup, and `claude-session` covers them:

| Command | What it does |
|---|---|
| `claude-session on-end <name> -- <command>` | Runs the command once, when the session ends, however it ends. For what a daemon holds on the session's behalf: containers, compose stacks |
| `claude-session detach <name> --max <duration> -- <command>` | Runs the command in a unit of its own, so it outlives the session. `--max` is required |
| `claude-session status` | The session unit, what is registered for its end, what is detached |

`on-end` holds no process: it is a unit that stays active after `true` and is bound to the session unit, and stopping it is what runs the command. The command runs after the session's processes are gone, so a cleanup that checks whether its owner is alive finds it dead. Inside a session, `CAR_SESSION_UNIT` names the session unit.

The account check runs before any of this, so a launch in a unit and a direct launch use the same verified account. The router launches directly, and logs why, when stdin is a terminal, when there is no systemd user manager, when the unit does not start, when `CLAUDE_ROUTER_NO_UNIT=1` is set, or when `~/.config/claude-account-router/no-unit` exists. That file is the switch to turn the units off without editing anything else:

```bash
touch ~/.config/claude-account-router/no-unit
```

## Commands that could end the session are refused

`claude-account-hooks run` refuses, before the tool runs, a Bash command or a file that can end the whole desktop session: a signal to `$PPID` (inside a session unit that is the systemd user manager), to the user manager, to pid 1, to `-1`, to the desktop or the editor by pid or by pattern, `systemctl --user exit`, `loginctl terminate-user`, power off and reboot. The verdict comes from the command text and the live process table, so a script that does it internally is not covered by this layer, which is why there is a second one below.

**A pid computed at run time.** On 2026-10-24 23:49:28 a subagent ran `pp=$(ps -o ppid= -p 2241050 | tr -d ' '); <signal> $pp; ...`. Process 2241050 was an orphaned `timeout`, adopted by the user manager (pid 1620), so `$pp` was 1620. The journal shows `systemd[1620]: Activating special unit exit.target` right after the auditd record (key `hpomen_senal`), and KDE, VS Code and every Claude session closed. Two layers now stop it:

1. Static: a command that derives the parent of another process (`ps -o ppid`, `/proc/<pid>/stat` or `status`, the `PPid` field, `ps -ef | awk '{print $3}'`, `pstree -s`) and passes something computed (`$var`, `$(...)`, `xargs`) to `kill`, `pkill`, `killall` or `skill` is refused. A literal pid stays allowed.
2. Runtime, which holds whatever the text looked like: `lib/kill_guard.py` resolves the real pids when the signal is about to be sent and refuses pid 1, the systemd user manager, every ancestor of the calling shell, the desktop processes, a process group that holds any of them, `-1`, and anything it cannot read (it fails closed). It runs from a `kill` shell function that `install.sh` loads from `~/.bashrc` (Claude Code builds its shell snapshot from the user's shell, so every Bash tool call gets it) and from shims for `kill`, `pkill` and `killall` in `~/.local/bin`, which also cover `command pkill` and `/usr/bin/kill` by PATH. A process the command started itself is still signalled.

`./tests/test-kill-guard.sh` checks it with stand-in processes and a stand-in manager (`CAR_GUARD_MANAGER_PID`), never with a signal to a real desktop process, and includes a sabotage case: with the guard off, the same scenario kills the stand-in.

## Quota watch

`claude-quota-watch` runs from a systemd user timer every 5 minutes (`~/.config/systemd/user/claude-quota-watch.timer`, copies in `examples/`). It writes `~/.cache/okos/cuotas/estado.json` atomically, with the percentage of each resource and the time of the reading.

| Resource | What is measured | Limit |
|---|---|---|
| `resend_mes` | Sends since the first of the month (UTC), counted from `GET /emails` with `~/.claude/resend-ro-token`, paginated. Pro plan; each 1,000 over the limit costs money | 50,000 |
| `resend_ritmo` | Peak sends per second over the last 5 minutes; alert when two consecutive seconds exceed 7 (API limit 10 per second). The hook only informs, never refuses | 7/s |
| `supabase_prod_conexiones`, `supabase_dev_conexiones` | Client connections in `pg_stat_activity` over `max_connections`, through the management API (`~/.claude/watchdog-supabase-token`) | `max_connections` of each database (90 and 60) |

Also recorded, with no percentage: Resend sends of the day (Pro has no daily cap), API requests in the last 24 hours, database size in bytes and service health. The Pro plan sets no cap on requests, and the token cannot read disk or CPU (403 on `config/disk/util`, 404 on `infra-monitoring`).

**Thresholds 50, 80 and 95 %.** Each is notified once per window when crossed upward: a desktop notice (`notify-send`) and, only while Resend is under 80 %, a mail to the address in `~/.config/okos/cuotas-correo.txt` (one line; without the file no mail goes out). Supabase connections mail only from 80 %; their 50 % crossing is a desktop notice only (`MAIL_MIN_LEVEL` in `lib/quota.py`). The day and the month are their own windows. Connections have no window: they re-arm after falling 5 points under the notified threshold. The mail goes out at most once per (resource, threshold) per calendar day in Santiago de Chile (`America/Santiago`): `avisos.json` keeps `correo`, a map of threshold to the day of the last mail sent, so a metric that oscillates around 50 % does not mail again the same day; a higher threshold has its own mail, and a new day starts over. An `avisos.json` without `correo` counts as no mail sent. The mail subject names the resource (`Cuota de servicio al 50 %: Supabase producción, conexiones`). The desktop notice and the session hook are unchanged. A reading that fails leaves the previous state in place and records the error.

**Sessions.** Every prompt carries a line with the resources at or over 50 %, from the same hook that injects the measured durations. From 80 %, `claude-account-hooks run` refuses, before running, the Bash commands that match `~/.config/claude-account-router/cuotas-correo-patrones.txt` (one regular expression per line; defaults in `lib/quota.py`) unless the command only reads (`cat`, `grep`, `ls`...). The message names the resource and the threshold. The state carries `captura_pruebas: true` for the capture mode of test spaces.

**Fails open.** No state, a state older than 20 minutes, an unreadable file or any error in the hook means nothing is refused.

**Provider send lock.** `claude-account-hooks run` refuses, whatever the quota, a Bash command that POSTs to `api.resend.com/emails` or `/emails/batch`: curl with a body or `-X POST`, python or node calls, and a script file the command runs. A GET stays allowed. Inbound email is tested with `scripts/simulate-inbound-email.mjs` of the platform repository, which never names the provider's API. The one exception is the end-to-end test: `RESEND_E2E_SEND=1` in front of the command, honored once per session (`~/.cache/okos/resend-e2e/<session>`). `RESEND_POST_GUARD=0` in the hook's environment switches the lock off. Covered by the "Candado de POST a Resend" section of `./tests/test-quota.sh`.

**Credentials and real AI calls lock.** `lib/credentials_guard.py`, run by `claude-account-hooks run` on every PreToolUse. Two rules, each judged from the command text (quotes and backslashes folded away) and from the text of the scripts the command runs (an interpreter's file argument, a sourced file or a path used as the command; a file given to `cat` or `grep` is data and is not read):

- **Personal credentials, no exception.** Refused: `~/.supabase`, `~/.config/gh`, the held-recipients list, `~/.ssh` and key names (`id_rsa`, `id_ed25519`...), browser profiles (`~/.config/google-chrome`, `chromium`, `BraveSoftware`, `~/.mozilla`, snap and flatpak copies; `Login Data`, `cookies.sqlite`, `logins.json`, `key4.db`), `gh auth token` and `gh auth status --show-token`, and a glob that reaches those directories. The Read, Grep, Glob and LS tools are judged by their path. The tokens in `~/.claude/` (`watchdog-supabase-token`, `vercel-project-token`, `openai-okos-token`...) stay allowed, and so do `api.supabase.com`, `git` and the hostnames `*.supabase.co`.
- **Real AI calls.** Refused: a command or script that names `api.openai.com`, `api.anthropic.com`, `/functions/v1/model-provider-bridge` or `supabase functions invoke model-provider-bridge`, unless the segment only searches or prints (`grep`, `rg`, `cat`, `echo`, `git`...). The marker `AI_REAL_CALL=1` in front of the command allows one call per session (`~/.cache/okos/ai-real-call/<session>`, `AI_CALL_GUARD_DIR` moves it); the second marked command is refused. The marker never lifts the credentials rule.

`CREDENTIALS_GUARD=0` and `AI_CALL_GUARD=0` in the hook's environment switch each rule off. Covered by `./tests/test-credentials-guard.sh`, which includes a sabotage case (with the patterns removed, the same commands pass). Limits: a command that builds the path from pieces at run time (`$(echo ...)`) or a script that a script runs is not seen.

**Unattended gate (off by default).** `lib/unattended_guard.py`, run by `claude-account-hooks run`. While the person is in the conversation nothing acts. The gate arms itself when the session's last compaction happened with no message of the person since the compaction before it, and he has not written since: the session worked a whole context window alone and has just forgotten it. The transcript says so (`origin.kind == "human"` rows against `isCompactSummary` rows); there is no counter. While armed, PreToolUse refuses the Agent tool until the session records a run of its end-to-end test with `claude-e2e -- <command>`, and the first recorded run must have failed. The session writes the test and goes on without waiting for anyone; a message of the person disarms the gate. After every compaction the recorded command and its last result return to the context. Origin: 2026-12-13, a session built for nine hours on a plan that had lost two steps of the route the person had dictated; replayed against that night's transcript the gate arms at 05:33 and refuses the launches of 06:35, 07:05 and 08:54. **The switch is the file `~/.config/claude-account-router/unattended-gate`**: one session id per line, or `*` for every session; without it the gate refuses nothing. Covered by `./tests/test-unattended-guard.sh`.

**Relaunch notice.** `lib/relaunch_guard.py`, on PostToolUse of a Bash call with `run_in_background`. When the exact command was already launched twice or more in the session and none of those launches came back as completed with exit code 0 (read from the task notifications in the transcript), the session gets one paragraph telling it to split what the command walks into independent stretches and run them at once. It blocks nothing. Origin: 2026-12-13, a full rehearsal launched five times, one failure per run; replayed on that transcript the notice appears at the third launch (18:39). Same switch file as the unattended gate. Covered by `./tests/test-relaunch-guard.sh`.

**Main lock (off by default).** `lib/main_guard.py`, run by `claude-account-hooks run` on every PreToolUse. It refuses, before running, a Bash command that pushes to `main` of conversio-connect (`git push origin main`, `HEAD:main`, `refs/heads/main`, `+main`, `--force`, `:main`, `--delete main`, `--all`, `--mirror`, or a bare `git push` from the `main` branch) or runs `git commit` while the current branch of a conversio-connect clone or worktree is `main`, or merges a PR by hand (`gh pr merge`, `gh api` or `curl` to `pulls/N/merge`, `/merges` or `git/refs/heads/main` with a writing method, GraphQL `mergePullRequest`). Plan: DESPLIEGUE-ESPECIFICACION.md, decision 25, lock 1. It only counts conversio-connect: the repository of `-R`, of the URL or path, or of the remotes of the directory where the command runs (cwd, `cd`, `git -C`); another repository's main is untouched, and an unresolvable directory is refused. The command is split into segments with quotes and heredocs respected (`git commit -m "gh pr merge"` and `grep 'git push origin main'` pass), and `bash -c`, `eval`, `$(...)` and the scripts the command runs are read too. A path built from variables at run time is not seen. **The switch is the file `~/.config/claude-account-router/main-lock`: without it the guard refuses nothing**, because the current publishing tooling still merges this way. Turn on: `touch ~/.config/claude-account-router/main-lock`; off: `rm ~/.config/claude-account-router/main-lock`. Covered by `./tests/test-main-guard.sh`, which includes the off state and a sabotage run (hook wiring removed, the same commands pass).

**Switch off.** `touch ~/.config/claude-account-router/no-cuotas` stops the watch and the hook. `rm` the file to resume. `systemctl --user disable --now claude-quota-watch.timer` removes the timer.

**Simulate.** `CUOTAS_SIMULADO=<json>` replaces the measurement; the file maps a resource to a percentage or to `{"usado": 85, "limite": 100}`. In simulation notices go to `notificaciones-simuladas.log` in the state directory, unless `CUOTAS_NOTIFY_CMD` or `CUOTAS_MAIL_CMD` inject a fake destination (called with the title and the text appended). `CUOTAS_DIR` moves the state directory. `./tests/test-quota.sh` covers 50, 80, 95, descent, false positives and the fail-open cases without a real measurement or send.

## Production alerts in every session

The production alerts are open issues with a label in a GitHub repository, declared in `~/.config/claude-account-router/alertas.conf`:

```
repo OWNER/NAME
label alerta
```

`lib/alertas.py`, run by `claude-account-hooks run`, puts them in the context of every session of every profile, whatever folder it was opened in. Without the file nothing is shown. On 2026-12-10 an alert stayed open 3 h without any session reading it.

| Event | What the session gets |
|---|---|
| `SessionStart`, any source (startup, resume, clear, compact) | The count and, for up to 10 issues, number, title and age, plus the `gh issue list` command that lists them. Nothing when none are open |
| `UserPromptSubmit` | Only issues this session has not seen. A session with no state of its own (started before the hook existed) gets the full list on its first prompt |

`gh` is called at most once every 2 minutes for the whole machine (`~/.cache/claude-account-router/alertas/cache.json`), with a 3 s limit. What each session saw is in `sesiones/<session_id>.json` next to it, removed after 14 days. No `gh`, no network, a timeout or any error adds nothing and writes one line to `alertas.log`. A failure is cached too, so an offline machine does not wait 3 s on every prompt. The session is never blocked.

Nothing to install beyond the hook registration of `claude-account-hooks install`. `python3 lib/alertas.py` prints what a new session would get. `ALERTAS=0` in the hook's environment or `touch ~/.config/claude-account-router/no-alertas` switches it off. Covered by `./tests/test-alertas.sh` with a fake `gh`.

## PR watch

`lib/pr_watch.py`, run by `claude-account-hooks run`, tells a session what the release controller of the platform repository decided about the PRs it opened. The controller merges a PR that is open and not a draft, or sets it aside with a PR comment that starts with `Merge queue: set aside at <sha>.`; nothing else tells the session.

| Event | What the hook does |
|---|---|
| `PostToolUse` of Bash | Tracks the PR when the command or its output shows `gh pr create` (with the `/pull/<n>` URL), `gh pr ready <n>` or `gh pr edit <n>`; then reads, at most once per 20 s |
| `UserPromptSubmit`, `SessionStart` | Reads every tracked PR |

| Read | Source |
|---|---|
| State, merged, `merged_at`, draft, head sha, title | `gh api -i repos/R/pulls/N` with `If-None-Match` |
| Set-aside comment for the current head | `gh api -i repos/R/issues/N/comments` with `If-None-Match`; a comment for an older sha is ignored |

A 304 costs nothing against the API limit. With nothing tracked there is no `gh` call. Each change is told once as context, in Spanish: set aside at a head sha (with the reason text and the order to read the detail first), merged (with the hour), closed without merging. A merged or closed PR is dropped after it is told. State: `~/.cache/claude-tmp/pr-watch/sesiones/<session_id>.json`, log in `pr-watch.log`. No `gh`, no network, a timeout or any error adds nothing.

`claude-pr-wait <n> [<n>...] [--repo owner/repo]` (default `alanberstein1/conversio-connect`) blocks until one PR is merged, closed or set aside at its current head, prints the same line and exits 0 (merged) or 1 (set aside, closed). Run it as a background command so the session is re-invoked when the queue decides. It polls every 20 s, the controller's own tick (`POLL_S = 20` in `release-controller/relctl/controller.py`).

`PR_WATCH=0` or `touch ~/.config/claude-account-router/no-pr-watch` switches the hook off. Covered by `./tests/test-pr-watch.sh` with a fake `gh`.

## Worktrees already in main

`lib/worktrees_limpieza.py`, started by `claude-account-hooks run` on `SessionStart`, removes the linked worktrees of the clones of the repository named in `~/.config/claude-account-router/worktrees-limpieza.conf` (`repo OWNER/NAME`, optional `raiz <dir>` and `gracia_horas N`) whose branch tip is an ancestor of the clone's local `origin/main`. On 2026-12-12 one clone held 631.

It uses `git worktree remove` without `--force`, so git refuses a worktree with uncommitted or untracked files. It also skips the main worktree, detached and locked worktrees, worktrees younger than the grace period (24 h) and any worktree with a process whose working directory is inside it (`/proc/*/cwd`). Afterwards it runs `git worktree prune`. It fetches nothing.

The hook returns at once and adds no context: the pass runs in a detached process under a lock, at most once per hour, with a 120 s budget; what it removes goes to `~/.cache/claude-account-router/worktrees/limpieza.log`. Clones are looked up under `$HOME` to depth 2 by origin URL. `python3 lib/worktrees_limpieza.py --run` runs a pass by hand. `WORKTREES_LIMPIEZA=0` or `touch ~/.config/claude-account-router/no-worktrees-limpieza` switches it off. Covered by `./tests/test-worktrees-limpieza.sh`, including a sabotage case.

## A project's start-up context, by mention

A session can open in any folder of any profile, and per-folder memory does not follow it. `lib/okos_arranque.py` loads one knowledge-base entry into a session from the first prompt that names the project, and again after every compaction, whatever the folder or account. Declared in `~/.config/claude-account-router/okos-arranque.conf`:

```
repo OWNER/NAME
base kb-okos/knowledge-base
entrada kb-okos/knowledge-base/comprobado/<entry>.md
tema <entry title>
activa okos|ocos
```

| Event | What the session gets |
|---|---|
| `UserPromptSubmit`, first prompt matching `activa` (whole words, any case) | The entry, without front matter, metadata bullets or link brackets, under one line with the time of the last commit under `base`. The session is marked |
| `UserPromptSubmit`, later prompts | Nothing: the block is already in the transcript |
| `SessionStart` of a marked session (compact, clear, resume) | The block again |

Two `gh api` calls in parallel, 3 s at most, at most once every 10 minutes for the whole machine (`~/.cache/claude-account-router/okos-arranque/cache.json`). The block is capped at 4,000 characters, since Claude Code moves hook context over 10,000 to a file and the other hooks add theirs. On failure the last good copy is used and the block says how old it is; with no copy, a pointer to the entry. Marks are in `sesiones/<session_id>`, removed after 14 days. Without the configuration file nothing happens. `python3 lib/okos_arranque.py` prints the block. `OKOS_ARRANQUE=0` or `touch ~/.config/claude-account-router/no-okos-arranque` switches it off. Covered by `./tests/test-okos-arranque.sh` with a fake `gh`.


### Open alerts in a session that named OKOS

`lib/okos_alertas.py` serves only sessions marked by the start-up context above (same detection). On `UserPromptSubmit` and `PostToolUse` it reads `GET /repos/<repo>/issues?labels=alerta&state=open` through `gh api -i` with `If-None-Match`; a 304 answer costs nothing against the API limit. The same read runs for `labels=aviso` (forgotten work: open PRs without movement, branches without PR, failed nightly tests), at the same time in a second request (`labels=a,b` is AND, and the search API has its own 30 per minute limit), which adds about 0.1 to 0.2 s per turn measured against the real API. The ETag and body of each label are cached in `~/.cache/claude-tmp/okos-alertas/cache-<label>.json`, what each session has seen in `sesiones/<session_id>.json` (removed after 14 days). Each new alert is shown in full (number, title, since when, the command after `Diagnostic` in the issue body); alerts already shown and still open go in one line with their numbers, only when the set of open alerts changed since the last injection to that session. The open `aviso` issues go in one more line with their numbers, apart from the alerts (an alert is urgent, an aviso is not), under the same rule: injected when the set changed (state in `sesiones/<session_id>.avisos.json`), silent while identical. Each aviso belongs to one session: the first session that sees an aviso nobody holds posts a comment `<!-- okos-aviso-taken session=ID host=HOST -->` on the issue, the first marker of a live session wins, and the other sessions (on this or another machine) no longer get it. The comments are read once per aviso per machine (`owners/N.json`), never on every tool call. The owner is dead when its session file is gone or untouched for 24 h (each hook call touches it); for a marker from another host, 24 h after its comment. A dead owner leaves the aviso takeable. No open alerts or avisos, no failed read, nothing is added. `repo` comes from `okos-arranque.conf`. `OKOS_ALERTAS=0` or `touch ~/.config/claude-account-router/no-okos-alertas` switches it off. Covered by `./tests/test-okos-alertas.sh` with a fake `gh`.

## Known limits

**A session unit covers launches through the router only.** `claude` typed in a terminal does not go through `claudeProcessWrapper`, and a terminal launch through the router runs directly, because a service cannot own the terminal.

**Killing the router with SIGKILL leaves the session running** for as long as the editor keeps its pipes open. SIGTERM, SIGINT and SIGHUP stop the unit. `systemd-run` forwards none of them on its own, so the router turns them into a stop.

**`on-end` does not run on a power cut.** Transient units do not survive a reboot. What a daemon still holds afterwards has to be reconciled by whoever asks for it next.

**The wrapper is honored by the process, not by the editor.** The router affects the Claude process the extension launches. The editor process itself runs outside it, which has two consequences. `Claude Code: Logout` from the panel can act on the default config dir rather than the profile you are in, so use `claude-account logout <profile>`, which names the directory explicitly. And the panel reads every folder's past sessions from the default config dir, which is why isolated history needs the link described above.

**An extension update could stop honoring `claudeProcessWrapper`.** Then routing dies while a window marker stays on, which is the failure mode worth fearing. The router logs every launch with `origin=extension`, and `claude-account-check` reports when that evidence is missing or stale. That converts a silent failure into an observable one, and is the reason to run the check after updates.

**Verification depends on a readable account email.** The router reads `oauthAccount.emailAddress` from the config dir's identity file. If a future version stores identity elsewhere, the check cannot confirm the account, and the router blocks instead of guessing.

**Renaming a routed folder breaks its route, and the symptom is a grey bar.** Routes match by path,
so a renamed project stops matching and falls through to the default profile: no colour, and the
wrong account. `claude-account routes` shows a route pointing at a path that no longer exists.
Editing the route in `routes.conf` is half the fix; the other half is `claude-account mark` on the
new path, because the marker lives inside the folder that changed name.

**Tested on Linux with the VS Code extension.** The mechanism is a documented extension setting plus an environment variable, so other editors that bundle the extension should work. macOS keychain storage is not covered by the tests.

## Tests

```bash
./tests/test-routing.sh
./tests/test-foreign-hooks.sh
./tests/test-session-unit.sh
./tests/test-desktop-guard.sh
./tests/test-kill-guard.sh
./tests/test-quota.sh
./tests/test-credentials-guard.sh
./tests/test-alertas.sh
./tests/test-okos-arranque.sh
./tests/test-worktrees-limpieza.sh
./tests/test-pr-watch.sh
```

`test-session-unit.sh` needs a systemd user manager and reports itself skipped without one. It kills a stand-in session with SIGKILL and counts what is left, including a process that ignores SIGTERM.

Forty end to end cases against a throwaway `HOME`: routing by path, by subfolder, by deeply nested subfolder, through a symlink, by worktree outside the repo tree, fallback to default, the marker commands including that they preserve pre-existing settings, the isolation of memory and history, the links that keep it visible by folder, and five fail closed paths (wrong account for a profile, an account leaking into the default profile, unreadable identity, missing config dir, missing config file). One case asserts that a profile with no session still starts, since otherwise the first login would be impossible.

## Documentation

`docs/` holds the project axis: [MASTER-SPEC](docs/MASTER-SPEC.md) for architecture and constraints, [TODO](docs/TODO.md), [MEMORY](docs/MEMORY.md) for transferable lessons, [USER-DECISIONS](docs/USER-DECISIONS.md) for the reasoning behind the design, [CHANGELOG](docs/CHANGELOG.md), and [REPOMAP](docs/REPOMAP.md).

## License

MIT. See [LICENSE](LICENSE).

**Efficiency question.** A session that is waiting is asked «¿Estás trabajando de la forma más eficiente? Justifícalo», with three
concrete questions: what does not depend on what it waits for, what is queued one by one and can go together, and which step can
be tested now with a hand-made output of the previous one. It is asked when a result or another session wakes the session and its
previous turn launched nothing new, once per stretch of waiting (a message from Martín, a compaction or a new launch opens a new
stretch), and after every compaction. It reads the transcript, judges no text and blocks nothing. Martín asked for it on
2026-12-13. Switch: `~/.config/claude-account-router/efficiency-question` (session ids, or `*`; on for every session since that
day; remove the file to turn it off). Code in `lib/efficiency_guard.py`, tests in `tests/test-efficiency-question.sh`.

## Focus mode

`claude-focus` and `lib/focus_guard.py`. A session turns a plan into executable checks, each tied to a sentence of the person and a section of the plan; he approves the list once and the session works until all are green. State: `~/.local/state/focus/<session id>/state.json` with `INFORME.md` next to it.

| Event | What the hook does |
|---|---|
| `UserPromptSubmit`, `SessionStart` | Adds the rows not yet green, the open questions, and a notice when the list differs from the approved one |
| `Stop` | Refuses the end of the turn while an approved focus has a red row with no declared wait or limit and the turn launched nothing in the background |

`claude-focus` with no arguments prints the latest report. The method is in the skill `focus` (`~/.claude/skills/focus`). Covered by `./tests/test-focus.sh`.
