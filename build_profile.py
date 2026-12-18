"""Portable build intent. Run JSON Schema validation and file I/O on the profile worker."""

from functools import cache
import hashlib
import json
from math import isfinite
import os
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from unicodedata import normalize


MAX_BYTES = 64 * 1024
SCHEMA_PATH = Path(__file__).with_name("build_profile.schema.json")
UPDATE_SAVE = "Update the active selection in PoB2 and save."

ROSTER = {
    "Witch": ("Infernalist", "Blood Mage", "Lich", "Abyssal Lich"),
    "Ranger": ("Deadeye", "Pathfinder"),
    "Duelist": ("Master at Arms", "Knight"),
    "Shadow": ("Assassin", "Infiltrator"),
    "Warrior": ("Titan", "Warbringer", "Smith of Kitava"),
    "Sorceress": ("Stormweaver", "Chronomancer", "Disciple of Varashta"),
    "Huntress": ("Amazon", "Spirit Walker", "Ritualist"),
    "Mercenary": ("Tactician", "Witchhunter", "Gemling Legionnaire"),
    "Monk": ("Martial Artist", "Invoker", "Acolyte of Chayula"),
    "Druid": ("Oracle", "Shaman"),
}
CLASSES = {name.casefold(): name for name in ROSTER}
ASCENDANCIES = {name.casefold(): name for names in ROSTER.values() for name in names}


def profile_path(save_path):
    canonical = os.path.normcase(os.path.realpath(save_path))
    key = hashlib.sha256(canonical.encode("utf-8")).hexdigest()
    local = Path(os.environ.get("LOCALAPPDATA", Path.home() / "AppData" / "Local"))
    return local / "poe" / "profiles" / key / "build_profile.json"


def label(text):
    return normalize("NFC", text.strip())


def name_key(text):
    return label(text).casefold()


def character(base, ascendancy):
    """Canonicalize known pairs, including names entered through the custom branch."""
    base = label(base)
    ascendancy = label(ascendancy) if ascendancy else None
    known_class = CLASSES.get(base.casefold())
    known_asc = ASCENDANCIES.get(ascendancy.casefold()) if ascendancy else None
    if (base.casefold() in ASCENDANCIES or (ascendancy and ascendancy.casefold() in CLASSES)
            or (known_asc and known_asc not in ROSTER.get(known_class, ()))):
        raise ValueError("character.ascendancy must belong to the chosen class.")
    if known_class and (not ascendancy or known_asc):
        return {"class": known_class, "ascendancy": known_asc}
    return {"custom_class": known_class or base, "custom_ascendancy": ascendancy}


def class_names(pair):
    if "custom_class" in pair:
        return pair["custom_class"], pair["custom_ascendancy"]
    return pair["class"], pair["ascendancy"]


def saved_names(selection):
    base = selection.get("class") or ""
    ascendancy = selection.get("ascendancy") or ""
    if name_key(ascendancy) in ("none", "not ascended", name_key(base)):
        ascendancy = ""
    return label(base), label(ascendancy) or None


@cache
def validator():
    try:
        from jsonschema import Draft202012Validator
    except ImportError:
        raise ValueError("Build profiles need jsonschema 4.x. Use saved build only.") from None
    return Draft202012Validator(json.loads(SCHEMA_PATH.read_text(encoding="utf-8")))


def _field(key):
    return key if isinstance(key, str) and re.fullmatch(r"[a-zA-Z_]\w{0,39}", key) else "field"


def _schema_error(error):
    path = ".".join(map(str, error.absolute_path))
    if error.validator == "required":
        missing = next(key for key in error.validator_value if key not in error.instance)
        return f"{path + '.' if path else ''}{missing} is required."
    if error.validator == "additionalProperties":
        key = next(key for key in error.instance if key not in error.schema["properties"])
        return f"Unknown {path + '.' if path else ''}{_field(key)} in build profile."
    if not path and error.validator == "oneOf":
        return "locked_slots must contain only shared slots or hands for the selected weapon_set."
    if path == "version":
        return "Unsupported version. Import a version 1 profile or set up a new build."
    if path == "character":
        return "Invalid character. Check the class and ascendancy or use a custom pair."
    if path in ("mana", "life") and error.context:
        details = [e for e in error.context if e.validator != "type" or e.path]
        if details:
            detail = details[0]
            if detail.validator == "not":
                return f"{path}.{detail.schema['not']['required'][0]} is invalid for this mode."
            return _schema_error(detail)
    if error.validator in ("minimum", "maximum"):
        return f"{path} must be between {error.schema['minimum']} and {error.schema['maximum']}."
    return f"Invalid {path or 'build profile'}. Check the value and format."


