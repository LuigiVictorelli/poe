"""Share real PoB2 resources across unittest modules in this process."""

import atexit
from contextlib import ExitStack
from functools import cache

from compare import Engine
from workers import CompareWorker


_resources = ExitStack()


@cache
def shared_engine():
    return _resources.enter_context(Engine())


@cache
def shared_worker():
    return _resources.enter_context(CompareWorker())


@atexit.register
def close_all():
    shared_engine.cache_clear()
    shared_worker.cache_clear()
    _resources.close()
