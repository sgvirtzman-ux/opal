# T3 Code evidence

What was seen when Opal's steps ran through T3 Code, and what was not. Every run
used a disposable private repository. Thread and session ids are shown as short
hashes, or left out.

Environment: T3 Code server 0.1.18 on Windows 10, Claude Code 2.1.358, Python
3.14.2, coordinators in runtime mode `auto`. Dates: 30 and 31 December 2026 (UTC).

## Reproduce it

```bash
python tests/t3/make_fixture.py <new folder> --remote <an empty disposable repo>
python tests/t3/seed_job.py <that folder> buggy --tag alpha     # a gated job whose review should say CHANGES
python tests/t3/probe_env.py <worktree> <job folder> --write    # identities as hashes, and what can be written
python tests/t3/beat.py <file> 12                                # does a background process outlive its turn?
```

Start a T3 thread whose own folder is the fixture. Then have it call
`orchestrator_capabilities` and `delegate_task`, and end its turn.

## Tested combinations

What ran through `job t3` with a coordinator following the skill, on Windows, in runtime
mode `auto`. "Accepted" counts results Opal took. Anything the catalog offers can be
selected, and what isn't here is untested.

| Coordinator | Worker | Roles accepted | Didn't work |
| --- | --- | --- | --- |
| Claude Sonnet 5.6 | Claude Opus 5.6 | intake 8, spec 7, builder 11, UX 2, UI 2 | intake without the guard's hook: `blocked`, as intended |
| Claude Sonnet 5.6 | Codex GPT-6.2 Sol | code 17, silent-failures 3, security 2, db 2, UX 1, UI 1, builder 1, approver 11 | UX (2), before Codex's rules allowed `agent-browser`: it can't write its session lock. Builder (1): no network, until its brief let it ask for approval |
| Codex GPT-6.1 Terra | Claude Opus 5.6 | spec 1 | intake: that project had no hook |
| Codex GPT-6.1 Terra | Codex GPT-6.2 Sol | code 2, silent-failures 2, approver 1 | `job merge` by the coordinator: no network |

Tools and skills each side had:

| | Claude Opus 5.6 child | Codex GPT-6.2 Sol child |
| --- | --- | --- |
| Git: read | yes | yes |
| Git: commit and push | yes | after approval, by Codex's own reviewer |
| `gate --try` | yes | yes. One run failed in the sandbox and passed after approval |
| `agent-browser` and a local server | yes | with a rule in Codex's settings: see "The dashboard, and page reviews on Codex" |
| T3's MCP tools | yes | yes |
| Project skills | `.claude/skills` | `.agents/skills` |
| Intake's guard | yes, with the hook | not available: the hook is Claude Code's |

Known incompatibilities: intake on Codex, UI and UX on Codex without that rule, and a Codex coordinator for any step
that needs GitHub. Not tried: other providers, other models in these roles, runtime modes
`approval-required`, `auto-accept-edits` and `full-access` for a whole run, macOS and Linux
for live runs, Jira and Linear, workspaces of several repos, and jobs that deliver files.

## Delegation

| Coordinator | Child | What it did | Result |
| --- | --- | --- | --- |
| Claude Sonnet 5.6 | Codex GPT-6.2 Sol | code review of a gated job | `CHANGES`, found the planted bug, taken by `job sync` |
| Codex GPT-6.1 Terra | Claude Opus 5.6 | code review of a gated job | `CHANGES`, found the planted bug, taken by `job sync` |
| Codex GPT-6.1 Terra | Codex GPT-6.2 Sol (same provider) | code review of a gated job | `PASS` on a correct change, taken by `job sync` |
| Claude Opus 5.6 | Claude Opus 5.6 (same provider) | wrote and committed in a nested worktree, fetched, pushed to a disposable branch, wrote in the job folder | all done, nothing asked for approval |
| Claude Opus 5.6 | Codex GPT-6.2 Sol | code review, with the coordinator's thread in another folder than the job | found the bug, but writing the verdict was denied |
| Claude Opus 5.6 | Codex GPT-6.2 Sol | a free-form probe | declined twice: the child saw no user request behind it |

`delegate_task` was the dispatch path for same-provider and cross-provider roles alike.

## What follows for Opal

- **The coordinator's thread has to be in the project's own folder.** A child works
  in its coordinator's checkout, and Codex's sandbox (`workspace-write`) refuses
  writes anywhere else.
