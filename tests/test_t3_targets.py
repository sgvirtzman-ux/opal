"""T3 Code targets: config.json `t3_targets`, `t3` references beside native models, `t3_default_reviewer`, the
snapshot `route` keeps on the job, `job t3 catalog` and `job t3 check` against orchestrator_capabilities results,
and `execution` and `job lease take --t3|--native` choosing how a run starts its agents. GitHub issues (fake `gh`)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Checks
from t3_support import CATALOG, COORD, LUNA, OTHER, SOL, T3Factory, catalog

check = Checks()
f = T3Factory("t3-targets", range(1, 30))
said = lambda r: (r.returncode, r.stdout, r.stderr)
plain = lambda r: "Traceback" not in r.stderr


def routing(c):
    c["review_routing"]["high"]["code"] = {"model": "opus", "t3": "sol-deep"}
    c["review_routing"]["low"]["code"] = {"model": "sonnet", "effort": "high", "t3": "sol"}
    c["surface_reviewers"]["security"]["security"] = {"model": "opus", "t3": "opus"}
    c["surface_reviewers"]["db"]["code"] = {"model": "opus", "t3": "opus"}
saved = f.config.read_text(encoding="utf-8")
f.set_config(routing)

# ---- The same tables, resolved for T3 and native -----------------------------
low, _ = f.accept("1", "low")
high, _ = f.accept("2", "high", "security")
db, _ = f.accept("3", "high", "db")
files, _ = f.accept("4", "low", deliverable="files")
t3_of = lambda jid: {r: t["target"] for r, t in f.state(jid)["agents"]["t3"].items()}
check("the same reviewer gets different targets at low and high risk",
      t3_of(low) == {"code": "sol"} and t3_of(high)["code"] == "sol-deep", (t3_of(low), t3_of(high)))
check("two distinct targets in one round, and the default for an entry with none",
      t3_of(high) == {"code": "sol-deep", "silent-failures": "sol", "security": "opus"}, t3_of(high))
check("a surface's entry replaces the risk's target", t3_of(db)["code"] == "opus", t3_of(db))
check("a deliverable's surface brings its reviewer and target", t3_of(files) == {"code": "opus", "db": "sol"}, t3_of(files))
check("native models, effort and advisory status are as they were",
      f.state(low)["agents"]["reviewers"] == {"code": "sonnet"} and f.state(low)["agents"]["effort"] == {"code": "high"}
      and f.state(high)["agents"]["advisory"] == ["silent-failures"], f.state(low)["agents"])
check("a target is kept resolved", f.state(high)["agents"]["t3"]["code"] == {
    "target": "sol-deep", "providerInstanceId": "codex", "model": "gpt-6.2-sol",
    "options": {"reasoningEffort": "xhigh", "serviceTier": "priority"}}, f.state(high)["agents"]["t3"]["code"])
r = f.act(None, "model", "builder")
check("job model prints nothing for an entry with only t3", r.returncode == 0 and r.stdout == "", said(r))

# ---- Bad config ---------------------------------------------------------------
good = f.config.read_text(encoding="utf-8")


def with_config(change, run):
    f.set_config(change)
    try:
        return run()
    finally:
        f.config.write_text(good, encoding="utf-8")


bad = f.job("create", "5").stdout.strip()
(f.dir(bad) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Scope\nx\n", encoding="utf-8")
for name, change, words in [
    ("an unknown target", lambda c: c["review_routing"]["high"].update(code={"model": "opus", "t3": "nope"}), ["high.code", '"nope"', "t3_targets"]),
    ("an unknown default", lambda c: c.update(t3_default_reviewer="nope"), ["t3_default_reviewer", '"nope"']),
    ("a target with no model", lambda c: c["t3_targets"].update(x={"providerInstanceId": "codex"}), ["t3_targets: x", "model"]),
    ("a key among a target's", lambda c: c["t3_targets"].update(x={"providerInstanceId": "codex", "model": "m", "apiKey": "s"}), ["apiKey", "T3 Code"]),
    ("options that aren't strings or booleans", lambda c: c["t3_targets"]["sol"].update(options={"reasoningEffort": 3}), ["sol options"]),
    ("a target table that isn't one", lambda c: c.update(t3_targets=[]), ["t3_targets must be an object"]),
]:
    r = with_config(change, lambda: f.bin("route", bad, ok=False))
    check(f"route refuses {name}, naming it, and records nothing", r.returncode == 1 and plain(r)
          and all(w in r.stderr for w in words) and not f.state(bad)["agents"], said(r))
r = with_config(lambda c: c["agent_models"].update(builder={"t3": "nope"}), lambda: f.act(None, "model", "builder"))
check("a bad agent_models target is refused", r.returncode == 1 and "builder" in r.stderr and '"nope"' in r.stderr, said(r))


def legacy(c):
    for k in ("t3_targets", "t3_default_reviewer", "agent_models"):
        c.pop(k)
    c["review_routing"]["low"]["code"] = "sonnet"
    c["review_routing"]["high"]["code"] = "opus"
    c["surface_reviewers"]["security"]["security"] = "opus"
    c["surface_reviewers"]["db"].pop("code")
r = with_config(legacy, lambda: f.bin("route", bad))
check("a config with no T3 settings records what it always did",
      f.state(bad)["agents"] == {"reviewers": {"code": "sonnet"}}, f.state(bad)["agents"])

# ---- How a run starts its agents ------------------------------------------------
free = lambda: f.lease.unlink(missing_ok=True)
r = f.act(None, "lease", "take", "--t3", claude="s1")
check("--t3 outside T3 Code is refused: what's missing, who needs it, and how to start", r.returncode == 1
      and not f.lease.exists() and all(w in r.stderr for w in ("T3CODE_THREAD_ID", "delegate_task", "builder → opus", "reviewer-code (high) → sol-deep",
                                                               "factory-t3", "--native")), said(r))
r = f.act(None, "lease", "take", claude="s1")
check("with no `execution`, a plain take is native, as before", r.returncode == 0
      and "execution" not in json.loads(f.lease.read_text()), said(r))
free()
f.set_config(lambda c: c.update(execution="t3")); good = f.config.read_text(encoding="utf-8")
jobs_before = sorted(p.name for p in (f.repo / "factory/jobs").iterdir() if p.is_dir())
for name, env in [("an interactive terminal", {}), ("a scheduled `claude -p`", {"claude": "s1", "CLAUDE_CODE_ENTRYPOINT": "sdk-cli"})]:
    r = f.act(None, "lease", "take", "--no-watch", **env)
    check(f"execution t3 stops {name} before anything starts", r.returncode == 1 and not f.lease.exists()
          and "delegate_task" in r.stderr and "intake → opus" in r.stderr and "T3 Code" in r.stderr
          and jobs_before == sorted(p.name for p in (f.repo / "factory/jobs").iterdir() if p.is_dir()), said(r))
r = f.act(COORD, "lease", "take", claude="s1")
check("execution t3, taken without --t3 in a T3 thread, points at the factory-t3 skill",
      r.returncode == 1 and "factory-t3" in r.stderr and not f.lease.exists(), said(r))
r = f.act(None, "lease", "take", "--no-watch", "--native", claude="s1")
check("--native runs on Claude Code's own agents all the same", r.returncode == 0
      and "execution" not in json.loads(f.lease.read_text()), said(r))
r = f.act(None, "spawned", low, "reviewer-code", claude="s1")
check("and records its spawns as before", r.returncode == 0 and "t3" not in f.state(low)["provenance"][-1], said(r))
free()
r = with_config(lambda c: c.update(execution="codex"), lambda: f.act(None, "lease", "take", claude="s1"))
check("a bad `execution` is refused", r.returncode == 1 and "execution" in r.stderr and not f.lease.exists(), said(r))

# ---- The catalog ------------------------------------------------------------------
r = f.act(COORD, "t3", "catalog", stdin=CATALOG)
check("a catalog needs the lease first", r.returncode == 1 and "lease take --t3" in r.stderr, said(r))
r = f.act(COORD, "lease", "take", "--no-watch", "--t3", claude="s1")
lease = json.loads(f.lease.read_text())
check("--t3 takes the lease for the thread, not the Claude Code session",
      r.returncode == 0 and lease["holder"] == f"t3:{COORD}" and lease["execution"] == "t3", (said(r), lease))
r = f.act(COORD, "create", "6", claude="s1")
check("a T3 run changes no job until its catalog is read", r.returncode == 1 and "orchestrator_capabilities" in r.stderr
      and "intake → opus" in r.stderr, said(r))
for name, text in [("text", "nope"), ("another tool's result", "{}"), ("a provider with no id", json.dumps(catalog(providers=[{}])))]:
    r = f.act(COORD, "t3", "catalog", stdin=text)
    check(f"{name} isn't taken for a catalog", r.returncode == 1 and plain(r) and not (f.repo / "factory/jobs/t3-catalog.json").exists(), said(r))
r = f.act(COORD, "t3", "catalog", stdin=CATALOG)
check("the example's targets can run: claudeAgent / claude-opus-5-6 and codex / gpt-6.2-sol",
      r.returncode == 0 and r.stdout == "T3 CATALOG: 3 of 3 targets can run\n", said(r))
r = f.act(COORD, "t3", "check")
check("every role in config.json can run", r.returncode == 0 and "- builder → opus: claudeAgent / claude-opus-5-6" in r.stdout
      and "- reviewer-code (high) → sol-deep: codex / gpt-6.2-sol" in r.stdout, said(r))
check("options left out are sent as the catalog's defaults, so a child inherits none from its coordinator",
      '- builder → opus: claudeAgent / claude-opus-5-6 {"effort": "high", "ultracode": false}' in r.stdout
      and '- reviewer-ux (ui) → sol: codex / gpt-6.2-sol {"reasoningEffort": "medium", "serviceTier": "default"}' in r.stdout, r.stdout)
check("a catalog of this run lets it change jobs", f.act(COORD, "create", "6", claude="s1").returncode == 0)


def verdict(target, data=None):
    """What `t3 check` says of a config whose every reviewer runs on `target`."""
    def change(c):
        c["t3_targets"] = {"x": target, "opus": c["t3_targets"]["opus"]}
        c["t3_default_reviewer"] = "x"
        for table in (*c["review_routing"].values(), *c["surface_reviewers"].values()):
            for reviewer in table:
                table[reviewer] = "sonnet"
    def run():
        if data:
            f.act(COORD, "t3", "catalog", stdin=data)
        return f.act(COORD, "t3", "check")
    return with_config(change, run)


codex = lambda model="gpt-6.2-sol", **options: {"providerInstanceId": "codex", "model": model, "options": options}
for name, target, words in [
    ("a disabled provider", {"providerInstanceId": "kiro", "model": "default"}, ["kiro", "disabled"]),
    ("an unknown provider instance", {"providerInstanceId": "codex-2", "model": "gpt-6.2-sol"}, ["codex-2", "no provider instance"]),
    ("a provider that can't work for another's coordinator", {"providerInstanceId": "solo", "model": "solo-1"}, ["solo", "another provider"]),
    ("a model a full list doesn't have", {"providerInstanceId": "claudeAgent", "model": "claude-opus-9"}, ["has no model claude-opus-9"]),
    ("a model a shortened list doesn't show, asking for a search", codex("gpt-6-luna"), ["gpt-6-luna", "search", "--search gpt-6-luna"]),
    ("Claude's option name on another provider", codex(effort="high"), ["no option effort", "reasoningEffort"]),
    ("a value the option doesn't take", codex(reasoningEffort="huge"), ["reasoningEffort must be one of", "ultra"]),
    ("a value of the wrong type", codex(serviceTier=True), ["serviceTier must be one of"]),
    ("a string where the option takes true or false",
     {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6", "options": {"ultracode": "true"}}, ["ultracode must be one of: false, true"]),
]:
    r = verdict(target)
    check(f"t3 check refuses {name}", r.returncode == 1 and plain(r) and "T3 CHECK: FAIL" in r.stderr and "reviewer-code" in r.stderr
          and all(w in r.stderr for w in words), said(r))
for name, target in [("reasoningEffort and serviceTier where advertised", codex(reasoningEffort="ultra", serviceTier="priority")),
                     ("a provider instance and model this repo has never named", {"providerInstanceId": "acme-lab", "model": "acme/one"})]:
    r = verdict(target)
    check(f"t3 check takes {name}", r.returncode == 0, said(r))
r = verdict(codex(), catalog(features={"appOwnedSubagents": False, "asyncPolling": True, "cancellation": True}))
check("a coordinator that can't delegate is refused, whatever its provider", r.returncode == 1 and "delegate_task" in r.stderr, said(r))

f.act(COORD, "t3", "catalog", stdin=CATALOG)
found = catalog(providers=[dict(CATALOG["providers"][0], models=[LUNA])]); found["providers"][0].pop("omittedModels")
empty = catalog(providers=[dict(CATALOG["providers"][0], models=[])])
f.act(COORD, "t3", "catalog", "--search", "gpt-9", stdin=empty)
r = verdict(codex("gpt-9"))
check("a searched-for model T3 doesn't have is unavailable, with no second search asked for",
      r.returncode == 1 and "codex has no model gpt-9" in r.stderr and "--search" not in r.stderr, said(r))
f.act(COORD, "t3", "catalog", "--search", "gpt-6-luna", stdin=found)
r = verdict(codex("gpt-6-luna", reasoningEffort="high"))
check("a search adds a model to the catalog, with its own options", r.returncode == 0, said(r))
r = f.act(COORD, "t3", "check")
check("and keeps the models it had", r.returncode == 0, said(r))

# ---- A job keeps the targets it was given ---------------------------------------
r = with_config(lambda c: c["t3_targets"].update(sol=codex("gpt-9")), lambda: (f.act(COORD, "t3", "check"), f.state(low)["agents"]["t3"]))
check("editing a target doesn't change a routed job's", r[0].returncode == 1 and r[1]["code"]["model"] == "gpt-6.2-sol", (said(r[0]), r[1]))
r = with_config(lambda c: c["agent_models"].pop("approver"), lambda: f.act(COORD, "t3", "check"))
check("a role with no target is named, with where to set it", r.returncode == 1 and "agent_models.approver" in r.stderr, said(r))
r = f.act(COORD, "t3", "check", low)
check("t3 check <job> looks only at what the job's stage starts", r.returncode == 0 and r.stdout.count("\n- ") == 1
      and "intake → opus" in r.stdout, said(r))

# ---- Identity ---------------------------------------------------------------------
r = f.act(COORD, "lease")
check("the lease names itself this session's, by thread alone", "(this session)" in r.stdout and "execution: t3" in r.stdout, said(r))
r = f.act(COORD, "spawned", low, "reviewer-code", claude="s1")
check("a T3 run refuses the native spawn record", r.returncode == 1 and "job t3" in r.stderr, said(r))
r = f.act(OTHER, "lease", "take", "--t3")
check("another thread can't take a fresh lease", r.returncode == 1 and f"t3:{COORD}" in r.stderr, said(r))
r = f.act(OTHER, "create", "7")
check("nor change a job, with no Claude Code session id at all", r.returncode == 1 and "holds the factory's lease" in r.stderr, said(r))
r = f.act(COORD, "lease", "release", claude="s-after-restart")
check("the thread releases it after its Claude Code session changed", r.returncode == 0 and not f.lease.exists(), said(r))
f.act(COORD, "lease", "take", "--t3")
r = f.act(COORD, "t3", "check")
check("a new lease reads the catalog again", r.returncode == 1 and "orchestrator_capabilities" in r.stderr, said(r))
check.finish()
