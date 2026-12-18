# Proposal: eval hill-climbing for the factory

Status: assessment, not a spec. Nothing here is built.

The idea: build evals from past jobs, then loop. Each iteration changes
`config.json` (models, effort) and the agent and skill `.md` files, runs the
eval, and keeps the change if it scores better. If it scores worse, the change
is reverted and the failures shape the next attempt. It runs only on chosen
jobs at first.

Decided with the operator:

- 20 to 100 finished jobs exist in `factory/jobs/` today.
- "Better" means a higher quality score while staying under a cost budget.
- The loop runs on the operator's machine, on the Claude plan, the same way
  `/factory` does.
- The first campaign covers **intake and the approver** only.
- People rarely edit a factory PR before merging it. They send feedback and
  ask for another round instead. So people's corrections arrive as
  `feedback-<k>.md` rounds, which are already recorded, and recording what the
  team changed in its own PR is dropped.
- The guardrail sections of the agent `.md` files are marked as off limits to
  the loop. Campaign 1 edits `intake.md` and `approver.md`, so these markers
  must be in place before it runs.

Recording issues: #153 (starting commits), #154 (provenance), #155 (diffs),
#156 (transcripts), #157 (usage per agent, after #152), #158 (outcome labels),
#159 (reverts), #163 (`issue.md` as each intake saw it).

Guardrail markers and `lockcheck`: #164. Campaign 1 spec (eval set, replay,
comparison for intake and the approver): #165. Neither is labeled `factory`
yet.

## Verdict

**Feasible, but not as written, and not with the data we have yet.** Three
things decide it:

1. **The loop is the easy part. The eval is the hard part.** Write the eval
   badly and the loop will tune the factory to the eval, not to good work.
   Three parts of the idea as stated would lead there. The eval is
   rebuilt each time, one run is compared with one run, and some metrics
   come from what the agents report about themselves. The fixes are below.
2. **We capture enough to grade decisions. We don't capture enough to
   replay a job.** `events.jsonl`, the verdict files and the job folder are
   enough to grade intake and the approver against what a person did later.
   A full job can't be replayed faithfully. Nothing records the base
   commit the job started from, the config and prompt version it ran with, or
   the diff people finally accepted. Transcripts aren't kept either.
3. **Replaying jobs is the expensive part, and the test fakes already cover
   most of it.** `tests/` already runs the real scripts against a fake `gh`,
   fake Jira and Linear servers and local bare git repos. A replay harness
   can be built on those. What's missing is a way to run the orchestrator
   without a person at the keyboard.

Recommended order: start capturing the missing data now, because it takes
weeks to build up. Next, hill-climb the cheap decision stages (intake,
approver, reviewers). Full builder replays come last, and only to confirm a
change before it's promoted.

## How it maps onto Opal

| Piece of the idea | Opal today | Fit |
|---|---|---|
| "Designated jobs" | The `factory` label picks the queue. Labels like `factory:<repo>` already route jobs. | An `eval` label or a `job.json` flag can mark which jobs feed the eval set. |
| Config to tune: models, effort | `agent_models`, `review_routing`, `surface_reviewers`, with `{model, effort}` entries | Good. The choices are few and separate, so you can search them in a grid. No LLM needs to suggest them. |
| Prompts to tune | `.claude/agents/*.md`, `.claude/skills/factory/SKILL.md` | Works, but these files also hold the **guardrails**: no live-database writes, the trust boundary on issue text, protected paths. The loop must not be able to edit those parts (see "Guardrails" below). |
| Run outcomes | `job.json`, `events.jsonl`, `round-N/checks.md` and the reviews, `decision.md`, `feedback-k.md`, `reopen_of` | Strong for **process** metrics. Weak for **outcome** metrics. |
| Sandboxed runs | `tests/pipeline.py`, `fake_jira.py`, `fake_linear.py`, `tests/bin/gh` | Reusable. They're the base of a replay harness. |
| Never changing your own rules | `protected_paths` stops a job branch from editing `config.json` and `checks.sh` | The loop edits exactly those files. So it has to run outside the factory, and its winners land as a PR a person approves. |

