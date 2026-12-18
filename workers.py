"""Own the overlay's subprocesses across both worker threads."""

import base64
from concurrent.futures import ThreadPoolExecutor
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
import subprocess
import sys
from threading import Lock
from time import monotonic

from hotkey import kernel


kernel.CreateJobObjectW.restype = w.HANDLE
kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]


def compare_argv(command):
    for index, arg in enumerate(command):
        if Path(arg).name == "compare.py":
            return [str(value) for value in command[index + 1:]]
    raise ValueError("Expected a compare.py command.")


def _exchange(child, request):
    child.stdin.write(request)
    child.stdin.flush()
    line = child.stdout.readline()
    if not line:
        raise OSError("Comparison worker exited without a response.")
    response = json.loads(line)
    return response["returncode"], base64.b64decode(response["stdout"]), base64.b64decode(response["stderr"])


class CompareWorker:
    def __init__(self, job=None):
        self.job = job
        self.process = None
        self.closed = False
        self.lock = Lock()
        self.request = Lock()
        self.io = ThreadPoolExecutor(max_workers=1)

    def __enter__(self):
        return self

    def __exit__(self, *exc):
        self.close()

    def _start(self, *, preload=None, **options):
        if self.closed:
            raise OSError("Gear Check closed")
        inherited = {**os.environ, "PYTHONUTF8": "1"}
        env = options.pop("env", None)
        env = inherited if env is None else {**env, "PYTHONUTF8": "1"}
        options["cwd"] = os.path.abspath(options.get("cwd") or ".")
        # pywebview appends WebView2 DLL directories to PATH after worker startup.
        settings = options, None if env == inherited else env
        if self.process is not None:
            if self.process.poll() is None and self.settings == settings:
                return self.process
            self._stop()
        command = [sys.executable, "-B", Path(__file__).with_name("compare.py"), "--worker"]
        if preload is not None:
            command.extend(["--preload", preload])
        child = subprocess.Popen(command, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.DEVNULL, creationflags=subprocess.CREATE_NO_WINDOW, env=env, **options)
        if self.job and not kernel.AssignProcessToJobObject(self.job, child._handle):
            error = c.WinError(c.get_last_error())
            with child:
                child.kill()
            raise error
        self.process, self.settings = child, settings
        return child

    def warm(self, preload=None):
        with self.lock:
            if self.process is None or self.process.poll() is not None:
                self._start(preload=preload)

    def _stop(self, *, graceful=False):
        child, self.process = self.process, None
        if child is None:
            return
        with child:
            if graceful:
                child.stdin.close()
                try:
                    child.wait(timeout=5)
                    return
                except subprocess.TimeoutExpired:
                    pass
            child.kill()

    def close(self):
        with self.lock:
            self.closed = True
            self._stop(graceful=not self.request.locked())
        self.io.shutdown(wait=False)

    def run(self, command, *, timeout, input=None, **options) -> subprocess.CompletedProcess:
        deadline = monotonic() + timeout
        argv = compare_argv(command)
        stdin = base64.b64encode(input).decode() if input is not None else None
        request = json.dumps(dict(argv=argv, stdin=stdin)).encode() + b"\n"
        if not self.request.acquire(timeout=max(0, deadline - monotonic())):
            raise subprocess.TimeoutExpired(command, timeout)
        try:
            with self.lock:
                child = self._start(**options)
                # Both a full stdin pipe and an empty stdout pipe can block on Windows.
                reply = self.io.submit(_exchange, child, request)
            try:
                code, out, err = reply.result(timeout=deadline - monotonic())
            except BaseException as exc:
                with self.lock:
                    self._stop()
                if isinstance(exc, TimeoutError):
                    raise subprocess.TimeoutExpired(command, timeout) from exc
                raise
            return subprocess.CompletedProcess(command, code, out, err)
        finally:
            self.request.release()


class Workers:
    def __init__(self):
        self.lock = Lock()
        self.job = kernel.CreateJobObjectW(None, None)
        if not self.job:
            raise c.WinError(c.get_last_error())
        self._compare = CompareWorker(self.job)

    def warm_compare(self, preload=None):
        self._compare.warm(preload)

    def compare(self, command, *, timeout, input=None, **options):
        return self._compare.run(command, timeout=timeout, input=input, **options)

    def close(self):
        with self.lock:
            if self.job:
                kernel.TerminateJobObject(self.job, 1)
                self._compare.close()
                kernel.CloseHandle(self.job)
                self.job = None

    def run(self, command, *, timeout, input=None, **options):
        with self.lock:
            if not self.job:
                raise OSError("Gear Check closed")
            child = subprocess.Popen(command, stdin=subprocess.PIPE if input is not None else subprocess.DEVNULL,
                                     stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                     creationflags=subprocess.CREATE_NO_WINDOW, **options)
            if not kernel.AssignProcessToJobObject(self.job, child._handle):
                error = c.WinError(c.get_last_error())
                child.kill()
                child.wait()
                raise error
        with child:
            try:
                out, err = child.communicate(input, timeout=timeout)
            except BaseException:
                child.kill()
                raise
            return subprocess.CompletedProcess(command, child.returncode, out, err)
