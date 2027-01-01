"""Reviewer routing and advisory reviewers, end to end with GitHub mode and a fake `gh`.

route: risk and intake's surfaces pick the reviewers; `deliverable_surfaces`
adds `db` to every job that delivers files; `advisory_reviewers` marks the ones
on trial. job: advisory CHANGES never send a job back or hold it from approval,
but the round still waits for them. The agent files, the dashboard and the
floor page match cc-config.json, the model config of a native run. job model:
its `agent_models` names a target for intake, spec-writer, builder and
approver, ignores reviewer keys with a warning and refuses bad values. job
effort: the target's effort; route records reviewers' effort from their targets
in `agents.effort`, and refuses a bad entry in either routing table. Every
entry is the name of a target in the file's `model_targets`: an object, a name
with no target and a target Claude Code can't start are refused, and so is a
config.json that still holds the model settings."""
import json, os, re, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()

def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}; cfg["concurrency"] = 20
ghdir = workdir("fake-gh-reviewers"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {str(n): {"title": f"Issue {n}", "body": "b", "author": "alice", "labels": ["factory"],
    "state": "OPEN", "comments": []} for n in range(31, 56)}}))
glog.write_text("")
f = Factory("reviewers", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(gstate),
                                   "FAKE_GH_LOG": str(glog)})
main_path = f.repo / "factory/config.json"
cfg_path = f.repo / "factory/cc-config.json"  # every model setting of a native run


def accept(issue, risk, surfaces, deliverable="code"):
    jid = f.job("create", issue).stdout.strip()
    (f.dir(jid) / "intake.md").write_text(f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\n"
                                          f"DELIVERABLE: {deliverable}\n\n## Summary\n- ok\n\n## Scope\nDo it.\n")
    return jid, f.bin("route", jid).stdout.strip()


def to_review(jid, deliverable="code"):
    d = f.dir(jid)
    f.job("advance", jid, "spec"); (d / "spec.md").write_text("# A change\n"); f.job("advance", jid, "build")
    if deliverable == "code":
        f.commit_and_push(jid, f"{jid}.txt", "x\n")
    else:
        f.write_files(jid, {"01-fix.sql": "UPDATE t SET a = 1 WHERE id = 42;\n"})
    (d / "build.md").write_text("STATUS: READY\n\n# Build\n\n## Summary\n- done\n\n## Deliverables\nRun 01.\n\n## Log\n")
    f.job("advance", jid, "gate")
    g = f.bin("gate", jid, ok=False)
    assert "GATE: PASS" in g.stdout, g.stdout + g.stderr
    f.job("advance", jid, "review")


def review(jid, r, verdict):
    rd = f.dir(jid) / f"round-{f.state(jid)['round']}"
    (rd / f"review-{r}.md").write_text(f"VERDICT: {verdict}\n\n## Summary\n- {verdict.lower()}\n\n## Findings\nNone.\n")


# ---- Routing ---------------------------------------------------------------
j1, out = accept("31", "low", "none")
check("low risk, no surfaces: the code reviewer alone, nothing advisory",
      f.state(j1)["agents"] == {"reviewers": {"code": "sonnet"}} and "advisory" not in out, (f.state(j1)["agents"], out))

j2, out = accept("32", "medium", "db")
a = f.state(j2)["agents"]
check("medium risk with the db surface: code, silent-failures and db, the last two advisory",
      a["reviewers"] == {"code": "sonnet", "silent-failures": "sonnet", "db": "opus"}
      and a["advisory"] == ["silent-failures", "db"], a)
check("route prints which reviewers are advisory",
      "silent-failures sonnet (advisory)" in out and "db opus (advisory)" in out and "code sonnet," in out, out)

j3, out = accept("33", "low", "none", deliverable="files")
check("a files job gets the db reviewer though intake listed no surface",
      f.state(j3)["agents"]["reviewers"] == {"code": "sonnet", "db": "opus"}, f.state(j3)["agents"])
