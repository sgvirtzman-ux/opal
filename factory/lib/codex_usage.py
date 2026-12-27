"""Best-effort accounting for local Codex rollouts. Never persist prompts or tool output.

Newer clients emit a token_usage_record and then echo its cumulative count in
event_msg. Older clients only have the latter. Index the cumulative snapshots
by thread and total, then price each increase once, including across resumes.
"""
import json
import math
import os
from pathlib import Path

FIELDS = ("input_tokens", "cached_input_tokens", "cache_write_input_tokens", "output_tokens")


def counts(usage):
    if not isinstance(usage, dict):
        return None
    values = (usage.get("input_tokens"), usage.get("cached_input_tokens", 0),
              usage.get("cache_write_input_tokens", 0), usage.get("output_tokens"))
    if any(type(v) is not int or v < 0 for v in values) or values[1] + values[2] > values[0]:
        return None
    return values


def price(rates, values):
    """USD at Standard rates. Cached reads and writes are included in input."""
    inputs, cached, writes, output = values
    if not isinstance(rates, dict):
        return None
    long = rates.get("long_context")
    if long is not None and (type(long) is not int or long <= 0):
        return None
    long = long is not None and inputs > long
    total = 0.0
    for kind, n in (("input", inputs - cached - writes), ("cache_read", cached),
                    ("cache_write_30m", writes), ("output", output)):
        if n:
            rate = rates.get(kind)
            if type(rate) not in (float, int) or not math.isfinite(rate) or rate <= 0:
                return None
            total += n * rate * (1 if not long else 1.5 if kind == "output" else 2)
    return total / 1e6


def prompt(payload):
    if payload.get("type") == "user_message":
        return payload.get("message")
    if payload.get("type") == "agent_message" or (
            payload.get("type") == "message" and payload.get("role") == "user"):
        blocks = payload.get("content")
        if isinstance(blocks, str):
            return blocks
        if isinstance(blocks, list):
            return "\n".join(b["text"] for b in blocks if isinstance(b, dict) and isinstance(b.get("text"), str))
    return None


def rollout(stream, sessions, header):
    meta = json.loads(next(stream, "{}"))
    if meta.get("type") != "session_meta":
        return
    info = meta["payload"]
    sid = info["id"]
    # In desktop rollouts the delegation message can be encrypted. 'job identify'
    # joins the child thread to the same job header without inspecting that text.
    role = sessions.get(sid)
    if not role or info.get("agent_role") not in (None, role):
        return
    model = info.get("model")
    snapshots = {}
    partial = False
    # Some clients copy the parent's entire history into each child rollout.
    for index, line in enumerate(stream, 1):
        if index < (info.get("subagent_history_start_ordinal") or 0):
            continue
        try:
            row = json.loads(line)
        except (UnicodeError, ValueError):
            partial = True
            continue
        if not isinstance(row, dict) or not isinstance(row.get("payload"), dict):
            continue
        kind, data = row.get("type"), row["payload"]
        if kind in ("response_item", "event_msg"):
            text = prompt(data)
            if isinstance(text, str):
                for s in text.splitlines():
                    if s.startswith("Job: ") and "Job folder: " in s and not s.startswith(header):
                        return  # mixed jobs in one agent thread cannot be attributed
        if kind == "turn_context":
            model = data.get("model")
            continue
        if kind == "token_usage_record":
            if data.get("thread_id") != sid:  # copied parent history in a fork
                continue
            raw = data.get("thread_token_usage")
            name = data.get("model")
        elif kind == "event_msg" and data.get("type") == "token_count" and isinstance(data.get("info"), dict):
            raw = data["info"].get("total_token_usage")
            name = model
        else:
            continue
        values = counts(raw)
        if values is None:
            partial = True
            continue
        total = values[0] + values[3]
        if total and (total not in snapshots or kind == "token_usage_record"):
            snapshots[total] = (name if isinstance(name, str) else None, values)
    return sid, role, snapshots, partial


