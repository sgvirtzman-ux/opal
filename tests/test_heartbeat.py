"""Jira with `tracker.team_dashboard.heartbeat_url`: the heartbeat a running factory sends the team
floor's reader, against a local stand-in for that reader.

Unset, no request is made. Set, with OPAL_HEARTBEAT_KEY in the environment, the lease's holder
sends one at `job lease take`, on every beat of `job watch`, after its own commands (not twice in
a row), and one with `"stopped": true` at `job lease release`. Covers the request's exact shape,
failures that only warn once per kind per run (401, 400, 503, 5xx, a redirect, a dead reader, a
timeout), a missing or unusable key, that the key reaches no output, file or ticket, what
`check-tracker` says and refuses, and the docs."""
import json, os, re, socket, subprocess, sys, threading, time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import REPO, Checks, minimal_path
import fake_jira as fj
from pipeline import Factory

check = Checks()
jira = fj.serve()
I = fj.STATE["issues"]
I.clear()
fj.STATE["next"] = 700
FIELD = "customfield_10050"
A, B = "session-aaaa", "session-bbbb"
KEY = "hb-key-5f1c9e-SECRET"

BEATS = []  # (path, headers, body) of every request the stand-in reader got
MODE = {"status": 204, "delay": 0, "location": None}


class Reader(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *a):
        pass

    def answer(self):
        body = self.rfile.read(int(self.headers.get("content-length") or 0))
        BEATS.append((self.path, {k.lower(): v for k, v in self.headers.items()}, body))
        time.sleep(MODE["delay"])
        self.send_response(MODE["status"])
        if MODE["location"]:
            self.send_header("Location", MODE["location"])
        self.send_header("Content-Length", "0")
        self.end_headers()
    do_POST = do_GET = answer


reader = ThreadingHTTPServer(("127.0.0.1", 0), Reader)
threading.Thread(target=reader.serve_forever, daemon=True).start()
URL = f"http://127.0.0.1:{reader.server_port}/heartbeat"
BOARD = {"factory": "team-a", "stage_field": FIELD}


def patch(cfg):
    cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{jira.server_port}", "project": "PROJ",
                      "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready",
                      "team_dashboard": dict(BOARD)}
    cfg["codehost"] = {"type": "git"}
    cfg["concurrency"] = 30


f = Factory("heartbeat", patch, {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token",
                                 "NO_PROXY": "127.0.0.1,localhost", "no_proxy": "127.0.0.1,localhost",
                                 "PATH": minimal_path()})
JOB, JOBS = str(f.repo / "factory/bin/job"), f.repo / "factory/jobs"
STATE = JOBS / "heartbeat.json"
SAID = []  # everything any command printed


def set_url(url, **more):
    """Set the installed config's heartbeat_url; `...` takes it out."""
    path = f.repo / "factory/config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    board = dict(BOARD, **more)
    if url is not ...:
        board["heartbeat_url"] = url
    cfg["tracker"]["team_dashboard"] = board
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def env(sid, key=KEY, **extra):
    e = {k: v for k, v in f.env.items() if k not in ("CLAUDE_CODE_SESSION_ID", "OPAL_HEARTBEAT_KEY")}
    if sid is not None:
        e["CLAUDE_CODE_SESSION_ID"] = sid
    if key is not None:
        e["OPAL_HEARTBEAT_KEY"] = key
    return dict(e, **extra)


def job(sid, *args, key=KEY):
    r = subprocess.run([JOB, *args], input="", capture_output=True, text=True, encoding="utf-8", env=env(sid, key),
                       timeout=60)
    SAID.append(r.stdout + r.stderr)
    return r


def start_watch(sid, *args, poll="0.3", beat="0.4"):
    return subprocess.Popen([JOB, "watch", *args], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                            encoding="utf-8", env=env(sid, FACTORY_TEST_POLL_SECONDS=poll,
                                                      FACTORY_TEST_HEARTBEAT_SECONDS=beat))


def stop(w):
    w.terminate()
    out, err = w.communicate(timeout=20)
    SAID.append(out + err)
    return out, err


def until(cond, seconds=20):
    end = time.monotonic() + seconds
    while not cond():
        if time.monotonic() > end:
            return False
        time.sleep(0.05)
    return True


