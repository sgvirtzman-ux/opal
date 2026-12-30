"""Workspace mode: one factory beside several repos, each with its own remote and
checks; intake's REPO, the label override, branch_format, CRLF checks, a full
job in git mode with Jira, and splitting an issue that spans repos into tickets,
also when intake → spec stops part way and is run again."""
import json, os, shutil, subprocess, sys, threading
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, LIB, REPO, Checks, minimal_path, workdir
import fake_jira as fj
sys.path.insert(0, str(LIB))
from tracker import adf_to_text

SRC = REPO
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
check = Checks()
def git(*a, cwd):
    r = subprocess.run(GIT + list(a), cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0: raise SystemExit(f"git {' '.join(a)} in {cwd}: {r.stderr}")
    return r.stdout

srv = fj.serve(); I = fj.STATE["issues"]; I.clear()
work = workdir("workspace")
wsroot = work / "clones"         # where the user clones everything; not a git repo
wsroot.mkdir()
for d in ("factory", ".claude"):
    shutil.copytree(SRC / d, wsroot / d, ignore=shutil.ignore_patterns("__pycache__", "jobs"))
REPOS = {"repo-a": "A.md", "repo-b": "B.md", "repo-c": "C.md"}
(wsroot / "factory/checks").mkdir()
for name, marker in REPOS.items():
    origin = work / "hosted" / f"{name}.git"
    git("init", "-q", "--bare", str(origin), cwd=work)
    r = wsroot / name; r.mkdir()
    git("init", "-q", cwd=r); (r / marker).write_text(name); (r / "README.md").write_text(name)
    git("add", "-A", cwd=r); git("commit", "-qm", "init", cwd=r)
    git("remote", "add", "origin", str(origin), cwd=r); git("push", "-q", "origin", "main", cwd=r)
    # Each repo's checks prove they ran in the right repo, and fail on a BAD file.
    (wsroot / f"factory/checks/{name}.sh").write_text(f"#!/usr/bin/env bash\nset -euo pipefail\ntest -f {marker}\nif [ -f BAD ]; then echo BAD-file; exit 1; fi\necho checked {name}\n")
crlf = wsroot / "factory/checks/repo-b.sh"; crlf.write_bytes(crlf.read_bytes().replace(b"\n", b"\r\n"))
cfg = json.loads((wsroot / "factory/config.json").read_text())
cfg["branch_format"] = "dev_{issue}_{slug}"
cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                  "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
cfg["codehost"] = {"type": "git"}
cfg["repos"] = {n: {"description": f"the {n} service",
                    "codehost": {"type": "git", "pr_url": f"https://dev.azure.com/example-org/Proj/_git/{n}/pullrequestcreate?sourceRef={{branch}}&targetRef={{base}}"}}
                for n in REPOS}
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))
env = dict(BASE_ENV, JIRA_EMAIL="bot@example.com", JIRA_API_TOKEN="secret-token", NO_PROXY="127.0.0.1",
           no_proxy="127.0.0.1", CLAUDE_CONFIG_DIR=str(work / "cfg"), PATH=minimal_path())
def job(*a, stdin=None, ok=True):
    r = subprocess.run([str(wsroot / "factory/bin/job"), *a], input=stdin, capture_output=True, text=True, env=env)
    if ok and r.returncode != 0: raise SystemExit(f"FAILED job {' '.join(a)}:\n{r.stdout}{r.stderr}")
    return r
def gate(*a):
    return subprocess.run([str(wsroot / "factory/bin/gate"), *a], capture_output=True, text=True, env=env)
def route(jid):
    r = subprocess.run([str(wsroot / "factory/bin/route"), jid], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
def st(jid): return json.loads((wsroot / "factory/jobs" / jid / "job.json").read_text())
def jd(jid): return wsroot / "factory/jobs" / jid
def pass_reviews(jid):
    """VERDICT: PASS from every reviewer the job was routed to, in its current round."""
    for r in st(jid)["agents"]["reviewers"]:
        (jd(jid) / f"round-{st(jid)['round']}/review-{r}.md").write_text("VERDICT: PASS\n")
desc = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}
def ticket(n, title, labels=("factory",)):
    I[f"PROJ-{n}"] = {"summary": title, "labels": list(labels), "status": "Sprint Ready", "description": desc, "comments": []}
