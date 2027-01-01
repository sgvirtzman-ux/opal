"""A job Claude Code's own agents did reads the same before and after: `job sync` and `job summary` with factory/ as it is
at a git ref (default HEAD) and in the working tree, on identical copies of a job with fixed transcripts, at the same path.
Usage, cost, tokens, provenance, intake commit, prompt hashes, output and events must match; so must what a new native
spawn records. Each version runs with its own config files: the ref's may be from before the model settings had their
own file (cc-config.json), so the hashes of those files are left out of the comparison. Needs a git checkout.

Usage: python3 tests/test_t3_native.py [<ref>]
"""
import json, os, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, FAKE_BIN, REPO, STRICT_ENCODING, Checks, workdir
check = Checks()
ENV = {k: v for k, v in BASE_ENV.items() if k not in STRICT_ENCODING and k not in ("T3CODE_THREAD_ID", "CLAUDE_CODE_SESSION_ID")}
REF = sys.argv[1] if len(sys.argv) > 1 else "HEAD"
work = workdir("t3-native"); repo, cfg = work / "repo", work / "cfg"
git = lambda *a, cwd=repo: subprocess.run(["git", *a], cwd=cwd, env=ENV, check=True, capture_output=True, text=True).stdout.strip()
STAMP = re.compile(r"\d{4}-\d\d-\d\dT[\d:.]+Z")

# The files as the ref has them, and as they are now; the project's own part is the same for both.
old = work / "old"; old.mkdir()
tar = subprocess.run(["git", "-C", str(REPO), "archive", REF, "factory", ".claude"], capture_output=True, check=True).stdout
subprocess.run(["tar", "-x", "-C", str(old)], input=tar, check=True)
SHARED = (".claude/agents", ".claude/skills/factory")  # what the hashes are of: a project's, not the change's
CONFIGS = ("factory/config.json", "factory/cc-config.json")  # each version's own
OWN = ("config_sha256", "models_sha256")  # the hashes of those


def install(source):
    if (repo / "factory").exists():
        for name in ("bin", "lib"):
            shutil.rmtree(repo / "factory" / name)
    for name in ("factory/bin", "factory/lib"):
        shutil.copytree(source / name, repo / name, ignore=shutil.ignore_patterns("__pycache__"))
    for name in CONFIGS:
        (repo / name).unlink(missing_ok=True)
        if (source / name).exists():
            shutil.copy2(source / name, repo / name)


install(old)
for name in SHARED:
    (repo / name).parent.mkdir(parents=True, exist_ok=True)
    (shutil.copytree if (old / name).is_dir() else shutil.copy2)(old / name, repo / name)
(repo / ".gitignore").write_text("factory/\n", encoding="utf-8")
git("init", "-q", "-b", "main"); (repo / "a.txt").write_text("a\n", encoding="utf-8"); git("add", ".gitignore", "a.txt"); git("commit", "-qm", "init")
SHA = git("rev-parse", "HEAD")
jid = "001-add-a-subtract-function"
job = repo / "factory/jobs" / jid
shutil.copytree(REPO / "examples/jobs" / jid, job)
state = json.loads((job / "job.json").read_text(encoding="utf-8"))
hashes = {"agent_sha256": "a" * 64, "config_sha256": "b" * 64, "skill_sha256": "c" * 64, "factory_commit": SHA, "factory_dirty": False}
state.update(stage="merged", intake_sha=SHA, intake_dirty=False, provenance=[
    {"round": 0, "t": "2026-11-01T10:00:00Z", "agent": "intake", "model": None, "effort": None, **hashes, "intake_sha": SHA, "intake_dirty": False},
    {"round": 1, "t": "2026-11-01T10:20:00Z", "agent": "builder", "model": "opus", "effort": "xhigh", **hashes}])
