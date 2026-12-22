"""Code hosts for the factory: GitHub pull requests, or plain git.

Branches, commits, pushes and syncing with the base branch are plain git in
every mode. What differs is the end of a job:

- `github`: the factory opens a draft PR per job, marks it ready, comments on
  it when it escalates, and merges it with `gh pr merge` when the approver
  approves, only while the PR's head is the commit the factory pushed. The
  branch stays until GitHub reports the PR merged: with a merge queue that
  comes later, and deleting the branch first would close the queued PR.
- `git`: no pull request API at all, so it works with any host (Azure DevOps,
  GitLab, Bitbucket, GitHub, a bare repo). On approval the factory pushes the
  branch, synced with the base and gated again, and hands it to the team, who
  open the PR and merge it with their usual reviews and policies. The factory
  notices the merge in git history.
"""

import json
import subprocess
from pathlib import Path
from urllib.parse import quote


class HostError(Exception):
    pass


def load(repo):
    """The code host for one repo (a workspace.Repo): its `codehost` setting."""
    kind = repo.codehost.get("type", "github")
    if kind == "github":
        return GitHub(repo)
    if kind == "git":
        return Git(repo)
    raise HostError(f"config.json codehost.type for {repo.name} is {kind!r}; use github or git")


def _run(cmd, cwd, check=True):
    res = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8", errors="replace")
    if check and res.returncode != 0:
        raise HostError(f"`{' '.join(cmd)}` failed: {(res.stderr or res.stdout).strip()}")
    return res


def _discard_pushed(job, repo, base):
    """Delete the branch of a rejected job that stopped before the factory recorded its push: the builder
    pushes, and the PR or `pushed_head` comes only with the move to the gate. Only while origin's branch is
    at a commit of this job's own: one in its local branch and not on the base, and only when git could tell
    both. The delete is held to that commit, so a push that lands meanwhile keeps the branch. Returns None,
    or why the branch was left."""
    if not job["round"]:
        return None  # never built, so nothing was pushed
    branch, ref = job["branch"], f"refs/heads/{job['branch']}"

    def git(*args):
        return _run(["git", *args], repo, check=False)

    found = git("ls-remote", "origin", ref)
    if found.returncode != 0:
        return f"couldn't look for {branch} on origin: {(found.stderr or found.stdout).strip()}"
    if not found.stdout.strip():
        return None
    head = found.stdout.split()[0]
    at = f"{branch} on origin was left: it's at {head[:7]}, which"
    # --is-ancestor exits 0 for yes, 1 for no, and anything else (128: no such ref or commit) for can't tell.
    if git("merge-base", "--is-ancestor", head, ref).returncode != 0:
        return f"{at} isn't known to be a commit of this job's own"
    on_base = git("merge-base", "--is-ancestor", head, f"refs/remotes/origin/{base}")
    if on_base.returncode == 0:
        return f"{at} is on {base}, so it isn't a commit of this job's own"
    if on_base.returncode != 1:
        return f"{at} couldn't be checked against {base}: {(on_base.stderr or on_base.stdout).strip()}"
    gone = git("push", f"--force-with-lease={ref}:{head}", "origin", f":{ref}")
    if gone.returncode != 0:
        return f"{branch} on origin was left: {(gone.stderr or gone.stdout).strip()}"
    return None


