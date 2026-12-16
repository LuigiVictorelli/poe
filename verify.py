"""Check the level 34 Stormweaver belt verdict against an unmodified PoB2 tooltip."""

import argparse
import subprocess
import sys
import xml.etree.ElementTree as ET
from difflib import unified_diff
from pathlib import Path

from compare import ROOT, run_pob

PIN = "3d6df1a6600976d50131baa5698e606f31e51db5"
BELT = Path("fixtures/belt.txt")


def doctor(build):
    if sys.platform != "win32" or sys.maxsize <= 2**32 or sys.version_info < (3, 11):
        raise SystemExit("Use 64-bit Python 3.11 or newer on Windows.")
    engine = ROOT / ".pob"
    if not (engine / "runtime/lua51.dll").is_file():
        raise SystemExit("Install PoB2 as described in README.md.")
    head = subprocess.check_output(["git", "rev-parse", "HEAD"], cwd=engine, text=True).strip()
    if head != PIN or subprocess.check_output(["git", "status", "--porcelain", "-uno"], cwd=engine):
        raise SystemExit(f"Expected a clean PoB2 checkout at {PIN}.")
    character = ET.parse(build).find("Build")
    if character is None or (character.get("level"), character.get("ascendClassName")) != ("34", "Stormweaver"):
        raise SystemExit("Expected a level 34 Stormweaver XML build.")
    print(f"PoB2 {head} | level 34 Stormweaver | {build.as_posix()}")


def verify(build):
    xml = build.read_bytes()
    item = BELT.read_bytes()
    args = ["compare.py", build.as_posix(), BELT.as_posix(), "--tooltip"]
    print("python", *args, flush=True)
    output = subprocess.check_output([sys.executable, *args], text=True, encoding="utf-8")
    print(output, end="")
    table, separator, tooltip = output.partition("\nPoB2 tooltip\n")
    stock = run_pob(xml.decode("utf-8-sig"), item.decode().strip(), script=ROOT / "stock_tooltip.lua")
    expected = [line for entry in stock for line in entry.splitlines() if line]
    if not separator or tooltip.splitlines() != expected:
        diff = unified_diff(expected, tooltip.splitlines(), "PoB2", "CLI", lineterm="")
        raise SystemExit("Tooltip mismatch\n" + "\n".join(diff))

    reason = "+86 Effective Hit Pool (+14.1%)"
    rows = [" ".join(line.split()) for line in table.splitlines()]
    for row in [
        "Havoc Strap, Plate Belt | Selected skill: Ember Fusillade",
        "Belt | Replaces Onslaught Tether, Plate Belt",
        f"UPGRADE | {reason}",
        "Effective Hit Pool 611 697 +86",
        "Life 544 580 +36",
    ]:
        if row not in rows:
            raise SystemExit(f"Missing CLI result: {row}")
    if reason not in expected or "+36 Total Life (+6.6%)" not in expected:
        raise SystemExit("Stock PoB2 did not confirm the expected EHP and life changes.")
    if build.read_bytes() != xml or BELT.read_bytes() != item:
        raise SystemExit("Input changed during verification.")
    print(f"PASS | Stock PoB2: {reason} | All {len(expected)} tooltip lines match | Inputs unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?", type=Path, default=Path("fixtures/stormweaver.xml"))
    parser.add_argument("--doctor", action="store_true", help="check prerequisites only")
    args = parser.parse_args()
    doctor(args.build)
    if not args.doctor:
        verify(args.build)
