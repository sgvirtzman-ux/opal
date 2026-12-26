"""Windows behaviour, simulated on macOS or Linux (it can't run real Windows):

- the scripts' launcher finds Python as python3, python or py, and skips a
  Microsoft Store python3 stub;
- job.json locking works through msvcrt when fcntl is missing;
- the gate's checks lock works through msvcrt too: a second run waits for the
  first, and gives up after its timeout when the first never lets go;
- only EACCES, a lock another process holds, is waited on: any other lock error
  (EINVAL, EBADF) stops `gate` with exit 2 and `job` with exit 1 at once, naming
  the lock file, on the fcntl path too; `gate --hook` lets the stop through, a
  heartbeat only warns, and `job merge` stays in `merging`. The real scripts run
  with a sitecustomize.py that takes fcntl away and plants the fake msvcrt;
- save() tries a replace of job.json again while a reader has it open, and
  `job queue --peek`'s unlocked read tries again after a sharing error or a
  half-written file;
- the gate picks Git Bash on Windows, never C:\\Windows\\System32\\bash.exe (WSL).
"""
import errno, json
import multiprocessing as mp
import os, subprocess, sys, time, types
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, FAKE_BIN, LIB, REPO, Checks, workdir
from pipeline import Factory

check = Checks()

# ---- launcher ---------------------------------------------------------------
def launcher_cases():
    w = workdir("launcher")
    for d in ("only-python", "only-py", "stub-first", "none"):
        (w / d).mkdir()
    os.symlink(sys.executable, w / "only-python" / "python")
    os.symlink(sys.executable, w / "only-py" / "py")
    stub = w / "stub-first" / "python3"
    stub.write_text('#!/bin/sh\necho "Python was not found; run without arguments to install from the Microsoft Store" >&2\nexit 9009\n')
    stub.chmod(0o755)
    os.symlink(sys.executable, w / "stub-first" / "python")
    return w

w = launcher_cases()
job = str(REPO / "factory" / "bin" / "job")
for d, label in (("only-python", "only `python` on PATH"), ("only-py", "only `py` on PATH"),
                 ("stub-first", "a Store python3 stub ahead of a real python")):
    r = subprocess.run([job, "--help"], capture_output=True, text=True, env={"PATH": str(w / d), "PYTHONDONTWRITEBYTECODE": "1"})
    check(f"launcher: {label}", r.returncode == 0 and r.stdout.startswith("The only writer"), r.stdout + r.stderr)
r = subprocess.run([job, "--help"], capture_output=True, text=True, env={"PATH": str(w / "none"), "PYTHONDONTWRITEBYTECODE": "1"})
check("launcher: no Python at all gives a clear message",
      r.returncode == 1 and "needs Python 3.10 or later" in r.stderr, r.stderr)
r = subprocess.run([sys.executable, job, "--help"], capture_output=True, text=True, env=BASE_ENV)
check("launcher: running through Python directly still works", r.stdout.startswith("The only writer"), r.stderr)

# ---- msvcrt lock path -------------------------------------------------------
SRC = (REPO / "factory" / "bin" / "job").read_text()
BLOCK = SRC[SRC.index("try:  # job.json locks"):SRC.index("ROOT = ")]

class Refused(Exception):
    pass

def fake_msvcrt(faults=()):
    """msvcrt as Windows has it, backed by lockf: LK_NBLCK only, and a held lock is EACCES (lockf says EAGAIN on
    Linux). The first calls fail with the errnos in `faults` instead; `calls` counts them all."""
    fake = types.ModuleType("msvcrt"); fake.LK_NBLCK = 2; fake.calls = 0
    faults = list(faults)
    def locking(fd, mode, n):
        assert mode == fake.LK_NBLCK and n == 1
        fake.calls += 1
        if faults:
            code = faults.pop(0)
            raise OSError(code, os.strerror(code))
        try:
            os.lockf(fd, os.F_TLOCK, 0)
        except BlockingIOError:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES)) from None
    fake.locking = locking
    return fake

def run_as_windows(block, ns, fake):
    """Run a script's lock block with no fcntl and the fake msvcrt; its namespace."""
    saved = {name: sys.modules.get(name) for name in ("fcntl", "msvcrt")}
    sys.modules["fcntl"] = None  # `import fcntl` raises ImportError
    sys.modules["msvcrt"] = fake
    try:
        exec(block, ns)
    finally:
        for name, module in saved.items():
            if module is None:
                del sys.modules[name]
            else:
                sys.modules[name] = module
    assert "msvcrt" in ns and "fcntl" not in ns
    return ns