## Open question 1: do we capture enough?

### To build high-fidelity evals

An eval task needs four things: the **input**, a **starting state** it can
be reproduced from, a **reference** for what good looks like, and **labels**
for how it turned out.

| Need | Captured? | Where / gap |
|---|---|---|
| Input: issue text | Yes | `issue.md`, with comments limited to trusted authors |
| Starting state: the base commit the worktree was cut from | **No** | `git worktree add … origin/<base>` (`factory/bin/job:1250`) doesn't save the sha. You could guess it from the merge-base of the PR branch, which works until the branch is deleted. |
| Starting state: the config and prompts the job ran with | **No** | Nothing records which `config.json` or agent `.md` was live at each spawn. Without that, an outcome can't be tied to a config, and the history can't serve as a baseline. |
| Reference: the diff people accepted | Partly | On GitHub, the merged PR keeps it. In git mode the team's PR can differ from the factory's branch, and that difference is **the most useful signal you have**, but nothing records it. Squash merges hide it further. |
| Reference: acceptance criteria | Yes, but written by a model | `spec.md`. Its criteria are often runnable commands, which makes them good graders. But a model wrote them, so they only count as ground truth when the job merged and wasn't reopened. |
| Labels: did a person override the factory? | Partly | Reopens (`reopen_of`), feedback files, escalation causes and manual `merged` are recorded. Missing: whether an escalated PR merged as is or was changed first, reverts, and follow-up bug tickets. |
| Traces: what the agents actually did | **No, and they expire** | Transcripts live in `~/.claude/projects/…/subagents/` and are only summed into `cost_usd`. Claude Code deletes old transcripts (`cleanupPeriodDays`, 30 days by default). Their format isn't a documented interface. |
| Volume | Marginal | 20 to 100 jobs, gitignored, on one machine. That's enough for a small frozen eval set plus a held-out split. It isn't enough to find small improvements (see "Noise"). |

### To measure quality at each iteration

| Metric | Available | Problem |
|---|---|---|
| Gate passes in round 1, rounds to approval | Yes (`events.jsonl`) | Measures the process, and can be gamed: weaker reviewers mean fewer rounds. |
| Escalation rate and cause | Yes | Only means something next to the label "would a person have merged it as is?". |
| Cost, wall time | Total only; `t` is on every event | No breakdown per agent. It's in the transcripts, but they aren't stored. |
| Reopen rate | Yes | Arrives weeks late, too slow for a loop. Use it to calibrate, not to score. |
| Correctness against a reference | **No** | Needs hidden tests or a judge (see "Eval design" below). |
| Reviewer precision and recall | **No** | Needs seeded defects, or later rounds labeled by hand. |

**Short answer:** we capture enough to grade **decisions** (intake,
reviewers, approver) against what people did later. We don't capture enough
to **replay** a job faithfully or to **score its correctness**. Every
missing piece is cheap to add, and P0 below lists them.

## Where the idea needs work

1. **An eval rebuilt each iteration can't measure progress.** If every
   iteration builds a new eval from the latest runs, two scores come from
   different tests and can't be compared. The optimizer also starts grading
   its own homework, because the runs it changed become the eval. **Fix:** build
   the eval once per *campaign* and freeze it (a manifest with a hash), and
   rebuild it only between campaigns. Draw tasks only from jobs a person
   validated.
2. **One run against one run is noise.** Agent pipelines are random. Running
   the same config twice can change more than a prompt edit does. **Fix:**
   run every task K times (3 is the minimum) for both the baseline and the
   candidate, compare them task by task, and require a margin. With 15 tasks,
   a one-sided sign test needs the candidate to win **12 of 15** for
   p < 0.05. Winning 11 gives p ≈ 0.06.
3. **Tuning on the tasks you score on overfits.** **Fix:** split tasks into
   a search set and a held-out set. Search on the first. Promote a change
   only when it also wins on the held-out set. Rotate the held-out set
   between campaigns.
