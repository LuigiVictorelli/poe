"""Show PoE2 item comparisons and ask Codex about the saved build."""

import argparse
from concurrent.futures import Future, ThreadPoolExecutor
from pathlib import Path
import subprocess
from time import monotonic
import tkinter as tk
import xml.etree.ElementTree as ET

from chat import ask_codex, compare_item
from compare import read_build
from hotkey import CopyHook, Windows


NOTICE = "This product isn't affiliated with or endorsed by Grinding Gear Games in any way."
BACKGROUND = "#10151c"
PANEL = "#1b2430"
GOLD = "#f1c787"
MUTED = "#adbbcc"
INK = "#edf2f7"
VERDICTS = {
    "upgrade": ("BETTER", "#74e0b0"),
    "downgrade": ("WORSE", "#ff9489"),
    "unusable": ("UNUSABLE", "#ffbb79"),
    "unchanged": ("UNCHANGED", MUTED),
}


class Overlay:
    def __init__(self, root, build, hook):
        self.build = build
        self.hook = hook
        self.root = root
        self.turns = []
        self.engine = ThreadPoolExecutor(max_workers=1)
        self.chat = ThreadPoolExecutor(max_workers=1)
        root.title("PoE2  |  Gear check")
        root.configure(bg=BACKGROUND)
        root.attributes("-topmost", True)
        root.geometry("430x590+24+64")
        root.minsize(360, 360)
        root.option_add("*Font", "{Segoe UI} 10")
        root.bind("<Destroy>", self.close)
        for widget in ("Entry", "Text"):
            for paste in ("<<Paste>>", "<<PasteSelection>>"):
                root.bind_class(widget, paste, lambda event: "break")

        def label(text, color, size=10):
            widget = tk.Label(root, text=text, bg=BACKGROUND, fg=color, anchor="w", justify="left",
                              font=("Segoe UI", size), wraplength=320)
            widget.pack(fill="x", padx=16)
            return widget

        label("GEAR CHECK     /     POE2", GOLD, 11).pack_configure(pady=(14, 0))
        label(f"Saved build   ·   {build.stem}", MUTED)
        self.status = label("In PoE2, hover an item and press Ctrl+C.", INK)
        self.status.pack_configure(pady=(4, 10))
        self.transcript = tk.Text(root, bg=PANEL, fg=INK, relief="flat", wrap="word",
                                  padx=15, pady=12, spacing2=2, state="disabled", cursor="arrow",
                                  height=1, width=1, selectbackground="#3a5367")
        self.transcript.pack(fill="both", expand=True, padx=12)
        for tag, color in (("title", GOLD), ("meta", MUTED), ("error", "#ff9489"),
                           ("author", "#96caff"), *VERDICTS.values()):
            self.transcript.tag_configure(tag, foreground=color, spacing1=6,
                                          font=("Segoe UI", 10 if tag == "meta" else 11,
                                                "normal" if tag == "meta" else "bold"))

        bar = tk.Frame(root, bg=BACKGROUND)
        bar.pack(fill="x", padx=12, pady=(10, 6))
        self.question = tk.Entry(bar, bg=PANEL, fg=INK, insertbackground=GOLD, relief="flat")
        self.question.pack(side="left", fill="x", expand=True, ipady=7)
        self.question.bind("<Return>", self.ask)
        self.send = tk.Button(bar, text="Ask Codex", bg=GOLD, fg=BACKGROUND, relief="flat",
                              padx=12, command=self.ask, state="disabled")
        self.send.pack(side="right", padx=(8, 0))
        label("Ask sends recent comparisons and chat to Codex.", MUTED, 9)
        label(NOTICE, MUTED, 9).pack_configure(pady=(6, 12))
        self.render()
        self.tick()

    def close(self, event):
        if event.widget is self.root:
            self.engine.shutdown(wait=False, cancel_futures=True)
            self.chat.shutdown(wait=False, cancel_futures=True)

    def tick(self):
        changed = False
        try:
            item = self.hook.take(monotonic())
            if item is not None:
                self.turns.append({"comparison": self.engine.submit(compare_item, self.build, item)})
                self.status.configure(text="Ctrl+C   ·   Compare another item")
                changed = True
        except OSError as error:
            self.status.configure(text=f"{error}. Press Ctrl+C again.")
        for turn in self.turns:
            for key, job in list(turn.items()):
                if isinstance(job, Future) and job.done():
                    try:
                        turn[key] = job.result()
                    except subprocess.TimeoutExpired:
                        del turn[key]
                        turn["error"] = "Request timed out. Try again."
                    except (OSError, ValueError) as error:
                        del turn[key]
                        turn["error"] = str(error)
                    changed = True
        if changed:
            self.render()
        self.root.after(30, self.tick)

    def ask(self, event=None):
        question = self.question.get().strip()
        if not question or self.send["state"] == "disabled":
            return
        history = [turn for turn in self.turns if "error" not in turn]
        self.question.delete(0, "end")
        answer = self.chat.submit(ask_codex, history + [{"question": question}])
        self.turns.append({"question": question, "answer": answer})
        self.render()

    def render(self):
        while len(self.turns) > 12:
            if any("comparison" in turn for turn in self.turns[1:]):
                self.turns.pop(0)
            else:
                self.turns.pop(1)
        view = self.transcript
        view.configure(state="normal")
        view.delete("1.0", "end")

        def line(text, tag=""):
            view.insert("end", text + "\n", tag)

        ready = False
        pending = False
        if not self.turns:
            line("Compare with equipped gear", "title")
            line("One clipboard read per Ctrl+C in Path of Exile 2. The comparison uses the gear saved in your build.")
            line("Ask a follow-up", "author")
            line("After a verdict, type a question below and press Enter.")
        for turn in self.turns:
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
                line(result["item"], "title")
                line(f"{result['ascendancy']}  ·  {result['skill']}", "meta")
                for swap in result["comparisons"]:
                    tag, _ = VERDICTS[swap["verdict"]]
                    line(f"{tag}   /   {swap['slot']}", tag)
                    line(f"Replaces {swap['replaced'] or 'empty slot'}")
                    line(swap["reason"])
                    for factor in swap["factors"]:
                        if factor != swap["reason"]:
                            line(factor)
                for warning in result["warnings"]:
                    line(warning, "meta")
                for detail in result["tooltip"]:
                    if "not supported" in detail.lower():
                        line(detail, "meta")
        view.configure(state="disabled")
        view.see("end")
        self.send.configure(state="normal" if ready and not pending else "disabled")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="saved PoB2 XML or export code")
    args = parser.parse_args()
    try:
        read_build(args.build)
        with CopyHook(Windows()) as hook:
            root = tk.Tk()
            Overlay(root, args.build, hook)
            root.mainloop()
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