def windows_lock(fake=None):
    """job's lock_file as Windows runs it."""
    # job imports errno and defines Refused outside the block
    return run_as_windows(BLOCK, {"errno": errno, "Refused": Refused}, fake or fake_msvcrt())["lock_file"]

def holder(path, ready, release):
    lock = windows_lock(); f = open(path, "w"); lock(f); ready.set(); release.wait()

def waiter(path, out):
    lock = windows_lock(); f = open(path, "w"); t = time.monotonic(); lock(f); out.put(time.monotonic() - t)

GATE_SRC = (REPO / "factory" / "bin" / "gate").read_text()
GATE_BLOCK = GATE_SRC[GATE_SRC.index("try:  # checks locks"):GATE_SRC.index("ROOT = ")]

def windows_checks_lock(fake=None):
    """gate's wait_for_lock as Windows runs it."""
    # gate imports errno and time at the top
    return run_as_windows(GATE_BLOCK, {"errno": errno, "time": time}, fake or fake_msvcrt())["wait_for_lock"]

def checks_holder(path, ready, release):
    wait = windows_checks_lock(); f = open(path, "w"); assert wait(f, 5, lambda: None); ready.set(); release.wait()

def checks_waiter(path, seconds, out):
    wait = windows_checks_lock(); f = open(path, "w"); said = []; t = time.monotonic()
    got = wait(f, seconds, lambda: said.append(1)); out.put((got, time.monotonic() - t, len(said)))

def checks_lock_cases():
    path = str(workdir("checks-lock") / "checks.lock")
    ready, release, out = mp.Event(), mp.Event(), mp.Queue()
    a = mp.Process(target=checks_holder, args=(path, ready, release)); a.start(); ready.wait()
    b = mp.Process(target=checks_waiter, args=(path, 30, out)); b.start()
    time.sleep(1.5)
    held = b.is_alive()
    release.set(); a.join(); got, waited, said = out.get(timeout=10); b.join()
    check("msvcrt checks lock: a second run waits for the first, then takes it",
          held and got and waited >= 1.4 and said == 1, (held, got, waited, said))
    ready, release, out = mp.Event(), mp.Event(), mp.Queue()
    a = mp.Process(target=checks_holder, args=(path, ready, release)); a.start(); ready.wait()
    b = mp.Process(target=checks_waiter, args=(path, 2, out)); b.start()
    got, waited, said = out.get(timeout=30); b.join()
    release.set(); a.join()
    check("msvcrt checks lock: a run gives up after the timeout when the first never lets go",
          not got and 1.9 <= waited < 5 and said == 1, (got, waited, said))

def failure(call):
    """(the exception a call raised or None, the seconds it took)"""
    t = time.monotonic()
    try:
        call()
        raised = None
    except Exception as e:
        raised = e
    return raised, time.monotonic() - t