j4, _ = accept("34", "high", "ui, security, db", deliverable="both")
check("a both job that already lists db gets it once, alongside the other surfaces",
      list(f.state(j4)["agents"]["reviewers"]) == ["code", "silent-failures", "ux", "ui", "security", "db"],
      f.state(j4)["agents"])

# A model config that has another key instead of review_routing: route fails plainly and doesn't read it.
saved_routing_cfg = cfg_path.read_text()
cfg = json.loads(saved_routing_cfg); cfg["routing"] = cfg.pop("review_routing"); cfg_path.write_text(json.dumps(cfg, indent=2))
j8 = f.job("create", "38").stdout.strip()
(f.dir(j8) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\nDELIVERABLE: code\n\n"
                                     "## Summary\n- ok\n\n## Scope\nDo it.\n")
r = f.bin("route", j8, ok=False)
cfg_path.write_text(saved_routing_cfg)
check("a config without review_routing makes route fail with one plain error naming it",
      r.returncode != 0 and r.stderr.startswith("route:") and len(r.stderr.splitlines()) == 1 and "review_routing" in r.stderr
      and "Traceback" not in r.stderr and "routing" not in r.stderr.replace("review_routing", "")
      and not f.state(j8)["agents"], (r.returncode, r.stderr, f.state(j8)["agents"]))

# ---- Advisory verdicts -----------------------------------------------------
to_review(j2)
review(j2, "code", "PASS"); review(j2, "silent-failures", "CHANGES")
f.job("sync", j2)
r = f.job("advance", j2, "approve", ok=False)
check("the round still waits for every advisory review",
      r.returncode != 0 and "missing reviews from: db" in r.stderr, r.stderr)
review(j2, "db", "CHANGES")
s = f.job("sync", j2).stdout
check("sync marks advisory verdicts",
      "code:PASS silent-failures:CHANGES(advisory) db:CHANGES(advisory)" in s, s)
r = f.job("advance", j2, "build", ok=False)
check("advisory CHANGES alone don't send the job back to build",
      r.returncode != 0 and "every blocking review passed" in r.stderr, r.stderr)
f.job("advance", j2, "approve")
check("advisory CHANGES don't hold the job from approval", f.state(j2)["stage"] == "approve", f.state(j2)["stage"])

j5, _ = accept("35", "high", "none")
to_review(j5)
review(j5, "code", "CHANGES"); review(j5, "silent-failures", "CHANGES"); f.job("sync", j5)
r = f.job("advance", j5, "approve", ok=False)
check("a blocking CHANGES still holds approval, and the refusal names only it",
      r.returncode != 0 and "reviews want CHANGES: code" in r.stderr and "silent" not in r.stderr, r.stderr)
f.job("advance", j5, "build")
check("a blocking CHANGES sends the job to the next round", f.state(j5)["round"] == 2, f.state(j5))

to_review(j3, deliverable="files")
review(j3, "code", "PASS"); review(j3, "db", "PASS"); f.job("sync", j3); f.job("advance", j3, "approve")
check("a files job's review round completes with the db review", f.state(j3)["stage"] == "approve", f.state(j3)["stage"])

# ---- A reviewer that failed its respawn ------------------------------------
ja, _ = accept("45", "medium", "none")
to_review(ja)
review(ja, "code", "PASS"); f.job("sync", ja)
for stage in ("approve", "build", "needs-human"):
    r = f.job("advance", ja, stage, ok=False)
    check(f"with a review missing, a plain advance to {stage} still refuses and the job stays in review",
          r.returncode != 0 and "missing reviews from: silent-failures" in r.stderr and f.state(ja)["stage"] == "review",
          (r.stderr, f.state(ja)["stage"]))
f.job("advance", ja, "needs-human", "--reviewer-failed")
dec = (f.dir(ja) / "decision.md").read_text()
check("--reviewer-failed escalates a missing review, naming the reviewer, the round, missing and (advisory)",
      f.state(ja)["stage"] == "needs-human"
      and dec.startswith("ESCALATE\n\n## Why\nRound 1 has no valid review from: silent-failures.\n")
      and "- `silent-failures` (advisory): round-1/review-silent-failures.md is missing." in dec
      and "`code`" not in dec and "feedback" in dec and "reject" in dec
      and "## Summary" not in dec and "## For the human" not in dec, dec)
