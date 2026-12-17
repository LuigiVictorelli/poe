from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import sys
import uuid

from chat import compare_item
from compare import read_build
from live_build import write_atomic
from progression import choose_stage
from tradeoff import request_for


def fingerprint(build):
    return hashlib.sha256(read_build(build).encode()).hexdigest()


def selection_for(build, run):
    command = [sys.executable, Path(__file__).with_name("compare.py"), build, "--selection",
               "--fingerprint", fingerprint(build)]
    result = run(command, timeout=60, env={**os.environ, "PYTHONUTF8": "1"})
    if result.returncode:
        raise ValueError("Check the active skill and save in PoB2, then retry.")
    return json.loads(result.stdout)


def activate(build, draft, run):
    from build_profile import check_selection, profile_path, save_profile, validate

    profile = validate(draft)
    selection = selection_for(build, run)
    check_selection(profile, selection)
    save_profile(profile_path(build), profile)
    return profile, selection


@dataclass(frozen=True)
class Settings:
    wiki: bool = False
    path: str = ""
    character: str = ""
    missing_spirit: bool = False

    @classmethod
    def load(cls, path):
        try:
            data = cls(**json.loads(path.read_text(encoding="utf-8")))
            if (type(data.wiki) is bool and type(data.missing_spirit) is bool
                    and isinstance(data.path, str) and isinstance(data.character, str)):
                return data
        except (OSError, ValueError, TypeError):
            pass
        return cls()

    def save(self, path):
        write_atomic(path, json.dumps(vars(self)).encode())


def startup(build):
    try:
        from build_profile import load_profile, profile_path, validator
        validator()
        path = profile_path(build)
        local = path.with_name("local_settings.json")
        settings = Settings.load(local)
        try:
            profile = load_profile(path) if path.exists() else None
        except (OSError, ValueError):
            return local, settings, None, "Repair"
        return local, settings, profile, ""
    except (ImportError, ValueError):
        return None, Settings(), None, "Install jsonschema for build profiles."


@dataclass(frozen=True)
class Copy:
    item: str
    profile: dict | None
    state: dict
    override: str | None
    missing_spirit: bool
    revision: tuple | None

    def compare(self, build, run):
        if self.revision is not None and self.revision != revision(build):
            raise ValueError("Save changed. Copy the item again.")
        digest = fingerprint(build)
        result = compare_item(build, self.item, run, fingerprint=digest)
        if digest != fingerprint(build):
            raise ValueError("Save changed. Copy the item again.")
        if self.profile:
            from build_profile import check_selection
            from judge import judge

            selection = result["selection"]
            stage, source = choose_stage(self.override, self.state, self.profile["fallback_stage"],
                                         selection["level"])
            if not stage:
                result["warnings"].append("Choose stage. Showing saved build only.")
                return result
            try:
                check_selection(self.profile, selection)
                mismatch = False
            except ValueError:
                mismatch = True
            context = {"id": uuid.uuid4().hex, "stage": stage, "stage_source": source,
                       "live_level": self.state.get("level"), "missing_spirit": self.missing_spirit,
                       "mismatch": mismatch}
            judge(result, self.profile, context)
            for swap in result["comparisons"]:
                if "judgement" in swap:
                    swap["explanation_request"] = request_for(swap["judgement"], self.profile)
        return result


def revision(build):
    stat = build.stat()
    return stat.st_ino, stat.st_mtime_ns, stat.st_size
