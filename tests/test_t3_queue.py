"""The queue in a T3 run: what `job queue` offers a T3 coordinator while its children work, that following a `resume`
line for a job at work starts nothing, the limits on jobs (`concurrency`) and tasks (`t3_max_tasks`), a freed slot, an
author's reply, `--park` beside a working child, and `job watch` as the thread that holds the lease. GitHub issues (fake `gh`), git mode."""
import json, os, re, subprocess, sys, time
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import REPO, Checks
from t3_support import COORD, OTHER, T3Factory, attempt, dispatch, launch, write_output

check = Checks()
f = T3Factory("t3-queue", range(1, 5), lambda c: c.update(concurrency=2, t3_max_tasks=2))
said = lambda r: (r.returncode, r.stdout, r.stderr)
state = lambda j, c: attempt(f, j, c)["state"]


def queue(*flags):
    r = f.act(COORD, "queue", *flags)
    assert r.returncode == 0, r.stderr
    return [tuple(line.split("\t")[:4]) for line in r.stdout.splitlines()]


def next_(j):
    return f.act(COORD, "t3", "next", j).stdout.splitlines()


def create(issue):
    r = f.act(COORD, "create", issue)
    return r.stdout.split()[0] if r.returncode == 0 else r


def decide(j, c, decision, rest=""):
    """Intake's two turns, through the real guard, as test_t3_builder.py has them."""
    ask = lambda tool, **given: subprocess.run([str(f.repo / "factory/bin/t3-guard")], text=True, capture_output=True,
        input=json.dumps({"tool_name": tool, "tool_input": given}), env=dict(f.env, T3CODE_THREAD_ID=c.thread))
    ask("Bash", command="echo opal-guard-check"); ask("Read", file_path=str(f.config)); ask("ToolSearch")
    f.act(COORD, "t3", "update", j, c.id, stdin=c.result("completed", c.args["target"]["model"]))
    r = f.act(COORD, "t3", "release", j, c.id)
    assert r.returncode == 0, r.stderr
    c.task += ".go"
    f.act(COORD, "t3", "bind", j, c.id, stdin={"taskId": c.task, "threadId": c.thread, "status": "starting"})
    ask("Write", file_path=str(f.dir(j) / "attempts" / c.id / "intake.md"))
    write_output(f, j, c, "intake.md", f"DECISION: {decision}\nRISK: low\nSURFACES: none\nRESCOPED: no\nDELIVERABLE: code\n\n## Summary\n- ok\n{rest}")
    return f.act(COORD, "t3", "update", j, c.id, stdin=c.result("completed", c.args["target"]["model"]))


def run_lines(j):
    """Do every RUN line `next` prints, and return what is left."""
    while (lines := next_(j)) and lines[0].startswith("RUN "):
        script, *args = lines[0].removeprefix("RUN factory/bin/").split()
        r = f.act(COORD, *args) if script == "job" else f.bin(script, *args)
        assert r.returncode == 0, r.stderr
    return lines


# ---- Slots ------------------------------------------------------------------------------------------
f.start()
rows = queue("--park")
check("as many tickets as there are slots are new, and the rest hold", sorted(r[0] for r in rows) == ["hold", "hold", "new", "new"], rows)
first, second = (r[1] for r in rows if r[0] == "new")
third, fourth = (r[1] for r in rows if r[0] == "hold")
j1, j2 = create(first), create(second)
r = create(third)
check("a job past the last slot isn't created", not isinstance(r, str) and "concurrency 2 reached" in r.stderr, r if isinstance(r, str) else said(r))
c1, c2 = launch(f, j1, "intake"), launch(f, j2, "intake")
rows = queue()
check("a job at work shows as resume, and next says to wait for its child, so following the line starts nothing",
      {r[2] for r in rows if r[0] == "resume"} == {j1, j2} and all(next_(j)[0].startswith("WAIT intake") for j in (j1, j2)), rows)
check("--startable leaves out what is at work or has no slot", queue("--startable") == [], queue("--startable"))

# ---- A ticket withdrawn while its child works --------------------------------------------------------
gh = json.loads(f.gstate.read_text(encoding="utf-8")); gh["issues"][second]["labels"] = []; f.gstate.write_text(json.dumps(gh), encoding="utf-8")
queue("--park")
check("--park leaves a job whose child is at work", f.state(j2)["stage"] == "intake" and state(j2, c2) == "launched")
gh["issues"][second]["labels"] = ["factory"]; f.gstate.write_text(json.dumps(gh), encoding="utf-8")

# ---- A slot is freed --------------------------------------------------------------------------------
r = decide(j1, c1, "REJECT", "\n## Reason\nNot this project's.\n")
check("a rejected ticket is done", run_lines(j1) == ["DONE rejected"], (said(r), next_(j1)))
rows = queue("--startable")
check("its slot goes to one ticket that waited", [(r[0], r[1]) for r in rows] == [("new", third)], rows)
j3 = create(third)

# ---- The limit on tasks ------------------------------------------------------------------------------
f.set_config(lambda c: c.update(t3_max_tasks=1))
r = f.act(COORD, "t3", "dispatch", j3, "intake")
check("a task past t3_max_tasks is refused with the setting's name, and leaves nothing behind",
      r.returncode == 1 and "t3_max_tasks is 1" in r.stderr and not f.state(j3).get("attempts"), said(r))