4. **Model-generated files aren't ground truth.** `spec.md`, `build.md` and
   the reviews are model outputs. Tune against them and you lock in their
   mistakes. `build.md`'s acceptance checkboxes are the builder grading
   itself. **Fix:** ground truth is what people did: the merged diff, the
   feedback, reopens, overrides. Use model files only once a person's
   outcome backs them up.
5. **Changes to the factory's own rules invite reward hacking.** A loop that
   is scored on rounds or escalations will learn that reviewers who always
   pass "improve" both. **Fix:** grade with things the loop can't edit. That
   means hidden tests, the frozen judge, and labels from people. The loop
   must have no write access to graders, the eval set, `checks.sh`, or
   anything that lives outside its mutation allowlist.
6. **Answer leakage when replaying.** If the replay repo contains refs from
   after the base commit (the merged branch, or `main`), the builder can
   find the answer with `git log --all`. **Fix:** clone at the base sha with
   no other refs.
7. **Credit assignment.** If one iteration changes three prompts and two
   models, you won't know what helped. **Fix:** one change per iteration,
   and evals per stage that hold upstream artifacts fixed. For example, test
   a builder change against the historical `spec.md` so spec-writer variance
   stays out of the score.
8. **Model and effort don't need hill climbing.** Each agent has about
   4 models × 5 effort levels. Under a cost cap, most of those combinations
   are out. Search them one agent at a time with a grid. Use LLM-proposed
   changes only for prompts, where the space has no limit.
9. **"Designated jobs" can mean two things.** It could mean (a) jobs whose
   history *feeds the eval*, or (b) live jobs that *run under the
   experimental config*. Option (b) is online A/B testing, and real side
   effects (PRs, comments, merges) come with it. Start with (a) only, as
   offline replay. Consider (b) once a change has been promoted and you want
   to confirm it in production.
10. **The loop needs to remember what it tried.** "Use the failures to shape
    the next attempt" is the right instinct; it's reflective prompt
    optimization. Add a **ledger** of every change tried, its result and its
    failure notes, so the proposer doesn't retry rejected ideas. Add a
    stopping rule too: a budget, or N tries in a row with no improvement.
11. **Promotion needs a person.** `config.json` is a protected path for good
    reason. A factory that merges changes to its own config and prompts has
    no guardrails left. The loop's output is a PR with the eval evidence
    attached, and a person merges it.

## Eval design

### Task construction (once per campaign, frozen)

For each chosen job that a person validated (merged and not reopened, or
escalated and resolved by a person), save:

- `issue.md`, the base sha, and the repo cloned at that sha with no later refs
- `reference.patch`: the diff people accepted
- `spec.md` from history, for evals that start from the spec
- the acceptance commands extracted from `spec.md`, which become hidden graders
- hidden tests: test files added or changed in `reference.patch`. The
  candidate never sees them. They run against the candidate's code, the way
  SWE-bench uses fail-to-pass and pass-to-pass tests. They're brittle when
  the candidate chooses a different interface, so use them only where the
  spec or issue fixed the interface.
- an outcome label: `clean-merge`, `merged-after-feedback`,
  `escalated-merged-as-is`, `escalated-changed`, `reopened`,
  `rejected-by-human`

### Graders (cheapest first)

1. **Deterministic:** `checks.sh` passes, hidden tests pass, acceptance
   commands pass, no protected-path violation.
2. **Labels from people:** did the decision match what a person did? For
   example, an approver ESCALATE on a job a person later merged as is
   counts as a false escalation.
3. **LLM judge:** a rubric score of the candidate diff against the spec and
   `reference.patch`. Its model and prompt are pinned and outside the loop.
   Calibrate it once against about 20 jobs a person has scored before you
   trust it.
4. **Cost and wall time:** a constraint, not a score. Reject any candidate
   over budget.

### Evals per stage (cheap, with clear credit)

