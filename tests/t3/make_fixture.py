"""Build a disposable single-repo Opal install for live T3 Code tests.

Usage: python3 tests/t3/make_fixture.py <new folder> [--remote <git url>]
       python3 tests/t3/make_fixture.py <fixture> --update

Writes a tiny app (one Python module, its tests and one page), then installs
the factory from this checkout: every file INSTALL.md's step 1 lists, with
checks.sh pointed at the app's tests. Commits it on `main`. With `--remote`
it adds `origin` and pushes `main`; without it, `origin` is a bare repo made
beside the folder, and config.json uses git mode with no code host.

It also adds two harmless probes for a T3 child to use: the skill
`opal-probe`, for Claude (.claude/skills) and Codex (.agents/skills), and
`probe/mcp_server.py`, a stdio MCP server with one tool, `opal_echo`.

Its t3-config.json has T3 targets for every role: Claude Opus 5.6 for intake, spec,
build and the UX and UI reviewers, GPT-6.2 Sol for the other reviewers and, with
more effort, the approver. `--update` copies this checkout's factory
into a fixture made earlier, and commits and pushes it.

Never point it at a folder that exists, but for --update: it refuses one.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOKEN = "opal-probe-skill-7f3a"  # what the skill tells a child to print: proof the skill's file was read

TARGETS = {
    "opus": {"providerInstanceId": "claudeAgent", "model": "claude-opus-5-6", "options": {"effort": "medium"}},
    "sol-approver": {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": {"reasoningEffort": "high"}},
    "sol": {"providerInstanceId": "codex", "model": "gpt-6.2-sol", "options": {"reasoningEffort": "medium"}},
}
APP = {
    "calc.py": '''"""A tiny calculator."""


def add(a, b):
    return a + b


def subtract(a, b):
    return a - b
''',
    "test_calc.py": '''import unittest

import calc


class CalcTest(unittest.TestCase):
    def test_add(self):
        self.assertEqual(calc.add(2, 3), 5)

    def test_subtract(self):
        self.assertEqual(calc.subtract(5, 3), 2)


if __name__ == "__main__":
    unittest.main()
''',
    "index.html": '''<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Calculator</title>
<link rel="stylesheet" href="style.css">
</head>
<body>
<main>
<h1>Calculator</h1>
<p>Adds and subtracts two numbers.</p>
</main>
</body>
</html>
''',
    "style.css": ''':root { --ink: #1b1b1f; --paper: #ffffff; --accent: #2f5fd0; --gap: 16px; }
body { margin: 0; font: 16px/1.5 system-ui, sans-serif; color: var(--ink); background: var(--paper); }
main { max-width: 40rem; margin: 0 auto; padding: calc(var(--gap) * 2) var(--gap); }
''',
    "AGENTS.md": '''# Calculator (disposable test repo)

A throwaway app for testing the Opal factory through T3 Code. No database, no
secrets, no dependencies to install.

- Tests: `python -m unittest` (or `python3`), from the repo root.
- Dev server: `python -m http.server <port> --bind 127.0.0.1`, from the repo root.
- Every function in `calc.py` has a test in `test_calc.py`.
- Styles go in `style.css`, using its custom properties.
''',
    ".gitignore": '''__pycache__/
*.pyc
.worktrees/
factory/jobs/
''',
    ".gitattributes": "* text=auto eol=lf\n",
}

SKILL = f'''---
name: opal-probe
description: Harmless probe skill for Opal's T3 tests. Use when asked to run the opal-probe skill.
---

Reply with this exact token, which appears only in this file: `{TOKEN}`
'''

MCP_SERVER = '''"""A stdio MCP server with one harmless tool, for Opal's T3 tests: opal_echo returns its text."""
import json
import sys

TOOL = {"name": "opal_echo", "description": "Return the text it is given, prefixed with `opal-echo:`.",
        "annotations": {"readOnlyHint": True},
        "inputSchema": {"type": "object", "properties": {"text": {"type": "string"}}, "required": ["text"]}}

for stream in (sys.stdin, sys.stdout):
    stream.reconfigure(encoding="utf-8", newline="\\n")
for line in sys.stdin:
    try:
        request = json.loads(line)
    except ValueError:
        continue
    if "id" not in request:
        continue
    method, params = request.get("method"), request.get("params") or {}
    reply = {"jsonrpc": "2.0", "id": request["id"]}
    if method == "initialize":
        reply["result"] = {"protocolVersion": params.get("protocolVersion", "2025-06-18"),
                           "capabilities": {"tools": {}}, "serverInfo": {"name": "opal-probe", "version": "1"}}
    elif method == "tools/list":
        reply["result"] = {"tools": [TOOL]}
    elif method == "tools/call" and params.get("name") == "opal_echo":
        text = str((params.get("arguments") or {}).get("text", ""))
        reply["result"] = {"content": [{"type": "text", "text": "opal-echo:" + text}]}
    elif method == "ping":
        reply["result"] = {}
    else:
        reply["error"] = {"code": -32601, "message": f"unknown method {method}"}
    print(json.dumps(reply), flush=True)
