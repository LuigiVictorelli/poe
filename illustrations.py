from dataclasses import dataclass
import os
from pathlib import Path
from base64 import b64encode

from artwork import Artwork


@dataclass
class Icon:
    title: str
    variant: str
    future: object
    image: str | None = None
    url: str = ""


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
                    icon.image = "data:image/png;base64," + b64encode(art.png).decode("ascii")
                    icon.url = art.url
                    changed = True
                elif icon.variant == "unique":
                    base = turn["comparison"]["item_info"].get("base")
                    if base:
                        turn["icons"][key] = self.request(base, "base")
            except (OSError, ValueError, ImportError):
                continue
        return changed
