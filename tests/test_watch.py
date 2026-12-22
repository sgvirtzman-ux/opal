"""`job queue --peek` and `job watch`, the queue read while agents run. `--peek`
prints what `--startable` would act on (`merged?` and `closed?` rows for its
moves and for running jobs whose issue left the queue, then the same `new` and
replied `resume` rows) and changes nothing: no file under factory/jobs, no
tracker or code-host write, no job lock. `job watch` runs it in a fresh process
every poll and exits with its rows, with `WATCH: IDLE`, or after 3 failed polls;
with `--idle` it runs for `queue_idle_watch_max_seconds`, through failed polls.
On GitHub (fake `gh`), Jira in git mode (fake Jira) and a workspace of two repos."""
import json, os, shutil, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, FAKE_BIN, REPO, Checks, minimal_path, workdir
import fake_jira as fj
from pipeline import Factory

check = Checks()
GIT = ["git", "-c", "user.name=t", "-c", "user.email=t@t", "-c", "init.defaultBranch=main"]


def to_build(f, issue, title, filename):
    """create → intake ACCEPT → spec → build, with a commit pushed and build.md READY. Returns the job id."""
    jid = f.job("create", issue).stdout.strip()
    accept(f, jid)
    f.job("advance", jid, "spec")
    (f.dir(jid) / "spec.md").write_text(f"# {title}\n\n> Issue: x\n", encoding="utf-8")
    f.job("advance", jid, "build")
    f.commit_and_push(jid, filename, "first\n")
    (f.dir(jid) / "build.md").write_text(f"STATUS: READY\n\n# Build: {title}\n\n## Summary\n- adds {filename}\n\n## Log\n",
                                         encoding="utf-8")
    return jid


def accept(f, jid):
    (f.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                          "## Summary\n- ok\n\n## Scope\nDo it.\n", encoding="utf-8")
    f.bin("route", jid)


def set_config(root, **keys):
    """Set keys in the fixture's config.json; a value of None takes the key out."""
    path = root / "factory/config.json"
    cfg = json.loads(path.read_text(encoding="utf-8"))
    for k, v in keys.items():
        if v is None:
            cfg.pop(k, None)
        else:
            cfg[k] = v
    path.write_text(json.dumps(cfg, indent=2), encoding="utf-8")


def snapshot(jobs):
    """Every path under factory/jobs, with each file's bytes and mtime_ns."""
    return {str(p.relative_to(jobs)): (p.read_bytes(), p.stat().st_mtime_ns) if p.is_file() else None
            for p in sorted(jobs.rglob("*"))}


def refs(bare):
    return subprocess.run(GIT + ["for-each-ref"], cwd=bare, capture_output=True, text=True, encoding="utf-8",
                          check=True).stdout


def lines(out):
    return out.splitlines(keepends=True)


def agrees(peek, startable, left=()):
    """--peek's rows after its merged?/closed? rows are --startable's after its moved rows, and the
    merged?/closed? rows' issues are the moved rows' issues plus `left` (running jobs whose issue left
    the queue)."""
    pk = [l.split("\t") for l in peek.splitlines()]
    st = [l.split("\t") for l in startable.splitlines()]
    reported = [r for r in pk if r[0] in {"merged?", "closed?"}]
    moved = [r for r in st if r[0] == "moved"]
    return ([r for r in pk if r not in reported] == [r for r in st if r not in moved]
            and sorted(r[1] for r in reported) == sorted([r[1] for r in moved] + list(left)))


def watch(root, env, *args, poll="0.3", timeout=60):
    """Run `job watch` to its end: (result, seconds it took)."""
    t = time.monotonic()
    r = subprocess.run([str(root / "factory/bin/job"), "watch", *args], capture_output=True, text=True,
                       encoding="utf-8", env=dict(env, **({"FACTORY_TEST_POLL_SECONDS": poll} if poll else {})),
                       timeout=timeout)
    return r, time.monotonic() - t


