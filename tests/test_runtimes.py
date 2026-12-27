"""Runtime binding, capacity and artifact-based recovery through real factory commands."""
import json
import os
import shutil
import sys
from unittest.mock import patch

from pipeline import Factory
from support import Checks, FAKE_BIN, LIB, REPO, workdir

sys.path.insert(0, str(LIB))
import preflight
import roles
import slots

check = Checks()
roles.generate(REPO, check=True)
root = workdir("runtime")
shutil.copytree(REPO / ".claude", root / ".claude")
roles.generate(root)
roles.generate(root, check=True)
roles.generate(root)
roles.generate(root, check=True)
if sys.version_info >= (3, 11):
    import tomllib
    for role in roles.ROLES:
        profile = tomllib.loads((root / ".codex/agents" / (role + ".toml")).read_text(encoding="utf-8"))
        fields, body = roles.source(root, role)
        check(role + " has no spawn overrides and retains exact contract", profile == {
            "name": role, "description": fields["description"], "developer_instructions": body})
else:
    print("SKIP tomllib requires Python 3.11+")

config = json.loads((REPO / "factory/config.json").read_text(encoding="utf-8"))
def fails(what, expected):
    try:
        preflight.check(root, config, "2")
    except ValueError as exc:
        check(what, expected in str(exc), str(exc))
    else:
        check(what, False)

with patch("shutil.which", return_value=None):
    fails("missing tool", "git")
agent = root / ".codex/agents/builder.toml"
agent.unlink()
fails("missing agent", "missing")
agent.write_text("stale", encoding="utf-8")
fails("stale agent", "stale")
roles.generate(root)
for entry, reason in [
    ({"model": "sonnet", "effrot": "medium"}, 'unknown key "effrot"'),
    ({"model": "sonnet", "effort": None}, "effort must be one of"),
    ("missing-tier", "unmapped tier 'missing-tier'"),
]:
    with patch.dict(config, surface_reviewers={"ui": {"ui": entry}}):
        fails(f"preflight refuses reviewer entry {entry!r}", reason)

jobs = [dict(id=str(i), stage="review", agents={"reviewers": dict.fromkeys("abcdef"), "advisory": ["f"]},
             reviews={}) for i in range(3)]
seen = []
after = None
while True:
    wave = slots.plan(jobs, 3, 2, after=after)
    if not wave:
        break
    assert len(wave) <= 2 and not slots.plan(jobs, 3, 2, wave)
    seen.extend(wave)
    for jid, role in wave:
        jobs[int(jid)]["reviews"][role[9:]] = "PASS"
    after = wave[-1][0]
check("bounded, fair, no duplicates, includes advisory", len(seen) == len(set(seen)) == 18
      and len(set(j for j, _ in seen[:3])) == 3)

builder = dict(id="builder-job", stage="build")
panel = dict(id="panel-job", stage="review", agents={"reviewers": dict.fromkeys(("code", "db")),
                                                  "advisory": ["db"]}, reviews={})
check("a retained builder can resume with no free threads",
      slots.dispatch([builder], 3, 1, retained=["builder-job"]) ==
      [("resume", "builder-job", "builder")])
check("a retained builder releases the last slot for its own reviewer",
      slots.dispatch([{**panel, "id": "builder-job"}], 3, 1, retained=["builder-job"]) ==
      [("close", "builder-job", "builder"), ("spawn", "builder-job", "reviewer-code")])
check("a different job can reclaim the slot instead of starving",
      slots.dispatch([builder, panel], 3, 1, after="builder-job", retained=["builder-job"]) ==
      [("close", "builder-job", "builder"), ("spawn", "panel-job", "reviewer-code")])
check("dispatch releases only the idle builders needed for the next wave",
      slots.dispatch([builder, panel], 3, 3, after="builder-job", retained=["builder-job", "panel-job"]) ==
      [("close", "panel-job", "builder"), ("spawn", "panel-job", "reviewer-code"),
       ("resume", "builder-job", "builder"), ("spawn", "panel-job", "reviewer-db")])
