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
work. A malformed usage row or a line that isn't UTF-8 is skipped and the rest
counted; a transcript whose prompt isn't UTF-8 or text, or that can't be opened,
counts toward no job; each such transcript gets one warning per command. When the
estimate itself fails, the command goes on and the job keeps its figures.
`usage_by_agent` splits the same figures by the agent each transcript's sidecar
names, and its parts add up to the job's. Once Claude Code deletes a transcript,
the job's own copy counts instead."""
import importlib.machinery, importlib.util, json, os, re, subprocess, sys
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
                                                     "3": "Attachment job", "4": "Malformed job",
                                                     "5": "Failed estimate job",
                                                     "6": "Agents job"}.items()}}))
log.write_text("")


def patch(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "git"}
    cfg["prices_usd_per_mtok"] = PRICES
    cfg["concurrency"] = 6  # one slot for each issue above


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

# ================= (k) malformed usage rows ==================
print("--- malformed usage rows")


def agent_path(session, agent):
    return PROJECT / session / "subagents" / f"agent-{agent}.jsonl"


def plant_bytes(session, agent, data):
    path = agent_path(session, agent)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(data)


def jsonl(*lines):
    return b"".join(json.dumps(l, ensure_ascii=False).encode("utf-8") + b"\n" for l in lines)


def warned(r):
    """The paths of the transcripts a command warned about, one per warning."""
    return re.findall(r"^job: warning: transcript (.+?\.jsonl): .*left out of cost_usd and tokens$", r.stderr, re.M)


def figures(jid):
    return f.state(jid)["tokens"], f.state(jid)["cost_usd"]


def malformed(**message):
    """An assistant row that would add 50,000 tokens, but for the fields given (None drops the field)."""
    msg = {"id": "msg-bad", "model": "model-a", "usage": {"output_tokens": 50000}, **message}
    return {"type": "assistant", "message": {k: v for k, v in msg.items() if v is not None}}


d = f.job("create", "4").stdout.strip()
VARIANTS = {
    "no id": malformed(id=None), "no model": malformed(model=None),
    "usage a string": malformed(usage="lots"), "usage a list": malformed(usage=[50000]),
    "a null count": malformed(usage={"input_tokens": None, "output_tokens": 50000}),
    "a string count": malformed(usage={"input_tokens": "7", "output_tokens": 50000}),
    "a boolean count": malformed(usage={"input_tokens": True, "output_tokens": 50000}),
    "a float count": malformed(usage={"cache_read_input_tokens": 1.5, "output_tokens": 50000}),
    "a null 1h count": malformed(usage={"output_tokens": 50000,
                                        "cache_creation": {"ephemeral_1h_input_tokens": None}}),
    "cache_creation a string": malformed(usage={"output_tokens": 50000, "cache_creation": "x"}),
    "cache_creation a list": malformed(usage={"output_tokens": 50000, "cache_creation": [1]}),
}
# Each variant's transcript adds two valid rows, model-a 1,000 out each = 2,000 tokens, $0.03, around the bad one.
bad = []
for n, (name, bad_row) in enumerate(VARIANTS.items(), 1):
    plant("session-5", f"k{n}", [prompt(d), reply(f"msg-k{n}-1", 1000), bad_row, reply(f"msg-k{n}-2", 1000)])
    bad.append(agent_path("session-5", f"k{n}").as_posix())
    r = f.job("sync", d, ok=False)
    check(f"(k) {name}: job sync exits 0, counts exactly the valid rows and warns once per transcript",
          r.returncode == 0 and figures(d) == (2000 * n, round(0.03 * n, 2)) and sorted(warned(r)) == sorted(bad),
          (figures(d), r.stderr))

# Eleven transcripts so far: 22,000 tokens, $0.33. A valid 2,000 out, then a malformed row with its id: +2,000, +$0.03.
plant("session-5", "repeat", [prompt(d), reply("msg-bad", 2000), VARIANTS["a null count"]])
bad.append(agent_path("session-5", "repeat").as_posix())
r = f.job("sync", d, ok=False)
check("(k) a malformed repeat of a message doesn't replace the valid row",
      r.returncode == 0 and figures(d) == (24000, 0.36) and sorted(warned(r)) == sorted(bad), (figures(d), r.stderr))

# An assistant row with no usage, or an empty or null one, is no warning; nor is a null cache_creation.
plant("session-5", "quiet", [prompt(d), {"type": "assistant", "message": {}},
                             {"type": "assistant", "message": {"usage": {}}},
                             {"type": "assistant", "message": {"usage": None}},
                             {"type": "assistant", "message": {"id": "msg-q", "model": "model-a", "usage": {
                                 "output_tokens": 2000, "cache_creation": None}}}])