def start_watch(root, env, *args, poll="0.3"):
    return subprocess.Popen([str(root / "factory/bin/job"), "watch", *args], stdout=subprocess.PIPE,
                            stderr=subprocess.PIPE, text=True, encoding="utf-8",
                            env=dict(env, FACTORY_TEST_POLL_SECONDS=poll))


def hold_lock(path):
    """A process holding a job's lock the way load() does (open "w", flock) until killed."""
    p = subprocess.Popen([sys.executable, "-c", "import fcntl, sys, time\n"
                          "f = open(sys.argv[1], 'w', encoding='utf-8'); fcntl.flock(f, fcntl.LOCK_EX)\n"
                          "print('locked', flush=True); time.sleep(600)\n", str(path)],
                         stdout=subprocess.PIPE, text=True, encoding="utf-8")
    assert p.stdout.readline().strip() == "locked"
    return p


def worktree_heads(f, jids):
    return {j: f.git("rev-parse", "HEAD", cwd=f.state(j)["worktree"]).strip() for j in jids
            if f.state(j).get("worktree") and Path(f.state(j)["worktree"]).exists()}


# ================= GitHub Issues + PRs ==================
print("--- GitHub Issues + PRs")
def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 2
ghdir = workdir("fake-gh-watch"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {"51": {"title": "First job", "body": "b", "author": "alice",
                                                "labels": ["factory"], "state": "OPEN", "comments": []}}}),
                  encoding="utf-8")
glog.write_text("", encoding="utf-8")
g = Factory("watch-github", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                     "FAKE_GH_STATE": str(gstate), "FAKE_GH_LOG": str(glog)})
gjobs = g.repo / "factory/jobs"
def gh_edit(change):
    st = json.loads(gstate.read_text(encoding="utf-8"))
    change(st)
    gstate.write_text(json.dumps(st), encoding="utf-8")
def gh_issue(n, title):
    gh_edit(lambda st: st["issues"].update({n: {"title": title, "body": "b", "author": "alice", "labels": ["factory"],
                                                "state": "OPEN", "comments": []}}))
def set_pr(jid, **keys):
    gh_edit(lambda st: st["prs"][str(g.state(jid)["pr"])].update(keys))
def gh_calls():
    return [json.loads(l) for l in glog.read_text(encoding="utf-8").splitlines()]
gq = lambda *a: g.job(*a, ok=False)

# Arguments.
for bad in (["queue", "--peek", "--startable"], ["queue", "--startable", "--peek"], ["queue", "--peek", "extra"],
            ["watch", "extra"], ["watch", "--ignore"], ["watch", "--ignore", "a", "b"], ["watch", "--idle", "extra"],
            ["watch", "--idle", "--ignore"], ["watch", "--ignore", "a", "--idle"], ["watch", "--idle", "--idle"]):
    r = gq(*bad)
    check(f"{' '.join(bad)}: refused with bad arguments", r.returncode != 0 and "bad arguments" in r.stderr
          and not r.stdout, (r.returncode, r.stdout, r.stderr[:200]))
r = g.job("--help")
check("--help lists `job queue --peek` and `job watch [--idle] [--ignore <ids>]`",
      "\n  job queue --peek " in r.stdout and "\n  job watch [--idle] [--ignore <ids>]\n" in r.stdout, r.stdout[:1500])

ja = to_build(g, "51", "First job", "a.txt")
g.job("advance", ja, "gate")
pr_a = g.state(ja)["pr"]

# (a) A ticket labeled while the watcher runs, with a slot free: it exits 0 printing that `new` row only.
set_config(g.repo, queue_watch_max_seconds=30)
w = start_watch(g.repo, g.env)
time.sleep(1.5)
running_before = w.poll() is None
gh_issue("52", "Late ticket")
out, err = w.communicate(timeout=30)
check("watch (a): quiet while there's nothing to do, then exits 0 printing only the new ticket's row",
      running_before and w.returncode == 0 and out == "new\t52\t-\t-\tLate ticket\n", (running_before, w.returncode, out, err))

