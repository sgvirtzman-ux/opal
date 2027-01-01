# Install the software factory

You are a coding agent installing this factory into the user's project. Copy
what's generic, adapt what's repo-specific, verify it, and report. Work in the
project's root. Don't clone this repository.

The source is the folder the user pointed you at. On GitHub, read files from
`https://raw.githubusercontent.com/sgvirtzman-ux/opal/main/<path>`;
the files step 1 copies come from one resolved commit instead.

First, check that the folder is the project's own, not a linked worktree (a
second checkout, such as T3 Code or another tool makes for a new thread):

```bash
git rev-parse --path-format=absolute --git-dir --git-common-dir
```

Two different paths mean a linked worktree. Stop before you copy anything, and
ask the user to start again in the project's root folder: an install in a
worktree is lost when the worktree is removed, and the factory's jobs with it.
Go on there only if the user says it is their permanent folder for the project.
This holds for an update too. An error means the folder isn't a git repo: go on.

Then look at what is there. If the factory is already installed
there (`.claude/skills/factory/SKILL.md` or `factory/bin/job` exists), this is
an update: skip the steps below and follow **Updating an install** at the end.

If it's a git repo, the factory builds
that repo: follow the steps as written. If it isn't, and it holds several git
clones side by side, it's a **workspace**: one factory builds in all of those
repos, picking the repo per job. Confirm with the user, then follow the same
steps with the changes in **Workspace install** at the end.

## 0. Choose the tracker, the code host, what Git keeps and where agents run, and check the project

Ask the user where the factory's issues live:

- **GitHub Issues** (the default): the repo's own issues.
- **Jira Cloud**: a Jira project. Ask for the site URL
  (`https://<name>.atlassian.net`), the project key, the issue type for issues
  the factory files (default `Task`), and three statuses from the team's
  workflow: where a ticket waits when it's ready for work (for example
  `Sprint Ready`), what the team moves it to when work starts (`In Progress`),
  and what it moves to when the work is done (`QA Ready`). Jira Data Center
  isn't supported.
- **Linear**: a Linear team. Ask for the team key (the `ENG` in `ENG-12`)
  and states from the team's workflow: where an issue waits when it's ready
  for work (for example `Todo`), what the team moves it to when work starts
  (`In Progress`), what it moves to when the work is done (`In Review`), and,
  if QA sends failed work back, the state they move it to (`Reopened`).
  Linear moves an issue to any state directly, so there's no path to walk.

Then ask how finished work should reach the default branch:

- **GitHub pull requests** (`github`, the default when `origin` is on GitHub):
  the factory opens a draft PR per job and merges it when the approver
  approves.
- **Plain git** (`git`, for Azure DevOps, GitLab, Bitbucket or any other host,
  or a GitHub repo where the team merges every PR itself): the factory pushes
  each finished branch and hands it to the team, who open the PR and merge it
  with their usual reviews and branch policies. Ask which merge type the team
  usually uses: a merge commit or a rebase merge is detected automatically,
  and a squash merge needs `factory/bin/job merged <id>`. Optionally ask for
  the host's "create pull request" URL, to put a one-click link on each
  hand-off (see `pr_url` below).

Then ask whether the factory's files should be committed to the project:

- **Local** (the default): they stay on this machine, and Git ignores them
  without a change to the project's `.gitignore`. Everyone who runs the factory
  installs and updates their own copy. `git clean -fdx` deletes a local install.
- **Committed**: they are part of the project, so everyone with the repo has the
  same factory and settings.

Ask this in every install, and take an unclear answer as local. In a local
install never stage, commit or push a file of the factory. If the factory's
files are on `origin/<base_branch>` already
(`git ls-tree -r --name-only origin/<base_branch> -- factory .claude .agents`
lists them), the team commits its factory: tell the user, and don't make a local
install over it, since Git overwrites ignored files when it checks out tracked
ones.

Then ask where the factory's agents should run, unless the user's request
already says:

- **Claude Code** (the default): `/factory run` runs every step on Claude Code's
  own agents. Nothing more to set up.
- **T3 Code**: the `factory-t3` skill, in a T3 Code thread, runs each step as a
  child task on the provider and model the user chooses for it, Claude or not.
  `/factory run` still works. After step 3 and before step 4, follow
  **Running agents through T3 Code** below.

Take an unclear answer as Claude Code. T3 Code can be set up later, too.

Stop and tell the user if any of these fail:

- It's a git repo with an `origin` the user can push to
  (`git push --dry-run origin HEAD` succeeds, or the user confirms they push
  to it).
- Its default branch exists on `origin` (`git ls-remote --heads origin <branch>`).
- With GitHub PRs or GitHub Issues: `gh auth status` shows a user who can push
  to the repo and manage its labels. In git mode with Jira or Linear, `gh`
  isn't needed.
- `claude --version` is 2.1.257 or later (the intake agent runs on Fable).
  If `cc-config.json` sets an `effort` for any target, it must be 2.1.329 or
  later: older versions can ignore the effort a named agent is spawned with.
- Python 3.10 or later is on PATH as `python3`, `python` or `py` (Windows
  usually has only the last two). The scripts use only the standard library
  and find whichever works themselves, so don't add a `python3` alias or shim.
- On Windows: Claude Code runs commands in Git Bash, and so does the factory.
  The gate finds Git Bash itself (from `CLAUDE_CODE_GIT_BASH_PATH`, Git's
  install folder, or PATH), never `C:\Windows\System32\bash.exe`, which is
  WSL's and runs checks in a Linux VM without the machine's tools. If
  `factory/bin/job check-tracker` says it can't find Git Bash, or that checks
  would run in WSL, set `"bash"` in `factory/config.json` to the full path of
  Git's `bash.exe` (usually `C:/Program Files/Git/bin/bash.exe`).
  `git config --global core.longpaths` should print `true`. Worktrees nest
  deep (`.worktrees/<job-id>/...`, or `.worktrees/<repo>/<job-number>/...` in
  a workspace), and Windows' 260-character path limit otherwise makes
  `git worktree add` fail with "Filename too long". If it isn't set, ask the
  user before setting it.
  That only covers git. Build tools (MSBuild, npm, ...) need Windows' own
  long-path support: `reg query HKLM\SYSTEM\CurrentControlSet\Control\FileSystem /v LongPathsEnabled`
  should print `0x1`. If it prints `0x0`, tell the user: a deep build output
  path can then fail the checks with a misleading "could not find file"
  error. Turning it on needs an administrator (on a managed machine, their IT
  team, often through the "Enable Win32 long paths" group policy) and
  sometimes a reboot. Don't change it yourself.
- None of the files in step 1 already exist. If one does, show the user the
  clash and ask before overwriting.
- For Jira: `JIRA_EMAIL` and `JIRA_API_TOKEN` are set in the environment
  Claude Code runs in (see **Jira credentials** in step 2). Never ask the user
  to paste the token into the chat.
- For Linear: `LINEAR_API_KEY` is set in the environment Claude Code runs in
  (see **Linear credentials** in step 2). Never ask the user to paste the key
  into the chat.

Warn the user, but carry on, if this one fails:

- `agent-browser --version` works. The builder and the UX and UI reviewers use
  the `agent-browser` CLI to look at pages. Without it they can't verify
  anything visual, so a project with a UI needs it installed before its first
  `ui` job. A project with no pages can skip it.

Ask the user whether agents will need to read SQL Server databases (to check
data a ticket is about, or to write scripts against the real schema). If so,
offer `safe-sqlcmd`, a read-only query helper that keeps credentials out of
the transcript (see **safe-sqlcmd** in step 2), and warn, but carry on, if
either of these fails:

- `sqlcmd -?` works (the Microsoft ODBC or Go `sqlcmd`).
- `powershell -NoProfile -Command '$PSVersionTable.PSVersion'` works (or
  `pwsh` instead, for PowerShell 7). Use whichever works in step 2.

## 1. Copy

**Local install: tell Git to ignore the files first**, before you copy any.
Append these lines, whichever aren't there yet, to the file that
`git rev-parse --git-path info/exclude` names. It works like `.gitignore`, for
this clone and all its worktrees, and is never committed:

```gitignore
/factory/
/.worktrees/
/.claude/skills/factory/
/.claude/skills/factory-t3/
/.agents/skills/factory-t3/
/.claude/agents/intake.md
/.claude/agents/spec-writer.md
/.claude/agents/builder.md
/.claude/agents/reviewer-code.md
/.claude/agents/reviewer-security.md
/.claude/agents/reviewer-ux.md
/.claude/agents/reviewer-ui.md
/.claude/agents/reviewer-silent-failures.md
/.claude/agents/reviewer-db.md
/.claude/agents/approver.md
```

If the project has a `factory/` folder of its own, list the factory's files and
`/factory/jobs/` one by one instead of `/factory/`. Two rules for the rest of
this guide, in a local install:

- Where a step adds a line to `.gitignore`, add it to this file instead.
- Where a step adds something to `.claude/settings.json`: if Git tracks that file
  (`git ls-files .claude/settings.json` prints it), it goes in
  `.claude/settings.local.json` instead. If not, use it, and add
  `/.claude/settings.json` to this file.

