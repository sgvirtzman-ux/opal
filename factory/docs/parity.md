# Runtime parity evidence · #124

## Live GitHub comparison · December 26, 2026

Two separate Windows checkouts of the private disposable test repository
started at `df5088e`. Each pair used equivalent issue text and distinct
filenames. The same main branch accumulated commits, so later gates also
tested previously merged exercises. All six jobs stayed within one module
and one unittest file. All six code reviews passed without blocking findings,
both gates passed, and each job merged in one round without operator feedback.

| Task | Claude Code PR · estimate | Codex PR · estimate | Scope and review notes |
| --- | --- | --- | --- |
| Clamp integers | [#6](https://github.com/sgvirtzman-ux/opal-codex-test/pull/6) · $0.72 | [#7](https://github.com/sgvirtzman-ux/opal-codex-test/pull/7) · $0.68 | Both covered inverted and equal bounds. Claude added eight tests and GPT six. |
| Normalize labels | [#10](https://github.com/sgvirtzman-ux/opal-codex-test/pull/10) · $0.60 | [#8](https://github.com/sgvirtzman-ux/opal-codex-test/pull/8) · $0.45 | Both retained first-seen order. Claude added input type checks. Its reviewer noted quadratic duplicate detection. |
| Group into pages | [#12](https://github.com/sgvirtzman-ux/opal-codex-test/pull/12) · $0.70 | [#11](https://github.com/sgvirtzman-ux/opal-codex-test/pull/11) · $0.20 | Both handled empty input and invalid sizes. Claude also rejected invalid input types. |

**Run conditions.** Claude Code 2.1.358 processed single issues 3, 4 and 5
in foreground mode with Fable intake, Opus spec/build/approval and Sonnet
review. Windows Codex desktop used the in-chat agent tools and the new
scripts for issues 1, 2 and 9. The parent session already had factory roles
loaded. The test exercised manual in-chat orchestration during development,
so fresh skill discovery and hook trust still need separate verification.
Neither run used a dashboard, watcher or update check. Python 3.14.2
ran `python -m unittest discover -v` via Git Bash. CLI 0.174.0 was checked
separately for command policy.

**Interruption and steering.** A five-hour usage limit interrupted the
first two GPT jobs before intake completed. After the operator returned,
the parent reacquired the stale lease and resumed both saved ids. The
operator requested a switch to Sol after intake and spec, which used
GPT-6.2 Astra high. All subsequent Codex roles used GPT-6.2 Sol medium,
including every role of issue 9. Both original jobs continued concurrently
through review and merge without another restart. This demonstrates
recovery and steering. A completely unattended two-job run remains unverified.

**Commands and artifacts.** Run `job lease take --no-watch`, `job queue --park`,
`job create <issue>` or `job resume <id>`, `job header`, `job identify`, `route`,
`job advance`, `gate --try` for Codex, `gate`, `job sync`, `job spec-approval`,
`job merge`, `job summary` and `job lease release` per the skill. Invoke the
scripts via Python with `--runtime codex` in Codex. Each checkout retained
`factory/jobs/<id>/` with job.json, issue.md, intake.md, spec.md, build.md,
decision.md and round-1/{checks,review-code,merge-checks}.md.
The review gate heads in table order (Claude/GPT) were d3490b0/2384a0e,
5f31a82/ce7826e and 16b4eea/f3db4c4. All reached intake → spec → build →
gate → review → approve → merging → merged.
Rechecking the six saved job folders confirmed that each had a round-one
code review PASS and passing review and merge gates. The merge gate recorded
the head it checked after syncing with the latest base.

**Usage.** The last Codex `token_usage_record.thread_token_usage.total_tokens`
per identified child summed to 947,407, 1,089,817 and 895,327 respectively.
Each matched the corresponding job.json count exactly (0% difference,
5% tolerance). This checks aggregation against local Codex telemetry,
not an independent billing report. Estimates include factory agents only.
Rates and cache accounting differ by runtime. These small tasks do not
establish general quality or cost parity. The operator judges the results.

## Repeatable comparison

Run `python3 tests/test_parity.py` from the repository root on Linux or macOS.
The Ubuntu WSL run at `0a79cae` passed 43 checks with Python 3.10.6 and
Git 2.34.1. All 31 suites in `python3 tests/run_all.py` passed at that revision
and again after the installation and watcher documentation changes.
The test calls the shipped `job`, `route` and `gate` commands with default
Claude settings and again with `--runtime codex`. Each run gets fresh local
Git repositories, an isolated transcript directory and either a fake `gh`
executable or a loopback Jira server. It prints each job's directory, stage
history and Markdown inventory. No hosted tickets, branches, or databases are
used.

All three pairs reached `intake → spec → build → gate → review → approve →
merging`. The columns below describe the first delivery. The test supplies the
same scope, work and verdicts to each runtime. **These fixtures do not evaluate model quality.** A scripted PASS establishes that Opal accepted the artifact.
It says nothing about which defects either model would have found.

| Fixture | Scope checked | Review findings supplied | Retries | Human interventions | Claude result | Codex result | Cost |
| --- | --- | --- | --- | --- | --- | --- | --- |
| GitHub #51, add greeting | Single repo, code, one PR | Code PASS | 0 | None | Merged | Merged | No model calls |
| Jira PROJ-1, prepare regions | Files only, exact CSV, no push | Code, silent failures and DB PASS | 0 | File execution left to team | Handoff | Handoff | No model calls |
| Jira PROJ-2, import regions | Workspace, code and CSV for `data` | Code, silent failures and DB PASS | 0 | Team must run files and merge | Handoff | Handoff | No model calls |

Every pair matched on the sequence of stages, rounds, verdicts and artifact
names. Inspect `factory/jobs/<id>/job.json`, `issue.md`, `intake.md`,
`spec.md`, `build.md`, `round-1/checks.md`, `round-1/review-*.md` and
`decision.md`. The code and mixed jobs also have `round-1/merge-checks.md`.
The two CSV jobs have `round-1/deliverables/regions.csv` and a matching
attachment on the fake tracker.

| Additional matrix case | Observed evidence |
| --- | --- |
| Reopen | GitHub #51 became startable again. A new job with `reopen_of` and a separate branch finished at `merged`. |
| Jira with sub-tasks | PROJ-2 stayed Sprint Ready with no comments. The child received the attachment and ready-for-PR label. The workspace's `web` check deliberately fails, so a successful gate verifies selection of `data`. |
| Trusted comments versus operator feedback | After handoff, PROJ-1 imported the trusted teammate's comment in `feedback-1.md` as quoted ticket data with no query approval. It omitted a stranger's comment. A blocked build then resumed from separate operator feedback in `feedback-2.md`. No queries ran. |
| Missing browser | The test checks the builder's BLOCKED instruction. It separately supplies CHANGES from both visual reviewers on #52. Approval fails and the next build starts round 2. Role instructions alone cannot verify that an agent actually looked at the page. |

## Browser smoke test on native Windows

Python 3.14.2 and Git 2.52.0.windows.1 ran the Codex commands on a temporary
single-repo fixture in a path containing spaces. The tracker was the loopback
Jira server in `tests/fake_jira.py`. For job `001-add-a-dark-mode` a UI intake
routed code, UX and UI to `gpt-6.2-sol` at medium effort. Both `gate --try`
and the recorded gate passed. The dashboard showed the build and then its
pending reviews. The job summary reported unavailable cost with no rollout.

One test operator captured the Opal dashboard in three independent
`agent-browser` 0.45.0 sessions. There were no model-generated visual verdicts.
The screenshots and accessibility snapshots use `<role>-<width>.png` and
`<role>-<width>.txt` in the local evidence folder.

| Stage | Session | Loopback port | Viewports |
| --- | --- | --- | --- |
| Build | `001-add-a-dark-mode-builder` | 5110 | 1366 × 850 and 390 × 844 |
| Review | `001-add-a-dark-mode-ux` | 5111 | 1366 × 850 and 390 × 844 |
| Review | `001-add-a-dark-mode-ui` | 5112 | 1366 × 850 and 390 × 844 |

To repeat, run `python factory/bin/dashboard --port <port>` in the fixture,
then `agent-browser --session <session> open http://127.0.0.1:<port>/dashboard.html`.
Use that same `--session` for `set viewport <width> <height>`, `wait --text
"<issue title>"`, `snapshot`, `screenshot <file>` and `close`. Stop only the
dashboard process you started. For a model-run UI job, require separate
builder, UX and UI evidence on the changed page in their own artifacts.

## Fresh Codex-only installation smoke checks · #125

- **Windows PowerShell.** Codex CLI 0.174.0 and Python 3.14.2 ran in a new
  local Git checkout with a space in its path. The checkout contained the
  factory skill, the shared role sources, the generated profiles and Codex
  hooks. It had no Claude orchestration skill. `python factory/lib/roles.py
  --check` passed and `python factory/bin/job preflight --threads 3 --runtime
  codex` found all ten profiles and Git Bash. Preflight listed GPT-6.2 Sol
  at medium effort for every route in this fixture.
- **Linux under WSL.** Codex CLI 0.174.0 and Python 3.10.6 ran in an
  independent temporary Git checkout. `python3 factory/lib/roles.py --check`
  passed there too.
- On both systems, the installed CLI's App Server `skills/list` call
  returned the enabled `factory` skill from the temporary checkout's
  `.agents/skills/factory/SKILL.md`. These checks covered files, preflight
  on Windows, and skill discovery on both systems. End-to-end runs of the
  finished skill and unattended queue execution are still pending.

## Documented install and upgrade checks · #130

On December 27, 2026, local fixtures followed the file and verification
steps in [INSTALL.md](../../INSTALL.md) from the parity branch at `0a79cae`
with the installation guide's protection-list clarification. Native Windows
used Codex CLI 0.174.0, Python 3.14.2 and Git 2.52.0.windows.1. Ubuntu under
WSL used Codex CLI 0.174.0, Python 3.10.6 and Git 2.34.1. Both had GitHub CLI
2.103.3 on PATH. All tracker and Git writes went to a loopback Jira fixture
or a temporary local bare Git remote.

- **Fresh Codex-only install.** Copied the guide's manifest and Codex
  additions into a repository whose path contained spaces. Generated and
  checked the ten role profiles with `python factory/lib/roles.py` and
  `python factory/lib/roles.py --check`, then ran `job preflight --runtime
  codex --threads 3`, `job check-tracker --runtime codex` and `job queue
  --peek --runtime codex` via Python. Linux used `python3`. Both found the
  loopback `PROJ-1` issue. `checks.sh` passed in a fresh detached worktree of
  `origin/main`, with LF endings even under Windows `core.autocrlf=true`.
  The installed CLI's `skills/list` returned the enabled Factory skill from
  each install. Python 3.14's `tomllib` also parsed all ten branch profiles
  and confirmed their role bodies and absence of model overrides. The fixture
  omitted the Claude skill and settings.
- **Non-Git workspace install.** Installed the same Codex components at a
  workspace root beside two clones. On both platforms `job check-tracker`
  accepted the configured `web` and `data` repos, each repo's checks passed
  in its own detached worktree, and the CLI discovered the workspace skill.
  The background dashboard served `dashboard.html` over loopback, exited
  cleanly on a duplicate start, and reported a port occupied by a different
  listener. Cleanup stopped only the test dashboard.
- **Existing Claude install with Codex added.** Seeded a Claude-only install
  from `ed32332` and brought `001-add-a-dark-mode` to `needs-info` using the
  legacy `job` commands. Updated the shared files and added Codex per the
  guide. The saved job and its intake and issue artifacts, check script,
  Claude permissions file and uncommitted worktree file stayed byte-for-byte
  identical. The tailored reviewer appeared in the generated profile, the
  Claude builder model and effort and custom reviewer route survived, and the
  `job summary` still showed `needs-info`. `job check-tracker` authenticated
  with the same fixture environment on both platforms. The update retained
  the custom protected path alongside the three Codex control entries.

These checks exercised installation and migration with disposable local
fixtures. The live Windows run below exercised GitHub authentication and
end-to-end skill execution.

## Live Windows PowerShell CLI run · #124

On December 27, 2026, Codex CLI 0.174.0 used a fresh workspace installation
from `f1ed515` to process [disposable issue #14](https://github.com/sgvirtzman-ux/opal-codex-test/issues/14).
The installation used native Windows PowerShell, Python 3.14.2, Git Bash for
the unittest gate, and a local two-child thread cap. All test Codex tiers used
GPT-6.2 Sol at medium effort. The installed custom roles, explicit model and
effort settings, and agent wait tool were exercised in a fresh interactive
session. The CLI reported the new builder hook at startup and continued
with the hook untrusted.

After startup, `$factory run 14` processed `001-parity-test-format-elapsed`
through intake → spec → build → gate → review → approve → merging → merged.
The builder invoked `gate --try`. Both recorded gates passed at `8a59de1`.
The code and advisory silent-failures reviewers both returned PASS, and
[PR #17](https://github.com/sgvirtzman-ux/opal-codex-test/pull/17) merged in
one round at `22ff88d`. The job has one tracker comment. The watcher exited
and the lease returned to `FREE`. No mid-run steering was needed for this
single issue. Its recorded agent usage was 1,794,351 tokens and about $0.39
API-equivalent.

The local install retains the job folder under
`.worktrees/opal124-live-windows/factory/jobs/001-parity-test-format-elapsed/`
with stage and agent attribution in `job.json`, `intake.md`, `spec.md`,
`build.md`, `decision.md`, and both gates and reviews under `round-1/`.

## Scheduling and restart fixtures · #126

`python3 tests/test_runtimes.py` schedules three jobs with six reviewers
each through a two-thread limit, including advisory reviewers. Cases
with a one-thread limit check that the planner can resume an available
builder, release its slot for a reviewer, and rotate to a different job.
A reviewer that exhausted its retry yields to the remaining reviewers.

The fixture changes the parent session ID during build, partial review,
and approval. A resumed run uses the persisted stage and preserves valid
review files. It ends with one fake GitHub PR and evidence from both gates.
This exercises the scheduler and job commands with subprocesses. The live
Codex capacity and session-kill runs are still pending.

## Codex hook and policy checks · #127

Codex CLI 0.174.0 App Server `hooks/list` discovered the project
`SubagentStop` hook on native Windows and Linux under WSL. An isolated
configuration trusted the project and enabled hooks. Both clients reported
the builder hook as untrusted. Windows selected `python` from
`commandWindows`, and Linux selected `python3`.
`codex execpolicy check` returned `prompt` for the documented production
helper invocation on both systems. The helper was never executed.

`python3 tests/test_codex_controls.py` verifies that a rule addition or a
rename into a protected path is refused by the Codex hook, self-check,
review gate and merge gate. The interactive hook continuation after
trusting the hook and the interactive approval denial still need evidence.

The #130 fresh fixtures also ran the installed Windows and Linux commands
on a deliberate check failure in `001-add-a-dark-mode`, using a local
Git branch and loopback Jira. `hooks/list` reported the enabled builder
hook as `untrusted`, selecting `python` on Windows and `python3` on Linux.
A synthetic builder `SubagentStop` event with `STATUS: READY` exited 2
with the check failure and wrote no verdict. After `job advance <id> gate`,
the authoritative `gate <id> --runtime codex` exited 1 and recorded
`GATE: FAIL` and the failing commit in `round-1/checks.md`. `codex execpolicy
check` returned `prompt` without invoking the helper. The synthetic event
exercised the script directly. Client delivery of the continuation remains
open.

An interactive Windows CLI 0.174.0 trial used a marker-only helper at the
production-read command path. An earlier attempt ended when automatic
approval review rejected a keypress that could have accepted an unseen prompt.
The follow-up used `-a on-request` and `-c 'approvals_reviewer="user"'` in
the separate `.worktrees/opal124-live-controls` project. The CLI displayed
the exact command and the installed rule's live-read approval reason.
Escape selected the prompt's denial option. The transcript recorded that the
request was canceled, and the execution marker was absent after the session
exited. Confirming the blocked state of a live factory job after denial remains
open.

## Cross-runtime takeover fixtures · #128

`python3 tests/test_runtimes.py` exercises Claude → Codex and Codex → Claude
during build, partial review and approval. It verifies that the receiving
session must hold the lease and that a live source lease blocks takeover.
Once the receiving session takes the lease, repeated resume calls keep the
stage and round. The tests check model and effort attribution for each
dispatched role, reuse of valid review files, one fake GitHub PR per job,
and both gates and their replay patches.

A legacy job with no runtime fields displays as Claude, then keeps that
history on takeover. A subsequent queue sweep from Claude can record its
external merge while preserving Codex as the job's last runtime.

## Live runtime handoffs · #188

Both trials used the `f1ed515` workspace installation on native Windows,
with Codex CLI 0.174.0, Claude Code 2.1.358, and Python 3.14.2. The
Codex model for every dispatched role was GPT-6.2 Sol at medium effort.
The test repository was `sgvirtzman-ux/opal-codex-test`.

**Claude to Codex.** `/factory run 16` reached round-one approval for
`002-parity-test-group-job`. Claude recorded the first gate and two Sonnet
reviews at `998268c`, stopped its watcher, released the lease, and exited
before dispatching an approver. A fresh `$factory run 16` acquired its own
lease and resumed the same stage and PR under Codex. Routing resolved both
reviewers to Sol medium. Both PASS review files and the first gate file
matched their pre-handoff SHA-256 digests, and only the new Sol approver
ran. The merge-time gate passed at `998268c` and the existing
[PR #18](https://github.com/sgvirtzman-ux/opal-codex-test/pull/18) merged
in round one at `a107886`. Codex released the lease. The stage history
records Claude intake through review and Codex approval through merge.
Windows sandbox errors blocked the update lookup and the queue's revert
scan. The merge succeeded through the CLI's normal approval path. The
disposable Git checkout used OpenSSL after a Schannel credential error.

The original Claude process had been waiting on its intake command when the
five-hour Codex limit interrupted the verification session. After the reset,
the existing Claude process refreshed its lease and continued the saved job.
During the live run, issue 15 woke the issue-16 watcher. The watcher was
replaced, issue 15 was ignored in that workspace, and the source session
stopped the replacement before releasing its lease.

**Codex to Claude.** With a one-child cap, `$factory run 15` advanced
`001-parity-test-report-pending` to round-one review on the existing
[PR #19](https://github.com/sgvirtzman-ux/opal-codex-test/pull/19). The first
gate passed at `66acf0c`. Codex stopped after the code review passed and
left the advisory review pending. Its queue watcher ignored unrelated issue
16, returned `WATCH: IDLE` during the run, and was replaced while the lease
remained active. Codex stopped the watcher, released the lease and exited.
`/factory run 15` resumed the existing review in Claude with the same job,
PR and round. The code review and first gate matched their pre-handoff
SHA-256 digests. Claude re-resolved the reviewer tiers to Sonnet and ran only
the missing advisory review, which wrote a PASS. The approval and merge-time
gate remain open.

## Acceptance checklist

| Issue | Verified evidence | Open operator checks |
| --- | --- | --- |
| [#125](https://github.com/sgvirtzman-ux/opal/issues/125) · Foundation | Role generation, routing, preflight and compatibility fixtures. Fresh CLI skill discovery on Windows and WSL. Fresh Windows PowerShell CLI run through a GitHub merge. | Run the finished skill through a GitHub merge on Windows desktop and Linux or macOS CLI. Demonstrate a two-job drain with mid-run status and steering, or document and escalate a confirmed stall. |
| [#126](https://github.com/sgvirtzman-ux/opal/issues/126) · Scheduling and recovery | Bounded dispatch, advisory reviews, retries and stage recovery exercised through the job commands. | Run three live jobs with a thread cap below the reviewer count. Restart during build, partial review and approval. Capture dispatch, watcher replacement, gates and unique tracker and PR side effects. |
| [#127](https://github.com/sgvirtzman-ux/opal/issues/127) · Controls | Hook discovery, direct hook and gate failure, rule matching, guarded transitions and human-handoff host fixtures. Windows CLI denied the inert helper before execution. | Observe trusted hook continuation and untrusted fallback in live Windows and POSIX sessions. Capture the factory job's blocked state after interactive denial. |
| [#128](https://github.com/sgvirtzman-ux/opal/issues/128) · Runtime takeovers | Lease, partial review reuse, legacy state, gate and runtime attribution fixtures. Live Claude-to-Codex takeover at approval through merge. | Finish the Codex-to-Claude takeover after partial review and verify review reuse and its final gate. |
| [#129](https://github.com/sgvirtzman-ux/opal/issues/129) · Usage | Usage fixtures and three saved jobs with aggregate tokens matching the Codex child-thread totals. | Complete. |
| [#130](https://github.com/sgvirtzman-ux/opal/issues/130) · Parity and docs | Windows and WSL local install and upgrade, three live comparison pairs, scripted parity matrix, and Windows browser smoke tests. | Finish the still-scripted matrix cases with actual agents, including independent builder, UX and UI browser evidence on the changed page. Record the operator's assessment of the comparison. |

The live scheduling, control and takeover checks are tracked in
[#188](https://github.com/sgvirtzman-ux/opal/issues/188). Use local fixtures
for checks that do not need hosted behavior. Any new hosted test issues or
PRs require operator authorization and use the disposable test repository.

## Recording remaining live runs

Use disposable, equivalent issues on two independent copies of the same
base revision. Run `/factory run <issue>` in Claude Code and `$factory run
<issue>` in Codex. Keep the original scope, routing, tools and checks identical.
Collect the version and surface, branch head, ticket and PR links, commands,
job artifacts, findings by reviewer, rounds, interventions and API-equivalent
estimate for each pair. The operator judges the three comparisons directly.
