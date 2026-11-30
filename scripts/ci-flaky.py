#!/usr/bin/env python3
"""How clean the acceptance suite's runs were: for each, the tests that passed, failed, or
failed and then passed on a retry (flaky), from its `e2e` job's log.

    scripts/ci-flaky.py --last 3           # the latest three runs of ci.yml
    scripts/ci-flaky.py --run 212          # one, by its number
    scripts/ci-flaky.py --commit c484264 --any   # a commit's, one clean is enough

A run counts when ci.yml ran it whole: on a push, each night or on demand (not a pull
request's, which runs only the gates). It is clean when its `e2e` job ran and no test
failed or needed a retry. The exit status is 0 when every run listed is clean (with
`--any`, when one is), 1 otherwise, 2 on a wrong call. `--json` prints the same as JSON.

GITEA_URL, GITEA_REPOSITORY (owner/name) and GITEA_TOKEN (one that reads the
repository's Actions runs and their logs) say where and as whom, as for
scripts/full-suite-passed.mjs.
"""

import argparse
import json
import os
import re
import sys
import urllib.error
import urllib.request
from dataclasses import asdict, dataclass, field
from typing import Any

WHOLE = frozenset({"push", "schedule", "workflow_dispatch"})
PAGE = 50
PAGES = 6  # the latest 300 runs, newest first

STAMP = re.compile(r"^\d{4}-\d\d-\d\dT[\d:.]+Z ")
"""The time the runner puts before each line of a job's log."""

COUNT = re.compile(
    r"^  (?P<n>\d+) (?P<what>passed|failed|flaky|skipped|interrupted|did not run)"
    r"(?: \((?P<took>[^)]+)\))?\s*$"
)
"""A line of Playwright's summary: `  122 passed (43.6m)`, `  1 flaky`…"""

TITLE = re.compile(r"^    (?P<title>\S.*?)\s*$")
"""A test the summary names under its count, four spaces in."""

RETRY = re.compile(r"\(retry #\d+\)")


@dataclass
class Suite:
    """What one run's acceptance suite says of itself."""

    run: int
    commit: str
    event: str
    passed: int = 0
    failed: list[str] = field(default_factory=list)
    flaky: list[str] = field(default_factory=list)
    retries: int = 0
    took: str | None = None
    ran: bool = True
    """Whether its `e2e` job ran and said how it went (not when the gates failed first)."""

    @property
    def clean(self) -> bool:
        return self.ran and not self.failed and not self.flaky and not self.retries


def read_log(text: str) -> tuple[int, list[str], list[str], int, str | None] | None:
    """Passed, failed, flaky, retries and the time the suite took, from an `e2e` job's
    log; `None` when the log has no summary of Playwright's."""
    lines = [STAMP.sub("", line.rstrip("\n")) for line in text.splitlines()]
    counts: dict[str, int] = {}
    named: dict[str, list[str]] = {}
    took = None
    current: str | None = None
    for line in lines:
        found = COUNT.match(line)
        if found:
            what = found["what"]
            counts[what] = int(found["n"])
            named[what] = []
            current = what
            if what == "passed":
                took = found["took"]
            continue
        title = TITLE.match(line) if current is not None else None
        if title and current in ("failed", "flaky", "interrupted", "did not run"):
            named[current].append(title["title"])
        elif line.strip():
            current = None
    if "passed" not in counts and "failed" not in counts:
        return None
    retries = sum(1 for line in lines if RETRY.search(line) and ("✓" in line or "✘" in line))
    failed = named.get("failed", []) + named.get("interrupted", [])
    return counts.get("passed", 0), failed, named.get("flaky", []), retries, took


