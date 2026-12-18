from contextlib import contextmanager
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import shutil
import sys
import tempfile
import time
from unittest.mock import patch

import comtypes.client
import win32api
import win32event
import win32gui as gui
import win32process
from win32com.client import Dispatch
from win32com.shell import shell, shellcon

from hotkey import CopyHook, window_pid
from install import install

uia = comtypes.client.GetModule("UIAutomationCore.dll")
automation = comtypes.client.CreateObject(uia.CUIAutomation, interface=uia.IUIAutomation)


def wait(description, probe):
    deadline = time.monotonic() + 8
    while time.monotonic() < deadline:
        result = probe()
        if result:
            return result
        time.sleep(.1)
    raise RuntimeError(f"Timed out waiting for {description}")


def listener(name):
    try:
        handle = win32event.OpenMutex(0x100000, False, name)
    except win32api.error as error:
        if error.winerror == 2:
            return False
        raise
    handle.Close()
    return True


def registered(tray):
    class Identifier(c.Structure):
        _fields_ = [("size", w.DWORD), ("hwnd", w.HWND), ("id", w.UINT), ("guid", c.c_byte * 16)]

    icon = Identifier(c.sizeof(Identifier), tray, 1)
    return c.windll.shell32.Shell_NotifyIconGetRect(c.byref(icon), c.byref(w.RECT())) >= 0


def remove_shortcut(link):
    try:
        link.unlink()
    except PermissionError as error:
        if error.winerror != 32:
            raise
        return False
    return True


@contextmanager
def launch(link, expected=0):
    result = shell.ShellExecuteEx(fMask=shellcon.SEE_MASK_NOCLOSEPROCESS, lpFile=str(link), nShow=1)
    process = result["hProcess"]
    try:
        pid = win32process.GetProcessId(process)
        print("Opened", link, "PID", pid)
        yield pid
        if win32event.WaitForSingleObject(process, 8000):
            raise RuntimeError(f"PID {pid} did not exit")
        code = win32process.GetExitCodeProcess(process)
        print("PID", pid, "exit", code)
        if code != expected:
            raise RuntimeError(f"Unexpected exit code {code}")
    finally:
        if win32event.WaitForSingleObject(process, 0):
            print("Cleanup forced termination of", pid)
            win32api.TerminateProcess(process, 1)
            win32event.WaitForSingleObject(process, 5000)
        process.Close()


def window(pid, kind, title=None):
    matches = []

    def collect(hwnd, _):
        if window_pid(hwnd) == pid and gui.GetClassName(hwnd).startswith(kind):
            if title is None or gui.GetWindowText(hwnd) == title:
                matches.append(hwnd)

    gui.EnumWindows(collect, None)
    return matches[0] if matches else None


def find(parent, prop, value):
    element = automation.ElementFromHandle(parent)
    return element.FindFirst(uia.TreeScope_Descendants, automation.CreatePropertyCondition(prop, value))


def invoke(item):
    item.GetCurrentPattern(uia.UIA_InvokePatternId).QueryInterface(uia.IUIAutomationInvokePattern).Invoke()


def tray_quit(pid, tip, monitor):
    bar = gui.FindWindow("Shell_TrayWnd", None)

    def overflow():
        return (gui.FindWindow("TopLevelWindowForOverflowXamlIsland", None)
                or gui.FindWindow("NotifyIconOverflowWindow", None))

    def icon():
        for hwnd in (bar, overflow()):
            if hwnd:
                item = find(hwnd, uia.UIA_NamePropertyId, tip)
                if item and not item.CurrentIsOffscreen:
                    return item

    button = find(bar, uia.UIA_ClassNamePropertyId, "SystemTray.NormalButton")

    opened = False
    try:
        if not icon() and button and button.CurrentName.lower() == "show hidden icons":
            invoke(button)
            opened = True
        item = wait(f"Explorer icon {tip}", icon)
        print("Explorer icon", item.CurrentName, item.CurrentClassName)
        item.QueryInterface(uia.IUIAutomationElement3).ShowContextMenu()
        menu = wait("Gear Check context menu", lambda: window(pid, "#32768"))
        quit_item = wait("Quit", lambda: find(menu, uia.UIA_NamePropertyId, "Quit"))
        monitor.check("Tray Quit menu", menu)
        print("Menu PID", pid, quit_item.CurrentName)
        invoke(quit_item)
        wait("Quit menu to close", lambda: not gui.IsWindowVisible(menu))
    finally:
        if opened:
            for _ in range(2):
                if not gui.IsWindowVisible(overflow()):
                    break
                if button.CurrentName.lower().endswith("hide"):
                    invoke(button)
                time.sleep(.5)
            wait("Explorer overflow to close", lambda: not gui.IsWindowVisible(overflow()))
            print("Closed hidden icons")


