"""Check Stormweaver equipment verdicts and compare each swap with stock PoB2."""

import argparse
import json
import math
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from concurrent.futures import ThreadPoolExecutor
from contextlib import ExitStack, chdir
from difflib import unified_diff
from pathlib import Path

from compare import ROOT, _call_comparison, _check_lua, _load_script
from pob import PIN, engine_path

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
    try:
        engine = engine_path()
    except (OSError, ValueError) as exc:
        raise SystemExit(str(exc))
    character = ET.parse(build).find("Build")
    if character is None or (character.get("level"), character.get("ascendClassName")) != ("34", "Stormweaver"):
        raise SystemExit("Expected a level 34 Stormweaver XML build.")
    print(f"PoB2 {PIN} | {engine} | level 34 Stormweaver | {build.as_posix()}")
    return engine


class SwapCase:
    def __init__(self, title, build, item_path, slot, verdict, *requirements):
        self.title = title
        self.build = build
        self.item_path = item_path
        self.slot = slot
        self.verdict = verdict
        self.requirements = requirements
        self.xml = build.read_bytes()
        self.item = item_path.read_bytes()

    def command(self, flag):
        return ["compare.py", self.build.as_posix(), self.item_path.as_posix(), flag]


def stock_swaps(cases, engine=None):
    engine = engine or engine_path()
    with chdir(engine / "src"), ExitStack() as stack:
        lua, state = _load_script(stack, engine / "runtime", ROOT / "stock_tooltip.lua")
        _check_lua(lua, state, lua.lua_pcall(state, 0, 1, 0))
        results = []
        for case in cases:
            lua.lua_pushvalue(state, 1)
            results.append(_call_comparison(lua, state, case.xml.decode("utf-8-sig"), case.item.decode().strip()))
            lua.lua_settop(state, 1)
        return results


def stock_swaps_subprocess(cases, engine):
    payload = json.dumps(dict(engine=str(engine), cases=[[str(case.build), str(case.item_path)] for case in cases])).encode("utf-8")
    output = subprocess.check_output(
        [sys.executable, "-B", str(Path(__file__).resolve()), "--stock"],
        input=payload,
    )
    return json.loads(output)


def worker_swaps(cases, worker_cls):
    def cli(case, flag):
        command = [sys.executable, *case.command(flag)]
        result = worker.run(command, timeout=60)
        if result.returncode:
            message = result.stderr.decode("utf-8", "replace").strip()
            raise SystemExit(message or f"compare.py exited with code {result.returncode}")
        return result.stdout.decode("utf-8").replace("\r\n", "\n")

    with worker_cls() as worker:
        return [(cli(case, "--tooltip"), json.loads(cli(case, "--json"))) for case in cases]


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


def check_swap(case, stock, output, data):
    slot, verdict = case.slot, case.verdict
    print(case.title)
    print("python", *case.command("--tooltip"), flush=True)
    print(output, end="")
    table, separator, tooltip = output.partition("\nPoB2 tooltip\n")
    expected = [line for entry in stock["tooltip"] for line in entry.splitlines() if line]
    if not separator or tooltip.splitlines() != expected:
        diff = unified_diff(expected, tooltip.splitlines(), "PoB2", "CLI", lineterm="")
        raise SystemExit("Tooltip mismatch\n" + "\n".join(diff))

    rows = [" ".join(line.split()) for line in table.splitlines()]
    print("python", *case.command("--json"), flush=True)
    swap, = data["comparisons"]
    if data["tooltip"] != expected or swap["slot"] != slot or data.get("ascendancy") != "Stormweaver":
        raise SystemExit(f"Expected the stock Stormweaver {slot} comparison in JSON.")
    if swap["verdict"] != verdict:
        raise SystemExit(f"Expected {verdict}, got {swap['verdict']}: {swap['reason']}")
    if f"{verdict.upper()} | {swap['reason']}" not in rows:
        raise SystemExit("CLI verdict or reason differs from JSON.")
    check_numbers(swap, stock, rows)
    if verdict == "unusable":
        check_unusable(swap, case.requirements)
    else:
        check_belt(swap, rows, expected)
    if case.build.read_bytes() != case.xml or case.item_path.read_bytes() != case.item:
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


def verify(build, engine=None):
    xml = build.read_bytes()
    mod = b"66% increased Mana Regeneration Rate"
    if xml.count(mod) != 1:
        raise SystemExit("Expected one staff mana regeneration modifier.")
    strength = b"+12 to Strength"
    if xml.count(strength) != 1:
        raise SystemExit("Expected one Strength modifier on Onslaught Tether.")
    with tempfile.TemporaryDirectory() as folder:
        variant = Path(folder) / "without-staff-regen.xml"
        variant.write_bytes(xml.replace(mod, b""))
        dex_belt = Path(folder) / "freezing-mark.xml"
        dex_belt.write_bytes(xml.replace(strength, b"+21 to Dexterity"))
        saved_belt = SwapCase("Saved build", build, BELT, "Belt", "upgrade")
        cases = [
            SwapCase("Armour above the character's level and Dexterity", build, ARMOUR, "Body Armour", "unusable",
                     "level 63 (have 34)", "Dexterity 54 (have 7)"),
            saved_belt,
            SwapCase("Same build without the staff mana regeneration modifier", variant, BELT, "Belt", "downgrade"),
            SwapCase("Replacing the belt drops Dexterity below Freezing Mark's requirement", dex_belt, BELT,
                     "Belt", "unusable", "Freezing Mark requires Dexterity 28 (have 7)",
                     "Support Gems require Dexterity 15 (have 7)"),
        ]

        from workers import CompareWorker

        with ThreadPoolExecutor(max_workers=3) as pool:
            stock = pool.submit(stock_swaps_subprocess, cases, engine or engine_path())
            worker = pool.submit(worker_swaps, cases, CompareWorker)
            cold = pool.submit(subprocess.check_output, [sys.executable, *saved_belt.command("--json")])

        swaps = []
        for case, expected, (output, data) in zip(cases, stock.result(), worker.result(), strict=True):
            if case is saved_belt and json.loads(cold.result()) != data:
                raise SystemExit("Standalone and worker JSON differ for the saved belt.")
            swaps.append(check_swap(case, expected, output, data))
        _, saved, reduced, _ = swaps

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
    parser.add_argument("--stock", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.stock:
        request = json.loads(sys.stdin.buffer.read())
        cases = [SwapCase("", Path(build), Path(item), "", "") for build, item in request["cases"]]
        sys.stdout.buffer.write(json.dumps(stock_swaps(cases, Path(request["engine"]))).encode("utf-8"))
        sys.exit(0)
    engine = doctor(args.build)
    if not args.doctor:
        verify(args.build, engine)
