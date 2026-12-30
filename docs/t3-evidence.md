# T3 Code evidence

What was seen when Opal's steps ran through T3 Code, and what was not. Every run
used a disposable private repository. Thread and session ids are shown as short
hashes, or left out.

Environment: T3 Code server 0.1.18 on Windows 10, Claude Code 2.1.358, Python
3.14.2, coordinators in runtime mode `auto`. Date: 30 December 2026.

## Reproduce it

```bash
python tests/t3/make_fixture.py <new folder> --remote <an empty disposable repo>
python tests/t3/seed_job.py <that folder> buggy --tag alpha     # a gated job whose review should say CHANGES
python tests/t3/probe_env.py <worktree> <job folder> --write    # identities as hashes, and what can be written
python tests/t3/beat.py <file> 12                                # does a background process outlive its turn?
```

Start a T3 thread whose own folder is the fixture. Then have it call
`orchestrator_capabilities` and `delegate_task`, and end its turn.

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
The lease therefore uses `T3CODE_THREAD_ID`. Whether it survives a restart of the
T3 server has not been tested.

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
| A background process after the turn ends | Kept running, for a Claude and a Codex coordinator |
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

## Not tested yet

- A builder on Codex: commit, fetch and push need escalation there.
- Claude Code's builder Stop hook in a T3 child.
- The intake guard as a live hook.
- A restart of the T3 server, and a coordinator taking over from another in T3.
