"""Compare PoE2 items with a saved build or live character and ask Codex about the results."""

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
import ctypes as c
from ctypes import wintypes as w
import os
from pathlib import Path
import subprocess
import sys
from time import monotonic
import tkinter as tk
from tkinter import font
import xml.etree.ElementTree as ET

from build_controls import BuildControls
from chat import ask_codex
from compare import RESISTS, ROWS, available, read_build
from hotkey import CopyHook, Windows, user
from illustrations import Illustrations, attribution
from live import LiveGear, build_path, parse_source
from tray import tray
from tradeoff import explain
from workers import Workers


NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
ASSETS = Path(__file__).resolve().with_name("assets")
CLEAR = "#010203"
PANEL = "#1c1713"
GOLD = "#f1d396"
MUTED = "#c6bcae"
INK = "#e6ded0"
GAIN = "#a6e786"
LOSS = "#ff997e"
VERDICTS = {
    "review": ("REVIEW", "#ffcc84"),
    "upgrade": ("BETTER", GAIN),
    "downgrade": ("WORSE", LOSS),
    "unusable": ("UNUSABLE", "#ffbb79"),
    "unchanged": ("UNCHANGED", MUTED),
}


GWL_EXSTYLE = -20
WM_CLOSE = 0x0010
WS_EX_NOACTIVATE = 0x08000000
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
    def __init__(self, root, hook, position_path=None):
        self.hook = hook
        self.enabled = False
        self.bounds = None
        self.grab = None
        self.position_path = position_path
        self.offset = read_offset(position_path) if position_path else None
        self.drag_offset = None
        root.withdraw()
        root.update_idletasks()
        root.overrideredirect(True)
        root.attributes("-transparentcolor", CLEAR, "-toolwindow", True)
        root.update_idletasks()
        hook.panel = int(root.frame(), 16)
        self.hwnd = w.HWND(hook.panel)
        style = user.GetWindowLongW(self.hwnd, GWL_EXSTYLE)
        if not user.SetWindowLongW(self.hwnd, GWL_EXSTYLE, style | WS_EX_NOACTIVATE):
            raise OSError("Cannot set non-activating panel style")

    def type_question(self, entry):
        if (self.bounds is None or not self.hook.windows.client(self.hook.panel)
                or not user.SetForegroundWindow(self.hwnd)):
            return "break"
        entry.focus_set()

    def sync(self, copied, drag_origin=None):
        if self.hook.toggle:
            self.hook.toggle = False
            self.enabled = not self.enabled
        if copied:
            self.enabled = True
        client = self.hook.windows.client(self.hook.panel) if self.enabled else None
        if not client:
            if self.bounds is not None:
                user.ShowWindow(self.hwnd, 0)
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
            if user.SetWindowPos(self.hwnd, HWND_TOPMOST, *bounds, SWP_NOACTIVATE | SWP_SHOWWINDOW):
                self.bounds = bounds
                self.scale = zoom, sample
        if drag_origin is not None:
            self.drag_offset = self.bounds[0] - x, self.bounds[1] - y

    def press(self, event):
        if self.bounds:
            self.grab = event.x, event.y

    def drag(self, event):
        if not self.grab:
            return
        origin = event.x_root - self.grab[0], event.y_root - self.grab[1]
        if origin != self.bounds[:2]:
            self.sync(False, drag_origin=origin)

    def release(self, event):
        self.grab = None
        if self.drag_offset is not None:
            self.offset, self.drag_offset = self.drag_offset, None
            if self.position_path:
                write_offset(self.position_path, self.offset)


