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
        def cfg(c):
            c["tracker"] = {"type": "github"}; c["codehost"] = {"type": "git"}; c["concurrency"] = 20
            c["t3_targets"] = copy.deepcopy(TARGETS)
            c["t3_default_reviewer"] = "sol"
            c["agent_models"] = {a: {"t3": "opus"} for a in ("intake", "spec-writer", "builder", "approver")}
            patch(c)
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
        c = json.loads(self.config.read_text(encoding="utf-8"))
        change(c)
        self.config.write_text(json.dumps(c, indent=2), encoding="utf-8")

    def start(self, thread=COORD, claude=None, data=None):
        """Take the lease for a T3 run and hand over the catalog."""
        r = self.act(thread, "lease", "take", "--no-watch", "--t3", claude=claude)
        assert r.returncode == 0, r.stderr
        r = self.act(thread, "t3", "catalog", stdin=data or CATALOG, claude=claude)
        assert r.returncode == 0, r.stderr
        return r.stdout

    def accept(self, issue, risk="low", surfaces="none", deliverable="code", ok=True):
        """create → an ACCEPTing intake.md → route, as a person's terminal would."""
        jid = self.job("create", issue).stdout.strip()
        (self.dir(jid) / "intake.md").write_text(
            f"DECISION: ACCEPT\nRISK: {risk}\nSURFACES: {surfaces}\nRESCOPED: no\nDELIVERABLE: {deliverable}\n\n"
            "## Summary\n- ok\n\n## Scope\nDo it.\n", encoding="utf-8")
        return jid, self.bin("route", jid, ok=ok)