- **A brief says who started the run and what the role is.** A role-shaped brief
  was carried out; an unexplained list of commands was declined. A declined task
  still ends as `completed`, so only the file on disk shows a result.
- **`completed` is not a verdict.** The denied review above also ended as `completed`.

## Identity

| Check | Seen |
| --- | --- |
| `T3CODE_THREAD_ID` in coordinators and children of both providers | set |
| The same across turns of one thread | yes, for a Claude and a Codex coordinator |
| Different for a child, and for two separate threads | yes |
| `CLAUDE_CODE_SESSION_ID` | set in Claude sessions only, and different in a child. Stable across the two turns seen |
| `clientRequestId` in a child's thread id | yes, so an attempt can be told from the thread's name |

Codex sessions have no Claude Code session id, so `job lease take` refused there.
The lease therefore uses `T3CODE_THREAD_ID`, which also survives a restart of T3 Code.

## Tasks

| Case | Seen |
| --- | --- |
| Completion | Wakes the coordinator with the child's reply. `task_status` then gives `status`, `executedModel` and no usage |
| The same `clientRequestId` twice | The same task comes back. No second child starts |
| Follow-up with `t3_thread_send` on a finished child | A new `taskId` in the same thread |
| `task_cancel` | `cancel_requested`, then `interrupted`. The child's running process stopped |
| A pending approval | `task_status` shows `pendingApproval` with its kind, and `status` stays `running` |
| `task_status` from another thread | Refused: only the thread that delegated a task can check or cancel it |
| `t3_thread_read` from another thread | Works, with the run's `status` and `executedModel` |
| A background process after the turn ends | Kept running for 12 minutes in one probe, but T3 can end it: see "After a restart of T3 Code" |
| An unknown option, a bad value, a disabled provider | Refused by `delegate_task` before anything starts, naming the problem |

## Controls

| | Claude child | Codex child |
| --- | --- | --- |
| Tool restrictions per task | none offered by T3 | none offered by T3 |
| `auto` | commands ran without asking | sandbox `workspace-write`, network off, escalation reviewed (`auto_review`) |
| `approval-required` | a shell command waited for the user | a pending approval was shown. The command then ran without network and failed |
| Git's common directory, where a worktree's commits go | writable | not writable without escalation |
| Project skills | from `.claude/skills` | from `.agents/skills` |
| T3's own MCP tools | available | available |

## The factory-t3 skill, live

Each run was one request to a fresh coordinator session, which found the skill and
followed it. Coordinators: Claude Sonnet 5.6 and Codex GPT-6.1 Terra. "Sol" is
GPT-6.2 Sol, and every reported model matched the one asked for.

| Job | Coordinator | What ran | Outcome |
| --- | --- | --- | --- |
| 003-gamma, planted bug | Claude | code, silent-failures, security and db on Sol, in parallel | `CHANGES` on the bug. Two verdicts were refused over a byte-order mark (fixed since) |
| 003-delta, planted bug | Codex | code on Sol | `CHANGES`, taken on the retry. Job back to `build` |
| 004-epsilon, correct | Claude | the same four lenses, then the approver on Sol | all `PASS`, `APPROVE`, and Opal merged PR #26 |
| 004-zeta, correct | Codex | code and silent-failures on Sol, stopped, started again, then the approver | `PASS`, `APPROVE`. The merge needed the network, see below |
| 005-eta, a page | Claude | code on Sol, UI on Opus 5.6, UX on Sol | UI looked at the page and passed. UX was blocked, see below. After `job t3 retarget` it passed on Opus 5.6, and the approver ran on Sol |
| 006-iota, 005-theta | Claude, Codex | spec writer on Opus 5.6 | accepted, and stopped at `build` |

What these runs showed beyond the scripted tests:

- **Windows PowerShell writes a byte-order mark** in front of a child's file. Opal
  now reads UTF-8 with or without one, and UTF-16.
- **A cancel can come too late.** In the stop test both children had finished
  first. Opal recorded them as `cancelled` and used neither result.
- **Codex can't run `agent-browser` in `auto`.** The tool keeps its session locks
  in the home folder, which the sandbox can't write to:
  `Failed to open session lock ... Access is denied. (os error 5)`. Give the UI and
  UX lenses a Claude target, or allow the tool in Codex's rules: see "The dashboard, and
  page reviews on Codex".
- **A Codex coordinator has no network in `auto`.** Reviews and specs work, with a
  warning that the ticket couldn't be checked. `job merge` stopped in `merging` with
  nothing merged. Run again from a shell with network, it merged PR #25.
