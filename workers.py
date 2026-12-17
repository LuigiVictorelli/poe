"""Own the overlay's subprocesses across both worker threads."""

import ctypes as c
from ctypes import wintypes as w
import subprocess
from threading import Lock

from hotkey import kernel


kernel.CreateJobObjectW.restype = w.HANDLE
kernel.AssignProcessToJobObject.argtypes = [w.HANDLE, w.HANDLE]
kernel.TerminateJobObject.argtypes = [w.HANDLE, w.UINT]


class Workers:
    def __init__(self):
        self.lock = Lock()
        self.job = kernel.CreateJobObjectW(None, None)
        if not self.job:
            raise c.WinError(c.get_last_error())

    def close(self):
        with self.lock:
            if self.job:
                kernel.TerminateJobObject(self.job, 1)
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