def accept(jid, repo_line):
    hdr = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n" + (f"REPO: {repo_line}\n" if repo_line else "")
    (jd(jid) / "intake.md").write_text(hdr + "\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    route(jid)
def build(jid, filename):
    j = st(jid); (jd(jid) / "spec.md").write_text(f"# Change {filename}\n"); job("advance", jid, "build")
    wt = Path(j["worktree"]); (wt / filename).write_text("x\n")
    git("add", filename, cwd=wt); git("commit", "-qm", f"add {filename}", cwd=wt); git("push", "-q", "-u", "origin", j["branch"], cwd=wt)
    (jd(jid) / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- adds {filename}\n")
    job("advance", jid, "gate")

r = job("check-tracker")
check("check-tracker says which bash runs the checks", "checks run with: bash (Linux)" in r.stdout, r.stdout + r.stderr)
check("check-tracker covers every repo's origin and PR link",
      all(f"{n}: origin has main" in r.stdout and f"{n}: create-PR link: https://dev.azure.com/example-org/Proj/_git/{n}/" in r.stdout for n in REPOS),
      r.stdout + r.stderr)

ticket(1, "Change B")
j1 = job("create", "PROJ-1").stdout.strip()
check("branch_format gives the team's convention", st(j1)["branch"] == "dev_PROJ-1_change-b", st(j1)["branch"])
heads = {n: git("rev-parse", "HEAD", cwd=wsroot / n).strip() for n in REPOS}
check("intake_sha and intake_dirty are maps with every configured repo",
      st(j1)["intake_sha"] == heads and st(j1)["intake_dirty"] == dict.fromkeys(REPOS, False), st(j1))
check("workspace job starts with no repo and no worktree", st(j1)["repo"] is None and st(j1)["worktree"] is None, st(j1))
r = job("spawned", j1, "intake")
check("job spawned in a workspace folder that isn't a git repo: no factory commit, and no warning",
      st(j1)["provenance"][0]["factory_commit"] is st(j1)["provenance"][0]["factory_dirty"] is None
      and st(j1)["provenance"][0]["agent_sha256"] and not r.stderr, (r.stderr, st(j1)["provenance"]))
def read_by_intake():
    """The two maps of the last intake spawn, or None when its provenance record and its event differ."""
    rec, ev = st(j1)["provenance"][-1], json.loads((jd(j1) / "events.jsonl").read_text().splitlines()[-1])
    maps = [(x["intake_sha"], x["intake_dirty"]) for x in (rec, ev)]
    return maps[0] if ev["event"] == "spawn" and maps[0] == maps[1] else None
clean = dict.fromkeys(REPOS, False)
check("an intake spawn has both maps too, with every configured repo", read_by_intake() == (heads, clean), st(j1)["provenance"])
git("commit", "-q", "--allow-empty", "-m", "moved on", cwd=wsroot / "repo-b")
moved = {**heads, "repo-b": git("rev-parse", "HEAD", cwd=wsroot / "repo-b").strip()}
job("spawned", j1, "intake")
check("a commit in one repo, then another intake spawn: only that repo's intake_sha differs",
      moved != heads and read_by_intake() == (moved, clean), st(j1)["provenance"])
(wsroot / "repo-c/README.md").write_text("edited\n")
job("spawned", j1, "intake")
check("a tracked change in one repo: only that repo's intake_dirty is true",
      read_by_intake() == (moved, {**clean, "repo-c": True}), st(j1)["provenance"])
git("checkout", "-q", "README.md", cwd=wsroot / "repo-c")
(wsroot / "repo-a/.git").rename(wsroot / "repo-a/.git-away")
r = job("spawned", j1, "intake")
(wsroot / "repo-a/.git-away").rename(wsroot / "repo-a/.git")
check("a repo git can't read: a warning, and null for that repo alone",
      f"job: warning: {j1}: eval data: " in r.stderr and read_by_intake() == ({**moved, "repo-a": None}, {**clean, "repo-a": None}),
      (r.stderr, st(j1)["provenance"][-1]))
check("the top-level maps are still the ones from job create",
      (st(j1)["intake_sha"], st(j1)["intake_dirty"]) == (heads, clean), st(j1))
git("reset", "-q", "--hard", heads["repo-b"], cwd=wsroot / "repo-b")
r = job("header", j1)
check("header before intake: no repo yet, job folder present",
      f"Job: {j1}. Job folder: {jd(j1)}/. Workspace: {wsroot}." in r.stdout and "Repo: not chosen yet" in r.stdout
      and "Worktree" not in r.stdout and r.stdout.strip().endswith("Issue: PROJ-1."), r.stdout)
accept(j1, None)
r = job("advance", j1, "spec", ok=False)
check("ACCEPT without REPO is refused", r.returncode != 0 and "no REPO: line" in r.stderr, r.stderr)
accept(j1, "repo-z")
r = job("advance", j1, "spec", ok=False)
check("ACCEPT with an unknown REPO is refused, listing the repos", r.returncode != 0 and "repo-a, repo-b, repo-c" in r.stderr, r.stderr)
check("refusals left Jira alone (no comment, still Sprint Ready)", not I["PROJ-1"]["comments"] and I["PROJ-1"]["status"] == "Sprint Ready")
accept(j1, "repo-b")
job("advance", j1, "spec")
s = st(j1)
check("REPO: repo-b → job placed in repo-b, worktree under the workspace",
      s["repo"] == "repo-b" and s["worktree"] == str(wsroot / ".worktrees/repo-b/001") and (Path(s["worktree"]) / "B.md").exists(), s)
check("worktree is named after the job number; job folder and branch keep the full id",
      j1 == "001-change-b" and Path(s["worktree"]).name == "001" and jd(j1).is_dir() and s["branch"] == "dev_PROJ-1_change-b", (j1, s))
r = job("header", j1)
check("header after ACCEPT: repo, worktree, branch, base",
      f"Repo: repo-b at {wsroot / 'repo-b'}. Worktree: {s['worktree']}. Branch: {s['branch']}. Base: origin/main." in r.stdout, r.stdout)
check("intake comment names the repo", "repo: repo-b" in adf_to_text(I["PROJ-1"]["comments"][-1]["body"]))
check("branch exists in repo-b only", s["branch"] in git("branch", "--list", s["branch"], cwd=wsroot / "repo-b")
      and not git("branch", "--list", s["branch"], cwd=wsroot / "repo-a").strip())

build(j1, "feature-b.txt")
r = gate(j1, "--try")
check("gate --try runs repo-b's checks and writes nothing", r.returncode == 0 and "checked repo-b" in r.stdout
      and not (jd(j1) / f"round-{st(j1)['round']}" / "checks.md").exists(), r.stdout + r.stderr)
r = gate(j1)
check("repo-b's checks script really has CRLF endings", b"\r\n" in crlf.read_bytes())
check("gate PASS with repo-b's checks (CRLF script)", r.returncode == 0 and "GATE: PASS" in r.stdout
      and "checked repo-b" in (jd(j1) / "round-1/checks.log").read_text(), r.stdout + r.stderr)
job("advance", j1, "review"); pass_reviews(j1); job("sync", j1)
job("advance", j1, "approve"); (jd(j1) / "decision.md").write_text("APPROVE\n\n## Summary\n- good\n")
r = job("merge", j1)
c = adf_to_text(I["PROJ-1"]["comments"][-1]["body"])
check("handoff names the repo and links repo-b's create-PR page",
      st(j1)["stage"] == "handoff" and "in `repo-b`" in c and "_git/repo-b/pullrequestcreate" in c, c)
team = work / "team-b"; git("clone", "-q", str(work / "hosted/repo-b.git"), str(team), cwd=work)
git("merge", "-q", "--no-ff", "-m", "Merged PR", f"origin/{s['branch']}", cwd=team); git("push", "-q", "origin", "main", cwd=team)
job("queue")
check("merge in repo-b detected: merged, QA Ready, worktree gone",
      st(j1)["stage"] == "merged" and I["PROJ-1"]["status"] == "QA Ready" and not Path(s["worktree"]).exists(),
      (st(j1)["stage"], I["PROJ-1"]["status"]))

# A label fixes the repo, whatever intake says.
ticket(2, "Labeled for C", labels=("factory", "factory:repo-c"))
(wsroot / "repo-a/README.md").write_text("edited\n")
j2 = job("create", "PROJ-2").stdout.strip()
git("checkout", "-q", "README.md", cwd=wsroot / "repo-a")
check("intake_dirty is true only for the repo with a tracked change",
      st(j2)["intake_dirty"] == {"repo-a": True, "repo-b": False, "repo-c": False}, st(j2)["intake_dirty"])
check("issue.md tells intake the label fixed the repo", "fixed to `repo-c`" in (jd(j2) / "issue.md").read_text())
accept(j2, "repo-a")
job("advance", j2, "spec")
check("label overrides intake's REPO", st(j2)["repo"] == "repo-c" and "/.worktrees/repo-c/" in st(j2)["worktree"], st(j2))

# Two jobs in two repos at once; the gate runs each repo's own checks.
ticket(3, "Bad change in A")
j3 = job("create", "PROJ-3").stdout.strip(); accept(j3, "repo-a"); job("advance", j3, "spec")
build(j3, "BAD")
r = gate(j3)
check("gate FAIL in repo-a from repo-a's checks", r.returncode == 1 and "GATE: FAIL" in r.stdout, r.stdout + r.stderr)
r = job("queue")
check("queue shows running jobs with their repos",
      f"resume\tPROJ-2\t{j2}\tspec\tround 0 in repo-c" in r.stdout and f"resume\tPROJ-3\t{j3}\tgate\tround 1 in repo-a" in r.stdout, r.stdout)
r = job("summary")
check("summary has a repo column", "repo" in r.stdout.splitlines()[0] and "repo-b" in r.stdout and "repo-c" in r.stdout, r.stdout)

# Nothing was written into the repos themselves.
dirty = {n: git("status", "--porcelain", "--untracked-files=all", cwd=wsroot / n).strip() for n in REPOS}
check("every repo's checkout stays clean (worktrees live outside them)", not any(dirty.values()), dirty)
check("no .worktrees inside any repo", not any((wsroot / n / ".worktrees").exists() for n in REPOS))

# A reject before intake placed the job: nothing to discard, no crash.
ticket(4, "Question first")
j4 = job("create", "PROJ-4").stdout.strip()
(jd(j4) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- q\n\n## Questions\n1. Which?\n")
job("advance", j4, "needs-info")
r = job("reject", j4, stdin="Nah.\n")
check("rejecting an unplaced workspace job works", st(j4)["stage"] == "rejected", r.stderr)

cfg3 = dict(cfg, branch_format="dev_{ticket}"); (wsroot / "factory/config.json").write_text(json.dumps(cfg3))
ticket(5, "Bad format"); r = job("create", "PROJ-5", ok=False)
check("unknown branch_format placeholder: clear error", r.returncode == 1 and "unknown placeholder" in r.stderr, r.stderr)
cfg3 = dict(cfg, branch_format="dev..{issue}"); (wsroot / "factory/config.json").write_text(json.dumps(cfg3))
r = job("create", "PROJ-5", ok=False)
check("invalid branch name from branch_format: clear error", r.returncode == 1 and "isn't a valid branch name" in r.stderr, r.stderr)
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))

# GitHub Issues in a workspace needs to know whose issues.
cfg2 = dict(cfg, tracker={"type": "github"}); (wsroot / "factory/config.json").write_text(json.dumps(cfg2))
r = job("check-tracker", ok=False)
check("GitHub Issues in a workspace without tracker.repo: clear error", r.returncode == 1 and "tracker.repo" in r.stderr, r.stderr)
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))

