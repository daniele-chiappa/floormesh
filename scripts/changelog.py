#!/usr/bin/env python3
"""A changelog section from the Conventional Commits since a tag (or since the start).

    scripts/changelog.py [--since REF] [--version VERSION]

It prints Markdown: the breaking changes first, then the features, the fixes and the
performance work, each with its scope and short hash. Other types (docs, tests, chores)
are left out: they change nothing for who runs FloorMesh. Prepend its output to
CHANGELOG.md when releasing.
"""

import argparse
import re
import subprocess
import sys
from datetime import UTC, datetime

SUBJECT = re.compile(r"^(?P<type>[a-z]+)(?:\((?P<scope>[^)]+)\))?(?P<bang>!)?: (?P<text>.+)$")
SECTIONS = (("feat", "Features"), ("fix", "Fixes"), ("perf", "Performance"))
SEPARATOR = "\x1f"
END = "\x1e"


def commits(since: str | None) -> list[tuple[str, str, str]]:
    """(short hash, subject, body) of each commit, oldest first."""
    span = f"{since}..HEAD" if since else "HEAD"
    out = subprocess.run(  # noqa: S603 - git, with arguments of its own
        ["git", "log", "--reverse", f"--format=%h{SEPARATOR}%s{SEPARATOR}%b{END}", span],  # noqa: S607
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    found = []
    for record in out.split(END):
        if record.strip():
            short, subject, body = record.strip("\n").split(SEPARATOR, 2)
            found.append((short, subject, body))
    return found


def render(version: str, since: str | None) -> str:
    grouped: dict[str, list[str]] = {kind: [] for kind, _ in SECTIONS}
    breaking: list[str] = []
    for short, subject, body in commits(since):
        match = SUBJECT.match(subject)
        if match is None:
            continue
        scope = f"**{match['scope']}**: " if match["scope"] else ""
        line = f"- {scope}{match['text']} ({short})"
        if match["bang"] or "BREAKING CHANGE" in body:
            breaking.append(line)
        if match["type"] in grouped:
            grouped[match["type"]].append(line)
    day = datetime.now(UTC).date().isoformat()
    parts = [f"## {version} — {day}", ""]
    if breaking:
        parts += ["### Breaking changes", "", *breaking, ""]
    for kind, title in SECTIONS:
        if grouped[kind]:
            parts += [f"### {title}", "", *grouped[kind], ""]
    return "\n".join(parts)


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--since", help="a tag or commit: the changes after it")
    parser.add_argument("--version", default="Unreleased")
    args = parser.parse_args()
    sys.stdout.write(render(args.version, args.since))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
