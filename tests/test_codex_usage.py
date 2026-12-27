"""Codex accounting with isolated local rollouts, job files and no tracker calls."""
import json
import re
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

from support import BASE_ENV, Checks, LIB, REPO

sys.path.insert(0, str(LIB))
import codex_usage

check = Checks()


def row(kind, **fields):
    return {"type": kind, "payload": fields}


def amounts(n, cached=0, writes=0, out=0):
    return dict(input_tokens=n, cached_input_tokens=cached, cache_write_input_tokens=writes,
                output_tokens=out, reasoning_output_tokens=out // 2, total_tokens=n + out)


def event(values):
    return row("event_msg", type="token_count", info={"total_token_usage": values})


def rollout(sid, header, *records, model="gpt-6.2-sol", archived=False):
    path = home / ("archived_sessions" if archived else "sessions/2026/12/03") / f"rollout-date-{sid}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    prompt = (row("response_item", type="message", role="user", content=[{"type": "input_text", "text": header}])
              if header else row("response_item", type="agent_message", content=[{"type": "encrypted_content"}]))
    data = [row("session_meta", id=sid, agent_role="intake", subagent_history_start_ordinal=2),
            event(amounts(90000)), row("turn_context", model=model), prompt, *records]
    path.write_text("".join(json.dumps(d) + "\n" for d in data), encoding="utf-8")
    return path


with tempfile.TemporaryDirectory(prefix="codex usage ") as tmp:
    root = Path(tmp)
    factory = root / "factory"
    shutil.copytree(REPO / "factory", factory, ignore=shutil.ignore_patterns("jobs", "__pycache__"))
    shutil.copytree(REPO / ".claude/agents", root / ".claude/agents")
    home = root / "codex"
    env = dict(BASE_ENV, CODEX_HOME=str(home), CLAUDE_CONFIG_DIR=str(root / "claude"))
    jid = "001-sample"
    folder = factory / "jobs" / jid
    folder.mkdir(parents=True)
    state = folder / "job.json"
    seed = dict(id=jid, stage="intake", runtime="codex", round=0, issue=1, issue_ref="#1", branch="factory/001",
                worktree=str(root / "worktree"), stages=[dict(stage="intake", runtime="codex", round=0, agents={})],
                title="Sample", started="2026-12-01T10:00:00Z", ended=None, agents=None, pr=None, intake=None,
                cost_usd=None, tokens=None, usage_status="unavailable", reviews={}, gate=None)
    state.write_text(json.dumps(seed), encoding="utf-8")

    def job(*args, thread="parent"):
        return subprocess.run([sys.executable, str(factory / "bin/job"), *args, "--runtime", "codex"],
                              capture_output=True, text=True, check=True, encoding="utf-8",
                              env=dict(env, CODEX_THREAD_ID=thread)).stdout

    def sync():
        job("sync", jid, "--local")
        return json.loads(state.read_text(encoding="utf-8"))

    header = job("identify", jid, "intake", thread="run-a").strip()
    summary = job("summary")
    check("no rollout: both summary row and total are unavailable",
          summary.count("unavailable") == 2 and "$0" not in summary and sync()["tokens"] is None, summary)
    a = amounts(10000, 2000, 1000, 1000)
    b = amounts(20000, 4000, 2000, 2000)
    rollout("run-a", header, event(a), event(a), archived=True)
    rollout("run-a", header, event(a), event(b), event(b))
    rollout("parent", header, event(amounts(70000)))
    s = sync()
    check("resumed cumulative counts, duplicate events and archived copies counted once without parent",
          s["tokens"] == 22000 and s["usage_status"] == "complete", s)
    check("input includes cached and written tokens, reasoning included once in output",
          s["cost_usd"] == 0.0534 and s["codex_usage"][0]["cached_input_tokens"] == 4000, s)
    check("a second sync never adds the same sessions again", sync() == s)
    job("identify", jid, "intake", thread="run-b")
    check("a retry with no source marks the existing total partial", sync()["usage_status"] == "partial")
    record = row("token_usage_record", thread_id="run-b", model="gpt-6.2-astra", thread_token_usage=a)
    retry = rollout("run-b", None, record, event(a))
    s = sync()
    check("an encrypted prompt joins via identify, record and event costed once at the recorded model",
          s["tokens"] == 33000 and s["cost_usd"] == 0.1602 and s["usage_status"] == "complete"
          and [(r["role"], r["session"]) for r in s["codex_usage"]] == [("intake", "run-a"), ("intake", "run-b")], s)
    rollout("run-b", header, event(a), model="unpriced")
    s = sync()
    check("an unpriced model contributes tokens without inventing a price",
          s["tokens"] == 33000 and s["cost_usd"] == 0.0534 and s["usage_status"] == "partial"
          and job("summary").count("(partial)") == 2, s)
    rollout("run-b", header, event(amounts(1, cached=2)))
    check("invalid counts mark coverage partial", sync()["usage_status"] == "partial")
    rollout("run-b", header.replace("Job folder: ", "Job folder: different/"), event(a))
    state.write_text(json.dumps({**seed, "codex_sessions": {"run-b": "intake"}}), encoding="utf-8")
    check("a different job folder cannot be charged to this job", sync()["tokens"] is None)
    rollout("run-b", header, event(a), model="unpriced")
    s = sync()
    check("all prices unavailable never shows $0", s["tokens"] == 11000 and s["cost_usd"] is None
          and "$0" not in job("summary") and "unavailable (partial)" in job("summary"), s)
    s["stages"].insert(0, dict(stage="intake", runtime="claude", round=0, agents={}))
    state.write_text(json.dumps(s), encoding="utf-8")
    summary = job("summary")
    check("a resumed job shows both stages", "intake=claude, intake=codex" in summary, summary)
    retry.unlink()
    check("a disappeared source retains partial tokens", sync()["tokens"] == 11000)
    project = re.sub(r"[^A-Za-z0-9]", "-", str(root))
    claude = root / "claude/projects" / project / "session/subagents/agent-test.jsonl"
    claude.parent.mkdir(parents=True)
    claude.with_suffix(".meta.json").write_text('{"agentType":"intake"}', encoding="utf-8")
    messages = [
        {"type": "user", "message": {"content": header}, "timestamp": "2026-12-03T00:00:00Z"},
        {"type": "assistant", "message": {"id": "one", "model": "claude-sonnet-5-6",
                                         "usage": {"output_tokens": 1000}},
         "timestamp": "2026-12-03T00:00:02Z"},
    ]
    claude.write_text("".join(json.dumps(m) + "\n" for m in messages), encoding="utf-8")
    s = sync()
    check("mixed-runtime totals preserve Claude per-agent usage and saved Codex usage",
          s["tokens"] == 12000 and s["cost_usd"] == 0.01 and s["usage_status"] == "partial"
          and s["claude_usage"]["usage_by_agent"]["intake"] ==
              {"spawns": 1, "tokens": 1000, "cost_usd": 0.01, "seconds": 2}
          and "usage_by_agent" not in s, s)
    claude.unlink()
    check("a missing Claude source preserves the measured attribution", sync() == s)
    rates = json.loads((factory / "config.json").read_text(encoding="utf-8"))["prices_usd_per_mtok"]
    check("long context uses the per-request premium", codex_usage.price(
        rates["gpt-6.2-sol"], (300000, 0, 0, 10000)) == 1.35)
    check("the legacy default is Claude", "claude" in job("summary"))