# An issue that spans repos: intake's `## Other repos` becomes one ticket per repo.
cfg4 = dict(cfg, concurrency=10, tracker=dict(cfg["tracker"], ready_path=["Grooming Ready"]))
(wsroot / "factory/config.json").write_text(json.dumps(cfg4, indent=2))
r = job("check-tracker")
check("check-tracker shows the ready path", "ready_path: new tickets move Grooming Ready → Sprint Ready" in r.stdout, r.stdout + r.stderr)
bad = dict(cfg4, tracker=dict(cfg4["tracker"], ready_path=["Groomed"])); (wsroot / "factory/config.json").write_text(json.dumps(bad))
r = job("check-tracker", ok=False)
check("check-tracker catches a ready_path status the project lacks", r.returncode != 0 and "'Groomed'" in r.stderr, r.stderr)
(wsroot / "factory/config.json").write_text(json.dumps(cfg4, indent=2))
fj.STATE["next"] = 100; fj.STATE["links"] = []
fj.STATE["create_status"] = "Open"  # new tickets land here; Open → Grooming Ready → Sprint Ready
def accept_split(jid, repo, other, risk="low"):
    (jd(jid) / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: none\nRESCOPED: yes\nREPO: {repo}\n\n"
                                       f"## Summary\n- ok\n\n## Scope\nThe API part.\n\n## Other repos\n{other}")
    route(jid)
