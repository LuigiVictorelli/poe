"""Replay setup, edit and a real copied item on the verification monitor."""

import argparse
from datetime import datetime
from pathlib import Path
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

from PIL import ImageGrab

from artwork import Artwork
from build_profile import load_profile
from hotkey import CopyHook
from overlay import Overlay
from test_hybrid import SAVE, STORM
from verify_overlay import Recording
from verify_screen import panel_bounds, verification_monitor


def descendants(widget):
    for child in widget.winfo_children():
        yield child
        yield from descendants(child)


def click(parent, label):
    parent.update_idletasks()
    widgets = [w for w in descendants(parent) if "text" in w.keys() and hasattr(w, "invoke")]
    for widget in widgets:
        if widget.cget("text").casefold() == label.casefold():
            if isinstance(parent, tk.Text):
                parent.see(str(widget))
                parent.update_idletasks()
            if not widget.winfo_ismapped():
                raise AssertionError(f"Hidden control: {label}")
            widget.invoke()
            parent.update_idletasks()
            return
    raise AssertionError((label, [w.cget("text") for w in widgets]))


def replay(monitor, folder, online):
    recording = Recording(monitor.client(24, 40, 960, 820))
    hook = CopyHook(recording)
    profile = folder / "build_profile.json"
    root = tk.Tk()
    errors = []
    root.report_callback_exception = lambda kind, exc, tb: errors.append(exc.with_traceback(tb))

    def wait(until, message):
        deadline = time.monotonic() + 60
        while True:
            root.update()
            if errors:
                raise errors[0]
            if until():
                return
            if time.monotonic() > deadline:
                raise RuntimeError(f"{message} {controls.notice}")
            time.sleep(0.02)

    def capture(name):
        root.after(250, root.quit)
        root.mainloop()
        monitor.check(name, hook.panel, panel_bounds(recording.area))
        image = ImageGrab.grab(window=hook.panel)
        assert image.size == tuple(app.panel.bounds[2:])
        image.save(Path(".audit") / (name + ".png"))

    def copy():
        hook.pending = (0, recording.game(), recording.sequence_number)
        recording.sequence_number += 1

    try:
        app = Overlay(root, SAVE, hook)
        controls = app.controls
        monitor.place("Hidden build panel", hook.panel)
        hook.toggle = True
        wait(lambda: controls.bar.winfo_ismapped() and not controls.job, "Startup")
        bar = controls.bar
        assert root.winfo_containing(bar.winfo_rootx() + 20, bar.winfo_rooty() + 12) in bar.winfo_children()
        capture("profile-setup")
        click(controls.bar, "Set up build")
        wait(lambda: controls.form, "Set up")
        capture("questionnaire")
        form = controls.form
        click(form, "Next")
        click(form, "Spell")
        click(form, "Fire")
        click(form, "Next")
        click(form, "Next")
        click(form, "Arctic Armour")
        click(form, "Keep reservations")
        click(form, "Next")
        click(form, "Regeneration")
        click(form, "Next")
        click(form, "Life")
        click(form, "Energy Shield")
        click(form, "Next")
        click(form, "Next")
        capture("review")
        click(form, "Save build")
        wait(lambda: not controls.job, "Save")
        assert not controls.form, controls.notice
        saved = load_profile(profile)
        assert saved == STORM | {"fallback_stage": None, "craft": []}, saved
        print("PASS questionnaire -> validated profile", saved["skill"], saved["metric"], saved["defences"])
        controls.clear_notice()
        wait(lambda: not controls.notice and any(w.cget("text") == "Build" for w in controls.bar.winfo_children()),
             "Build menu")
        click(controls.bar, "Build")
        click(controls.page, "Edit")
        wait(lambda: controls.form, "Edit")
        form = controls.form
        hook.toggle = True
        wait(lambda: not app.panel.bounds, "F9 hide")
        hook.toggle = True
        wait(lambda: app.panel.bounds, "F9 show")
        assert controls.form is form
        for _ in range(6):
            click(form, "Next")
        click(form, "Defence")
        click(form, "Next")
        click(form, "Save build")
        wait(lambda: not controls.job, "Edit save")
        assert load_profile(profile) == saved | {"focus": "defence"}
        print("PASS edit -> saved profile, draft retained across F9")
        controls.menu()
        with patch("tkinter.filedialog.asksaveasfilename", return_value=str(folder / "export.json")):
            click(controls.page, "Export JSON")
        wait(lambda: not controls.job, "Export")
        assert load_profile(folder / "export.json") == load_profile(profile)
        controls.menu()
        with patch("tkinter.filedialog.askopenfilename", return_value=str(folder / "export.json")):
            click(controls.page, "Import JSON")
        wait(lambda: controls.form, "Import")
        click(controls.form, "Cancel")
        if controls.form:
            click(controls.form, "Discard draft")
        assert controls.profile == load_profile(profile)
        print("PASS export, import as draft, cancel preserves the active build")
        if online:
            app.wiki.cache = Artwork(folder / "art")
            controls.menu()
            click(controls.page, "Local settings")
            click(controls.page, "Load wiki art")
            click(controls.page, "Save settings")
            wait(lambda: not controls.job, "Art permission")
            assert controls.settings.wiki
        stamp = datetime.now().strftime("%Y/%m/%d %H:%M:%S")
        log = folder / "Client.txt"
        log.write_text(f"{stamp} 10 abc [INFO Client 42] : Example (Stormweaver) is now level 34\n"
                       f'{stamp} 11 abc [DEBUG Client 42] Generating level 35 area "G3_1" with seed 1\n')
        controls.local_settings()
        with patch("tkinter.filedialog.askopenfilename", return_value=str(log)):
            click(controls.page, "Choose Client.txt")
        next(w for w in descendants(controls.page) if isinstance(w, tk.Entry)).insert(0, "Example")
        click(controls.page, "Use this character")
        wait(lambda: controls.state.get("stage") == "mid", "Confirmed Client.txt")
        assert not app.turns and controls.state["level"] == 34
        print("PASS local Client.txt level 34, mid combat area, no automatic comparison")
        controls.menu()
        click(controls.page, "Edit")
        wait(lambda: controls.form, "Edit while comparing")
        open_draft = controls.form
        copy()
        wait(lambda: app.turns and isinstance(app.turns[-1].get("comparison"), dict), "Verdict")
        assert controls.form is open_draft and controls.pending == 1
        click(open_draft, "Cancel")
        assert not controls.form
        print("PASS pending comparison preserves draft and uses saved profile")
        turn = app.turns[-1]
        verdict = turn["comparison"]["comparisons"][0]["judgement"]
        assert verdict["grade"] == "upgrade" and verdict["stage_source"] == "area"
        print("PASS Havoc Strap", verdict["grade"], verdict["reason_id"], verdict["stage"], verdict["stage_source"])
        if online:
            wait(lambda: all(icon.future is None for icon in turn["icons"].values()), "Wiki")
            for key in ("item", "gem"):
                icon = turn["icons"][key]
                assert icon.image, icon.title
                print("PASS wiki", icon.title, icon.image.width(), icon.image.height(), icon.url)
        capture("profile-verdict")
        with patch("tradeoff.ask_codex", side_effect=ValueError("Offline")) as model:
            click(app.transcript, "Explain tradeoff")
            model.assert_not_called()
            click(app.transcript, "Send to Codex")
            wait(lambda: isinstance(app.explanations[verdict["id"]], str), "Model fallback")
            model.assert_called_once()
            assert "local result" in app.explanations[verdict["id"]] and verdict["grade"] == "upgrade"
            print("PASS explicit model confirmation and offline fallback")
        controls.set_stage("pinnacle")
        assert controls.freeze("sample").override == "pinnacle"
        controls.switch_character()
        assert not controls.state and not controls.override
        assert recording.reads == 1
        assert len(app.turns) == 1
        assert not errors, errors
    finally:
        root.destroy()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--art", action="store_true", help="opt in to live wiki requests for the two public titles")
    args = parser.parse_args()
    Path(".audit").mkdir(exist_ok=True)
    with verification_monitor() as monitor, tempfile.TemporaryDirectory() as temp:
        folder = Path(temp)
        with patch("build_profile.profile_path", return_value=folder / "build_profile.json"):
            replay(monitor, folder, args.art)
    print("PASS")


if __name__ == "__main__":
    main()
