"""T3 Code targets: t3-config.json `model_targets` and the entries that name them, apart from cc-config.json's, the
snapshot `route` keeps on the job, `job t3 catalog` and `job t3 check` against orchestrator_capabilities results,
`execution` and `job lease take --t3|--native` choosing how a run starts its agents, and a job staying with the kind of
run that routed it until `route` moves it. GitHub issues (fake `gh`)."""
import json, os, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import Checks
from t3_support import CATALOG, COORD, LUNA, OTHER, SOL, T3Factory, catalog, launch

check = Checks()
f = T3Factory("t3-targets", range(1, 30))
said = lambda r: (r.returncode, r.stdout, r.stderr)
plain = lambda r: "Traceback" not in r.stderr
ACCEPT = "DECISION: ACCEPT\nRISK: {}\nSURFACES: none\nRESCOPED: no\nDELIVERABLE: code\n\n## Summary\n- ok\n\n## Scope\nx\n"


def routing(c):
    c["review_routing"]["high"]["code"] = "sol-deep"
    c["surface_reviewers"]["security"]["security"] = "opus"
    c["surface_reviewers"]["db"]["code"] = "opus"
    c["advisory_reviewers"] = ["silent-failures"]
f.set_config(routing)
native_before = (f.repo / "factory/cc-config.json").read_bytes()

# ---- The T3 run's own tables, resolved -----------------------------------------
low, _ = f.accept("1", "low")
high, _ = f.accept("2", "high", "security")
db, _ = f.accept("3", "high", "db")
files, out = f.accept("4", "low", deliverable="files")
t3_of = lambda jid: {r: t["target"] for r, t in f.state(jid)["agents"]["t3"].items()}
check("the same reviewer gets different targets at low and high risk",
      t3_of(low) == {"code": "sol"} and t3_of(high)["code"] == "sol-deep", (t3_of(low), t3_of(high)))
check("two distinct targets in one round", t3_of(high) == {"code": "sol-deep", "silent-failures": "sol", "security": "opus"}, t3_of(high))
check("a surface's entry replaces the risk's target", t3_of(db)["code"] == "opus", t3_of(db))
check("a deliverable's surface brings its reviewer and target", t3_of(files) == {"code": "opus", "db": "sol"}, t3_of(files))
check("the job says a T3 run routed it, with each target's model, no native effort, and t3-config.json's advisory list",
      f.state(low)["agents"] == {"reviewers": {"code": "gpt-6.2-sol"}, "kind": "t3", "t3": f.state(low)["agents"]["t3"]}
      and f.state(high)["agents"]["advisory"] == ["silent-failures"] and "advisory" not in f.state(files)["agents"]
      and "code claude-opus-5-6, db gpt-6.2-sol" in out.stdout, (f.state(low)["agents"], f.state(files)["agents"], out.stdout))
check("a target is kept resolved", f.state(high)["agents"]["t3"]["code"] == {
    "target": "sol-deep", "providerInstanceId": "codex", "model": "gpt-6.2-sol",
    "options": {"reasoningEffort": "xhigh", "serviceTier": "priority"}}, f.state(high)["agents"]["t3"]["code"])
r = f.act(None, "model", "builder")
check("job model is the native run's: it reads cc-config.json, which names no target for the builder",
      r.returncode == 0 and r.stdout == "" and r.stderr == "", said(r))

# ---- Bad config ---------------------------------------------------------------
good = f.snapshot()


def with_config(change, run):
    f.set_config(change)
    try:
        return run()
    finally:
        f.restore(good)


bad = f.job("create", "5").stdout.strip()
(f.dir(bad) / "intake.md").write_text(ACCEPT.format("low"), encoding="utf-8")
for name, change, words in [
    ("a name with no target", lambda c: c["review_routing"]["high"].update(code="nope"), ["t3-config.json review_routing: high.code", '"nope"', "t3-config.json model_targets", "sol-deep"]),
    ("a target only cc-config.json has", lambda c: c["review_routing"]["low"].update(code="sonnet"), ["low.code", '"sonnet"', "t3-config.json model_targets"]),
    ("an object for an entry", lambda c: c["surface_reviewers"]["db"].update(db={"model": "opus", "t3": "sol"}), ["surface_reviewers: db.db", "not an object"]),
    ("an agent with no such target", lambda c: c["agent_models"].update(builder="nope"), ["t3-config.json agent_models: builder", '"nope"']),
    ("a target with no model", lambda c: c["model_targets"].update(x={"providerInstanceId": "codex"}), ["model_targets: x", "model"]),
    ("a key among a target's", lambda c: c["model_targets"].update(x={"providerInstanceId": "codex", "model": "m", "apiKey": "s"}), ["apiKey", "T3 Code"]),
    ("options that aren't strings or booleans", lambda c: c["model_targets"]["sol"].update(options={"reasoningEffort": 3}), ["sol options"]),
    ("a target table that isn't one", lambda c: c.update(model_targets=[]), ["model_targets must be an object"]),
    ("advisory reviewers that aren't a list", lambda c: c.update(advisory_reviewers="db"), ["advisory_reviewers must be a list"]),
]:
    r = with_config(change, lambda: f.bin("route", bad, "--t3", ok=False))
    check(f"route refuses {name}, naming it, and records nothing", r.returncode == 1 and plain(r) and len(r.stderr.splitlines()) == 1
          and all(w in r.stderr for w in words) and not f.state(bad)["agents"], said(r))
