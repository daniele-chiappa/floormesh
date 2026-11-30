"""Heavy map jobs in processes of their own (iteration 17, ADR-0061): bounded in time and
memory, their errors and phases told to the backend, one process always ready."""

import asyncio
import os
import time
from collections.abc import AsyncIterator
from pathlib import Path

import pytest

from floormesh.mapping.builder import SiteBuildError
from floormesh.mapping.jobs import BuiltSite, JobError, JobLimits, Jobs, build_site
from floormesh.mapping.phases import timing
from floormesh.mapping.sitedir import load_site_directory
from tests.mapping import jobs_for_tests as jobs

DEMO = Path(__file__).resolve().parents[3] / "examples" / "sites" / "demo-plant"


@pytest.fixture
async def runner() -> AsyncIterator[Jobs]:
    runner = Jobs(JobLimits(seconds=30, memory_mb=2048, workers=1))
    yield runner
    await runner.close()


async def test_a_job_runs_in_a_process_of_its_own_and_tells_its_phases(runner: Jobs) -> None:
    runner.prepare()
    with timing() as phases:
        first = await runner.run(jobs.where)
        second = await runner.run(jobs.where)

    assert os.getpid() not in (first, second)
    assert first != second  # each process is used once
    assert "where" in phases.seconds


async def test_a_job_past_its_time_is_stopped() -> None:
    runner = Jobs(JobLimits(seconds=0.5, memory_mb=0, workers=1))
    started = time.perf_counter()
    with pytest.raises(JobError, match=r"longer than 0\.5 s"):
        await runner.run(jobs.slow, 30)
    await runner.close()

    assert time.perf_counter() - started < 10
    assert await runner.run(jobs.where) > 0  # the next one runs


async def test_a_job_past_its_memory_fails(runner: Jobs) -> None:
    runner = Jobs(JobLimits(seconds=30, memory_mb=600, workers=1))
    with pytest.raises(JobError, match="more than 600 MB"):
        await runner.run(jobs.greedy, 2000)

    assert await runner.run(jobs.greedy, 50) == 50 * 2**20
    await runner.close()


async def test_errors_cross_as_they_are_or_told(runner: Jobs) -> None:
    with pytest.raises(SiteBuildError, match="missing source file"):
        await runner.run(jobs.refused)
    with pytest.raises(JobError, match="_UnsendableError: 1 and 2"):
        await runner.run(jobs.odd)
    with pytest.raises(JobError, match="process ended \\(exit code 3\\)"):
        await runner.run(jobs.gone)


async def test_jobs_wait_their_turn(runner: Jobs) -> None:
    first = asyncio.ensure_future(runner.run(jobs.slow, 1.0))
    await asyncio.sleep(0.1)
    second = asyncio.ensure_future(runner.run(jobs.where))
    await asyncio.sleep(0.1)

    assert (runner.running, runner.waiting) == (1, 1)
    await asyncio.gather(first, second)
    assert (runner.running, runner.waiting) == (0, 0)


async def test_without_workers_jobs_run_here() -> None:
    runner = Jobs(JobLimits(workers=0))

    assert await runner.run(jobs.where) == os.getpid()


async def test_a_site_built_in_a_process(runner: Jobs) -> None:
    manifest, files = load_site_directory(DEMO)

    built = await runner.run(build_site, None, None, manifest, files)

    assert isinstance(built, BuiltSite)
    floor = built.floors["A1"]
    assert floor.scene_json is not None
    assert floor.scene_json.startswith(b'{"schema_version":1')
    assert floor.glb is not None
    assert floor.kinds
    assert floor.zones
    assert built.source_hash
