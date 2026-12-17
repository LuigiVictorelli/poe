from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from enum import Enum, auto
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
from typing import NotRequired, TypedDict
import xml.etree.ElementTree as ET

from client_log import ClientLog, LiveState
from live_build import import_character
from poe_api import ApiError, download, settings_path


def parse_source(parser, *, default=None):
    source = parser.add_mutually_exclusive_group(required=default is None)
    source.add_argument("build", type=Path, nargs="?", help="saved PoB2 XML or export code")
    source.add_argument("--live", metavar="NAME", help="sync this PoE2 character instead of reading a saved build")
    parser.add_argument("--client-log", type=Path, help="override automatic PoE2 Client.txt discovery with --live")
    args = parser.parse_args()
    if args.live is not None and not re.fullmatch(r"\w+", args.live):
        parser.error("--live needs a character name")
    if not args.live:
        if args.client_log:
            parser.error("--client-log requires --live")
        args.build = args.build or default
    return args


def build_path(name):
    folder = Path(os.getenv("LOCALAPPDATA", "")) / "poe/live"
    if not folder.is_absolute() or folder.resolve() != folder or any(
            (p / ".git").exists() for p in (folder, *folder.parents)):
        raise ValueError("Gear Check needs a local data directory outside Git.")
    key = hashlib.sha256(name.casefold().encode()).hexdigest()
    return folder / f"{key}.xml"


class Imported(TypedDict):
    level: int


class SyncError(TypedDict):
    error: str
    retry: NotRequired[int | None]


def sync(name, interactive) -> Imported | SyncError:
    try:
        path = build_path(name)
        character = download(name, settings_path(), path.parent / "oauth.bin", interactive=interactive)
        import_character(character, path)
        return {"level": character["level"]}
    except ApiError as error:
        return {"error": str(error), "retry": error.retry_after}
    except (OSError, ValueError, RuntimeError, ET.ParseError):
        return {"error": "PoB2 import failed."}


class Refresh(Enum):
    AUTOMATIC = auto()
    INTERACTIVE = auto()


class LiveGear:
    def __init__(self, name, client_log, run):
        self.name = name
        self.log = ClientLog(name, client_log)
        self.run = run
        self.pool = ThreadPoolExecutor(max_workers=2)
        self.state = LiveState()
        self.log_error = False
        self.synced_level = None
        self.error = None
        self.reading = self.syncing = None
        self.next_read = self.next_sync = 0
        self.pending = Refresh.INTERACTIVE
        self.paused = False

    def close(self):
        self.pool.shutdown(wait=False, cancel_futures=True)

    def refresh(self):
        self.pending = Refresh.INTERACTIVE
        self.error = None

    @property
    def ready(self):
        return self.synced_level is not None and not self.syncing and (not self.pending or bool(self.error))

    def _sync(self, request) -> Imported | SyncError:
        command = [sys.executable, "-B", Path(__file__).resolve()]
        payload = json.dumps([self.name, request is Refresh.INTERACTIVE]).encode()
        result = self.run(command, input=payload, timeout=180)
        if result.returncode:
            raise ValueError("Import failed")
        return json.loads(result.stdout)

    def tick(self, now):
        if self.reading and self.reading.done():
            try:
                event = self.reading.result()
                self.log_error = False
                if event:
                    self.state = event
                    if self.next_read and not self.paused:
                        self.pending = self.pending or Refresh.AUTOMATIC
            except OSError:
                self.log_error = True
            self.reading = None
            self.next_read = now + (10 if self.log_error else 1)
        if not self.reading and now >= self.next_read:
            self.reading = self.pool.submit(self.log.poll)

        if self.syncing and self.syncing.done():
            try:
                result = self.syncing.result()
            except (OSError, ValueError, subprocess.TimeoutExpired):
                result = {"error": "Sync failed. Click Refresh."}
            self.syncing = None
            self.error = result.get("error")
            self.paused = result.get("retry", 0) is None
            if not self.error:
                self.synced_level = result["level"]
            elif self.paused and self.pending is Refresh.AUTOMATIC:
                self.pending = None
            elif result.get("retry"):
                self.next_sync = max(self.next_sync, now + result["retry"])
                self.pending = self.pending or Refresh.AUTOMATIC
        if self.pending and not self.syncing and now >= self.next_sync:
            self.syncing = self.pool.submit(self._sync, self.pending)
            self.pending = None
            self.next_sync = now + 10
        if self.synced_level and self.synced_level > (self.state.level or 0):
            self.state = replace(self.state, level=self.synced_level)

    def labels(self):
        def zone(area):
            return f"{area.name} ({area.level})" if area else "?"

        if self.syncing:
            status = "Refreshing…"
        elif self.error:
            status = ("Stale · " if self.synced_level else "") + self.error
        elif self.pending:
            status = "Refresh queued"
        elif self.state.level != self.synced_level:
            status = f"Gear from level {self.synced_level}"
        else:
            status = "Live"
        character = f"{self.name} · Level {self.state.level or '?'} · {status}"
        areas = f"Zone {zone(self.state.zone)}   ·   Stage {zone(self.state.stage)}"
        return character, "Client.txt unavailable · manual refresh only" if self.log_error else areas


if __name__ == "__main__":
    print(json.dumps(sync(*json.load(sys.stdin))))
