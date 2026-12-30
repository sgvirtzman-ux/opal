"""The spec writer and the approver through T3 Code, on saved jobs: different targets, the spec hold (approved, and
sent back), an approver only after a passing gate and every blocking review, decisions that are missing, malformed
or from an earlier round, a head that moved, a protected path, a files-only job, and interrupted dispatch and retry.
GitHub issues (fake `gh`), git mode."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Checks
from t3_support import COORD, T3Factory, attempt, dispatch, gated, launch, write_output

check = Checks()


def cfg(c):
    c["spec_hold"] = True
    c["agent_models"]["approver"] = {"t3": "sol-deep"}
f = T3Factory("t3-spec-approver", range(1, 30), cfg)
f.env["FACTORY_TEST_BEAT_SECONDS"] = "0.3"
said = lambda r: (r.returncode, r.stdout, r.stderr)
state = lambda jid, c: attempt(f, jid, c)["state"]


def next_(jid):
    r = f.act(COORD, "t3", "next", jid)
    return r.stdout.splitlines() if r.returncode == 0 else [r.stderr]


def do(jid):
    """Do the one RUN line `next` prints, and return where the job is."""
    line, = next_(jid)
    assert line.startswith("RUN factory/bin/job "), line
    r = f.act(COORD, *line.split()[2:])
    assert r.returncode == 0, r.stderr
    return f.state(jid)["stage"]


def end(jid, child, name, text):
    write_output(f, jid, child, name, text)
    return f.act(COORD, "t3", "update", jid, child.id, stdin=child.result("completed", child.args["target"]["model"], text.split("\n")[0]))


def to_spec(issue, deliverable="code"):
    jid, _ = f.accept(issue, "low", deliverable=deliverable)
    f.job("advance", jid, "spec")
    return jid


def brief(jid, child):
    return (f.dir(jid) / "attempts" / child.id / "brief.md").read_text(encoding="utf-8")


def to_approve(issue):
    jid = gated(f, issue)
    f.pass_reviews(jid); f.job("sync", jid); f.job("advance", jid, "approve")
    return jid


a1, s1 = to_approve("1"), to_spec("2")
f.start()
APPROVE = "APPROVE\n\n## Summary\n- meets the spec\n\n## Why\nGood.\n"

# ---- The spec writer -----------------------------------------------------------------------
c = launch(f, s1, "spec-writer")
check("the spec writer runs on its own target", c.args["target"]["model"] == "claude-opus-5-6" and c.args["target"]["options"]["effort"] == "high")
r = f.act(COORD, "advance", s1, "build")
check("the job waits for it", r.returncode == 1 and "has to wait for: spec-writer" in r.stderr, said(r))
r = end(s1, c, "spec.md", "# Add dark mode\n\n## Summary\n- x\n\n## Decisions needed\n1. Which blue?\n")
check("its spec is put in place", state(s1, c) == "completed" and (f.dir(s1) / "spec.md").read_text(encoding="utf-8").startswith("# Add dark mode"), said(r))
check("a spec with decisions is held for the operator, as before", do(s1) == "needs-decision" and next_(s1) == ["DONE needs-decision"])
r = f.act(COORD, "feedback", s1, stdin="Navy.")
check("sent back, it is written again", r.returncode == 0 and f.state(s1)["stage"] == "spec" and next_(s1) == ["DISPATCH spec-writer"], (said(r), next_(s1)))
r = f.act(COORD, "advance", s1, "build")
check("the spec that was sent back can't start a build", r.returncode == 1, said(r))
c2 = launch(f, s1, "spec-writer")
check("with the operator's words and the spec they saw", "feedback-1.md" in brief(s1, c2) and "spec-1.md" in brief(s1, c2) and "sent the spec back" in brief(s1, c2))
end(s1, c2, "spec.md", "# Add dark mode\n\n## Decisions needed\n1. Navy it is; on phones too?\n")
do(s1); r = f.act(COORD, "approve-spec", s1)
check("approved, it goes to build, where the run stops", f.state(s1)["stage"] == "build" and next_(s1)[0].startswith("STOP ") and "builder" in next_(s1)[0], (said(r), next_(s1)))
check("both attempts are kept", [a["state"] for a in f.state(s1)["attempts"]] == ["completed", "completed"])

s2 = to_spec("3")
lost = dispatch(f, s2, "spec-writer")  # the coordinator died right after
r = f.act(COORD, "t3", "dispatch", s2, "spec-writer")
check("an interrupted dispatch is looked up before it is made again", r.returncode == 1 and "t3_thread_list" in r.stderr and next_(s2)[0].startswith("STOP "), said(r))
f.act(COORD, "t3", "bind", s2, lost.id, stdin=lost.read("running"))
r = end(s2, lost, "spec.md", "Here is the spec\n")
check("a spec with no title isn't one", state(s2, lost) == "failed" and next_(s2) == ["DISPATCH spec-writer"], said(r))
c = launch(f, s2, "spec-writer")
end(s2, c, "spec.md", "# A change\n\n## Summary\n- x\n")
check("a spec with nothing to decide goes straight to build", do(s2) == "build")

# ---- The approver ---------------------------------------------------------------------------
early = gated(f, "4")
r = f.act(COORD, "t3", "dispatch", early, "approver")
check("no approver while a review is missing", r.returncode == 1 and "in review" in r.stderr, said(r))
(f.dir(a1) / "decision.md").write_text(APPROVE, encoding="utf-8")
r = f.act(COORD, "merge", a1)
check("an APPROVE nobody's attempt wrote doesn't merge a T3 run's job", r.returncode == 1 and "no accepted result for approve" in r.stderr
      and f.state(a1)["stage"] == "approve", said(r))
c = launch(f, a1, "approver")
check("the approver has its own target, apart from the reviewers'", c.args["target"]["options"]["reasoningEffort"] == "xhigh")
check("and is told the round, the PR and the spec's approval", "Final round: 1." in brief(a1, c) and "PR: none" in brief(a1, c)
      and "Spec approval: none." in brief(a1, c), brief(a1, c)[:1500])
r = f.act(COORD, "t3", "update", a1, c.id, stdin=c.result("completed", "gpt-6.2-sol", "APPROVE"))
check("a reply of APPROVE with no decision.md is nothing", state(a1, c) == "failed" and "no decision.md" in r.stdout, said(r))
c = launch(f, a1, "approver"); end(a1, c, "decision.md", APPROVE)
check("an approval is Opal's to carry out", next_(a1) == [f"RUN factory/bin/job merge {a1}"] and do(a1) == "handoff", f.state(a1)["stage"])
check("three attempts' history would show, two here", [a["state"] for a in f.state(a1)["attempts"]] == ["failed", "completed"])

a2 = to_approve("5"); c = launch(f, a2, "approver"); f.commit(a2, "late.txt")
r = end(a2, c, "decision.md", APPROVE)
check("a head that moved while it decided holds the decision", state(a2, c) == "held" and not (f.dir(a2) / "decision.md").exists(), said(r))
a3 = to_approve("6"); c = launch(f, a3, "approver"); end(a3, c, "decision.md", APPROVE); f.commit(a3, "late.txt")
r = f.act(COORD, "merge", a3)
check("one that moved after it goes to a person, unmerged", f.state(a3)["stage"] == "needs-human", said(r))
a4 = to_approve("7"); f.commit(a4, "late.txt")
r = f.act(COORD, "t3", "dispatch", a4, "approver")
check("one that moved before it starts no approver", r.returncode == 1 and "changed after round 1's gate" in r.stderr, said(r))

a5 = to_approve("8"); c = launch(f, a5, "approver")
end(a5, c, "decision.md", "ESCALATE\n\n## Summary\n- a question\n\n## Why\nIs this wanted?\n")
check("an escalation reaches a person, with the decision", do(a5) == "needs-human" and next_(a5) == ["DONE needs-human"])
f.act(COORD, "feedback", a5, stdin="Yes, go on.")
f.act(COORD, "lease", "release")  # round 2's build and review, by other means
f.commit_and_push(a5, "more.txt", "x\n"); (f.dir(a5) / "build.md").write_text("STATUS: READY\n\n## Summary\n- more\n", encoding="utf-8")
f.job("advance", a5, "gate"); f.bin("gate", a5); f.job("advance", a5, "review"); f.pass_reviews(a5); f.job("sync", a5); f.job("advance", a5, "approve")
f.start()
check("the round before's decision isn't this one's", next_(a5) == ["DISPATCH approver"], next_(a5))
c = launch(f, a5, "approver"); end(a5, c, "decision.md", APPROVE)
check("the new one is", do(a5) == "handoff" and [a["round"] for a in f.state(a5)["attempts"]] == [1, 2])

# ---- A protected path, and a job with only files ------------------------------------------------
f.act(COORD, "lease", "release")
p = to_spec("9"); (f.dir(p) / "spec.md").write_text("# x\n", encoding="utf-8"); f.job("advance", p, "build")
f.commit_and_push(p, "factory/config.json", "{}\n"); (f.dir(p) / "build.md").write_text("STATUS: READY\n\n## Summary\n- x\n", encoding="utf-8")
f.job("advance", p, "gate"); f.bin("gate", p, ok=False)
q = to_spec("10", "files")
f.start()
check("a branch that changes a protected file goes back to build, never to a reviewer", next_(p) == [f"RUN factory/bin/job advance {p} build"], next_(p))
c = launch(f, q, "spec-writer"); end(q, c, "spec.md", "# Fix the data\n")
check("the brief says a files job's folder", "Deliverable: files" in brief(q, c) and do(q) == "build")
f.act(COORD, "lease", "release")
f.write_files(q, {"01-fix.sql": "UPDATE t SET a = 1 WHERE id = 42;\n"})
(f.dir(q) / "build.md").write_text("STATUS: READY\n\n## Summary\n- x\n\n## Deliverables\nRun 01.\n", encoding="utf-8")
f.job("advance", q, "gate"); f.bin("gate", q); f.job("advance", q, "review"); f.pass_reviews(q); f.job("sync", q); f.job("advance", q, "approve")
f.start()
c = launch(f, q, "approver")
(f.dir(q) / "deliverables/01-fix.sql").write_text("DROP TABLE t;\n", encoding="utf-8")
r = end(q, c, "decision.md", APPROVE)
check("an approver that touches the files holds the job", state(q, c) == "held" and "deliverables/01-fix.sql was changed" in r.stdout, said(r))
(f.dir(q) / "deliverables/01-fix.sql").write_text("UPDATE t SET a = 1 WHERE id = 42;\n", encoding="utf-8")
f.act(COORD, "t3", "discard", q, c.id, stdin="put the file back")
c = launch(f, q, "approver"); end(q, c, "decision.md", APPROVE)
check("a files-only job is approved and handed off, never merged", do(q) == "handoff", f.state(q)["stage"])
check.finish()
