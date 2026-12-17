"""Local, opt-in progression evidence for one confirmed character and game PID."""

from datetime import datetime
from functools import cache
import os
from pathlib import Path
import re
from time import monotonic, time
from typing import NamedTuple

from pob import engine_path


WINDOW = 256 * 1024
LIFETIME = 30 * 60
STAGES = ("early", "mid", "transition", "maps", "endgame", "pinnacle")
HUBS = {
    "CurrentTown", "PersonalHideout", "GuildHideout__", "Abyss_Hub", "MapLeaguePortal",
    "MapVoidReliquary", "Conquerors_Endgame_Recruit", "G2_13", "G3_10", "G3_10_Airlock", "G4_4_3",
}
HUB_PREFIXES = ("MapHideout", "PlayerAtlasHideout", "Conquerors_TownMap", "Sanctum_", "IncursionHub")
CAMPAIGN = re.compile(r"G[1-6]_[0-9][A-Za-z0-9_]*|Conquerors_.*|ExpeditionSubArea_Kalguur_Act[1-4]|Abyss_Intro")


def _level_stage(level):
    if type(level) is int and 1 <= level <= 100:
        for ceiling, stage in zip((31, 53, 64, 84, 100), STAGES):
            if level <= ceiling:
                return stage


def choose_stage(override, state: dict, fallback, saved_level) -> tuple[str | None, str]:
    """Resolve a copy's stage using the last worker snapshot, without reading the log."""
    if override in STAGES and not state.get("reset"):
        return override, "override"
    if not state.get("reset") and not state.get("unavailable"):
        age = state.get("age")
        if state.get("stage") in STAGES and (age is None or 0 <= age < LIFETIME):
            return state["stage"], "area"
        if stage := _level_stage(state.get("level")):
            return stage, "live_level"
    if fallback in STAGES:
        return fallback, "fallback"
    if stage := _level_stage(saved_level):
        return stage, "saved_level"
    return None, "unknown"