class GitHub:
    kind = "github"

    def __init__(self, repo):
        self.repo = repo.path
        self.base = repo.base
        self.merge_method = repo.merge_method

    def _gh(self, *args):
        return _run(["gh", *args], self.repo).stdout

    def _gh_json(self, *args):
        return json.loads(self._gh(*args))

    def ensure_pr(self, job, title, body):
        """The job's open PR, opened as a draft if there isn't one: (number, url)."""
        prs = self._gh_json("pr", "list", "--head", job["branch"], "--state", "open", "--json", "number,url")
        if len(prs) > 1:
            raise HostError(f"expected at most one open PR from {job['branch']}, found {len(prs)}")
        if prs:
            return prs[0]["number"], prs[0]["url"]
        url = self._gh("pr", "create", "--draft", "--base", self.base, "--head", job["branch"],
                       "--title", title, "--body", body).strip().splitlines()[-1]
        return int(url.rstrip("/").rsplit("/", 1)[1]), url

    def is_merged(self, job):
        return bool(job.get("pr")) and self._gh_json("pr", "view", str(job["pr"]), "--json", "state")["state"] == "MERGED"

    def _ready(self, job):
        if self._gh_json("pr", "view", str(job["pr"]), "--json", "isDraft")["isDraft"]:
            self._gh("pr", "ready", str(job["pr"]))

    def ready(self, job):
        """Mark the PR ready for review without merging it (a job whose files a person runs first)."""
        self._ready(job)

    def escalate(self, job, body):
        """Mark the PR ready and put the decision on it. Returns True if posted."""
        if not job.get("pr"):
            return False
        self._ready(job)
        self._gh("pr", "comment", str(job["pr"]), "--body", f"<!-- factory -->\n{body}")
        return True

    def merge(self, job):
        """Merge the PR, but only while its head is the commit the factory pushed."""
        head = job.get("pushed_head")
        if not head:
            raise HostError(f"PR #{job['pr']} has no pushed head on record, so the merge can't be held to the reviewed commit")
        self._ready(job)
        self._gh("pr", "merge", str(job["pr"]), f"--{self.merge_method}", "--match-head-commit", head)

    def merge_status(self, job):
        """Where a submitted PR stands: its state (OPEN, CLOSED or MERGED), its head commit, and
        whether GitHub is still set to merge it (it's in the merge queue, or auto-merge is on)."""
        query = ("query($owner: String!, $repo: String!, $number: Int!) { repository(owner: $owner, name: $repo) { "
                 "pullRequest(number: $number) { state headRefOid isInMergeQueue autoMergeRequest { enabledAt } } } }")
        out = self._gh("api", "graphql", "-F", "owner={owner}", "-F", "repo={repo}", "-F", f"number={job['pr']}",
                       "-f", f"query={query}")
        try:
            pr = json.loads(out)["data"]["repository"]["pullRequest"]
            return {"state": pr["state"], "head": pr["headRefOid"],
                    "set_to_merge": bool(pr["isInMergeQueue"] or pr["autoMergeRequest"])}
        except (ValueError, KeyError, TypeError):
            raise HostError(f"GitHub's answer about PR #{job['pr']} can't be read: {out.strip()[:300]}")

    def discard(self, job):
        """Close a rejected job's PR and delete its branch. Returns None, or why the branch was left."""
        if not job.get("pr"):
            return _discard_pushed(job, self.repo, self.base)
        self._gh("pr", "close", str(job["pr"]))
        _run(["git", "push", "origin", "--delete", job["branch"]], self.repo, check=False)
        return None

    def merged_how(self, job):
        return f"Merged in [PR #{job['pr']}]({job['pr_url']})."

    def check(self):
        return [f"GitHub repo: {self._gh('repo', 'view', '--json', 'nameWithOwner', '--jq', '.nameWithOwner').strip()}"]


class Git:
    """Plain git: push the branch, let the team open and merge the PR."""

    kind = "git"

    def __init__(self, repo):
        self.repo = repo.path
        self.base = repo.base
        self.pr_url = repo.codehost.get("pr_url")
        self._fetched = False

    def ensure_pr(self, job, title, body):
        return None, None

    def _fetch(self):
        if not self._fetched:
            _run(["git", "fetch", "origin", self.base], self.repo)
            self._fetched = True

    def is_merged(self, job):
        """True when the job's last pushed commit is on the base branch.

        A merge commit or fast-forward keeps the commit itself, so ancestry
        settles it. A rebase merge rewrites the commits; `--cherry-mark` still
        finds them by their changes. A squash merge folds them into one new
        commit, which neither check sees: mark those with `job merged`.
        """
        head = job.get("pushed_head")
        if not head:
            return False  # nothing handed over yet
        self._fetch()
        upstream = f"origin/{self.base}"
        if _run(["git", "merge-base", "--is-ancestor", head, upstream], self.repo, check=False).returncode == 0:
            return True
        marks = _run(["git", "log", "--cherry-mark", "--right-only", "--no-merges", "--format=%m",
                      f"{upstream}...{head}"], self.repo, check=False)
        lines = marks.stdout.split() if marks.returncode == 0 else []
        return bool(lines) and all(m == "=" for m in lines)

    def escalate(self, job, body):
        return False  # no PR: the tracker gets the decision

    def merge(self, job):
        raise HostError("in git mode the team merges; the factory hands the branch over")

    def discard(self, job):
        """Delete a rejected job's branch. Returns None, or why it was left."""
        if not job.get("pushed_head"):
            return _discard_pushed(job, self.repo, self.base)
        _run(["git", "push", "origin", "--delete", job["branch"]], self.repo, check=False)
        return None

    def create_pr_link(self, job):
        if not self.pr_url:
            return None
        return self.pr_url.format(branch=quote(job["branch"], safe=""), base=quote(self.base, safe=""))

    def merged_how(self, job):
        return f"`{job['branch']}` was merged into `{self.base}`."

    def check(self):
        remote = _run(["git", "remote", "get-url", "origin"], self.repo).stdout.strip()
        heads = _run(["git", "ls-remote", "--heads", "origin", self.base], self.repo).stdout.strip()
        if not heads:
            raise HostError(f"origin ({remote}) has no branch {self.base}")
        lines = [f"origin: {remote}", f"origin has {self.base}: {heads.split()[0][:7]}"]
        if self.pr_url:
            lines.append("create-PR link: " + self.create_pr_link({"branch": "factory/000-example"}))
        return lines
