"""`job queue --startable`, the read after every transition: the same sweep as
plain `job queue`, printing only a `moved` row for each job the sweep moved,
then the `new` rows and replied `resume` rows that fit a free slot. On GitHub
(fake `gh`), on Jira and on Linear in git mode (fake Jira, fake Linear), and in
a workspace of several repos; plain `job queue` keeps its rows and never prints
`moved`."""
import json, os, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, FAKE_BIN, REPO, Checks, minimal_path, workdir
import fake_jira as fj
import fake_linear as fl
from pipeline import Factory

check = Checks()


def startable_rows(plain):
    """The rows of plain `job queue` that `--startable` prints after its `moved` rows."""
    return [l for l in plain.splitlines() if l.startswith("new\t") or l.startswith("resume\t") and l.endswith("\tauthor replied")]


def both(run):
    """`queue --startable`, then plain `queue` in the state it left. Returns (startable result, plain result)."""
    s = run("queue", "--startable")
    return s, run("queue")


def agrees(s, p):
    """--startable's rows after its `moved` rows are exactly plain queue's new and replied resume rows."""
    return [l for l in s.stdout.splitlines() if not l.startswith("moved\t")] == startable_rows(p.stdout)


def to_build(f, issue, title, filename):
    """create → intake ACCEPT → spec → build, with a commit pushed and build.md READY. Returns the job id."""
    jid = f.job("create", issue).stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    f.bin("route", jid)
    f.job("advance", jid, "spec")
    (d / "spec.md").write_text(f"# {title}\n\n> Issue: x\n")
    f.job("advance", jid, "build")
    f.commit_and_push(jid, filename, "first\n")
    (d / "build.md").write_text(f"STATUS: READY\n\n# Build: {title}\n\n## Summary\n- adds {filename}\n\n## Log\n")
    return jid


def set_config(f, **keys):
    cfg = json.loads((f.repo / "factory/config.json").read_text())
    cfg.update(keys)
    (f.repo / "factory/config.json").write_text(json.dumps(cfg, indent=2))


# ================= GitHub Issues + PRs ==================
print("--- GitHub Issues + PRs")
def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 2
ghdir = workdir("fake-gh-queue"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {"51": {"title": "First job", "body": "b", "author": "alice",
                                                "labels": ["factory"], "state": "OPEN", "comments": []}}}))