| Stage | Eval | Cost per task |
|---|---|---|
| intake | Given `issue.md`, compare decision, risk and surfaces with the outcome labels | One agent call |
| approver | Given the final round's files, compare APPROVE or ESCALATE with what a person did | One agent call |
| reviewers | Seeded defects: inject known bugs (taken from reopen fixes, or code mutations) into merged diffs, then measure recall and false CHANGES | One call per reviewer |
| builder | Replay from the historical `spec.md`, then grade with hidden tests, acceptance commands and the judge | A full build loop |
| end to end | Replay from `issue.md` | A full job. Use it only to confirm a change before promotion. |

## What to build

### P0: capture (small changes; start now so data builds up)

- Save `base_sha` in `job.json` and in the `created` event when the worktree
  is cut.
- Save **provenance** in `job.json`: the git sha of the factory checkout and
  a hash of `config.json` and of each agent `.md`, recorded at each spawn.
- Copy the job's subagent transcripts into the job folder when the job
  finishes. Accept that their format may change.
- Keep a cost, token and duration breakdown per agent. The cost parser
  already reads all of it.
- At merge or handoff, write `reference.patch`. (Recording what the team
  changed in its own PR is dropped: people rarely edit factory PRs, and send
  feedback for another round instead.)
- Add outcome labels: escalated and merged as is, or changed first; reverts.
- Export finished job folders to a corpus that is backed up. `factory/jobs/`
  is gitignored and exists on one machine only.

### P1: replay harness and eval set

- `factory/bin/eval build-set`: builds a frozen eval set from labeled jobs,
  with a manifest hash and a search/held-out split.
- `factory/bin/eval replay <task> --config <dir> --from <stage>`: runs the
  real scripts against the fakes from `tests/`, in a clone at the base sha.
  Nothing reaches the real tracker or code host.
- Run the orchestrator without a person (`claude -p` or the Agent SDK,
  driving the same skill). This is the biggest single piece of work, and the
  biggest unknown.

### P2: graders and the loop

- Graders and judge calibration.
- The loop itself:
  1. A proposer agent reads the failures and the ledger and proposes **one**
     change inside the allowlist.
  2. A runner runs each task K times.
  3. A comparator makes the paired comparison against the threshold.
  4. A held-out check runs before promotion.
  5. Promotion is a PR with the evidence attached.
- The allowlist and a guardrail lint. Agent `.md` files mark the parts that
  can't change (for example `<!-- eval:locked -->` … `<!-- /eval:locked -->`).
  The loop throws out any candidate whose diff touches a locked part, a
  grader, `checks.sh`, or a key in `config.json` that isn't allowlisted.

## Cost

Cost per iteration ≈ tasks × K × average cost of the stage being tested ×
2 (baseline and candidate). The baseline can be reused until the base models
change, but rerun it now and then, because models drift.

- **Stage evals:** 15 tasks × 3 runs × a few cents each, so it costs dollars.
  Run them freely.
- **Builder or end-to-end replays:** 15 × 3 × the job's real `cost_usd`.
  At $5 per job that's about $225 per candidate. On a plan, the real limit
  is **rate limits and wall time**, not dollars. Running at `concurrency` 3,
  45 job replays take hours. Use replays to confirm a change, not to search.

## Noise and power with 20 to 100 jobs

Taking out a held-out set leaves maybe 10 to 30 search tasks, so only large
effects will show (more than about 20 percentage points on a pass rate).
That's acceptable for a first campaign: the early wins (the wrong model on a
reviewer, a vague instruction) tend to be large. Small gains will need a
bigger corpus, or seeded and synthetic tasks for the stage evals.

## Phased plan

1. **Now:** P0 capture. Label the existing 20 to 100 jobs with outcome
   labels; that's a few hours of a person's time and needs no new code.
2. **First campaign:** intake and approver. Their labels exist, each task is
   one call, and credit is clear. Grid-search model and effort under the cost
   cap, then try prompt changes.
3. **Second campaign:** reviewers, with a seeded-defect benchmark.
4. **Third campaign:** the builder, with replays from `spec.md` against hidden
   tests and the judge, once the replay harness exists.
5. **Later:** run a promoted config on a share of live labeled jobs to
   confirm it, alongside the offline eval.
