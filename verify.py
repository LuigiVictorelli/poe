"""Check Stormweaver equipment verdicts and compare each swap with stock PoB2."""

import argparse
import json
import math
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from difflib import unified_diff
from pathlib import Path

from compare import ROOT, run_pob

PIN = "3d6df1a6600976d50131baa5698e606f31e51db5"
BELT = Path("fixtures/belt.txt")
ARMOUR = Path("fixtures/armour.txt")
ROWS = {
    "CombinedDPS": ("Combined DPS", 1),
    "TotalDPS": ("Hit DPS", 1),
    "TotalEHP": ("Effective Hit Pool", 0),
    "Life": ("Life", 0),
    "EnergyShield": ("Energy shield", 0),
    "ManaRegenRecovery": ("Mana regen/s", 1),
    "ManaPerSecondCost": ("Mana cost/s", 3),
    "FireResist": ("Fire resistance", 0),
    "ColdResist": ("Cold resistance", 0),
    "LightningResist": ("Lightning resistance", 0),
    "ChaosResist": ("Chaos resistance", 0),
}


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


def cli(build, item, flag):
    args = ["compare.py", build.as_posix(), item.as_posix(), flag]
    print("python", *args, flush=True)
    return subprocess.check_output([sys.executable, *args], text=True, encoding="utf-8")


def check_numbers(swap, stock, rows):
    for side in ("before", "after"):
        for key, value in swap[side].items():
            if key not in stock[side] or not math.isclose(value, stock[side][key], rel_tol=1e-10):
                raise SystemExit(f"{side} {key}: CLI {value}, stock {stock[side].get(key)}")
    for key, (label, places) in ROWS.items():
        if key not in swap["before"] or key not in swap["after"]:
            raise SystemExit(f"Missing JSON stat: {key}")
        old, new = stock["before"][key], stock["after"][key]
        unit = "%" if key.endswith("Resist") else ""
        row = (f"{label} {old:,.{places}f}{unit} {new:,.{places}f}{unit} "
               f"{new-old:+,.{places}f}{unit}")
        if row not in rows:
            raise SystemExit(f"Missing stock values in CLI: {row}")


def check_swap(build, item_path, slot, verdict, *requirements):
    xml = build.read_bytes()
    item = item_path.read_bytes()
    output = cli(build, item_path, "--tooltip")
    print(output, end="")
    table, separator, tooltip = output.partition("\nPoB2 tooltip\n")
    stock = run_pob(xml.decode("utf-8-sig"), item.decode().strip(), script=ROOT / "stock_tooltip.lua")
    expected = [line for entry in stock["tooltip"] for line in entry.splitlines() if line]
    if not separator or tooltip.splitlines() != expected:
        diff = unified_diff(expected, tooltip.splitlines(), "PoB2", "CLI", lineterm="")
        raise SystemExit("Tooltip mismatch\n" + "\n".join(diff))

    rows = [" ".join(line.split()) for line in table.splitlines()]
    data = json.loads(cli(build, item_path, "--json"))
    swap, = data["comparisons"]
    if data["tooltip"] != expected or swap["slot"] != slot or data.get("ascendancy") != "Stormweaver":
        raise SystemExit(f"Expected the stock Stormweaver {slot} comparison in JSON.")
    if swap["verdict"] != verdict:
        raise SystemExit(f"Expected {verdict}, got {swap['verdict']}: {swap['reason']}")
    if f"{verdict.upper()} | {swap['reason']}" not in rows:
        raise SystemExit("CLI verdict or reason differs from JSON.")
    check_numbers(swap, stock, rows)
    if verdict == "unusable":
        check_unusable(swap, requirements)
    else:
        check_belt(swap, rows, expected)
    if build.read_bytes() != xml or item_path.read_bytes() != item:
        raise SystemExit("Input changed during verification.")
    print(f"PASS | {verdict} | {swap['reason']} | All {len(expected)} stock PoB2 tooltip lines and stats match")
    return swap


