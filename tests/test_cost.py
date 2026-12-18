"""Cost and tokens, end to end: the subagent transcripts Claude Code writes under
$CLAUDE_CONFIG_DIR, priced and counted into job.json by `job sync`, and shown by
`job summary`. GitHub tracker (fake `gh`), git code host. A new job starts at 0
tokens; tokens are input, output and cache writes, while cache reads are priced
but not counted, so a cache-read-only message adds cost and no tokens; a message
repeated in a transcript counts once; a model with no price counts its tokens but
not its cost, with the warning; a transcript for another job adds nothing; the
shortened count matches the display rule. A transcript's prompt is its first user
line: attachment lines before it are skipped, a malformed line after it (a cut-off
last line too) is skipped and the rest counted, and a transcript with no prompt
or a bad first line counts toward no job while `sync`, `route` and `summary` still
work."""
import importlib.machinery, importlib.util, json, os, re, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, Checks, workdir
from pipeline import Factory

check = Checks()

# Prices of the suite's own, so the sums below are worked out by hand.
PRICES = {"model-a": {"input": 3.0, "output": 15.0, "cache_write_5m": 3.75, "cache_write_1h": 6.0, "cache_read": 0.30},
          "model-b": {"input": 1.0, "output": 5.0, "cache_write_5m": 1.25, "cache_write_1h": 2.0, "cache_read": 0.10}}

ghdir = workdir("cost-gh")
state, log = ghdir / "gh_state.json", ghdir / "gh_log.jsonl"
state.write_text(json.dumps({"issues": {n: {"title": t, "body": "b", "author": "alice", "labels": ["factory"],
                                            "state": "OPEN", "comments": []}
                                        for n, t in {"1": "Counted job", "2": "Other job",
                                                     "3": "Attachment job"}.items()}}))
log.write_text("")


def patch(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "git"}
    cfg["prices_usd_per_mtok"] = PRICES


f = Factory("cost", patch, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(state),
                            "FAKE_GH_LOG": str(log)})
# Where factory/bin/job looks: <config>/projects/<its repo path, every other character a dash>.
ROOT = f.repo.resolve()
PROJECT = f.work / "cfg" / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(ROOT))


def transcript(session, agent, jid, messages):
    """A subagent transcript whose prompt names jid's folder, then one assistant line per (id, model, usage)."""
    path = PROJECT / session / "subagents" / f"agent-{agent}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    folder = (ROOT / "factory/jobs" / jid).as_posix()
    lines = [{"type": "user", "message": {"role": "user", "content": f"Job: {jid}. Job folder: {folder}/. Build."}}]
    lines += [{"type": "assistant", "message": {"id": mid, "model": model, "usage": usage}} for mid, model, usage in messages]
    path.write_text("".join(json.dumps(l) + "\n" for l in lines))


def row(summary, jid):
    return next((l for l in summary.splitlines() if l.startswith(jid)), "")


# ================= (a) a new job ==================
print("--- a new job")
a = f.job("create", "1").stdout.strip()
b = f.job("create", "2").stdout.strip()
keys = list(f.state(a))
check("(a) a new job's job.json has tokens 0, right after cost_usd",
      f.state(a)["tokens"] == 0 and keys.index("tokens") == keys.index("cost_usd") + 1, keys)
check("(a) job summary shows 0 tokens / $0.00 for it", "0 tokens / $0.00" in row(f.job("summary", a).stdout, a),
      f.job("summary", a).stdout)

# ================= (b) sync from transcripts ==================
print("--- job sync from transcripts")
# Cache reads are priced but not counted in the tokens.
# model-a: 10,000 in, 20,000 out, 30,000 cache writes (10,000 of them 1h), 400,000 cache reads = 60,000 tokens,
#   30,000 + 300,000 + 20,000*3.75 + 10,000*6 + 120,000 = 585,000 / 1e6 = $0.585. Written twice: counted once.
# model-b: 2,000 in, 8,000 out, 12,000 cache writes (5m), 90,000 cache reads = 22,000 tokens,
#   2,000 + 40,000 + 15,000 + 9,000 = 66,000 / 1e6 = $0.066.
# model-unpriced: 1,000 in, 500 out = 1,500 tokens, no cost.
A = {"input_tokens": 10000, "output_tokens": 20000, "cache_creation_input_tokens": 30000,
     "cache_creation": {"ephemeral_1h_input_tokens": 10000}, "cache_read_input_tokens": 400000}
