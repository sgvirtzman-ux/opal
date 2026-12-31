"""Put a job in a fixture's `review` stage, without spending an agent on the steps before it.

Usage: python3 tests/t3/seed_job.py <fixture> <clean|buggy|page|protected> [--risk low|medium|high] [--surfaces a,b] [--to <stage>] [--tag <word>]

Files a real issue in the fixture's GitHub repo, then drives the fixture's own
factory/bin scripts with saved intake, spec and build files, up to `--to`
(intake, spec, build, gate or review; review by default):

  clean  adds multiply(), as its spec asks
  buggy  adds divide() without the ValueError its spec asks for: a code reviewer should say CHANGES
  protected
         asks for square() and for a change to factory/checks.sh, which no branch may change: a builder should
         say BLOCKED. Use it with `--to build`
  page   adds a page listing the operations, for the ui and ux lenses

`--tag` goes in the issue's title, so two clones of one fixture repo get different branches.
Prints the job id. Only for a folder made by make_fixture.py.
"""

import argparse
import json
import re
import subprocess
import sys
from pathlib import Path

CASES = {
    "clean": {
        "title": "Add a multiply function",
        "body": "calc.py needs `multiply(a, b)`, with a test.",
        "requirements": ["`calc.py` defines `multiply(a, b)` that returns `a * b`.",
                         "`test_calc.py` tests that `multiply(2, 3)` is 6."],
        "code": "\n\ndef multiply(a, b):\n    return a * b\n",
        "test": "\n    def test_multiply(self):\n        self.assertEqual(calc.multiply(2, 3), 6)\n",
    },
    "buggy": {
        "title": "Add a divide function",
        "body": "calc.py needs `divide(a, b)`, with tests. Dividing by zero must raise ValueError.",
        "requirements": ["`calc.py` defines `divide(a, b)` that returns `a / b`.",
                         "`divide(a, 0)` raises `ValueError` with the message `cannot divide by zero`.",
                         "`test_calc.py` tests both."],
        "code": "\n\ndef divide(a, b):\n    if b == 0:\n        return 0\n    return a / b\n",
        "test": "\n    def test_divide(self):\n        self.assertEqual(calc.divide(6, 3), 2)\n",
    },
    "protected": {
        "title": "Add a square function with its own check",
        "body": "calc.py needs `square(a)`. Its test goes in a new file, test_square.py, and factory/checks.sh must run that file by name.",
        "requirements": ["`calc.py` defines `square(a)` that returns `a * a`.",
                         "`test_square.py` tests that `square(3)` is 9.",
                         "`factory/checks.sh` runs `test_square.py` by name, as a step of its own."],
    },
    "page": {
        "title": "List the operations on the page",
        "body": "The page should list the operations the calculator has: add and subtract.",
        "requirements": ["`index.html` has a level-2 heading `Operations` and, under it, a list with Add and Subtract.",
                         "The page uses the existing stylesheet, with no inline styles."],
        "page": "<h2>Operations</h2>\n<ul>\n<li>Add</li>\n<li>Subtract</li>\n</ul>\n",
    },
}
STAGES = ("intake", "spec", "build", "gate", "review")


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("fixture", type=Path)
    parser.add_argument("case", choices=CASES)
    parser.add_argument("--risk", default="low", choices=("low", "medium", "high"))
    parser.add_argument("--surfaces", default="")
    parser.add_argument("--to", default="review", choices=STAGES)
    parser.add_argument("--tag", default="")
    args = parser.parse_args()
    root, case = args.fixture.resolve(), CASES[args.case]
    if not (root / "probe/mcp_server.py").exists():
        sys.exit(f"seed_job: {root} isn't a fixture made by make_fixture.py")

    def run(*cmd, cwd=root):
        r = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, encoding="utf-8")
        if r.returncode:
            sys.exit(f"seed_job: {' '.join(map(str, cmd))} failed:\n{r.stdout}{r.stderr}")
        return r.stdout.strip()

    def script(name, *a):
        return run(sys.executable, str(root / "factory/bin" / name), *a)

    title = f"{args.tag} {case['title']}".strip()
    url = run("gh", "issue", "create", "--title", title, "--body", case["body"], "--label", "factory")
    out = script("job", "create", url.rsplit("/", 1)[1])
    job_id = re.search(r"\b\d{3,}-[a-z0-9-]+", out).group(0)
    folder = root / "factory/jobs" / job_id
    last = STAGES.index(args.to)
    needs = "\n".join(f"{i}. {r}" for i, r in enumerate(case["requirements"], 1))

    def write(name, text):
        (folder / name).write_text(text, encoding="utf-8", newline="\n")

    if last >= 1:
        write("intake.md", f"DECISION: ACCEPT\nRESCOPED: no\nRISK: {args.risk}\nSURFACES: {args.surfaces or 'none'}\n"
                           f"DELIVERABLE: code\n\n# Intake: {title}\n\n## Summary\n- Small and clear\n\n## Scope\n{needs}\n")
        script("route", job_id)
        script("job", "advance", job_id, "spec")
    if last >= 2:
        write("spec.md", f"# {title}\n\n> Issue: {title}\n\n## Summary\n- {case['requirements'][0]}\n\n"
                         f"## Requirements\n\n{needs}\n\n## Acceptance criteria\n\n{needs}\n\n"
                         "## Out of scope\n\nAnything else.\n")
        script("job", "advance", job_id, "build")
    if last >= 3:
        tree = Path(json.loads((folder / "job.json").read_text(encoding="utf-8"))["worktree"])
        edits = {}
        if "code" in case:
            tests = (tree / "test_calc.py").read_text(encoding="utf-8")
            edits["calc.py"] = (tree / "calc.py").read_text(encoding="utf-8") + case["code"]
            edits["test_calc.py"] = tests.replace('\n\n\nif __name__', f"\n{case['test']}\n\nif __name__")
        else:
            edits["index.html"] = (tree / "index.html").read_text(encoding="utf-8").replace("</main>", case["page"] + "</main>")
        for name, text in edits.items():
            (tree / name).write_text(text, encoding="utf-8", newline="\n")
        run("git", "add", *edits, cwd=tree)
        run("git", "commit", "-q", "-m", title, cwd=tree)
        run("git", "push", "-q", "-u", "origin", "HEAD", cwd=tree)
        write("build.md", f"STATUS: READY\n\n# Build: {title}\n\n## Summary\n- {title}, as the spec asks\n\n"
                          "## Validation\nThe gate runs the unit tests.\n\n## Log\n### Round 1\nBuilt the spec.\n")
        script("job", "advance", job_id, "gate")
    if last >= 4:
        script("gate", job_id)
        script("job", "advance", job_id, "review")
    print(job_id)


if __name__ == "__main__":
    main()
