"""A review round through T3 Code, driven the way the factory-t3 skill says, by scripted children: `job t3 next`
from a gated job to the next stage, a parallel round of every lens with one waiting for approval, advisory
verdicts, a round held whole when any lens can't run, blocked and failed reviewers, a head that moved, cancel and
resume, and the skill's own text. GitHub issues (fake `gh`), git mode."""
import json, os, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import REPO, Checks
from t3_support import CATALOG, COORD, OTHER, T3Factory, attempt, catalog, gated, launch, write_output

check = Checks()
f = T3Factory("t3-review", range(1, 40))
said = lambda r: (r.returncode, r.stdout, r.stderr)


def next_(jid, thread=COORD):
    r = f.act(thread, "t3", "next", jid)
    return r.stdout.splitlines() if r.returncode == 0 else [f"exit {r.returncode}: {r.stderr}"]


def run(jid):
    """Do the one RUN line `next` prints."""
    line, = next_(jid)
    script, *args = line.removeprefix("RUN factory/bin/").split()
    assert line.startswith("RUN "), line
    r = f.act(COORD, *args) if script == "job" else f.bin(script, *args)
    assert r.returncode == 0, r.stderr
    return line


def verdict(jid, child, r, word="PASS", executed=None):
    write_output(f, jid, child, f"review-{r}.md", f"VERDICT: {word}\n\n## Summary\n- x\n")
    model = child.args["target"]["model"]
    return f.act(COORD, "t3", "update", jid, child.id, stdin=child.result("completed", executed or model, f"VERDICT: {word}"))


# ---- One Sol review, from the gate ----------------------------------------------------
j, _ = f.accept("1", "low")
f.job("advance", j, "spec"); (f.dir(j) / "spec.md").write_text("# A change\n", encoding="utf-8")
f.job("advance", j, "build"); f.commit_and_push(j, "a.txt", "x\n")
(f.dir(j) / "build.md").write_text("STATUS: READY\n\n## Summary\n- done\n", encoding="utf-8"); f.job("advance", j, "gate")
r = f.act(COORD, "t3", "next", j)
check("next needs the lease", r.returncode == 1 and "lease take --t3" in r.stderr, said(r))
f.start()
check("a built job is gated first, then moves to review", run(j) == f"RUN factory/bin/gate {j}" and run(j) == f"RUN factory/bin/job advance {j} review")
check("then its reviewer is to start", next_(j) == ["DISPATCH reviewer-code"], next_(j))
c = launch(f, j, "reviewer-code")
check("and is waited for", next_(j) == [f"WAIT reviewer-code: launched (attempt {c.id})"], next_(j))
verdict(j, c, "code", "CHANGES")
check("CHANGES sends the job back to build", run(j) == f"RUN factory/bin/job advance {j} build" and f.state(j)["round"] == 2)
check("where the builder is next", next_(j) == ["DISPATCH builder"], next_(j))

# ---- A parallel round, one of them waiting for the user ---------------------------------
j = gated(f, "2", "high", "security, db")
lenses = ["code", "silent-failures", "security", "db"]
check("every routed lens starts at once", next_(j) == [f"DISPATCH reviewer-{r}" for r in lenses], next_(j))
kids = {r: launch(f, j, f"reviewer-{r}") for r in lenses}
check("on one gated commit", {a["commit"] for a in f.state(j)["attempts"]} == {f.gated(j)})
f.act(COORD, "t3", "update", j, kids["security"].id, stdin=kids["security"].result("running", pendingApproval={"requestId": "x", "kind": "command"}))
for r in ("code", "db"):
    verdict(j, kids[r], r)
verdict(j, kids["silent-failures"], "silent-failures", "CHANGES")
check("the round waits for the one that waits for an approval, and keeps the verdicts it has",
      next_(j) == [f"WAIT reviewer-security: waiting-approval (attempt {kids['security'].id})"]
      and f.state(j)["reviews"] == {"code": "PASS", "silent-failures": "CHANGES", "security": "pending", "db": "PASS"}, (next_(j), f.state(j)["reviews"]))