B = {"input_tokens": 2000, "output_tokens": 8000, "cache_creation_input_tokens": 12000, "cache_read_input_tokens": 90000}
U = {"input_tokens": 1000, "output_tokens": 500, "cache_creation_input_tokens": 0, "cache_read_input_tokens": 0}
transcript("session-1", "a1", a, [("msg-a", "model-a", A), ("msg-a", "model-a", A), ("msg-b", "model-b", B),
                                  ("msg-u", "model-unpriced", U)])
# ================= (c) another job's transcript ==================
# Names b's folder: model-a, 2,000 out = 2,000 tokens, $0.03; then model-a, 100,000 cache reads only = 0 tokens,
#   100,000 * 0.30 / 1e6 = $0.03. So b is at 2,000 tokens, $0.06. None of it is a's.
transcript("session-2", "b1", b, [("msg-c", "model-a", {"input_tokens": 0, "output_tokens": 2000}),
                                  ("msg-r", "model-a", {"cache_read_input_tokens": 100000})])

r = f.job("sync", a)
s = f.state(a)
check("(b) job sync: tokens is the exact sum, the repeat counted once and the unpriced model included",
      s["tokens"] == 60000 + 22000 + 1500 and isinstance(s["tokens"], int), s["tokens"])
check("(b) job sync: cost_usd prices only the priced messages, the repeat once", s["cost_usd"] == 0.65, s["cost_usd"])
check("(b) the run printed the no-price warning",
      "job: warning: no price for model model-unpriced in factory/config.json prices_usd_per_mtok; "
      "its tokens are left out of cost_usd" in r.stderr, r.stderr)
check("(c) a transcript naming another job's folder adds nothing to this one",
      s["tokens"] == 83500 and s["cost_usd"] == 0.65, s)
f.job("sync", b)
check("(c) ...and is counted for the job it names, the cache-read-only message adding cost but no tokens",
      f.state(b)["tokens"] == 2000 and f.state(b)["cost_usd"] == 0.06, f.state(b))

# ================= (d) job summary ==================
print("--- job summary")
out = f.job("summary").stdout
lines = out.strip().splitlines()
check("(d) the cost column shows the job's tokens and cost", "83.5k tokens / $0.65" in row(out, a), out)
check("(d) the header keeps `cost`", lines[0].split()[-2:] == ["cost", "time"], lines[0])
check("(d) the last line sums tokens and cost over the jobs",
      lines[-1] == "total 85.5k tokens / $0.71 (API-equivalent, factory agents only)", lines[-1])

# ================= (e) the shortened count ==================
print("--- short_tokens")
loader = importlib.machinery.SourceFileLoader("factory_job", str(f.repo / "factory/bin/job"))
job = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(job)
TABLE = {0: "0", 999: "999", 1000: "1.0k", 1250: "1.3k", 14449: "14.4k", 14450: "14.5k", 999949: "999.9k",
         999950: "1.0M", 2345678: "2.3M", 999950000: "1.0B", 1234567890: "1.2B"}
got = {n: job.short_tokens(n) for n in TABLE}
check("(e) short_tokens gives the display rule's table", got == TABLE, got)

# ================= (f) attachment lines before the prompt ==================
print("--- transcripts that don't start with the prompt")


def plant(session, agent, lines):
    """A subagent transcript of these lines, a dict written as JSON and a str as it is, with no final newline."""
    path = PROJECT / session / "subagents" / f"agent-{agent}.jsonl"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(l if isinstance(l, str) else json.dumps(l) for l in lines))


