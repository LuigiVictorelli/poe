"""Create a shortcut that starts Gear Check with your build and without a console."""

import argparse
import os
from pathlib import Path
import subprocess
import sys
import xml.etree.ElementTree as ET

from compare import read_build

ROOT = Path(__file__).resolve().parent
SAVE = """$ErrorActionPreference = 'Stop'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
$folder = if ($env:GEAR_FOLDER) { $env:GEAR_FOLDER } else { [Environment]::GetFolderPath('Desktop') }
$link = (New-Object -ComObject WScript.Shell).CreateShortcut((Join-Path $folder 'Gear Check.lnk'))
$link.TargetPath = $env:GEAR_TARGET
$link.Arguments = $env:GEAR_ARGUMENTS
$link.WorkingDirectory = $env:GEAR_ROOT
$link.IconLocation = (Join-Path $env:GEAR_ROOT 'assets\\icon.ico') + ',0'
$link.Description = 'Compare PoE2 items with your saved build'
$link.Save()
$link.FullName
"""


def install(build, folder=None):
    """Write the shortcut to the folder, or to the desktop, and return its path."""
    build = Path(build).resolve()
    read_build(build)
    target = Path(sys.executable).with_name("pythonw.exe")
    if not target.is_file():
        raise OSError(f"{target} is missing. Install Python from python.org.")
    env = {**os.environ, "GEAR_TARGET": str(target), "GEAR_ROOT": str(ROOT),
           "GEAR_ARGUMENTS": f'"{ROOT / "overlay.py"}" "{build}"',
           "GEAR_FOLDER": str(Path(folder).resolve()) if folder else ""}
    result = subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", SAVE],
                            env=env, capture_output=True, encoding="utf-8")
    if result.returncode:
        raise OSError(result.stderr.strip() or "Cannot save the shortcut")
    return Path(result.stdout.strip())


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, nargs="?", default=ROOT / "builds/UigBot-Stormweaver.xml",
                        help="saved PoB2 XML or export code (default: builds/UigBot-Stormweaver.xml)")
    parser.add_argument("--output", type=Path, help="existing folder for the shortcut instead of the desktop")
    args = parser.parse_args()
    try:
        print(install(args.build, args.output))
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
