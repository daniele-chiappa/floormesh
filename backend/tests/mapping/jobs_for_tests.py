"""Jobs for `test_jobs.py`, in a module of their own: a job's process imports it to run
one, and so little else."""

import os
import time

from floormesh.mapping.builder import SiteBuildError
from floormesh.mapping.phases import phase


def where() -> int:
    with phase("where"):
        return os.getpid()


def slow(seconds: float) -> None:
    time.sleep(seconds)


def greedy(megabytes: int) -> int:
    return len(bytearray(megabytes * 2**20))


def refused() -> None:
    raise SiteBuildError("missing source file 'plan.dxf'")


class _UnsendableError(Exception):
    def __init__(self, a: int, b: int) -> None:  # pickle cannot make it again from its args
        super().__init__(f"{a} and {b}")


def odd() -> None:
    raise _UnsendableError(1, 2)


def gone() -> None:
    os._exit(3)
