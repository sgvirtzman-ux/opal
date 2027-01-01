"""Code hosts, end to end. Git mode with Jira: a local bare repo is the host and a
teammate's clone merges (no-ff, rebase, squash). GitHub mode with a fake `gh`:
the factory opens, escalates and merges the PR, and waits for a merge queue. The
spec hold (config.json `spec_hold`), also in GitHub mode: a spec that lists
product decisions parks before any build until the operator approves it or
sends it back."""
import hashlib, json, os, re, shutil, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, LIB, Checks, minimal_path, workdir
import fake_jira as fj
from pipeline import Factory
sys.path.insert(0, str(LIB))
from tracker import adf_to_text as adf_text

check = Checks()
header_commit = lambda path: next(l.split(": ", 1)[1] for l in path.read_text().splitlines() if l.startswith("COMMIT: "))

# ================= git mode + Jira ==================
print("--- git mode + Jira")
srv = fj.serve()
I = fj.STATE["issues"]
PR_URL = "https://dev.azure.com/example-org/Proj/_git/app/pullrequestcreate?sourceRef={branch}&targetRef={base}"
def jira_git(cfg):
    cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                      "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
    cfg["codehost"] = {"type": "git", "pr_url": PR_URL}
f = Factory("git-mode", jira_git, {"JIRA_EMAIL": "bot@example.com", "JIRA_API_TOKEN": "secret-token",
                                   "NO_PROXY": "127.0.0.1", "no_proxy": "127.0.0.1", "PATH": minimal_path()})
I.clear()
desc = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}
for n, title in [(11, "Greeting"), (12, "Rebased"), (13, "Squashed"), (14, "Feedback"), (15, "Rejected"), (16, "Clash"), (17, "Nameless")]:
    I[f"PROJ-{n}"] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}

r = f.job("check-tracker")
check("check-tracker shows origin and the PR link (gh isn't even on PATH)",
      "origin: " in r.stdout and "origin has main" in r.stdout and "sourceRef=factory%2F000-example&targetRef=main" in r.stdout, r.stdout + r.stderr)

j11 = f.to_handoff_ready("PROJ-11", "Add a greeting", "greeting.txt")
s = f.state(j11)
check("build → gate in git mode: no PR, pushed head recorded", s["pr"] is None and s["pushed_head"], s)
f.team_commit_on_main("team1.txt")  # main moves on while the job is in review
r = f.job("merge", j11)
s = f.state(j11)
check("APPROVE → handoff", s["stage"] == "handoff" and "handoff" in r.stdout, r.stdout + r.stderr)
check("handoff: branch synced with the new main and pushed",
      f.remote_has(s["branch"]) and "team1.txt" in f.git("ls-tree", "-r", "--name-only", f"origin/{s['branch']}", cwd=f.team if f.git("fetch", "-q", "origin", cwd=f.team) == "" else f.team))
c = json.dumps(I["PROJ-11"]["comments"][-1]["body"])
check("handoff: Jira comment has heading, branch, create-PR link, title, QA Ready note",
      "ready for a pull request" in c and s["branch"] in c and f"sourceRef=factory%2F{j11}" in c
      and "PROJ-11: Add a greeting" in c and "moves this ticket to QA Ready" in c, c[:600])
check("handoff: comment names the gated commit and the pushed head (the sync merge), which is what origin has",
      f.gated(j11) in c and s["pushed_head"] in c and s["pushed_head"] != f.gated(j11)
      and "which adds only the factory" in c and s["pushed_head"] == f.origin_head(s["branch"]),
      (f.gated(j11), s["pushed_head"], f.origin_head(s["branch"]), c))
check("handoff: label added, ticket still In Progress",
      "factory:ready-for-pr" in I["PROJ-11"]["labels"] and I["PROJ-11"]["status"] == "In Progress", I["PROJ-11"])
r = f.job("queue")
check("queue: handoff is a wait row, not merged yet", f"wait\tPROJ-11\t{j11}\thandoff\topen a PR from {s['branch']}" in r.stdout, r.stdout)
r = f.job("merged", j11, ok=False) if False else None
r = f.job("advance", j11, "merged", ok=False)
check("advance → merged refuses before the team merges", r.returncode != 0 and "isn't on origin/main" in r.stderr, r.stderr)

f.team_merge(s["branch"], "no-ff")
r = f.job("queue")
s = f.state(j11)
check("no-ff merge detected: job merged", s["stage"] == "merged", (s["stage"], r.stdout, r.stderr))
check("merged: Jira moved to QA Ready, label off, comment says merged into main",
      I["PROJ-11"]["status"] == "QA Ready" and "factory:ready-for-pr" not in I["PROJ-11"]["labels"]
      and "was merged into `main`. Moved to QA Ready." in adf_text(I["PROJ-11"]["comments"][-1]["body"]),
      (I["PROJ-11"]["status"], I["PROJ-11"]["labels"], adf_text(I["PROJ-11"]["comments"][-1]["body"])))
check("merged: worktree removed, remote branch deleted", not Path(s["worktree"]).exists() and not f.remote_has(s["branch"]))

j12 = f.to_handoff_ready("PROJ-12", "Rebase me", "rebased.txt", second="rebased2.txt")  # two commits, both gated and reviewed
f.job("merge", j12)
f.team_commit_on_main("team2.txt")
f.team_merge(f.state(j12)["branch"], "rebase")
f.job("queue")
check("rebase merge detected by patch: job merged, QA Ready",
      f.state(j12)["stage"] == "merged" and I["PROJ-12"]["status"] == "QA Ready", (f.state(j12)["stage"], I["PROJ-12"]["status"]))

j13 = f.to_handoff_ready("PROJ-13", "Squash me", "squashed.txt", second="squashed2.txt")
f.job("merge", j13)
f.team_merge(f.state(j13)["branch"], "squash")
f.job("queue")
check("squash merge isn't auto-detected (stays handoff)", f.state(j13)["stage"] == "handoff", f.state(j13)["stage"])
r = f.job("merged", "PROJ-13")
check("job merged (by issue key) finishes it: merged, QA Ready",
      f.state(j13)["stage"] == "merged" and I["PROJ-13"]["status"] == "QA Ready", (r.stdout, r.stderr))

j14 = f.to_handoff_ready("PROJ-14", "Needs a tweak", "tweak.txt")
f.job("merge", j14)
r = f.job("feedback", j14, stdin="The PR reviewer wants the file renamed.\n")
s = f.state(j14)
check("feedback on handoff: back to build, round 2, label off",
      s["stage"] == "build" and s["round"] == 2 and "factory:ready-for-pr" not in I["PROJ-14"]["labels"], (s["stage"], s["round"]))
check("feedback file says it came after hand-off", "after the branch was handed off" in (f.dir(j14) / "feedback-1.md").read_text())

j15 = f.to_handoff_ready("PROJ-15", "Not wanted", "nope.txt")
f.job("merge", j15)
br = f.state(j15)["branch"]
r = f.job("reject", j15, stdin="We'll do it differently.\n")
check("reject on handoff: remote branch deleted, labels off, back to Sprint Ready",
      not f.remote_has(br) and not any(l.startswith("factory") for l in I["PROJ-15"]["labels"])
      and I["PROJ-15"]["status"] == "Sprint Ready", (f.remote_has(br), I["PROJ-15"]["labels"], I["PROJ-15"]["status"], r.stderr))