Copy these files to the same paths in the project, unchanged:

```
.claude/skills/factory/SKILL.md
.claude/skills/factory-t3/SKILL.md
.agents/skills/factory-t3/SKILL.md
.claude/agents/intake.md
.claude/agents/spec-writer.md
.claude/agents/builder.md
.claude/agents/reviewer-code.md
.claude/agents/reviewer-security.md
.claude/agents/reviewer-ux.md
.claude/agents/reviewer-ui.md
.claude/agents/reviewer-silent-failures.md
.claude/agents/reviewer-db.md
.claude/agents/approver.md
factory/config.json
factory/cc-config.json
factory/checks.sh
factory/bin/job
factory/bin/gate
factory/bin/route
factory/bin/dashboard
factory/bin/update-check
factory/bin/lockcheck
factory/bin/t3-guard
factory/lib/tracker.py
factory/lib/codehost.py
factory/lib/workspace.py
factory/lib/shell.py
factory/lib/deliverables.py
factory/lib/patches.py
factory/lib/routing.py
factory/lib/t3.py
factory/dashboard.html
factory/floor.html
factory/floor/tables.js
factory/floor/data.js
factory/floor/state.js
factory/floor/motion.js
factory/floor/alarm.js
factory/floor/quality.js
factory/floor/prefs.js
factory/floor/news.js
factory/floor/audio.js
factory/floor/demo.js
factory/floor/art.js
factory/floor/goods.js
factory/floor/cast.js
factory/floor/scene.js
factory/floor/props.js
factory/floor/camera.js
factory/floor/render.js
factory/floor/hud.js
factory/floor/debug.js
factory/floor/main.js
factory/assets/favicon.ico
factory/assets/opal-mark.svg
factory/assets/opal-wordmark.svg
factory/assets/inter-latin-wght-normal.woff2
factory/assets/inter-LICENSE.txt
```

Resolve the reference's commit once, before copying, and fetch every file at
that commit, so the files match the commit `factory/reference.json` names
(below). If the user pasted another repository or branch, use theirs in both
URLs and the ref. If `COMMIT` comes out empty, stop and tell the user.

```bash
COMMIT=$(git ls-remote https://github.com/sgvirtzman-ux/opal refs/heads/main | cut -f1)
SRC=https://raw.githubusercontent.com/sgvirtzman-ux/opal/$COMMIT
for f in <the paths above>; do
  mkdir -p "$(dirname "$f")" && curl -fsSL "$SRC/$f" -o "$f"
done
chmod +x factory/checks.sh factory/bin/job factory/bin/gate factory/bin/route factory/bin/dashboard factory/bin/update-check factory/bin/lockcheck factory/bin/t3-guard
```

If the user pointed at a local folder instead, copy from it. When it's a git
clone whose `origin` is an https URL, the commit is the folder's `HEAD`
(`git -C <folder> rev-parse HEAD`), the URL is `origin`'s, normalized as
below, and the branch is its current branch. Otherwise, write no
`factory/reference.json`, and tell the user that `/factory run` will say it
can't check for updates.

If the user wants `safe-sqlcmd`, also copy this one to the same path:

```
tools/safe-sqlcmd/safe-sqlcmd.ps1
```

Never copy `tools/safe-sqlcmd/env-config.*.json` into the project: they hold
connection settings and a password, and live outside every repo (step 2).

Don't copy `README.md`, `DESIGN.md`, `INSTALL.md`, `LICENSE`, `examples/`,
`tests/` or `docs/`. They describe the reference, not the user's project.

Last, write `factory/reference.json`, the version record `/factory run`
checks for updates against (`factory/bin/update-check`). It has exactly these
three keys:

```json
{
  "url": "https://github.com/sgvirtzman-ux/opal",
  "branch": "main",
  "commit": "<the full SHA in $COMMIT>"
}
```

