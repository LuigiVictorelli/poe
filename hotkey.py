"""Observe physical Ctrl+C without consuming the game's shortcut."""

import ctypes as c
from ctypes import wintypes as w
from time import monotonic


class KeyEvent(c.Structure):
    _fields_ = [("vk", w.DWORD), ("scan", w.DWORD), ("flags", w.DWORD),
                ("time", w.DWORD), ("extra", w.WPARAM)]


HookProc = c.WINFUNCTYPE(w.LPARAM, c.c_int, w.WPARAM, w.LPARAM)
user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
user.SetWindowsHookExW.argtypes = [c.c_int, HookProc, w.HINSTANCE, w.DWORD]
user.SetWindowsHookExW.restype = w.HHOOK
user.UnhookWindowsHookEx.argtypes = [w.HHOOK]
user.CallNextHookEx.argtypes = [w.HHOOK, c.c_int, w.WPARAM, w.LPARAM]
user.CallNextHookEx.restype = w.LPARAM
user.GetForegroundWindow.restype = w.HWND
user.GetClipboardOwner.restype = w.HWND
user.GetClipboardData.restype = w.HANDLE
user.GetClipboardSequenceNumber.restype = w.DWORD
kernel.GetModuleHandleW.restype = w.HMODULE
kernel.GlobalLock.argtypes = [w.HGLOBAL]
kernel.GlobalLock.restype = c.c_void_p
kernel.GlobalSize.argtypes = [w.HGLOBAL]
kernel.GlobalSize.restype = c.c_size_t
kernel.GlobalUnlock.argtypes = [w.HGLOBAL]


def window_pid(hwnd):
    pid = w.DWORD()
    user.GetWindowThreadProcessId(w.HWND(hwnd), c.byref(pid))
    return pid.value


class Windows:
    sequence = user.GetClipboardSequenceNumber
    forward = user.CallNextHookEx

    def game(self):
        hwnd = w.HWND(user.GetForegroundWindow())
        name = c.create_unicode_buffer(128)
        if not hwnd or not user.GetClassNameW(hwnd, name, len(name)) or name.value != "POEWindowClass":
            return None
        if user.GetWindowTextW(hwnd, name, len(name)) and name.value == "Path of Exile 2":
            return window_pid(hwnd.value)

    def read(self, pid, sequence):
        if not user.OpenClipboard(None):
            raise OSError("Clipboard busy")
        try:
            if window_pid(user.GetClipboardOwner()) != pid or self.sequence() != sequence:
                raise OSError("Clipboard changed outside PoE2")
            handle = user.GetClipboardData(13)  # CF_UNICODETEXT
            if not handle or not 0 < kernel.GlobalSize(handle) <= 131072:
                raise OSError("Expected item text")
            data = kernel.GlobalLock(handle)
            if not data:
                raise OSError("Clipboard unavailable")
            try:
                return c.wstring_at(data, kernel.GlobalSize(handle) // 2).partition("\0")[0]
            finally:
                kernel.GlobalUnlock(handle)
        finally:
            user.CloseClipboard()


CTRL = {0xA2, 0xA3}
OTHER_MODIFIERS = {0xA0, 0xA1, 0xA4, 0xA5, 0x5B, 0x5C}
C = ord("C")


class CopyHook:
    def __init__(self, windows):
        self.windows = windows
        self.down = set()
        self.pending = None
        self.callback = HookProc(self._event)

    def __enter__(self):
        self.handle = user.SetWindowsHookExW(13, self.callback, kernel.GetModuleHandleW(None), 0)
        if not self.handle:
            raise c.WinError(c.get_last_error())
        return self

    def __exit__(self, *args):
        user.UnhookWindowsHookEx(self.handle)

    def _event(self, code, message, address):
        if code == 0:
            event = KeyEvent.from_address(address)
            if not event.flags & 0x12:  # LLKHF_INJECTED or LLKHF_LOWER_IL_INJECTED
                self._key(event.vk, message)
        return self.windows.forward(None, code, message, address)

    def _key(self, vk, message):
        if message in (0x101, 0x105):  # WM_KEYUP, WM_SYSKEYUP
            self.down.discard(vk)
        elif vk in CTRL or vk in OTHER_MODIFIERS:
            self.down.add(vk)
        elif vk == C and C not in self.down:
            self.down.add(C)
            if message == 0x100 and self.down & CTRL and not self.down & OTHER_MODIFIERS:
                pid = self.windows.game()
                if pid:
                    self.pending = monotonic() + 0.16, pid, self.windows.sequence()

    def take(self, now):
        """The UI timer checks only memory until a press is due. Never retry a read."""
        if not self.pending or now < self.pending[0]:
            return None
        _, pid, previous = self.pending
        self.pending = None
        if self.windows.game() != pid:
            raise OSError("PoE2 lost focus")
        sequence = self.windows.sequence()
        if not sequence or sequence == previous:
            raise OSError("No new copy")
        return self.windows.read(pid, sequence)
