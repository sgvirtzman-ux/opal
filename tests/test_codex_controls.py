"""Codex hook, direct command policy and handoff boundaries. Never run a live helper."""
import ast
import json
import os
import re
import shlex
import subprocess

from pipeline import Factory
from support import Checks, FAKE_BIN, REPO, minimal_path, workdir

check = Checks()


def command_decisions():
    """Inspect the literal prefixes even on CI machines without a Codex installation."""
    rules = (REPO / ".codex/rules/factory.rules").read_text(encoding="utf-8")
    names = {}
    for node in ast.parse(rules).body:
        if isinstance(node, ast.Assign):
            names[node.targets[0].id] = ast.literal_eval(node.value)
            continue
        call = node.value
        assert call.func.id == "prefix_rule"
        fields = {k.arg: k.value for k in call.keywords}
        prefix = [names[e.id] if isinstance(e, ast.Name) else ast.literal_eval(e)
                  for e in fields["pattern"].elts]
        yield prefix, ast.literal_eval(fields["decision"])


def decisions(*argv):
    return {decision for prefix, decision in command_decisions()
            if len(argv) >= len(prefix) and all(a in p if isinstance(p, list) else a == p
                                                for a, p in zip(argv, prefix))}


for shell, flags in [("powershell", ["-NoProfile", "-ExecutionPolicy", "Bypass", "-File"]),
                     ("pwsh", ["-NoProfile", "-File"])]:
    check(f"{shell} live helper requires approval", decisions(shell, *flags, "tools/safe-sqlcmd/safe-sqlcmd.ps1",
                                                           "-Environment", "prod") == {"prompt"})
for cmd in ("git push --force origin x", "git push origin main", "gh pr merge 42"):
    check(cmd + " is denied as a direct action", decisions(*cmd.split()) == {"forbidden"})
check("job branch pushes get no blanket approval or prohibition", not decisions("git", "push", "origin", "factory/001-x"))


class Codex(Factory):
    def job(self, *args, **kw):
        return super().job(*args, "--runtime", "codex", **kw)

    def bin(self, name, *args, **kw):
        return super().bin(name, *args, "--runtime", "codex", **kw)


def project(host):
    folder = workdir("codex-controls")
    state, log = folder / "issues.json", folder / "calls"
    state.write_text(json.dumps({"issues": {str(n): {
        "title": f"Example {n}", "author": "qa", "labels": ["factory"], "body": "Test",
        "state": "OPEN", "comments": []} for n in range(1, 5)}}))
    log.touch()
    env = {"PATH": f"{FAKE_BIN}{os.pathsep}{minimal_path()}", "FAKE_GH_STATE": str(state),
           "FAKE_GH_LOG": str(log), "CODEX_THREAD_ID": "controls", "CODEX_HOME": str(folder / "codex")}
    return Codex("controls", lambda cfg: cfg.update(codehost=host), env), log


def build(f, number):
    jid = f.job("create", number).stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Scope\nAdd x.\n")
    f.bin("route", jid)
    f.job("advance", jid, "spec")
    (d / "spec.md").write_text("# Add x\n")
    f.job("advance", jid, "build")
    return jid


f, log = project({"type": "github"})
jid = build(f, "1")
config, = json.loads((f.repo / ".codex/hooks.json").read_text())["hooks"]["SubagentStop"]
handler, = config["hooks"]
check("only builder matched, with Windows command", re.search(config["matcher"], "builder")
      and not re.search(config["matcher"], "other-builder") and handler["type"] == "command"
      and handler["commandWindows"] == "python factory/bin/gate --codex-hook")


def hook(raw=None, **patch):
    event = {"hook_event_name": "SubagentStop", "agent_type": "builder", "stop_hook_active": False,
             "agent_transcript_path": "never-read", "transcript_path": None,
             "last_assistant_message": f"STATUS: READY | Job: {jid}"}
    event.update(patch)
    return subprocess.run(shlex.split(handler["command"]), cwd=f.repo, env=f.env, input=raw or json.dumps(event),
                          capture_output=True, text=True, encoding="utf-8")


r = hook()
check("valid event succeeds without reading a transcript", r.returncode == 0 and not r.stdout, r.stderr)
for name, patch in [("malformed", {"raw": "{"}), ("array", {"raw": "[]"}),
                    ("missing id", {"last_assistant_message": "STATUS: READY"}),
                    ("path traversal", {"last_assistant_message": "STATUS: READY | Job: 001-../../elsewhere"}),
                    ("non-boolean", {"stop_hook_active": "false"})]:
    r = hook(**patch)
    check(name + " prompts for correction without a traceback", r.returncode == 2 and r.stderr.startswith("gate:")
          and "Traceback" not in r.stderr, r.stderr)