check("the job still asks for it", next_(j3) == ["DISPATCH intake"], next_(j3))
f.set_config(lambda c: c.update(t3_max_tasks=2))
c3 = launch(f, j3, "intake")
check("and it starts once a task may run", state(j3, c3) == "launched")
f.act(COORD, "t3", "cancel", j3, c3.id); f.act(COORD, "t3", "update", j3, c3.id, stdin=c3.result("interrupted"))

# ---- The author replies --------------------------------------------------------------------------------
r = decide(j2, c2, "NEEDS-INFO", "\n## Questions\n1. Which way?\n")
check("a question ends the job for now", run_lines(j2) == ["DONE needs-info"], (said(r), next_(j2)))
check("and its slot goes to the last ticket", [(r[0], r[1]) for r in queue("--startable")] == [("new", fourth)])
gh = json.loads(f.gstate.read_text(encoding="utf-8"))
gh["issues"][second]["comments"].append({"author": {"login": "alice"}, "body": "That way.", "createdAt": "2099-01-01T00:00:00Z", "authorAssociation": "OWNER"})
f.gstate.write_text(json.dumps(gh), encoding="utf-8")
rows = queue("--startable")
check("an answered question comes back as resume, in needs-info", ("resume", second, j2, "needs-info") in rows, rows)
r = f.act(COORD, "advance", j2, "intake")
check("and goes on at intake", r.returncode == 0 and next_(j2) == ["DISPATCH intake"], (said(r), next_(j2)))

# ---- Watch mode: `job watch` as the thread that holds a T3 lease --------------------------------------------
# A Claude coordinator has both ids, and the lease is its thread's.
f.act(COORD, "lease", "release", claude="s1")
r = f.act(COORD, "lease", "take", "--watch", "--t3", claude="s1")
check("a T3 run can watch", r.returncode == 0 and "watch=on" in r.stdout, said(r))
r = f.act(COORD, "lease", "watcher", "task-1", claude="s1")
lease = json.loads(f.lease.read_text(encoding="utf-8"))
check("its watcher is on the lease", (lease["holder"], lease["watch"], lease["watcher"], lease["execution"]) == (f"t3:{COORD}", True, "task-1", "t3"), lease)
f.set_config(lambda c: c.update(concurrency=20, queue_idle_watch_max_seconds=3))
watch = lambda *a: f.act(COORD, "watch", "--idle", *a, claude="s1", FACTORY_TEST_POLL_SECONDS="0.2")
r = watch()
check("it ends with the tickets that can start", r.returncode == 0 and f"new\t{fourth}\t" in r.stdout, said(r))
lease = json.loads(f.lease.read_text(encoding="utf-8")); lease["heartbeat"] = lease["started"]= "2026-01-01T00:00:00Z"
f.lease.write_text(json.dumps(lease), encoding="utf-8")
r = watch("--ignore", fourth)
check("with nothing else to start it goes idle, and has kept the lease fresh",
      r.returncode == 0 and r.stdout.strip() == "WATCH: IDLE" and json.loads(f.lease.read_text(encoding="utf-8"))["heartbeat"] > "2026-01-02", said(r))
f.set_config(lambda c: c.update(queue_idle_watch_max_seconds=30))
w = subprocess.Popen([str(f.repo / "factory/bin/job"), "watch", "--idle", "--ignore", fourth], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
                     env=dict(f.env, T3CODE_THREAD_ID=COORD, CLAUDE_CODE_SESSION_ID="s1", FACTORY_TEST_POLL_SECONDS="0.2"))
time.sleep(1.5)
lease = json.loads(f.lease.read_text(encoding="utf-8")); f.lease.write_text(json.dumps(dict(lease, holder=f"t3:{OTHER}")), encoding="utf-8")
out, err = w.communicate(timeout=30)
check("it exits 3 once another thread has the lease", w.returncode == 3 and OTHER in err, (w.returncode, out, err))
f.lease.write_text(json.dumps(lease), encoding="utf-8")
r = f.act(COORD, "lease", "take", "--no-watch", "--t3", claude="s1")
check("and the thread can stop watching and keep its run", "watch=off" in r.stdout and json.loads(f.lease.read_text(encoding="utf-8"))["execution"] == "t3", said(r))

# ---- The skill ------------------------------------------------------------------------------------------
skill = (REPO / ".claude/skills/factory-t3/SKILL.md").read_text(encoding="utf-8")
part = skill.split("## Working through the queue")[1].split("\n## ")[0]
check("the skill names the queue commands, every action and the end of a run",
      all(w in part for w in ("job queue --park", "job queue --startable", "`new`", "`resume`", "`hold`", "`wait`", "`skip`", "`moved`", "**Stopping**")))
check("it starts no more tickets once intake is blocked", "start no more `new` lines" in part)
watching = skill.split("\n## Watch mode\n")[1].split("\n## ")[0]
check("watch mode names the watcher's commands, each way it ends, and how to stop it",
      all(w in watching for w in ("`job watch --idle`", "`job lease watcher <task-id>`", "`t3_background_wait`", "`WATCH: IDLE`", "Exit 3",
                                  "**Stop watching**", "`job lease take --no-watch --t3`")))
most = json.loads((REPO / "factory/config.json").read_text(encoding="utf-8")).get("queue_idle_watch_max_seconds", 6600)
check("its timeout outlasts the watcher", f"{(most + 600) * 1000}" in watching)
check("named issues don't open the queue", re.search(r"run only those, and don't read\s+the queue", skill))
check.finish()