check("a reviewer that used its retry cannot stop the remaining advisory review",
      slots.dispatch([panel], 3, 1, failed_reviews=[("panel-job", "reviewer-code")]) ==
      [("spawn", "panel-job", "reviewer-db")])
check("a reviewer with a saved verdict still occupies a slot until it finishes",
      not slots.dispatch([{**panel, "reviews": {"code": "PASS"}}], 3, 1,
                         live=[("panel-job", "reviewer-code")]))

if sys.platform == "win32":
    print("SKIP executable fixture commands run in WSL")
    check.finish()

state = root / "github.json"
state.write_text(json.dumps({"issues": {str(n): dict(title=f"Task {n}", body="b", author="alice",
                 labels=["factory"], state="OPEN", comments=[]) for n in range(1, 11)}}), encoding="utf-8")
log = root / "gh.log"
log.touch()
f = Factory("resume", lambda cfg: None, {"PATH": f"{FAKE_BIN}:{os.environ['PATH']}", "FAKE_GH_STATE": str(state),
            "FAKE_GH_LOG": str(log), "CODEX_HOME": str(root / "home"), "CODEX_THREAD_ID": "parent"})
codex = ["--runtime", "codex"]
r = f.job("preflight", "--threads", "2", *codex)
check("concurrency mismatch reported", "only 2 of 3" in r.stderr)
check("preflight lists concrete pipeline and reviewer models and efforts",
      "builder (opus): gpt-6.2-astra (high)" in r.stdout
      and "review_routing.low.code: gpt-6.2-sol (medium)" in r.stdout)
check("invalid runtime", f.job("model", "builder", "--runtime", "other", ok=False).returncode)
cfg = f.repo / "factory/config.json"
tiers = f.cfg["runtimes"]["codex"]["tiers"]
tiers["opus"]["effort"] = "ultra"
cfg.write_text(json.dumps(f.cfg))
check("Codex supports ultra", f.job("effort", "builder", *codex).stdout.strip() == "ultra")
opus = tiers.pop("opus")
cfg.write_text(json.dumps(f.cfg))
check("incomplete mapping", "unmapped tier" in f.job("preflight", *codex, ok=False).stderr)
tiers["opus"] = opus
cfg.write_text(json.dumps(f.cfg))

