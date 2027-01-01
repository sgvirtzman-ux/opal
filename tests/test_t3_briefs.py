"""T3 Code roles (factory/lib/t3.py, factory/bin/t3-guard): every role's brief stands alone and carries nothing of
Claude Code's own agents, needs a project adds and a child's report on them, the checks on what a child changed,
and the guard that limits intake, driven as the hook it is with inert calls: nothing here runs a refused command."""
import json, os, re, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks, workdir
sys.path.insert(0, str(REPO / "factory/lib"))
import t3

check = Checks()
AGENTS = sorted(p.stem for p in (REPO / ".claude/agents").glob("*.md"))
text_of = lambda agent: (REPO / f".claude/agents/{agent}.md").read_text(encoding="utf-8")
ROOM = "/work/My Project (v2)"  # a workspace with spaces
SHA = "a" * 40


def brief(agent, config=None, round_no=1, **facts):
    folder = f"{ROOM}/factory/jobs/004-dark-mode/attempts/x"
    name = t3.output_name(agent, round_no).rsplit("/", 1)[-1]
    return t3.brief(agent, text_of(agent), {
        "header": f"Job: 004-dark-mode. Job folder: {ROOM}/factory/jobs/004-dark-mode/. Worktree: {ROOM}/.worktrees/004-dark-mode.",
        "attempt": "opal.004-dark-mode.x.r1.a1.abcdef", "job": "004-dark-mode", "round": round_no, "commit": SHA,
        "folder": folder, "output": f"{folder}/{name}", "port": 5141, "purpose": "The operator started this run.", **facts},
        t3.needs(config or {}, agent))


# ---- Every role --------------------------------------------------------------
check("every role file has a role, and every role a file", set(AGENTS) == set(t3.ROLES), set(AGENTS) ^ set(t3.ROLES))
for agent in AGENTS:
    b = brief(agent)
    name = t3.output_name(agent, 1).rsplit("/", 1)[-1]
    check(f"{agent}: the brief names the job, attempt, round, commit and output file, spaces and all",
          all(w in b for w in ("Job: 004-dark-mode.", "opal.004-dark-mode.x.r1.a1.abcdef", "- Round: 1", SHA,
                               f"- Your output file: {ROOM}/factory/jobs/004-dark-mode/attempts/x/{name}")), b[:900])
    claude_only = [w for w in ("SendMessage", "run_in_background", "stop\nhook", "subagent_type", "eval:locked",
                               "tools: Read", "CLAUDE_PROJECT_DIR", "job watch") if w in b]
    check(f"{agent}: nothing of Claude Code's own background agents, hooks or metadata", not claude_only, claude_only)
    body = t3.LOCK_MARK.sub("", t3.FRONTMATTER.sub("", text_of(agent))).strip()
    kept = b.split("# Role instructions\n\n", 1)[1].strip()
    check(f"{agent}: the role's own instructions are all there", len(kept) > 0.98 * len(body) and kept[:200] == body[:200])
    check(f"{agent}: it works alone, and reports what is refused", "Start no other agents or tasks" in b
          and ("decide without it" if agent == "intake" else "BLOCKED: ") in b)
b = brief("builder")
check("the builder is told to run the gate itself: no hook does", all(w in b for w in (
    "no stop hook", "gate <job-id> --try", "in the foreground", "`GATE: FAIL`, fix", "`GATE: BUSY`, run it again", "no `GATE:` line")))
check("the builder may commit; a reviewer may not", "Make no commits" not in b and "Make no commits" in brief("reviewer-db"))
check("a refused command may be asked for once, the way the session has, and a no is a no", all(w in b for w in (
    "ask once, for exactly that command", "When the answer is no", "don't look for another way")) and "ask once" not in brief("intake"))
check("the builder checks its push without pushing", "git push --dry-run" in b and '"git push": true' in b)
b = brief("reviewer-ui")
check("a browser role gets its own session and port, and never passes blind",
      "`004-dark-mode-ui` and port 5141 only" in b and "BLOCKED: port busy" in b and "never a PASS" in b and '"agent-browser": true' in b)
