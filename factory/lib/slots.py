"""Plan one bounded wave of independent agents. State between waves belongs to the session."""
import os
from pathlib import Path

from runtimes import PIPELINE


def capacity(root, explicit=None):
    if explicit is not None:
        try:
            cap = int(explicit)
        except ValueError:
            raise ValueError("--threads must be a positive integer") from None
    else:
        cap = None
        try:
            import tomllib
        except ImportError:  # Python 3.10
            return None
        home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
        for path in (home / "config.toml", root / ".codex" / "config.toml"):
            if path.is_file():
                agents = tomllib.loads(path.read_text(encoding="utf-8")).get("agents", {})
                cap = agents.get("max_concurrent_threads_per_session", agents.get("max_threads", cap))
    if cap is not None and (type(cap) is not int or cap < 1):
        raise ValueError("agents.max_concurrent_threads_per_session must be a positive integer")
    return cap


def pending(job):
    if job["stage"] == "review":
        return ["reviewer-" + name for name in job["agents"]["reviewers"]
                if job["reviews"].get(name) not in ("CHANGES", "PASS")]
    role = PIPELINE.get(job["stage"])
    return [role] if role else []


def plan(jobs, concurrency, cap, live=(), after=None, *, failed_reviews=()):
    """Live pairs include occupied threads even if their output file is already written.
    Start one role per job per pass, rotating after the previous wave's last selection.
    """
    if cap is None or cap < 1:
        raise ValueError("confirm the Codex thread cap and pass --threads N")
    if len(jobs) > concurrency or len({j["id"] for j in jobs}) != len(jobs):
        raise ValueError("supply distinct active jobs within factory concurrency")
    ids = [j["id"] for j in jobs]
    if after in ids:
        pivot = ids.index(after) + 1
        jobs = jobs[pivot:] + jobs[:pivot]
    occupied = set(live)
    if len(occupied) != len(live):
        raise ValueError("each running agent must appear only once")
    if len(occupied) > cap:
        raise ValueError(f"{len(occupied)} running agents exceed the Codex thread cap {cap}")
    failed = set(failed_reviews)
    queues = [[(j["id"], role) for role in pending(j)
               if (j["id"], role) not in occupied
               and not (j["stage"] == "review" and (j["id"], role) in failed)] for j in jobs]
    wave = []
    while any(queues) and len(wave) + len(occupied) < cap:
        for queue in queues:
            if queue and len(wave) + len(occupied) < cap:
                wave.append(queue.pop(0))
    return wave


def dispatch(jobs, concurrency, cap, live=(), after=None, *, retained=(), failed_reviews=()):
    """Return ordered (action, job, role) rows for one wave.

    A retained builder is idle, occupies one slot, and can be resumed for its
    own build only. Release enough other idle builders before opening threads.
    Retained ids are ordered oldest first.
    """
    idle = set(retained)
    if len(idle) != len(retained) or any((jid, "builder") in live for jid in idle):
        raise ValueError("an idle builder must appear once and cannot also be running")
    wave = plan(jobs, concurrency, cap, live, after, failed_reviews=failed_reviews)
    active = {j["id"] for j in jobs if j["stage"] in (*PIPELINE, "gate", "review")}
    close = [jid for jid in retained if jid not in active]
    resumes = {jid for jid, role in wave if role == "builder" and jid in idle}
    spawn_count = len(wave) - len(resumes)
    open_count = len(live) + len(idle) - len(close) + spawn_count
    for jid in retained:
        if open_count <= cap:
            break
        if jid in active and jid not in resumes:
            close.append(jid)
            open_count -= 1
    actions = [("close", jid, "builder") for jid in close]
    actions.extend(("resume" if role == "builder" and jid in resumes else "spawn", jid, role)
                   for jid, role in wave)
    return actions