glog.write_text("")
g = Factory("queue-github", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                     "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})
def gh_edit(change):
    st = json.loads(gstate.read_text())
    change(st)
    gstate.write_text(json.dumps(st))
def gh_issue(n, title):
    gh_edit(lambda st: st["issues"].update({n: {"title": title, "body": "b", "author": "alice", "labels": ["factory"],
                                                "state": "OPEN", "comments": []}}))
def set_pr(jid, **keys):
    gh_edit(lambda st: st["prs"][str(g.state(jid)["pr"])].update(keys))
gq = lambda *a: g.job(*a, ok=False)

# Arguments: only `queue` or `queue --startable`.
for bad in (["--bogus"], ["--startable", "extra"], ["--startable", "--startable"], ["extra"]):
    r = gq("queue", *bad)
    check(f"queue {' '.join(bad)}: refused with bad arguments", r.returncode != 0 and "bad arguments" in r.stderr
          and not r.stdout, (r.returncode, r.stdout, r.stderr[:200]))
r = g.job("--help")
check("--help lists `job queue --startable`", "\n  job queue --startable " in r.stdout, r.stdout[:600])

ja = to_build(g, "51", "First job", "a.txt")
gh_issue("53", "Late ticket")  # labeled while the job builds
g.job("advance", ja, "gate")
s, p = both(gq)
check("github: right after build → gate, a ticket labeled during the build is a `new` row, and nothing else",
      s.returncode == 0 and s.stdout == "new\t53\t-\t-\tLate ticket\n", (s.stdout, s.stderr))
check("github: plain queue has the running job as resume and the ticket as new, and agrees with --startable",
      f"resume\t51\t{ja}\tgate\tround 1" in p.stdout and "new\t53\t-\t-\tLate ticket" in p.stdout and agrees(s, p)
      and "moved\t" not in p.stdout, p.stdout)

# Every slot busy: --startable prints nothing for a new ticket; plain queue holds it.
jb = g.job("create", "53").stdout.strip()
gh_issue("54", "Waits for a slot")
s, p = both(gq)
check("github: every slot busy, --startable prints nothing and exits 0", s.returncode == 0 and s.stdout == "",
      (s.returncode, s.stdout, s.stderr))
check("github: every slot busy, plain queue shows the ticket as hold, after both running jobs",
      p.stdout == f"resume\t51\t{ja}\tgate\tround 1\nresume\t53\t{jb}\tintake\tround 0\n"
                  "hold\t54\t-\t-\tconcurrency 2 reached\n", p.stdout)

# A PR merged by hand while its job is in a running stage: moved, and its slot goes to the waiting ticket.
pr_a = g.state(ja)["pr"]
set_pr(ja, state="MERGED")
s, p = both(gq)
check("github: a PR merged by hand is a `moved ... merged` row, first, then the ticket that now fits",
      s.returncode == 0 and s.stdout == f"moved\t51\t{ja}\tmerged\tPR #{pr_a} merged outside the factory (was gate)\n"
                                        "new\t54\t-\t-\tWaits for a slot\n", (s.stdout, s.stderr))
check("github: the job is merged", g.state(ja)["stage"] == "merged", g.state(ja)["stage"])
check("github: plain queue in that state has no moved row, the merged job as skip, the ticket as new",
      "moved\t" not in p.stdout and f"skip\t51\t{ja}\tmerged\tmerged" in p.stdout
      and "new\t54\t-\t-\tWaits for a slot" in p.stdout and agrees(s, p), p.stdout)
s = gq("queue", "--startable")
check("github: the move is reported once", s.stdout == "new\t54\t-\t-\tWaits for a slot\n", s.stdout)

jc = g.job("create", "54").stdout.strip()
set_config(g, concurrency=10)

# A files-only job handed off, whose ticket the team closes after running its files.
gh_issue("55", "Fix bad rows")
jf = g.to_files_approved("55", "Fix bad rows", {"01-fix.sql": "UPDATE t SET v = 1 WHERE id = 2;\n"})
g.job("merge", jf)
s = gq("queue", "--startable")
check("github: a files job waiting in handoff prints nothing", s.stdout == "" and g.state(jf)["stage"] == "handoff",
      (s.stdout, g.state(jf)["stage"]))
gh_edit(lambda st: st["issues"]["55"].update(state="CLOSED"))
s, p = both(gq)
check("github: a closed files-only handoff job is a `moved ... delivered` row",
      s.returncode == 0 and s.stdout == f"moved\t55\t{jf}\tdelivered\tticket closed after its files ran (was handoff)\n",
      (s.stdout, s.stderr))
check("github: the files job is delivered", g.state(jf)["stage"] == "delivered", g.state(jf)["stage"])
check("github: plain queue has no moved row", "moved\t" not in p.stdout and agrees(s, p), p.stdout)

# Merge-queue PRs: one GitHub closes, one it merges, one still waiting.
def to_queued(issue, title, filename):
    gh_issue(issue, title)
    jid = g.to_handoff_ready(issue, title, filename)
    gh_edit(lambda st: st.setdefault("merge_queue", []).append(g.state(jid)["pr"]))
    g.job("merge", jid)
    return jid
jq1, jq2, jq3 = (to_queued("56", "Closed in the queue", "q1.txt"), to_queued("57", "Merged from the queue", "q2.txt"),
                 to_queued("58", "Still queued", "q3.txt"))
s, p = both(gq)
check("github: PRs waiting in the merge queue print nothing (plain queue shows them as wait)",
      s.stdout == "" and all(g.state(j)["stage"] == "merging" for j in (jq1, jq2, jq3))
      and all(f"wait\t{n}\t{j}\tmerging" in p.stdout for n, j in (("56", jq1), ("57", jq2), ("58", jq3))),
      (s.stdout, p.stdout))
set_pr(jq1, state="CLOSED")
set_pr(jq2, state="MERGED")
s, p = both(gq)
pr1, pr2 = g.state(jq1)["pr"], g.state(jq2)["pr"]
# The is-merged check comes first in the sweep, so it finishes the merged PR before the closed one settles.
check("github: a merged merge-queue PR is `moved ... merged`, then a closed one `moved ... needs-human`, in the order they moved",
      s.returncode == 0 and s.stdout == f"moved\t57\t{jq2}\tmerged\tPR #{pr2} merged outside the factory (was merging)\n"
                                        f"moved\t56\t{jq1}\tneeds-human\tPR #{pr1} did not merge; see decision.md (was merging)\n",
      (s.stdout, s.stderr))
check("github: the jobs are needs-human and merged; the one still queued stays merging",
      (g.state(jq1)["stage"], g.state(jq2)["stage"], g.state(jq3)["stage"]) == ("needs-human", "merged", "merging"),
      (g.state(jq1)["stage"], g.state(jq2)["stage"], g.state(jq3)["stage"]))
check("github: plain queue has no moved row", "moved\t" not in p.stdout and f"wait\t56\t{jq1}\tneeds-human" in p.stdout
      and f"skip\t57\t{jq2}\tmerged" in p.stdout, p.stdout)

# Nothing to do: running jobs, wait and skip rows (and a running job whose ticket closed) never appear.
gh_edit(lambda st: st["issues"]["53"].update(state="CLOSED"))
s, p = both(gq)
check("github: nothing to do prints nothing and exits 0", s.returncode == 0 and s.stdout == "", (s.returncode, s.stdout, s.stderr))
check("github: ... while plain queue has resume, wait and skip rows",
      f"resume\t54\t{jc}\tintake" in p.stdout and f"wait\t58\t{jq3}\tmerging" in p.stdout
      and f"skip\t51\t{ja}\tmerged" in p.stdout and f"skip\t53\t{jb}\tintake\tticket closed; parks at its next stage boundary, or when the next /factory run starts" in p.stdout
      and "moved\t" not in p.stdout, p.stdout)

# A sweep that fails part-way: A's PR merged by hand, then `gh` fails on B's (a later job) merged check.
gh_issue("59", "Moved before the failure")
gh_issue("60", "Fails its merged check")
jfa, jfb = to_build(g, "59", "Moved before the failure", "f1.txt"), to_build(g, "60", "Fails its merged check", "f2.txt")
g.job("advance", jfa, "gate")
g.job("advance", jfb, "gate")
pr_fa = g.state(jfa)["pr"]
set_pr(jfa, state="MERGED")
gh_edit(lambda st: st.update(pr_view_fails=[g.state(jfb)["pr"]]))
s = gq("queue", "--startable")
check("github: a sweep that fails after a move still prints that `moved` row, and nothing else",
      s.stdout == f"moved\t59\t{jfa}\tmerged\tPR #{pr_fa} merged outside the factory (was gate)\n", (s.stdout, s.stderr))
check("github: ... with the error on stderr and a non-zero exit",
      s.returncode != 0 and "fake gh: timed out" in s.stderr, (s.returncode, s.stderr))
check("github: ... and the moved job is merged", g.state(jfa)["stage"] == "merged", g.state(jfa)["stage"])
p = gq("queue")
check("github: plain queue on that failure prints nothing and exits non-zero", p.returncode != 0 and p.stdout == "",
      (p.returncode, p.stdout, p.stderr))
gh_edit(lambda st: st.pop("pr_view_fails"))
s = gq("queue", "--startable")
check("github: once the failure clears, the move isn't reported again", s.returncode == 0 and "moved\t59\t" not in s.stdout,
      (s.returncode, s.stdout, s.stderr))

# ================= Jira, git mode ==================
print("--- Jira, git mode")
srv = fj.serve()
I = fj.STATE["issues"]
I.clear()
def jira_git(cfg):
    cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                      "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
    cfg["codehost"] = {"type": "git"}; cfg["concurrency"] = 2
jenv = {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token", "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
        "PATH": minimal_path()}
f = Factory("queue-jira", jira_git, jenv)
desc = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}
def ticket(key, title):
    I[key] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
