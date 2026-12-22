"""Parked jobs: a job whose ticket was closed or lost the queue label gives up its slot, keeps its
work and goes back to the stage it was parked from once the ticket is back. The same walk on GitHub
(fake `gh`), Jira and Linear in git mode: parking at a stage boundary (`job advance`), in the sweep that
starts a run (`job queue --park`), the resume through the slot check, a ticket the listing leaves out, a
ticket that can't be read, and a reject. Then once each: merges that win over parking, `job merge`, the
watcher, and a job tracked on a sub-task."""
import json, os, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, minimal_path, workdir
import fake_jira as fj
import fake_linear as fl
from pipeline import Factory

check = Checks()
NO_PROXY = {"NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1"}
DESC = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}
BOUNDARY = "parks at its next stage boundary, or when the next /factory run starts"


class GitHub:
    """Tickets as a person changes them, and the fake's switches: leave one out of the listing, fail its fetch."""
    name, ids = "github", ("51", "52", "53")

    def __init__(self, label="park"):
        d = workdir(f"fake-gh-{label}")
        self.state, self.log = d / "gh_state.json", d / "gh_log.jsonl"
        self.state.write_text(json.dumps({"issues": {}}), encoding="utf-8")
        self.log.write_text("", encoding="utf-8")
        self.env = {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(self.state),
                    "FAKE_GH_LOG": str(self.log)}

    def config(self, cfg):
        cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}

    def edit(self, change):
        st = json.loads(self.state.read_text(encoding="utf-8"))
        change(st)
        self.state.write_text(json.dumps(st), encoding="utf-8")

    def issue(self, n):
        return json.loads(self.state.read_text(encoding="utf-8"))["issues"][n]

    def add(self, n, title):
        self.edit(lambda st: st["issues"].update({n: {"title": title, "body": "b", "author": "alice", "labels": ["factory"],
                                                      "state": "OPEN", "comments": []}}))

    def label(self, n, on):
        self.edit(lambda st: st["issues"][n].update(labels=["factory"] if on else []))

    def close(self, n): self.edit(lambda st: st["issues"][n].update(state="CLOSED"))
    def reopen(self, n): self.edit(lambda st: st["issues"][n].update(state="OPEN", stateReason="REOPENED"))
    def unlist(self, n, on): self.edit(lambda st: st.update(unlisted=[int(n)] if on else []))
    def fail(self, n, on): self.edit(lambda st: st.update(issue_view_fails=[int(n)] if on else []))
    def garble(self, n, how): self.edit(lambda st: st.update(issue_view_garbled=[int(n)] if how else []))
    def labels(self, n): return self.issue(n)["labels"]
    def said(self, n): return json.dumps(self.issue(n)["comments"])
    def snapshot(self): return json.loads(self.state.read_text(encoding="utf-8"))
    def calls(self): return [json.loads(l) for l in self.log.read_text(encoding="utf-8").splitlines()]
    def stop(self): pass


class Jira:
    name, ids = "jira", ("PROJ-51", "PROJ-52", "PROJ-53")
    env = {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token", "PATH": minimal_path(), **NO_PROXY}

    def __init__(self, **tracker):
        self.srv, self.tracker = fj.serve(), tracker
        self.I = fj.STATE["issues"]
        self.I.clear()

    def config(self, cfg):
        cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{self.srv.server_port}", "project": "PROJ",
                          "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready",
                          **self.tracker}
        cfg["codehost"] = {"type": "git"}

    def add(self, n, title):
        self.I[n] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": DESC, "comments": []}

    def label(self, n, on): self.I[n]["labels"] = ["factory"] if on else []
    def close(self, n): self.I[n]["status"] = "Done"
    def reopen(self, n): self.I[n]["status"] = "In Progress"
    def unlist(self, n, on): fj.STATE["unlisted"] = [n] if on else []
    def fail(self, n, on, **answer):
        fj.STATE["faults"] = [{"method": "GET", "path": f"/rest/api/3/issue/{n}", "always": True, **answer}] if on else []
    def garble(self, n, how): self.fail(n, how, answer=how)
    def labels(self, n): return self.I[n]["labels"]
    def said(self, n): return json.dumps(self.I[n]["comments"])
    def snapshot(self): return json.loads(json.dumps(self.I))
    def stop(self): self.srv.shutdown()


