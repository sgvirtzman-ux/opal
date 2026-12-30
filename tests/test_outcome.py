"""How each job turned out: `job outcome`, `job label` and what they go by, in GitHub
mode (fake `gh`) and git mode. Every label is derived from a job driven to it the way
the factory and the team would, including a person's own commits before a hand merge.
Then the sweep's look for reverts of what merged."""
import json, os, shutil, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()


def factory(name, host):
    ghdir = workdir(f"{name}-gh")
    state, log = ghdir / "gh_state.json", ghdir / "gh_log.jsonl"
    state.write_text(json.dumps({"issues": {str(n): {"title": f"Job {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                                     "state": "OPEN", "comments": []} for n in range(1, 30)}}))
    log.write_text("")

    def patch(cfg):
        cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": host}; cfg["concurrency"] = 50
    fac = Factory(name, patch, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(state),
                                "FAKE_GH_LOG": str(log)})
    fac.gh_state = state
    return fac


def edit_gh(fac, change):
    S = json.loads(fac.gh_state.read_text())
    change(S)
    fac.gh_state.write_text(json.dumps(S))


def outcome(fac, jid):
    o = fac.state(jid).get("outcome") or {}
    return o.get("label"), o.get("source")


def labels(fac, jid):
    """The label of each outcome event, in order."""
    return [e["label"] for e in map(json.loads, (fac.dir(jid) / "events.jsonl").read_text().splitlines())
            if e["event"] == "outcome"]


def escalate(fac, issue):
    """A job the approver escalated, its branch pushed at the gated commit."""
    jid = fac.to_review(issue, f"Job {issue}", f"f{issue}.txt")
    fac.job("advance", jid, "approve")
    (fac.dir(jid) / "decision.md").write_text("ESCALATE\n\n## Summary\n- a question\n")
    fac.job("advance", jid, "needs-human")
    return jid


def again(fac, jid, filename):
    """Another round after feedback, up to an APPROVE."""
    fac.commit_and_push(jid, filename, "more\n")
    fac.job("advance", jid, "gate"); fac.bin("gate", jid); fac.job("advance", jid, "review"); fac.pass_reviews(jid)
    fac.job("advance", jid, "approve")
    (fac.dir(jid) / "decision.md").write_text("APPROVE\n\n## Summary\n- good\n")


def on_branch(fac, jid, *steps):
    """A teammate checks the job's branch out, does each step (a file to commit, or `base` to merge main) and pushes."""
    branch, t = fac.state(jid)["branch"], fac.team
    fac.git("fetch", "-q", "origin", cwd=t); fac.git("checkout", "-q", "-B", "work", f"origin/{branch}", cwd=t)
    for step in steps:
        if step == "base":
            fac.git("merge", "-q", "--no-edit", "origin/main", cwd=t)
        else:
            (t / step).write_text("theirs\n")
            fac.git("add", step, cwd=t); fac.git("commit", "-qm", f"add {step}", cwd=t)
    fac.git("push", "-q", "origin", f"work:{branch}", cwd=t); fac.git("checkout", "-q", "main", cwd=t)


def intake(fac, jid, decision):
    (fac.dir(jid) / "intake.md").write_text(f"DECISION: {decision}\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                            "## Summary\n- ok\n\n## Questions\n1. Which?\n")


# ================= GitHub mode ==================
print("--- GitHub mode")
g = factory("outcome-github", "github")


def merged_on_github(jid):
    edit_gh(g, lambda S: S["prs"][str(g.state(jid)["pr"])].update(state="MERGED"))


a = g.to_handoff_ready("1", "Clean", "f1.txt")
r = g.job("outcome", a)
check("a job still under way: pending", r.stdout == "pending\n" and outcome(g, a) == ("pending", "derived"), r.stdout)
r = g.job("merge", a)
s = g.state(a)
check("job merge: clean-merge, set without anyone asking, and merged_head is the head the factory pushed",
      outcome(g, a) == ("clean-merge", "derived") and s["merged_head"] == s["pushed_head"]
      and "escalated_head" not in s and "eval data" not in r.stderr, (s, r.stderr))
g.job("outcome", a); g.job("outcome", a)
check("one outcome event for each change of label, none for the same one again", labels(g, a) == ["pending", "clean-merge"],
      labels(g, a))

b = escalate(g, "2")
gated = g.gated(b)
check("a move to needs-human saves the gated commit as escalated_head", g.state(b)["escalated_head"] == gated, g.state(b))
g.team_commit_on_main("base2.txt")
on_branch(g, b, "base")  # GitHub's Update branch button
head = g.origin_head(g.state(b)["branch"])
merged_on_github(b)
g.job("queue")
s = g.state(b)
check("escalated, then its PR merged by hand after only a merge of the base: escalated-merged-as-is; merged_head is the PR's",
      outcome(g, b) == ("escalated-merged-as-is", "derived") and s["merged_head"] == head != gated
      and s["changed_since_escalation"] is False, s)
c = escalate(g, "3")
g.team_commit_on_main("base3.txt")
on_branch(g, c, "theirs3.txt", "base")
merged_on_github(c)
g.job("queue", "--startable")
check("escalated, a person's commit, then merged by hand: escalated-changed",
      outcome(g, c) == ("escalated-changed", "derived") and g.state(c)["changed_since_escalation"] is True, g.state(c))
d = escalate(g, "4")
g.job("feedback", d, stdin="Rename it.\n")
again(g, d, "f4b.txt")
g.job("merge", d)
check("escalated, feedback, another round, then merged by the factory: escalated-changed",
      outcome(g, d) == ("escalated-changed", "derived"), g.state(d))
e = escalate(g, "5")
edit_gh(g, lambda S: S.update(pr_view_fails=[]) or S["prs"][str(g.state(e)["pr"])].update(state="MERGED"))
g.git("update-ref", "-d", "refs/remotes/origin/main")
g.git("remote", "set-url", "origin", str(g.work / "gone.git"))  # no fetch, no ls-remote
r = g.job("merged", e, ok=False)
g.git("remote", "set-url", "origin", str(g.origin))
g.git("fetch", "-q", "origin")
s = g.state(e)
check("a merge whose head can't be read: a warning that says to label it, no outcome, and the job is merged all the same",
      r.returncode == 0 and s["stage"] == "merged" and s["merged_head"] is None and "outcome" not in s
      and "job label" in r.stderr, (s, r.stderr))
r = g.job("outcome", e, ok=False)
check("...and job outcome says the same and fails", r.returncode == 1 and "job label" in r.stderr and not r.stdout, r.stderr)
r = g.job("label", e, "escalated-merged-as-is", stdin="Merged by Dee without a change.\n")
g.job("outcome", e)
o = g.state(e)["outcome"]
check("job label sets it with the note, and a later job outcome leaves it",
      o["label"] == "escalated-merged-as-is" and o["source"] == "operator" and o["note"] == "Merged by Dee without a change."
      and labels(g, e) == ["escalated-merged-as-is"], o)
before = (g.dir(e) / "job.json").read_bytes()
bad = [g.job("label", e, "great", stdin="", ok=False), g.job("label", "999-none", "clean-merge", stdin="", ok=False),
       g.job("outcome", "999-none", ok=False)]
check("an unknown label or job is refused, and nothing changes", all(r.returncode != 0 and r.stderr for r in bad)
      and "merged-after-feedback" in bad[0].stderr and before == (g.dir(e) / "job.json").read_bytes(), [r.stderr for r in bad])

print("--- GitHub mode: merges that don't say as much as they seem to")


def rewrite(fac, jid, *git):
    """A teammate rewrites the job's branch with this git command and force-pushes it."""
    branch, t = fac.state(jid)["branch"], fac.team
    fac.git("fetch", "-q", "origin", cwd=t); fac.git("checkout", "-q", "-B", "work", f"origin/{branch}", cwd=t)
    fac.git(*git, cwd=t)
    fac.git("push", "-q", "--force", "origin", f"work:{branch}", cwd=t); fac.git("checkout", "-q", "main", cwd=t)


for n, how in (("10", ("reset", "-q", "--hard", "HEAD^")), ("11", ("commit", "-q", "--amend", "-m", "reworded"))):
    j = escalate(g, n)
    rewrite(g, j, *how)
    merged_on_github(j)
    r = g.job("queue")
    check(f"the branch rewritten (git {how[0]}) after the escalation, then merged: a warning, not a guess",
          g.state(j)["stage"] == "merged" and outcome(g, j)[0] is None and "job label" in r.stderr, (g.state(j), r.stderr))
j = escalate(g, "12")
edit_gh(g, lambda S: S["prs"][str(g.state(j)["pr"])].update(state="CLOSED"))
r = g.job("merged", j)
check("marked merged while its PR was closed: merged_head null, and a warning, not a guess",
      g.state(j)["merged_head"] is None and outcome(g, j)[0] is None and "job label" in r.stderr, (g.state(j), r.stderr))
j = escalate(g, "13")
g.job("feedback", j, stdin="Rename it.\n")
again(g, j, "f13b.txt")
(g.dir(j) / "decision.md").write_text("ESCALATE\n\n## Summary\n- another question\n")
g.job("advance", j, "needs-human")
merged_on_github(j)
g.job("queue")
check("escalated, changed with feedback, escalated again and merged as it stood: still escalated-changed",
      outcome(g, j) == ("escalated-changed", "derived"), g.state(j))
j = escalate(g, "14")
gh = g.env["PATH"]
broken = g.work / "bin"
broken.mkdir()
(broken / "gh").write_text('#!/bin/sh\ncase "$*" in "issue edit"*) echo "planted failure" >&2; exit 1;; esac\n'
                           f'exec "{FAKE_BIN / "gh"}" "$@"\n')
(broken / "gh").chmod(0o755)
g.env["PATH"] = f"{broken}{os.pathsep}{gh}"
r = g.job("feedback", j, stdin="Rename it.\n", ok=False)
g.env["PATH"] = gh
merged_on_github(j)
g.job("queue")
check("feedback that failed to start a round leaves no feedback file, and doesn't count: escalated-merged-as-is",
      r.returncode != 0 and "planted failure" in r.stderr and not list(g.dir(j).glob("feedback-*")) and outcome(g, j)[0] == "escalated-merged-as-is", (r.stderr, g.state(j)))

h = g.job("create", "6").stdout.strip()
intake(g, h, "REJECT")
g.job("advance", h, "rejected")
i = g.job("create", "7").stdout.strip()
intake(g, i, "NEEDS-INFO")
g.job("advance", i, "needs-info")
g.job("reject", i, stdin="Not now.\n")
check("rejected-by-intake and rejected-by-human", outcome(g, h) == ("rejected-by-intake", "derived")
      and outcome(g, i) == ("rejected-by-human", "derived"), (g.state(h), g.state(i)))
j = g.to_files_approved("8", "Files", {"01-fix.sql": "UPDATE x SET y = 1 WHERE z = 2;\n"})
g.job("merge", j)
edit_gh(g, lambda S: S["issues"]["8"].update(state="CLOSED"))
g.job("queue")
check("delivered, by the sweep", outcome(g, j) == ("delivered", "derived"), g.state(j))


def reopen(n, at):
    edit_gh(g, lambda S: S["issues"][n].update(state="OPEN", labels=["factory"], stateReason="REOPENED", events=[
        {"event": "reopened", "created_at": at, "actor": {"login": "alice"}}]))


for n, old, label in (("1", a, "reopened"), ("2", b, "reopened"), ("8", j, "reopened"), ("5", e, "escalated-merged-as-is"),
                      ("7", i, "rejected-by-human")):
    reopen(n, "2099-01-01T00:00:00Z")
    new = g.job("create", n).stdout.strip()
    check(f"a reopen of a job labeled {labels(g, old)[0] if n != '1' else 'clean-merge'}: reopened_by names the new job, "
          f"and the label is {label}",
          g.state(old)["reopened_by"] == [new] and g.state(new)["reopen_of"] == old and outcome(g, old)[0] == label
          and "reopened_by" not in g.state(new), g.state(old))
check("the reopen is an outcome event on the old job", labels(g, a)[-1] == "reopened", labels(g, a))

old = {k: v for k, v in g.state(b).items() if k not in {"outcome", "reopened_by"}}
(g.dir(b) / "job.json").write_text(json.dumps(old, indent=2))
check("a job reopened before reopened_by was recorded: job outcome finds the new job",
      g.job("outcome", b).stdout == "reopened\n" and len(g.state(b)["reopened_by"]) == 1, g.state(b))
old = {k: v for k, v in g.state(c).items() if k not in {"outcome", "escalated_head", "merged_head", "changed_since_escalation"}}
(g.dir(c) / "job.json").write_text(json.dumps(old, indent=2))
r = g.job("outcome", c, ok=False)
check("an escalated job from before any of this: not guessed", r.returncode == 1 and "job label" in r.stderr, (r.stdout, r.stderr))
old = {k: v for k, v in g.state(d).items() if k not in {"outcome", "escalated_head", "merged_head"}}
(g.dir(d) / "job.json").write_text(json.dumps(old, indent=2))
(g.dir(d) / "events.jsonl").unlink()
check("one that went back with feedback needs only its files: escalated-changed",
      g.job("outcome", d).stdout == "escalated-changed\n")

# ================= git mode ==================
print("--- git mode")
f = factory("outcome-git", "git")
a = f.to_handoff_ready("1", "Feedback", "f1.txt")
f.job("merge", a)
f.job("feedback", a, stdin="Rename it.\n")
again(f, a, "f1b.txt")
f.job("merge", a)
f.team_merge(f.state(a)["branch"], "no-ff")
f.job("queue")
s = f.state(a)
check("handed off, feedback, handed off again and merged by the team: merged-after-feedback; merged_head is the branch's",
      outcome(f, a) == ("merged-after-feedback", "derived") and s["merged_head"] == s["pushed_head"], s)

CASES = [  # issue, what the team does to the branch, how it merges it, whether it deletes the branch, the label
    ("2", (), "no-ff", False, "escalated-merged-as-is"),
    ("3", ("base",), "no-ff", True, "escalated-merged-as-is"),
    ("4", ("theirs4.txt",), "no-ff", True, "escalated-changed"),
    ("5", (), "rebase", False, "escalated-merged-as-is"),
    ("6", ("theirs6.txt",), "rebase", False, "escalated-changed"),
    ("7", (), "rebase", True, None),
    ("8", ("base",), "squash", False, "escalated-merged-as-is"),
    ("9", ("theirs9.txt", "base"), "squash", False, "escalated-changed"),
    ("10", ("theirs10.txt",), "squash", True, None),
    ("11", ("theirs11.txt",), "ff", False, "escalated-changed"),
    ("12", (), "ff", False, "escalated-merged-as-is"),
    ("13", ("base",), "ff", False, None)]
for issue, steps, how, deleted, label in CASES:
    f.git("pull", "-q", "origin", "main", cwd=f.team)
    if how == "ff":
        f.git("pull", "-q", "origin", "main")
    j = escalate(f, issue)
    if how != "ff" or "base" in steps:
        f.team_commit_on_main(f"base{issue}.txt")
    if steps:
        on_branch(f, j, *steps)
    branch = f.state(j)["branch"]
    if how == "ff":
        f.git("fetch", "-q", "origin", cwd=f.team)
        f.git("push", "-q", "origin", f"origin/{branch}:main", cwd=f.team)
    else:
        f.team_merge(branch, how)
    head = f.origin_head(branch)
    if deleted:
        f.git("push", "-q", "origin", "--delete", branch, cwd=f.team)
    r = f.job("merged", j) if how == "squash" else f.job("queue")
    s = f.state(j)
    what = f"escalated, {'then ' + ', '.join(steps) + ', ' if steps else ''}a {how} merge by hand{', the branch deleted' if deleted else ''}"
    check(f"{what}: {label or 'a warning, not a guess'}",
          s["stage"] == "merged" and outcome(f, j)[0] == label and ("job label" in r.stderr) == (label is None)
          and (s["merged_head"] == head or label is None), (s, head, r.stderr))
for issue, how in (("20", "rebase"), ("21", "ff"), ("22", "no-ff")):
    f.git("pull", "-q", "origin", "main", cwd=f.team); f.git("pull", "-q", "origin", "main")
    j = escalate(f, issue)
    branch, pushed = f.state(j)["branch"], f.state(j)["pushed_head"]
    if how == "ff":
        f.git("fetch", "-q", "origin", cwd=f.team); f.git("push", "-q", "origin", f"origin/{branch}:main", cwd=f.team)
    else:
        f.team_commit_on_main(f"base{issue}.txt")
        f.team_merge(branch, how)
    on_branch(f, j, f"late{issue}.txt")
    r = f.job("queue")
    s = f.state(j)
    want = "escalated-merged-as-is" if how == "no-ff" else None
    check(f"a commit pushed to the branch after a {how} merge didn't merge: {want or 'a warning, not a guess'}",
          s["merged_head"] == pushed and outcome(f, j)[0] == want and ("job label" in r.stderr) == (want is None), (s, r.stderr))
j = escalate(f, "23")
f.team_commit_on_main("base23.txt")
on_branch(f, j, "base")
f.team_merge(f.state(j)["branch"], "squash")
(f.work / "gitbin").mkdir()
(f.work / "gitbin/git").write_text('#!/bin/sh\ncase "$*" in "fetch origin main") echo "planted failure" >&2; exit 1;; esac\n'
                                   f'exec {shutil.which("git")} "$@"\n')
(f.work / "gitbin/git").chmod(0o755)
path = f.env["PATH"]
f.env["PATH"] = f"{f.work / 'gitbin'}{os.pathsep}{path}"
r = f.job("merged", j)
f.env["PATH"] = path
check("the base can't be fetched: a warning, not a guess from the base as it was",
      f.state(j)["stage"] == "merged" and outcome(f, j)[0] is None and "job label" in r.stderr, (f.state(j), r.stderr))
j = f.job("create", "14").stdout.strip()
(f.dir(j) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nX.\n")
f.bin("route", j); f.job("advance", j, "spec")
(f.dir(j) / "spec.md").write_text("# Blocked\n")
f.job("advance", j, "build")
(f.dir(j) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nCan't.\n")
f.job("advance", j, "needs-human")
r = f.job("merged", j)
s = f.state(j)
check("escalated before any gate, then marked merged: escalated_head and merged_head null, and not guessed",
      s["escalated_head"] is s["merged_head"] is None and s["stage"] == "merged" and "outcome" not in s
      and "job label" in r.stderr, (s, r.stderr))

# ================= reverts ==================
print("--- reverts of what merged")


def handed_off(issue):
    jid = f.to_handoff_ready(issue, f"Job {issue}", f"r{issue}.txt", f"r{issue}b.txt")
    f.job("merge", jid)
    return jid


def revert(*args):
    """The team reverts a commit on main and pushes. Returns the revert's SHA."""
    f.git("revert", "--no-edit", *args, cwd=f.team); f.git("push", "-q", "origin", "main", cwd=f.team)
    return f.git("rev-parse", "HEAD", cwd=f.team).strip()


def reverted_events(jid):
    return [e for e in map(json.loads, (f.dir(jid) / "events.jsonl").read_text().splitlines()) if e["event"] == "reverted"]


a, b, c, d, e = (handed_off(n) for n in ("15", "16", "17", "18", "19"))
shas = {}
for j, how in ((a, "no-ff"), (b, "no-ff"), (c, "rebase"), (d, "no-ff"), (e, "no-ff")):
    f.team_merge(f.state(j)["branch"], how)
    shas[j] = f.git("rev-parse", "HEAD", cwd=f.team).strip()
f.job("queue")
undo = {a: revert("-m", "1", shas[a]), b: revert(f.state(b)["pushed_head"] + "^"), c: revert(shas[c] + "^")}
old = f.state(e)
old["ended"] = "2026-01-01T00:00:00Z"
(f.dir(e) / "job.json").write_text(json.dumps(old, indent=2))
revert("-m", "1", shas[e])
peeked = f.job("queue", "--peek")
check("job queue --peek records no revert", "reverted" not in f.state(a), f.state(a))
r = f.job("queue", "--startable")
check("the next sweep records a revert of the merge commit, of a commit from the branch and of a rebased one",
      all(f.state(j)["reverted"]["sha"] == undo[j] for j in (a, b, c)), [f.state(j).get("reverted") for j in (a, b, c)])
check("...labels each job reverted, with one reverted event",
      all(outcome(f, j) == ("reverted", "derived") and [x["sha"] for x in reverted_events(j)] == [undo[j]] for j in (a, b, c)),
      [f.state(j)["outcome"] for j in (a, b, c)])
check("...and says nothing of it: --startable prints what --peek did", r.stdout == peeked.stdout and not r.stderr, (r.stdout, r.stderr))
check("a job nobody reverted, and one merged before the window, are left alone",
      "reverted" not in f.state(d) and "reverted" not in f.state(e), (f.state(d), f.state(e)))
own = f.to_review("24", "Reverts itself", "r24.txt", "r24b.txt")
wt = f.state(own)["worktree"]
f.git("revert", "--no-edit", "HEAD", cwd=wt); f.git("push", "-q", "origin", "HEAD", cwd=wt)
(f.dir(own) / "round-1/review-code.md").write_text("VERDICT: CHANGES\n")
f.job("advance", own, "build"); f.job("advance", own, "gate"); f.bin("gate", own); f.job("advance", own, "review"); f.pass_reviews(own)
f.job("advance", own, "approve")
(f.dir(own) / "decision.md").write_text("APPROVE\n\n## Summary\n- good\n")
f.job("merge", own)
f.team_merge(f.state(own)["branch"], "no-ff")
merge = f.git("rev-parse", "HEAD", cwd=f.team).strip()
f.job("queue"); f.job("queue")
check("a revert on the job's own branch of its own earlier commit isn't a revert of the job",
      "reverted" not in f.state(own) and outcome(f, own)[0] == "clean-merge", f.state(own))
undone = revert("-m", "1", merge)
f.job("queue")
check("...and a later revert of its merge is", f.state(own).get("reverted", {}).get("sha") == undone, f.state(own))

print("--- reverts of jobs whose commits weren't recorded")
f.git("pull", "-q", "origin", "main", cwd=f.team)
g1, g2, g3, g4 = (handed_off(n) for n in ("25", "26", "27", "28"))
for j in (g1, g2, g3, g4):
    f.team_merge(f.state(j)["branch"], "squash" if j == g4 else "no-ff")
    shas[j] = f.git("rev-parse", "HEAD", cwd=f.team).strip()
f.env["PATH"] = f"{f.work / 'gitbin'}{os.pathsep}{path}"  # git fetch origin main fails
r = f.job("merged", g2)
f.env["PATH"] = path
check("git failing while a merge is recorded: merged_commits null", f.state(g2)["merged_commits"] is None, f.state(g2))
f.job("queue"); f.job("merged", g4)


def without(jid, **fields):
    """The job as one merged before any of this was recorded has it, with these fields."""
    s = {k: v for k, v in f.state(jid).items() if k not in {"merged_commits", "merged_head", "reference_patch", "outcome"}}
    (f.dir(jid) / "job.json").write_text(json.dumps({**s, **fields}, indent=2))


without(g1); without(g3, pushed_head="1" * 40); without(g4)
found = {g1: revert("-m", "1", shas[g1]), g2: revert("-m", "1", shas[g2])}
revert("-m", "1", shas[g3]); revert(shas[g4])
r = f.job("queue")
check("the next sweep finds the merge again and records its revert: for an older job, and for one git failed on",
      all(f.state(j).get("reverted", {}).get("sha") == found[j] and shas[j] in f.state(j)["merged_commits"] for j in found),
      [f.state(j) for j in found])
check("one git can't find gets an empty list, with one warning when its commit is gone, and stops no other",
      f.state(g3)["merged_commits"] == f.state(g4)["merged_commits"] == [] and "reverted" not in f.state(g4)
      and r.stderr.count("eval data") == 1 and g3 in r.stderr, (r.stderr, f.state(g3), f.state(g4)))
check("...and isn't looked for again", not f.job("queue").stderr)
before = {j: (f.dir(j) / "job.json").read_bytes() for j in (a, b, c, d, e)}
revert(undo[a])  # the work goes back in: that doesn't clear it
f.job("queue")
check("a second sweep records nothing twice and clears nothing, a revert of the revert included",
      before == {j: (f.dir(j) / "job.json").read_bytes() for j in before} and len(reverted_events(a)) == 1)
want = f.job("queue")
revert("-m", "1", shas[d])
f.git("remote", "set-url", "origin", str(f.work / "gone.git"))
r = f.job("queue", ok=False)
f.git("remote", "set-url", "origin", str(f.origin))
check("git failing during the look: a warning, and the sweep's output and exit code are the same",
      r.returncode == want.returncode == 0 and r.stdout == want.stdout and "weren't checked for reverts" in r.stderr
      and "reverted" not in f.state(d), (r.stdout, r.stderr))
f.job("queue")
check("...and the next sweep finds it", "reverted" in f.state(d), f.state(d))

check.finish()