# Syncing with main fails: a real conflict names the files; any other failure shows git's own words.
j16 = f.to_handoff_ready("PROJ-16", "Clash", "clash.txt")
f.team_commit_on_main("clash.txt")  # the same file, different content
f.job("merge", j16)
why = (f.dir(j16) / "decision.md").read_text()
check("merge conflict: needs-human, names the conflicting file", f.state(j16)["stage"] == "needs-human"
      and "conflicts with main in: clash.txt" in why and "CONFLICT" in why, why)
j17 = f.to_handoff_ready("PROJ-17", "Nameless", "nameless.txt")
f.team_commit_on_main("team3.txt")  # main moved, so syncing makes a merge commit
env, empty = f.env, workdir("no-git-identity")
f.env = {k: v for k, v in env.items() if not k.startswith(("GIT_AUTHOR_", "GIT_COMMITTER_"))}
f.env.update(HOME=str(empty), XDG_CONFIG_HOME=str(empty), GIT_CONFIG_NOSYSTEM="1",
             GIT_CONFIG_COUNT="1", GIT_CONFIG_KEY_0="user.useConfigOnly", GIT_CONFIG_VALUE_0="true")
f.job("merge", j17)
f.env = env
why = (f.dir(j17) / "decision.md").read_text()
check("merge fails without a git identity: says so, doesn't claim a conflict", f.state(j17)["stage"] == "needs-human"
      and "git couldn't merge main into the branch" in why and "conflict" not in why.lower()
      and "tell me who you are" in why.lower(), why)

