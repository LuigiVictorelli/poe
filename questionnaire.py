from collections import Counter
from copy import deepcopy
import math
import re

import build_profile as bp


DELIVERY = ("attack", "spell", "minion", "companion", "totem", "trap", "trigger",
            "ailment", "dot", "support", "shapeshift", "other")
HITS = ("physical", "fire", "cold", "lightning", "chaos")
DAMAGE = (*HITS, "other")
METRICS = {
    "player": ("Selected skill", "CombinedDPS"),
    "hit": ("Hit only", "TotalDPS"),
    "minion": ("One minion", "MinionCombinedDPS"),
    "full": ("Full rotation", "FullDPS"),
    "utility": ("Utility only", None),
}
COSTS = {"none": "No spend", "regen": "Regeneration", "burst": "Burst", "conditional": "Conditional"}
SOURCES = ("leech", "flask", "on_hit", "other")
LAYERS = {
    "life": ("LifeUnreserved", "Life"),
    "es": ("EnergyShield",),
    "mana": ("ManaUnreserved", "ManaCostPayablePool", "Mana"),
    "armour": ("Armour",),
    "evasion": ("Evasion", "EvadeChance"),
    "block": ("BlockChance",),
    "deflection": ("DeflectionRating", "Deflection", "DeflectionChance", "DeflectChance"),
    "ward": ("Ward",),
    "other": (),
}
SLOTS = ("Helmet", "Body Armour", "Gloves", "Boots", "Amulet", "Belt", "Ring 1", "Ring 2", "Ring 3",
         "Charm 1", "Charm 2", "Charm 3", "Flask 1", "Flask 2", "Arm 1", "Arm 2", "Leg 1", "Leg 2",
         "Prospero's Coin 1", "Prospero's Coin 2")
FOCUS = ("balanced", "damage", "defence", "speed")
STAGES = {
    None: "Use saved level",
    "early": "Early · Acts 1–2",
    "mid": "Mid · Acts 3–4",
    "transition": "Transition · Acts 5–6",
    "maps": "Maps · area below 79",
    "endgame": "Endgame · area 79+",
    "pinnacle": "Pinnacle · boss encounter",
}
CRAFT = ("life", "mana", "spirit", "speed", "resist", "attributes", "regen", "defence",
         "weapon_damage", "skill_levels")
LABELS = {"es": "Energy Shield", "dot": "Damage over time", "resist": "Resistances", "regen": "Regeneration"}


def display(key):
    return LABELS.get(key, key.replace("_", " ").capitalize())


def suggest_metric(delivery):
    tags = set(delivery)
    if tags == {"support"}:
        return "utility"
    sources = tags.intersection({"attack", "spell", "minion", "companion", "totem", "trap"})
    if "trigger" in tags or len(sources) > 1:
        return "full"
    if tags.intersection({"minion", "companion"}):
        return "minion"
    return "player"


class AnswerError(ValueError):
    def __init__(self, field, message):
        super().__init__(message)
        self.field = field


def _name(field, text):
    text = bp.label(text)
    if not 1 <= len(text) <= 80 or re.search(r"[\x00-\x1f\x7f\ud800-\udfff]", text):
        raise AnswerError(field, "Enter a name of 1 to 80 characters without control characters.")
    return text


def _number(values, field, minimum, maximum, *, decimal=False):
    text = values[field].strip()
    pattern = r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?" if decimal else r"[+-]?[0-9]+"
    if len(text) <= 32 and re.fullmatch(pattern, text):
        value = float(text) if decimal else int(text)
        if minimum <= value <= maximum:
            return value
    kind = "a number" if decimal else "a whole number"
    raise AnswerError(field, f"Enter {kind} between {minimum:,} and {maximum:,}.")


def _saved_spelling(skills, name, main=False):
    try:
        match = bp.resolve_skill(skills, name, main=main)
    except ValueError:
        return name
    return next(alias for alias in (match["name"], *match.get("aliases", ()))
                if bp.name_key(name) == bp.name_key(alias))


