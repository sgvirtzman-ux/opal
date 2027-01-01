"""A T3 Code thread for the test suites: a fixture factory, its identities, and T3's catalog as the tool returns it."""
import copy, json, os, subprocess
from support import FAKE_BIN, workdir
from pipeline import Factory

COORD, OTHER, CHILD = "thread-coordinator", "thread-other", "thread:delegated-task:child"

EFFORT = lambda name, values, default: {"id": name, "values": values, "default": default}
TIER = EFFORT("serviceTier", ["default", "priority"], "default")
SOL = {"id": "gpt-6.2-sol", "options": [EFFORT("reasoningEffort", ["low", "medium", "high", "xhigh", "max", "ultra"], "low"), TIER]}
LUNA = {"id": "gpt-6-luna", "options": [EFFORT("reasoningEffort", ["low", "medium", "high"], "medium"), TIER]}
OPUS = {"id": "claude-opus-5-6", "options": [EFFORT("effort", ["low", "medium", "high", "xhigh", "max"], "medium"),
                                               {"id": "ultracode", "values": [False, True]}]}
# Trimmed from a real result (T3 0.1.18): the shape is T3's own.
CATALOG = {
    "parentThreadId": COORD, "inheritedProviderInstanceId": "claudeAgent", "inheritedModel": "claude-sonnet-5-6",
    "inheritedOptions": [], "runtimeMode": "auto", "interactionMode": "default",
    "providers": [
        {"providerInstanceId": "codex", "driverKind": "codex", "displayName": "Codex", "models": [SOL], "omittedModels": 5,
         "canRunChildTask": True, "canRunCrossProviderChildTask": True, "constraints": []},
        {"providerInstanceId": "claudeAgent", "driverKind": "claudeAgent", "displayName": "Claude", "models": [OPUS],
         "canRunChildTask": True, "canRunCrossProviderChildTask": True, "constraints": []},
        {"providerInstanceId": "acme-lab", "driverKind": "opencode", "displayName": "Acme", "models": [
            {"id": "acme/one", "label": "One"}], "canRunChildTask": True, "canRunCrossProviderChildTask": True,
         "constraints": []},
        {"providerInstanceId": "solo", "driverKind": "solo", "displayName": "Solo", "models": [{"id": "solo-1"}],
         "canRunChildTask": True, "canRunCrossProviderChildTask": False, "constraints": []},
        {"providerInstanceId": "kiro", "driverKind": "kiro", "displayName": "Kiro", "models": [{"id": "default"}],
         "canRunChildTask": False, "canRunCrossProviderChildTask": False,
         "constraints": ["Provider instance is disabled."]}],
    "features": {"appOwnedSubagents": True, "asyncPolling": True, "cancellation": True, "threadManagement": True}}

MODEL_KEYS = ("model_targets", "agent_models", "review_routing", "surface_reviewers", "advisory_reviewers", "t3_role_needs")
TARGETS = {
    "opus": {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6", "options": {"effort": "high"}},
    "sol": {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": {"reasoningEffort": "medium"}},
    "sol-deep": {"providerInstanceId": "codex", "model": "gpt-6.2-sol",
                 "options": {"reasoningEffort": "xhigh", "serviceTier": "priority"}},
}


def catalog(**changes):
    return dict(copy.deepcopy(CATALOG), **changes)


class T3Factory(Factory):
    """A factory on GitHub (fake `gh`) in git mode, driven as one T3 thread or another."""

    def __init__(self, name, issues, patch=lambda c: None):
        """patch: changes config.json and t3-config.json, as `set_config` does."""
        def cfg(c):
            c["tracker"] = {"type": "github"}; c["codehost"] = {"type": "git"}; c["concurrency"] = 20
            # The T3 run's own model config: the tables a native run has, every reviewer on `sol`.
            native = json.loads((self.repo / "factory/cc-config.json").read_text(encoding="utf-8"))
            on_sol = lambda table: {name: {r: "sol" for r in entries} for name, entries in table.items()}
            both = dict(c, model_targets=copy.deepcopy(TARGETS),
                        agent_models={a: "opus" for a in ("intake", "spec-writer", "builder", "approver")},
                        review_routing=on_sol(native["review_routing"]), surface_reviewers=on_sol(native["surface_reviewers"]),
                        advisory_reviewers=native["advisory_reviewers"])
            patch(both)
            c.clear(); c.update({k: v for k, v in both.items() if k not in MODEL_KEYS})
            (self.repo / "factory/t3-config.json").write_text(
                json.dumps({k: v for k, v in both.items() if k in MODEL_KEYS}, indent=2), encoding="utf-8")
        gh = workdir(f"fake-gh-{name}")
        self.gstate, self.glog = gh / "gh_state.json", gh / "gh_log.jsonl"
        self.gstate.write_text(json.dumps({"issues": {str(n): {
            "title": f"Issue {n}", "body": "b", "author": "alice", "labels": ["factory"], "state": "OPEN",
            "comments": []} for n in issues}}), encoding="utf-8")
        self.glog.write_text("", encoding="utf-8")
        super().__init__(name, cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}",
                                     "FAKE_GH_STATE": str(self.gstate), "FAKE_GH_LOG": str(self.glog)})
        for k in ("CLAUDE_CODE_SESSION_ID", "T3CODE_THREAD_ID"):  # the suite's to set, never the caller's
            self.env.pop(k, None)
        self.config = self.repo / "factory/config.json"
        self.models = self.repo / "factory/t3-config.json"
        self.lease = self.repo / "factory/jobs/lease.json"

    def act(self, thread, *args, stdin="", claude=None, **env):
        """`job <args>` as a T3 thread (None: outside T3 Code), with a Claude Code session id or none."""
        e = dict(self.env, **env)
        if thread:
            e["T3CODE_THREAD_ID"] = thread
        if claude:
            e["CLAUDE_CODE_SESSION_ID"] = claude
        if not isinstance(stdin, str):
            stdin = json.dumps(stdin)
        return subprocess.run([str(self.repo / "factory/bin/job"), *args], input=stdin, capture_output=True, text=True,
                              encoding="utf-8", env=e, timeout=120)

    def set_config(self, change):
        """Change config.json and t3-config.json, seen as one object: each key goes back to its own file."""
        c = {**json.loads(self.config.read_text(encoding="utf-8")), **json.loads(self.models.read_text(encoding="utf-8"))}
        change(c)
        self.config.write_text(json.dumps({k: v for k, v in c.items() if k not in MODEL_KEYS}, indent=2), encoding="utf-8")
        self.models.write_text(json.dumps({k: v for k, v in c.items() if k in MODEL_KEYS}, indent=2), encoding="utf-8")

    def snapshot(self):
        """config.json and t3-config.json as they are, for `restore`."""
        return self.config.read_text(encoding="utf-8"), self.models.read_text(encoding="utf-8")

    def restore(self, saved):
        self.config.write_text(saved[0], encoding="utf-8"); self.models.write_text(saved[1], encoding="utf-8")

    def start(self, thread=COORD, claude=None, data=None):
        """Take the lease for a T3 run and hand over the catalog."""
        r = self.act(thread, "lease", "take", "--no-watch", "--t3", claude=claude)
        assert r.returncode == 0, r.stderr
        r = self.act(thread, "t3", "catalog", stdin=data or CATALOG, claude=claude)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def accept(self, issue, risk="low", surfaces="none", deliverable="code", ok=True):
        """create → an ACCEPTing intake.md → route for a T3 run, as a person's terminal would."""
        jid = self.job("create", issue).stdout.strip()
        (self.dir(jid) / "intake.md").write_text(
            f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\nDELIVERABLE: {deliverable}\n\n"
            "## Summary\n- ok\n\n## Scope\nDo it.\n", encoding="utf-8")
        return jid, self.bin("route", jid, "--t3", ok=ok)