def measure(job, folder, prices):
    """Return per-role metrics and coverage. Missing/unsupported telemetry never means zero."""
    home = Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex")
    header = f"Job: {job['id']}. Job folder: {folder.as_posix()}/"
    sessions = job.get("codex_sessions", {})
    if not sessions:
        return [], True
    threads = {}
    partial = False
    for base in (home / "sessions", home / "archived_sessions"):
        for path in base.rglob("rollout-*.jsonl"):
            # Never scan unrelated histories when child ids are known.
            if not any(path.stem.endswith(sid) for sid in sessions):
                continue
            try:
                with path.open("r", encoding="utf-8", errors="replace") as stream:
                    result = rollout(stream, sessions, header)
            except (OSError, ValueError, TypeError, KeyError, AttributeError):
                partial = True
                continue
            if result:
                sid, role, snapshots, incomplete = result
                threads.setdefault((sid, role), {}).update(snapshots)
                partial |= incomplete or not snapshots

    # A new thread for a retry consumes its own tokens. Resumed threads share the
    # same cumulative counter, even if another copy of their rollout is archived.
    rows = []
    for (sid, role), snapshots in sorted(threads.items()):
        previous = (0, 0, 0, 0)
        by_model = {}
        for _, (model, current) in sorted(snapshots.items()):
            delta = tuple(new - old for new, old in zip(current, previous))
            if min(delta) < 0 or counts(dict(zip(FIELDS, delta))) is None:
                partial = True
                continue
            previous = current
            row = by_model.setdefault(model, dict(session=sid, role=role, model=model, cost_usd=0.0))
            for field, amount in zip(FIELDS, delta):
                row[field] = row.get(field, 0) + amount
            cost = price(prices.get(model), delta)
            if cost is None:
                partial = True
                row["cost_usd"] = None
            elif row["cost_usd"] is not None:
                row["cost_usd"] += cost
        rows.extend(by_model.values())
    expected = {role for s in job.get("stages", []) if s["runtime"] == "codex" for role in s.get("agents", {})}
    partial |= bool(expected - {row["role"] for row in rows})
    partial |= bool(sessions.keys() - {row["session"] for row in rows})
    return rows, partial


def update(job, folder, prices, claude):
    """Combine only measured subtotals. Preserve prior readings if logs have disappeared."""
    rows, partial = measure(job, folder, prices)
    present = {r["session"] for r in rows}
    for old in job.get("codex_usage", []):
        if old["session"] not in present:
            rows.append(old)
            partial = True
    job["codex_usage"] = rows
    costs = [r["cost_usd"] for r in rows if r["cost_usd"] is not None]
    tokens = sum(r["input_tokens"] + r["output_tokens"] for r in rows)
    if claude is not None:
        claude_cost, claude_tokens, by_agent = claude
        if claude_cost or claude_tokens or by_agent:
            job["claude_usage"] = {"cost_usd": claude_cost, "tokens": claude_tokens,
                                   "usage_by_agent": by_agent}
        else:
            partial = True
            # Keep attribution from the last Claude-only sync if its transcripts
            # vanished before takeover. The mixed total is not a Claude subtotal.
            previous = job.get("claude_usage")
            if previous is not None and "usage_by_agent" in job:
                previous.setdefault("usage_by_agent", job["usage_by_agent"])
            elif previous is None and job.get("usage_by_agent"):
                agents = job["usage_by_agent"]
                job["claude_usage"] = {"cost_usd": round(sum(a["cost_usd"] for a in agents.values()), 2),
                                       "tokens": sum(a["tokens"] for a in agents.values()),
                                       "usage_by_agent": agents}
        job.pop("usage_by_agent", None)
        if job.get("claude_usage"):
            tokens += job["claude_usage"]["tokens"]
            costs.append(job["claude_usage"]["cost_usd"])
    job["cost_usd"] = round(sum(costs), 8) if costs and sum(costs) > 0 else None
    job["tokens"] = tokens or None
    job["usage_status"] = ("unavailable" if not tokens else "partial"
                           if partial or not rows or job["cost_usd"] is None else "complete")
