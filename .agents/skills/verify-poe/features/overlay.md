# Verify Gear Check on Windows

Run [Gear Check](../SKILL.md#gear-check) from the repo root. Keep `run.log`, the saved position and the six images.
Require exit 0 and a final `PASS` for full coverage. Exit 1 means failure. Exit 2 means an external prerequisite prevented full coverage.

## Check window placement

Find `Verification monitor` in `run.log`. Expect the non-primary work area. Use the primary display only when it is the sole monitor.
The log gives left, top, right, and bottom in physical pixels. Coordinates can be negative.
Check that each `GetWindowRect` fits inside the selected monitor, including the hidden panels, second launch dialog and Quit menu.
The replay accepts only its generated game window on that monitor. The temporary shortcut ignores live game input.
The fallback uses the same client position and size.
On a small display the client shrinks to fit. The check still requires the exact panel position and size and clicks the scaled red X.

## Compare and hide

Run `python -B .agents/skills/verify-poe/scripts/check_overlay.py --fullscreen` separately with PoE2 in the background.
The check runs WebView2 under `pythonw.exe` and fills the selected display with a generated game window.
It starts at the saved offset `620 222` and replays three F9 show and hide cycles.
Only the generated window receives mouse messages. Each click must reach the game with keyboard focus intact.
Check `fullscreen.png` and look for `PASS fullscreen F9 and game clicks` in `run.log`.

The standard check covers the following steps.

1. Start with the panel hidden. Press F9 to show it. Check `ready.png` for the WebView2 frame, red X and copy prompt. F9 again hides it.
2. Copy the recorded belt. In `verdict.png`, Havoc Strap should read **BETTER** and replace Onslaught Tether. Check +86 effective hit pool, +36 life, and −3.9 mana regeneration per second.
3. Drag the title. Check the settled position in `drag.png` and the log. Subtract the game's top left from the panel's top left.
4. Move and resize the game. Check `resized.png` for the scaled panel. Its offset should stay the same unless it reaches the work area edge.
5. Click the red X. The same window must hide and reopen with F9. Check `reopened.png` for the same verdict and table.
6. Compare the foreground handle at each step with the generated game handle in the log. Only the question field click should give the panel focus.
7. Check `restart.png` and the restart rectangle. A new Python process reads the position saved in the evidence directory. The panel should reopen at the same offset with an empty history.

The check uses a generated Windows client with the game title and class. It passes press, repeat, and release events directly to the keyboard callback.
The replay drives the WebView2 controls and sends pointer events to that renderer for dragging and text focus. It never moves the system cursor.
The recorded copy supplies the clipboard sequence and belt text. The real panel and PoB2 calculate and display the result.
This covers focus with generated input. It does not prove physical game input or clipboard ownership.
If Windows denies access to the foreground thread, the check replays recorded game bounds and requires the original external window to keep focus.
Report generated game activation and question focus separately as `verified-unreachable` with the Windows error. The remaining checks still run.

## Launch and quit

1. Open **Gear Check** on the desktop. Expect a hidden panel and a tray icon named for the temporary save.
2. Open the same shortcut again. Expect **Gear Check is already running**, exit 2 for the second process, and the first listener still active.
3. Right-click the icon in Explorer, including **Show hidden icons** if needed. Choose **Quit**. Require exit 0 from the original process and removal of the panel, icon, and listener.

This phase starts a separate app through the installed link and exercises its real listener and tray. The panel replay runs in the verifier process.
The verifier moves the shortcut panel while it is hidden. Only the temporary launches load a startup helper.
It gives the duplicate dialog a hidden owner on the selected monitor and opens the real Quit menu at that monitor's center.
The verifier measures both popups without moving them. Explorer and the mouse pointer stay in place.
The check uses the installer in a temporary desktop folder. For a hidden icon, it looks for Explorer's English **Show hidden icons** button.
Both test launches share a unique mutex name.
Only the test processes use that name. The helper cleans up its processes and temporary files on failure.
A forced termination fails the check. Keep the failed log and confirm the recorded test PIDs are gone before retrying.

## Resize and optional follow-ups

After Doctor, run `python -B verify_overlay.py fixtures/stormweaver.xml` for the resize and out-of-scope replay.
This replay writes directly to `.audit/`. Preserve previous images before repeating it.
Check `ready.png`, `verdict.png` and `verdict-small.png`. Expect one clipboard read, 23 forwarded events and one **BETTER** verdict.

After a comparison, type a question in the field and press Enter to send it.
Add `--chat` to the replay command only for an authorized online check. It sends the fixture comparison and two questions to Codex.
The Codex CLI must be signed in with ChatGPT and have access to `gpt-6.3-astra`.
Check `.audit/chat.png` for both belt names and 36 life, then `.audit/follow-up.png` for the doubled gain of 72.
