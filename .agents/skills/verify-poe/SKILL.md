---
name: verify-poe
description: Verify the PoE2 verdict CLI against stock Path of Building 2 and drive the Windows Gear Check overlay. Use for item or build changes, WebView2, F9, focus, the red X, desktop shortcuts, single-instance launch, or tray Quit.
---

# Verify the PoE2 CLI and Gear Check

## Launch

Use PowerShell at the repo root with Git and 64-bit Python 3.11 or newer on Windows.
The repo includes the saved builds and copied items. All worktrees share one engine per Windows user.

```powershell
python -B pob.py
if ($LASTEXITCODE) { throw "PoB2 setup failed" }
$build = "builds/UigBot-Stormweaver.xml"
if (!(Test-Path $build)) { $build = "fixtures/stormweaver.xml" }
```

Use the original when available. A fresh checkout uses the sanitized snapshot of the same character.
If a requested original is absent, report that gap. Label the snapshot result separately.
Each `compare.py` invocation starts its own Lua state and exits. The local checks need no account, server or game client.

## Doctor

Run this before each CLI journey and after any failure. In a fresh shell, set `$build` as in Launch first.
Keep Doctor on the level 34 Stormweaver XML even when a comparison uses another fixture or an export code.

```powershell
python -B verify.py --doctor $build
if ($LASTEXITCODE) { throw "Doctor failed" }
```

Expect `%LOCALAPPDATA%\poe\PoB2\v0.26.0` at commit `3d6df1a6600976d50131baa5698e606f31e51db5`, level 34 Stormweaver and the selected file.
Leave a mismatched checkout intact. See [engine installation](../../../README.md#install-the-shared-engine).

## Drive

For full local coverage, run Gear Check and the CLI journeys in the [feature map](features/README.md).
The stock check below covers the belt and armour swaps. Run the file, paste, JSON and invalid-input checks separately.

### Gear Check

Use an unlocked Windows desktop with Explorer. The [overlay check](scripts/check_overlay.py) briefly brings a generated game window forward.
It runs Doctor on the public fixture, drives the panel, checks its position in a fresh process, then opens a temporary desktop shortcut twice.
The screen tests and replays require a non-primary monitor. Use the primary display only when it is the sole monitor.
Check the selected monitor and window rectangles in the log. Explorer stays on its own display.
Run serially. Never send keys to PoE2, replace an installed shortcut, or quit an existing listener.

```powershell
python -m pip install -r requirements.txt pywin32 comtypes
if ($LASTEXITCODE) { throw "Overlay dependencies failed" }
$overlayProof = python -B .agents/skills/verify-poe/scripts/check_overlay.py
$exit = $LASTEXITCODE
Get-ChildItem $overlayProof
Get-Content "$overlayProof/run.log" -Encoding utf8
if ($exit) { throw "Overlay check incomplete. See $overlayProof" }
```

Check the [overlay evidence](features/overlay.md) after cleanup. Keep each printed `.audit/overlay-*` directory, even on failure.
Record `verified-unreachable` only for a concrete external prerequisite. Name the affected steps, route attempted, and reason.
Treat a wrong result or a timeout on a healthy desktop as a failure. After a failure, rerun the command in a fresh process.

### Verdict CLI

Use a separate PowerShell session per run.
Capture the CLI and stock comparisons together.

```powershell
$proof = ".audit/verify-$([guid]::NewGuid()).log"
New-Item -ItemType Directory -Force .audit | Out-Null
"python verify.py $build" | Out-File $proof
python verify.py $build 2>&1 | Tee-Object -FilePath $proof -Append
$code = $LASTEXITCODE
"exit $code" | Out-File -Append $proof
if ($code -ne 0) { throw "Verification failed. See $proof" }
```

## CLI evidence

Keep the command, build path, stdout, stderr, exit code and final PASS line.
Require `UNUSABLE` for Honour Shroud on the saved build. The verdict must name level 63 and 54 Dexterity. The character has level 34 and 7 Dexterity.
On a temporary copy where the equipped belt supplies 21 Dexterity, require `UNUSABLE` for Havoc Strap. The verdict must name Freezing Mark (28 Dexterity) and Support Gems (15 Dexterity). The swap leaves 7 Dexterity.
Require an upgrade for Havoc Strap on the saved build and a downgrade on the copy without the staff's mana regeneration modifier.
These two swaps must give +86 effective hit pool and +36 life. Only mana regeneration changes between their comparison stats.
The verifier checks the stat tables, JSON snapshots, and every tooltip line against fresh stock PoB2 calculations. It checks the inputs for changes.
Report any warnings. For other journeys record each entry point separately. Run the real CLI with the pinned engine and no mocks.

## CLI cleanup

Run this after success or failure. The commands leave no running service or temporary build.
Keep the shared engine and the transcript. Confirm the log still exists and ends with the recorded exit code.

```powershell
Get-Item $proof
Get-Content $proof -Tail 2
```

## Helpers

`python verify.py fixtures/stormweaver.xml` repeats the PR check explicitly.
`python -m unittest -v` runs the other fixture and error cases.
