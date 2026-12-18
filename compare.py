"""Compare a copied Path of Exile 2 item with a saved Path of Building 2 build."""

import argparse
import base64
import ctypes as c
import hashlib
import io
import json
import math
import os
import sys
import xml.etree.ElementTree as ET
import zlib
from contextlib import ExitStack, chdir, nullcontext, redirect_stderr, redirect_stdout
from pathlib import Path
from typing import NamedTuple

from pob import engine_path

ROOT = Path(__file__).resolve().parent
RESISTS = ("FireResist", "ColdResist", "LightningResist", "ChaosResist")
DPS = {
    "FullDPS": "Full DPS",
    "MinionCombinedDPS": "Minion combined DPS",
    "MinionTotalDPS": "Minion hit DPS",
    "CombinedDPS": "Combined DPS",
    "TotalDPS": "Hit DPS",
}
ROWS = [
    *((key, label, 1) for key, label in DPS.items()),
    ("TotalEHP", "Effective Hit Pool", 0),
    ("Life", "Life", 0),
    ("EnergyShield", "Energy shield", 0),
    ("ManaRegenRecovery", "Mana regen/s", 1),
    ("ManaPerSecondCost", "Mana cost/s", 3),
    *((key, key.removesuffix("Resist") + " resistance", 0) for key in RESISTS),
]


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


def read_item(path, stdin_bytes=None):
    if path:
        item = path.read_text(encoding="utf-8-sig")
    elif stdin_bytes is not None:
        item = stdin_bytes.decode("utf-8-sig")
    elif sys.stdin.isatty():
        print("Paste the Ctrl+C item text, then enter a blank line.", file=sys.__stderr__)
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


def _load_lua(runtime):
    lua = c.CDLL(str(runtime / "lua51.dll"))
    lua.luaL_newstate.argtypes = []
    lua.luaL_newstate.restype = c.c_void_p
    lua.luaL_openlibs.argtypes = [c.c_void_p]
    lua.luaL_openlibs.restype = None
    lua.luaL_loadstring.argtypes = [c.c_void_p, c.c_char_p]
    lua.luaL_loadstring.restype = c.c_int
    lua.lua_pushvalue.argtypes = [c.c_void_p, c.c_int]
    lua.lua_pushvalue.restype = None
    lua.lua_pushlstring.argtypes = [c.c_void_p, c.c_char_p, c.c_size_t]
    lua.lua_pushlstring.restype = None
    lua.lua_pcall.argtypes = [c.c_void_p, c.c_int, c.c_int, c.c_int]
    lua.lua_pcall.restype = c.c_int
    lua.lua_tolstring.argtypes = [c.c_void_p, c.c_int, c.POINTER(c.c_size_t)]
    lua.lua_tolstring.restype = c.c_char_p
    lua.lua_settop.argtypes = [c.c_void_p, c.c_int]
    lua.lua_settop.restype = None
    lua.lua_close.argtypes = [c.c_void_p]
    lua.lua_close.restype = None
    return lua


def _check_lua(lua, state, status):
    if status:
        error = lua.lua_tolstring(state, -1, None)
        message = error.decode("utf-8", "replace") if error else "Unknown Lua error"
        raise RuntimeError(f"PoB2 failed. {message}")


def _load_script(stack, runtime, script):
    stack.enter_context(os.add_dll_directory(str(runtime)))
    lua = _load_lua(runtime)
    state = lua.luaL_newstate()
    if not state:
        raise RuntimeError("Could not create a Lua state.")
    stack.callback(lua.lua_close, state)
    lua.luaL_openlibs(state)
    _check_lua(lua, state, lua.luaL_loadstring(state, script.read_bytes()))
    return lua, state


def _call_comparison(lua, state, *args):
    for value in args:
        data = value.encode("utf-8")
        lua.lua_pushlstring(state, data, len(data))
    _check_lua(lua, state, lua.lua_pcall(state, len(args), 1, 0))
    return json.loads(lua.lua_tolstring(state, -1, None))


def run_pob(xml, item, *, script=ROOT / "compare.lua", bootstrap=None):
    engine = engine_path()
    with chdir(engine / "src"), ExitStack() as stack:
        lua, state = _load_script(stack, engine / "runtime", bootstrap or script)
        if bootstrap:
            _check_lua(lua, state, lua.lua_pcall(state, 0, 0, 0))
            _check_lua(lua, state, lua.luaL_loadstring(state, script.read_bytes()))
        return _call_comparison(lua, state, xml, item)


def _requested_skill(selection, name):
    from build_profile import resolve_skill, skills_for_set

    skills = skills_for_set(selection, selection["weapon_set"])
    try:
        return resolve_skill(skills, name, main=True)
    except ValueError:
        return resolve_skill(skills, name)


