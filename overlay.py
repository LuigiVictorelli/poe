"""Compare PoE2 items with a saved build or live character and ask Codex about the results."""

import argparse
import base64
from concurrent.futures import Future, ThreadPoolExecutor
from contextlib import ExitStack
import ctypes as c
from ctypes import wintypes as w
import json
import os
from pathlib import Path
from queue import SimpleQueue
import subprocess
import sys
from time import monotonic
import xml.etree.ElementTree as ET

import webview

from build_controls import BuildControls
from chat import ask_codex
from compare import RESISTS, ROWS, available, read_build
from hotkey import CopyHook, HookProc, Windows, kernel, user
from illustrations import Illustrations
from live import LiveGear, build_path, parse_source
from tray import tray
from tradeoff import explain
from workers import Workers


NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
ASSETS = Path(__file__).resolve().with_name("assets")
GWL_EXSTYLE = -20
WM_CLOSE = 0x0010
WS_EX_TOOLWINDOW = 0x80
WS_EX_NOACTIVATE = 0x08000000
WH_CBT = 5
HCBT_ACTIVATE = 5
SWP_NOACTIVATE = 0x10
SWP_SHOWWINDOW = 0x40
HWND_TOPMOST = w.HWND(-1)
MONITOR_DEFAULTTONEAREST = 2


class MonitorInfo(c.Structure):
    _fields_ = [("size", w.DWORD), ("monitor", w.RECT), ("work", w.RECT), ("flags", w.DWORD)]


user.MonitorFromRect.argtypes = [c.POINTER(w.RECT), w.DWORD]
user.MonitorFromRect.restype = w.HMONITOR
user.GetMonitorInfoW.argtypes = [w.HMONITOR, c.POINTER(MonitorInfo)]


def work_area(x, y, width, height):
    info = MonitorInfo(c.sizeof(MonitorInfo))
    game = w.RECT(x, y, x + width, y + height)
    monitor = user.MonitorFromRect(c.byref(game), MONITOR_DEFAULTTONEAREST)
    if monitor and user.GetMonitorInfoW(monitor, c.byref(info)):
        area = info.work
        if area.right > area.left and area.bottom > area.top:
            return area.left, area.top, area.right, area.bottom
    return x, y, x + width, y + height


def read_offset(path):
    try:
        dx, dy = path.read_text(encoding="ascii").split()
        return int(dx), int(dy)
    except (OSError, ValueError):
        return None


def write_offset(path, offset):
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        draft = path.with_name(path.name + ".tmp")
        draft.write_text(f"{offset[0]} {offset[1]}\n", encoding="ascii")
        draft.replace(path)
    except OSError:
        pass


