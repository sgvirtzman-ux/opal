"""T3 Code: what its live catalog says about the targets a job wants.

Python can't call T3's tools, so the coordinator (the T3 thread that runs the
factory) hands over what `orchestrator_capabilities` returned, and the checks
here decide whether every target can run. Nothing here picks a target: one
that can't run is an error, never a reason to use another.
"""

NEEDED_FEATURES = {
    "appOwnedSubagents": "start child tasks (delegate_task)",
    "asyncPolling": "read a child task's result (task_status)",
    "cancellation": "cancel a child task (task_cancel)",
}


class T3Error(Exception):
    """A T3 step that can't go on; the message is for the coordinator to act on."""


def thread_identity(env):
    """The lease identity of a T3 thread: `t3:` and its id, or empty outside T3 Code.

    T3 sets T3CODE_THREAD_ID for every provider's session. It stays the same across a thread's turns, and a child
    task has its own, so a child never passes for its coordinator."""
    thread = env.get("T3CODE_THREAD_ID", "").strip()
    return f"t3:{thread}" if thread else ""


def read_catalog(data):
    """The part of an orchestrator_capabilities result the checks use; refuses anything else."""
    providers = data.get("providers") if isinstance(data, dict) else None
    if not isinstance(providers, list) or not isinstance(data.get("features"), dict):
        raise T3Error("that isn't an orchestrator_capabilities result: it needs `providers` and `features`. Call the "
                      "tool and pass its result as it came back")
    kept = {}
    for p in providers:
        if not isinstance(p, dict) or not isinstance(p.get("providerInstanceId"), str):
            raise T3Error("a provider in that orchestrator_capabilities result has no providerInstanceId")
        kept[p["providerInstanceId"]] = {
            "canRunChildTask": p.get("canRunChildTask") is True,
            "canRunCrossProviderChildTask": p.get("canRunCrossProviderChildTask") is True,
            "constraints": [str(c) for c in p.get("constraints") or []],
            "omittedModels": p.get("omittedModels") or 0,
            "models": {m["id"]: m.get("options") or [] for m in p.get("models") or []
                       if isinstance(m, dict) and isinstance(m.get("id"), str)},
        }
    return {"features": {k: data["features"].get(k) is True for k in NEEDED_FEATURES},
            "coordinator": data.get("inheritedProviderInstanceId"), "runtimeMode": data.get("runtimeMode"),
            "searched": [], "providers": kept}


def merge_search(catalog, found, term):
    """Add a targeted search's models to a catalog, and note that the term was looked for."""
    for name, provider in found["providers"].items():
        known = catalog["providers"].setdefault(name, provider)
        known["models"].update(provider["models"])
    if term not in catalog["searched"]:
        catalog["searched"].append(term)
    return catalog


def feature_problems(catalog):
    return [f"this T3 session can't {what}" for k, what in NEEDED_FEATURES.items() if not catalog["features"].get(k)]


def target_problem(catalog, target):
    """Why a resolved target can't run, or None. A model missing from a shortened list is a `search` problem."""
    instance, model = target["providerInstanceId"], target["model"]
    provider = catalog["providers"].get(instance)
    if provider is None:
        return ("missing", f"T3 has no provider instance {instance}. Add it in T3 Code's settings, or correct "
                           "providerInstanceId")
    cross = catalog["coordinator"] != instance
    if not provider["canRunChildTask"] or cross and not provider["canRunCrossProviderChildTask"]:
        why = " ".join(provider["constraints"]) or ("It can't run a task for a coordinator on another provider."
                                                    if provider["canRunChildTask"] else "It can't run child tasks.")
        return ("unavailable", f"provider {instance} can't take the task: {why} Enable it in T3 Code's settings, or "
                               "choose another target")
    if model not in provider["models"]:
        if provider["omittedModels"] and model not in catalog["searched"]:
            return ("search", f"model {model} isn't in {instance}'s shortened list. Call orchestrator_capabilities "
                              f"with search {model!r}, and pass the result to `job t3 catalog --search {model}`")
        return ("unavailable", f"provider {instance} has no model {model}")
    options = {o["id"]: o for o in provider["models"][model] if isinstance(o, dict) and isinstance(o.get("id"), str)}
    for key, value in target["options"].items():
        if key not in options:
            return ("option", f"{instance} / {model} has no option {key}; it takes: {', '.join(options) or 'none'}")
        values = options[key].get("values")
        if isinstance(values, list) and not any(type(v) is type(value) and v == value for v in values):
            shown = ", ".join(str(v).lower() if isinstance(v, bool) else str(v) for v in values)
            return ("option", f"{instance} / {model} option {key} must be one of: {shown}; not {value!r}")
    return None


def request_options(catalog, target):
    """The options to send: the target's, and the catalog's default for each one it leaves out.

    A child on its coordinator's provider inherits the options it isn't given, so the worker's would depend on how
    the coordinator was started. Naming every one keeps the two apart."""
    options = {}
    for o in catalog["providers"][target["providerInstanceId"]]["models"][target["model"]]:
        if "default" in o:
            options[o["id"]] = o["default"]
        elif isinstance(o.get("values"), list) and any(v is False for v in o["values"]):
            options[o["id"]] = False
    return {**options, **target["options"]}
