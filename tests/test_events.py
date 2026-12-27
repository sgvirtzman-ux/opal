"""The event log, end to end: the lines factory/bin/job appends to
factory/jobs/<job-id>/events.jsonl each time it saves job.json. GitHub mode with
a fake `gh`: a full scenario (a gate FAIL round, a CHANGES round, the merge),
every escalation's cause, feedback, reject, and merged or delivered by hand; a
refused move and `job summary` that write nothing; a log that can't be written,
and one that's missing, empty or cut off part way through a line."""
import json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()
CORE = {"v", "t", "job", "event", "stage", "round", "cost_usd"}
EXTRA = {"created": {"issue_ref", "title", "reopen_of", "split_from", "intake_sha"}, "baseline": {"gate", "reviews"},
         "gate": {"result", "commit"}, "verdict": {"reviewer", "verdict", "advisory"}, "pr": {"number", "url"},
         "stage": {"from", "to", "cause", "feedback", "manual", "reason", "base_sha"},
         "outcome": {"label", "source"}, "reverted": {"sha"}}
# Every top-level key factory/bin/job sets in job.json; the log adds none.
JOB_KEYS = {"id", "issue", "issue_ref", "title", "issue_url", "pr_title_prefix", "pr_link_line", "pr", "pr_url",
            "branch", "repo", "worktree", "stage", "round", "round_limit", "intake", "agents", "gate", "reviews",
            "cost_usd", "tokens", "started", "ended", "reopened", "reopen_of", "refiled_from", "split_from", "split_issues",
            "ticket", "ticket_ref", "ticket_url", "parent", "issue_author", "deliverable", "pushed_head", "merge_sync",
            "merge_submitted", "deliveries", "worktree_left", "put_back", "repo_label", "parked",
            "accept_posted", "splits_noted", "intake_sha", "intake_dirty", "base_sha", "provenance", "reference_patch", "reference_patch_reason", "usage_by_agent", "escalated_head",
            "merged_head", "changed_since_escalation", "reopened_by", "outcome",
            "merged_commits", "reverted", "runtime", "stages", "review_tiers"}
T = re.compile(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z")
OUTCOME = ("outcome", None, None)  # as moves() gives it: a finished job's label, after its stage line
TORN = b'{"v":1,"t":"2026-'
SQL = {"01-add-column.sql": "BEGIN;\nALTER TABLE notary ADD COLUMN region text;\nCOMMIT;\n",
       "02-rollback.sql": "ALTER TABLE notary DROP COLUMN region;\n"}


def github(name, max_rounds, titles):
    """A factory in GitHub mode with its own fake `gh` state. Returns (factory, the state file)."""
    ghdir = workdir(f"{name}-gh")
    state, log = ghdir / "gh_state.json", ghdir / "gh_log.jsonl"
    state.write_text(json.dumps({"issues": {n: {"title": t, "body": "b", "author": "alice", "labels": ["factory"],
                                                "state": "OPEN", "comments": []} for n, t in titles.items()}}))
    log.write_text("")

    def patch(cfg):
        cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}
        cfg["concurrency"] = 50; cfg["max_rounds"] = max_rounds
    return Factory(name, patch, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(state),
                                 "FAKE_GH_LOG": str(log)}), state


def raw(fac, jid):
    p = fac.dir(jid) / "events.jsonl"
    return p.read_bytes() if p.is_file() else None


def parsed(data):
    """Complete lines that parse, as a reader takes them."""
    out = []
    for line in (data or b"").split(b"\n")[:-1]:
        try:
            out.append(json.loads(line))
        except ValueError:
            pass
    return out


def events(fac, jid):
    return parsed(raw(fac, jid))


def logged(fac, jid, *args, **kw):
    """Run `job <args>`; returns its result and the lines it added."""
    n = len(events(fac, jid))
    r = fac.job(*args, **kw)
    return r, events(fac, jid)[n:]


def moves(evs):
    return [(e["event"], e.get("from"), e.get("to")) for e in evs]


