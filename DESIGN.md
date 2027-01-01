# Design

How the factory works, and why it's built this way. The source is small
enough to read in one sitting: two skills, ten agents, a few scripts, seven
small modules (tracker, code host, workspace, deliverables, patches, routing,
T3 Code) and a config file.

## The idea

A software factory turns a queue of requests into merged code with a fixed
pipeline. Scripts handle the deterministic stages, such as running the tests,
moving state and merging. Agents do the judgment in between: whether a request
is worth building, what exactly to build, the code itself, and whether it's
good. Each stage leaves a file behind, so you can see what happened and why.
Every step's file opens with a `## Summary` of three to five bullets, so a human can
skim a job on the dashboard and read the detail only where it matters.

## Pieces

| Piece | File | Job |
|---|---|---|
| Queue | Issues labeled `factory`, in GitHub Issues, Jira Cloud or Linear | What to build. Anyone can file an issue; the label decides what runs. |
| Tracker | `factory/lib/tracker.py` | The only code that talks to the issue tracker: the queue, issue text, comments, labels, and the hand-off after a merge. |
| Code host | `factory/lib/codehost.py` | The only code that knows where the repo is hosted: GitHub PRs, or plain git with a hand-off to the team. |
| Workspace | `factory/lib/workspace.py` | Which repos the factory builds: the one it lives in, or several clones in the folder it lives in. |
| Deliverables | `factory/lib/deliverables.py` | Files a job hands over instead of, or as well as, code: SQL scripts and data the team runs by hand. |
| Patches | `factory/lib/patches.py` | The diffs kept in a job's folder: what each round was judged on, and what landed. |
| Orchestrator | `.claude/skills/factory/SKILL.md` | The session that runs `/factory`. Starts jobs, spawns agents, calls the scripts. Writes nothing itself. |
| T3 coordinator | `.claude/skills/factory-t3/SKILL.md`, `factory/lib/t3.py` | The same steps with each agent as a T3 Code child task, on the provider and model `t3-config.json` gives its role. |
| Routing | `factory/lib/routing.py` | Which model each role gets: `cc-config.json` for Claude Code's own agents, `t3-config.json` for T3 Code child tasks. |
| Agents | `.claude/agents/*.md` | One file per role. Each reads files, writes exactly one file, and replies with one line. |
| State | `factory/jobs/<job-id>/` | `job.json`, its history in `events.jsonl`, plus every agent's file. Gitignored, local to the machine running the factory. |
| Spine | `factory/bin/job`, `gate`, `route` | Deterministic. `job` is the only writer of `job.json` and refuses illegal moves. |
| Checks | `factory/checks.sh` | The repo's test, lint, typecheck and build commands. The only repo-specific script. |
| Exit | the PR, or files on the ticket | A code job ends as a PR that closes its issue; merging it is the approval. A files job ends as files on the ticket; the team runs them and closes it. |

## Pipeline

```
intake (fable*)    → ACCEPT (scope possibly changed) | NEEDS-INFO | REJECT, posted as an issue comment
route (script)     → reviewers + models from risk/surfaces via config.json
worktree           → the job's branch (factory/<job-id> by default) from origin/main
spec-writer (opus*) → spec.md; with spec_hold on, one that lists product decisions waits in
                     needs-decision (label factory:needs-decision) for you to approve or send back
builder (opus*)    → commits and pushes; on GitHub the factory opens the draft PR
gate (script)      → checks.sh; FAIL → builder gets the log, no reviewers spawned
reviewers (routed) → parallel, WAIT FOR ALL; CHANGES → builder → gate → reviewers (max rounds);
                     advisory reviewers' CHANGES don't send the job back
approver (opus*)   → APPROVE: sync origin/main, gate, then gh pr merge (github)
                              or push and hand the branch to the team (git)
                     ESCALATE: PR ready, decision as PR comment, label factory:needs-human
* frontmatter default; cc-config.json agent_models overrides it (and can set effort)
```

`stage` in `job.json` is one of `intake`, `needs-info`, `spec`,
`needs-decision`, `build`, `gate`, `review`, `approve`, `merging`,
`needs-human`, `handoff`, `parked`, `merged`, `delivered`, `rejected`.
The legal moves are in `TRANSITIONS` at the top of `factory/bin/job`.

## Decisions

**Issues are the queue; you trigger the run.** `/factory run` drains every open
`factory` issue. Nothing runs in GitHub Actions, and nothing runs on a schedule
unless you set one up: the factory runs on your machine, on your Claude plan,
when you start it. `/factory run --watch` keeps the run you started going after
the queue drains, with a script polling for new tickets, until you stop it. The
lighter alternative is a plain `/factory run` from `/loop`, cron or CI, which
drains the queue and exits. An issue can't
start a Claude Code session by itself, and keeping it local means your
worktrees, dev servers and dashboard are right there.

**The tracker is pluggable.** Issues can live in GitHub Issues, Jira Cloud or
Linear, and `tracker` in `config.json` picks one. Everything the
factory needs from a tracker is a handful of calls in `factory/lib/tracker.py`:
list the queue, read an issue and its comments, comment, add and remove a
label, file an issue, and hand an issue off after its PR merges. Every adapter
returns issues in one shape, so `factory/bin/job` doesn't know which it's
using. GitHub Issues closes an issue through the PR's `Closes #n`. On Jira
the factory walks the team's own workflow: it takes issues from
`ready_status`, moves them to `start_status` when intake accepts, and to
`merged_status` with a comment linking the PR when the PR merges, since a
merged change usually goes to QA rather than straight to Done. Rejecting a
started job puts the issue back in `ready_status`, unless a person has moved
it since. Each hand-off
is one direct move, and a move the workflow refuses is a warning, not a
failure: the job's state lives in `factory/jobs/`, not in Jira's status. Branches, PRs and merges stay
with the code host either way. The Jira adapter uses the REST API v3 with
Python's standard library, so there's still nothing to install. Jira's rich
text is Atlassian Document Format (ADF), so the adapter converts the Markdown
subset the agents write (headings, lists, quotes, code, bold, links) to ADF and
flattens ADF back to text for `issue.md`. Factory comments carry a comment
property, Jira's version of GitHub's hidden `<!-- factory -->` marker, so a
reply from the author can be told apart from the factory's own question.

