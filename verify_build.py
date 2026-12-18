"""Drive the WebView2 setup and a recorded item against stock Path of Building 2."""

import argparse
from datetime import datetime
import json
from pathlib import Path
import tempfile
from unittest.mock import patch

from build_profile import check_selection, load_profile
from hotkey import CopyHook
from live import Refresh, build_path
from overlay import Overlay
from verify_overlay import Recording, click, drive, freeze_imports, screenshot, wait, wait_for
from verify_screen import panel_bounds, verification_monitor


def replay(monitor, folder, args):
    recording = Recording(monitor.client(24, 40, 960, 820))
    hook = CopyHook(recording)
    profile = folder / "build_profile.json"
    build = build_path(args.live) if args.live else Path("fixtures/stormweaver.xml")
    app = Overlay(build, hook, live=args.live)
    if app.live:
        app.live.pending = Refresh.AUTOMATIC
    controls = app.controls

    def capture(name):
        monitor.check(name, hook.panel, panel_bounds(recording.area))
        screenshot(app, Path(".audit") / (name + ".png"))

    def press(title):
        click(app, title)

    def journey():
        js = app.window.evaluate_js
        hook.toggle = True
        wait(lambda: app.panel.bounds and not controls.loading, "startup")
        assert controls.local == folder / "local_settings.json"
        if app.live:
            wait(lambda: app.live.ready or app.live.error, "live sync", 180)
            assert app.live.ready, app.live.error
            print("PASS --live", args.live, "level", app.live.synced_level)
        press("Set up build")
        wait_for(app, ["Which skill do you use most?", "What matters most to you?"])
        if args.skill:
            js("const skill = document.querySelector('#skill'); skill.value = " + json.dumps(args.skill) +
               "; skill.dispatchEvent(new Event('change'))")
            wait(lambda: js("draft.values.skill") == args.skill, "skill recalculation")
        press("Stay alive")
        wait(lambda: js("draft.values.focus") == "defence", "priority")
        text = js("document.body.innerText")
        assert all(word not in text for word in ("DPS", "PoB", "weapon set", "8/8")), text
        assert js("!document.querySelector('#advanced').open")
        capture("live-setup" if args.live else "setup")
        press("Save build")
        wait_for(app, ["Build saved."])
        saved = load_profile(profile)
        check_selection(saved, controls.selection)
        assert saved["focus"] == "defence"
        assert saved["skill"] == (args.skill or js("draft.values.skill"))
        assert saved["delivery"] and saved["defences"]
        print("PASS two questions -> schema-valid build_profile.json", saved["skill"], saved["focus"],
              saved["delivery"], saved["damage"], saved["defences"], saved["metric"])
        if args.skill == "Ice Nova":
            assert controls.selection["stats"]["CombinedDPS"] > 0
            print("PASS selected Ice Nova CombinedDPS", controls.selection["stats"]["CombinedDPS"])
        if not app.live:
            assert saved["character"]["ascendancy"] == "Stormweaver"
            assert saved["skill"] == "Ember Fusillade"
            assert saved["metric"] == "player" and "spell" in saved["delivery"]
            assert "fire" in saved["damage"] and saved["mana"]["mode"] == "regen"
            press("Edit build")
            wait_for(app, ["Which skill do you use most?"])
            form = controls.form
            hook.toggle = True
            wait(lambda: not app.panel.bounds, "F9 hide")
            hook.toggle = True
            wait(lambda: app.panel.bounds, "F9 show")
            assert controls.form is form
            press("Balanced")
            wait(lambda: js("draft.values.focus") == "balanced", "edit")
            press("Advanced")
            press("Arctic Armour")
            wait(lambda: js("draft.values.protected_skills.includes('Arctic Armour')"), "protect")
            press("Save build")
            wait_for(app, ["Build saved."])
            assert load_profile(profile) == saved | {"focus": "balanced", "protected_skills": ["Arctic Armour"]}
            print("PASS edit, advanced protection, draft retained across F9")
            press("Settings")
            export = folder / "export.json"
            with patch.object(app.window, "create_file_dialog", return_value=(str(export),)):
                press("Export JSON")
                wait_for(app, ["Profile exported"])
                assert load_profile(export) == load_profile(profile)
                press("Settings")
                press("Import JSON")
                wait_for(app, ["Review your build"])
                press("Cancel")
                press("Discard changes")
                wait(lambda: controls.form is None, "cancel import")
                assert controls.profile == load_profile(profile)
            print("PASS export, import as draft, cancel preserves active profile")
            stamp = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
            log = folder / "Client.txt"
            log.write_text(f"{stamp} 10 abc [INFO Client 42] : Example (Stormweaver) is now level 34\n"
                           f'{stamp} 11 abc [DEBUG Client 42] Generating level 35 area "G3_1" with seed 1\n')
            press("Settings")
            with patch.object(app.window, "create_file_dialog", return_value=(str(log),)):
                press("Choose Client.txt")
                wait(lambda: js("document.querySelector('#useLog').checked"), "log picker")
            js("document.querySelector('#character').value='Example'")
            press("Use this character")
            wait(lambda: controls.state.get("stage") == "mid", "Client.txt")
            assert not app.turns and controls.state["level"] == 34
            print("PASS Client.txt level 34, mid combat area, no automatic comparison")
        if args.art:
            press("Settings")
            js("document.querySelector('#options input').checked = true")
            press("Save settings")
            wait(lambda: controls.settings.wiki, "art permission")
        if not app.live:
            press("Edit build")
            wait_for(app, ["Which skill do you use most?"])
            form = controls.form
        hook.pending = 0, recording.game(), recording.sequence_number
        recording.sequence_number += 1
        wait(lambda: app.turns and isinstance(app.turns[-1].get("comparison"), dict), "comparison")
        if not app.live:
            assert controls.form is form and controls.pending == 1
            press("Cancel")
            print("PASS pending comparison preserves draft and uses saved profile")
        wait_for(app, ["Havoc Strap"])
        turn = app.turns[-1]
        result = turn["comparison"]
        assert result["skill"] == saved["skill"]
        verdict = result["comparisons"][0]["judgement"]
        if not app.live:
            assert verdict["grade"] == "upgrade" and verdict["stage_source"] == "area", verdict["reason"]
        print("PASS Havoc Strap", result["skill"], verdict["grade"], verdict["reason_id"],
              verdict["stage"], verdict["stage_source"])
        if args.art:
            wait(lambda: js("[...document.querySelectorAll('img')].filter(i=>i.naturalWidth>0).length===2"),
                 "rendered artwork")
            for key in ("item", "gem"):
                icon = turn["icons"][key]
                assert icon.image, icon.title
                print("PASS wiki", icon.title, icon.url)
        capture("live-verdict" if app.live else "profile-verdict")
        with patch("tradeoff.ask_codex", side_effect=ValueError("Offline")) as model:
            press("Explain tradeoff")
            wait_for(app, ["Send to Codex"])
            model.assert_not_called()
            press("Send to Codex")
            wait_for(app, ["The local result still applies."])
            model.assert_called_once()
            assert verdict["grade"] == result["comparisons"][0]["judgement"]["grade"]
            print("PASS explicit model confirmation and offline fallback")
        press("Settings")
        js("document.querySelector('#options select').value='pinnacle'")
        press("Save settings")
        wait(lambda: controls.freeze("sample").override == "pinnacle", "override")
        if not app.live:
            press("Settings")
            press("Switch character")
            wait(lambda: not controls.state and not controls.override, "session reset")
        assert recording.reads == 1 and len(app.turns) == 1

    drive(app, monitor, journey)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--art", action="store_true", help="request the two public wiki titles")
    parser.add_argument("--live", help="sync a character using the existing login without opening a browser")
    parser.add_argument("--skill", help="choose an alternate skill")
    args = parser.parse_args()
    Path(".audit").mkdir(exist_ok=True)
    with verification_monitor() as monitor, tempfile.TemporaryDirectory() as temp:
        with patch("build_profile.profile_path", return_value=Path(temp) / "build_profile.json"):
            replay(monitor, Path(temp), args)
    print("PASS")


if __name__ == "__main__":
    freeze_imports()
    main()
