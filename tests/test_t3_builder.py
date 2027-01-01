"""The builder through T3 Code and the whole loop, with a stand-in child that works in the job's real worktree and real
bare origin: a build, a gate that fails and is busy, CHANGES back to the builder in its own thread, a fresh builder when
that thread is gone or not this coordinator's, pushes that are refused or wait for approval, work that is never done or
pushed twice, branches it may not rewrite, files-only jobs, round limits, and one ticket from intake to handoff through
two coordinators. GitHub issues (fake `gh`), git mode."""
import fcntl, json, os, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Checks
from t3_support import CATALOG, COORD, OTHER, Child, T3Factory, attempt, write_output

check = Checks()


def cfg(c):
    c["agent_models"]["builder"] = "sol-deep"
    c["max_rounds"] = 3; c["checks_lock_timeout_minutes"] = 0.01; c["t3_max_tasks"] = 30
f = T3Factory("t3-builder", range(1, 30), cfg)
(f.repo / "factory/checks.sh").write_text("#!/usr/bin/env bash\nset -euo pipefail\ntest ! -e broken.txt\n", encoding="utf-8")
f.git("commit", "-qam", "checks"); f.git("push", "-q", "origin", "main")
said = lambda r: (r.returncode, r.stdout, r.stderr)
state = lambda jid, c: attempt(f, jid, c)["state"]
tree = lambda jid: Path(f.state(jid)["worktree"])
turns = {}  # thread -> runs so far


class Go:
    """One attempt, launched the way its dispatch says: a new child, or a follow-up in one's thread."""

    def __init__(self, jid, agent, *flags, thread=COORD, bind=True):
        r = f.act(thread, "t3", "dispatch", jid, agent, *flags)
        assert r.returncode == 0, r.stderr
        self.call = json.loads(r.stdout); args = self.call["arguments"]
        self.id, self.jid, self.by = args["clientRequestId"], jid, thread
        self.follow = self.call["tool"] == "t3_thread_send"
        a = attempt(f, jid, self)
        self.model, self.provider = a["target"]["model"], a["target"]["providerInstanceId"]
        kid = Child({"arguments": dict(args, target=a["target"])})
        self.thread = args["threadId"] if self.follow else kid.thread
        self.task = kid.task.replace("delegate-task", "thread-send") if self.follow else kid.task
        turns[self.thread] = turns.get(self.thread, 0) + 1
        self.brief = (f.dir(jid) / "attempts" / self.id / "brief.md").read_text(encoding="utf-8")
        if bind:
            r = f.act(thread, "t3", "bind", jid, self.id, stdin={"taskId": self.task, "threadId": self.thread, "status": "starting"} if self.follow
                      else self.result("starting"))
            assert r.returncode == 0, r.stderr

    def result(self, status="completed", summary="", **more):
        done = status != "starting" and status != "running"
        return {"taskId": self.task, "childThreadId": self.thread, "status": status, "workState": "result_available" if done else "working",
                "hasPendingChildRuns": False, "providerInstanceId": self.provider, "model": self.model, "executedModel": self.model if done else None,
                "summary": summary, "hasPendingQuestion": False, "pendingApproval": None, **more}

    def update(self, data=None, by=None):
        return f.act(by or self.by, "t3", "update", self.jid, self.id, stdin=data or self.result())

    def write(self, name, text):
        write_output(f, self.jid, self, name, text)

    def build(self, files=None, push=True, status="READY", access=True, note="did it"):
        for name in files or {}:
            f.commit(self.jid, name)
        if push:
            f.git("push", "-q", "-u", "origin", f.state(self.jid)["branch"], cwd=tree(self.jid))
        if access is not None:
            self.write("access.json", json.dumps({"cli": {"git push": access}}))
        self.write("build.md", f"STATUS: {status}\n\n# Build\n\n## Summary\n- {note}\n\n## Blocked\nstuck\n\n## Log\n### Round\n{note}\n")
        return self.update()


def next_(jid, thread=COORD):
    r = f.act(thread, "t3", "next", jid)
    return r.stdout.splitlines() if r.returncode == 0 else [r.stderr]