fq = lambda *a: f.job(*a, ok=False)
ticket("PROJ-61", "Unclear ask"); ticket("PROJ-62", "Running one")

ji = f.job("create", "PROJ-61").stdout.strip()
(f.dir(ji) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                     "## Summary\n- unclear\n\n## Questions\n1. Which one?\n")
f.job("advance", ji, "needs-info")
jr = to_build(f, "PROJ-62", "Running one", "r.txt")
f.job("advance", jr, "gate")
ticket("PROJ-63", "New on Jira")
s, p = both(fq)
check("jira: a free slot yields the `new` row; the needs-info job with no reply and the running job never appear",
      s.returncode == 0 and s.stdout == "new\tPROJ-63\t-\t-\tNew on Jira\n", (s.stdout, s.stderr))
check("jira: plain queue agrees, with the wait and resume rows", agrees(s, p)
      and f"wait\tPROJ-61\t{ji}\tneeds-info\twaiting for the author" in p.stdout
      and f"resume\tPROJ-62\t{jr}\tgate" in p.stdout, p.stdout)

I["PROJ-61"]["comments"].append({"id": "r1", "author": fj.REPORTER, "created": "2026-11-27T02:00:00.000+0000",
    "body": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "This one."}]}]}})
s, p = both(fq)
check("jira: the reporter's reply yields `resume ... author replied`; one free slot, so the new ticket waits",
      s.stdout == f"resume\tPROJ-61\t{ji}\tneeds-info\tauthor replied\n", s.stdout)
