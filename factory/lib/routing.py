"""Which model runs each role: the model config of the run's kind.

A run is one of two kinds, and each has its own file beside config.json:

- native: Claude Code's own agents. factory/cc-config.json.
- t3:     T3 Code child tasks. factory/t3-config.json.

Both hold the same five keys. `model_targets` names the targets: each is
`{"providerInstanceId", "model", "options"}`. Every entry of `agent_models`,
`review_routing` and `surface_reviewers` is the name of a target in the same
file, and nothing else. `advisory_reviewers` lists the reviewers whose CHANGES
never hold a job.

In cc-config.json a target's provider is `claudeCode`, its model one of Claude
Code's short names, and its only option `effort`. In t3-config.json a target is
a T3 Code provider instance, model and options; which options a model takes is
the live catalog's to say (factory/lib/t3.py).

`route` and `job` both read the files through here, and a run reads only the
file of its kind.
"""

import json
from pathlib import Path

EFFORTS = ("low", "medium", "high", "xhigh", "max")
AGENT_MODELS = ("intake", "spec-writer", "builder", "approver")
TARGET_KEYS = ("providerInstanceId", "model", "options")
KINDS = ("native", "t3")
FILES = {"native": "cc-config.json", "t3": "t3-config.json"}
RUNS = {"native": "a native run (Claude Code's own agents)", "t3": "a T3 run"}
SECTIONS = ("review_routing", "surface_reviewers")
CC_PROVIDER = "claudeCode"
CC_MODELS = ("fable", "opus", "sonnet", "haiku")  # what Claude Code's Agent tool takes: it can't pin a version

# Keys an older config.json held, and where each lives now.
MOVED = {
    "agent_models": "cc-config.json (and t3-config.json for T3 runs)",
    "review_routing": "cc-config.json (and t3-config.json for T3 runs)",
    "surface_reviewers": "cc-config.json (and t3-config.json for T3 runs)",
    "advisory_reviewers": "cc-config.json (and t3-config.json for T3 runs)",
    "t3_targets": "t3-config.json, as model_targets",
    "t3_role_needs": "t3-config.json",
    "t3_default_reviewer": "removed: every reviewer entry names its own target",
}


class ConfigError(Exception):
    """A bad entry in a config file; the message is a sentence for the user."""


def _name(value):
    return isinstance(value, str) and bool(value.strip())


def old_layout(config):
    """Why config.json is one from before the model settings had their own files, or None when it isn't."""
    found = [k for k in MOVED if k in config]
    if not found:
        return None
    return ("factory/config.json holds model settings, which now live in their own files beside it:\n"
            + "\n".join(f"- {k} → {MOVED[k]}" for k in found)
            + "\nMove them there and take them out of config.json. In both files, model_targets names the targets "
              "(providerInstanceId, model, options), and every entry of agent_models, review_routing and "
              "surface_reviewers is the name of one, no longer an object with model, effort or t3. INSTALL.md, "
              "\"Models per role\", shows both files")


