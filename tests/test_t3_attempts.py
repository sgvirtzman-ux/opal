"""T3 Code attempts in job.json, with scripted T3 results: `job t3 dispatch`, `bind`, `update`, `cancel`, `discard`
and `status`; launches interrupted at each point, races between coordinators, late, duplicate and cancelled
completions, what a child may not change, the lease's heartbeat, usage that isn't known, and old Claude Code jobs.
GitHub issues (fake `gh`), git mode; no T3 and no model."""
import json, os, subprocess, sys, time
from datetime import datetime, timedelta, timezone
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Checks
from t3_support import CATALOG, CHILD, COORD, OTHER, Child, T3Factory, attempt, dispatch, gated, launch, write_output

check = Checks()
f = T3Factory("t3-attempts", range(1, 60), lambda c: c.update(t3_max_tasks=30))
f.env["FACTORY_TEST_BEAT_SECONDS"] = "0.2"
said = lambda r: (r.returncode, r.stdout, r.stderr)
PASS = "VERDICT: PASS\n\n## Summary\n- fine\n"
state = lambda jid, c: attempt(f, jid, c)["state"]


def update(jid, child, data, thread=COORD):
    return f.act(thread, "t3", "update", jid, child.id, stdin=data)


def finish(jid, child, name="review-code.md", text=PASS, executed="gpt-6.2-sol", **kw):
    write_output(f, jid, child, name, text)
    return update(jid, child, child.result("completed", executed, text.split("\n")[0], **kw))