Linear makes the same hand-offs as Jira: Jira and Linear share them in one
`Workflow` class, and only the calls underneath differ. The Linear adapter
uses Linear's GraphQL API with a personal API key, again with nothing to
install. Linear needs less than Jira. Descriptions and comments are Markdown
both ways, so there's nothing to convert. Any state can move to any other, so
each hand-off is one move with no path to walk. A sub-issue is an issue with a
parent, in the same workflow, so sub-issue mode (`tracker.subtasks`) takes the
issue's states as its defaults. Three things work differently, each a choice:

- **How the factory knows its own comments.** Linear keeps no hidden metadata
  on a comment. A factory comment is therefore one from the factory's own
  account that opens with the `### Factory` heading every factory comment
  already carries, and the adapter refuses to post one without it. This is
  the fallback the Jira adapter uses when a site drops comment properties.
- **Labels.** Linear labels are things that must exist, and the adapter never
  creates one. Labels are part of a team's vocabulary, so the operator makes
  them, and `check-tracker` fails until they all exist.
- **Reopens.** These need `reopened_status`. The queue decides from a cheap
  per-issue flag whether to fetch an issue's history. On Linear, that flag can
  only come from the issue's state, so with no reopened state, nothing reads
  as reopened. A flag that guessed would either miss reopens without a word
  or refile every new issue.

A file a job delivers is uploaded to Linear's storage through a signed URL,
then attached to the issue.

**Git is the interface; a PR API is optional.** A pull request isn't a git
feature: every host has its own PR API. The factory needs one only to open and
merge PRs itself, so `codehost` makes it optional. In `github` mode it does,
through `gh`. In `git` mode it uses nothing but git, so it works on Azure
DevOps, GitLab, Bitbucket or a bare server. It needs no host token, and the
team's branch policies keep working because people open and complete the PR
exactly as they always have. The job ends in `handoff`: the branch is synced
with the base, gated again and pushed, the issue says it's ready, and the job
waits without holding a slot. The factory then watches git, not the host: a
merge commit or fast-forward contains the handed-off commit, which
`git merge-base --is-ancestor` settles exactly, and a rebase merge keeps each
commit's changes, which `git log --cherry-mark` matches. A squash merge
rewrites the change into one new commit that git can't trace back reliably,
so `job merged` marks it by hand. PR creation moved from the builder into
`factory/bin/job` for the same reason: no agent needs to know which host
you use.

**A reopened ticket is a new job.** QA tests what merged and sometimes sends it
back: on Jira or Linear by moving the ticket to `reopened_status`, on GitHub
by reopening the issue. If the ticket is still labeled `factory`, the queue
lists it again and `job create` starts a new job for it, linked to the
finished one by `reopen_of`. It isn't another round of the old job because by
then there is nothing left to resume: the old branch is merged and deleted,
the PR is closed, and the base has moved on, so the fix needs a new branch
from the current base and a new PR anyway. The old job stays `merged`, an
honest record of what shipped, what it cost and when, and how often work
comes back becomes something you can count. The fix is a different piece of
work, too. It's usually narrower than the ticket (QA passed seven checks and
failed one), so it goes back through intake, which scopes it to what the
comments say is still wrong, can ask when they don't say, and can reject a
reopen that isn't a code problem; the spec then tests the fix and that what
worked still does. `issue.md` tells intake the ticket was reopened and points
at the earlier job's files.

