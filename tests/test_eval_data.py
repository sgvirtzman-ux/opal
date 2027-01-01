"""What job.json keeps so a finished job can be replayed and graded later, GitHub mode
with a fake `gh`: the commits a job started from, the config and prompt each agent
was spawned with, the diffs its rounds judged and that landed (git mode too),
its agents' transcripts, and each round's build.md and approver's decision.
None of it may ever block a move."""
import gzip, hashlib, json, os, re, shutil, sys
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


ENV = {"PATH": f"{bindir}{os.pathsep}{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
       "FAKE_GH_STATE": str(state), "FAKE_GH_LOG": str(log)}
f = Factory("eval-data", patch, ENV)


def events(jid):
    return [json.loads(l) for l in (f.dir(jid) / "events.jsonl").read_text().splitlines()]


def with_git_failing(what, *args):
    """`job <args>`, or `gate <job>` when the first of args is None, with a git command failing."""
    f.env["GIT_FAILS"] = what
    try:
        return f.job(*args, ok=False) if args[0] else f.bin("gate", *args[1:], ok=False)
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
FIELDS = {"agent", "model", "effort", "agent_sha256", "config_sha256", "models_sha256", "skill_sha256", "factory_commit", "factory_dirty"}
INTAKE = {"intake_sha", "intake_dirty"}  # on an intake spawn only
cfg_path = f.repo / "factory/cc-config.json"
cfg = json.loads(cfg_path.read_text())
cc = lambda model, effort: {"providerInstanceId": "claudeCode", "model": model, "options": {"effort": effort}}
cfg["model_targets"].update({"sonnet-high": cc("sonnet", "high"), "opus-max": cc("opus", "max"), "haiku-low": cc("haiku", "low")})
cfg["agent_models"] = {"spec-writer": "opus", "builder": "sonnet-high", "approver": "haiku-low"}
cfg["review_routing"]["medium"] = {"code": "opus-max", "silent-failures": "sonnet"}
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
fields = [FIELDS | {"round"} | (INTAKE if x["agent"] == "intake" else set()) for x in got]
check("one provenance record and one spawn event per call, each with every field, and nothing printed; "
      "intake_sha and intake_dirty are intake's alone",
      len(got) == len(evs) == 7 and all(set(x) == want | {"t"} for x, want in zip(got, fields))
      and all(set(e) == want | {"v", "t", "job", "event", "stage", "cost_usd"} for e, want in zip(evs, fields))
      and all({k: e[k] for k in want} == {k: x[k] for k in want} for e, x, want in zip(evs, got, fields))
      and not any(said), (got, evs, said))
check("agent, round, model and effort: agent_models for the four pipeline agents, the routing for reviewers, null when unset",
      [(x["agent"], x["round"], x["model"], x["effort"]) for x in got]
      == [("intake", 0, None, None), ("spec-writer", 0, "opus", None), ("builder", 1, "sonnet", "high"),
          ("reviewer-code", 1, "opus", "max"), ("reviewer-silent-failures", 1, "sonnet", None),
          ("approver", 1, "haiku", "low"), ("approver", 1, "haiku", "low")], got)
check("each spawn line has the stage it happened in",
      [e["stage"] for e in evs] == ["intake", "spec", "build", "review", "review", "approve", "approve"], evs)
