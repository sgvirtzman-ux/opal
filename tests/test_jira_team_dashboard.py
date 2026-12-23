"""Jira with `tracker.team_dashboard`: each job's stage (a custom field) and a small JSON
property on its ticket, for a dashboard a team shares.

Off, it makes no request. On, every stage change and `job sync` writes both, on the
sub-task once there is one, after the command has released every job lock (and `job
merge` writes `merging` before its checks). Covers the property's shape and that no
file text gets into it, the escalation's cause, failures that only warn, a missing
option, refused moves, check-tracker, GitHub and Linear ignoring it, and the docs."""
import fcntl, json, os, re, shutil, subprocess, sys, threading
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, LIB, REPO, TESTS, Checks, minimal_path, workdir
import fake_jira as fj
from pipeline import Factory
sys.path.insert(0, str(LIB))
import tracker as trackers

check = Checks()
srv = fj.serve()
I = fj.STATE["issues"]
I.clear()
fj.STATE["next"] = 500
FIELD, KEY = "customfield_10050", "opal.factory.job"
OPTIONS = list(fj.STATE["options"][FIELD])
JIRA_ENV = {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token", "NO_PROXY": "127.0.0.1",
            "no_proxy": "127.0.0.1", "PATH": minimal_path()}
TRACKER = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
           "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
BOARD = {"factory": "team-a", "stage_field": FIELD}
SHAPE = {"format", "factory", "updated", "job", "repo", "kind", "stage", "round", "round_limit", "risk", "surfaces",
         "gate", "reviews", "cause", "cost_usd", "tokens", "started", "ended", "pr_url"}
PRICES = {"model-a": {"input": 3.0, "output": 15.0, "cache_write_5m": 3.75, "cache_write_1h": 6.0, "cache_read": 0.30}}


