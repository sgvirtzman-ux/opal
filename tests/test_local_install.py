"""A local install, end to end: the factory's files are on disk and Git ignores them, as INSTALL.md's step 1 sets up.

The ignore lines in INSTALL.md cover every file step 1 copies, in the project and in its linked worktrees, and nothing
else of the project's. A committed install turned local, as Updating an install says, keeps its files. A job then goes
from create to merged with no factory file in its branch. It uses
GitHub mode and a fake `gh`."""
import json, os, re, sys
from pathlib import Path
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from support import FAKE_BIN, REPO, Checks, workdir
from pipeline import Factory

check = Checks()
guide = (REPO / "INSTALL.md").read_text(encoding="utf-8")
step1 = guide.split("\n## 1. Copy\n")[1].split("\n## 2. Adapt\n")[0]
ignore = re.search(r"```gitignore\n(.*?)```", step1, re.S).group(1)
listed = re.search(r"unchanged:\n\n```\n(.*?)```", step1, re.S).group(1).split()
files = [*listed, "factory/reference.json", "factory/jobs/x/job.json"]

ghdir = workdir("fake-gh-local-install"); gstate = ghdir / "gh_state.json"; glog = ghdir / "gh_log.jsonl"
gstate.write_text(json.dumps({"issues": {"31": {"title": "Issue 31", "body": "b", "author": "alice", "labels": ["factory"],
                                                "state": "OPEN", "comments": []}}}))
glog.write_text("")

def gh_cfg(cfg):
    cfg["tracker"] = {"type": "github"}; cfg["codehost"] = {"type": "github"}

f = Factory("local-install", gh_cfg, {"PATH": f"{FAKE_BIN}{os.pathsep}{os.environ['PATH']}", "FAKE_GH_STATE": str(gstate),
                                      "FAKE_GH_LOG": str(glog)})
status = lambda cwd=None: f.git("status", "--porcelain", "--untracked-files=all", cwd=cwd).splitlines()
(f.repo / "factory/reference.json").write_text("{}\n")

# ---- A committed install made local ---------------------------------------------------------
exclude = f.repo / f.git("rev-parse", "--git-path", "info/exclude").strip()
with open(exclude, "a", encoding="utf-8") as out:
    out.write(ignore)
f.git("rm", "-rq", "--cached", "factory", *[p for p in listed if not p.startswith("factory/")])
f.git("commit", "-qm", "Keep the factory local"); f.git("push", "-q", "origin", "main")
tracked = lambda ref: set(f.git("ls-tree", "-r", "--name-only", ref).split("\n")) & set(files)
check("no file of the factory is tracked, and all are on disk",
      not tracked("HEAD") and all((f.repo / p).is_file() for p in listed), tracked("HEAD"))
check("the ignore lines cover every file step 1 copies, reference.json and the jobs", status() == [], status()[:5])

# ---- What Git still sees --------------------------------------------------------------------
own = [".claude/agents/our-own.md", ".claude/skills/ours/SKILL.md", ".claude/settings.json"]
for p in own:
    (f.repo / p).parent.mkdir(parents=True, exist_ok=True); (f.repo / p).write_text("ours\n")
check("the project's own agents, skills and settings still show", status() == sorted(f"?? {p}" for p in own), status())
for p in own:
    (f.repo / p).unlink()

linked = f.work / "linked"
f.git("worktree", "add", "-q", "--detach", str(linked), "HEAD")
for p in files:
    (linked / p).parent.mkdir(parents=True, exist_ok=True); (linked / p).write_text("x\n")
f.git("add", "-A", cwd=linked)
check("git add -A in a linked worktree stages none of them", f.git("diff", "--cached", "--name-only", cwd=linked) == "")
dirs = lambda cwd: f.git("rev-parse", "--path-format=absolute", "--git-dir", "--git-common-dir", cwd=cwd).split("\n")[:2]
check("the guide's check tells a linked worktree from the project's folder",
      "git rev-parse --path-format=absolute --git-dir --git-common-dir" in guide
      and len(set(dirs(f.repo))) == 1 and len(set(dirs(linked))) == 2, (dirs(f.repo), dirs(linked)))

# ---- A job on it ----------------------------------------------------------------------------
jid = f.to_handoff_ready("31", "A change", "change.txt")
f.git("fetch", "-q", "origin")
pushed = f"origin/{f.state(jid)['branch']}"  # the fake gh records a merge and leaves origin's main as it was
check("its pushed branch has the change and no file of the factory",
      "change.txt" in f.git("ls-tree", "--name-only", pushed).split() and not tracked(pushed), tracked(pushed))
f.job("merge", jid)
check("the job goes from create to merged", f.state(jid)["stage"] == "merged", f.state(jid)["stage"])
check("the project's folder is still clean", status() == [], status()[:5])

check.finish()
