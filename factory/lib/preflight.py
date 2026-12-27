"""Offline checks. The active Codex session confirms its model catalogue and real thread limit."""
import shutil
import sys

import roles
import runtimes
import shell
import slots


def check(root, config, threads):
    if sys.version_info < (3, 10):
        raise ValueError("Python 3.10+ required")
    roles.generate(root, check=True)
    for tier in ("fable", "opus", "sonnet"):
        runtimes.codex(config, tier)
    available = roles.installed(root)
    for section in ("review_routing", "surface_reviewers"):
        if not isinstance(config.get(section), dict):
            raise ValueError(f"config.json {section} must be an object")
        for entries in config[section].values():
            if not isinstance(entries, dict):
                raise ValueError(f"invalid reviewer table in config.json {section}")
            for reviewer, value in entries.items():
                if "reviewer-" + reviewer not in available:
                    raise ValueError(f"{section}: unknown Codex reviewer {reviewer}")
                if isinstance(value, str):
                    runtimes.codex(config, value)
                elif isinstance(value, dict) and isinstance(value.get("model"), str):
                    runtimes.codex(config, value["model"], value.get("effort"))
                else:
                    raise ValueError(f"{section}: invalid reviewer entry for {reviewer}")
    for tool in ("git", "gh"):
        if not shutil.which(tool):
            raise ValueError(f"{tool} missing from PATH")
    bash = shell.find_bash(config)
    if sys.platform.startswith("win") and (shell._is_wsl_launcher(bash) or
                                          not shell.describe(bash).startswith(("MINGW", "MSYS"))):
        raise ValueError(f"expected Git Bash, not WSL: check config.json bash ({bash})")
    print(f"Python {sys.version.split()[0]}, git, gh, {bash}, {len(available)} Codex roles OK")
    if not shutil.which("agent-browser"):
        print("warning: agent-browser missing; visible changes need browser evidence", file=sys.stderr)
    hooks = root / ".codex" / "hooks.json"
    status = "verify builder hook trust in /hooks" if hooks.is_file() else "missing .codex/hooks.json"
    print(f"warning: {status}; always run gate --try and the authoritative gate", file=sys.stderr)
    cap = slots.capacity(root, threads)
    wanted = config["concurrency"]
    if cap is None:
        print(f"warning: concurrency {wanted}, effective thread cap unknown; confirm with --threads N", file=sys.stderr)
    else:
        print(f"concurrency {wanted}, Codex thread cap {cap}")
        if cap < wanted:
            print(f"warning: only {cap} of {wanted} jobs can run agents simultaneously; batch the rest",
                  file=sys.stderr)