for n, stage in enumerate(["build", "review", "approve"] * 2, 1):
    first, second = ([], codex) if n <= 3 else (codex, [])
    flags = first
    jid = f.job("create", str(n), *flags).stdout.strip()
    d = f.dir(jid)
    def job(*args, **kw):
        return f.job(*args, *flags, **kw)
    def advance(target):
        job("advance", jid, target)
    def identify(role):
        f.env["CODEX_THREAD_ID"] = f"child-{n}-{role}"
        job("identify", jid, role)
        name = role.removeprefix("reviewer-")
        j = f.state(jid)
        settings = j["stages"][-1]["agents"][role]
        expected = (j["agents"]["reviewers"][name] if role.startswith("reviewer-")
                    else "gpt-6.2-astra" if flags else "opus")
        check(f"{n} {role} recorded with the dispatch runtime and model",
              j["stages"][-1]["runtime"] == ("codex" if flags else "claude")
              and settings["model"] == expected
              and (settings["effort"] == (j["agents"]["effort"][name] if role.startswith("reviewer-")
                                          else "ultra") if flags else settings["effort"] is None), settings)
    def resume():
        global flags
        flags = second
        before = state.read_bytes()
        refused = job("advance", jid, "gate", ok=False)
        assert refused.returncode and "resume" in refused.stderr
        prior = (d / "job.json").read_bytes()
        refused = job("resume", jid, ok=False)
        check(f"{n} cross-runtime resume requires the receiving lease",
              refused.returncode and "take the factory lease" in refused.stderr
              and prior == (d / "job.json").read_bytes(), refused.stderr)
        f.env["CODEX_THREAD_ID"] = "receiving-codex"
        f.env["CLAUDE_CODE_SESSION_ID"] = "receiving-claude"
        f.job("lease", "take", "--no-watch", *first)
        refused = job("resume", jid, ok=False)
        check(f"{n} takeover respects the previous runtime's live lease",
              refused.returncode and "holds the factory's lease" in refused.stderr
              and prior == (d / "job.json").read_bytes(), refused.stderr)
        f.job("lease", "release", *first)
        job("lease", "take", "--no-watch")
        job("resume", jid)
        job("resume", jid)
        job("lease", "release")
        j = f.state(jid)
        check(f"{n} resume {stage} is idempotent and rebinds models", before == state.read_bytes()
              and j["agents"]["reviewers"]["code"] == ("gpt-6.2-sol" if flags else "sonnet")
              and [s["runtime"] for s in j["stages"][-2:]] == (["claude", "codex"] if flags else ["codex", "claude"]))
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: medium\nSURFACES: none\n\n## Scope\nOne file.\n")
    f.bin("route", jid, *flags)
    advance("spec")
    (d / "spec.md").write_text("# Task\n")
    advance("build")
    if stage == "build":
        resume()
    identify("builder")
    f.commit_and_push(jid, jid + ".txt", "one\n")
    (d / "build.md").write_text("STATUS: READY\n\n## Summary\n- done\n")
    advance("gate")
    assert job("advance", jid, "review", ok=False).returncode
    f.bin("gate", jid, *flags)
    advance("review")
    rd = d / "round-1"
    identify("reviewer-code")
    (rd / "review-code.md").write_text("VERDICT: PASS\n")
    (rd / "review-silent-failures.md").write_text("bad\n")
    if stage == "review":
        resume()
    check(f"{n} only invalid advisory scheduled", job("plan", "--threads", "1", jid).stdout.strip()
          == jid + " reviewer-silent-failures")
    identify("reviewer-silent-failures")
    (rd / "review-silent-failures.md").write_text("VERDICT: CHANGES\n")
    advance("approve")
    if stage == "approve":
        resume()
    identify("approver")
    (d / "decision.md").write_text("APPROVE\n")
    job("merge", jid)
    check(f"{n} single PR and fresh merge gate", len(json.loads(state.read_text())["prs"]) == n
          and (rd / "merge-checks.md").is_file() and f.state(jid)["stage"] == "merged")
    check(f"{n} both gates preserve replay patches across runtimes",
          all((rd / patch).is_file() and jid + ".txt" in (rd / patch).read_text(encoding="utf-8")
              for patch in ("diff.patch", "merge-diff.patch")))
    # The fake GitHub host records PR state without updating the actual git base.
    check(f"{n} missing landed commit is reported as unavailable",
          f.state(jid)["reference_patch"] == "unavailable" and not (d / "reference.patch").exists())

jid = f.job("create", "9", *codex).stdout.strip()
d = f.dir(jid)
(d / "intake.md").write_text("DECISION: ACCEPT\nRISK: medium\nSURFACES: none\n\n## Scope\nOne file.\n")
f.bin("route", jid, *codex)
f.job("advance", jid, "spec", *codex)
(d / "spec.md").write_text("# Task\n")
f.job("advance", jid, "build", *codex)


def restart(stage, expected):
    before = state.read_bytes()
    f.env["CODEX_THREAD_ID"] = "new-parent-" + stage
    f.job("resume", jid, *codex)
    result = f.job("plan", "--actions", "--threads", "1", jid, *codex).stdout.strip()
    check(f"Codex restart during {stage} plans {expected} without changing the host",
          f.state(jid)["stage"] == stage and result == f"spawn {jid} {expected}"
          and before == state.read_bytes(), result)