class Linear:
    name, ids = "linear", ("ENG-51", "ENG-52", "ENG-53")
    env = {"LINEAR_API_KEY": fl.KEY, "PATH": minimal_path(), **NO_PROXY}

    def __init__(self, **tracker):
        self.srv, self.tracker = fl.serve(), tracker
        self.I = fl.STATE["issues"]

    def config(self, cfg):
        cfg["tracker"] = {"type": "linear", "team": "ENG", "api_url": f"http://127.0.0.1:{self.srv.server_port}/graphql",
                          "ready_status": "Todo", "start_status": "In Progress", "merged_status": "In Review",
                          **self.tracker}
        cfg["codehost"] = {"type": "git"}

    def add(self, n, title): fl.add_issue(n, title)
    def label(self, n, on): self.I[n]["labels"] = ["factory"] if on else []
    def close(self, n): self.I[n]["state"] = "Done"
    def reopen(self, n): self.I[n]["state"] = "In Progress"
    def unlist(self, n, on): fl.STATE["unlisted"] = [n] if on else []
    def fail(self, n, on, **answer):
        fl.STATE["faults"] = [{"op": "FactoryIssue", "id": n, "always": True, **answer}] if on else []
    def garble(self, n, how): self.fail(n, how, answer=how)
    def labels(self, n): return self.I[n]["labels"]
    def said(self, n): return json.dumps(self.I[n]["comments"])
    def snapshot(self): return json.loads(json.dumps(self.I))
    def stop(self): self.srv.shutdown()


def factory(t, concurrency=1, name=None):
    def patch(cfg):
        t.config(cfg)
        cfg["concurrency"] = concurrency
    return Factory(name or f"park-{t.name}", patch, t.env)


def set_config(f, **keys):
    path = f.repo / "factory/config.json"
    path.write_text(json.dumps({**json.loads(path.read_text(encoding="utf-8")), **keys}, indent=2), encoding="utf-8")