def do(jid, thread=COORD):
    """Do every RUN line, until something else is next."""
    for _ in range(9):
        lines = next_(jid, thread)
        if not lines[0].startswith("RUN "):
            return lines
        for line in lines:
            script, *args = line.removeprefix("RUN factory/bin/").split()
            r = f.act(thread, *args) if script == "job" else f.bin(script, *args, ok=False)
            assert r.returncode == 0 or "GATE: FAIL" in r.stdout, said(r)


def to_build(issue, deliverable="code"):
    jid, _ = f.accept(issue, "low", deliverable=deliverable)
    f.job("advance", jid, "spec"); (f.dir(jid) / "spec.md").write_text("# A change\n", encoding="utf-8"); f.job("advance", jid, "build")
    return jid


def review(jid, word, thread=COORD):
    c = Go(jid, "reviewer-code", thread=thread); c.write("review-code.md", f"VERDICT: {word}\n\n## Summary\n- x\n\n## Findings\n1. a.txt:1\n"); c.update()
    return c


commits = lambda jid: int(f.git("rev-list", "--count", "origin/main..HEAD", cwd=tree(jid)))
early = {n: to_build(str(n), "files" if n == 8 else "code") for n in range(1, 12)}
f.start()

# ---- Build, a failing gate, CHANGES, and back -------------------------------------------------------
j = early[1]
check("a job in build starts its builder", next_(j) == ["DISPATCH builder"])
b1 = Go(j, "builder")
check("as a new task on its own target, with the round, branch and port", not b1.follow and b1.model == "gpt-6.2-sol" and "Build round 1." in b1.brief
      and f.state(j)["branch"] in b1.brief and "- Port: 5110" in b1.brief and "commit(s) already" not in b1.brief, b1.brief[:1500])
r = b1.build({"broken.txt": None})
check("a pushed, clean READY build is taken", state(j, b1) == "completed" and (f.dir(j) / "build.md").exists(), said(r))
lines = do(j)
check("Opal's own gate decides, and its failure goes back to the builder", lines == ["DISPATCH builder"] and f.state(j)["round"] == 2 and "GATE: FAIL" in (f.dir(j) / "round-1/checks.md").read_text())
b2 = Go(j, "builder")
check("in the thread that built it, as a new task", b2.follow and b2.thread == b1.thread and b2.task != b1.task and attempt(f, j, b2)["task"] == b2.task, b2.call)
check("told what failed, what is there and where its notes are", all(w in b2.brief for w in ("Round 1's gate failed", "round-1/checks.md", "1 commit(s) already", "keep their Log")), b2.brief[:2500])
r = b2.update(b1.result())
check("the first round's result isn't the second's", r.returncode == 1 and state(j, b2) == "launched", said(r))
f.git("rm", "-q", "broken.txt", cwd=tree(j)); f.git("commit", "-qm", "fix", cwd=tree(j)); r = b2.build({"a.txt": None})
check("fixed, it is gated again and reviewed", do(j) == ["DISPATCH reviewer-code"], said(r))
review(j, "CHANGES"); check("CHANGES sends it back", do(j) == ["DISPATCH builder"] and f.state(j)["round"] == 3)
b3 = Go(j, "builder")
check("with the findings to address", b3.follow and "Address every finding in:" in b3.brief and "round-2/review-code.md" in b3.brief
      and "gate failed" not in b3.brief.split("# Role instructions")[0], b3.brief[:2500])
r = b3.build({"b.txt": None}); do(j); c = review(j, "PASS")
check("each round is reviewed afresh, on its own gated commit", next_(j) == [f"RUN factory/bin/job advance {j} approve"] and not c.follow
      and attempt(f, j, c)["commit"] == f.gated(j) == f.head(j), next_(j))
do(j); a = Go(j, "approver"); a.write("decision.md", "APPROVE\n\n## Summary\n- ok\n\n## Why\nGood.\n"); a.update()
check("approved, it is handed off", do(j) == ["DONE handoff"])
r = b3.update(b3.result("completed"))
check("and nothing late changes that", "already settled" in r.stdout and f.state(j)["stage"] == "handoff")
check("the history has every attempt", [(x["agent"], x["round"], x["state"]) for x in f.state(j)["attempts"]] == [
    ("builder", 1, "completed"), ("builder", 2, "completed"), ("reviewer-code", 2, "completed"), ("builder", 3, "completed"),
    ("reviewer-code", 3, "completed"), ("approver", 3, "completed")])