p, s = gq("queue", "--peek"), gq("queue", "--startable")
check("peek = startable: a free slot and a new ticket", p.returncode == 0 and p.stdout == "new\t52\t-\t-\tLate ticket\n"
      and agrees(p.stdout, s.stdout), (p.stdout, s.stdout))

# (b) The same ticket in --ignore: WATCH: IDLE after queue_watch_max_seconds, not before.
set_config(g.repo, queue_watch_max_seconds=3)
r, took = watch(g.repo, g.env, "--ignore", " 7, 52 ")
check("watch (b): an ignored ticket doesn't wake it: WATCH: IDLE and exit 0 after queue_watch_max_seconds",
      r.returncode == 0 and r.stdout == "WATCH: IDLE\n" and 3 <= took <= 6, (r.returncode, r.stdout, r.stderr, took))
r, took = watch(g.repo, g.env, "--ignore", "")
check("watch: an empty --ignore ignores nothing", r.returncode == 0 and r.stdout == "new\t52\t-\t-\tLate ticket\n",
      (r.returncode, r.stdout, r.stderr))

# (c) One failed poll, then good ones: one line on stderr, and the watcher goes on.
gh_edit(lambda st: st.update(pr_view_fail_count=1))
r, took = watch(g.repo, g.env, "--ignore", "52")
fails = [l for l in r.stderr.splitlines() if "poll failed" in l]
check("watch (c): one failed poll leaves one `poll failed (1 of 3)` line, and the watcher ends normally",
      r.returncode == 0 and r.stdout == "WATCH: IDLE\n" and len(fails) == 1
      and fails[0].startswith("job: watch: poll failed (1 of 3): ") and "fake gh: timed out" in fails[0],
      (r.returncode, r.stdout, r.stderr))

# (d) Three failed polls in a row: exit 1 with the fake's error.
gh_edit(lambda st: st.update(pr_view_fails=[pr_a]))
set_config(g.repo, queue_watch_max_seconds=60)
r, took = watch(g.repo, g.env, "--ignore", "52")
check("watch (d): three failed polls in a row exit 1 with `3 polls failed in a row` and the error",
      r.returncode == 1 and r.stdout == "" and "job: watch: 3 polls failed in a row: " in r.stderr
      and "fake gh: timed out" in r.stderr.splitlines()[-1] and "poll failed (2 of 3)" in r.stderr and took < 30,
      (r.returncode, r.stdout, r.stderr, took))
gh_edit(lambda st: st.pop("pr_view_fails"))

# (e) Bad settings are refused before the first poll.
for key, value in (("queue_poll_seconds", 10), ("queue_poll_seconds", "60"), ("queue_poll_seconds", True),
                   ("queue_poll_seconds", 0), ("queue_watch_max_seconds", 0), ("queue_watch_max_seconds", 7000)):
    set_config(g.repo, **{"queue_watch_max_seconds": None, key: value})
    r, took = watch(g.repo, g.env, poll=None, timeout=30)
    check(f"watch (e): config.json {key} {json.dumps(value)} is refused at once",
          r.returncode != 0 and f"config.json {key} must be" in r.stderr and f"not {json.dumps(value)}" in r.stderr
          and not r.stdout and took < 5, (r.returncode, r.stdout, r.stderr, took))
    set_config(g.repo, **{key: None})

# --idle: its own time limit, and failed polls don't end it.
IDLE_MAX = "queue_idle_watch_max_seconds"
set_config(g.repo, queue_watch_max_seconds=1, **{IDLE_MAX: 3})
r, took = watch(g.repo, g.env, "--idle", "--ignore", "52")
check("watch --idle: WATCH: IDLE after queue_idle_watch_max_seconds, not queue_watch_max_seconds",
      r.returncode == 0 and r.stdout == "WATCH: IDLE\n" and 3 <= took <= 6, (r.returncode, r.stdout, r.stderr, took))