st = json.loads(gstate.read_text())
last = st["prs"][str(f.state(ja)["pr"])]["comments"][-1]
check("the reviewer-failed escalation is posted on the PR and the issue is labeled",
      last.startswith("<!-- factory -->") and "### Factory: needs a human" in last and "silent-failures" in last
      and "factory:needs-human" in st["issues"]["45"]["labels"], (last, st["issues"]["45"]["labels"]))

jb, _ = accept("46", "medium", "none")
to_review(jb)
(f.dir(jb) / "round-1" / "review-code.md").write_text("Looks fine to me.\n")
review(jb, "silent-failures", "PASS")
f.job("advance", jb, "needs-human", "--reviewer-failed")
dec = (f.dir(jb) / "decision.md").read_text()
check("--reviewer-failed escalates an invalid review, naming it as having no verdict line",
      f.state(jb)["stage"] == "needs-human" and "Round 1 has no valid review from: code." in dec
      and "- `code`: round-1/review-code.md has no verdict line" in dec and "advisory" not in dec, dec)

jc, _ = accept("47", "medium", "none")
to_review(jc)
review(jc, "code", "PASS"); review(jc, "silent-failures", "CHANGES")
r = f.job("advance", jc, "needs-human", "--reviewer-failed", ok=False)
check("--reviewer-failed refuses when every review has a verdict, and changes nothing",
      r.returncode != 0 and "every review in round 1 has a verdict" in r.stderr and f.state(jc)["stage"] == "review"
      and not (f.dir(jc) / "decision.md").exists(), (r.stderr, f.state(jc)["stage"]))
r = f.job("advance", jc, "build", "--reviewer-failed", ok=False)
r2 = f.job("advance", j5, "needs-human", "--reviewer-failed", ok=False)
check("--reviewer-failed refuses for any move but review → needs-human, and changes nothing",
      r.returncode != 0 and "only for review → needs-human" in r.stderr and f.state(jc)["stage"] == "review"
      and r2.returncode != 0 and "only for review → needs-human" in r2.stderr and f.state(j5)["stage"] == "build"
      and not (f.dir(j5) / "decision.md").exists(), (r.stderr, r2.stderr))
r = f.job("advance", jc, "needs-human", "--force", ok=False)
check("advance takes no third argument but --reviewer-failed",
      r.returncode != 0 and "bad arguments" in r.stderr and f.state(jc)["stage"] == "review", r.stderr)

# Promoting a reviewer out of the trial: take it off advisory_reviewers and its CHANGES block again.
cfg = json.loads(cfg_path.read_text()); cfg["advisory_reviewers"] = ["db"]; cfg_path.write_text(json.dumps(cfg, indent=2))
j6, out = accept("36", "medium", "none")
to_review(j6)
review(j6, "code", "PASS"); review(j6, "silent-failures", "CHANGES"); f.job("sync", j6)
r = f.job("advance", j6, "approve", ok=False)
check("a reviewer taken off advisory_reviewers blocks again",
      "advisory" not in out and "advisory" not in f.state(j6)["agents"]
      and r.returncode != 0 and "reviews want CHANGES: silent-failures" in r.stderr, (out, r.stderr))
# Jobs already routed keep the advisory list they were routed with.
check("a job routed earlier keeps its advisory list", f.state(j2)["agents"]["advisory"] == ["silent-failures", "db"])

# ---- Agents and config agree -----------------------------------------------
cfg = json.loads(cfg_path.read_text())
routed = set()
for table in (cfg["review_routing"], cfg["surface_reviewers"]):
    for m in table.values():
        routed |= set(m)
