"""Compare a copied Path of Exile 2 item with a saved Path of Building 2 build."""

import argparse
import base64
import ctypes
import json
import os
import sys
import xml.etree.ElementTree as ET
import zlib
from contextlib import chdir
from pathlib import Path

ROOT = Path(__file__).resolve().parent
ELEMENTS = ("FireResist", "ColdResist", "LightningResist")
RESISTS = (*ELEMENTS, "ChaosResist")
DPS = {
    "FullDPS": "Full DPS",
    "MinionCombinedDPS": "Minion combined DPS",
    "MinionTotalDPS": "Minion hit DPS",
    "CombinedDPS": "Combined DPS",
    "TotalDPS": "Hit DPS",
}


def read_build(path):
    xml = path.read_text(encoding="utf-8-sig").strip()
    if not xml.startswith("<"):
        try:
            code = "".join(xml.split()) + "==="
            xml = zlib.decompress(base64.urlsafe_b64decode(code)).decode("utf-8-sig")
        except (ValueError, zlib.error) as exc:
            raise ValueError("Expected a PoB2 XML build or a file containing its export code.") from exc
    tree = ET.fromstring(xml)
    if tree.tag != "PathOfBuilding2" or tree.find("Build") is None:
        raise ValueError("Expected a saved Path of Building 2 build.")
    return xml


def read_item(path):
    if path:
        item = path.read_text(encoding="utf-8-sig")
    elif sys.stdin.isatty():
        print("Paste the Ctrl+C item text, then enter a blank line.", file=sys.stderr)
        lines = []
        for line in sys.stdin:
            if not line.strip():
                if lines:
                    break
                continue
            lines.append(line)
        item = "".join(lines)
    else:
        item = sys.stdin.buffer.read().decode("utf-8-sig")
    if not item.strip():
        raise ValueError("No item supplied. Copy an item with Ctrl+C first.")
    return item.strip()


def run_pob(xml, item, *, script=ROOT / "compare.lua"):
    runtime = ROOT / ".pob" / "runtime"
    if not (runtime / "lua51.dll").is_file():
        raise ValueError("PoB2 runtime missing. Run setup first.")
    with os.add_dll_directory(str(runtime)), chdir(ROOT / ".pob" / "src"):
        lua = ctypes.CDLL(str(runtime / "lua51.dll"))
        lua.luaL_newstate.restype = ctypes.c_void_p
        lua.lua_tolstring.restype = ctypes.c_char_p
        state = ctypes.c_void_p(lua.luaL_newstate())
        if not state:
            raise RuntimeError("Could not create a Lua state.")
        try:
            lua.luaL_openlibs(state)
            status = lua.luaL_loadstring(state, script.read_bytes())
            if status == 0:
                for value in (xml, item):
                    data = value.encode("utf-8")
                    lua.lua_pushlstring(state, data, ctypes.c_size_t(len(data)))
                status = lua.lua_pcall(state, 2, 1, 0)
            result = lua.lua_tolstring(state, -1, None)
            if status:
                message = result.decode("utf-8", "replace") if result else "Unknown Lua error"
                raise RuntimeError(f"PoB2 failed. {message}")
            return json.loads(result)
        finally:
            lua.lua_close(state)


def dps_key(before, after):
    return next((key for key in DPS if key in before and key in after), None)


def verdict(before, after):
    def capped(stats):
        return {key for key in ELEMENTS if stats["Missing" + key] == 0}

    old, new = capped(before), capped(after)
    if old != new:
        lost = [key.removesuffix("Resist") for key in ELEMENTS if key in old - new]
        gained = [key.removesuffix("Resist") for key in ELEMENTS if key in new - old]
        reasons = []
        if lost:
            reasons.append("Below the resistance cap for " + ", ".join(lost))
        if gained:
            reasons.append("Reached the resistance cap for " + ", ".join(gained))
        return ("downgrade" if lost else "upgrade"), ". ".join(reasons)

    key = dps_key(before, after)
    for stat in (key, "TotalEHP"):
        if before.get(stat) is None or after.get(stat) is None:
            continue
        start, end = before[stat], after[stat]
        if abs(end - start) <= 0.001:
            continue
        if stat == "TotalEHP":
            change = f"{end - start:+,.0f} Effective Hit Pool"
        else:
            change = f"{end - start:+,.1f} {DPS[stat]}"
        if start and end:
            change += f" ({end / start - 1:+.1%})"
        return ("upgrade" if end > start else "downgrade"), change

    for name, keys in [("Life + ES", ("Life", "EnergyShield")), ("Total resistances", RESISTS)]:
        diff = sum(after[k] - before[k] for k in keys)
        if diff > 0.001:
            return "upgrade", f"{name} increased"
        if diff < -0.001:
            return "downgrade", f"{name} decreased"
    return "unchanged", "No change in the ranked totals"


def show(result, tooltip):
    print(f"{result['item']}  |  Selected skill: {result['skill']}")
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
    for swap in result["comparisons"]:
        before, after = swap["before"], swap["after"]
        print(f"\n{swap['slot']}  |  Replaces {swap['replaced'] or 'empty slot'}")
        print(f"{swap['verdict'].upper()}  |  {swap['reason']}")
        print(f"{'Stat':<21} {'Before':>13} {'After':>13} {'Change':>13}")
        rows = {k: name for k, name in DPS.items() if k in before and k in after}
        if before.get("TotalEHP") is not None and after.get("TotalEHP") is not None:
            rows["TotalEHP"] = "Effective Hit Pool"
        rows.update(Life="Life", EnergyShield="Energy shield")
        rows.update({k: k.removesuffix("Resist") + " resistance" for k in RESISTS})
        for key, label in rows.items():
            old, new = before[key], after[key]
            places = 1 if key in DPS else 0
            unit = "%" if key in RESISTS else ""
            values = (f"{old:,.{places}f}{unit}", f"{new:,.{places}f}{unit}",
                      f"{new-old:+,.{places}f}{unit}")
            print(f"{label:<21} {values[0]:>13} {values[1]:>13} {values[2]:>13}")
    if tooltip:
        print("\nPoB2 tooltip", *result["tooltip"], sep="\n")
    else:
        for line in result["tooltip"]:
            if "not supported" in line.lower():
                print(f"Warning: {line}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, metavar="BUILD", help="PoB2 XML or export code file")
    parser.add_argument("item", type=Path, metavar="ITEM", nargs="?", help="UTF-8 item file (default: stdin)")
    parser.add_argument("--json", action="store_true", help="print JSON including the tooltip")
    parser.add_argument("--tooltip", action="store_true", help="also show the complete PoB2 tooltip")
    args = parser.parse_intermixed_args()
    try:
        result = run_pob(read_build(args.build), read_item(args.item))
        for swap in result["comparisons"]:
            swap["dps_key"] = dps_key(swap["before"], swap["after"])
            swap["verdict"], swap["reason"] = verdict(swap["before"], swap["after"])
        if args.json:
            print(json.dumps(result, indent=2))
        else:
            show(result, args.tooltip)
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        parser.error(str(exc))


if __name__ == "__main__":
    main()