set_config(g.repo, queue_watch_max_seconds=None, concurrency=3, **{IDLE_MAX: 30})  # a slot besides the ignored 52's
w = start_watch(g.repo, g.env, "--idle", "--ignore", "52")
time.sleep(1.5)
running_before = w.poll() is None
gh_issue("58", "Labeled while idle")
out, err = w.communicate(timeout=30)
check("watch --idle: exits 0 with the `new` row for a ticket labeled while it runs",
      running_before and w.returncode == 0 and out == "new\t58\t-\t-\tLabeled while idle\n", (running_before, w.returncode, out, err))
gh_edit(lambda st: st.update(pr_view_fails=[pr_a]))
reads = lambda: sum(c[:2] == ["pr", "view"] for c in gh_calls())  # the call that fails
before = reads()
w = start_watch(g.repo, g.env, "--idle", "--ignore", "52")
t = time.monotonic()
while reads() - before < 5 and time.monotonic() - t < 20:
    time.sleep(0.1)
running_before = w.poll() is None and reads() - before >= 5
gh_edit(lambda st: st.pop("pr_view_fails"))
out, err = w.communicate(timeout=30)
check("watch --idle: still running after more than three failed polls, prints three `poll failed` lines, and the new "
      "ticket's row once polls work", running_before and w.returncode == 0 and err.count("poll failed") == 3
      and out == "new\t58\t-\t-\tLabeled while idle\n", (running_before, w.returncode, out, err))
gh_edit(lambda st: st.update(pr_view_fails=[pr_a]))
set_config(g.repo, **{IDLE_MAX: 6})
r, took = watch(g.repo, g.env, "--idle")
check("watch --idle: every poll failed: exit 1 with the error at the deadline, not before",
      r.returncode == 1 and r.stdout == "" and "polls failed" in r.stderr.splitlines()[-1]
      and "fake gh: timed out" in r.stderr.splitlines()[-1] and 6 <= took <= 12, (r.returncode, r.stdout, r.stderr, took))
gh_edit(lambda st: (st.pop("pr_view_fails"), st["issues"].pop("58")))
set_config(g.repo, concurrency=2)
for value in (0, 7000, "60", True):
    set_config(g.repo, **{IDLE_MAX: value})
    r, took = watch(g.repo, g.env, "--idle", poll=None, timeout=30)
    check(f"watch --idle: config.json {IDLE_MAX} {json.dumps(value)} is refused at once",
          r.returncode != 0 and f"config.json {IDLE_MAX} must be" in r.stderr and f"not {json.dumps(value)}" in r.stderr
          and not r.stdout and took < 5, (r.returncode, r.stdout, r.stderr, took))
set_config(g.repo, **{IDLE_MAX: 6600})
r, took = watch(g.repo, g.env, "--idle")
check(f"watch --idle: {IDLE_MAX} 6600 is accepted", r.returncode == 0 and r.stdout == "new\t52\t-\t-\tLate ticket\n",
      (r.returncode, r.stdout, r.stderr))
set_config(g.repo, **{IDLE_MAX: None})

# `job advance` and `job sync` never wait on a running watcher.
jb = g.job("create", "52").stdout.strip()
set_config(g.repo, queue_watch_max_seconds=8)
polls = lambda: sum(c[:2] == ["issue", "list"] for c in gh_calls())
before = polls()
w = start_watch(g.repo, g.env, "--ignore", "51,52", poll="0.5")
accept(g, jb)
t = time.monotonic()
a = subprocess.run([str(g.repo / "factory/bin/job"), "advance", jb, "spec"], capture_output=True, text=True,
                   encoding="utf-8", env=g.env, timeout=20)
advanced = (a.returncode == 0, time.monotonic() - t, w.poll() is None)
synced = []
while polls() - before < 3 and time.monotonic() - t < 7:
    s0 = time.monotonic()
    r = subprocess.run([str(g.repo / "factory/bin/job"), "sync", jb], capture_output=True, text=True,
                       encoding="utf-8", env=g.env, timeout=20)
    synced.append((r.returncode == 0, time.monotonic() - s0, w.poll() is None))
done = polls() - before
alive = w.poll() is None
out, err = w.communicate(timeout=30)
check("watch: `job advance` completes while the watcher runs", advanced[0] and advanced[1] < 5 and advanced[2],
      (advanced, a.stderr))
