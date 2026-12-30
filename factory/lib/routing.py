"""Which model runs each role: config.json's agent_models, review_routing and surface_reviewers.

An entry is a model name, or an object with `model`, `effort` and `t3`. The
first two are Claude Code's own. `t3` names a target in config.json's
`t3_targets`: the T3 Code provider instance, model and options that run the
role when a job goes through T3 Code. `t3_default_reviewer` names the target
of every reviewer whose entry names none.

`route` and `job` both read the tables through here, so the native path and
the T3 path can't disagree on who reviews a job.
"""

import json

EFFORTS = ("low", "medium", "high", "xhigh", "max")
AGENT_MODELS = ("intake", "spec-writer", "builder", "approver")
TARGET_KEYS = ("providerInstanceId", "model", "options")


class ConfigError(Exception):
    """A bad entry in config.json; the message is a sentence for the user."""


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def t3_targets(config):
    """config.json t3_targets, every one checked: {name: {"providerInstanceId", "model", "options"}}.

    Which options a model takes is the live catalog's to say (factory/lib/t3.py); here only their shape is."""
    targets = config.get("t3_targets", {})
    if not isinstance(targets, dict):
        raise ConfigError(f"config.json t3_targets must be an object, not {json.dumps(targets)}")
    parsed = {}
    for name, value in targets.items():
        where = f"config.json t3_targets: {name}"
        if not isinstance(value, dict):
            raise ConfigError(f"{where} must be an object with providerInstanceId, model and options, "
                              f"not {json.dumps(value)}")
        for k in value:
            if k not in TARGET_KEYS:
                raise ConfigError(f"{where} has unknown key {json.dumps(k)}; only providerInstanceId, model and "
                                  "options are allowed (sign-ins and keys stay in T3 Code)")
        for k in ("providerInstanceId", "model"):
            if not _name(value.get(k)):
                raise ConfigError(f"{where} needs a {k}, not {json.dumps(value.get(k))}")
        options = value.get("options", {})
        if not isinstance(options, dict) or not all(isinstance(v, (str, bool)) for v in options.values()):
            raise ConfigError(f"{where} options must be an object of strings and true or false, "
                              f"not {json.dumps(options)}")
        parsed[name] = {"providerInstanceId": value["providerInstanceId"].strip(), "model": value["model"].strip(),
                        "options": dict(options)}
    return parsed


def _t3_ref(config, where, value):
    """An entry's `t3`, checked to name one of t3_targets."""
    targets = t3_targets(config)
    if not isinstance(value, str) or value not in targets:
        raise ConfigError(f"{where} names T3 target {json.dumps(value)}, which isn't in config.json t3_targets "
                          f"({', '.join(targets) or 'none are set'})")
    return value


def default_reviewer(config):
    """The target config.json t3_default_reviewer names, or None."""
    if "t3_default_reviewer" not in config:
        return None
    return _t3_ref(config, "config.json t3_default_reviewer", config["t3_default_reviewer"])


def agent_model_entry(config, key, value):
    """One agent_models entry with only the keys it sets: {"model"?, "effort"?, "t3"?}."""
    where = f"config.json agent_models: {key}"
    if _name(value):
        return {"model": value.strip()}
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a model name or an object with model and effort, not {json.dumps(value)}")
    if not value:
        raise ConfigError(f"{where} must set model, effort or both, not {{}}")
    for k in value:
        if k not in ("model", "effort", "t3"):
            raise ConfigError(f"{where} has unknown key {json.dumps(k)}; only model and effort are allowed, and t3 "
                              "for a T3 Code target")
    entry = {}
    if "model" in value:
        if not _name(value["model"]):
            raise ConfigError(f"{where} model must be a model name, not {json.dumps(value['model'])}")
        entry["model"] = value["model"].strip()
    if "effort" in value:
        if value["effort"] not in EFFORTS:
            raise ConfigError(f"{where} effort must be one of {', '.join(EFFORTS)}, not {json.dumps(value['effort'])}")
        entry["effort"] = value["effort"]
    if "t3" in value:
        entry["t3"] = _t3_ref(config, where, value["t3"])
    return entry


def agent_models(config):
    """config.json agent_models, every entry checked: {agent: entry}. Keys that aren't one of the four are kept."""
    models = config.get("agent_models", {})
    if not isinstance(models, dict):
        raise ConfigError(f"config.json agent_models must be an object, not {json.dumps(models)}")
    return {key: agent_model_entry(config, key, value) for key, value in models.items()}


def reviewer_entry(config, section, key, value):
    """One review_routing or surface_reviewers entry: {"model", "effort"?, "t3"?}."""
    where = f"config.json {section}: {key}"
    if _name(value):
        return {"model": value}
    if not isinstance(value, dict):
        raise ConfigError(f"{where} must be a model name or an object with model and effort, not {json.dumps(value)}")
    for k in value:
        if k not in ("model", "effort", "t3"):
            raise ConfigError(f"{where} has unknown key {json.dumps(k)}; only model and effort are allowed, and t3 "
                              "for a T3 Code target")
    if "model" not in value:
        raise ConfigError(f"{where} has no model")
    if not _name(value["model"]):
        raise ConfigError(f"{where} model must be a model name, not {json.dumps(value['model'])}")
    if "effort" in value and value["effort"] not in EFFORTS:
        raise ConfigError(f"{where} effort must be one of {', '.join(EFFORTS)}, not {json.dumps(value['effort'])}")
    entry = {"model": value["model"]}
    if "effort" in value:
        entry["effort"] = value["effort"]
    if "t3" in value:
        entry["t3"] = _t3_ref(config, where, value["t3"])
    return entry


def reviewer_table(config, section):
    """review_routing or surface_reviewers, every entry checked: {name: {reviewer: entry}}."""
    parsed = {}
    for name, entries in config.get(section, {}).items():
        if not isinstance(entries, dict):
            raise ConfigError(f"config.json {section}: {name} must be an object, not {json.dumps(entries)}")
        parsed[name] = {r: reviewer_entry(config, section, f"{name}.{r}", v) for r, v in entries.items()}
    return parsed


def routed(config, intake):
    """The reviewers a job gets, from intake's risk, surfaces and deliverable: {reviewer: entry}.

    A surface's entry replaces the risk's for the same reviewer, and a later surface's an earlier one's."""
    if "review_routing" not in config:
        raise ConfigError("config.json has no review_routing section")
    routing, surface_reviewers = reviewer_table(config, "review_routing"), reviewer_table(config, "surface_reviewers")
    risk = routing.get(intake["risk"])
    if not risk:
        raise ConfigError(f"risk {intake['risk']!r} isn't in config.json review_routing ({', '.join(routing)})")
    entries = dict(risk)
    surfaces = list(intake["surfaces"])
    for surface in config.get("deliverable_surfaces", {}).get(intake.get("deliverable", "code"), []):
        if surface not in surfaces:
            surfaces.append(surface)
    for surface in surfaces:
        extra = surface_reviewers.get(surface)
        if extra is None:
            raise ConfigError(f"surface {surface!r} isn't in config.json surface_reviewers "
                              f"({', '.join(surface_reviewers)})")
        entries.update(extra)
    return entries


def resolve(config, name):
    """A target as a job keeps it: its name in config.json, and what the name stood for then."""
    return {"target": name, **t3_targets(config)[name]}


def reviewer_targets(config, entries):
    """The T3 target of each routed reviewer that has one: {reviewer: resolved target}."""
    default = default_reviewer(config)
    names = {r: entry.get("t3", default) for r, entry in entries.items()}
    return {r: resolve(config, name) for r, name in names.items() if name}