The factory takes over a reopened ticket only when one of its own jobs worked
on it. A ticket people built, reopened and labeled `factory`, belongs to its
owner: its history, assignee and QA trail are theirs, and the factory's work
on it should be its own ticket. So `job create` files a new ticket for the
reopen, linked to the original (Jira's `link_type`, Linear's `related`
relation; on GitHub, the body names it), labeled for the queue, and quoting the original's description and the
trusted comments that say why it was reopened. It takes the `factory` label
off the original and comments there naming the new ticket, then starts the
job on the new one. That comment is also the record a retry looks for, so a
failure part way never files two. What counts as a
reopen is "reopened after the latest job started": the tracker reports when
(Jira's changelog, Linear's issue history, GitHub's issue events), and each job records the reopen it
was started for, so a ticket that sits in `Reopened` while its fix is built
isn't picked up twice. A rejected job counts as finished too. The rejection
pulled the `factory` label, so a ticket that's reopened after it and labeled
again is a deliberate second try, and the new job's notes send intake to the
rejected job's reasons and findings. Labeling it again without a new reopen
doesn't restart it, including when the rejection itself moved the ticket back
to `reopened_status`: the job records that move (`put_back`) so it isn't
mistaken for QA's. A parked job that resumes after its ticket was reopened
records that reopen there too, since it's what brought the job back, not new
work. Before a job is finished, a reopen is feedback on the same
job instead (`job feedback --from-issue`): its branch is still open. The
one muddy case is git mode's squash merge, which git can't see: a handed-off
job's ticket can be merged, tested and reopened while the factory still
thinks it's waiting for a PR. The queue flags that line and asks; once a
person marks it merged, the merge leaves the ticket in `Reopened` rather than
moving it to `merged_status` and undoing QA's call, and the reopen becomes a
new job. The reason for a reopen is usually in a QA engineer's comment, so
`tracker.trusted_commenters` reaches `issue.md` and intake's questions as well
as `job feedback --from-issue`, and `job create` names anyone whose comments it
left out.

**One factory can serve many repos.** Work tracked in one place (a Jira
project or a Linear team, say) often lands in several repos. Installing a factory per repo
would mean several queues fighting over one label, and an install in every
repo. Instead the factory can live in the folder that holds the clones, with
the repos listed in `config.json`. Each job still builds in exactly one repo:
intake chooses it, because it already reads the code to judge scope, and a
`factory:<repo>` label overrides it when a person knows better. The choice is
a `REPO:` line in `intake.md`, checked against the list before anything is
created. Worktrees go in the workspace's `.worktrees/<repo>/<job-number>`,
outside the repos, so the factory never writes to a repo except through its
own job branches. They're named after the job's number (`003`) rather than its
full id, because a workspace path is already deep and a long title's slug can
push a repo's build output past Windows' 260-character path limit. Each repo's checks script lives in the workspace too, so
no branch can edit the checks it's judged by. The agents are told their
worktree, repo and base in every prompt's header, which `job header` prints,
so they work the same in either layout. One repo per job keeps state, the gate
and merge detection simple. An issue that spans repos is cut to its main repo,
which is what intake already does with any issue too big for one PR. The rest
isn't left as a note for someone to act on: intake writes a brief per other
repo under `## Other repos`, and when the job is accepted, `job advance` files
each brief as its own ticket, labeled `factory:<repo>` so its intake doesn't
have to guess the repo. Each ticket then runs as an ordinary job. That keeps one repo per job
and still sees the whole issue built. A brief marked `WAITS: yes` (it builds
on the first job's change) is filed without the `factory` label, and the
factory adds it later. For a high risk job that's at the merge. For a low or
medium risk job in git mode (`release_splits_at_handoff`) it's at handoff,
once the branch has passed the gate and every review and only the team's PR
is left, because waiting days for a PR to merge would hold up work whose
contract is already settled. If that change then goes back for feedback or
is rejected, the early tickets get a comment and the operator a warning.
Pausing a job that's already running is left to a person, who knows whether
the change matters to it. `WAITS: merge` is for dependencies that really need
the merge, such as a package that's only published then. A split ticket's job never splits
again, so two repos can't keep handing work back and forth. Filing is best effort:
a ticket that can't be filed is a warning and a line on the issue, never a
reason to stop the job that's already accepted.

**Some deliverables aren't code.** A ticket that needs a schema change or a
data fix in a live database can't end as a merge: no agent writes to a live
database, so the change has to be a script a person reviews and runs. intake
marks such a job `DELIVERABLE: files`, or `both` when code changes with it,
and the builder writes the scripts and data to the job folder's
`deliverables/`, never to the repo. They're files rather than commits because
they don't belong in the repo's history (a one-off backfill, an export) and
because git isn't how they reach the database: a person is. Everything else
stays the same pipeline, so a script gets a spec, a gate and reviewers like
code does. The gate checks names, types and sizes, and for a `files` job that
the branch is untouched; it records a digest of the files and snapshots them
into the round's folder. `job merge` refuses to hand over files whose digest
isn't the one the last round reviewed, so what reaches the team is exactly
what was approved. The hand-off goes where the team already looks: Jira and
Linear get the files as attachments (`-v2` and so on after a round of feedback), and
GitHub Issues, which has no attachment API, gets them as code blocks in the
comment. The factory never merges a job with files, `both` included, because
the code may need the script run first; a person runs one and merges the
other. A `files` job is done when the ticket closes (`delivered`), which
`job queue` notices; `job delivered` marks it by hand. Feedback can come as
comments on the ticket: `job feedback --from-issue` quotes the ones since the
factory's last comment, from the author, the operator and
`tracker.trusted_commenters`, so the trust boundary on issue text stays where
it was. Those quotes approve no live data query; only the operator's own
feedback can.

**One orchestrator for every job.** The session running `/factory run` starts up
to `concurrency` jobs and spawns every agent as a background subagent. There
are no per-job orchestrators to coordinate. Its context stays small because
agents reply with one line and the scripts print one line; the detail lives in
files the next agent reads. Claude Code allows 20 concurrent subagents per
session by default, which covers three jobs with six reviewers each.

A lease, `factory/jobs/lease.json`, keeps it to one: `/factory run` takes it,
and a second session is refused while it is fresh. The holder is the Claude
Code session id. There is no process to check for life, because the
orchestrator has none that lasts as long as the run: it exists only in turns,
between which background agents and a watcher work. So the lease has a
heartbeat, refreshed by the session's own `job` commands and by `job watch`,
and another session may take it over 20 minutes after the last one. The
commands that start or move jobs check it too, so a session that lost its lease
while a laptop slept can't move jobs its successor is running.

**Fable at the door, once.** Intake is the only Fable call per job. It decides
whether the issue is worth building, rewrites the scope when the issue is too
big or vague, and asks the author when only they can answer. Its decision goes
on the issue as a comment; the issue body stays as written. Questions go to
the author before a spec exists, so the spec writer never stalls on one.
When the author answers, intake runs again on a fresh `issue.md`. The factory
keeps the earlier decision as `intake-<k>.md` and the issue text it was based
on as `issue-<k>.md`, so a past intake can be replayed on what it saw; a
failure to keep `issue-<k>.md` only warns.

**Short comments, full record.** A ticket or PR comment carries only an
agent's `## Summary`, plus intake's `## Scope` on ACCEPT, its `## Questions`
on NEEDS-INFO, or the approver's `## For the human` on an escalation.
Reasoning, acceptance criteria and review detail stay in the job folder, where
the dashboard shows them.

**Risk routes the work, a script does the routing.** Intake rates risk (`low`,
`medium`, `high`) and surfaces (`ui`, `security`, `db`). `factory/bin/route`
looks them up in `config.json`:

| | code review | silent failures | ux | ui | security | db |
|---|---|---|---|---|---|---|
| low | Sonnet | | | | | |
| medium | Sonnet | Sonnet | | | | |
| high | Opus | Sonnet | | | | |
| + `ui` surface | | | Sonnet | Sonnet | | |
| + `security` surface | | | | | Opus | |
| + `db` surface | | | | | | Opus |

A job that delivers files (`files` or `both`) always gets the `db` surface
(`deliverable_surfaces`), whatever intake wrote: the scripts it hands over run
against live data.

Intake, spec-writer, builder and approver run on their frontmatter model
(Fable for intake, Opus for the rest) unless `cc-config.json` `agent_models`
names a target for it; an agent it doesn't list keeps its frontmatter model. The
orchestrator asks `factory/bin/job model <agent>` before each spawn. A
reviewer key in `agent_models` is ignored with a warning: reviewers' models
come from `review_routing` and `surface_reviewers`.

**Model settings live apart from `config.json`, in one file per kind of
run.** `cc-config.json` is read by a run on Claude Code's own agents,
`t3-config.json` by a run through T3 Code, and neither run reads the other's.
Both have the same keys. `model_targets` names the targets, each
`{"providerInstanceId", "model", "options"}`, and every entry of
`agent_models`, `review_routing` and `surface_reviewers` is the name of a
target in the same file. One file used to hold both kinds, with a native
model, an effort and a T3 target side by side in each entry, and a default
for the reviewers that named no T3 target; two files with one shape are
easier to read, and each can be checked whole. In `cc-config.json` a target's
provider is `claudeCode`, its model one of Claude Code's short names (the
Agent tool can't pin a version, so a full model ID would promise what no run
delivers), and its only option `effort`. A `config.json` that still holds the
old keys is refused, naming each one and where it goes: reading both layouts
would keep the old parsing alive for good.

The kind of a run is its lease's. With no lease, as when a person routes a job
by hand, it is the kind `config.json` `execution` makes a run by default, and
`route --native` or `--t3` names it outright.

**A routed job belongs to the kind of run that routed it.** The two files may
give the same job different reviewers and advisory lists, so a job holds one
kind's routing, not both: a T3 run's has `agents.kind` `t3` and its resolved
targets in `agents.t3`; a native run's has neither, as before. A run of the
other kind starts none of the job's agents and says why. `factory/bin/route
<job>` under that run's lease moves the job: its reviewers become the ones
that run's file gives, which is logged as a `rerouted` event with the
reviewers before and after. A move is refused while an agent of the job is at
work, and only ever happens on that command, so a job's reviewers never change
under it. Earlier rounds' verdicts stay; the next round uses the new
reviewers, and the builder starts afresh, since a session of one kind can't be
resumed in the other. In intake, which ends with a routing, either kind may
work on a job. A job routed before the files were split holds native models
and, for the reviewers that had one, T3 targets: it is a native run's, and a
T3 run's too when every reviewer has a target.

A target sets effort. `effort` is one of `low`, `medium`, `high`, `xhigh`
and `max`. The orchestrator asks `factory/bin/job effort <agent>`
before each spawn of the four pipeline agents. For reviewers, `route` records
the effort of each reviewer whose target sets one in `job.json` `agents.effort`,
beside the models in `agents.reviewers`, and a surface entry replaces the risk
entry for the same reviewer whole. No effort means Claude Code's default.
Effort is passed only on a fresh spawn: a builder resumed with `SendMessage`
keeps the effort it was spawned with until the next spawn.

A low-risk change with no UI runs one Sonnet reviewer. Routing is visible in
one file and changes without touching a prompt: the reviewers' frontmatter
names no model, so config can't be contradicted by a stale default.

**New reviewers start on trial.** Every reviewer is a veto: the approver wants
every review PASS, so each one added makes a clean round less likely and sends
more jobs to a human. A reviewer in `advisory_reviewers` (silent-failures and
db, to start) reviews every round and the round waits for it, but its CHANGES
neither send the job back nor block approval. The builder fixes its findings
only when the fix is small and in scope. The approver checks each finding
against the code and records it under `## Advisory findings` as confirmed,
partly or not, and still escalates for a confirmed one that would lose data or
hide a failure where money, access or data is at stake. Those records are the
evidence for taking a reviewer off the list and giving it a veto.

**Scripts decide whether it works.** The gate runs `checks.sh` before any
reviewer is spawned, and again after syncing with `main` before the merge.
A failing build goes straight back to the builder with the log. The gate runs
the main checkout's copy of `checks.sh`, so a branch can't edit the checks it
is judged by. It fails any branch that modifies or deletes a file under
`protected_paths`: the factory's own checks and config. Tests aren't
protected, since features have to update them; the code reviewer fails any
test that was weakened, skipped or special-cased to pass. The
builder also has a `Stop` hook in its frontmatter (Claude Code runs it as
`SubagentStop`) that runs the checks before it finishes,
as a nudge; the gate is still what decides. Checks runs in one worktree take
turns on a lock, so the hook, the builder's `gate --try` and the
orchestrator's gate never break each other's install step. A run that times
out waiting reports `GATE: BUSY`, which the orchestrator reruns without
spending a round. A lock error other than another run holding the lock stops
the gate with exit 2, and is judged neither FAIL nor BUSY.

**Agents judge what scripts can't.** Reviewers don't re-run the test suite;
they read the diff for correctness, scope, security, UX and visual fit.

**A PR per issue, merged through the host.** Merging locally breaks when the
main checkout is dirty or busy, and it would bypass branch policies. On GitHub
the factory merges with `gh pr merge`; in git mode your team merges through
its own PR. Either way branch protection, required checks and the PR history
all apply, and your main checkout is never touched. Before merging, the branch is synced with `main` and
gated again, because another job may have merged since it was tested.
Review, approval and the merge are bound to the commit the round's gate
checked: a branch that has moved since goes to `needs-human` instead. The
base sync is the only commit the factory adds after it, and on GitHub the
merge goes through only while the PR's head is the commit the factory pushed.
When the base branch has a merge queue, the job waits in `merging` and keeps
its branch until GitHub reports the PR merged, and a later run finishes it.

**You approve by merging.** The approver approves what it would merge itself
and escalates the rest with a specific question; the issue is labeled
`factory:needs-human`. On GitHub an approved PR merges, and an escalated one is
ready for you: merge it to approve. In git mode every finished job is a branch
for your team's PR. Either way, tell the factory what to change with
`/factory <anything>`: your words go to the builder as `feedback-<k>.md` and
the job runs another round. To drop a job that waits on you or on its author,
or that is parked, tell the factory to reject it: the reason goes on the
issue, its PR closes or its branch is deleted, and the job moves to Done.

**A product decision can stop a job before it's built, if you ask for that.**
The approver escalates a change that rests on a product or business decision,
but only after the build, the gate and the reviews are paid for. `spec_hold`
in `config.json` moves that question to before the build. It is off by
default, and then nothing changes. With it on, a spec that lists such
decisions under `## Decisions needed` waits in `needs-decision`: the
decisions go on the ticket, the issue is labeled `factory:needs-decision`, no
round starts and the job holds no slot. Only product decisions hold a job there.
The spec writer's routine technical calls stay under `## Assumptions`, and a
spec without the section goes straight to the builder, so the hold costs
nothing on ordinary work. You answer through `/factory`: approve the spec, or
send it back with your words as `feedback-<k>.md`, and the spec writer writes
a new one (the spec you saw is kept as `spec-<m>.md`). Comments on the ticket
never approve a spec. The approval is tied to the file: `job approve-spec`
records who approved, when, and `spec.md`'s sha256 in `job.json`, and the
approver's prompt carries `job spec-approval`'s verdict on it. While the hash
still matches, the decisions the spec listed are settled and the approver
doesn't escalate on them again; if `spec.md` changed after the approval, it
counts for nothing, and a product decision the spec never listed is still the
approver's to escalate.

**State is files, so runs resume.** Every fact the orchestrator needs is in
`factory/jobs/`. If the session dies or compacts, a fresh `/factory run` reads
the queue and resumes every job from its stage.

**Intake → spec can be run again.** That move does the most outside
`job.json`: it makes a worktree, comments, moves the ticket and files split
tickets, and any of them can fail or be cut off. So the worktree comes first
(after the sub-task, whose key names the branch): it's the step most likely to
fail, and until it's there nothing has been announced. A retry reuses the
job's own worktree (the job's path, on the job's branch), or its branch alone
when every commit on it is on the base already. Any other branch, worktree or
folder in the way is a conflict, a worktree that is locked or has lost its
folder included: the move stops, says what is in the way and leaves it alone,
since it may be someone's work. What was said on the ticket is remembered in
`job.json`, saved right after each post: `accept_posted` for the ACCEPT comment
and `splits_noted` for the list of split tickets, which are themselves saved
one by one. A saved flag works the same on every tracker, where searching the
comments for an earlier one wouldn't. The move to the in-progress status has
no flag, because repeating it does no harm. Linking a split ticket and moving
it to its ready status aren't repeated, because someone may have started on it
since: when an attempt stopped before they were done, the retry prints a warning
that names the ticket and what to do by hand.

**Cleanup removes only the job's own worktree.** A job can finish without ever
having made one: intake → spec stopped on a conflict, or never ran, and the job
was then rejected. Its path is in `job.json` all the same, and what is there may
be someone's work. So cleanup goes by the same rule as the retry: it removes a
worktree, uncommitted files included, and deletes the local branch only when git
lists the job's path on the job's branch. Anything else stays as it is, with a
warning. A failed removal is tried again on each `job queue` only while git still
lists the worktree. Git can drop its record and still leave part of the folder,
and after that it can't remove the rest, so the branch is deleted at once and
the warning says to delete the folder by hand.

**A job whose ticket leaves the queue is parked.** Closing a ticket or taking
its `factory` label off mid-job says "not now", but not whether the work
should be thrown away. So the job moves to `parked`: it gives up its slot and
keeps everything else (round, reviews, PR, branch, worktree, files), and
`parked` in `job.json` records the stage it stopped in, why (`ticket closed`
or `label removed`) and when. Once the ticket is open and labeled again it goes
back to that stage, through the same slot check as any other start; dropping it
is a person's call, with `job reject`. Two rules keep this safe:

- **Absence from the queue listing isn't proof.** The listing stops at 200
  tickets, and on Jira and Linear a person can move a ticket to a status it
  doesn't cover. So the factory reads the ticket itself, and only a ticket seen
  closed or unlabeled parks a job. One that can't be read changes nothing but
  a warning, and work that is already merged ends in `merged`, since the merge
  is often what closed the ticket.
- **A slot is freed only when no agent is on the job.** The scripts can't see
  agents. `job advance` and `job merge` run between an agent's steps, so they
  check there and park the job instead of moving it. A job whose session died
  reaches no boundary, so `/factory run` starts with `job queue --park`, which
  the orchestrator runs only while it has no agent running. Every other queue
  read reports the job and leaves it.

**Cost is measured per job.** Claude Code writes each subagent's transcript,
with model and token counts per message, to
`~/.claude/projects/<project>/<session>/subagents/`. Every factory prompt
starts with the job's folder, so `factory/bin/job` sums the transcripts that
name it and prices them with `prices_usd_per_mtok`. A transcript Claude Code
has deleted counts from the job's own copy, in `transcripts/` (below), so a job
that waits for weeks keeps its figures. The prompt is the transcript's first
user line, so lines Claude Code writes before it (such as queued-command
attachments) are skipped, and a transcript that can't be read that way belongs
to no job instead of stopping the factory. The estimate is best-effort: usage
rows that are malformed and transcripts that can't be read are left out with a
warning, which lowers the figure until a later sync can read them, and if the
estimate itself fails, the job keeps its previous figures and its command goes
on. The figure is the API-equivalent cost of the job's agents; on a
subscription it shows relative spend, not your bill. The same pass records
`tokens` in `job.json`: the input, output and cache-write tokens of those
messages, each message once, with a model that has no price still counted.
Cache reads are left out of the count, though they are priced in the cost. A
`job.json` keeps the count it was last synced with, so a finished job synced
before cache reads were left out keeps its larger count until it is synced
again. It also records `usage_by_agent`: for each agent (`intake`,
`spec-writer`, `builder`, `approver`, `reviewer-<r>`) its `spawns`, `tokens`,
`cost_usd` and `seconds`, so the effect of a change to one agent can be
measured on that agent. A spawn is a transcript, and its seconds run from the
first entry to the last, so for a builder resumed in a later round they include
the wait in between. The parts add up to the job's totals; their costs aren't
rounded to the cent. Which agent a transcript is of comes from the
`agent-<id>.meta.json` Claude Code keeps beside it (`agentType`); one that
doesn't say counts under `unknown`. Tokens are the like-for-like measure across
models and plans, so the pages and `job summary` show both. The orchestrator's
own tokens are still unattributed to any job. The transcript format isn't a
documented interface, so a Claude Code update could break this.

**T3 Code runs the agents, not the factory.** Claude Code's Agent tool runs
only Claude. T3 Code can start a child task on any provider, so a T3 thread can
be the orchestrator instead (`docs/t3-code.md`). Everything deterministic
stays in the scripts: Python can't call T3's tools, so the coordinator passes
their results to `job t3`, which decides what they mean. Four things follow
from T3 being a separate system that can lose, delay or repeat a message:

- An attempt is saved before its child is launched, and its id is the launch's
  request id and part of the child's thread name. After a crash the child can
  be found, so a second one is never started on a guess.
- A child writes in its own `attempts/<id>/`. Only `job t3 update` puts the file
  where the rest of the factory reads it, and only while the attempt is the
  current one. A late or cancelled child can't change a round.
- A child is trusted for its judgment and nothing else. Which model ran comes
  from T3, what was changed from the disk, and what intake was refused from the
  guard's log.
- The lease belongs to the T3 thread. A child has a thread of its own, so it
  can't renew or take the lease. A coordinator's turn ends while its children
  work, and T3 then closes its session with every process in it. So no process
  keeps the lease: open attempts do, for `t3_wait_hours` after its last command.

A role that can't run is an error, never a reason to use another model or to
leave a reviewer out.

**A job records what replaying it needs.** Grading the factory on past jobs
means putting a repo back the way an agent saw it, after the branch is merged
and deleted. So `factory/bin/job` saves these in `job.json`:

- `intake_sha`: the commit checked out in the repo intake reads, when the job
  was created. `intake_dirty` is `true` when tracked files there had
  uncommitted changes, so the commit alone isn't what intake read. Untracked
  and ignored files don't count. In a workspace, where intake picks the repo,
  both are maps with one entry per repo in `repos`.
- `base_sha`: the commit the job's branch starts from, which is where
  `origin/<base>` was when the worktree was made.
- `provenance`: a list with one record per agent spawned, so a result can be
  tied to the config and prompt behind it. The orchestrator runs `factory/bin/job
  spawned <id> <agent>` right before each fresh spawn; a `SendMessage` resume
  adds none, since it keeps the prompt and model of its spawn. A record has the
  `agent`, `round` and `t`; the `model` and `effort` the factory resolved
  (`agent_models`, or the routing in `job.json` `agents` for a reviewer), `null`
  when the frontmatter or Claude Code's default decides; `agent_sha256`,
  `config_sha256`, `models_sha256` and `skill_sha256`, the hashes of the agent's file,
  `config.json`, the model config of the run's kind (`cc-config.json` or
  `t3-config.json`; a record from before they existed has no such hash) and `SKILL.md`; and `factory_commit`, the commit checked out in
  the folder that holds `factory/`, with `factory_dirty` `true` when any of the
  three files isn't as that commit has it. In a local install no commit has
  them, so it is always `true`, and the hashes say what ran. A workspace folder that isn't a git
  repo has `null` for both. An intake spawn's record, and its `spawn` event,
  also have `intake_sha` and `intake_dirty`, in the shape above, read again
  right before that spawn. Intake can run more than once (after a question to
  the author, a park or a respawn), so to find the commit an attempt read, look
  on that attempt's intake record or event (a T3 attempt's record also has `t3`: its
  attempt id, target, options and the hash of its brief); the top-level values are from
  `job create`. A record or event from before these two were added has neither,
  which means unknown: for such a job only the top-level values exist, and they
  are the first attempt's.