class Engine:
    def __init__(self):
        self._state = None
        self._skill_xml = None
        self._saved_selection_data = None

    def __enter__(self):
        if self._state is not None:
            raise RuntimeError("Engine is already open.")
        engine = engine_path()
        self._src = engine / "src"
        with ExitStack() as stack:
            with chdir(self._src):
                lua, state = _load_script(stack, engine / "runtime", ROOT / "compare.lua")
                _check_lua(lua, state, lua.lua_pcall(state, 0, 1, 0))
            self._resources = stack.pop_all()
        self._lua, self._state = lua, state
        return self

    def __exit__(self, *exc):
        self.close()

    def close(self):
        if self._state is not None:
            self._state = None
            self._skill_xml = None
            self._saved_selection_data = None
            self._resources.close()

    def _saved_selection(self, xml):
        if self._skill_xml != xml:
            self._saved_selection_data = self._run(xml, "")
            self._skill_xml = xml
        return self._saved_selection_data

    def _run(self, *args):
        if self._state is None:
            raise RuntimeError("Engine is not open.")
        lua, state = self._lua, self._state
        with chdir(self._src):
            try:
                lua.lua_pushvalue(state, 1)
                return _call_comparison(lua, state, *args)
            finally:
                lua.lua_settop(state, 1)

    def run(self, xml, item, *, skill=None):
        xml = xml.replace("\r\n", "\n").strip()
        if skill is None:
            return self._run(xml, item)
        try:
            target = _requested_skill(self._saved_selection(xml), skill)
        except ValueError:
            if not item:
                raise
            return self._run(xml, item)
        if target["main"]:
            return self._run(xml, item)
        return self._run(xml, item, str(target["group"]), target["effect"])

    def compare(self, xml, item, *, skill=None):
        return score(self.run(xml, item, skill=skill))


def available(before, after, key):
    return all(stats.get(key) is not None and math.isfinite(stats[key]) for stats in (before, after))


def dps_key(before, after):
    return next((key for key in DPS if available(before, after, key)), None)


class Factor(NamedTuple):
    change: float = 0
    reason: str = ""


def relative_change(start, end):
    if abs(end - start) <= 0.001:
        return 0
    return (end - start) / max(abs(start), abs(end))


def stat_change(start, end, label, places=0):
    change = relative_change(start, end)
    if not change:
        return Factor()
    reason = f"{end - start:+,.{places}f} {label}"
    if start and end:
        reason += f" ({end / start - 1:+.1%})"
    return Factor(change, reason)


def hit_pool(before, after):
    if available(before, after, "TotalEHP"):
        return stat_change(before["TotalEHP"], after["TotalEHP"], "Effective Hit Pool")
    if available(before, after, "Life") and available(before, after, "EnergyShield"):
        old, new = (s["Life"] + s["EnergyShield"] for s in (before, after))
        change = relative_change(old, new)
        if change:
            return Factor(change, "Life + ES increased" if change > 0 else "Life + ES decreased")
    return Factor()


def resistance_gaps(before, after):
    keys = ["Missing" + k for k in RESISTS if available(before, after, "Missing" + k)]
    changes = {k: k.removeprefix("Missing").removesuffix("Resist") for k in keys if before[k] != after[k]}
    if not changes:
        return Factor()

    def rms_gap(stats):
        return math.sqrt(sum(stats[k] ** 2 for k in keys) / len(keys)) / 100

    change = rms_gap(before) - rms_gap(after)
    if len(changes) == 1:
        (key, element), = changes.items()
        if before[key] == 0:
            return Factor(change, "Below the resistance cap for " + element)
        if after[key] == 0:
            return Factor(change, "Reached the resistance cap for " + element)
    details = [f"{name} {before[k]:g}% to {after[k]:g}%" for k, name in changes.items()]
    return Factor(change, "Resistance shortfalls: " + ", ".join(details))


def mana_coverage(stats):
    cost, regen = stats.get("ManaPerSecondCost"), stats.get("ManaRegenRecovery")
    if cost is not None and cost > 0 and regen is not None:
        return regen >= cost


def rank(before, after, profile, unmet_requirements=()):
    key = dps_key(before, after)
    damage = stat_change(before[key], after[key], DPS[key], 1) if key else Factor()
    pool = hit_pool(before, after)
    gaps = resistance_gaps(before, after)
    factors = [f.reason for f in (damage, pool, gaps) if f.reason]
    mana_reason = None
    if profile == "Stormweaver":
        old, new = mana_coverage(before), mana_coverage(after)
        if old is not None and new is not None and old != new:
            coverage = "now covers" if new else "no longer covers"
            mana_reason = f"Stormweaver mana regen {coverage} the selected skill's mana cost per second"
            factors.insert(0, mana_reason)

    if unmet_requirements:
        return dict(dps_key=key, verdict="unusable", reason=". ".join(unmet_requirements), factors=factors)
    if mana_reason:
        return dict(dps_key=key, verdict="upgrade" if new else "downgrade", reason=mana_reason, factors=factors)

    strongest_gain = max(0, pool.change, gaps.change)
    strongest_loss = min(0, pool.change, gaps.change)
    defence = strongest_gain + strongest_loss
    score = damage.change + defence
    if math.isclose(score, 0, abs_tol=1e-12):
        decision = "unchanged"
        reason = "Ranked changes balance out" if factors else "No change in the ranked totals"
    else:
        decision = "upgrade" if score > 0 else "downgrade"
        if abs(damage.change) > abs(defence):
            reason = damage.reason
        else:
            reason = pool.reason if pool.change * defence > 0 else gaps.reason
    return dict(dps_key=key, verdict=decision, reason=reason, factors=factors)