check("the hashes are the files' and factory_commit the checkout's HEAD, clean",
      got[0]["agent_sha256"] == sha(".claude/agents/intake.md") and got[0]["config_sha256"] == sha("factory/config.json")
      and got[0]["models_sha256"] == sha("factory/cc-config.json")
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

print("--- the commit each intake attempt read")


def edit_issue(n, change):
    S = json.loads(state.read_text())
    change(S["issues"][n])
    state.write_text(json.dumps(S))


def commit():
    f.git("commit", "-q", "--allow-empty", "-m", "the checkout moves on")
    return rev("HEAD")


def reads(jid):
    """(intake_sha, intake_dirty) of each intake spawn, or None when its provenance records and events differ."""
    recs, evs = ([(x["intake_sha"], x["intake_dirty"]) for x in xs if x["agent"] == "intake"]
                 for xs in (f.state(jid)["provenance"], [e for e in events(jid) if e["event"] == "spawn"]))
    return recs if recs == evs else None


def intake_again(name, issue, leave=lambda jid: None, back=lambda jid: None):
    """Two intake spawns with a commit in the checkout between them, made after leave(job) and before back(job)."""
    first, jid = rev("HEAD"), create(issue)
    f.job("spawned", jid, "intake")
    was, lines = f.state(jid), events(jid)
    leave(jid)
    second = commit()
    back(jid)
    f.job("spawned", jid, "intake")
    s, evs = f.state(jid), events(jid)
    check(f"{name}: the second intake spawn has the new commit; the first one's record and event and the top level keep theirs",
          s["stage"] == "intake" and first != second and reads(jid) == [(first, False), (second, False)]
          and s["provenance"][:1] == was["provenance"] and evs[:len(lines)] == lines
          and (s["intake_sha"], s["intake_dirty"]) == (first, False), (first, second, s, evs))
    check(f"{name}: no other event has the fields but `created`, with its intake_sha",
          [(e["event"], INTAKE & set(e)) for e in evs if INTAKE & set(e)]
          == [("created", {"intake_sha"}), ("spawn", INTAKE), ("spawn", INTAKE)], evs)
    return jid


def ask(jid):
    (f.dir(jid) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- unclear\n\n## Questions\n1. Which?\n")
    f.job("advance", jid, "needs-info")
    assert f.state(jid)["stage"] == "needs-info", f.state(jid)


def answer(jid):
    edit_issue("12", lambda i: i["comments"].append({"author": {"login": "alice"}, "body": "The first.",
                                                     "createdAt": "2099-01-01T00:00:00Z"}))
    f.job("advance", jid, "intake")


def park(jid):
    edit_issue("13", lambda i: i.update(labels=[]))
    f.job("advance", jid, "needs-info")
    assert f.state(jid)["stage"] == "parked", f.state(jid)


def unpark(jid):
    edit_issue("13", lambda i: i.update(labels=["factory"]))
    f.job("advance", jid, "intake")


intake_again("after NEEDS-INFO", "12", ask, answer)
intake_again("after a park", "13", park, unpark)
n = intake_again("respawned in intake", "14")

(f.repo / "untracked.txt").write_text("still here\n")
f.job("spawned", n, "intake")
clean = reads(n)[-1]
(f.repo / "README.md").write_text("edited\n")
f.job("spawned", n, "intake")
s = f.state(n)
check("an intake spawn's intake_dirty: false with only an untracked file, true with a tracked change; the top level stays false",
      clean == (rev("HEAD"), False) and reads(n)[-1] == (rev("HEAD"), True) and s["intake_dirty"] is False, s)
dirty_job = create("15")
f.git("checkout", "-q", "--", "README.md")
f.job("spawned", dirty_job, "intake")
check("...and a job created with a tracked change keeps its top-level true when intake is spawned on a clean checkout",
      reads(dirty_job) == [(rev("HEAD"), False)] and f.state(dirty_job)["intake_dirty"] is True, f.state(dirty_job))
for what, want in (("rev-parse HEAD", (None, False)), ("status --porcelain", (rev("HEAD"), None))):
    count = len(reads(n))
    r = with_git_failing(what, "spawned", n, "intake")
    check(f"an intake spawn with `git {what}` failing: a warning, null for that value alone, and the spawn is recorded",
          r.returncode == 0 and f"job: warning: {n}: eval data: " in r.stderr and "planted failure" in r.stderr
          and len(reads(n)) == count + 1 and reads(n)[-1] == want, (r.stderr, f.state(n)["provenance"][-1]))

# ================= the diffs: diff.patch, merge-diff.patch, reference.patch ==================
print("--- the diff each round was judged on")


def applied(patch, base, name):
    """The tree `git apply` makes of the patch on a clean checkout of base."""
    wt = f.work / name
    f.git("worktree", "add", "-q", "--detach", str(wt), base)
    f.git("apply", "--check", "--whitespace=nowarn", str(patch), cwd=wt)
    f.git("apply", "--index", "--whitespace=nowarn", str(patch), cwd=wt)
    return f.git("write-tree", cwd=wt).strip()


def tree(commit, cwd=None):
    return rev(f"{commit}^{{tree}}", cwd)


def to_gate(issue, change):
    """A job whose build is what change(worktree) leaves, committed and pushed, in the gate stage."""
    jid = create(issue)
    accept(jid)
    f.job("advance", jid, "spec")
    (f.dir(jid) / "spec.md").write_text(f"# Job {issue}\n")
    f.job("advance", jid, "build")
    wt = Path(f.state(jid)["worktree"])
    change(wt)
    f.git("add", "-A", cwd=wt); f.git("commit", "-qm", f"job {issue}", cwd=wt)
    f.git("push", "-q", "-u", "origin", f.state(jid)["branch"], cwd=wt)
    (f.dir(jid) / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- job {issue}\n")
    f.job("advance", jid, "gate")
    return jid


def awkward(wt):
    """Every kind of change a patch can lose: binary, not UTF-8, CRLF, a rename, a delete, a mode, no final newline."""
    (wt / "blob.bin").write_bytes(bytes(range(256)) * 20)
    (wt / "latin1.txt").write_bytes(b"caf\xe9\r\nmore\r\n")
    (wt / "DESIGN.md").rename(wt / "DESIGN2.md")
    (wt / "LICENSE").unlink()
    (wt / "README.md").chmod(0o755)
    (wt / "end.txt").write_text("no newline")


for key, value in (("color.ui", "always"), ("diff.noprefix", "true"), ("diff.external", "false")):
    f.git("config", key, value)  # a user's git config, which mustn't reach the patch
k = to_gate("8", awkward)
f.team_commit_on_main("meanwhile.txt")
r = f.bin("gate", k)
rd, s = f.dir(k) / "round-1", f.state(k)
check("the gate writes diff.patch: on base_sha it applies cleanly and gives the gated commit's tree",
      applied(rd / "diff.patch", s["base_sha"], "apply-1") == tree(f.gated(k)), (rd / "diff.patch").read_bytes()[:300])
check("...and says nothing of it in its output or checks.md",
      r.stdout.count("\n") == 1 and not r.stderr and "patch" not in r.stdout + (rd / "checks.md").read_text(), (r.stdout, r.stderr))
f.job("advance", k, "review"); f.pass_reviews(k); f.job("advance", k, "approve")
(f.dir(k) / "decision.md").write_text("APPROVE\n\n## Summary\n- good\n")
f.job("merge", k)
merged = next(l for l in (rd / "merge-checks.md").read_text().splitlines() if l.startswith("COMMIT: "))[8:]
check("job merge writes merge-diff.patch: the synced commit against the base it was synced with; diff.patch stays",
      merged != f.gated(k) and applied(rd / "merge-diff.patch", "origin/main", "apply-2") == tree(merged)
      and (rd / "diff.patch").exists(), merged)



def resolves(wt):
    """A build that merges the base into its branch, as after a conflict, and then goes on."""
    f.team_commit_on_main("moved.txt")
    f.git("fetch", "-q", "origin", cwd=wt); f.git("merge", "-q", "--no-edit", "origin/main", cwd=wt)
    (wt / "after.txt").write_text("x\n")


m = to_gate("11", resolves)
f.bin("gate", m)
patch_file = f.dir(m) / "round-1/diff.patch"
old, new = patch_file.read_text().split("\n", 1)[0].removeprefix("DIFF ").split("..")
check("with the base merged into the branch, diff.patch's first line names the commit it applies on, not base_sha",
      new == f.gated(m) and old == rev("origin/main") != f.state(m)["base_sha"]
      and applied(patch_file, old, "apply-moved") == tree(new), (old, new, f.state(m)["base_sha"]))

big = to_gate("9", lambda wt: (wt / "big.txt").write_text("0123456789abcdef\n" * 330_000))
f.bin("gate", big)
text = (f.dir(big) / "round-1/diff.patch").read_text()
check("a diff over 5 MB: a first line that says so with its size, then git diff --stat",
      re.match(rf"PATCH TOO LARGE: \d{{7}} bytes, .*\nDIFF [0-9a-f]{{40}}\.\.{f.gated(big)}\n\n", text) and "big.txt | 330000 +" in text and len(text) < 1000, text[:500])
f.git("config", "--unset", "diff.external")
r = with_git_failing("diff-tree", None, big)
check("a patch that can't be written: a warning, the verdict stands, and the earlier run's patch is gone",
      r.returncode == 0 and "GATE: PASS" in r.stdout and "gate: warning: diff.patch wasn't kept" in r.stderr
      and not list((f.dir(big) / "round-1").glob("diff.patch*")), (r.stdout, r.stderr))

print("--- the diff that landed, GitHub mode")
check("a GitHub merge git can't find on the base: no file, unavailable, and the reason, with no warning",
      not (f.dir(k) / "reference.patch").exists() and f.state(k)["reference_patch"] == "unavailable"
      and "on main" in f.state(k)["reference_patch_reason"], f.state(k))
m = f.to_review("10", "Merged by hand", "f10.txt")
f.team_commit_on_main("before-10.txt")
f.team_merge(f.state(m)["branch"], "no-ff")
landed = rev("main", f.team)
f.team_commit_on_main("after-10.txt")
S = json.loads(state.read_text())
S["prs"][str(f.state(m)["pr"])]["state"] = "MERGED"
state.write_text(json.dumps(S))
f.job("queue")
s = f.state(m)
check("a PR merged by hand, found by the sweep: the merge commit's diff against its first parent",
      s["stage"] == "merged" and s["reference_patch"] == f"{rev(landed + '^1')}..{landed}"
      and applied(f.dir(m) / "reference.patch", landed + "^1", "apply-3") == tree(landed), s)

print("--- the diff that landed, git mode")


def git_mode(cfg):
    patch(cfg); cfg["codehost"] = {"type": "git"}


f = Factory("eval-data-git", git_mode, ENV)
state.write_text(json.dumps({"issues": {str(n): {"title": f"Git job {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                                 "state": "OPEN", "comments": []} for n in range(1, 14)}}))


def handed(issue):
    jid = f.to_handoff_ready(issue, f"Job {issue}", f"g{issue}.txt", f"g{issue}b.txt")
    f.team_commit_on_main(f"base{issue}.txt")
    f.job("merge", jid)
    return jid


j1 = handed("1")
s = f.state(j1)
check("handoff: reference.patch is the branch as handed over, against the base it was synced with",
      s["stage"] == "handoff" and s["reference_patch"] == f"{rev('origin/main')}..{s['pushed_head']}"
      and applied(f.dir(j1) / "reference.patch", "origin/main", "apply-1") == tree(s["pushed_head"]), s)
for issue, how in (("2", "no-ff"), ("3", "rebase"), ("4", "ff")):
    j = handed(issue)
    head = f.state(j)["pushed_head"]
    if how != "ff":
        f.team_commit_on_main(f"between{issue}.txt")
    before = rev("origin/main", f.team) if how != "ff" else rev("main", f.team)
    if how == "ff":
        f.git("fetch", "-q", "origin", cwd=f.team)
        f.git("push", "-q", "origin", f"{head}:main", cwd=f.team)
    else:
        f.team_merge(f.state(j)["branch"], how)
    f.git("fetch", "-q", "origin")
    after = rev("origin/main")
    f.git("pull", "-q", "origin", "main", cwd=f.team)
    f.team_commit_on_main(f"after{issue}.txt")
    r = f.job("queue")
    s = f.state(j)
    check(f"a {how} merge, found by the sweep: reference.patch is what landed, whatever else did",
          s["stage"] == "merged" and s["reference_patch"] == f"{before}..{after}" and "reference_patch_reason" not in s
          and "eval data" not in r.stderr and applied(f.dir(j) / "reference.patch", before, f"apply-{issue}") == tree(after),
          (s, before, after, r.stderr))


def added_by_a_person(jid, filename):
    """A teammate's commit pushed to the job's branch after the hand-off."""
    branch = f.state(jid)["branch"]
    f.git("fetch", "-q", "origin", cwd=f.team); f.git("checkout", "-q", "-B", "fix", f"origin/{branch}", cwd=f.team)
    (f.team / filename).write_text("fix\n")
    f.git("add", filename, cwd=f.team); f.git("commit", "-qm", "fix in review", cwd=f.team)
    f.git("push", "-q", "origin", f"fix:{branch}", cwd=f.team); f.git("checkout", "-q", "main", cwd=f.team)


for issue, how in (("8", "rebase"), ("9", "ff")):
    j = handed(issue)
    added_by_a_person(j, f"fix{issue}.txt")
    f.git("pull", "-q", "origin", "main", cwd=f.team)
    if how == "rebase":
        f.team_commit_on_main(f"between{issue}.txt")
    before = rev("main", f.team)
    if how == "rebase":
        f.team_merge(f.state(j)["branch"], how)
    else:
        f.git("push", "-q", "origin", "fix:main", cwd=f.team)
    f.job("queue")
    s, after = f.state(j), rev("origin/main")
    check(f"a person's commit on the branch before a {how} merge is part of what landed",
          s["reference_patch"] == f"{before}..{after}" and f"fix{issue}.txt" in (f.dir(j) / "reference.patch").read_text()
          and applied(f.dir(j) / "reference.patch", before, f"apply-{issue}") == tree(after), (s, before, after))


def push(line):
    f.git("push", "-q", "origin", line, cwd=f.team)


j = handed("11")
f.team_merge(f.state(j)["branch"], "no-ff")
landed = rev("main", f.team)
f.team_commit_on_main("others11.txt")
push(f"main:{f.state(j)['branch']}")
f.job("queue")
check("the branch moved up to the base after the merge: still the job's merge alone",
      f.state(j)["reference_patch"] == f"{rev(landed + '^1')}..{landed}", (f.state(j), landed))
j = handed("12")
f.git("pull", "-q", "origin", "main", cwd=f.team)
f.team_commit_on_main("others12.txt")
added_by_a_person(j, "fix12.txt")
f.git("checkout", "-q", "fix", cwd=f.team); f.git("merge", "-q", "--no-edit", "main", cwd=f.team)
push("fix:main"); push(f"fix:{f.state(j)['branch']}"); f.git("checkout", "-q", "main", cwd=f.team)
f.job("queue")
s = f.state(j)
check("the base merged into the branch, then fast-forwarded to it: unavailable, not a patch with others' work",
      s["stage"] == "merged" and s["reference_patch"] == "unavailable" and "fast-forwarded" in s["reference_patch_reason"], s)
f.git("pull", "-q", "origin", "main", cwd=f.team)
j = handed("13")
handed_over = f.state(j)["reference_patch"]
f.git("fetch", "-q", "origin", cwd=f.team)
push(f"{f.state(j)['pushed_head']}:main")
added_by_a_person(j, "late13.txt")
f.job("queue")
check("a commit pushed to the branch after a fast-forward isn't part of what landed",
      f.state(j)["reference_patch"] == handed_over, (f.state(j), handed_over))
j = handed("10")
f.git("pull", "-q", "origin", "main", cwd=f.team)
f.git("checkout", "-q", "-b", "colleague", cwd=f.team)
(f.team / "local.txt").write_text("x\n")
f.git("add", "local.txt", cwd=f.team); f.git("commit", "-qm", "local work", cwd=f.team)
f.team_merge(f.state(j)["branch"], "no-ff")
landed = rev("main", f.team)
f.git("checkout", "-q", "colleague", cwd=f.team)
f.git("merge", "-q", "--no-ff", "-m", "Merge branch 'main' of origin", "main", cwd=f.team)
f.git("push", "-q", "origin", "colleague:main", cwd=f.team); f.git("checkout", "-q", "main", cwd=f.team)
f.job("queue")
check("a colleague's `git pull` merge pushed over the job's own: still the job's merge, without their work",
      f.state(j)["reference_patch"] == f"{rev(landed + '^1')}..{landed}"
      and "local.txt" not in (f.dir(j) / "reference.patch").read_text(), (f.state(j), landed))
j = handed("5")
f.team_merge(f.state(j)["branch"], "squash")
r = f.job("merged", j)
s = f.state(j)
check("a squash merge, marked by hand: unavailable with the reason, the handoff's patch gone, and no warning",
      s["stage"] == "merged" and s["reference_patch"] == "unavailable" and "squash" in s["reference_patch_reason"]
      and not (f.dir(j) / "reference.patch").exists() and not r.stderr, (s, r.stderr))
j = f.to_handoff_ready("6", "Failing", "g6.txt")
r = with_git_failing("diff-tree", "merge", j)
s = f.state(j)
check("git failing at handoff: a warning for each patch, unavailable, and the job is handed off",
      s["stage"] == "handoff" and s["reference_patch"] == "unavailable" and "planted failure" in s["reference_patch_reason"]
      and "gate: warning: merge-diff.patch wasn't kept" in r.stderr and f"job: warning: {j}: eval data: " in r.stderr, (s, r.stderr))
j = f.to_files_approved("7", "Files only", {"01-fix.sql": "UPDATE x SET y = 1;\n"})
f.job("merge", j)
check("a files job gets no patches", not list(f.dir(j).rglob("*.patch")) and "reference_patch" not in f.state(j), f.state(j))

# ================= the agents' transcripts: transcripts/ ==================
print("--- transcripts kept with the job")
SUBAGENTS = f.work / "cfg" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(f.repo.resolve())) / "session-1" / "subagents"
SUBAGENTS.mkdir(parents=True)


def transcript(agent, jid, *more):
    """A transcript whose prompt names jid's folder, with whatever follows as it is, and a sidecar. Returns its bytes."""
    prompt = {"type": "user", "message": {"content": f"Job: {jid}. Job folder: {f.dir(jid).resolve().as_posix()}/. Go."}}
    path = SUBAGENTS / f"agent-{agent}.jsonl"
    path.write_bytes(json.dumps(prompt).encode() + b"\n" + b"".join(more))
    (SUBAGENTS / f"agent-{agent}.meta.json").write_text('{"agentType": "intake"}')
    return path.read_bytes()


def kept(jid):
    """What the job's transcripts/ holds: {file name: its bytes, unzipped}."""
    d = f.dir(jid) / "transcripts"
    return {p.name: gzip.decompress(p.read_bytes()) if p.suffix == ".gz" else p.read_bytes()
            for p in (d.iterdir() if d.is_dir() else [])}


S = json.loads(state.read_text())
S["issues"].update({str(n): {"title": f"Transcripts {n}", "body": "b", "author": "alice", "labels": ["factory"],
                             "state": "OPEN", "comments": []} for n in range(20, 26)})
state.write_text(json.dumps(S))
META = b'{"agentType": "intake"}'
j, other = f.to_handoff_ready("20", "Transcripts", "t20.txt"), create("21")
RAW = b"not json, \xff not UTF-8 either\r\n{cut off"
one = transcript("a1", j, RAW)
transcript("b1", other)
(SUBAGENTS / "agent-a10.meta.json").write_text("someone else's")
f.job("sync", j)
check("nothing is kept while the job runs", kept(j) == {}, list(kept(j)))
f.job("merge", j)
check("handoff: exactly the job's transcripts, their bytes as they are, with their sidecars",
      f.state(j)["stage"] == "handoff" and kept(j) == {"agent-a1.jsonl.gz": one, "agent-a1.meta.json": META}, kept(j))
f.job("feedback", j, stdin="More.\n")
two = transcript("a2", j)
f.commit_and_push(j, "t20b.txt", "x\n")
f.job("advance", j, "gate"); f.bin("gate", j); f.job("advance", j, "review"); f.pass_reviews(j); f.job("advance", j, "approve")
grown = transcript("a2", j, b"more\n")
(SUBAGENTS / "agent-a1.jsonl").unlink()  # Claude Code's cleanup
(f.dir(j) / "decision.md").write_text("ESCALATE\n\n## Summary\n- a question\n")
f.job("advance", j, "needs-human")
want = {"agent-a1.jsonl.gz": one, "agent-a1.meta.json": META, "agent-a2.jsonl.gz": grown, "agent-a2.meta.json": META}
check("needs-human after another round: the new transcript is added and the first, gone from Claude Code, stays",
      f.state(j)["stage"] == "needs-human" and kept(j) == want, kept(j))
grown = transcript("a2", j, b"more\nand more\n")
f.job("merged", j)
check("merged: a transcript that grew is refreshed", f.state(j)["stage"] == "merged"
      and kept(j) == {**want, "agent-a2.jsonl.gz": grown}, kept(j))
(f.dir(other) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
f.job("advance", other, "rejected")
check("rejected by intake: that job's own transcript, and not the first job's",
      set(kept(other)) == {"agent-b1.jsonl.gz", "agent-b1.meta.json"}, kept(other))
j = create("22")
good = transcript("c1", j)
transcript("c2", j)
(f.dir(j) / "transcripts").mkdir()
(f.dir(j) / "transcripts/agent-c2.jsonl.gz.tmp").mkdir()  # so writing the copy fails
(f.dir(j) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
r = f.job("advance", j, "rejected", ok=False)
check("a copy that fails: a warning naming it, the others are kept and the move is saved",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and "agent-c2.jsonl wasn't kept" in r.stderr
      and gzip.decompress((f.dir(j) / "transcripts/agent-c1.jsonl.gz").read_bytes()) == good, r.stderr)
j = create("23")
(f.dir(j) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
real = f.env["CLAUDE_CONFIG_DIR"]
f.env["CLAUDE_CONFIG_DIR"] = str(f.work / ("x" * 300))  # too long a name to list; Python 3.10 raises, later ones may not
r = f.job("advance", j, "rejected", ok=False)
f.env["CLAUDE_CONFIG_DIR"] = real
check("transcripts that can't be listed: the move is saved all the same, and nothing is kept",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and not kept(j)
      and ("no transcripts were kept" in r.stderr or sys.version_info > (3, 10, 99)), r.stderr)

# ================= each round's build.md and the approver's decision: build-<N>.md, decision-<N>.md ==================
print("--- build.md and decision.md kept for each round")
S = json.loads(state.read_text())
S["issues"].update({str(n): {"title": f"Copies {n}", "body": "b", "author": "alice", "labels": ["factory"],
                             "state": "OPEN", "comments": []} for n in range(30, 40)})
state.write_text(json.dumps(S))
BUILD = ["STATUS: READY\r\n\r\n## Summary\r\n- caf\u00e9, round 1\n".encode(),
         "STATUS: READY\n\n## Summary\n- na\u00efve, round 2\r\n".encode()]
ESCALATED = "ESCALATE\r\n\r\n## Summary\r\n- which caf\u00e9?\n".encode()
APPROVED = "APPROVE\n\n## Summary\n- the caf\u00e9 one\r\n".encode()


def building(issue):
    """A job in the build stage of round 1."""
    jid = create(issue)
    accept(jid)
    f.job("advance", jid, "spec")
    (f.dir(jid) / "spec.md").write_text(f"# Job {issue}\n")
    f.job("advance", jid, "build")
    return jid


def built(jid, filename, build):
    """A pushed commit, and build.md as the bytes build."""
    f.commit_and_push(jid, filename, "x\n")
    (f.dir(jid) / "build.md").write_bytes(build)


def decided(jid, decision):
    """From the gate stage to approve, with decision.md as the bytes decision."""
    f.bin("gate", jid); f.job("advance", jid, "review"); f.pass_reviews(jid); f.job("advance", jid, "approve")
    (f.dir(jid) / "decision.md").write_bytes(decision)


def copies(jid):
    """Every copy anywhere in the job's folder, a leftover .tmp too: {path in the folder: its bytes}."""
    d = f.dir(jid)
    return {p.relative_to(d).as_posix(): p.read_bytes() for p in d.rglob("*")
            if re.match("(build|decision)-", p.name) and p.is_file()}


j = building("30")
built(j, "u30.txt", BUILD[0])
f.job("advance", j, "gate")
check("build → gate: build-1.md is build.md's bytes, and there's no decision yet", copies(j) == {"build-1.md": BUILD[0]}, copies(j))
decided(j, ESCALATED)
f.job("advance", j, "needs-human")
f.job("feedback", j, stdin="The one on the corner.\n")
built(j, "u30b.txt", BUILD[1])
f.job("advance", j, "gate")
decided(j, APPROVED)
f.job("merge", j)
d = f.dir(j)
check("escalated, sent back and approved in round 2: each round's build.md and decision, byte for byte",
      f.state(j)["stage"] == "handoff" and copies(j) == {"build-1.md": BUILD[0], "build-2.md": BUILD[1],
                                                         "decision-1.md": ESCALATED, "decision-2.md": APPROVED}, copies(j))
check("...with build.md and decision.md still there",
      (d / "build.md").read_bytes() == BUILD[1] and (d / "decision.md").read_bytes() == APPROVED, os.listdir(d))
check("...and no build or decision file in a round-<N>/ folder", (d / "round-2").is_dir()
      and not [p for pattern in ("build*", "decision*") for p in d.glob(f"round-*/**/{pattern}")], sorted(d.glob("round-*/*")))

j = building("31")
built(j, "u31.txt", BUILD[0])
f.job("advance", j, "gate")
decided(j, APPROVED)
f.team_commit_on_main("u31.txt")
f.job("merge", j)
why = (f.dir(j) / "decision.md").read_text()
check("an APPROVE whose merge conflicts: decision-1.md is the APPROVE, decision.md the factory's escalation",
      f.state(j)["stage"] == "needs-human" and copies(j) == {"build-1.md": BUILD[0], "decision-1.md": APPROVED}
      and why.startswith("ESCALATE\n") and "conflicts with main in: u31.txt" in why, (copies(j), why))

cfg_path = f.repo / "factory/config.json"
real = cfg_path.read_text()
cfg_path.write_text(json.dumps({**json.loads(real), "max_rounds": 1}))  # so round 1 is the last
blocked = building("32")
(f.dir(blocked) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nThe spec contradicts itself.\n")
f.job("advance", blocked, "needs-human")
failed = to_gate("33", lambda wt: (wt / "README.md").unlink())  # what checks.sh looks for
f.bin("gate", failed, ok=False)
f.job("advance", failed, "needs-human")
exhausted = f.to_review("34", "Exhausted", "u34.txt")
for p in (f.dir(exhausted) / "round-1").glob("review-*.md"):
    p.write_text("VERDICT: CHANGES\n\n## Summary\n- wrong\n")
f.job("advance", exhausted, "needs-human")
unreviewed = f.to_review("35", "No review", "u35.txt")
for p in (f.dir(unreviewed) / "round-1").glob("review-*.md"):
    p.unlink()
f.job("advance", unreviewed, "needs-human", "--reviewer-failed")
cfg_path.write_text(real)
for what, j, cause in (("a blocked builder", blocked, "builder-blocked"), ("a failed gate on the last round", failed, "gate-failed"),
                       ("review rounds exhausted", exhausted, "rounds-exhausted"), ("--reviewer-failed", unreviewed, "reviewer-failed")):
    check(f"{what}: the factory's escalation makes no decision copy",
          f.state(j)["stage"] == "needs-human" and events(j)[-1].get("cause") == cause
          and (f.dir(j) / "decision.md").exists() and not any("decision" in name for name in copies(j)), (events(j)[-1], copies(j)))

j = f.to_files_approved("36", "Files only", {"01-fix.sql": "UPDATE x SET y = 1;\n"})
check("a files-only job gets build-1.md too", copies(j) == {"build-1.md": (f.dir(j) / "build.md").read_bytes()}, copies(j))

j = building("37")
d = f.dir(j)
built(j, "u37.txt", BUILD[0])
(d / "build-1.md").mkdir()
r = f.job("advance", j, "gate", ok=False)
check("build-1.md can't be written: one warning naming it, and the move is saved", r.returncode == 0 and f.state(j)["stage"] == "gate"
      and r.stderr.count(f"job: warning: {j}: eval data: build-1.md wasn't kept") == 1 and not copies(j), (r.stderr, copies(j)))
decided(j, ESCALATED)
(d / "decision-1.md").mkdir()
r = f.job("advance", j, "needs-human", ok=False)
check("decision-1.md can't be written: the same", r.returncode == 0 and f.state(j)["stage"] == "needs-human"
      and r.stderr.count(f"job: warning: {j}: eval data: decision-1.md wasn't kept") == 1 and not copies(j), (r.stderr, copies(j)))

j = building("38")
d = f.dir(j)
built(j, "u38.txt", BUILD[0])
(d / "build-1.md").write_text("from an earlier attempt")
(d / "build-1.md.tmp").mkdir()  # so writing the copy fails
r = f.job("advance", j, "gate", ok=False)
check("a copy that fails takes an earlier attempt's copy with it: none is better than a wrong one",
      r.returncode == 0 and f.state(j)["stage"] == "gate" and "build-1.md wasn't kept" in r.stderr and not copies(j),
      (r.stderr, copies(j)))

j = building("39")
d = f.dir(j)
built(j, "u39.txt", b"STATUS: BLOCKED\n")
refused = [f.job("advance", j, "gate", ok=False)]
(d / "build.md").write_bytes(BUILD[0])
f.commit(j, "u39b.txt")
refused.append(f.job("advance", j, "gate", ok=False))
check("a refused build → gate, for its first line or an unpushed commit, makes no copy",
      all(r.returncode != 0 for r in refused) and "not STATUS: READY" in refused[0].stderr
      and "isn't pushed" in refused[1].stderr and not copies(j), ([r.stderr for r in refused], copies(j)))
f.git("push", "-q", "origin", f.state(j)["branch"], cwd=f.state(j)["worktree"])
(d / "build-1.md").write_text("from an earlier attempt")
f.job("advance", j, "gate")
decided(j, ESCALATED)
r = f.job("advance", j, "merging", ok=False)
check("a refused approve → merging makes none either; the move that goes through replaces an earlier attempt's copy",
      r.returncode != 0 and copies(j) == {"build-1.md": BUILD[0]}, (r.stderr, copies(j)))
(d / "decision-1.md").write_text("from an earlier attempt")
f.job("advance", j, "needs-human")
check("...and the same for decision-1.md", copies(j) == {"build-1.md": BUILD[0], "decision-1.md": ESCALATED}, copies(j))

check.finish()
