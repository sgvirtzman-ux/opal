"""What job.json keeps so a finished job can be replayed and graded later, GitHub mode
with a fake `gh`: the commits a job started from, and the config and prompt each
agent was spawned with. None of it may ever block a move."""
import hashlib, json, os, shutil, sys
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

# ================= what each agent ran with: job spawned, provenance ==================
print("--- job spawned")
sha = lambda path: hashlib.sha256((f.repo / path).read_bytes()).hexdigest()
FIELDS = {"agent", "model", "effort", "agent_sha256", "config_sha256", "skill_sha256", "factory_commit", "factory_dirty"}
cfg_path = f.repo / "factory/config.json"
cfg = json.loads(cfg_path.read_text())
cfg["agent_models"] = {"spec-writer": "opus", "builder": {"model": "sonnet", "effort": "high"}, "approver": {"effort": "low"}}
cfg["review_routing"]["medium"] = {"code": {"model": "opus", "effort": "max"}, "silent-failures": "sonnet"}
cfg_path.write_text(json.dumps(cfg, indent=2))
f.git("commit", "-qam", "config")
j = create("7")


def spawn(agent):
    r = f.job("spawned", j, agent)
    return r.stdout + r.stderr


said = [spawn("intake")]
accept(j)
p = f.dir(j) / "intake.md"
p.write_text(p.read_text().replace("RISK: low", "RISK: medium"))
f.bin("route", j)
f.job("advance", j, "spec")
said.append(spawn("spec-writer"))
(f.dir(j) / "spec.md").write_text("# Spawns\n")
f.job("advance", j, "build")
said.append(spawn("builder"))
f.commit_and_push(j, "f7.txt", "7\n")
(f.dir(j) / "build.md").write_text("STATUS: READY\n\n## Summary\n- adds f7.txt\n")
f.job("advance", j, "gate"); f.bin("gate", j); f.job("advance", j, "review")
said += [spawn("reviewer-code"), spawn("reviewer-silent-failures")]
f.pass_reviews(j)
f.job("advance", j, "approve")
said.append(spawn("approver"))
approver = f.repo / ".claude/agents/approver.md"
approver.write_text(approver.read_text() + "\nOne more rule.\n")
said.append(spawn("approver"))
got, evs = f.state(j)["provenance"], [e for e in events(j) if e["event"] == "spawn"]
check("one provenance record and one spawn event per call, each with every field, and nothing printed",
      len(got) == len(evs) == 7 and all(set(x) == FIELDS | {"round", "t"} for x in got)
      and all({k: e[k] for k in FIELDS | {"round"}} == {k: x[k] for k in FIELDS | {"round"}} for e, x in zip(evs, got))
      and not any(said), (got, evs, said))
check("agent, round, model and effort: agent_models for the four pipeline agents, the routing for reviewers, null when unset",
      [(x["agent"], x["round"], x["model"], x["effort"]) for x in got]
      == [("intake", 0, None, None), ("spec-writer", 0, "opus", None), ("builder", 1, "sonnet", "high"),
          ("reviewer-code", 1, "opus", "max"), ("reviewer-silent-failures", 1, "sonnet", None),
          ("approver", 1, None, "low"), ("approver", 1, None, "low")], got)
check("each spawn line has the stage it happened in",
      [e["stage"] for e in evs] == ["intake", "spec", "build", "review", "review", "approve", "approve"], evs)
check("the hashes are the files' and factory_commit the checkout's HEAD, clean",
      got[0]["agent_sha256"] == sha(".claude/agents/intake.md") and got[0]["config_sha256"] == sha("factory/config.json")
      and got[0]["skill_sha256"] == sha(".claude/skills/factory/SKILL.md") and got[0]["factory_commit"] == rev("HEAD")
      and [x["factory_dirty"] for x in got] == [False] * 6 + [True], got)
check("editing approver.md between two spawns changes only agent_sha256 and factory_dirty",
      got[6]["agent_sha256"] == sha(".claude/agents/approver.md") != got[5]["agent_sha256"]
      and {k for k in FIELDS if got[5][k] != got[6][k]} == {"agent_sha256", "factory_dirty"}, got[5:])
f.git("checkout", "-q", "--", ".claude")

before = (f.dir(j) / "job.json").read_bytes(), (f.dir(j) / "events.jsonl").read_bytes()
bad = [f.job("spawned", *a, ok=False) for a in (("999-no-such-job", "intake"), (j, "nobody"), (j, "reviewer-db"), (j, "code"))]
check("an unknown job, an unknown agent and a reviewer the job wasn't routed to: refused with a message, nothing recorded",
      all(r.returncode != 0 and r.stderr.startswith("job: ") for r in bad)
      and before == ((f.dir(j) / "job.json").read_bytes(), (f.dir(j) / "events.jsonl").read_bytes()), [r.stderr for r in bad])
skill = f.repo / ".claude/skills/factory/SKILL.md"
skill.rename(skill.with_suffix(".away"))
r = with_git_failing("rev-parse HEAD", "spawned", j, "approver")
skill.with_suffix(".away").rename(skill)
x = f.state(j)["provenance"][-1]
check("a file or a commit that can't be read: a warning, null, and the rest is recorded",
      r.returncode == 0 and r.stderr.count("eval data: ") == 2 and x["skill_sha256"] is x["factory_commit"] is x["factory_dirty"] is None
      and x["config_sha256"] == got[0]["config_sha256"], (r.stderr, x))

check.finish()