r = f.act(COORD, "advance", j, "approve")
check("and can't be moved on early", r.returncode == 1 and f.state(j)["stage"] == "review", said(r))
verdict(j, kids["security"], "security")
check("advisory CHANGES don't send it back", run(j) == f"RUN factory/bin/job advance {j} approve")
check("and the approver is next", next_(j) == ["DISPATCH approver"], next_(j))

# ---- All of a round or none --------------------------------------------------------------
off = catalog(); off["providers"][1].update(canRunChildTask=False, constraints=["Provider instance is disabled."])
f.set_config(lambda c: c["surface_reviewers"]["security"].update(security="opus"))
j5 = gated(f, "5", "high", "security")
f.act(COORD, "t3", "catalog", stdin=off)
r = f.act(COORD, "t3", "dispatch", j5, "reviewer-code")
check("nor does one whose other lens has no provider", r.returncode == 1 and "reviewer-security → opus" in r.stderr and "disabled" in r.stderr
      and "attempts" not in f.state(j5), said(r))
f.act(COORD, "t3", "catalog", stdin=CATALOG)
kids = {r: launch(f, j5, f"reviewer-{r}") for r in ("code", "silent-failures", "security")}
check("same-provider and cross-provider children start the same way", {a["target"]["providerInstanceId"] for a in f.state(j5)["attempts"]} == {"codex", "claudeAgent"})

# ---- Trouble ------------------------------------------------------------------------------
r = f.act(COORD, "t3", "update", j5, kids["code"].id, stdin=kids["code"].result("completed", "gpt-6.2-sol", "BLOCKED: git diff: refused"))
check("a blocked tool leaves the lens to run again, once what it lacked is there", any(x.startswith("STOP reviewer-code was blocked: BLOCKED: git diff") for x in next_(j5)) and "git diff" in r.stdout, (said(r), next_(j5)))
verdict(j5, kids["silent-failures"], "silent-failures")
verdict(j5, kids["security"], "security", executed="claude-haiku-5-5")
check("another model than asked for holds the round", any(x.startswith("HELD reviewer-security: it ran on claude-haiku-5-5") for x in next_(j5)), next_(j5))
f.act(COORD, "t3", "discard", j5, kids["security"].id, stdin="provider fell back, fixed")
for n in range(2):
    c = launch(f, j5, "reviewer-code"); f.act(COORD, "t3", "update", j5, c.id, stdin=c.result("completed", "gpt-6.2-sol", "done"))
c = launch(f, j5, "reviewer-security"); verdict(j5, c, "security")
check("two reviews with no file go to a person, once the others are done", run(j5) == f"RUN factory/bin/job advance {j5} needs-human --reviewer-failed"
      and f.state(j5)["stage"] == "needs-human")
check("where this run is done", next_(j5) == ["DONE needs-human"], next_(j5))

# ---- A head that moved ----------------------------------------------------------------------
j = gated(f, "6"); f.commit(j, "late.txt")
r = f.act(COORD, "t3", "dispatch", j, "reviewer-code")
check("no review starts on a commit the gate didn't check", r.returncode == 1 and "changed after round 1's gate" in r.stderr, said(r))
j = gated(f, "7"); c = launch(f, j, "reviewer-code"); verdict(j, c, "code"); f.commit(j, "late.txt")
check("nor does a verdict count for a later one", run(j) == f"RUN factory/bin/job advance {j} needs-human")

