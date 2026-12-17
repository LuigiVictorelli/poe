from dataclasses import dataclass
import os
from pathlib import Path
import tkinter as tk
import webbrowser

from artwork import Artwork


@dataclass
class Icon:
    title: str
    variant: str
    future: object
    image: tk.PhotoImage | None = None
    url: str = ""

    def paint(self, canvas, x, y, size):
        if not self.image:
            return
        factor = (max(self.image.width(), self.image.height()) + size - 1) // size
        photo = self.image.subsample(factor)
        canvas.photos.append(photo)
        canvas.create_image(x, y, image=photo)


class Illustrations:
    def __init__(self):
        self.cache = None

    def close(self):
        if self.cache:
            self.cache.close()

    def request(self, title, variant):
        if not self.cache:
            self.cache = Artwork(Path(os.environ["LOCALAPPDATA"]) / "poe" / "wiki")
        return Icon(title, variant, self.cache.request(title, variant))

    def start(self, result):
        info = result["item_info"]
        icons = {}
        if info.get("identified") and info.get("unique"):
            icons["item"] = self.request(info["unique"], "unique")
        elif info.get("base"):
            icons["item"] = self.request(info["base"], "base")
        main = next((s for s in result["selection"]["skills"] if s["main"]), None)
        if main:
            icons["gem"] = self.request(main["name"], "gem")
        return icons

    def poll(self, turn):
        changed = False
        for key, icon in turn.get("icons", {}).items():
            if not icon.future or not icon.future.done():
                continue
            job, icon.future = icon.future, None
            try:
                art = job.result()
                if art:
                    icon.image = tk.PhotoImage(data=art.png, format="png")
                    icon.url = art.url
                    changed = True
                elif icon.variant == "unique":
                    base = turn["comparison"]["item_info"].get("base")
                    if base:
                        turn["icons"][key] = self.request(base, "base")
            except (OSError, ValueError, tk.TclError, ImportError):
                continue
        return changed


def attribution(view, icons):
    for icon in icons.values():
        if icon.image:
            tag = "wiki_" + str(id(icon))
            view.tag_configure(tag, underline=True)
            view.tag_bind(tag, "<Button-1>", lambda _, url=icon.url: webbrowser.open(url))
            view.insert("end", f"{icon.variant.title()} · {icon.title}", ("meta", tag))
            view.insert("end", "   ", "meta")
    if any(icon.image for icon in icons.values()):
        view.insert("end", "poe2wiki · Art © GGG\n", "meta")
