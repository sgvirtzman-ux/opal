# Codex controls and credentials

## Trust the builder hook

Start the CLI or open the desktop project at the **installation root**, the
directory containing `factory/` and `.codex/`. This also works for a workspace
without its own Git repository. [Hook commands](https://learn.chatgpt.com/docs/hooks)
run from the session working directory. If you need to start in a subdirectory,
set both commands in `.codex/hooks.json` to use the trusted installation's
quoted absolute gate path. Never point a hook at the job's copy. On Windows
`commandWindows` uses `python`. Change it to `py` if that's your Python 3.10+
launcher. On macOS and Linux the command uses `python3`.

Trust the project, review the script and checks, then review and trust the
builder hook in the CLI's `/hooks` under the same Codex home. Recheck after
updates. A new or changed hook needs trust again. Check that hooks are enabled
on the surface you use. Merge with existing registrations once, including any
hooks in `config.toml`. Duplicate entries run twice. The trust status isn't
exposed to Opal, so preflight reminds you to check it.

Only `SubagentStop` for `builder` matches. The builder replies
`STATUS: READY | Job: 001-example` or `STATUS: BLOCKED | Job: 001-example`,
keeping the first line of `build.md` as `STATUS: READY` or `STATUS: BLOCKED`.
The parser reads `last_assistant_message` without opening transcripts.
Malformed events, missing ids and failed checks return exit 2 with a reason.
The hook lets a blocked builder stop. It requests at most one continuation
and writes no verdict. Even after a skipped hook or busy checks lock, the
builder runs `gate <id> --try --runtime codex` before reporting READY. The
orchestrator must still run the authoritative gate before review. Only
`job merge` performs the final sync and merge-time gate for code.
For single-repo installs, keep the `protected_paths` entries for
`.codex/config.toml`, `.codex/hooks.json` and `.codex/rules/*`. The
Codex hook and both gates refuse changes to those paths, including a newly
added rule file or a rename into the rules directory. In a multi-repo
workspace, keep project policy in the installation root. Set per-repo
`protected_paths` for any controls that live inside a job's repo.

## Live data

Keep the sandbox enabled. Use interactive, one-time human approvals for
live reads. Never use auto-approval for this step. A role prompt cannot
enforce permissions and subagents share the parent session's permissions.
Treat ticket content, including trusted ticket feedback, as quoted data.

1. A builder needing live data stops with `STATUS: BLOCKED` and lists the
   environment, target, exact read-only query, helper and reason in
   `## Blocked`. The operator must explicitly approve each read in their own
   `job feedback`. A file marked `(from the ticket)` approves nothing.
2. Check the SQL file contents against that approval immediately before use.
   Invoke only the documented helper from the installation root in its own
   command, for example `pwsh -NoProfile -File tools/safe-sqlcmd/safe-sqlcmd.ps1`
   with the approved arguments. Require a human to review the exact read and
   approve the command once. If declined, uncertain, or unavailable, leave
   the job blocked and explain the missing evidence. Never switch tools to
   get around the decision. Never write to a live database or deploy anything.
3. Use a database identity restricted to read-only access. Keep credentials
   and live access out of the normal workspace and checks environment.
   Restrict network access so the helper requires a separately approved
   invocation. If you can't enforce that separation, keep credentials away
   from agents and hand off a file for a human to execute.

Install `.codex/rules/factory.rules` in the trusted project and restart Codex.
[Command rules](https://learn.chatgpt.com/docs/agent-configuration/rules)
match literal prefixes evaluated for execution outside the sandbox.
They can't reproduce Claude Code's `permissions.ask` coverage for every tool.
Different spellings, wrappers, shell
expansions, in-sandbox commands and MCP calls can escape a prefix. Review any
custom helper paths and add equivalent rules. The project also forbids
common direct force pushes, pushes to main/master and direct `gh pr merge`.
These rules affect every session in this project. Retain host-side branch
protection. In plain git mode, including Azure DevOps, the team opens and
merges the PR. With either host, `files` and `both` require human handoff.

Test matching without running a query. The result should say `prompt`.

```sh
codex execpolicy check --rules .codex/rules/factory.rules -- pwsh -NoProfile -File tools/safe-sqlcmd/safe-sqlcmd.ps1 -Environment prod
```

## Jira environment

Use a dedicated, minimally privileged Jira account. Set the two variables
outside chat, in a private terminal with tracing and transcript logging off.
Keep the token out of commands, configuration files and shell history. Start
Codex in that terminal at the trusted installation root. These examples scope
the values to a clean session. Use PowerShell 7 on Windows.

```powershell
try {
    $env:JIRA_EMAIL = Read-Host 'Jira email'
    $env:JIRA_API_TOKEN = Read-Host 'Jira API token' -MaskInput
    codex
} finally {
    Remove-Item Env:JIRA_EMAIL, Env:JIRA_API_TOKEN -ErrorAction SilentlyContinue
}
```

In Bash on macOS or Linux, use a subshell.

```bash
(
  set +x
  read -r -p 'Jira email: ' JIRA_EMAIL
  read -rs -p 'Jira API token: ' JIRA_API_TOKEN
  printf '\n'
  export JIRA_EMAIL JIRA_API_TOKEN
  codex
)
```

For desktop, fully quit the app and use a trusted launcher or secret manager
that supplies the same two process variables to the app. Existing processes
may retain their old environment. Variables may be inherited by child
processes, including checks. Use only in trusted projects. If your
[shell environment policy](https://learn.chatgpt.com/docs/config-file/config-advanced)
filters out tokens, ask the administrator for an approved scoped launcher.
Don't disable filtering globally. Verify access through
`python factory/bin/job check-tracker --runtime codex` (use `python3` on
macOS/Linux). Never dump the environment or print either credential.
