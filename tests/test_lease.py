"""The orchestrator lease, factory/jobs/lease.json: `job lease take`, `watcher`,
`release` and `job lease`, the heartbeat the holder's commands and `job watch`
refresh, the takeover of a stale lease, `idle_watch_enabled`, a watcher whose
lease is lost, and the commands refused while another session holds it. Every
command here gets its CLAUDE_CODE_SESSION_ID from the suite, never from the
caller's environment. On GitHub (fake `gh`)."""
import json, os, subprocess, sys, time
from datetime import datetime, timedelta, timezone
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()
A, B = "session-aaaa", "session-bbbb"
FIELDS = ["holder", "host", "started", "heartbeat", "watch", "watcher", "ignore"]


def cfg(c):
    c["tracker"] = {"type": "github"}; c["codehost"] = {"type": "github"}; c["concurrency"] = 5
ghdir = workdir("fake-gh-lease"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
issue = lambda title: {"title": title, "body": "b", "author": "alice", "labels": ["factory"], "state": "OPEN", "comments": []}
gstate.write_text(json.dumps({"issues": {"81": issue("First job"), "82": issue("Second job"), "83": issue("Third job")}}),
                  encoding="utf-8")
glog.write_text("", encoding="utf-8")
f = Factory("lease", cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                           "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})
JOB, JOBS = str(f.repo / "factory/bin/job"), f.repo / "factory/jobs"
LEASE = JOBS / "lease.json"


def env(sid, **extra):
    """The fixture's environment as session `sid`; None leaves CLAUDE_CODE_SESSION_ID out."""
    e = {k: v for k, v in f.env.items() if k != "CLAUDE_CODE_SESSION_ID"}
    return dict(e, **({} if sid is None else {"CLAUDE_CODE_SESSION_ID": sid}), **extra)


def job(sid, *args, stdin=""):
    return subprocess.run([JOB, *args], input=stdin, capture_output=True, text=True, encoding="utf-8", env=env(sid),
                          timeout=60)


def start_watch(sid, *args):
    return subprocess.Popen([JOB, "watch", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", env=env(sid, FACTORY_TEST_POLL_SECONDS="0.3"))


def lease():
    return json.loads(LEASE.read_text(encoding="utf-8"))


def ago(minutes):
    return (datetime.now(timezone.utc) - timedelta(minutes=minutes)).strftime("%Y-%m-%dT%H:%M:%SZ")


def put(holder, minutes=0, **fields):
    """Write a lease whose last heartbeat was `minutes` ago, whole, as the factory does."""
    data = {"holder": holder, "host": "desk", "started": ago(minutes + 30), "heartbeat": ago(minutes), "watch": False,
            "watcher": None, "ignore": [], **fields}
    tmp = JOBS / "suite.tmp"
    tmp.write_text(json.dumps(data), encoding="utf-8")
    tmp.replace(LEASE)
    return LEASE.read_bytes()


def free():
    LEASE.unlink(missing_ok=True)


def until(cond, seconds=20):
    end = time.monotonic() + seconds
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def set_config(**keys):
    """Set keys in the fixture's config.json; `...` takes a key out."""
    path = f.repo / "factory/config.json"
    c = json.loads(path.read_text(encoding="utf-8"))
    for k, v in keys.items():
        if v is ...:
            c.pop(k, None)
        else:
            c[k] = v
    path.write_text(json.dumps(c, indent=2), encoding="utf-8")


said = lambda r: (r.returncode, r.stdout, r.stderr)

print("--- take, refuse, release")
r = job(A, "lease")
check("lease: with none, `LEASE: FREE`, and nothing is written", r.stdout == "LEASE: FREE\n" and not LEASE.exists(), said(r))
r = job(A, "lease", "release")
check("release: with no lease it says so and exits 0", r.returncode == 0 and "no lease" in r.stdout, said(r))
r = job(A, "lease", "take")
check("take: a free lease is taken (factory/jobs/ made if missing), with every field",
      r.returncode == 0 and r.stdout == "LEASE: TAKEN watch=off\n" and list(lease()) == FIELDS
      and lease()["holder"] == A and lease()["host"] and lease()["watcher"] is None and lease()["ignore"] == [], said(r))
before = LEASE.read_bytes()
r = job(B, "lease", "take")
check("take: another session is refused with exit 1 naming the holder, host, start, age and stale time; the lease is unchanged",
      r.returncode == 1 and not r.stdout and all(x in r.stderr for x in (A, lease()["host"], lease()["started"], "ago", "20 minutes"))
      and LEASE.read_bytes() == before, said(r))

job(A, "lease", "watcher", "task-7")
old = dict(lease(), started=ago(90), heartbeat=ago(50), ignore=["9"])
LEASE.write_text(json.dumps(old), encoding="utf-8")
r = job(A, "lease", "take", "--watch")
check("take: the same session again, stale or not: exit 0, heartbeat refreshed, watch set, started, watcher and ignore kept",
      r.returncode == 0 and not r.stderr and lease()["heartbeat"] > old["heartbeat"]
      and {k: lease()[k] for k in ("started", "watcher", "ignore", "watch")}
      == {"started": old["started"], "watcher": "task-7", "ignore": ["9"], "watch": True}, (said(r), lease()))

data = put(A, 3, watch=True, watcher="task-7", ignore=["9", "12"])
r, r2 = job(A, "lease"), job(B, "lease")
check("lease: the holder sees `LEASE: HELD`, one line per field and `(this session)`; the file is unchanged",
      r.stdout == f"LEASE: HELD\nholder: {A} (this session)\nhost: desk\nstarted: {lease()['started']}\n"
                  f"heartbeat: {lease()['heartbeat']}\nwatch: true\nwatcher: task-7\nignore: 9,12\n"
      and LEASE.read_bytes() == data, said(r))
check("lease: another session sees the same without `(this session)`", r2.stdout == r.stdout.replace(" (this session)", ""), said(r2))
put(A, 21)
check("lease: an old heartbeat shows `LEASE: STALE`", job(B, "lease").stdout.startswith(f"LEASE: STALE\nholder: {A}\n"))

data = put(A, 1)
r = job(B, "lease", "release")
check("release: another session's lease is refused, naming the holder, and left alone",
      r.returncode == 1 and A in r.stderr and LEASE.read_bytes() == data, said(r))
r = job(B, "lease", "watcher", "task-1")
check("watcher: refused for a session that doesn't hold the lease", r.returncode == 1 and A in r.stderr
      and LEASE.read_bytes() == data, said(r))
r = job(A, "lease", "release")
check("release: the holder's removes lease.json", r.returncode == 0 and not LEASE.exists(), said(r))
r = job(A, "lease", "watcher", "task-1")
check("watcher: refused when nobody holds the lease", r.returncode == 1 and not LEASE.exists(), said(r))

print("--- stale takeover")
data = put(A, 15)
r = job(B, "lease", "take")
check("takeover: a 15-minute-old heartbeat is still fresh: refused", r.returncode == 1 and LEASE.read_bytes() == data, said(r))
data = put(A, 21, watch=True, watcher="task-7", ignore=["9"])
beat = lease()["heartbeat"]
r = job(B, "lease", "take")
check("takeover: a 21-minute-old one is taken as new, with a warning naming the old holder and its last heartbeat",
      r.returncode == 0 and r.stdout == "LEASE: TAKEN watch=off\n" and r.stderr.startswith("job: warning: ") and A in r.stderr
      and beat in r.stderr and lease()["holder"] == B and lease()["watcher"] is None and lease()["ignore"] == []
      and lease()["started"] > beat, (said(r), lease()))

print("--- simultaneous takers")
for kind in ("free", "stale"):
    free() if kind == "free" else put(A, 30)
    go = ghdir / f"go-{kind}"
    # Each taker waits for the go file, so they all start together.
    procs = {f"taker-{i}": subprocess.Popen(["sh", "-c", 'while [ ! -e "$1" ]; do sleep 0.02; done; exec "$2" lease take',
                                             "sh", str(go), JOB], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                                            encoding="utf-8", env=env(f"taker-{i}")) for i in range(10)}
    time.sleep(0.5)
    go.touch()
    for p in procs.values():
        p.communicate(timeout=60)
    won = [sid for sid, p in procs.items() if p.returncode == 0]
    check(f"takers: of 10 sessions at once on a {kind} lease exactly one gets it, and it is the holder",
          len(won) == 1 and lease()["holder"] == won[0] and all(p.returncode in (0, 1) for p in procs.values()), (won, lease()))

print("--- bad state")
for text in ("not json", "[]", "7", '{"holder": "x"}', json.dumps(dict(old, heartbeat="soon"))):
    LEASE.write_text(text, encoding="utf-8")
    r = job(B, "lease", "take")
    check(f"bad lease.json ({text[:16]}): take exits 1 naming the file, and leaves it",
          r.returncode == 1 and "factory/jobs/lease.json" in r.stderr and "delete" in r.stderr
          and "Traceback" not in r.stderr and LEASE.read_text(encoding="utf-8") == text, said(r))
r = job(A, "summary")
check("bad lease.json: a command that can't refresh the heartbeat warns and still works",
      r.returncode == 0 and "job: warning: the lease's heartbeat" in r.stderr and r.stdout.startswith("job "), said(r))
r = job(A, "create", "81")
check("bad lease.json: a guarded command is refused, since the holder can't be told",
      r.returncode == 1 and "lease.json" in r.stderr and not list(JOBS.glob("0*")), said(r))
free()
for sid in (None, ""):
    for args in (["take"], ["watcher", "t"], ["release"]):
        r = job(sid, "lease", *args)
        check(f"CLAUDE_CODE_SESSION_ID {'unset' if sid is None else 'empty'}: lease {args[0]} exits 1 naming it",
              r.returncode == 1 and "CLAUDE_CODE_SESSION_ID" in r.stderr and not LEASE.exists(), said(r))
for args in (["take", "--idle"], ["take", "--watch", "--no-watch"], ["watcher"], ["watcher", " "], ["release", "x"], ["drop"]):
    r = job(A, "lease", *args)
    check(f"lease {' '.join(args)}: bad arguments", r.returncode == 1 and "bad arguments" in r.stderr and not LEASE.exists(), said(r))

print("--- idle_watch_enabled")
for value, flags, want in ((..., [], "off"), (False, [], "off"), (True, [], "on"), (True, ["--no-watch"], "off"),
                           (False, ["--watch"], "on"), (False, [], "off")):
    set_config(idle_watch_enabled=value)
    r = job(A, "lease", "take", *flags)
    check(f"idle_watch_enabled {'not set' if value is ... else json.dumps(value)}, take {' '.join(flags)}: watch={want}",
          r.returncode == 0 and r.stdout == f"LEASE: TAKEN watch={want}\n" and lease()["watch"] is (want == "on"), said(r))
free()
set_config(idle_watch_enabled=...)
for key, value in (("idle_watch_enabled", "true"), ("idle_watch_enabled", 1), ("idle_watch_enabled", None),
                   ("queue_idle_watch_max_seconds", 7000), ("queue_watch_max_seconds", 0), ("queue_poll_seconds", 10)):
    set_config(**{key: value})
    r = job(A, "lease", "take", "--watch")
    check(f"take: config.json {key} {json.dumps(value)} is refused, and no lease is written",
          r.returncode == 1 and f"config.json {key} must be " in r.stderr and f"not {json.dumps(value)}" in r.stderr
          and not LEASE.exists(), said(r))
    set_config(**{key: ...})

print("--- heartbeat")
put(A, 10)
beat = lease()["heartbeat"]
job(A, "queue", "--peek"); job(B, "queue"); job(None, "queue")
check("heartbeat: the holder's `queue --peek`, another session's `queue` and a terminal's leave it alone", lease()["heartbeat"] == beat)
r = job(A, "queue")
check("heartbeat: the holder's `queue` refreshes it", r.returncode == 0 and lease()["heartbeat"] > beat, said(r))
gone = ["--ignore", "82, 81,83"]
for args in ([], ["--idle"]):
    put(A, 10, ignore=["old"], watcher="task-3")
    w = start_watch(A, *args, *gone)
    seen = []
    for _ in range(3):  # set back again and again while no row arrives
        seen.append(until(lambda: lease()["heartbeat"] > ago(5)))
        put(A, 10, ignore=lease()["ignore"], watcher="task-3")
    alive = w.poll() is None
    check(f"heartbeat: `job watch {' '.join(args)}` refreshes it repeatedly, and records its ignore list",
          seen == [True] * 3 and alive and lease()["ignore"] == ["81", "82", "83"] and lease()["watcher"] == "task-3", (seen, alive, lease()))
    w.kill(); w.communicate()

print("--- a watcher whose lease is lost")
for args in ([], ["--idle"]):
    put(A, 10)
    w = start_watch(A, *args, *gone)
    until(lambda: lease()["heartbeat"] > ago(5))
    data = put(B, 1)
    out, err = w.communicate(timeout=20)
    check(f"lost lease: `job watch {' '.join(args)}` exits 3 naming the new holder, whose file is unchanged",
          w.returncode == 3 and B in err and not out and LEASE.read_bytes() == data, (w.returncode, out, err))
    put(A, 10)
    w = start_watch(A, *args, *gone)
    until(lambda: lease()["heartbeat"] > ago(5))
    free()
    out, err = w.communicate(timeout=20)
    check(f"lost lease: `job watch {' '.join(args)}` exits 3 when the lease is released, and doesn't bring it back",
          w.returncode == 3 and "released" in err and not LEASE.exists(), (w.returncode, out, err))
data = put(B, 1)
w = start_watch(A, *gone); out, err = w.communicate(timeout=20)
check("lost lease: a watcher started while another session holds a fresh lease exits 3",
      w.returncode == 3 and B in err and LEASE.read_bytes() == data, (w.returncode, out, err))
set_config(queue_watch_max_seconds=2)
for sid, minutes, what in ((None, 1, "no session id"), (A, 30, "another session's stale lease")):
    data = put(B, minutes)
    w = start_watch(sid, *gone); out, err = w.communicate(timeout=20)
    check(f"watch with {what} works as without a lease, and leaves the file alone",
          w.returncode == 0 and out == "WATCH: IDLE\n" and LEASE.read_bytes() == data, (w.returncode, out, err))
set_config(queue_watch_max_seconds=...)

print("--- the guard")
free()
jid = job(None, "create", "81").stdout.strip()
(f.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n"
                                      "## Scope\nDo it.\n", encoding="utf-8")
f.bin("route", jid)
state = (f.dir(jid) / "job.json").read_bytes()
data = put(B, 1)
for args in (["create", "82"], ["advance", jid, "spec"], ["merge", jid], ["feedback", jid], ["approve-spec", jid]):
    r = job(A, *args, stdin="words\n")
    check(f"guard: {args[0]} is refused naming the holder, and nothing changes",
          r.returncode != 0 and B in r.stderr and not r.stdout and (f.dir(jid) / "job.json").read_bytes() == state
          and len(list(JOBS.glob("0*"))) == 1 and LEASE.read_bytes() == data, said(r))
check("guard: a question still works from another session", job(A, "summary", jid).returncode == 0)
put(B, 21)
r = job(A, "advance", jid, "spec")
check("guard: the same advance works once the lease is stale", r.returncode == 0 and f.state(jid)["stage"] == "spec", said(r))
put(B, 1)
r = job(None, "create", "82")
check("guard: with no session id (a person's terminal) create works", r.returncode == 0, said(r))
jid2 = r.stdout.strip()
(f.dir(jid2) / "intake.md").write_bytes((f.dir(jid) / "intake.md").read_bytes())
f_env, f.env = f.env, env(None); f.bin("route", jid2); f.env = f_env
r = job(None, "advance", jid2, "spec")
check("guard: with no session id advance works", r.returncode == 0 and f.state(jid2)["stage"] == "spec", said(r))
r = job(B, "create", "83")
check("guard: the holder's own create works", r.returncode == 0, said(r))

check.finish()