check("jira: plain queue holds the new ticket", "hold\tPROJ-63\t-\t-\tconcurrency 2 reached" in p.stdout and agrees(s, p), p.stdout)

jn = f.job("create", "PROJ-63").stdout.strip()
ticket("PROJ-64", "Another")
s, p = both(fq)
check("jira: every slot busy yields no output and exit 0", s.returncode == 0 and s.stdout == "", (s.stdout, s.stderr))
check("jira: plain queue holds the replied job and the new ticket",
      f"hold\tPROJ-61\t{ji}\tneeds-info\tconcurrency 2 reached" in p.stdout
      and "hold\tPROJ-64\t-\t-\tconcurrency 2 reached" in p.stdout, p.stdout)

branch = f.state(jr)["branch"]
f.team_merge(branch, "no-ff")
s, p = both(fq)
check("jira: a job merged by hand (git mode) is `moved ... merged`, then the replied job takes its slot",
      s.stdout == f"moved\tPROJ-62\t{jr}\tmerged\t{branch} merged into main outside the factory (was gate)\n"
                  f"resume\tPROJ-61\t{ji}\tneeds-info\tauthor replied\n", (s.stdout, s.stderr))
check("jira: the job is merged, and plain queue has no moved row",
      f.state(jr)["stage"] == "merged" and "moved\t" not in p.stdout and agrees(s, p), (f.state(jr)["stage"], p.stdout))
srv.shutdown()

# ================= Linear, git mode ==================
print("--- Linear, git mode")
srv = fl.serve()
I = fl.STATE["issues"]
def linear_git(cfg):
    cfg["tracker"] = {"type": "linear", "team": "ENG", "api_url": f"http://127.0.0.1:{srv.server_port}/graphql",
                      "ready_status": "Todo", "start_status": "In Progress", "merged_status": "In Review"}
    cfg["codehost"] = {"type": "git"}; cfg["concurrency"] = 2
f = Factory("queue-linear", linear_git, {"LINEAR_API_KEY": fl.KEY, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
                                         "PATH": minimal_path()})