for name in ["dashboard.html", "floor/data.js"]:
    source = (REPO / "factory" / name).read_text(encoding="utf-8")
    check(name + " renders usage coverage", "usage_status" in source and "runtimeHistory(job)" in source)
    if shutil.which("node"):
        js = source[source.index("function shortTokens("):source.index("\n}", source.index("function coverage(")) + 2]
        if name.startswith("floor"):
            js = js.split("\n  }\n", 3)[0:3]
            js = "\n  }\n".join(js) + "\n  }"
        expr = """console.log(JSON.stringify([spend(null, null, 'unavailable'), spend(0, null, 'partial'),
            spend(null, 1000, 'partial'), spend(0.1, 2000, 'partial'), spend(0, 0), runtimeHistory({}),
            runtimeHistory({stages:[{stage:'build',round:1,runtime:'claude'},{stage:'build',round:1,runtime:'codex'}]})]))"""
        result = subprocess.run(["node", "-"], input=js + "\n" + expr, text=True, encoding="utf-8",
                                capture_output=True, check=True)
        check(name + " shows unavailable, partial, legacy and cross-runtime readings", json.loads(result.stdout) == [
            "unavailable", "unavailable", "1.0k tokens / unavailable (partial)", "2.0k tokens / $0.10 (partial)",
            "0 tokens / $0.00", "claude", "build1=claude · build1=codex"], result.stdout)
check.finish()