def prompt(jid):
    folder = (ROOT / "factory/jobs" / jid).as_posix()
    return {"type": "user", "message": {"role": "user", "content": f"Job: {jid}. Job folder: {folder}/. Build."}}


def reply(mid, output_tokens):
    return {"type": "assistant", "message": {"id": mid, "model": "model-a", "usage": {"output_tokens": output_tokens}}}


def attachment(text):
    return {"type": "attachment", "attachment": {"type": "queued_command", "prompt": text}}


c = f.job("create", "3").stdout.strip()
# Two queued-command attachments, then c's prompt: model-a, 4,000 out = 4,000 tokens, 4,000 * 15 / 1e6 = $0.06.
plant("session-3", "c1", [attachment("first queued"), attachment("second queued"), prompt(c), reply("msg-c1", 4000)])
r = f.job("sync", c, ok=False)
check("(f) job sync exits 0 with attachment lines before the prompt", r.returncode == 0, r.stderr)
check("(f) ...and counts that transcript toward the job its prompt names",
      f.state(c)["tokens"] == 4000 and f.state(c)["cost_usd"] == 0.06, f.state(c))

# ================= (g) malformed lines after the prompt ==================
# c's prompt, model-a 2,000 out, a line that isn't JSON, model-a 2,000 out, a cut-off last line:
#   both messages count, 4,000 tokens, $0.06. So c is at 8,000 tokens, $0.12.
plant("session-3", "c2", [prompt(c), reply("msg-c2", 2000), "not json {", reply("msg-c3", 2000),
                          '{"type": "assistant", "mess'])
r = f.job("sync", c, ok=False)
check("(g) job sync exits 0 with a malformed line and a cut-off last line after the prompt", r.returncode == 0, r.stderr)
check("(g) ...and counts both messages, the one after the malformed line too",
      f.state(c)["tokens"] == 8000 and f.state(c)["cost_usd"] == 0.12, f.state(c))

# ================= (h) no prompt, or a bad first line ==================
# No user line at all, though an attachment names c's folder: 50,000 out counts toward no job.
plant("session-4", "x1", [attachment(f"Job folder: {(ROOT / 'factory/jobs' / c).as_posix()}/"),
                          reply("msg-x1", 50000)])
# A first line that isn't JSON ends the search, so the prompt naming a's folder after it doesn't count: 10,000 out.
plant("session-4", "x2", ["not json", prompt(a), reply("msg-x2", 10000)])
synced = {j: f.job("sync", j, ok=False) for j in (a, b, c)}
check("(h) job sync exits 0 for every job with a no-prompt and a bad-first-line transcript planted",
      all(r.returncode == 0 for r in synced.values()), {j: r.stderr for j, r in synced.items()})
check("(h) ...and neither transcript counts toward any job",
      (f.state(a)["tokens"], f.state(a)["cost_usd"], f.state(b)["tokens"], f.state(b)["cost_usd"],
       f.state(c)["tokens"], f.state(c)["cost_usd"]) == (83500, 0.65, 2000, 0.06, 8000, 0.12),
      [(f.state(j)["tokens"], f.state(j)["cost_usd"]) for j in (a, b, c)])

# ================= (i) route ==================
(f.dir(c) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n"
                                    "## Scope\nDo it.\n")
r = f.bin("route", c, ok=False)
check("(i) route exits 0 with all four transcripts planted and records the job's agents",
      r.returncode == 0 and f.state(c).get("agents"), r.stdout + r.stderr)

# ================= (j) job summary ==================
r = f.job("summary", ok=False)
lines = r.stdout.strip().splitlines()
check("(j) job summary exits 0 with all four transcripts planted", r.returncode == 0, r.stderr)
check("(j) ...lists each job's tokens and cost",
      "83.5k tokens / $0.65" in row(r.stdout, a) and "2.0k tokens / $0.06" in row(r.stdout, b)
      and "8.0k tokens / $0.12" in row(r.stdout, c), r.stdout)
check("(j) ...and the last line sums all three",
      lines[-1:] == ["total 93.5k tokens / $0.83 (API-equivalent, factory agents only)"], lines[-1:])

check.finish()
