"""The checks lock, end to end: runs of the checks script in one job's worktree
(`gate <id>`, `--try`, `--merge`, `--hook`) take turns on
factory/jobs/<id>/checks.lock. Overlapping runs both pass, one after the other;
a run that waits past `checks_lock_timeout_minutes` reports GATE: BUSY (exit 3,
nothing written), and the hook lets the stop through; `job merge` with a busy
merge gate stays in `merging` and finishes when run again; a killed holder
leaves nothing locked; a bad timeout is a usage error. GitHub mode, fake `gh`."""
import json, os, signal, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()
ghdir = workdir("gate-lock-gh")
gh_state, gh_log = ghdir / "gh_state.json", ghdir / "gh_log.jsonl"
gh_state.write_text(json.dumps({"issues": {n: {"title": f"Lock {n}", "body": "b", "author": "alice", "labels": ["factory"],
                                               "state": "OPEN", "comments": []} for n in range(1, 8)}}))
gh_log.write_text("")

def github(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 50
f = Factory("gate-lock", github, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(gh_state),
                                  "FAKE_GH_LOG": str(gh_log)})
LOG, HOLD, REACHED = f.work / "checks-runs.log", f.work / "hold", f.work / "reached"
# Each run logs its start and end; while HOLD exists, it waits there (after touching REACHED).
(f.repo / "factory/checks.sh").write_text(
    "#!/usr/bin/env bash\nset -euo pipefail\n"
    f'echo "start $$" >> "{LOG}"\n'
    f'if [ -f "{HOLD}" ]; then touch "{REACHED}"; while [ -f "{HOLD}" ]; do sleep 0.1; done; fi\n'
    "sleep 1\n"
    f'echo "end $$" >> "{LOG}"\n'
    "test -f README.md\n")
CONFIG = f.repo / "factory/config.json"
GATE = str(f.repo / "factory/bin/gate")


def set_timeout(value):
    """Set config.json checks_lock_timeout_minutes; None takes it out (the default, 45)."""
    cfg = json.loads(CONFIG.read_text())
    cfg.pop("checks_lock_timeout_minutes", None)
    if value is not None:
        cfg["checks_lock_timeout_minutes"] = value
    CONFIG.write_text(json.dumps(cfg, indent=2))


def to_build(issue, filename):
    """A job in round 1 of build, with a commit pushed and no gate run yet."""
    jid = f.job("create", str(issue)).stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    f.bin("route", jid); f.job("advance", jid, "spec")
    (d / "spec.md").write_text(f"# Lock {issue}\n\n> Issue: x\n")
    f.job("advance", jid, "build")
    f.commit_and_push(jid, filename, "first\n")
    return jid


def hook_input(jid):
    transcript = f.work / f"transcript-{jid}.jsonl"
    transcript.write_text(json.dumps({"message": {"content": f"Job: {jid}. Build round 1. Port: 5100."}}) + "\n")
    return json.dumps({"agent_transcript_path": str(transcript)})