def overdue():
    """Make the next command's heartbeat due: the last one went out a while ago."""
    state = json.loads(STATE.read_text(encoding="utf-8"))
    state["sent"] = time.time() - 600
    STATE.write_text(json.dumps(state), encoding="utf-8")


def warnings(r):
    return [l for l in r.stderr.splitlines() if "heartbeat" in l]


def bodies(since=0):
    return [json.loads(b) for _, _, b in BEATS[since:]]


said = lambda r: (r.returncode, r.stdout, r.stderr)
I["PROJ-1"] = {"summary": "First", "labels": ["factory"], "status": "Sprint Ready", "comments": [],
               "description": {"type": "doc", "version": 1, "content": []}}
I["PROJ-2"] = dict(I["PROJ-1"], summary="Second", labels=["factory"], comments=[])

# ================= off ==================
print("--- heartbeat_url unset")
r1 = job(A, "lease", "take")
r2 = job(A, "queue")
w = start_watch(A)
time.sleep(1.5)
out, err = stop(w)
r3 = job(A, "lease", "release")
check("unset: take, a command, a watcher and release make no request, print no warning and write no heartbeat.json",
      not BEATS and not STATE.exists() and r1.stdout == "LEASE: TAKEN watch=off\n" and r3.stdout == "LEASE: RELEASED\n"
      and not any("heartbeat" in x.stderr for x in (r1, r2, r3)) and "heartbeat" not in err, (BEATS, said(r1), said(r3), err))
set_url(None)
r1, r3 = job(A, "lease", "take"), job(A, "lease", "release")
check("unset: a null heartbeat_url is the same", not BEATS and r1.returncode == 0 and r3.returncode == 0
      and not r1.stderr and not r3.stderr, (BEATS, said(r1), said(r3)))

# ================= on ==================
print("--- the heartbeat")
set_url(URL)
r = job(A, "lease", "take")
path, headers, raw = BEATS[0] if BEATS else ("", {}, b"{}")
body = json.loads(raw)
check("take: one heartbeat, a POST to the address as config.json has it", len(BEATS) == 1 and path == "/heartbeat"
      and r.returncode == 0 and r.stdout == "LEASE: TAKEN watch=off\n" and not r.stderr, (BEATS, said(r)))
check("take: the key is in x-api-key, and the body is JSON", headers.get("x-api-key") == KEY
      and headers.get("content-type") == "application/json", headers)