script = f.repo / "factory/checks.sh"
good = script.read_text()
script.write_text("echo 'test failed here'\nexit 1\n")
r = hook()
check("failed checks block the builder with a reason", r.returncode == 2 and "test failed here" in r.stderr)
check("one continuation only, BLOCKED may stop", hook(stop_hook_active=True).returncode == 0
      and hook(last_assistant_message=f"STATUS: BLOCKED | Job: {jid}").returncode == 0)
check("hooks never write gate evidence", not (f.dir(jid) / "round-1/checks.md").exists())
r = f.job("advance", jid, "review", ok=False)
check("no jumping to review", r.returncode and "legal transition" in r.stderr and f.state(jid)["stage"] == "build")
f.commit_and_push(jid, "factory/checks.sh", "#!/bin/sh\nexit 0\n")
(f.dir(jid) / "build.md").write_text("STATUS: READY\n\n## Summary\n- test\n")
f.job("advance", jid, "gate")
r = f.bin("gate", jid, ok=False)
check("authoritative gate catches a failed check and protected change even without a hook",
      r.returncode == 1 and "protected paths changed: M factory/checks.sh" in r.stdout
      and "test failed here" in (f.dir(jid) / "round-1/checks.md").read_text())
check("gate failure prevents review", "gate didn't pass" in f.job("advance", jid, "review", ok=False).stderr)
script.write_text(good)
protected_job = build(f, "4")
protected_dir = f.dir(protected_job)
worktree = f.state(protected_job)["worktree"]
added = ".codex/rules/review notes.rules"
renamed = ".codex/rules/renamed.rules"
f.commit_and_push(protected_job, added, "# Empty policy fixture.\n")
f.git("mv", "LICENSE", renamed, cwd=worktree)
f.git("commit", "-qm", "Move a file into the protected rules directory", cwd=worktree)
f.git("push", "-q", "origin", f.state(protected_job)["branch"], cwd=worktree)
f.git("config", "diff.renames", "true", cwd=worktree)
r = hook(last_assistant_message=f"STATUS: READY | Job: {protected_job}")
check("Codex stop hook refuses a new policy file and a rename into protected rules",
      r.returncode == 2 and all(f"A {p}" in r.stderr for p in (added, renamed)), r.stderr)
r = f.bin("gate", protected_job, "--try", ok=False)
check("self-check refuses the policy changes even though checks pass and writes no verdict",
      r.returncode == 1 and "checks exit 0" in r.stdout and all(f"A {p}" in r.stdout for p in (added, renamed))
      and not (protected_dir / "round-1/checks.md").exists(), r.stdout)
(protected_dir / "build.md").write_text("STATUS: READY\n")
f.job("advance", protected_job, "gate")
r = f.bin("gate", protected_job, ok=False)
check("authoritative gate records the protected additions and prevents review",
      r.returncode == 1 and all(f"A {p}" in r.stdout for p in (added, renamed))
      and "gate didn't pass" in f.job("advance", protected_job, "review", ok=False).stderr, r.stdout)
f.job("advance", protected_job, "build")
r = f.bin("gate", protected_job, "--merge", ok=False)
check("merge gate applies the same protection",
      r.returncode == 1 and all(f"A {p}" in r.stdout for p in (added, renamed))
      and (protected_dir / "round-2/merge-checks.md").is_file(), r.stdout)

for issue, kind in (("2", "files"), ("3", "both")):
    key = f.to_files_approved(issue, "Publish report", {"report.csv": "id\n1\n"}, kind,
                              "include.txt" if kind == "both" else None)
    f.job("merge", key)
    check(kind + " ends at handoff", f.state(key)["stage"] == "handoff")
check("no GitHub merge of file deliveries", not any(json.loads(row)[:2] == ["pr", "merge"]
                                                   for row in log.read_text().splitlines()))

for name, host in [("plain git", {"type": "git"}), ("Azure DevOps", {
        "type": "git", "pr_url": "https://dev.azure.com/example/project/_git/web/pullrequestcreate?sourceRef={branch}&targetRef={base}"})]:
    f, log = project(host)
    jid = f.to_handoff_ready("1", "Add x", "x.txt")
    f.job("merge", jid)
    s = f.state(jid)
    calls = [json.loads(row) for row in log.read_text().splitlines()]
    check(name + " hands off the pushed branch without a PR API call", s["stage"] == "handoff" and not s["pr"]
          and f.origin_head(s["branch"]) == s["pushed_head"] and not any(c[0] == "pr" for c in calls)
          and ("pr_url" not in host or "dev.azure.com" in str(calls)))
    r = f.job("advance", jid, "merged", ok=False)
    check(name + " refuses to clean up a branch before its actual merge", r.returncode != 0
          and "isn't on origin/main" in r.stderr and f.remote_has(s["branch"]))

check.finish()