def start(*args, stdin=None, own_group=False):
    p = subprocess.Popen([GATE, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                         text=True, env=f.env, start_new_session=own_group)
    if stdin is not None:
        p.stdin.write(stdin)
    p.stdin.close()
    return p


def finish(p):
    out, err = p.stdout.read(), p.stderr.read()
    p.wait()
    return p.returncode, out, err


def gate(*args, stdin=None):
    r = subprocess.run([GATE, *args], input=stdin, capture_output=True, text=True, env=f.env)
    return r.returncode, r.stdout, r.stderr


def hold_with(*args, stdin=None, own_group=False):
    """Start a gate run that holds the lock on HOLD; returns once its checks script is waiting there."""
    LOG.write_text(""); REACHED.unlink(missing_ok=True); HOLD.write_text("")
    p = start(*args, stdin=stdin, own_group=own_group)
    deadline = time.monotonic() + 60
    while not REACHED.exists() and p.poll() is None and time.monotonic() < deadline:
        time.sleep(0.05)
    assert REACHED.exists(), finish(p)
    return p


def release():
    HOLD.unlink(missing_ok=True)


def one_at_a_time():
    """The log never shows two starts without an end between them."""
    running, lines = 0, LOG.read_text().splitlines()
    for line in lines:
        running += 1 if line.startswith("start ") else -1
        if running > 1:
            return False, lines
    return running == 0, lines


def round_files(jid):
    return sorted(p.name for p in (f.dir(jid) / "round-1").iterdir())


# ---- (a) the issue's repro: --try running, then gate <id> -------------------
print("--- overlapping --try and gate <id>")
ja = to_build(1, "a.txt")
first = hold_with(ja, "--try")
second = start(ja)
time.sleep(1.5)
waiting = second.poll() is None and LOG.read_text().count("start ") == 1
release()
c1, out1, _ = finish(first)
second_still_running = second.poll() is None
c2, out2, err2 = finish(second)
alone, lines = one_at_a_time()
check("--try then gate <id>: the second waits while the first holds the worktree", waiting, LOG.read_text())
check("--try then gate <id>: the waiter says so on stderr",
      f"gate: another checks run holds {ja}'s worktree; waiting up to 45 minutes" in err2, err2)
check("--try then gate <id>: both PASS, the second only after the first finished",
      c1 == 0 and "GATE: PASS" in out1 and c2 == 0 and "GATE: PASS" in out2 and second_still_running, (c1, out1, c2, out2))
check("--try then gate <id>: the checks script never ran twice at once", alone and len(lines) == 4, lines)
checks_md = (f.dir(ja) / "round-1/checks.md").read_text()
check("--try then gate <id>: checks.md says PASS for the current commit",
      checks_md.startswith("GATE: PASS\n") and f.gated(ja) == f.head(ja), checks_md[:200])
wt = Path(f.state(ja)["worktree"])
status = f.git("status", "--porcelain", cwd=wt)
check("the lock file is in the job folder, never in the worktree, which stays clean",
      (f.dir(ja) / "checks.lock").is_file() and not (wt / "checks.lock").exists() and status == "", status)

# ---- (b) the stop hook running, then gate <id> ------------------------------
print("--- overlapping gate --hook and gate <id>")
jb = to_build(2, "b.txt")
hook = hold_with("--hook", stdin=hook_input(jb))
second = start(jb)
time.sleep(1.5)
waiting = second.poll() is None and LOG.read_text().count("start ") == 1
release()
c1, out1, err1 = finish(hook)
c2, out2, err2 = finish(second)
alone, lines = one_at_a_time()
check("--hook then gate <id>: gate <id> waits for the hook's run", waiting and "waiting up to 45 minutes" in err2, (LOG.read_text(), err2))
check("--hook then gate <id>: the hook passes (exit 0) and so does the gate",
      c1 == 0 and c2 == 0 and "GATE: PASS" in out2 and (f.dir(jb) / "round-1/checks.md").read_text().startswith("GATE: PASS"),
      (c1, err1, c2, out2))
check("--hook then gate <id>: the checks script never ran twice at once", alone and len(lines) == 4, lines)

# ---- (c) a wait that times out: GATE: BUSY ----------------------------------
print("--- timeout")
jc = to_build(3, "c.txt")
set_timeout(0.05)
holder = hold_with(jc, "--try")
t = time.monotonic(); c, out, err = gate(jc); waited = time.monotonic() - t
check("timeout: gate <id> exits 3 with GATE: BUSY after about the timeout",
      c == 3 and out.strip() == f"GATE: BUSY ({jc} round 1, another checks run has held this worktree for over 0.05 minutes)"
      and 2.5 <= waited < 30, (c, out, err, waited))
check("timeout: gate <id> said it was waiting", "waiting up to 0.05 minutes" in err, err)
check("timeout: gate <id> wrote no checks.md or checks.log for the round", round_files(jc) == [], round_files(jc))
c, out, err = gate(jc, "--try")
check("timeout: gate <id> --try exits 3 with GATE: BUSY",
      c == 3 and out.strip() == f"GATE: BUSY ({jc}, another checks run has held this worktree for over 0.05 minutes)", (c, out, err))
c, out, err = gate("--hook", stdin=hook_input(jc))
check("timeout: gate --hook exits 0 (the stop goes through) with a note on stderr",
      c == 0 and "gate: another checks run has held this worktree for over 0.05 minutes, so the stop hook skipped "
      "the checks; the gate decides." in err, (c, out, err))
release()
c, out, _ = finish(holder)
alone, lines = one_at_a_time()
check("timeout: the holder still passes, and no timed-out run ever started the checks script",
      c == 0 and "GATE: PASS" in out and alone and len(lines) == 2 and round_files(jc) == [], (c, out, lines))

# ---- (d) job merge with a busy merge gate -----------------------------------
print("--- job merge while another run holds the worktree")
set_timeout(None)
jd = f.to_handoff_ready("4", "Merge while busy", "d.txt")
f.team_commit_on_main("team-d.txt")  # so the merge makes the factory's own sync merge
gated, branch = f.gated(jd), f.state(jd)["branch"]
set_timeout(0.05)
holder = hold_with(jd, "--try")
gh_before = gh_log.read_text()
r = f.job("merge", jd)
s = f.state(jd)
check("busy merge gate: job merge says so and exits 0, the job stays merging",
      r.returncode == 0 and r.stdout.strip() == f"{jd}: merging: the merge gate is busy (another checks run holds the "
      f"worktree); run factory/bin/job merge {jd} again" and s["stage"] == "merging", (r.stdout, r.stderr, s["stage"]))
check("busy merge gate: no escalation, no merge-checks.md, nothing pushed or merged",
      (f.dir(jd) / "decision.md").read_text().startswith("APPROVE") and not (f.dir(jd) / "round-1/merge-checks.md").exists()
      and f.origin_head(branch) == gated and '["pr", "merge"' not in gh_log.read_text()[len(gh_before):],
      ((f.dir(jd) / "decision.md").read_text()[:80], f.origin_head(branch), gated))
check("busy merge gate: the factory's sync merge is on record", s.get("merge_sync", {}).get("head") == f.head(jd) != gated,
      (s.get("merge_sync"), f.head(jd)))
release()
finish(holder)
set_timeout(None)
r = f.job("merge", jd)
s = f.state(jd)
merge_checks = (f.dir(jd) / "round-1/merge-checks.md")
check("busy merge gate: run again after the release, job merge finishes as usual",
      s["stage"] == "merged" and merge_checks.exists() and f"COMMIT: {s['merge_sync']['head']}" in merge_checks.read_text(),
      (s["stage"], r.stdout, r.stderr))

# ---- (e) a killed holder leaves nothing locked ------------------------------
print("--- a killed holder")
je = to_build(5, "e.txt")
holder = hold_with(je, "--try", own_group=True)
os.killpg(holder.pid, signal.SIGKILL)  # the gate and its checks script
holder.wait(); release()
t = time.monotonic(); c, out, err = gate(je); took = time.monotonic() - t
check("killed holder: the next gate <id> starts at once and passes",
      c == 0 and "GATE: PASS" in out and "waiting" not in err and took < 30, (c, out, err, took))

# ---- (f) a bad timeout ------------------------------------------------------
print("--- a bad checks_lock_timeout_minutes")
for bad, shown in (("soon", '"soon"'), (True, "true"), (0, "0"), (-1, "-1")):
    set_timeout(bad)
    c, out, err = gate(je)
    check(f"bad timeout {shown}: gate <id> exits 2 with a plain message",
          c == 2 and err.strip() == f"gate: config.json checks_lock_timeout_minutes must be a positive number of minutes, not {shown}",
          (c, out, err))
set_timeout(None)

check.finish()