def to_build(f, issue, filename):
    """create → intake ACCEPT → spec → build, with a commit pushed and build.md READY. Returns the job id."""
    jid = f.job("create", issue).stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n"
                                 "## Scope\nDo it.\n", encoding="utf-8")
    f.bin("route", jid)
    f.job("advance", jid, "spec")
    (d / "spec.md").write_text(f"# {filename}\n", encoding="utf-8")
    f.job("advance", jid, "build")
    f.commit_and_push(jid, filename, "first\n")
    (d / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- adds {filename}\n", encoding="utf-8")
    return jid


def ask_author(f, jid):
    """intake → needs-info: a job that waits, and holds no slot."""
    (f.dir(jid) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- unclear\n\n## Questions\n1. Which?\n", encoding="utf-8")
    return f.job("advance", jid, "needs-info", ok=False)


def gate(f, jid):
    r = f.bin("gate", jid, ok=False)
    assert "GATE: PASS" in r.stdout, r.stdout + r.stderr


def work(f, jid):
    """Everything parking must leave alone: the job's files, its worktree's HEAD and status, its branch on origin."""
    d, wt = f.dir(jid), f.state(jid)["worktree"]
    files = {str(p.relative_to(d)): p.read_bytes() for p in d.rglob("*")
             if p.is_file() and p.name not in {"job.json", "events.jsonl", ".lock"}}
    return files, f.head(jid), f.git("status", "--porcelain", cwd=wt), f.origin_head(f.state(jid)["branch"])


def stage_lines(f, jid):
    evs = [json.loads(l) for l in (f.dir(jid) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
    return [e for e in evs if e["event"] == "stage"]


def without(state, *keys):
    return {k: v for k, v in state.items() if k not in keys}


def lines(r):
    return r.stdout.splitlines()


def walk(t):
    print(f"--- {t.name}: a job whose ticket leaves the queue")
    A, B, C = t.ids
    f = factory(t)
    q = lambda *a, **k: f.job(*a, ok=False, **k)
    say = lambda what: f"{t.name}: {what}"
    for n, title in ((A, "First"), (B, "Second")):
        t.add(n, title)
    a = to_build(f, A, "a.txt")

    # ---- The label comes off: the slot is released at the next boundary, and nothing else changes.
    t.label(A, False)
    before, kept, tracked = f.state(a), work(f, a), t.snapshot()
    r = q("create", B)
    check(say("the label off, the running job still holds the only slot"), r.returncode != 0 and "concurrency 1 reached" in r.stderr, r.stderr)
    p, s, k = q("queue"), q("queue", "--startable"), q("queue", "--peek")
    row = f"{A}\t{a}\tbuild\tlabel removed; {BOUNDARY}"
    check(say("plain queue, --startable and --peek report it and park nothing"),
          f"skip\t{row}" in lines(p) and s.stdout == "" and lines(k) == [f"closed?\t{row}"] and f.state(a) == before,
          (p.stdout, s.stdout, k.stdout))
    r1, r2, r3 = q("advance", a, "approve"), q("advance", a, "parked"), q("reject", a, stdin="No.\n")
    check(say("an illegal move, a move to parked by hand and a reject are refused, and the job isn't parked"),
          r1.returncode and "build → approve is not a legal transition" in r1.stderr and r2.returncode and "parks a job" in r2.stderr
          and r3.returncode and "is in build, not needs-info, needs-decision, needs-human, handoff or parked" in r3.stderr
          and f.state(a) == before, (r1.stderr, r2.stderr, r3.stderr))
    r = q("advance", a, "gate")
    st = f.state(a)
    check(say("job advance parks it instead of moving it, says so and exits 0"),
          r.returncode == 0 and r.stdout == f"{a}: parked (round 1): label removed; resumes from build\n" and st["stage"] == "parked", (r.stdout, r.stderr))
    check(say("job.json holds the stage, the reason and the time, and changes nowhere else"),
          set(st["parked"]) == {"stage", "reason", "at"} and st["parked"]["stage"] == "build" and st["parked"]["reason"] == "label removed"
          and st["ended"] and without(st, "stage", "ended", "parked") == without(before, "stage", "ended"), st)
    check(say("its files, worktree and branch are as they were, and nothing was written to the tracker or opened on the host"),
          work(f, a) == kept and t.snapshot() == tracked)
    ev = stage_lines(f, a)[-1]
    check(say("one stage line in events.jsonl, with the reason"), (ev["from"], ev["to"], ev["reason"]) == ("build", "parked", "label removed")
          and [e["to"] for e in stage_lines(f, a)].count("parked") == 1, ev)
    s, p = q("queue", "--startable"), q("queue")
    check(say("the waiting ticket is `new` now; the parked job is a skip row that says how to bring it back"),
          s.stdout == f"new\t{B}\t-\t-\tSecond\n" and f"skip\t{A}\t{a}\tparked\tlabel removed; resumes from build: restore the `factory` label, "
          "or reject it with /factory" in lines(p), (s.stdout, p.stdout))
    b = q("create", B).stdout.strip()
    check(say("and job create takes the slot"), b and f.state(b)["stage"] == "intake", b)

    # ---- The label comes back while the other job runs: the limit holds.
    t.label(A, True)
    p, s, r = q("queue"), q("queue", "--startable"), q("advance", a, "build")
    check(say("eligible again with every slot busy: hold, nothing startable, and the resume is refused"),
          f"hold\t{A}\t{a}\tparked\tconcurrency 1 reached" in lines(p) and s.stdout == "" and r.returncode != 0
          and "concurrency 1 reached" in r.stderr and f.state(a) == st, (p.stdout, s.stdout, r.stderr))
    ask_author(f, b)
    row = f"resume\t{A}\t{a}\tparked\teligible again: resumes from build"
    p, s, k = q("queue"), q("queue", "--startable"), q("queue", "--peek")
    check(say("once the other job waits, it's a resume row naming the stage, in every mode"),
          lines(p)[0] == row and lines(s) == lines(k) == [row], (p.stdout, s.stdout, k.stdout))
    r = q("advance", a, "gate")
    check(say("a resume to another stage is refused, naming the right one"), r.returncode != 0 and "was parked from build" in r.stderr
          and f.state(a) == st, r.stderr)
    tracked = t.snapshot()
    r = q("advance", a, "build")
    check(say("the resume puts the same job back in its stage and round, with no parked key and nothing else changed"),
          r.returncode == 0 and r.stdout == f"{a}: build (round 1)\n" and f.state(a) == before and work(f, a) == kept
          and t.snapshot() == tracked, (r.stdout, r.stderr))

    # ---- The ticket is closed, and no agent is on the job: the sweep that starts a run parks it.
    t.add(C, "Third")
    t.close(A)
    r = q("queue", "--park")
    check(say("queue --park parks it and shows the work that fits now, in one output"),
          r.returncode == 0 and f.state(a)["stage"] == "parked" and f.state(a)["parked"]["reason"] == "ticket closed"
          and f"new\t{C}\t-\t-\tThird" in lines(r) and f"skip\t{A}\t{a}\tparked\tticket closed; resumes from build: reopen the ticket, "
          "or reject it with /factory" in lines(r), (r.stdout, r.stderr))
    check(say("and leaves its work alone"), work(f, a) == kept)
    st = f.state(a)
    t.label(A, False)
    r = q("advance", a, "build")
    check(say("closed and unlabeled: the queue asks for both back, and the resume is refused"),
          "ticket closed; resumes from build: reopen the ticket and restore the `factory` label, or" in q("queue").stdout
          and r.returncode != 0 and "stays parked" in r.stderr and f.state(a) == st, r.stderr)
    t.label(A, True); t.fail(A, True)
    p, r = q("queue", "--park"), q("advance", a, "build")
    check(say("a parked job whose ticket can't be read keeps its skip row, from the recorded reason, and can't resume"),
          p.returncode == 0 and "\tparked\tticket closed; resumes from build: reopen the ticket, or" in p.stdout
          and p.stderr.count(f"job: warning: {a}: ") == 1 and r.returncode != 0 and "stays parked" in r.stderr and f.state(a) == st,
          (p.stdout, p.stderr, r.stderr))
    t.fail(A, False); t.reopen(A); t.unlist(A, True)
    p = q("queue")
    check(say("open and labeled again but missing from the listing: still a resume row"), lines(p)[0] == row, p.stdout)
    q("advance", a, "build")

    # ---- A running job whose open, labeled ticket the listing leaves out.
    before = f.state(a)
    p, k, s = q("queue"), q("queue", "--peek"), q("queue", "--park")
    want = f"resume\t{A}\t{a}\tbuild\tround 1"
    check(say("eligible but unlisted: the usual resume row, no closed? row, not parked, and it keeps its slot"),
          before["stage"] == "build" and lines(p)[0] == want == lines(s)[0] and k.stdout == "" and f"hold\t{C}\t" in s.stdout
          and f.state(a) == before and not p.stderr, (p.stdout, k.stdout, s.stdout, p.stderr))
    r = q("advance", a, "gate")
    check(say("eligible but unlisted: job advance moves it"), r.stdout == f"{a}: gate (round 1)\n" and not r.stderr, (r.stdout, r.stderr))
    t.unlist(A, False)

    # ---- A ticket that can't be read never parks a job.
    gate(f, a)
    t.label(A, False); t.fail(A, True)
    raw = (f.dir(a) / "job.json").read_bytes()
    p, r = q("queue", "--park"), q("create", C)
    check(say("the lookup fails: --park exits 0, warns once naming the job, and job.json and the slot stay as they are"),
          p.returncode == 0 and len([l for l in p.stderr.splitlines() if l.startswith(f"job: warning: {a}: ")]) == 1 == len(p.stderr.splitlines())
          and f"resume\t{A}\t{a}\tgate\tround 1" in lines(p) and (f.dir(a) / "job.json").read_bytes() == raw
          and "concurrency 1 reached" in r.stderr, (p.stdout, p.stderr, r.stderr))
    r = q("advance", a, "review")
    check(say("the lookup fails: job advance warns and makes the move"), r.returncode == 0 and r.stdout == f"{a}: review (round 1)\n"
          and f"job: warning: {a}: " in r.stderr, (r.stdout, r.stderr))
    t.fail(A, False)

    # ---- Closed instead of unlabeled, at a boundary: the same.
    t.label(A, True); t.close(A)
    worktree = Path(f.state(a)["worktree"])
    held = q("create", C)
    r, s = q("advance", a, "approve"), q("queue", "--startable")
    check(say("the ticket closed: job advance parks it from review, with the review still out, and frees the slot"),
          held.returncode != 0 and "concurrency 1 reached" in held.stderr and r.returncode == 0
          and r.stdout == f"{a}: parked (round 1): ticket closed; resumes from review\n" and worktree.exists()
          and s.stdout == f"new\t{C}\t-\t-\tThird\n" and q("create", C).returncode == 0, (held.stderr, r.stdout, r.stderr, s.stdout))

    # ---- A reject is a person's call, and takes a parked job.
    r = q("reject", a, stdin="Not needed any more.\n")
    st = f.state(a)
    check(say("job reject takes a parked job: the reason on the ticket, no queue label, the worktree gone, no parked key"),
          r.returncode == 0 and st["stage"] == "rejected" and "parked" not in st and "Not needed any more." in t.said(A)
          and "factory" not in t.labels(A) and not worktree.exists() and not r.stderr, (r.stdout, r.stderr))
    return f


def broken_answers(t):
    """An answer cut short, or that isn't JSON, is a ticket that can't be read: the job keeps its slot and moves on."""
    A, B = t.ids[:2]
    f = factory(t, name=f"park-broken-{t.name}")
    q = lambda *a, **k: f.job(*a, ok=False, **k)
    t.add(A, "First"); t.add(B, "Second")
    a = to_build(f, A, "a.txt")
    t.label(A, False)
    for how, move, stage in (("truncated", "gate", "build"), ("garbled", "review", "gate")):
        t.garble(A, how)
        raw = (f.dir(a) / "job.json").read_bytes()
        p, r = q("queue", "--park"), q("create", B)
        same = (f.dir(a) / "job.json").read_bytes() == raw
        if stage == "gate":
            gate(f, a)
        m = q("advance", a, move)
        check(f"{t.name}: a {how} answer about the ticket: queue --park exits 0 with one warning and leaves the job and its slot",
              p.returncode == 0 and f"resume\t{A}\t{a}\t{stage}\tround 1" in lines(p) and same and "concurrency 1 reached" in r.stderr
              and p.stderr.startswith(f"job: warning: {a}: ") and len(p.stderr.splitlines()) == 1, (p.stdout, p.stderr, r.stderr))
        check(f"{t.name}: ... and job advance warns and makes the move", m.returncode == 0 and m.stdout == f"{a}: {move} (round 1)\n"
              and m.stderr.startswith(f"job: warning: {a}: ") and "Traceback" not in m.stderr, (m.stdout, m.stderr))
    t.garble(A, None)


def rejected_before_the_gate(t):
    """Pushed, then parked before the first gate, so no PR or pushed_head is on record: a reject still deletes the
    branch on origin, but only while it holds nothing but this job's own commits."""
    f = factory(t, concurrency=5, name=f"park-unrecorded-{t.name}")
    q = lambda *a, **k: f.job(*a, ok=False, **k)

    def parked(n, change=None):
        t.add(n, f"Ticket {n}")
        j = to_build(f, n, "a.txt")
        if change:
            change(j)
        t.label(n, False)
        q("advance", j, "gate")
        st = f.state(j)
        assert st["stage"] == "parked" and not st["pr"] and "pushed_head" not in st, st
        return j, st["branch"]

    def teammate_pushes(j):
        branch = f.state(j)["branch"]
        f.git("fetch", "-q", "origin", cwd=f.team); f.git("checkout", "-q", "-B", "theirs", f"origin/{branch}", cwd=f.team)
        f.git("commit", "-q", "--allow-empty", "-m", "theirs", cwd=f.team); f.git("push", "-q", "origin", f"theirs:{branch}", cwd=f.team)

    j, branch = parked(t.ids[0])
    on_origin = f.remote_has(branch)
    r = q("reject", j, stdin="No.\n")
    check(f"{t.name}: pushed, parked before the first gate, rejected: the branch goes from origin and here, with no warning",
          on_origin and r.returncode == 0 and f.state(j)["stage"] == "rejected" and not f.remote_has(branch)
          and not f.git("branch", "--list", branch).strip() and not r.stderr, (r.stdout, r.stderr))
    j, branch = parked(t.ids[1], teammate_pushes)
    theirs = f.origin_head(branch)
    r = q("reject", j, stdin="No.\n")
    check(f"{t.name}: someone else pushed to it since: the job is rejected, the branch is left where it is, and a warning says so",
          r.returncode == 0 and f.state(j)["stage"] == "rejected" and f.origin_head(branch) == theirs
          and f"job: warning: {j}: {branch} on origin was left: it's at {theirs[:7]}" in r.stderr, (r.stdout, r.stderr))
    j, branch = parked(t.ids[2], lambda j: f.git("push", "-q", "origin", "--delete", f.state(j)["branch"]))
    r = q("reject", j, stdin="No.\n")
    check(f"{t.name}: nothing on origin: rejected with no warning", r.returncode == 0 and not r.stderr, (r.stdout, r.stderr))

    # git can say a commit isn't on the base only while it has the base's tracking ref: without it, nothing is deleted.
    to_main = lambda j: f.git("push", "-q", "-f", "origin", f"main:refs/heads/{f.state(j)['branch']}")
    for k, what, change, no_ref, why in (
            (4, "the branch on origin is at a commit on main", to_main, False, "is on main, so it isn't a commit of this job's own"),
            (5, "the same, with no origin/main ref here to tell", to_main, True, "couldn't be checked against main: "),
            (6, "the job's own commit, with no origin/main ref here to tell", None, True, "couldn't be checked against main: ")):
        j, branch = parked(f"{t.ids[0][:-1]}{k}", change)
        head = f.origin_head(branch)
        if no_ref:
            f.git("update-ref", "-d", "refs/remotes/origin/main")
        r = q("reject", j, stdin="No.\n")
        check(f"{t.name}: {what}: the job is rejected, the branch survives and a warning says why", r.returncode == 0
              and f.state(j)["stage"] == "rejected" and head and f.origin_head(branch) == head
              and f"job: warning: {j}: {branch} on origin was left: it's at {head[:7]}, which {why}" in r.stderr, (r.stdout, r.stderr))


for tracker in (GitHub, Jira, Linear):
    t = tracker()
    f = walk(t)
    if t.name == "github":
        edits = [c for c in t.calls() if c[:2] == ["issue", "edit"]]
        check("github: the reject closed the PR, and no label edit was empty", t.snapshot()["prs"]["100"]["state"] == "CLOSED"
              and edits and all(c[-1] for c in edits), edits)
    t.stop()
    t = tracker()
    broken_answers(t)
    t.stop()
    if t.name != "linear":  # each host mode once: GitHub PRs, and plain git (with Jira)
        t = tracker()
        rejected_before_the_gate(t)
        t.stop()

# ================= Merges win over parking (GitHub) ==================
print("--- merges, job merge and the escalations, on GitHub")
g = GitHub("park-merges")
f = factory(g, concurrency=20, name="park-merges")
q = lambda *a, **k: f.job(*a, ok=False, **k)
pr = lambda jid: str(f.state(jid)["pr"])
set_pr = lambda jid, **keys: g.edit(lambda st: st["prs"][pr(jid)].update(keys))


def merged_by_hand(jid, n):
    set_pr(jid, state="MERGED")
    g.close(n)


g.add("61", "Advance first"); g.add("62", "Merge first"); g.add("63", "Sweep first"); g.add("64", "In the merge queue")
j = to_build(f, "61", "m1.txt"); q("advance", j, "gate"); gate(f, j); merged_by_hand(j, "61")
r = q("advance", j, "review")
s = q("queue", "--startable")
check("a PR merged by hand, its ticket closed with it: advance isn't parked, and the sweep after it ends in merged",
      r.stdout == f"{j}: review (round 1)\n" and f"moved\t61\t{j}\tmerged\t" in s.stdout and f.state(j)["stage"] == "merged", (r.stdout, r.stderr, s.stdout))
j = f.to_handoff_ready("62", "Merge first", "m2.txt"); merged_by_hand(j, "62")
r = q("merge", j)
check("... job merge first: merged", r.stdout == f"{j}: merged\n" and f.state(j)["stage"] == "merged", (r.stdout, r.stderr))
j = to_build(f, "63", "m3.txt"); q("advance", j, "gate"); merged_by_hand(j, "63")
r = q("queue", "--park")
check("... queue --park first: merged, never parked", f.state(j)["stage"] == "merged"
      and [e["to"] for e in stage_lines(f, j)][-2:] == ["gate", "merged"], (r.stdout, r.stderr))

j = f.to_handoff_ready("64", "In the merge queue", "m4.txt")
g.edit(lambda st: st.update(merge_queue=[int(pr(j))]))
q("merge", j)
g.close("64")
n = len(g.calls())
p, k, r = q("queue", "--park"), q("queue", "--peek"), q("merge", j)
fetched = [c for c in g.calls()[n:] if c[:3] == ["issue", "view", "64"]]
check("a submitted PR whose ticket closed: a wait row, no closed? row, never parked and its ticket never looked up",
      f"wait\t64\t{j}\tmerging\tPR #{pr(j)} is submitted; waiting for GitHub to merge it" in lines(p) and "64" not in k.stdout
      and "waiting for GitHub to merge it" in r.stdout and f.state(j)["stage"] == "merging" and not fetched, (p.stdout, k.stdout, r.stdout, fetched))

# job merge parks an approved job, before anything is synced, pushed or merged.
g.add("65", "Approved, then withdrawn")
j = f.to_handoff_ready("65", "Approved, then withdrawn", "m5.txt")
f.team_commit_on_main("team.txt")  # so a sync would make a commit
g.label("65", False)
kept, before, heads = work(f, j), f.state(j), f.git("ls-remote", str(f.origin))
r = q("merge", j)
check("job merge on a withdrawn ticket prints parked; nothing is synced, gated, pushed or merged",
      r.returncode == 0 and r.stdout == f"{j}: parked (round 1): label removed; resumes from approve\n" and work(f, j) == kept
      and f.git("ls-remote", str(f.origin)) == heads and g.snapshot()["prs"][pr(j)]["state"] == "OPEN"
      and g.snapshot()["prs"][pr(j)]["draft"], (r.stdout, r.stderr))
g.label("65", True)
q("advance", j, "approve")
check("resumed in approve as it was", f.state(j) == before, f.state(j))
r = q("merge", j)
check("and job merge completes", r.stdout == f"{j}: merged PR #{pr(j)}\n" and f.state(j)["stage"] == "merged", (r.stdout, r.stderr))

# Every target of a running stage parks instead, the escalations and a reject at intake included.
g.add("66", "Blocked"); g.add("67", "Reviewer failed"); g.add("68", "Rejected at intake"); g.add("69", "Question at intake")
j66 = to_build(f, "66", "m6.txt")
(f.dir(j66) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nNo key.\n", encoding="utf-8")
j67 = f.to_review("67", "Reviewer failed", "m7.txt")
(f.dir(j67) / "round-1/review-code.md").unlink()
j68, j69 = q("create", "68").stdout.strip(), q("create", "69").stdout.strip()
(f.dir(j68) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n", encoding="utf-8")
for n in ("66", "67", "68", "69"):
    g.label(n, False)
r66, r67 = q("advance", j66, "needs-human"), q("advance", j67, "needs-human", "--reviewer-failed")
r68, r69 = q("advance", j68, "rejected"), ask_author(f, j69)
check("needs-human (with --reviewer-failed too), rejected and needs-info park as well, with no decision.md, comment or label",
      [x.stdout.split(": ", 1)[1].split(" ")[0] for x in (r66, r67, r68, r69)] == ["parked"] * 4
      and not (f.dir(j66) / "decision.md").exists() and not (f.dir(j67) / "decision.md").exists()
      and all(g.labels(n) == [] and "Factory: needs" not in g.said(n) and "REJECT" not in g.said(n) for n in ("66", "67", "68", "69")),
      [x.stdout + x.stderr for x in (r66, r67, r68, r69)])
g.label("69", True)
check("a job parked at intake resumes there", q("advance", j69, "intake").stdout == f"{j69}: intake (round 0)\n")

# A parked job's work can be merged by hand too.
g.add("70", "Merged while parked")
j = to_build(f, "70", "m8.txt"); q("advance", j, "gate"); g.close("70"); q("advance", j, "review")
parked = f.state(j)["stage"]
set_pr(j, state="MERGED")
q("queue", "--startable")
check("a parked job whose PR is merged by hand ends in merged, with no parked key", parked == "parked" and f.state(j)["stage"] == "merged"
      and "parked" not in f.state(j), (parked, f.state(j)))
g.add("72", "Not approved yet")
j = to_build(f, "72", "m9.txt"); g.close("72")
before, r = f.state(j), q("merge", j)
check("job merge on a withdrawn job that isn't in approve or merging is refused, not parked", r.returncode != 0
      and "is in build, not approve or merging" in r.stderr and f.state(j) == before, (r.stdout, r.stderr))
g.reopen("72")
r1, r2 = q("queue", "--park", "extra"), q("queue", "--park", "--peek")
check("queue --park takes no other argument, and --help lists it", all(r.returncode and "bad arguments" in r.stderr for r in (r1, r2))
      and "\n  job queue --park " in f.job("--help").stdout)

# ================= The watcher (GitHub) ==================
print("--- the watcher")


def watch(*args):
    return subprocess.run([str(f.repo / "factory/bin/job"), "watch", *args], capture_output=True, text=True, encoding="utf-8",
                          env=dict(f.env, FACTORY_TEST_POLL_SECONDS="0.3"), timeout=60)


g.add("71", "Watched")
j = to_build(f, "71", "w1.txt")
polls = lambda: sum(c[:2] == ["issue", "list"] for c in g.calls())
set_config(f, queue_watch_max_seconds=4)
g.unlist("71", True); g.fail("71", True)
n = polls()
r = watch()
check("a lookup that fails on every poll is reported once on the watcher's stderr, and doesn't wake it",
      r.returncode == 0 and r.stdout == "WATCH: IDLE\n" and polls() - n >= 2 and r.stderr.count(f"job: warning: {j}: ") == 1, (polls() - n, r.stdout, r.stderr))
g.fail("71", False); g.unlist("71", False); g.close("71")
set_config(f, queue_watch_max_seconds=30)
r = watch()
check("a confirmed withdrawal wakes it with a closed? row", r.returncode == 0 and r.stdout == f"closed?\t71\t{j}\tbuild\tticket closed; {BOUNDARY}\n",
      (r.stdout, r.stderr))
q("advance", j, "gate")
g.reopen("71")
r = watch()
check("a parked job whose ticket is back wakes it with a resume row", r.returncode == 0
      and r.stdout == f"resume\t71\t{j}\tparked\teligible again: resumes from build\n", (r.stdout, r.stderr))

# ================= The reopen that brings a ticket back isn't new work ==================
print("--- resumed by a reopen into reopened_status, then merged")
for t, move, merged_status in ((Jira(reopened_status="Reopened"), fj.move, "QA Ready"), (Linear(reopened_status="Reopened"), fl.move, "In Review")):
    f = factory(t, concurrency=5, name=f"park-reopen-{t.name}")
    q = lambda *a, **k: f.job(*a, ok=False, **k)
    n = t.ids[0]
    t.add(n, "Closed and reopened")
    status = lambda: t.I[n].get("status") or t.I[n].get("state")
    j = to_build(f, n, "r1.txt")
    before = f.state(j)
    move(n, "Done")
    q("advance", j, "gate")
    parked = f.state(j)["stage"]
    move(n, "Reopened")
    r = q("advance", j, "build")
    st = f.state(j)
    check(f"{t.name}: the resume records the reopen as handled, and changes nothing else", parked == "parked" and st.get("put_back", {}).get("at")
          and {k: v for k, v in st.items() if k != "put_back"} == before, (r.stdout, r.stderr, st))
    q("advance", j, "gate"); gate(f, j); q("advance", j, "review"); f.pass_reviews(j); q("sync", j); q("advance", j, "approve")
    (f.dir(j) / "decision.md").write_text("APPROVE\n\n## Summary\n- ok\n\n## Why\nGood.\n", encoding="utf-8")
    q("merge", j)
    branch = f.state(j)["branch"]
    p = q("queue")
    check(f"{t.name}: handed off, it has the ordinary row, not the reopened one",
          f"wait\t{n}\t{j}\thandoff\topen a PR from {branch} and merge it, or give feedback" in lines(p), p.stdout)
    f.team_merge(branch, "no-ff")
    p = q("queue")
    check(f"{t.name}: merged, the ticket moves to {merged_status} and nothing is new", f.state(j)["stage"] == "merged"
          and status() == merged_status and "new\t" not in p.stdout + q("queue").stdout, (p.stdout, p.stderr, status()))
    time.sleep(1)
    move(n, "Reopened")
    check(f"{t.name}: a later reopen is still a new job", f"new\t{n}\t-\t-\treopened after {j} was merged" in q("queue").stdout, q("queue").stdout)
    t.stop()

# ================= Git mode, merged by hand; and a sub-task (Jira) ==================
print("--- Jira: a branch merged by hand, and a job tracked on a sub-task")
t = Jira()
f = factory(t, concurrency=5, name="park-git-merge")
q = lambda *a, **k: f.job(*a, ok=False, **k)
t.add("PROJ-61", "Merged by hand")
j = to_build(f, "PROJ-61", "g1.txt"); q("advance", j, "gate")
f.team_merge(f.state(j)["branch"], "no-ff"); t.close("PROJ-61")
r = q("queue", "--park")
check("git mode: a branch merged by hand and its ticket closed: queue --park ends in merged", f.state(j)["stage"] == "merged", (r.stdout, r.stderr))
t.stop()

# A reject that fails part way leaves rejection.md behind: only job reject may finish it.
t = Jira()
f = factory(t, concurrency=5, name="park-reject-fails")
t.add("PROJ-61", "The first reject fails")
j = to_build(f, "PROJ-61", "f1.txt")
t.label("PROJ-61", False)
q("advance", j, "gate")
st, branch = f.state(j), f.state(j)["branch"]
fj.STATE["faults"] = [{"method": "POST", "path": "/rest/api/3/issue/PROJ-61/comment", "skip": 0}]
r = q("reject", j, stdin="The first reason.\n")
check("a reject whose tracker write fails leaves the job parked, with rejection.md written", r.returncode != 0 and f.state(j) == st
      and (f.dir(j) / "rejection.md").exists(), (r.stdout, r.stderr))
r1, r2 = q("advance", j, "rejected"), q("advance", j, "merged")
check("job advance can't finish it, or mark the job merged: it only resumes a parked job", r1.returncode != 0 and "reject it with `job reject`" in r1.stderr
      and r2.returncode != 0 and "was parked from build" in r2.stderr and f.state(j) == st and Path(st["worktree"]).exists()
      and f.remote_has(branch) and "The first reason." not in t.said("PROJ-61"), (r1.stderr, r2.stderr))
r = q("reject", j, stdin="The second reason.\n")
check("job reject run again does, with its own reason", r.returncode == 0 and f.state(j)["stage"] == "rejected"
      and "The second reason." in t.said("PROJ-61") and "The first reason." not in t.said("PROJ-61"), (r.stdout, r.stderr))
t.stop()

t = Jira(subtasks={})
f = factory(t, concurrency=5, name="park-subtask")
t.add("PROJ-61", "Tracked on a sub-task")
j = to_build(f, "PROJ-61", "s1.txt")
sub = f.state(j)["ticket"]
fj.move(sub, "Closed")
check("a closed sub-task doesn't park the job: the queue ticket decides", q("advance", j, "gate").stdout == f"{j}: gate (round 1)\n")
fj.move(sub, "To Do")
t.label("PROJ-61", False)
gate(f, j)
q("advance", j, "review")
n = len(fj.LOG)
r = q("reject", j, stdin="Dropped.\n")
edits = [body["update"]["labels"] for method, path, body in fj.LOG[n:] if method == "PUT"]
check("rejecting it: the reason on the sub-task, which is closed, and no empty label edit",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and "Dropped." in t.said(sub) and t.I[sub]["status"] == "Closed"
      and all(edits), (r.stdout, r.stderr, edits))
t.stop()

check.finish()