agents = f.repo / ".claude/agents"
missing = [r for r in routed if not (agents / f"reviewer-{r}.md").exists()]
check("every reviewer cc-config.json routes has an agent file", not missing, missing)
bad = []
for r in routed - set(missing):
    text = (agents / f"reviewer-{r}.md").read_text()
    fm = text.split("---")[1]
    if f"\nname: reviewer-{r}\n" not in fm or "\nmodel:" in fm or f"round-<N>/review-{r}.md" not in text:
        bad.append(r)
check("each reviewer agent is named for its file, names no model, and writes review-<r>.md", not bad, bad)
READ_IN_FULL = "Read both files in full before you review: read a long file in parts until you reach its end, never only its start."
BEFORE_REPLY = ("## Before you reply\n\nYour review is the file `<job folder>/round-<N>/review-{r}.md`, not your reply. "
                "Until that file is written there is no review: the orchestrator goes by the file, never by your reply, "
                "so a reply without the file counts for nothing. Write the file before you reply. Then reply with one "
                "line: the first line of review-{r}.md as it is on disk, copied exactly, so your reply and your file "
                "can't disagree.")
squash = lambda s: " ".join(s.split())
bad = [r for r in sorted(routed - set(missing))
       if squash(READ_IN_FULL) not in squash((agents / f"reviewer-{r}.md").read_text())
       or squash(BEFORE_REPLY.format(r=r)) not in squash((agents / f"reviewer-{r}.md").read_text())]
check("every reviewer agent carries the same read-in-full and write-before-reply wording", not bad, bad)
surfaces = {s for d in json.loads(main_path.read_text())["deliverable_surfaces"].values() for s in d}
check("deliverable_surfaces names only configured surfaces", surfaces <= set(cfg["surface_reviewers"]), surfaces)
intake = (f.repo / ".claude/agents/intake.md").read_text()
check("intake defines every configured surface",
      all(re.search(rf"`{s}` if ", intake) for s in cfg["surface_reviewers"]), list(cfg["surface_reviewers"]))
dash = (f.repo / "factory/dashboard.html").read_text()
check("the dashboard orders every routed reviewer's file", all(f"'review-{r}'" in dash for r in routed), routed)
# Opal Works draws a lens station and a verdict chip per reviewer from this table.
world = (f.repo / "factory/floor/tables.js").read_text()
check("the floor page knows every routed reviewer", all(f'{{ "name": "{r}", "short": "' in world for r in routed), routed)

# ---- Agent models ----------------------------------------------------------
PIPELINE = ("intake", "spec-writer", "builder", "approver")
CC = lambda model, effort=None: {"providerInstanceId": "claudeCode", "model": model, **({"options": {"effort": effort}} if effort else {})}
cfg = json.loads(cfg_path.read_text())
cfg["model_targets"].update({"fable": CC("fable"), "opus-xhigh": CC("opus", "xhigh"), "opus-high": CC("opus", "high"),
                             "opus-max": CC("opus", "max"), "sonnet-low": CC("sonnet", "low")})
saved_cfg = json.dumps(cfg, indent=2); cfg_path.write_text(saved_cfg)


def set_models(**changes):
    cfg = json.loads(saved_cfg); cfg.update(changes); cfg_path.write_text(json.dumps(cfg, indent=2))


def set_agent_models(models):
    set_models(agent_models=models)


rs = {a: f.job("model", a, ok=False) for a in PIPELINE}
check("no agent_models: job model prints nothing and exits 0 for each of the four agents",
      all(r.returncode == 0 and r.stdout == "" and r.stderr == "" for r in rs.values()),
      {a: (r.returncode, r.stdout, r.stderr) for a, r in rs.items()})

set_agent_models({"intake": "fable", "builder": "sonnet"})
rs = {a: f.job("model", a, ok=False) for a in PIPELINE}
check("an agent agent_models lists gets its target's model",
      rs["builder"].stdout == "sonnet\n" and rs["intake"].stdout == "fable\n"
      and rs["builder"].returncode == 0 and rs["intake"].returncode == 0,
      {a: (r.returncode, r.stdout, r.stderr) for a, r in rs.items()})
