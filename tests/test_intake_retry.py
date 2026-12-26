"""Intake → spec run again after it stopped part way. On GitHub (fake `gh`): the
move killed before the ACCEPT comment, a fetch that fails, a branch left without
a worktree, and every conflict (a branch, folder or worktree that isn't clearly
the job's), which stops the move and is left as it was. On Jira: killed after the
comment, a comment that fails, a conflict that leaves the ticket alone, and the
same with `tracker.subtasks`. The process is really killed, so each retry starts
from the job.json the script wrote. A job that ends while something else holds its
path leaves that alone. Split tickets are in test_workspace.py."""
import json, os, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, LIB, Checks, minimal_path, workdir
import fake_jira as fj
from pipeline import Factory
sys.path.insert(0, str(LIB))
from tracker import adf_to_text

check = Checks()


def accepted(f, issue):
    """A job whose intake accepted and which is routed: `advance <id> spec` is next. Returns its id."""
    jid = f.job("create", issue).stdout.strip()
    (f.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- ok\n\n## Scope\nDo it.\n")
    f.bin("route", jid)
    return jid


def trees(f):
    """{resolved path: the rest of its `git worktree list --porcelain` entry} for the factory's repo."""
    entries = f.git("worktree", "list", "--porcelain").strip().split("\n\n")
    return {str(Path(e.split("\n")[0].removeprefix("worktree ")).resolve()): e.split("\n")[1:] for e in entries}


def one_worktree(f, jid):
    """The job has exactly one worktree: at its path, on its branch."""
    s = f.state(jid)
    on_branch = [p for p, e in trees(f).items() if f"branch refs/heads/{s['branch']}" in e]
    return on_branch == [str(Path(s["worktree"]).resolve())] and (Path(s["worktree"]) / "README.md").exists()


def branch_tip(f, branch):
    return f.git("for-each-ref", "--format=%(objectname)", f"refs/heads/{branch}").strip()


# ================= GitHub ==================
print("--- GitHub")
ghdir = workdir("intake-retry-gh")
gstate, glog = ghdir / "gh_state.json", ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {str(n): {"title": f"Job {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                                  "state": "OPEN", "comments": []} for n in range(1, 20)}}))
glog.write_text("")


def github(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 50


f = Factory("intake-retry", github, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                     "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})


def accepts(n):
    return sum("### Factory intake: ACCEPT" in c["body"] for c in json.loads(gstate.read_text())["issues"][n]["comments"])


def in_spec(jid, n):
    """In spec, with one ACCEPT comment and one worktree."""
    return f.state(jid)["stage"] == "spec" and accepts(n) == 1 and one_worktree(f, jid)


def refused(r, jid, n, *named):
    """The move stopped on a conflict: a plain message, no comment, the job still in intake."""
    return (r.returncode != 0 and all(x in r.stderr for x in (jid, "Nothing was changed", f"advance {jid} spec", *named))
            and "fatal:" not in r.stderr and accepts(n) == 0 and f.state(jid)["stage"] == "intake")


# --- 1. stopped after the worktree exists, before the comment
j = accepted(f, "1")
S = json.loads(gstate.read_text()); S["kill_on_comment"] = [1]; gstate.write_text(json.dumps(S))
r = f.job("advance", j, "spec", ok=False)
check("1. killed before the comment: the worktree is there, the job is in intake with no ACCEPT comment",
      r.returncode == -9 and one_worktree(f, j) and accepts("1") == 0 and f.state(j)["stage"] == "intake"
      and "accept_posted" not in f.state(j), (r.returncode, r.stderr, f.state(j)))
r = f.job("advance", j, "spec", ok=False)
check("1. the retry reaches spec, with one ACCEPT comment and one worktree", r.returncode == 0 and in_spec(j, "1"),
      (r.stderr, accepts("1"), trees(f)))

# --- 2. git fetch fails
j = accepted(f, "2")
away = f.origin.with_name("away.git"); f.origin.rename(away)
r = f.job("advance", j, "spec", ok=False)
check("2. git fetch fails: refused, with no ACCEPT comment", r.returncode != 0 and "git fetch" in r.stderr and accepts("2") == 0
      and f.state(j)["stage"] == "intake", r.stderr)
away.rename(f.origin)
r = f.job("advance", j, "spec", ok=False)
check("2. with origin back, the retry reaches spec with one ACCEPT comment and one worktree",
      r.returncode == 0 and in_spec(j, "2"), (r.stderr, accepts("2"), trees(f)))

# --- 4. a leftover branch without a worktree, on the base (and, for the second, behind it by now)
j, behind = accepted(f, "3"), accepted(f, "4")
for x in (j, behind):
    f.git("branch", f.state(x)["branch"], "origin/main")
r = f.job("advance", j, "spec", ok=False)
check("4. a leftover branch at the base's tip is reused", r.returncode == 0 and in_spec(j, "3"), (r.stderr, trees(f)))
f.team_commit_on_main("newer.txt")
r = f.job("advance", behind, "spec", ok=False)
check("4. a leftover branch behind the base is reused", r.returncode == 0 and in_spec(behind, "4"), (r.stderr, trees(f)))

# --- 5. a branch with a commit of its own
j = accepted(f, "5"); branch = f.state(j)["branch"]
foreign = f.git("commit-tree", "origin/main^{tree}", "-p", "origin/main", "-m", "someone's work").strip()
f.git("branch", branch, foreign)
before = trees(f)
r = f.job("advance", j, "spec", ok=False)
check("5. a branch with commits that aren't on the base: refused, naming the branch",
      refused(r, j, "5", branch, "aren't on origin/main"), r.stderr)
check("5. the branch is where it was, and no worktree was added", branch_tip(f, branch) == foreign and trees(f) == before
      and not Path(f.state(j)["worktree"]).exists(), (branch_tip(f, branch), trees(f)))

# --- 6. a folder at the job's path that isn't a worktree
j = accepted(f, "6"); s = f.state(j)
Path(s["worktree"]).mkdir(parents=True); (Path(s["worktree"]) / "notes.txt").write_text("mine\n")
r = f.job("advance", j, "spec", ok=False)
check("6. a plain folder at the job's path: refused, naming the path", refused(r, j, "6", s["worktree"]), r.stderr)
check("6. its file is unchanged and the branch wasn't created", (Path(s["worktree"]) / "notes.txt").read_text() == "mine\n"
      and os.listdir(s["worktree"]) == ["notes.txt"] and not branch_tip(f, s["branch"]), os.listdir(s["worktree"]))
j = accepted(f, "7"); s = f.state(j)
Path(s["worktree"]).mkdir(parents=True)
r = f.job("advance", j, "spec", ok=False)
check("6. an empty folder is a conflict too", refused(r, j, "7", s["worktree"]) and Path(s["worktree"]).is_dir()
      and not branch_tip(f, s["branch"]), r.stderr)

# --- 7. worktrees in the way
j = accepted(f, "8"); s = f.state(j)
other = f.work / "elsewhere"
f.git("worktree", "add", "-q", "-b", s["branch"], str(other), "origin/main")
before = trees(f)
r = f.job("advance", j, "spec", ok=False)
check("7. the job's branch checked out at another path: refused, naming that path; the worktree is untouched",
      refused(r, j, "8", s["branch"], other.name) and trees(f) == before, (r.stderr, trees(f)))
for n, what, args, named in (("9", "on another branch", ("-b", "someone-elses"), "someone-elses"),
                             ("10", "on no branch", ("--detach",), "on no branch")):
    j = accepted(f, n); s = f.state(j)
    f.git("worktree", "add", "-q", *args, s["worktree"], "origin/main")
    before = trees(f)
    r = f.job("advance", j, "spec", ok=False)
    check(f"7. a worktree {what} at the job's path: refused, naming the path; the worktree is untouched",
          refused(r, j, n, s["worktree"], named) and trees(f) == before and not branch_tip(f, s["branch"]),
          (r.stderr, trees(f)))
for n, what, named in (("11", "locked", "is locked"), ("12", "missing its folder", "folder is missing")):
    j = accepted(f, n); s = f.state(j)
    f.git("worktree", "add", "-q", "-b", s["branch"], s["worktree"], "origin/main")
    if what == "locked":
        f.git("worktree", "lock", s["worktree"])
    else:
        Path(s["worktree"]).rename(f.work / "moved-away")
    before = trees(f)
    r = f.job("advance", j, "spec", ok=False)
    check(f"7. the job's own worktree, {what}: refused, naming the path; still registered as it was",
          refused(r, j, n, s["worktree"], named) and trees(f) == before, (r.stderr, trees(f)))

# --- cleanup: a job that ends without a worktree of its own leaves what is at its path alone
def occupied(n, *args):
    """A job in intake whose path holds a worktree made with `args`, with an untracked file in it. Its id and state."""
    j = accepted(f, n); s = f.state(j)
    f.git("worktree", "add", "-q", *args, s["worktree"], "origin/main")
    (Path(s["worktree"]) / "notes.txt").write_text("mine\n")
    return j, s


def rejections(n):
    return sum("### Factory: rejected" in c["body"] for c in json.loads(gstate.read_text())["issues"][n]["comments"])


def untouched(s, before):
    """The worktrees git lists and the untracked file are as they were."""
    return trees(f) == before and (Path(s["worktree"]) / "notes.txt").read_text() == "mine\n"


def left_alone(r, s):
    """stderr has one warning, naming the job, the path and the job's branch."""
    w = [l for l in r.stderr.splitlines() if l.startswith("job: warning:")]
    return len(w) == 1 and all(x in w[0] for x in (s["id"], s["worktree"], s["branch"], "doesn't hold this job's worktree"))


def needs_info(jid):
    (f.dir(jid) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- unclear\n\n## Questions\n1. Which?\n")
    f.job("advance", jid, "needs-info")


j, s = occupied("13", "-b", "theirs-13")
before = trees(f)
r = f.job("advance", j, "spec", ok=False)
stopped = refused(r, j, "13", s["worktree"], "theirs-13")
S = json.loads(gstate.read_text()); S["issues"]["13"]["state"] = "CLOSED"; gstate.write_text(json.dumps(S))
f.job("queue", "--park")
parked = f.state(j)["stage"]
r = f.job("reject", j, stdin="Not now.\n", ok=False)
check("cleanup: another branch at the path, refused, parked, rejected: that worktree and its file stay, with one warning",
      stopped and parked == "parked" and untouched(s, before) and left_alone(r, s), (stopped, parked, r.stderr, trees(f)))
f.job("queue")
check("cleanup: the rejection completes, with one comment, also after another queue", r.returncode == 0
      and f.state(j)["stage"] == "rejected" and "worktree_left" not in f.state(j) and rejections("13") == 1
      and untouched(s, before), (r.returncode, f.state(j), rejections("13")))

j, s = occupied("14", "--detach")
needs_info(j)
before = trees(f)
r = f.job("reject", j, stdin="Not now.\n", ok=False)
check("cleanup: needs-info, then rejected: a detached worktree at the path stays, with one warning",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and untouched(s, before) and left_alone(r, s), (r.stderr, trees(f)))

j = accepted(f, "15"); s = f.state(j)
Path(s["worktree"]).mkdir(parents=True); (Path(s["worktree"]) / "notes.txt").write_text("mine\n")
needs_info(j)
before = trees(f)
r = f.job("reject", j, stdin="Not now.\n", ok=False)
check("cleanup: needs-info, then rejected: a plain folder at the path stays, with one warning",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and untouched(s, before) and left_alone(r, s), (r.stderr, trees(f)))

j, s = occupied("16", "-b", "theirs-16")
f.git("branch", s["branch"], foreign)
before = trees(f)
(f.dir(j) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
r = f.job("advance", j, "rejected", ok=False)
check("cleanup: rejected at intake with another branch at the path: a separate branch with the job's name stays too",
      r.returncode == 0 and f.state(j)["stage"] == "rejected" and branch_tip(f, s["branch"]) == foreign
      and untouched(s, before) and left_alone(r, s), (r.stderr, branch_tip(f, s["branch"]), trees(f)))

# ================= Jira ==================
print("--- Jira")
srv = fj.serve()
I = fj.STATE["issues"]; I.clear(); fj.STATE["next"] = 100; fj.STATE["faults"] = []
JIRA_ENV = {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token", "NO_PROXY": "127.0.0.1",
            "no_proxy": "127.0.0.1", "PATH": minimal_path()}
desc = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}


def jira(subtasks):
    def patch(cfg):
        cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                          "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready",
                          **({"subtasks": {}} if subtasks else {})}
        cfg["codehost"] = {"type": "git"}; cfg["concurrency"] = 50
    return patch


def ticket(n):
    I[f"PROJ-{n}"] = {"summary": f"Job {n}", "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
    return f"PROJ-{n}"


def jaccepts(key):
    return sum("Factory intake: ACCEPT" in adf_to_text(c["body"]) for c in I[key]["comments"])


def killed(f, jid, path):
    """`advance <jid> spec`, killed while its GET of `path` waits for an answer."""
    return fj.kill_at([str(f.repo / "factory/bin/job"), "advance", jid, "spec"], f.env, method="GET", path=path)


f = Factory("intake-retry-jira", jira(False), JIRA_ENV)
# The worktrees folder is a link here: git may list the real path, which isn't the string job.json has.
(f.work / "real-worktrees").mkdir(); (f.repo / ".worktrees").symlink_to(f.work / "real-worktrees")

# --- 3. killed after the comment, before the stage is saved
j = accepted(f, ticket(1))
there = killed(f, j, "/rest/api/3/issue/PROJ-1/transitions")
s = f.state(j)
check("3. killed after the ACCEPT comment: job.json has the flag and is still in intake; the ticket hasn't moved",
      there and s["stage"] == "intake" and s.get("accept_posted") is True and jaccepts("PROJ-1") == 1
      and I["PROJ-1"]["status"] == "Sprint Ready", (there, s, I["PROJ-1"]))
r = f.job("advance", j, "spec", ok=False)
check("3. the retry reaches spec with one ACCEPT comment and one worktree, and moves the ticket to In Progress",
      r.returncode == 0 and f.state(j)["stage"] == "spec" and jaccepts("PROJ-1") == 1 and one_worktree(f, j)
      and I["PROJ-1"]["status"] == "In Progress", (r.stderr, I["PROJ-1"], trees(f)))

# --- cleanup finds the job's own worktree through the link
s = f.state(j)
r = f.job("merged", j)
check("cleanup: with .worktrees a link to another folder, a finished job's own worktree and branch are removed",
      f.state(j)["stage"] == "merged" and not Path(s["worktree"]).exists() and not one_worktree(f, j)
      and not branch_tip(f, s["branch"]) and "warning" not in r.stderr, (r.stderr, trees(f)))

# --- 1. the comment itself fails
j = accepted(f, ticket(2))
fj.STATE["faults"] = [{"method": "POST", "path": "/rest/api/3/issue/PROJ-2/comment", "always": True}]
r = f.job("advance", j, "spec", ok=False)
check("1. the ACCEPT comment fails: the move stops, with no flag and the ticket not moved",
      r.returncode != 0 and f.state(j)["stage"] == "intake" and "accept_posted" not in f.state(j)
      and I["PROJ-2"]["status"] == "Sprint Ready" and one_worktree(f, j), (r.stderr, f.state(j)))
fj.STATE["faults"] = []
r = f.job("advance", j, "spec", ok=False)
check("1. the retry posts it and reaches spec", r.returncode == 0 and f.state(j)["stage"] == "spec"
      and jaccepts("PROJ-2") == 1 and one_worktree(f, j), (r.stderr, trees(f)))

# --- 8. a conflict leaves the ticket alone
j = accepted(f, ticket(3)); s = f.state(j)
Path(s["worktree"]).mkdir(parents=True); (Path(s["worktree"]) / "notes.txt").write_text("mine\n")
r = f.job("advance", j, "spec", ok=False)
check("8. a conflict: the ticket keeps its status and has no ACCEPT comment", r.returncode != 0 and s["worktree"] in r.stderr
      and I["PROJ-3"]["status"] == "Sprint Ready" and not I["PROJ-3"]["comments"] and f.state(j)["stage"] == "intake",
      (r.stderr, I["PROJ-3"]))
(Path(s["worktree"]) / "notes.txt").unlink(); Path(s["worktree"]).rmdir()
r = f.job("advance", j, "spec", ok=False)
check("8. with the folder removed by hand, the same command reaches spec", r.returncode == 0
      and f.state(j)["stage"] == "spec" and jaccepts("PROJ-3") == 1 and I["PROJ-3"]["status"] == "In Progress"
      and one_worktree(f, j), (r.stderr, I["PROJ-3"]))

# --- 9. with tracker.subtasks, the sub-task is filed first and reused
print("--- Jira sub-tasks")
f = Factory("intake-retry-subtasks", jira(True), JIRA_ENV)


def subtasks_of(key):
    return [k for k, v in I.items() if v.get("parent") == key]


def reused(jid, issue, saved):
    """In spec on the one sub-task and the branch the first attempt saved, with one ACCEPT comment on it."""
    s = f.state(jid)
    sub = saved["ticket"]
    return (s["stage"] == "spec" and subtasks_of(issue) == [sub] and (s["ticket"], s["branch"]) == (sub, saved["branch"])
            and jaccepts(sub) == 1 and jaccepts(issue) == 0 and I[sub]["status"] == "In Progress" and one_worktree(f, jid))


j = accepted(f, ticket(11))
away = f.origin.with_name("away.git"); f.origin.rename(away)
r = f.job("advance", j, "spec", ok=False)
s = f.state(j)
check("9. git fetch fails after the sub-task is filed: it's saved, with no ACCEPT comment", r.returncode != 0
      and s["stage"] == "intake" and subtasks_of("PROJ-11") == [s.get("ticket")] and jaccepts(s["ticket"]) == 0, (r.stderr, s))
away.rename(f.origin)
r = f.job("advance", j, "spec", ok=False)
check("9. the retry reuses the sub-task and its branch", r.returncode == 0 and reused(j, "PROJ-11", s), (r.stderr, f.state(j)))

j = accepted(f, ticket(12))
there = killed(f, j, f"/rest/api/3/issue/PROJ-{fj.STATE['next']}/transitions")
s = f.state(j)
check("9. killed after the ACCEPT comment on the sub-task: both are saved, and the sub-task hasn't moved",
      there and s["stage"] == "intake" and s.get("accept_posted") is True and jaccepts(s["ticket"]) == 1
      and I[s["ticket"]]["status"] == "To Do", (there, s))
r = f.job("advance", j, "spec", ok=False)
check("9. the retry reaches spec with one sub-task, one ACCEPT comment on it, and moves it to In Progress",
      r.returncode == 0 and reused(j, "PROJ-12", s), (r.stderr, f.state(j)))

srv.shutdown()
check.finish()
