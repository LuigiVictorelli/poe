"""Install and check the shared headless Path of Building 2 engine."""

import os
import subprocess
import tempfile
from pathlib import Path

VERSION = "v0.26.0"
PIN = "3d6df1a6600976d50131baa5698e606f31e51db5"
URL = "https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2.git"


def check_engine(path):
    if not (path / ".git").is_dir():
        raise ValueError(f"Expected a PoB2 checkout at {path}. Run python pob.py to install it.")
    for name in ("runtime/lua51.dll", "src/HeadlessWrapper.lua"):
        if not (path / name).is_file():
            raise ValueError(f"Incomplete PoB2 checkout. Missing {path / name}.")
    flags = subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=path, text=True, creationflags=flags).strip()
    if head != PIN or subprocess.check_output(
        ["git", "--no-optional-locks", "status", "--porcelain"], cwd=path, creationflags=flags
    ):
        raise ValueError(f"Expected a clean PoB2 checkout at {PIN} in {path}.")


def engine_path(*, install=False):
    path = Path(os.getenv("LOCALAPPDATA", "")) / "poe" / "PoB2" / VERSION
    if not path.is_absolute() or path.resolve() != path or any((p / ".git").exists() for p in path.parents):
        raise ValueError(f"PoB2 needs a local directory outside Git checkouts without links. Check {path}.")
    try:
        if install and not os.path.lexists(path):
            path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.TemporaryDirectory(dir=path.parent) as folder:
                clone = Path(folder) / VERSION
                subprocess.run(["git", "clone", "--depth", "1", "--branch", VERSION, URL, clone], check=True)
                check_engine(clone)
                clone.rename(path)
        else:
            check_engine(path)
    except FileNotFoundError as exc:
        raise ValueError("Install Git for Windows and run python pob.py.") from exc
    except subprocess.CalledProcessError as exc:
        raise ValueError(f"Git failed to set up or check PoB2 at {path}.") from exc
    return path


if __name__ == "__main__":
    try:
        print(f"PoB2 {PIN} | {engine_path(install=True)}")
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
