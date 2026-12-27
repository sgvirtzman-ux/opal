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


def plan(jobs, concurrency, cap, live=(), after=None):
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
    queues = [[(j["id"], role) for role in pending(j) if (j["id"], role) not in occupied] for j in jobs]
    wave = []
    while any(queues) and len(wave) + len(occupied) < cap:
        for queue in queues:
            if queue and len(wave) + len(occupied) < cap:
                wave.append(queue.pop(0))
    return wave