check("watch: `job sync` completes, again and again, while the watcher runs",
      synced and all(ok and took < 5 and on for ok, took, on in synced), synced)
check("watch: the watcher is still running after at least 3 polls, then ends with WATCH: IDLE",
      done >= 3 and alive and w.returncode == 0 and out == "WATCH: IDLE\n", (done, alive, w.returncode, out, err))
check("watch: the job moved", g.state(jb)["stage"] == "spec", g.state(jb)["stage"])

# Every slot busy: --peek prints nothing for a new ticket, and the watcher stays quiet.
gh_issue("53", "Waits for a slot")
p, s = gq("queue", "--peek"), gq("queue", "--startable")
check("peek = startable: every slot busy, both print nothing", p.returncode == 0 and p.stdout == "" and s.stdout == "",
      (p.stdout, p.stderr, s.stdout))
check("every slot busy: plain queue holds the ticket", "hold\t53\t-\t-\tconcurrency 2 reached" in gq("queue").stdout)
set_config(g.repo, queue_watch_max_seconds=2)
r, took = watch(g.repo, g.env)
check("watch: every slot busy, a new ticket doesn't wake it: WATCH: IDLE", r.returncode == 0 and r.stdout == "WATCH: IDLE\n",
      (r.returncode, r.stdout, r.stderr))

# A PR merged by hand while its job is in gate.
set_pr(ja, state="MERGED")
want = f"merged?\t51\t{ja}\tgate\tPR #{pr_a} merged outside the factory\nnew\t53\t-\t-\tWaits for a slot\n"
set_config(g.repo, queue_watch_max_seconds=30)
r, took = watch(g.repo, g.env)
check("watch: a PR merged by hand during gate wakes it with the `merged?` row, and the ticket its slot frees",
      r.returncode == 0 and r.stdout == want, (r.returncode, r.stdout, r.stderr))