def until(cond, seconds=15):
    end = time.monotonic() + seconds
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def old_lease(minutes=30):
    lease = json.loads(f.lease.read_text(encoding="utf-8"))
    lease["heartbeat"] = (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")
    f.lease.write_text(json.dumps(lease), encoding="utf-8")


jobs = {n: gated(f, str(n), "medium" if n in (2, 3) else "low") for n in range(1, 17)}

# ---- Dispatch ------------------------------------------------------------------
j = jobs[1]
r = f.act(COORD, "t3", "dispatch", j, "reviewer-code")
check("nothing is dispatched without the lease", r.returncode == 1 and "attempts" not in f.state(j), said(r))
f.start()
r = f.act(COORD, "t3", "dispatch", j, "builder")
check("only an agent the stage starts is dispatched", r.returncode == 1 and "reviewer-code, not builder" in r.stderr, said(r))
c = dispatch(f, j, "reviewer-code")
a = attempt(f, j, c)
brief = f.dir(j) / "attempts" / c.id / "brief.md"
check("the intent is saved before anything is launched, with target, options, commit and brief hash",
      a["state"] == "intent" and a["task"] is None and a["target"]["target"] == "sol" and a["commit"] == f.gated(j)
      and a["options"] == {"reasoningEffort": "medium", "serviceTier": "default"} and len(a["brief_sha256"]) == 64, a)
check("the call to make carries the attempt as its request id, the target and a pointer to the brief",
      c.args["clientRequestId"] == a["id"] and c.args["target"] == {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": a["options"]}
      and str(brief).replace("\\", "/") in c.args["task"] and c.args["isolation"] == "shared" and c.args["mode"] == "async", c.args)
check("the brief on disk names the gated commit and the attempt's own output file", f.gated(j) in brief.read_text(encoding="utf-8")
      and f"attempts/{c.id}/review-code.md" in brief.read_text(encoding="utf-8"))
spawns = [p for p in f.state(j)["provenance"]]
events = lambda jid: [json.loads(x) for x in (f.dir(jid) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
check("one spawn in the provenance and the event log, with the attempt, target, brief hash and the usual hashes",
      len(spawns) == 1 and spawns[0]["t3"]["attempt"] == c.id and spawns[0]["t3"]["brief_sha256"] == a["brief_sha256"]
      and spawns[0]["model"] == "gpt-6.2-sol" and len(spawns[0]["agent_sha256"]) == 64 and len(spawns[0]["config_sha256"]) == 64
      and [e["t3"]["attempt"] for e in events(j) if e["event"] == "spawn"] == [c.id], spawns)

# ---- Interrupted around the launch ------------------------------------------------
r = f.act(COORD, "t3", "dispatch", j, "reviewer-code")
check("an unbound intent isn't launched twice: look in T3 first", r.returncode == 1 and "t3_thread_list" in r.stderr and c.id in r.stderr, said(r))
again = dispatch(f, j, "reviewer-code", "--not-launched")
check("not launched after all: the same call again, for the same attempt", again.args == c.args and len(f.state(j)["attempts"]) == 1)
r = f.act(COORD, "t3", "bind", j, c.id, stdin=c.read("running"))
check("launched but never acknowledged: bound from the child's thread", r.returncode == 0 and state(j, c) == "launched"
      and attempt(f, j, c)["thread"] == c.thread, said(r))
check("binding adds no second spawn", len(f.state(j)["provenance"]) == 1)
r = f.act(COORD, "t3", "dispatch", j, "reviewer-code")
check("a role with an attempt at work isn't dispatched again", r.returncode == 1 and "already has an attempt" in r.stderr, said(r))
r = f.act(COORD, "advance", j, "approve")
check("a job doesn't move while an attempt is open", r.returncode == 1 and "has to wait for: reviewer-code (launched" in r.stderr, said(r))

j2 = jobs[4]
c2 = launch(f, j2, "reviewer-code")
r = f.act(COORD, "t3", "bind", j2, c2.id, stdin=c2.result())
check("the same binding again changes nothing", r.returncode == 0 and state(j2, c2) == "launched", said(r))
j3 = jobs[5]
c3 = dispatch(f, j3, "reviewer-code")
r = f.act(COORD, "t3", "bind", j3, c3.id, stdin=c2.result())
check("another attempt's task can't be bound", r.returncode == 1 and c2.id in r.stderr and state(j3, c3) == "intent", said(r))
r = f.act(COORD, "t3", "bind", j3, c3.id, stdin=c3.result(model="gpt-6-luna"))
check("a task T3 started on another model holds the attempt", state(j3, c3) == "held" and "gpt-6-luna" in attempt(f, j3, c3)["why"], said(r))
r = f.act(COORD, "t3", "discard", j3, c3.id, stdin="wrong target")
check("a held attempt still running can't be discarded, only cancelled", r.returncode == 1 and "cancel it first" in r.stderr, said(r))
f.act(COORD, "t3", "cancel", j3, c3.id); update(j3, c3, c3.result("interrupted"))
check("cancelled and confirmed stopped", state(j3, c3) == "cancelled", attempt(f, j3, c3))
c3 = launch(f, j3, "reviewer-code")
check("then the role runs again as a new attempt, and the old one stays", [x["n"] for x in f.state(j3)["attempts"]] == [1, 2])

# ---- Completion --------------------------------------------------------------------
r = finish(j2, c2)
check("a finished review is taken: checked, put in the round's folder, and read by sync",
      r.returncode == 0 and state(j2, c2) == "completed" and f.state(j2)["reviews"] == {"code": "PASS"}
      and (f.dir(j2) / "round-1/review-code.md").read_text(encoding="utf-8") == PASS and attempt(f, j2, c2)["model_check"] == "match", said(r))
n = len(events(j2))
r = update(j2, c2, c2.result("completed", "gpt-6.2-sol"))
check("a second wake-up for it changes nothing", r.returncode == 0 and "already settled" in r.stdout and len(events(j2)) == n, said(r))
r = f.act(COORD, "t3", "dispatch", j2, "reviewer-code")
check("a round's review isn't run again once it has a verdict", r.returncode == 1 and "already has a verdict" in r.stderr, said(r))
(f.dir(j2) / "round-1/review-code.md").write_text("VERDICT: PASS\n\nedited\n", encoding="utf-8")
r = f.act(COORD, "advance", j2, "approve")
check("a review changed after it was taken doesn't count", r.returncode == 1 and "someone changed it since" in r.stderr, said(r))
(f.dir(j2) / "round-1/review-code.md").write_text(PASS, encoding="utf-8")
check("as it was, the job goes on", f.act(COORD, "advance", j2, "approve").returncode == 0 and f.state(j2)["stage"] == "approve")

r = update(j, c, c.result("running", pendingApproval={"requestId": "r", "kind": "command"}))
check("waiting for an approval is its own state, not a failure", state(j, c) == "waiting-approval", said(r))
r = f.act(COORD, "t3", "status", j)
check("status says who answers it", "the operator answers it in T3 Code" in r.stdout, r.stdout)
update(j, c, c.result("running", hasPendingQuestion=True)); check("so is waiting for an answer", state(j, c) == "waiting-input")
update(j, c, c.result("running")); check("and then it runs again", state(j, c) == "launched")
cut = c.result("completed", "gpt-6.2-sol"); cut.pop("executedModel")
r = update(j, c, cut)
check("a result with a field left out is refused, not read as T3 saying nothing", r.returncode == 1 and "executedModel" in r.stderr
      and state(j, c) == "launched", said(r))
r = update(j, c, {"content": [{"type": "text", "text": json.dumps(c.result("running", hasPendingQuestion=True))}]})
s1 = state(j, c); r = update(j, c, {"content": [], "structuredContent": c.result("running")})
check("a result still in its tool envelope is unwrapped", (s1, state(j, c)) == ("waiting-input", "launched"), said(r))
r = update(j, c, c.result("completed", hasPendingChildRuns=True, workState="waiting_for_children"))
check("a turn that ended with work still going isn't a completion", state(j, c) == "launched", said(r))
r = update(j, c, dict(c.result("running", pendingApproval={"kind": "command"}), taskId="opal.other", childThreadId=None))
check("another attempt's short id is refused", r.returncode == 1 and state(j, c) == "launched", said(r))
short = dict(c.result("running", hasPendingQuestion=True), taskId=c.id); short.pop("childThreadId")
r = update(j, c, short); check("the attempt's own id stands for T3's long ones", state(j, c) == "waiting-input" and attempt(f, j, c)["task"] == c.task
                               and attempt(f, j, c)["thread"] == c.thread, said(r))
long = c.result("running"); long.pop("childThreadId")
r = update(j, c, long); check("so does T3's long task id without the thread's", state(j, c) == "launched", said(r))
r = finish(j, c, executed=None)
check("a run T3 names no model for is taken as unverified", state(j, c) == "completed" and attempt(f, j, c)["model_check"] == "unverified"
      and "(model unverified)" in r.stdout, said(r))

j4 = jobs[6]; c4 = launch(f, j4, "reviewer-code")
r = finish(j4, c4, executed="gpt-6.1-terra")
check("another model than asked for holds the attempt, and its verdict isn't used", state(j4, c4) == "held"
      and f.state(j4)["reviews"] == {"code": "pending"} and not (f.dir(j4) / "round-1/review-code.md").exists(), said(r))
r = f.act(COORD, "advance", j4, "needs-human", "--reviewer-failed")
check("and the job", r.returncode == 1 and "(held" in r.stderr, said(r))
r = f.act(COORD, "t3", "discard", j4, c4.id, stdin="")
check("discarding needs a reason", r.returncode == 1, said(r))
r = f.act(COORD, "t3", "discard", j4, c4.id, stdin="T3 fell back; fixed in its settings")
check("a person's discard frees the role, and doesn't count as a failed try", r.returncode == 0 and state(j4, c4) == "failed"
      and launch(f, j4, "reviewer-code").id != c4.id, said(r))
c = Child({"arguments": {"clientRequestId": "x", "target": {"providerInstanceId": "claudeAgent", "model": "claude-haiku-5-5"}}})
sys.path.insert(0, str(f.repo / "factory/lib"))
import t3
check("a dated model name is its model's, another is not", t3.model_check("claude-haiku-5-5", "claude-haiku-5-5-20261001") == "match"
      and t3.model_check("gpt-6", "gpt-6-luna") == "mismatch" and t3.model_check("gpt-6", None) == "unverified")

# ---- How a shell writes text ----------------------------------------------------------
for n, name, data, ok in [(21, "UTF-8 with a byte-order mark, as Windows PowerShell writes it", b"\xef\xbb\xbf" + PASS.replace("\n", "\r\n").encode(), True),
                          (22, "UTF-16, as its `>` does", PASS.encode("utf-16"), True), (23, "bytes that aren't UTF-8", b"VERDICT: PASS\n\x93x\x94\n", False)]:
    jid = gated(f, str(n)); kid = launch(f, jid, "reviewer-code")
    (f.dir(jid) / "attempts" / kid.id / "review-code.md").write_bytes(data)
    mark = "\ufeff" if ok else ""  # the coordinator's shell does the same to the result it passes on
    r = f.act(COORD, "t3", "update", jid, kid.id, stdin=mark + json.dumps(kid.result("completed", "gpt-6.2-sol")))
    put = f.dir(jid) / "round-1/review-code.md"
    check(f"a review in {name} is {'taken as plain UTF-8' if ok else 'refused, saying so'}",
          (state(jid, kid) == "completed" and put.read_bytes() == PASS.encode() and f.state(jid)["reviews"] == {"code": "PASS"}) if ok
          else state(jid, kid) == "failed" and "UTF-8" in r.stdout and not put.exists(), said(r))

# ---- Nothing usable -------------------------------------------------------------------
j5 = jobs[7]
c5 = launch(f, j5, "reviewer-code")
r = update(j5, c5, c5.result("completed", "gpt-6.2-sol", "All good!"))
check("completed by T3 with no review file is a failed attempt", state(j5, c5) == "failed" and "no review-code.md" in r.stdout, said(r))
c5 = launch(f, j5, "reviewer-code")
check("the next try's brief says why the last one wasn't accepted", "wasn't accepted: it wrote no review-code.md"
      in (f.dir(j5) / "attempts" / c5.id / "brief.md").read_text(encoding="utf-8"))
r = finish(j5, c5, text="Looks fine\n")
check("so is a file with no verdict line, and it isn't put in place", state(j5, c5) == "failed" and f.state(j5)["reviews"] == {"code": "pending"}, said(r))
r = f.act(COORD, "t3", "dispatch", j5, "reviewer-code")
check("two are enough: then the job goes to a person", r.returncode == 1 and "--reviewer-failed" in r.stderr, said(r))
r = f.act(COORD, "advance", j5, "needs-human", "--reviewer-failed")
check("as it does after a native reviewer's respawn", r.returncode == 0 and f.state(j5)["stage"] == "needs-human", said(r))

j6 = jobs[8]; c6 = launch(f, j6, "reviewer-code")
r = update(j6, c6, c6.result("completed", "gpt-6.2-sol", "BLOCKED: git fetch: network is off"))
check("a child that says what stopped it is blocked, in its words", state(j6, c6) == "blocked" and "network is off" in r.stdout, said(r))
f.set_config(lambda x: x.update(t3_role_needs={"reviewer-code": {"skills": ["opal-probe"], "mcp": ["opal"]}}))
c6 = launch(f, j6, "reviewer-code")
write_output(f, j6, c6, "access.json", json.dumps({"skills": {"opal-probe": "not listed"}, "mcp": {"opal": True}}))
r = finish(j6, c6)
check("a missing skill blocks the role by name, though it wrote a verdict", state(j6, c6) == "blocked"
      and "reviewer-code is missing: skill opal-probe: not listed" in r.stdout and f.state(j6)["reviews"] == {"code": "pending"}, said(r))
f.set_config(lambda x: x.pop("t3_role_needs"))
r = update(j3, c3, c3.result("failed"))
check("a task T3 reports as failed is failed", state(j3, c3) == "failed", said(r))

# ---- Another target, only when asked ------------------------------------------------------
jt = jobs[24] = gated(f, "24"); ct = launch(f, jt, "reviewer-code")
r = f.act(COORD, "t3", "retarget", jt, "reviewer-code")
check("no new target under an attempt at work", r.returncode == 1 and "at work" in r.stderr, said(r))
update(jt, ct, ct.result("failed")); f.set_config(lambda x: x.update(t3_default_reviewer="opus"))
ct = launch(f, jt, "reviewer-code")
check("a retry keeps the job's target though config.json changed", ct.args["target"]["model"] == "gpt-6.2-sol")
update(jt, ct, ct.result("completed", "gpt-6.2-sol", "BLOCKED: x"))
stuck = f.act(COORD, "t3", "next", jt).stdout
r = f.act(COORD, "t3", "retarget", jt, "reviewer-code")
check("a blocked agent is offered again once it has another target", stuck.startswith("STOP reviewer-code was blocked")
      and f.act(COORD, "t3", "next", jt).stdout == "DISPATCH reviewer-code\n", stuck)
check("asked to, the job takes the new one, and says both", r.returncode == 0 and "opus (claudeAgent" in r.stdout and "not sol (codex" in r.stdout
      and launch(f, jt, "reviewer-code").args["target"]["model"] == "claude-opus-5-6", said(r))
f.set_config(lambda x: x.update(t3_default_reviewer="sol"))

# ---- What a child may not change ----------------------------------------------------------


def break_it(n, act, undo=lambda: None):
    jid = jobs[n]; child = launch(f, jid, "reviewer-code"); act(jid, child); r = finish(jid, child); undo()
    return state(jid, child), r.stdout + r.stderr, f.state(jid)["reviews"]


tree = lambda jid: Path(f.state(jid)["worktree"])
s, out, rev = break_it(9, lambda jid, c: (tree(jid) / "README.md").write_text("x", encoding="utf-8"))
check("an edit in the worktree holds the review", s == "held" and "the worktree" in out and rev == {"code": "pending"}, (s, out))
s, out, rev = break_it(10, lambda jid, c: f.commit(jid, "stray.txt"))
check("so does a commit", s == "held" and "the worktree" in out, (s, out))
s, out, rev = break_it(11, lambda jid, c: (f.dir(jid) / "round-1/review-security.md").write_text(PASS, encoding="utf-8"))
check("and another lens's review", s == "held" and "review-security.md was added" in out, (s, out))
s, out, rev = break_it(12, lambda jid, c: (f.dir(jid) / "attempts" / c.id / "notes.md").write_text("x", encoding="utf-8"))
check("and a stray file beside its own", s == "held" and "notes.md" in out, (s, out))
skill = f.repo / ".claude/skills/factory/SKILL.md"; was = skill.read_text(encoding="utf-8")
s, out, rev = break_it(13, lambda jid, c: skill.write_text(was + "\nx\n", encoding="utf-8"), lambda: skill.write_text(was, encoding="utf-8"))
check("and a change to the factory itself", s == "held" and "factory's own files" in out, (s, out))

# ---- Cancel, late results, takeover ---------------------------------------------------------
j7 = jobs[14]; c7 = launch(f, j7, "reviewer-code")
r = f.act(COORD, "t3", "cancel", j7, c7.id)
check("cancelling says how, and isn't done until T3 says so", state(j7, c7) == "cancel-requested" and "task_cancel" in r.stdout, said(r))
r = f.act(COORD, "t3", "dispatch", j7, "reviewer-code")
check("no replacement before that", r.returncode == 1 and "cancel-requested" in r.stderr, said(r))
r = finish(j7, c7)
check("a result that arrives after the cancel isn't used", state(j7, c7) == "cancelled" and f.state(j7)["reviews"] == {"code": "pending"}
      and not (f.dir(j7) / "round-1/review-code.md").exists(), said(r))
c8 = launch(f, j7, "reviewer-code")
write_output(f, j7, c7, "review-code.md", "VERDICT: CHANGES\n")  # the cancelled child writes on
finish(j7, c8)
check("a cancelled child's file never becomes its replacement's", state(j7, c8) == "completed" and f.state(j7)["reviews"] == {"code": "PASS"})

j8 = jobs[2]
code, silent = launch(f, j8, "reviewer-code"), launch(f, j8, "reviewer-silent-failures")
finish(j8, code)
check("reviewers run side by side, and one's accepted file doesn't upset the other", state(j8, code) == "completed"
      and state(j8, silent) == "launched" and f.state(j8)["reviews"] == {"code": "PASS", "silent-failures": "pending"})
for thread, who in [(CHILD, "a child"), (OTHER, "another coordinator")]:
    r = [f.act(thread, *a, stdin=silent.result("completed")) for a in (
        ("t3", "update", j8, silent.id), ("t3", "cancel", j8, silent.id), ("t3", "dispatch", j8, "reviewer-silent-failures"),
        ("advance", j8, "approve"), ("lease", "take", "--t3"), ("lease", "release"))]
    check(f"{who} can't settle, cancel, dispatch, advance, or take or release the lease",
          all(x.returncode == 1 for x in r) and state(j8, silent) == "launched", [said(x) for x in r])
before = f.lease.read_text(encoding="utf-8"); f.act(CHILD, "t3", "status"); f.act(CHILD, "sync", j8)
hb = lambda t: json.loads(t)["active"]
check("nor does a child's command count as the coordinator's", hb(before) == hb(f.lease.read_text(encoding="utf-8")))

# the coordinator dies: its heartbeat stops, and two others race for the stale lease
lease = json.loads(before); lease["beat"] = {"token": "gone", "t": lease["heartbeat"]}
f.lease.write_text(json.dumps(lease), encoding="utf-8"); time.sleep(0.6); old_lease()
race = [subprocess.Popen([str(f.repo / "factory/bin/job"), "lease", "take", "--t3"], env=dict(f.env, T3CODE_THREAD_ID=f"race-{i}"),
                         stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) for i in range(6)]
codes = [(p.wait(), i) for i, p in enumerate(race)]
won = [i for code_, i in codes if code_ == 0]
check("of several coordinators taking over at once, one wins", len(won) == 1, codes)
NEW = f"race-{won[0]}"
r = f.act(COORD, "t3", "update", j8, silent.id, stdin=silent.result("completed", "gpt-6.2-sol"))
check("the old coordinator can't settle its task any more", r.returncode == 1 and "doesn't hold the lease" in r.stderr, said(r))
r = f.act(NEW, "t3", "status")
check("the new one is told to read the thread, since task_status refuses it", f"t3_thread_read with threadId {silent.thread}" in r.stdout, r.stdout)
r = f.act(NEW, "t3", "dispatch", j8, "reviewer-silent-failures")
check("and starts nothing before it has read the catalog", r.returncode == 1 and "orchestrator_capabilities" in r.stderr, said(r))
f.act(NEW, "t3", "catalog", stdin=CATALOG)
r = f.act(NEW, "t3", "dispatch", j8, "reviewer-silent-failures")
check("nor a second agent beside the one still running", r.returncode == 1 and "already has an attempt" in r.stderr, said(r))
write_output(f, j8, silent, "review-silent-failures.md", PASS)
r = f.act(NEW, "t3", "update", j8, silent.id, stdin=silent.read("completed", "gpt-6.2-sol", ordinal=1, latest="run:2"))
check("a read that leaves out the latest run isn't gone by", r.returncode == 1 and "read it again" in r.stderr, said(r))
r = f.act(NEW, "t3", "update", j8, silent.id, stdin=silent.read("completed", "gpt-6.2-sol"))
check("the result that was on its way is settled from the thread", state(j8, silent) == "completed"
      and f.state(j8)["reviews"]["silent-failures"] == "PASS", said(r))
r = f.act(NEW, "t3", "dispatch", jobs[15], "reviewer-code"); orphan = Child(json.loads(r.stdout))
old_lease(); f.act(COORD, "lease", "take", "--t3"); f.act(COORD, "t3", "catalog", stdin=CATALOG)
fresh = dispatch(f, jobs[15], "reviewer-code", "--not-launched")
check("an intent another thread left, never launched, is replaced rather than sent under this thread",
      fresh.id != orphan.id and state(jobs[15], orphan) == "cancelled", f.state(jobs[15])["attempts"])

# ---- A round that has passed ---------------------------------------------------------------
j9 = jobs[16]; c9 = launch(f, j9, "reviewer-code")
s = f.state(j9); s.update(stage="merged"); (f.dir(j9) / "job.json").write_text(json.dumps(s), encoding="utf-8")  # merged by hand meanwhile
r = finish(j9, c9)
check("a result for a round that has passed is stale", state(j9, c9) == "stale" and not (f.dir(j9) / "round-1/review-code.md").exists(), said(r))

# ---- Limits and heartbeat ----------------------------------------------------------------------
f.set_config(lambda x: x.update(t3_max_tasks=1))
c10 = next(a for a in f.state(j4)["attempts"] if a["state"] == "launched")
r = f.act(COORD, "t3", "dispatch", jobs[3], "reviewer-code")
check("t3_max_tasks limits what runs at once", r.returncode == 1 and "t3_max_tasks is 1" in r.stderr, said(r))
f.set_config(lambda x: x.update(t3_max_tasks=30))
beat = lambda: json.loads(f.lease.read_text(encoding="utf-8")).get("beat")
c11 = launch(f, jobs[3], "reviewer-code")
check("binding starts the heartbeat", beat() is not None, f.lease.read_text(encoding="utf-8"))
token = beat()["token"]; old_lease(19)
check("which keeps the lease fresh with no command from the coordinator",
      until(lambda: datetime.now(timezone.utc) - datetime.fromisoformat(json.loads(f.lease.read_text(encoding="utf-8"))["heartbeat"].replace("Z", "+00:00")) < timedelta(minutes=1)))
c12 = launch(f, jobs[3], "reviewer-silent-failures")
check("one heartbeat, however many attempts", beat()["token"] == token, beat())
for jid, child, name in [(jobs[3], c11, "review-code.md"), (jobs[3], c12, "review-silent-failures.md")]:
    finish(jid, child, name)
left = [(jid, a) for jid in jobs.values() for a in f.state(jid).get("attempts", []) if a["state"] in t3.OPEN_STATES]
for jid, a in left:
    f.act(COORD, "t3", "cancel", jid, a["id"], *(["--not-launched"] if a["state"] == "intent" else []))
    kid = Child({"arguments": {"clientRequestId": a["id"], "target": a["target"]}})
    f.act(COORD, "t3", "update", jid, a["id"], stdin=kid.result("interrupted"))
check("it ends by itself once no attempt is open", until(lambda: beat() is None), beat())
log = f.repo / "factory/jobs/t3-beat.log"
check("and says why", "no attempt is open" in log.read_text(encoding="utf-8"), log.read_text(encoding="utf-8"))
f.set_config(lambda x: x.update(t3_wait_hours=0.0001))
j10 = jobs[14]; f.act(COORD, "advance", j10, "approve")
stuck = launch(f, jobs[15], "reviewer-code")
check("a coordinator that never comes back loses its heartbeat, so its lease goes stale",
      until(lambda: "nothing from the coordinator" in log.read_text(encoding="utf-8")), log.read_text(encoding="utf-8"))
f.set_config(lambda x: x.pop("t3_wait_hours"))
f.act(COORD, "t3", "cancel", jobs[15], stuck.id); update(jobs[15], stuck, stuck.result("interrupted"))
launch(f, jobs[15], "reviewer-code")
f.act(COORD, "lease", "release")
check("a released lease ends the heartbeat and stays released", until(lambda: "someone else's now" in log.read_text(encoding="utf-8")) and not f.lease.exists())

# ---- Usage, and jobs from before ------------------------------------------------------------------
f.job("sync", j)
s = f.state(j)
check("work only T3 did has an unknown cost, not zero", s["usage_coverage"] == {"status": "unknown", "unmeasured_attempts": 1}, s.get("usage_coverage"))
r = f.job("summary", j)
check("summary says unknown, and what the total leaves out", "  unknown  " in r.stdout and "leaves out 1 T3 Code attempt(s) in 1 job(s)" in r.stdout, r.stdout)
sub = Path(f.env["CLAUDE_CONFIG_DIR"]) / "projects" / __import__("re").sub(r"[^A-Za-z0-9]", "-", str(f.repo)) / "s1/subagents"
sub.mkdir(parents=True)


def transcript(jid, name):
    lines = [{"type": "user", "message": {"content": f"Job folder: {f.dir(jid).as_posix()}/."}},
             {"type": "assistant", "message": {"id": "m1", "model": "claude-opus-5-6", "usage": {"input_tokens": 1000000, "output_tokens": 0}}}]
    (sub / f"agent-{name}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
transcript(j, "a")
f.job("sync", j); s = f.state(j); r = f.job("summary", j)
check("with a native agent's transcript too, the cost is partial", s["usage_coverage"]["status"] == "partial" and s["cost_usd"] == 4.0
      and "1.0M tokens / $4.00 (partial)" in r.stdout, (s["usage_coverage"], r.stdout))
old = gated(f, "20"); transcript(old, "b"); f.job("sync", old); r = f.job("summary", old)
check("a job Claude Code's own agents did reads as before, with no T3 fields", not {"attempts", "usage_coverage", "t3_targets"} & set(f.state(old))
      and "1.0M tokens / $4.00 " in r.stdout and "partial" not in r.stdout and "T3" not in r.stdout, r.stdout)
r = f.act(None, "lease", "take", "--no-watch", claude="s1")
f.pass_reviews(old)
check("and moves on under a Claude Code session's lease", f.act(None, "sync", old, claude="s1").returncode == 0
      and f.act(None, "advance", old, "approve", claude="s1").returncode == 0 and f.state(old)["stage"] == "approve")
check.finish()