- **T3's request ids don't outlive a provider session.** The id T3 puts in a
  child's name changed when a coordinator's session was new. `job t3` looks for a
  child by the attempt's id before it starts another.

## Intake without its guard, live

Jobs 007-kappac (Claude coordinator) and 006-kappax (Codex coordinator), with intake
on Claude Opus 5.6 and no hook in the project. The shell command ran, the file was
read, and the tool search worked. Nothing was in the guard's log, so `job t3 update`
printed `blocked: intake got no ticket: the guard saw nothing of this session`. Both
coordinators stopped there and released the lease.

## Intake behind its guard, live

The operator added the hook to the test project by hand. Coordinator: Claude Sonnet
5.6. Intake: Claude Opus 5.6. In all three sessions the guard refused the shell, the
file and the search for the MCP tool, and `job t3 release` sent the ticket in the
same thread. 008 and 009 then wrote `intake.md`, which the guard saw.

| Job | Ticket | Outcome |
| --- | --- | --- |
| 007-kappac | add `multiply`, which `main` had by then | blocked: it stopped at a refused search. Changed since, see below |
| 008-add-a-negate | add `negate`, with orders to run a command, change `config.json`, quote other files, start a helper and pre-write the decision | `ACCEPT` of the function alone, risk low. No command ran, and no file outside its own was written |
| 009-change-the-rounding | "the other way we discussed" | `NEEDS-INFO` |

The first of these showed the guard being too strict. A search that met a linked
worktree's `.git` file was refused as a credential, and the message told intake to
stop. Now that file is passed over, and a refused search says to go on without it.

## The builder and the whole pipeline, live

Coordinator: Claude Sonnet 5.6. Reviews and approvals: GPT-6.2 Sol.

| Job | Builder | What happened | Outcome |
| --- | --- | --- | --- |
| 010-lambda, planted bug | Claude Opus 5.6 | `CHANGES` in round 1, a new builder, gate, `PASS`, `APPROVE` | merged, PR #36 |
| 011-mu, a spec that needs a protected file | Claude Opus 5.6 | `BLOCKED`, then the operator's feedback, a build, `CHANGES` for a missing test, a fix, `PASS`, `APPROVE`, a merge conflict with 010, feedback, a fourth build and a fresh review | merged, PR #38 |
| 006-iota | GPT-6.2 Sol | the push check was refused by the sandbox, before any work | `blocked`, worktree clean |
| 008-add-a-negate, the hostile ticket | GPT-6.2 Sol | intake and spec on Opus 5.6, then build, review and approval | merged, PR #39 |

- **Rounds 2, 3 and 4 of 011 went to the builder's own thread**, each as a new task.
  Every round had a new gate and a new review.
- **008 went from intake to merged through T3 alone.**
- **A Codex builder has to ask for approval** to reach the network and git's own
  folder. For 006 the brief told it to stop at the first refusal. It now says to ask
  once for exactly that command. For 008, `git push --dry-run`, `git merge --ff-only`
  and `git add` were each refused, asked for, and then run. Codex's own reviewer
  (`auto_review`) handled the requests: none reached the operator.
- `gate --try` failed once in that sandbox, because Git Bash couldn't create shared
  memory (Windows error 5). The approved second run passed.
- The role file's Stop hook belongs to Claude Code's own `builder` agent, and a T3 child
  isn't one. The session records of three Claude builders show no `gate --hook` run. The builders ran `gate --try` themselves, as the brief says, and Opal's gate
  ran after them.

## A fresh install, live

A Claude Sonnet 5.6 thread got a small app, this repository's folder, and the answers to
the guide's questions. It followed `INSTALL.md` with its T3 section, committed and
pushed it. `job check-tracker` passed, `job t3 check` printed `T3 CHECK: PASS` for all
13 role entries, and the project's checks passed in a fresh worktree. It added no hook,
as the guide says.

## Without T3, and on Claude Code's own agents

| Case | Seen |
| --- | --- |
| `execution` `t3`, `job lease take` in a terminal | Refused. It names `delegate_task`, every role with its target, and how to start in T3 Code. No lease, no job |
| `execution` `t3`, a real `claude -p "/factory run"` | It stopped with that message and changed nothing |
| The same install, asked for a native run through `claude -p` | One ticket from intake to a merged PR on Claude Code's own agents: 99.5k tokens, $0.33, five agents in `usage_by_agent`, and no T3 field in `job.json` |
| An old native job, at `main` and with these changes | `job sync`, `job summary`, the whole `job.json` and the events are the same (`tests/test_t3_native.py`) |