def check_belt(swap, rows, expected):
    verdict = swap["verdict"]
    reason = "+86 Effective Hit Pool (+14.1%)"
    if swap["unmet_requirements"] != []:
        raise SystemExit("Havoc Strap should be wearable.")
    if verdict == "upgrade" and swap["reason"] != reason:
        raise SystemExit(f"Expected the baseline EHP gain: {reason}")
    if verdict == "downgrade" and not ("Stormweaver" in swap["reason"] and "mana" in swap["reason"].lower()):
        raise SystemExit("Expected the Stormweaver mana tradeoff in the verdict.")
    for row in [
        "Havoc Strap, Plate Belt | Selected skill: Ember Fusillade",
        "Belt | Replaces Onslaught Tether, Plate Belt",
        "Effective Hit Pool 611 697 +86",
        "Life 544 580 +36",
    ]:
        if row not in rows:
            raise SystemExit(f"Missing CLI result: {row}")
    if reason not in expected or "+36 Total Life (+6.6%)" not in expected:
        raise SystemExit("Stock PoB2 did not confirm the expected EHP and life changes.")


def check_unusable(swap, requirements):
    if swap["after"]["TotalEHP"] <= swap["before"]["TotalEHP"]:
        raise SystemExit("Expected an effective hit pool gain despite the unmet requirements.")
    for requirement in requirements:
        if not any(requirement in message for message in swap["unmet_requirements"]):
            raise SystemExit(f"Missing requirement in JSON: {requirement}")
        if requirement not in swap["reason"]:
            raise SystemExit(f"Missing requirement in verdict: {requirement}")


def verify(build):
    xml = build.read_bytes()
    print("Armour above the character's level and Dexterity")
    check_swap(build, ARMOUR, "Body Armour", "unusable", "level 63 (have 34)", "Dexterity 54 (have 7)")
    mod = b"66% increased Mana Regeneration Rate"
    if xml.count(mod) != 1:
        raise SystemExit("Expected one staff mana regeneration modifier.")
    print("Saved build")
    saved = check_swap(build, BELT, "Belt", "upgrade")
    with tempfile.TemporaryDirectory() as folder:
        variant = Path(folder) / "without-staff-regen.xml"
        variant.write_bytes(xml.replace(mod, b""))
        print("Same build without the staff mana regeneration modifier")
        reduced = check_swap(variant, BELT, "Belt", "downgrade")

        strength = b"+12 to Strength"
        if xml.count(strength) != 1:
            raise SystemExit("Expected one Strength modifier on Onslaught Tether.")
        dex_belt = Path(folder) / "freezing-mark.xml"
        dex_belt.write_bytes(xml.replace(strength, b"+21 to Dexterity"))
        print("Replacing the belt drops Dexterity below Freezing Mark's requirement")
        check_swap(dex_belt, BELT, "Belt", "unusable",
                   "Freezing Mark requires Dexterity 28 (have 7)", "Support Gems require Dexterity 15 (have 7)")

    for side, regen in [("before", (38.4, 25.5)), ("after", (34.5, 22.9))]:
        original, variant = saved[side].copy(), reduced[side].copy()
        if (original.pop("ManaRegenRecovery"), variant.pop("ManaRegenRecovery")) != regen:
            raise SystemExit(f"Expected mana regeneration {side} the swap to be {regen}.")
        if original != variant or original["ManaPerSecondCost"] != 23.375:
            raise SystemExit(f"Expected the same {side} stats apart from mana regeneration.")
    print("PASS | Armour and skill requirements flagged | Belt upgrade then downgrade | Inputs unchanged")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", nargs="?", type=Path, default=Path("fixtures/stormweaver.xml"))
    parser.add_argument("--doctor", action="store_true", help="check prerequisites only")
    args = parser.parse_args()
    doctor(args.build)
    if not args.doctor:
        verify(args.build)
