<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/assets/opal-logo-on-dark.svg">
  <img src="docs/assets/opal-logo-on-light.svg" alt="Opal" height="64">
</picture>
&emsp;&emsp;
<picture>
  <img src="docs/assets/pngtree-heart-icon-png-image_1486517.png" alt="loves" height="48" style="vertical-align: top; padding-top: 8px;">
</picture>
&emsp;&emsp;
<picture>
  <img src="docs/assets/t3-black-web-icon-192x192.png" alt="T3" height="64">
</picture>

# Software Factory for Claude Code and T3 Code

A software factory that works through your issues, in GitHub Issues, Jira
Cloud or Linear, on code hosted anywhere git runs. Label an issue `factory`, run
`/factory run`, and agents decide whether it's worth building, write a spec,
build it, test it with your own checks, and review it. On GitHub the approver
opens and merges the pull request when it's sure and hands you the rest. On
any other host (Azure DevOps, GitLab, Bitbucket) it hands your team a
finished, reviewed branch to open a PR from, and notices when you merge it.

It runs in either of two apps, from the same install:

- **Claude Code**: `/factory run` runs every step on Claude Code's own agents.
- **[T3 Code](https://github.com/pingdotgg/t3code)**: the `factory-t3` skill
  runs each step as a child task, on the provider and model you choose for it,
  Claude or not.

## Install

### From Claude Code

Open Claude Code in your project and paste:

```text
Install this software factory in this project from the reference repository:

https://github.com/sgvirtzman-ux/opal/tree/main
```

Your agent reads [`INSTALL.md`](INSTALL.md), asks where your issues and your
code live (one repo, or a folder of several clones) and whether agents should
run in Claude Code or T3 Code, copies the skill, agents, scripts and dashboard, fills
`factory/checks.sh` with your project's real test, lint, typecheck and build
commands, tailors the reviewers to your stack, creates the labels, and checks
that `checks.sh` passes on `main`.

Start in the project's root folder, not in a new worktree. The factory's files
stay local by default: Git ignores them, and only a section in `AGENTS.md` is
committed, after you have seen it. The agent asks whether you would rather
commit the whole install, so that your team shares one factory.

### From T3 Code

Open the project's root folder as a project in T3 Code, sign in to the
providers you want in T3 Code's settings, start a thread in that folder (not in
a new worktree), and paste:

```text
Install this software factory in this project from the reference repository,
and set it up to run its agents through T3 Code:

https://github.com/sgvirtzman-ux/opal/tree/main
```

The install is the same as above. The second line of the prompt adds
**Running agents through T3 Code** in [`INSTALL.md`](INSTALL.md): your agent
asks which provider and model each role should run on, and writes them to
`factory/config.json`. One step is yours: add the intake guard, a hook the agent
shows you, to the project's Claude settings. Without it, intake is blocked and
no new ticket starts. Intake has to run on a provider that runs that hook, and
Claude does.

Then check the setup in a new thread. It should print `T3 CHECK: PASS`:

```text
Use the factory-t3 skill to check this project's T3 setup.
```

