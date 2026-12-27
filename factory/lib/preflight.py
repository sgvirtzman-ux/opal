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
    available = roles.installed(root)
    selections = {tier: runtimes.codex(config, tier) for tier in ("fable", "opus", "sonnet")}
    for role in runtimes.PIPELINE.values():
        fields, _ = roles.source(root, role)
        tier = fields.get("model")
        selections[f"{role} ({tier})"] = runtimes.codex(config, tier)
    if "review_routing" not in config:
        raise ValueError("config.json has no review_routing section")
    for section in ("review_routing", "surface_reviewers"):
        for name, entries in runtimes.review_table(config, section, "codex").items():
            for reviewer, (tier, effort) in entries.items():
                key = f"{section}.{name}.{reviewer}"
                if "reviewer-" + reviewer not in available:
                    raise ValueError(f"{key}: unknown Codex reviewer {reviewer}")
                try:
                    selections[key] = runtimes.codex(config, tier, effort)
                except ValueError as error:
                    raise ValueError(f"{key}: {error}") from error
    for tool in ("git", "gh"):
        if not shutil.which(tool):
            raise ValueError(f"{tool} missing from PATH")
    bash = shell.find_bash(config)
    if sys.platform.startswith("win") and (shell._is_wsl_launcher(bash) or
                                          not shell.describe(bash).startswith(("MINGW", "MSYS"))):
        raise ValueError(f"expected Git Bash, not WSL: check config.json bash ({bash})")
    print(f"Python {sys.version.split()[0]}, git, gh, {bash}, {len(available)} Codex roles OK")
    cap = slots.capacity(root, threads)
    print("Configured Codex model and effort pairs (confirm availability in your session):")
    for name, setting in selections.items():
        print(f"  {name}: {setting['model']} ({setting['effort']})")
    if not shutil.which("agent-browser"):
        print("warning: agent-browser missing; visible changes need browser evidence", file=sys.stderr)
    hooks = root / ".codex" / "hooks.json"
    status = "verify builder hook trust in /hooks" if hooks.is_file() else "missing .codex/hooks.json"
    print(f"warning: {status}; always run gate --try and the authoritative gate", file=sys.stderr)
    wanted = config["concurrency"]
    if cap is None:
        print(f"warning: concurrency {wanted}, effective thread cap unknown; confirm with --threads N", file=sys.stderr)
    else:
        print(f"concurrency {wanted}, Codex thread cap {cap}")
        if cap < wanted:
            print(f"warning: only {cap} of {wanted} jobs can run agents simultaneously; batch the rest",
                  file=sys.stderr)