class Panel:
    def __init__(self, native, hook, position_path=None):
        self.hook = hook
        self.enabled = False
        self.bounds = None
        self.grab = None
        self.position_path = position_path
        self.offset = read_offset(position_path) if position_path else None
        self.drag_offset = None
        self.native = native
        self.activating_input = False
        hook.panel = native.Handle.ToInt64()
        self.hwnd = w.HWND(hook.panel)

    def guard_activation(self, listeners):
        # WinForms Show can activate the form even after SetWindowPos(SWP_NOACTIVATE).
        @HookProc
        def guard(code, hwnd, data):
            if code == HCBT_ACTIVATE and hwnd == self.hwnd.value and not self.activating_input:
                return 1
            return user.CallNextHookEx(None, code, hwnd, data)

        handle = user.SetWindowsHookExW(WH_CBT, guard, None, kernel.GetCurrentThreadId())
        if not handle:
            raise c.WinError(c.get_last_error())
        self.activation_guard = guard
        listeners.callback(user.UnhookWindowsHookEx, handle)

    def focus_input(self):
        if self.bounds and self.hook.windows.client(self.hook.panel):
            self.activating_input = True
            try:
                user.SetForegroundWindow(self.hwnd)
                self.native.webview.Focus()
            finally:
                self.activating_input = False

    def sync(self, copied, drag_origin=None):
        if self.hook.toggle:
            self.hook.toggle = False
            self.enabled = not self.enabled
        if copied:
            self.enabled = True
        client = self.hook.windows.client(self.hook.panel) if self.enabled else None
        if not client:
            if self.bounds is not None:
                self.native.Hide()
                self.grab = self.drag_offset = None
                self.bounds = None
            return
        x, y, width, height = client
        left, top, right, bottom = work_area(*client)
        room_w, room_h = min(width, right - left), min(height, bottom - top)
        margin = min(16, width // 32, height // 32)
        for zoom, sample in ((1, 1), (5, 6), (3, 4), (2, 3), (3, 5), (1, 2)):
            if (536 * zoom <= min(width - 2 * margin, room_w) * sample
                    and 726 * zoom <= min(height - 2 * margin, room_h) * sample):
                break
        else:
            zoom, sample = 1, max(536 // room_w, 726 // room_h) + 1
        w = (536 * zoom + sample - 1) // sample
        h = (726 * zoom + sample - 1) // sample
        default = min(26, (width - w) // 2), min(76, (height - h) // 2)
        dx, dy = self.drag_offset or self.offset or default
        px, py = drag_origin or (x + dx, y + dy)
        bounds = (max(left, min(px, right - w)), max(top, min(py, bottom - h)), w, h)
        if bounds != self.bounds:
            if self.bounds is None:
                style = user.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
                if not user.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE | WS_EX_TOOLWINDOW):
                    raise OSError("Cannot set non-activating panel style")
            if user.SetWindowPos(self.hwnd, HWND_TOPMOST, *bounds, SWP_NOACTIVATE | SWP_SHOWWINDOW):
                if self.bounds is None:
                    self.native.Show()
                self.bounds = bounds
        if drag_origin is not None:
            self.drag_offset = self.bounds[0] - x, self.bounds[1] - y

    def drag(self, phase, x, y):
        if phase == "start" and self.bounds:
            self.grab = self.bounds[0] - x, self.bounds[1] - y
        elif self.grab and phase == "move":
            origin = x + self.grab[0], y + self.grab[1]
            if origin != self.bounds[:2]:
                self.sync(False, drag_origin=origin)
        elif phase == "end":
            self.grab = None
            if self.drag_offset is not None:
                self.offset, self.drag_offset = self.drag_offset, None
                if self.position_path:
                    write_offset(self.position_path, self.offset)


class Overlay:
    def __init__(self, build, hook, position_path=None, *, live=None, client_log=None):
        self.build = build
        self.hook = hook
        self.turns = []
        self.engine = ThreadPoolExecutor(max_workers=1)
        self.chat = ThreadPoolExecutor(max_workers=1)
        self.status = None
        self.position_path = position_path
        self.events = SimpleQueue()
        self.last_status = None
        self.failure = None
        self.listeners = ExitStack()
        self.workers = Workers()
        self.live = LiveGear(live, client_log, self.workers.run) if live else None
        self.controls = BuildControls(self)
        self.wiki = Illustrations()
        self.explanations = {}
        self.waiting_item = self.startup_copy = None
        self.quitting = False
        self.can_ask = False

    def run(self, *, listen=False, monitor=None, replay=None, warm=True):
        try:
            if warm:
                self.workers.warm_compare(None if self.live else self.build)
            self._start_window(listen, monitor, replay)
        finally:
            self.close()
        if self.failure:
            raise self.failure

    def _start_window(self, listen, monitor, replay):
        def dispatch(command, data):
            self.events.put((command, data))

        def attach():
            from System.Windows.Forms import Timer
            user.SetThreadDpiAwarenessContext(-4)
            native = self.window.native
            self.timer = Timer()
            self.timer.Interval = 16
            self.timer.Tick += self.update
            try:
                if webview.renderer != "edgechromium":
                    raise OSError("Install Microsoft Edge WebView2 Runtime to use Gear Check.")
                self.panel = Panel(native, self.hook, self.position_path)
                self.panel.guard_activation(self.listeners)
                native.webview.AllowExternalDrop = False
                native.webview.NavigationStarting += self.navigation
                if monitor:
                    monitor.place("Hidden panel", self.hook.panel)
                if listen:
                    self.listeners.enter_context(self.hook)
                    name = self.live.name if self.live else self.build.stem
                    self.listeners.enter_context(tray(ASSETS / "icon.ico", name, self.quit))
            except Exception as error:
                self.failure = error
                self.quit()
            self.timer.Start()

        def closing():
            if not self.quitting:
                self.panel.enabled = False
                return False
            self.timer.Stop()
            self.listeners.close()

        user.SetProcessDpiAwarenessContext(w.HANDLE(-4))
        x, y = (monitor.left, monitor.top) if monitor else (0, 0)
        self.window = webview.create_window(
            "PoE2  |  Gear check", html=page(), x=x, y=y, width=536, height=726, min_size=(1, 1),
            frameless=True, resizable=False, easy_drag=False, hidden=True, focus=False, on_top=True,
            background_color="#101316")
        self.window.expose(dispatch)
        self.window.events.before_show += attach
        self.window.events.closing += closing
        webview.start(replay, gui="edgechromium", icon=str(ASSETS / "icon.ico"))

    def navigation(self, sender, args):
        if self.window.events.loaded.is_set() or not str(args.Uri).startswith("data:text/html;"):
            args.Cancel = True

    def quit(self):
        self.quitting = True

    def update(self, sender, event):
        if self.quitting:
            self.window.native.Close()
            return
        if self.controls.picking or not self.window.events.loaded.is_set():
            return
        try:
            while not self.events.empty():
                self.action(*self.events.get())
            self.tick()
        except Exception as error:
            self.failure = error
            self.quit()

    def send(self, event, data):
        payload = json.dumps(data, allow_nan=False)
        self.window.native.webview.ExecuteScriptAsync(f"receive('{event}', {payload})")

    def action(self, command, data):
        if command == "hide":
            self.panel.enabled = False
        elif command == "drag":
            self.panel.drag(*data)
        elif command == "focus":
            self.panel.focus_input()
        elif command == "refresh" and self.live:
            self.live.refresh()
        elif command == "ask":
            self.ask(data)
        elif command == "explain":
            for turn in self.turns:
                result = turn.get("comparison")
                if isinstance(result, dict):
                    for swap in result["comparisons"]:
                        if swap.get("judgement", {}).get("id") == data:
                            self.explain(swap)
                            return
        else:
            try:
                self.controls.action(command, data)
            except ValueError as error:
                self.controls.notice = str(error)

    def close(self):
        self.workers.close()
        self.controls.close()
        self.wiki.close()
        if self.live:
            self.live.close()
        self.engine.shutdown(wait=False, cancel_futures=True)
        self.chat.shutdown(wait=False, cancel_futures=True)

    def tick(self):
        changed = False
        now = monotonic()
        if self.live:
            self.live.tick(now)
        item = None
        try:
            item = self.hook.take(now)
        except OSError as error:
            self.status = f"{error}. Press Ctrl+C again."
            changed = True
        controls = self.controls
        self.panel.sync(copied=item is not None)
        controls.tick(now)
        if controls.loading and item is not None:
            self.startup_copy = item
            item = None
        if not controls.loading and self.startup_copy:
            item = item or self.startup_copy
            self.startup_copy = None
        if item is not None:
            controls.notice = ""
            try:
                self.waiting_item = controls.freeze(item)
                self.status = "Waiting for live gear"
            except OSError:
                self.status = "Save unavailable. Copy again."
            changed = True
        if self.waiting_item is not None and (not self.live or self.live.ready):
            job = self.engine.submit(self.waiting_item.compare, self.build, self.workers.compare)
            self.turns.append({"comparison": job})
            self.waiting_item = self.status = None
            changed = True
        preserve = not changed
        for turn in self.turns:
            if self.wiki.poll(turn):
                changed = True
            for key, job in list(turn.items()):
                if isinstance(job, Future) and job.done():
                    preserve = False
                    try:
                        turn[key] = job.result()
                        if key == "comparison":
                            if "selection" in turn[key]:
                                controls.selected(turn[key]["selection"])
                            if controls.form:
                                controls.pending += 1
                            if controls.settings.wiki and "item_info" in turn[key]:
                                turn["icons"] = self.wiki.start(turn[key])
                    except subprocess.TimeoutExpired:
                        del turn[key]
                        turn["error"] = "Request timed out. Try again."
                    except (OSError, ValueError, ET.ParseError, ImportError) as error:
                        del turn[key]
                        turn["error"] = str(error) if type(error) is ValueError else "Could not read the build. Retry."
                    changed = True
        for key, job in self.explanations.items():
            if isinstance(job, Future) and job.done():
                self.explanations[key] = job.result() or "No extra advice. The local result still applies."
                changed = True
        if changed:
            self.render(preserve=preserve)

        status = controls.status()
        if status != self.last_status:
            self.send("status", status)
            self.last_status = status

    def ask(self, question):
        question = question.strip()
        if not question or not self.can_ask:
            return
        history = []
        for turn in self.turns:
            if "error" in turn:
                continue
            if "comparison" in turn:
                result = turn["comparison"]
                summary = {key: result[key] for key in ("item", "skill", "ascendancy", "tooltip", "warnings")}
                summary["comparisons"] = [
                    {key: swap[key] for key in ("slot", "replaced", "before", "after", "verdict", "reason",
                                               "factors", "unmet_requirements")}
                    for swap in result["comparisons"]]
                history.append({"comparison": summary})
            else:
                history.append(turn)
        answer = self.chat.submit(ask_codex, history + [{"question": question}], self.workers.run)
        self.turns.append({"question": question, "answer": answer})
        self.render()

    def explain(self, swap):
        verdict = swap["judgement"]
        key = verdict["id"]
        if key not in self.explanations:
            self.explanations[key] = "confirm"
        elif self.explanations[key] == "confirm":
            self.explanations[key] = self.chat.submit(
                explain, swap["explanation_request"], verdict, self.workers.run)
        self.render(preserve=True)

    def render(self, *, preserve=False):
        while len(self.turns) > 12:
            if any("comparison" in turn for turn in self.turns[1:]):
                expired = self.turns.pop(0)
            else:
                expired = self.turns.pop(1)
            if isinstance(expired.get("comparison"), dict):
                for swap in expired["comparison"]["comparisons"]:
                    self.explanations.pop(swap.get("judgement", {}).get("id"), None)

        cards = []
        ready = pending = False
        for turn in self.turns:
            if "error" in turn:
                cards.append(dict(error=turn["error"], question=turn.get("question")))
            elif any(isinstance(v, Future) for v in turn.values()):
                pending = True
                cards.append(dict(waiting=True, question=turn.get("question")))
            elif "answer" in turn:
                cards.append(turn)
            else:
                result = turn["comparison"]
                ready = True
                icons = {key: dict(image=i.image, title=i.title, url=i.url)
                         for key, i in turn.get("icons", {}).items() if i.image}
                warnings = list(result["warnings"])
                warnings.extend(line for line in result["tooltip"] if "not supported" in line.lower())
                cards.append(dict(item=result["item"], skill=result["skill"], icons=icons,
                                  swaps=[self.swap_data(s) for s in result["comparisons"]], warnings=warnings))
        self.can_ask = ready and not pending
        self.send("results", dict(cards=cards, ready=self.can_ask, preserve=preserve))

    def swap_data(self, swap):
        judgement = swap.get("judgement")
        advice = self.explanations.get(judgement["id"]) if judgement else None
        return dict(slot=swap["slot"], replaced=swap["replaced"], reason=swap["reason"],
                    verdict=swap["verdict"], active=swap.get("activation_only"), factors=swap["factors"],
                    rows=list(stat_rows(swap)), judgement=judgement,
                    advice="Asking Codex…" if isinstance(advice, Future) else advice)


def stat_rows(swap):
    before, after = swap["before"], swap["after"]
    for key, label, places in sorted(ROWS, key=lambda row: row[0].startswith("Mana")):
        if not available(before, after, key):
            continue
        old, new = before[key], after[key]
        if round(new - old, places) == 0:
            continue
        unit = "%" if key in RESISTS else ""
        gain = (new > old) != (key == "ManaPerSecondCost")
        title = " ".join(word[0].upper() + word[1:] for word in label.split())
        yield [title, f"{old:,.{places}f}{unit}", f"{new:,.{places}f}{unit}", f"{new-old:+,.{places}f}{unit}", gain]


def page():
    html = (ASSETS / "overlay.html").read_text(encoding="utf-8")
    for name in ("crest", "belt"):
        art = base64.b64encode((ASSETS / f"{name}.png").read_bytes()).decode("ascii")
        html = html.replace("@" + name, "data:image/png;base64," + art)
    return html.replace("@notice", NOTICE).replace("@script", (ASSETS / "overlay.js").read_text(encoding="utf-8"))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    args = parse_source(parser)
    try:
        if args.live:
            args.build = build_path(args.live)
        else:
            read_build(args.build)
        data = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "poe"
        app = Overlay(args.build, CopyHook(Windows()), data / "gear-check-position.txt",
                      live=args.live, client_log=args.client_log)
        app.run(listen=True)
    except (OSError, ValueError, ET.ParseError, webview.WebViewException) as error:
        if sys.__stderr__ is None or sys.stderr is None:
            user.MessageBoxW(None, str(error), "Gear Check", 0x10)
            raise SystemExit(2) from error
        parser.error(str(error))


if __name__ == "__main__":
    main()
