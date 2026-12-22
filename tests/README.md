# Tests

End-to-end suites for the factory's scripts. Each one runs the real
`factory/bin/*` scripts as subprocesses against fakes, in fresh temp folders:

- a Jira Cloud server (`fake_jira.py`), modeled on a real company-managed workflow;
- a Linear GraphQL API (`fake_linear.py`) that dispatches on each operation's name, evaluates the
  queue's issue filter, pages everything in small pages, scores every query by Linear's complexity rule
  and refuses one over Linear's 10,000-point limit, and stands in for Linear's signed upload URL;
- a `gh` CLI (`bin/gh`) that records every call;
- local bare git repos standing in for the code host, with a teammate's clone that
  merges the factory's branches.

Standard library only; no network. Run them on macOS or Linux (`test_windows.py`
simulates Windows; it can't run there). One suite uses more when it's there:
`test_floor.py` runs the floor page's logic under `node` if `node` is on PATH.

```bash
python3 tests/run_all.py              # everything; GitHub regression against HEAD
python3 tests/run_all.py origin/main  # regression against another ref
python3 tests/test_workspace.py       # one suite, with each check printed
```

| Suite | Covers |
| --- | --- |
| `test_jira.py` | Jira tracker: queue, intake comments, reply detection, a resume keeping the earlier `issue.md` as `issue-<k>.md` beside `intake-<k>.md` (a failed keep only warns), labels, ready → start → merged moves, rejects, new issues, ADF (quotes hold only what Jira accepts); non-ASCII issue text through Windows-style cp1252 pipes; a failed `create` leaves no job folder; a builder's live data request reaches the ticket whole; the spec hold (`spec_hold`): parking a spec that lists decisions labels the ticket `factory:needs-decision` and posts the decisions, and approving the spec or sending it back takes the label off |
| `test_jira_subtasks.py` | Jira `tracker.subtasks`: check-tracker; NEEDS-INFO and intake REJECT stay on the ticket; ACCEPT files a sub-task (its key in the PR title and branch) and the ticket is never touched again; the queue never takes the factory's own sub-tasks for new work; needs-human, `feedback --from-issue` (the reporter trusted on the sub-task), reject (the sub-task closes), handoff and merge (QA Ready), a files job (QA Ready at handoff, delivered when the sub-task closes); in a workspace, other repos' parts as sibling sub-tasks, a part tracked on itself |
| `test_linear.py` | Linear tracker, git mode: check-tracker (team, states, every label the factory needs, settings Linear doesn't use: `ready_path`, `issue_type`, `subtasks.issue_type`); the queue filter (Triage, Done, `merged_status` and unlabeled issues left out); create with a lower-case identifier; `issue.md` keeps Markdown as written and trusts a commenter listed by email in any case; NEEDS-INFO as a `### Factory` Markdown comment; replies (a stranger's or an integration's comment isn't one, the operator's own is); a missing label is never created, and the job says which and how to fix it; ACCEPT → In Progress, merge → In Review in one move, an unknown state as a warning; rejects (back to Todo, or left where a person moved it); new-issue, `make_ready` in one move, `related` relations; a real handoff and team merge; a files job uploaded by signed PUT (no Authorization) and attached byte for byte, delivered when the issue is done, and a refused upload sending the job to a human; the spec hold; errors (HTTP 200 with `errors`, one 429 retried, two refused, no key, a `Bearer` key refused, a factory comment without its heading refused) |
| `test_linear_subtasks.py` | Linear `tracker.subtasks`, mirroring `test_jira_subtasks.py`: the sub-issue states default to the issue's (Canceled for a rejection) and the queue filter takes issues and sub-issues each in their own states; NEEDS-INFO and intake REJECT stay on the issue; ACCEPT files a sub-issue in Todo, moved to In Progress, and the issue is never touched again; handoff and merge (In Review), needs-human, `feedback --from-issue`, reject (Canceled), a files job attached to the sub-issue and delivered when it's done; in a workspace, other repos' parts as sibling sub-issues and a part tracked on itself; a held-back issue from before the switch moved to Todo; every word the factory writes says sub-issue, never sub-task |
| `test_codehost.py` | Git mode (handoff; no-ff, rebase and squash merges; a conflict, and a sync that fails for another reason; a finished job whose worktree can't be removed still finishes, once, and is cleaned up later) and GitHub mode (draft PR, escalate, merge, a conflict at merge; a merge queue: the job waits in `merging` with its branch, without a slot or a second submission, finishes once when the PR merges, escalates when the PR is closed, its head moves or it leaves the queue, and submits again after a fresh round). In both, review, approval and the merge are bound to the commit the gate checked: a commit after the gate or after approval, a PR head that moved after the factory's push, `checks.md` with no `COMMIT`, the gated SHA in the hand-off comment, and a `job merge` run again after it was killed mid-gate (its own sync merge accepted, a commit on top of it not). The spec hold (`spec_hold`), in GitHub mode: off (no key, or `false`) a spec that lists decisions builds as before; on, a routine spec does too, and one with a `## Decisions needed` section parks in `needs-decision` with a comment, the label and a `wait` row, no round and no slot; `approve-spec` records who approved which `spec.md` (its sha256) and starts round 1; `feedback` (and `--from-issue`) keeps the spec as `spec-<m>.md` and sends the job back to `spec`, where a revision parks again or builds; `spec-approval` says valid, stale or none; plain `advance` refuses both ways out; neither way out works without a free slot; a held job can be rejected or marked merged; a non-boolean `spec_hold` is an error |
| `test_workspace.py` | Workspace mode: several repos, intake's `REPO`, label override, `branch_format`, CRLF checks scripts; an issue that spans repos filed as one linked ticket per other repo, `WAITS: yes` queued at handoff (low/medium risk) or merge (high risk, `WAITS: merge`), heads-ups on feedback or reject after an early release, no re-splitting, filing failures as warnings |
| `test_deliverables.py` | Jobs that deliver files (SQL, CSV) instead of or as well as code: the gate's file checks and digest, Jira attachments and GitHub inline blocks, re-delivery as `-v2`, files edited after review never handed over, `feedback --from-issue` (trusted commenters only), a closed ticket as `delivered`, and a `both` job whose PR is marked ready but never merged |
| `test_reopen.py` | Reopened tickets: a finished job's ticket reopened by QA (Jira, Linear) or reopened (GitHub) gets a new linked job on its own branch, never twice for one reopen; a reopened ticket no job worked on gets a linked ticket to work from instead (reused, not filed twice, after a failure part way); trusted QA comments in `issue.md`, others named as left out; a reopen of a handed-off, squash-merged job; the merge that leaves a reopened ticket alone; rejects going back to `Reopened`; a reopen after a rejected job (but not a relabel, or the factory's own move back); on Linear, a reopen into `reopened_status` (refiled with a `related` issue, or a new linked job after a merge, twice), and without `reopened_status` an issue moved back from Done is plain new work, never refiled |
| `test_reviewers.py` | Reviewer routing: risk and surfaces pick the reviewers, files jobs always get `db`, `route` fails with a plain error naming `review_routing` when config.json lacks it, advisory reviewers' CHANGES never send a job back or block approval (but the round waits for them), a reviewer with no valid review file (missing or no verdict line) escalates the job with `advance <id> needs-human --reviewer-failed`, naming it on the PR and labeling the issue, while plain moves out of `review` still refuse and the flag refuses when every review has a verdict or outside review → needs-human, a reviewer taken off `advisory_reviewers` blocks again; every routed reviewer has a matching agent file, intake surface, dashboard entry and floor-page entry, and every routed reviewer's agent file carries the same read-in-full and write-before-reply wording; `job model` reads `agent_models` (absent, listed, unlisted), ignores reviewer keys with a warning, refuses bad values and reviewer agents, and the four pipeline agents keep a frontmatter default; `job effort` reads the `{"model", "effort"}` object form (model and effort, effort only, none for a string, an object without effort, an unlisted agent or no `agent_models`), both commands refuse a bad effort, an unknown key or `{}`, and `job effort` refuses reviewer agents; `route` records reviewers' effort in `agents.effort` (left out when none is set) and prints it, a surface entry replaces a risk entry's effort whole, and a bad entry in `review_routing` or `surface_reviewers` fails route with one line and records nothing |
| `test_windows.py` | Python launcher, msvcrt locking (job.json's lock, and the gate's checks lock waiting for another run and giving up after its timeout), `save()` trying job.json's replace again while a reader has the file open (refused twice it lands; refused every time it raises within 3 seconds), `job queue --peek`'s unlocked read trying again after a sharing error or half-written JSON and giving up with an error naming the job, Git Bash vs WSL, all simulated |
| `test_gate_lock.py` | The gate's checks lock (`factory/jobs/<id>/checks.lock`), GitHub mode: `gate <id> --try` and `gate <id>`, and `gate --hook` and `gate <id>`, overlapping in one worktree take turns and both pass, with the lock file outside the worktree; a wait past `checks_lock_timeout_minutes` gives `GATE: BUSY` and exit 3 for `gate <id>` and `--try` with nothing written, and exit 0 with a note for `--hook`; `job merge` with a busy merge gate stays in `merging` without escalating, pushing or merging, and finishes when run again; a holder killed mid-run leaves nothing locked; a bad timeout is a usage error |
| `test_dashboard.py` | `factory/bin/dashboard`: localhost only, already running, port taken |
| `test_update_check.py` | `factory/bin/update-check`, against a local bare repo behind a fake https URL (`url.<path>.insteadOf`): up to date, the reference moved, an unreachable reference, no `factory/reference.json` (says to update by hand), records git must never see (not https, credentials, a bad branch or commit), a job mid-stage blocks while one in `needs-human` or `parked` doesn't, uncommitted changes block, a workspace skips the tree check; only `git ls-remote` reaches the reference, and the install's HEAD, refs, status and record are untouched |
| `test_floor.py` | Opal Works (`factory/floor.html`): served under its own title; no network, no ES modules, no markup built from job text; its stages, transitions, columns, chip labels, repo colors and reviewers agree with `factory/bin/job`, `config.json` and the board; no color but the board's tokens, their ramps, the repo colors and skin; every reviewer has a lens station, a prop and a motion; the demo's scenarios are legal walks that cover every stage and every case the world draws; a spec held for a decision (`needs-decision`) rests at the Drafting Table, and a `parked` one at the Receiving Dock, with no alarm, art or sound of its own. With `node` on PATH, its data, world-state and motion layers also run with no browser: each job once at its stage's district, unknown stages, done aging, repo colors, events from diffing polls, a server that goes away, the transit queue; the crew (on shift when a stage starts, off it when it ends; reviewers only at routed stations, the rest under dust sheets; a reviewer gone when its file lands), the people, a product's facets and seals; the builder's hammer (held head-up on the backswing and landing head-first in front, every other prop keeping its grip, the sparks firing once a stroke on the landing); each demo scenario walked through the same data layer; a held spec's flag, hint and news sentences, and that it never counts as needing a human; a parked job's too, with the facets of the stage it was parked from, a path and a sentence for every move to and from `parked`, and no skipped-stage path by way of it; the alarm (every escalated job on a pad slot of its own, with its cause; the timeline of an escalation; the settled beacon; the power going out and coming back left to right; what the Tour camera watches). The alarm's limits are checked from the plain numbers in `tables.js`, with or without `node`: the accident, the siren and the rescue start in that order and end inside ten seconds, the settled beacon pulses once a second at most, nothing flashes more than three times a second, no full-screen light changes by more than a tenth in one frame, and the hand-off pad never uses the alarm. Sound is held the same way, from the notes in `tables.js`: every sound synthesized and none a file, the siren the quietest and six seconds at most, a six-note jingle of its own, one `AudioContext` made in one place and only from a click or a key; under `node`, on a stand-in for the browser's audio, nothing plays before it is turned on and unlocked, never many sounds at once, a hidden tab is silent. Settings: the URL wins over what was remembered, a kiosk starts in Tour, a `localStorage` that throws breaks nothing. The title plate's job count says "on the factory floor". Tokens beside the cost: the board's `shortTokens` and `spend` are word for word the floor page's, with no `toFixed` or `round` in the rounding, and the HUD writes every cost with `OW.data.spend`, never `money(`; under `node`, `shortTokens` gives the display rule's table, a view carries its job's count or `null`, the snapshot sums the counts there are, a count changing alone is no event, and every demo `job.json` has a count. The counter above a product: under `node`, it shows the cost, then `<n> tokens`, then the cost again, 30 seconds each (`counterMs`), the cost alone for a job with no count, and nothing for a job with no cost or a finished one; `goods.js` has no `performance`, `Date` or `document`, and `render.js` passes it the page time (`0` when frozen). Accessibility: HUD text at 4.5:1 on every plate, a cyan focus ring on every control, the keys and the Menu that lists them, less motion by the system's setting or the Menu's, one polite live region fed by an announcer that speaks every event in plain words and never faster than once every three seconds. Performance: quality gives up particles, then glow, then resolution, steps back up when frames come easily, undoes a step that made things worse and leaves a 30 Hz screen alone; particles, effects, crew, the ticker and the announcer are capped. The docs: `INSTALL.md` lists every file of the page and the README's screenshots exist. Without `node` the logic checks are skipped and the suite says so |
| `test_events.py` | The event log (`events.jsonl`), in GitHub mode: `create` writes one `created` line; each legal `advance` one `stage` line, with a `pr` line when the draft PR opens; a gate FAIL or PASS, and a verdict synced or never synced, get their `gate` and `verdict` lines ahead of the move, and a `sync` with nothing new writes nothing; a refused `advance` and `summary` leave the file untouched; a log that can't be written only warns; every escalation's `cause` (builder blocked, gate failed on the last round, rounds exhausted, a commit after the gate or after approval, the branch moving during the merge checks, the approver, a merge conflict, a reviewer with no valid review file as `reviewer-failed` followed by `feedback`); `feedback` (and `--from-issue`), `reject`, and `merged` and `delivered` by hand; a `baseline` line for a missing or empty log; a cut-off last line; replaying a full scenario gives `job.json`'s stage, round and cost; lines hold only the listed fields (`cost_usd`, never `tokens`) and no escalation text, and `job.json` gains no key beyond the listed ones (`tokens` among them) |
| `test_cost.py` | Cost and tokens from the subagent transcripts under `CLAUDE_CONFIG_DIR`, GitHub tracker (fake `gh`) in git mode: a new job starts at `"tokens": 0` right after `cost_usd` and `job summary` shows `0 tokens / $0.00`; `job sync` counts the input, output and cache-write tokens of every message once (a message repeated under one `message.id` counted once), leaves cache reads out of the count but in the cost (a cache-read-only message adds cost but no tokens), counts a model with no price in the tokens but not the cost, with the no-price warning; a transcript naming another job's folder adds nothing; `job summary` shows `<tokens> tokens / $<cost>` per row and the summed total line; `short_tokens` gives the display rule's table; a transcript's prompt is its first user line, so `attachment` lines before it are skipped and the transcript counted, a malformed line after it (a cut-off last line too) is skipped and the rest counted, and a transcript with no prompt or a bad first line counts toward no job while `job sync`, `route` and `job summary` still exit 0; a malformed usage row (also one repeating a valid row's id) and a line that isn't UTF-8 are skipped and the rest counted, while a transcript whose prompt line isn't UTF-8 or has a non-text block, or that can't be opened (a dangling symlink), counts toward no job, each with one warning per transcript per command; when the estimate itself fails, in `job advance`'s second sync or in `job summary`, the command goes on and the job keeps its figures, and a job with no `tokens` shows its cost alone |
| `test_queue.py` | `job queue --startable`, the read after every transition, on GitHub (fake `gh`), Jira and Linear in git mode and a workspace of several repos: right after `build → gate` a ticket labeled during the build is a `new` row; with every slot busy it prints nothing while plain `queue` shows `hold`; a `needs-info` job whose reporter replied is `resume ... author replied`, ahead of new tickets for the slots there are; a `moved` row (first, once, ending `(was <stage>)`) for a job merged by hand (a PR on GitHub, a branch in git mode, in its own repo in a workspace), a files job whose ticket closed (`delivered`) and merge-queue PRs that merged or were closed (`needs-human`); running jobs and `hold`, `wait` and `skip` rows never appear, and nothing to do prints nothing; plain `queue` in the same state never prints `moved` and its `new` and replied `resume` rows are what `--startable` printed; a sweep that fails part-way (fake `gh` failing on a later job's merged check) still prints the `moved` rows it saved, exits non-zero with the error on stderr, prints no `new` or `resume` rows and doesn't report the move again on the next run, while plain `queue` stays empty on that failure; `queue` with any other argument is refused, and `--help` lists `--startable` |
| `test_park.py` | Parked jobs, the same walk on GitHub (fake `gh`), Jira and Linear at concurrency 1: the label off or the ticket closed parks a running job at its next `job advance` or in `job queue --park`, and the waiting ticket gets its slot, while plain `queue`, `--startable` and `--peek` only report it; the job's files, worktree, branch and the tracker are untouched, and `job.json` `parked` and one `stage` line say why; the resume waits for a free slot, goes only to the recorded stage and changes nothing else; an open, labeled ticket the listing leaves out is never parked; a ticket that can't be read warns, parks nothing, lets `advance` go on and refuses a resume; `job reject` takes a parked job, not a running one. An answer that is cut short or isn't JSON counts as a ticket that can't be read. In both host modes, rejecting a job parked after its push but before its first gate deletes its branch on origin, unless someone else has pushed to it, it holds no commit of the job's own, or git can't tell (no `origin/<base>` ref). On GitHub also: work merged by hand ends in `merged` whichever command sees it first, a submitted PR is left alone, `job merge` parks before anything is synced or pushed and completes after the resume, escalations and intake's answers park too, and `job watch` wakes on a `closed?` row and on a resumable parked job, and repeats a lookup warning once. On Jira and Linear with `reopened_status`: the reopen that brings a parked job back is recorded as handled, so the job hands off and merges as usual and no second job starts, while a later reopen still counts. On Jira also: a branch merged by hand, a reject that fails part way and that only `job reject` can finish, and a job tracked on a sub-task. The fakes leave a ticket out of the listing with `unlisted` and fail its fetch with `issue_view_fails` (`gh`) or a fault with `always`; `issue_view_garbled` and a fault's `answer` break the answer itself |
| `test_watch.py` | `job queue --peek` and `job watch`, the queue read while agents run, on GitHub (fake `gh`), Jira in git mode and a workspace of two repos: `--peek` changes nothing (every file under `factory/jobs`, mtimes included, the fake `gh` state and the fake Jira's issues, the origin's refs and the worktrees' HEADs; only reads logged) and takes no job lock (it finishes while another process holds one, where plain `queue` waits); a job merged by hand is a `merged?` row (a PR, a branch in git mode, only in its own repo in a workspace), a files job whose ticket closed and a running job whose issue closed are `closed?` rows, and the `--startable` after it makes the move; its `new` and replied `resume` rows equal `--startable`'s with a free slot, a replied job and a new ticket competing for a slot, a hand-merged job freeing one, and every slot busy; `job watch` exits 0 with a ticket labeled while it runs, ignores `--ignore`d issues, ends with `WATCH: IDLE` after `queue_watch_max_seconds`, logs one failed poll and goes on, exits 1 after three in a row, refuses bad `queue_poll_seconds` and `queue_watch_max_seconds`, and never holds up `job advance` or `job sync`. The suite polls faster than the 30-second minimum through `FACTORY_TEST_POLL_SECONDS`, an environment variable for the suites only |
| `test_github.py` | Regression: the GitHub Issues + PRs setup behaves exactly as at a git ref (default `HEAD`) |

## Looking at Opal Works

`test_floor.py` holds the floor page to what can be checked without a browser.
How it looks, sounds and moves is checked by eye, in the demo, which needs no
jobs and no network:

```bash
factory/bin/dashboard        # then open http://127.0.0.1:8000/floor.html?demo=1
```

`&seed=<n>` makes a run repeatable, `&at=<seconds>` starts it at a moment and
`&freeze=<seconds>` holds one still, which is what a screenshot wants: the
same picture every time. `?debug=1` adds the panel that forces a job to any
stage or cause, plays any event or sound, cuts the power and shows the frame
rate, the quality level and what is in each capped pool. It can also load the
island: "add a job" sends a new one down the tube to play any scenario (they
are numbered x01, x02, and so on), and the "bays" row raises or lowers the
demo's `concurrency`, which is how many benches and turntables the island
keeps. The scripted jobs go on as written, about three at work, so a busy
island at a higher concurrency takes a few added jobs. Add more jobs than
there are bays to see the rack: the bays stay full size, and the rest stand
small in a row in front of the district until a bay comes free.

The reference screenshots in `docs/assets/floor/` were taken with seed 0, in a
1440 by 900 window. A headless browser is not a dependency of this repo; if
Playwright is on the machine, this takes the still ones again (the server
running, as above):

```js
// node shots.js    (run from the repo's root)
const { chromium } = require('playwright')
const SHOTS = {
  overview: 'freeze=285',        // six lens stations staffed, a settled alarm, a reject in the chute
  handoff: 'freeze=210',         // a files job (a canister) on the Hand-off Pad, the courier waiting
  'unknown-stage': 'freeze=670', // a stage the page doesn't know: the banner and the error plate
  kiosk: 'freeze=285&kiosk=1',
}
;(async () => {
  const browser = await chromium.launch()
  const page = await browser.newPage({ viewport: { width: 1440, height: 900 } })
  for (const [name, query] of Object.entries(SHOTS)) {
    await page.goto(`http://127.0.0.1:8000/floor.html?demo=1&seed=0&${query}`)
    await page.waitForTimeout(1500)
    await page.screenshot({ path: `docs/assets/floor/${name}.jpg`, type: 'jpeg', quality: 86 })
  }
  await browser.close()
})()
```

The others need a hand on the page. `menu.jpg` and `items.jpg` are
`freeze=285` with the Menu (`?`) and the Items list (`I`) open; `follow.jpg`
is the same moment with job 007 opened and `F` pressed. `siren.jpg` is
`at=684`, about ten seconds in, while job 017's siren is on. `outage.jpg` is
`at=285&debug=1` a few seconds after "cut the power", with the panel cropped
out (or `OpalWorks.app.power(true)` in the console, without it).

What to look for, whenever the page changes:

- **The alarm** (`at=684`, or the debug panel's "escalate" row): the accident,
  then the siren, then the rescue, in that order and over inside ten seconds;
  one slowly turning cone of light, never a flash; calm again within five
  seconds of the job leaving the Alarm Bay.
- **The scrap flumes** (the debug panel's "rejected"): all six stay dim
  while idle, even with jobs on the Scrap Heap; only the flume a reject is
  sliding down lights, fading up and back down.
- **Sound** (`&sound=1`): nothing on page load, whatever the URL says; the
  siren after the first click, six seconds, then silence while the job waits.
- **Less motion** (the Menu's switch, or the system's setting): no shake, no
  bursts, no travelling camera, nobody walking; the plate, the alerts and the
  ticker still say what happened.
- **Keys**: `Tab` to a job, `Enter`, `Esc`, then `M`, `F`, `T`, `S`, `I`, `?`.
- **District names**: click one (or `Tab` to it and press `Enter`) and the
  Items list opens with only the jobs there; "Show every job" widens it again.
- **Frame rate** (`?debug=1`): 60 frames a second at 1080p with three live
  jobs and the alarm on; with `?quality=auto` on a slow machine the level
  steps down through particles, glow and resolution, and says so.
- **A long run** (`?demo=1&speed=50`, left for half an hour): the debug
  panel's pools stay under their caps and the browser's memory stays flat.

Before committing a change to `factory/`, run `python3 tests/run_all.py`: every
suite must pass and the regression must report "all the same". A deliberate
behaviour change shows as a DIFF; say so in the PR.

The suites set their own git identity (`BASE_ENV` in `support.py`), so they
need no `user.name` or `user.email` on the machine.

Every factory process the suites start runs with `EncodingWarning` as an error
(`STRICT_ENCODING` in `support.py`), so a file read or write, or a text-mode
subprocess, that doesn't name its encoding fails the run. Windows defaults to
cp1252, which can't hold issue text like "→"; name `encoding="utf-8"` (and
`errors="replace"` for command output) every time.
