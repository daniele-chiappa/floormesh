"""A map job's process, from its start (ADR-0061): it sets its bounds before anything heavy
is imported, then waits for one job (`floormesh.mapping.jobs`), answers it and ends.

Kept free of imports at the top: numpy's maths library starts a thread for each core as it
loads, each reserving memory the process's limit would count.
"""

import logging
import os
import pickle
import resource
from multiprocessing.connection import Connection
from typing import Any

ONE_THREAD = ("OPENBLAS_NUM_THREADS", "OMP_NUM_THREADS", "MKL_NUM_THREADS")


def serve(connection: Connection, memory_mb: int) -> None:
    """One job, answered, then the process ends."""
    for name in ONE_THREAD:
        os.environ[name] = "1"
    if memory_mb > 0:
        limit = memory_mb * 2**20
        resource.setrlimit(resource.RLIMIT_AS, (limit, limit))
    # ezdxf warns of what it leaves out as it copies a block's entities: nothing a map
    # needs. What matters to people is in the build's report.
    logging.getLogger("ezdxf").setLevel(logging.ERROR)
    from floormesh.mapping import jobs
    from floormesh.mapping.phases import timing

    jobs.prepared()
    connection.send("ready")
    try:
        job, args = connection.recv()
    except EOFError:  # the backend stopped, or closed this process unused
        return
    with timing() as phases:
        try:
            answer: tuple[str, Any] = ("done", job(*args))
        except MemoryError:
            answer = ("failed", jobs.JobError(f"the job needed more than {memory_mb} MB"))
        except Exception as error:
            answer = ("failed", _sendable(error, jobs.JobError))
    connection.send((*answer, phases.seconds))


def _sendable(error: Exception, fallback: type[Exception]) -> Exception:
    """`error` if it crosses to the backend as it is, else one that tells it."""
    try:
        pickle.loads(pickle.dumps(error))  # noqa: S301 - our own, just made
    except Exception:
        return fallback(f"{type(error).__name__}: {error}")
    return error
