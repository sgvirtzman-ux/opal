# Spec: Linear as a tracker (issue #142)

Issue: [#142 Add Linear (linear.app) as a ticket queue source system](https://github.com/sgvirtzman-ux/opal/issues/142)
(mirrored from Linear SWE-24).

## 1. Scope

### Goal

Setting `"tracker": {"type": "linear", ...}` in `config.json` makes the
factory run its whole loop off a Linear team's issues, as `"type": "jira"`
does today. That covers:

- the queue
- intake's comments, and replies to them
- labels
- status moves on accept, merge and reject
- reopen detection
- filing new issues
- tracking each job on a sub-issue (Jira's `tracker.subtasks`)
- attaching deliverable files to the ticket
- `check-tracker`

Code stays on the configured code host (`github` or `git`). Only the tracker
changes.

### In scope (v1)

1. A `Linear` adapter in `factory/lib/tracker.py`. It implements every method
   the `GitHub` and `Jira` adapters do, including the sub-task and attachment
   methods, and returns issues in the shape the module docstring defines.
2. `trackers.load()` accepts `type: "linear"`.
3. `factory/bin/job` loses its assumptions that the tracker is GitHub or Jira:
   - the source name
   - the reopened-status hint
   - the wording "sub-task" in its messages
4. Tests:
   - a fake Linear GraphQL server
   - `test_linear.py`, mirroring `test_jira.py`
   - `test_linear_subtasks.py`, mirroring `test_jira_subtasks.py`
   - Linear sections in `test_queue.py` and `test_reopen.py`
5. Docs:
   - README
   - INSTALL: choosing a tracker, config, credentials, labels, sub-issues,
     verifying, updating
   - DESIGN
   - the factory skill
   - the intake and spec-writer agent descriptions

### Out of scope (v1)

Each of these could be a follow-up ticket.

| Item | Why it's deferred |
|---|---|
| OAuth app actor (`actor=app`) | A personal API key fits the factory's single-operator model. OAuth needs an app registration and a token refresh flow. |
| Reopen detection without `reopened_status` | It would need state history inside the queue query (§4.4). |
| Creating labels automatically | Decided against: the operator creates them (§4.5). |
| Webhooks instead of polling | The factory polls on every tracker today, and polling fits within Linear's rate limits (§5). |
| Projects, cycles, estimates, assignees | The factory doesn't use their Jira equivalents either. |
| Managing Linear's own GitHub integration | Documented only (§4.6). |

### Risk and surfaces

- **Risk: medium.** It is a new adapter behind an existing interface, but it
  touches the trust boundary: which comments the factory treats as its own,
  and who counts as the author. It also uploads files to Linear's storage.
- **Surfaces:** `code` and `security`. There is no UI or database work; the
  dashboard already shows `issue_ref`, `issue_url` and `ticket_ref`
  generically.

## 2. Linear facts this design relies on

These were checked against Linear's developer docs and the published SDK
schema (`packages/sdk/src/schema.graphql` in `linear/linear`).

**API basics**
- **Endpoint.** There is one GraphQL endpoint,
  `https://api.linear.app/graphql`. A response can be HTTP 200 and still
  carry an `errors` array, so the adapter checks `errors` on every response.
- **Auth.** A personal API key goes in the header as `Authorization: <key>`,
  with **no** `Bearer` prefix.
- **Lookup by identifier.** `issue(id:)` and `issueUpdate(id:)` accept the
  identifier (`ENG-123`) directly.

**Workflow and issues**
- **States.** Workflow states belong to a team. Each has a `name`, and a `type`
  that is one of `triage`, `backlog`, `unstarted`, `started`, `completed` or
  `canceled`.
- **Any move is allowed.** An issue can move from any state to any other, so
  Jira's `ready_path` and its transition search don't apply.
- **Sub-issues.** Sub-issues are ordinary issues with `parentId` set:
  - They share their team's workflow; there is no separate sub-task type or
    workflow.
  - Nesting is allowed. The factory still tracks a job on an existing
    sub-issue itself, as on Jira (§4.7).
  - `IssueFilter` has `parent` (null or not) and an `or` combinator.

**Labels, comments and relations**
- **Labels** are entities with ids, scoped to a team or to the workspace:
  - `issueAddLabel(id, labelId)` and `issueRemoveLabel(id, labelId)` add and
    remove them.
  - `issueCreate` takes `labelIds`.
- **Comments.** `commentCreate(input: {issueId, body})` creates a comment.
  - The body is Markdown both ways, so Jira's ADF conversion isn't needed.
  - `CommentCreateInput` has no metadata or property field, so Linear has no
    hidden marker for comments.
- **History.** `IssueHistory` records `createdAt`, `actor`, `fromState` and
  `toState`.
- **Relations.** `issueRelationCreate(input: {issueId, relatedIssueId, type: related})`
  links two issues.

**File uploads**
1. `fileUpload(contentType, filename, size, metaData)` returns `uploadUrl`,
   `assetUrl` and the required `headers`.
2. PUT the bytes to `uploadUrl` with exactly those headers plus
   `Content-Type`. The PUT must **start within one minute**.
3. `attachmentCreate(input: {issueId, url: assetUrl, title})` lists the file
   on the issue.

Uploads are private by default: viewing them needs a Linear login.

**Rate limits**
- 2,500 requests per hour per user, shared by all of that user's keys.
- 3,000,000 complexity points per hour, and at most 10,000 points per query.
- A request over the limit gets HTTP 429, an `extensions.code` of
  `RATELIMITED`, and a `Retry-After` header.

## 3. Configuration

```json
"tracker": {
  "type": "linear",
  "team": "ENG",
  "ready_status": "Todo",
  "start_status": "In Progress",
  "merged_status": "In Review",
  "reopened_status": "Reopened",
  "subtasks": { "ready_status": "Todo", "start_status": "In Progress",
                "merged_status": "In Review", "closed_status": "Canceled" },
  "trusted_commenters": []
}
```

| Key | Required | Default | Meaning |
|---|---|---|---|
| `team` | yes | none | The team **key** (the `ENG` in `ENG-12`). Issues the factory files go to this team. |
| `merged_status` | yes | none | The state an issue moves to when its work merges. |
| `ready_status` | no | none | If set, the queue is issues labeled `factory` in this state, `start_status` or `reopened_status`. If unset, the queue is labeled issues whose state type isn't `triage`, `completed` or `canceled`, and whose state isn't `merged_status`. |
| `start_status` | no | none | The state an issue moves to when intake accepts it. |
| `reopened_status` | no | none | The state QA moves a failed ticket to. **Reopen detection is off without it** (§4.4). |
| `subtasks` | no | off | `true`, or an object of settings, tracks each job on a sub-issue (§4.7). The object's keys and their defaults: `ready_status` (top-level `ready_status`, else `"Todo"`), `start_status` (top-level `start_status`, else `"In Progress"`), `merged_status` (top-level `merged_status`), `closed_status` (`"Canceled"`). |
| `api_url` | no | `https://api.linear.app/graphql` | Not documented for users. It exists so the tests can point at the fake server. |
| `trusted_commenters` | no | `[]` | The existing generic key. On Linear the values are user ids, display names or emails (§4.3). |

`check-tracker` rejects these keys with a one-line reason each: `ready_path`
(there are no transitions to walk), `issue_type`, `link_type` and
`subtasks.issue_type`.

**Credentials:** set `LINEAR_API_KEY` in `.claude/settings.local.json`, as for
Jira. It never goes in `config.json`.

**Network:** the factory's machine must reach `api.linear.app` and the host
of the signed upload URL that `fileUpload` returns. That host is
Linear-controlled cloud storage. Restricted networks need it on their
allowlist, and INSTALL says so.

## 4. Implementation

### 4.1 `factory/lib/tracker.py`: `class Linear`

```python
class Linear:
    kind = "linear"
    name = "Linear"            # display name, see 4.2
    subtask_noun = "sub-issue" # see 4.2
    attaches = True
```

#### HTTP: `_gql(op_name, query, variables)`

- POSTs `{"operationName", "query", "variables"}` to `api_url`, with the header
  `Authorization: $LINEAR_API_KEY`. It uses only the standard library's
  `urllib`, as the Jira adapter does.
- Every query is a **named operation**. The fake server dispatches on
  `operationName`, so it never has to parse GraphQL.
- It raises `TrackerError` on:
  - an HTTP error
  - a non-empty `errors` array
  - a mutation that returns `success: false`

  The error names the operation and the first message, truncated to 500
  characters.
- On HTTP 429 or a `RATELIMITED` error, it retries **once**, after
  `Retry-After` seconds capped at 60. If the retry fails too, it raises
  `TrackerError("Linear rate limit ...")`.
- With no key in the environment, it raises
  `TrackerError("set LINEAR_API_KEY in the environment (see INSTALL.md: Linear)")`.

#### Cached lookups

Each lookup runs once per adapter instance.

- `_team()` finds the team with `teams(filter: {key: {eq}})` and caches its
  `id` and its states (`id`, `name`, `type`). It raises if the team doesn't
  exist.
- `_state_id(name)` matches a state name, case-insensitively.
- `_label_id(name)` looks up a label by name among the team's labels and the
  workspace's labels. **It never creates a label.** If the label is missing,
  it raises `TrackerError(f"Linear has no label {name!r} for team {team}:
  create it (INSTALL.md: Labels), or run job check-tracker")`.

#### Ids

- `parse_id(text)` uses Jira's `KEY` regex and upper-cases the match.
  `ref(id)` returns `id` unchanged.
- `sort_key(id)` returns `(team, int(n))`.
- `url(id)` returns the `url` from the issue's last fetch, fetching it if
  needed. The adapter never builds URLs itself.
- `pr_link(issue)` returns `(f"{id}: ", f"Linear: [{id}]({url})")`. It
  deliberately uses no magic word such as "Fixes" (§4.6).

#### Reads

- `me()` queries `viewer { id name displayName email }` and returns
  `{"id": id, "name": displayName or name, "email": email}`.
- `fetch(id)` queries `issue(id:)` for:
  - `identifier`, `title`, `description` and `url`
  - `creator {id name displayName email}`
  - `labels {nodes {name}}`
  - `state {name type}`
  - `parent {identifier}`
  - `comments(first: 100)`, following `pageInfo` until there are no more
    pages

  It maps the result to the shared shape:
  - `author`: the `creator`. If the creator is null (an integration filed the
    issue), the author is `{"id": None, "name": "unknown"}`.
  - `open`: true unless `state.type` is `completed` or `canceled`.
  - `parent`: `parent.identifier`, or `None`.
  - `reopened`: `self.reopen(id, state.name)`.
  - `comments`: for each comment, `user`, or `botActor.name` if it has no
    user, plus `createdAt` and `body`. `factory` is set by the rule in §4.3.
    Comments are sorted by `createdAt`.
- `status(id)` returns `state.name`.
- `list_queue(label)` queries `issues(filter: ..., first: 100)` and follows
  pages up to 200 issues, as the Jira adapter does. It sorts by `sort_key`
  and returns `[{"id", "title", "reopened": is_reopened(state.name)}]`.
  - The filter is `team.key == team`, plus `labels.name == label`, plus the
    state clause from §3.
  - With `subtasks` on, the state clause becomes:
    `or: [{parent: {null: true}, <issue states>}, {parent: {null: false},
    state.name in [sub ready, sub start]}]`.

#### Writes

- `comment(id, body, factory=True)` creates the comment with `commentCreate`.
  When `factory` is true, it asserts that the body starts with `### Factory`,
  which §4.3 relies on.
- `add_label(id, label)` calls `issueAddLabel`.
- `remove_labels(id, labels)` calls `issueRemoveLabel` for each label the
  issue carries. A label that doesn't exist is skipped, not an error.
- `create(title, body, labels)` calls `issueCreate` with `teamId`,
  `title[:255]`, a Markdown `description` and `labelIds`, and returns the new
  issue's `identifier`.
- `create_subtask(parent, title, body, labels)` does the same as `create`,
  plus `parentId` (the parent's UUID, from a fetch) and the `stateId` of
  `subtasks.ready_status`.
- `attach(id, name, data)` is covered in §4.8.
- `relate(id, other)` calls `issueRelationCreate` with type `related`. It
  returns `None`, or a warning string if the call fails.
- `transition_to(id, status)` returns `None` if the issue is already in that
  state. Otherwise it calls `issueUpdate(id, {stateId})`. It returns `None`,
  or the reason the move failed. For an unknown state the reason is
  `"team ENG has no state named 'X' (it has: ...)"`.
- `make_ready(id)` moves the issue to `ready_status` if that is set. There is
  no path to walk.
- The status hooks follow the Jira adapter's semantics one for one:
  - `on_started`, `on_rejected` and `on_merged`, sub-task branches included
  - `_on_subtask(job)` and `_move_subtask(job, setting)`
  - `on_files_handoff`, which moves the sub-issue to `subtasks.merged_status`
  - `merge_followup(job)`, which says "this sub-issue" or "this issue"
  - `notify_escalation`, which comments with a pointer to the PR

#### `check(label)` checks and prints

- the viewer
- that the team exists
- every configured state, and every `subtasks.*` state, among the team's
  states; the error lists the states the team has
- that no unsupported key is set
- that every label the factory needs exists: the queue label, the label for
  each of `labels.*`, and in a workspace `<queue>:<repo>` for each repo. It
  fails with the full list of missing labels.
- a description of the queue filter
- the number of issues in the queue

#### `load()`

- Add: `if kind == "linear": return Linear(tracker, config["labels"], repos)`.
  `repos` is the workspace's repo names, read from `config.json` the way
  `workspace.Workspace` reads them. They are needed only for the workspace
  label check.
- Change the error message to "use github, jira or linear".
- Update the module docstring to name Linear in its notes on `id`, `ref`,
  `parent`, `reopened`, `subtasks` and `attaches`.

### 4.2 `factory/bin/job`

- **Source name.** At lines 541 and 1893, replace
  `"GitHub" if kind == "github" else "Jira"` with `tracker().name`. Add
  `name` to the GitHub and Jira adapters.
- **Reopened-status hint.** At lines 1582 and 1583, replace the
  `kind == "jira"` check with `getattr(tracker(), "reopened_status", None)`.
- **The word "sub-task".** Add `subtask_noun` to every adapter: `"sub-task"`
  for GitHub and Jira, `"sub-issue"` for Linear. Use it in the strings people
  read:
  - the split list (line 944)
  - the body of the sub-issue `open_subtask` files (line 1011)
  - the warning when the sub-issue isn't closed (line 1154)
  - the message when `create` refuses the factory's own sub-issue (line 1579)
- **Docstrings and help text.** At lines 16, 39, 81, 259 and 994, add Linear
  and `ENG-12`. Line 994 says "Jira has no sub-tasks of sub-tasks"; make it
  "the factory never nests them".
- **`trusted()`** (line 481) also matches `comment["author"].get("email")`
  against `trusted_commenters`, case-insensitively.
- Nothing else changes. `track()`, `subtasks_on()`, `open_subtask()`,
  `file_splits()` and `deliver()` are already generic over the adapter.

### 4.3 Which comments are the factory's own (trust boundary)

**Rule:** a comment is the factory's own when both hold:
- `user.id == me().id`
- its body, with leading `#` characters and spaces removed, starts with
  `Factory`

This is the fallback the Jira adapter already uses. It works because every
factory comment starts with a `### Factory ...` heading, which the adapter
asserts.

The operator's own replies still count as replies unless they start with
"Factory". INSTALL recommends a dedicated Linear member for the API key.

### 4.4 Reopen

Reopen detection works only when `reopened_status` is set:

- An issue counts as reopened while its state matches `reopened_status`.
- `list_queue` flags it from the state name alone, which costs nothing extra.
- `fetch()` reads `at`, `by` and `from` from the newest `IssueHistory` entry
  whose `toState.name` matches. `history(first: 50)` follows `pageInfo` until
  there are no more pages.

Without `reopened_status`, `reopened` is always `None`, and INSTALL says so.
The queue sweep, around line 1691 of `factory/bin/job`, decides from
`list_queue`'s cheap flag whether to fetch an issue at all. A flag that
guessed wrong either way would be worse than none:
- always `False`: real reopens are missed silently
- always `True`: every brand-new issue is refiled as "reopened, never worked
  on"

### 4.5 Labels: created by the operator

- The adapter never creates labels.
- INSTALL's **Labels** step for Linear lists the labels to create as team
  labels:
  - the queue label
  - every label under `labels.*`, including `needs_decision` if it is set
  - in a workspace, `<queue>:<repo>` for each repo
- `check-tracker` fails until all of them exist. At run time, a missing label
  raises a `TrackerError` naming the label and the fix. `tracker_step` turns
  that into a warning on the job rather than a crash.
- INSTALL step 3 confirms that colon names such as `factory:needs-info` are
  accepted. If the workspace rejects them, the operator renames the labels
  under `labels` in `config.json`, which already works.

### 4.6 Linear's GitHub integration

With Linear's GitHub integration on, Linear links every PR whose title or
branch contains `ENG-12`, and the factory's PRs always do. Linear's "on PR
merge" automation can then move the issue at the same time `on_merged` does.

`transition_to` does nothing when the issue is already in the target state,
so the two agree when `merged_status` matches what Linear's automation does.
INSTALL tells the operator to either:
- set `merged_status` to the state Linear's automation moves issues to, or
- turn off the team's merge automation.

This is documented only.

### 4.7 Sub-issue mode (`tracker.subtasks`)

This mirrors Jira's mode. Only how Linear does each step differs.

- **Parsing.** `subtasks` is `true` or a dict, with the defaults in §3. It is
  stored on the adapter as `self.subtasks`, which makes `subtasks_on()` true.
  There is no `issue_type`, because Linear has no sub-task type.
- **Filing.** On ACCEPT, `open_subtask()` calls `create_subtask(issue, ...)`.
  The new sub-issue:
  - is created directly in `subtasks.ready_status`; Linear needs no walk
  - carries the queue label, and in a workspace the repo label
  - is then moved to `subtasks.start_status` by `on_started`
- **An issue that is already a sub-issue** (it has a `parent`) is tracked on
  itself, as on Jira. The factory never nests sub-issues.
- **Splits.** In a workspace, the other repos' parts become sibling
  sub-issues under the same parent, through `file_splits()`'s existing
  `create_subtask` path.
- **Closing out.**
  - Rejecting a job moves its sub-issue to `subtasks.closed_status`.
  - A merge, or a files handoff, moves it to `subtasks.merged_status`.
  - A files job is delivered when the sub-issue's state type is `completed`
    or `canceled`.
- **The queue.** The factory's own sub-issues are filtered out of the queue
  by the `ticket` check that already exists in `bin/job`. `create` refuses
  them.
- **Shared workflow.** Sub-issues share the team's workflow, so the
  `subtasks.*` defaults are the top-level states. A team usually needs
  nothing beyond `"subtasks": true`.

### 4.8 Attachments: `attach(key, name, data)`

1. Call `fileUpload(contentType: "application/octet-stream", filename: name,
   size: len(data), metaData: {"issueId": <uuid>})`. Leave `makePublic`
   unset, so the upload stays private.
2. Immediately PUT `data` to `uploadFile.uploadUrl`, with
   `Content-Type: uploadFile.contentType` and every header in
   `uploadFile.headers`.
   - This step sends **no `Authorization` header**: the URL is signed.
   - It allows 60 seconds, because the PUT must start within a minute of
     step 1.
   - Any status other than 2xx raises a `TrackerError` naming the file.
3. Call `attachmentCreate(input: {issueId, url: assetUrl, title: name,
   subtitle: "factory deliverable"})`, so the file appears in the issue's
   attachments.

Each file runs all three steps before the next file starts. If one fails, the
whole `deliver()` fails the way the Jira adapter's attach does.
`deliver()`'s handoff comment, which says the files are "attached", is
unchanged. The size limit is `deliverables.max_bytes` (10 MB by default). If
Linear rejects a file below that, the error message from `fileUpload`
surfaces as-is.

## 5. Rate-limit budget

Requests per action:
- **One `/factory run` sweep:** about 1 + N + R, where N is the number of jobs
  in flight and R the number of reopened candidates. At `concurrency: 3` with
  10 issues queued, that's about 15.
- **One job, from start to finish:** about 40 to 80.
- **Each attached file:** 2 GraphQL calls and 1 PUT.

All of that is well under 2,500 per hour. Queries stay under 10,000
complexity points by fetching at most 100 comments or history entries per
page and selecting only the fields the adapter uses.

## 6. Acceptance criteria

All tests run against `tests/fake_linear.py`, through the real
`factory/bin/job`.

**Fake server.** `tests/fake_linear.py` copies the structure of
`fake_jira.py` (a `ThreadingHTTPServer`):
- It dispatches on `operationName`. An unknown operation gets a GraphQL error.
- It requires `Authorization` to equal the test key with no `Bearer` prefix.
- Its `STATE` holds teams, states (with types), labels, issues (with
  `parent`), comments, history, relations, uploads and attachments.
- `move()` writes history the way Linear does.
- A signed-upload endpoint on the same server checks the required headers
  and the exact size.

**`tests/test_linear.py`**

1. `check-tracker` prints the viewer, the states and the labels. It fails
   with a clear message for each of:
   - an unknown team
   - an unknown state
   - a missing label, listing every label that's missing
   - `ready_path`, `issue_type` or `subtasks.issue_type` set
2. The queue lists a labeled issue in `ready_status` as `new`. It skips
   issues in `completed`, `triage` and `merged_status`.
3. `create eng-1` accepts the lower-case id. The job gets `issue_ref ENG-1`
   and the PR prefix `ENG-1: `.
4. `issue.md` holds the Markdown description verbatim, says "Linear", and
   names the creator. It leaves out comments from untrusted users, and keeps
   a comment from a user whose email is in `trusted_commenters`.
5. NEEDS-INFO posts a comment starting with `### Factory` and adds
   `factory:needs-info`.
6. The adapter never calls `issueLabelCreate`. When the label is missing,
   NEEDS-INFO still posts its comment, warns that the label couldn't be
   added, and the job advances.
7. These comments resume a job waiting on NEEDS-INFO, or don't:

   | Comment | Resumes the job? |
   |---|---|
   | A reply from the creator | yes |
   | A comment from an untrusted user | no |
   | The operator's reply, not starting with "Factory" | yes |

8. ACCEPT moves the issue from `ready_status` to `start_status`. Merging:
   - moves it to `merged_status` and comments with the PR link
   - for an unknown state, warns and notes it on the issue, but the merge
     stands
9. Rejecting a started job moves it back to `ready_status` and removes its
   labels. An issue a person has moved elsewhere stays where they put it.
10. `new-issue` files an issue in the team, labeled `factory`, and prints its
    identifier. A refile is related to the original with type `related`.
11. A files job's handoff, with no sub-issues:
    - uploads each file: `fileUpload`, then a PUT with exactly the returned
      headers and no `Authorization`, then `attachmentCreate`
    - comments that the files are "attached"
    - fails with a clear `TrackerError` if the PUT fails
12. Errors:
    - With no `LINEAR_API_KEY`, the error message names it.
    - An `errors` array returned with HTTP 200 raises an error naming the
      operation.
    - One 429 followed by a success completes normally.
13. `spec_hold` parks the job with its label and comment, and `approve-spec`
    removes the label.

**`tests/test_linear_subtasks.py`**

This mirrors `test_jira_subtasks.py` check for check:

14. `check-tracker` checks the four `subtasks` states. The queue filter takes
    top-level issues and sub-issues, each in their own states.
15. NEEDS-INFO stays on the issue and no sub-issue is filed. On ACCEPT:
    - one sub-issue is filed under the issue, in `Todo`, then moved to
      `In Progress`, labeled `factory`, with the issue's link and intake's
      scope in its description
    - the issue's state and labels are unchanged
16. `job.json`, the PR title, the "Linear:" link and the branch name all use
    the sub-issue's identifier. The queue resumes the job under the issue,
    the sub-issue isn't listed as new work, and `create` refuses the
    sub-issue.
17. On the sub-issue, the issue left alone in every case:
    - **handoff:** label added
    - **merge:** moved to `merged_status`, with a comment, label removed
    - **needs-human:** comment and label
    - **feedback:** read from the sub-issue, trusting the issue's creator
    - **reject:** moved to `closed_status`, with the reason. The issue loses
      only the queue label.
18. A files job attaches to the sub-issue, which moves to `merged_status`.
    Once the sub-issue is completed, the job is `delivered` and the label
    comes off.
19. In a workspace split, the parts are sibling sub-issues under the issue:
    - an independent part is queued in `Todo`
    - a waiting part isn't queued until it is released
    - no relations are created and no states are moved
    - a part that is already a sub-issue is tracked on itself
20. The factory's user-facing text says "sub-issue", never "sub-task".

**Shared suites**

21. `test_queue.py` gets a "Linear, git mode" section that mirrors the Jira
    one, including `--startable` agreeing with the plain queue.
22. `test_reopen.py` gets a Linear section with `reopened_status` set:
    - a reopen after the merge produces a new, linked job
    - a reopen of an issue the factory never worked on produces a refile

    With `reopened_status` unset, an issue moved from Done back to Todo is
    plain `new` work and is not refiled.
23. `run_all.py` lists both new suites, and every suite passes, including the
    Windows encoding checks.

**Docs**

24. INSTALL:
    - Step 0 offers Linear.
    - The config step shows the `tracker` block and `subtasks`.
    - "Linear credentials" covers: creating a personal API key, using a
      dedicated member, `settings.local.json`, the gitignore check, and the
      network hosts.
    - The Labels step lists the labels to create.
    - It notes that reopen detection needs `reopened_status`.
    - It explains the GitHub integration (§4.6).
    - Verify runs `check-tracker`.
    - "Updating an install" says the new keys are opt-in.
25. README, DESIGN ("The tracker is pluggable"), `SKILL.md`, and the intake
    and spec-writer agent descriptions say "GitHub, Jira or Linear". DESIGN
    describes the sub-issue and attachment flows for Linear.

## 7. Decisions (operator, 2026-12-12)

1. Comment ownership: the rule in §4.3 is **accepted**.
2. Sub-issue mode and file attachments: **both in v1** (§4.7, §4.8).
3. Reopen detection: **requires `reopened_status`**; it is off without it
   (§4.4).
4. Label auto-creation: **no**. The operator creates the labels, and
   `check-tracker` checks they exist (§4.5).
5. Auth: a **personal API key** in `LINEAR_API_KEY`. OAuth is deferred.

## 8. Verify before or during build

- Colons in label names (`factory:needs-info`) are accepted by a real Linear
  workspace (§4.5).
- Linear's comment size limit is at or above what the factory posts.
  `deliver()` puts no files inline on Linear, so the largest comment is a
  decision or review summary, which is well under 60,000 characters.
- `IssueFilter`'s `or` combined with `parent: {null: true}` behaves as the
  §4.1 queue filter expects. If it doesn't, run two queries and merge the
  results.
