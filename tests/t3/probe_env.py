"""Report what a T3 session can see and write, with no secret in the output.

Usage: python3 tests/t3/probe_env.py <worktree> <job folder> [--write]

Identities are printed as short hashes, so two sessions can be compared
without publishing an id. With --write it also creates and deletes a probe
file in each folder and in the repo's git directory, where a worktree's
commits are written.
"""

import hashlib
import json
import os
import subprocess
import sys
import uuid
from pathlib import Path


def short(value):
    return hashlib.sha256(value.encode()).hexdigest()[:12] if value else None


def git(folder, *args):
    r = subprocess.run(["git", "-C", str(folder), *args], capture_output=True, text=True, encoding="utf-8")
    return r.stdout.strip() if r.returncode == 0 else f"error: {r.stderr.strip()[:200]}"


def can_write(folder):
    path = Path(folder) / f"opal-probe-{uuid.uuid4().hex[:8]}.tmp"
    try:
        path.write_text("probe\n", encoding="utf-8")
        path.unlink()
        return True
    except OSError as e:
        return f"{type(e).__name__}: {e.strerror}"


def main():
    args = [a for a in sys.argv[1:] if a != "--write"]
    if len(args) != 2:
        sys.exit(__doc__)
    tree, job = args
    report = {
        "cwd": Path.cwd().as_posix(),
        "python": sys.version.split()[0],
        "identity": {k: short(os.environ.get(k, "")) for k in ("T3CODE_THREAD_ID", "CLAUDE_CODE_SESSION_ID", "CODEX_THREAD_ID")},
        "env_names": sorted(k for k in os.environ if k.startswith(("T3CODE_", "CODEX_", "CLAUDE_CODE_SESSION"))),
        "worktree": {"branch": git(tree, "branch", "--show-current"), "head": git(tree, "rev-parse", "HEAD"),
                     "status": git(tree, "status", "--porcelain")},
        "job_files": sorted(p.name for p in Path(job).iterdir()),
    }
    if "--write" in sys.argv:
        common = git(tree, "rev-parse", "--path-format=absolute", "--git-common-dir")
        report["can_write"] = {"cwd": can_write("."), "worktree": can_write(tree), "job folder": can_write(job),
                               "git common dir": can_write(common)}
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