r = f.job("sync", d, ok=False)
check("(k) rows with no usage are skipped silently and a null cache_creation counts: 26,000 tokens, $0.39",
      r.returncode == 0 and figures(d) == (26000, 0.39) and sorted(warned(r)) == sorted(bad), (figures(d), r.stderr))

# ================= (l) lines that aren't UTF-8 ==================
print("--- lines that aren't UTF-8")
# Two rows of 2,000 out, the second cut off inside its two-byte character: only the first counts, 28,000 tokens, $0.42.
last = reply("msg-l2", 2000)
last["message"]["content"] = "caf\u00e9"
whole = jsonl(prompt(d), reply("msg-l1", 2000), last)
cut = whole[:whole.index("\u00e9".encode("utf-8")) + 1]
cut_path = agent_path("session-6", "cut").as_posix()
plant_bytes("session-6", "cut", cut)
r = f.job("sync", d, ok=False)
check("(l) a transcript cut mid-character: job sync exits 0, counts the rows before the cut and warns",
      r.returncode == 0 and figures(d) == (28000, 0.42) and warned(r).count(cut_path) == 1, (figures(d), r.stderr))
plant_bytes("session-6", "cut", whole)
r = f.job("sync", d, ok=False)
check("(l) ...and once the row is complete the next sync counts it, with no warning: 30,000 tokens, $0.45",
      r.returncode == 0 and figures(d) == (30000, 0.45) and cut_path not in warned(r), (figures(d), r.stderr))
plant_bytes("session-6", "cut", cut)  # back to 28,000, $0.42, for the checks below
# An invalid byte between two rows of 1,000 out: both count, so d is at 30,000 tokens, $0.45.
plant_bytes("session-6", "mid", jsonl(prompt(d), reply("msg-l3", 1000)) + b'{"type": "x\xff"}\n'
            + jsonl(reply("msg-l4", 1000)))
bad += [cut_path, agent_path("session-6", "mid").as_posix()]
r = f.job("sync", d, ok=False)
check("(l) an invalid byte in a line between two valid rows: both count",
      r.returncode == 0 and figures(d) == (30000, 0.45) and sorted(warned(r)) == sorted(bad), (figures(d), r.stderr))

# ================= (m) prompts and transcripts that can't be read ==================
print("--- unreadable prompts and transcripts")
jobs = (a, b, c, d)
f.job("sync", a); f.job("sync", b); f.job("sync", c)
before = {j: figures(j) for j in jobs}


def unreadable(name, path):
    """Every job still syncs to the figures it had, with one warning naming path."""
    synced = {j: f.job("sync", j, ok=False) for j in jobs}
    check(f"(m) {name}: job sync exits 0 for every job, with its figures unchanged and the warning",
          all(r.returncode == 0 and warned(r).count(path.as_posix()) == 1 for r in synced.values())
          and {j: figures(j) for j in jobs} == before, ({j: r.stderr for j, r in synced.items()}, before))
    bad.append(path.as_posix())


half = prompt(a)
half["message"]["content"] += " caf\u00e9"
half = jsonl(half)
plant_bytes("session-7", "half", half[:half.index("\u00e9".encode("utf-8")) + 1])
unreadable("a prompt line cut mid-character", agent_path("session-7", "half"))
null_text = prompt(a)
null_text["message"]["content"] = [{"type": "text", "text": null_text["message"]["content"]},
                                   {"type": "text", "text": None}]
plant("session-7", "null", [null_text, reply("msg-m1", 50000)])
unreadable("a prompt with a block whose text is null", agent_path("session-7", "null"))
agent_path("session-7", "gone").symlink_to(f.work / "no-such-transcript.jsonl")
unreadable("a transcript gone since the listing", agent_path("session-7", "gone"))

# ================= (n) job summary with all of them ==================
# 93,500 + 30,000 = 123,500 tokens, $0.83 + $0.45 = $1.28.
r = f.job("summary", ok=False)
check("(n) job summary exits 0 and shows every job's figures",
      r.returncode == 0 and "83.5k tokens / $0.65" in row(r.stdout, a) and "2.0k tokens / $0.06" in row(r.stdout, b)
      and "8.0k tokens / $0.12" in row(r.stdout, c) and "30.0k tokens / $0.45" in row(r.stdout, d)
      and r.stdout.strip().splitlines()[-1] == "total 123.5k tokens / $1.28 (API-equivalent, factory agents only)",
      r.stdout + r.stderr)