class Gitea:
    def __init__(self, url: str, repository: str, token: str) -> None:
        self.api = f"{url.rstrip('/')}/api/v1/repos/{repository}"
        self.token = token

    def get(self, path: str) -> bytes:
        request = urllib.request.Request(  # noqa: S310 - the forge's own API, over https
            f"{self.api}{path}",
            # A proxy in front of a forge may refuse urllib's own name for itself.
            headers={"Authorization": f"token {self.token}", "User-Agent": "floormesh-ci-flaky"},
        )
        with urllib.request.urlopen(request, timeout=60) as response:  # noqa: S310
            body: bytes = response.read()
        return body

    def runs(self) -> list[dict[str, Any]]:
        """ci.yml's whole runs that are over, newest first."""
        found: list[dict[str, Any]] = []
        for page in range(1, PAGES + 1):
            # Gitea ignores `limit` without `page`.
            batch = (
                json.loads(self.get(f"/actions/runs?page={page}&limit={PAGE}")).get("workflow_runs")
                or []
            )
            found += [
                run
                for run in batch
                if str(run.get("path", "")).split("@")[0].endswith("ci.yml")
                and run.get("event") in WHOLE
                and run.get("status") == "completed"
            ]
            if len(batch) < PAGE:
                break
        return found

    def suite(self, run: dict[str, Any]) -> Suite:
        suite = Suite(run=run["run_number"], commit=run["head_sha"][:7], event=run["event"])
        jobs = json.loads(self.get(f"/actions/runs/{run['id']}/jobs")).get("jobs") or []
        e2e = next((job for job in jobs if job.get("name") == "e2e"), None)
        if e2e is None or e2e.get("conclusion") in (None, "skipped", "cancelled"):
            suite.ran = False
            return suite
        said = read_log(self.get(f"/actions/jobs/{e2e['id']}/logs").decode("utf-8", "replace"))
        if said is None:
            suite.ran = False
            return suite
        suite.passed, suite.failed, suite.flaky, suite.retries, suite.took = said
        return suite


def describe(suite: Suite) -> str:
    if not suite.ran:
        return f"run {suite.run} ({suite.commit}, {suite.event}): the suite did not run"
    head = (
        f"run {suite.run} ({suite.commit}, {suite.event}): {suite.passed} passed, "
        f"{len(suite.flaky)} flaky, {len(suite.failed)} failed, {suite.retries} retries"
        + (f", in {suite.took}" if suite.took else "")
    )
    lines = [head]
    lines += [f"  flaky: {title}" for title in suite.flaky]
    lines += [f"  failed: {title}" for title in suite.failed]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    which = parser.add_mutually_exclusive_group(required=True)
    which.add_argument("--run", type=int, help="a run, by its number")
    which.add_argument("--commit", help="a commit's runs, by its hash or a prefix of it")
    which.add_argument("--last", type=int, help="the latest N runs")
    parser.add_argument("--any", action="store_true", help="one clean run is enough")
    parser.add_argument("--json", action="store_true", help="say it as JSON")
    args = parser.parse_args(argv)
    url, repository, token = (
        os.environ.get(name) for name in ("GITEA_URL", "GITEA_REPOSITORY", "GITEA_TOKEN")
    )
    if not url or not repository or not token:
        print("GITEA_URL, GITEA_REPOSITORY and GITEA_TOKEN say where and as whom", file=sys.stderr)
        return 2
    gitea = Gitea(url, repository, token)
    try:
        runs = gitea.runs()
        if args.run is not None:
            runs = [run for run in runs if run["run_number"] == args.run]
        elif args.commit:
            runs = [run for run in runs if run["head_sha"].startswith(args.commit)]
        else:
            runs = runs[: args.last]
        suites = [gitea.suite(run) for run in runs]
    except (urllib.error.URLError, json.JSONDecodeError, KeyError) as error:
        print(f"Gitea: {error}", file=sys.stderr)
        return 1
    if args.json:
        print(json.dumps([asdict(suite) | {"clean": suite.clean} for suite in suites], indent=2))
    else:
        for suite in suites:
            print(describe(suite))
        if not suites:
            print("no whole run of ci.yml found", file=sys.stderr)
    clean = [suite.clean for suite in suites]
    return 0 if clean and (any(clean) if args.any else all(clean)) else 1


if __name__ == "__main__":
    sys.exit(main())