def lock_error_cases():
    """A lock error that isn't contention is raised, not waited on."""
    path = str(workdir("lock-errors") / "x.lock")
    for code in (errno.EINVAL, errno.EBADF):
        name = errno.errorcode[code]
        with open(path, "w") as f:
            fake = fake_msvcrt([code])
            e, took = failure(lambda: windows_lock(fake)(f))
            check(f"msvcrt lock: {name} is Refused at once, naming the lock file and the error",
                  isinstance(e, Refused) and str(e) == f"can't lock {path}: [Errno {code}] {os.strerror(code)}"
                  and took < 1 and fake.calls == 1, (e, took, fake.calls))
            fake, said = fake_msvcrt([code]), []
            e, took = failure(lambda: windows_checks_lock(fake)(f, 30, lambda: said.append(1)))
            check(f"msvcrt checks lock: {name} is raised at once, with no waiting",
                  isinstance(e, OSError) and e.errno == code and took < 1 and fake.calls == 1 and not said,
                  (e, took, fake.calls, said))
    with open(path, "w") as f:
        fake = fake_msvcrt([errno.EACCES, errno.EINVAL])
        e, took = failure(lambda: windows_lock(fake)(f))
        check("msvcrt lock: held first, then EINVAL: Refused on the second try",
              isinstance(e, Refused) and fake.calls == 2 and took < 2, (e, took, fake.calls))
        fake, said = fake_msvcrt([errno.EACCES, errno.EINVAL]), []
        e, took = failure(lambda: windows_checks_lock(fake)(f, 30, lambda: said.append(1)))
        check("msvcrt checks lock: held first, then EINVAL: raised on the second try",
              isinstance(e, OSError) and e.errno == errno.EINVAL and fake.calls == 2 and len(said) == 1 and took < 3,
              (e, took, fake.calls, said))

    # load() keeps only a file it has locked, so the next load() tries again.
    jobs = workdir("load-again")
    (jobs / "007-x").mkdir()
    (jobs / "007-x" / "job.json").write_text('{"id": "007-x"}\n', encoding="utf-8")
    fake, files = fake_msvcrt([errno.EINVAL]), []
    lock = windows_lock(fake)
    ns = {"json": json, "job_dir": lambda i: jobs / i, "_locks": {}, "_on_disk": {}, "Refused": Refused,
          "lock_file": lambda f: (files.append(f), lock(f))}
    exec(job_function("load"), ns)
    e, _ = failure(lambda: ns["load"]("007-x"))
    check("load(): after a failed lock the file is closed and not kept",
          isinstance(e, Refused) and ns["_locks"] == {} and files[0].closed, (e, ns["_locks"]))
    got = ns["load"]("007-x")
    check("load(): the same job loaded again tries the lock again, and holds it",
          got == {"id": "007-x"} and fake.calls == 2 and ns["_locks"] == {"007-x": files[1]} and not files[1].closed,
          (got, fake.calls, ns["_locks"]))
    files[1].close()

# ---- lock errors, end to end --------------------------------------------------
# FAKE_LOCK=msvcrt takes fcntl away and plants a msvcrt like fake_msvcrt(); FAKE_LOCK=fcntl keeps the real one.
# FAKE_LOCK_FAIL=<script>:<count> makes that script's first <count> lock calls fail with EINVAL.
SITECUSTOMIZE = """import errno, os, sys
import subprocess  # looks for msvcrt itself, so before the fake is there

script, _, count = os.environ.get("FAKE_LOCK_FAIL", "").partition(":")
left = [int(count or 0)]

def fail_if_told():
    if os.path.basename(sys.argv[0]) == script and left[0]:
        left[0] -= 1
        raise OSError(errno.EINVAL, os.strerror(errno.EINVAL))

if os.environ.get("FAKE_LOCK") == "fcntl":
    import fcntl
    flock = fcntl.flock
    def failing(f, mode):
        fail_if_told()
        return flock(f, mode)
    fcntl.flock = failing
elif os.environ.get("FAKE_LOCK") == "msvcrt":
    import types
    fake = types.ModuleType("msvcrt")
    fake.LK_NBLCK = 2
    def locking(fd, mode, n):
        assert mode == fake.LK_NBLCK and n == 1
        fail_if_told()
        try:
            os.lockf(fd, os.F_TLOCK, 0)
        except BlockingIOError:
            raise PermissionError(errno.EACCES, os.strerror(errno.EACCES)) from None
    fake.locking = locking
    sys.modules["fcntl"] = None
    sys.modules["msvcrt"] = fake
"""
EINVAL_TEXT = f"[Errno {errno.EINVAL}] {os.strerror(errno.EINVAL)}"