check("(n) ...with exactly one warning for each affected transcript",
      sorted(warned(r)) == sorted(bad) and r.stderr.count("job: warning: transcript") == len(bad), r.stderr)

# ================= (o) a failed estimate ==================
print("--- an estimate that fails")
# Runs factory/bin/job with a usage() that works for the first <good> calls and raises after them.
WRAPPER = """
import importlib.machinery, importlib.util, sys
path, good, args = sys.argv[1], int(sys.argv[2]), sys.argv[3:]
loader = importlib.machinery.SourceFileLoader("factory_job", path)
job = importlib.util.module_from_spec(importlib.util.spec_from_loader(loader.name, loader))
loader.exec_module(job)
real, calls = job.usage, []
def usage(j):
    calls.append(j)
    if len(calls) > good:
        raise RuntimeError("no\\nestimate")
    return real(j)
job.usage = usage
job.main(args)
"""


def failing(good, *args):
    return subprocess.run([sys.executable, "-c", WRAPPER, str(f.repo / "factory/bin/job"), str(good), *args],
                          capture_output=True, text=True, env=f.env)


def failure_warnings(r, jid):
    return [l for l in r.stderr.splitlines() if l.startswith(f"job: warning: {jid}: ") and "RuntimeError: no estimate" in l]


e = f.job("create", "5").stdout.strip()
plant("session-8", "e1", [prompt(e), reply("msg-e1", 4000)])  # 4,000 tokens, $0.06
(f.dir(e) / "intake.md").write_text("DECISION: ACCEPT\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- ok\n\n"
                                    "## Scope\nDo it.\n")
f.bin("route", e)
f.job("sync", e)
log.write_text("")
r = failing(1, "advance", e, "spec")
check("(o) advance exits 0 when the estimate of its second sync fails, and the move is saved",
      r.returncode == 0 and f.state(e)["stage"] == "spec", r.stdout + r.stderr)
check("(o) ...the job keeps its cost_usd and tokens", figures(e) == (4000, 0.06), figures(e))
check("(o) ...one line on stderr names the job and the error", len(failure_warnings(r, e)) == 1, r.stderr)
comments = [l for l in log.read_text().splitlines() if '"comment"' in l]
check("(o) ...and the intake comment is posted once", len(comments) == 1, log.read_text())
r = f.job("sync", e, ok=False)
check("(o) a plain job sync afterwards exits 0 with the right figures",
      r.returncode == 0 and figures(e) == (4000, 0.06) and not failure_warnings(r, e), (figures(e), r.stderr))

old = f.state(b)
del old["tokens"]  # as in a job.json from before the count was recorded
(f.dir(b) / "job.json").write_text(json.dumps(old, indent=2))
r = failing(0, "summary", e, b)
check("(o) job summary exits 0 when every estimate fails, and shows a job's saved figures",
      r.returncode == 0 and "4.0k tokens / $0.06" in row(r.stdout, e) and len(failure_warnings(r, e)) == 1,
      r.stdout + r.stderr)
check("(o) ...a job with no tokens shows its cost alone and adds 0 to the total",
      "$0.06" in row(r.stdout, b) and "tokens" not in row(r.stdout, b)
      and r.stdout.strip().splitlines()[-1:] == ["total 4.0k tokens / $0.12 (API-equivalent, factory agents only)"],
      r.stdout)

# ================= (p) usage_by_agent ==================
print("--- usage per agent")
j = f.job("create", "6").stdout.strip()
summary = f.job("summary", j).stdout


def spawned(name, sidecar, *entries, start="2026-12-01T10:00:00.000Z", end="2026-12-01T10:01:30.400Z"):
    """A transcript for j that runs from start to end, and beside it a .meta.json with this text (None: no file)."""
    plant("session-9", name, [{**attachment("queued"), "timestamp": start}, prompt(j), *entries,
                              {"type": "system", "timestamp": end}])
    if sidecar is not None:
        agent_path("session-9", name).with_suffix(".meta.json").write_text(sidecar)


def meta(agent):
    return json.dumps({"agentType": agent, "description": "x"})