def run_kind(factory, config):
    """The kind of the run that holds the lease: t3 when its lease says so, else native. With no lease, the kind
    config.json `execution` makes a run by default. config: config.json."""
    try:
        lease = json.loads((Path(factory) / "jobs" / "lease.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        lease = None
    if not isinstance(lease, dict):
        return "t3" if config.get("execution") == "t3" else "native"
    return "t3" if lease.get("execution") == "t3" else "native"


def load(factory, kind):
    """The model config of a kind of run, every entry checked."""
    path = Path(factory) / FILES[kind]
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise ConfigError(f"factory/{FILES[kind]} is missing: {RUNS[kind]} reads its models from it (model_targets, "
                          "agent_models, review_routing, surface_reviewers and advisory_reviewers). INSTALL.md, "
                          "\"Models per role\", shows one")
    try:
        data = json.loads(text)
    except ValueError as e:
        raise ConfigError(f"factory/{FILES[kind]} isn't JSON: {e}")
    return Models(kind, data)


class Models:
    """One model config file, checked: its targets, and the target name of every role."""

    def __init__(self, kind, data):
        self.kind, self.file = kind, FILES[kind]
        if not isinstance(data, dict):
            raise ConfigError(f"{self.file} must be an object, not {json.dumps(data)}")
        self.data = data
        self.targets = self._targets()
        self.agent_models = self._agent_models()
        self.review_routing = self._table("review_routing")
        self.surface_reviewers = self._table("surface_reviewers")
        self.advisory = self._advisory()

    def _targets(self):
        """model_targets: {name: {"providerInstanceId", "model", "options"}}."""
        targets = self.data.get("model_targets", {})
        if not isinstance(targets, dict):
            raise ConfigError(f"{self.file} model_targets must be an object, not {json.dumps(targets)}")
        parsed = {}
        for name, value in targets.items():
            where = f"{self.file} model_targets: {name}"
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
            target = {"providerInstanceId": value["providerInstanceId"].strip(), "model": value["model"].strip(),
                      "options": dict(options)}
            if self.kind == "native":
                self._check_native(where, target)
            parsed[name] = target
        return parsed

    @staticmethod
    def _check_native(where, target):
        """A target Claude Code's Agent tool can start: its provider, a short model name, and an effort at most."""
        if target["providerInstanceId"] != CC_PROVIDER:
            raise ConfigError(f"{where} providerInstanceId must be {json.dumps(CC_PROVIDER)}, not "
                              f"{json.dumps(target['providerInstanceId'])}: other providers run through T3 Code, "
                              "from t3-config.json")
        if target["model"] not in CC_MODELS:
            raise ConfigError(f"{where} model must be one of {', '.join(CC_MODELS)}, not {json.dumps(target['model'])}: "
                              "Claude Code takes a short name, and can't pin a version")
        for k, v in target["options"].items():
            if k != "effort":
                raise ConfigError(f"{where} options has unknown key {json.dumps(k)}; only effort is allowed")
            if v not in EFFORTS:
                raise ConfigError(f"{where} effort must be one of {', '.join(EFFORTS)}, not {json.dumps(v)}")

    def _ref(self, where, value):
        """An entry, checked to be the name of one of this file's targets."""
        if isinstance(value, dict):
            raise ConfigError(f"{where} must be the name of a target in model_targets, not an object "
                              f"({json.dumps(value)}): the model and its effort are set on the target")
        if not isinstance(value, str) or value not in self.targets:
            raise ConfigError(f"{where} names target {json.dumps(value)}, which isn't in {self.file} model_targets "
                              f"({', '.join(self.targets) or 'none are set'})")
        return value

    def _agent_models(self):
        """agent_models: {agent: target name}. Keys that aren't one of the four are kept."""
        models = self.data.get("agent_models", {})
        if not isinstance(models, dict):
            raise ConfigError(f"{self.file} agent_models must be an object, not {json.dumps(models)}")
        return {key: self._ref(f"{self.file} agent_models: {key}", value) for key, value in models.items()}

    def _table(self, section):
        """review_routing or surface_reviewers: {name: {reviewer: target name}}."""
        table = self.data.get(section, {})
        if not isinstance(table, dict):
            raise ConfigError(f"{self.file} {section} must be an object, not {json.dumps(table)}")
        parsed = {}
        for name, entries in table.items():
            if not isinstance(entries, dict):
                raise ConfigError(f"{self.file} {section}: {name} must be an object, not {json.dumps(entries)}")
            parsed[name] = {r: self._ref(f"{self.file} {section}: {name}.{r}", v) for r, v in entries.items()}
        return parsed

    def _advisory(self):
        names = self.data.get("advisory_reviewers", [])
        if not isinstance(names, list) or not all(_name(n) for n in names):
            raise ConfigError(f"{self.file} advisory_reviewers must be a list of reviewer names, not {json.dumps(names)}")
        return list(names)

    def routed(self, config, intake):
        """The reviewers a job gets, from intake's risk, surfaces and deliverable: {reviewer: target name}.

        A surface's entry replaces the risk's for the same reviewer, and a later surface's an earlier one's.
        config: config.json, for its deliverable_surfaces."""
        if "review_routing" not in self.data:
            raise ConfigError(f"{self.file} has no review_routing section")
        risk = self.review_routing.get(intake["risk"])
        if not risk:
            raise ConfigError(f"risk {intake['risk']!r} isn't in {self.file} review_routing "
                              f"({', '.join(self.review_routing)})")
        entries = dict(risk)
        surfaces = list(intake["surfaces"])
        for surface in config.get("deliverable_surfaces", {}).get(intake.get("deliverable", "code"), []):
            if surface not in surfaces:
                surfaces.append(surface)
        for surface in surfaces:
            extra = self.surface_reviewers.get(surface)
            if extra is None:
                raise ConfigError(f"surface {surface!r} isn't in {self.file} surface_reviewers "
                                  f"({', '.join(self.surface_reviewers)})")
            entries.update(extra)
        return entries

    def resolve(self, name):
        """A target as a job keeps it: its name in the file, and what the name stood for then."""
        return {"target": name, **self.targets[name]}

    def model(self, name):
        return self.targets[name]["model"]

    def effort(self, name):
        """A native target's effort, or None when it sets none."""
        return self.targets[name]["options"].get("effort")