ticket(20, "Export orders as CSV")
j20 = job("create", "PROJ-20").stdout.strip()
accept_split(j20, "repo-a", "### repo-z: Nope\nSomething.\n")
r = job("advance", j20, "spec", ok=False)
check("split: an unknown repo in Other repos is refused, listing the repos",
      r.returncode != 0 and "Other repos names repo-z" in r.stderr and "repo-a, repo-b, repo-c" in r.stderr, r.stderr)
accept_split(j20, "repo-a", "### repo-a: Same repo\nSomething.\n")
r = job("advance", j20, "spec", ok=False)
check("split: the job's own repo in Other repos is refused", r.returncode != 0 and "the repo this job builds in" in r.stderr, r.stderr)
accept_split(j20, "repo-a", "### repo-b: Empty\n")
r = job("advance", j20, "spec", ok=False)
check("split: a part with no scope is refused", r.returncode != 0 and "repo-b has no scope" in r.stderr, r.stderr)
check("split refusals filed nothing and left the issue alone",
      "PROJ-100" not in I and not I["PROJ-20"]["comments"] and st(j20)["stage"] == "intake")
accept_split(j20, "repo-a", "### repo-b: Add a CSV button to the orders page\nA button that downloads the export.\n\n"
                            "### `repo-c`: Email the CSV export nightly\nWAITS: yes\nA nightly job that mails the file.\n")