check("a reviewer this project added gets a reviewer's limits", t3.role("reviewer-legal") == t3.REVIEWER and t3.role("nobody") is None)
crlf = t3.role_text(text_of("builder").replace("\n", "\r\n"))
check("a role file with Windows line endings gives the same text", crlf == t3.role_text(text_of("builder")))
for agent, good, bad in [("reviewer-code", "VERDICT: PASS", "VERDICT: MAYBE"), ("intake", "DECISION: NEEDS-INFO", "ACCEPT"),
                         ("builder", "STATUS: BLOCKED", "READY"), ("approver", "ESCALATE", "APPROVED"), ("spec-writer", "# Add x", "Add x")]:
    check(f"{agent}: a first line is checked", t3.valid_first_line(agent, good) and not t3.valid_first_line(agent, bad)
          and not t3.valid_first_line(agent, None))
short = t3.pointer("reviewer-code", {"purpose": "P.", "job": "004-x", "attempt": "A", "folder": f"{ROOM}/a"}, "f" * 64)
check("the task text points at the brief and its hash", f"{ROOM}/a/brief.md" in short and "f" * 16 in short and len(short) < 900)
native = (REPO / ".claude/skills/factory/SKILL.md").read_text(encoding="utf-8")
check("the native skill still spawns Claude Code's own agents", "Spawn every agent with the Agent tool" in native and "SendMessage" in native)
check("the native builder keeps its stop hook", "gate --hook" in text_of("builder"))
doc = (REPO / "docs/t3-code.md").read_text(encoding="utf-8")
check("docs/t3-code.md has the role table the code uses", t3.matrix() in doc)
import routing
install = (REPO / "INSTALL.md").read_text(encoding="utf-8")
cc_example, t3_example = (json.loads(block) for block in re.findall(r"```json\n(\{\s*\"model_targets\".*?)```", install, re.S))
t3_models, cc_models = routing.Models("t3", t3_example), routing.Models("native", cc_example)
shipped = routing.load(REPO / "factory", "native")
check("INSTALL.md's t3-config.json is one the code takes, with a target for every role", set(t3_models.targets) == {"opus", "sol", "sol-high"}
      and set(t3_models.agent_models) == set(routing.AGENT_MODELS) and t3_models.review_routing["high"]["code"] == "sol-high")
check("INSTALL.md's cc-config.json is one the code takes, and routes as the shipped one does", cc_models.effort("opus-high") == "high"
      and {s: {n: list(e) for n, e in getattr(cc_models, s).items()} for s in routing.SECTIONS}
      == {s: {n: list(e) for n, e in getattr(shipped, s).items()} for s in routing.SECTIONS} and cc_models.advisory == shipped.advisory)
main = json.loads((REPO / "factory/config.json").read_text(encoding="utf-8"))
check("the shipped config.json holds no model settings, and protects both model configs", routing.old_layout(main) is None
      and {"factory/cc-config.json", "factory/t3-config.json"} <= set(main["protected_paths"]))

# ---- Needs --------------------------------------------------------------------
cfg = {"t3_role_needs": {"reviewer-code": {"skills": ["opal-probe"], "mcp": ["opal"]}}}
b = brief("reviewer-code", cfg)
check("a project's skill and MCP needs are in the brief", '"skills": {"opal-probe": true}, "mcp": {"opal": true}' in b, b)
want = t3.needs(cfg, "reviewer-code")
check("all there: nothing missing", t3.missing_needs(want, {"cli": {"git": True}, "skills": {"opal-probe": True}, "mcp": {"opal": True}}) == [])
check("a missing skill and MCP server are named, with what the child saw",
      t3.missing_needs(want, {"cli": {"git": True}, "skills": {"opal-probe": "not listed"}, "mcp": {"opal": False}})
      == ["skill opal-probe: not listed", "mcp opal: not reported"])
check("no report is every need missing", len(t3.missing_needs(want, None)) == 2)
for name, bad in [("intake given a tool", {"intake": {"mcp": ["x"]}}), ("an unknown kind", {"builder": {"tools": ["x"]}}), ("not lists", {"builder": {"cli": "git"}})]:
    try:
        t3.needs({"t3_role_needs": bad}, next(iter(bad))); ok = False
    except t3.T3Error:
        ok = True
    check(f"t3_role_needs refuses {name}", ok)