def accept(fac, jid, risk="low"):
    (fac.dir(jid) / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: none\nRESCOPED: no\n\n"
                                            "## Summary\n- ok\n\n## Scope\nDo it.\n")
    fac.bin("route", jid)


def to_build(fac, issue, risk="low"):
    jid = fac.job("create", issue).stdout.strip()
    accept(fac, jid, risk)
    fac.job("advance", jid, "spec")
    (fac.dir(jid) / "spec.md").write_text(f"# Job {issue}\n")
    fac.job("advance", jid, "build")
    return jid


def ready(fac, jid, n):
    fac.commit_and_push(jid, f"f{n}.txt", f"{n}\n")
    (fac.dir(jid) / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- adds f{n}.txt\n")


g, gstate = github("events", 3, {str(n): f"Events job {n}" for n in range(1, 12)})
h, _ = github("events-one-round", 1, {"1": "Gate fails on the last round", "2": "Changes on the last round"})
for fac in (g, h):
    # FAIL_GATE makes the checks fail; MOVE_BRANCH makes them commit in the worktree once, as a merge gate runs.
    fac.fail_gate, fac.move_branch = fac.work / "fail-gate", fac.work / "move-branch"
    (fac.repo / "factory/checks.sh").write_text(
        "#!/usr/bin/env bash\nset -euo pipefail\ntest -f README.md\n"
        f'if [ -f "{fac.move_branch}" ]; then rm "{fac.move_branch}"; echo moved > moved.txt; '
        "git add moved.txt; git commit -qm moved; fi\n"
        f'test ! -f "{fac.fail_gate}"\n')


def gate(fac, jid, fail=False):
    if fail:
        fac.fail_gate.write_text("")
    r = fac.bin("gate", jid, ok=False)
    fac.fail_gate.unlink(missing_ok=True)
    assert f"GATE: {'FAIL' if fail else 'PASS'}" in r.stdout, r.stdout + r.stderr
    return r


# ================= a full scenario ==================
print("--- a full scenario: create through the merge, with a gate FAIL round and a CHANGES round")
a = g.job("create", "1").stdout.strip()
ev, st = events(g, a), g.state(a)
c = ev[0] if ev else {}
check("1. job create: exactly one created line (v 1, stage intake, round 0, cost_usd, issue_ref, title), "
      "no reopen_of or split_from",
      len(ev) == 1 and c["event"] == "created" and c["v"] == 1 and c["job"] == a and c["stage"] == "intake"
      and c["round"] == 0 and c["cost_usd"] == st["cost_usd"] and c["issue_ref"] == "#1" and c["title"] == "Events job 1"
      and "reopen_of" not in c and "split_from" not in c and T.fullmatch(c["t"]), ev)
accept(g, a, "medium")  # reviewers: code, and silent-failures (advisory)
check("route (`job agents`) saves job.json and logs nothing", len(events(g, a)) == 1, events(g, a))
_, e1 = logged(g, a, "advance", a, "spec")
(g.dir(a) / "spec.md").write_text("# Events\n")
_, e2 = logged(g, a, "advance", a, "build")
g.commit_and_push(a, "f1.txt", "1\n")

before = raw(g, a)
refused = [g.job("advance", a, "gate", ok=False),  # no build.md yet: unjustified
           g.job("advance", a, "approve", ok=False)]  # build → approve: illegal
all_logs = lambda fac: {p.parent.name: p.read_bytes() for p in (fac.repo / "factory/jobs").glob("*/events.jsonl") if p.is_file()}
logs = all_logs(g)
summary = g.job("summary")
check("6. a refused advance (unjustified, illegal) and job summary leave events.jsonl byte-for-byte unchanged",
      all(r.returncode != 0 for r in refused) and summary.returncode == 0 and raw(g, a) == before and all_logs(g) == logs,
      [r.stderr for r in refused])

(g.dir(a) / "build.md").write_text("STATUS: READY\n\n## Summary\n- adds f1.txt\n")
_, e3 = logged(g, a, "advance", a, "gate")
st = g.state(a)
check("2. intake → spec → build → gate: one stage line each, and build → gate opens the draft PR with a pr line first",
      moves(e1) == [("stage", "intake", "spec")] and moves(e2) == [("stage", "spec", "build")]
      and moves(e3) == [("pr", None, None), ("stage", "build", "gate")]
      and e1[0]["stage"] == "spec" and e2[0]["stage"] == "build" and e2[0]["round"] == 1
      and e3[0]["number"] == st["pr"] == 100 and e3[0]["url"] == st["pr_url"] and e3[0]["stage"] == "build"
      and e3[0]["round"] == 1 and e3[1]["stage"] == "gate", (e1, e2, e3))

gate(g, a, fail=True)
gated = g.gated(a)
_, e = logged(g, a, "advance", a, "build")
check("3. gate FAIL, then advance build: a gate line (FAIL, 7-character commit, stage gate, round 1), "
      "then gate → build in round 2",
      moves(e) == [("gate", None, None), ("stage", "gate", "build")] and e[0]["result"] == "FAIL"
      and e[0]["commit"] == gated[:7] and len(e[0]["commit"]) == 7 and e[0]["stage"] == "gate" and e[0]["round"] == 1
      and e[1]["stage"] == "build" and e[1]["round"] == 2, e)

ready(g, a, 2)
_, e4 = logged(g, a, "advance", a, "gate")
gate(g, a)
gated = g.gated(a)
_, e = logged(g, a, "advance", a, "review")
check("3. a later build → gate (the PR already open): only the stage line",
      moves(e4) == [("stage", "build", "gate")], e4)
check("3. gate PASS, then advance review: a gate line (PASS), then gate → review",
      moves(e) == [("gate", None, None), ("stage", "gate", "review")] and e[0]["result"] == "PASS"
      and e[0]["commit"] == gated[:7] and e[0]["stage"] == "gate" and e[0]["round"] == 2
      and e[1]["stage"] == "review" and e[1]["round"] == 2, e)

rd = g.dir(a) / "round-2"
(rd / "review-silent-failures.md").write_text("VERDICT: PASS\n\n## Summary\n- fine\n")
_, e = logged(g, a, "sync", a)
before = raw(g, a)
g.job("sync", a)
check("4. one new review file, then job sync: exactly one verdict line (reviewer, verdict, advisory a boolean)",
      moves(e) == [("verdict", None, None)] and e[0]["reviewer"] == "silent-failures" and e[0]["verdict"] == "PASS"
      and e[0]["advisory"] is True and e[0]["stage"] == "review" and e[0]["round"] == 2, e)
check("4. a second job sync with nothing new leaves the file's bytes unchanged", raw(g, a) == before)

(rd / "review-code.md").write_text("VERDICT: CHANGES\n\n## Summary\n- rename it\n")
_, e = logged(g, a, "advance", a, "build")
check("5. a CHANGES review never synced, then advance build: its verdict line, then review → build",
      moves(e) == [("verdict", None, None), ("stage", "review", "build")] and e[0]["reviewer"] == "code"
      and e[0]["verdict"] == "CHANGES" and e[0]["advisory"] is False and e[0]["stage"] == "review"
      and e[0]["round"] == 2 and e[1]["round"] == 3, e)

ready(g, a, 3)
g.job("advance", a, "gate")
gate(g, a)
g.job("advance", a, "review")
g.pass_reviews(a)
_, e = logged(g, a, "sync", a)
check("4. job sync with two new review files: a verdict line each, in routing order",
      [(x["reviewer"], x["verdict"], x["advisory"]) for x in e] == [("code", "PASS", False), ("silent-failures", "PASS", True)], e)
g.job("advance", a, "approve")
(g.dir(a) / "decision.md").write_text("APPROVE\n\n## Summary\n- meets the spec\n\n## Why\nGood.\n")
_, e = logged(g, a, "merge", a)
check("9. job merge: approve → merging, then the automatic merging → merged, with no manual",
      moves(e) == [("stage", "approve", "merging"), ("stage", "merging", "merged"), OUTCOME] and "manual" not in e[1]
      and g.state(a)["stage"] == "merged", e)

data, ev, st = raw(g, a), events(g, a), g.state(a)
follows = all(x["from"] == ev[i - 1]["stage"] for i, x in enumerate(ev) if x["event"] == "stage")
check("11. after the full scenario every line parses, each stage line's from is the previous line's stage, "
      "and the last line's stage, round and cost_usd are job.json's",
      len(ev) == data.count(b"\n") and ev[0]["event"] == "created" and follows
      and (ev[-1]["stage"], ev[-1]["round"], ev[-1]["cost_usd"]) == (st["stage"], st["round"], st["cost_usd"]) == ("merged", 3, 0.0),
      [(x["event"], x["stage"], x["round"]) for x in ev])

# ================= the log can't be written ==================
print("--- events.jsonl can't be written")
b = g.job("create", "2").stdout.strip()
p = g.dir(b) / "events.jsonl"
p.unlink(); p.mkdir()
accept(g, b)
r = g.job("advance", b, "spec", ok=False)
check("7. events.jsonl a directory: a legal advance exits 0, warns `job: warning: <job-id>: event log: ...` "
      "on stderr, and job.json has the new stage",
      r.returncode == 0 and f"job: warning: {b}: event log: " in r.stderr and g.state(b)["stage"] == "spec"
      and f"{b}: spec (round 0)" in r.stdout, (r.returncode, r.stdout, r.stderr))
p.rmdir()
_, e = logged(g, b, "sync", b)
check("10. the log deleted: even a save that changes nothing logged writes a baseline line",
      moves(e) == [("baseline", None, None)] and e[0]["stage"] == "spec" and e[0]["round"] == 0, e)

# ================= escalations ==================
print("--- each escalation's cause")
j = to_build(g, "3")
st = g.state(j)
(g.dir(j) / "events.jsonl").write_bytes(b"")
(g.dir(j) / "build.md").write_text("STATUS: BLOCKED\n\n# Build\n\n## Blocked\nSECRET-BLOCKED-REASON: the spec contradicts itself.\n")
_, e = logged(g, j, "advance", j, "needs-human")
check("10. events.jsonl empty: the next save's first line is a baseline (the pre-save stage, round, cost_usd, gate "
      "and reviews), then that save's lines",
      moves(e) == [("baseline", None, None), ("stage", "build", "needs-human")]
      and (e[0]["stage"], e[0]["round"], e[0]["cost_usd"], e[0]["gate"], e[0]["reviews"])
      == ("build", 1, st["cost_usd"], None, {}), e)
check("8. builder blocked → cause builder-blocked", e[-1].get("cause") == "builder-blocked", e)
r, e = logged(g, j, "feedback", j, stdin="Take the second reading.\n")
check("9. job feedback from needs-human: needs-human → build with feedback the file it reported",
      moves(e) == [("stage", "needs-human", "build")] and e[0]["feedback"] == "feedback-1.md"
      and f"{j}: feedback-1.md, round 2" in r.stdout and not {"cause", "manual"} & set(e[0]), (e, r.stdout))

j = g.to_review("4", "Commit in review", "c4.txt")
g.commit(j, "c4b.txt")
with (g.dir(j) / "events.jsonl").open("ab") as fh:
    fh.write(TORN)  # a line cut off mid-write
_, e = logged(g, j, "advance", j, "needs-human")
data = raw(g, j)
tail = data.split(TORN + b"\n", 1)[-1]
check("13. a cut-off last line gets a \\n before the next save's lines, which each parse on their own line",
      TORN + b"\n{" in data and data.endswith(b"\n") and len(parsed(tail)) == tail.count(b"\n") == len(e) == 1, data[-400:])
check("8. a commit after the gate, then advance review needs-human → cause off-gated-commit",
      moves(e) == [("stage", "review", "needs-human")] and e[0].get("cause") == "off-gated-commit", e)

j = g.to_handoff_ready("5", "Commit after approval", "c5.txt")
g.commit(j, "c5b.txt")
_, e = logged(g, j, "merge", j)
check("8. a commit after approval, then job merge → cause off-gated-commit",
      moves(e) == [("stage", "approve", "merging"), ("stage", "merging", "needs-human")]
      and e[1].get("cause") == "off-gated-commit" and "Nothing was synced" in (g.dir(j) / "decision.md").read_text(), e)
r, e = logged(g, j, "merged", j)
check("9. job merged: a stage line with manual true, and no outcome line, since the escalated job's PR never merged",
      moves(e) == [("stage", "needs-human", "merged")] and e[0].get("manual") is True, (e, r.stderr))

j = g.to_handoff_ready("6", "Moves in the merge gate", "c6.txt")
g.move_branch.write_text("")
_, e = logged(g, j, "merge", j)
check("8. the branch moving while the merge checks run → cause off-gated-commit",
      moves(e) == [("stage", "approve", "merging"), ("stage", "merging", "needs-human")]
      and e[1].get("cause") == "off-gated-commit" and not g.move_branch.exists()
      and "changed while the merge checks ran" in (g.dir(j) / "decision.md").read_text(), e)

j = g.to_review("7", "Approver escalates", "c7.txt")
st = g.state(j)
(g.dir(j) / "events.jsonl").unlink()
_, e = logged(g, j, "advance", j, "approve")
check("10. events.jsonl deleted: the next save's first line is a baseline (the pre-save stage, round, cost_usd, gate "
      "and reviews), then that save's lines",
      moves(e) == [("baseline", None, None), ("stage", "review", "approve")]
      and (e[0]["stage"], e[0]["round"], e[0]["cost_usd"], e[0]["gate"], e[0]["reviews"])
      == ("review", 1, st["cost_usd"], "PASS", {"code": "PASS"}), e)
(g.dir(j) / "decision.md").write_text("ESCALATE\n\n## Summary\n- SECRET-APPROVER-QUESTION about the product\n")
_, e = logged(g, j, "advance", j, "needs-human")
check("8. decision.md ESCALATE, then approve → needs-human → cause approver",
      moves(e) == [("stage", "approve", "needs-human")] and e[0].get("cause") == "approver", e)
_, e = logged(g, j, "reject", j, stdin="Not now.\n")
check("9. job reject: a stage line to rejected with no cause, feedback or manual",
      moves(e) == [("stage", "needs-human", "rejected"), OUTCOME] and set(e[0]) == CORE | {"from", "to"}, e)

j = g.to_handoff_ready("8", "Conflict", "c8.txt")
g.team_commit_on_main("c8.txt")
_, e = logged(g, j, "merge", j)
check("8. a merge conflict in job merge → cause merge-failed",
      moves(e) == [("stage", "approve", "merging"), ("stage", "merging", "needs-human")]
      and e[1].get("cause") == "merge-failed" and "conflicts with main" in (g.dir(j) / "decision.md").read_text(), e)

j = to_build(h, "1")
ready(h, j, 1)
h.job("advance", j, "gate")
gate(h, j, fail=True)
_, e = logged(h, j, "advance", j, "needs-human")
check("8. the gate failing on the last round → a gate line (FAIL), then cause gate-failed",
      moves(e) == [("gate", None, None), ("stage", "gate", "needs-human")] and e[0]["result"] == "FAIL"
      and e[1].get("cause") == "gate-failed", e)

j = h.to_review("2", "Changes on the last round", "h2.txt")
(h.dir(j) / "round-1" / "review-code.md").write_text("VERDICT: CHANGES\n\n## Summary\n- not yet\n")
_, e = logged(h, j, "advance", j, "needs-human")
check("8. CHANGES on the last round (max_rounds 1) → its verdict line, then cause rounds-exhausted",
      moves(e) == [("verdict", None, None), ("stage", "review", "needs-human")] and e[0]["verdict"] == "CHANGES"
      and e[1].get("cause") == "rounds-exhausted", e)

j = to_build(g, "11", "medium")  # reviewers: code, and silent-failures (advisory)
ready(g, j, 11)
g.job("advance", j, "gate")
gate(g, j)
g.job("advance", j, "review")
(g.dir(j) / "round-1" / "review-code.md").write_text("I looked and it seems fine.\n")
_, e = logged(g, j, "advance", j, "needs-human", "--reviewer-failed")
check("8. a review with no verdict line and one missing, then advance needs-human --reviewer-failed → the invalid "
      "verdict line, then cause reviewer-failed",
      moves(e) == [("verdict", None, None), ("stage", "review", "needs-human")] and e[0]["reviewer"] == "code"
      and e[0]["verdict"] == "invalid" and e[1].get("cause") == "reviewer-failed", e)
r, e = logged(g, j, "feedback", j, stdin="Try the reviews again.\n")
check("9. job feedback after a reviewer-failed escalation: needs-human → build in the next round",
      moves(e) == [("stage", "needs-human", "build")] and e[0]["feedback"] == "feedback-1.md" and e[0]["round"] == 2
      and g.state(j)["round"] == 2 and "cause" not in e[0], (e, r.stdout, r.stderr))

# ================= files jobs: delivered by hand, feedback from the ticket ==================
print("--- files jobs: delivered by hand, feedback --from-issue from handoff")
j = g.to_files_approved("9", "Delivered by hand", SQL)
_, e = logged(g, j, "merge", j)
check("files job merge: approve → merging → handoff",
      moves(e) == [("stage", "approve", "merging"), ("stage", "merging", "handoff")], e)
_, e = logged(g, j, "delivered", j)
check("9. job delivered: a stage line with manual true",
      moves(e) == [("stage", "handoff", "delivered"), OUTCOME] and e[0].get("manual") is True, e)

j = g.to_files_approved("10", "Feedback from the ticket", SQL)
g.job("merge", j)
S = json.loads(gstate.read_text())
S["issues"]["10"]["comments"].append({"author": {"login": "alice"}, "body": "Rename the column.",
                                      "createdAt": "2026-11-28T00:00:00Z"})
gstate.write_text(json.dumps(S))
r, e = logged(g, j, "feedback", j, "--from-issue")
check("9. job feedback --from-issue from handoff: handoff → build with feedback the file it reported",
      moves(e) == [("stage", "handoff", "build")] and e[0]["feedback"] == "feedback-1.md"
      and f"{j}: feedback-1.md" in r.stdout, (e, r.stdout, r.stderr))

# ================= every line, every job ==================
print("--- every line of every job")
bad_bytes, bad_keys, leaked, unparsed = [], [], [], []
for fac in (g, h):
    for d in sorted((fac.repo / "factory/jobs").iterdir()):
        data = raw(fac, d.name)
        if data is None:
            continue
        if b"\r" in data or not data.endswith(b"\n"):
            bad_bytes.append(d.name)
        for line in data.split(b"\n")[:-1]:
            if line == TORN:
                continue
            try:
                x = json.loads(line)
            except ValueError:
                unparsed.append((d.name, line))
                continue
            if not CORE <= set(x) <= CORE | EXTRA.get(x["event"], set()) or x["v"] != 1 or not T.fullmatch(x["t"]):
                bad_keys.append(x)
        text = data.decode("utf-8")
        if (d / "decision.md").exists():
            words = [l for l in (d / "decision.md").read_text().splitlines()
                     if len(l) > 12 and l not in {"ESCALATE", "APPROVE"} and not l.startswith("#")]
            leaked += [(d.name, w) for w in words if w in text]
        leaked += [(d.name, s) for s in ("SECRET-", "builder is blocked", "conflicts with") if s in text]
check("12. no line has a \\r, every line ends in \\n, and every line but the cut-off one parses",
      not bad_bytes and not unparsed, (bad_bytes, unparsed))
check("12. every line has the core fields and only its event's extra fields", not bad_keys, bad_keys)
check("12. no line holds decision.md's escalation text", not leaked, leaked)
keys = {k for fac in (g, h) for p in (fac.repo / "factory/jobs").glob("*/job.json") for k in json.loads(p.read_text())}
check("14. no job.json gained a key for the note, the queue or the log", keys <= JOB_KEYS, keys - JOB_KEYS)

check.finish()
