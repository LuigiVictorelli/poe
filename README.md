# Compare an item with your PoE2 character

This product isn't affiliated with or endorsed by Grinding Gear Games in any way.

Use PowerShell and 64-bit Python 3.11 or newer on Windows. [Install the shared engine](#install-the-shared-engine) before the first comparison.

Run `python -m pip install -r requirements.txt` for the overlay. It uses pywebview with the [Microsoft Edge WebView2 Runtime](https://developer.microsoft.com/microsoft-edge/webview2/). The comparison CLI also works without the overlay packages.

## Check an item in PoE2

1. Choose [live gear](#use-live-gear) or a saved build. For a saved build, select the gear, skill and weapon set in Path of Building 2. Save again when your gear changes.
2. For follow-ups, run `codex login status`. If needed, run `codex login` and sign in with ChatGPT.
3. Use windowed or borderless mode in PoE2. Close any older version of Gear Check. For a live shortcut, replace `Example` with your character name.

   ```powershell
   python install.py --live Example
   ```

   For a saved build, give the installer your XML or export code file.

   ```powershell
   python install.py "C:\Builds\My build.xml"
   ```

   Double-click **Gear Check** on the desktop. It starts without a console. The tray icon shows your build name when you hover over it. Check **Show hidden icons** if needed. The panel stays hidden until you press **F9** in PoE2 or copy an item there.

   Run the installer again to change characters or saves, or after moving the project. With no argument, it uses `builds/UigBot-Stormweaver.xml`. To start from a terminal, use `overlay.py` in place of `install.py`. Only one listener runs per Windows session.

4. Focus **Path of Exile 2**, hover an item and press **Ctrl+C** once. Leave the game focused until the comparison starts. A fresh copy opens the Gear Check panel without taking focus. Each compatible slot shows **BETTER**, **WORSE**, **UNCHANGED** or **UNUSABLE**. The table shows the current value, the proposed value and the change. Scroll for the reasons, warnings and other compatible slots.
5. Drag the **Gear Check** title to move the panel. The panel keeps its distance from the game's upper-left corner when you move or resize the window. It stays inside the monitor's work area. Gear Check saves the position in `%LOCALAPPDATA%\poe\gear-check-position.txt` and restores it on restart.
6. Click the question field to type and press **Enter** to ask. Click back into the game to compare another item. Scroll the transcript to revisit earlier turns.
7. Click the red **×** to hide the panel. Press **F9** alone in the game or panel to show or hide it. The panel disappears while another app is active. Hiding keeps history and copy detection active.
8. To stop Gear Check, right-click its tray icon and choose **Quit**. This cancels any comparison or Codex request in progress.

Gear Check adapts the [Path of Assistant overlay](https://github.com/ariftahab/path-of-assistant/blob/f52a4a0e4c776b3ab10cfc50e5b9e5b72b4d7378/backend/overlay_app.py) approach to a frameless WebView2 window with a local page, a Windows tool window and a saved position. See the [MIT notice](docs/path-of-assistant-LICENSE.txt). Keep the assets folder beside `overlay.py`.

## Set up a build in the overlay

1. Press **F9** and choose **Set up build**.
2. Pick the skill you use most. Gear Check starts with the selected skill and recalculates when you choose another one.
3. Choose **Balanced**, **More damage**, **Stay alive** or **Move faster**, then **Save build**.

Copy an item to use the new settings. For a basic comparison, copy an item without setting up a build. **Edit build** reopens your choices. Hiding the panel keeps the draft. A copy during editing uses your last saved choices.

Gear Check uses your current class and weapon set. If an old profile no longer matches, choose **Start over from current gear** in Settings. Gear Check infers damage types, costs and defences, assumes regeneration for paid skills and keeps enough Spirit for current reservations. Open **Advanced** to adjust these assumptions, protect other skills, lock gear, set limits or rank crafting goals. If the skill has no damage estimate, the judge compares other stats.

In **Settings**, **Import JSON** opens a draft for review. **Export JSON** writes the last saved answers. A moved save needs a new profile or an import. Profiles live in `%LOCALAPPDATA%\poe\profiles\<save hash>\build_profile.json`. Local permissions and the character binding stay in `local_settings.json` beside it. See the [contract and example profiles](docs/gear-evaluation-contract.md).

The local judge checks equipment requirements before locks, Spirit, sustain, and defensive floors. Then it weighs damage, survival, and movement for the current stage. **REVIEW** means the evidence does not support a recommendation. If the active build changed, update the selection in PoB2 and save again. Crafting potential never overrides an equip decision.

* Open **Settings** to override progress for this session. **Automatic** uses a recent combat area, the last confirmed character level, your fallback stage, then the level in the save. A town retains the preceding combat stage until it expires. Stage changes priorities without changing the saved tree or stats.
* Open **Settings** to opt into stage tracking. Select **Use Client.txt**, choose the log, enter the exact character name and click **Use this character**. The reader checks local English session, area and level events. It ignores chat. Use **Switch character** after an in-game switch. This setting is separate from the existing live gear shortcut described below.
* **Load wiki art** shares the English base or unique title and skill title with poe2wiki. It caches validated inventory icons locally. Missing images leave the original belt or crest in place. Game artwork belongs to Grinding Gear Games.
* **Explain tradeoff** shows what Codex will receive. Confirm to share the slot ID, verdict, stage, build tags, limits, selected numerical facts, uncertainty codes and craft status. Codex can select a secondary fact and a follow-up. The grade stays local. No login or network connection is needed to compare items.

Gear Check runs in its own process. It never hooks the game renderer. The keyboard listener passes Ctrl+C and F9 through unchanged. Gear Check reads fresh clipboard text at most once per physical press and ignores repeats and injected keys. It skips stale copies, changes of focus and copies owned by another process. When Windows reports no clipboard owner, the overlay relies on PoE2 focus and a fresh clipboard sequence. It cannot identify who wrote that text.

If you copy again before the overlay reads, only the latest copy is available. On a missed or busy copy, release the keys and copy the item again.

Comparisons run locally. Gear Check never sends game input, reads game memory or changes game files. Only live mode calls GGG services. See the [GGG overlay rules](https://www.pathofexile.com/developer/docs).

**Ask Codex** sends the question, recent conversation and PoB2 results, including item names, stats and tooltip lines, to Codex CLI. The raw clipboard and build file stay local. The panel keeps up to 12 turns in memory. Each request uses `codex exec --ephemeral` with the existing ChatGPT login, `gpt-6.3-astra` and medium reasoning. No API key or T3 Code process is required. If Codex is unavailable, comparisons still work.

### Use live gear

Start Gear Check with `python overlay.py --live Example` or use the live shortcut. Gear Check checks the PoB2 login in your Windows Documents folder under `Path of Building (PoE2)\Settings.xml` and its own encrypted cache. It tries the login with the later expiry first. If needed, approve the PoB2 login in the browser once. The callback uses localhost ports 49082 through 49084. If sign-in fails, zone tracking continues. Click **Refresh** to retry.

Gear Check requests the named character from the PoE2 API at startup, on zone entry and when that character levels up. Click **Refresh** after changing equipment in place. Gear Check combines pending requests and waits at least ten seconds between starts. During a refresh, it holds the latest copied item for comparison against the new gear.

The API can lag behind the game. **Stale** means the last refresh failed. Comparisons use the last successful import from this session. If the first import fails, click **Refresh** to retry.

The header shows your character level and the current zone ID with its area level. **Stage** keeps the last combat area when you enter town or a hideout. Gear Check looks for `logs\Client.txt` in Steam libraries and standard standalone installs. It checks the last 512 KiB at startup and follows new English system records. It ignores chat and other characters' level-ups. Zone records belong to the game client, so restart with the right `--live` name if you switch characters.

If the log is missing, startup and **Refresh** still work. Pass `--client-log` to either command to choose the file.

```powershell
python overlay.py --live Example --client-log "D:\Games\Path of Exile 2\logs\Client.txt"
```

PoB2 imports the tree, jewels, equipment and skills into a fresh build. It picks the skill group with the most gems and uses its default configuration. The overlay can select another enabled skill without editing this file. Use a saved build for a specific weapon set or encounter. Gear Check replaces a separate XML per character in `%LOCALAPPDATA%\poe\live` only after a successful import.

Gear Check uses PoB2's OAuth permissions and only requests character data. It leaves PoB2 settings and saves unchanged. Refreshed tokens stay in `oauth.bin` in the same local folder, protected by Windows for your user account. If a refresh invalidates the old token, PoB2 may ask you to sign in again. To forget the Gear Check login, quit and remove `oauth.bin`. Gear Check can still reuse a valid PoB2 login.

### Replay the recorded belt copy

Run these commands on a Windows desktop. Screen checks choose a non-primary monitor when one exists. The build replay creates a temporary profile, edits it, and compares a belt. Omit `--art` to skip the public wiki requests.

```powershell
python -m pip install -r requirements.txt
python verify_build.py --art
python verify_build.py --live UigBot --skill "Ice Nova" --art
python verify_overlay.py fixtures/stormweaver.xml --chat
```

The live replay needs an existing login. Replace the example name and skill with your own. It writes a temporary profile and uses the normal live cache.

The replay checks panel position, focus, F9 toggling and the verdict after a fresh Ctrl+C. It passes both shortcuts, repeats and releases to the same keyboard callback as the live overlay. A test adapter supplies the game bounds, foreground state, clipboard sequence and recorded belt text. The test never sends keys or touches the system clipboard. It runs the real engine and captures only the overlay window. Check `.audit/verdict.png` for **BETTER**, Onslaught Tether and +86 effective hit pool. The two Codex turns appear in `.audit/chat.png` and `.audit/follow-up.png`. Omit `--chat` for a local check.

## Compare your gear

1. Save your build in Path of Building 2. Select the skill, weapon set and configuration you want to compare before saving.
2. Run the command below with the path to your XML file. A text file containing a PoB2 export code also works.
3. Paste the full English item text into the terminal. Press Enter on an empty line to finish. For text with internal blank lines, use an item file.

```powershell
python compare.py "C:\Builds\My build.xml"
```

You can also pass a UTF-8 item file or pipe text into the command. Use `--tooltip` for the original PoB2 lines. Use `--json` for the bot.

```powershell
python compare.py fixtures/deadeye.xml fixtures/upgrade.txt --tooltip
python compare.py fixtures/deadeye.xml fixtures/downgrade.txt --tooltip
Get-Content -Raw fixtures/ring.txt | python compare.py fixtures/deadeye.xml --json
```

Each command starts a fresh PoB2 calculation. It reads the supplied build and text locally. It never reads your clipboard, connects to GGG, opens game files or saves changes to the build.

## Read the result

PoB2 chooses compatible slots. A ring can produce two different comparisons. The tool records the before and after values passed to PoB2's own item tooltip. It calculates changes before rounding. Resistance changes are percentage points. The tooltip also reports changes to resistance above the cap.

PoB2 supplies the stats. The CLI weighs the gains and losses for each slot. The JSON includes the active `ascendancy`, the applied `profile`, and each swap's `factors` and main `reason`.

### Can you equip it?

The CLI checks requirements before it ranks a swap. Each slot gets an `unusable` verdict if you lack the item's level or attributes, or if the swap breaks a requirement for your skills or remaining gear. The reason names the missing requirements. The JSON lists them in `unmet_requirements`. A wearable swap has an empty list.

```powershell
python compare.py fixtures/stormweaver.xml fixtures/armour.txt --tooltip
```

Honour Shroud would add 151 effective hit pool. The level 34 Stormweaver has 7 Dexterity. PoB2 requires level 63 and 54 Dexterity for the jacket. The CLI still shows the hypothetical stats and stock tooltip.

The candidate must meet its requirements without counting attributes from either item in the replaced slot. The CLI also checks whether the swap disables the selected skill or removes the item that grants it.

An existing attribute shortfall for a skill or another item only blocks a swap if it gets worse. For example, Freezing Mark already needs more Dexterity than the saved Stormweaver has. Replacing Onslaught Tether with Havoc Strap leaves that shortfall unchanged.

PoB2 v0.26.0 counts support gems across weapon sets. A support gem on an inactive set can therefore affect the verdict.

### How the build affects the verdict

The CLI uses Full DPS when available. Otherwise it uses the selected skill's combined DPS or hit DPS, with minion damage for a minion skill. For survival, it uses effective hit pool in the saved encounter. If either value is missing or infinite, it uses life plus energy shield.

Each change counts in proportion to the larger of the two values. For example, gaining 20 DPS at 100 DPS can outweigh losing a tenth of your effective hit pool. The same gain at 1,000 DPS cannot. The table and percentages still show the original PoB2 changes.

The CLI also checks how far fire, cold, lightning, and chaos resistance fall short of their individual caps. It takes the root mean square of the gaps, so closing a larger gap matters more. A drop of one percentage point in that measure counts as a 1% defensive gain. Effective hit pool already reflects resistances, so only the larger defensive gain and the larger defensive loss count. The CLI adds the damage and defence changes. A tie gives `unchanged`.

The Stormweaver profile prioritizes continuous casting. If mana regeneration stops covering the selected skill's cost per second, the swap is a downgrade. Restoring coverage gives an upgrade. This assumes regeneration alone, without flasks or leech. When coverage stays the same or PoB2 lacks a positive cost or regeneration data, the normal tradeoff decides. Other ascendancies use the generic profile.

Check the tooltip for modifiers PoB2 cannot model. Flasks and charms use activation comparisons and have no equipment verdict.

The CLI and JSON warn when PoB2 changes quality, omits a copied rune line from its tooltip, or fails to allocate a saved passive. A missing rune line can also mean PoB2 combined or reformatted modifiers. The calculations follow PoB2's default paste settings, including augment copying and quality normalization.

## Reproduce the checks

Every pull request runs both commands on Windows.

```powershell
python -m unittest -v
python verify.py fixtures/stormweaver.xml
```

The [verify-poe skill](.agents/skills/verify-poe/SKILL.md) checks a level 34 Ember Fusillade Stormweaver. The public XML preserves the saved gear, skills, tree and configuration. It omits import history, item identifiers and tree view settings. Keep original saves in the ignored `builds/` folder.

The sample Havoc Strap replaces Onslaught Tether. The verifier repeats the swap on a temporary copy without the staff's 66% increased Mana Regeneration Rate. Ember Fusillade costs 23.375 mana per second in both builds.

| Stormweaver build | Mana regen before | Mana regen after | Belt verdict |
| --- | ---: | ---: | --- |
| Saved | 38.4/s | 34.5/s | Upgrade |
| Without the staff's regeneration modifier | 25.5/s | 22.9/s | Downgrade |

Both swaps give +86 effective hit pool (+14.1%), +36 life, and 50 less mana. A separate Lua state loads stock PoB2 without the comparison hook. The verifier checks the full tooltip, the JSON stats, and the displayed values against that calculation.

The verifier also checks Honour Shroud and a belt swap that breaks Freezing Mark. On a temporary copy, the equipped belt grants 21 Dexterity in place of 12 Strength. Havoc Strap drops Dexterity from 28 to 7, below the skill's requirement of 28.

Open the same build in PoB2 v0.26.0 with the saved tree and default paste settings. Paste each item in **Items** and enable stat differences with **Ctrl+D** if necessary. Compare the lines for the same slot. PoB2 can adjust quality and copy augments on paste. Other versions and settings can give different numbers.

The test uses a [level 96 Ice Shot Deadeye](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2232) decoded from a public export. The saved tree is version 0.5. The expected numbers come from v0.26.0 recalculating that build. The XML also contains older cached stats.

| Item | What the test checks |
| --- | --- |
| [Eagle Bane](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/pull/2175) | Advanced copy text, +23,111.7 total DPS including Ignite. PoB2 flags reduced projectile range as unsupported. |
| [Armageddon Song](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/1255) | Standard copy text, -23,515.1 total DPS including Ignite. The original character's unmet level tag does not apply to this Deadeye. |
| [Sol Turn](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/558) | Each ring slot loses different resistances. |
| [Honour Shroud](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/992) | The body armour loses 220 life and gains 487 energy shield. Effective hit pool drops 28.3%. PoB2 omits the lightning rune line during parsing. |

Additional cases cover [Gas Arrow Full DPS](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2260), [a Lich with an empty offhand](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/2796), and [a Ranger with Rhoa Mount](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/issues/1255). For the minion test, the export's selected skill group changed from 8 to 7.

## Install the shared engine

Install Git. Run these commands in any checkout under your Windows account.

```powershell
python pob.py
python verify.py --doctor
```

Every checkout and worktree uses `%LOCALAPPDATA%\poe\PoB2\v0.26.0`. Setup reuses a clean install of [PoB2 v0.26.0](https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/3d6df1a6600976d50131baa5698e606f31e51db5). Doctor prints that path and commit `3d6df1a6600976d50131baa5698e606f31e51db5`. The source tree supplies the Lua runtime, headless scripts and game data. The desktop app updates separately.

If setup reports a damaged or mismatched engine, inspect the directory and save any local changes. Move it aside before rerunning setup.

Leave old `.pob` directories alone until all branches you use have this change. Never link a worktree to the shared engine. Git for Windows can follow a junction during `git worktree remove` and delete the target's contents. Remove legacy junctions themselves before removing those worktrees.