# ---- The last round ------------------------------------------------------------------------------------
j = early[2]
for n in range(3):
    b = Go(j, "builder"); b.build({f"r{n}.txt": None}); do(j); review(j, "CHANGES"); lines = do(j)
check("CHANGES in the last round goes to a person, not a fourth build", lines == ["DONE needs-human"] and f.state(j)["round"] == 3, lines)
f.act(COORD, "feedback", j, stdin="Use b.txt.")
b = Go(j, "builder")
check("their feedback starts the next one", b.follow and "operator's feedback comes before" in b.brief and "feedback-1.md" in b.brief)
r = b.build(push=False, status="BLOCKED")
check("a builder that says it is stuck escalates, with its reason", do(j) == ["DONE needs-human"] and "stuck" in (f.dir(j) / "decision.md").read_text(), said(r))

# ---- Pushes that don't happen -----------------------------------------------------------------------------
j = early[3]; b = Go(j, "builder"); f.commit(j, "a.txt"); b.write("access.json", '{"cli": {"git push": true}}')
b.update(b.result("running", pendingApproval={"requestId": "x", "kind": "command"}))
check("a push that waits for approval is waited for", next_(j) == [f"WAIT builder: waiting-approval (attempt {b.id})"], next_(j))
r = b.update(b.result("completed", "BLOCKED: git push -u origin factory/x: denied by the user"))
check("denied, the builder is blocked with the exact action, and the job stays", state(j, b) == "blocked" and "denied by the user" in r.stdout
      and next_(j)[0].startswith("STOP builder was blocked") and f.state(j)["stage"] == "build", said(r))
check("its commit is kept, unpushed, with no PR", commits(j) == 1 and not f.remote_has(f.state(j)["branch"]) and not f.state(j)["pr"])
b = Go(j, "builder")
check("the next try is told so", b.follow and "1 of them aren't on origin yet" in b.brief and "don't do the same work again" in b.brief, b.brief[:2200])
b.build(); check("and pushes that commit, not another", do(j) == ["DISPATCH reviewer-code"] and commits(j) == 1 and f.origin_head(f.state(j)["branch"]) == f.head(j))

j = early[4]; b = Go(j, "builder"); b.write("access.json", '{"cli": {"git push": "Could not resolve host"}}')
r = b.update(b.result("completed", "BLOCKED: git push: Could not resolve host"))
check("no network is found before any work", state(j, b) == "blocked" and "git push: Could not resolve host" in r.stdout and commits(j) == 0, said(r))
b = Go(j, "builder"); r = b.build({"a.txt": None}, push=False)
check("READY without the push isn't ready", state(j, b) == "failed" and "isn't pushed" in r.stdout, said(r))
b = Go(j, "builder"); check("the retry hears why", "wasn't accepted" in b.brief and "isn't pushed" in b.brief)
(tree(j) / "loose.txt").write_text("x", encoding="utf-8"); r = b.build()
check("nor is one with uncommitted changes, and twice is enough", state(j, b) == "failed" and "uncommitted" in r.stdout and next_(j)[0].startswith("STOP builder ended twice"), said(r))

j = early[5]; b = Go(j, "builder"); b.build({"a.txt": None}, status="BLOCKED"); do(j)  # pushed, then escalated
other = f.work / "someone"; f.git("clone", "-q", "-b", f.state(j)["branch"], str(f.origin), str(other), cwd=f.work)
(other / "theirs.txt").write_text("x"); f.git("add", "theirs.txt", cwd=other); f.git("commit", "-qm", "theirs", cwd=other); f.git("push", "-q", cwd=other)
f.act(COORD, "feedback", j, stdin="Go on.")
r = f.act(COORD, "t3", "dispatch", j, "builder")
check("commits on origin that aren't here stop the build before it starts", r.returncode == 1 and "commits this worktree doesn't have" in r.stderr and next_(j) == ["DISPATCH builder"], said(r))