# No job locks: --peek finishes while another process holds a job's lock; plain queue waits on it.
expected = gq("queue", "--peek").stdout
holder = hold_lock(g.dir(jb) / ".lock")
try:
    t = time.monotonic()
    p = subprocess.run([str(g.repo / "factory/bin/job"), "queue", "--peek"], capture_output=True, text=True,
                       encoding="utf-8", env=g.env, timeout=10)
    check("peek: finishes within 10 seconds while a job's lock is held, and prints its rows",
          p.returncode == 0 and p.stdout == expected == want and time.monotonic() - t < 10, (p.stdout, p.stderr))
    q = subprocess.Popen([str(g.repo / "factory/bin/job"), "queue"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                         env=g.env)
    time.sleep(3)
    check("plain queue under the same lock is still waiting after 3 seconds", q.poll() is None, q.returncode)
    q.kill(); q.wait()
finally:
    holder.kill(); holder.wait()

# --peek changes nothing: factory/jobs, the fake gh's state and the origin's refs.
jobs0, state0, refs0, calls0 = snapshot(gjobs), gstate.read_bytes(), refs(g.origin), len(gh_calls())
p = gq("queue", "--peek")
check("peek (GitHub): the `merged?` row for the hand-merged job, then the held ticket's `new` row",
      p.returncode == 0 and p.stdout == want, (p.stdout, p.stderr))
check("peek (GitHub): every file under factory/jobs is unchanged (paths, bytes, mtime_ns)", snapshot(gjobs) == jobs0)
check("peek (GitHub): the fake gh's state and the origin's refs are unchanged",
      gstate.read_bytes() == state0 and refs(g.origin) == refs0)
WRITES = {("issue", "comment"), ("issue", "edit"), ("issue", "create"), ("issue", "close"), ("pr", "create"),
          ("pr", "ready"), ("pr", "comment"), ("pr", "merge"), ("pr", "close")}
calls = gh_calls()[calls0:]
check("peek (GitHub): every gh call it made is a read", calls and not [c for c in calls if tuple(c[:2]) in WRITES], calls)
check("peek (GitHub): the job is still in gate", g.state(ja)["stage"] == "gate", g.state(ja)["stage"])
s = gq("queue", "--startable")
check("startable after peek: `moved ... merged`, then the same `new` row",
      s.stdout == f"moved\t51\t{ja}\tmerged\tPR #{pr_a} merged outside the factory (was gate)\n"
                  "new\t53\t-\t-\tWaits for a slot\n", (s.stdout, s.stderr))
check("peek = startable: a hand-merged running job frees a slot for a held ticket", agrees(p.stdout, s.stdout))
jc = g.job("create", "53").stdout.strip()
set_config(g.repo, concurrency=10)

# closed?: a files job in handoff whose ticket closed.
gh_issue("55", "Fix bad rows")
jf = g.to_files_approved("55", "Fix bad rows", {"01-fix.sql": "UPDATE t SET v = 1 WHERE id = 2;\n"})
g.job("merge", jf)
gh_edit(lambda st: st["issues"]["55"].update(state="CLOSED"))
p = gq("queue", "--peek")
check("peek: a files job whose ticket closed is `closed? ... ticket closed after its files ran`, still in handoff",
      p.returncode == 0 and p.stdout == f"closed?\t55\t{jf}\thandoff\tticket closed after its files ran\n"
      and g.state(jf)["stage"] == "handoff", (p.stdout, p.stderr))
s = gq("queue", "--startable")
check("startable after peek: the files job moves to delivered",
      s.stdout == f"moved\t55\t{jf}\tdelivered\tticket closed after its files ran (was handoff)\n"
      and g.state(jf)["stage"] == "delivered" and agrees(p.stdout, s.stdout), (s.stdout, s.stderr))

# closed?: a running job whose issue was closed.
gh_edit(lambda st: st["issues"]["52"].update(state="CLOSED"))
p = gq("queue", "--peek")
check("peek: a running job whose issue closed is `closed? ... ticket closed; parks at its next stage boundary, ...`",
      p.returncode == 0 and p.stdout == f"closed?\t52\t{jb}\tspec\tticket closed; parks at its next stage boundary, "
                                        "or when the next /factory run starts\n",
      (p.stdout, p.stderr))
s = gq("queue", "--startable")
check("startable after peek: no row for it, and its stage is unchanged",
      s.returncode == 0 and s.stdout == "" and g.state(jb)["stage"] == "spec" and agrees(p.stdout, s.stdout, ["52"]),
      (s.stdout, s.stderr, g.state(jb)["stage"]))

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
f = Factory("watch-jira", jira_git, jenv)
fjobs = f.repo / "factory/jobs"
desc = {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "x"}]}]}
def ticket(key, title):
    I[key] = {"summary": title, "labels": ["factory"], "status": "Sprint Ready", "description": desc, "comments": []}
fq = lambda *a: f.job(*a, ok=False)
ticket("PROJ-61", "Unclear ask"); ticket("PROJ-62", "Running one")
ji = f.job("create", "PROJ-61").stdout.strip()
(f.dir(ji) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n"
                                     "## Summary\n- unclear\n\n## Questions\n1. Which one?\n", encoding="utf-8")
f.job("advance", ji, "needs-info")
jr = to_build(f, "PROJ-62", "Running one", "r.txt")
f.job("advance", jr, "gate")
ticket("PROJ-63", "New on Jira")
p, s = fq("queue", "--peek"), fq("queue", "--startable")
check("jira: peek = startable: a free slot and a new ticket",
      p.returncode == 0 and p.stdout == "new\tPROJ-63\t-\t-\tNew on Jira\n" and agrees(p.stdout, s.stdout), (p.stdout, s.stdout))

I["PROJ-61"]["comments"].append({"id": "r1", "author": fj.REPORTER, "created": "2026-11-27T02:00:00.000+0000",
    "body": {"type": "doc", "version": 1, "content": [{"type": "paragraph", "content": [{"type": "text", "text": "This one."}]}]}})