saved_models = f.models.read_text(encoding="utf-8"); f.models.unlink()
r, r2 = f.bin("route", bad, "--t3", ok=False), f.bin("route", bad)
f.models.write_text(saved_models, encoding="utf-8")
check("without t3-config.json a T3 routing is refused, naming the file", r.returncode == 1 and "factory/t3-config.json is missing" in r.stderr
      and len(r.stderr.splitlines()) == 1, said(r))
check("and a native one records what it always did, from cc-config.json alone",
      f.state(bad)["agents"] == {"reviewers": {"code": "sonnet"}} and "code sonnet" in r2.stdout, (f.state(bad)["agents"], said(r2)))
r = f.bin("route", bad, "--t3", "--native", ok=False)
check("route takes one kind at most", r.returncode == 1 and "usage" in r.stderr, said(r))
check("no routing wrote to cc-config.json", (f.repo / "factory/cc-config.json").read_bytes() == native_before)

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
f.set_config(lambda c: c.update(execution="t3")); good = f.snapshot()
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
r = f.act(None, "spawned", bad, "reviewer-code", claude="s1")
check("and records its spawns as before", r.returncode == 0 and "t3" not in f.state(bad)["provenance"][-1]
      and f.state(bad)["provenance"][-1]["model"] == "sonnet", said(r))

# ---- A job belongs to the kind of run that routed it ------------------------------
events = lambda jid: [json.loads(l) for l in (f.dir(jid) / "events.jsonl").read_text(encoding="utf-8").splitlines()]
spawns = lambda jid: len(f.state(jid).get("provenance", []))
r = f.act(None, "spawned", files, "intake", claude="s1")
check("in intake, which ends with a routing, either kind of run starts the job's agent", r.returncode == 0, said(r))
f.act(None, "advance", db, "spec", claude="s1"); n = spawns(db)
for agent in ("spec-writer", "reviewer-code"):
    r = f.act(None, "spawned", db, agent, claude="s1")
    check(f"a native run starts no {agent} for a job a T3 run routed, and says how to move it", r.returncode == 1 and spawns(db) == n
          and all(w in r.stderr for w in (db, "a T3 run", "factory/t3-config.json", "factory/cc-config.json", f"factory/bin/route {db}", "Nothing was started")), said(r))
before = f.state(db)["agents"]
r = f.bin("route", db)
a = f.state(db)["agents"]
check("route, under the native run's lease, moves the job: cc-config.json's reviewers and advisory list replace the T3 run's",
      r.returncode == 0 and "moved to a native run" in r.stdout and a.pop("moved")
      and a == {"reviewers": {"code": "opus", "silent-failures": "sonnet", "db": "opus"}, "advisory": ["silent-failures", "db"]}
      and before["reviewers"] == {"code": "claude-opus-5-6", "silent-failures": "gpt-6.2-sol", "db": "gpt-6.2-sol"}, (said(r), a, before))
moved = [e for e in events(db) if e["event"] == "rerouted"]
check("the move is one event, with the reviewers before and after", len(moved) == 1 and moved[0]["from"] == {
    "kind": "t3", "reviewers": before["reviewers"], "advisory": ["silent-failures"]} and moved[0]["to"] == {
    "reviewers": a["reviewers"], "advisory": a["advisory"]}, moved)
r = f.act(None, "spawned", db, "spec-writer", claude="s1")
check("and the native run starts its agents", r.returncode == 0 and spawns(db) == n + 1, said(r))
r = f.bin("route", db, ok=False)
check("a job isn't routed twice for the same kind after intake", r.returncode == 1 and "already routed for a native run" in r.stderr
      and len([e for e in events(db) if e["event"] == "rerouted"]) == 1, said(r))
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
check("every role in t3-config.json can run", r.returncode == 0 and "- builder → opus: claudeAgent / claude-opus-5-6" in r.stdout
      and "- reviewer-code (high) → sol-deep: codex / gpt-6.2-sol" in r.stdout, said(r))