r = job("advance", j20, "spec")
s20 = st(j20)
check("split: the job itself still builds in repo-a", s20["stage"] == "spec" and s20["repo"] == "repo-a" and "warning" not in r.stderr, r.stderr)
check("split: one ticket per other repo, with intake's titles",
      I.get("PROJ-100", {}).get("summary") == "Add a CSV button to the orders page"
      and I.get("PROJ-101", {}).get("summary") == "Email the CSV export nightly", {k: I[k]["summary"] for k in I if k >= "PROJ-100"})
check("split: an independent part is queued and fixed to its repo", sorted(I["PROJ-100"]["labels"]) == ["factory", "factory:repo-b"], I["PROJ-100"]["labels"])
check("split: a part that waits isn't queued yet", I["PROJ-101"]["labels"] == ["factory:repo-c"], I["PROJ-101"]["labels"])
check("split: the queued ticket walks Open → Grooming Ready → Sprint Ready; the waiting one stays Open",
      I["PROJ-100"]["status"] == "Sprint Ready" and I["PROJ-101"]["status"] == "Open",
      (I["PROJ-100"]["status"], I["PROJ-101"]["status"]))
moves = [fj.TID_NAME[b["transition"]["id"]] for m, p, b in fj.LOG if m == "POST" and p == "/rest/api/3/issue/PROJ-100/transitions"]
check("split: one transition per step, in order", moves == ["Grooming Ready", "Sprint Ready"], moves)
d100 = adf_to_text(I["PROJ-100"]["description"])
check("split: the ticket names its parent, its scope and the original request",
      "Split from PROJ-20" in d100 and "`repo-b`" in d100 and "A button that downloads the export." in d100
      and "## Original request" in d100 and "WAITS" not in adf_to_text(I["PROJ-101"]["description"]), d100)
check("split: each ticket is linked to the parent in Jira",
      fj.STATE["links"] == [("Relates", "PROJ-100", "PROJ-20"), ("Relates", "PROJ-101", "PROJ-20")], fj.STATE["links"])
c = adf_to_text(I["PROJ-20"]["comments"][-1]["body"])
check("split: the parent's issue lists the new tickets",
      "split into other repos" in c and "`repo-b`: PROJ-100" in c
      and "`repo-c`: PROJ-101 (queued once this ticket's branch is ready for a pull request)" in c, c)
check("split: job.json records the tickets",
      [(x["repo"], x["issue"], x["queued"]) for x in s20["split_issues"]] == [("repo-b", "PROJ-100", True), ("repo-c", "PROJ-101", False)], s20)
r = job("queue")
check("split: the queued ticket shows up as new work; the waiting one doesn't",
      "new\tPROJ-100" in r.stdout and "PROJ-101" not in r.stdout, r.stdout)

j100 = job("create", "PROJ-100").stdout.strip()
md = (jd(j100) / "issue.md").read_text()
check("split ticket's job knows its parent and its repo", st(j100)["split_from"] == "PROJ-20"
      and "fixed to `repo-b`" in md and "Leave `## Other repos` out" in md, md)
accept_split(j100, "repo-b", "### repo-a: Back again\nThe API part, again.\n")
job("advance", j100, "spec")
check("a split ticket's job never splits again", "PROJ-102" not in I and not st(j100).get("split_issues")
      and st(j100)["repo"] == "repo-b", st(j100))

I["PROJ-101"]["status"] = "Grooming Ready"  # someone groomed it while it waited
job("merged", j20)
check("parent merged: the waiting ticket joins the queue", "factory" in I["PROJ-101"]["labels"]
      and "PROJ-20 merged" in adf_to_text(I["PROJ-101"]["comments"][-1]["body"]) and st(j20)["split_issues"][1]["queued"]
      and I["PROJ-101"]["status"] == "Sprint Ready", I["PROJ-101"])