class Draft:
    """Editable text and choices, kept separate from the last saved JSON object."""

    def __init__(self, selection, profile=None, review=False):
        self.selection = selection
        self.imported = review
        self.values = v = {}
        p = deepcopy(profile) if profile else {}
        base, asc = bp.class_names(p["character"]) if p else bp.saved_names(selection)
        custom = "custom_class" in p.get("character", {}) or base not in bp.ROSTER or (
            asc is not None and asc not in bp.ROSTER.get(base, ()))
        v["class"] = None if custom else base
        v["ascendancy"] = None if custom else asc
        v["custom_class"] = base if custom else ""
        v["custom_ascendancy"] = (asc or "") if custom else ""
        v["weapon_set"] = p.get("weapon_set", selection["weapon_set"])
        v["skill"] = _saved_spelling(self.skills, p.get("skill", self.saved_skill()), main=True)
        if v["skill"] not in self.skill_names:
            v["other_skill"], v["skill"] = v["skill"], None
        else:
            v["other_skill"] = ""
        for field in ("delivery", "damage", "protected_skills", "locked_slots", "defences", "craft"):
            v[field] = p.get(field, [])
        v["protected_skills"] = [_saved_spelling(self.skills, name) for name in v["protected_skills"]]
        v["metric"] = p.get("metric", suggest_metric(v["delivery"]))
        spare = p.get("spare_spirit", 0)
        v["spirit"] = "report" if spare is None else "extra" if spare else "keep"
        v["extra"] = str(spare) if spare else ""
        for resource in ("mana", "life"):
            if p:
                cost = p[resource] or {"mode": "none"}
                v[resource] = cost["mode"]
                for field in ("keep", "seconds", "source"):
                    if field in cost:
                        v[f"{resource}_{field}"] = str(cost[field])
            else:
                v[resource] = self.suggest_cost(resource)
        limits = p.get("limits", {})
        for element in ("elemental", "chaos"):
            floor = limits.get(element, "stage")
            v[element] = floor if isinstance(floor, str) else "minimum"
            v[element + "_pct"] = str(floor) if v[element] == "minimum" else ""
        speed = limits.get("speed_pct")
        v["speed_pct"] = str(speed) if speed is not None else ""
        for kind in HITS:
            v["hit_" + kind] = str(limits.get("max_hit", {}).get(kind, ""))
        v["focus"] = p.get("focus", "balanced")
        v["fallback_stage"] = p.get("fallback_stage")
        v["crafting"] = bool(v["craft"])
        self.initial = deepcopy(v)

    @property
    def dirty(self):
        return self.imported or self.values != self.initial

    @property
    def skills(self):
        return bp.skills_for_set(self.selection, self.values["weapon_set"])

    @property
    def skill_names(self):
        return list(dict.fromkeys(skill["name"] for skill in self.skills))

    def saved_skill(self):
        names = [skill["name"] for skill in self.skills if skill["main"]]
        return names[0] if len(names) == 1 else ""

    def protection_choices(self):
        """An ambiguous granted name may still have a unique English gem alias."""
        entries = [(skill, (skill["name"], *skill.get("aliases", ()))) for skill in self.skills]
        counts = Counter(key for _, names in entries for key in set(map(bp.name_key, names)))
        selected = self.values["protected_skills"]
        options, ambiguous = {}, set()
        for skill, names in entries:
            if bp.name_key(self.skill) in map(bp.name_key, names):
                continue
            unique = [name for name in names if counts[bp.name_key(name)] == 1]
            if unique:
                key = next((name for name in selected if name in unique), unique[0])
                options[key] = skill
            else:
                ambiguous.add(skill["name"])
        return options, sorted(ambiguous)

    @property
    def skill(self):
        return self.values["skill"] or bp.label(self.values["other_skill"])

    @property
    def slots(self):
        suffix = ("", " Swap", " Set 3")[self.values["weapon_set"] - 1]
        options = ("Weapon 1" + suffix, "Weapon 2" + suffix, *SLOTS)
        return [slot for slot in options if slot in self.selection["slots"]]

    @property
    def action_stats(self):
        if self.values["weapon_set"] != self.selection["weapon_set"]:
            return {}
        try:
            bp.resolve_skill(self.skills, self.skill, main=True)
        except ValueError:
            return {}
        return self.selection["stats"]

    def suggest_cost(self, resource):
        stats = self.action_stats
        name = resource.title()
        if stats.get(name + "Cost") == 0 and stats.get(name + "PerSecondCost") == 0:
            return "none"
        return None

    def _cost_mode(self, resource, mode):
        v = self.values
        v[resource] = mode
        if mode in ("regen", "burst", "conditional"):
            v.setdefault(resource + "_keep", "0")
        else:
            v.pop(resource + "_keep", None)
        for branch, field, default in (("burst", "_seconds", "3"), ("conditional", "_source", None)):
            if mode == branch:
                v[resource + field] = default
            else:
                v.pop(resource + field, None)

    def change(self, field, value):
        v = self.values
        if v.get(field) == value:
            return
        v[field] = value
        if field == "class":
            v.update(ascendancy=None, custom_class="", custom_ascendancy="")
        elif field == "custom_class":
            v["custom_ascendancy"] = ""
        elif field == "weapon_set":
            v.update(skill=self.saved_skill() or None, other_skill="")
            v["locked_slots"] = [slot for slot in v["locked_slots"] if slot in self.slots and slot in SLOTS]
        elif field == "skill":
            v["other_skill"] = ""
        elif field == "spirit":
            v["extra"] = ""
        elif field in ("mana", "life"):
            self._cost_mode(field, value)
        elif field in ("elemental", "chaos"):
            v[field + "_pct"] = ""
        elif field == "crafting" and not value:
            v["craft"] = []
        if field in ("weapon_set", "skill", "other_skill"):
            for resource in ("mana", "life"):
                self._cost_mode(resource, None)
                v[resource] = self.suggest_cost(resource)
            kept = []
            for name in v["protected_skills"]:
                try:
                    skill = bp.resolve_skill(self.skills, name)
                except ValueError:
                    continue
                aliases = (skill["name"], *skill.get("aliases", ()))
                if bp.name_key(self.skill) not in map(bp.name_key, aliases):
                    kept.append(name)
            v["protected_skills"] = kept
            v["locked_slots"] = [slot for slot in v["locked_slots"] if slot in self.slots]
        if field in ("weapon_set", "skill", "other_skill", "delivery"):
            v["metric"] = suggest_metric(v["delivery"])

    def toggle(self, field, value):
        chosen = self.values[field]
        self.change(field, [x for x in chosen if x != value] if value in chosen else [*chosen, value])

    def move(self, target, offset):
        craft = self.values["craft"]
        i = craft.index(target)
        j = i + offset
        if 0 <= j < len(craft):
            craft[i], craft[j] = craft[j], craft[i]

    def _cost(self, resource):
        v = self.values
        mode = v[resource]
        if mode is None:
            raise AnswerError(resource, f"Choose how you pay for {resource.title()}.")
        if mode == "none":
            return None
        cost = {"mode": mode, "keep": _number(v, resource + "_keep", 0, 1000000)}
        if mode == "burst":
            cost["seconds"] = _number(v, resource + "_seconds", 1, 60)
        elif mode == "conditional":
            source = v[resource + "_source"]
            if not source:
                raise AnswerError(resource + "_source", "Choose the assumed recovery source.")
            cost["source"] = source
        return cost

    def answers(self, step):
        """Convert the visible branch only. Field names direct focus on a failed step."""
        v = self.values
        if step == 1:
            base, asc = v["class"], v["ascendancy"]
            if not base:
                base = _name("custom_class", v["custom_class"])
                asc = _name("custom_ascendancy", v["custom_ascendancy"]) if v["custom_ascendancy"].strip() else None
            try:
                pair = bp.character(base, asc)
            except ValueError as error:
                raise AnswerError("custom_ascendancy", str(error)) from None
            return {"version": 1, "character": pair}
        if step == 2:
            skill = _name("skill" if v["skill"] else "other_skill", self.skill)
            if not v["delivery"]:
                raise AnswerError("delivery", "Choose at least one way the skill deals damage or supports you.")
            return {"skill": _saved_spelling(self.skills, skill, main=True), "weapon_set": v["weapon_set"],
                    "delivery": v["delivery"].copy(), "damage": v["damage"].copy()}
        if step == 3:
            return {"metric": v["metric"]}
        if step == 4:
            if len(v["protected_skills"]) > 16:
                raise AnswerError("protected_skills", "Choose at most 16 additional skills.")
            if v["spirit"] == "extra":
                spare = _number(v, "extra", 0, 100000)
            else:
                spare = None if v["spirit"] == "report" else 0
            return {"spare_spirit": spare, "protected_skills": v["protected_skills"].copy(),
                    "locked_slots": v["locked_slots"].copy()}
        if step == 5:
            return {resource: self._cost(resource) for resource in ("mana", "life")}
        if step == 6:
            if not v["defences"]:
                raise AnswerError("defences", "Choose at least one defence layer.")
            limits = {}
            for element in ("elemental", "chaos"):
                limits[element] = (_number(v, element + "_pct", -200, 90)
                                   if v[element] == "minimum" else v[element])
            limits["speed_pct"] = _number(v, "speed_pct", -100, 1000, decimal=True) if v["speed_pct"].strip() else None
            limits["max_hit"] = {kind: _number(v, "hit_" + kind, 1, 1000000000)
                                 for kind in HITS if v["hit_" + kind].strip()}
            return {"defences": v["defences"].copy(), "limits": limits}
        if step == 7:
            if v["crafting"] and not v["craft"]:
                raise AnswerError("craft", "Choose at least one crafting target or turn crafting off.")
            return {"focus": v["focus"], "fallback_stage": v["fallback_stage"], "craft": v["craft"].copy()}
        raise ValueError("Only steps 1 to 7 collect answers.")

    def profile(self):
        return {key: value for step in range(1, 8) for key, value in self.answers(step).items()}