def lock_error_scripts():
    site = workdir("lock-errors-site")
    (site / "sitecustomize.py").write_text(SITECUSTOMIZE, encoding="utf-8")
    gh_state, gh_log = site / "gh_state.json", site / "gh_log.jsonl"
    gh_state.write_text(json.dumps({"issues": {n: {"title": f"Lock {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                                   "state": "OPEN", "comments": []} for n in (1, 2)}}))
    gh_log.write_text("")
    def github(cfg):
        cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 50
    f = Factory("lock-errors", github, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "PYTHONPATH": str(site),
                                        "FAKE_GH_STATE": str(gh_state), "FAKE_GH_LOG": str(gh_log)})
    f.env.pop("CLAUDE_CODE_SESSION_ID", None)
    ran = f.work / "checks-ran"
    (f.repo / "factory/checks.sh").write_text(f'#!/usr/bin/env bash\nset -euo pipefail\ntouch "{ran}"\ntest -f README.md\n')

    def run(name, *args, stdin=None, path="msvcrt", fail=None, **env):
        t = time.monotonic()
        r = subprocess.run([str(f.repo / "factory/bin" / name), *args], input=stdin or "", capture_output=True, text=True,
                           timeout=120, env=dict(f.env, FAKE_LOCK=path, FAKE_LOCK_FAIL=fail or "", **env))
        return r.returncode, r.stdout, r.stderr, time.monotonic() - t

    # The gate: exit 2, one line on stderr, nothing run or written.
    jid = f.job("create", "1").stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    f.bin("route", jid); f.job("advance", jid, "spec")
    (d / "spec.md").write_text("# Lock 1\n\n> Issue: x\n")
    f.job("advance", jid, "build")
    f.commit_and_push(jid, "a.txt", "first\n")
    want = f"gate: can't lock {d / 'checks.lock'}: {EINVAL_TEXT}\n"
    for args, path in (([jid], "msvcrt"), ([jid, "--try"], "msvcrt"), ([jid, "--merge"], "msvcrt"), ([jid], "fcntl")):
        code, out, err, took = run("gate", *args, path=path, fail="gate:99")
        shown = " ".join(["gate <id>", *args[1:]])
        check(f"{path} lock error: {shown} exits 2 at once with one `can't lock` line",
              code == 2 and out == "" and err == want and took < 20, (code, out, err, took))
        check(f"{path} lock error: {shown} writes nothing and never runs the checks script",
              list((d / "round-1").iterdir()) == [] and not ran.exists(), list((d / "round-1").iterdir()))
    transcript = f.work / "transcript.jsonl"
    transcript.write_text(json.dumps({"message": {"content": f"Job: {jid}. Build round 1. Port: 5100."}}) + "\n")
    code, out, err, _ = run("gate", "--hook", stdin=json.dumps({"agent_transcript_path": str(transcript)}), fail="gate:99")
    check("msvcrt lock error: gate --hook exits 0 with a note naming the lock file and the error",
          code == 0 and err == want.rstrip("\n") + ", so the stop hook skipped the checks; the gate decides.\n"
          and not ran.exists(), (code, out, err))
    code, out, err, _ = run("gate", jid)
    check("msvcrt: without the failure, gate <id> passes", code == 0 and "GATE: PASS" in out and ran.exists(), (code, out, err))

    # job: exit 1, the job untouched.
    def record():
        return [(d / name).read_bytes() for name in ("job.json", "events.jsonl")]
    before = record()  # the gate's PASS isn't synced yet, so a sync that got through would change both
    for path in ("msvcrt", "fcntl"):
        code, out, err, took = run("job", "sync", jid, path=path, fail="job:99")
        check(f"{path} lock error: job sync exits 1 at once with `can't lock`, and changes nothing",
              code == 1 and out == "" and err == f"job: can't lock {d / '.lock'}: {EINVAL_TEXT}\n" and took < 10
              and record() == before, (code, out, err, took, record() == before))

    # The lease: take, watcher and release fail; a heartbeat only warns.
    lease, session = f.repo / "factory/jobs/lease.json", {"CLAUDE_CODE_SESSION_ID": "s1"}
    lease_error = f"can't lock {f.repo / 'factory/jobs/lease.lock'}: {EINVAL_TEXT}\n"
    code, out, err, took = run("job", "lease", "take", fail="job:99", **session)
    check("msvcrt lock error: job lease take exits 1 at once, naming lease.lock, and writes no lease.json",
          code == 1 and out == "" and err == f"job: {lease_error}" and took < 10 and not lease.exists(), (code, out, err, took))
    code, out, err, _ = run("job", "lease", "take", **session)
    check("msvcrt: without the failure, job lease take takes it", code == 0 and lease.exists(), (code, out, err))
    held = lease.read_bytes()
    for args in (["watcher", "t1"], ["release"]):
        code, out, err, _ = run("job", "lease", *args, fail="job:99", **session)
        check(f"msvcrt lock error: job lease {args[0]} exits 1 and leaves the lease alone",
              code == 1 and err == f"job: {lease_error}" and lease.read_bytes() == held, (code, out, err))
    code, out, err, _ = run("job", "sync", jid, fail="job:1", **session)  # the heartbeat locks first
    check("msvcrt lock error in the heartbeat only: job sync warns with the error and does its work",
          code == 0 and err == f"job: warning: the lease's heartbeat wasn't refreshed: {lease_error}"
          and record() != before, (code, out, err))
    run("job", "lease", "release", **session)

    # job merge, with only the gate's lock failing.
    jid = f.to_handoff_ready("2", "Merge with a lock error", "b.txt")
    f.team_commit_on_main("team-b.txt")
    d, gated, branch, gh_before = f.dir(jid), f.gated(jid), f.state(jid)["branch"], len(gh_log.read_text())
    code, out, err, _ = run("job", "merge", jid, fail="gate:99")
    check("lock error in the merge gate: job merge exits 1 with the gate's error, not as failed checks",
          code == 1 and f"gate: can't lock {d / 'checks.lock'}: {EINVAL_TEXT}" in err and f"{jid} stays in merging" in err
          and f"factory/bin/job merge {jid}" in err and "The gate failed after syncing" not in out + err
          and "Traceback" not in err, (code, out, err))
    calls = gh_log.read_text()[gh_before:]
    check("lock error in the merge gate: still merging, no escalation, nothing pushed or merged",
          f.state(jid)["stage"] == "merging" and (d / "decision.md").read_text().startswith("APPROVE")
          and not (d / "round-1/merge-checks.md").exists() and f.origin_head(branch) == gated
          and not any(f'"{word}"' in calls for word in ("merge", "comment", "edit", "ready")),
          (f.state(jid)["stage"], f.origin_head(branch), gated, calls))
    code, out, err, _ = run("job", "merge", jid)
    check("lock error in the merge gate: run again without it, job merge finishes as usual",
          code == 0 and f.state(jid)["stage"] == "merged", (code, out, err, f.state(jid)["stage"]))

# ---- unlocked reads: save()'s replace and --peek's read ------------------------
def job_function(name):
    """One top-level function's source from factory/bin/job."""
    start = SRC.index(f"\ndef {name}(") + 1
    return SRC[start:SRC.index("\n\n\n", start)]

def sharing_violation():
    return PermissionError(13, "The process cannot access the file because it is being used by another process")

def unlocked_read_cases():
    import json, pathlib
    jobs = workdir("unlocked-read")
    (jobs / "007-x").mkdir()
    path = jobs / "007-x" / "job.json"
    path.write_text('{"id": "007-x", "v": 0}\n', encoding="utf-8")
    ns = {"json": json, "time": time, "job_dir": lambda i: jobs / i, "log_events": lambda job: None, "_on_disk": {},
          "Refused": Refused}
    exec(job_function("until_allowed"), ns)
    exec(job_function("save"), ns)
    exec(job_function("read_job"), ns)
    read = lambda: json.loads(path.read_text(encoding="utf-8"))

    # Windows refuses to replace job.json while a reader has it open.
    real_replace, refusals = pathlib.Path.replace, {"left": 0}
    def replace(self, target):
        if refusals["left"]:
            refusals["left"] -= 1
            raise sharing_violation()
        return real_replace(self, target)
    pathlib.Path.replace = replace
    try:
        refusals["left"] = 2
        ns["save"]({"id": "007-x", "v": 1})
        check("save(): a replace refused twice (a reader has job.json open) is tried again and lands",
              refusals["left"] == 0 and read() == {"id": "007-x", "v": 1}, (refusals, read()))
        refusals["left"], t = 10 ** 9, time.monotonic()
        try:
            ns["save"]({"id": "007-x", "v": 2})
            raised = None
        except PermissionError as e:
            raised = e
        took = time.monotonic() - t
        check("save(): a replace refused every time raises PermissionError within 3 seconds",
              raised is not None and took < 3 and read() == {"id": "007-x", "v": 1}, (raised, took))
    finally:
        pathlib.Path.replace = real_replace

    # The unlocked reader hits a sharing error, or a file mid-write, and tries again.
    real_read, faults = pathlib.Path.read_text, []
    def read_text(self, *a, **k):
        if self.name == "job.json" and faults:
            fault = faults.pop(0) if faults[0] != "always" else "always"
            if fault == "partial":
                return '{"id": "007-'
            raise sharing_violation()
        return real_read(self, *a, **k)
    pathlib.Path.read_text = read_text
    try:
        faults[:] = ["denied", "denied"]
        got = ns["read_job"]("007-x")
        check("--peek's read: refused twice with PermissionError, it tries again and returns the job",
              got == {"id": "007-x", "v": 1} and not faults, (got, faults))
        faults[:] = ["partial", "denied", "partial"]
        got = ns["read_job"]("007-x")
        check("--peek's read: incomplete JSON on its first attempts, it tries again and returns the job",
              got == {"id": "007-x", "v": 1} and not faults, (got, faults))
        faults[:], t = ["always"], time.monotonic()
        try:
            ns["read_job"]("007-x")
            err = None
        except Refused as e:
            err = str(e)
        took = time.monotonic() - t
        check("--peek's read: refused every time, it gives up after about a second with an error naming the job",
              err is not None and "007-x" in err and 0.9 <= took < 3, (err, took))
    finally:
        pathlib.Path.read_text = real_read
    check("--peek's read: a job folder deleted since it was listed is skipped", ns["read_job"]("008-gone") is None)

# ---- Git Bash finder ----------------------------------------------------------
def finder_cases():
    sys.path.insert(0, str(LIB))
    import shell
    s = workdir("bash-finder")
    for d in ("Windows/System32", "Git/bin", "Git/usr/bin", "Git/mingw64/libexec/git-core",
              "GitUsrOnly/usr/bin", "GitUsrOnly/mingw64/libexec/git-core"):
        (s / d).mkdir(parents=True)
    for f in ("Windows/System32/bash.exe", "Git/bin/bash.exe", "Git/usr/bin/bash.exe", "GitUsrOnly/usr/bin/bash.exe"):
        (s / f).touch()
    wsl, gitbash = str(s / "Windows/System32/bash.exe"), str(s / "Git/bin/bash.exe")
    git = lambda root: (lambda: str(s / root / "mingw64/libexec/git-core"))
    nogit = lambda: None
    win = dict(platform="win32")
    cases = [
        ("off Windows: plain bash", dict(config={}, platform="linux"), "bash"),
        ("CLAUDE_CODE_GIT_BASH_PATH wins", dict(config={}, environ={"CLAUDE_CODE_GIT_BASH_PATH": gitbash}, git_exec_path=nogit, which=lambda n: wsl, **win), gitbash),
        ("an env var pointing at System32 is ignored", dict(config={}, environ={"CLAUDE_CODE_GIT_BASH_PATH": wsl}, git_exec_path=git("Git"), which=lambda n: wsl, **win), gitbash),
        ("found from git --exec-path", dict(config={}, environ={}, git_exec_path=git("Git"), which=lambda n: wsl, **win), gitbash),
        ("Git with only usr/bin/bash.exe", dict(config={}, environ={}, git_exec_path=git("GitUsrOnly"), which=lambda n: wsl, **win), str(s / "GitUsrOnly/usr/bin/bash.exe")),
        ("Git's bash on PATH", dict(config={}, environ={}, git_exec_path=nogit, which=lambda n: gitbash, **win), gitbash),
        ("only WSL's bash: clear error", dict(config={}, environ={}, git_exec_path=nogit, which=lambda n: wsl, **win), shell.ShellError),
        ("config.json bash honored", dict(config={"bash": gitbash}, environ={}, git_exec_path=nogit, which=lambda n: wsl, **win), gitbash),
        ("config.json bash that doesn't exist: clear error", dict(config={"bash": str(s / "nope/bash.exe")}, platform="linux"), shell.ShellError),
    ]
    for name, kw, want in cases:
        try:
            got = shell.find_bash(**kw)
        except shell.ShellError:
            got = shell.ShellError
        check(f"bash finder: {name}", got == want, got)

if __name__ == "__main__":
    path = str(workdir("lock") / ".lock")
    ready, release, out = mp.Event(), mp.Event(), mp.Queue()
    a = mp.Process(target=holder, args=(path, ready, release)); a.start(); ready.wait()
    b = mp.Process(target=waiter, args=(path, out)); b.start()
    time.sleep(1.0)
    held = b.is_alive()
    release.set(); a.join(); waited = out.get(timeout=5); b.join()
    check("msvcrt lock: a second process waits for the first", held and waited >= 0.9, waited)
    checks_lock_cases()
    lock_error_cases()
    lock_error_scripts()
    unlocked_read_cases()
    finder_cases()
    check.finish()
