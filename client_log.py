from dataclasses import dataclass, replace
import os
from pathlib import Path
import re
import winreg


@dataclass(frozen=True)
class Zone:
    name: str
    level: int


@dataclass(frozen=True)
class LiveState:
    zone: Zone | None = None
    stage: Zone | None = None
    level: int | None = None


PREFIX = rb"\d{4}/\d\d/\d\d \d\d:\d\d:\d\d \d+ [a-fA-F0-9]+ "
AREA = re.compile(PREFIX + rb'\[DEBUG Client \d+\] Generating level (\d{1,3}) area "(\w+)" with seed \d+')
LEVEL = re.compile(PREFIX + rb"\[INFO Client \d+\] : ([\w\x80-\xff]+) \([a-zA-Z '-]+\) is now level (\d{1,3})")


def discover_log(steam_roots, installs):
    paths = list(installs)
    for root in steam_roots:
        libraries = [root]
        try:
            data = (root / "steamapps/libraryfolders.vdf").read_text(encoding="utf-8")
            libraries.extend(Path(p.replace("\\\\", "\\")) for p in re.findall(r'"path"\s+"([^"]+)"', data))
        except (OSError, UnicodeError):
            pass
        paths.extend(lib / "steamapps/common/Path of Exile 2" for lib in libraries)
    logs = (path / "logs/Client.txt" for path in paths)
    return max((p for p in logs if p.is_file()), key=lambda p: p.stat().st_mtime, default=None)


def find_log():
    roots = {Path(os.environ[key]) for key in ("ProgramFiles", "ProgramFiles(x86)") if key in os.environ}
    steam = {root / "Steam" for root in roots}
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam") as key:
            steam.add(Path(winreg.QueryValueEx(key, "SteamPath")[0]))
    except OSError:
        pass
    return discover_log(steam, [root / "Grinding Gear Games/Path of Exile 2" for root in roots])


class ClientLog:
    def __init__(self, name, path=None):
        self.name = name.casefold()
        self.path = path
        self.file_id = None
        self.offset = 0
        self.state = LiveState()

    def poll(self):
        """Return the latest state once per batch of new events, even on same-zone reentry."""
        path = self.path or find_log()
        if not path:
            raise FileNotFoundError("PoE2 Client.txt not found")
        changed = False
        with path.open("rb") as stream:
            stat = os.fstat(stream.fileno())
            if stat.st_ino != self.file_id or stat.st_size < self.offset:
                self.file_id = stat.st_ino
                self.offset = 0
            start = max(self.offset, stat.st_size - 512 * 1024)
            stream.seek(start)
            if start > self.offset:
                stream.readline()
            for line in stream:
                if not line.endswith(b"\n"):
                    break
                self.offset = stream.tell()
                record = line.rstrip(b"\r\n")
                if match := AREA.fullmatch(record):
                    zone = Zone(match[2].decode("ascii"), int(match[1]))
                    safe = "town" in zone.name.lower() or "hideout" in zone.name.lower()
                    self.state = replace(self.state, zone=zone, stage=self.state.stage if safe else zone)
                elif match := LEVEL.fullmatch(record):
                    level = int(match[2])
                    if match[1].decode("utf-8", "replace").casefold() != self.name:
                        continue
                    if not (self.state.level or 0) < level <= 100:
                        continue
                    self.state = replace(self.state, level=level)
                else:
                    continue
                changed = True
        self.path = path
        return self.state if changed else None