def adf(text):
    return {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": text}]}]}


def ticket(key, title, body="x"):
    I[key] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": adf(body), "comments": []}


def factory(name, board=BOARD, **tracker):
    def patch(cfg):
        cfg["tracker"] = dict(TRACKER, **tracker)
        if board is not None:
            cfg["tracker"]["team_dashboard"] = dict(board)
        cfg["codehost"] = {"type": "git"}
        cfg["concurrency"] = 30
        cfg["prices_usd_per_mtok"] = PRICES
    return Factory(name, patch, JIRA_ENV)


def set_board(f, board):
    """Change the installed config's team_dashboard; None takes it out."""
    cfg = json.loads((f.repo / "factory/config.json").read_text())
    cfg["tracker"].pop("team_dashboard", None)
    if board is not None:
        cfg["tracker"]["team_dashboard"] = board
    (f.repo / "factory/config.json").write_text(json.dumps(cfg, indent=2))


def is_field(e):
    return e[0] == "PUT" and "fields" in (e[2] or {}) and "/properties/" not in e[1]


def is_property(e):
    return "/properties/" in e[1]


def writes(since=0):
    """The feature's requests in the log: (kind, issue key, stage)."""
    out = []
    for e in fj.LOG[since:]:
        if e[1] == "/rest/api/3/field":
            out.append(("lookup", None, None))
        elif is_field(e):
            out.append(("field", e[1].split("/")[5], next(iter(e[2]["fields"].values()))["value"]))
        elif is_property(e):
            out.append(("property", e[1].split("/")[5], e[2]["stage"]))
    return out


def both(key, *stages):
    return [(kind, key, s) for s in stages for kind in ("field", "property")]


def prop(key, name=KEY):
    return I[key].get("properties", {}).get(name)


def warnings(r):
    return [l for l in r.stderr.splitlines() if "warning" in l]


def start(f, key, title="Job"):
    ticket(key, title)
    return f.job("create", key).stdout.strip()


def step(f, jid, stage, ok=True, risk="low", surfaces="none"):
    """Write what the move to `stage` needs, then `job advance`."""
    d = f.dir(jid)
    if stage == "spec":
        (d / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\n\n"
                                     "## Summary\n- ok\n\n## Scope\nDo it.\n")
        f.bin("route", jid)
    elif stage == "build":
        (d / "spec.md").write_text("# Title\n")
    elif stage == "gate":
        f.commit_and_push(jid, f"{jid}.txt", "x\n")
        (d / "build.md").write_text("STATUS: READY\n\n## Summary\n- done\n")
    elif stage == "review":
        assert "GATE: PASS" in f.bin("gate", jid, ok=False).stdout
    elif stage == "approve":
        f.pass_reviews(jid)
    return f.job("advance", jid, stage, ok=ok)


def walk(f, jid, last):
    for stage in ("spec", "build", "gate", "review", "approve"):
        step(f, jid, stage)
        if stage == last:
            return jid


def approved(f, jid):
    walk(f, jid, "approve")
    (f.dir(jid) / "decision.md").write_text("APPROVE\n\n## Summary\n- fine\n\n## Why\nGood.\n")
    return jid


# ================= 1. off by default ==================
print("--- off")
off = factory("dash-off", None)
ticket("PROJ-1", "Off")
j = off.to_handoff_ready("PROJ-1", "Off", "off.txt")
off.job("merge", j); off.job("sync", j)
check("1. off: a job walked to handoff and synced makes none of the feature's requests",
      off.state(j)["stage"] == "handoff" and writes() == [], writes())
set_board(off, None)
r = off.job("check-tracker")
check("1. off: check-tracker says nothing about it", "team_dashboard" not in r.stdout + r.stderr, r.stdout + r.stderr)

# ================= 2. every stage ==================
print("--- every stage")
f = factory("dash")
n = len(fj.LOG)
a = start(f, "PROJ-2", "Walked")
at_create = writes(n)
approved(f, a)
r = f.job("merge", a)
f.team_merge(f.state(a)["branch"], "no-ff")
f.job("advance", a, "merged")
want = ["intake", "spec", "build", "gate", "review", "approve", "merging", "handoff", "merged"]
check("2. create writes intake", at_create == both("PROJ-2", "intake"), at_create)
check("2. the field and the property are written once at each stage, in order (route writes nothing)",
      writes(n) == both("PROJ-2", *want), writes(n))
log = fj.LOG[n:]
merging = max(i for i, e in enumerate(log) if is_property(e) and e[2]["stage"] == "merging")
handoff = next(i for i, e in enumerate(log) if e[1].endswith("/comment") and e[0] == "POST"
               and "ready for a pull request" in json.dumps(e[2]))
check("2. merging is written before the handoff comment", merging < handoff, (merging, handoff))
check("2. no warnings from the merge", not warnings(r), r.stderr)

# ================= 3. other paths ==================
print("--- other paths")
b = start(f, "PROJ-3"); walk(f, b, "build")
(f.dir(b) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nNo.\n")
n = len(fj.LOG)
f.job("advance", b, "needs-human")
check("3. needs-human is written", writes(n) == both("PROJ-3", "needs-human"), writes(n))
cause_blocked = prop("PROJ-3")["cause"]
f.job("sync", b)
cause_synced = prop("PROJ-3")["cause"]
f.job("feedback", b, stdin="Try again.\n")
check("3. feedback writes build", I["PROJ-3"]["fields"][FIELD] == "build" and prop("PROJ-3")["stage"] == "build", I["PROJ-3"])
cause_build = prop("PROJ-3")["cause"]
(f.dir(b) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nNo.\n")
f.job("advance", b, "needs-human")
n = len(fj.LOG)
f.job("reject", b, stdin="No.\n")
check("3. rejected is written", writes(n) == both("PROJ-3", "rejected"), writes(n))
c = start(f, "PROJ-4"); approved(f, c); f.job("merge", c)
f.team_merge(f.state(c)["branch"], "no-ff")
n = len(fj.LOG)
r = f.job("queue", "--peek")
check("11. job queue --peek writes nothing", f"merged?\tPROJ-4\t{c}" in r.stdout and writes(n) == [], (r.stdout, writes(n)))
f.job("queue")
check("3. a move job queue makes is written", writes(n) == both("PROJ-4", "merged"), writes(n))
p = start(f, "PROJ-5"); walk(f, p, "spec")
I["PROJ-5"]["labels"].remove("factory")
(f.dir(p) / "spec.md").write_text("# T\n")
n = len(fj.LOG)
f.job("advance", p, "build")
check("3. a parked job is written", f.state(p)["stage"] == "parked" and writes(n) == both("PROJ-5", "parked"), writes(n))

# ================= 4. sub-tasks ==================
print("--- sub-tasks")
s = factory("dash-sub", subtasks={})
n = len(fj.LOG)
j = start(s, "PROJ-10", "Parent"); approved(s, j); s.job("merge", j)
sub = s.state(j)["ticket"]
check("4. intake goes on the ticket, spec and every later stage only on the sub-task",
      sub != "PROJ-10" and writes(n) == both("PROJ-10", "intake") + both(sub, *want[1:-1]), writes(n))

# ================= 5, 6. shape and sync ==================
print("--- shape and sync")
d = start(f, "PROJ-6", "Shape")
walk(f, d, "gate")
f.bin("gate", d, ok=False)
before = prop("PROJ-6")["gate"]
f.job("sync", d)
check("6. job sync after a gate run updates gate", before is None and prop("PROJ-6")["gate"] == "PASS", prop("PROJ-6"))
f.job("advance", d, "review")
v, st = prop("PROJ-6"), f.state(d)
check("5. the property has exactly the documented keys", set(v) == SHAPE, sorted(set(v) ^ SHAPE))
check("5. its values are the job's", v["format"] == 1 and v["factory"] == "team-a" and v["job"] == d and v["kind"] == "code"
      and v["risk"] == "low" and v["surfaces"] == [] and v["round"] == 1 and v["round_limit"] == st["round_limit"]
      and v["reviews"] == {"code": "pending"} and v["cause"] is None and v["repo"] is None and v["pr_url"] is None
      and v["started"] == st["started"] and v["ended"] is None
      and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", v["updated"]), v)
root = f.repo.resolve()
t = f.work / "cfg/projects" / re.sub(r"[^A-Za-z0-9]", "-", str(root)) / "s1/subagents/agent-a.jsonl"
t.parent.mkdir(parents=True)
t.write_text(json.dumps({"type": "user", "message": {"role": "user", "content": f"Job folder: {(root / 'factory/jobs' / d).as_posix()}/."}})
             + "\n" + json.dumps({"type": "assistant", "message": {"id": "m1", "model": "model-a", "usage": {
                 "input_tokens": 100000, "output_tokens": 0}}}) + "\n")
f.pass_reviews(d)
n = len(fj.LOG)
f.job("summary", d)
check("11. job summary writes nothing", writes(n) == [], writes(n))
f.job("sync", d)
v = prop("PROJ-6")
check("6. job sync updates reviews, cost_usd and tokens",
      v["reviews"] == {"code": "PASS"} and v["cost_usd"] == 0.3 and v["tokens"] == 100000, v)
set_board(f, dict(BOARD, include_cost=False, property="acme.job-2"))
f.job("sync", d)
v2 = prop("PROJ-6", "acme.job-2")
check("5. a configured property key is used instead", v2 is not None and prop("PROJ-6") == v, I["PROJ-6"]["properties"])
check("6. include_cost false: cost_usd and tokens are absent", set(v2) == SHAPE - {"cost_usd", "tokens"}, v2)
set_board(f, BOARD)

# ================= 7. cause ==================
print("--- cause")
check("7. builder-blocked after a blocked build, and still after a sync",
      (cause_blocked, cause_synced) == ("builder-blocked", "builder-blocked"), (cause_blocked, cause_synced))
check("7. null once the job is back in build", cause_build is None, cause_build)
j = start(f, "PROJ-7"); walk(f, j, "review")
f.job("advance", j, "needs-human", "--reviewer-failed")
check("7. unknown for reviewer-failed", prop("PROJ-7")["cause"] == "unknown" and prop("PROJ-7")["stage"] == "needs-human",
      prop("PROJ-7"))

# ================= 8. nothing leaks ==================
print("--- nothing leaks")
SENT = {k: f"SENTINEL{k}" for k in ("body", "comment", "spec", "review", "decision", "checks", "filename", "filetext",
                                    "worktree", "risk", "surfaces")}
ticket("PROJ-8", "Leaks", SENT["body"])
I["PROJ-8"]["comments"].append({"id": "1", "author": fj.REPORTER, "created": fj.stamp(), "body": adf(SENT["comment"])})
n = len(fj.LOG)
j = f.to_files_approved("PROJ-8", "Leaks", {f"01-{SENT['filename']}.sql": f"-- {SENT['filetext']}\n"})
d8 = f.dir(j)
stages_before = writes(n)
(d8 / "spec.md").write_text(f"# {SENT['spec']}\n")
(d8 / "round-1/review-db.md").write_text(f"VERDICT: {SENT['review']}\n")
(d8 / "round-1/review-code.md").write_text(f"VERDICT: CHANGES\n\n{SENT['review']}\n")
(d8 / "decision.md").write_text(f"APPROVE\n\n## Summary\n- {SENT['decision']}\n")
(d8 / "round-1/checks.md").write_text(f"GATE: {SENT['checks']}\n\n{SENT['checks']}\n")
(d8 / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: {SENT['risk']}\nSURFACES: db, {SENT['surfaces']}\n\n## Scope\nx\n")
state8 = f.state(j)
real_worktree = state8["worktree"]
state8["worktree"] = f"/tmp/{SENT['worktree']}"
(d8 / "job.json").write_text(json.dumps(state8))
f.job("sync", j)
state8 = f.state(j)
v = prop("PROJ-8")
check("8. the sentinels are in the synced job.json, so the check below means something",
      state8["intake"]["risk"] == SENT["risk"] and SENT["surfaces"] in state8["intake"]["surfaces"]
      and state8["gate"] == SENT["checks"], state8)
check("8. unknown values become null or are left out", v["risk"] is None and v["surfaces"] == ["db"] and v["gate"] is None
      and v["reviews"]["db"] == "invalid" and v["reviews"]["code"] == "CHANGES" and v["kind"] == "files", v)
state8["worktree"] = real_worktree
(d8 / "job.json").write_text(json.dumps(state8))
f.job("sync", j)
sent = [json.dumps(e) for e in fj.LOG[n:] if is_field(e) or is_property(e)]
leaked = [k for k, text in SENT.items() if any(text in x for x in sent)]
check("8. no field or property request holds text from a file, the ticket or the worktree path",
      len(sent) > len(stages_before) and not leaked, leaked)

# ================= 9. failures only warn ==================
print("--- failures only warn")
j = start(f, "PROJ-9")
issue_path = "/rest/api/3/issue/PROJ-9"
moves = iter(("spec", "build", "gate", "review"))
for kind, fault in (("field", {"path": issue_path, "body": "fields"}), ("property", {"prefix": f"{issue_path}/properties/"})):
    for status in (500, 403):
        stage = next(moves)
        fj.STATE["faults"] = [dict(fault, method="PUT", status=status, always=True)]
        r = step(f, j, stage, ok=False)
        fj.STATE["faults"] = []
        w = warnings(r)
        other = prop("PROJ-9")["stage"] if kind == "field" else I["PROJ-9"]["fields"][FIELD]
        check(f"9. the {kind} write failing with {status}: exit 0, the stage saved, one warning, the other write lands",
              r.returncode == 0 and f.state(j)["stage"] == stage and len(w) == 1
              and w[0].startswith(f"job: warning: {j}: ") and f"HTTP {status}: injected failure" in w[0]
              and (kind == "property" or stage in w[0]) and other == stage and r.stdout.startswith(f"{j}: {stage}"),
              (r.returncode, r.stdout, r.stderr, other))
set_board(f, dict(BOARD, stage_field="Factory stage"))
fj.STATE["faults"] = [{"method": "GET", "path": "/rest/api/3/field", "answer": "garbled"}]
r = step(f, j, "approve", ok=False)
w = warnings(r)
check("9. a field list that isn't JSON: exit 0, one warning naming the stage, the property lands",
      r.returncode == 0 and len(w) == 1 and "approve" in w[0] and "not JSON" in w[0]
      and prop("PROJ-9")["stage"] == "approve" and f.state(j)["stage"] == "approve", r.stderr)
set_board(f, BOARD)
# job merge: each stage's missing option is named, a failing property only once
(f.dir(j) / "decision.md").write_text("APPROVE\n\n## Summary\n- fine\n")
fj.STATE["options"][FIELD] = [o for o in OPTIONS if o not in ("merging", "handoff")]
fj.STATE["faults"] = [{"method": "PUT", "prefix": f"{issue_path}/properties/", "always": True}]
r = f.job("merge", j, ok=False)
fj.STATE["faults"], fj.STATE["options"][FIELD] = [], list(OPTIONS)
w = warnings(r)
check("9. job merge with both options missing and the property failing: two field warnings, one property warning",
      r.returncode == 0 and f.state(j)["stage"] == "handoff" and len(w) == 3
      and sum("option named merging" in x for x in w) == 1 and sum("option named handoff" in x for x in w) == 1, r.stderr)

# ================= 10. missing option ==================
print("--- missing option")
j = start(f, "PROJ-11"); walk(f, j, "gate")
fj.STATE["options"][FIELD].remove("review")
r = step(f, j, "review", ok=False)
fj.STATE["options"][FIELD] = list(OPTIONS)
w = warnings(r)
check("10. no `review` option: exit 0, the field keeps gate, the property says review, one warning names it",
      r.returncode == 0 and I["PROJ-11"]["fields"][FIELD] == "gate" and prop("PROJ-11")["stage"] == "review"
      and len(w) == 1 and "option named review" in w[0] and "Option value 'review' is not valid" in w[0], r.stderr)

# ================= 11. refused moves ==================
print("--- refused moves")
n = len(fj.LOG)
r = f.job("advance", j, "merging", ok=False)
check("11. an illegal advance writes nothing", r.returncode != 0 and writes(n) == [], (r.stderr, writes(n)))

# ================= 12. no lock is held ==================
print("--- locks")


def held_locks(f):
    """The jobs whose .lock another process can't take now."""
    held = []
    for path in sorted((f.repo / "factory/jobs").glob("*/.lock")):
        with path.open("r+", encoding="utf-8") as lock:
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                held.append(path.parent.name)
    return held


def during(f, key, args, act):
    """Run a job command and call act() while Jira holds back its answer to the property write."""
    arrived, release = threading.Event(), threading.Event()
    fj.STATE["faults"] = [{"method": "PUT", "prefix": f"/rest/api/3/issue/{key}/properties/", "hold": (arrived, release)}]
    proc = subprocess.Popen([str(f.repo / "factory/bin/job"), *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                            text=True, encoding="utf-8", env=f.env)
    came = arrived.wait(60)
    got = act() if came else None
    running = proc.poll() is None
    release.set()
    out, err = proc.communicate(timeout=120)
    fj.STATE["faults"] = []
    return came and running, got, proc.returncode, out, err


f.pass_reviews(j)
probe = f.dir(j) / ".lock"
with probe.open("r+", encoding="utf-8") as lock:  # the probe itself does see a lock that's held
    fcntl.flock(lock, fcntl.LOCK_EX)
    sees = held_locks(f)
waited, held, code, out, err = during(f, "PROJ-11", ["advance", "PROJ-11", "approve"], lambda: held_locks(f))
check("12. advance (by ticket, so it locked every job) holds no lock while Jira answers",
      sees == [j] and waited and held == [] and code == 0, (sees, waited, held, out, err))
(f.dir(j) / "decision.md").write_text("APPROVE\n\n## Summary\n- fine\n")
f.job("merge", j)
f.team_merge(f.state(j)["branch"], "no-ff")
waited, held, code, out, err = during(f, "PROJ-11", ["queue"], lambda: held_locks(f))
check("12. nor does job queue after moving a job",
      waited and held == [] and code == 0 and f.state(j)["stage"] == "merged", (waited, held, out, err))
j = approved(f, start(f, "PROJ-12"))


def moved_meanwhile():
    held = held_locks(f)
    (f.dir(j) / "job.json").write_text(json.dumps(dict(f.state(j), stage="parked")))
    return held


waited, held, code, out, err = during(f, "PROJ-12", ["merge", j], moved_meanwhile)
check("12. job merge holds no lock while it writes merging, and stops if the job left merging meanwhile",
      waited and held == [] and code == 1 and f"{j} is in parked, not approve or merging" in err
      and f.state(j)["stage"] == "parked", (waited, held, code, out, err))

# ================= 13, 15. check-tracker on Jira ==================
print("--- check-tracker")
for name, board, want in (
        ("no factory", {"stage_field": FIELD}, "tracker.team_dashboard is missing factory"),
        ("an empty stage_field", dict(BOARD, stage_field=""), "tracker.team_dashboard is missing stage_field"),
        ("neither", {}, "tracker.team_dashboard is missing factory, stage_field"),
        ("not an object", True, "tracker.team_dashboard must be an object"),
        ("a factory that's a number", dict(BOARD, factory=5), "team_dashboard.factory"),
        ("a factory name the dashboard would drop", dict(BOARD, factory="Sam's factory"), "team_dashboard.factory must start"),
        ("a factory name that starts with a space", dict(BOARD, factory=" team-a"), "team_dashboard.factory must start"),
        ("a factory name that ends in a newline", dict(BOARD, factory="team-a\n"), "team_dashboard.factory must start"),
        ("a factory name that's too long", dict(BOARD, factory="a" * 41), "team_dashboard.factory must start"),
        ("a non-boolean include_cost", dict(BOARD, include_cost="yes"), "team_dashboard.include_cost"),
        ("a bad property", dict(BOARD, property="a/b"), "team_dashboard.property"),
        ("a property that's too long", dict(BOARD, property="a" * 256), "team_dashboard.property"),
        ("an unknown field name", dict(BOARD, stage_field="Nope"), 'team_dashboard.stage_field "Nope"'),
        ("an unknown field id", dict(BOARD, stage_field="customfield_9"), 'team_dashboard.stage_field "customfield_9"'),
        ("15. a built-in field", dict(BOARD, stage_field="Summary"), 'team_dashboard.stage_field "Summary"')):
    set_board(f, board)
    r = f.job("check-tracker", ok=False)
    check(f"13. check-tracker refuses {name}", r.returncode != 0 and len(r.stderr.splitlines()) == 1 and want in r.stderr,
          r.stderr)
for name in ("Team A_1.b-c", "7", "a" * 40):
    set_board(f, dict(BOARD, factory=name))
    r = f.job("check-tracker", ok=False)
    check(f"13. check-tracker accepts a factory named {name}", r.returncode == 0 and name in r.stdout, r.stdout + r.stderr)
fj.STATE["fields"].append({"id": "customfield_10051", "name": "FACTORY STAGE", "custom": True})
set_board(f, dict(BOARD, stage_field="Factory stage"))
r = f.job("check-tracker", ok=False)
check("13. check-tracker refuses a name two fields share, listing their ids",
      r.returncode != 0 and "stage_field" in r.stderr and "customfield_10050, customfield_10051" in r.stderr, r.stderr)
fj.STATE["fields"].pop()
for value in (FIELD, "factory STAGE"):
    set_board(f, dict(BOARD, stage_field=value))
    r = f.job("check-tracker")
    line = [l for l in r.stdout.splitlines() if l.startswith("team_dashboard")]
    check(f"13, 15. check-tracker accepts {value} and prints the field, the property and the factory",
          len(line) == 1 and all(x in line[0] for x in ("Factory stage", FIELD, KEY, "team-a")) and not r.stderr,
          r.stdout + r.stderr)
    n = len(fj.LOG)
    I["PROJ-6"]["fields"].clear()
    f.job("sync", d)
    lookups = [("lookup", None, None)] if value != FIELD else []
    check(f"15. job sync sets the field given as {value}",
          I["PROJ-6"]["fields"] == {FIELD: "review"} and writes(n) == lookups + both("PROJ-6", "review"), writes(n))
set_board(f, {"factory": "team-a"})
n = len(fj.LOG)
r = f.job("sync", d, ok=False)
check("13. no stage_field: job sync exits 0, writes nothing and warns once, naming it",
      r.returncode == 0 and writes(n) == [] and len(warnings(r)) == 1 and "stage_field" in r.stderr
      and r.stderr.startswith(f"job: warning: {d}: "), r.stderr)

# Every request of the feature gives up after 10 seconds; the others keep their 30.
seen = []
real_send = trackers._send
os.environ.update({k: JIRA_ENV[k] for k in ("JIRA_EMAIL", "JIRA_API_TOKEN")})
trackers._send = lambda req, what, timeout=30: (seen.append(timeout), (None, b"[]" if "/field" in what else b"{}"))[1]
t = trackers.Jira(TRACKER, {"queue": "factory"})
try:
    t.set_stage("PROJ-1", "Name", "build")
except trackers.TrackerError:
    pass
t.set_stage("PROJ-1", FIELD, "build"); t.set_property("PROJ-1", KEY, {}); t.add_label("PROJ-1", "x")
trackers._send = real_send
check("the feature's requests time out after 10 seconds, other calls after 30", seen == [10, 10, 10, 30], seen)

# ================= 14. GitHub and Linear ==================
print("--- GitHub and Linear")
ghdir = workdir("dash-gh")
(ghdir / "state.json").write_text(json.dumps({"issues": {"1": {
    "title": "T", "body": "b", "author": "alice", "labels": ["factory"], "state": "OPEN", "comments": []}}}))
(ghdir / "log").write_text("")
gh = Factory("dash-github", lambda cfg: cfg.update(tracker={"type": "github"}, codehost={"type": "git"}),
             {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(ghdir / "state.json"),
              "FAKE_GH_LOG": str(ghdir / "log")})
import fake_linear as fl
lsrv = fl.serve()
fl.add_issue("ENG-1", "T")
lin = Factory("dash-linear", lambda cfg: cfg.update(codehost={"type": "git"}, tracker={
    "type": "linear", "team": "ENG", "ready_status": "Todo", "start_status": "In Progress",
    "merged_status": "In Review", "api_url": f"http://127.0.0.1:{lsrv.server_port}/graphql"}),
              {"LINEAR_API_KEY": fl.KEY, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PATH": minimal_path()})
IGNORED = "job: warning: config.json tracker.team_dashboard is ignored: only Jira supports it"
for name, fac, issue in (("GitHub", gh, "1"), ("Linear", lin, "ENG-1")):
    set_board(fac, None)
    without = fac.job("check-tracker", ok=False)
    set_board(fac, {"factory": 5})
    r = fac.job("check-tracker", ok=False)
    check(f"14. {name}: check-tracker warns once that it's ignored, with the same exit code and output",
          r.returncode == without.returncode == 0 and r.stdout == without.stdout
          and r.stderr == f"{IGNORED}\n{without.stderr}", (without.returncode, r.returncode, r.stderr))
    r = fac.job("sync", fac.job("create", issue).stdout.strip())
    check(f"14. {name}: job sync says nothing about it", r.stderr == "", r.stderr)

# ================= 16. docs ==================
print("--- docs")
job_text = (REPO / "factory/bin/job").read_text(encoding="utf-8")
block = re.search(r"^TRANSITIONS = \{\n(.*?)^\}", job_text, re.M | re.S).group(1)
stages = set(re.findall(r'"([a-z-]+)"', block)) | set(re.findall(r'"([a-z]+)"', re.search(r"^TERMINAL = .*", job_text, re.M).group(0)))
install = (REPO / "INSTALL.md").read_text(encoding="utf-8")
listed = re.search(r"one option for each stage, spelled exactly:\n\n\s*```\n(.*?)```", install, re.S)
check("16. INSTALL.md's options are exactly the stages in factory/bin/job",
      listed and len(stages) == 15 and sorted(listed.group(1).split()) == sorted(stages), listed and listed.group(1))
check("16. INSTALL.md names each key", all(f'"{k}"' in install for k in ("team_dashboard", "factory", "stage_field", "property",
                                                                        "include_cost")))
design = (REPO / "DESIGN.md").read_text(encoding="utf-8")
rows = re.search(r"\| Field \| Value \|\n\| --- \| --- \|\n(.*?)\n\n", design, re.S)
documented = {k for l in (rows.group(1).splitlines() if rows else []) for k in re.findall(r"`(\w+)`", l.split("|")[1])}
check("16. DESIGN.md's table has exactly the property's fields", documented == SHAPE, sorted(documented ^ SHAPE))
check("16. README.md and tests/README.md mention it", "team_dashboard" in (REPO / "README.md").read_text(encoding="utf-8")
      and "test_jira_team_dashboard.py" in (TESTS / "README.md").read_text(encoding="utf-8"))

for fac in (off, f, s, gh, lin):
    shutil.rmtree(fac.work, ignore_errors=True)
check.finish()
