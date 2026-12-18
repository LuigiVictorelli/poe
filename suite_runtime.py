"""Share real PoB2 resources across unittest modules in this process."""

import atexit
from contextlib import ExitStack, chdir, nullcontext
from functools import cache
import subprocess

from compare import Engine, run_cli
from workers import CompareWorker, compare_argv


_resources = ExitStack()


@cache
def shared_engine():
    return _resources.enter_context(Engine())


def shared_cli_run(command, *, timeout=60, input=None, **options) -> subprocess.CompletedProcess:
    argv = compare_argv(command)
    cwd = options.get("cwd")
    with chdir(cwd) if cwd is not None else nullcontext():
        code, out, err = run_cli(argv, input, engine=shared_engine())
    return subprocess.CompletedProcess(command, code, out, err)


@cache
def shared_worker():
    return _resources.enter_context(CompareWorker())


@atexit.register
def close_all():
    shared_engine.cache_clear()
    shared_worker.cache_clear()
    _resources.close()