restart("build", "builder")
f.commit_and_push(jid, "restart.txt", "one\n")
(d / "build.md").write_text("STATUS: READY\n\n## Summary\n- done\n")
f.job("advance", jid, "gate", *codex)
rd = d / "round-1"
f.bin("gate", jid, *codex)
f.job("advance", jid, "review", *codex)
f.job("identify", jid, "reviewer-code", *codex)
(rd / "review-code.md").write_text("VERDICT: PASS\n")
restart("review", "reviewer-silent-failures")
check("failed-review CLI exclusion preserves the review stage and artifacts",
      not f.job("plan", "--actions", "--threads", "1", "--failed-review",
                f"{jid}:reviewer-silent-failures", jid, *codex).stdout.strip()
      and f.state(jid)["stage"] == "review" and (rd / "review-code.md").is_file())
(rd / "review-silent-failures.md").write_text("VERDICT: CHANGES\n")
f.job("advance", jid, "approve", *codex)
restart("approve", "approver")
(d / "decision.md").write_text("APPROVE\n")
f.job("merge", jid, *codex)
check("restarted Codex job finishes with one PR and both gates",
      len(json.loads(state.read_text())["prs"]) == 7 and f.state(jid)["stage"] == "merged"
      and all((rd / name).is_file() for name in ("checks.md", "merge-checks.md")))

checks_script = f.repo / "factory/checks.sh"
passing_checks = checks_script.read_text(encoding="utf-8")
for issue in ("7", "8"):
    jid = f.job("create", issue, *codex).stdout.strip()
    d = f.dir(jid)
    (d / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\n\n## Scope\nOne file.\n")
    f.bin("route", jid, *codex)
    f.job("advance", jid, "spec", *codex)
    (d / "spec.md").write_text("# Task\n")
    f.job("advance", jid, "build", *codex)
    if issue == "7":
        (d / "build.md").write_text("STATUS: BLOCKED\n\n## Blocked\nMissing input.\n")
    else:
        f.commit_and_push(jid, "broken.txt", "x")
        (d / "build.md").write_text("STATUS: READY\n")
        checks_script.write_text("exit 1\n", encoding="utf-8")
        for attempt in range(1, 4):
            f.job("advance", jid, "gate", *codex)
            assert f.bin("gate", jid, *codex, ok=False).returncode == 1
            assert f.job("advance", jid, "review", *codex, ok=False).returncode
            if attempt < 3:
                f.job("advance", jid, "build", *codex)
    f.job("advance", jid, "needs-human", *codex)
    check("BLOCKED escalates" if issue == "7" else "failed gates exhaust rounds without reviews",
          f.state(jid)["stage"] == "needs-human" and not list(d.glob("round-*/review-*.md"))
          and all(v == "pending" for v in f.state(jid)["reviews"].values())
          and f.state(jid)["round"] == (1 if issue == "7" else 3))

checks_script.write_text(passing_checks, encoding="utf-8")
legacy = f.to_review("10", "Old job", "legacy.txt")
legacy_path = f.dir(legacy) / "job.json"
old = f.state(legacy)
for key in ("runtime", "stages", "review_tiers"):
    old.pop(key)
legacy_path.write_text(json.dumps(old), encoding="utf-8")
check("a legacy job without runtime metadata renders as Claude",
      "claude" in f.job("summary", legacy).stdout)
f.job("lease", "take", "--no-watch", *codex)
f.job("resume", legacy, *codex)
history = f.state(legacy)["stages"]
check("legacy Claude review survives a takeover as Claude history",
      [s["runtime"] for s in history] == ["claude", "codex"]
      and f.state(legacy)["review_tiers"]["reviewers"] == {"code": "sonnet"}
      and f.state(legacy)["reviews"] == {"code": "PASS"})
f.job("lease", "release", *codex)
tracker_state = json.loads(state.read_text())
tracker_state["prs"][str(old["pr"])]["state"] = "MERGED"
state.write_text(json.dumps(tracker_state), encoding="utf-8")
f.job("queue")
closed = f.state(legacy)
check("the Claude queue can settle an external merge without taking Codex ownership",
      closed["stage"] == "merged" and closed["runtime"] == "codex"
      and closed["stages"][:-1] == history and closed["stages"][-1]["runtime"] == "codex", closed)
check.finish()
