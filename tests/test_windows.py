"""Windows behaviour, simulated on macOS or Linux (it can't run real Windows):

- the scripts' launcher finds Python as python3, python or py, and skips a
  Microsoft Store python3 stub;
- job.json locking works through msvcrt when fcntl is missing;
- the gate's checks lock works through msvcrt too: a second run waits for the
  first, and gives up after its timeout when the first never lets go;
- save() tries a replace of job.json again while a reader has it open, and
  `job queue --peek`'s unlocked read tries again after a sharing error or a
  half-written file;
- the gate picks Git Bash on Windows, never C:\\Windows\\System32\\bash.exe (WSL).
"""
import multiprocessing as mp
import os, subprocess, sys, time, types
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, LIB, REPO, Checks, workdir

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

def windows_lock():
    """job's lock block as Windows runs it: no fcntl, msvcrt present (backed by lockf here)."""
    fake = types.ModuleType("msvcrt"); fake.LK_LOCK = 1
    def locking(fd, mode, n):
        assert mode == fake.LK_LOCK and n == 1
        os.lockf(fd, os.F_LOCK, 0)
    fake.locking = locking
    sys.modules["fcntl"] = None  # `import fcntl` raises ImportError
    sys.modules["msvcrt"] = fake
    ns = {}
    exec(BLOCK, ns)
    assert "msvcrt" in ns and "fcntl" not in ns
    return ns["lock_file"]

def holder(path, ready, release):
    lock = windows_lock(); f = open(path, "w"); lock(f); ready.set(); release.wait()

def waiter(path, out):
    lock = windows_lock(); f = open(path, "w"); t = time.monotonic(); lock(f); out.put(time.monotonic() - t)

GATE_SRC = (REPO / "factory" / "bin" / "gate").read_text()
GATE_BLOCK = GATE_SRC[GATE_SRC.index("try:  # checks locks"):GATE_SRC.index("ROOT = ")]

def windows_checks_lock():
    """gate's checks lock block as Windows runs it: no fcntl, msvcrt's LK_NBLCK backed by a non-blocking lockf."""
    fake = types.ModuleType("msvcrt"); fake.LK_NBLCK = 2
    def locking(fd, mode, n):
        assert mode == fake.LK_NBLCK and n == 1
        os.lockf(fd, os.F_TLOCK, 0)  # raises OSError when another process holds it, like LK_NBLCK
    fake.locking = locking
    sys.modules["fcntl"] = None
    sys.modules["msvcrt"] = fake
    ns = {"time": time}  # gate imports time at the top
    exec(GATE_BLOCK, ns)
    assert "msvcrt" in ns and "fcntl" not in ns
    return ns["wait_for_lock"]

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

# ---- unlocked reads: save()'s replace and --peek's read ------------------------
def job_function(name):
    """One top-level function's source from factory/bin/job."""
    start = SRC.index(f"\ndef {name}(") + 1
    return SRC[start:SRC.index("\n\n\n", start)]

class Refused(Exception):
    pass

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
    unlocked_read_cases()
    finder_cases()
    check.finish()