# A worktree that can't be removed when the job finishes (on Windows, a build server or editor still
# using the folder; here, `git worktree lock`) must not undo the move: it used to fail the merged move
# after the ticket was told, so every queue run posted "merged" again and the queue itself failed.
I["PROJ-18"] = {"summary": "Stuck folder", "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
j18 = f.to_handoff_ready("PROJ-18", "Stuck folder", "stuck.txt")
f.job("merge", j18)
f.team_merge(f.state(j18)["branch"], "no-ff")
wt18, br18 = f.state(j18)["worktree"], f.state(j18)["branch"]
f.git("worktree", "lock", wt18, "--reason", "a build server is still running in it")
merged_notes = lambda: sum("Factory: merged" in adf_text(c["body"]) for c in I["PROJ-18"]["comments"])
r1, r2 = f.job("queue", ok=False), f.job("queue", ok=False)
check("worktree that won't go: job merged anyway, one merged comment, queue still works, one warning",
      r1.returncode == 0 and r2.returncode == 0 and f.state(j18)["stage"] == "merged" and merged_notes() == 1
      and I["PROJ-18"]["status"] == "QA Ready" and "couldn't remove its worktree" in r1.stderr
      and "couldn't remove" not in r2.stderr and f.state(j18).get("worktree_left") is True,
      (r1.returncode, r1.stderr, r2.stderr, merged_notes(), f.state(j18)))
f.git("worktree", "unlock", wt18)
f.job("queue")
check("once it's free, the next queue removes the worktree and branch, and clears the mark",
      not Path(wt18).exists() and not f.git("branch", "--list", br18).strip() and "worktree_left" not in f.state(j18)
      and merged_notes() == 1, (Path(wt18).exists(), f.git("branch", "--list", br18), f.state(j18)))
# A job that never got a worktree leaves any branch by its name alone when it finishes.
I["PROJ-19"] = {"summary": "Never started", "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
j19 = f.job("create", "PROJ-19").stdout.strip()
f.git("branch", f.state(j19)["branch"])  # someone's own branch that happens to have the name
(f.dir(j19) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
f.job("advance", j19, "rejected")
check("rejected at intake: a branch with the job's name is left alone",
      f.state(j19)["stage"] == "rejected" and f.git("branch", "--list", f.state(j19)["branch"]).strip(),
      f.git("branch", "--list", f.state(j19)["branch"]))
# ---- Review, approval and the merge are bound to the commit the round's gate checked.
def ticket(n, title):
    I[f"PROJ-{n}"] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
    return f"PROJ-{n}"

# ---- Cleanup removes the job's own worktree, and nothing else that is at its path by then.
def handed_off(n, title):
    """A job in handoff, with an uncommitted file in its worktree. Returns its id, worktree and branch."""
    jid = f.to_handoff_ready(ticket(n, title), title, f"own{n}.txt")
    f.job("merge", jid)
    s = f.state(jid)
    (Path(s["worktree"]) / "scratch.txt").write_text("not committed\n")
    return jid, Path(s["worktree"]), s["branch"]
def flagged(n, title):
    """A merged job whose locked worktree couldn't be removed; unlocked again since."""
    jid, wt, br = handed_off(n, title)
    f.git("worktree", "lock", str(wt)); f.job("merged", jid); f.git("worktree", "unlock", str(wt))
    assert f.state(jid)["worktree_left"] is True
    return jid, wt, br
has_branch = lambda br: bool(f.git("branch", "--list", br).strip())
listed = lambda wt: f"worktree {wt}\n" in f.git("worktree", "list", "--porcelain")
warnings = lambda r: [l for l in r.stderr.splitlines() if l.startswith("job: warning:")]

for n, stage, cmd, reason in ((20, "merged", "merged", None), (21, "rejected", "reject", "No.\n")):
    jid, wt, br = handed_off(n, f"Own {stage}")
    r = f.job(cmd, jid, stdin=reason)
    check(f"{stage}: the job's own worktree goes, uncommitted file included, with its branch and no warning",
          f.state(jid)["stage"] == stage and not wt.exists() and not listed(wt) and not has_branch(br) and not warnings(r),
          (f.state(jid), r.stderr))

jid, wt, br = flagged(22, "Replaced since")
f.git("worktree", "remove", "--force", str(wt))
f.git("worktree", "add", "-q", "-b", "someone-elses", str(wt), "origin/main")
(wt / "notes.txt").write_text("mine\n")
r = f.job("queue")
check("retry with someone else's worktree at the path: it, its file and every branch stay, no warning, mark cleared",
      listed(wt) and (wt / "notes.txt").read_text() == "mine\n" and has_branch("someone-elses") and has_branch(br)
      and not warnings(r) and "worktree_left" not in f.state(jid), (r.stderr, f.state(jid)))

jid, wt, br = flagged(23, "Deleted by hand")
shutil.rmtree(wt)
was_listed = listed(wt)
r = f.job("queue")
check("retry after the folder was deleted by hand: git's record and the branch go, mark cleared",
      was_listed and not listed(wt) and not has_branch(br) and not warnings(r) and "worktree_left" not in f.state(jid),
      (was_listed, r.stderr, f.state(jid)))

# Git drops its record of a worktree even when it can't delete all of the folder. A stand-in `git` does that
# (the suite may run as root, whom no permission stops), and can fail to list the worktrees.
standin = workdir("standin-git") / "git"
standin.write_text(f"""#!/bin/sh
real={shutil.which("git")}
case "$1 $2" in
"worktree remove")
    "$real" "$@" || exit
    mkdir -p "$4" && echo held > "$4/held.txt"
    echo "error: failed to delete '$4': Permission denied" >&2; exit 255;;
"worktree list")
    if [ -n "$NO_LIST" ]; then echo "fatal: can't list" >&2; exit 128; fi;;
esac
exec "$real" "$@"
""")
standin.chmod(0o755)
env = f.env
f.env = dict(env, PATH=f"{standin.parent}{os.pathsep}{env['PATH']}")
jid, wt, br = handed_off(24, "Half deleted")
r = f.job("merged", jid, ok=False)
check("a removal that fails after git dropped its record: job merged, branch gone, no mark",
      r.returncode == 0 and f.state(jid)["stage"] == "merged" and (wt / "held.txt").exists() and not listed(wt)
      and not has_branch(br) and "worktree_left" not in f.state(jid), (r.stderr, f.state(jid)))
w = warnings(r)
r = f.job("queue")
check("and one warning names the folder and says to delete it by hand; the next queue is quiet",
      len(w) == 1 and str(wt) in w[0] and "delete it by hand" in w[0] and "job queue" not in w[0] and not warnings(r),
      (w, r.stderr))

jid, wt, br = handed_off(25, "Unreadable list")
f.env["NO_LIST"] = "1"
r = f.job("merged", jid, ok=False)
quiet = f.job("queue", ok=False)
check("git can't list the worktrees: job merged, nothing removed, marked for a later try, one warning",
      r.returncode == 0 and quiet.returncode == 0 and f.state(jid)["stage"] == "merged" and (wt / "scratch.txt").exists()
      and has_branch(br) and f.state(jid).get("worktree_left") is True and len(warnings(r)) == 1 and not warnings(quiet),
      (r.stderr, quiet.stderr, f.state(jid)))
f.env = env
f.job("queue")
check("once it can, the next queue removes the worktree and branch", not wt.exists() and not has_branch(br)
      and "worktree_left" not in f.state(jid), f.state(jid))

def drop_commit_line(fac, jid):
    p = fac.dir(jid) / "round-1" / "checks.md"
    p.write_text("".join(l for l in p.read_text().splitlines(True) if not l.startswith("COMMIT:")))
decision = lambda fac, jid: (fac.dir(jid) / "decision.md").read_text()
merge_checks = lambda fac, jid: fac.dir(jid) / "round-1" / "merge-checks.md"

# A commit made after approval: nothing is synced, pushed or handed over.
j31 = f.to_handoff_ready(ticket(31, "Late commit"), "Late commit", "late.txt")
gated, stray = f.gated(j31), f.commit(j31, "late2.txt")
f.team_commit_on_main("team4.txt")  # a sync would make a merge commit
r = f.job("merge", j31)
s, why = f.state(j31), decision(f, j31)
check("commit after approval: merge ends in needs-human, decision.md names both commits",
      s["stage"] == "needs-human" and gated in why and stray in why and gated != stray, (s["stage"], why, r.stdout, r.stderr))
check("commit after approval: no sync merge, origin still at the gated commit, no merge gate, no handoff comment",
      f.head(j31) == stray and f.origin_head(s["branch"]) == gated and not merge_checks(f, j31).exists()
      and not any("ready for a pull request" in adf_text(c["body"]) for c in I["PROJ-31"]["comments"]),
      (f.head(j31), f.origin_head(s["branch"]), merge_checks(f, j31).exists()))

# checks.md without its COMMIT line: no evidence of what was reviewed, so no merge and no approval.
j32 = f.to_handoff_ready(ticket(32, "No evidence"), "No evidence", "evidence.txt")
drop_commit_line(f, j32)
head = f.head(j32)
f.team_commit_on_main("team5.txt")
f.job("merge", j32)
s, why = f.state(j32), decision(f, j32)
check("missing COMMIT: merge ends in needs-human, decision.md says there's no gated commit",
      s["stage"] == "needs-human" and "has no gated commit" in why and "none recorded" in why, (s["stage"], why))
check("missing COMMIT: nothing synced or pushed",
      f.head(j32) == head and f.origin_head(s["branch"]) == head and not merge_checks(f, j32).exists(),
      (head, f.head(j32), f.origin_head(s["branch"])))
j33 = f.to_review(ticket(33, "No evidence in review"), "No evidence in review", "evidence2.txt")
drop_commit_line(f, j33)
r = f.job("advance", j33, "approve", ok=False)
check("missing COMMIT in review: approve refuses and points at needs-human", r.returncode != 0 and f.state(j33)["stage"] == "review"
      and "has no gated commit" in r.stderr and f"advance {j33} needs-human" in r.stderr, r.stderr)
f.job("advance", j33, "needs-human")
check("missing COMMIT in review: needs-human takes it, with every review PASS",
      f.state(j33)["stage"] == "needs-human" and "has no gated commit" in decision(f, j33), decision(f, j33))

# `job merge` killed while its merge gate runs leaves the job in merging, HEAD at the factory's own sync
# merge. Running it again accepts that commit and nothing else.
hold, reached, checks_sh = f.work / "hold-merge-gate", f.work / "merge-gate-reached", f.repo / "factory/checks.sh"
plain_checks = checks_sh.read_text()
checks_sh.write_text(plain_checks + f'if [ -f "{hold}" ]; then touch "{reached}"; sleep 600; fi\n')
def merge_killed_at_gate(jid):
    hold.write_text("")
    p = subprocess.Popen([str(f.repo / "factory/bin/job"), "merge", jid], env=f.env, stdout=subprocess.DEVNULL,
                         stderr=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + 120
    while not reached.exists() and p.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    os.killpg(p.pid, signal.SIGKILL); p.wait()  # the job, its gate and the checks script
    got_there = reached.exists()
    hold.unlink(); reached.unlink(missing_ok=True)
    return got_there
j34 = f.to_handoff_ready(ticket(34, "Interrupted"), "Interrupted", "interrupted.txt")
f.team_commit_on_main("team6.txt")
got_there = merge_killed_at_gate(j34)
s, gated = f.state(j34), f.gated(j34)
check("merge killed during its gate: still merging, the sync merge recorded before the gate ran, nothing pushed",
      got_there and s["stage"] == "merging" and f.head(j34) != gated
      and s.get("merge_sync") == {"round": 1, "gated": gated, "head": f.head(j34)} and f.origin_head(s["branch"]) == gated,
      (got_there, s["stage"], s.get("merge_sync"), f.head(j34), gated))
r = f.job("merge", j34)
s = f.state(j34)
check("re-run: the factory's own sync merge is accepted, gated and pushed; job handed off",
      s["stage"] == "handoff" and s["pushed_head"] == s["merge_sync"]["head"] == f.head(j34) == f.origin_head(s["branch"])
      and header_commit(merge_checks(f, j34)) == s["pushed_head"], (s["stage"], r.stdout, r.stderr, decision(f, j34)))
j35 = f.to_handoff_ready(ticket(35, "Interrupted, then changed"), "Interrupted, then changed", "interrupted2.txt")
f.team_commit_on_main("team7.txt")
got_there = merge_killed_at_gate(j35)
gated, sync_merge, stray = f.gated(j35), f.head(j35), f.commit(j35, "ontop.txt")
r = f.job("merge", j35)
s, why = f.state(j35), decision(f, j35)
check("re-run with a commit on top of the sync merge: needs-human, both commits named, nothing pushed",
      got_there and s["stage"] == "needs-human" and gated in why and stray in why and f.head(j35) == stray
      and s["merge_sync"]["head"] == sync_merge and f.origin_head(s["branch"]) == gated and not merge_checks(f, j35).exists(),
      (got_there, s["stage"], why, r.stdout, r.stderr))
checks_sh.write_text(plain_checks)

# A commit made after the gate, while the reviews run: approve refuses, needs-human is the way out.
j36 = f.to_review(ticket(36, "Commit in review"), "Commit in review", "inreview.txt")
gated, stray = f.gated(j36), f.commit(j36, "inreview2.txt")
r = f.job("advance", j36, "approve", ok=False)
check("commit after the gate, in review: approve refuses, naming both commits",
      r.returncode != 0 and f.state(j36)["stage"] == "review" and gated in r.stderr and stray in r.stderr
      and f"advance {j36} needs-human" in r.stderr, r.stderr)
f.job("advance", j36, "needs-human")
why = decision(f, j36)
check("commit after the gate, in review: needs-human takes it (every review PASS, round 1), decision.md names both commits",
      f.state(j36)["stage"] == "needs-human" and gated in why and stray in why, why)
f.job("feedback", j36, stdin="Keep the extra commit and review it.\n")
check("commit after the gate, in review: feedback sends it to build for round 2",
      f.state(j36)["stage"] == "build" and f.state(j36)["round"] == 2, (f.state(j36)["stage"], f.state(j36)["round"]))
reviewers = {p.name: p.read_text().split("---")[1] for p in (f.repo / ".claude/agents").glob("reviewer-*.md")}
check("no reviewer's frontmatter names a model: cc-config.json review_routing sets it", len(reviewers) >= 4
      and not [n for n, fm in reviewers.items() if "\nmodel:" in fm], reviewers.keys())
srv.shutdown()

# ================= github mode + GitHub Issues (unchanged behaviour) =================
print("--- github mode + GitHub Issues")
def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}
ghdir = workdir("fake-gh"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {n: {"title": t, "body": "b", "author": "alice", "labels": ["factory"],
    "state": "OPEN", "comments": []} for n, t in (("21", "Add subtract"), ("22", "Blocked one"), ("23", "Clash"),
                                                    ("24", "Late commit"), ("25", "Moved head"), ("26", "Queued"),
                                                    ("27", "Closed in the queue"), ("28", "Moved in the queue"),
                                                    ("29", "Left the queue"))}}))
glog.write_text("")
g = Factory("github-mode", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})
j21 = g.to_handoff_ready("21", "Add a subtract function", "subtract.txt")
st = json.loads(gstate.read_text())
pr = st["prs"].get("100")
check("build → gate opens the draft PR (no longer the builder's job)",
      pr and pr["draft"] and pr["head"] == g.state(j21)["branch"] and pr["base"] == "main"
      and pr["title"] == "Add a subtract function" and pr["body"].startswith("Closes #21\n\n- adds subtract.txt")
      and g.state(j21)["pr"] == 100, pr)