p, s = fq("queue", "--peek"), fq("queue", "--startable")
check("jira: peek = startable: a replied needs-info job and a new ticket competing for one slot",
      p.stdout == f"resume\tPROJ-61\t{ji}\tneeds-info\tauthor replied\n" and agrees(p.stdout, s.stdout), (p.stdout, s.stdout))

jn = f.job("create", "PROJ-63").stdout.strip()
ticket("PROJ-64", "Another")
p, s = fq("queue", "--peek"), fq("queue", "--startable")
check("jira: peek = startable: every slot busy", p.returncode == 0 and p.stdout == "" == s.stdout, (p.stdout, s.stdout))

branch = f.state(jr)["branch"]
f.team_merge(branch, "no-ff")
merged_row = f"merged?\tPROJ-62\t{jr}\tgate\t{branch} merged into main outside the factory\n"
set_config(f.repo, queue_watch_max_seconds=30)
r, took = watch(f.repo, f.env)
check("jira: watch wakes on the branch merged by hand during gate with its `merged?` row",
      r.returncode == 0 and r.stdout.startswith(merged_row), (r.returncode, r.stdout, r.stderr))

jobs0, issues0, log0 = snapshot(fjobs), json.dumps(I, sort_keys=True), len(fj.LOG)
refs0, heads0 = refs(f.origin), worktree_heads(f, [ji, jr, jn])
p = fq("queue", "--peek")
check("peek (Jira): `merged?` with `<branch> merged into main outside the factory`, then the replied job for the slot",
      p.returncode == 0 and p.stdout == merged_row + f"resume\tPROJ-61\t{ji}\tneeds-info\tauthor replied\n",
      (p.stdout, p.stderr))
check("peek (Jira): every file under factory/jobs is unchanged", snapshot(fjobs) == jobs0)
check("peek (Jira): the fake Jira's issues are unchanged", json.dumps(I, sort_keys=True) == issues0)
reqs = [(m, path) for m, path, _ in fj.LOG[log0:]]
check("peek (Jira): every request is a GET or the JQL search",
      reqs and all(m == "GET" or (m, path) == ("POST", "/rest/api/3/search/jql") for m, path in reqs), reqs)
check("peek (Jira): the origin's refs and every job worktree's HEAD are unchanged",
      refs(f.origin) == refs0 and worktree_heads(f, [ji, jr, jn]) == heads0 and jr in heads0, heads0)
s = fq("queue", "--startable")
check("jira: startable after peek moves the job to merged, then resumes the replied job",
      s.stdout == f"moved\tPROJ-62\t{jr}\tmerged\t{branch} merged into main outside the factory (was gate)\n"
                  f"resume\tPROJ-61\t{ji}\tneeds-info\tauthor replied\n" and f.state(jr)["stage"] == "merged"
      and agrees(p.stdout, s.stdout), (s.stdout, s.stderr))
srv.shutdown()

