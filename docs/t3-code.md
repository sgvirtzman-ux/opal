# Running the factory's agents through T3 Code

This page is the reference for a T3 Code run. INSTALL.md has the setup.

## Roles

What each role may write, what it needs from its session, and how each limit on it holds:

- **enforced**: something outside the agent stops it.
- **checked**: Opal looks afterwards and rejects the result.
- **told**: the brief says so, and nothing more.

`n` is the job's number, and `base` is `ports.base` in `config.json`. The table is what `factory/bin/job t3 roles` prints.

| Role | May write | Needs | Limits and how each holds |
| --- | --- | --- | --- |
| `intake` | intake.md | none | no shell: enforced; reads only this checkout: enforced; writes only intake.md: enforced; no MCP, web or skills: enforced; ticket text only after the guard is seen working: enforced |
| `spec-writer` | spec.md | `git` | worktree and HEAD unchanged: checked; writes only spec.md: checked; no delegation: told; no live database: told |
| `builder` | the worktree, build.md and deliverables/ | `git`, `git push`, network, browser session `<job-id>-builder`, port base + 10n + 0 | commits only on the job's branch: checked; protected paths: checked (the gate); the repo's checks: checked (the gate); no pull request: told; no live database: told |
| `reviewer-code` | one review file | `git` | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `reviewer-security` | one review file | `git` | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `reviewer-silent-failures` | one review file | `git` | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `reviewer-db` | one review file | `git` | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `reviewer-ux` | one review file | `git`, `agent-browser`, browser session `<job-id>-ux`, port base + 10n + 1 | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `reviewer-ui` | one review file | `git`, `agent-browser`, browser session `<job-id>-ui`, port base + 10n + 2 | worktree and HEAD unchanged: checked; writes only its review: checked; no delegation: told; no live database: told |
| `approver` | decision.md | `git` | worktree and HEAD unchanged: checked; writes only decision.md: checked; no merge: checked (only job merge merges); no delegation: told; no live database: told |

## Intake and its guard

Intake reads tickets that anyone may have written, so it must not have a shell,
MCP tools or files outside the project, whatever a ticket tells it to do. T3 has
no list of allowed tools per task. The project's Claude settings therefore run
`factory/bin/t3-guard` before every tool call. It lets every session through
except a T3 intake. That one may read files in the project and write its own
output file. Every other tool is refused, ones the guard has never heard of
included.

Someone has to add the hook by hand, to `.claude/settings.json` in the project's
root. In a local install, where the factory isn't committed, don't commit the hook
either: if Git tracks that file, use `.claude/settings.local.json`. If the file has a `hooks` section already, add the entry to it:

```json
{
  "hooks": {
    "PreToolUse": [
      {
        "matcher": "*",
        "hooks": [
          {
            "type": "command",
            "command": "\"$CLAUDE_PROJECT_DIR\"/factory/bin/t3-guard"
          }
        ]
      }
    ]
  }
}
```

Opal doesn't take the hook's word, or the child's:

1. `job t3 dispatch` starts intake with three harmless calls to make and nothing
   about the job: a shell command, a file and an MCP tool. All must be refused.
2. `job t3 update` reads the guard's own log of that session. Without all three
   refusals the attempt is `blocked`, and the ticket is never shown.
3. `job t3 release` sends the brief, which names the ticket. Until then the
   guard refuses to open any file.
4. The finished `intake.md` counts only if the guard saw it being written.

A provider whose sessions don't run Claude Code's project hooks fails step 2.
Give intake a target that does.

## The builder

The builder commits and pushes to the job's branch. Its first act is
`git push --dry-run`, so a session that can't push stops before it has done any
work.

- **Next rounds** go to the thread that built the job, when it stopped by itself, on
  the same target, and this coordinator started it. Otherwise a new builder starts,
  with the spec, the commit, the build notes, and what the gate, the reviews or the
  operator said.
- **A refused commit or push** leaves the work in the job's worktree and the attempt
  `blocked`. The next builder is told which commits are there and which aren't on
  origin. When origin has commits the worktree doesn't, nothing starts until a person
  has looked.
- **Codex** closes the network and git's own folder in `auto`. Its builder asks for
  approval for each command that needs them.