fq = lambda *a: f.job(*a, ok=False)
fl.add_issue("ENG-61", "Unclear ask"); fl.add_issue("ENG-62", "Running one")
ji = f.job("create", "ENG-61").stdout.strip()
(f.dir(ji) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                     "## Summary\n- unclear\n\n## Questions\n1. Which one?\n")
f.job("advance", ji, "needs-info")
jr = to_build(f, "ENG-62", "Running one", "r.txt")
f.job("advance", jr, "gate")
fl.add_issue("ENG-63", "New on Linear")
fl.add_issue("ENG-60", "Still in triage", status="Triage")
s, p = both(fq)
check("linear: a free slot yields the `new` row; the needs-info job, the running job and a Triage issue never appear",
      s.returncode == 0 and s.stdout == "new\tENG-63\t-\t-\tNew on Linear\n", (s.stdout, s.stderr))
check("linear: plain queue agrees, with the wait and resume rows", agrees(s, p)
      and f"wait\tENG-61\t{ji}\tneeds-info\twaiting for the author" in p.stdout
      and f"resume\tENG-62\t{jr}\tgate" in p.stdout, p.stdout)
fl.comment("ENG-61", fl.CREATOR, "This one.")
s, p = both(fq)
check("linear: the creator's reply yields `resume ... author replied`; one free slot, so the new issue waits",
      s.stdout == f"resume\tENG-61\t{ji}\tneeds-info\tauthor replied\n", s.stdout)
check("linear: plain queue holds the new issue", "hold\tENG-63\t-\t-\tconcurrency 2 reached" in p.stdout and agrees(s, p), p.stdout)
f.job("create", "ENG-63")
s, p = both(fq)
check("linear: every slot busy yields no output and exit 0", s.returncode == 0 and s.stdout == "", (s.stdout, s.stderr))
branch = f.state(jr)["branch"]
f.team_merge(branch, "no-ff")
s, p = both(fq)
check("linear: a job merged by hand (git mode) is `moved ... merged`, moves the issue to In Review, then the replied job takes its slot",
      s.stdout == f"moved\tENG-62\t{jr}\tmerged\t{branch} merged into main outside the factory (was gate)\n"
                  f"resume\tENG-61\t{ji}\tneeds-info\tauthor replied\n" and I["ENG-62"]["state"] == "In Review",
      (s.stdout, s.stderr, I["ENG-62"]["state"]))
check("linear: the job is merged, and plain queue has no moved row",
      f.state(jr)["stage"] == "merged" and "moved\t" not in p.stdout and agrees(s, p), (f.state(jr)["stage"], p.stdout))
srv.shutdown()

# ================= Workspace: Jira, several repos ==================
print("--- workspace: Jira, several repos")
srv = fj.serve(); I = fj.STATE["issues"]; I.clear()
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]
def git(*a, cwd):
    r = subprocess.run(GIT + list(a), cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0: raise SystemExit(f"git {' '.join(a)} in {cwd}: {r.stderr}")
    return r.stdout
work = workdir("queue-workspace")
wsroot = work / "clones"
wsroot.mkdir()
for d in ("factory", ".claude"):
    shutil.copytree(REPO / d, wsroot / d, ignore=shutil.ignore_patterns("__pycache__", "jobs"))
REPOS = {"repo-a": "A.md", "repo-b": "B.md"}
(wsroot / "factory/checks").mkdir()
for name, marker in REPOS.items():
    origin = work / "hosted" / f"{name}.git"
    git("init", "-q", "--bare", str(origin), cwd=work)
    r = wsroot / name; r.mkdir()
    git("init", "-q", cwd=r); (r / marker).write_text(name); (r / "README.md").write_text(name)
    git("add", "-A", cwd=r); git("commit", "-qm", "init", cwd=r)
    git("remote", "add", "origin", str(origin), cwd=r); git("push", "-q", "origin", "main", cwd=r)
    (wsroot / f"factory/checks/{name}.sh").write_text(f"#!/usr/bin/env bash\nset -euo pipefail\ntest -f {marker}\n")
cfg = json.loads((wsroot / "factory/config.json").read_text())
cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                  "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
cfg["codehost"] = {"type": "git"}
cfg["concurrency"] = 3
cfg["repos"] = {n: {"description": f"the {n} service", "codehost": {"type": "git"}} for n in REPOS}
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))
env = dict(BASE_ENV, JIRA_EMAIL="bot@example.com", JIRA_API_TOKEN="secret-token", NO_PROXY="127.0.0.1",
           no_proxy="127.0.0.1", CLAUDE_CONFIG_DIR=str(work / "cfg"), PATH=minimal_path())