def score(result):
    result["profile"] = "Stormweaver" if result.get("ascendancy") == "Stormweaver" else "generic"
    for swap in result["comparisons"]:
        swap.update(rank(swap["before"], swap["after"], result["profile"], swap["unmet_requirements"]))
    return result


def verdict(before, after, profile="generic"):
    result = rank(before, after, profile)
    return result["verdict"], result["reason"]


def show(result, tooltip):
    print(f"{result['item']}  |  Selected skill: {result['skill']}")
    print(f"Profile: {result['profile']}")
    for warning in result["warnings"]:
        print(f"Warning: {warning}")
    for swap in result["comparisons"]:
        before, after = swap["before"], swap["after"]
        print(f"\n{swap['slot']}  |  Replaces {swap['replaced'] or 'empty slot'}")
        print(f"{swap['verdict'].upper()}  |  {swap['reason']}")
        for factor in swap["factors"]:
            if factor != swap["reason"]:
                print(f"  {factor}")
        print(f"{'Stat':<21} {'Before':>13} {'After':>13} {'Change':>13}")
        for key, label, places in ROWS:
            if not available(before, after, key):
                continue
            old, new = before[key], after[key]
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


def _cli(argv, stdin_bytes, engine):
    parser = argparse.ArgumentParser(prog="compare.py", description=__doc__)
    parser.add_argument("build", type=Path, metavar="BUILD", help="PoB2 XML or export code file")
    parser.add_argument("item", type=Path, metavar="ITEM", nargs="?", help="UTF-8 item file (default: stdin)")
    parser.add_argument("--json", action="store_true", help="print JSON including the tooltip")
    parser.add_argument("--selection", action="store_true", help="inspect the active PoB2 build without a swap")
    parser.add_argument("--skill", help=argparse.SUPPRESS)
    parser.add_argument("--fingerprint", help=argparse.SUPPRESS)
    parser.add_argument("--tooltip", action="store_true", help="also show the complete PoB2 tooltip")
    args = parser.parse_intermixed_args(argv)
    try:
        xml = read_build(args.build)
        if args.fingerprint and hashlib.sha256(xml.encode()).hexdigest() != args.fingerprint:
            raise ValueError("Save changed. Copy the item again.")
        item = "" if args.selection else read_item(args.item, stdin_bytes)
        with Engine() if engine is None else nullcontext(engine) as active:
            result = active.run(xml, item, skill=args.skill)
        if not args.selection:
            score(result)
        if args.json or args.selection:
            print(json.dumps(result, indent=2))
        else:
            show(result, args.tooltip)
    except (OSError, ValueError, RuntimeError, ET.ParseError) as exc:
        parser.error(str(exc))


def run_cli(argv, stdin_bytes=None, *, engine=None) -> tuple[int, bytes, bytes]:
    def capture(stream):
        encoding = getattr(stream, "encoding", None) or "utf-8"
        errors = getattr(stream, "errors", None) or "strict"
        return io.TextIOWrapper(io.BytesIO(), encoding=encoding, errors=errors, write_through=True)

    out, err = capture(sys.stdout), capture(sys.stderr)
    with redirect_stdout(out), redirect_stderr(err):
        try:
            _cli(argv, stdin_bytes, engine)
            code = 0
        except SystemExit as exc:
            code = exc.code
    return code, out.buffer.getvalue(), err.buffer.getvalue()


def try_preload(engine, path):
    try:
        engine.run(read_build(path), "")
    except (OSError, ValueError, RuntimeError, ET.ParseError):
        pass


def worker(preload=None):
    with Engine() as engine:
        if preload is not None:
            try_preload(engine, preload)
        for line in sys.stdin.buffer:
            request = json.loads(line)
            stdin = base64.b64decode(request.get("stdin") or "")
            code, out, err = run_cli(request["argv"], stdin, engine=engine)
            response = dict(returncode=code, stdout=base64.b64encode(out).decode(),
                            stderr=base64.b64encode(err).decode())
            sys.stdout.buffer.write(json.dumps(response).encode() + b"\n")
            sys.stdout.buffer.flush()


def main():
    if sys.argv[1:] == ["--worker"]:
        return worker()
    if len(sys.argv) == 4 and sys.argv[1:3] == ["--worker", "--preload"]:
        return worker(Path(sys.argv[3]))
    code, out, err = run_cli(sys.argv[1:])
    sys.stdout.buffer.write(out)
    sys.stderr.buffer.write(err)
    return code


if __name__ == "__main__":
    sys.exit(main())
