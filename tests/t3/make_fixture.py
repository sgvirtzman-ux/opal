"""Build a disposable single-repo Opal install for live T3 Code tests.

Usage: python3 tests/t3/make_fixture.py <new folder> [--remote <git url>]

Writes a tiny app (one Python module, its tests and one page), then installs
the factory from this checkout: every file INSTALL.md's step 1 lists, with
checks.sh pointed at the app's tests. Commits it on `main`. With `--remote`
it adds `origin` and pushes `main`; without it, `origin` is a bare repo made
beside the folder, and config.json uses git mode with no code host.

It also adds two harmless probes for a T3 child to use: the skill
`opal-probe`, for Claude (.claude/skills) and Codex (.agents/skills), and
`probe/mcp_server.py`, a stdio MCP server with one tool, `opal_echo`.

Never point it at a folder that exists: it refuses one.
"""

import argparse
import json
import re
import shutil
import subprocess
import sys
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOKEN = "opal-probe-skill-7f3a"  # what the skill tells a child to print: proof the skill's file was read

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
    """The files INSTALL.md's step 1 says to copy: its first fenced block after `## 1. Copy`."""
    text = (REPO / "INSTALL.md").read_text(encoding="utf-8")
    return re.search(r"^## 1\. Copy.*?^```\n(.*?)^```", text, re.S | re.M).group(1).split()


def write(folder, name, text):
    path = folder / name
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("folder", type=Path)
    parser.add_argument("--remote")
    args = parser.parse_args()
    folder = args.folder.resolve()
    if folder.exists():
        sys.exit(f"make_fixture: {folder} exists; name a new folder")
    folder.mkdir(parents=True)
    for name, text in APP.items():
        write(folder, name, text)
    for root in (".claude/skills", ".agents/skills"):
        write(folder, f"{root}/opal-probe/SKILL.md", SKILL)
    write(folder, "probe/mcp_server.py", MCP_SERVER)
    for name in install_list():
        dest = folder / name
        dest.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(REPO / name, dest)
    write(folder, "factory/checks.sh", CHECKS)
    config = json.loads((folder / "factory/config.json").read_text(encoding="utf-8"))
    config["protected_paths"].append("factory/reference.json")
    if not args.remote:
        config["codehost"] = {"type": "git"}
    write(folder, "factory/config.json", json.dumps(config, indent=2) + "\n")
    git(folder, "init", "-q", "-b", "main")
    git(folder, "config", "core.autocrlf", "false")
    git(folder, "add", "-A")
    scripts = [n for n in install_list() if n.startswith("factory/bin/")] + ["factory/checks.sh"]
    git(folder, "update-index", "--chmod=+x", *scripts)
    git(folder, "commit", "-q", "-m", "Calculator with the factory installed")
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