check("an agent agent_models doesn't list gets nothing, and exits 0",
      all(rs[a].returncode == 0 and rs[a].stdout == "" for a in ("spec-writer", "approver")),
      {a: (r.returncode, r.stdout, r.stderr) for a, r in rs.items()})

set_agent_models({"reviewer-code": "opus"})
r = f.job("model", "builder", ok=False)
check("a reviewer key in agent_models is ignored with a warning",
      r.returncode == 0 and r.stdout == "" and "job: warning:" in r.stderr and "reviewer-code is ignored" in r.stderr,
      (r.returncode, r.stdout, r.stderr))
j7, _ = accept("37", "low", "none")
check("a reviewer key in agent_models doesn't change the reviewers' models",
      f.state(j7)["agents"]["reviewers"] == {"code": "sonnet"}, f.state(j7)["agents"])

for name, models in (('"builder": ""', {"builder": ""}), ('"builder": 5', {"builder": 5}),
                     ('"builder": null', {"builder": None}), ('"agent_models": []', []),
                     ("a name with no target", {"builder": "gpt"}),
                     ("an object", {"builder": {"model": "opus", "effort": "high"}})):
    set_agent_models(models)
    for cmd in ("model", "effort"):
        r = f.job(cmd, "builder", ok=False)
        check(f"agent_models with {name} is an error from job {cmd}",
              r.returncode != 0 and r.stdout == "" and "cc-config.json agent_models" in r.stderr
              and len(r.stderr.splitlines()) == 1 and (not isinstance(models, dict) or "builder" in r.stderr)
              and ("no target" not in name or ('"gpt"' in r.stderr and "opus, sonnet" in r.stderr))
              and ("object" not in name or "not an object" in r.stderr), (r.returncode, r.stdout, r.stderr))
cfg_path.write_text(saved_cfg)

r = f.job("model", "reviewer-code", ok=False)
check("job model refuses a reviewer and names the four agents",
      r.returncode != 0 and all(a in r.stderr for a in PIPELINE) and "review_routing" in r.stderr, r.stderr)

# ---- Targets Claude Code can start -----------------------------------------
LEVELS = "low, medium, high, xhigh, max"
for name, target, words in (
        ("another provider", {"providerInstanceId": "codex", "model": "opus"}, ['"claudeCode"', '"codex"']),
        ("a full model ID", {"providerInstanceId": "claudeCode", "model": "claude-opus-5-6"}, ["fable, opus, sonnet, haiku", '"claude-opus-5-6"']),
        ("an effort that isn't one", {"providerInstanceId": "claudeCode", "model": "opus", "options": {"effort": "extreme"}}, [LEVELS, '"extreme"']),
        ("an effort that isn't text", {"providerInstanceId": "claudeCode", "model": "opus", "options": {"effort": 5}}, ["options"]),
        ("an option that isn't effort", {"providerInstanceId": "claudeCode", "model": "opus", "options": {"reasoningEffort": "high"}}, ['"reasoningEffort"', "only effort"]),
        ("no model", {"providerInstanceId": "claudeCode"}, ["needs a model"]),
        ("an unknown key", {"providerInstanceId": "claudeCode", "model": "opus", "speed": "fast"}, ['"speed"']),
        ("a name for a value", "opus", ["must be an object"])):
    set_models(model_targets=dict(json.loads(saved_cfg)["model_targets"], odd=target))
    for cmd in ("model", "effort"):
        r = f.job(cmd, "builder", ok=False)
        check(f"a target with {name} is an error from job {cmd}, though no entry names it",
              r.returncode != 0 and r.stdout == "" and "cc-config.json model_targets: odd" in r.stderr
              and len(r.stderr.splitlines()) == 1 and all(w in r.stderr for w in words), (r.returncode, r.stdout, r.stderr))
set_models(model_targets=[])
r = f.job("model", "builder", ok=False)
check("model_targets that isn't an object is an error", r.returncode != 0 and "model_targets must be an object" in r.stderr, r.stderr)
cfg_path.write_text(saved_cfg)