moves = [fj.TID_NAME[b["transition"]["id"]] for m, p, b in fj.LOG if m == "POST" and p == "/rest/api/3/issue/PROJ-101/transitions"]
check("a ticket already partway along starts from where it is", moves == ["Sprint Ready"], moves)

# Filing problems never block the job: they're warnings, and named on the issue.
cfg5 = dict(cfg4, tracker=dict(cfg["tracker"], link_type="Nope")); (wsroot / "factory/config.json").write_text(json.dumps(cfg5, indent=2))
ticket(21, "Spans three repos")
j21 = job("create", "PROJ-21").stdout.strip()
accept_split(j21, "repo-c", "### repo-a: Part A\nA.\n\n### repo-b: Part B\nB.\n")
fj.STATE["faults"] = [{"method": "POST", "path": "/rest/api/3/issue", "skip": 0}]
fj.STATE["create_status"] = "Open"  # no ready_path here, and Open can't jump to Sprint Ready
r = job("advance", j21, "spec")
c = adf_to_text(I["PROJ-21"]["comments"][-1]["body"])
check("split: a failed create, a bad link type and a blocked move are warnings; the job goes on",
      st(j21)["stage"] == "spec" and "no ticket filed for repo-a" in r.stderr and "wasn't linked" in r.stderr
      and "tracker.link_type" in r.stderr and "move it to Sprint Ready by hand" in r.stderr
      and "tracker.ready_path" in r.stderr, r.stderr)
check("split: the issue says which part to file by hand",
      "`repo-a`: couldn't be filed, so file it by hand" in c and "`repo-b`: PROJ-102" in c
      and [x["repo"] for x in st(j21)["split_issues"]] == ["repo-b"], c)

# A low or medium risk job releases `WAITS: yes` tickets at handoff ("ready for a PR"); `WAITS: merge`
# and high risk jobs wait for the merge. If the change goes back or dies, the early tickets hear about it.
(wsroot / "factory/config.json").write_text(json.dumps(cfg4, indent=2))
fj.STATE["create_status"] = "Open"
def to_handoff(jid, filename):
    build(jid, filename)
    assert gate(jid).returncode == 0
    job("advance", jid, "review"); pass_reviews(jid)
    job("sync", jid); job("advance", jid, "approve")
    (jd(jid) / "decision.md").write_text("APPROVE\n\n## Summary\n- good\n")
    r = job("merge", jid)
    assert st(jid)["stage"] == "handoff", r.stdout + r.stderr
def split(jid, repo):
    return next(x for x in st(jid)["split_issues"] if x["repo"] == repo)

ticket(22, "Orders API with a billing client")
j22 = job("create", "PROJ-22").stdout.strip()
accept_split(j22, "repo-a", "### repo-b: Call the new orders endpoint\nWAITS: yes\nUse it.\n\n"
                            "### repo-c: Bump the orders client\nWAITS: merge\nNeeds the published client.\n", risk="medium")
job("advance", j22, "spec")
b22, c22 = split(j22, "repo-b"), split(j22, "repo-c")
c = adf_to_text(I["PROJ-22"]["comments"][-1]["body"])
check("medium risk: WAITS: yes waits for handoff, WAITS: merge for the merge",
      (b22["release"], c22["release"]) == ("handoff", "merge")
      and f"`repo-b`: {b22['ref']} (queued once this ticket's branch is ready for a pull request)" in c
      and f"`repo-c`: {c22['ref']} (queued once this ticket merges)" in c, c)
check("medium risk: neither waiting ticket is queued before handoff",
      I[b22["issue"]]["labels"] == ["factory:repo-b"] and I[c22["issue"]]["labels"] == ["factory:repo-c"])
check("the waiting ticket says what it waits for", "ready for a pull request" in adf_to_text(I[b22["issue"]]["description"]))
to_handoff(j22, "orders-api.txt")
b = I[b22["issue"]]
check("handoff: the WAITS: yes ticket joins the queue and walks to Sprint Ready",
      "factory" in b["labels"] and b["status"] == "Sprint Ready" and split(j22, "repo-b")["queued_at"] == "handoff", b)
note = adf_to_text(b["comments"][-1]["body"])
check("handoff: it's told the change isn't merged yet, and where it is",
      "ready for a pull request" in note and "isn't merged into `main` yet" in note and st(j22)["branch"] in note, note)