# Costs that don't come out to the cent: model-a output at $15 per million.
spawned("p1", meta("intake"), reply("p1", 100))                                    # 100 tokens, $0.0015
spawned("p2", meta("builder"), reply("p2", 333))                                   # 333 tokens, $0.004995
spawned("p3", meta("builder"), reply("p3", 2000), end="2026-12-01T11:00:00Z")      # 2,000 tokens, $0.03, an hour
spawned("p4", meta("reviewer-code"), reply("p4", 1000))                            # 1,000 tokens, $0.015
spawned("p5", meta("reviewer-silent-failures"), reply("p5", 500), {"type": "assistant", "message": {
    "id": "p5u", "model": "model-unpriced", "usage": {"output_tokens": 40}}})      # 540 tokens, $0.0075
f.job("sync", j)
s = f.state(j)
by = s["usage_by_agent"]
sums = lambda s: (sum(u["tokens"] for u in s["usage_by_agent"].values()),
                  round(sum(u["cost_usd"] for u in s["usage_by_agent"].values()), 2))
check("(p) usage_by_agent has intake, the builder and both reviewers, each with its own spawns, tokens, cost and seconds",
      by == {"intake": {"spawns": 1, "tokens": 100, "cost_usd": 0.0015, "seconds": 90},
             "builder": {"spawns": 2, "tokens": 2333, "cost_usd": 0.034995, "seconds": 3690},
             "reviewer-code": {"spawns": 1, "tokens": 1000, "cost_usd": 0.015, "seconds": 90},
             "reviewer-silent-failures": {"spawns": 1, "tokens": 540, "cost_usd": 0.0075, "seconds": 90}}, by)
check("(p) ...and the parts add up to the job's totals",
      sums(s) == (s["tokens"], s["cost_usd"]) == (3973, 0.06), (sums(s), s["tokens"], s["cost_usd"]))
for n, sidecar in enumerate((None, "not json", "[]", "{}", '{"agentType": 7}', meta("general-purpose"))):
    spawned(f"q{n}", sidecar, reply(f"q{n}", 100), start="whenever", end="2026-12-01T10:00:00")
r = f.job("sync", j)
s = f.state(j)
check("(p) a transcript whose agent can't be told, or isn't the factory's, counts under unknown; one with no usable "
      "times adds no seconds; the parts still add up",
      s["usage_by_agent"].pop("unknown") == {"spawns": 6, "tokens": 600, "cost_usd": 0.009, "seconds": 0}
      and s["usage_by_agent"] == by and f.state(j)["tokens"] == 4573 and sums(f.state(j)) == (4573, f.state(j)["cost_usd"]),
      f.state(j))
check("(p) job summary shows the totals as before, nothing per agent",
      re.sub(r"\s+", " ", f.job("summary", j).stdout.splitlines()[1]) == re.sub(r"\s+", " ", summary.splitlines()[1]).replace(
          "0 tokens / $0.00", "4.6k tokens / $0.07"), f.job("summary", j).stdout)

# ================= (q) transcripts Claude Code has deleted ==================
print("--- transcripts deleted since")
before = {k: f.state(j)[k] for k in ("tokens", "cost_usd", "usage_by_agent")}
(f.dir(j) / "intake.md").write_text("DECISION: NEEDS-INFO\nRISK: low\nSURFACES: none\nRESCOPED: no\n\n## Summary\n- asked\n\n"
                                    "## Questions\n1. Which?\n")
f.job("advance", j, "needs-info")  # it waits, so its transcripts are kept
f.job("sync", j)
check("(q) while Claude Code still has them, the kept copies aren't counted as well",
      {k: f.state(j)[k] for k in before} == before, f.state(j))
for path in (PROJECT / "session-9" / "subagents").iterdir():  # Claude Code's cleanup, but for the intake's
    if "p1" not in path.name:
        path.unlink()
r = f.job("sync", j)
check("(q) once it has deleted them, the copies count: the same tokens, cost and usage per agent",
      {k: f.state(j)[k] for k in before} == before, (f.state(j), before))
copy = f.dir(j) / "transcripts" / "agent-p3.jsonl.gz"  # the builder's second: 2,000 tokens, $0.03
for what, data in (("cut off", copy.read_bytes()[:-20]), ("not gzip", b"nothing"), ("garbled", copy.read_bytes()[:12] + b"\xff" * 40)):
    whole = copy.read_bytes()
    copy.write_bytes(data)
    r = f.job("sync", j, ok=False)
    copy.write_bytes(whole)
    check(f"(q) a copy that is {what}: one warning, and the rest still counts",
          r.returncode == 0 and f.state(j)["tokens"] == before["tokens"] - 2000 and r.stderr.count("agent-p3.jsonl.gz") == 1,
          (f.state(j)["tokens"], r.stderr))

check.finish()