check("take: the body is exactly factory, format, at and stopped", list(body) == ["factory", "format", "at", "stopped"]
      and body["factory"] == "team-a" and body["format"] == 1 and body["stopped"] is False
      and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", body["at"]), body)

n = len(BEATS)
r = job(A, "queue")
check("a holder's command right after another heartbeat sends none", len(BEATS) == n and r.returncode == 0, BEATS[n:])
overdue()
r = job(A, "queue")
check("a holder's command sends one when none went out lately", len(BEATS) == n + 1 and bodies(n)[0]["stopped"] is False
      and r.returncode == 0 and not warnings(r), (BEATS[n:], said(r)))
overdue()
n = len(BEATS)
rb, rn, rp = job(B, "queue"), job(None, "queue"), job(A, "queue", "--peek")
check("another session's command, a person's terminal and `queue --peek` send none",
      len(BEATS) == n and rb.returncode == 0 and rn.returncode == 0 and rp.returncode == 0, BEATS[n:])

overdue()
n = len(BEATS)
r = job(A, "create", "PROJ-1")
jid = r.stdout.strip()
check("a command that moves a job sends one, after its work", r.returncode == 0 and len(BEATS) == n + 1
      and f.state(jid)["stage"] == "intake", (said(r), BEATS[n:]))

for args, poll in (([], "0.3"), (["--idle"], "0.3"), ([], "20")):
    n = len(BEATS)
    w = start_watch(A, *args, "--ignore", "PROJ-1,PROJ-2", poll=poll)
    ok = until(lambda: len(BEATS) >= n + 4)
    out, err = stop(w)
    check(f"`job watch {' '.join(args)}` (a poll every {poll} s) sends one as it starts and one at every beat",
          ok and all(b == dict(body, at=b["at"]) for b in bodies(n)) and "heartbeat" not in err, (len(BEATS) - n, err))
source = (REPO / "factory/bin/job").read_text(encoding="utf-8")
beat = int(re.search(r"^HEARTBEAT_SECONDS = (\d+)", source, re.M).group(1))
check("the watcher's beat is under 60 seconds", 0 < beat < 60, beat)

n = len(BEATS)
w = start_watch(A, "--ignore", "PROJ-1,PROJ-2", beat="30")
until(lambda: len(BEATS) > n)
n = len(BEATS)
r = job(A, "lease", "release")
code = w.wait(timeout=20)
out, err = stop(w)
stops = [b for b in bodies(n) if b["stopped"]]
check("release: exactly one heartbeat with stopped true, and the watcher that then exits 3 sends none",
      r.returncode == 0 and r.stdout == "LEASE: RELEASED\n" and code == 3 and len(BEATS) == n + 1 and len(stops) == 1
      and stops[0] == dict(body, at=stops[0]["at"], stopped=True), (said(r), code, bodies(n), err))
check("release: heartbeat.json goes with the lease", not STATE.exists())
n = len(BEATS)
r = job(A, "queue")
check("with no lease, a command sends none", len(BEATS) == n and r.returncode == 0, BEATS[n:])

# ================= failures ==================
print("--- failures only warn")
dead = socket.socket()
dead.bind(("127.0.0.1", 0))
DEAD = f"http://127.0.0.1:{dead.getsockname()[1]}/heartbeat"
dead.close()
job(A, "lease", "take")
for name, mode, want in (("a 401", {"status": 401}, "refused the key (401)"),
                         ("a 503", {"status": 503}, "can't check keys right now (503)"),
                         ("a 400", {"status": 400}, "couldn't read it (400)"),
                         ("a 500", {"status": 500}, "answered 500"),
                         ("a redirect", {"status": 302, "location": "/elsewhere"}, "answered 302")):
    MODE.update(status=204, delay=0, location=None)
    MODE.update(mode)
    overdue()
    n = len(BEATS)
    r = job(A, "queue")
    check(f"{name}: the command exits 0 with one warning", r.returncode == 0 and len(warnings(r)) == 1
          and r.stderr.startswith("job: warning: ") and want in r.stderr and len(BEATS) == n + 1, said(r))
    overdue()
    r = job(A, "queue")
    check(f"{name}: no second warning in the same run, and no retry", r.returncode == 0 and not warnings(r)
          and len(BEATS) == n + 2, (said(r), BEATS[n:]))
check("a redirect: the key isn't sent after it", not any(p == "/elsewhere" for p, _, _ in BEATS))
MODE.update(status=204, delay=0, location=None)

I["PROJ-2"]["labels"] = ["factory"]
set_url(DEAD)
overdue()
r = job(A, "create", "PROJ-2")
jid2 = r.stdout.strip()
check("a dead reader: `job create` still makes its job, with one warning", r.returncode == 0 and len(warnings(r)) == 1
      and "no answer from" in r.stderr and f.state(jid2)["stage"] == "intake", said(r))
overdue()
(JOBS / jid2 / "intake.md").write_text("DECISION: REJECT\n\n## Summary\n- no\n\n## Why\nNo.\n", encoding="utf-8")
r = job(A, "advance", jid2, "rejected")
check("a dead reader: `job advance` still moves it, with no second warning", r.returncode == 0 and not warnings(r)
      and f.state(jid2)["stage"] == "rejected", said(r))
w = start_watch(A, "--ignore", "PROJ-1,PROJ-2")
time.sleep(2)
alive = w.poll() is None
out, err = stop(w)
check("a dead reader: the watcher goes on, and warns no more in this run", alive and "heartbeat" not in err, err)

set_url(URL)
MODE.update(delay=9)
overdue()
n, start = len(BEATS), time.monotonic()
r = job(A, "queue")
took = time.monotonic() - start
MODE.update(delay=0)
check("a reader that doesn't answer: given up on after a short timeout, with no new warning for no answer",
      r.returncode == 0 and took < 8 and not warnings(r), (took, said(r)))
overdue()
n = len(BEATS)
r = job(A, "lease", "release")
check("a new failure at release is still only a warning", r.returncode == 0 and r.stdout == "LEASE: RELEASED\n"
      and bodies(n)[-1]["stopped"] is True, said(r))
set_url(DEAD)
job(A, "lease", "take", key=None)  # a new run, to warn afresh
r1 = job(A, "lease", "take")
overdue()
r2 = job(A, "queue")
r3 = job(A, "lease", "release")
check("a new run warns again, once", len(warnings(r1)) == 1 and not warnings(r2) and not warnings(r3)
      and r3.returncode == 0, (said(r1), said(r2), said(r3)))
set_url(URL)

# ================= the key ==================
print("--- the key")
n = len(BEATS)
r1 = job(A, "lease", "take", key=None)
r2 = job(A, "queue", key="  ")
r3 = job(A, "lease", "release", key=None)
check("no key: one warning naming OPAL_HEARTBEAT_KEY, nothing sent, and the run goes on",
      len(BEATS) == n and r1.returncode == 0 and len(warnings(r1)) == 1 and "OPAL_HEARTBEAT_KEY isn't in the environment"
      in r1.stderr and not warnings(r2) and not warnings(r3) and r3.stdout == "LEASE: RELEASED\n",
      (BEATS[n:], said(r1), said(r2), said(r3)))
for bad in ("two words-SECRET", "line\nbreak-SECRET", "caf\u00e9-SECRET"):
    r = job(A, "lease", "take", key=bad)
    check(f"a key a header can't carry ({bad!r}): one warning without it, nothing sent", len(BEATS) == n
          and r.returncode == 0 and len(warnings(r)) == 1 and "SECRET" not in r.stderr, said(r))
    job(A, "lease", "release", key=bad)
files = [p for p in f.repo.rglob("*") if p.is_file() and ".git" not in p.parts]
leaks = [str(p) for p in files if KEY.encode() in p.read_bytes()]
check("the key is in no output, no file under the repo and no request to Jira",
      not any(KEY in text or "SECRET" in text for text in SAID) and not leaks
      and KEY not in json.dumps([e for e in fj.LOG], default=str) and len(files) > 20, leaks)

# ================= settings ==================
print("--- check-tracker")
for name, url in (("plain http to another machine", "http://example.com/heartbeat"), ("no scheme", "example.com/heartbeat"),
                  ("another scheme", "ftp://example.com/x"), ("a number", 5), ("an empty string", ""),
                  ("a space", "https://example.com/a b"), ("no host", "https:///heartbeat"),
                  ("a password", "https://u:p@example.com/heartbeat")):
    set_url(url)
    r = job(A, "check-tracker")
    check(f"check-tracker refuses {name}", r.returncode != 0 and len(r.stderr.splitlines()) == 1
          and "tracker.team_dashboard.heartbeat_url must be an https:// address" in r.stderr, r.stderr)
n = len(BEATS)
r1 = job(A, "lease", "take")
r2 = job(A, "lease", "release")
check("a bad heartbeat_url: the run warns once, sends nothing and goes on", len(BEATS) == n and r1.returncode == 0
      and len(warnings(r1)) == 1 and "heartbeat_url must be" in r1.stderr and r2.returncode == 0 and not warnings(r2),
      (said(r1), said(r2)))
for url in ("https://floor.example.com/heartbeat", URL, "http://localhost:8787/heartbeat"):
    set_url(url)
    r1, r2 = job(None, "check-tracker"), job(None, "check-tracker", key=None)
    check(f"check-tracker accepts {url}, and says whether the key is set, sending nothing",
          r1.returncode == 0 and f"heartbeat to {url}" in r1.stdout and "OPAL_HEARTBEAT_KEY is set" in r1.stdout
          and r2.returncode == 0 and "OPAL_HEARTBEAT_KEY isn't set" in r2.stdout and len(BEATS) == n, (said(r1), said(r2)))
set_url(...)
r = job(None, "check-tracker")
check("check-tracker says nothing of a heartbeat when it's off", r.returncode == 0 and "heartbeat to" not in r.stdout, said(r))

print("--- docs")
install = (REPO / "INSTALL.md").read_text(encoding="utf-8")
check("INSTALL.md names the setting, the variable and who issues the key",
      all(x in install for x in ('"heartbeat_url"', "OPAL_HEARTBEAT_KEY", "infra/deploy.py key")))

check.finish()
