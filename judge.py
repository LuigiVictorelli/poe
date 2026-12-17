"""Offline equipment judgements for a validated build profile and frozen PoB2 swaps."""

import math
import re
import unicodedata
from decimal import Decimal


# Elemental and chaos guides, then damage, defence and movement weights.
STAGES = {
    "early": (25, 0, 4, 3, 3),
    "mid": (50, 0, 4, 4, 2),
    "transition": (75, 20, 3, 6, 1),
    "maps": (75, 30, 4, 5, 1),
    "endgame": (75, 50, 5, 4, 1),
    "pinnacle": (75, 75, 4, 5, 1),
}
PENALTIES = {"early": (0, -10), "mid": (-20, -30), "transition": (-40, -50)}
METRICS = {"player": "CombinedDPS", "hit": "TotalDPS", "minion": "MinionCombinedDPS",
           "full": "FullDPS", "utility": None}
LAYERS = {
    "life": ("LifeUnreserved", "LifeRegenRecovery"),
    "es": ("EnergyShield", "EnergyShieldRegenRecovery", "EnergyShieldRecharge", "EnergyShieldRechargeDelay"),
    "mana": ("ManaUnreserved", "ManaRegenRecovery"),
    "armour": ("Armour",),
    "evasion": ("Evasion", "EvadeChance"),
    "block": ("EffectiveBlockChance", "EffectiveSpellBlockChance", "BlockChanceMax"),
    "deflection": ("DeflectionRating", "DeflectChance", "DeflectEffect"),
    "ward": ("Ward", "WardRegenRecovery"),
}


def _craft(item, targets, stage):
    """PoB supplies only verified groups, limits and eligible, non-conflicting mods."""
    if not targets:
        return None
    unknown = dict(status="Unknown", rank=None, text="Unknown · Copy with advanced modifiers.")
    excluded = dict(status="Unavailable", rank=[0], text="Unavailable · Outside ordinary crafting.")
    rarity = item.get("rarity", "").lower()
    if (rarity in ("normal", "unique") or item.get("unique") or item.get("corrupted")
            or item.get("mirrored") or item.get("unmodifiable") or item.get("modifiable") is False):
        return excluded
    affixes = item.get("affixes")
    if rarity not in ("magic", "rare") or not item.get("identified") or not affixes:
        return unknown
    room = {}
    for side in ("prefix", "suffix"):
        used, limit = affixes.get(side), affixes.get(side + "_limit")
        if type(used) is not int or type(limit) is not int or not 0 <= used <= limit:
            return unknown
        room[side] = limit - used
    if not any(room.values()):
        return dict(status="Unavailable", rank=[0], open=room, text="Unavailable · Both sides full.")
    space = f"{room['prefix']} prefix / {room['suffix']} suffix open"
    blocked = []
    for index, target in enumerate(targets):
        mod = affixes.get("targets", {}).get(target, {})
        side, tier = mod.get("side"), mod.get("tier")
        if side in room and not room[side]:
            blocked.append(f"No {side} for {target.replace('_', ' ')}.")
        if not room.get(side) or not tier or not item.get("item_level"):
            continue
        label = target.replace("_", " ")
        text = f"Target possible · {label} {side}, {tier} · {space}. Random roll."
        # Sort descending within one grade. Stable ties retain copy order.
        return dict(status="Target possible", rank=[2, -index, room[side]], open=room,
                    target=target, side=side, tier=tier, text=text)
    detail = ""
    if stage in ("maps", "endgame", "pinnacle"):
        detail = blocked[0] if blocked else f"No verified {targets[0].replace('_', ' ')} mod fits."
    return dict(status="Open", rank=[1], open=room, text=f"Open · {space}. {detail}".strip())


def _number(value):
    if type(value) in (int, float) and math.isfinite(value):
        return value


def _fmt(value):
    if value is None:
        return "?"
    if 0 < abs(value) < .001:
        return f"{value:.3g}"
    return f"{value:,.3f}".rstrip("0").rstrip(".")


def _direction(old, new):
    if old is None or new is None:
        return "unknown"
    return "gain" if new > old else "loss" if new < old else "same"


def _relative(old, new):
    return 0 if old == new else (new - old) / max(abs(old), abs(new))


def _name(label):
    return unicodedata.normalize("NFC", label.strip()).casefold()


def _identity(skill):
    return skill["set"], skill["group"], skill["effect"]