'''

CHECKS = '''#!/usr/bin/env bash
set -euo pipefail
for p in python3 python py; do
  if "$p" -c 'import sys' 2>/dev/null; then exec "$p" -B -m unittest; fi
done
echo "no Python on PATH" >&2
exit 1
'''


def git(folder, *args):
    subprocess.run(["git", "-C", str(folder), *args], check=True)


def install_list():
    """The files INSTALL.md's step 1 says to copy: the fenced block after `unchanged:`."""
    text = (REPO / "INSTALL.md").read_text(encoding="utf-8")
    return re.search(r"^## 1\. Copy.*?unchanged:\n\n```\n(.*?)^```", text, re.S | re.M).group(1).split()


def scripts():
    return [n for n in install_list() if n.startswith("factory/bin/")] + ["factory/checks.sh"]


def install(folder, git_mode):
    for name in install_list():
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((REPO / name).read_bytes().replace(b"\r\n", b"\n") if b"\0" not in (REPO / name).read_bytes()
                         else (REPO / name).read_bytes())
    write(folder, "factory/checks.sh", CHECKS)
    for name in scripts():
        (folder / name).chmod(0o755)
    config = json.loads((folder / "factory/config.json").read_text(encoding="utf-8"))
    config["protected_paths"].append("factory/reference.json")
    config["concurrency"] = 20  # seeded jobs hold a slot each
    if git_mode:
        config["codehost"] = {"type": "git"}
    write(folder, "factory/config.json", json.dumps(config, indent=2) + "\n")
    # The T3 run's model config: the tables a native run has (cc-config.json), every reviewer on `sol`.
    native = json.loads((folder / "factory/cc-config.json").read_text(encoding="utf-8"))
    models = {"model_targets": TARGETS,
              "agent_models": dict({agent: "opus" for agent in ("intake", "spec-writer", "builder")}, approver="sol-approver"),
              **{section: {name: {r: "sol" for r in entries} for name, entries in native[section].items()}
                 for section in ("review_routing", "surface_reviewers")},
              "advisory_reviewers": native["advisory_reviewers"]}
    # agent-browser keeps its session locks in the home folder, which Codex's sandbox can't write to.
    models["surface_reviewers"]["ui"] = {r: "opus" for r in ("ux", "ui")}
    write(folder, "factory/t3-config.json", json.dumps(models, indent=2) + "\n")


def commit(folder, message):
    git(folder, "add", "-A")
    git(folder, "update-index", "--chmod=+x", *scripts())  # Windows has no such bit to pick up
    git(folder, "commit", "-q", "-m", message)


def write(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--remote")
    parser.add_argument("--update", action="store_true")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if args.update:
        if not (folder / "probe/mcp_server.py").exists():
            sys.exit(f"make_fixture: {folder} isn't a fixture")
        git(folder, "pull", "-q", "--ff-only", "origin", "main")  # the factory's own merges move it
        old = json.loads((folder / "factory/config.json").read_text(encoding="utf-8"))
        install(folder, old["codehost"]["type"] == "git")
        if not subprocess.run(["git", "-C", str(folder), "status", "--porcelain"], capture_output=True, text=True,
                              encoding="utf-8", check=True).stdout.strip():
            print("nothing to update")
            return
        commit(folder, "Update the factory")
        git(folder, "push", "-q", "origin", "main")
        return
    if folder.exists():
        sys.exit(f"make_fixture: {folder} exists; name a new folder")
    folder.mkdir(parents=True)
    for name, text in APP.items():
        write(folder, name, text)
    for root in (".claude/skills", ".agents/skills"):
        write(folder, f"{root}/opal-probe/SKILL.md", SKILL)
    write(folder, "probe/mcp_server.py", MCP_SERVER)
    install(folder, not args.remote)
    git(folder, "init", "-q", "-b", "main")
    git(folder, "config", "core.autocrlf", "false")
    commit(folder, "Calculator with the factory installed")
    remote = args.remote
    if not remote:
        bare = folder.with_name(folder.name + "-origin.git")
        subprocess.run(["git", "init", "-q", "--bare", "-b", "main", str(bare)], check=True)
        remote = str(bare)
    git(folder, "remote", "add", "origin", remote)
    git(folder, "push", "-q", "-u", "origin", "main")
    print(folder)


if __name__ == "__main__":
    main()