r = g.job("merge", j21)
st = json.loads(gstate.read_text())
check("APPROVE → PR marked ready and merged with --merge, job merged",
      st["prs"]["100"]["state"] == "MERGED" and st["prs"]["100"]["method"] == "--merge" and g.state(j21)["stage"] == "merged",
      (st["prs"]["100"], r.stdout, r.stderr))
check("merged at once: the same run says so, deletes the remote branch and removes the worktree",
      "merged PR #100" in r.stdout and not g.remote_has(g.state(j21)["branch"]) and not Path(g.state(j21)["worktree"]).exists(),
      (r.stdout, g.remote_has(g.state(j21)["branch"])))
calls = [json.loads(l) for l in glog.read_text().splitlines()]
check("the merge asked GitHub for the pushed head only (--match-head-commit), which is the gated commit here",
      [c for c in calls if c[:2] == ["pr", "merge"]] == [["pr", "merge", "100", "--merge", "--match-head-commit", g.state(j21)["pushed_head"]]]
      and g.state(j21)["pushed_head"] == g.gated(j21), [c for c in calls if c[:2] == ["pr", "merge"]])
check("no issue comment for the merge on GitHub (Closes #n does it)",
      not any(c[:2] == ["issue", "close"] for c in calls), [c for c in calls if c[0] == "issue"])

