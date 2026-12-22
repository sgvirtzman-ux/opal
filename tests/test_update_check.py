"""factory/bin/update-check: compares factory/reference.json's commit with the reference
branch's head through one read-only `git ls-remote`, and says CURRENT, AVAILABLE, BLOCKED
or UNKNOWN in one line, always exiting 0. The reference is a local bare repo behind a
fake https URL that git rewrites with `url.<path>.insteadOf`: no network."""
import json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks, workdir

check = Checks()
SCRIPT = REPO / "factory" / "bin" / "update-check"
FAKE_URL = "https://reference.example/factory"
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
work = workdir("update-check")

def git(*a, cwd):
    return subprocess.run(GIT + list(a), cwd=cwd, check=True, capture_output=True, text=True).stdout.strip()

# The reference: a bare repo, and a clone to move its main branch.
ref, refwork = work / "ref.git", work / "refwork"
git("init", "-q", "--bare", str(ref), cwd=work)
git("clone", "-q", str(ref), str(refwork), cwd=work)
def push_commit(name):
    (refwork / name).write_text(name, encoding="utf-8")
    git("add", name, cwd=refwork); git("commit", "-qm", name, cwd=refwork); git("push", "-q", "origin", "HEAD:main", cwd=refwork)
    return git("rev-parse", "HEAD", cwd=refwork)
first = push_commit("one.txt")

# Every git the script runs goes through this wrapper, which logs its arguments.
wrap, git_log = work / "wrap", work / "git.log"
wrap.mkdir()
(wrap / "git").write_text(f'#!/bin/sh\nprintf \'%s\\n\' "$*" >> "{git_log}"\nexec "{shutil.which("git")}" "$@"\n', encoding="utf-8")
(wrap / "git").chmod(0o755)

def env_for(target):
    return dict(BASE_ENV, PATH=str(wrap) + os.pathsep + BASE_ENV["PATH"], GIT_CONFIG_COUNT="1",
                GIT_CONFIG_KEY_0=f"url.{target}.insteadOf", GIT_CONFIG_VALUE_0=FAKE_URL)
ENV = env_for(ref)

def make_install(name, record, config=None, repo=True):
    """A throwaway install: the script, a config.json, factory/jobs/ and the record; a clean committed repo if `repo`."""
    root = work / name
    (root / "factory/bin").mkdir(parents=True); (root / "factory/jobs").mkdir()
    shutil.copy2(SCRIPT, root / "factory/bin/update-check")
    (root / "factory/config.json").write_text(json.dumps(config or {"base_branch": "main"}), encoding="utf-8")
    if record is not None:
        (root / "factory/reference.json").write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
    if repo:
        (root / ".gitignore").write_text("factory/jobs/\n", encoding="utf-8")
        git("init", "-q", cwd=root); git("add", "-A", cwd=root); git("commit", "-qm", "install", cwd=root)
    return root

def run(root, env=ENV, *args):
    git_log.unlink(missing_ok=True)
    r = subprocess.run([str(root / "factory/bin/update-check"), *args], capture_output=True, text=True,
                       encoding="utf-8", env=env, timeout=30)
    return r.returncode, r.stdout, r.stderr

def one_line(out):
    return out.count("\n") == 1 and out.startswith("UPDATE: ")

def git_calls():
    return git_log.read_text(encoding="utf-8").splitlines() if git_log.exists() else []

def snapshot(root):
    files = sorted(p.relative_to(root).as_posix() for p in root.rglob("*") if ".git" not in p.relative_to(root).parts)
    return (git("rev-parse", "HEAD", cwd=root), git("for-each-ref", cwd=root), git("status", "--porcelain", cwd=root),
            (root / "factory/reference.json").read_bytes(), files)

record = {"url": FAKE_URL, "branch": "main", "commit": first}
inst = make_install("install", record)
before = snapshot(inst)

# 1. Up to date.
code, out, err = run(inst)
check("up to date: UPDATE: CURRENT <short>, exit 0", code == 0 and out == f"UPDATE: CURRENT {first[:7]}\n",
      (code, out, err))
check("only git ls-remote <url> refs/heads/<branch> reaches the reference",
      git_calls() == [f"ls-remote {FAKE_URL} refs/heads/main"], git_calls())

# 2. The reference moved.
second = push_commit("two.txt")
code, out, err = run(inst)
check("reference moved: UPDATE: AVAILABLE <old> -> <new>, exit 0",
      code == 0 and out == f"UPDATE: AVAILABLE {first[:7]} -> {second[:7]} ({FAKE_URL} main)\n", (code, out, err))