Take `url` and `branch` from the URL the user pasted: for
`https://github.com/<owner>/<repo>/tree/<branch>`, `url` is everything before
`/tree/` and `branch` is what follows it (`main` when there's no `/tree/`).
`url` is https, with no `.git` suffix and no credentials. It's kept like the
rest of `factory/`: committed in a committed install, local in a local one.

## 2. Adapt

**`factory/checks.sh`.** Replace the placeholder with the project's real
checks: install dependencies if a fresh worktree needs them, then lint,
typecheck, tests and build, whichever the project has. Find them in
`AGENTS.md`, `CLAUDE.md`, `package.json` scripts, `Makefile`, `pyproject.toml`
and CI config. The script runs with a job's worktree as its working directory.
It must be non-interactive, must not rewrite files (no `--fix`, no
`--update-snapshots`), and must exit non-zero on any failure. Keep
`set -euo pipefail`.

**`factory/config.json`.**

- `base_branch`: the default branch.
- `merge_method` (GitHub PRs only): `merge`, `squash` or `rebase`, one the
  repo allows
  (`gh api repos/{owner}/{repo} --jq '{allow_merge_commit, allow_squash_merge, allow_rebase_merge}'`).
- `codehost`: leave `{ "type": "github" }` for GitHub PRs. For plain git:

  ```json
  "codehost": {
    "type": "git",
    "pr_url": "https://dev.azure.com/<org>/<project>/_git/<repo>/pullrequestcreate?sourceRef={branch}&targetRef={base}"
  }
  ```

  `pr_url` is optional: a link to the host's "create pull request" page, with
  `{branch}` and `{base}` filled in for each job. Build it from
  `git remote get-url origin` rather than asking the user. On Azure DevOps the
  remote holds the organization, project and repo in one of these forms:

  - `https://<org>@dev.azure.com/<org>/<project>/_git/<repo>`
  - `https://<org>.visualstudio.com/<project>/_git/<repo>` (older; may include
    `DefaultCollection/` before the project)
  - `git@ssh.dev.azure.com:v3/<org>/<project>/<repo>`

  and the link is
  `https://dev.azure.com/<org>/<project>/_git/<repo>/pullrequestcreate?sourceRef={branch}&targetRef={base}`
  (keep any URL-encoding, such as `%20`, in the project or repo name). On
  GitLab it's
  `https://<host>/<group>/<repo>/-/merge_requests/new?merge_request[source_branch]={branch}&merge_request[target_branch]={base}`.
  Show the user the link `factory/bin/job check-tracker` prints and ask them to
  open it once. Leave `pr_url` out and the hand-off names the branch instead.
- `branch_format`: how job branches are named. The default is
  `factory/{id}` (`factory/004-dark-mode`). If the team has a convention, ask
  and match it, using `{id}` (the job id), `{issue}` (`12` or `PROJ-12`) and
  `{slug}` (the title's first words): for example `dev_{issue}_{slug}` gives
  `dev_PROJ-12_add-dark-mode-toggle`. Include `{id}` or `{issue}` so each job
  gets its own branch.
- `protected_paths`: keep the factory's own entries, add
  `factory/reference.json` (the update check at the start of `/factory run`
  trusts the URL in it, so no job may change it), and don't add the project's
  tests. Features legitimately change existing tests (a new required field
  changes every fixture), and a protected test blocks the job with no way
  through. The code reviewer catches weakened or special-cased tests instead.
  Add a path only when no job should ever change it. They are fnmatch
  patterns, so `*` also matches `/`.
- `checks_lock_timeout_minutes` (optional, default 45): checks runs in one
  job's worktree take turns, and this is how long a gate run waits for
  another checks run in the same worktree before it reports `GATE: BUSY`.
  Make it longer than two checks runs take, since a run can wait behind the
  builder's stop hook and its `gate --try`.
- `queue_poll_seconds` (optional, default 60, at least 30): how often `job
  watch` reads the queue while agents run, so a ticket labeled mid-step, or a
  job merged by hand, is picked up before the step ends. Raise it for a
  tracker with tight rate limits: each poll costs one queue listing, one PR or
  branch check per unfinished job with code, one fetch per needs-info job, and
  one per running or parked job whose ticket isn't in the listing.
  In git mode each poll also runs `git fetch origin <base>` in the repo's
  clone. That is the only change `job queue --peek` makes outside
  `factory/jobs/`: it moves `origin/<base>` and never touches a worktree.
- `queue_watch_max_seconds` (optional, default 3000, at most 6600): how long
  one watcher runs before it exits with `WATCH: IDLE` and the orchestrator
  starts another. It stays under the 2-hour cap on background commands.
- `idle_watch_enabled` (optional, default `false`): `true` makes a plain
  `/factory run` keep watching for new tickets after the queue drains, as
  `/factory run --watch` does for one run. Leave it off when `/factory run`
  runs on a schedule (`/loop`, cron, CI): with it on, the first run never ends.
- `queue_idle_watch_max_seconds` (optional, default 6600, at most 6600): how
  long one watcher runs while a watching run has nothing to do. It polls every
  `queue_poll_seconds`, like the other. Neither this nor `idle_watch_enabled`
  needs to be in `config.json`.
- `ports`: move `base` if the project already uses ports 5100–5199.
- `dashboard_port`: move it from 8000 if something on this machine already
  uses that port.
- `done_compact_days`, `done_hide_days`: days after a job finishes before its
  Done card shrinks to its top row, title and links, then leaves the board.
  `null` turns either off. Hidden jobs keep their folders in `factory/jobs/`.
  Rejected jobs are compact from the start, whatever `done_compact_days` says.
- `tracker`: leave `{ "type": "github" }` for GitHub Issues. For Jira, replace
  it with:

  ```json
  "tracker": {
    "type": "jira",
    "site": "https://<name>.atlassian.net",
    "project": "<KEY>",
    "issue_type": "Task",
    "ready_status": "Sprint Ready",
    "ready_path": ["Grooming Ready"],
    "start_status": "In Progress",
    "merged_status": "QA Ready"
  }
  ```

  - The queue is the project's issues labeled `factory` whose status is
    `ready_status` or `start_status`.
  - When intake accepts an issue, the factory moves it to `start_status`.
  - When its PR merges, the factory moves it to `merged_status` and comments
    with the PR link.
  - When you reject a job that waits on you, an issue still in `start_status`
    goes back to `ready_status`. One a person has moved elsewhere stays put.
  - `reopened_status` (optional, often `"Reopened"`): the status QA moves a
    ticket to when its work doesn't pass. Set it and the queue takes labeled
    tickets in that status too. A ticket whose job finished (merged,
    delivered or rejected) and that's reopened later gets a new job, linked to
    the first, that fixes what the comments say is wrong. A reopened ticket
    no factory job worked on stays with its owner: the factory files a new
    ticket linked to it (walked to `ready_status` like a split ticket, so set
    `ready_path` if new tickets can't move there directly) and works from that.
    Ask whether the project has such a status, and leave it out if not.
  - `subtasks` (optional): track each job on a sub-task instead of the
    ticket. Ask whether the team wants the factory to leave their tickets
    alone. If so, add:

    ```json
    "subtasks": {
      "issue_type": "Sub-task",
      "ready_status": "To Do",
      "start_status": "In Progress",
      "merged_status": "QA Ready",
      "closed_status": "Closed"
    }
    ```

    The values shown are the defaults, so `"subtasks": {}` is enough when
    the project's sub-task workflow matches them. The queue is still tickets
    labeled `factory`. Intake's questions (NEEDS-INFO) and rejections go on
    the ticket, since there's no sub-task yet. When intake accepts a ticket,
    the factory files a sub-task under it, labeled `factory`, with intake's
    scope, and moves it to `start_status`. From then on, every comment,
    label, attachment and status move goes on the sub-task, and the ticket
    is left alone: its status never changes. The PR title, its Jira link and
    `{issue}` in `branch_format` use the sub-task's key. A merge moves the
    sub-task to `merged_status`. So does a files job's hand-off, and the job
    is delivered once the team closes the sub-task. Rejecting a waiting job
    closes its sub-task (`closed_status`) and takes the `factory` label off
    the ticket. In a workspace, each repo under intake's `## Other repos`
    gets its own sub-task of the same ticket instead of a ticket of its own.
    A reopened ticket (`reopened_status`) gets a new job and a new sub-task.
    `factory/bin/job check-tracker` checks the sub-task type and its
    statuses. Sub-task workflows move `ready_status` → `start_status` →
    `merged_status` → `closed_status`, and `start_status` → `closed_status`
    for rejections; each move must be allowed directly.
  - `team_dashboard` (optional): show each job's state on its ticket, for a
    dashboard several people's factories share. It's opt-in: leave it out
    unless the team uses that dashboard. If so, add:

    ```json
    "team_dashboard": {
      "factory": "<this factory's name>",
      "stage_field": "Factory stage",
      "property": "opal.factory.job",
      "include_cost": true,
      "heartbeat_url": "https://<the team floor's reader>/heartbeat"
    }
    ```

    - `factory` (required): the name the dashboard shows for this factory,
      different for each factory that reports to it. It starts with a letter
      or digit, then holds only letters, digits, spaces, `.`, `_` and `-`, at
      most 40 characters; the dashboard can't show a job under any other name.
    - `stage_field` (required): the custom field that holds the job's stage,
      by name or by id (`customfield_10050`). Use the id if two fields share
      the name.
    - `property` (optional, default `opal.factory.job`): the key of the issue
      property that holds the job's state as JSON. Change it only if the
      dashboard reads another key.
    - `include_cost` (optional, default `true`): `false` leaves the job's cost
      and tokens out of the property.
    - `heartbeat_url` (optional): the address of the team floor's reader, to
      tell it while `/factory run` is working that this factory is alive. An
      `https://` address (`http://` only for `localhost` or `127.0.0.1`).
      Leave it out and nothing is sent. See **The heartbeat** below.

    Before you turn this on, know who can read it: anyone who can view the
    ticket can normally read the property, since Jira has no separate
    permission for it. That includes the job's cost and tokens, unless
    `include_cost` is `false`.

    At every stage change and `job sync`, the factory sets the field and the
    property on the ticket the job is tracked on (the sub-task, with
    `subtasks`). DESIGN.md lists what the property holds. A failed write only
    prints a warning. `factory/bin/job check-tracker` checks these settings
    and that the field exists, but not its options.

    A Jira admin sets the field up first:

    1. Create a single-select custom field named `Factory stage`, on the issue
       types the factory works on and on its sub-task type, and put it on
       their edit screens.
    2. Give it one option for each stage, spelled exactly:

       ```
       intake
       needs-info
       spec
       needs-decision
       build
       gate
       review
       approve
       merging
       needs-human
       handoff
       parked
       merged
       rejected
       delivered
       ```

    3. Give the factory's account the project's Edit Issues permission, which
       covers editing the field and setting issue properties.
    4. Optionally, let only the factory accounts edit the field, so nobody
       changes a stage by hand.

    Each stage change edits the ticket, so its watchers may get Jira's usual
    update emails. The dashboard's own Jira setup is documented in the team
    dashboard repo.

    **The heartbeat.** A ticket can't say that its factory crashed or was
    stopped, so the team floor would show that factory's jobs as stuck. With
    `heartbeat_url` set, the session that runs the factory tells the reader
    that it is alive: when the run starts, at least every 60 seconds while it
    works or watches the queue, and once more with `"stopped": true` when the
    run ends. The reader shows a factory as offline 3 minutes after its last
    heartbeat. Each one is a small POST: the factory's name, the time and
    `stopped`, nothing about any job.

    It needs a key, which the team floor's admin issues for this factory's
    name (`infra/deploy.py key` in opal-team-floor). `factory` above must be
    that name letter for letter. The key goes in the environment Claude Code
    runs in, as `OPAL_HEARTBEAT_KEY`, next to the Jira token (see **Jira
    credentials** below) and never in `factory/config.json` or any other
    committed file:

    ```json
    { "env": { "OPAL_HEARTBEAT_KEY": "<key>" } }
    ```

    A heartbeat that fails never holds up a job: there is one try with a
    5-second timeout, and one `job: warning:` line for each kind of failure in
    a run. With the URL set and no key, the factory warns once and sends
    nothing. A warning about a 401 means the key is wrong or revoked, or was
    issued for another factory name: ask the admin for a new one.
    `factory/bin/job check-tracker` checks the address and says whether the
    key is set; it sends nothing.

  The factory makes one move at a time, so each move must be allowed directly
  in the workflow: `ready_status` → `start_status` → `merged_status`, and
  `start_status` → `ready_status` for rejections. With `reopened_status`, also
  `reopened_status` → `start_status`; a rejected reopen goes back to
  `reopened_status` if the workflow allows it, and to `ready_status` if not. `ready_path` only matters in a workspace, for
  the tickets the factory files itself; leave it out if new tickets can move
  straight to `ready_status`.

  If the Jira project's tickets span several repos, give each repo's install
  its own queue label, such as `"queue": "factory:<repo>"`, and tell the user
  to label each ticket for the repo that should build it. With the plain
  `factory` label, every repo's factory would pick up every ticket. Check
  them in the project's workflow, or with `factory/bin/job check-tracker` and a
  test issue. `ready_status` and `start_status` are optional. Without
  `ready_status` the queue is every labeled issue that isn't Done and isn't in
  `merged_status`. Without `start_status` the issue stays put until the merge.
  For any other queue, set `queue_jql` to the full query; it replaces the
  default, and it must still match issues in `start_status`, or the factory
  loses track of its own jobs. In a workspace, the factory files a ticket for
  each other repo an issue needs, links it to the original with the
  `link_type` link (default `"Relates"`; set it if the site renamed that type),
  and moves it to `ready_status` so the queue sees it. New tickets start in
  the project's initial status (often `Open`), and the factory makes one move
  at a time. If the workflow has no direct move from there to `ready_status`,
  list the statuses in between, in order, as `ready_path`, e.g.
  `"ready_path": ["Grooming Ready"]` for Open → Grooming Ready → Sprint Ready.
  A ticket already partway along starts from where it is. If a move still
  isn't allowed, the factory warns and someone moves the ticket by hand.
  `factory/bin/job check-tracker` checks that every `ready_path` status exists. Keep the default labels: Jira accepts the colons
  in `factory:needs-info`.
- `tracker` for Linear: replace it with:

  ```json
  "tracker": {
    "type": "linear",
    "team": "<KEY>",
    "ready_status": "Todo",
    "start_status": "In Progress",
    "merged_status": "In Review",
    "reopened_status": "Reopened"
  }
  ```

  - `team` is the team's key, the `ENG` in `ENG-12`. Issues the factory files
    go to this team. `team` and `merged_status` are required.
  - The queue is the team's issues labeled `factory` in `ready_status`,
    `start_status` or `reopened_status`. Without `ready_status` it's every
    labeled issue that isn't in Triage, Done or Canceled (any state of type
    triage, completed or canceled) and isn't in `merged_status`.
  - The hand-offs are Jira's: `start_status` when intake accepts,
    `merged_status` with a comment when the work merges, and back to
    `ready_status` when you reject a started job that no one has moved since.
    Linear moves an issue to any state directly, so there's no `ready_path`;
    an issue the factory files (a split, a reopen's new issue) moves straight
    to `ready_status`.
  - `reopened_status` (optional): the state QA moves an issue to when its work
    doesn't pass. Reopens work as on Jira. **Without it the factory never
    notices a reopen**: an issue moved from Done back to `ready_status` is
    plain new work, and `check-tracker` says so. Ask whether the team has such
    a state (add one if QA will send work back), and set it.
  - `subtasks` (optional): track each job on a sub-issue instead of the
    issue, as Jira's `subtasks` does on sub-tasks. Linear's sub-issues share
    the team's workflow, so `"subtasks": true` (or `{}`) is usually enough:
    the sub-issue's `ready_status`, `start_status` and `merged_status` default
    to the issue's, and `closed_status`, where a rejected job's sub-issue
    goes, defaults to `"Canceled"`. Set any of the four to override it. There
    is no `issue_type`. A files job is delivered once the team moves its
    sub-issue to a completed or canceled state.
  - Linear has no `ready_path`, `issue_type`, `link_type` or `queue_jql`;
    `check-tracker` refuses them. The factory relates the issues it files to
    the original with Linear's `related` relation.
  - Factory comments are Markdown, as Linear writes them, and every one opens
    with a `### Factory` heading. Linear keeps no hidden marker on a comment,
    so that heading, on a comment from the factory's own account, is how the
    factory tells its comments from replies. Use a dedicated Linear member for
    the API key (see **Linear credentials**), so the operator's own replies
    are never mistaken for the factory's.
  - Deliverable files are uploaded to Linear and attached to the issue. Uploads
    are private: viewing one needs a Linear login.
  - **Linear's GitHub integration.** If the team has it on, Linear links every
    PR whose title or branch names the issue (the factory's always do) and can
    move the issue itself when the PR merges. The factory's move is skipped
    when the issue is already where it's going, so either set `merged_status`
    to the state Linear's merge automation uses, or turn that automation off
    for the team. Otherwise the two fight over the issue's state.
- `deliverables`: what a job may hand over as files instead of code, such as
  SQL scripts and CSV data the team runs by hand (intake's `DELIVERABLE:
  files` or `both`). `types` lists the allowed extensions, `max_bytes` the
  largest file (Jira's default attachment limit is 10 MB; Linear attaches
  files too), and
  `inline_max_chars` how much the factory pastes into a GitHub issue comment,
  since GitHub Issues has no attachment API; a file past that is named by its
  path on the factory's machine. Add the dialect's extensions if the team uses
  others. The files land on the ticket for everyone who can see it, so a job
  whose data is sensitive belongs in a tracker where that's acceptable.
- `tracker.trusted_commenters` (optional): accounts whose comments on a ticket
  the factory takes, besides the issue's author and the factory's own
  account: GitHub logins, Jira account ids or display names, or Linear user
  ids, display names or email addresses (any case). Their comments
  reach intake in `issue.md`, count as answers to intake's questions, and are
  taken as feedback with `job feedback <n> --from-issue`. Ask who on the team
  reviews or tests the factory's work: QA's comments are usually why a ticket
  was reopened. Leave it out to take only the author's and the operator's
  comments.
- Leave `concurrency`, `max_rounds`, `deliverable_surfaces`,
  `release_splits_at_handoff`
  and `prices_usd_per_mtok` as they are unless the user asks. `release_splits_at_handoff` (workspace, git mode) lists the risk
  levels whose split-off tickets join the queue once the job's branch is ready
  for a PR, instead of waiting for it to merge; `[]` makes every one wait for
  the merge.
- Which model runs each role isn't set here: see **Models per role** below.
- `spec_hold` (optional; left out by default, which means off): `true` makes
  the factory stop before the build when a spec rests on a product or
  business decision (pricing, public copy, what is free versus paid). The
  spec writer lists those under `## Decisions needed` in `spec.md`. With the
  hold on, such a job waits in `needs-decision`, with the decisions on its
  ticket and the label `factory:needs-decision`, until the user approves the
  spec or sends it back with `/factory`; a spec without that section goes
  straight to the builder. With the hold off, nothing waits, and the approver
  escalates product decisions after the build as before. The value must be
  `true` or `false`: anything else is an error. To use another label name,
  set `needs_decision` under `labels`. On GitHub the label has to exist
  before the first job is held (see **Labels** below). Add
  `"spec_hold": true` only when the user wants to settle product decisions
  before any code is written.

**Models per role** (`factory/cc-config.json`). Which model runs each role
is set apart from `config.json`, in a file per kind of run:

- `factory/cc-config.json`: a run on Claude Code's own agents (`/factory run`).
- `factory/t3-config.json`: a run through T3 Code, with the same keys. Only an
  install that uses T3 Code has one: see **Running agents through T3 Code**.

A run reads only its own kind's file. Leave `cc-config.json` as it is unless
the user asks for other models. It holds:

```json
{
  "model_targets": {
    "opus":      { "providerInstanceId": "claudeCode", "model": "opus" },
    "opus-high": { "providerInstanceId": "claudeCode", "model": "opus", "options": { "effort": "high" } },
    "sonnet":    { "providerInstanceId": "claudeCode", "model": "sonnet" }
  },
  "agent_models": { "builder": "opus-high" },
  "review_routing": {
    "low":    { "code": "sonnet" },
    "medium": { "code": "sonnet", "silent-failures": "sonnet" },
    "high":   { "code": "opus-high", "silent-failures": "sonnet" }
  },
  "surface_reviewers": {
    "ui": { "ux": "sonnet", "ui": "sonnet" },
    "security": { "security": "opus" },
    "db": { "db": "opus" }
  },
  "advisory_reviewers": ["silent-failures", "db"]
}
```

- `model_targets`: the models the other entries choose from, under names of
  your choice. In this file `providerInstanceId` is always `"claudeCode"`, and
  `model` is one of Claude Code's short names: `fable`, `opus`, `sonnet` or
  `haiku`. Claude Code can't pin a version, so a full model ID is refused.
  `options` may set `effort` and nothing else: `low`, `medium`, `high`, `xhigh`
  or `max`. Leaving it out keeps Claude Code's default for the model. Set an
  effort only when the user asks for one.
- Every entry of `agent_models`, `review_routing` and `surface_reviewers` is
  the name of a target in this file's `model_targets`, and nothing else. A name
  with no target, or an object, is an error that names the entry.
- `agent_models` (optional; empty by default): the target for `intake`,
  `spec-writer`, `builder` and `approver`. An agent it doesn't list uses its
  frontmatter model. A reviewer key is ignored with a warning. Add an entry
  only when the user asks for a different model for one of these agents.
- `review_routing`: the reviewers a job gets by intake's risk, and each one's
  target. `surface_reviewers`: the ones a surface adds; its entry replaces the
  risk's for the same reviewer.
- `advisory_reviewers`: reviewers whose CHANGES never send a job back or hold
  it from approval.

A job is routed from the file of the run that routes it, and belongs to that
kind of run from then on: a run of the other kind stops on it. To move it, run
`factory/bin/route <job>` in that other run. The job then gets the reviewers
the run's own file gives it.

**Jira credentials** (Jira only). The factory talks to Jira's REST API as the
account that owns an Atlassian API token. Every comment and label change shows
up as that account, so suggest a dedicated service account over a person's own.
It needs the project's Create Attachments permission too: jobs that deliver
files attach them to the ticket.
The user creates the token at
<https://id.atlassian.com/manage-profile/security/api-tokens> and puts both
values in the environment Claude Code runs in, for example in
`.claude/settings.local.json`:

```json
{ "env": { "JIRA_EMAIL": "factory-bot@example.com", "JIRA_API_TOKEN": "<token>" } }
```

Check that `git check-ignore .claude/settings.local.json` prints the path; if it
doesn't, add `/.claude/settings.local.json` to `.gitignore`. Never put the
token in `factory/config.json`, `.claude/settings.json`, `AGENTS.md` or any
other committed file. Claude Code reads the env block when it starts, so
restart Claude Code after adding it.

**Linear credentials** (Linear only). The factory talks to Linear's GraphQL
API with a personal API key, as the member who made it. Every comment, label
change and upload shows up as that member, so suggest a dedicated Linear
member (a "Factory Bot" seat) over a person's own: the factory tells its
comments from replies by who wrote them and their `### Factory` heading. The
member needs to see and edit the team's issues. The user creates the key in
Linear under Settings, Security & access, Personal API keys, and puts it in
the environment Claude Code runs in, for example in
`.claude/settings.local.json`:

```json
{ "env": { "LINEAR_API_KEY": "lin_api_..." } }
```

The key goes as it is, with no `Bearer` in front. The same rules as Jira's
apply: check that `git check-ignore .claude/settings.local.json` prints the
path, never put the key in a committed file, and restart Claude Code after
adding it. The factory's machine must reach `api.linear.app`, and, for jobs
that deliver files, the storage host of the signed upload URL Linear returns;
on a network with an allowlist, ask whoever runs it to allow both. Linear
allows 2,500 API requests an hour per member; the factory uses a small part of
that.

**Agents.** The checklists are general on purpose. Tailor them to the stack
without changing their structure, file names, first-line formats or one-line
replies:

- `reviewer-security.md`: this project's hot spots (its auth, its data access
  rules, its payment and webhook code, where user input meets queries or HTML).
- `reviewer-ui.md`: where the design tokens, theme and shared components live.
- `reviewer-ux.md`: the kinds of users the app has.
- `reviewer-silent-failures.md`: how the project reports errors (its logger,
  error tracker, error types, and how handlers answer on failure).
- `reviewer-db.md`: the database engine and version, where the schema and
  migrations live, how migrations run on deploy, and the tables that are
  large enough for locks and indexes to matter.
- `approver.md`: what a human must always see in this project, added to the
  ESCALATE list.
- `builder.md` and `reviewer-code.md`: under **Deliverable files**, the
  project's database and SQL dialect, and its house rules for scripts the
  team runs (a ticket number in a comment header, say), if it has any.
- `intake.md`: one line under **Decide** saying what the project is for, so
  intake can tell what belongs.

**safe-sqlcmd** (only if the user wants it). `tools/safe-sqlcmd/safe-sqlcmd.ps1`
runs one `.sql` file against one database and writes pipe-delimited output
to a file. It reads the connection from `env-config.<environment>.json` in
`%USERPROFILE%\.nna` (or `-ConfigDir`; pass it on macOS and Linux, where
`USERPROFILE` isn't set), hands the password to `sqlcmd` only through
`SQLCMDPASSWORD` for that one process, and prints just
`env=<environment> db=<database>` and a row count.

- Ask which environments agents may query (`dev`, `test`, `prod`, ...) and
  which databases (`orders`, `products`, ...), then set the two
  `ValidateSet`s at the top of the script to exactly those names. Nothing
  else in the script changes.
- For each environment, create `env-config.<environment>.json` in the config
  folder from the reference's template
  (`tools/safe-sqlcmd/env-config.dev.json`), unless the file already exists:
  never overwrite or read one that does, since it may hold a real password.
  Fill in `user` and each database's `server` and `database` from the user's
  answers, and leave `password` as the `XXXXX` placeholder. Tell the user to
  put the password in themselves, in that file only; never ask them to paste
  it into the chat. Use a login that can only read (`db_datareader`, no
  write grants), so a query an agent gets wrong still can't change data.
- Pick one exact command form for agents and write it into `AGENTS.md`, so
  the `ask` rule below matches every call:
  `powershell -NoProfile -ExecutionPolicy Bypass -File tools/safe-sqlcmd/safe-sqlcmd.ps1 -Environment <env> -Target <db> -SqlFile <file> -OutFile <file>`
  (`pwsh` instead of `powershell` if that's what works). Tell agents to put
  the query in a file under the job's folder, read the output file
  afterwards, and quote the query and what it returned in their report.
- In a local install, a job's worktree doesn't have the script, so that relative
  path doesn't reach it. Ask the user which they want: commit this one script
  with `AGENTS.md` (it holds no credentials), or keep it local, with
  `/tools/safe-sqlcmd/` in the ignore file from step 1 and the script's absolute
  path in the command form and the `ask` rules. An absolute path in `AGENTS.md`
  is only right on this machine.
- For each environment that needs approval, add an `ask` rule with that
  prefix to `.claude/settings.json`, for example
  `Bash(powershell -NoProfile -ExecutionPolicy Bypass -File tools/safe-sqlcmd/safe-sqlcmd.ps1 -Environment prod:*)`.
  Open environments get no rule.

**`AGENTS.md`** (or `CLAUDE.md`, whichever the project uses; create `AGENTS.md`
if neither exists). Every agent reads it. Make sure it says:

- how to set up a fresh checkout (install dependencies, env files to copy);
- how to start the dev server on a given port, if the project has one;
- the validation commands, matching `factory/checks.sh`;
- the live databases (those with real or shared data) and any tool or helper
  that queries them, and which environments are open for read-only queries
  without asking (often dev and test). Agents never write to a live database,
  and read one only with the user's approval, except
  read-only in an open environment; production, staging and any environment
  not listed always need approval. Ask the user which environments are open;
  if they name none, none are. For each tool that reaches an environment that
  needs approval, also add an `ask` permission rule to `.claude/settings.json`,
  so Claude Code asks the user before every call, even one an agent makes
  against its instructions: `{"permissions": {"ask": ["Bash(<the tool's
  command>:*)"]}}`. When the command names its environment, match only the
  environments that need approval, so open ones don't prompt. Ask the user
  which tools those are; don't guess. With `safe-sqlcmd`, name it here as the
  tool for those databases, with its exact command form and the environments
  and targets it accepts.

Then add a short section:

```markdown
## Software factory

`/factory run` builds every open issue labeled `factory` (in <GitHub Issues |
the Jira project KEY | the Linear team KEY>) through intake → spec → build → gate → review → approve,
one branch and PR per issue (<the factory merges on GitHub | the team opens and
merges the PR from the handed-off job branch>). State is in
`factory/jobs/` (gitignored); `factory/bin/job` is its only writer. Checks:
`factory/checks.sh`. Dashboard: `/factory run` starts it (`factory/bin/dashboard`
by hand), serving on 127.0.0.1 only; open http://127.0.0.1:8000/dashboard.html.

Each job works in its own git worktree, a full checkout of the repo at
`.worktrees/<job-id>` (gitignored). A tool run from the repo root that doesn't
read `.gitignore` sees those copies too; exclude `.worktrees/` in its config.
```

In a local install, the section's first line is "Runs only on a machine where
the factory is installed. Its files aren't in the repo.", and "(gitignored)"
becomes "(ignored by Git)".

**`.gitignore`** (committed install only; step 1 has a local one's lines).
Append these two lines:

```gitignore
/factory/jobs/
/.worktrees/
```

`factory/jobs/` is runtime state (job metadata, specs, reviews, check logs)
local to the machine running the factory. Each job's worktree is a full
checkout in `.worktrees/<job-id>`. Neither belongs in the repo. Everything you
copied in step 1 does: the skill in `.claude/skills/factory/`, the agents in
`.claude/agents/` and the rest of `factory/` are part of the project and get
committed, so ignore only these two paths, never `.claude/` or `factory/`.

**Labels.** On Jira, skip this: Jira creates a label the first time it's used.
On GitHub, create them:

```bash
gh label create factory --color 5319E7 --description "Build this with the software factory"
gh label create factory:needs-info --color FBCA04 --description "The factory asked the author a question"
gh label create factory:needs-human --color D93F0B --description "The factory needs a human decision on the PR"
gh label create factory:needs-decision --color FBCA04 --description "The factory needs your decision on a spec before it builds"
gh label create factory:ready-for-pr --color 0E8A16 --description "The factory's branch is ready for a pull request"
gh label create factory:ready-to-run --color 1D76DB --description "The factory's scripts are on the issue, ready to review and run"
```

`factory:ready-for-pr` is only used in git mode, and for jobs that deliver
both code and files. `factory:ready-to-run` marks a job whose files wait for
the team. `factory:needs-decision` is only used with `spec_hold` on.

On Linear, the user creates them: the factory never creates a label, and
`factory/bin/job check-tracker` fails until every one it needs exists. Ask the
user to create these as labels of the team (Settings, the team, Labels), or
workspace labels if other teams' factories share them:

- `factory`, `factory:needs-info`, `factory:needs-human`,
  `factory:ready-for-pr` and `factory:ready-to-run`, or whatever `labels` in
  `factory/config.json` renames them to;
- `factory:needs-decision`, only with `spec_hold` on;
- in a workspace, `factory:<repo>` for each repo in `repos`.

Linear normally accepts the colons. If the workspace refuses one, rename that
label under `labels` in `factory/config.json` (`"needs_info":
"factory-needs-info"`, say) and create that name instead. If a label goes
missing later, the factory warns on the job rather than creating it.

## 3. Verify

1. `factory/checks.sh` passes the way the gate will run it: in a fresh,
   detached worktree of `origin/<base_branch>`, not in the user's checkout.
   Their checkout may be on another branch or hold uncommitted work; never
   switch, stash or reset it.

   ```bash
   root=$(pwd)
   git fetch origin <base_branch>
   git worktree add --detach .worktrees/_install-check origin/<base_branch>
   (cd .worktrees/_install-check && bash "$root/factory/checks.sh")   # must exit 0
   git worktree remove --force .worktrees/_install-check
   ```

   If it fails, the factory can never pass a job: fix the script (not the
   project) or tell the user what's broken. A fresh checkout has no installed
   packages or build output, so the script has to restore what it needs. When a
   restore needs credentials this machine lacks (a private package feed, say),
   or a test needs a database, secrets or a running service, stop and ask the
   user. Never skip or weaken a check to get it passing.
2. `factory/bin/job check-tracker` succeeds. It checks the tracker (on Jira,
   that the configured statuses exist; on Linear, the team, its states and
   that every label the factory needs exists) and the code host (on GitHub, the repo;
   in git mode, that `origin` has the base branch, and the `pr_url` link it
   would post), and prints which bash runs the checks (on Windows it must be
   Git Bash: `MINGW64...`, not `Linux`). Then `factory/bin/job queue` runs
   without an error. On Windows this also proves the scripts start without a
   `python3` on PATH.
3. Each file in `.claude/agents/` has only these frontmatter keys: `name`,
   `description`, `tools`, `model`, and `hooks` on the builder. The reviewers
   have no `model`: `review_routing` and `surface_reviewers` in `factory/cc-config.json`
   set theirs. A project changes the other four agents' models with
   `agent_models` in `factory/cc-config.json`, not by editing their frontmatter.
   Effort is set on a target in `factory/cc-config.json` too, never with an `effort:`
   frontmatter key. Claude Code ignores unknown keys without a warning, so a typo silently
   changes behaviour.
4. `python3 -m json.tool factory/config.json` and
   `python3 -m json.tool factory/cc-config.json` succeed, and
   `factory/bin/job model builder` exits 0: it checks every entry of
   `cc-config.json`.
5. `git check-ignore factory/jobs/x .worktrees/x` prints both paths. Then, with
   `git status --porcelain --untracked-files=all`:
   - local: it lists no file from step 1 and no `factory/reference.json`. From
     this install it shows only `AGENTS.md` (or `CLAUDE.md`), and
     `tools/safe-sqlcmd/safe-sqlcmd.ps1` if the user chose to commit it.
   - committed: it lists every file from step 1 (the skill, the agents and
     `factory/`) as committable.
6. With `safe-sqlcmd`: each `env-config.<environment>.json` parses, checked
   without printing it (the files may start with a byte-order mark):
   `python3 -c "import json,sys; json.load(open(sys.argv[1], encoding='utf-8-sig'))" <file>`.
   No `env-config.*.json` shows up in `git status`. Once the user has filled in
   a password for an open environment, and agrees, run `SELECT 1 AS ok` through
   the exact command form against it and check the output file holds `ok` and
   `1`. Don't run anything against an environment that needs approval.
7. `factory/bin/update-check` prints `UPDATE: CURRENT <short>` (or
   `UPDATE: AVAILABLE` or `UPDATE: BLOCKED` if the reference moved during the
   install), not `UPDATE: UNKNOWN`. Only an install from a local folder with
   no record says `UNKNOWN`, as step 1 told the user.

## 4. Hand over

Stay on the branch the user is on: don't create or check out another branch.
The factory branches every job from `origin/<base_branch>`, so what you commit
here has to be on that branch there before the first run.

- **Local:** the only change to commit is `AGENTS.md` (or `CLAUDE.md`), with
  `safe-sqlcmd.ps1` if the user chose that. Show the user the diff first, and
  commit once they agree. Add those files by name, never with `git add -A` or
  `-f`, and check with `git diff --cached --name-only` that nothing else is
  staged. Ask before pushing. If the user doesn't want the change committed, say
  that agents in a job's worktree won't see it.
- **Committed:** commit the install with a one-line message and show the user
  the diff. Ask before pushing.

Then tell the user, in a few lines:

- Label one or two small issues `factory`, then run `/factory run` in Claude
  Code from the project root. If they chose T3 Code and its setup is done, start
  a T3 Code thread in the project's root folder instead, not in a new worktree,
  and say `Use the factory-t3 skill to run the factory.` There, they talk to the
  factory in that thread wherever a line below says `/factory`.
- On Jira: label a ticket `factory` once it's in `ready_status`. The factory
  moves it to `start_status` when it starts and to `merged_status` when its
  work merges, with a comment saying how. If the workflow refuses a move, the
  factory warns and leaves the ticket where it is. Anyone who can edit an issue
  can add the label, so the label only gates as well as the project's Edit
  Issues permission does.
- On Linear: label an issue `factory` once it's in `ready_status`. The
  factory moves it the same way (to `start_status`, then `merged_status`), and
  posts each comment in Markdown under a `### Factory` heading. Any member of
  the team can add the label, so it gates only as well as team membership does.
- On GitHub, every job ends as a PR. The approver merges what it approves;
  the rest wait labeled `factory:needs-human`. Approve one by merging it, or
  tell the factory what to change with `/factory <anything>`.
- In git mode, every approved job ends as a branch labeled
  `factory:ready-for-pr` on the issue. Open a PR from it and merge it as
  usual; the next `/factory run` sees the merge and finishes the job. PR review
  comments go back to the factory with `/factory <anything>`. For a squash
  merge, tell the factory it's merged.
- Unless `agent_models` or a T3 target says otherwise, intake runs on Fable, once per issue. Depending on their plan, Fable can
  bill to usage credits rather than the plan's included usage.
- To start carefully, set `concurrency` to 1 in `factory/config.json` and read
  every PR until they trust it.
- With `safe-sqlcmd`: which environments agents query without asking, that
  every other one prompts them first, and which config files still hold the
  `XXXXX` placeholder password they need to fill in.

## Workspace install

A workspace is a folder that holds several repo clones, such as `~/src/acme/`
with `orders/`, `billing/` and `web/` in it. The factory lives in that folder,
beside the repos and not inside any of them, so installing it changes no repo
and needs no commit or push. Skip the question about committing the factory's
files, and step 1's ignore file. Each job builds in one repo: intake picks it,
or a `factory:<repo>` label on the issue fixes it. Its worktree goes in the
workspace's `.worktrees/<repo>/<job-number>`. Change the steps above like this:

**0. Check.** Ask which of the clones the factory should build in; suggest the
ones the issue tracker's work touches rather than all of them. For each one,
check that it's a git repo and that the user can push to it, and find the
branch jobs should start from. That's its `origin`'s default branch
(`git -C <repo> ls-remote --symref origin HEAD` names it) unless the team
branches from another one, often `dev`: ask, and check that the branch exists
on `origin`. The workspace folder itself must not be a git repo. Don't switch
branches or touch uncommitted work in any clone.

**1. Copy.** Copy the same files into the workspace folder, except
`factory/checks.sh`: make one checks script per repo instead, at
`factory/checks/<repo>.sh`, starting from `factory/checks.sh`. Write
`factory/reference.json` in the workspace's `factory/` too.

**2. Adapt.**

- Each `factory/checks/<repo>.sh` gets that repo's checks, found the same way
  as for `factory/checks.sh`. The gate runs it with the job's worktree, a full
  checkout of that repo, as the working directory.
- In `factory/config.json`, list the repos. The top-level `base_branch`,
  `codehost` and `merge_method` are defaults; set per repo what differs:

  ```json
  "codehost": { "type": "git" },
  "repos": {
    "orders": {
      "description": "Order service: carts, checkout, order history",
      "base_branch": "main",
      "codehost": { "type": "git", "pr_url": "https://dev.azure.com/<org>/<project>/_git/orders/pullrequestcreate?sourceRef={branch}&targetRef={base}" }
    },
    "billing": { "description": "...", "base_branch": "develop", "codehost": { ... } }
  }
  ```

  The key is the repo's folder name. Add `"path"` only when the folder name
  isn't a usable key. Write each `description` in one line from the repo's
  README and code: intake reads them to decide where a change belongs. Build
  each `pr_url` from that repo's own remote, as above. `protected_paths`
  defaults to none in a workspace, since the factory's own files live outside
  every repo; set it per repo only for paths no job should ever change.
- With GitHub Issues as the tracker, set `"tracker": {"type": "github",
  "repo": "<owner>/<name>"}` to say whose issues to read, and create a
  `factory:<repo>` label for each repo (`gh label create factory:<repo>
  --repo <owner>/<name>`): the factory puts one on every ticket it files for
  another repo, and GitHub won't file an issue with a label that doesn't exist. Jira needs nothing
  extra. On Linear, create a `factory:<repo>` label for each repo too: Linear
  won't apply a label that doesn't exist, and `check-tracker` names any missing. Don't use per-repo queue labels: one factory takes every `factory`
  issue and places it.
- **Jira credentials** (and Linear's `LINEAR_API_KEY`) go in the workspace's `.claude/settings.local.json`.
- **safe-sqlcmd** goes in the workspace's `tools/safe-sqlcmd/`. Agents run
  from a worktree in `.worktrees/<repo>/<job-number>`, where the relative path
  doesn't reach it, so use the script's absolute path in the command form,
  `AGENTS.md` and the `ask` rules.
- **`AGENTS.md`.** Don't edit the repos' own files. Create `AGENTS.md` in the
  workspace folder instead. List each configured repo with its
  description, then, for any repo whose own `AGENTS.md` or `CLAUDE.md` doesn't
  already say so, how to set up a fresh checkout, start its dev server on a
  given port, and run the commands in its checks script. Every agent reads this
  file as well as the repo's own. Then add the **Software factory** section,
  saying it builds the listed repos and that worktrees live in
  `.worktrees/<repo>/<job-number>`.
- **`.gitignore`**: skip it; the workspace isn't a repo.

**3. Verify.** Do step 3.1 for each repo, with its own base branch and checks
script, from the workspace folder:

```bash
ws=$(pwd)
git -C <repo> fetch origin <base>
git -C <repo> worktree add --detach "$ws/.worktrees/<repo>/_install-check" origin/<base>
(cd "$ws/.worktrees/<repo>/_install-check" && bash "$ws/factory/checks/<repo>.sh")   # must exit 0
git -C <repo> worktree remove --force "$ws/.worktrees/<repo>/_install-check"
```

The same rules apply: never touch the user's checkouts, and stop and ask
rather than weaken a check. `factory/bin/job check-tracker` checks every repo
(its checkout, its checks script, its `origin` and its PR link). Skip step
3.5.

**4. Hand over.** There's nothing to commit or push. Tell the user to start
Claude Code in the workspace folder and run `/factory` there (or, if they chose
T3 Code, a thread in that folder, as in step 4 above); that the factory
picks the repo per issue, and a `factory:<repo>` label fixes it; and that a
job builds in one repo, so an issue that spans repos is cut down to its main
repo, and the factory files a ticket for each other repo, each its own job.

## Running agents through T3 Code

For a user who chose T3 Code in step 0, or who asks for it later. In T3 Code,
a coordinator thread can give each of the factory's steps to a child task on
the provider and model you choose per role. Without this section the factory
runs on Claude Code's own agents, as always. `docs/t3-code.md` in the
reference has the role table, and `docs/t3-evidence.md` says which
combinations have been tried.

It covers runs that someone starts in a thread and that run on this machine.
Watching the queue needs a coordinator on Claude. Scheduled runs, and jobs
spread over several machines, stay with Claude Code's own agents.

Steps 2 and 4 need T3's tools, which only a T3 Code thread has. If you are
running anywhere else, finish the install without this section, then tell the
user to start a T3 Code thread in the project's root folder and ask it to follow
this section.

**1. Check.** Ask the user to:

- open the project's root folder as a project in T3 Code, and start the
  coordinator's thread in that folder itself, not in a new worktree. A local
  install isn't in a new worktree at all. Children work in the coordinator's
  folder, `factory/jobs/` lives there, and some providers can't write outside it
- sign in to every provider they want, in T3 Code's own settings. No key or
  sign-in ever goes in `config.json`

The coordinator can be on any provider that has T3's tools. One on Codex in
runtime mode `auto` has no network, so it stops at each step that needs GitHub,
such as opening a PR or merging. Claude has it.

**2. Choose the targets.** In a T3 thread in the project, call
`orchestrator_capabilities` to see the providers, models and options, and ask
the user what each role should run on. Then write `factory/t3-config.json`:

```json
{
  "model_targets": {
    "opus": { "providerInstanceId": "claudeAgent", "model": "claude-opus-5-6", "options": { "effort": "medium" } },
    "sol": { "providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": { "reasoningEffort": "medium" } },
    "sol-high": { "providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": { "reasoningEffort": "high" } }
  },
  "agent_models": {
    "intake": "opus",
    "spec-writer": "opus",
    "builder": "opus",
    "approver": "sol-high"
  },
  "review_routing": {
    "low":    { "code": "sol" },
    "medium": { "code": "sol", "silent-failures": "sol" },
    "high":   { "code": "sol-high", "silent-failures": "sol" }
  },
  "surface_reviewers": {
    "ui": { "ux": "opus", "ui": "opus" },
    "security": { "security": "sol-high" },
    "db": { "db": "sol" }
  },
  "advisory_reviewers": ["silent-failures", "db"]
}
```

It has the keys `factory/cc-config.json` has (step 2, **Models per role**),
and a T3 run reads it instead of that file: the two may give a job different
reviewers and advisory lists. Add `factory/t3-config.json` to what Git keeps
or ignores as the install does `factory/config.json`.

- `model_targets`: names of your choice. Each is a T3 Code provider instance,
  one of its models by its full ID, and `options`: the ones the catalog lists
  for that model, by its names and values. An option left out runs at the
  catalog's default, whatever the coordinator runs at.
- Every entry of `agent_models`, `review_routing` and `surface_reviewers`
  names a target in this file. A name that only `cc-config.json` has is an
  error. All four of `agent_models` need one. The same reviewer
  can have another target at another risk or for a surface.
- `t3_role_needs` (optional): what a role needs in this project beyond its own
  tools, such as `{ "reviewer-code": { "skills": ["our-style"], "mcp": ["docs"] } }`.
  The child checks for each before it starts, and is `blocked` with its name
  when one is missing. Intake can't be given any.

And in `factory/config.json`:

- `execution` (optional, default `"native"`): `"t3"` makes a plain
  `/factory run` stop and point at T3 Code, so no run falls back to the native
  agents unnoticed. `job lease take --native` still starts a native one.
- `t3_max_tasks` (optional, default 6): how many children run at once.
- `t3_wait_hours` (optional, default 4): how long the lease outlives the
  coordinator's last command while children work.

Two things to know when choosing:

- Codex's sandbox stops `agent-browser`, which the `ux` and `ui` reviewers need:
  it can't write where that tool keeps its session locks. Give them a Claude
  target, or ask the user to allow the tool in Codex's own rules
  (`~/.codex/rules/default.rules`), and never edit that file yourself:

  ```
  prefix_rule(
      pattern = ["agent-browser"],
      decision = "allow",
      justification = "Allow agent-browser to launch and control Chrome.",
  )
  ```

  It holds for every Codex session of that user, not only the factory's: they can
  then all drive a browser outside the sandbox without asking.
- Intake needs a provider that runs the guard below. Claude does. Skills are
  read from `.claude/skills` by Claude and from `.agents/skills` by Codex, so a
  skill both need goes in both.

**3. The intake guard.** Intake reads tickets anyone may have written, and T3
can't take tools away from a child. The guard does. It is a hook that somebody
adds by hand to `.claude/settings.json` in the project's root: show the user the
setting in the reference's `docs/t3-code.md` and ask them to add it. Never add it yourself.
In a local install it must not be committed: it would run, and fail, in every
clone without the factory. Step 1 says which settings file to name then. It
runs before every tool call in the project, and only ever refuses a T3 intake.
Without it, intake is `blocked` and never sees a ticket; every other role works.

**4. Verify.** In a T3 thread in the project's root:

```
Use the factory-t3 skill to check this project's T3 setup.
```

It must print `T3 CHECK: PASS` with one line per role. Use a new thread: one that
was open before the install may not list the skill. If a new one doesn't find it
either, `.claude/skills/factory-t3/SKILL.md` (Claude) or
`.agents/skills/factory-t3/SKILL.md` (Codex) is missing, or the thread isn't in
the project's root.

**5. Say so in `AGENTS.md`.** Add to its **Software factory** section: "Agents
run through T3 Code: start a thread in this folder and ask for the `factory-t3`
skill. `/factory run` uses Claude Code's own agents." With `execution` set to
`"t3"`, end it with "and stops unless a native run is asked for."

**Using it.** Ask for the skill in a thread. Without an issue it works through
every open ticket in the queue, `concurrency` jobs at a time, and then ends:

- `Use the factory-t3 skill to run the factory.`
- `Use the factory-t3 skill to run the factory with --watch.` It doesn't end: a
  ticket labeled later starts within a minute or two. `idle_watch_enabled` makes
  the first form do this too. T3 Code has to stay open. After it restarts, ask
  the thread to go on with the run. `Stop watching.` ends the watch and lets
  jobs at work finish.
- `Use the factory-t3 skill to run issue 12.` It runs that one and no other.
- `Use the factory-t3 skill to run a T3 review of job 004-dark-mode.`
- `Stop the factory-t3 run.` It cancels every child, waits until T3 says they
  stopped, and releases the lease.
- `Go on with the factory-t3 run.` In the same thread or a new one, it settles
  what is there before it starts anything.

**When something is wrong:**

| It says | What it means |
| --- | --- |
| `a T3 run needs a T3 Code thread` | This session isn't one. Start it in T3 Code, or use `--native` |
| `this run hasn't read T3's catalog` | The coordinator has to call `orchestrator_capabilities`. If it doesn't have the tool, T3's MCP server isn't connected to the session |
| `T3 CHECK: FAIL` | A role has no target, or its provider, model or option isn't there. Each line says which |
| `STOP ... was blocked` | A child lacked something and changed nothing. Put that right, then start it again |
| `HELD ...` | A child ran on another model, or changed something its role may not. Look at it, then `job t3 discard` |
| `WAIT ...: waiting-approval` | Answer it in the child's thread in T3 Code |
| `Claude has background or scheduled work that this model or setting change would cancel` | T3's own message, to a thread that watches, probably after a change in T3 Code's settings. The watcher still runs. To talk to the thread again, press Stop in the thread, which ends the watcher, then ask it to go on with the run or to stop watching |
| `may have started` | The coordinator died between two steps. The message says how to find out |
| `session t3:... holds the factory's lease` | Another thread runs the factory. Its lease goes stale 20 minutes after its last command, or `t3_wait_hours` after it while its children work |

A T3 job's cost shows as `unknown`, or `(partial)` when Claude Code's own agents
worked on it too: T3 doesn't report what its agents used.

## Updating an install

The factory is already installed and the user wants the reference's latest
version. Some installed files are copied unchanged, and some were tailored to
this project in step 2. Replace the first kind and merge the second: an update
must never lose what the install learned about the project. Read this whole
file first; steps 1 and 2 say which file is which.

**Local or committed.** `git ls-files factory/bin/job` prints the path in a
committed install and nothing in a local one. Keep it as it is, and don't ask
again. In a local install:

- First add any line of step 1's ignore file that is missing.
- Git has no older version to go back to. Before you change a file, copy the
  whole install (without `factory/jobs/`) to a new folder outside the project.
  Compare with that copy when you show a diff, and tell the user where it is.

Only when the user asks to make a committed install local: make that copy, add
step 1's lines to the ignore file, run `git rm -r --cached` on the factory's
files (it leaves them on disk), and take the factory's lines out of
`.gitignore`. Show the user the staged changes, commit, and ask before pushing.
Warn them first: pulling that commit deletes the factory in every other clone,
and so does switching here to a branch that still has the files, and back.

**Before changing anything.** Stop and tell the user if a `/factory run`
session is running, or if `factory/bin/job summary` shows a job mid-stage
(`intake`, `spec`, `build`, `gate`, `review`, `approve` or `merging`): an
update mid-job can change the rules a running job follows. Stop too if
`factory/bin/job lease` shows a lease held by another session: `LEASE: HELD`
with no `(this session)` on its `holder` line. (An install from before the
lease answers `bad arguments`: go on.) Jobs that wait on a
person (`needs-info`, `needs-decision`, `needs-human`, `handoff`, `parked`) are fine. The working tree must
be clean. Stay on the current branch, and never touch `factory/jobs/` or
`.worktrees/`. The update check at the start of a `/factory run`, before any
job has started, doesn't count as a running session: when the user says yes
there, the update can go ahead.

**1. Replace** the files step 1 copies unchanged with the reference's
current version. Resolve the reference's commit once first, as in step 1
(from the URL the user pasted, or from `factory/reference.json`'s `url` and
`branch` when the update started at `/factory run`'s check), and read every
file at that commit. Replace `.claude/skills/factory/SKILL.md`,
`.claude/skills/factory-t3/SKILL.md` and `.agents/skills/factory-t3/SKILL.md`, everything in
`factory/bin/` and `factory/lib/`, `factory/dashboard.html`,
`factory/floor.html`, `factory/floor/` and `factory/assets/`. Add any file in
step 1's list that's missing here (such as `factory/bin/update-check` in an
install from before update checks), and delete any file in `factory/bin/`,
`factory/lib/`, `factory/floor/` or `factory/assets/` that isn't in the list
anymore. An install from before the page was renamed still has the old
`factory/world.html` and `factory/world/`: once `factory/floor.html` and
`factory/floor/` are copied in, delete both, so the install isn't left with
the page under two names. Run step 1's `chmod +x` line again. Don't replace
or delete `factory/reference.json` here: it's rewritten before **4. Verify**.

**2. Merge** the files step 2 tailors. Show the user each merge.

- **Agents** (`.claude/agents/*.md`): diff each one against the reference's
  version. Keep what step 2's **Agents** list says the install adds (the
  project's hot spots, design tokens, users, SQL dialect and script rules,
  escalation rules, and what the project is for); take everything else from
  the reference. Frontmatter follows the reference exactly: the same keys, and
  a `model` only on the agents that have one there. Reviewers have none,
  because `cc-config.json` `review_routing` sets their models. If the project had
  changed a `model:` line in intake's, spec-writer's, builder's or approver's
  frontmatter, move that choice into `agent_models` (with the user's
  agreement) before taking the reference's frontmatter.
- **`factory/config.json`**: keep every value this project set (tracker, code
  host, base branch, `repos`, labels, `protected_paths`, ports, `bash`,
  `branch_format`, `execution`). Add any key the reference has that this file lacks, with
  the reference's value. Merge `prices_usd_per_mtok`: take the reference's
  prices and keep any model this file prices that the reference doesn't. For
  `concurrency` and `max_rounds`, when the
  local value differs from the reference's, show both side by side and ask
  which to keep: the reference's defaults may have moved, or the user may
  have chosen theirs.
- **Model settings from an older `config.json`.** An install from before the
  model settings had their own files holds them in `config.json`, and every
  `job` and `route` command refuses that file until they are moved, naming
  each key. Move them by hand, with the user, as **Models per role** in step 2
  shows:
  - Write `factory/cc-config.json`. Give it a `model_targets` entry for each
    model the old file named (`"opus": { "providerInstanceId": "claudeCode",
    "model": "opus" }`), and one more for each model and effort pair an
    object entry set (`{"model": "opus", "effort": "high"}` becomes a target
    such as `opus-high`). Move `agent_models`, `review_routing`,
    `surface_reviewers` and `advisory_reviewers` there, each entry now the name
    of its target. An old `routing` section is `review_routing`. An
    `agent_models` entry that set only an effort needs a model now: use the
    one in that agent's frontmatter.
  - An install that used T3 Code also gets `factory/t3-config.json`:
    `t3_targets` becomes its `model_targets`, `t3_role_needs` moves there, and
    its `agent_models`, `review_routing` and `surface_reviewers` name the
    target each entry's `t3` named, or `t3_default_reviewer`'s for a reviewer
    entry without one. `advisory_reviewers` is copied.
  - Take all of those keys, and `t3_default_reviewer`, out of `config.json`.
    `execution` stays there.
  - Add both files to `protected_paths`.

  A job routed before the move keeps the reviewers it had, and still finishes.
- **`factory/cc-config.json`** (an install that already has one): keep the
  project's. When its `review_routing` or `surface_reviewers` differ from the
  reference's, show both side by side, targets included, and ask which to
  keep.
- **`factory/checks.sh`** (or `factory/checks/<repo>.sh` in a workspace):
  leave it alone.
- **`AGENTS.md`** (or `CLAUDE.md`): check it against step 2's **`AGENTS.md`**
  list and its **Software factory** section. Add only what's missing, and ask
  before changing anything the user wrote.
- **`.gitignore`** (committed install only) and **labels**: add any line or label
  step 2 lists that isn't there yet (on GitHub, `gh label create` for each
  missing label; on Linear, ask the user to create each label `check-tracker`
  names as missing).
- **T3 Code.** An install from before T3 support gets its files, and nothing
  else changes: write no `t3-config.json` and add no `execution` to its
  `config.json`, and
  mention **Running agents through T3 Code** only if the user asks about other
  providers. Keep the `t3-config.json` of an install that has one.
- **Trackers added since the install.** Linear arrived as a third tracker
  (`"type": "linear"`). It's opt-in: an install on GitHub Issues or Jira keeps
  its `tracker` as it is, and nothing about Linear is added to its
  `config.json`. Mention it to the user only if they ask about trackers.

**3. Optional tools.** For each tool step 2 offers (such as **safe-sqlcmd**):
if it's installed, replace its script but keep what step 2 set for this
project (safe-sqlcmd's `ValidateSet`s and the command form in `AGENTS.md`). If
it isn't installed, tell the user what it does and ask whether they want it;
if so, follow its steps in steps 0 to 3. Never copy a tool's config files into
the project, never read or overwrite ones that already exist outside it, and
never ask the user to paste a password into the chat.

**Record the version.** Rewrite `factory/reference.json` with the URL, branch
and commit this update came from, in the shape step 1 shows. An install
without one gets it now, which is how an install from before update checks
starts getting them. In a single repo, add `factory/reference.json` to
`protected_paths` in `factory/config.json` if it isn't there, as step 2 says.

**4. Verify.** Run all of step 3, including 3.1's `checks.sh` run in a fresh
worktree.

**5. Hand over.** Show the user the diff in three groups: replaced files,
merged files (saying what was kept from this project in each), and config
changes (including `factory/reference.json` and its `protected_paths` entry).
In a committed install, commit on the current branch with a one-line message, and
ask before pushing: jobs branch from `origin/<base_branch>`, so the update only
takes effect there once it's pushed. In a local install the update takes effect
at once. Commit only what step 4 allows for one, in the same way. In a
workspace, skip the commit and push; the workspace isn't a repo.