check("handoff: the WAITS: merge ticket still waits", "factory" not in I[c22["issue"]]["labels"], I[c22["issue"]]["labels"])
r = job("queue")
check("handoff: the released ticket shows up as new work", f"new\t{b22['ref']}" in r.stdout and c22["ref"] not in r.stdout, r.stdout)
r = job("feedback", j22, stdin="Rename the endpoint.\n")
check("feedback after handoff: a warning names the early ticket", f"{b22['ref']} was queued when this job's branch" in r.stderr, r.stderr)
check("feedback after handoff: the early ticket gets a heads-up; the waiting one doesn't",
      "went back for changes" in adf_to_text(I[b22["issue"]]["comments"][-1]["body"])
      and not any("heads-up" in adf_to_text(x["body"]) for x in I[c22["issue"]]["comments"]))

ticket(23, "Risky schema change")
j23 = job("create", "PROJ-23").stdout.strip()
accept_split(j23, "repo-a", "### repo-b: Read the new column\nWAITS: yes\nRead it.\n", risk="high")
job("advance", j23, "spec")
b23 = split(j23, "repo-b")
check("high risk: WAITS: yes waits for the merge", b23["release"] == "merge"
      and "(queued once this ticket merges)" in adf_to_text(I["PROJ-23"]["comments"][-1]["body"]))
to_handoff(j23, "schema.txt")
check("high risk: still waiting at handoff", "factory" not in I[b23["issue"]]["labels"], I[b23["issue"]]["labels"])

ticket(24, "Short-lived")
j24 = job("create", "PROJ-24").stdout.strip()
accept_split(j24, "repo-a", "### repo-b: Use the short-lived thing\nWAITS: yes\nUse it.\n")
job("advance", j24, "spec"); to_handoff(j24, "short.txt")
b24 = split(j24, "repo-b")
r = job("reject", j24, stdin="Not doing this after all.\n")
check("reject after handoff: the early ticket hears its base change won't merge",
      "was rejected" in adf_to_text(I[b24["issue"]]["comments"][-1]["body"]) and b24["ref"] in r.stderr, r.stderr)
r = job("reject", j23, stdin="No.\n")
check("reject: a ticket that was never released gets no heads-up",
      not any("heads-up" in adf_to_text(x["body"]) for x in I[b23["issue"]]["comments"]) and "warning" not in r.stderr, r.stderr)

# Intake → spec stopped among the split tickets, then run again: each part is filed once and noted once.
TWO_PARTS = "### repo-b: Part B\nB.\n\n### repo-c: Part C\nWAITS: merge\nC.\n"
def split_job(n):
    ticket(n, f"Interrupted split {n}")
    jid = job("create", f"PROJ-{n}").stdout.strip()
    accept_split(jid, "repo-a", TWO_PARTS)
    return jid, set(I)
def split_notes(n):
    return [t for t in (adf_to_text(c["body"]) for c in I[f"PROJ-{n}"]["comments"]) if "split into other repos" in t]
def names_both(jid, n, before):
    """One ticket per part, each recorded once, and one comment naming both."""
    parts = {x["repo"]: x["issue"] for x in st(jid)["split_issues"]}
    notes = split_notes(n)
    return (st(jid)["stage"] == "spec" and [x["repo"] for x in st(jid)["split_issues"]] == ["repo-b", "repo-c"]
            and set(I) - before == set(parts.values()) and [I[k]["summary"] for k in parts.values()] == ["Part B", "Part C"]
            and len(notes) == 1 and f"`repo-b`: {parts['repo-b']}" in notes[0]
            and f"`repo-c`: {parts['repo-c']} (queued once this ticket merges)" in notes[0])
def killed_at_link(jid, skip):
    """`advance <jid> spec`, killed while it links the split ticket after `skip` others."""
    return fj.kill_at([str(wsroot / "factory/bin/job"), "advance", jid, "spec"], env,
                      method="POST", path="/rest/api/3/issueLink", skip=skip)

j30, before = split_job(30)
there = killed_at_link(j30, 0)
check("split killed after the first part: that ticket is saved, the job is in intake and nothing is noted",
      there and st(j30)["stage"] == "intake" and [x["repo"] for x in st(j30)["split_issues"]] == ["repo-b"]
      and len(set(I) - before) == 1 and not split_notes(30), (there, st(j30)))
r = job("advance", j30, "spec", ok=False)
check("the retry files only the second part, and one comment names both", r.returncode == 0 and names_both(j30, 30, before)
      and st(j30)["splits_noted"] is True, (r.stderr, st(j30), split_notes(30)))