def _classify(area, fields):
    if area in ("CharacterSelect", "G_login"):
        return "reset"
    if (fields["isHideout"] == "true" or area.endswith(("_WorldMap", "_town"))
            or area.startswith(HUB_PREFIXES) or area in HUBS):
        return "hold"
    if '"pinnacle_boss"' in fields["tags"]:
        return "pinnacle"
    act = int(fields["act"])
    if fields["isMap"] == "true" or act == 10:
        return "map"
    if 1 <= act <= 6 and CAMPAIGN.fullmatch(area):
        return STAGES[(act - 1) // 2]
    return None


@cache
def _registry():
    """Index only the pinned generated Lua data, without executing it."""
    data = (engine_path() / "src/Data/WorldAreas.lua").read_text(encoding="utf-8")
    areas = {}
    for area, body in re.findall(r'^worldAreas\["(\w+)"\] = \{\n(.*?)^\}', data, re.M | re.S):
        fields = dict(re.findall(r"^\t(act|isMap|isHideout|tags) = (.*),$", body, re.M))
        areas[area] = _classify(area, fields)
    return areas


def _open_shared(path, flags):
    if os.name != "nt":
        return os.open(path, flags)
    import ctypes as c
    from ctypes import wintypes as w
    import msvcrt

    kernel = c.WinDLL("kernel32", use_last_error=True)
    create = kernel.CreateFileW
    create.argtypes = [w.LPCWSTR, w.DWORD, w.DWORD, w.LPVOID, w.DWORD, w.DWORD, w.HANDLE]
    create.restype = w.HANDLE
    # GENERIC_READ, FILE_SHARE_READ | FILE_SHARE_WRITE | FILE_SHARE_DELETE, OPEN_EXISTING.
    handle = create(path, 0x80000000, 7, None, 3, 0, None)
    if handle == w.HANDLE(-1).value:
        raise c.WinError(c.get_last_error())
    try:
        return msvcrt.open_osfhandle(handle, os.O_RDONLY | os.O_BINARY)
    except OSError:
        kernel.CloseHandle(w.HANDLE(handle))
        raise


STAMP = rb"(\d{4}/\d\d/\d\d \d\d:\d\d:\d\d) "
OPENING = re.compile(STAMP + rb" *\*{5} LOG FILE OPENING \*{5}")
RECORD = re.compile(STAMP + rb"\d+ [a-fA-F0-9]+ \[(DEBUG|INFO) Client (\d+)\] (.*)")
AREA = re.compile(rb'Generating level (\d+) area "([A-Za-z0-9_]+)" with seed \d+')


class _Event(NamedTuple):
    stamp: bytes
    level: int | None = None
    area: str | None = None
    high_map: bool = False
    reset: bool = False


def _checkpoint(stream, size):
    # Detect truncation followed by regrowth between polls. Keep no log text.
    length = min(size, 128)
    stream.seek(size - length)
    return hash(stream.read(length))


class Tracker:
    """Poll on a single worker. Discard this binding on a switch, PID change or reset."""

    def __init__(self, path: Path, name: str, classes: tuple[str, ...], pid: int):
        self.path = path
        self.pid = str(pid).encode("ascii")
        self.classes = classes
        self.named_level = re.compile(
            rb": " + re.escape(name.encode()) + rb" \(([^()\r\n]+)\) is now level 0*(\d{1,3})")
        self.file_id = None
        self.checkpoint = None
        self.offset = self.size = 0
        self.skip_line = False
        self.last_stamp = None
        self.reset = False
        self.retry_at = 0
        self.delay = 1
        self._clear()

    def _clear(self):
        self.level = self.level_at = None
        self.area = self.area_at = None
        self.stage = self.combat_at = None

    def _parse(self, line) -> _Event | None:
        if opening := OPENING.fullmatch(line):
            return _Event(opening[1], reset=True)
        match = RECORD.fullmatch(line)
        if not match or match[3] != self.pid:
            return None
        payload = match[4]
        if match[2] == b"DEBUG":
            if found := AREA.fullmatch(payload):
                digits = found[1].lstrip(b"0") or b"0"
                return _Event(match[1], area=found[2].decode("ascii"),
                              high_map=len(digits) > 2 or int(digits) >= 79)
            return None
        if payload.startswith(b"Abnormal disconnect: "):
            return _Event(match[1], reset=True)
        found = self.named_level.fullmatch(payload)
        if not found or not 1 <= (level := int(found[2])) <= 100:
            return None
        try:
            label = found[1].decode()
        except UnicodeDecodeError:
            return None
        return _Event(match[1], level=level, reset=label not in self.classes)

    def _apply(self, event, now, wall, bootstrap):
        try:
            stamp = datetime.strptime(event.stamp.decode(), "%Y/%m/%d %H:%M:%S").timestamp()
        except (OSError, ValueError, OverflowError):
            return
        if stamp > wall or (self.last_stamp is not None and stamp < self.last_stamp):
            return
        age = wall - stamp
        if bootstrap and age > LIFETIME:
            return
        self.last_stamp = stamp
        areas = _registry() if event.area else {}
        kind = areas.get(event.area)
        regression = event.level is not None and self.level is not None and event.level < self.level
        if event.reset or regression or kind == "reset":
            self._clear()
            self.reset = not bootstrap
        elif event.level is not None:
            self.level, self.level_at = event.level, now - age
        else:
            self.area = event.area if event.area in areas else None
            self.area_at = now - age if self.area else None
            if kind == "map":
                kind = "endgame" if event.high_map else "maps"
            if kind != "hold":
                self.stage = kind
                self.combat_at = now - age if kind else None

    def _read(self, stream):
        stat = os.fstat(stream.fileno())
        file_id = stat.st_dev, stat.st_ino
        bootstrap = self.file_id is None
        if bootstrap:
            self.offset = max(0, stat.st_size - WINDOW)
            if self.offset:
                stream.seek(self.offset - 1)
                self.skip_line = stream.read(1) != b"\n"
        elif (file_id != self.file_id or stat.st_size < self.size
              or _checkpoint(stream, self.size) != self.checkpoint):
            self._clear()
            self.reset = True
            return

        stream.seek(self.offset)
        now, wall = monotonic(), time()
        while self.offset < stat.st_size and not self.reset:
            line = stream.readline(min(WINDOW, stat.st_size - self.offset))
            if not line.endswith(b"\n"):
                # Leave incomplete bytes on disk for the next poll, including split UTF-8.
                if len(line) < WINDOW:
                    break
                self.skip_line = True
            elif self.skip_line:
                self.skip_line = False
            elif event := self._parse(line[:-1].removesuffix(b"\r")):
                self._apply(event, now, wall, bootstrap)
            self.offset += len(line)
        self.checkpoint = _checkpoint(stream, stat.st_size)
        self.file_id, self.size = file_id, stat.st_size

    def poll(self) -> dict:
        now = monotonic()
        if not self.reset and now >= self.retry_at:
            try:
                with open(self.path, "rb", opener=_open_shared) as stream:
                    self._read(stream)
            except (OSError, ValueError):
                self._clear()
                self.retry_at = now + self.delay
                self.delay = min(60, self.delay * 2)
            else:
                self.retry_at = 0
                self.delay = 1
        now = monotonic()
        if self.combat_at is not None and now - self.combat_at >= LIFETIME:
            self.stage = self.combat_at = None
        if self.area_at is not None and now - self.area_at >= LIFETIME:
            self.area = self.area_at = None
        observed = self.combat_at if self.combat_at is not None else self.level_at
        if observed is None:
            observed = self.area_at
        return dict(level=self.level, area=self.area, stage=self.stage,
                    age=None if observed is None else int(now - observed),
                    reset=self.reset, unavailable=bool(self.retry_at))
