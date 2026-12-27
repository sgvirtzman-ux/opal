"""Runtime selection and binding. Keep the original route separate from the models it selected."""
import json
from copy import deepcopy

CLAUDE_EFFORTS = ("low", "medium", "high", "xhigh", "max")
CODEX_EFFORTS = (*CLAUDE_EFFORTS, "ultra")
PIPELINE = {"intake": "intake", "spec": "spec-writer", "build": "builder", "approve": "approver"}


def parse(argv):
    args = list(argv)
    if "--runtime" not in args:
        return "claude", args
    i = args.index("--runtime")
    if i + 1 == len(args) or args.count("--runtime") != 1 or args[i+1] not in ("claude", "codex"):
        raise ValueError("expected one --runtime claude or --runtime codex")
    runtime = args[i+1]
    del args[i:i+2]
    return runtime, args


def check(job, runtime):
    current = job.get("runtime", "claude")
    if current != runtime:
        raise ValueError(f"{job['id']} belongs to {current}; before working in {runtime}, "
                         f"stop the old session and run job resume {job['id']} --runtime {runtime}")


def codex(config, tier, effort=None):
    settings = config.get("runtimes", {})
    if isinstance(settings, dict):
        settings = settings.get("codex", {})
    tiers = settings.get("tiers") if isinstance(settings, dict) else None
    entry = tiers.get(tier) if isinstance(tiers, dict) else None
    if not isinstance(entry, dict) or not isinstance(entry.get("model"), str) or not entry["model"].strip():
        raise ValueError(f"unmapped tier {tier!r}: set model and effort in config.json runtimes.codex.tiers")
    if entry.get("effort") not in CODEX_EFFORTS or (effort is not None and effort not in CODEX_EFFORTS):
        raise ValueError(f"invalid Codex effort for {tier!r}; choose from {', '.join(CODEX_EFFORTS)}")
    return {"model": entry["model"].strip(), "effort": effort or entry["effort"]}


def reviewer_entry(section, key, value, efforts):
    """One review_routing or surface_reviewers entry as (model, effort or None); raises ValueError on a bad one."""
    if isinstance(value, str) and value.strip():
        return value, None
    if not isinstance(value, dict):
        raise ValueError(f"config.json {section}: {key} must be a model name or an object with model and effort, "
            f"not {json.dumps(value)}")
    for k in value:
        if k not in ("model", "effort"):
            raise ValueError(f"config.json {section}: {key} has unknown key {json.dumps(k)}; only model and effort are allowed")
    if "model" not in value:
        raise ValueError(f"config.json {section}: {key} has no model")
    if not isinstance(value["model"], str) or not value["model"].strip():
        raise ValueError(f"config.json {section}: {key} model must be a model name, not {json.dumps(value['model'])}")
    if "effort" in value and (not isinstance(value["effort"], str) or value["effort"] not in efforts):
        raise ValueError(f"config.json {section}: {key} effort must be one of {', '.join(efforts)}, "
            f"not {json.dumps(value['effort'])}")
    return value["model"], value.get("effort")


def review_table(config, section, runtime):
    """config.json review_routing or surface_reviewers, every entry checked: {name: {reviewer: (model, effort)}}."""
    efforts = CODEX_EFFORTS if runtime == "codex" else CLAUDE_EFFORTS
    entries_by_name = config.get(section, {})
    if not isinstance(entries_by_name, dict):
        raise ValueError(f"config.json {section} must be an object")
    parsed = {}
    for name, entries in entries_by_name.items():
        if not isinstance(entries, dict):
            raise ValueError(f"config.json {section}: {name} must be an object, not {json.dumps(entries)}")
        parsed[name] = {r: reviewer_entry(section, f"{name}.{r}", v, efforts) for r, v in entries.items()}
    return parsed


def bind(config, route, runtime):
    """Resolve an immutable snapshot of the reviewer set, including explicit effort overrides."""
    agents = deepcopy(route)
    if runtime == "claude":
        if any(e not in CLAUDE_EFFORTS for e in agents.get("effort", {}).values()):
            raise ValueError("review route has an unsupported Claude effort")
        return agents
    for name, tier in route["reviewers"].items():
        choice = codex(config, tier, route.get("effort", {}).get(name))
        agents["reviewers"][name] = choice["model"]
        agents.setdefault("effort", {})[name] = choice["effort"]
    return agents


def record(job, runtime):
    """A new entry on each transition and takeover. Never relabel an earlier reviewer's verdict."""
    stage = job["stage"]
    entry = {"stage": stage, "round": job["round"], "runtime": runtime, "agents": {}}
    job.setdefault("stages", []).append(entry)
    job["runtime"] = runtime
    return entry
