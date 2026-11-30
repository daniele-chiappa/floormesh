"""scripts/ci-flaky.py: how clean the acceptance suite's runs were, from their logs."""

import importlib.util
import json
from pathlib import Path
from typing import Any

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "ci-flaky.py"
spec = importlib.util.spec_from_file_location("ci_flaky", SCRIPT)
assert spec is not None
assert spec.loader is not None
ci_flaky = importlib.util.module_from_spec(spec)
spec.loader.exec_module(ci_flaky)

IN = "\u203a"  # what Playwright puts between a test's file, its groups and its title
I21 = (
    f"e2e/i21-vehicles-between-floors.spec.ts:87:3 {IN} iteration 21 {IN} criteria 2 and 3: "
    "the emulated AMR in 3.0, riding the elevator from floor to floor"
)
I11 = f"e2e/i11-embed.spec.ts:52:3 {IN} iteration 11: FloorMesh in an intranet {IN} criteria 6"


def log(*lines: str) -> str:
    """A job's log as the runner keeps it: each line after the time it was written."""
    return "\n".join(f"2026-11-16T07:34:44.2228917Z {line}" for line in lines)


FLAKY = log(
    "Running 123 tests using 1 worker",
    "",
    f"  ✘   70 {I21} (7.6m)",
    f"  ✓   71 {I21} (retry #1) (1.5m)",
    f"  ✓   72 e2e/i3-draggable.spec.ts:77:1 {IN} iteration 3 (30.7s)",
    "",
    f"  1) {I21} ",
    "",
    "    Error: the condition was not met in time",
    "",
    "  Slow test file: e2e/i9-places-alarms.spec.ts (7.4m)",
    "  1 flaky",
    f"    {I21} ",
    "  122 passed (52.5m)",
    "(node:31909) [DEP0040] DeprecationWarning: The `punycode` module is deprecated.",
)

FAILED = log(
    f"  ✘   21 {I11} (20.5s)",
    f"  ✘   22 {I11} (retry #1) (25.1s)",
    "  1 failed",
    f"    {I11} ",
    "  2 skipped",
    "  120 passed (44.0m)",
)

CLEAN = log(
    f"  ✓    1 e2e/c3-c4-widgets.spec.ts:10:1 {IN} widgets (12.0s)",
    "  123 passed (43.6m)",
)


def test_a_flaky_run_names_the_test_that_passed_the_second_time() -> None:
    assert ci_flaky.read_log(FLAKY) == (122, [], [I21], 1, "52.5m")


def test_a_failed_run_names_the_test_that_failed_twice() -> None:
    assert ci_flaky.read_log(FAILED) == (120, [I11], [], 1, "44.0m")


def test_a_clean_run_has_neither() -> None:
    assert ci_flaky.read_log(CLEAN) == (123, [], [], 0, "43.6m")


def test_a_log_without_the_summary_says_nothing() -> None:
    assert ci_flaky.read_log(log("Job 'e2e' failed", "exit status 1")) is None


def run(
    number: int, sha: str, event: str = "push", path: str = "ci.yml@refs/heads/main"
) -> dict[str, Any]:
    return {"id": number - 200, "run_number": number, "head_sha": sha, "event": event,
            "status": "completed", "path": path}  # fmt: skip


RUNS = [
    run(213, "c484264aa", path="release.yml@refs/tags/v0.12.0"),
    run(212, "c484264aa"),
    run(211, "7ca06adbb"),
    run(210, "d9cff08cc", event="pull_request", path="ci.yml@refs/pull/1/head"),
    run(209, "d9cff08cc", event="schedule"),
    run(208, "d9cff08cc"),
    run(207, "3093284dd"),
]
LOGS = {12: CLEAN, 11: FLAKY, 9: CLEAN, 8: FAILED}


@pytest.fixture
def gitea(monkeypatch: pytest.MonkeyPatch) -> None:
    """The forge, as its API answers: the runs above, and the logs of their `e2e` jobs
    (none for run 207, whose gates failed)."""

    def get(self: Any, path: str) -> bytes:
        if path.startswith("/actions/runs?"):
            return json.dumps({"workflow_runs": RUNS}).encode()
        if path.endswith("/jobs"):
            run = int(path.split("/")[3])
            conclusion = "success" if run in LOGS else "skipped"
            return json.dumps(
                {"jobs": [{"id": run * 100, "name": "e2e", "conclusion": conclusion}]}
            ).encode()
        return LOGS[int(path.split("/")[3]) // 100].encode()

    monkeypatch.setattr(ci_flaky.Gitea, "get", get)
    for name, value in (
        ("GITEA_URL", "https://forge.example"),
        ("GITEA_REPOSITORY", "owner/floormesh"),
        ("GITEA_TOKEN", "a-token"),
    ):
        monkeypatch.setenv(name, value)


@pytest.mark.usefixtures("gitea")
class TestRuns:
    def test_the_latest_runs_are_clean_only_if_each_is(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert ci_flaky.main(["--last", "1"]) == 0
        assert ci_flaky.main(["--last", "2"]) == 1
        said = capsys.readouterr().out
        assert "run 211 (7ca06ad, push): 122 passed, 1 flaky, 0 failed, 1 retries, in 52.5m" in said
        assert f"  flaky: {I21}" in said

    def test_a_pull_request_s_run_and_other_workflows_do_not_count(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert ci_flaky.main(["--last", "4"]) == 1
        said = capsys.readouterr().out
        assert [line.split(" (")[0] for line in said.splitlines() if line.startswith("run ")] == [
            "run 212", "run 211", "run 209", "run 208",
        ]  # fmt: skip

    def test_a_commit_with_one_clean_run_is_enough_with_any(self) -> None:
        assert ci_flaky.main(["--commit", "d9cff08", "--any"]) == 0  # 209 clean, 208 failed
        assert ci_flaky.main(["--commit", "d9cff08"]) == 1
        assert ci_flaky.main(["--commit", "7ca06ad", "--any"]) == 1  # only the flaky 211

    def test_a_run_whose_suite_did_not_run_is_not_clean(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        assert ci_flaky.main(["--run", "207", "--json"]) == 1
        (said,) = json.loads(capsys.readouterr().out)
        assert said["ran"] is False
        assert said["clean"] is False

    def test_no_run_found_is_not_clean(self) -> None:
        assert ci_flaky.main(["--commit", "ffffff"]) == 1


def test_without_the_forge_it_says_what_it_needs(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.delenv("GITEA_TOKEN", raising=False)
    assert ci_flaky.main(["--last", "1"]) == 2
    assert "GITEA_TOKEN" in capsys.readouterr().err