# 3. The reference can't be reached.
code, out, err = run(inst, env_for(work / "no-such-repo.git"))
check("unreachable reference: UPDATE: UNKNOWN with git's reason, exit 0",
      code == 0 and one_line(out) and out.startswith("UPDATE: UNKNOWN ") and "ls-remote" in out and not err,
      (code, out, err))

# 4. No record: an install from before update checks.
bare = make_install("no-record", None)
code, out, err = run(bare)
check("no reference.json: UPDATE: UNKNOWN that says to update by hand, exit 0",
      code == 0 and one_line(out) and out.startswith("UPDATE: UNKNOWN ") and "by hand" in out and not git_calls(),
      (code, out, err, git_calls()))

# 5. A record git must never see.
for label, bad in [("not https", dict(record, url="ssh://reference.example/factory")),
                   ("credentials", dict(record, url=FAKE_URL.replace("//", "//user:t0ken@"))),
                   ("option-like", dict(record, url="--upload-pack=touch pwned"))]:
    code, out, err = run(make_install(f"bad-url-{label.replace(' ', '-')}", bad))
    check(f"url {label}: UPDATE: UNKNOWN, git never run with it",
          code == 0 and one_line(out) and out.startswith("UPDATE: UNKNOWN ") and "t0ken" not in out and not git_calls(),
          (code, out, err, git_calls()))
for label, bad in [("branch", dict(record, branch="-main")), ("commit", dict(record, commit=first[:7])),
                   ("missing key", {"url": FAKE_URL, "branch": "main"})]:
    code, out, err = run(make_install(f"bad-{label.replace(' ', '-')}", bad))
    check(f"bad {label}: UPDATE: UNKNOWN, git never run", code == 0 and one_line(out)
          and out.startswith("UPDATE: UNKNOWN ") and not git_calls(), (code, out, err, git_calls()))
broken = make_install("not-json", None)
(broken / "factory/reference.json").write_text("{not json", encoding="utf-8")
code, out, err = run(broken)
check("reference.json isn't JSON: UPDATE: UNKNOWN, exit 0", code == 0 and one_line(out)
      and out.startswith("UPDATE: UNKNOWN ") and not git_calls(), (code, out, err))

# 6. A job mid-stage blocks the update; one waiting on a person doesn't.
jobs = inst / "factory/jobs"
for jid, stage in [("001-mid", "build"), ("002-waits", "needs-human"), ("003-shelf", "parked")]:
    (jobs / jid).mkdir()
    (jobs / jid / "job.json").write_text(json.dumps({"id": jid, "stage": stage}), encoding="utf-8")
code, out, err = run(inst)
check("a job mid-stage: UPDATE: BLOCKED ... job <id> is in build",
      code == 0 and out == f"UPDATE: BLOCKED {first[:7]} -> {second[:7]}: job 001-mid is in build; update after the run\n",
      (code, out, err))
shutil.rmtree(jobs / "001-mid")
code, out, err = run(inst)
check("a job in needs-human and a parked one don't block: UPDATE: AVAILABLE", code == 0 and out.startswith("UPDATE: AVAILABLE "),
      (code, out, err))
shutil.rmtree(jobs / "002-waits")
shutil.rmtree(jobs / "003-shelf")

# 7. Uncommitted changes in a single-repo install block it.
(inst / "stray.txt").write_text("not committed", encoding="utf-8")
code, out, err = run(inst)
check("uncommitted file: UPDATE: BLOCKED ... uncommitted changes",
      code == 0 and out.startswith(f"UPDATE: BLOCKED {first[:7]} -> {second[:7]}: ") and "uncommitted changes" in out,
      (code, out, err))
(inst / "stray.txt").unlink()

# 8. A workspace: no repo at its root, so there's no tree to check.
ws = make_install("workspace", record, config={"repos": {"app": {"base_branch": "main"}}}, repo=False)
code, out, err = run(ws)
check("workspace with an update: UPDATE: AVAILABLE",
      code == 0 and out == f"UPDATE: AVAILABLE {first[:7]} -> {second[:7]} ({FAKE_URL} main)\n", (code, out, err))

# An argument is a usage error.
code, out, err = run(inst, ENV, "--now")
check("an argument: usage, exit 2", code == 2 and not out and "Usage: update-check" in err, (code, out, err))

# 9. Nothing the runs did changed the install.
after = snapshot(inst)
check("the install's HEAD, refs, status, files and reference.json are unchanged, no FETCH_HEAD",
      after == before and not (inst / ".git/FETCH_HEAD").exists(), (before, after))

shutil.rmtree(work, ignore_errors=True)
check.finish()