If the factory is already installed, [update it](#updating) first, then ask for
the T3 setup alone:

```text
Set up the software factory in this project to run its agents through T3 Code,
following INSTALL.md in the reference repository:

https://github.com/sgvirtzman-ux/opal/tree/main
```

### Requirements

You need Claude Code 2.1.257 or later (for a T3 Code run, T3 Code and a sign-in
to each provider you use), `python3` 3.10 or later, and a git
remote you can push to. For GitHub PRs or GitHub Issues you also need an
authenticated [`gh`](https://cli.github.com/); for Jira, an Atlassian API
token; for Linear, a personal API key. If your project has pages, the builder and the UX and UI reviewers also
need the `agent-browser` CLI to look at them.

### Updating

To move an existing install to the latest version, open Claude Code, or a T3
Code thread, where you installed it (the project's root or the workspace
folder, not a new worktree) and paste:

```text
Update the software factory in this project from the reference repository:

https://github.com/sgvirtzman-ux/opal/tree/main
```

Your agent follows **Updating an install** in [`INSTALL.md`](INSTALL.md). It
replaces the files that are the same in every install, merges the ones it
tailored to your project without losing that tailoring, adds any new config
keys and labels, and leaves `checks.sh` alone. It asks before changing a
setting you may have chosen (reviewer routing, concurrency, rounds), or adding
an optional tool. It keeps your T3 Code settings, and doesn't add any to an
install that has none. Run it between jobs, not while a run is working in
either app.

Every run, from `/factory run` or `factory-t3`, checks the reference for a
newer version before it starts the dashboard, and asks whether to update first: yes runs the update above, no
carries on with the install you have. If a job is mid-stage or the working
tree isn't clean, it only says an update is waiting. If it can't reach the
reference, it says so and carries on. An install from before this check has no
version record (`factory/reference.json`), so it says it can't check until you
update it once by hand as shown above.

## The loop

```
issues labeled `factory`
        │
        ▼
intake (fable) ── NEEDS-INFO → asks the author on the issue, waits for a reply
        │         REJECT     → says why on the issue, removes the label
        ▼ ACCEPT, maybe rescoped; rates risk + surfaces
route (script)    picks reviewers and models from config.json
        ▼
spec-writer (opus) → spec.md
        │         optional hold (spec_hold): a spec that lists product decisions waits,
        │         labeled factory:needs-decision, until you approve it or send it back
        ▼
builder (opus) → commits, pushes (GitHub: the factory opens a draft PR)
        ▼            ▲
gate (script) ─FAIL──┤  factory/checks.sh; no reviewer runs on a failing build
        ▼ PASS       │
reviewers ─CHANGES───┘  code (sonnet | opus), + ux & ui on UI changes, + security,
        │                + silent-failures (medium/high risk) and db (advisory, on trial)
        ▼ all PASS
approver (opus) ── APPROVE  → sync with main, gate again, then
                │              GitHub: gh pr merge
                │              git:    push, hand the branch to your team for a PR;
                │                      the factory sees the merge in git history
                │              (Jira, Linear: the issue moves to QA Ready, or your status)
                │              Files (SQL, CSV): on the ticket for your team to run by hand;
                │                      the factory never runs or merges them
                └─ ESCALATE → issue labeled factory:needs-human, with the question
```

A ticket that QA reopens after a factory job finished it (merged, delivered or
rejected) comes back through the factory as a new job, linked to the first:
intake reads the comments that explain the reopen and scopes the job to what's
still wrong. A rejection pulls the `factory` label, so reopening a rejected
ticket and labeling it again is a deliberate second try, and intake builds on
the rejected job's findings instead of redoing them; labeling it again without
a reopen doesn't restart it. A reopened ticket the factory never worked on
stays with its owner: labeled `factory`, it gets a new ticket, linked to it,
that the factory works from instead.

One Claude Code session or T3 Code thread orchestrates every job,
`concurrency` at a time (default 3). Each job gets its own git worktree and branch. All state lives in
`factory/jobs/`, so if the session dies, the next run picks every job back up.

## Commands

### In Claude Code

```
/factory              same as /factory run
/factory run          drain the queue: every open `factory` issue, `concurrency` at a time; also resumes
/factory run --watch  the same, then keep watching for new tickets until you stop it
/factory run <n>      one issue now
/factory stop         stop the run, and its watching, at once
/factory <anything>   talk to the factory: ask about jobs, give feedback, file a feature
```

### In T3 Code

Start a thread in the project's root folder, not in a new worktree, and ask for
the `factory-t3` skill:

| Say | What it does |
| --- | --- |
| `Use the factory-t3 skill to run the factory.` | Drains the queue, like `/factory run` |
| `Use the factory-t3 skill to run the factory with --watch.` | The same, then keeps watching for new tickets; needs a coordinator thread on Claude |
| `Use the factory-t3 skill to run issue 12.` | Runs that issue and no other |
| `Use the factory-t3 skill to run a T3 review of job 004-dark-mode.` | Runs that job's reviewers only |
| `Stop watching.` | Ends the watch; jobs at work finish |
| `Stop the factory-t3 run.` | Cancels every child task and ends the run |
| `Go on with the factory-t3 run.` | Resumes after a stop or a restart, in the same thread or a new one |

Give feedback, or approve a spec, in the same thread in plain words. When a
child task waits for an approval or an answer, give it in that child's thread.

`/factory run` uses Claude Code's own agents even when `factory/t3-config.json`
is there. To
make it stop and point at T3 Code instead, set `"execution": "t3"` in
`factory/config.json`. [`docs/t3-code.md`](docs/t3-code.md) lists what each role
may do in a T3 run.

### In both

You approve by merging the PR on GitHub. To change an escalated PR, tell the
factory what you want, with `/factory` or in the T3 Code thread. To drop a job
that waits on you or on its author, or that is parked, tell the factory to reject it.

Close a ticket or take its `factory` label off while its job runs, and the job
is parked before its next step: it keeps its branch, PR and files but frees its
slot. Reopen or relabel the ticket and `/factory run` picks the job up where it
stopped.

`/factory run` ends when the queue is empty. With `--watch`, or
`idle_watch_enabled: true` in `factory/config.json`, it prints that batch's
summary and keeps watching instead: a ticket you label later starts by itself.
The watcher is a script, so waiting costs next to no tokens, but the session
and the machine (and T3 Code, for a run there) have to stay up. `/factory stop`
ends it. Jobs stopped mid-step keep their stage and resume at the next `/factory run`.

One session runs the factory at a time. It holds a lease
(`factory/jobs/lease.json`), and a second session's `/factory run`, feedback or
spec approval is refused with the name of the session that has it. If a session
dies, its lease goes stale 20 minutes after its last sign of life and the next
`/factory run` takes over. A T3 Code run holds the same lease, so the two never
run at once. While its child tasks work, that lease lasts `t3_wait_hours`
(default 4) after the coordinator's last command.

With `spec_hold` on in `factory/config.json` (it is off by default), a spec
that lists product or business decisions stops before anything is built: the
job waits in `needs-decision`, with the decisions on its ticket. Tell the
factory to approve the spec (`/factory approve the spec for 12`), or tell it
what to change and the spec goes back to the spec writer. Comments on the
ticket never approve a spec; only your words to `/factory`, or
in the T3 Code thread, do.

## What's in here

```
.claude/
  skills/factory/SKILL.md     the orchestrator: queue, concurrency, the pipeline
  skills/factory-t3/SKILL.md  the orchestrator for a T3 Code run
  agents/
    intake.md                 fable    worth building? at what scope? risk + surfaces
    spec-writer.md            opus     spec.md
    builder.md                opus     code, commits, the PR, build.md
    reviewer-code.md          routed   correctness, simplicity, tests
    reviewer-security.md      routed   only when intake flags `security`
    reviewer-ux.md            routed   only when intake flags `ui`
    reviewer-ui.md            routed   only when intake flags `ui`
    reviewer-silent-failures.md routed swallowed errors, hidden failures; medium and high risk
    reviewer-db.md            routed   schema, migrations, queries, data fixes; `db` or files jobs
    approver.md               opus     APPROVE or ESCALATE
.agents/skills/factory-t3/    points Codex and others at the factory-t3 skill
factory/
  config.json                 concurrency, rounds, labels, protected paths, prices
  cc-config.json              which model runs each role, for Claude Code's own agents
  checks.sh                   your repo's checks (the installer fills it in)
  bin/job                     the only writer of job.json; refuses illegal moves; merges
  bin/gate                    runs checks.sh in a job's worktree → round-N/checks.md
  bin/route                   risk + surfaces → the job's reviewers and models
  bin/dashboard               serves dashboard.html on 127.0.0.1; every run starts it
  bin/update-check            is the reference newer than this install? /factory run asks first
  bin/t3-guard                the hook that limits what intake can do in a T3 Code run
  bin/lockcheck               did an edit to the agent files touch a locked guardrail? only the eval loop runs it
  reference.json              the reference URL, branch and commit installed (the installer writes it)
  lib/tracker.py              GitHub Issues, Jira Cloud or Linear: the queue, comments, labels
  lib/codehost.py             GitHub PRs or plain git: how a job's change reaches main
  lib/workspace.py            one repo, or a workspace of several: where each job builds
  lib/t3.py                   T3 Code runs: targets, briefs, attempts and their results
  lib/shell.py                which bash runs the checks (Git Bash on Windows, never WSL)
  lib/deliverables.py         files a job hands over instead of code: SQL scripts, data
  lib/patches.py              the diffs kept in a job's folder: what each round judged, what landed
  dashboard.html              Opal, the board
  floor.html                  Opal Works, the same jobs as an island to watch (read-only)
  floor/                      its scripts: data, world state, the alarm, sound, settings, the art and the cast, the demo
  assets/                     Opal's mark and wordmark (SVG), favicon and bundled Inter font
tools/safe-sqlcmd/            read-only SQL Server query helper that never prints credentials
docs/t3-code.md               running the agents through T3 Code: roles, limits, what was tested
docs/t3-evidence.md           what live T3 Code runs showed
docs/assets/                  Opal logo lockups for this README (light and dark themes); floor/ has Opal Works screenshots
examples/jobs/                finished jobs from a real run
tests/                        end-to-end suites against fake Jira, Linear, gh and git hosts (python3 tests/run_all.py)
INSTALL.md                    instructions for the installing agent
DESIGN.md                     how it works and why
```

[`DESIGN.md`](DESIGN.md) explains each decision. "routed" means the model comes
from `factory/cc-config.json`: `review_routing` picks the code and silent-failure
reviewers' per risk, and `surface_reviewers` picks the UX, UI, security and db
reviewers'. The `fable` and `opus` shown for intake, spec-writer, builder and
approver are their frontmatter defaults, which `agent_models` in
`factory/cc-config.json` can override. Each entry names a target in that
file's `model_targets`: a model and, if you set one, an effort level
(`"opus-high": { "providerInstanceId": "claudeCode", "model": "opus", "options": { "effort": "high" } }`), which needs
Claude Code 2.1.329 or later. A run through T3 Code reads
`factory/t3-config.json` instead, which has the same keys. Reviewers in `advisory_reviewers` are on trial: they review every
round, but their CHANGES don't send a job back or block approval, and the
approver records whether each of their findings held up. Take a reviewer off
that list to give it a veto.

## One repo or a workspace of many

Install the factory in a repo and it builds that repo. Install it in a folder
that holds several clones, such as the folder you clone all your company's
repos into, and it builds in all of them from one session:

- `repos` in `factory/config.json` lists them, each with a one-line
  description and its own base branch, code host and checks script
  (`factory/checks/<repo>.sh`).
- Intake picks the repo for each issue by reading the descriptions and the
  code; a `factory:<repo>` label on the issue overrides it. A job builds in one
  repo. When an issue spans repos, intake keeps the main repo's part, and the
  factory files a ticket for each other repo, labeled `factory:<repo>` and
  linked to the original. Each ticket becomes its own job. A part that depends
  on the first job's change gets the `factory` label only once that change is
  far enough along: when its branch is ready for a PR, for a low or medium
  risk job in git mode, or when it merges (`release_splits_at_handoff` in
  `config.json`).
- Worktrees live in the workspace's `.worktrees/<repo>/<job-number>`, so nothing is
  installed into, committed to or changed in any repo. Jobs in different repos
  run side by side up to `concurrency`.
- On the dashboard, each job card carries its repo's color, as a stripe down
  its left edge and on the repo's name. Repos take colors in the order
  `repos` lists them; give one a `"color"` (any CSS color, such as
  `"#ffd166"`) to pick its own.

## When the deliverable isn't code

Some tickets need a change no agent may make: a schema change or a data fix in
a live database. Intake marks those `DELIVERABLE: files` (or `both`, when code
changes too). The builder writes SQL scripts or data files, in run order with
rollbacks, to the job's `deliverables/` folder; they're never committed. The
gate checks them, the reviewers read them, and on approval the factory
attaches them to the Jira or Linear ticket (or posts them in a comment on a
GitHub issue) for your team to review and run by hand. To change them, comment on the
ticket and tell the factory with `/factory` to pick up the comments
(`job feedback <n> --from-issue`). Close the ticket once they've run, and the
factory finishes the job. A `both` job's PR waits for your team too: the
factory never merges a change that needs a script run first.

## Where code lives: GitHub or plain git

`codehost` in `factory/config.json` picks how a job ends. Branches, worktrees,
pushes and syncing with `main` are plain git in both modes.

- **GitHub** (`"type": "github"`): the factory opens a draft PR for each job,
  marks it ready, and merges it with `gh pr merge` when the approver approves.
  When the base branch has a merge queue, the job waits in `merging` and keeps
  its branch until GitHub merges the PR, and a later run finishes it.
- **Plain git** (`"type": "git"`): no hosting API at all, so it works on Azure
  DevOps, GitLab, Bitbucket or anything else. When the approver approves, the
  factory syncs the branch with `main`, runs the checks again, pushes it, and
  tells the issue it's ready for a pull request, with a one-click "create PR"
  link if you set `pr_url`. Your team opens the PR and merges it with your
  normal reviewers and branch policies. The factory checks git history for the
  merge: merge commits and rebase merges are detected automatically; for a
  squash merge, tell the factory it's merged (`job merged`). Review comments
  from the PR can go back to the factory as feedback.

## Where issues live: GitHub Issues, Jira or Linear

`tracker` in `factory/config.json` picks where issues live.

- **GitHub Issues**: a PR says `Closes #12`, so merging it closes the issue. In
  git mode the factory closes the issue itself when it sees the merge. Reopen
  an issue that's still labeled `factory` and the factory takes it up again.
- **Jira Cloud**: the factory follows your workflow the way your team would.
  It picks up issues labeled `factory` in your ready status (for example
  `Sprint Ready`), moves each one to `In Progress` when intake accepts it, and
  to `QA Ready` when its work merges, with a comment saying how. If you
  reject a job after it started, the issue goes back to `Sprint Ready`. When
  QA moves a finished ticket to `Reopened` (`reopened_status`), the factory
  takes it up again. It
  reads and writes through the REST API with an API token, posts its decisions
  as comments, and puts the issue key in each PR's title (`PROJ-12: ...`) so a
  Jira integration for your code host can link them. Issue ids look like `PROJ-12` everywhere:
  `/factory run PROJ-12`.
  Opt in to `tracker.team_dashboard`, and each ticket also carries its job's stage and state for a dashboard your team shares.
  Add its `heartbeat_url`, and a running factory also tells that dashboard it is alive, so a stopped one doesn't look stuck.
- **Linear**: the same hand-offs on a Linear team's workflow (`Todo` →
  `In Progress` → `In Review`, or your states), through Linear's GraphQL API
  with a personal API key. Comments and descriptions are Markdown both ways.
  You create the factory's labels in Linear once; `check-tracker` names any
  that are missing. Linear moves an issue to any state directly, so there's no
  path to configure, and with `subtasks` the factory tracks each job on a
  sub-issue. Deliverable files are uploaded and attached to the issue. A
  reopen needs a `reopened_status` state; without one, the factory doesn't
  notice reopens. Issue ids look like `ENG-12`: `/factory run ENG-12`.

## Reading live data: safe-sqlcmd

`tools/safe-sqlcmd/safe-sqlcmd.ps1` is a PowerShell wrapper around `sqlcmd`
for the read-only queries agents run once you approve them (or without asking,
in environments `AGENTS.md` lists as open). It runs a `.sql` file against one
named database and writes pipe-delimited, UTF-8 output to a file, without the
server, user or password ever landing in the transcript:

```powershell
.\tools\safe-sqlcmd\safe-sqlcmd.ps1 -Environment prod -Target orders -SqlFile .\q1.sql -OutFile .\q1.txt
```

- Connection settings live in `env-config.<env>.json`, one per environment,
  read from `%USERPROFILE%\.nna` by default (`-ConfigDir` to change it), so
  they sit outside every repo. The two files in `tools/safe-sqlcmd/` are
  templates: copy them there, fill in the password, and never commit a real one.
- Each config names a user, a password, `encrypt` and `trustServerCertificate`,
  and a `server` and `database` for each target (`orders`, `products`). Use a
  login that can only read.
- The password reaches `sqlcmd` through `SQLCMDPASSWORD` for that one process
  and is removed afterwards. The script prints only `env=<env> db=<database>`
  and a row count, and a missing config lists the environments by file name,
  never contents.
- It exits non-zero on any SQL error, times out after 15 minutes
  (`-QueryTimeoutSeconds`), and strips `sqlcmd`'s dashed header line.

The installer offers it when agents need to read SQL Server, copies the
script, sets its environments and databases, puts placeholder configs in the
config folder for you to add the password to, and names it in `AGENTS.md`
with one exact command form. Every environment that needs approval gets an
`ask` rule on that form in Claude Code's project settings, so Claude Code prompts
before each call, even one an agent makes against its instructions:

```json
{ "permissions": { "ask": [
  "Bash(powershell -NoProfile -ExecutionPolicy Bypass -File tools/safe-sqlcmd/safe-sqlcmd.ps1 -Environment prod:*)"
] } }
```

It needs PowerShell and `sqlcmd` on the machine that runs the agents. To add
an environment or database later, add a config file or a `databases` entry and
the matching name to the script's `ValidateSet`.

## Dashboard

A run starts it for you and prints the address, normally
<http://127.0.0.1:8000/dashboard.html>. A run through T3 Code starts it with
`--detach`: it stops after 12 hours without a visitor, or when T3 ends the
coordinator's session, and the run starts it again. To start it yourself:

```bash
factory/bin/dashboard
```

It serves the `factory/` folder on 127.0.0.1 only, so job files never reach
your network; `dashboard_port` in `config.json` changes the port. Opened
straight from disk, the page can't read the jobs and says so. Each job is a card with its issue
and PR, a row of gate and review chips per round, its risk, tokens and cost, and
time. Click a card to read every file the job wrote; each one opens with a
short summary of what happened in that step. The board's **Factory Floor** link opens
[Opal Works](#opal-works), the same jobs as an island to watch.

Finished jobs don't pile up in Done forever. `done_compact_days` in
`config.json` (default 3) shrinks a card to its top row, title and links that
many days after the job ended, and `done_hide_days` (default 7) takes it off
the board, with a count of hidden jobs at the foot of the column. Hiding only
affects the board: the job's folder stays in `factory/jobs/` and its cost
still counts in the total. Set either to `null` to turn it off. A rejected job
never got built, so its card is compact from the start; click it to read why.

To see the example jobs, copy `examples/jobs/` to `factory/jobs/` first. They
ended in October 2026, so set `done_hide_days` to `null` to see the finished ones.

Cost is the API-equivalent price of each job's agents, read from Claude Code's
transcripts. On a subscription plan it shows where the spend goes, not what
you're billed. Each job also records its token count: the input, output and
cache-write tokens of its agents, every model counted even when it has no
price. Cache reads are left out of the count, though they are priced in the
cost. The pages and `job summary` show both, as `14.4k tokens / $1.23`.
Jobs from before the count was recorded show their cost alone. T3 Code doesn't
report what its agents used, so a T3 job's cost shows as `unknown`, or
`(partial)` when Claude Code's own agents worked on it too.

### Opal Works

![Opal Works: the island, with a job in every district](docs/assets/floor/overview.jpg)

The board's **Factory Floor** link opens Opal Works, a second, read-only view of the
same jobs, made to be watched; normally
<http://127.0.0.1:8000/floor.html>. It is an island with a district
per stage, where each job is a product on the line and each agent is a robot
who comes on shift when its stage starts. A code job is a crystal cut into a
gem, with a facet lit for every stage it clears; a files job is a canister.
The spec is drawn at the Drafting Table, and the gate's checks run under the
arch of the Control Gate. In the Inspection Station, reviewers stand at lens
stations around a turntable, and their verdicts land as
the board's chips: a check for PASS, a wrench for CHANGES, a dashed outline for
a reviewer on trial. A failed gate bounces the product back to its bench, and
a reviewer's CHANGES sends it back over the rework rail with a patch for the
round. When a job merges, the crew that worked on it gather at the quay and it
leaves by boat. People appear only where a human is involved. The faint
counter above each unfinished product shows its cost and its token count in
turn, 30 seconds each, every product switching together; a job with no count
shows its cost. Hover or focus a product to see its journey; click it for the
card's details. The Product Forge
and the Inspection Station keep one bay per concurrent job (`concurrency` in
`config.json`). If more jobs are at one of those stages than it has bays, the
rest wait in a row of small products on the ground in front of it, with a
count, and each takes a bay as one comes free. Click a district's name to list
the jobs there.

A job that needs a human is an accident on the factory floor, one per cause: a
locked vault at the bench when the builder is blocked (a key sign when it asks
for live data), a short circuit at the Control Gate, a jam at the Inspection Station when
the review rounds run out, a fork in the line when the approver hands you the
call, a dropped crate at the loading dock when the merge fails. A siren
follows (a slowly turning cone of light and a shift in the island's color,
never a strobe), and a rescue cart carries the product to the Alarm Bay. There
the alarm settles to one slow beacon pulse per waiting job, for as long as it
waits; the top left of the page says which jobs wait, why, and what the
board's card would tell you to do (click that list's heading to fold it away;
the heading goes on counting them). When you give feedback, reject the job or
merge its PR, the operator walks in and the island goes calm again. A job
that is ready for a PR or a hand-off waits on its own pad with a courier and
no alarm. If the page can't read the factory (the server stopped), the lights
go down and a lantern says why; they come back when it can.

**The cameras** are bottom left. **Map view** (`M`) is the whole island.
**Tour** (`T`) moves in on whatever just happened and returns to the overview;
an escalation always takes it. **Follow** (`F`) stays with one job: the one
you opened or pointed at, or whichever moved last. `Esc` closes what is open,
then goes back to the map.

You can also move the camera by hand. Turn the wheel or pinch to zoom in on
the point under the pointer, drag to move the view, and double-click (or
double-tap) a product or a district to move in on it. From the keyboard, `+`
and `-` zoom and the arrow keys move the view. Map view holds the view you
moved to until `M` or `Esc`. In Tour, the next shot takes the camera back. In
Follow, moving the camera by hand switches to Map view. The view is not
remembered between visits, and a wall display (`?kiosk=1`) has no camera to
move by hand.

**Sound** is off until you turn it on (bottom right, or `S`), and silent until
your first click or key press even then, so the siren can never sound on page
load. Every sound is synthesized in the page, with no audio files: a stamp, the
gate's chime and its buzz, a merge chime, a six-note jingle when a job sails,
and the siren, which is quiet, lasts six seconds and then stops for as long as
the job waits. A conveyor hum, quieter still, is a setting of its own.

**Menu** (top right, or `?`) has the settings, a legend of every shape on the
island, and the keys. No status is a color alone: a check is PASS, a wrench
CHANGES, an X a failed gate, a dashed outline a reviewer on trial, and each
cause of an escalation has its own sign. **Items** (`I`) lists every job with
its stage, round, verdicts, tokens and cost, and works with no canvas at all. `Tab`
walks the jobs on the island, then the controls; `Enter` opens the job in
focus. What just happened runs along the foot of the page in plain words, and
is read to a screen reader one sentence at a time, never faster than one every
three seconds. If your system asks for reduced motion (or you tick **Less
motion**), nothing shakes or bursts, the camera cuts instead of travelling and
the crews stand at their posts; the page still says everything.

The URL can set how the page opens, and wins over what was chosen last time
(choices made on the page are remembered in the browser, never in
`config.json`):

| Parameter | What it does |
| --- | --- |
| `?demo=1` | A scripted demo instead of your jobs, with a DEMO tag: it plays every case in turn. `&seed=<n>` repeats a run, `&speed=<x>` runs it faster, `&at=<seconds>` starts it there, `&freeze=<seconds>` holds one moment still. |
| `?kiosk=1` | A wall display: no status line, links or menu, the camera in Tour, the pointer and the controls hidden after three idle seconds, fullscreen on the first click. |
| `?camera=overview\|tour\|follow` | The camera to start with. |
| `?sound=1` | Sound on (still silent until the first click or key). |
| `?quality=auto\|high\|low` | `auto`, the default, draws everything and gives up particles, then glow, then resolution when frames come slowly, and takes them back when it can. `high` always draws everything; `low` never draws glow and keeps particles few. |
| `?debug=1` | A panel that can force a demo job to any stage or cause, add a demo job of any scenario, raise or lower the demo's concurrency (how many bays the island keeps), play any event or sound, cut the power, hold the demo's clock, and show the frame rate, the quality level and the floor's state. |

For a wall TV: `floor.html?kiosk=1`, or `floor.html?kiosk=1&sound=1` if the
room wants to hear the siren. Click the page once after it loads: that takes
it fullscreen and, with sound on, is what lets the browser play it.

More views: [the Menu and its legend](docs/assets/floor/menu.jpg),
[a live escalation, siren on](docs/assets/floor/siren.jpg),
[a job's panel with the Follow camera](docs/assets/floor/follow.jpg),
[a files job on the Hand-off Pad](docs/assets/floor/handoff.jpg),
[a stage the page doesn't know](docs/assets/floor/unknown-stage.jpg),
[the power out](docs/assets/floor/outage.jpg),
[the Items list](docs/assets/floor/items.jpg) and
[kiosk mode](docs/assets/floor/kiosk.jpg).

## The example jobs

They come from a test run on a small private calculator repo, with
`concurrency: 2` and every agent on Haiku to keep it cheap.

- **001-add-a-subtract-function**: low risk, no UI, so only the code reviewer
  ran. Approved and merged through its PR.
- **002-show-a-history-of**: a UI change, so the UX and UI reviewers ran too.
  Merged.
- **003-add-multiply-divide-power**: intake cut an oversized "scientific
  calculator" issue down to three functions. The gate failed round 1 because
  the builder edited a protected test file, and the job went to a human after
  three rounds. That run listed `tests/test_calc.py` in `protected_paths`;
  this job is why `INSTALL.md` now says not to protect tests.
- **005-add-a-crypto-miner**: rejected at intake.

## Cost and safety

- It opens and merges real PRs and runs on your Claude plan, or in T3 Code on
  the plan of each provider you chose. Start with
  `concurrency: 1` and read every PR until you trust it.
- Intake runs on Fable once per issue, unless `agent_models` or a T3 target says
  otherwise. Depending on your plan, Fable can bill
  to usage credits rather than your plan's included usage.
- Only issues labeled `factory` run. On GitHub, only people with triage or
  write access can add labels. On Jira, anyone who can edit an issue can, so
  check who has the project's Edit Issues permission before you turn it on.
  On Linear, any member of the team can.
  Issue text reaches the agents as quoted data, never as their instructions.
- The factory pushes only its jobs' own branches (`factory/<job-id>` unless
  you set `branch_format`) and never deploys. On GitHub it
  merges only through `gh pr merge`; in git mode it never merges at all.
- Agents never write to a live database (one with real or shared data), and
  never read one until you approve the exact queries, except read-only queries in environments your `AGENTS.md` lists
  as open, such as dev and test. Production and staging always need your
  approval. A job that needs that data stops and asks.

## License

[GPLv3](LICENSE). You can use, modify and share this code, and any version you
distribute must also be released under GPLv3.