# ---- What it may not do to the branch ------------------------------------------------------------------------
j = early[6]; b = Go(j, "builder"); b.build({"a.txt": None}); do(j); review(j, "CHANGES"); do(j)
b = Go(j, "builder"); f.git("reset", "-q", "--hard", "origin/main", cwd=tree(j)); f.commit(j, "z.txt"); b.write("access.json", '{"cli": {"git push": true}}')
b.write("build.md", "STATUS: READY\n"); r = b.update()
check("rewriting the job's commits holds it", state(j, b) == "held" and "without that commit" in r.stdout, said(r))

# ---- Threads that can't go on ----------------------------------------------------------------------------------
j = early[7]; b = Go(j, "builder"); b.build({"broken.txt": None}); do(j)
b2 = Go(j, "builder", bind=False)
r = f.act(COORD, "t3", "dispatch", j, "builder")
check("a follow-up nobody bound is looked up in its thread", r.returncode == 1 and f"read thread {b.thread}" in r.stderr and "run 2 or later" in r.stderr, said(r))
old = {"thread": {"threadId": b.thread, "status": "completed", "latestRunId": "run:1", "activeRunId": None, "providerInstanceId": "codex", "model": b.model, "pendingRequestCount": 0},
       "recentRuns": [{"runId": "run:1", "ordinal": 1, "status": "completed", "model": b.model, "executedModel": b.model}], "items": []}
r = f.act(COORD, "t3", "bind", j, b2.id, stdin=old)
check("the run before it there isn't it", r.returncode == 1 and "isn't in that thread yet" in r.stderr, said(r))
f.act(COORD, "t3", "cancel", j, b2.id, "--not-launched")
b3 = Go(j, "builder", "--fresh")
check("a thread that is gone gives way to a fresh builder, with all it needs", not b3.follow and b3.thread != b.thread and "round-1/checks.md" in b3.brief and "1 commit(s) already" in b3.brief)
f.act(COORD, "t3", "cancel", j, b3.id)
r = f.act(COORD, "t3", "dispatch", j, "builder", "--fresh")
check("but never beside one that may still run", r.returncode == 1 and "cancel-requested" in r.stderr, said(r))
b3.update(b3.result("interrupted")); b4 = Go(j, "builder")
check("and a cancelled one isn't talked to again", not b4.follow)
b4.build({"c.txt": None}, status="BLOCKED"); do(j)

# ---- Files only -------------------------------------------------------------------------------------------------
j = early[8]; b = Go(j, "builder")
check("a files job's builder needs no push and changes no code", "git push" not in b.brief.split("# Role instructions")[0] and "change nothing in the worktree" in b.brief, b.brief[:2500])
f.write_files(j, {"01-fix.sql": "UPDATE t SET a = 1 WHERE id = 42;\n"})
b.write("build.md", "STATUS: READY\n\n## Summary\n- x\n\n## Deliverables\nRun 01.\n"); r = b.update()
check("its files are its build", do(j) == ["DISPATCH reviewer-code", "DISPATCH reviewer-db"], (said(r), next_(j)))
j = early[9]; b = Go(j, "builder"); f.write_files(j, {"01-x.sql": "SELECT 1;\n"}); r = b.build({"a.txt": None})
check("a code job's builder that leaves files holds the job", state(j, b) == "held" and "deliverables/01-x.sql was added" in r.stdout, said(r))

# ---- A busy gate ----------------------------------------------------------------------------------------------------
j = early[10]; b = Go(j, "builder"); b.build({"a.txt": None}); f.act(COORD, "advance", j, "gate")
with open(f.dir(j) / "checks.lock", "w") as lock:
    fcntl.flock(lock, fcntl.LOCK_EX)
    g = f.bin("gate", j, ok=False)
check("a busy gate decides nothing, and is asked for again", "GATE: BUSY" in g.stdout and next_(j) == [f"RUN factory/bin/gate {j}"], said(g))
check("then it passes", do(j) == ["DISPATCH reviewer-code"])

