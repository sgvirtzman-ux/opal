"""Attempts, models and unknown cost for a person: the board's drawer, cards and totals (its script run under `node`,
when that is on PATH, with no browser), and `job summary`, for mixed providers, missing metadata, attempts that wait,
labels that carry markup, and jobs from before T3 Code."""
import json, os, re, shutil, subprocess, sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import REPO, Checks, workdir
from t3_support import COORD, T3Factory, gated, launch, write_output

check = Checks()
page = (REPO / "factory/dashboard.html").read_text(encoding="utf-8")
script = page.split("<script>", 1)[1].split("</script>", 1)[0]
data = (REPO / "factory/floor/data.js").read_text(encoding="utf-8")


def source(text, name):
    m = re.search(rf"^( *)function {name}\(.*?^\1}}", text, re.S | re.M)
    return re.sub(rf"^{m.group(1)}", "", m.group(0), flags=re.M) if m else None


check("the board and the floor page count and word a cost the same way", all(source(script, n) and source(script, n) == source(data, n) for n in ("spend", "coverage")))
check("the drawer leaves out the attempts' folders: a brief is a prompt", "h === 'attempts/' || h === 'transcripts/'" in script)

T = {"code": {"providerInstanceId": "codex", "model": "gpt-6.2-sol"}, "opus": {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6"}}


def tried(agent, state, target="code", n=1, rnd=1, **more):
    return {"id": f"opal.1.{agent}.r{rnd}.a{n}", "agent": agent, "stage": "review", "round": rnd, "n": n, "state": state, "target": T[target],
            "options": {"reasoningEffort": "high", "serviceTier": "default", "ultracode": False}, "executed": None, "model_check": "unverified",
            "created": f"2026-12-30T10:0{n}:0{rnd}Z", **more}


MARKUP = '<img src=x onerror="alert(1)">'
base = {"id": "001-x", "title": "X", "issue": 1, "stage": "review", "round": 1, "cost_usd": 0, "tokens": 0, "started": "2026-12-30T10:00:00Z", "agents": {"reviewers": {}}}
JOBS = {
    "mixed": {**base, "usage_coverage": {"status": "unknown", "unmeasured_attempts": 4}, "attempts": [
        tried("reviewer-code", "failed", executed="gpt-6.2-sol", model_check="match", why="it wrote no review-code.md"),
        tried("reviewer-code", "completed", n=2, executed="gpt-6.2-sol", model_check="match"),
        tried("reviewer-ui", "held", "opus", executed="claude-haiku-5-5", model_check="mismatch", why="it ran on claude-haiku-5-5"),
        tried("reviewer-db", "completed")]},
    "waiting": {**base, "attempts": [tried("reviewer-security", "waiting-approval")]},
    "hostile": {**base, "attempts": [tried("reviewer-code", "blocked", executed=MARKUP, why=MARKUP, target="code") | {
        "target": {"providerInstanceId": MARKUP, "model": MARKUP}, "options": {MARKUP: MARKUP}}]},
    "bare": {**base, "attempts": [{"id": "x", "agent": "builder", "state": "launched", "round": 0, "stage": "build"}]},
    "partial": {**base, "cost_usd": 1.5, "tokens": 14449, "usage_coverage": {"status": "partial", "unmeasured_attempts": 1},
                "attempts": [tried("reviewer-code", "completed", n=5)],
                "provenance": [{"agent": "builder", "round": 1, "model": "opus", "effort": "xhigh", "t": "2026-12-30T09:00:00Z"},
                               {"agent": "reviewer-code", "round": 1, "model": "gpt-6.2-sol", "t": "2026-12-30T10:05:00Z", "t3": {"attempt": "x"}}]},
    "old": {**base, "cost_usd": 1.5, "tokens": 14449, "provenance": [{"agent": "intake", "round": 0, "model": None, "effort": None, "t": "2026-01-01T00:00:00Z"}]},
    "older": {**base, "cost_usd": 1.5, "tokens": None},
}
if shutil.which("node"):
    work = workdir("t3-history")
    (work / "run.js").write_text("""
const el = () => ({ classList: { add() {}, remove() {} }, addEventListener() {}, parentElement: {} })
globalThis.document = { getElementById: el, addEventListener() {}, querySelectorAll: () => [], body: el(), querySelector: el }
globalThis.window = { addEventListener() {} }; globalThis.location = { hash: '', protocol: 'http:' }; globalThis.setInterval = () => 0
globalThis.fetch = async () => { throw new Error('no network here') }
const fs = require('fs')
const [page, jobs] = [fs.readFileSync(process.argv[2], 'utf8'), JSON.parse(fs.readFileSync(process.argv[3], 'utf8'))]
const code = page + `
;globalThis.out = Object.fromEntries(Object.entries(JOBS).map(([k, j]) => [k, { view: attemptsView(j), rows: attemptRows(j).length, note: attemptNote(j),
  card: card(j, [], false), spend: spendOf(j) }]))
globalThis.out.totals = [coverage([JOBS.old]), coverage([JOBS.mixed]), coverage([JOBS.mixed, JOBS.old])]
`
new Function('JOBS', code)(jobs)
console.log(JSON.stringify(globalThis.out)); process.exit(0)
""", encoding="utf-8")
    (work / "page.js").write_text(script, encoding="utf-8"); (work / "jobs.json").write_text(json.dumps(JOBS), encoding="utf-8")
    r = subprocess.run(["node", str(work / "run.js"), str(work / "page.js"), str(work / "jobs.json")], capture_output=True, text=True, encoding="utf-8")
    out = json.loads(r.stdout) if r.returncode == 0 else {}
    check("the board's script runs", bool(out), r.stderr[-800:])
    if out:
        v = out["mixed"]["view"]
        row = lambda text, n: re.findall(r"<tr><td>.*?</tr>", text)[n]
        check("every try is listed, a retry beside the one before it", out["mixed"]["rows"] == 4 and v.count("reviewer-code<small>round 1") == 2 and "try 2" in v)
        first = row(v, 0)
        check("each with its role, round, provider, model asked for and options that matter", all(w in first for w in ("round 1", ">codex<", "gpt-6.2-sol", "reasoningEffort high"))
              and "serviceTier" not in first and "ultracode" not in first, first)
        check("a model that ran as asked, another one, and none reported read differently", "as asked" in v and "claude-haiku-5-5<span class=\"mark stop\">not what was asked" in v
              and "<td><span class=\"mark \">not reported" in v, v)
        check("a failure says why, and one that is held needs you", "it wrote no review-code.md" in v and "held: needs you" in v)
        check("the card says what is held", out["mixed"]["note"] == "reviewer-ui held: its result needs a look" and 'class="hint you"' in out["mixed"]["card"], out["mixed"]["note"])
        check("waiting for approval isn't a failure, on the card or in the list", "waiting for your approval in T3 Code" in out["waiting"]["card"]
              and "waiting for your approval" in out["waiting"]["view"] and "failed" not in out["waiting"]["view"])
        h = out["hostile"]["view"] + out["hostile"]["card"]
        check("a provider's labels are text, never markup", "<img" not in h and "&lt;img" in h, h[:600])
        check("missing metadata shows as unknown", "unknown" in out["bare"]["view"] and "undefined" not in out["bare"]["view"] and "not reported" in out["bare"]["view"], out["bare"]["view"])
        check("unknown cost isn't zero", out["mixed"]["spend"] == "cost unknown" and "$0.00" not in out["mixed"]["card"] and "unknown, not zero" in v)
        check("a partial one says so", out["partial"]["spend"] == "14.4k tokens / $1.50 (partial)" and "only what Claude Code" in out["partial"]["view"])
        check("Claude Code's own agents are listed too, once each", out["partial"]["rows"] == 2 and "Claude Code</td>" in row(out["partial"]["view"], 0) and "effort xhigh" in row(out["partial"]["view"], 0))
        check("a job from before T3 reads as it did", out["old"]["spend"] == "14.4k tokens / $1.50" and out["old"]["note"] is None and "its own default" in out["old"]["view"]
              and "T3" not in out["old"]["card"] and out["older"]["rows"] == 0 and out["older"]["spend"] == "$1.50", out["old"])
        check("totals: whole, unknown, and partial once anything was counted", out["totals"] == [None, "unknown", "partial"], out["totals"])
else:
    print("SKIP the board's script: no node on PATH")

# ---- job summary -------------------------------------------------------------------
f = T3Factory("t3-history", range(1, 6)); f.env["FACTORY_TEST_BEAT_SECONDS"] = "0.3"
j, plain = gated(f, "1", "medium"), gated(f, "2"); f.start()
c, s = launch(f, j, "reviewer-code"), launch(f, j, "reviewer-silent-failures")
write_output(f, j, c, "review-code.md", "VERDICT: PASS\n"); f.act(COORD, "t3", "update", j, c.id, stdin=c.result("completed", None, "VERDICT: PASS"))
f.act(COORD, "t3", "update", j, s.id, stdin=s.result("running", pendingApproval={"kind": "command"}))
r = f.act(COORD, "summary", j)
check("summary names providers, models and roles, what waits and what no model was reported for", "T3: 2 attempts: codex / gpt-6.2-sol (reviewer-code, reviewer-silent-failures); "
      "reviewer-silent-failures waiting for your approval; 1 with no reported model" in r.stdout and "total unknown" in r.stdout and "$0.00" not in r.stdout, r.stdout)
r = f.act(COORD, "summary", plain)
check("a job with no T3 attempt has the lines it always had", "T3" not in r.stdout and "total 0 tokens / $0.00 (API-equivalent, factory agents only)" in r.stdout, r.stdout)
check.finish()