class Overlay:
    def __init__(self, root, build, hook, position_path=None, *, live=None, client_log=None):
        self.build = build
        self.hook = hook
        self.root = root
        self.turns = []
        self.engine = ThreadPoolExecutor(max_workers=1)
        self.chat = ThreadPoolExecutor(max_workers=1)
        self.scale = None
        self.status = None
        root.title("PoE2  |  Gear check")
        root.configure(bg=CLEAR)
        self.panel = Panel(root, hook, position_path)
        self.workers = Workers()
        self.live = LiveGear(live, client_log, self.workers.run) if live else None
        self.controls = BuildControls(self)
        self.wiki = Illustrations()
        self.explanations = {}
        self.waiting_item = self.startup_copy = None
        self.quitting = False
        root.protocol("WM_DELETE_WINDOW", self.close_window)
        root.bind("<Destroy>", self.close)
        for widget in ("Entry", "Text"):
            for paste in ("<<Paste>>", "<<PasteSelection>>"):
                root.bind_class(widget, paste, lambda event: "break")

        self.art = {name: tk.PhotoImage(file=ASSETS / f"{name}.png")
                    for name in ("frame", "belt", "crest", "ask")}
        self.canvas = tk.Canvas(root, bg=CLEAR, highlightthickness=0, borderwidth=0)
        self.canvas.place(relwidth=1, relheight=1)
        self.canvas.tag_bind("close", "<Button-1>", self.close_window)
        self.canvas.tag_bind("drag", "<Button-1>", self.panel.press)
        self.canvas.bind("<B1-Motion>", self.panel.drag)
        self.canvas.bind("<ButtonRelease-1>", self.panel.release)
        for tag, cursor in (("drag", "fleur"), ("close", "hand2")):
            self.canvas.tag_bind(tag, "<Enter>", lambda event, cursor=cursor: self.canvas.configure(cursor=cursor))
            self.canvas.tag_bind(tag, "<Leave>", lambda event: self.canvas.configure(cursor="arrow"))
        self.transcript = tk.Text(root, bg=PANEL, fg=INK, relief="flat", wrap="word",
                                  borderwidth=0, highlightthickness=0, padx=0, pady=0,
                                  state="disabled", cursor="arrow", selectbackground="#584128")
        self.transcript.bind("<Button-1>", lambda event: "break")
        self.question = tk.Entry(root, bg="#090705", fg=INK, insertbackground=GOLD, relief="flat",
                                 borderwidth=0, highlightthickness=0)
        self.question.bind("<Button-1>", lambda event: self.panel.type_question(self.question))
        self.question.bind("<Return>", self.ask)
        self.question.bind("<FocusIn>", lambda event: self.prompt.place_forget())
        self.question.bind("<FocusOut>", self.show_prompt)
        self.prompt = tk.Label(self.question, bg="#090705", fg="#ceb079", text="Ask about this swap…",
                               anchor="w", padx=0, borderwidth=0)
        self.prompt.bind("<Button-1>", lambda event: self.panel.type_question(self.question))
        self.send = tk.Button(root, text="Ask Codex", compound="center", relief="flat", cursor="hand2",
                              borderwidth=0, highlightthickness=0, fg="#ffe6af", disabledforeground=MUTED,
                              activeforeground="white", bg=PANEL, activebackground=PANEL,
                              command=self.ask, state="disabled")
        if self.live:
            self.refresh = tk.Button(root, text="Refresh", cursor="hand2", command=self.live.refresh,
                                     bg="#302315", fg=GOLD, activebackground=PANEL, activeforeground=INK,
                                     relief="flat", borderwidth=0, highlightthickness=0)
        self.tick()

    def show_prompt(self, event=None):
        if not self.question.get() and self.root.focus_get() != self.question:
            self.prompt.place(relwidth=1, relheight=1)

    def px(self, value):
        zoom, sample = self.scale
        return round(value * zoom / sample)

    def face(self, size, slant="roman", family="Cambria"):
        key = max(1, self.px(size)), slant, family
        if key not in self.fonts:
            self.fonts[key] = font.Font(family=family, size=-key[0], slant=slant)
        return self.fonts[key]

    def fit(self, text, size, width, family="Cambria"):
        while size > 14 and self.face(size, family=family).measure(text) > width:
            size -= 1
        return self.face(size, family=family)

    def set_label(self, label, text, width, color=MUTED):
        face = self.fit(text, 18, self.px(width))
        while text and face.measure(text) > self.px(width):
            text = text[:-2] + "…" if len(text) > 1 else ""
        self.canvas.itemconfigure(label, text=text, font=face, fill=color)

    def layout(self):
        self.scale = self.panel.scale
        self.fonts = {}
        zoom, sample = self.scale
        px = self.px
        self.images = {name: image if zoom == sample else image.zoom(zoom).subsample(sample)
                       for name, image in self.art.items()}
        canvas = self.canvas
        canvas.delete("all")
        canvas.create_image(0, 0, anchor="nw", image=self.images["frame"])
        canvas.create_rectangle(0, 0, px(536), px(96), outline="", tags="drag")
        canvas.create_oval(px(466), px(72), px(502), px(108), outline="", tags="close")
        self.build_label = canvas.create_text(px(268), px(110), font=self.face(18), fill=MUTED)
        if self.live:
            self.live_labels = None
            self.zone_label = canvas.create_text(px(268), px(133))
            self.refresh.configure(font=self.face(18))
            self.refresh.place(x=px(399), y=px(520), width=px(96), height=px(34))
        self.hint = canvas.create_text(px(211 if self.live else 268), px(537), font=self.face(20), fill=GOLD)
        canvas.create_rectangle(px(40), px(571), px(367), px(612), fill="#090705", outline="#ab8345")
        self.question.configure(font=self.face(19))
        self.question.place(x=px(51), y=px(576), width=px(306), height=px(31))
        self.prompt.configure(font=self.face(18, "italic", "Constantia"))
        self.show_prompt()
        self.send.configure(image=self.images["ask"], font=self.face(18))
        self.send.place(x=px(374), y=px(570), width=px(130), height=px(42))
        canvas.create_text(px(268), px(632), text="Ask sends recent comparisons and chat to Codex.",
                           font=self.face(14), fill=MUTED)
        canvas.create_text(px(268), px(670), text=NOTICE, font=self.face(14), fill=MUTED,
                           justify="center", width=px(440))

        view = self.transcript
        top = 181 if self.live else 160
        view.place(x=px(31), y=px(top), width=px(474), height=px(492 - top))
        view.configure(font=self.face(18))
        for tag, color, size in (("title", GOLD, 23), ("meta", MUTED, 17), ("error", LOSS, 18),
                                 ("author", GOLD, 19), ("body", INK, 18)):
            view.tag_configure(tag, foreground=color, font=self.face(size), spacing1=px(10),
                               lmargin1=px(14), lmargin2=px(14), rmargin=px(14))
        view.tag_configure("replacement", justify="center", font=self.face(21),
                           spacing1=px(12), spacing3=px(13))
        view.tag_configure("gold", foreground=GOLD)
        padding = px(2)
        for tag, bg, size in (("heading", PANEL, 17), ("first", "#222815", 20), ("negative", "#311b13", 20),
                              ("odd", "#1e1914", 20), ("even", "#130f0c", 20)):
            view.tag_configure(tag, background=bg, foreground=GOLD if tag == "heading" else INK,
                               font=self.face(size), lmargin1=px(17), rmargin=px(10),
                               spacing1=padding, spacing3=padding,
                               tabs=(px(273), "right", px(353), "right", px(457), "right"))
        view.tag_configure("old", foreground=MUTED)
        view.tag_configure("gain", foreground=GAIN)
        view.tag_configure("loss", foreground=LOSS)
        self.controls.layout()

    def quit(self):
        self.quitting = True
        user.PostMessageW(self.panel.hwnd, WM_CLOSE, 0, 0)

    def close_window(self, event=None):
        if self.quitting:
            self.root.destroy()
        else:
            self.panel.enabled = False

    def close(self, event):
        if event.widget is self.root:
            self.root.after_cancel(self.next_tick)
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
        if not controls.picking:
            self.panel.sync(copied=item is not None)
        controls.tick(now)
        if controls.loading and item is not None:
            self.startup_copy = item
            item = None
        if not controls.loading and self.startup_copy:
            item = item or self.startup_copy
            self.startup_copy = None
        if item is not None:
            try:
                self.waiting_item = controls.freeze(item)
                self.status = "Waiting for live gear"
            except OSError:
                self.status = "Save unavailable. Copy again."
            changed = True
        if self.waiting_item is not None and (not self.live or self.live.ready):
            job = self.engine.submit(self.waiting_item.compare, self.build, self.workers.run)
            self.turns.append({"comparison": job})
            self.waiting_item = self.status = None
            changed = True
        if self.panel.bounds and self.panel.scale != self.scale:
            self.layout()
            changed = True
        if self.live and self.scale:
            labels = self.live.labels()
            if labels != self.live_labels:
                self.live_labels = labels
                self.set_label(self.build_label, labels[0], 390, LOSS if self.live.error else MUTED)
                self.set_label(self.zone_label, labels[1], 470)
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
                            if controls.page:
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
        if changed and self.scale:
            self.render(preserve=preserve)
        self.next_tick = self.root.after(30, self.tick)

    def ask(self, event=None):
        question = self.question.get().strip()
        if not question or self.send["state"] == "disabled":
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
        self.question.delete(0, "end")
        answer = self.chat.submit(ask_codex, history + [{"question": question}], self.workers.run)
        self.turns.append({"question": question, "answer": answer})
        self.render()

    def header(self, item, swap, icons):
        view, px = self.transcript, self.px
        name, _, base = item.partition(", ")
        slot = swap["slot"]
        verdict, color = VERDICTS[swap.get("judgement", {}).get("grade", swap["verdict"])]
        if swap.get("activation_only"):
            verdict, color = "ACTIVE", MUTED
        band = tk.Canvas(view, width=px(474), height=px(99), bg="#302315",
                         borderwidth=0, highlightthickness=0)
        band.bind("<MouseWheel>", lambda event: view.yview_scroll(-event.delta, "pixels"))
        art = "belt" if slot == "Belt" else "crest"
        band.photos = []
        if icons.get("item") and icons["item"].image:
            icons["item"].paint(band, px(48), px(49), px(88))
        else:
            band.create_image(0, 0, image=self.images[art], anchor="nw")
        if icons.get("gem"):
            icons["gem"].paint(band, px(81), px(76), px(39))
        left = px(105)
        badge = band.create_text(px(460), px(49), anchor="e", text=verdict,
                                 font=self.face(23 if len(verdict) <= 6 else 18, family="Constantia"), fill=color)
        width = band.bbox(badge)[0] - left - px(9)
        subtitle = base if slot == "Belt" and base else "  ·  ".join(filter(None, (base, slot)))
        y = 0
        for text, size, ink in ((name, 27, "#ffe08a"), (subtitle, 21, MUTED)):
            line = band.create_text(left, y, anchor="nw", width=width, text=text, fill=ink,
                                    font=self.fit(text, size, width, "Constantia"), tags="item")
            y = band.bbox(line)[3] + px(3)
        band.configure(height=max(px(99), y + px(8)))
        band.move("item", 0, max(px(4), (px(99) - y) // 2))
        view.window_create("end", window=band)
        view.insert("end", "\n")
        replaced, _, old_base = (swap["replaced"] or "empty slot").partition(", ")
        if old_base and old_base != base:
            replaced = swap["replaced"]
        view.insert("end", "Replaces ", "replacement", replaced + "\n", ("replacement", "gold"))

    def table(self, swap):
        view = self.transcript
        before, after = swap["before"], swap["after"]
        count = 0
        for key, label, places in sorted(ROWS, key=lambda row: row[0].startswith("Mana")):
            if not available(before, after, key):
                continue
            old, new = before[key], after[key]
            if round(new - old, places) == 0:
                continue
            gain = (new > old) != (key == "ManaPerSecondCost")
            tag = "odd" if count % 2 else "even"
            if not count:
                view.insert("end", "STAT\tNOW\tNEW\tCHANGE\n", "heading")
                tag = "first" if gain else "negative"
            unit = "%" if key in RESISTS else ""
            label = " ".join(word[0].upper() + word[1:] for word in label.split())
            current, proposed = f"{old:,.{places}f}{unit}", f"{new:,.{places}f}{unit}"
            delta = f"{new-old:+,.{places}f}{unit}"
            size = 20
            while size > 11:
                measure = self.face(size).measure
                if (measure(label) + measure(current) <= self.px(246) and
                        measure(proposed) <= self.px(71) and measure(delta) <= self.px(95)):
                    break
                size -= 1
            style = f"row{size}"
            view.tag_configure(style, font=self.face(size))
            view.insert("end", label + "\t", (tag, style), current, (tag, style, "old"),
                        f"\t{proposed}\t", (tag, style), delta + "\n", (tag, style, "gain" if gain else "loss"))
            count += 1

    def explain(self, swap):
        verdict = swap["judgement"]
        key = verdict["id"]
        if key not in self.explanations:
            self.explanations[key] = "confirm"
        elif self.explanations[key] == "confirm":
            self.explanations[key] = self.chat.submit(
                explain, swap["explanation_request"], verdict, self.workers.run)
        self.render(preserve=True)

    def advice(self, swap, line):
        judgement = swap["judgement"]
        key = judgement["id"]
        answer = self.explanations.get(key)
        if answer is None or answer == "confirm":
            if answer:
                line("Codex gets this slot ID, grade, stage, build tags, limits, numeric facts, "
                     "uncertainties and craft status.", "meta")
            button = self.controls.button(self.transcript, "Send to Codex" if answer else "Explain tradeoff",
                                          lambda: self.explain(swap))
            self.transcript.window_create("end", window=button, padx=self.px(14), pady=self.px(5))
            self.transcript.insert("end", "\n")
        else:
            line("Asking Codex…" if isinstance(answer, Future) else answer, "author")
        craft = judgement["craft"]
        if craft:
            line("Craft · " + craft["text"])
        for warning in judgement["warnings"]:
            line(warning, "meta")
        for fact in judgement["facts"]:
            if fact["text"] != judgement["reason"]:
                line(fact["text"])

    def render(self, *, preserve=False):
        scroll = self.transcript.yview()[0]
        while len(self.turns) > 12:
            if any("comparison" in turn for turn in self.turns[1:]):
                expired = self.turns.pop(0)
            else:
                expired = self.turns.pop(1)
            if isinstance(expired.get("comparison"), dict):
                for swap in expired["comparison"]["comparisons"]:
                    self.explanations.pop(swap.get("judgement", {}).get("id"), None)
        view = self.transcript
        view.configure(state="normal")
        for tag in view.tag_names():
            if tag.startswith("wiki_"):
                view.tag_delete(tag)
        for header in view.winfo_children():
            header.destroy()
        view.delete("1.0", "end")

        def line(text, tag="body"):
            view.insert("end", text + "\n", tag)

        ready = False
        pending = False
        build = f"Saved build  ·  {self.build.stem}"
        if not self.turns:
            line("Compare with equipped gear", "title")
            line("In PoE2, hover an item and press Ctrl+C.")
            if self.live:
                line("Gear refreshes on zone changes and level-ups. Click Refresh after changing equipment.")
            else:
                line("One clipboard read per Ctrl+C in Path of Exile 2. The comparison uses the gear saved in your build.")
            line("Ask a follow-up", "author")
            line("Click the field below to type a question. Press Enter to send.")
        for turn in self.turns:
            start = view.index("end-1c")
            if "question" in turn:
                line("YOU", "meta")
                line(turn["question"])
            else:
                ready = "comparison" in turn
            if "error" in turn:
                line(turn["error"], "error")
            elif any(isinstance(v, Future) for v in turn.values()):
                line("Asking Codex…" if "question" in turn else "Comparing in PoB2…", "meta")
                pending = True
            elif "answer" in turn:
                line("CODEX", "author")
                line(turn["answer"])
            else:
                result = turn["comparison"]
                build = f"{result['ascendancy']} · {result['skill']}"
                if turn is not self.turns[-1]:
                    line(build, "meta")
                for swap in result["comparisons"]:
                    icons = turn.get("icons", {})
                    self.header(result["item"], swap, icons)
                    judgement = swap.get("judgement")
                    if judgement:
                        line(judgement["reason"], "author")
                        source = judgement["stage_source"].replace("_", " ")
                        line(f"{judgement['stage'].title()} · {source} · "
                             f"{judgement['confidence']} confidence", "meta")
                        if judgement["grade"] != swap["verdict"]:
                            line(f"Saved build · {VERDICTS[swap['verdict']][0]} · {swap['reason']}", "meta")
                    elif swap["verdict"] == "unusable":
                        line(swap["reason"], "error")
                    self.table(swap)
                    attribution(view, icons)
                    if judgement:
                        self.advice(swap, line)
                        continue
                    line("Saved build only", "meta")
                    if swap["verdict"] != "unusable":
                        line(swap["reason"])
                    for factor in swap["factors"]:
                        if factor != swap["reason"]:
                            line(factor)
                if self.live and turn is self.turns[-1]:
                    line(build, "meta")
                if all("judgement" in swap for swap in result["comparisons"]):
                    continue
                for warning in result["warnings"]:
                    line(warning, "meta")
                for detail in result["tooltip"]:
                    if "not supported" in detail.lower():
                        line(detail, "meta")
        if not self.live:
            self.set_label(self.build_label, build, 390)
        action = "another item" if self.turns else "an item"
        hint = (self.status or f"Ctrl+C to compare {action}") + "   ·   F9 to hide"
        self.canvas.itemconfigure(self.hint, text=hint, font=self.fit(hint, 20, self.px(340 if self.live else 460)),
                                  fill=LOSS if self.status else GOLD)
        view.configure(state="disabled")
        if preserve:
            view.yview_moveto(scroll)
        elif self.turns and "comparison" in self.turns[-1]:
            view.yview(start)
        else:
            view.see("end")
        self.send.configure(state="normal" if ready and not pending else "disabled")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    args = parse_source(parser)
    try:
        if args.live:
            args.build = build_path(args.live)
        else:
            read_build(args.build)
        with CopyHook(Windows()) as hook:
            root = tk.Tk()
            data = Path(os.getenv("LOCALAPPDATA") or Path.home()) / "poe"
            overlay = Overlay(root, args.build, hook, position_path=data / "gear-check-position.txt",
                              live=args.live, client_log=args.client_log)
            with tray(ASSETS / "icon.ico", args.live or args.build.stem, overlay.quit):
                root.mainloop()
    except (OSError, ValueError, ET.ParseError, tk.TclError) as error:
        if sys.stderr is None:
            user.MessageBoxW(None, str(error), "Gear Check", 0x10)
            raise SystemExit(2) from error
        parser.error(str(error))


if __name__ == "__main__":
    main()