# ---- A job that moved to a native run and back ---------------------------------------------------------------------
j = early[11]; b = Go(j, "builder"); b.build({"broken.txt": None})
check("a failed gate would go back to the builder's own thread", do(j) == ["DISPATCH builder"])
f.act(COORD, "lease", "release"); f.act(None, "lease", "take", "--no-watch", "--native", claude="s1")
r = f.bin("route", j); f.act(None, "lease", "release", claude="s1"); f.start()
check("moved to a native run, it is no longer this run's", "moved to a native run" in r.stdout and next_(j)[0].startswith(f"STOP {j} was routed by a native run"), (said(r), next_(j)))
r = f.bin("route", j); b2 = Go(j, "builder")
check("moved back, its builder starts afresh, with all the last one left", "moved to a T3 run" in r.stdout and not b2.follow and b2.thread != b.thread
      and "round-1/checks.md" in b2.brief and "1 commit(s) already" in b2.brief, (said(r), b2.call))
b2.build({"more.txt": None})
f.act(COORD, "lease", "release")

# ---- One ticket, two coordinators, from intake to handoff ----------------------------------------------------------------
f.start()
j = f.act(COORD, "create", "20").stdout.split()[0]
ask = lambda c, tool, **given: subprocess.run([str(f.repo / "factory/bin/t3-guard")], input=json.dumps({"tool_name": tool, "tool_input": given}), text=True,
                                              capture_output=True, env=dict(f.env, T3CODE_THREAD_ID=c.thread))
i = Go(j, "intake")
for tool, given in (("Bash", {"command": "echo opal-guard-check"}), ("Read", {"file_path": str(f.config)}), ("ToolSearch", {})):
    ask(i, tool, **given)
i.update(); go = json.loads(f.act(COORD, "t3", "release", j, i.id).stdout); i.task = i.task + ".go"
f.act(COORD, "t3", "bind", j, i.id, stdin={"taskId": i.task, "threadId": i.thread, "status": "starting"})
ask(i, "Write", file_path=str(f.dir(j) / "attempts" / i.id / "intake.md"))
i.write("intake.md", "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\nDELIVERABLE: code\n\n## Summary\n- ok\n\n## Scope\nx\n"); i.update()
check("intake to spec", do(j) == ["DISPATCH spec-writer"], next_(j))
s = Go(j, "spec-writer"); s.write("spec.md", "# A change\n"); s.update()
check("spec to build", do(j) == ["DISPATCH builder"])
b = Go(j, "builder"); lease = json.loads(f.lease.read_text()); lease["heartbeat"] = lease["started"] = "2026-01-01T00:00:00Z"
f.lease.write_text(json.dumps(lease))  # the coordinator died mid-build
f.start(OTHER)
check("another coordinator waits for the build it finds", next_(j, OTHER) == [f"WAIT builder: launched (attempt {b.id})"])
r = b.build({"a.txt": None}); check("the first one can't settle it", r.returncode == 1 and state(j, b) == "launched", said(r))
seen = dict(old, thread=dict(old["thread"], threadId=b.thread)); r = b.update(seen, by=OTHER)
check("the second does, from its thread", state(j, b) == "completed" and do(j, OTHER) == ["DISPATCH reviewer-code"], said(r))
review(j, "CHANGES", OTHER); do(j, OTHER); b2 = Go(j, "builder", thread=OTHER)
check("and gives the revision to a builder of its own", not b2.follow and "round-1/review-code.md" in b2.brief)
b2.build({"b.txt": None}); do(j, OTHER); review(j, "PASS", OTHER); do(j, OTHER)
a = Go(j, "approver", thread=OTHER); a.write("decision.md", "APPROVE\n\n## Summary\n- ok\n\n## Why\nGood.\n"); a.update()
f.commit(j, "late.txt")
check("a commit after the approval isn't merged", do(j, OTHER) == ["DONE needs-human"])
f.act(OTHER, "feedback", j, stdin="It may stay."); b3 = Go(j, "builder", thread=OTHER); b3.build(); do(j, OTHER); review(j, "PASS", OTHER); do(j, OTHER)
a = Go(j, "approver", thread=OTHER); a.write("decision.md", "APPROVE\n\n## Summary\n- ok\n\n## Why\nGood.\n"); a.update()
check("reviewed again, it is handed off, once", do(j, OTHER) == ["DONE handoff"] and f.origin_head(f.state(j)["branch"]) == f.head(j))
check.finish()