- `reference_patch`: the commits `reference.patch` (below) is between, as
  `<old>..<new>`, or `unavailable`, with why in `reference_patch_reason`.
- `escalated_head`: the gated commit (`COMMIT` in the round's `checks.md`) when
  the job last moved to `needs-human`, or `null` when no gate had run.
  `merged_head`: the head of the branch as it merged. That's `pushed_head` when
  the factory merged it, the PR's head on GitHub when a person did, and in git
  mode the commit git matched, with commits a person added when git shows them;
  `null` when none of that can be told.
  `changed_since_escalation`: for a job merged out of `needs-human`, whether the
  branch got new commits after `escalated_head`, merges of the base left out, or
  `null` when git can't tell, as when the branch was rewritten since.
- `merged_commits`: every commit that landed with the job, from the range in
  `reference_patch`; `null` when that's `unavailable`. A job without them, one
  merged before they were recorded included, is looked up in git once, when
  there's a revert to match, and gets an empty list if git can't tell.
- `reverted`: the `sha` of the commit that reverted the job's work, and `t`,
  when the factory saw it. Each `job queue` that isn't a `--peek` looks for one
  on the base branch for 30 days after a job merged: a commit whose message says
  `This reverts commit <sha>`, as `git revert` and GitHub's Revert button write
  it, where `<sha>` is one of `merged_commits`, `merged_head` or `pushed_head`.
  It's saved once and never cleared, and the queue's output doesn't mention it.
  A commit among `merged_commits` that undoes an earlier one doesn't count. When
  `reference_patch` is `unavailable`, as after a squash merge of several commits,
  git can't tie the commit that landed to the job, so its revert usually isn't
  seen.
- `reopened_by`: the ids of the jobs started because this one's ticket was
  reopened, the other side of their `reopen_of`.
- `outcome`: how the job turned out, judged by what people did with it (below).

It also keeps the diffs themselves, since the branch they're on is deleted:

- `round-<N>/diff.patch`: what the round's reviewers and the approver judged,
  from the merge-base with `origin/<base>` to the `COMMIT` in `checks.md`. The
  gate writes it beside `checks.md`, on PASS and FAIL, and `gate --merge` writes
  `merge-diff.patch` beside `merge-checks.md`. The gate's output and
  `checks.md` don't mention it.
- `reference.patch`: what was accepted. At `handoff` it's the branch as handed
  over. At `merged` it's replaced by what landed on the base branch: the merge
  commit against its first parent, a rebase merge's commits, matched by their
  changes, or for a fast-forward everything since the base it was handed over
  on (`unavailable` when the base was merged into the branch after that, since
  git can't tell the two apart). Commits a person added to the branch before
  merging it count, but after a rebase merge or a fast-forward git shows them
  only while the branch is still on `origin`. When git can't tell what landed,
  as after a squash merge, there's no file and `reference_patch` says so.

Each patch starts with a line `DIFF <old>..<new>`, the two commits it's
between, which `git apply` skips. Apply it on `<old>`: that isn't `base_sha` any
more once the base was merged into the branch. A patch over 5 MB isn't cut
short: its file holds `git diff --stat` instead, after a first line that starts
`PATCH TOO LARGE` and gives the size, and then the `DIFF` line. A job that
delivers only files has no patches; `round-<N>/deliverables/` is its record.

And it keeps `transcripts/`, the only record of what each agent read, ran and
reasoned, because Claude Code deletes its own copies after `cleanupPeriodDays`
(30 by default). Each time a job finishes or starts to wait on someone,
`factory/bin/job` copies in every subagent transcript the job's cost counts,
found by the same `Job folder:` match, as `agent-<id>.jsonl.gz`, and whatever
Claude Code keeps beside it under the same `agent-<id>` name as it is. A later
finish adds new transcripts and refreshes ones that grew, and none is deleted.
The bytes are copied unread: their format is Claude Code's, not the factory's,
and it can change.

`build.md` and `decision.md` are overwritten by later rounds, so
`factory/bin/job` also keeps a byte-for-byte copy of each, named for the round:

- `build-<N>.md`: `build.md` as round N's reviewers and approver got it, copied
  on `build → gate`.
- `decision-<N>.md`: what the approver decided in round N, copied on
  `approve → merging` and `approve → needs-human`, the only moves that act on
  the approver's own decision. An escalation the factory wrote (a blocked
  builder, a failed gate, a failed merge) is never copied, so when a merge fails
  after an APPROVE, `decision.md` holds the factory's reason and
  `decision-<N>.md` still holds the APPROVE.

They sit beside the originals and not in `round-<N>/`, because the approver is
told to read every `round-*/` folder: an earlier decision there would give away
the answer when the job is replayed. A copy that fails only warns, and none is
left for that round.

A job for a reopened ticket records its own values. None of this decides
anything: a field that can't be read is `null` (`reference_patch` is
`unavailable`), a patch, transcript or copy that can't be written is left out,
each with a warning, and the move goes on. Jobs from before a field or a copy
existed don't have it, so a reader takes a missing one, like `null`, as unknown.

