import asyncio

import pytest

from floormesh.core.aio import finish


async def test_cancelling_waits_for_the_work_to_finish() -> None:
    finished = asyncio.Event()

    async def work() -> str:
        await asyncio.sleep(0.05)
        finished.set()
        return "done"

    async def loop() -> None:
        await finish(work())

    task = asyncio.create_task(loop())
    await asyncio.sleep(0.01)
    task.cancel()
    with pytest.raises(asyncio.CancelledError):
        await task

    assert finished.is_set()  # the work was not cut halfway


async def test_results_and_errors_pass_through() -> None:
    async def fails() -> None:
        raise ValueError("boom")

    assert await finish(asyncio.sleep(0, result=3)) == 3
    with pytest.raises(ValueError, match="boom"):
        await finish(fails())