def setup_warnings(r):
    return [l for l in r.stderr.splitlines() if l.startswith("job: warning:") and "stopped before setting it up" in l]
b30, c30 = split(j30, "repo-b")["ref"], split(j30, "repo-c")["ref"]
w = setup_warnings(r)
check("the retry warns about the first ticket only: what to link and which status to move it to, by hand",
      len(w) == 1 and f"{b30}, the ticket for repo-b" in w[0] and "link it to PROJ-30 by hand" in w[0]
      and "move it to Sprint Ready by hand" in w[0] and c30 not in r.stderr, r.stderr)
check("the retry doesn't move that ticket itself", I[b30]["status"] == "Open", I[b30]["status"])

j31, before = split_job(31)
there = killed_at_link(j31, 1)
check("split killed with both parts filed: both are saved, nothing is noted",
      there and len(st(j31)["split_issues"]) == 2 and not split_notes(31), (there, st(j31)))
r = job("advance", j31, "spec", ok=False)
check("the retry files nothing and posts the comment", r.returncode == 0 and names_both(j31, 31, before),
      (r.stderr, st(j31), split_notes(31)))
w = setup_warnings(r)
check("it warns about the second ticket only: the link, and no move, since that one waits for the merge",
      len(w) == 1 and f"{split(j31, 'repo-c')['ref']}, the ticket for repo-c" in w[0] and "link it to PROJ-31 by hand" in w[0]
      and "move it to" not in w[0] and I[split(j31, "repo-b")["ref"]]["status"] == "Sprint Ready", r.stderr)

# After that comment nothing else calls out, so the last step fails instead: while the comment is held,
# intake.md becomes a folder, which the sync before the final save can't read.
j32, before = split_job(32)
intake, aside = jd(j32) / "intake.md", jd(j32) / "aside.md"
arrived, release = threading.Event(), threading.Event()
fj.STATE["faults"] = [{"method": "POST", "path": "/rest/api/3/issue/PROJ-32/comment", "skip": 1, "hold": (arrived, release)}]
p = subprocess.Popen([str(wsroot / "factory/bin/job"), "advance", j32, "spec"], env=env,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
there = arrived.wait(60)
intake.rename(aside); intake.mkdir()
release.set(); code = p.wait()
intake.rmdir(); aside.rename(intake)
check("failed after the split comment: it's posted and splits_noted is saved, the job is in intake",
      there and code != 0 and st(j32)["stage"] == "intake" and st(j32).get("splits_noted") is True
      and len(split_notes(32)) == 1, (there, code, st(j32)))
r = job("advance", j32, "spec", ok=False)
check("the retry files nothing, posts no second comment and has nothing to warn about",
      r.returncode == 0 and names_both(j32, 32, before) and "warning" not in r.stderr,
      (r.stderr, st(j32), split_notes(32)))

# With tracker.subtasks a job's path is saved before its worktree is made. A job that stops there and is then
# rejected leaves what is at the path alone.
(wsroot / "factory/config.json").write_text(json.dumps(
    {**cfg, "concurrency": 50, "tracker": {**cfg["tracker"], "subtasks": {}}}, indent=2))
ticket(40, "Path taken")
j40 = job("create", "PROJ-40").stdout.strip()
accept(j40, "repo-a")
wt40 = wsroot / ".worktrees/repo-a" / j40.split("-")[0]
git("worktree", "add", "-q", "-b", "someone-elses", str(wt40), "origin/main", cwd=wsroot / "repo-a")
(wt40 / "notes.txt").write_text("mine\n")
trees40 = lambda: git("worktree", "list", "--porcelain", cwd=wsroot / "repo-a")
before = trees40()
r = job("advance", j40, "spec", ok=False)
check("sub-tasks: intake → spec stops on another branch's worktree, with the job's path saved",
      r.returncode != 0 and "someone-elses" in r.stderr and st(j40)["stage"] == "intake"
      and st(j40)["worktree"] == str(wt40), (r.stderr, st(j40)))
I["PROJ-40"]["labels"] = []
job("queue", "--park")
parked = st(j40)["stage"]
r = job("reject", j40, stdin="Not now.\n", ok=False)
check("sub-tasks: parked, then rejected: that worktree, its file and its branch stay",
      parked == "parked" and r.returncode == 0 and st(j40)["stage"] == "rejected" and trees40() == before
      and (wt40 / "notes.txt").read_text() == "mine\n" and "doesn't hold this job's worktree" in r.stderr,
      (parked, r.stderr, st(j40), trees40()))
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))

srv.shutdown()
check.finish()