**Every finished job gets a label for how it turned out.** Grading intake and
the approver on past jobs needs to know what people did with their decisions.
`outcome` in `job.json` says it in one word:

| Label | The job |
| --- | --- |
| `clean-merge` | merged with no feedback and no escalation |
| `merged-after-feedback` | merged after feedback, but never escalated |
| `escalated-merged-as-is` | merged out of `needs-human` with no new round and no new commits but merges of the base |
| `escalated-changed` | escalated, then merged after a feedback round or new commits |
| `rejected-by-intake`, `rejected-by-human` | was rejected; by a human when there's a `rejection.md` |
| `delivered` | delivered files the team ran |
| `reverted` | was merged, and its work reverted on the base branch (`reverted`), whatever else happened |
| `reopened` | was merged or delivered, and its ticket reopened (`reopened_by`), whatever came before |
| `pending` | isn't finished |

The factory derives it when a job finishes, whichever command finished it, and
again when its ticket is reopened or its work reverted; `job outcome <id>` does
the same on request, such as for jobs from before the label existed. When a job
was merged out of `needs-human` and nothing says whether it was changed first
(an older job, or a branch that was squashed and deleted in git mode), it gets
no label but a warning, since a guess would be worse than a gap. `job label
<id> <label>` sets one by hand, with a note on stdin, and no derived label
replaces it. `source` says which it is: `derived` or `operator`.