# ---- Agent effort ----------------------------------------------------------
rs = {a: f.job("effort", a, ok=False) for a in PIPELINE}
check("no agent_models: job effort prints nothing and exits 0 for each of the four agents",
      all(r.returncode == 0 and r.stdout == "" and r.stderr == "" for r in rs.values()),
      {a: (r.returncode, r.stdout, r.stderr) for a, r in rs.items()})

set_agent_models({"builder": "opus-xhigh", "intake": "fable"})
ms = {a: f.job("model", a, ok=False) for a in PIPELINE}
es = {a: f.job("effort", a, ok=False) for a in PIPELINE}
check("a target with an effort gives job model its model and job effort its effort",
      ms["builder"].stdout == "opus\n" and es["builder"].stdout == "xhigh\n", (ms["builder"].stdout, es["builder"].stdout))
check("a target without one sets the model and no effort",
      ms["intake"].stdout == "fable\n" and es["intake"].stdout == "", (ms["intake"].stdout, es["intake"].stdout))
check("job effort for an agent agent_models doesn't list prints nothing",
      es["approver"].stdout == "" and es["spec-writer"].stdout == "", (es["approver"].stdout, es["spec-writer"].stdout))
check("job model and job effort exit 0, without warnings",
      all(r.returncode == 0 and r.stderr == "" for r in [*ms.values(), *es.values()]),
      {a: (ms[a].returncode, ms[a].stderr, es[a].returncode, es[a].stderr) for a in PIPELINE})

set_agent_models({"reviewer-code": "opus-high"})
r = f.job("effort", "builder", ok=False)
check("a reviewer key in agent_models is ignored with a warning by job effort too",
      r.returncode == 0 and r.stdout == "" and "job: warning:" in r.stderr and "reviewer-code is ignored" in r.stderr,
      (r.returncode, r.stdout, r.stderr))
cfg_path.write_text(saved_cfg)

r = f.job("effort", "reviewer-code", ok=False)
check("job effort refuses a reviewer, names the four agents and points at agents.effort",
      r.returncode != 0 and r.stdout == "" and all(a in r.stderr for a in PIPELINE) and "agents.effort" in r.stderr,
      r.stderr)


def set_routing(routing=None, surfaces=None):
    cfg = json.loads(saved_cfg); cfg["advisory_reviewers"] = ["silent-failures", "db"]
    cfg["review_routing"].update(routing or {}); cfg["surface_reviewers"].update(surfaces or {})
    cfg_path.write_text(json.dumps(cfg, indent=2))


set_routing({"medium": {"code": "opus-high", "silent-failures": "sonnet"}})
j9, out = accept("39", "medium", "none")
a = f.state(j9)["agents"]
check("route records models as strings and the effort of the reviewers whose target sets one",
      a["reviewers"] == {"code": "opus", "silent-failures": "sonnet"} and a["effort"] == {"code": "high"}, a)
check("route prints the effort after the model, before (advisory)",
      "code opus (high effort)," in out and "silent-failures sonnet (advisory)" in out and out.count("effort") == 1, out)

set_routing({"low": {"code": "sonnet"}})
j10, out = accept("40", "low", "none")
check("targets without effort record no effort key at all, and a native job no kind",
      f.state(j10)["agents"] == {"reviewers": {"code": "sonnet"}} and "effort" not in out, (f.state(j10)["agents"], out))

set_routing({"high": {"code": "opus-high", "silent-failures": "sonnet"}},
            {"security": {"security": "opus", "code": "sonnet"}})
j11, _ = accept("41", "high", "security")
a = f.state(j11)["agents"]
check("a surface entry without effort replaces a risk entry with one, leaving the reviewer no effort",
      a["reviewers"]["code"] == "sonnet" and "code" not in a.get("effort", {}) and "effort" not in a, a)

set_routing({"high": {"code": "opus-high", "silent-failures": "sonnet"}},
            {"security": {"security": "opus-max", "code": "sonnet-low"}})
