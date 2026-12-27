"""What job.json keeps so a finished job can be replayed and graded later, GitHub mode
with a fake `gh`: the commits a job started from. None of it may ever block a move."""
import json, os, shutil, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()
work = workdir("eval-data-gh")
state, log, bindir = work / "gh_state.json", work / "gh_log.jsonl", work / "bin"
state.write_text(json.dumps({"issues": {str(n): {"title": f"Eval job {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                                 "state": "OPEN", "comments": []} for n in range(1, 20)}}))
log.write_text("")
# A `git` that fails when its arguments contain what $GIT_FAILS says, and is the real one otherwise.
bindir.mkdir()
(bindir / "git").write_text('#!/bin/sh\nif [ -n "$GIT_FAILS" ]; then case "$*" in *"$GIT_FAILS"*) '
                            f'echo "fatal: planted failure" >&2; exit 128;; esac; fi\nexec {shutil.which("git")} "$@"\n')
(bindir / "git").chmod(0o755)


def patch(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 50


f = Factory("eval-data", patch, {"PATH": f"{bindir}{os.pathsep}{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                 "FAKE_GH_STATE": str(state), "FAKE_GH_LOG": str(log)})


def events(jid):
    return [json.loads(l) for l in (f.dir(jid) / "events.jsonl").read_text().splitlines()]


def with_git_failing(what, *args):
    f.env["GIT_FAILS"] = what
    try:
        return f.job(*args, ok=False)
    finally:
        del f.env["GIT_FAILS"]


def create(issue):
    return f.job("create", issue).stdout.strip()


def accept(jid):
    (f.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- ok\n\n## Scope\nDo it.\n")
    f.bin("route", jid)


def rev(ref, cwd=None):
    return f.git("rev-parse", ref, cwd=cwd).strip()


# ================= where the job started: intake_sha, intake_dirty, base_sha ==================
print("--- the commits a job starts from")
(f.repo / "untracked.txt").write_text("x\n")
a = create("1")
s = f.state(a)
check("create: intake_sha is the checkout's HEAD; an untracked file and factory/jobs/ don't make it dirty",
      s["intake_sha"] == rev("HEAD") and s["intake_dirty"] is False, s)
check("the created event carries intake_sha", events(a)[0]["event"] == "created"
      and events(a)[0]["intake_sha"] == s["intake_sha"], events(a))
(f.repo / "README.md").write_text("edited\n")
b = create("2")
f.git("add", "README.md")
c = create("3")
f.git("reset", "-q", "--hard")
check("create: a tracked change, unstaged or staged, makes intake_dirty true",
      f.state(b)["intake_dirty"] is True and f.state(c)["intake_dirty"] is True, (f.state(b), f.state(c)))

f.team_commit_on_main("later.txt")  # origin/main moves on; the checkout stays behind
accept(a)
f.job("advance", a, "spec")
s = f.state(a)
check("intake → spec: base_sha is the branch's first commit and where origin/main was, not the checkout's HEAD",
      s["base_sha"] == rev(s["branch"]) == rev("origin/main") == rev("main", f.team) != rev("HEAD"), s)
move = events(a)[-1]
check("the intake → spec event carries base_sha", (move["event"], move["to"]) == ("stage", "spec")
      and move["base_sha"] == s["base_sha"], move)

print("--- a retry of intake → spec")
accept(b)
start = rev("main", f.team)
S = json.loads(state.read_text())
S["kill_on_comment"] = [2, 3]
state.write_text(json.dumps(S))
r = f.job("advance", b, "spec", ok=False)
f.team_commit_on_main("later2.txt")
f.job("advance", b, "spec")
check("a retry that reuses the worktree: base_sha is where the branch started, though origin/main has moved since",
      r.returncode != 0 and f.state(b)["base_sha"] == start == rev(f.state(b)["branch"]) != rev("origin/main"), f.state(b))
accept(c)
start = rev("main", f.team)
r = f.job("advance", c, "spec", ok=False)
f.git("worktree", "remove", "--force", f.state(c)["worktree"])
f.team_commit_on_main("later3.txt")
f.job("advance", c, "spec")
check("a retry that reuses the branch alone: the same, and the event has it",
      r.returncode != 0 and f.state(c)["base_sha"] == start == events(c)[-1]["base_sha"] != rev("origin/main"), f.state(c))

print("--- git failing")
r = with_git_failing("rev-parse HEAD", "create", "4")
d = r.stdout.strip()
check("create: when git can't give the commit, a warning, null and the job is made",
      r.returncode == 0 and f"job: warning: {d}: eval data: " in r.stderr and "planted failure" in r.stderr
      and f.state(d)["intake_sha"] is None and f.state(d)["intake_dirty"] is False, (r.stderr, f.state(d)))
r = with_git_failing("status --porcelain", "create", "5")
e = r.stdout.strip()
check("create: when git can't give the status, a warning and intake_dirty null",
      r.returncode == 0 and "planted failure" in r.stderr and f.state(e)["intake_dirty"] is None
      and f.state(e)["intake_sha"] == rev("HEAD"), (r.stderr, f.state(e)))
accept(d)
r = with_git_failing("merge-base", "advance", d, "spec")
check("intake → spec: when git can't give the base, a warning, null and the job moves",
      r.returncode == 0 and f"job: warning: {d}: eval data: " in r.stderr and f.state(d)["stage"] == "spec"
      and f.state(d)["base_sha"] is None, (r.stderr, f.state(d)))

print("--- a reopened ticket")
g = f.to_handoff_ready("6", "Reopened", "f6.txt")
f.job("merge", g)
S = json.loads(state.read_text())
S["issues"]["6"].update(state="OPEN", labels=["factory"], stateReason="REOPENED",
                        events=[{"event": "reopened", "created_at": "2099-01-01T00:00:00Z", "actor": {"login": "alice"}}])
state.write_text(json.dumps(S))
f.git("pull", "-q", "origin", "main")
h = create("6")
s, old = f.state(h), f.state(g)
check("a reopened ticket's job records its own commits, not the old job's",
      s["reopen_of"] == g and s["intake_sha"] == rev("HEAD") != old["intake_sha"] and "base_sha" not in s, (s, old))

check.finish()