**The guardrails in the agent files are marked.** An eval loop that tunes the
agents' prompts and is scored on agreeing with past outcomes could learn to
weaken a guardrail, by escalating less often, say. So the parts of
`.claude/agents/*.md` it must not change sit between `<!-- eval:locked id=<id>
-->` and `<!-- /eval:locked -->` lines: what the agent may write, the rules on
live databases, the trust boundary on issue text, intake's risk and surface
definitions, the approver's conditions and must-escalate list, and the formats
scripts parse. A file's output template is locked whole, because a marker
inside its code block would be copied into the agent's file. The frontmatter is
locked without markers. `factory/bin/lockcheck <before> <after>`, or `--ref
<git-ref>` against the working tree, exits 1 and names the file and block when
any of that differs. Only the eval loop runs it. The gate doesn't, since people
still change guardrails through ordinary jobs and review.

**Two pages to look at it, and no new writers.** The board
(`factory/dashboard.html`) is for running the factory; Opal Works
(`factory/floor.html`) is for watching it. Both are static pages, served on
localhost by `factory/bin/dashboard`, that poll the files the factory already
writes: the `jobs/` listing, each `job.json`, a round's files, `config.json`.
Neither writes anything. `factory/bin/job` appends each job's `events.jsonl`
(below) every time it saves `job.json`, but the pages don't read it yet, so
the floor page works out what happened by comparing one poll with the last,
and it draws only what the files can prove: a job's stage, round, gate result,
verdicts and why it needs a human. It shows no backlog, no progress bar and
nothing from before it was opened.
What a viewer chooses (the camera, sound, quality) is kept in their browser,
not in `config.json`, which is the factory's and protected. The page is drawn
and its sounds are synthesized in code, with no build step, no library and no
network, so it installs by copying files like everything else.