# A PR the builder already opened (older builder prompt) is reused, not duplicated.
jid = g.job("create", "22").stdout.strip(); d = g.dir(jid)
(d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n")
g.bin("route", jid); g.job("advance", jid, "spec"); (d / "spec.md").write_text("# Blocked one\n"); g.job("advance", jid, "build")
g.commit_and_push(jid, "b.txt", "b\n")
st = json.loads(gstate.read_text())
st["prs"]["200"] = {"head": g.state(jid)["branch"], "base": "main", "title": "old", "body": "", "draft": True,
                    "state": "OPEN", "comments": [], "url": "https://github.com/o/r/pull/200"}
gstate.write_text(json.dumps(st))
(d / "build.md").write_text("STATUS: READY\n\n## Summary\n- b\n")
g.job("advance", jid, "gate")
check("existing PR reused", g.state(jid)["pr"] == 200 and len(json.loads(gstate.read_text())["prs"]) == 2, g.state(jid)["pr"])
# Escalate: needs-human marks the PR ready and comments on it.
g.bin("gate", jid); g.job("advance", jid, "review")
g.pass_reviews(jid); g.job("sync", jid); g.job("advance", jid, "approve")
(d / "decision.md").write_text("ESCALATE\n\n## Summary\n- needs a product call\n")
g.job("advance", jid, "needs-human")
st = json.loads(gstate.read_text())
check("ESCALATE: PR 200 ready, decision commented, issue labeled",
      not st["prs"]["200"]["draft"] and "needs a product call" in st["prs"]["200"]["comments"][-1]
      and "factory:needs-human" in st["issues"]["22"]["labels"], st["prs"]["200"])
r = g.job("queue")
check("queue: needs-human row points at the PR", f"merge PR #200, or give feedback" in r.stdout, r.stdout)

# A merge that can't sync with main escalates on the PR (it used to refuse: "only git mode hands a branch over").
j23 = g.to_handoff_ready("23", "Clash on GitHub", "gclash.txt")
g.team_commit_on_main("gclash.txt")
r = g.job("merge", j23)
st = json.loads(gstate.read_text())
pr23 = st["prs"][str(g.state(j23)["pr"])]
check("github merge conflict: needs-human, decision on the PR, PR not merged",
      g.state(j23)["stage"] == "needs-human" and pr23["state"] == "OPEN"
      and "conflicts with main in: gclash.txt" in pr23["comments"][-1], (r.stdout, r.stderr, pr23))

# A commit made after approval never reaches GitHub: no sync, no push, no merge.
merge_calls = lambda pr: [c for c in (json.loads(l) for l in glog.read_text().splitlines()) if c[:3] == ["pr", "merge", str(pr)]]
j24 = g.to_handoff_ready("24", "Late commit on GitHub", "glate.txt")
gated, stray = g.gated(j24), g.commit(j24, "glate2.txt")
r = g.job("merge", j24)
s, why = g.state(j24), decision(g, j24)
check("github, commit after approval: needs-human, decision.md names both commits, PR open and never asked to merge",
      s["stage"] == "needs-human" and gated in why and stray in why
      and json.loads(gstate.read_text())["prs"][str(s["pr"])]["state"] == "OPEN" and not merge_calls(s["pr"]),
      (s["stage"], why, merge_calls(s["pr"]), r.stdout, r.stderr))
check("github, commit after approval: no sync merge, origin still at the gated commit, no merge gate",
      g.head(j24) == stray and g.origin_head(s["branch"]) == gated and not merge_checks(g, j24).exists(),
      (g.head(j24), g.origin_head(s["branch"])))

# Someone pushes to the PR's branch after the factory's push: GitHub refuses the merge.
j25 = g.to_handoff_ready("25", "Moved head", "gmoved.txt")
st = json.loads(gstate.read_text())
st["push_before_merge"] = str(g.state(j25)["pr"])
gstate.write_text(json.dumps(st))
r = g.job("merge", j25)
s = g.state(j25)
pr25 = json.loads(gstate.read_text())["prs"][str(s["pr"])]
check("github, PR head moved after the factory's push: needs-human, PR open, the merge asked for the pushed head only",
      s["stage"] == "needs-human" and pr25["state"] == "OPEN" and "Head branch was modified" in decision(g, j25)
      and merge_calls(s["pr"]) == [["pr", "merge", str(s["pr"]), "--merge", "--match-head-commit", s["pushed_head"]]]
      and g.origin_head(s["branch"]) != s["pushed_head"] == g.gated(j25),
      (s["stage"], pr25, merge_calls(s["pr"]), r.stdout, r.stderr))
check("github, PR head moved after the factory's push: nothing on record as submitted", "merge_submitted" not in s, s.get("merge_submitted"))

# ---- A base branch with a merge queue: `gh pr merge` queues the PR, and GitHub merges it later.
def gh_edit(change):
    st = json.loads(gstate.read_text())
    change(st)
    gstate.write_text(json.dumps(st))
gh_pr = lambda jid: json.loads(gstate.read_text())["prs"][str(g.state(jid)["pr"])]
def set_pr(jid, **keys):
    gh_edit(lambda st: st["prs"][str(g.state(jid)["pr"])].update(keys))
def to_queued(issue, title, filename):
    """An approved job whose PR `job merge` put in the merge queue. Returns (job id, the merge's result)."""
    jid = g.to_handoff_ready(issue, title, filename)
    gh_edit(lambda st: st.setdefault("merge_queue", []).append(g.state(jid)["pr"]))
    return jid, g.job("merge", jid)
waiting = lambda jid: f"PR #{g.state(jid)['pr']} is submitted; waiting for GitHub to merge it"
wait_row = lambda issue, jid: f"wait\t{issue}\t{jid}\tmerging\t{waiting(jid)}"

j26, r = to_queued("26", "Queued", "gqueued.txt")
s, pr26 = g.state(j26), gh_pr(j26)
check("merge queue: job merge exits 0 and says the PR is submitted and waiting",
      r.returncode == 0 and f"{j26}: merging: {waiting(j26)}" in r.stdout, (r.stdout, r.stderr))
check("merge queue: still merging, the submission on record for this round and pushed head",
      s["stage"] == "merging" and s["merge_submitted"]["round"] == 1 and s["merge_submitted"]["head"] == s["pushed_head"]
      and s["merge_submitted"]["at"], (s["stage"], s.get("merge_submitted"), s["pushed_head"]))
check("merge queue: the PR is open and queued, the branch and the worktree are kept",
      pr26["state"] == "OPEN" and pr26["queued"] is True and g.remote_has(s["branch"]) and Path(s["worktree"]).exists(),
      (pr26, g.remote_has(s["branch"])))
# Three more wait in the queue at once, for what GitHub may do to each. None of them holds a slot.
j27, _ = to_queued("27", "Closed in the queue", "gclosed.txt")
j28, _ = to_queued("28", "Moved in the queue", "gmovedq.txt")
j29, _ = to_queued("29", "Left the queue", "gleft.txt")
gh_edit(lambda st: st["issues"].update({"30": {"title": "Not started", "body": "b", "author": "alice",
                                               "labels": ["factory"], "state": "OPEN", "comments": []}}))
before = (merge_checks(g, j26).read_text(), merge_checks(g, j26).stat().st_mtime_ns, g.origin_head(s["branch"]),
          json.loads(gstate.read_text())["issues"]["26"])
q1, q2, r = g.job("queue"), g.job("queue"), g.job("merge", j26)
check("pending: queue shows a wait row, not resume; job merge says it's waiting again",
      all(wait_row("26", j26) in q.stdout and f"resume\t26\t" not in q.stdout for q in (q1, q2))
      and r.returncode == 0 and f"{j26}: merging: {waiting(j26)}" in r.stdout, (q1.stdout, q2.stdout, r.stdout, r.stderr))
check("pending: PRs waiting in the merge queue hold no concurrency slot (four wait, a new issue still starts)",
      all(wait_row(n, j) in q1.stdout for n, j in (("27", j27), ("28", j28), ("29", j29)))
      and "new\t30\t-\t-\tNot started" in q1.stdout and "hold\t" not in q1.stdout, q1.stdout)
check("pending: submitted once, no new merge gate, no new push, the issue untouched, still merging",
      merge_calls(s["pr"]) == [["pr", "merge", str(s["pr"]), "--merge", "--match-head-commit", s["pushed_head"]]]
      and before == (merge_checks(g, j26).read_text(), merge_checks(g, j26).stat().st_mtime_ns, g.origin_head(s["branch"]),
                     json.loads(gstate.read_text())["issues"]["26"])
      and g.state(j26)["stage"] == "merging" and gh_pr(j26)["state"] == "OPEN",
      (merge_calls(s["pr"]), g.state(j26)["stage"]))

set_pr(j26, state="MERGED")  # GitHub merges it from the queue; a new process notices
r = g.job("queue")
check("merged from the queue: a fresh `job queue` finishes the job, deletes the branch and removes the worktree",
      g.state(j26)["stage"] == "merged" and not g.remote_has(s["branch"]) and not Path(s["worktree"]).exists()
      and f"skip\t26\t{j26}\tmerged" in r.stdout, (g.state(j26)["stage"], r.stdout, r.stderr))
q, r = g.job("queue"), g.job("merge", j26, ok=False)
check("merged from the queue: finished once (later runs leave it alone, and the PR was submitted once)",
      f"skip\t26\t{j26}\tmerged" in q.stdout and r.returncode != 0 and "is in merged" in r.stderr
      and len(merge_calls(s["pr"])) == 1 and g.state(j26)["stage"] == "merged", (q.stdout, r.stderr, merge_calls(s["pr"])))

set_pr(j27, state="CLOSED")  # someone closes the queued PR
r = g.job("merge", j27)
s, why = g.state(j27), decision(g, j27)
check("closed while queued: needs-human, decision.md says closed without merging and never says merged",
      s["stage"] == "needs-human" and f"PR #{s['pr']} was closed without merging" in why and "merged" not in why
      and f"{j27}: needs-human: PR #{s['pr']} was closed without merging" in r.stdout, (s["stage"], why, r.stdout, r.stderr))
check("closed while queued: the decision is on the PR, the branch is kept, the PR was submitted once",
      "closed without merging" in gh_pr(j27)["comments"][-1] and g.remote_has(s["branch"]) and len(merge_calls(s["pr"])) == 1,
      (gh_pr(j27), merge_calls(s["pr"])))

s = g.state(j28)  # someone pushes to the queued PR's branch
moved = g.git("commit-tree", f"{s['pushed_head']}^{{tree}}", "-p", s["pushed_head"], "-m", "someone else's commit").strip()
g.git("push", "-q", "origin", f"{moved}:refs/heads/{s['branch']}")
r = g.job("queue")
s, why = g.state(j28), decision(g, j28)
check("head moved while queued: queue sends it to needs-human, decision.md names both heads and asks for a fresh round",
      s["stage"] == "needs-human" and s["pushed_head"] in why and moved in why and moved != s["pushed_head"]
      and "Send the job back with feedback for a fresh round" in why
      and f"wait\t28\t{j28}\tneeds-human" in r.stdout, (s["stage"], why, r.stdout, r.stderr))
check("head moved while queued: not submitted again, the branch is kept",
      len(merge_calls(s["pr"])) == 1 and g.origin_head(s["branch"]) == moved, (merge_calls(s["pr"]), g.origin_head(s["branch"])))

set_pr(j29, queued=False)  # someone takes the PR out of the merge queue
r = g.job("queue")
s, why = g.state(j29), decision(g, j29)
check("removed from the merge queue: needs-human, decision.md says so, PR open, branch kept, not submitted again",
      s["stage"] == "needs-human" and f"PR #{s['pr']} was removed from the merge queue" in why
      and gh_pr(j29)["state"] == "OPEN" and g.remote_has(s["branch"]) and len(merge_calls(s["pr"])) == 1,
      (s["stage"], why, r.stdout, r.stderr))

# Feedback starts a fresh round; once that one is approved, the PR is submitted again.
g.job("feedback", j29, stdin="Add one more file, then queue it again.\n")
g.commit_and_push(j29, "gleft2.txt", "second round\n")
g.job("advance", j29, "gate")
check("fresh round: the first round's submission no longer counts",
      g.state(j29)["round"] == 2 and g.state(j29)["merge_submitted"]["round"] == 1, g.state(j29).get("merge_submitted"))
gate = g.bin("gate", j29, ok=False)
assert "GATE: PASS" in gate.stdout, gate.stdout + gate.stderr
g.job("advance", j29, "review"); g.pass_reviews(j29); g.job("sync", j29); g.job("advance", j29, "approve")
(g.dir(j29) / "decision.md").write_text("APPROVE\n\n## Summary\n- meets the spec\n\n## Why\nGood.\n")
g.team_commit_on_main("gteam.txt")  # so the merge has to sync
r = g.job("merge", j29)
s = g.state(j29)
check("fresh round: job merge syncs, gates, pushes and submits the PR again, on record for round 2",
      s["stage"] == "merging" and waiting(j29) in r.stdout and s["merge_submitted"]["round"] == 2
      and s["merge_submitted"]["head"] == s["pushed_head"] == g.origin_head(s["branch"]) != g.gated(j29)
      and header_commit(g.dir(j29) / "round-2" / "merge-checks.md") == s["pushed_head"]
      and [c[-1] for c in merge_calls(s["pr"])][1:] == [s["pushed_head"]] and len(merge_calls(s["pr"])) == 2
      and gh_pr(j29)["queued"] is True, (s["stage"], s.get("merge_submitted"), merge_calls(s["pr"]), r.stdout, r.stderr))

# ================= the spec hold (config.json spec_hold), GitHub mode =================
# Off by default. On, a spec that lists product decisions under `## Decisions needed` parks in
# needs-decision before any build, until the operator approves it (`job approve-spec`) or sends it
# back to the spec writer (`job feedback`).
print("--- the spec hold")
DECISION = "1. **Price.** Assumed: free. If different: add a paywall."
ROUTINE = "# Export\n\n> Issue: x\n\n## Requirements\n1. Add it.\n\n## Assumptions\n- CSV, since the page already has one.\n"
FLAGGED = ROUTINE + f"\n## Decisions needed\n{DECISION}\n"
NEEDS_DECISION = "factory:needs-decision"
hdir = workdir("fake-gh-hold"); hstate = hdir / "gh_state.json"; hlog = hdir / "gh_log.jsonl"
hstate.write_text(json.dumps({"issues": {str(n): {"title": t, "body": "b", "author": "alice", "labels": ["factory"],
    "state": "OPEN", "comments": []} for n, t in ((41, "Held, then approved"), (42, "Second in line"), (43, "Routine"),
                                                    (44, "Sent back"), (45, "Rejected while held"), (46, "Merged by hand"),
                                                    (47, "Hold off"), (48, "Bad config"))}}))
hlog.write_text("")
def hold_cfg(cfg):
    gh_cfg(cfg); cfg["spec_hold"] = True; cfg["concurrency"] = 1
h = Factory("spec-hold", hold_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(hstate), "FAKE_GH_LOG": str(hlog)})
def set_config(**keys):
    """Rewrite the factory's config.json: every `job` run reads it afresh. None drops a key."""
    h.cfg = {k: v for k, v in {**h.cfg, **keys}.items() if v is not None}
    (h.repo / "factory/config.json").write_text(json.dumps(h.cfg, indent=2))
