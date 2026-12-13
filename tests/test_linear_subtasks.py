"""Linear with `tracker.subtasks`: each job is tracked on a sub-issue of its issue.

Linear's sub-issues are plain issues with a parent, in the team's one
workflow, so `"subtasks": {}` takes the issue's states as its defaults
(Todo → In Progress → In Review, and Canceled for a rejected job). Intake's
NEEDS-INFO and REJECT stay on the issue; from intake's ACCEPT on, every
comment, label, state move and attachment goes on the sub-issue, whose
identifier the PR title and the branch use, and the issue is left alone.
Covers check-tracker, the queue (which never takes the factory's own
sub-issues for new work), needs-human, feedback from the sub-issue, rejection
(the sub-issue is canceled), the handoff and merge (In Review), a files job
(In Review at handoff, delivered once the sub-issue is done), a workspace
issue whose other repos' parts become sibling sub-issues, and the factory's
words: "sub-issue", never "sub-task"."""
import json, os, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks, minimal_path, workdir
import fake_linear as fl
from pipeline import Factory

check = Checks()
srv = fl.serve()
I = fl.STATE["issues"]
LINEAR_ENV = {"LINEAR_API_KEY": fl.KEY, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PATH": minimal_path()}
TRACKER = {"type": "linear", "team": "ENG", "ready_status": "Todo", "start_status": "In Progress",
           "merged_status": "In Review", "api_url": f"http://127.0.0.1:{srv.server_port}/graphql", "subtasks": {}}


def ticket(key, title, labels=("factory",)):
    fl.add_issue(key, title, labels, status="Todo", description="x")


def comment(key, who, text):
    fl.comment(key, who, text)


def last(key):
    return I[key]["comments"][-1]["body"] if I[key]["comments"] else ""


def subtasks_of(key):
    return [k for k, v in I.items() if v["parent"] == key]


def attached(key):
    return [a["title"] for a in fl.STATE["attachments"] if a["issue"] == key]


# ================= one repo, git mode ==================
print("--- one repo")


def patch(cfg):
    cfg["tracker"] = dict(TRACKER)
    cfg["codehost"] = {"type": "git"}
    cfg["branch_format"] = "dev_{issue}_{slug}"


f = Factory("linear-subtasks", patch, LINEAR_ENV)
r = f.job("check-tracker")
check("check-tracker: the four sub-issue states exist; the defaults follow the issue's",
      "subtasks: each job is tracked on a sub-issue: Todo → In Progress → In Review → Canceled" in r.stdout
      and "subtasks.closed_status: 'Canceled' exists in ENG" in r.stdout, r.stdout)
check("check-tracker: the queue takes issues and sub-issues each in their own states",
      '"or": [{"parent": {"null": true}, "state": {"name": {"in": ["Todo", "In Progress"]}}}, '
      '{"parent": {"null": false}, "state": {"name": {"in": ["Todo", "In Progress"]}}}]' in r.stdout, r.stdout)
cfg_path = f.repo / "factory/config.json"
good = cfg_path.read_text()
for bad, want in (({"issue_type": "Sub-task"}, "subtasks.issue_type: Linear sub-issues have no type"),
                  ({"closed_status": "Closed"}, "subtasks.closed_status: team ENG has no state named 'Closed'")):
    cfg_path.write_text(json.dumps(dict(f.cfg, tracker=dict(TRACKER, subtasks=bad))))
    r = f.job("check-tracker", ok=False)
    check(f"check-tracker catches a wrong {next(iter(bad))}", r.returncode != 0 and want in r.stderr, r.stderr)
cfg_path.write_text(good)

# --- NEEDS-INFO stays on the issue: there's no sub-task yet
ticket("ENG-1", "Add a dark mode toggle")
j1 = f.job("create", "ENG-1").stdout.strip(); d1 = f.dir(j1)
(d1 / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                              "## Summary\n- unclear\n\n## Questions\n1. Header or settings?\n")
f.job("advance", j1, "needs-info")
check("NEEDS-INFO: the question and the label go on the issue; no sub-task",
      "Header or settings?" in last("ENG-1") and "factory:needs-info" in I["ENG-1"]["labels"]
      and not subtasks_of("ENG-1"), (I["ENG-1"]["labels"], subtasks_of("ENG-1")))
comment("ENG-1", fl.CREATOR, "In the header.")
r = f.job("queue")
check("the reporter's answer on the issue resumes the job", f"resume\tENG-1\t{j1}\tneeds-info\tauthor replied" in r.stdout, r.stdout)
f.job("advance", j1, "intake")

# --- ACCEPT opens the sub-task; the issue is left alone from here on
(d1 / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                              "## Summary\n- ok\n\n## Scope\nBuild the toggle in the header.\n\n## Why\nFits.\n")
f.bin("route", j1)
parent_comments = len(I["ENG-1"]["comments"])
r = f.job("advance", j1, "spec")
subs = subtasks_of("ENG-1")
check("ACCEPT: one sub-issue, filed under the issue", len(subs) == 1 and "warning" not in r.stderr, (subs, r.stderr))
sub1 = subs[0]
s = f.state(j1)
check("the sub-issue: the issue's title, labeled factory, filed in Todo, moved to In Progress, by the operator",
      I[sub1]["title"] == "Add a dark mode toggle" and I[sub1]["labels"] == ["factory"] and I[sub1]["state"] == "In Progress"
      and [h["fromState"]["name"] for h in I[sub1]["history"]] == ["Todo"] and I[sub1]["creator"] == fl.ME, I[sub1])
desc1 = I[sub1]["description"]
check("the sub-issue's description says sub-issue, links the issue and holds intake's scope",
      "ENG-1" in desc1 and "on this sub-issue" in desc1 and "Build the toggle in the header." in desc1
      and "Fits." not in desc1, desc1)
check("ACCEPT comment on the sub-issue, not the issue",
      "Factory intake: ACCEPT" in last(sub1) and len(I["ENG-1"]["comments"]) == parent_comments, last(sub1))
check("the issue is untouched: still Todo, labels as before",
      I["ENG-1"]["state"] == "Todo" and I["ENG-1"]["labels"] == ["factory"], I["ENG-1"])
check("job.json: tracked on the sub-issue, PR title and Linear link use its identifier",
      s["ticket"] == sub1 and s["parent"] == "ENG-1" and s["issue"] == "ENG-1"
      and s["pr_title_prefix"] == f"{sub1}: " and f"[{sub1}]" in s["pr_link_line"], s)
check("the branch is named for the sub-issue, and the worktree is on it",
      s["branch"].startswith(f"dev_{sub1}_") and f.git("rev-parse", "--abbrev-ref", "HEAD", cwd=s["worktree"]).strip() == s["branch"],
      s["branch"])
check("header names the issue and the sub-issue", f"Issue: ENG-1. Tracked on: {sub1}." in f.job("header", j1).stdout)
r = f.job("queue")
check("queue: the job resumes under its issue; its sub-issue isn't new work",
      f"resume\tENG-1\t{j1}\tspec" in r.stdout and sub1 not in r.stdout, r.stdout)
r = f.job("create", sub1, ok=False)
check("create refuses the factory's own sub-issue, saying sub-issue", r.returncode != 0
      and f"the sub-issue job {j1} is tracked on" in r.stderr, r.stderr)

# --- build to handoff: the handoff is on the sub-task
(d1 / "spec.md").write_text("# Dark mode toggle\n")
f.job("advance", j1, "build")
f.commit_and_push(j1, "toggle.txt", "on\n")
(d1 / "build.md").write_text("STATUS: READY\n\n## Summary\n- adds the toggle\n")
f.job("advance", j1, "gate")
assert "GATE: PASS" in f.bin("gate", j1, ok=False).stdout
f.job("advance", j1, "review"); f.pass_reviews(j1); f.job("sync", j1); f.job("advance", j1, "approve")
(d1 / "decision.md").write_text("APPROVE\n\n## Summary\n- meets the spec\n\n## Why\nGood.\n")
r = f.job("merge", j1)
c = last(sub1)
check("handoff: on the sub-issue, with its identifier in the suggested PR title and the In Review note",
      f.state(j1)["stage"] == "handoff" and "ready for a pull request" in c
      and f"Suggested title: {sub1}: Dark mode toggle" in c and "moves this sub-issue to In Review" in c, r.stderr + c)
check("handoff: the label goes on the sub-issue; the issue still untouched",
      "factory:ready-for-pr" in I[sub1]["labels"] and I["ENG-1"]["labels"] == ["factory"]
      and len(I["ENG-1"]["comments"]) == parent_comments and I["ENG-1"]["state"] == "Todo",
      (I[sub1]["labels"], I["ENG-1"]))
f.team_merge(f.state(j1)["branch"], "no-ff")
r = f.job("queue")
check("merge: the job is merged, the sub-issue moves to In Review with a comment, its label comes off",
      f.state(j1)["stage"] == "merged" and I[sub1]["state"] == "In Review" and "Factory: merged" in last(sub1)
      and "Moved to In Review" in last(sub1) and "factory:ready-for-pr" not in I[sub1]["labels"], (r.stdout, r.stderr, I[sub1]))
check("merge: the issue is still left alone", I["ENG-1"]["state"] == "Todo"
      and len(I["ENG-1"]["comments"]) == parent_comments, I["ENG-1"])
check("queue: the issue's job is merged; the sub-issue isn't listed", f"skip\tENG-1\t{j1}\tmerged" in r.stdout
      and sub1 not in r.stdout, r.stdout)

# --- needs-human, feedback from the sub-task, then rejection closes the sub-task
ticket("ENG-2", "Blocked work")
j2 = f.job("create", "ENG-2").stdout.strip(); d2 = f.dir(j2)
(d2 / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
f.bin("route", j2); f.job("advance", j2, "spec")
sub2 = f.state(j2)["ticket"]
(d2 / "spec.md").write_text("# Blocked work\n"); f.job("advance", j2, "build")
(d2 / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nWhich API version?\n")
f.job("advance", j2, "needs-human")
check("needs-human: the question and the label go on the sub-issue",
      "Which API version?" in last(sub2) and "factory:needs-human" in I[sub2]["labels"]
      and "factory:needs-human" not in I["ENG-2"]["labels"] and len(I["ENG-2"]["comments"]) == 0, I[sub2]["labels"])
comment(sub2, fl.CREATOR, "Use v2.")
comment(sub2, fl.STRANGER, "Use v9!")
r = f.job("feedback", j2, "--from-issue")
fb = (d2 / "feedback-1.md").read_text()
check("feedback --from-issue reads the sub-issue, trusting the issue's creator there",
      f"Comments on {sub2}" in fb and "Use v2." in fb and "Use v9!" not in fb and "Random Person" in r.stderr, fb + r.stderr)
check("feedback: the needs-human label comes off the sub-issue", "factory:needs-human" not in I[sub2]["labels"], I[sub2]["labels"])
(d2 / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nStill stuck.\n")
f.job("advance", j2, "needs-human")
r = f.job("reject", j2, stdin="Doing it by hand.\n")
check("reject: the sub-issue moves to Canceled, with the reason, and loses the waiting label",
      I[sub2]["state"] == "Canceled" and "Doing it by hand." in last(sub2)
      and "factory:needs-human" not in I[sub2]["labels"] and "warning" not in r.stderr, (I[sub2], r.stderr))
check("reject: the issue loses only its queue label and keeps its status",
      I["ENG-2"]["labels"] == [] and I["ENG-2"]["state"] == "Todo" and len(I["ENG-2"]["comments"]) == 0, I["ENG-2"])

# --- intake REJECT: on the issue, which loses its label; no sub-task
ticket("ENG-3", "A crypto miner")
j3 = f.job("create", "ENG-3").stdout.strip()
(f.dir(j3) / "intake.md").write_text("DECISION: REJECT\nRISK: high\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
f.job("advance", j3, "rejected")
check("intake REJECT: comment on the issue, label off, no sub-issue",
      "Factory intake: REJECT" in last("ENG-3") and "factory" not in I["ENG-3"]["labels"] and not subtasks_of("ENG-3"),
      I["ENG-3"])

# --- a files job: attachments on the sub-task, QA Ready at handoff, delivered once it's closed
ticket("ENG-4", "Backfill regions")
SQL = {"01-backfill.sql": "UPDATE notary SET region = 'west';\n"}
j4 = f.to_files_approved("ENG-4", "Backfill regions", SQL)
sub4 = f.state(j4)["ticket"]
r = f.job("merge", j4)
check("files handoff: attached to the sub-issue, which moves to In Review and gets the label",
      f.state(j4)["stage"] == "handoff" and attached(sub4) == list(SQL)
      and I[sub4]["state"] == "In Review" and "factory:ready-to-run" in I[sub4]["labels"]
      and "warning" not in r.stderr, (I[sub4], r.stderr))
check("files handoff: nothing on the issue", not attached("ENG-4") and not I["ENG-4"]["comments"]
      and I["ENG-4"]["state"] == "Todo", I["ENG-4"])
r = f.job("queue")
check("queue: waits for the files on the sub-issue", f"wait\tENG-4\t{j4}\thandoff\treview and run the files on {sub4}" in r.stdout, r.stdout)
fl.move(sub4, "Done", fl.TEAMMATE)
r = f.job("queue")
check("queue: the sub-issue is done, so the job is delivered and the label comes off",
      f.state(j4)["stage"] == "delivered" and "factory:ready-to-run" not in I[sub4]["labels"], (r.stdout, r.stderr))

def sub_task_words():
    return [(k, c["body"]) for k, v in I.items() for c in v["comments"] if "sub-task" in c["body"].lower()] + \
           [(k, v["description"]) for k, v in I.items() if "sub-task" in v["description"].lower()]


said = sub_task_words()
check("one repo: the factory's words on Linear say sub-issue, never sub-task", not said, said[:2])

# ================= workspace: other repos' parts are sibling sub-issues ==================
print("--- workspace")
for name in ("factory:repo-a", "factory:repo-b", "factory:repo-c"):
    fl.STATE["labels"][f"lbl-{name}"] = name
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]


def git(*a, cwd):
    r = subprocess.run(GIT + list(a), cwd=cwd, capture_output=True, text=True)
    if r.returncode != 0:
        raise SystemExit(f"git {' '.join(a)} in {cwd}: {r.stderr}")
    return r.stdout


work = workdir("linear-subtasks-ws")
wsroot = work / "clones"
wsroot.mkdir()
for d in ("factory", ".claude"):
    shutil.copytree(REPO / d, wsroot / d, ignore=shutil.ignore_patterns("__pycache__", "jobs"))
for name in ("repo-a", "repo-b", "repo-c"):
    origin = work / "hosted" / f"{name}.git"
    git("init", "-q", "--bare", str(origin), cwd=work)
    r = wsroot / name; r.mkdir()
    git("init", "-q", cwd=r); (r / "README.md").write_text(name)
    git("add", "-A", cwd=r); git("commit", "-qm", "init", cwd=r)
    git("remote", "add", "origin", str(origin), cwd=r); git("push", "-q", "origin", "main", cwd=r)
cfg = json.loads((wsroot / "factory/config.json").read_text())
cfg["tracker"] = dict(TRACKER)
cfg["codehost"] = {"type": "git"}
cfg["repos"] = {n: {"description": f"the {n} service"} for n in ("repo-a", "repo-b", "repo-c")}
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))
env = dict(BASE_ENV, CLAUDE_CONFIG_DIR=str(work / "cfg"), **LINEAR_ENV)


def job(*a, stdin=None, ok=True):
    r = subprocess.run([str(wsroot / "factory/bin/job"), *a], input=stdin, capture_output=True, text=True, env=env)
    if ok and r.returncode != 0:
        raise SystemExit(f"FAILED job {' '.join(a)}:\n{r.stdout}{r.stderr}")
    return r


def wjd(jid): return wsroot / "factory/jobs" / jid
def wst(jid): return json.loads((wjd(jid) / "job.json").read_text())
def route(jid): subprocess.run([str(wsroot / "factory/bin/route"), jid], env=env, check=True, capture_output=True)


I.clear()  # a new factory: the one-repo part's issues aren't its queue
ticket("ENG-20", "Export orders as CSV")
j20 = job("create", "ENG-20").stdout.strip()
(wjd(j20) / "intake.md").write_text(
    "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: yes\nREPO: repo-a\n\n## Summary\n- ok\n\n"
    "## Scope\nThe API part.\n\n## Other repos\n### repo-b: Add a CSV button\nA button that downloads the export.\n\n"
    "### repo-c: Archive old exports\nWAITS: merge\nMove exports older than a year.\n")
route(j20)
links_before = list(fl.STATE["relations"])
r = job("advance", j20, "spec")
s20 = wst(j20)
sub_a = s20["ticket"]
parts = {x["repo"]: x["issue"] for x in s20["split_issues"]}
check("split: the job's own sub-issue and one per other repo, all under the issue",
      sorted(subtasks_of("ENG-20")) == sorted([sub_a, parts["repo-b"], parts["repo-c"]]) and "warning" not in r.stderr,
      (subtasks_of("ENG-20"), r.stderr))
check("split: the job's sub-issue is named for its repo and labeled for it",
      I[sub_a]["title"] == "Export orders as CSV (repo-a)" and sorted(I[sub_a]["labels"]) == ["factory", "factory:repo-a"]
      and I[sub_a]["state"] == "In Progress", I[sub_a])
check("split: an independent part is a queued sub-issue in Todo; a waiting one isn't queued",
      I[parts["repo-b"]]["title"] == "Add a CSV button" and sorted(I[parts["repo-b"]]["labels"]) == ["factory", "factory:repo-b"]
      and I[parts["repo-b"]]["state"] == "Todo" and I[parts["repo-c"]]["labels"] == ["factory:repo-c"], I)
check("split: the parts name the job's sub-issue; no relations, no moves",
      f"Split from {sub_a}" in I[parts["repo-b"]]["description"]
      and f"It waits for {sub_a} to merge" in I[parts["repo-c"]]["description"]
      and fl.STATE["relations"] == links_before and not I[parts["repo-b"]]["history"], I[parts["repo-b"]]["description"])
check("split: the list of parts is on the job's sub-issue, saying sub-issues, not on the issue",
      "split into other repos" in last(sub_a) and "sub-issues:" in last(sub_a) and f"`repo-b`: {parts['repo-b']}" in last(sub_a)
      and not I["ENG-20"]["comments"], last(sub_a))
r = job("queue")
check("queue: the queued part is new work; the job's own sub-issue and the waiting part aren't listed",
      f"new\t{parts['repo-b']}" in r.stdout and sub_a not in r.stdout and parts["repo-c"] not in r.stdout, r.stdout)
jb = job("create", parts["repo-b"]).stdout.strip()
check("the part's job knows where it was split from", f"for the part of {sub_a} that belongs in its repo"
      in (wjd(jb) / "issue.md").read_text(), (wjd(jb) / "issue.md").read_text())
(wjd(jb) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nThe button.\n")
route(jb)
count = len(I)
r = job("advance", jb, "spec")
sb = wst(jb)
check("a part that's a sub-issue already is tracked on itself: no new sub-issue, moved Todo → In Progress",
      len(I) == count and sb["ticket"] == parts["repo-b"] and sb["parent"] == "ENG-20" and sb["repo"] == "repo-b"
      and I[parts["repo-b"]]["state"] == "In Progress" and "Factory intake: ACCEPT" in last(parts["repo-b"])
      and "warning" not in r.stderr, (sb, r.stderr))
r = job("queue")
check("queue: both jobs resume, under the issue and the part", f"resume\tENG-20\t{j20}" in r.stdout
      and f"resume\t{parts['repo-b']}\t{jb}" in r.stdout, r.stdout)

# --- a job from before tracker.subtasks was turned on: its held-back issue still moves to the ready state
def set_subtasks(on):
    cfg["tracker"] = dict(TRACKER)
    if not on:
        del cfg["tracker"]["subtasks"]
    (wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2))


set_subtasks(False)
ticket("ENG-30", "Rename the export")
j30 = job("create", "ENG-30").stdout.strip()
(wjd(j30) / "intake.md").write_text(
    "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: yes\nREPO: repo-a\n\n## Summary\n- ok\n\n"
    "## Scope\nThe API part.\n\n## Other repos\n### repo-c: Follow the rename\nWAITS: merge\nUse the new name.\n")
route(j30)
job("advance", j30, "spec")
old_split = wst(j30)["split_issues"][0]["issue"]
check("before the switch: the held-back part is an issue of its own, in Backlog, not queued",
      not I[old_split]["parent"] and I[old_split]["state"] == "Backlog" and I[old_split]["labels"] == ["factory:repo-c"],
      I[old_split])
set_subtasks(True)
r = job("merged", j30)
check("after the switch, the old job merges: its held-back issue is queued and moved to Todo",
      I[old_split]["state"] == "Todo" and "factory" in I[old_split]["labels"] and "warning" not in r.stderr,
      (I[old_split], r.stderr))
r = job("queue")
check("queue: the old job's held-back issue is new work", f"new\t{old_split}" in r.stdout, r.stdout)

said = sub_task_words()
check("workspace: the factory's words on Linear say sub-issue, never sub-task", not said, said[:2])

srv.shutdown()
check.finish()

