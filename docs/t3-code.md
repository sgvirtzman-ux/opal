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
