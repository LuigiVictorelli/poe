from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
from math import ceil
import os
from typing import NamedTuple


user = c.WinDLL("user32", use_last_error=True)
user.SetThreadDpiAwarenessContext.argtypes = [w.HANDLE]
user.SetThreadDpiAwarenessContext.restype = w.HANDLE
user.GetWindowRect.argtypes = [w.HWND, c.POINTER(w.RECT)]
user.SetWindowPos.argtypes = [w.HWND, w.HWND, c.c_int, c.c_int, c.c_int, c.c_int, w.UINT]
PER_MONITOR_AWARE_V2 = -4
MONITORINFOF_PRIMARY = 1
SWP_NOZORDER, SWP_NOACTIVATE = 0x04, 0x10


class MonitorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


def window_rect(hwnd):
    rect = w.RECT()
    if not user.GetWindowRect(hwnd, c.byref(rect)):
        raise c.WinError(c.get_last_error())
    return rect.left, rect.top, rect.right, rect.bottom


class Monitor(NamedTuple):
    left: int
    top: int
    right: int
    bottom: int

    def client(self, x, y, width, height):
        """Fit monitor-local XYWH and return desktop XYWH."""
        width = min(width, self.right - self.left)
        height = min(height, self.bottom - self.top)
        return (min(self.left + max(0, x), self.right - width),
                min(self.top + max(0, y), self.bottom - height), width, height)

    def check(self, label, hwnd, expected=None):
        actual = window_rect(hwnd)
        print(label, "HWND", hwnd, "GetWindowRect", actual, "monitor", tuple(self))
        left, top, right, bottom = actual
        if not (self.left <= left < right <= self.right and self.top <= top < bottom <= self.bottom):
            raise RuntimeError(f"{label} {actual} outside {self}")
        if expected is not None and actual != expected:
            raise RuntimeError(f"{label} expected {expected}, got {actual}")

    def place(self, label, hwnd):
        left, top, right, bottom = window_rect(hwnd)
        bounds = self.client(0, 0, right - left, bottom - top)
        if not user.SetWindowPos(hwnd, None, *bounds, SWP_NOACTIVATE | SWP_NOZORDER):
            raise c.WinError(c.get_last_error())
        self.check(label, hwnd)


def choose_monitor(displays, *, ci=False):
    for monitor, primary in displays:
        if not primary or (ci and len(displays) == 1):
            return monitor
    raise RuntimeError(f"Desktop checks need a non-primary monitor outside single-display CI: {displays}")


@contextmanager
def physical_pixels():
    previous = user.SetThreadDpiAwarenessContext(PER_MONITOR_AWARE_V2)
    if not previous:
        raise c.WinError(c.get_last_error())
    try:
        yield
    finally:
        user.SetThreadDpiAwarenessContext(previous)


@contextmanager
def verification_monitor():
    displays = []

    @c.WINFUNCTYPE(w.BOOL, w.HMONITOR, w.HDC, c.POINTER(w.RECT), w.LPARAM)
    def collect(handle, dc, rect, data):
        info = MonitorInfo(c.sizeof(MonitorInfo))
        if not user.GetMonitorInfoW(w.HMONITOR(handle), c.byref(info)):
            return False
        area = info.work
        displays.append((Monitor(area.left, area.top, area.right, area.bottom),
                         bool(info.flags & MONITORINFOF_PRIMARY)))
        return True

    with physical_pixels():
        if not user.EnumDisplayMonitors(None, None, collect, 0):
            raise c.WinError(c.get_last_error())
        monitor = choose_monitor(displays, ci=os.environ.get("CI", "").lower() in ("true", "1"))
        print("Verification monitor", tuple(monitor), "work area",
              "sole display on CI" if len(displays) == 1 else "non-primary")
        yield monitor


def position_shortcut_popups(x, y):
    """Set the dialog owner and menu origin only in the temporary shortcut processes."""
    import win32gui as gui
    from hotkey import user as app

    message_box = app.MessageBoxW
    popup_menu = app.TrackPopupMenu

    def show_dialog(owner, text, title, flags):
        with physical_pixels():
            anchor = gui.CreateWindow("STATIC", "", 0, x, y, 1, 1, 0, 0, 0, None)
            try:
                return message_box(w.HWND(anchor), text, title, flags)
            finally:
                gui.DestroyWindow(anchor)

    def show_menu(menu, flags, cursor_x, cursor_y, reserved, owner, rect):
        with physical_pixels():
            return popup_menu(menu, flags, x, y, reserved, owner, rect)

    app.MessageBoxW = show_dialog
    app.TrackPopupMenu = show_menu


def panel_bounds(client):
    """Expected Reliquary frame sizes in pixels, independent of the live panel."""
    x, y, width, height = client
    padding = 2 * min(16, width // 32, height // 32)
    for pw, ph in ((536, 726), (447, 605), (402, 545), (358, 484), (322, 436), (268, 363)):
        if pw + padding <= width and ph + padding <= height:
            break
    else:
        divisor = max(536 // width, 726 // height) + 1
        pw, ph = ceil(536 / divisor), ceil(726 / divisor)
    left = x + min(26, (width - pw) // 2)
    top = y + min(76, (height - ph) // 2)
    return left, top, left + pw, top + ph


def drag(app, dx, dy, *, x=268, y=64, held=None):
    app.root.update()
    x, y = app.px(x), app.px(y)
    canvas = app.canvas
    end_x = canvas.winfo_rootx() + x + dx
    end_y = canvas.winfo_rooty() + y + dy
    canvas.event_generate("<Motion>", x=x, y=y)
    canvas.event_generate("<Button-1>", x=x, y=y)
    canvas.event_generate("<B1-Motion>", x=x + dx, y=y + dy)
    if held:
        held()
    else:
        app.root.update()
    canvas.event_generate("<ButtonRelease-1>", x=end_x - canvas.winfo_rootx(), y=end_y - canvas.winfo_rooty())


def click_close(app):
    app.root.update()
    for event in ("<Motion>", "<Button-1>", "<ButtonRelease-1>"):
        app.canvas.event_generate(event, x=app.px(484), y=app.px(90))