j12, out = accept("42", "high", "security")
a = f.state(j12)["agents"]
check("a surface entry with effort sets it, replacing the risk entry's",
      a["reviewers"] == {"code": "sonnet", "silent-failures": "sonnet", "security": "opus"}
      and a["effort"] == {"code": "low", "security": "max"} and "security opus (max effort)" in out, (a, out))

issues = iter(("43", "44", "50", "51"))
for routing, surfaces, section, key, words in (
        ({"low": {"code": {"model": "sonnet", "effort": "high"}}}, None, "review_routing", "low.code", ["not an object"]),
        ({"high": {"code": "gpt"}}, None, "review_routing", "high.code", ['"gpt"', "model_targets"]),
        (None, {"db": {"db": {"effort": "high"}}}, "surface_reviewers", "db.db", ["not an object"]),
        (None, {"ui": {"ux": "sol"}}, "surface_reviewers", "ui.ux", ['"sol"', "cc-config.json model_targets"])):
    set_routing(routing, surfaces)
    jid = f.job("create", next(issues)).stdout.strip()
    (f.dir(jid) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\nDELIVERABLE: code\n\n"
                                          "## Summary\n- ok\n\n## Scope\nDo it.\n")
    r = f.bin("route", jid, ok=False)
    check(f"a bad {section} entry ({key}) makes route fail with one line naming it, though the job isn't routed there, "
          "and records nothing",
          r.returncode != 0 and r.stderr.startswith("route:") and len(r.stderr.splitlines()) == 1
          and f"cc-config.json {section}" in r.stderr and key in r.stderr and "Traceback" not in r.stderr
          and all(w in r.stderr for w in words) and not f.state(jid)["agents"],
          (r.returncode, r.stderr, f.state(jid)["agents"]))
cfg_path.write_text(saved_cfg)

# ---- The files a run reads -------------------------------------------------
cfg_path.unlink()
r, r2 = f.job("model", "builder", ok=False), f.bin("route", jid, ok=False)
check("a native run without cc-config.json is refused, by job and by route, in one line that names the file",
      all(x.returncode != 0 and "factory/cc-config.json is missing" in x.stderr and len(x.stderr.splitlines()) == 1 for x in (r, r2))
      and not f.state(jid)["agents"], (r.stderr, r2.stderr))
cfg_path.write_text(saved_cfg)
check("a native run reads no t3-config.json: there is none here", not (f.repo / "factory/t3-config.json").exists()
      and f.job("model", "builder", ok=False).returncode == 0)

# A config.json from before the model settings had their own files.
saved_main = main_path.read_text()
OLD = {"agent_models": {"builder": "opus"}, "review_routing": cfg["review_routing"], "surface_reviewers": cfg["surface_reviewers"],
       "advisory_reviewers": ["db"], "t3_targets": {}, "t3_default_reviewer": "sol", "t3_role_needs": {}}
for key, value in OLD.items():
    main_path.write_text(json.dumps(dict(json.loads(saved_main), **{key: value}), indent=2))
    r, r2 = f.job("summary", ok=False), f.bin("route", jid, ok=False)
    check(f"a config.json that still holds {key} is refused by job and by route, naming it and where it goes",
          all(x.returncode != 0 and f"- {key} → " in x.stderr and "INSTALL.md" in x.stderr and "Traceback" not in x.stderr
              and not any(f"- {k} → " in x.stderr for k in OLD if k != key) for x in (r, r2))
          and ("t3-config.json" if key.startswith("t3_t") or key == "t3_role_needs" else "removed" if key.startswith("t3_") else "cc-config.json")
          in r.stderr and not f.state(jid)["agents"], (r.stderr, r2.stderr))
main_path.write_text(json.dumps(dict(json.loads(saved_main), execution="native"), indent=2))
check("execution stays in config.json", f.job("summary", ok=False).returncode == 0)
main_path.write_text(saved_main)

no_model = [a for a in PIPELINE if "\nmodel:" not in (agents / f"{a}.md").read_text().split("---")[1]]
check("the four agents' frontmatter names a default model", not no_model, no_model)

check.finish()