def _value(stats, key, unit=""):
    number = stats.get(key)
    if isinstance(number, (float, int)) and math.isfinite(number):
        return f"{number:,.6g}{unit}"
    return "missing"


def _cost_line(stats, resource):
    name = resource.title()
    return f"{name} · {_value(stats, name + 'Cost')}/use · {_value(stats, name + 'PerSecondCost')}/second"


def _rating(stats, key):
    if key == "other":
        return ""
    stat = next((name for name in LAYERS[key] if name in stats), LAYERS[key][0])
    return _value(stats, stat, "%" if stat.endswith("Chance") else "")


def _source(stats, metric):
    title, key = METRICS[metric]
    if not key:
        return f"{title} · Party output is unscored."
    return f"{title} · PoB2 {key} · {_value(stats, key)}"


def _floor(value):
    if value == "stage":
        return "Stage guide (soft)"
    if value == "cap":
        return "At cap"
    return f"At least {value}%"


def _labels(items):
    return ", ".join(map(display, items)) or "None"


def review_sections(draft):
    """One section per edit target, including gaps in the saved evidence."""
    p = draft.profile()
    selection = draft.selection
    stats, action = selection["stats"], draft.action_stats
    base, asc = bp.class_names(p["character"])
    yield "Character", f"{base} · {asc or 'Not ascended'}"
    yield "Skill", (f"{p['skill']} · Set {p['weapon_set']}\n"
                    f"{_labels(p['delivery'])} · Damage types · {_labels(p['damage'])}")
    yield "Damage", _source(action, p["metric"])
    spare = p["spare_spirit"]
    floor = "Report only" if spare is None else f"Keep {spare} free"
    protected = ", ".join([p["skill"], *p["protected_skills"]])
    locks = ", ".join(slot + (" (empty)" if slot in selection["slots"] and selection["slots"][slot] is None else "")
                      for slot in p["locked_slots"]) or "None"
    yield "Protection", (f"Skills · {protected}\nLocked slots · {locks}\n"
                         f"Spirit · {floor} · {_value(stats, 'SpiritUnreserved')} free in save")
    costs = []
    for resource in ("mana", "life"):
        cost = p[resource]
        text = "No spend"
        name = resource.title()
        if cost:
            keep = max(1 if resource == "life" else 0, cost["keep"])
            pool = "ManaCostPayablePool" if resource == "mana" else "LifeUnreserved"
            text = f"{COSTS[cost['mode']]} · Keep {keep} · Pool {_value(stats, pool)}"
            if cost["mode"] == "burst":
                text += f" · {cost['seconds']} seconds"
            if cost["mode"] == "conditional":
                text += f"\nAssumes {display(cost['source'])} recovery. Uptime is unverified."
            else:
                text += f" · Regen {_value(stats, name + 'RegenRecovery')}/s"
        elif any(action.get(name + key) for key in ("Cost", "PerSecondCost")):
            text += " · Saved skill spends this resource."
        costs.append(_cost_line(action, resource) + "\n" + text)
    yield "Payment", "\n".join(costs)
    limits = p["limits"]
    defences = [", ".join(f"{display(key)} {_rating(stats, key)}".strip() for key in p["defences"])]
    for element, types in (("elemental", HITS[1:4]), ("chaos", ("chaos",))):
        resist = [f"{kind.title()} {_value(stats, kind.title() + 'Resist', '%')}" for kind in types]
        defences.append(f"{element.title()} · {_floor(limits[element])}\n" + " · ".join(resist))
    if limits["speed_pct"] is not None:
        modifier = stats.get("EffectiveMovementSpeedMod")
        net = "missing" if modifier is None else f"{100 * (modifier - 1):g}%"
        defences.append(f"Speed · At least {limits['speed_pct']:g}% · Saved {net}")
    for kind, amount in limits["max_hit"].items():
        saved = _value(stats, kind.title() + "MaximumHitTaken")
        defences.append(f"{kind.title()} hit · At least {amount:,} · Saved {saved}")
    yield "Defences", "\n".join(defences)
    stage = STAGES[p["fallback_stage"]]
    if not p["fallback_stage"]:
        stage += f" · {selection.get('level') or 'missing'}"
    craft = " → ".join(map(display, p["craft"])) or "Off"
    yield "Priorities", f"{display(p['focus'])} · Fallback · {stage}\nCrafting · {craft}"


