"""Generate the Codex profiles from the installed Claude role sources (UTF-8/LF)."""
import argparse
import json
from pathlib import Path

ROLES = ("intake", "spec-writer", "builder", "approver", "reviewer-code", "reviewer-db",
         "reviewer-security", "reviewer-silent-failures", "reviewer-ui", "reviewer-ux")


def source(root, role):
    path = root / ".claude" / "agents" / (role + ".md")
    text = path.read_text(encoding="utf-8-sig")
    front, sep, body = text.removeprefix("---\n").partition("\n---\n")
    fields = dict(line.split(": ", 1) for line in front.splitlines()
                  if line and not line[0].isspace() and ": " in line)
    if not sep or fields.get("name") != role or not fields.get("description") or not body.strip():
        raise ValueError(f"{path}: expected name: {role}, a one-line description and a role body")
    return fields, body


def installed(root):
    # Keep the required set and include locally tailored review lenses.
    extras = {p.stem for p in (root / ".claude/agents").glob("reviewer-*.md")}
    return (*ROLES, *sorted(extras.difference(ROLES)))


def generate(root, check=False):
    target = root / ".codex" / "agents"
    if not check:
        target.mkdir(parents=True, exist_ok=True)
    for role in installed(root):
        fields, body = source(root, role)
        profile = {"name": role, "description": fields["description"], "developer_instructions": body}
        # JSON basic strings with literal Unicode are also TOML basic strings.
        data = "".join(f"{k} = {json.dumps(v, ensure_ascii=False)}\n" for k, v in profile.items()).encode("utf-8")
        path = target / (role + ".toml")
        if check:
            if not path.is_file() or path.read_bytes() != data:
                raise ValueError(f"{path} missing or stale; run python factory/lib/roles.py")
        else:
            path.write_bytes(data)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--check", action="store_true")
    try:
        generate(Path(__file__).resolve().parents[2], parser.parse_args().check)
    except (ValueError, OSError) as error:
        parser.error(str(error))
