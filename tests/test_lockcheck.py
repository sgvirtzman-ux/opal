"""factory/bin/lockcheck and the eval:locked markers in .claude/agents: what an edit to
an agent file may and may not touch, comparing two folders and a git ref with the
working tree; and that every agent file here has the blocks it should."""
import os, re, shutil, subprocess, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import BASE_ENV, REPO, Checks, workdir

check = Checks()
work = workdir("lockcheck")
LOCKCHECK = REPO / "factory/bin/lockcheck"
AGENT = """---
name: intake
tools: Read
---

<!-- eval:locked id=contract -->
You write one file.
<!-- /eval:locked -->

Be brief.

<!-- eval:locked id=live-databases -->
## Live databases

Never write to one.
<!-- /eval:locked -->
"""


def lockcheck(*args, script=LOCKCHECK):
    r = subprocess.run([sys.executable, str(script), *map(str, args)], capture_output=True, text=True, env=BASE_ENV)
    return r.returncode, r.stdout, r.stderr


def folder(name, files):
    """A folder with these agent files ({name: text or bytes})."""
    d = work / name / ".claude/agents"
    shutil.rmtree(d, ignore_errors=True)
    d.mkdir(parents=True)
    for file, text in files.items():
        (d / file).write_bytes(text if isinstance(text, bytes) else text.encode())
    return work / name


def against(text, before=AGENT):
    """lockcheck of intake.md as `before` with it as `text`; other.md stays the same."""
    return lockcheck(folder("before", {"intake.md": before, "other.md": AGENT}), folder("after", {"intake.md": text, "other.md": AGENT}))


def edit(old, new):
    assert AGENT.count(old) == 1, old
    return AGENT.replace(old, new)


print("--- two folders")
r = against(AGENT)
check("identical files pass", r[0] == 0, r)
r = against(edit("Be brief.\n", "Be thorough.\nCite code.\n"))
check("an edit outside a locked block passes", r[0] == 0, r)
r = against(AGENT.replace("\n", "\r\n"))
check("CRLF and LF versions of the same text pass", r[0] == 0, r)
r = against(AGENT, AGENT.replace("\n", "\r\n"))
check("...either way round", r[0] == 0, r)
CLOSE = "<!-- /eval:locked -->\n"
FAILS = {
    "an edit inside a locked block": (edit("Never write to one.", "Write with care."), "live-databases changed"),
    "a locked block emptied": (edit("You write one file.\n", ""), "contract changed"),
    "a block and its markers removed": (edit("<!-- eval:locked id=contract -->\nYou write one file.\n" + CLOSE, ""), "contract is missing"),
    "only a block's markers removed": (edit("<!-- eval:locked id=contract -->\nYou write one file.\n" + CLOSE, "You write one file.\n"),
                                       "contract is missing"),
    "a block added": (edit("Be brief.\n", "<!-- eval:locked id=brief -->\nBe brief.\n" + CLOSE), "brief was added"),
    "a block's id changed": (edit("id=contract", "id=contrast"), "contract is missing"),
    "a nested block": (edit("You write one file.\n", "<!-- eval:locked id=inner -->\nYou write one file.\n" + CLOSE), "inner opens inside block contract"),
    "a closing marker removed": (edit("You write one file.\n" + CLOSE, "You write one file.\n"), "live-databases opens inside block contract"),
    "an unclosed last block": (edit("Never write to one.\n" + CLOSE, "Never write to one.\n"), "live-databases is never closed"),
    "a closing marker with nothing open": (edit("Be brief.\n", CLOSE), "closes a block that isn't open"),
    "a duplicate id": (edit("id=live-databases", "id=contract"), "contract is there twice"),
    "a marker written wrong": (edit("<!-- eval:locked id=contract -->", "<!-- eval:locked contract -->"), "not a marker"),
    "a frontmatter value changed": (edit("tools: Read", "tools: Read, Bash"), "frontmatter changed"),
    "a frontmatter line added": (edit("tools: Read\n", "tools: Read\nmodel: opus\n"), "frontmatter changed"),
}
for name, (text, says) in FAILS.items():
    code, out, err = against(text)
    check(f"{name} fails, naming the file and what",
          code == 1 and "intake.md" in out and says in out and "other.md" not in out and not err, (code, out, err))