def wjob(*a, ok=True):
    r = subprocess.run([str(wsroot / "factory/bin/job"), *a], capture_output=True, text=True, env=env)
    if ok and r.returncode != 0: raise SystemExit(f"FAILED job {' '.join(a)}:\n{r.stdout}{r.stderr}")
    return r
wq = lambda *a: wjob(*a, ok=False)
def st(jid): return json.loads((wsroot / "factory/jobs" / jid / "job.json").read_text())
def jd(jid): return wsroot / "factory/jobs" / jid
def ws_build(issue, repo, filename):
    """create → intake ACCEPT in <repo> → spec → build (commit pushed) → gate. Returns the job id."""
    jid = wjob("create", issue).stdout.strip()
    (jd(jid) / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\nREPO: {repo}\n\n"
                                       "## Summary\n- ok\n\n## Scope\nDo it.\n")
    r = subprocess.run([str(wsroot / "factory/bin/route"), jid], capture_output=True, text=True, env=env)
    assert r.returncode == 0, r.stderr
    wjob("advance", jid, "spec")
    (jd(jid) / "spec.md").write_text(f"# Change {filename}\n"); wjob("advance", jid, "build")
    wt = Path(st(jid)["worktree"]); (wt / filename).write_text("x\n")
    git("add", filename, cwd=wt); git("commit", "-qm", f"add {filename}", cwd=wt); git("push", "-q", "-u", "origin", st(jid)["branch"], cwd=wt)
    (jd(jid) / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- adds {filename}\n")
    wjob("advance", jid, "gate")
    return jid

ticket("PROJ-71", "Work in repo a")
wa = ws_build("PROJ-71", "repo-a", "wa.txt")
check("workspace: the first job runs in repo-a", st(wa)["repo"] == "repo-a" and st(wa)["stage"] == "gate", st(wa))
ticket("PROJ-72", "Work for repo b")
s, p = both(wq)
check("workspace: a new ticket is a `new` row while a job runs in another repo",
      s.returncode == 0 and s.stdout == "new\tPROJ-72\t-\t-\tWork for repo b\n", (s.stdout, s.stderr))
check("workspace: plain queue agrees, with the running job's repo",
      f"resume\tPROJ-71\t{wa}\tgate\tround 1 in repo-a" in p.stdout and agrees(s, p), p.stdout)
wb = ws_build("PROJ-72", "repo-b", "wb.txt")
s = wq("queue", "--startable")
check("workspace: two jobs running in two repos, nothing to do: no output", s.returncode == 0 and s.stdout == "", s.stdout)

team = work / "team-a"
git("clone", "-q", str(work / "hosted/repo-a.git"), str(team), cwd=work)
wa_branch = st(wa)["branch"]
git("merge", "-q", "--no-ff", "-m", "Merged by hand", f"origin/{wa_branch}", cwd=team)
git("push", "-q", "origin", "main", cwd=team)
s, p = both(wq)
check("workspace: the job merged in its repo is `moved ... merged`; the job in the other repo doesn't appear",
      s.stdout == f"moved\tPROJ-71\t{wa}\tmerged\t{wa_branch} merged into main outside the factory (was gate)\n",
      (s.stdout, s.stderr))
check("workspace: merged in repo-a, the repo-b job untouched, and plain queue has no moved row",
      st(wa)["stage"] == "merged" and st(wb)["stage"] == "gate" and "moved\t" not in p.stdout
      and f"resume\tPROJ-72\t{wb}\tgate\tround 1 in repo-b" in p.stdout, (st(wa)["stage"], st(wb)["stage"], p.stdout))
srv.shutdown()

check.finish()
