"""Run every suite and report one verdict.

Usage: python3 tests/run_all.py [<git ref for the GitHub and native-job regressions, default HEAD>]
"""
import os, subprocess, sys, time
from pathlib import Path

TESTS = Path(__file__).resolve().parent
SUITES = ["test_jira.py", "test_jira_subtasks.py", "test_jira_team_dashboard.py", "test_heartbeat.py", "test_linear.py", "test_linear_subtasks.py", "test_codehost.py", "test_workspace.py", "test_deliverables.py", "test_reopen.py", "test_local_install.py", "test_intake_retry.py", "test_reviewers.py", "test_windows.py", "test_gate_lock.py",
          "test_dashboard.py", "test_update_check.py", "test_lockcheck.py", "test_floor.py", "test_events.py", "test_cost.py", "test_eval_data.py", "test_outcome.py", "test_queue.py", "test_park.py", "test_watch.py", "test_lease.py", "test_t3_targets.py", "test_t3_briefs.py", "test_t3_attempts.py", "test_t3_review.py", "test_t3_browser.py", "test_t3_spec_approver.py", "test_t3_intake.py", "test_t3_builder.py", "test_t3_queue.py", "test_t3_history.py", "test_t3_native.py", "test_github.py"]

failed = []
for suite in SUITES:
    args = [sys.executable, str(TESTS / suite)] + (sys.argv[1:2] if suite in ("test_github.py", "test_t3_native.py") else [])
    start = time.monotonic()
    r = subprocess.run(args, capture_output=True, text=True, env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))
    out = r.stdout + r.stderr
    passes = sum(l.startswith(("PASS ", "SAME ")) for l in out.splitlines())
    fails = [l for l in out.splitlines() if l.startswith(("FAIL ", "DIFF "))]
    ok = r.returncode == 0
    print(f"{'ok  ' if ok else 'FAIL'} {suite:<20} {passes:>3} checks  {time.monotonic() - start:5.1f}s")
    if not ok:
        failed.append(suite)
        print("\n".join("     " + l for l in (fails or out.strip().splitlines()[-15:])))
print(f"\n{len(failed)} suite(s) failed: {', '.join(failed)}" if failed else "\nall suites passed")
sys.exit(1 if failed else 0)