class Child:
    """A T3 child task as T3 reports it, and what its agent does to the disk. `launch` is the dispatch's output."""

    def __init__(self, launch, session="mcp-1"):
        self.args = launch["arguments"]
        self.id = self.args["clientRequestId"]
        self.task = f"node:delegated-task:command%3Amcp%3A{session}%3Adelegate-task%3A{self.id}"
        self.thread = f"thread:delegated-task:command%3Amcp%3A{session}%3Adelegate-task%3A{self.id}"

    def result(self, status="starting", executed=None, summary=None, **changes):
        """What delegate_task and task_status return."""
        done = status in ("completed", "interrupted", "failed")
        return {"taskId": self.task, "childThreadId": self.thread, "status": status,
                "workState": "result_available" if done else "working", "hasPendingChildRuns": False,
                "providerInstanceId": self.args["target"]["providerInstanceId"], "model": self.args["target"]["model"],
                "executedModel": executed, "summary": summary, "hasPendingQuestion": False, "pendingApproval": None, **changes}

    def read(self, status="completed", executed=None, ordinal=1, latest=None):
        """What t3_thread_read returns, to any thread."""
        run = f"run:{ordinal}"
        return {"thread": {"threadId": self.thread, "status": status, "latestRunId": latest or run, "activeRunId": None if status == "completed" else run,
                           "providerInstanceId": self.args["target"]["providerInstanceId"], "model": self.args["target"]["model"],
                           "pendingRequestCount": 0},
                "recentRuns": [{"runId": run, "ordinal": ordinal, "status": status, "model": self.args["target"]["model"], "executedModel": executed}],
                "items": []}


def dispatch(f, jid, agent, *flags, thread=COORD):
    r = f.act(thread, "t3", "dispatch", jid, agent, *flags)
    assert r.returncode == 0, r.stderr
    return Child(json.loads(r.stdout))


def launch(f, jid, agent, thread=COORD):
    """dispatch, and bind the task T3 started."""
    child = dispatch(f, jid, agent, thread=thread)
    r = f.act(thread, "t3", "bind", jid, child.id, stdin=child.result())
    assert r.returncode == 0, r.stderr
    return child


def write_output(f, jid, child, name, text):
    (f.dir(jid) / "attempts" / child.id / name).write_text(text, encoding="utf-8")


def attempt(f, jid, child):
    return next(a for a in f.state(jid)["attempts"] if a["id"] == child.id)


def gated(f, issue, risk="low", surfaces="none"):
    """A job in review, with a real branch, commit and gate."""
    jid, _ = f.accept(issue, risk, surfaces)
    d = f.dir(jid)
    f.job("advance", jid, "spec"); (d / "spec.md").write_text("# A change\n", encoding="utf-8")
    f.job("advance", jid, "build"); f.commit_and_push(jid, f"{jid}.txt", "x\n")
    (d / "build.md").write_text("STATUS: READY\n\n# Build\n\n## Summary\n- done\n\n## Log\n", encoding="utf-8")
    f.job("advance", jid, "gate"); g = f.bin("gate", jid, ok=False)
    assert "GATE: PASS" in g.stdout, g.stdout + g.stderr
    f.job("advance", jid, "review")
    return jid