def _resolve(skills, name, weapon_set):
    matches = [s for s in skills if s["set"] == weapon_set
               and _name(name) in map(_name, (s["name"], *s.get("aliases", [])))]
    if len(matches) == 1:
        return matches[0]


def _rotation(skills):
    return sorted((_identity(s), s.get("count")) for s in skills if s.get("full_dps", True))


def _payment_margin(pool, keep, upfront, seconds, rate, regen):
    if pool is None or upfront is None or (seconds and None in (rate, regen)):
        return
    # Decimal input keeps a burst exactly at the buffer from becoming a tiny deficit.
    remaining = Decimal(str(pool)) - keep - Decimal(str(upfront))
    if seconds:
        remaining -= seconds * max(0, Decimal(str(rate)) - Decimal(str(regen)))
    return float(remaining)


class _Judgement:
    def __init__(self, result, swap, profile, context):
        self.selection = result["selection"]
        self.item = result["item_info"]
        self.swap = swap
        self.sides = swap["before"], swap["after"]
        self.profile = profile
        self.context = context
        self.stage = context["stage"]
        self.metric = METRICS[profile["metric"]]
        self.facts = {}
        self.warnings = list(result.get("warnings", []))
        self.warnings.extend(swap.get("existing_requirements", []))
        self.warnings.extend(line for line in result.get("tooltip", []) if "not supported" in line.lower())
        self.normalized = any(w.startswith("PoB2 applied ") and "quality on paste" in w for w in self.warnings)
        self.losses = []
        self.unresolved = []
        self.restored = []
        self.missing = []

    def pair(self, key):
        return tuple(_number(side.get(key)) for side in self.sides)

    def fact(self, key, text, values=(None, None), unit="", target=None, source="PoB2", direction=None):
        old, new = values
        self.facts[key] = dict(id=key, source=source, unit=unit, before=old, after=new, target=target,
                               direction=direction or _direction(old, new), text=text)
        return key

    def stat(self, key, label, values, unit="", *, lower=False, source="PoB2"):
        old, new = values
        text = f"{label} {_fmt(old)} → {_fmt(new)} {unit}".strip()
        direction = _direction(new, old) if lower else _direction(old, new)
        return self.fact(key, text, values, unit, source=source, direction=direction)

    def margin(self, key, label, values, unit, targets, *, hard=True, source="profile"):
        """Only *new or worse* shortfalls veto a swap. Existing deficits remain visible."""
        old, new = values
        start, end = targets
        goal = _fmt(end) if start == end else f"{_fmt(start)} → {_fmt(end)}"
        threshold = "floor" if hard else "guide"
        text = f"{label} {_fmt(old)} → {_fmt(new)} {unit} ({threshold} {goal})"
        self.fact(key, text, values, unit, end, source)
        if start != end:
            self.facts[key]["before_target"] = start
        if None in (*values, *targets):
            self.facts[key]["direction"] = "unknown"
            self.facts[key]["text"] = f"Check {label} · incomplete evidence."
            (self.unresolved if hard else self.missing).append(key)
            return
        before, after = max(0, start - old), max(0, end - new)
        if before != after:
            self.facts[key]["direction"] = _direction(after, before)
        if hard:
            if after > before:
                self.losses.append(key)
            elif before and not after:
                self.restored.append(key)
            elif after:
                self.warnings.append(f"{label} remains {_fmt(after)} {unit} below target.")
        return before, after

    def legality(self, main):
        saved, live = self.selection["level"], self.context.get("live_level")
        if live is not None and saved != live:
            self.warnings.append(f"Saved level {saved} · live {live}. Verify the saved build.")
        required = self.item.get("required_level")
        failed = []
        unknown = False
        failures = self.swap.get("failures")
        for i, failure in enumerate(failures or []):
            kind = failure["kind"]
            if kind == "level":
                required = failure.get("required", required)
                unknown |= required is None
            elif kind in ("attribute", "restriction", "skill"):
                failed.append(self.fact(f"{kind}_{i}", failure["message"], target=failure.get("required"),
                                        direction="loss"))
            else:
                unknown = True
                self.warnings.append(failure["message"])
        conflict = required is not None and live is not None and (saved < required) != (live < required)
        if conflict:
            self.fact("level", f"Level {required} required · saved {saved}, live {live}. Update the save.",
                      (saved, live), "level", required, direction="unknown")
        elif required is not None and saved < required:
            failed.append(self.fact("level", f"Requires level {required} · saved level {saved}.",
                                    (saved, saved), "level", required, direction="loss"))
        skills = self.swap.get("after_skills")
        if skills is not None and not conflict and not any(
                s["main"] and _identity(s) == _identity(main) for s in skills):
            failed.append(self.fact("main", f"Loses the selected skill {main['name']}.", direction="loss"))
        if failed:
            return "unusable", failed[0]
        if conflict:
            return "review", "level"
        if unknown or failures is None or skills is None or (required is None and live not in (None, saved)):
            return "review", self.fact("legality", "Check requirements in an updated PoB2 save.")

    def protection(self, main):
        skills = self.selection["skills"]
        after = self.swap["after_skills"]
        for i, name in enumerate([self.profile["skill"], *self.profile["protected_skills"]]):
            skill = main if i == 0 else _resolve(skills, name, self.profile["weapon_set"])
            key = f"skill_{i}"
            if not skill:
                self.unresolved.append(self.fact(key, f"Check the enabled group for {name}."))
                continue
            matches = [s for s in after if _identity(s) == _identity(skill)]
            old = _number(skill.get("count"))
            new = _number(matches[0].get("count")) if len(matches) == 1 else None
            if not matches:
                self.losses.append(self.fact(key, f"Loses {name}.", (old, 0), "count", direction="loss"))
            elif None in (old, new):
                self.unresolved.append(self.fact(key, f"Check the configured count for {name}."))
            elif old != new or i:
                self.stat(key, name, (old, new), "count")
                if new < old:
                    self.losses.append(key)
        before, after = self.selection["slots"], self.swap.get("after_slots", {})
        for i, slot in enumerate(self.profile["locked_slots"]):
            key = f"lock_{i}"
            if slot not in before:
                self.unresolved.append(self.fact(key, f"Check the saved slot {slot}."))
            elif slot == self.swap["slot_id"] or (slot in after and before[slot] != after[slot]):
                self.losses.append(self.fact(key, f"Changes locked slot {slot}.", source="profile", direction="loss"))
            elif slot not in after:
                self.unresolved.append(self.fact(key, f"Check the occupant of {slot}."))

    def spirit(self):
        floor = self.profile["spare_spirit"]
        free = self.pair("SpiritUnreserved")
        if self.context.get("missing_spirit"):
            self.warnings.append("Missing Spirit reward in save. Update PoB2 before relying on the balance.")
        if floor is None:
            self.stat("spirit", "Free Spirit", free, "Spirit")
            if any(value is not None and value < 0 for value in free):
                self.warnings.append("The save has a Spirit shortfall.")
            if None in free:
                self.warnings.append("Free Spirit unavailable.")
        elif self.context.get("missing_spirit") and any(v is None or v < floor for v in free):
            margin = [_fmt(v - floor if v is not None else None) for v in free]
            text = f"Verify missing Spirit reward · saved margin {margin[0]} → {margin[1]} Spirit."
            self.unresolved.append(self.fact("spirit", text, free, "Spirit", floor, direction="unknown"))
        else:
            self.margin("spirit", "Free Spirit", free, "Spirit", (floor, floor))
        total = self.pair("Spirit")
        if any(v is not None for v in total):
            self.stat("spirit_total", "Total Spirit", total, "Spirit")
            if floor is not None and None not in (*total, *free) and min(free) < floor:
                required = [t - f + floor for t, f in zip(total, free)]
                self.stat("spirit_required", "Total needed for reservations and floor", required, "Spirit",
                          source="profile", lower=True)

    def payment(self, resource):
        key = resource.lower()
        policy = self.profile[key]

        def cost(suffix):
            flat = self.pair(resource + suffix)
            percent = self.pair(resource + "Percent" + suffix)
            return [None if p else f for f, p in zip(flat, percent)]

        upfront, rate = cost("Cost"), cost("PerSecondCost")
        if policy is None:
            if any(value != 0 for value in (*upfront, *rate)):
                self.unresolved.append(self.fact(key + "_cost", f"Verify no {resource} spend for this skill.",
                                                 upfront, resource, 0, "profile", "unknown"))
                self.stat(key + "_rate", f"{resource} cost per second", rate, key + "/s", lower=True)
            return
        mode = policy["mode"]
        keep = max(1, policy["keep"]) if resource == "Life" else policy["keep"]
        pool = self.pair("ManaCostPayablePool" if resource == "Mana" else "LifeUnreserved")
        regen = self.pair(resource + "RegenRecovery")
        seconds = policy.get("seconds", 0)
        margins = [_payment_margin(p, keep, u, seconds, c, r) for p, u, c, r in zip(pool, upfront, rate, regen)]
        if mode == "burst":
            self.margin(key + "_burst", f"{resource} after {seconds}s and buffer", margins, resource, (0, 0))
        else:
            balance = [r - c if None not in (r, c) else None for r, c in zip(regen, rate)]
            self.margin(key + "_upfront", f"{resource} after cost and buffer", margins, resource, (0, 0))
            if mode == "regen":
                self.margin(key + "_regen", f"{resource} regen minus cost", balance, key + "/s", (0, 0))
            else:
                source = policy["source"].replace("_", " ")
                self.warnings.append(f"{resource} assumes {source}. Verify uptime.")
                self.stat(key + "_regen", f"{resource} regen minus cost", balance, key + "/s")
        self.stat(key + "_pool", f"Payable {resource}", pool, "points")
        self.stat(key + "_cost", f"{resource} per use", upfront, resource, lower=True)
        self.stat(key + "_rate", f"{resource} cost", rate, key + "/s", lower=True)
        self.stat(key + "_recovery", f"{resource} regeneration", regen, key + "/s")

    def other_costs(self):
        for resource in ("ES", "Rage", "Ward"):
            for suffix in ("Cost", "PerSecondCost"):
                pair = self.pair(resource + suffix)
                if any(pair):
                    text = f"Check the skill's {resource} payment in PoB2."
                    self.unresolved.append(self.fact(resource.lower() + "_cost", text, pair, direction="unknown"))
                    break

    def resistances(self):
        limits = self.profile["limits"]
        elemental, chaos = STAGES[self.stage][:2]
        gaps = []
        self.immune = set()
        for element in ("Fire", "Cold", "Lightning", "Chaos"):
            key = element.lower()
            immunity = [side.get(element + "Immune", False) for side in self.sides]
            if all(immunity):
                self.immune.add(key)
                self.fact(key + "_immune", f"{element} immunity confirmed.", direction="same")
                continue
            if any(immunity):
                self.unresolved.append(self.fact(key + "_immune", f"Check changed {element} immunity."))
                self.immune.add(key)
                continue
            policy = limits["chaos" if key == "chaos" else "elemental"]
            guide = chaos if key == "chaos" else elemental
            stat = element + "Resist"
            values, missing = self.pair(stat), self.pair("Missing" + stat)
            caps = [v + m if None not in (v, m) else None for v, m in zip(values, missing)]
            if policy == "stage":
                targets = [min(cap, guide) if cap is not None else None for cap in caps]
            elif policy == "cap":
                targets = caps
            else:
                targets = (policy, policy)
            gap = self.margin(key, element + " resistance", values, "%", targets,
                              hard=policy != "stage", source="stage" if policy == "stage" else "profile")
            if gap is not None:
                gaps.append(gap)
            if None not in caps and caps[0] != caps[1]:
                self.stat(key + "_cap", element + " maximum", caps, "%")
                if caps[1] < caps[0]:
                    self.warnings.append(self.facts[key + "_cap"]["text"])
            for suffix, label in (("Total", "total"), ("OverCap", "over cap")):
                pair = self.pair(stat + suffix)
                if pair[0] != pair[1]:
                    self.stat(key + "_" + suffix.lower(), f"{element} {label}", pair, "%")
        if not gaps:
            return 0
        rms = [math.hypot(*side) / math.sqrt(len(gaps)) for side in zip(*gaps)]
        self.stat("gap", "Resistance shortfall (RMS)", rms, "points", lower=True)
        return (rms[0] - rms[1]) / 100

    def hits(self):
        floors = self.profile["limits"]["max_hit"]
        hits = {}
        for element in ("physical", "fire", "cold", "lightning", "chaos"):
            if element in self.immune:
                continue
            pair = self.pair(element.title() + "MaximumHitTaken")
            key = element + "_hit"
            label = element.title() + " maximum hit"
            if element in floors:
                if self.normalized and pair[0] != pair[1]:
                    text = f"Recheck {label} at the copied quality."
                    self.unresolved.append(self.fact(key, text, pair, "points", floors[element], direction="unknown"))
                else:
                    self.margin(key, label, pair, "points", (floors[element],) * 2)
            elif None not in pair:
                self.stat(key, label, pair, "points")
            if None not in pair:
                hits[element] = pair
        if hits:
            weakest = [min(hits, key=lambda el: hits[el][i]) for i in (0, 1)]
            pair = [hits[el][i] for i, el in enumerate(weakest)]
            label = "Weakest reported hit (" + " → ".join(weakest) + ")"
            self.stat("weakest_hit", label, pair, "points")

    def movement(self):
        floor = self.profile["limits"]["speed_pct"]
        old, new = self.pair("EffectiveMovementSpeedMod")
        # Exact decimal conversion keeps 1.15 on a 15% floor.
        net = [float((Decimal(str(v)) - 1) * 100) if v is not None else None for v in (old, new)]
        if floor is not None:
            self.margin("speed", "Net movement", net, "%", (floor, floor))
        elif None in net:
            self.warnings.append("Movement speed unavailable. Omitted from score.")
        else:
            self.stat("speed", "Net movement", net, "%")
        if None not in net:
            return (net[1] - net[0]) / 100

    def damage(self, main):
        if self.metric is None:
            self.fact("utility", "Utility build · party output is unscored.")
            return
        pair = self.pair(self.metric)
        if self.metric == "MinionCombinedDPS":
            after = next(s for s in self.swap["after_skills"] if s["main"] and _identity(s) == _identity(main))
            if any(main.get(key) != after.get(key) for key in ("minion", "minion_effect")):
                self.missing.append(self.fact("damage", "Check the changed minion or its selected attack."))
                return
            if None in pair and all(side.get("MinionHitOnly") is True for side in self.sides):
                self.metric = "MinionTotalDPS"
                pair = self.pair(self.metric)
        if self.metric == "FullDPS":
            before = _rotation(self.selection["skills"])
            after = _rotation(self.swap["after_skills"])
            if not before or before != after or any(count is None for _, count in before):
                self.missing.append(self.fact("damage", "Check the changed groups and counts in Full DPS."))
                return
        if None in pair:
            self.missing.append(self.fact("damage", f"Check missing {self.metric} in PoB2.", pair, "DPS"))
            return
        label = {"TotalDPS": "Hit", "MinionTotalDPS": "Minion hit", "MinionCombinedDPS": "Minion combined"}
        self.stat("damage", label.get(self.metric, self.metric.removesuffix("DPS")), pair, "DPS")
        return _relative(*pair)

    def pool(self):
        pair = self.pair("TotalEHP")
        label = "Effective hit pool"
        if None in pair:
            # A missing flag is not evidence that adding the two pools is safe.
            redirected = any(value for s in self.sides for key, value in s.items() if key.endswith("MindOverMatter"))
            if not redirected and not self.immune and all(s.get("AdditivePool") is True for s in self.sides):
                life, es = self.pair("LifeUnreserved"), self.pair("EnergyShield")
                if None not in (*life, *es):
                    pair = [a + b for a, b in zip(life, es)]
                    label = "Unreserved Life + ES (proxy)"
                    self.warnings.append("Using unreserved Life + Energy Shield as a proxy for EHP.")
        if None in pair:
            self.missing.append(self.fact("ehp", "Check missing effective hit pool in PoB2.", pair, "points"))
            return
        self.stat("ehp", label, pair, "points")
        return _relative(*pair)

    def layers(self):
        for layer in self.profile["defences"]:
            for index, stat in enumerate(LAYERS.get(layer, ())):
                pair = self.pair(stat)
                if None in pair or (index and pair[0] == pair[1]):
                    continue
                unit = "points"
                if "Chance" in stat or stat == "DeflectEffect":
                    unit = "%"
                elif stat.endswith("Delay"):
                    unit = "s"
                elif "Recovery" in stat or stat.endswith("Recharge"):
                    unit = "/s"
                label = re.sub(r"(?<=[a-z])(?=[A-Z])", " ", stat).replace("Regen Recovery", "regeneration")
                self.stat(layer if not index else stat.lower(), label, pair, unit, lower=stat.endswith("Delay"))

    def check_basis(self, damage, pool):
        # These diagnostics describe the engine's inputs. Never recover stats or
        # classify equipment failures from the rendered tooltip.
        if self.normalized and (pool or (damage and "attack" in self.profile["delivery"])):
            self.missing.append(self.fact("quality", "Compare again at the copied quality in PoB2."))
        if any(w.startswith(("Copied rune line absent", "PoB2 did not allocate")) for w in self.warnings):
            self.missing.append(self.fact("basis", "Verify missing runes or passives in PoB2 and compare again."))
        if damage and any("projectile range" in w.lower() and "not supported" in w.lower()
                          for w in self.warnings):
            self.missing.append(self.fact("range", "Verify damage at the intended projectile range in game."))

    def finish(self, grade, reason, score=None, secondary=()):
        source = self.context["stage_source"]
        limited = self.warnings or self.unresolved or self.missing or source not in ("area", "override")
        confidence = "unknown" if grade == "review" else "limited" if limited else "high"
        opposite = {"loss": "gain", "gain": "loss"}.get(self.facts[reason]["direction"])
        tradeoffs = [key for key in ("ehp", "gap", "damage", "speed")
                     if key in self.facts and self.facts[key]["direction"] == opposite]
        order = dict.fromkeys([reason, *self.losses, *self.unresolved, *self.restored,
                               *tradeoffs, *secondary, *self.facts])
        turn = self.context["id"]
        slot = self.swap["slot_id"]
        craft = _craft(self.item, self.profile["craft"], self.stage)
        if craft and grade in ("upgrade", "unchanged") and self.stage in ("early", "mid", "transition"):
            craft["text"] += " Usable now."
        return dict(id=f"{turn}/{self.profile['weapon_set']}/{slot}", grade=grade,
                    reason_id=reason, reason=self.facts[reason]["text"], confidence=confidence,
                    stage=self.stage, stage_source=source, metric_key=self.metric, score=score,
                    facts=[self.facts[k] for k in order], warnings=list(dict.fromkeys(self.warnings)), craft=craft)

    def evaluate(self):
        weapon_set = self.profile["weapon_set"]
        mains = [s for s in self.selection.get("skills", []) if s.get("main")]
        main = _resolve(mains, self.profile["skill"], weapon_set)
        if self.context.get("mismatch") or self.selection.get("weapon_set") != weapon_set or not main:
            return self.finish("review", self.fact("selection", "Update the active selection in PoB2 and save."))

        penalty = self.selection.get("penalty")
        if penalty not in PENALTIES.get(self.stage, (-60,)):
            self.warnings.append(f"Saved resistance penalty {_fmt(penalty)}% · verify the character sheet and save.")
        if decision := self.legality(main):
            return self.finish(*decision)

        self.protection(main)
        self.spirit()
        self.payment("Mana")
        self.payment("Life")
        self.other_costs()
        gap = self.resistances()
        self.hits()
        movement = self.movement()
        damage = self.damage(main)
        pool = self.pool()
        self.layers()
        self.check_basis(damage, pool)
        if self.losses:
            return self.finish("downgrade", self.losses[0])
        if self.unresolved:
            return self.finish("review", self.unresolved[0])
        if self.restored:
            return self.finish("upgrade", self.restored[0])
        if self.missing:
            return self.finish("review", self.missing[0])

        defence = max(0, pool, gap) + min(0, pool, gap)
        focus = self.profile["focus"]
        wd, wh, wm = STAGES[self.stage][2:]
        # Stable sorting resolves equal contributions in defence, damage, speed order.
        terms = [("defence", "ehp" if abs(pool) >= abs(gap) else "gap", defence, wh),
                 ("damage", "damage", damage, wd), ("speed", "speed", movement, wm)]
        weighted = {}
        denominator = 0
        for category, key, change, weight in terms:
            if change is not None:
                if category == focus:
                    weight *= 2
                weighted[key] = weight * change
                denominator += weight
        score = math.fsum(weighted.values()) / denominator
        grade = "upgrade" if score > .005 else "downgrade" if score < -.005 else "unchanged"
        ordered = sorted(weighted, key=lambda k: abs(weighted[k]), reverse=True)
        return self.finish(grade, ordered[0], score, ordered)


def judge(result, profile, context) -> None:
    """Attach per-slot recommendations without changing the saved-build comparison."""
    for swap in result["comparisons"]:
        activation = swap.get("activation_only", swap.get("slot_id", "").startswith(("Flask ", "Charm ")))
        if not profile or not context.get("stage") or activation:
            swap.pop("judgement", None)
            continue
        swap["judgement"] = _Judgement(result, swap, profile, context).evaluate()
