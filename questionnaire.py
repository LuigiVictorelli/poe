"""Build questionnaire and its in-memory draft. Persistence belongs to the overlay worker."""

from collections import Counter
from copy import deepcopy
import math
import re
import tkinter as tk

import build_profile as bp


PROMPTS = (
    "Who are you building?",
    "Which skill and weapon set should win?",
    "Which result describes your damage?",
    "What must keep working?",
    "How do you pay for the skill?",
    "What keeps you alive?",
    "What matters most?",
    "Review this build",
)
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
        return name  # A mismatched import stays editable on review.
    return next(alias for alias in (match["name"], *match.get("aliases", ()))
                if bp.name_key(name) == bp.name_key(alias))


class Draft:
    """Editable text and choices, kept separate from the last saved JSON object."""

    def __init__(self, selection, profile=None, review=False):
        self.selection = selection
        self.imported = review
        self.step = 8 if review else 1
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


PANEL, GOLD, MUTED, INK, LOSS = "#1c1713", "#f1d396", "#c6bcae", "#e6ded0", "#ff997e"
INPUT, EDGE, BUTTON, ACTIVE = "#090705", "#6e5131", "#39291a", "#52391f"


class Questionnaire(tk.Frame):
    """A single inline form. Only deliberate clicks request foreground activation."""

    def __init__(self, parent, *, selection, profile, on_save, on_cancel, focus_entry, scale, review=False):
        super().__init__(parent, bg=PANEL)
        self.draft = Draft(selection, profile, review)
        self.v = self.draft.values
        self.on_save, self.on_cancel, self.focus_entry = on_save, on_cancel, focus_entry
        self.scale = scale
        self.advanced = bool(self.v["speed_pct"] or any(self.v["hit_" + kind] for kind in HITS))
        self.discarding = False
        self.saving = False
        self.title = tk.Label(self, bg=PANEL, fg=GOLD, justify="left", anchor="w")
        self.title.pack(fill="x")
        self.nav = tk.Frame(self, bg=PANEL)
        self.nav.pack(side="bottom", fill="x")
        self.message = tk.Label(self, bg=PANEL, fg=LOSS, justify="left", anchor="w")
        self.message.pack(side="bottom", fill="x")
        self.view = tk.Canvas(self, bg=PANEL, bd=0, highlightthickness=0, takefocus=False)
        bar = tk.Scrollbar(self, command=self.view.yview, takefocus=False)
        bar.pack(side="right", fill="y")
        self.view.configure(yscrollcommand=bar.set)
        self.view.pack(fill="both", expand=True)
        self.body = tk.Frame(self.view, bg=PANEL)
        window = self.view.create_window(0, 0, window=self.body, anchor="nw")
        self.view.bind("<Configure>", lambda e: self.view.itemconfigure(window, width=e.width))
        self.body.bind("<Configure>", lambda e: self.view.configure(scrollregion=self.view.bbox("all")))
        self.view.bind("<MouseWheel>", self._wheel)
        self.body.bind("<MouseWheel>", self._wheel)
        self._render()

    def _px(self, pixels):
        return max(1, round(self.scale * pixels))

    def _font(self, size, bold=False):
        return "Cambria", -self._px(size), "bold" if bold else "normal"

    def _text(self, text, *, heading=False, warning=False, parent=None):
        fg = LOSS if warning else GOLD if heading else MUTED
        widget = tk.Label(parent or self.body, text=text, font=self._font(17 if heading else 16, heading),
                          anchor="w", justify="left", bg=PANEL, fg=fg, wraplength=self._px(352))
        widget.pack(fill="x", pady=(self._px(7) if heading else 0, self._px(2)))
        return widget

    def _row(self):
        row = tk.Frame(self.body, bg=PANEL)
        row.pack(fill="x", pady=self._px(1))
        return row

    def _control(self, widget, field):
        self.controls.append(widget)
        self.fields.setdefault(field, widget)
        widget.configure(takefocus=True, highlightthickness=1, highlightcolor=GOLD)
        widget.bind("<Button-1>", lambda e: self.focus_entry(widget))
        widget.bind("<FocusIn>", lambda e: self._reveal(widget))
        widget.bind("<Tab>", lambda e: self._tab(widget, 1))
        widget.bind("<Shift-Tab>", lambda e: self._tab(widget, -1))
        widget.bind("<Return>", self._enter)
        widget.bind("<KP_Enter>", self._enter)
        widget.bind("<Escape>", self._escape)
        return widget

    def _button(self, parent, text, command, field, *, side="left", expand=False, enabled=True):
        button = tk.Button(parent, text=text, command=command, cursor="hand2", font=self._font(16),
                           bg=BUTTON, fg=GOLD, activebackground=ACTIVE, activeforeground=INK,
                           disabledforeground=MUTED, state="normal" if enabled else "disabled",
                           borderwidth=0, relief="flat", highlightbackground=EDGE,
                           padx=self._px(8), pady=self._px(3))
        button.pack(side=side, fill="x", expand=expand, padx=self._px(2), pady=self._px(2))
        return self._control(button, field)

    def _choices(self, field, options, *, checks=False, columns=1, refresh=False, notes=None):
        """Inline native controls keep keyboard selection inside the non-activating window."""
        current = self.v[field]
        group = tk.Frame(self.body, bg=PANEL)
        group.pack(fill="x")
        if not checks:
            variable = tk.StringVar(self, value=str(current))
            self.variables.append(variable)
        for index, (value, text) in enumerate(options.items()):
            column = index % columns
            group.columnconfigure(column, weight=1, uniform="option")
            if checks:
                variable = tk.BooleanVar(self, value=value in current)
                self.variables.append(variable)
            control = tk.Checkbutton if checks else tk.Radiobutton
            args = {} if checks else {"value": str(value)}
            cell = tk.Frame(group, bg=PANEL)
            cell.grid(row=index // columns, column=column, sticky="ew", pady=self._px(1))
            widget = control(cell, text=text, variable=variable, **args, cursor="hand2",
                             command=lambda x=value: self._choose(field, x, checks, refresh),
                             font=self._font(16), justify="left", anchor="w", fg=INK, bg=PANEL,
                             selectcolor=INPUT, activebackground=ACTIVE, activeforeground=GOLD, bd=0,
                             highlightbackground=PANEL, wraplength=self._px(348 // columns - 22))
            if notes and notes.get(value):
                tk.Label(cell, text=notes[value], font=self._font(15), bg=PANEL,
                         fg=MUTED).pack(side="right", padx=self._px(4))
            widget.pack(fill="x")
            self._control(widget, field)

    def _entry(self, field, title):
        row = self._row()
        tk.Label(row, text=title, anchor="w", bg=PANEL, fg=INK, font=self._font(16)).pack(side="left")
        entry = tk.Entry(row, bg=INPUT, fg=INK, insertbackground=GOLD,
                         relief="flat", borderwidth=0, highlightbackground=EDGE,
                         font=self._font(17), width=8, selectbackground=ACTIVE)
        entry.insert(0, self.v[field])

        def typed(text):
            self.draft.change(field, text)
            if field == "custom_class" and "custom_ascendancy" in self.fields:
                self.fields["custom_ascendancy"].delete(0, "end")
            return True

        entry.configure(validate="key", validatecommand=(entry.register(typed), "%P"))
        entry.pack(side="right", fill="x", expand=True, padx=self._px(4), ipady=self._px(3))
        self._control(entry, field)

    def _choose(self, field, value, checks, refresh):
        if checks:
            self.draft.toggle(field, value)
        else:
            self.draft.change(field, value)
        if refresh:
            self._redraw()

    def _redraw(self):
        focused = self.focus_get()
        index = self.controls.index(focused) if focused in self.controls else None
        position = self.view.yview()[0]
        self._render()
        self.view.yview_moveto(position)
        if index is not None:
            self.controls[min(index, len(self.controls) - 1)].focus_set()

    def resize(self, scale):
        if scale != self.scale:
            self.scale = scale
            message = self.message.cget("text")
            self._redraw()
            self.message.configure(text=message)

    def _wheel(self, event):
        self.view.yview_scroll(-1 if event.delta > 0 else 1, "units")
        return "break"

    def _bind_wheel(self, widget):
        widget.bind("<MouseWheel>", self._wheel)
        for child in widget.winfo_children():
            self._bind_wheel(child)

    def _reveal(self, widget):
        if widget.master is self.nav:
            return
        offset = widget.winfo_rooty() - self.view.winfo_rooty()
        overflow = offset + widget.winfo_height() - self.view.winfo_height()
        if offset < 0 or overflow > 0:
            delta = offset if offset < 0 else overflow
            self.view.yview_moveto(self.view.yview()[0] + delta / max(1, self.body.winfo_height()))

    def _tab(self, widget, direction):
        index = self.controls.index(widget)
        for _ in self.controls:
            index = (index + direction) % len(self.controls)
            if self.controls[index].cget("state") != "disabled":
                self.controls[index].focus_set()
                break
        return "break"

    def _enter(self, event):
        if self.discarding:
            event.widget.invoke()
        elif self.draft.step != 8 or event.widget is self.forward:
            self._advance()
        return "break"

    def _escape(self, event):
        self.cancel()
        return "break"

    def error(self, message):
        if self.saving:
            self.saving = False
            for widget in self.controls:
                widget.configure(state="normal")
        self.message.configure(text=message)

    def cancel(self):
        if self.saving:
            return
        if self.discarding:
            self._go(self.draft.step)
        elif self.draft.dirty:
            self.discarding = True
            self._render()
            self.fields["keep"].focus_set()
        else:
            self.on_cancel()

    def _go(self, step):
        self.discarding = False
        self.draft.step = step
        self._render()
        self.view.yview_moveto(0)
        self.controls[0].focus_set()

    def _advance(self):
        if self.saving:
            return
        step = self.draft.step
        try:
            if step == 8:
                # The worker rechecks the latest PoB2 selection, which may have changed since review.
                profile = self.draft.profile()
                self.saving = True
                for widget in self.controls:
                    widget.configure(state="disabled")
                self.on_save(profile)
            else:
                self.draft.answers(step)
                self._go(step + 1)
        except AnswerError as error:
            if step == 6 and error.field not in self.fields:
                self._expand_limits()
            self.error(str(error))
            widget = self.fields[error.field]
            widget.focus_set()
            self._reveal(widget)

    def _render(self):
        for parent in (self.body, self.nav):
            for child in parent.winfo_children():
                child.destroy()
        self.controls, self.fields, self.variables = [], {}, []
        step = self.draft.step
        self.title.configure(text=f"{step} / 8    {PROMPTS[step - 1]}", wraplength=self._px(382),
                             font=self._font(19, True), pady=self._px(5))
        self.message.configure(text="", font=self._font(15), wraplength=self._px(375))
        if self.discarding:
            self._text("Discard your unsaved changes?", heading=True)
            self._button(self.nav, "Discard draft", self.on_cancel, "discard", expand=True)
            self._button(self.nav, "Keep editing", self.cancel, "keep", expand=True)
            return
        pages = (self._character, self._skill, self._metric, self._protection,
                 self._costs, self._defences, self._priorities, self._review)
        pages[step - 1]()
        self._button(self.nav, "Back", lambda: self._go(step - 1), "back", enabled=step > 1, expand=True)
        self.forward = self._button(self.nav, "Save build" if step == 8 else "Next",
                                    self._advance, "next", expand=True)
        self._button(self.nav, "Cancel", self.cancel, "cancel", expand=True)
        if self.saving:
            for widget in self.controls:
                widget.configure(state="disabled")
        for child in self.body.winfo_children():
            self._bind_wheel(child)

    def _character(self):
        self._choices("class", {**{key: key for key in bp.ROSTER}, None: "Other class or ascendancy"},
                      columns=2, refresh=True)
        base = self.v["class"]
        if base:
            self._text("Ascendancy", heading=True)
            names = {name: "Abyssal Lich (Lich variant)" if name == "Abyssal Lich" else name
                     for name in bp.ROSTER[base]}
            self._choices("ascendancy", {None: "Not ascended", **names}, columns=2)
        else:
            self._entry("custom_class", "Class")
            self._entry("custom_ascendancy", "Ascendancy (optional)")

    def _skill(self):
        self._text("Weapon set", heading=True)
        sets = {number: f"Set {number}" for number in self.draft.selection["sets"]}
        self._choices("weapon_set", sets, columns=3, refresh=True)
        self._text("Enabled skills in this set", heading=True)
        self._choices("skill", {**{key: key for key in self.draft.skill_names}, None: "Other"}, refresh=True)
        if self.v["skill"] is None:
            self._entry("other_skill", "Skill name")
        self._text("How does it deal damage?", heading=True)
        self._choices("delivery", {key: display(key) for key in DELIVERY}, checks=True, columns=2)
        self._text("Damage types after conversion", heading=True)
        self._text("Leave blank for a pure support.")
        self._choices("damage", {key: display(key) for key in DAMAGE}, checks=True, columns=2)

    def _metric(self):
        stats = self.draft.action_stats
        self._choices("metric", {key: spec[0] for key, spec in METRICS.items()}, refresh=True)
        self._text(_source(stats, self.v["metric"]), heading=True)
        source = METRICS[self.v["metric"]][1]
        if source and source not in stats:
            self._text(f"Missing {source} for this selection. Check the enabled groups in PoB2.", warning=True)

    def _unavailable(self, field, choices):
        for value in self.v[field]:
            if value not in choices:
                row = self._row()
                self._button(row, "Remove", lambda x=value: self._choose(field, x, True, True),
                             "remove", side="right")
                self._text(f"Unavailable · {value}", parent=row, warning=True)

    def _protection(self):
        self._text(f"Always protected · {self.draft.skill}", heading=True)
        self._text("Protect additional enabled skills", heading=True)
        self._text("Consider persistent skills and any summons that must stay active.")
        choices, ambiguous = self.draft.protection_choices()
        skills = {name: name if name == skill["name"] else f"{name} ({skill['name']})"
                  for name, skill in choices.items()}
        notes = {name: "Persistent" for name, skill in choices.items() if skill.get("persistent")}
        self._choices("protected_skills", skills, checks=True, notes=notes)
        if ambiguous:
            self._text("Multiple enabled groups use " + ", ".join(ambiguous) + ". " + bp.UPDATE_SAVE, warning=True)
        self._unavailable("protected_skills", skills)
        self._text("Lock slots, including empty slots", heading=True)
        slots = {slot: slot + (" (empty)" if self.draft.selection["slots"][slot] is None else "")
                 for slot in self.draft.slots}
        self._choices("locked_slots", slots, checks=True, columns=2)
        self._unavailable("locked_slots", slots)
        self._text("How much Spirit must stay free after reservations?", heading=True)
        free = _value(self.draft.selection["stats"], "SpiritUnreserved")
        self._text(f"Free Spirit in save · {free}")
        self._choices("spirit", {"report": "Report only", "keep": "Keep reservations",
                                 "extra": "Save room for another skill"}, refresh=True)
        if self.v["spirit"] == "extra":
            self._entry("extra", "Extra Spirit cost")

    def _costs(self):
        for resource in ("mana", "life"):
            self._text(_cost_line(self.draft.action_stats, resource), heading=True)
            if resource == "life":
                self._text("A Life payment must leave at least 1 Life.")
            self._choices(resource, COSTS, columns=2, refresh=True)
            mode = self.v[resource]
            if mode and mode != "none":
                self._entry(resource + "_keep", f"{resource.title()} buffer")
            if mode == "burst":
                self._entry(resource + "_seconds", "Burst seconds")
            elif mode == "conditional":
                self._text("Assumed recovery source", heading=True)
                self._choices(resource + "_source", {key: display(key) for key in SOURCES}, columns=2)

    def _expand_limits(self):
        self.advanced = not self.advanced
        self._redraw()

    def _defences(self):
        stats = self.draft.selection["stats"]
        self._choices("defences", {key: display(key) for key in LAYERS}, checks=True, columns=2,
                      notes={key: _rating(stats, key) for key in LAYERS})
        for element in ("elemental", "chaos"):
            self._text(f"{element.title()} resistance floor", heading=True)
            self._choices(element, {"stage": "Stage guide (soft)", "cap": "At cap", "minimum": "At least X%"},
                          columns=3, refresh=True)
            if self.v[element] == "minimum":
                self._entry(element + "_pct", f"Minimum {element} %")
        self._button(self._row(), "Advanced  −" if self.advanced else "Advanced  +", self._expand_limits,
                     "advanced", expand=True)
        if self.advanced:
            self._text("Set hard limits or leave blank for no limit.")
            self._entry("speed_pct", "Minimum net movement %")
            self._text("Minimum survivable hit", heading=True)
            for kind in HITS:
                self._entry("hit_" + kind, display(kind))

    def _toggle_crafting(self):
        self.draft.change("crafting", not self.v["crafting"])
        self._redraw()

    def _move(self, target, offset):
        self.draft.move(target, offset)
        self._redraw()

    def _priorities(self):
        self._choices("focus", {key: display(key) for key in FOCUS}, columns=2)
        self._text("If live context is missing", heading=True)
        self._choices("fallback_stage", STAGES)
        variable = tk.BooleanVar(self, value=self.v["crafting"])
        self.variables.append(variable)
        toggle = tk.Checkbutton(self.body, text="Show crafting options", variable=variable,
                                command=self._toggle_crafting, cursor="hand2", font=self._font(17, True),
                                anchor="w", fg=GOLD, bg=PANEL, selectcolor=INPUT, activebackground=ACTIVE,
                                activeforeground=INK, highlightbackground=PANEL, bd=0)
        toggle.pack(fill="x", pady=self._px(5))
        self._control(toggle, "crafting")
        if self.v["crafting"]:
            self._choices("craft", {key: display(key) for key in CRAFT}, checks=True, columns=2, refresh=True)
            for index, key in enumerate(self.v["craft"]):
                row = self._row()
                self._button(row, "Down", lambda k=key: self._move(k, 1), "down", side="right",
                             enabled=index < len(self.v["craft"]) - 1)
                self._button(row, "Up", lambda k=key: self._move(k, -1), "up", side="right", enabled=index > 0)
                self._text(f"{index + 1}. {display(key)}", parent=row)

    def _review(self):
        selection = self.draft.selection
        base, asc = bp.saved_names(selection)
        main = [s["name"] for s in bp.skills_for_set(selection, selection["weapon_set"]) if s["main"]]
        skill = main[0] if len(main) == 1 else "Missing main skill"
        self._text("Active PoB2 save", heading=True)
        self._text(f"{base} · {asc or 'Not ascended'} · Level {selection.get('level') or 'missing'}\n"
                   f"{skill} · Set {selection['weapon_set']}")
        try:
            bp.check_selection(self.draft.profile(), selection)
        except ValueError as error:
            self._text(str(error), warning=True)
        else:
            self._text("Draft matches the active selection.")
        for step, (title, text) in enumerate(review_sections(self.draft), 1):
            row = self._row()
            self._button(row, "Edit", lambda number=step: self._go(number), "edit", side="right")
            self._text(title, heading=True, parent=row)
            self._text(text)