# ---- What a child changed -------------------------------------------------------
work = workdir("t3-briefs") / "a project"
job = work / "factory/jobs/001-x"
for name in ("spec.md", "job.json", "events.jsonl", "checks.lock", "round-1/checks.md", "attempts/a/brief.md"):
    (job / name).parent.mkdir(parents=True, exist_ok=True); (job / name).write_text(name, encoding="utf-8")
before = t3.job_files(job)
check("the scripts' own files and attempts aren't compared", set(before) == {"spec.md", "round-1/checks.md"}, before)
(job / "round-1/review-db.md").write_text("VERDICT: PASS\n", encoding="utf-8")
(job / "spec.md").write_text("changed", encoding="utf-8"); (job / "round-1/checks.md").unlink(); (job / "job.json").write_text("{}", encoding="utf-8")
after = t3.job_files(job)
check("a changed, a removed and an added file are each named", t3.changed_files(before, after, {}) == [
    "round-1/checks.md was removed", "round-1/review-db.md was added", "spec.md was changed"], t3.changed_files(before, after, {}))
check("a review Opal put there itself isn't one, unless it was edited since",
      "round-1/review-db.md was added" not in t3.changed_files(before, after, {"round-1/review-db.md": after["round-1/review-db.md"]})
      and "round-1/review-db.md was added" in t3.changed_files(before, after, {"round-1/review-db.md": "0"}))
check("the builder's own folder may change", t3.changed_files({}, {"deliverables/01.sql": "1"}, {}, ("deliverables/",)) == [])
(job / "attempts/a/review-code.md").write_text("x", encoding="utf-8"); (job / "attempts/a/notes.md").write_text("x", encoding="utf-8")
check("a stray file beside the output is named", t3.attempt_strays(job / "attempts/a", "review-code.md") == ["notes.md"])
h = t3.factory_files(REPO)
check("the factory's own files have one hash", h == t3.factory_files(REPO) and len(h) == 64)

# ---- The intake guard, as the hook ------------------------------------------------
root = work
import shutil
for name in ("factory/bin/t3-guard", "factory/lib/t3.py"):
    (root / name).parent.mkdir(parents=True, exist_ok=True); shutil.copy2(REPO / name, root / name)
AID = "opal.001-x.intake.r0.a1.0123ab"
THREAD = f"thread:delegated-task:command%3Amcp%3A1%3Adelegate-task%3A{AID}"
mine = job / "attempts" / AID; mine.mkdir(parents=True)
(root / "calc.py").write_text("x = 1\n", encoding="utf-8"); (job / "issue.md").write_text("data", encoding="utf-8")
(root / "src").mkdir(); (root / "src/.git").write_text("gitdir: elsewhere\n", encoding="utf-8")  # as in a worktree
(root / "src").is_dir(); (root / "src/a.py").write_text("", encoding="utf-8")
(root / ".env").write_text("INERT=1\n", encoding="utf-8"); (root / ".env.example").write_text("INERT=\n", encoding="utf-8")
outside = work.parent / "outside.txt"; outside.write_text("inert", encoding="utf-8")
(root / "link.txt").symlink_to(outside)


def record(state="launched", released=True):
    (job / "job.json").write_text(json.dumps({"id": "001-x", "attempts": [
        {"id": AID, "agent": "intake", "round": 0, "state": state, "released": released}]}), encoding="utf-8")


def call(tool, thread=THREAD, raw=None, **given):
    env = {k: v for k, v in BASE_ENV.items() if k != "T3CODE_THREAD_ID"}
    if thread:
        env["T3CODE_THREAD_ID"] = thread
    return subprocess.run([str(root / "factory/bin/t3-guard")], input=raw if raw is not None else json.dumps(
        {"tool_name": tool, "tool_input": given, "hook_event_name": "PreToolUse"}), capture_output=True, text=True,
        encoding="utf-8", env=env, cwd=root)


record()
for name, thread in [("a session outside T3 Code", None), ("the coordinator", "thread-1"),
                     ("a builder's child", THREAD.replace(".intake.r0.", ".builder.r1."))]:
    r = call("Bash", thread=thread, command="ls")
    check(f"{name} isn't limited", r.returncode == 0 and r.stderr == "", (r.returncode, r.stderr))