(job / "job.json").write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
sub = cfg / "projects" / re.sub(r"[^A-Za-z0-9]", "-", str(repo)) / "session-1/subagents"; sub.mkdir(parents=True)
for n, (agent, model, tokens) in enumerate([("intake", "claude-fable-5-2", 1200), ("builder", "claude-opus-5-6", 90000), ("builder", "claude-opus-5-6", 4000),
                                            ("reviewer-code", "claude-sonnet-5-6", 30000), ("approver", "model-with-no-price", 700)]):
    lines = [{"type": "user", "timestamp": f"2026-11-01T10:0{n}:00Z", "message": {"content": f"Job: {jid}. Job folder: {job.as_posix()}/. Go."}},
             {"type": "assistant", "timestamp": f"2026-11-01T10:0{n}:40Z", "message": {"id": f"m{n}", "model": model, "usage": {
                 "input_tokens": tokens, "output_tokens": tokens // 10, "cache_creation_input_tokens": 500, "cache_read_input_tokens": 9000,
                 "cache_creation": {"ephemeral_1h_input_tokens": 200}}}}]
    (sub / f"agent-{n}.jsonl").write_text("\n".join(json.dumps(x) for x in lines) + "\n", encoding="utf-8")
    (sub / f"agent-{n}.meta.json").write_text(json.dumps({"agentType": agent}), encoding="utf-8")
live = repo / "factory/jobs/002-live"; live.mkdir()
(live / "job.json").write_text(json.dumps({**state, "id": "002-live", "issue": 2, "issue_ref": "#2", "stage": "intake", "round": 0, "intake": None, "agents": None,
    "provenance": [], "reviews": {}, "gate": None, "pr": None, "pr_url": None, "ended": None}, indent=2) + "\n", encoding="utf-8")
shutil.copytree(repo / "factory/jobs", work / "jobs")  # as both runs find it
gh = work / "gh.json"; gh.write_text('{"issues": {}}', encoding="utf-8")
env = dict(ENV, CLAUDE_CONFIG_DIR=str(cfg), PATH=f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", FAKE_GH_STATE=str(gh), FAKE_GH_LOG=str(work / "gh.log"), CLAUDE_CODE_SESSION_ID="s1")


def scenario(source):
    install(source)
    shutil.rmtree(repo / "factory/jobs"); shutil.copytree(work / "jobs", repo / "factory/jobs")
    said = []
    for args in (["sync", jid, "--local"], ["sync", jid], ["summary", jid], ["header", jid], ["lease", "take", "--no-watch"], ["lease"],
                 ["model", "builder"], ["spawned", "002-live", "intake"], ["summary", jid], ["lease", "release"]):
        r = subprocess.run([sys.executable, str(repo / "factory/bin/job"), *args], capture_output=True, text=True, env=env, cwd=repo)
        said.append([args, r.returncode, STAMP.sub("<t>", r.stdout), STAMP.sub("<t>", r.stderr)])
    read = lambda n, f: (repo / "factory/jobs" / n / f)
    spawn = json.loads(read("002-live", "job.json").read_text(encoding="utf-8"))["provenance"]
    less = lambda record: {k: v for k, v in record.items() if k not in OWN}
    events = [[less(json.loads(STAMP.sub("<t>", line))) for line in read(n, "events.jsonl").read_text(encoding="utf-8").splitlines()]
              if read(n, "events.jsonl").exists() else [] for n in (jid, "002-live")]
    return {"said": said, "job": json.loads(read(jid, "job.json").read_text(encoding="utf-8")), "spawn": [less({**s, "t": "<t>"}) for s in spawn], "events": events}


print(f"comparing factory/bin and factory/lib at {REF} with the working tree")
a, b = scenario(old), scenario(REPO)
check("the job has figures to compare", a["job"]["tokens"] > 100000 and a["job"]["cost_usd"] > 0 and set(a["job"]["usage_by_agent"]) == {
    "intake", "builder", "reviewer-code", "approver"}, a["job"].get("usage_by_agent"))
for key in ("tokens", "cost_usd", "usage_by_agent", "provenance", "intake_sha", "intake_dirty"):
    check(f"{key} is the same", a["job"][key] == b["job"][key], (a["job"][key], b["job"][key]))
check("the whole job.json is the same", a["job"] == b["job"], [k for k in {*a["job"], *b["job"]} if a["job"].get(k) != b["job"].get(k)])
for x, y in zip(a["said"], b["said"]):
    check(f"`job {' '.join(x[0])}` says the same", x == y and x[1] == 0, (x, y))
check("a new native spawn records the same: model, effort, prompt and skill hashes, and intake's commit", a["spawn"] == b["spawn"]
      and b["spawn"][0]["intake_sha"] == SHA and "t3" not in b["spawn"][0], (a["spawn"], b["spawn"]))
check("and logs the same events", a["events"] == b["events"], (a["events"], b["events"]))
check.finish()