def check_desktop(build, monitor):
    desktop = shell.SHGetFolderPath(0, shellcon.CSIDL_DESKTOPDIRECTORY, None, 0)
    with tempfile.TemporaryDirectory(prefix="GearCheck-", dir=desktop) as folder:
        temp = Path(folder)
        save = temp / (temp.name + ".xml")
        shutil.copyfile(build, save)
        link = install(save, temp)
        shortcut = Dispatch("WScript.Shell").CreateShortcut(str(link))
        print("Shortcut", shortcut.TargetPath, shortcut.Arguments, shortcut.WorkingDirectory)
        if (Path(shortcut.TargetPath) != Path(sys.executable).with_name("pythonw.exe")
                or shortcut.Arguments != f'"{Path.cwd() / "overlay.py"}" "{save}"'
                or Path(shortcut.WorkingDirectory) != Path.cwd()):
            raise RuntimeError("Unexpected shortcut target, build or working directory")
        del shortcut
        name = CopyHook.instance_name + "-" + temp.name
        if listener(CopyHook.instance_name):
            print("Existing listener preserved. Test mutex", name)
        x = (monitor.left + monitor.right) // 2
        y = (monitor.top + monitor.bottom) // 2
        (temp / "sitecustomize.py").write_text(
            "import hotkey\n"
            "import webview\n"
            "from verify_screen import position_shortcut_popups, Monitor\n"
            f"monitor = {monitor!r}\n"
            "create = webview.create_window\n"
            "def create_on_monitor(*args, **options):\n"
            "    options.update(x=monitor.left, y=monitor.top)\n"
            "    window = create(*args, **options)\n"
            "    window.events.before_show += lambda: monitor.place('Shortcut', window.native.Handle.ToInt64())\n"
            "    return window\n"
            "webview.create_window = create_on_monitor\n"
            f"hotkey.CopyHook.instance_name = {name!r}\n"
            "hotkey.is_game = lambda handle: False\n"
            f"position_shortcut_popups({x}, {y})\n", encoding="utf-8")
        path = os.pathsep.join([folder, str(Path.cwd())])
        with patch.dict(os.environ, PYTHONPATH=path), launch(link) as pid:
            tray = wait("tray owner", lambda: window(pid, "Static", "Gear Check"))
            panel = wait("hidden panel", lambda: window(pid, "WindowsForms10.Window", "PoE2  |  Gear check"))
            print("Panel", panel, "tray owner", tray, "mutex", name)
            if gui.IsWindowVisible(panel) or not listener(name):
                raise RuntimeError("Expected a hidden panel and active listener")
            monitor.place("Shortcut panel", panel)
            with launch(link, 2) as second:
                dialog = wait("second launch error", lambda: window(second, "#32770", "Gear Check"))
                wait("visible second launch error", lambda: gui.IsWindowVisible(dialog))
                monitor.check("Duplicate launch dialog", dialog)
                message = wait("already running message", lambda: find(
                    dialog, uia.UIA_NamePropertyId, "Gear Check is already running"))
                print("Second launch", message.CurrentName)
                invoke(find(dialog, uia.UIA_ControlTypePropertyId, uia.UIA_ButtonControlTypeId))
            if not gui.IsWindow(panel) or not listener(name):
                raise RuntimeError("Relaunch stopped the first instance")
            monitor.check("Panel after relaunch", panel)
            wait("tray icon registration", lambda: registered(tray))
            tray_quit(pid, f"Gear Check | {save.stem}", monitor)
        wait("tray icon removal", lambda: not registered(tray))
        if gui.IsWindow(panel) or gui.IsWindow(tray) or listener(name):
            raise RuntimeError("Panel, tray owner or listener survived Quit")
        wait("Windows to release the temporary shortcut", lambda: remove_shortcut(link))
    print("Quit removed panel, tray icon, owner and listener. Temporary shortcut removed.")