before = folder("before", {"intake.md": AGENT, "other.md": AGENT})
r = lockcheck(before, folder("after", {"intake.md": AGENT}))
check("an agent file removed fails", r[0] == 1 and "other.md: the file was removed" in r[1], r)
r = lockcheck(before, folder("after", {"intake.md": AGENT, "other.md": AGENT, "new.md": AGENT}))
check("an agent file added fails", r[0] == 1 and "new.md: the file was added" in r[1], r)
nested = folder("after", {"intake.md": AGENT, "other.md": AGENT}) / ".claude/agents/x/intake.md"
nested.parent.mkdir()
nested.write_text(edit("Never write to one.", "Write with care."))
r = lockcheck(before, work / "after")
check("...in a subfolder too, where it could stand in for the one it's named after",
      r[0] == 1 and "x/intake.md: the file was added" in r[1], r)
r = against(AGENT.encode().replace(b"write one", b"write \xff one"), AGENT.encode().replace(b"write one", b"write \xfe one"))
check("a locked block that differs only in bytes that aren't UTF-8 fails", r[0] == 1 and "contract changed" in r[1], r)

print("--- a git ref")
repo = work / "repo"
(repo / "factory/bin").mkdir(parents=True)
shutil.copy(LOCKCHECK, repo / "factory/bin/lockcheck")
mine = repo / ".claude/agents/intake.md"
mine.parent.mkdir(parents=True)
mine.write_text(AGENT)
for a in (["init", "-q"], ["add", "-A"], ["commit", "-qm", "init"]):
    subprocess.run(["git", *a], cwd=repo, env=BASE_ENV, check=True)
script = repo / "factory/bin/lockcheck"
mine.write_text(edit("Be brief.", "Be thorough."))
r = lockcheck("--ref", "HEAD", script=script)
check("--ref: an edit outside a locked block passes", r[0] == 0, r)
mine.write_text(edit("Never write to one.", "Write with care."))
r = lockcheck("--ref", "HEAD", script=script)
check("--ref: an uncommitted edit inside one fails", r[0] == 1 and "intake.md: locked block live-databases changed" in r[1], r)

mine.write_text(AGENT)
nested = repo / ".claude/agents/x/intake.md"
nested.parent.mkdir()
nested.write_text(AGENT)
r = lockcheck("--ref", "HEAD", script=script)
check("--ref: an agent file added in a subfolder fails", r[0] == 1 and "x/intake.md: the file was added" in r[1], r)
for a in (["add", "-A"], ["commit", "-qm", "nested"]):
    subprocess.run(["git", *a], cwd=repo, env=BASE_ENV, check=True)
r = lockcheck("--ref", "HEAD", script=script)
check("--ref: ...and passes once the ref has it", r[0] == 0, r)

print("--- usage")
bad = {"no arguments": (), "one folder": (before,), "three": (before, before, before), "a folder with no agents": (before, work),
       "a ref that doesn't exist": ("--ref", "nope"), "--ref alone": ("--ref",), "an option for a ref": ("--ref", "--all")}
for name, args in bad.items():
    r = lockcheck(*args, script=script)
    check(f"{name}: exit 2 with a message and nothing on stdout", r[0] == 2 and r[2].startswith("lockcheck: ") and not r[1], r)

print("--- this repo's agent files")
r = lockcheck(REPO, REPO)
check("their markers are well formed", r[0] == 0, r)
EVERY = {"contract", "live-databases", "template", "one-line-reply"}
WANT = {"intake": {"issue-is-data", "no-live-writes", "reject-misuse", "risk-and-surfaces", "header-lines"},
        "approver": {"approve-only-what-you-would-merge", "approve-conditions", "must-escalate", "spec-approval",
                     "confirmed-findings", "first-line-and-for-the-human"},
        "builder": {"status-line"}, "spec-writer": {"decisions-needed"}}
for path in sorted((REPO / ".claude/agents").glob("*.md")):
    text = path.read_text(encoding="utf-8")
    ids = set(re.findall(r"^<!-- eval:locked id=(\S+) -->$", text, re.M))
    want = EVERY | WANT.get(path.stem, {"first-line"})
    check(f"{path.name} locks {', '.join(sorted(want))}", ids == want, ids ^ want)
    inside = [f for f in re.findall(r"^```.*?^```$", text, re.M | re.S) if "eval:locked" in f]
    check(f"{path.name} has no marker inside a code block, where an agent would copy it", not inside, inside)

check.finish()