**Each job keeps an event log.** `job.json` holds only where a job stands now,
so `factory/bin/job`'s `save()`, its only writer, also appends what each save
changed to `factory/jobs/<job-id>/events.jsonl`, one compact JSON line per
event, after the new `job.json` is in place: `created`, `baseline`, `rerouted`, `spawn`,
`gate`, `verdict`, `pr`, `stage`, `reverted` and `outcome`. Every line has `v`
(1), `t` (UTC, milliseconds), `job`, `event`, and the job's `stage`, `round`
and `cost_usd` after it. A `stage` line to `needs-human` names its `cause`
(`builder-blocked`, `gate-failed`, `rounds-exhausted`, `off-gated-commit`,
`reviewer-failed`, `approver`, `merge-failed`); one back to `build` after
feedback, or back to `spec` for a held spec, names the `feedback` file; one to
`parked` has its `reason` (`ticket closed` or `label removed`); the one from
`intake` to `spec` has the `base_sha`, and the `created` line the `intake_sha`,
as in `job.json`; a `spawn` line has the fields of its `provenance` record; a
`rerouted` line, for a job moved to the other kind of run, has the `kind`,
`reviewers` and `advisory` list it moved `from` and `to`; an
`outcome` line, one each time the label changes, has the `label` and its
`source`; a `reverted` line has the `sha`; `merged` or `delivered` marked by
hand has `manual: true`. Lines hold ids, fixed values, numbers, the issue title
and the PR URL, never free text. A failed append only warns, and the move is
saved all the same. To read it:

- No file means no history. A `baseline` first line means the history starts
  partway through the job.
- Parse only complete lines, ending in `\n`, and skip any line that doesn't
  parse. Ignore event types and fields you don't know; `v` changes only for a
  breaking change.
- A `stage` line whose `from` doesn't match the previous line's `stage` means
  a line is missing; the newer line's core fields are still correct.
- Within a job, line order decides. `t` is for merging several jobs into one
  timeline.
- `factory/bin/dashboard` serves the file like every other job file, with no
  `Range` support, so fetch it whole each time.

