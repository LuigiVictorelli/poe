import atexit
from contextlib import ExitStack
from functools import cache
import os
import subprocess

from compare import Engine, run_cli
from workers import CompareWorker, compare_argv


_resources = ExitStack()
_engine = None


def shared_engine():
    global _engine
    if _engine is None:
        _engine = Engine()
        _engine.__enter__()
    return _engine


def fresh_engine():
    global _engine
    if _engine is not None:
        _engine.close()
        _engine = None
    return shared_engine()


def shared_cli_run(command, *, input=None, timeout=60, env=None) -> subprocess.CompletedProcess:
    if env is not None and env != {**os.environ, "PYTHONUTF8": "1"}:
        return shared_worker().run(command, input=input, timeout=timeout, env=env)
    code, out, err = run_cli(compare_argv(command), input, engine=shared_engine())
    return subprocess.CompletedProcess(command, code, out, err)


@cache
def shared_worker():
    return _resources.enter_context(CompareWorker())


@atexit.register
def close_all():
    global _engine
    if _engine is not None:
        _engine.close()
        _engine = None
    shared_worker.cache_clear()
    _resources.close()