def to_spec(issue, spec):
    """create → intake ACCEPT → spec, with the spec writer's spec.md in place."""
    jid = h.job("create", issue).stdout.strip()
    (h.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    h.bin("route", jid); h.job("advance", jid, "spec")
    (h.dir(jid) / "spec.md").write_text(spec)
    return jid
hcalls = lambda: [json.loads(l) for l in hlog.read_text().splitlines()]
hissue = lambda n: json.loads(hstate.read_text())["issues"][str(n)]
last_comment = lambda n: hissue(n)["comments"][-1]["body"]
label_calls = lambda n: [c[3:] for c in hcalls() if c[:3] == ["issue", "edit", str(n)]]
held_row = lambda n, jid: f"wait\t{n}\t{jid}\tneeds-decision\tapprove the spec or send it back with /factory"
spec_sha = lambda jid: hashlib.sha256((h.dir(jid) / "spec.md").read_bytes()).hexdigest()
stage_lines = lambda jid: [(e["from"], e["to"], e.get("feedback")) for e in
                           map(json.loads, (h.dir(jid) / "events.jsonl").read_text().splitlines()) if e["event"] == "stage"]

# ---- A flagged spec parks, and a parked job holds no slot (concurrency 1).
j41 = to_spec("41", FLAGGED)
r = h.job("advance", j41, "build", ok=False)
check("hold on, flagged spec: build refuses and points at needs-decision",
      r.returncode != 0 and f"advance {j41} needs-decision" in r.stderr and h.state(j41)["stage"] == "spec"
      and not (h.dir(j41) / "round-1").exists(), r.stderr)
r = h.job("advance", j41, "needs-decision")
s = h.state(j41)
check("hold on, flagged spec: parks in needs-decision, no round started, no approval on record",
      r.stdout == f"{j41}: needs-decision (round 0)\n" and s["stage"] == "needs-decision" and s["round"] == 0 and s["ended"]
      and not (h.dir(j41) / "round-1").exists() and "spec_approval" not in s, (r.stdout, s))
body = last_comment(41)
check("parked: the ticket gets the decisions verbatim, and is told its comments don't approve the spec",
      body.startswith(f"<!-- factory -->\n### Factory: the spec needs your decision\n\n{DECISION}\n\n")
      and "approves the spec or sends it back" in body and "`/factory`" in body
      and "Comments on this ticket don't approve it" in body and "CSV, since" not in body, body)
check("parked: the ticket is labeled factory:needs-decision", label_calls(41) == [["--add-label", NEEDS_DECISION]]
      and NEEDS_DECISION in hissue(41)["labels"], label_calls(41))
r = h.job("queue")
check("parked: queue shows a wait row, never resume or hold", held_row(41, j41) in r.stdout.splitlines()
      and "resume\t41\t" not in r.stdout and "hold\t41\t" not in r.stdout, r.stdout)
r1, r2 = h.job("advance", j41, "build", ok=False), h.job("advance", j41, "spec", ok=False)
check("parked: plain advance refuses both ways out, naming approve-spec and job feedback",
      r1.returncode != 0 and "approve-spec" in r1.stderr and r2.returncode != 0 and "job feedback" in r2.stderr
      and h.state(j41)["stage"] == "needs-decision", (r1.stderr, r2.stderr))
j42 = h.job("create", "42", ok=False).stdout.strip()
check("slots: a parked job holds none, so a second issue starts at concurrency 1",
      j42 and h.state(j42)["stage"] == "intake", j42)
r1, r2 = h.job("approve-spec", j41, ok=False), h.job("feedback", j41, stdin="Make it paid.\n", ok=False)
s = h.state(j41)
check("slots: with the slot taken, approve-spec and feedback refuse and the job stays parked, untouched",
      all(r.returncode != 0 and f"concurrency 1 reached; running: {j42}" in r.stderr for r in (r1, r2))
      and s["stage"] == "needs-decision" and "spec_approval" not in s and (h.dir(j41) / "spec.md").exists()
      and not list(h.dir(j41).glob("feedback-*.md")) and not list(h.dir(j41).glob("spec-*.md"))
      and NEEDS_DECISION in hissue(41)["labels"], (r1.stderr, r2.stderr, s))
r = h.job("queue")
check("slots: a fresh job queue still shows the parked job as wait, and the running one as resume",
      held_row(41, j41) in r.stdout.splitlines() and f"resume\t42\t{j42}\tintake" in r.stdout, r.stdout)
(h.dir(j42) / "intake.md").write_text("DECISION: REJECT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- no\n")
h.job("advance", j42, "rejected")  # the slot frees

# ---- Approving: only `job approve-spec`, which records who approved which spec.md.
r = h.job("approve-spec", j41)
s, sha = h.state(j41), spec_sha(j41)
check("approve-spec, once a slot is free: build, round 1", r.stdout == f"{j41}: spec approved, build (round 1)\n"
      and s["stage"] == "build" and s["round"] == 1 and s["ended"] is None and (h.dir(j41) / "round-1").is_dir(), (r.stdout, s))
a = s.get("spec_approval") or {}
check("approve-spec: job.json records the operator, the time and spec.md's sha256",
      set(a) == {"by", "at", "sha256"} and a["by"] == "operator" and re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", a["at"])
      and re.fullmatch(r"[0-9a-f]{64}", a["sha256"]) and a["sha256"] == sha, a)
body = last_comment(41)
check("approve-spec: the label comes off, and the ticket says who approved which spec",
      label_calls(41)[-1] == ["--remove-label", NEEDS_DECISION] and NEEDS_DECISION not in hissue(41)["labels"]
      and body.startswith("<!-- factory -->\n### Factory: spec approved") and "@operator" in body and sha[:12] in body
      and sha[:13] not in body, (label_calls(41), body))
r = h.job("approve-spec", j41, ok=False)
check("approve-spec refuses a job that isn't held", r.returncode != 0 and "is in build, not needs-decision" in r.stderr, r.stderr)

# ---- The approver's line: the approval counts only while spec.md is the file that was approved.
saved = (h.dir(j41) / "job.json").read_bytes()
r = h.job("spec-approval", j41)
check("spec-approval: valid right after approve-spec", r.stdout ==
      f"Spec approval: valid. @operator approved spec.md (sha256 {sha[:12]}) at {a['at']}; its Decisions needed are settled.\n", r.stdout)
with (h.dir(j41) / "spec.md").open("a") as spec:
    spec.write("\n2. **Refunds.** Assumed: none.\n")
r1 = h.job("spec-approval", j41)
(h.dir(j41) / "spec.md").rename(h.dir(j41) / "spec.md.gone")
r2 = h.job("spec-approval", j41)
(h.dir(j41) / "spec.md.gone").rename(h.dir(j41) / "spec.md")
stale = f"Spec approval: stale. spec.md changed after @operator approved it at {a['at']}.\n"
check("spec-approval: stale once spec.md changes, or is gone", r1.stdout == stale and r2.stdout == stale, (r1.stdout, r2.stdout))
check("spec-approval: exits 0 and leaves job.json as it was", r.returncode == r1.returncode == r2.returncode == 0
      and (h.dir(j41) / "job.json").read_bytes() == saved)

# ---- A routine spec goes straight to build, as with the hold off. An empty section is routine too.
set_config(concurrency=50)
j43 = to_spec("43", ROUTINE)
r = h.job("advance", j43, "needs-decision", ok=False)
check("hold on, routine spec: needs-decision refuses, saying spec.md lists no decisions",
      r.returncode != 0 and "spec.md lists no decisions; advance to build" in r.stderr and h.state(j43)["stage"] == "spec", r.stderr)
(h.dir(j43) / "spec.md").write_text(ROUTINE + "\n## Decisions needed\n\n## Out of scope\nNothing.\n")
r1 = h.job("advance", j43, "needs-decision", ok=False)
r = h.job("advance", j43, "build")
s = h.state(j43)
check("hold on, routine spec: build, round 1, exactly as with the hold off; nothing on the ticket",
      r1.returncode != 0 and r.stdout == f"{j43}: build (round 1)\n" and s["stage"] == "build" and s["round"] == 1
      and (h.dir(j43) / "round-1").is_dir() and "spec_approval" not in s and not label_calls(43)
      and "needs your decision" not in last_comment(43), (r.stdout, s, label_calls(43)))
r = h.job("spec-approval", j43)
check("spec-approval: none for a job that was never held", r.returncode == 0 and r.stdout == "Spec approval: none.\n", r.stdout)

# ---- Sending a held spec back: `job feedback`, by hand or from the ticket. Never an approval.
j44 = to_spec("44", FLAGGED)
h.job("advance", j44, "needs-decision")
d44, parked = h.dir(j44), (h.dir(j44) / "spec.md").read_text()
r = h.job("feedback", j44, stdin="Make it paid.\n")
s, fb = h.state(j44), (d44 / "feedback-1.md").read_text()
check("send back: feedback-1.md with the operator's words, back to the spec writer",
      r.stdout == f"{j44}: feedback-1.md, back to the spec writer\n" and fb.startswith("# Feedback 1\n\nFrom @operator after the spec was held for a decision.")
      and "Make it paid." in fb and s["stage"] == "spec" and s["round"] == 0 and s["ended"] is None
      and not (d44 / "round-1").exists(), (r.stdout, fb, s))
check("send back: the spec the operator saw is kept as spec-1.md, spec.md is gone, the label comes off",
      (d44 / "spec-1.md").read_text() == parked and not (d44 / "spec.md").exists()
      and label_calls(44)[-1] == ["--remove-label", NEEDS_DECISION] and NEEDS_DECISION not in hissue(44)["labels"], label_calls(44))
check("send back: the event log names the feedback file on the move back to spec",
      stage_lines(j44)[-2:] == [("spec", "needs-decision", None), ("needs-decision", "spec", "feedback-1.md")], stage_lines(j44))
r, q = h.job("advance", j44, "build", ok=False), h.job("queue")
check("sent back: the job resumes at spec, and can't build until a new spec.md is written",
      r.returncode != 0 and "spec.md doesn't exist" in r.stderr and f"resume\t44\t{j44}\tspec" in q.stdout, (r.stderr, q.stdout))
(d44 / "spec.md").write_text(FLAGGED.replace("Assumed: free", "Assumed: paid, 5 a month"))  # revised, and still asks
r = h.job("advance", j44, "build", ok=False)
h.job("advance", j44, "needs-decision")
check("a revised spec that still lists decisions parks again, with the new decisions on the ticket",
      r.returncode != 0 and f"advance {j44} needs-decision" in r.stderr and h.state(j44)["stage"] == "needs-decision"
      and "Assumed: paid, 5 a month" in last_comment(44) and NEEDS_DECISION in hissue(44)["labels"], (r.stderr, last_comment(44)))
r = h.job("advance", j44, "spec", ok=False)
check("parked again: plain advance to spec refuses without new feedback", r.returncode != 0 and "job feedback" in r.stderr
      and h.state(j44)["stage"] == "needs-decision" and (d44 / "spec.md").exists(), r.stderr)
st = json.loads(hstate.read_text())
st["issues"]["44"]["comments"].append({"author": {"login": "alice"}, "body": "Approved. Free for now, go ahead.", "createdAt": "2026-11-28T00:00:00Z"})
hstate.write_text(json.dumps(st))
r = h.job("queue")
check("a comment on the ticket never approves a held spec: still a wait row", held_row(44, j44) in r.stdout.splitlines()
      and h.state(j44)["stage"] == "needs-decision", r.stdout)
r = h.job("feedback", j44, "--from-issue")
s, fb = h.state(j44), (d44 / "feedback-2.md").read_text()
check("send back from the ticket: feedback-2.md quotes the comment, spec-2.md kept, back to spec, no approval",
      r.stdout == f"{j44}: feedback-2.md, back to the spec writer\n" and fb.startswith("# Feedback 2 (from the ticket)")
      and "> Approved. Free for now, go ahead." in fb and "after the spec was held for a decision" in fb
      and "Assumed: paid, 5 a month" in (d44 / "spec-2.md").read_text() and (d44 / "spec-1.md").read_text() == parked
      and not (d44 / "spec.md").exists() and s["stage"] == "spec" and "spec_approval" not in s, (r.stdout, fb, s))
(d44 / "spec.md").write_text(ROUTINE)  # the answer is in the requirements now: nothing left to decide
r = h.job("advance", j44, "build")
s = h.state(j44)
check("a routine revision goes to build, round 1, with no approval on record",
      r.stdout == f"{j44}: build (round 1)\n" and s["stage"] == "build" and s["round"] == 1 and "spec_approval" not in s
      and h.job("spec-approval", j44).stdout == "Spec approval: none.\n", (r.stdout, s))

# ---- A held job can be rejected, or marked merged by hand, like any waiting job.
j45 = to_spec("45", FLAGGED)
h.job("advance", j45, "needs-decision")
r = h.job("reject", j45, stdin="No.\n")
check("reject while held: rejected, the queue label and factory:needs-decision both come off, the worktree goes",
      h.state(j45)["stage"] == "rejected" and label_calls(45)[-1] == ["--remove-label", f"factory,{NEEDS_DECISION}"]
      and hissue(45)["labels"] == [] and "By @operator while the job was needs-decision." in (h.dir(j45) / "rejection.md").read_text()
      and last_comment(45).startswith("<!-- factory -->\n### Factory: rejected") and last_comment(45).endswith("No.")
      and not Path(h.state(j45)["worktree"]).exists(), (h.state(j45)["stage"], label_calls(45), hissue(45)["labels"], last_comment(45)))
j46 = to_spec("46", FLAGGED)
h.job("advance", j46, "needs-decision")
r = h.job("merged", j46)
check("merged by hand while held: merged, and the label comes off", h.state(j46)["stage"] == "merged"
      and NEEDS_DECISION not in hissue(46)["labels"], (h.state(j46)["stage"], hissue(46)["labels"], r.stderr))
r1, r2 = h.job("feedback", j43, stdin="x\n", ok=False), h.job("reject", j43, stdin="x\n", ok=False)
check("feedback and reject name needs-decision among the stages they take",
      "not needs-decision, needs-human or handoff" in r1.stderr and "not needs-info, needs-decision, needs-human, handoff or parked" in r2.stderr,
      (r1.stderr, r2.stderr))

# ---- The hold off (the default): a flagged spec builds as it always did.
j47, j48 = to_spec("47", FLAGGED), to_spec("48", FLAGGED)
set_config(spec_hold=False)
r1 = h.job("advance", j47, "needs-decision", ok=False)
set_config(spec_hold=None)  # no key at all, as in an install that never heard of it
r2 = h.job("advance", j47, "needs-decision", ok=False)
check("hold off (false, or no key): needs-decision refuses, saying spec_hold is off",
      all(r.returncode != 0 and "spec_hold is off" in r.stderr for r in (r1, r2)) and h.state(j47)["stage"] == "spec", (r1.stderr, r2.stderr))
r = h.job("advance", j47, "build")
s = h.state(j47)
check("hold off, flagged spec: build, round 1, no new job.json key, nothing new on the ticket",
      r.stdout == f"{j47}: build (round 1)\n" and s["stage"] == "build" and s["round"] == 1 and (h.dir(j47) / "round-1").is_dir()
      and "spec_approval" not in s and not label_calls(47) and "needs your decision" not in last_comment(47), (r.stdout, s))

# ---- Anything but true or false is an error, not a hold that is silently off.
set_config(spec_hold="yes")
r1, r2 = h.job("advance", j48, "build", ok=False), h.job("advance", j48, "needs-decision", ok=False)
check("a non-boolean spec_hold: both moves out of spec fail with one line naming spec_hold",
      all(r.returncode != 0 and r.stderr == 'job: config.json spec_hold must be true or false, not "yes"\n' for r in (r1, r2))
      and h.state(j48)["stage"] == "spec" and not (h.dir(j48) / "round-1").exists(), (r1.stderr, r2.stderr))
r = h.job("--help")
check("usage lists approve-spec, spec-approval, and feedback for needs-decision",
      "job approve-spec <job>" in r.stdout and "job spec-approval <job>" in r.stdout and "job advance <job> needs-decision" in r.stdout
      and "needs-decision → spec" in r.stdout and "needs-info, needs-decision, needs-human, handoff or parked → rejected" in r.stdout, r.stdout)

check.finish()