def available_metrics(stats):
    return {key: title for key, (title, stat) in METRICS.items()
            if stat is None or stats.get(stat) is not None}


def setup(selection, profile=None, *, imported=False):
    draft = Draft(selection, profile, review=imported)
    if profile:
        return draft
    main = next((s for s in draft.skills if s["main"]), None)
    if not main:
        raise ValueError("No active skill found. Equip a skill and refresh your gear.")
    stats = selection["stats"]
    values = draft.values
    values["delivery"] = main.get("delivery") or (["minion"] if main.get("minion") else ["other"])
    values["damage"] = main.get("damage", [])
    choices = available_metrics(stats)
    preferred = suggest_metric(values["delivery"])
    values["metric"] = next(key for key in (preferred, "player", "minion", "hit", "full", "utility")
                            if key in choices)
    for resource in ("mana", "life"):
        name = resource.title()
        if values[resource] is None or stats.get(name + "PercentCost") or stats.get(name + "PercentPerSecondCost"):
            draft.change(resource, "regen")
    values["defences"] = [key for key, names in LAYERS.items()
                          if key != "mana" and any(stats.get(stat, 0) > 0 for stat in names)
                          and not (key == "life" and stats.get("ChaosImmune") and stats.get("Life") == 1)]
    if any(value for key, value in stats.items() if key.endswith("MindOverMatter")):
        values["defences"].append("mana")
    if not values["defences"]:
        values["defences"] = ["other"]
    draft.initial = deepcopy(values)
    return draft


def form_data(draft):
    options, _ = draft.protection_choices()
    metrics = available_metrics(draft.action_stats)
    skills = draft.skill_names
    if draft.skill and draft.skill not in skills:
        skills.append(draft.skill)
    return dict(values=dict(draft.values, skill=draft.skill), skills=skills, dirty=draft.dirty,
                protection=list(options), slots=draft.slots,
                level=draft.selection["level"], metrics=metrics, delivery=DELIVERY, damage=DAMAGE,
                defences=list(LAYERS), craft=CRAFT, stages=list(STAGES.items()), sources=SOURCES,
                costs=COSTS, imported=draft.imported)
