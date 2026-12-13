"""Reopened tickets, end to end. A ticket whose job finished (merged or delivered)
and that QA reopens gets a new job linked to the old one; a ticket that was
built outside the factory and reopened gets a job told so. Jira in git mode
with a fake Jira and a teammate's clone that merges, Linear the same way with a
fake Linear (where a reopen is a move into `reopened_status`, and without one
nothing reads as reopened), and GitHub Issues with a fake `gh`."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, LIB, Checks, minimal_path, workdir
import fake_jira as fj
import fake_linear as fl
from pipeline import Factory
sys.path.insert(0, str(LIB))
import tracker
from tracker import adf_to_text as adf_text

check = Checks()
adf = lambda t: {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": t}]}]}

# ---- timestamps and reopened_after, directly
ts = tracker.parse_time
check("parse_time reads Jira's colonless offset and job.json's Z",
      ts("2026-11-30T13:22:40.984-0800") == ts("2026-11-30T21:22:40.984Z") and ts("nonsense") is None and ts(None) is None)
job = {"started": "2026-11-30T21:00:00Z"}
check("reopened_after: a reopen after the job started is news",
      tracker.reopened_after(job, {"at": "2026-11-30T13:22:40.984-0800"}) is not None)
check("reopened_after: one before it started isn't",
      tracker.reopened_after(job, {"at": "2026-11-30T12:59:59.000-0800"}) is None)
check("reopened_after: the reopen a job was started for isn't, even in the same second",
      tracker.reopened_after(dict(job, reopened={"at": "2026-11-30T21:00:00.400+0000"}),
                             {"at": "2026-11-30T21:00:00.400+0000"}) is None)
check("reopened_after: nor is the factory's own move back into Reopened when it rejected the job",
      tracker.reopened_after(dict(job, put_back={"at": "2026-11-30T22:00:00.000+0000"}),
                             {"at": "2026-11-30T22:00:00.000+0000"}) is None)
check("reopened_after: no reopen, or no time, is nothing",
      tracker.reopened_after(job, None) is None and tracker.reopened_after(job, {"at": None}) is None)

# ================= Jira, git mode ==================
print("--- Jira + git mode")
srv = fj.serve()
I = fj.STATE["issues"]
I.clear()
fj.STATE["next"] = 100
def jira_git(cfg):
    cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                      "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready",
                      "ready_path": ["Grooming Ready"], "reopened_status": "Reopened",
                      "trusted_commenters": ["Dee Bea"]}
    cfg["codehost"] = {"type": "git"}
    cfg["branch_format"] = "feature/{issue}"  # no {id}: a reopen must still get its own branch
f = Factory("reopen-jira", jira_git, {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token",
                                      "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PATH": minimal_path()})
QA, STRANGER = fj.TEAMMATE, fj.STRANGER
def comment(key, who, text):
    I[key]["comments"].append({"id": str(len(I[key]["comments"]) + 1), "author": who, "created": fj.stamp(), "body": adf(text)})
def ticket(key, title, status="Sprint Ready"):
    I[key] = {"summary": title, "labels": ["factory"], "status": status, "description": adf(f"{title}, please."), "comments": []}
ACCEPT = "DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nX.\n"
REJECT = "DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n\n## Why\nNot now.\n"
def to_needs_human(jid):
    """intake ACCEPT → spec → build, then the builder blocks: a started job waiting on a person."""
    (f.dir(jid) / "intake.md").write_text(ACCEPT)
    f.bin("route", jid)
    f.job("advance", jid, "spec")
    (f.dir(jid) / "spec.md").write_text("# X\n")
    f.job("advance", jid, "build")
    (f.dir(jid) / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nNeeds a call.\n")
    f.job("advance", jid, "needs-human")

r = f.job("check-tracker")
check("check-tracker: reopened_status exists, and the queue takes Reopened tickets",
      "reopened_status: 'Reopened' exists" in r.stdout and 'status in ("Sprint Ready", "In Progress", "Reopened")' in r.stdout,
      r.stdout + r.stderr)

# A ticket the team built by hand, Done, then reopened by QA with a comment saying why (CASS-1385's story).
# No job of the factory's worked on it, so it isn't the factory's to take over: create files a linked ticket.
ticket("PROJ-40", "Apply partial payments once", status="Done")
I["PROJ-40"]["description"] = {"type": "doc", "version": 1, "content": [  # a heading, as real tickets have
    {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "Problem"}]},
    {"type": "paragraph", "content": [{"type": "text", "text": "Partial payments are applied twice."}]}]}
comment("PROJ-40", QA, "AC8 not working: the item goes to Pending instead of Released when Profiles fails.")
comment("PROJ-40", STRANGER, "+1, seeing this too")
r = f.job("queue")
check("a Done ticket isn't in the queue", "PROJ-40" not in r.stdout, r.stdout)
fj.move("PROJ-40", "Reopened", who=fj.REPORTER)
r = f.job("queue")
check("reopened, no job ever worked on it: the queue says create files a linked ticket",
      "new\tPROJ-40\t-\t-\treopened, but the factory never worked on it: create files a linked ticket to work from: "
      "Apply partial payments once" in r.stdout, r.stdout)
r = f.job("create", "PROJ-40")
j40 = r.stdout.strip()
s, N = f.state(j40), I.get("PROJ-100", {})
check("create: the job is on a new ticket, PROJ-100, filed for the original's reopen",
      s["issue"] == "PROJ-100" and s["refiled_from"]["ref"] == "PROJ-40" and s["refiled_from"]["reopened"]["from"] == "Done"
      and "reopened" not in s and "reopen_of" not in s and s["branch"] == "feature/PROJ-100", s)
check("the new ticket: titled for the reopen, labeled factory, walked to Sprint Ready, linked to the original",
      N.get("summary") == "PROJ-40 reopened: Apply partial payments once" and N.get("labels") == ["factory"]
      and N.get("status") == "Sprint Ready" and ("Relates", "PROJ-100", "PROJ-40") in fj.STATE.get("links", []),
      (N.get("summary"), N.get("labels"), N.get("status"), fj.STATE.get("links")))
body = adf_text(N.get("description"))
check("its description: why it exists, QA's comment, not the stranger's (named), and the original, heading and all",
      "never worked on it, so that ticket stays with its owner" in body and "AC8 not working" in body
      and "+1, seeing this too" not in body and "left out: Random Person (1)" in body and "Problem" in body
      and "Partial payments are applied twice." in body, body)
c = adf_text(I["PROJ-40"]["comments"][-1]["body"])
check("the original: label off, a comment naming the new ticket, left in Reopened with its owner",
      "factory" not in I["PROJ-40"]["labels"] and c.startswith("### Factory: reopen filed as PROJ-100")
      and I["PROJ-40"]["status"] == "Reopened", (I["PROJ-40"]["labels"], c, I["PROJ-40"]["status"]))
md = (f.dir(j40) / "issue.md").read_text()
check("issue.md: a factory note says what the ticket is for; the body carries QA's comment",
      "The factory filed this ticket for PROJ-40, which was reopened on " in md and "by Jane Reporter (it was Done)" in md
      and "don't build it again" in md and "AC8 not working" in md, md)
check("create says what it did, and warns about the left-out commenter",
      "filed PROJ-100, linked to it, for the reopen" in r.stderr and "Random Person" in r.stderr, r.stderr)
r = f.job("queue")
check("queue: the original is gone; the new ticket's job resumes",
      "PROJ-40" not in r.stdout and f"resume\tPROJ-100\t{j40}\tintake" in r.stdout, r.stdout)
r = f.job("create", "PROJ-40", ok=False)
check("create on the original again: not labeled any more", r.returncode != 0 and "isn't labeled factory" in r.stderr, r.stderr)
to_needs_human(j40)
r = f.job("reject", j40, stdin="The team will take this one.\n")
check("rejecting the refiled job puts the new ticket back in Sprint Ready; the original stays as it was",
      I["PROJ-100"]["status"] == "Sprint Ready" and I["PROJ-40"]["status"] == "Reopened" and "warning" not in r.stderr,
      (I["PROJ-100"]["status"], I["PROJ-40"]["status"], r.stderr))

# A refile that fails part way (the original's label won't come off) is finished by the next create,
# which reuses the ticket it already filed instead of filing a second.
ticket("PROJ-46", "Half-filed reopen", status="Done")
comment("PROJ-46", QA, "Still broken on refunds.")
fj.move("PROJ-46", "Reopened", who=QA)
fj.STATE["faults"] = [{"method": "PUT", "path": "/rest/api/3/issue/PROJ-46", "skip": 0}]
r = f.job("create", "PROJ-46")
j46 = r.stdout.strip()
new46 = f.state(j46)["issue"]
check("the label won't come off: a warning, and the job still starts on the new ticket",
      "PROJ-46 still has the `factory` label" in r.stderr and "factory" in I["PROJ-46"]["labels"] and new46 == "PROJ-101",
      (r.stderr, new46, I["PROJ-46"]["labels"]))
filed = fj.STATE["next"]
r = f.job("queue")
check("the queue offers the original again", "new\tPROJ-46" in r.stdout, r.stdout)
r = f.job("create", "PROJ-46", ok=False)
check("create again reuses the filed ticket: none filed, the label comes off, and it names the job that exists",
      r.returncode != 0 and fj.STATE["next"] == filed and "factory" not in I["PROJ-46"]["labels"]
      and f"already filed as {new46}, which has job {j46}" in r.stderr, (r.stderr, fj.STATE["next"], I["PROJ-46"]["labels"]))
(f.dir(j46) / "intake.md").write_text(REJECT)
f.job("advance", j46, "rejected")

# A ticket the factory built and merged, then QA reopens it.
ticket("PROJ-41", "Add a greeting")
j41 = f.to_handoff_ready("PROJ-41", "Add a greeting", "greeting.txt")
f.job("merge", j41)
f.team_merge(f.state(j41)["branch"], "no-ff")
f.job("queue")
s41 = f.state(j41)
check("the first job merged, ticket to QA Ready", s41["stage"] == "merged" and I["PROJ-41"]["status"] == "QA Ready",
      (s41["stage"], I["PROJ-41"]["status"]))
r = f.job("create", "PROJ-41", ok=False)
check("create refuses a second job while the ticket isn't reopened",
      r.returncode != 0 and f"already has job {j41} (merged)" in r.stderr and "moved to Reopened" in r.stderr, r.stderr)
comment("PROJ-41", QA, "The greeting is missing its exclamation mark.")
fj.move("PROJ-41", "Reopened", who=QA)
r = f.job("queue")
check("queue: the reopened ticket is new again, naming the finished job",
      f"new\tPROJ-41\t-\t-\treopened after {j41} was merged: Add a greeting" in r.stdout, r.stdout)
j41b = f.to_handoff_ready("PROJ-41", "Add the exclamation mark", "greeting2.txt")
s = f.state(j41b)
md = (f.dir(j41b) / "issue.md").read_text()
check("the reopen is a new job, linked to the old one, with its own branch",
      j41b != j41 and s["reopen_of"] == j41 and s["reopened"]["by"] == "Dee Bea" and s["reopened"]["from"] == "QA Ready"
      and s["branch"] == "feature/PROJ-41-reopen-1", s)
check("issue.md: names the earlier job, how it shipped, and where its files are",
      f"after the factory's job {j41} had finished it: merged, through branch `feature/PROJ-41`" in md
      and f"{f.dir(j41).as_posix()}/" in md and "exclamation mark" in md, md)
check("the old job stays merged, untouched", f.state(j41)["stage"] == "merged" and f.state(j41)["ended"] == s41["ended"])
check("the new branch starts from main, with the first job's change in it",
      (Path(s["worktree"]) / "greeting.txt").exists())
r = f.job("header", "PROJ-41")
check("an issue key means its latest job", f"Job: {j41b}." in r.stdout, r.stdout)
r = f.job("summary")
check("summary lists both jobs for the issue", j41 in r.stdout and j41b in r.stdout, r.stdout)
f.job("merge", j41b)
f.team_merge(s["branch"], "no-ff")
f.job("queue")
check("the reopen job merges like any other: QA Ready again", f.state(j41b)["stage"] == "merged"
      and I["PROJ-41"]["status"] == "QA Ready", (f.state(j41b)["stage"], I["PROJ-41"]["status"]))
r = f.job("queue")
check("and isn't picked up again: no new job for an old reopen", "PROJ-41" not in r.stdout, r.stdout)
fj.move("PROJ-41", "Reopened", who=QA)
r = f.job("queue")
check("a second reopen starts a third job", f"new\tPROJ-41\t-\t-\treopened after {j41b} was merged" in r.stdout, r.stdout)
r = f.job("create", "PROJ-41")
check("third job: linked to the second, branch numbered", f.state(r.stdout.strip())["reopen_of"] == j41b
      and f.state(r.stdout.strip())["branch"] == "feature/PROJ-41-reopen-2", f.state(r.stdout.strip()))

# Handed off, squash-merged by the team (git can't see it), moved to QA by hand, reopened.
ticket("PROJ-42", "Squash and reopen")
j42 = f.to_handoff_ready("PROJ-42", "Squash and reopen", "squash.txt", second="squash2.txt")  # two commits squashed into one: git can't trace it
f.job("merge", j42)
f.team_merge(f.state(j42)["branch"], "squash")
fj.move("PROJ-42", "QA Ready")
comment("PROJ-42", QA, "Fails on an empty name.")
fj.move("PROJ-42", "Reopened", who=QA)
r = f.job("queue")
check("reopened while handed off: a wait row that says what to do",
      f"wait\tPROJ-42\t{j42}\thandoff\treopened while handed off: if its PR merged, `job merged {j42}`" in r.stdout, r.stdout)
f.job("merged", j42)
c = adf_text(I["PROJ-42"]["comments"][-1]["body"])
check("marking it merged leaves the ticket in Reopened, and says why",
      f.state(j42)["stage"] == "merged" and I["PROJ-42"]["status"] == "Reopened"
      and "stays in Reopened" in c and "as a new job" in c, (I["PROJ-42"]["status"], c))
r = f.job("queue")
check("then the reopen is new work", f"new\tPROJ-42\t-\t-\treopened after {j42} was merged" in r.stdout, r.stdout)

# The same race, but the factory notices the merge itself (a no-ff merge) on the queue run.
ticket("PROJ-43", "Merge and reopen")
j43 = f.to_handoff_ready("PROJ-43", "Merge and reopen", "merge.txt")
f.job("merge", j43)
f.team_merge(f.state(j43)["branch"], "no-ff")
fj.move("PROJ-43", "QA Ready")
fj.move("PROJ-43", "Reopened", who=QA)
r = f.job("queue")
check("merge noticed after QA reopened: job merged, ticket stays Reopened, reopen is new work",
      f.state(j43)["stage"] == "merged" and I["PROJ-43"]["status"] == "Reopened"
      and f"new\tPROJ-43\t-\t-\treopened after {j43} was merged" in r.stdout, (I["PROJ-43"]["status"], r.stdout))

# Rejecting a reopen job sends the ticket back where it came from: Reopened, or Sprint Ready when the
# workflow has no move back.
j43b = f.job("create", "PROJ-43").stdout.strip()
to_needs_human(j43b)
fj.TRANSITIONS["In Progress"].append("Reopened")
r = f.job("reject", j43b, stdin="The team will take this one.\n")
fj.TRANSITIONS["In Progress"].remove("Reopened")
check("rejecting a started reopen job puts the ticket back in Reopened, not Sprint Ready",
      I["PROJ-43"]["status"] == "Reopened" and "warning" not in r.stderr, (I["PROJ-43"]["status"], r.stderr))
j42b = f.job("create", "PROJ-42").stdout.strip()
to_needs_human(j42b)
r = f.job("reject", j42b, stdin="Not now.\n")
check("no move from In Progress back to Reopened: it goes to Sprint Ready instead, without a warning",
      I["PROJ-42"]["status"] == "Sprint Ready" and "warning" not in r.stderr, (I["PROJ-42"]["status"], r.stderr))

# After a rejected job. Labeling PROJ-43 again doesn't restart the reopen its rejected job already had,
# nor does the factory's own move back to Reopened count as a new one...
I["PROJ-43"]["labels"].append("factory")
r = f.job("queue")
check("rejected, relabeled, not reopened again: skipped, and the note says how to retry",
      f"skip\tPROJ-43\t{j43b}\trejected\trejected; to retry, reopen the ticket or delete factory/jobs/{j43b}" in r.stdout,
      r.stdout)
r = f.job("create", "PROJ-43", ok=False)
check("...and create refuses it", r.returncode != 0 and "only once the ticket is reopened" in r.stderr, r.stderr)
# ...but QA retesting and reopening it again does.
fj.move("PROJ-43", "QA Ready")
comment("PROJ-43", QA, "Retested: the merge still fails on an empty branch.")
fj.move("PROJ-43", "Reopened", who=QA)
r = f.job("queue")
check("reopened after the rejection: new again, naming the rejected job",
      f"new\tPROJ-43\t-\t-\treopened after {j43b} was rejected: Merge and reopen" in r.stdout, r.stdout)
j43c = f.job("create", "PROJ-43").stdout.strip()
s, md = f.state(j43c), (f.dir(j43c) / "issue.md").read_text()
check("the new job links the rejected one and records the new reopen",
      s["reopen_of"] == j43b and s["reopened"]["by"] == "Dee Bea" and s["reopened"]["from"] == "QA Ready", s)
check("issue.md: rejected, nothing merged, where its findings are, and the work before it",
      f"after the factory's job {j43b} on it was rejected; nothing from that job was merged" in md
      and "rejection.md says why it was rejected, and intake.md, spec.md, build.md what it found" in md
      and f"Job {j43b} was itself for a reopen" in md and f"by job {j43}" in md and "still fails" in md, md)
# A ticket that was never built: rejected at intake, later closed and reopened, and labeled again.
ticket("PROJ-45", "Not this quarter")
j45 = f.job("create", "PROJ-45").stdout.strip()
(f.dir(j45) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- later\n\n## Why\nNot now.\n")
f.job("advance", j45, "rejected")
check("intake REJECT pulls the label", "factory" not in I["PROJ-45"]["labels"], I["PROJ-45"]["labels"])
fj.move("PROJ-45", "Done")
fj.move("PROJ-45", "Reopened", who=fj.REPORTER)
I["PROJ-45"]["labels"].append("factory")
j45b = f.job("create", "PROJ-45").stdout.strip()
md = (f.dir(j45b) / "issue.md").read_text()
check("never built, rejected at intake, reopened: a new job told intake.md says why, not that work exists",
      f.state(j45b)["reopen_of"] == j45 and "intake.md says why it was rejected." in md
      and "Scope this job with that rejection in mind" in md and "itself for a reopen" not in md, md)
srv.shutdown()

# ================= Linear, git mode ==================
print("--- Linear + git mode")
lsrv = fl.serve()
L = fl.STATE["issues"]
LTRACKER = {"type": "linear", "team": "ENG", "api_url": f"http://127.0.0.1:{lsrv.server_port}/graphql",
            "ready_status": "Todo", "start_status": "In Progress", "merged_status": "In Review",
            "reopened_status": "Reopened", "trusted_commenters": ["Dee Bea"]}
def linear_git(cfg):
    cfg["tracker"] = dict(LTRACKER)
    cfg["codehost"] = {"type": "git"}
    cfg["branch_format"] = "feature/{issue}"
lf = Factory("reopen-linear", linear_git, {"LINEAR_API_KEY": fl.KEY, "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1",
                                           "PATH": minimal_path()})
r = lf.job("check-tracker")
check("linear check-tracker: reopened_status exists, and the queue takes Reopened issues",
      "reopened_status: 'Reopened' exists in ENG" in r.stdout and '"in": ["Todo", "In Progress", "Reopened"]' in r.stdout,
      r.stdout + r.stderr)

# Built by hand, Done, reopened by QA: not the factory's to take over, so create files a related issue.
fl.add_issue("ENG-40", "Apply partial payments once", status="Done", description="## Problem\nPartial payments are applied twice.")
fl.comment("ENG-40", fl.TEAMMATE, "AC8 not working: the item goes to Pending.")
fl.comment("ENG-40", fl.STRANGER, "+1, seeing this too")
check("linear: a Done issue isn't in the queue", "ENG-40" not in lf.job("queue").stdout)
fl.move("ENG-40", "Reopened", who=fl.TEAMMATE)
r = lf.job("queue")
check("linear: reopened, no job ever worked on it: the queue says create files a linked ticket",
      "new\tENG-40\t-\t-\treopened, but the factory never worked on it" in r.stdout, r.stdout)
r = lf.job("create", "ENG-40")
j40 = r.stdout.strip()
s = lf.state(j40)
new = s["issue"]
check("linear create: the job is on a new issue, filed for the original's reopen (when, by whom, from what)",
      new != "ENG-40" and s["refiled_from"]["ref"] == "ENG-40" and s["refiled_from"]["reopened"]["from"] == "Done"
      and s["refiled_from"]["reopened"]["by"] == "Dee Bea" and s["branch"] == f"feature/{new}", s)
check("linear: the new issue is labeled factory, moved to Todo, and related to the original",
      L[new]["title"] == "ENG-40 reopened: Apply partial payments once" and L[new]["labels"] == ["factory"]
      and L[new]["state"] == "Todo" and (new, "ENG-40", "related") in fl.STATE["relations"], (L[new], fl.STATE["relations"]))
check("linear: its description carries QA's comment and the original, not the stranger's",
      "AC8 not working" in L[new]["description"] and "Partial payments are applied twice." in L[new]["description"]
      and "+1, seeing this too" not in L[new]["description"], L[new]["description"])
check("linear: the original loses its label, gets a comment naming the new issue, and stays Reopened",
      "factory" not in L["ENG-40"]["labels"] and L["ENG-40"]["comments"][-1]["body"].startswith(f"### Factory: reopen filed as {new}")
      and L["ENG-40"]["state"] == "Reopened", L["ENG-40"])

# Built and merged by the factory, then reopened by QA: a new job, linked to the first.
fl.add_issue("ENG-41", "Add a greeting", description="x")
j41 = lf.to_handoff_ready("ENG-41", "Add a greeting", "greeting.txt")
lf.job("merge", j41)
lf.team_merge(lf.state(j41)["branch"], "no-ff")
lf.job("queue")
check("linear: the first job merged, the issue In Review", lf.state(j41)["stage"] == "merged" and L["ENG-41"]["state"] == "In Review",
      (lf.state(j41)["stage"], L["ENG-41"]["state"]))
r = lf.job("create", "ENG-41", ok=False)
check("linear: create refuses a second job while the issue isn't reopened, naming the status",
      r.returncode != 0 and f"already has job {j41} (merged)" in r.stderr and "moved to Reopened" in r.stderr, r.stderr)
fl.comment("ENG-41", fl.TEAMMATE, "The greeting is missing its exclamation mark.")
fl.move("ENG-41", "Reopened", who=fl.TEAMMATE)
r = lf.job("queue")
check("linear: the reopened issue is new again, naming the finished job",
      f"new\tENG-41\t-\t-\treopened after {j41} was merged: Add a greeting" in r.stdout, r.stdout)
j41b = lf.to_handoff_ready("ENG-41", "Add the exclamation mark", "greeting2.txt")
s = lf.state(j41b)
check("linear: the reopen is a new job, linked to the old one, with its own branch and the reopen recorded",
      s["reopen_of"] == j41 and s["reopened"]["by"] == "Dee Bea" and s["reopened"]["from"] == "In Review"
      and s["branch"] == "feature/ENG-41-reopen-1"
      and "exclamation mark" in (lf.dir(j41b) / "issue.md").read_text(), s)
lf.job("merge", j41b)
lf.team_merge(s["branch"], "no-ff")
lf.job("queue")
check("linear: the reopen job merges like any other: In Review again",
      lf.state(j41b)["stage"] == "merged" and L["ENG-41"]["state"] == "In Review")
check("linear: and isn't picked up again", "ENG-41" not in lf.job("queue").stdout)
fl.move("ENG-41", "Reopened", who=fl.TEAMMATE)
check("linear: a second reopen starts a third job",
      f"new\tENG-41\t-\t-\treopened after {j41b} was merged" in lf.job("queue").stdout)

# Without reopened_status nothing reads as reopened: an issue moved back to Todo is plain work.
cfg = json.loads((lf.repo / "factory/config.json").read_text())
cfg["tracker"] = {k: v for k, v in LTRACKER.items() if k != "reopened_status"}
(lf.repo / "factory/config.json").write_text(json.dumps(cfg, indent=2))
r = lf.job("check-tracker")
check("linear without reopened_status: check-tracker says reopens aren't noticed",
      "reopened_status: not set, so a reopened issue isn't noticed" in r.stdout, r.stdout)
fl.add_issue("ENG-43", "Built by hand", status="Done", description="x")
fl.move("ENG-43", "Todo", who=fl.TEAMMATE)
count = len(L)
r = lf.job("queue")
check("linear without reopened_status: a Done issue moved back to Todo is plain new work, not a refile",
      "new\tENG-43\t-\t-\tBuilt by hand\n" in r.stdout and "never worked on it" not in r.stdout, r.stdout)
j43 = lf.job("create", "ENG-43").stdout.strip()
check("linear without reopened_status: create starts the job on the issue itself; nothing is filed",
      lf.state(j43)["issue"] == "ENG-43" and "refiled_from" not in lf.state(j43) and len(L) == count, lf.state(j43))
lsrv.shutdown()

# ================= GitHub Issues + PRs ==================
print("--- GitHub Issues + PRs")
def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}
ghdir = workdir("reopen-gh"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {n: {"title": t, "body": "b", "author": "alice", "labels": ["factory"],
    "state": "OPEN", "comments": []} for n, t in (("51", "Add subtract"), ("52", "Never closed"), ("53", "Built by hand"))}}))
glog.write_text("")
g = Factory("reopen-github", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                      "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})
def gh_issue(n, **kw):
    st = json.loads(gstate.read_text()); st["issues"][n].update(kw); gstate.write_text(json.dumps(st))
def gh_reopen(n, who="qa-person"):
    st = json.loads(gstate.read_text()); i = st["issues"][n]
    i.update(state="OPEN", stateReason="REOPENED")
    i.setdefault("events", []).append({"event": "reopened", "created_at": fj.stamp(), "actor": {"login": who}})
    gstate.write_text(json.dumps(st))

j51 = g.to_handoff_ready("51", "Add a subtract function", "subtract.txt")
g.job("merge", j51)
gh_issue("51", state="CLOSED", stateReason="COMPLETED")  # what `Closes #51` does when the PR merges
check("GitHub: merged, and the closed issue is out of the queue",
      g.state(j51)["stage"] == "merged" and "\t51\t" not in g.job("queue").stdout)
gh_reopen("51")
r = g.job("queue")
check("GitHub: a reopened issue whose job merged is new again", f"new\t51\t-\t-\treopened after {j51} was merged" in r.stdout, r.stdout)
r = g.job("create", "51")
j51b = r.stdout.strip()
s = g.state(j51b)
check("GitHub: new job linked to the merged one, its own branch",
      s["reopen_of"] == j51 and s["reopened"]["by"] == "qa-person" and s["branch"] == f"factory/{j51b}", s)
check("GitHub: issue.md says it was reopened after the earlier job",
      f"after the factory's job {j51} had finished it: merged, through PR #100" in (g.dir(j51b) / "issue.md").read_text())

# A merged job's issue that stayed open (its PR targeted a non-default branch, so `Closes` didn't fire) isn't a reopen.
j52 = g.to_handoff_ready("52", "Never closed", "never.txt")
g.job("merge", j52)
r = g.job("queue")
check("GitHub: merged but never closed or reopened: skipped, no new job",
      f"skip\t52\t{j52}\tmerged" in r.stdout and "new\t52" not in r.stdout, r.stdout)
r = g.job("create", "52", ok=False)
check("GitHub: create refuses it too", r.returncode != 0 and "only once the ticket is reopened" in r.stderr, r.stderr)

# Closed by a person's own PR, then reopened and labeled: no job worked on it, so a new issue carries the reopen.
gh_issue("53", state="CLOSED", stateReason="COMPLETED")
gh_reopen("53", who="bob")
r = g.job("queue")
check("GitHub: reopened, no job: the queue says create files a linked issue",
      "new\t53\t-\t-\treopened, but the factory never worked on it" in r.stdout, r.stdout)
r = g.job("create", "53")
s, st = g.state(r.stdout.strip()), json.loads(gstate.read_text())
new = str(s["issue"])
check("GitHub: a new issue is filed for the reopen, naming #53, and the job works from it",
      new == "54" and s["refiled_from"]["ref"] == "#53" and st["issues"][new]["labels"] == ["factory"]
      and st["issues"][new]["title"] == "#53 reopened: Built by hand" and "#53 (https://" in st["issues"][new]["body"], (s, st["issues"].get(new)))
check("GitHub: #53 loses the label and gets a comment naming the new issue",
      "factory" not in st["issues"]["53"]["labels"] and "### Factory: reopen filed as #54" in st["issues"]["53"]["comments"][-1]["body"],
      st["issues"]["53"])
md = (g.dir(r.stdout.strip()) / "issue.md").read_text()
check("GitHub: issue.md's note says what the issue is for",
      "The factory filed this ticket for #53, which was reopened on " in md and "by bob (it was closed)" in md, md)

check.finish()