check("options left out are sent as the catalog's defaults, so a child inherits none from its coordinator",
      '- builder → opus: claudeAgent / claude-opus-5-6 {"effort": "high", "ultracode": false}' in r.stdout
      and '- reviewer-ux (ui) → sol: codex / gpt-6.2-sol {"reasoningEffort": "medium", "serviceTier": "default"}' in r.stdout, r.stdout)
check("a catalog of this run lets it change jobs", f.act(COORD, "create", "6", claude="s1").returncode == 0)


def verdict(target, data=None):
    """What `t3 check` says of a config whose every reviewer runs on `target`."""
    def change(c):
        c["model_targets"] = {"x": target, "opus": c["model_targets"]["opus"]}
        for table in (*c["review_routing"].values(), *c["surface_reviewers"].values()):
            for reviewer in table:
                table[reviewer] = "x"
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
r = with_config(lambda c: c["model_targets"].update(sol=codex("gpt-9")), lambda: (f.act(COORD, "t3", "check"), f.state(low)["agents"]["t3"]))
check("editing a target doesn't change a routed job's", r[0].returncode == 1 and r[1]["code"]["model"] == "gpt-6.2-sol", (said(r[0]), r[1]))
r = with_config(lambda c: c["agent_models"].pop("approver"), lambda: f.act(COORD, "t3", "check"))
check("a role with no target is named, with where to set it", r.returncode == 1 and "factory/t3-config.json agent_models.approver" in r.stderr, said(r))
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

# ---- A T3 run and a job a native run routed ------------------------------------
f.start()
r = f.act(COORD, "t3", "next", db)
check("a T3 run stops on a job a native run routed, and says how to move it", r.returncode == 0 and r.stdout.startswith(f"STOP {db} was routed by a native run")
      and all(w in r.stdout for w in ("factory/cc-config.json", "factory/t3-config.json", f"factory/bin/route {db}")) and r.stdout.count("\n") == 1, said(r))
r, r2 = f.act(COORD, "t3", "dispatch", db, "spec-writer"), f.act(COORD, "t3", "check", db)
check("and starts none of its agents", all(x.returncode == 1 and f"factory/bin/route {db}" in x.stderr for x in (r, r2))
      and not f.state(db).get("attempts"), (said(r), said(r2)))
check("other jobs of the run go on", f.act(COORD, "t3", "next", low).stdout == "DISPATCH intake\n")
r = f.bin("route", db)
a = f.state(db)["agents"]
check("route, under the T3 run's lease, moves it back: t3-config.json's reviewers, targets and advisory list", r.returncode == 0
      and "moved to a T3 run" in r.stdout and a["kind"] == "t3" and a["reviewers"] == before["reviewers"] and a["t3"] == before["t3"]
      and a["advisory"] == ["silent-failures"] and len([e for e in events(db) if e["event"] == "rerouted"]) == 2, (said(r), a))
check("and the T3 run starts its agents", f.act(COORD, "t3", "next", db).stdout == "DISPATCH spec-writer\n")
child = launch(f, db, "spec-writer")
r = f.bin("route", db, "--native", ok=False)
check("a job doesn't move while one of its agents is at work", r.returncode == 1 and "can't move while an agent is at work" in r.stderr
      and child.id in r.stderr and f.state(db)["agents"]["kind"] == "t3", said(r))

# A job routed before the model configs were split: native models, and T3 targets for the reviewers that had one.
def old_record(jid, t3):
    path = f.dir(jid) / "job.json"; state = json.loads(path.read_text(encoding="utf-8"))
    state["agents"] = {"reviewers": {"code": "sonnet", "silent-failures": "sonnet"}, "effort": {"code": "high"}, "t3": t3}
    state["stage"] = "spec"
    path.write_text(json.dumps(state, indent=2), encoding="utf-8")
target = f.state(low)["agents"]["t3"]["code"]
old_record(high, {"code": target, "silent-failures": target})
check("an old record with a target for every reviewer is one a T3 run takes", f.act(COORD, "t3", "next", high).stdout.startswith("DISPATCH"))
old_record(high, {"code": target})
r = f.act(COORD, "t3", "next", high)
check("one without is a native run's, until route moves it", r.stdout.startswith(f"STOP {high} was routed by a native run"), said(r))
f.act(COORD, "lease", "release"); f.act(None, "lease", "take", "--no-watch", "--native", claude="s1")
for t3 in ({"code": target}, {}):
    old_record(high, t3)
    r = f.act(None, "spawned", high, "reviewer-code", claude="s1")
    check(f"a native run takes an old record with {len(t3)} T3 targets, effort and all", r.returncode == 0
          and (f.state(high)["provenance"][-1]["model"], f.state(high)["provenance"][-1]["effort"]) == ("sonnet", "high"), said(r))
check.finish()
