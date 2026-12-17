"""Import a PoE2 character into an independent Gear Check comparison build."""

import json
from pathlib import Path
import tempfile
import xml.etree.ElementTree as ET

from compare import run_pob


def write_atomic(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    file = tempfile.NamedTemporaryFile(dir=path.parent, delete=False)
    draft = Path(file.name)
    try:
        with file:
            file.write(data)
        draft.replace(path)
    finally:
        draft.unlink(missing_ok=True)


def import_character(character, path):
    if not (isinstance(character.get("equipment"), list) and isinstance(character.get("skills"), list)
            and isinstance(character.get("passives"), dict) and isinstance(character["passives"].get("hashes"), list)
            and type(character.get("level")) is int and 1 <= character["level"] <= 100 and character.get("class")):
        raise ValueError("Incomplete PoE2 character.")
    xml = run_pob(json.dumps(character), "", script=Path(__file__).with_suffix(".lua"))
    build = ET.fromstring(xml).find("Build")
    if build is None or build.get("level") != str(character["level"]):
        raise ValueError("Incomplete PoB2 build.")
    write_atomic(path, xml.encode())