**A team can see every factory's jobs through Jira.** The two pages above show
one machine's jobs. With `tracker.team_dashboard` set (Jira only, off by
default), the factory also writes each job's state to the ticket the job is
tracked on, where a separate team dashboard reads it: the stage, as an option
of a single-select custom field, and an issue property (`opal.factory.job`
unless `property` names another) holding this JSON:

| Field | Value |
| --- | --- |
| `format` | `1` |
| `factory` | `team_dashboard.factory` from `config.json` |
| `updated` | UTC time of the write, `2026-12-20T18:04:05Z` |
| `job` | job id |
| `repo` | the workspace repo the job builds in, or null |
| `kind` | `code`, `files` or `both` |
| `stage`, `round`, `round_limit` | from `job.json` |
| `risk` | intake's risk if it's a key of `review_routing` in the model config that routed the job, otherwise null |
| `surfaces` | intake's surfaces that are keys of `surface_reviewers`; `[]` when none |
| `gate` | `PASS`, `FAIL` or null |
| `reviews` | routed reviewer → `PASS`, `CHANGES`, `pending` or `invalid` |
| `cause` | null unless the stage is `needs-human`; then `builder-blocked`, `gate-failed`, `rounds-exhausted`, `merge-failed`, `approver` or `unknown` |
| `cost_usd`, `tokens` | from `job.json`, null if not recorded; both absent with `include_cost: false` |
| `started`, `ended` | from `job.json` |
| `pr_url` | the PR's URL, or null |

`save()` and `job sync` only note that a job is due a write. The writes happen
once the command has released its job locks, so a slow Jira never holds up
another command, and each shows the job as `job.json` holds it then. `job
merge` also writes `merging` before its sync and gate, which can take minutes.
To read the property:

- `format` is the contract with the team dashboard repo. It goes up on any
  breaking change.
- `ended` is also set while a job waits on a person, so it doesn't mean the job
  is finished. `stage` says that.
- `cause` is `unknown` for causes outside the list, such as `off-gated-commit`
  and `reviewer-failed`.
- With `tracker.subtasks`, the parent ticket keeps the last state from before
  the sub-task opened. For each `factory` and `job`, take the property with the
  newest `updated`.
- Issue text, the text of specs, reviews and decisions, check logs, the names
  and contents of deliverables, and the worktree's path are never sent. The
  property is built field by field from the table, and values that come from
  files agents wrote are checked against the ones the factory knows.
- A failed write only warns, and is not retried. The next stage change or
  `job sync` writes the current state again, so a property can be behind.

**A running factory tells the team floor it is alive.** Tickets say nothing
when a factory crashes or is stopped, and Jira can't carry a heartbeat: that
would be a write to every ticket every minute. So with
`tracker.team_dashboard.heartbeat_url` set (off by default), the session that
holds the lease posts to the team floor's reader directly:

```
POST <heartbeat_url>
x-api-key: <OPAL_HEARTBEAT_KEY, from the environment>
content-type: application/json

{"factory": "<team_dashboard.factory>", "format": 1, "at": "2026-12-20T18:00:00Z", "stopped": false}
```

- It rides on the lease. `job lease take` sends one, `job watch` sends one
  every 50 seconds whatever `queue_poll_seconds` is, and the holder's other
  commands send one when none went out in the last 30 seconds, after their
  work is done and their job locks are released. `job lease release` sends the
  last one, with `"stopped": true`. A session that doesn't hold the lease sends
  none. The reader calls a factory offline 3 minutes after its last heartbeat,
  so a lost call or two changes nothing.
- A crashed run sends no `stopped`: the reader's 3 minutes cover that. So does
  a run that lost its lease to another session, whose heartbeats take over.
- One try, a 5-second timeout, no retries, redirects not followed (the key
  would go with them). A failure is a warning, once per kind for each run:
  `factory/jobs/heartbeat.json` holds which kinds this run has warned of and
  when the last heartbeat went out, and `job lease release` removes it.
- The key is read from the environment for each call and put in one header. It
  is in no file, warning or ticket; a key a header can't carry is refused
  without being printed.

## Guardrails

- Only issues labeled `factory` run, so the label is the trust boundary. On
  GitHub, labels need triage or write access. On Jira, the Edit Issues
  permission is enough to add one, so the boundary is only as tight as that
  permission. On Linear, any member of the team can add one. A Jira workflow
  status that only a restricted group can move issues into would be a tighter
  gate; it isn't built yet.
- Issue text reaches agents as quoted data in `issue.md`, with comments only
  from the issue's author (the reporter on Jira, the creator on Linear), the factory's operator and
  the accounts in `tracker.trusted_commenters`. It is never part of a prompt. Intake, which reads it first, has no shell.
- Agents push only their job's own branch. On GitHub only `factory/bin/job
  merge` merges, through `gh pr merge`; in git mode the factory never merges.
  The factory never deploys.
- What ships is what was reviewed. Approval and `job merge` require the
  branch to be at the commit the round's gate checked, plus at most the
  factory's own merge of the base, which is gated again. Any other commit,
  or a round with no gated commit on record, sends the job to `needs-human`
  with nothing pushed or merged. On GitHub the merge names the pushed commit
  (`--match-head-commit`), so a PR whose head moved after the push doesn't
  merge; in git mode the hand-off comment gives the reviewed commit.
- No agent writes to a live database (one that real or shared data lives
  in), and none reads one without a human's approval
  of the exact queries, except read-only queries in the environments the
  install's `AGENTS.md` lists as open (often dev and test). Production,
  staging and unlisted environments always need approval. An agent that needs live data escalates with a live data request;
  the approval comes back as `/factory` feedback, saved in the job folder.
  The prompts say so, and INSTALL adds a Claude Code `ask` permission rule
  for each tool that queries a live database, so a slip still stops at a prompt.
- A change to a live database is delivered as files a person reviews and
  runs; the factory never runs them, and never merges a job that has them.
  Reads aren't handed over the same way: a ticket about real records is
  investigated by the builder itself, with approved read-only queries, and its
  findings go on the ticket with the repair.
- One PR per issue; at most `max_rounds` build rounds per job before a human
  is asked.

## Origins

This is a modified version of ZazenCodes' "Software Factory for Claude Code
(v2)", from
<https://github.com/zazencodes/zazencodes-season-3/tree/main/src/software-factory-claude-code-v2>,
released under GPLv3. Modified in November 2026.