def _normalize_json(value, path="profile"):
    if isinstance(value, dict):
        return {key: _normalize_json(item, f"{path}.{_field(key)}") for key, item in value.items()}
    if isinstance(value, list):
        return [_normalize_json(item, path) for item in value]
    if isinstance(value, str):
        if re.search(r"[\ud800-\udfff]", value):
            raise ValueError(f"{path} contains invalid Unicode.")
        if re.search(r"(?i)(?:[a-z]:[\\/]|\\\\|https?://|bearer\s+|\b(?:sk-|gh[pousr]_|github_pat_)[\w-]{10,}"
                     r"|(?:api[_ -]?key|(?:access|refresh)[_ -]?token)\s*[:=])", value):
            raise ValueError(f"{path} must be a build label without paths or credentials.")
        return normalize("NFC", value)
    if isinstance(value, float):
        if not isfinite(value):
            raise ValueError(f"{path} must be finite.")
        if value.is_integer():
            return int(value)
    return value


def validate(profile):
    """Return a new v1 object. Validation never requires or changes the selected save."""
    try:
        error = next(validator().iter_errors(profile), None)
        if error:
            raise ValueError(_schema_error(error))
        result = _normalize_json(profile)
    except RecursionError:
        raise ValueError("Build profile is nested too deeply.") from None
    result["character"] = character(*class_names(result["character"]))
    names = [result["skill"], *result["protected_skills"]]
    if len({name_key(name) for name in names}) != len(names):
        raise ValueError("protected_skills must be distinct from each other and the main skill.")
    return result


def _unique_keys(pairs):
    obj = {}
    for key, value in pairs:
        if key in obj:
            raise ValueError(f"Duplicate {_field(key)} in build profile.")
        obj[key] = value
    return obj


def load_profile(path):
    with Path(path).open("rb") as file:
        data = file.read(MAX_BYTES + 1)
    if len(data) > MAX_BYTES:
        raise ValueError("Build profile exceeds 64 KiB.")
    try:
        profile = json.loads(data.decode("utf-8"), object_pairs_hook=_unique_keys)
    except (UnicodeDecodeError, json.JSONDecodeError, RecursionError):
        raise ValueError("Expected one UTF-8 JSON build profile.") from None
    return validate(profile)


def save_profile(path, profile):
    data = (json.dumps(validate(profile), ensure_ascii=False, allow_nan=False, indent=2) + "\n").encode("utf-8")
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = NamedTemporaryFile(dir=path.parent, delete=False)
    try:
        with temp:
            temp.write(data)
            temp.flush()
            os.fsync(temp.fileno())
        os.replace(temp.name, path)
    finally:
        Path(temp.name).unlink(missing_ok=True)


def skills_for_set(selection, weapon_set):
    return [skill for skill in selection["skills"] if skill["set"] == weapon_set]


def resolve_skill(skills, name, *, main=False):
    """Use PoB's selected effect for the main skill, never list order for a duplicate gem."""
    key = name_key(name)
    matches = [skill for skill in skills
               if (not main or skill["main"])
               and any(name_key(alias) == key for alias in (skill["name"], *skill.get("aliases", ())))]
    if len(matches) != 1:
        reason = "is ambiguous" if matches else "is not the saved main skill" if main else "is missing or disabled"
        raise ValueError(f"{name} {reason} in this set. {UPDATE_SAVE}")
    return matches[0]


def check_selection(profile, selection):
    """Check an already validated profile against this snapshot, without touching disk or the UI."""
    active = saved_names(selection)
    expected = class_names(profile["character"])
    if any(name_key(a or "") != name_key(b or "") for a, b in zip(active, expected)):
        raise ValueError(f"Class or ascendancy differs. {UPDATE_SAVE}")
    weapon_set = profile["weapon_set"]
    if weapon_set != selection["weapon_set"] or weapon_set not in selection["sets"]:
        raise ValueError(f"Weapon set {weapon_set} is not active. {UPDATE_SAVE}")
    skills = skills_for_set(selection, weapon_set)
    main = resolve_skill(skills, profile["skill"], main=True)
    seen = {(main["group"], main["effect"])}
    for name in profile["protected_skills"]:
        skill = resolve_skill(skills, name)
        identity = skill["group"], skill["effect"]
        if identity in seen:
            raise ValueError("protected_skills contains another name for an already protected skill.")
        seen.add(identity)
    for slot in profile["locked_slots"]:
        if slot not in selection["slots"]:
            raise ValueError(f"{slot} is missing from this build. {UPDATE_SAVE}")
