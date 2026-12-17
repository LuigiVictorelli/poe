"""A notification icon owned by a hidden window on Tk's UI thread."""

from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w

from hotkey import user


class Icon(c.Structure):
    _fields_ = [("size", w.DWORD), ("window", w.HWND), ("id", w.UINT),
                ("flags", w.UINT), ("message", w.UINT), ("icon", w.HICON),
                ("tip", w.WCHAR * 64)]


notify = c.WinDLL("shell32").Shell_NotifyIconW
notify.argtypes = [w.DWORD, c.POINTER(Icon)]
controls = c.WinDLL("comctl32", use_last_error=True)
Subclass = c.WINFUNCTYPE(w.LPARAM, w.HWND, w.UINT, w.WPARAM, w.LPARAM, w.WPARAM, w.WPARAM)
controls.SetWindowSubclass.argtypes = [w.HWND, Subclass, w.WPARAM, w.WPARAM]
controls.DefSubclassProc.argtypes = [w.HWND, w.UINT, w.WPARAM, w.LPARAM]
controls.DefSubclassProc.restype = w.LPARAM
user.CreateWindowExW.restype = w.HWND
user.LoadImageW.argtypes = [w.HINSTANCE, w.LPCWSTR, w.UINT, c.c_int, c.c_int, w.UINT]
user.LoadImageW.restype = w.HICON
user.DestroyIcon.argtypes = [w.HICON]
user.CreatePopupMenu.restype = w.HMENU
WM_TRAY, WM_RBUTTONUP = 0x8001, 0x205
NIM_ADD, NIM_DELETE = 0, 2
NIF_MESSAGE, NIF_ICON, NIF_TIP = 1, 2, 4
TPM_RIGHTBUTTON, TPM_RETURNCMD = 2, 0x100
IMAGE_ICON, LR_LOADFROMFILE = 1, 0x10
SM_CXSMICON, SM_CYSMICON = 49, 50
TASKBAR_CREATED = user.RegisterWindowMessageW("TaskbarCreated")


def quit_selected(window):
    point = w.POINT()
    menu = w.HMENU(user.CreatePopupMenu())
    try:
        if menu and user.AppendMenuW(menu, 0, 1, "Quit") and user.GetCursorPos(c.byref(point)):
            user.SetForegroundWindow(window)
            choice = user.TrackPopupMenu(menu, TPM_RETURNCMD | TPM_RIGHTBUTTON, point.x, point.y, 0, window, None)
            user.PostMessageW(window, 0, 0, 0)
            return choice == 1
    finally:
        if menu:
            user.DestroyMenu(menu)


@contextmanager
def tray(path, build, quit_app):
    @Subclass
    def callback(hwnd, message, key, data, subclass, ref):
        if message == WM_TRAY and data == WM_RBUTTONUP:
            if quit_selected(window):
                quit_app()
            return 0
        if TASKBAR_CREATED and message == TASKBAR_CREATED:
            notify(NIM_ADD, c.byref(icon))
        return controls.DefSubclassProc(hwnd, message, key, data)

    window = w.HWND(user.CreateWindowExW(0, "STATIC", "Gear Check", 0, 0, 0, 0, 0,
                                         None, None, None, None))
    if not window:
        raise c.WinError(c.get_last_error())
    image = user.LoadImageW(None, str(path), IMAGE_ICON, user.GetSystemMetrics(SM_CXSMICON),
                            user.GetSystemMetrics(SM_CYSMICON), LR_LOADFROMFILE)
    try:
        if not image:
            raise OSError(f"Cannot load {path}")
        icon = Icon(c.sizeof(Icon), window, 1, NIF_MESSAGE | NIF_ICON | NIF_TIP,
                    WM_TRAY, image, f"Gear Check | {build}"[:63])
        if not controls.SetWindowSubclass(window, callback, 1, 0) or not notify(NIM_ADD, c.byref(icon)):
            raise OSError("Could not create the Gear Check tray icon")
        try:
            yield
        finally:
            notify(NIM_DELETE, c.byref(icon))
    finally:
        user.DestroyWindow(window)
        if image:
            user.DestroyIcon(image)