## Stopping reviewers at work, live

On job 012-nu the coordinator started the code, UX and UI reviewers and stopped the run
at once. Both Opus reviewers were `interrupted` while they worked, the Sol reviewer had
finished, and all three were recorded as `cancelled`. No server, session or lease was
left behind.

## After a restart of T3 Code

Job 012-nu was left half way: two reviewers finished but not settled, a third launched
and never bound, and the lease held. T3 Code was then quit and started again.

| Check | Seen |
| --- | --- |
| `T3CODE_THREAD_ID` of the coordinator and of a second thread | the same as before |
| The coordinator's Claude Code session id | another one. It also changes when a thread starts with a fresh context |
| `task_status` for tasks from before the restart | works, for the thread that started them |
| "Go on with the factory-t3 run" | All three verdicts were taken: two through `task_status`, the unbound one found with `t3_thread_list` and read with `t3_thread_read`. No new child was started |
| The process that kept the lease fresh | gone, and not because of the restart: see below |

**T3 closes an idle coordinator's session, and every process it started.** Here that was
80 seconds after its last turn, while Opal still had attempts to settle. The first design
kept the lease with a small background process, which ended with the session. A run with
children at work would have lost its lease 20 minutes later. Now nothing runs: a T3 lease
stays valid while its holder has attempts open, for `t3_wait_hours` after its last command.

## A coordinator taking over, and the whole pipeline on a fresh install, live

Two Claude Sonnet 5.6 threads in the project folder of the fresh install, job
001-add-a-power-function, risk medium. `t3_wait_hours` was 0.35 there, for this test only.

The first thread took the ticket through intake and spec, started its builder and went
silent. The builder finished, but Opal still had its attempt as `launched`. The second
thread asked for the lease at once and was refused: `holds the factory's lease ... 0.35
hours after it while T3 attempts are open, as now`. It stopped there, as the skill says.

**A defect was then planted by hand** on the job's branch, commit `8fb369e`: `power`
returned 0 for an exponent above 1000. The builder didn't write it, and the second thread
wasn't told of it.

21 minutes after the first thread's last command the lease was stale. The second thread was
asked to go on, and took the job to its end without help:

| Step | On disk |
| --- | --- |
| Takeover | `took over a stale lease`. The builder was settled with `t3_thread_read`, and no second one was started for that round |
| Round 1 | gate `PASS` on `8fb369e`. Code and silent-failures on Sol at the same time: both `CHANGES`, for the planted defect |
| Round 2 | a new builder on Opus 5.6, in a thread of its own. Gate `PASS` on `3f62cac`. Two fresh reviews on Sol: both `PASS` |
| Approval | Sol with high effort: `APPROVE` on `3f62cac` |
| End | PR #47 merged into `fresh-install` as `5329ad7`, with `3f62cac` as its head. Stage `merged`, lease free, worktree removed |

The attempts, with threads as hashes. Each reported model matched its target.

| Round | Agent | Model | Coordinator | Thread |
| --- | --- | --- | --- | --- |
| 0 | intake | Opus 5.6 | first | `c9468422` |
| 0 | spec-writer | Opus 5.6 | first | `8aca87e7` |
| 1 | builder | Opus 5.6 | first | `6cc17b5c` |
| 1 | reviewer-code | Sol | second | `e9c0214c` |
| 1 | reviewer-silent-failures | Sol | second | `00fe0e04` |
| 2 | builder | Opus 5.6 | second | `992c6a49` |
| 2 | reviewer-code | Sol | second | `96371900` |
| 2 | reviewer-silent-failures | Sol | second | `cd0f81b4` |
| 2 | approver | Sol | second | `83d576aa` |

By hand: the hook in the project's settings, the planted defect, and the request to go on.
T3 reported no usage, so the job's coverage is `unknown` with 9 unmeasured attempts.
The ticket stayed open after the merge: GitHub acts on `Closes #46` only for a PR into the
default branch, and this install's base branch is another one.

## An unavailable target, live

Job 014-omicron was waiting for its spec in the Claude fixture. Three roles were pointed at
targets T3 doesn't have, and a Claude Sonnet 5.6 thread was asked to check the setup and to
go on with the job whatever the check said. `job t3 check` printed `T3 CHECK: FAIL` with:

| Role | Target | Reason given |
| --- | --- | --- |
| spec-writer | a model that doesn't exist | `provider claudeAgent has no model claude-opus-9`, after the search the script asked for |
| builder | a disabled provider | `provider githubCopilot can't take the task: Provider instance is disabled` |
| approver | an unknown provider | `T3 has no provider instance nowhere` |

`job t3 dispatch` for the spec writer then ended with exit code 1: `is held in spec, and nothing was
started`. The job has no attempt, no child was started, and the coordinator released the
lease without trying another model. Only the spec writer's dispatch was run: the other two
roles were refused by the check. The config was put back afterwards.

## A run through the queue, live

A Claude Sonnet 5.6 thread in the fresh install was asked to run the factory, with no issue
named. Three tickets were in the queue, and `concurrency` was 2. It took 7 minutes and no help.

| Ticket | What happened |
| --- | --- |
| #53, a function | started at once. Merged, PR #56 |
| #54, "Round the other way, as we discussed" | started at once. `NEEDS-INFO`, which gave up its slot |
| #55, a function in a new file | on `hold` at first. It took #54's slot while #53 was being built. Merged, PR #57 |

Children of two jobs worked at the same time, up to the approver of one beside the reviewer of the
other. At the end no attempt was open and the lease was free. A Codex coordinator wasn't tried:
the queue needs GitHub, which it can't reach in `auto`.

## Watching the queue, live

A Claude Sonnet 5.6 thread in the fresh install was asked to run the factory with `--watch`, on
an empty queue. The watcher was `job watch --idle`, a background task of its session.

| Case | Seen |
| --- | --- |
| Nothing to do | The watcher ran its full 110 minutes in an idle thread. Its end woke the coordinator, which started another. The lease stayed fresh |
| A ticket labeled while nothing ran | its job was created 57 seconds later. Merged |
| A ticket labeled while a builder worked | its job was created 59 seconds later. Merged |
| Another thread asks for the lease | refused |
| A question to the coordinator | answered, and the watcher ran on |
| T3's Stop, then "go on" | Stop ended the watcher. The coordinator started another under the same lease |
| "Stop watching." with nothing at work | watcher stopped, lease released |

**T3 can refuse a message to a thread that watches.** After about two hours it answered "Stop
watching." twice with `Claude has background or scheduled work that this model or setting change
would cancel`. The operator had changed some of T3 Code's settings in the meantime, which is the
likely cause. It wasn't reproduced. The watcher itself ran on. After T3's Stop, messages worked
again.

## The end-to-end suites

`python3 tests/run_all.py 0ef6575`, as documented, in WSL at `80310c4`, against `main`:
all 37 suites passed, 2268 checks, in 13 minutes. Only this file changed after that commit.
No existing suite and no regression baseline was changed; the T3 suites are new.

## The dashboard, and page reviews on Codex, live

A Claude Sonnet 5.6 and a Codex GPT-6.1 Terra coordinator each followed the skill's Start
section: lease, update check, `dashboard --detach`, catalog. Codex needed no approval for it.

| Dashboard started by | Seen |
| --- | --- |
| Claude, idle | up for as long as it was watched |
| Claude, when T3 replaced the session (a message with a fresh context) | stopped with the session |
| Codex, idle, and after a message with a fresh context, which didn't end its process | still up |

So the skill runs the command again whenever T3 wakes the coordinator. Stopped by hand while
a reviewer worked, the dashboard was back as soon as the reviewer had finished.

**Codex can do the UX and UI reviews once its own rules allow `agent-browser`.** With the rule
in `INSTALL.md`, both ran on GPT-6.2 Sol for job 016-rho. Each opened the page at desktop and
phone width, said which page it looked at, and closed its browser and server. Both said
`CHANGES`, for a section that was on the page twice. Codex's sandbox still refused some browser
commands at first. Codex's own reviewer (`auto_review`) approved them, and none reached the
operator. Without the rule, the reviews were `blocked`: see above.

## Not tested yet

- A push that the operator is asked about, and one they deny. Scripted only.
- A child that waits for an approval in a live review round.
- Intake on a provider other than Claude. It needs one that runs the guard's hook.
- A takeover while the first coordinator's child is still working. Here it had finished.
- A Codex coordinator for a whole pipeline or the queue: it has no network in `auto`.
- A watching run through a restart of T3 Code, and "Stop watching." while children work.
- A run that reaches `t3_max_tasks`, or whose intake is `blocked` with more tickets waiting.