# ================= Workspace: Jira, two repos ==================
print("--- workspace: Jira, two repos")
srv = fj.serve(); I = fj.STATE["issues"]; I.clear()
def git(*a, cwd):
    r = subprocess.run(GIT + list(a), cwd=cwd, capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0: raise SystemExit(f"git {' '.join(a)} in {cwd}: {r.stderr}")
    return r.stdout
work = workdir("watch-workspace")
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
    git("init", "-q", cwd=r); (r / marker).write_text(name, encoding="utf-8"); (r / "README.md").write_text(name, encoding="utf-8")
    git("add", "-A", cwd=r); git("commit", "-qm", "init", cwd=r)
    git("remote", "add", "origin", str(origin), cwd=r); git("push", "-q", "origin", "main", cwd=r)
    (wsroot / f"factory/checks/{name}.sh").write_text(f"#!/usr/bin/env bash\nset -euo pipefail\ntest -f {marker}\n",
                                                      encoding="utf-8")
cfg = json.loads((wsroot / "factory/config.json").read_text(encoding="utf-8"))
cfg["tracker"] = {"type": "jira", "site": f"http://127.0.0.1:{srv.server_port}", "project": "PROJ",
                  "ready_status": "Sprint Ready", "start_status": "In Progress", "merged_status": "QA Ready"}
cfg["codehost"] = {"type": "git"}
cfg["concurrency"] = 3
cfg["repos"] = {n: {"description": f"the {n} service", "codehost": {"type": "git"}} for n in REPOS}
(wsroot / "factory/config.json").write_text(json.dumps(cfg, indent=2), encoding="utf-8")
env = dict(BASE_ENV, JIRA_EMAIL="bot@example.com", JIRA_API_TOKEN="secret-token", NO_PROXY="127.0.0.1",
           no_proxy="127.0.0.1", CLAUDE_CONFIG_DIR=str(work / "cfg"), PATH=minimal_path())
def wjob(*a, ok=True):
    r = subprocess.run([str(wsroot / "factory/bin/job"), *a], capture_output=True, text=True, encoding="utf-8", env=env)
    if ok and r.returncode != 0: raise SystemExit(f"FAILED job {' '.join(a)}:\n{r.stdout}{r.stderr}")
    return r
def st(jid): return json.loads((wsroot / "factory/jobs" / jid / "job.json").read_text(encoding="utf-8"))
def jd(jid): return wsroot / "factory/jobs" / jid
def ws_build(issue, repo, filename):
    """create → intake ACCEPT in <repo> → spec → build (commit pushed) → gate. Returns the job id."""
    jid = wjob("create", issue).stdout.strip()
    (jd(jid) / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\nREPO: {repo}\n\n"
                                       "## Summary\n- ok\n\n## Scope\nDo it.\n", encoding="utf-8")
    r = subprocess.run([str(wsroot / "factory/bin/route"), jid], capture_output=True, text=True, encoding="utf-8", env=env)
    assert r.returncode == 0, r.stderr
    wjob("advance", jid, "spec")
    (jd(jid) / "spec.md").write_text(f"# Change {filename}\n", encoding="utf-8"); wjob("advance", jid, "build")
    wt = Path(st(jid)["worktree"]); (wt / filename).write_text("x\n", encoding="utf-8")
    git("add", filename, cwd=wt); git("commit", "-qm", f"add {filename}", cwd=wt); git("push", "-q", "-u", "origin", st(jid)["branch"], cwd=wt)
    (jd(jid) / "build.md").write_text(f"STATUS: READY\n\n## Summary\n- adds {filename}\n", encoding="utf-8")
    wjob("advance", jid, "gate")
    return jid

ticket("PROJ-71", "Work in repo a"); ticket("PROJ-72", "Work for repo b")
wa, wb = ws_build("PROJ-71", "repo-a", "wa.txt"), ws_build("PROJ-72", "repo-b", "wb.txt")
p = wjob("queue", "--peek", ok=False)
check("workspace: two jobs running in two repos, nothing to report", p.returncode == 0 and p.stdout == "", (p.stdout, p.stderr))
team = work / "team-a"
git("clone", "-q", str(work / "hosted/repo-a.git"), str(team), cwd=work)
wa_branch = st(wa)["branch"]
git("merge", "-q", "--no-ff", "-m", "Merged by hand", f"origin/{wa_branch}", cwd=team)
git("push", "-q", "origin", "main", cwd=team)
p = wjob("queue", "--peek", ok=False)
check("workspace: peek reports `merged?` only for the job whose repo merged it; the other repo's job doesn't appear",
      p.returncode == 0 and p.stdout == f"merged?\tPROJ-71\t{wa}\tgate\t{wa_branch} merged into main outside the factory\n"
      and st(wa)["stage"] == "gate" and st(wb)["stage"] == "gate", (p.stdout, p.stderr))
s = wjob("queue", "--startable", ok=False)
check("workspace: startable after peek moves it", s.stdout.startswith(f"moved\tPROJ-71\t{wa}\tmerged\t")
      and st(wa)["stage"] == "merged" and agrees(p.stdout, s.stdout), (s.stdout, s.stderr))
srv.shutdown()

check.finish()
