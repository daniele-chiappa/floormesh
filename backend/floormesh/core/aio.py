"""Small asyncio helpers."""

import asyncio
from collections.abc import Awaitable


async def finish[T](work: Awaitable[T]) -> T:
    """Await `work`; if the caller is cancelled meanwhile, let `work` finish first.

    Background loops wrap their database work in it: cancelling a query halfway
    (at shutdown) can leave its connection checked out, and never closed.
    """
    task = asyncio.ensure_future(work)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        if not task.done():
            await asyncio.wait([task])
        raise


def cancelling() -> bool:
    """Whether the current task is being cancelled.

    Some libraries turn a cancellation into an error of their own (pymodbus: "Request
    cancelled outside library"): a loop that handles their errors and goes on would
    never stop. Where it catches them, it asks this first.
    """
    task = asyncio.current_task()
    return task is not None and task.cancelling() > 0
