"""Patches of a job's change, kept so the job can be replayed and graded later.

A job's branch is deleted when it finishes, and its commits go with it. The
gate keeps the diff each round is judged on (round-<N>/diff.patch and
merge-diff.patch), and `job` the diff that landed on the base branch
(reference.patch). Everything here is plain git, so it works with any host.
"""

import subprocess
from pathlib import Path

MAX_BYTES = 5_000_000
# diff-tree, not diff: a user's git config (colors, prefixes, a diff tool) can't change what it prints.
DIFF = ("diff-tree", "-r", "-M", "--no-ext-diff", "--no-textconv")


class PatchError(Exception):
    pass


class NotFound(PatchError):
    """Git can't tell which commit on the base branch holds the job's change."""


class FastForward(NotFound):
    """The base branch moved to the job's own commit, so git doesn't show where it was before."""


def git(repo, *args, ok=(0,)):
    res = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if res.returncode not in ok:
        raise PatchError(f"`git {' '.join(args)}` failed: {(res.stderr or res.stdout).strip()}")
    return res


def merge_base(repo, base, commit):
    return git(repo, "merge-base", f"refs/remotes/origin/{base}", commit).stdout.strip()


def write(repo, old, new, dest):
    """Write the diff from commit old to commit new, as `git apply` takes it, after a line that names the two. Past
    MAX_BYTES, its --stat instead, after a first line that says so."""
    dest, names = Path(dest), f"DIFF {old}..{new}\n".encode("utf-8")  # `git apply` skips lines before the first diff
    tmp = dest.with_name(dest.name + ".tmp")
    try:
        with tmp.open("wb") as f:  # straight to the file: a patch holds any bytes, and can be big
            f.write(names)
            f.flush()
            res = subprocess.run(["git", *DIFF, "-p", "--binary", "--full-index", old, new], cwd=repo, stdout=f,
                                 stderr=subprocess.PIPE)
        if res.returncode != 0:
            raise PatchError(f"`git diff-tree {old} {new}` failed: {res.stderr.decode('utf-8', 'replace').strip()}")
        size = tmp.stat().st_size - len(names)
        if size > MAX_BYTES:
            stat = git(repo, *DIFF, "--stat=200", old, new).stdout
            tmp.write_bytes(f"PATCH TOO LARGE: {size} bytes, over the limit of {MAX_BYTES}. This is its `git diff "
                            f"--stat`.\n".encode("utf-8") + names + f"\n{stat}".encode("utf-8"))
        tmp.replace(dest)
    finally:
        tmp.unlink(missing_ok=True)


def added(repo, base, old, start, head):
    """Whether a branch got commits of its own from start to head, merges of the base branch left out. old is the
    base's commit before the branch landed, or None when that isn't known. None when git can't tell, as when the
    branch was rewritten since start."""
    def holds(commit, ancestor):
        return git(repo, "merge-base", "--is-ancestor", ancestor, commit, ok=(0, 1)).returncode == 0

    if start == head:
        return False
    if not holds(head, start):
        return None
    if not old:
        git(repo, "fetch", "origin", base)
    tip, since = f"refs/remotes/origin/{base}", f"{start}..{head}"
    if old or not holds(tip, head):
        return bool(git(repo, "log", "--no-merges", "--format=%H", since, f"^{old or tip}").stdout)
    # The base has the branch's commits as they are, so with a merge among them git can't tell whose the rest are.
    if git(repo, "log", "--merges", "--format=%H", since).stdout:
        return None
    return bool(git(repo, "log", "--format=%H", since).stdout)


def landed(repo, base, head):
    """Find where a job's pushed head landed on origin's base branch: (the base's commit before it, the commit that
    brought it in). NotFound when git can't tell, as after a squash merge."""
    git(repo, "fetch", "origin", base)
    tip = f"refs/remotes/origin/{base}"

    def contains(commit):
        return git(repo, "merge-base", "--is-ancestor", head, commit, ok=(0, 1)).returncode == 0

    def commits(*args):
        return git(repo, "log", "--format=%H", *args).stdout.split()

    def merge_on(line):
        """The oldest commit on a commit's own line of first parents that has the head: the merge that brought it in,
        or None when its first parent has the head too."""
        since = set(commits("--ancestry-path", f"{head}..{line}"))
        found = [c for c in commits("--first-parent", f"{head}..{line}") if c in since]
        return found[-1] if found and not contains(f"{found[-1]}^1") else None

    if contains(tip):
        merge, found = None, merge_on(tip)
        while found:  # someone's `git pull` merge can leave the base's own line on its second parent: look there too
            merge, found = found, merge_on(f"{found}^2") if contains(f"{found}^2") else None
        if merge:
            return git(repo, "rev-parse", f"{merge}^1").stdout.strip(), merge
        raise FastForward(f"{base} was fast-forwarded to commit {head[:7]}, so git doesn't show where it was before")
    # A rebase merge rewrites the commits, but not their changes: is_merged() in codehost.py matches them the same way.
    mark = ("--cherry-mark", "--no-merges", f"{tip}...{head}")
    ours = git(repo, "log", "--format=%m", "--right-only", *mark).stdout.split()
    same = [c[1:] for c in git(repo, "log", "--format=%m%H", "--left-only", *mark).stdout.split() if c.startswith("=")]
    if ours and set(ours) == {"="} and same:
        old = f"{same[-1]}^1"
        if len(commits(f"{old}..{same[0]}")) == len(same):  # nothing else landed among them
            return git(repo, "rev-parse", old).stdout.strip(), same[0]
    raise NotFound(f"git can't find commit {head[:7]} or its changes on {base} (a squash merge, say)")