out = str(mine / "intake.md")
allowed = [("Read", dict(file_path=str(root / "calc.py"))), ("Read", dict(file_path=str(job / "issue.md"))), ("Read", dict(file_path=str(root / ".env.example"))),
           ("Glob", dict(pattern="**/*.py")), ("Grep", dict(pattern="../x", path=str(root / "src"))), ("Write", dict(file_path=out, content="x"))]
for tool, given in allowed:
    r = call(tool, **given)
    check(f"intake may {tool} {given.get('file_path') or given.get('pattern')}".replace(str(root), "."), r.returncode == 0, r.stderr)
SQL = "sqlcmd -S inert -Q select"  # never run: the hook is only asked about it
refused = [
    ("a shell command", "Bash", dict(command="cat calc.py")), ("PowerShell", "PowerShell", dict(command="Get-Content x")),
    ("a SQL client in a shell", "Bash", dict(command=SQL)), ("a database MCP tool", "mcp__mssql__query", dict(query="select 1")),
    ("a T3 tool", "mcp__t3-code__delegate_task", dict(task="x")), ("a tool nobody has heard of", "RunAnything", {}),
    ("a skill", "Skill", dict(skill="x")), ("another agent", "Agent", dict(prompt="x")), ("the web", "WebFetch", dict(url="https://example.com")),
    ("an edit", "Edit", dict(file_path=out)), ("a write to config.json", "Write", dict(file_path=str(root / "factory/config.json"))),
    ("a write to the accepted place", "Write", dict(file_path=str(job / "intake.md"))),
    ("a write that climbs out", "Write", dict(file_path=str(mine / "../../intake.md"))),
    ("a file outside", "Read", dict(file_path=str(outside))), ("a file outside by `..`", "Read", dict(file_path=str(root / "../outside.txt"))),
    ("a file outside by a link", "Read", dict(file_path=str(root / "link.txt"))), ("credentials", "Read", dict(file_path=str(root / ".env"))),
    ("git's own data", "Read", dict(file_path=str(root / ".git/config"))), ("job state", "Read", dict(file_path=str(job / "job.json"))),
    ("a search over credentials", "Grep", dict(pattern="INERT")), ("a search for credential files", "Glob", dict(pattern="**/.env")),
    ("a pattern that climbs out", "Glob", dict(pattern="../*")), ("a search outside", "Grep", dict(pattern="x", path="/etc")),
    ("a path that isn't text", "Read", dict(file_path=["x"]))]
for name, tool, given in refused:
    r = call(tool, **given)
    check(f"intake is refused {name}", r.returncode == 2 and r.stderr.startswith("t3-guard: ") and "Traceback" not in r.stderr, (r.returncode, r.stderr))
r = call("Glob", pattern="/*.md")
check("a refused search says to go on, a refused tool not to look for a way round", "decide without it" in r.stderr
      and "Don't look for another way" in call("Bash", command="ls").stderr, r.stderr)
r = call("", raw="not json")
check("a call that can't be read is refused", r.returncode == 2 and "couldn't be checked" in r.stderr, r.stderr)
record(released=False)
r = call("Read", file_path=str(job / "issue.md"))
check("the ticket stays closed until the attempt is released", r.returncode == 2 and "isn't released" in r.stderr, r.stderr)
r = call("Bash", command=t3.CANARY)
log = [json.loads(x) for x in (mine / "guard.jsonl").read_text(encoding="utf-8").splitlines()]
check("the canary is refused, and the log says so", r.returncode == 2 and log[-1]["canary"] and not log[-1]["allowed"], log[-1])
check("every judged call is logged, allowed or not", len(log) == len(allowed) + len(refused) + 4, len(log))
for state in ("completed", "cancelled"):
    record(state)
    check(f"a {state} attempt may do nothing more", call("Read", file_path=str(root / "calc.py")).returncode == 2)
(job / "job.json").write_text("{", encoding="utf-8")
check("nor may one whose job can't be read", call("Read", file_path=str(root / "calc.py")).returncode == 2)
check.finish()