# ---- Stop and resume ---------------------------------------------------------------------------
j = gated(f, "8", "medium"); kids = {r: launch(f, j, f"reviewer-{r}") for r in ("code", "silent-failures")}
verdict(j, kids["code"], "code")
f.act(COORD, "t3", "cancel", j, kids["silent-failures"].id)
f.act(COORD, "t3", "update", j, kids["silent-failures"].id, stdin=kids["silent-failures"].result("interrupted"))
r = f.act(COORD, "lease", "release")
check("a stopped run leaves no open attempt and no lease", r.returncode == 0 and "no T3 attempts are open" in f.act(COORD, "t3", "status").stdout)
f.start(OTHER)
check("another thread resumes with only the lens that's missing", next_(j, OTHER) == ["DISPATCH reviewer-silent-failures"], next_(j, OTHER))

# ---- The fixture the live tests use ----------------------------------------------------------------
from support import workdir
made = workdir("t3-fixture") / "app"
r = subprocess.run([sys.executable, str(REPO / "tests/t3/make_fixture.py"), str(made)], capture_output=True, text=True, env=f.env)
c = json.loads((made / "factory/t3-config.json").read_text(encoding="utf-8")) if r.returncode == 0 else {}
check("it builds, with a target for every role in t3-config.json, and the native run's cc-config.json beside it", r.returncode == 0
      and c["agent_models"]["approver"] == "sol-approver" and c["surface_reviewers"]["ui"]["ux"] == "opus"
      and c["review_routing"]["high"]["code"] in c["model_targets"] and (made / "factory/cc-config.json").exists()
      and not {"agent_models", "review_routing", "t3_targets"} & set(json.loads((made / "factory/config.json").read_text(encoding="utf-8"))), said(r))
ran = lambda *a: subprocess.run([sys.executable, *a], capture_output=True, text=True, cwd=made, env=dict(f.env, T3CODE_THREAD_ID=COORD))
ran("factory/bin/job", "lease", "take", "--t3")
r = subprocess.run([sys.executable, "factory/bin/job", "t3", "catalog"], input=json.dumps(CATALOG), capture_output=True, text=True, cwd=made,
                   env=dict(f.env, T3CODE_THREAD_ID=COORD)); r = ran("factory/bin/job", "t3", "check")
check("and every one can run", r.returncode == 0, said(r))
r = subprocess.run([sys.executable, str(REPO / "tests/t3/make_fixture.py"), str(made), "--update"], capture_output=True, text=True, env=f.env)
check("an update with nothing new says so, and changes nothing", r.returncode == 0 and "nothing to update" in r.stdout, said(r))

# ---- The skill ------------------------------------------------------------------------------------
skill = (REPO / ".claude/skills/factory-t3/SKILL.md").read_text(encoding="utf-8")
stub = (REPO / ".agents/skills/factory-t3/SKILL.md").read_text(encoding="utf-8")
usage = f.act(None, "--help").stdout
named = set(re.findall(r"`job (t3 [a-z]+|lease [a-z]+)", skill))
check("every command the skill names exists", named and all(f"job {n}" in usage for n in named), named)
check("the skill rules out Claude Code's own agents, polling and stand-ins", all(w in skill for w in (
    "don't use Claude Code's Agent tool", "Never poll", "Never try another model or provider", "never\ndo a role's work yourself")))
check("a run checks for an update and starts a dashboard that outlives the session, and a setup check does neither",
      "check for an\n   update** in `.claude/skills/factory/SKILL.md`" in skill and "`factory/bin/dashboard --detach`" in skill
      and "without\nits steps 3 and 4" in skill and "run `factory/bin/dashboard --detach` again" in skill
      and "**Before step 0: check for an update.**" in (REPO / ".claude/skills/factory/SKILL.md").read_text(encoding="utf-8"))
check("sessions that look in .agents/skills find it too", "name: factory-t3" in stub and ".claude/skills/factory-t3/SKILL.md" in stub)
install = (REPO / "INSTALL.md").read_text(encoding="utf-8")
check("an install copies both, and the new scripts", all(f"\n{p}\n" in install for p in (
    ".claude/skills/factory-t3/SKILL.md", ".agents/skills/factory-t3/SKILL.md", "factory/bin/t3-guard", "factory/lib/t3.py", "factory/lib/routing.py")))
check.finish()
