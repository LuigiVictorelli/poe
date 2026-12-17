# Gear Check | PoE2 build and equipment contract

**Proposed v1 · 17 December 2026 · Windows, Tkinter, PoB2 v0.26.0**

For each compatible slot, answer three questions. Can I equip this item? What would it change for my build right now? Is it worth keeping to craft? A copied belt can improve survivability and still break continuous casting. Show that reason before the stat table.

[Questionnaire](#in-overlay-questionnaire) · [Live stage](#live-stage) · [Breakpoints](#gear-breakpoints) · [Builds](#build-coverage) · [Judge](#hybrid-judge) · [Artwork](#item-artwork) · [Schema and examples](#portable-profile) · [Checks](#acceptance-checks)

## Ownership

| Authority | Owns | Boundary |
| --- | --- | --- |
| Saved PoB2 build and copied item | Equipped gear, skill group, active set, tree, encounter settings, compatible slots, requirements and numerical changes | Recalculate each swap in the same saved configuration. Never change the save. |
| `build_profile.json` | Player intent, protected capabilities, resource policy, goals, fallback stage and crafting interests | One portable file per build. It contains no observed level, zone, credentials, account, character name or paths. |
| Local `Client.txt` reader | Last matched level and area evidence for the selected character | Context only. A zone cannot prove a quest reward, equipped item, passive or actual resistance. |
| Local judge | Gates, score, evidence, confidence and craft potential | Complete the comparison offline. An optional model interprets verified tradeoffs on request. |
| poe2wiki | Optional inventory image | Art can fail independently. It supplies no stats. |

Keep one overlay instance, one Tk root and one event loop. [Overlay.tick and render](../overlay.py) already accept copies and poll workers. [chat.py](../chat.py) invokes [compare.py](../compare.py) and the existing Codex CLI in short-lived processes. [compare.lua](../compare.lua) collects PoB2 tooltip comparisons. Keep that boundary. Add no server, WebView, background service, game input, memory access, hands-off gear sync or positioning changes.

For a future implementation, use the standard library for log and HTTP work. Load `jsonschema` 4.x for v1 validation and Pillow only for opt-in art decoding. Keep both off the Tk thread. If unavailable, offer saved-build-only mode or placeholder art, respectively. `requests` is for the diagnostic probe only.

Keep the visible third-party notice and [GGG overlay rules][policy]. Explain local log use before enabling it. Keep one fresh clipboard read per manual Ctrl+C in the game. A log event never initiates a comparison, network request or game action.

This contract targets checkout `2393995`. The comparison interfaces also exist in `98d12d7`, which adds a reusable engine. The research baseline is [GGG's 1.0 release][patch], its [six-act campaign][release] and the [engine pinned by this checkout][pin]. Sources below distinguish GGG's game text and data, sometimes mirrored by PoE2DB or exported in PoB2, from PoB2 calculations. Stage cutoffs, scores, floors in examples and time limits are product choices. Recheck the data and replay the examples on a patch change.

## In-overlay questionnaire

**F9** opens the existing panel. A missing profile shows **Set up build**, **Import JSON** and **Use saved build only** above the transcript. The last option keeps today's local comparison available. With a profile, **Build** opens **Edit**, **Import JSON**, **Export JSON** and **Local settings**. Never open the form on a copy.

Replace the transcript and Ask field in place with a scrollable Tk frame. Keep the header, scale, close button and fixed **Back**, **Next**, **Cancel** row. Show the step number and title. Use inline radio buttons, checkboxes, entries and expandable lists. Lists must work inside the non-activating panel. A deliberate click requests focus through the same path as `Panel.type_question`. A copy, a log update or an image callback cannot take focus.

| Step and exact prompt | Controls, defaults and branches | Profile fields |
| --- | --- | --- |
| 1. **Who are you building?** | Start with the active save. Choose one class from the roster below. Show only its ascendancies plus **Not ascended** (`null`). Under Witch, show **Abyssal Lich** as a Lich variant. **Other class or ascendancy** reveals typed class and optional ascendancy. A class change clears the old ascendancy. | `version` = 1, `character`. Use `class` and `ascendancy` for known pairs. Use `custom_class` and `custom_ascendancy` for an unknown label. |
| 2. **Which skill and weapon set should win?** | Preselect the saved main skill and numbered set. List enabled skills for that set. **Other** accepts a skill name. Show set 3 only when the save exposes it. Ask **How does it deal damage?** Select one or more delivery tags and any damage types after conversion. Leave damage empty for a pure support. | `skill`, `weapon_set`, `delivery`, `damage` |
| 3. **Which result describes your damage?** | Choose **Selected skill**, **Hit only**, **One minion**, **Full rotation** or **Utility only**. Suggest minion for a minion or companion, full for mixed sources or triggers, utility for support alone, otherwise selected skill. Show the PoB2 source. Warn when it is missing. Never auto-enable skills. | `metric` = `player`, `hit`, `minion`, `full` or `utility`, respectively |
| 4. **What must keep working?** | Check additional skills and slots to protect. Lock an empty slot to keep it empty. Suggest enabled persistent skills, initially unchecked. The main skill is always protected. Ask **How much Spirit must stay free after reservations?** **Report only** stores `null`. **Keep reservations** defaults to 0. **Save room for another skill** asks for its extra Spirit cost. | `protected_skills`, `locked_slots`, `spare_spirit` |
| 5. **How do you pay for the skill?** | Ask separately for mana and Life. Show the saved per-use and per-second costs. Suggest **No spend** for a verified zero, otherwise require a choice. **No spend** stores `null`. **Regeneration** asks for a buffer. **Burst** adds seconds, default 3. **Conditional** adds one source, leech, flask, on hit or other. Buffers default to 0. Explain that a Life payment must leave at least 1 Life. | `mana` and `life` separately. Use `mode` and `keep` plus only the branch's `seconds` or `source`. |
| 6. **What keeps you alive?** | Select at least one defence layer. Show matching stats beside it. Ask for elemental and chaos floors independently. **Stage guide** is soft and selected by default. **At cap** and **At least X%** are hard. **Advanced** offers minimum net movement percentage and minimum survivable hits by damage type. Blank means no hard limit. | `defences`, `limits.elemental`, `limits.chaos`, `limits.speed_pct` (`null` if blank), `limits.max_hit` (omit blank types) |
| 7. **What matters most?** | Choose balanced (default), damage, defence or speed. Choose **If live context is missing** from the stage table or **Use saved level** (`null`, default). **Show crafting options** reveals ordered targets with **Up** and **Down** controls. Off writes `[]`. | `focus`, `fallback_stage`, `craft` |
| 8. **Review this build** | Show active save, differences from the draft, skill, set, stage source, protected floors, conditional assumptions and missing evidence. **Edit** returns to the relevant step. **Save build** validates, writes and returns to the transcript. Show **Saved for next copy**. | The complete [v1 object](#portable-profile) |

The schema defines the option sets and numeric bounds. Collect at least one delivery tag. Picking **Show crafting options** requires at least one target. Start from the active profile on **Edit**. For new builds use confirmed save data where available. Require an explicit choice for anything the save cannot supply. Render `es` as Energy Shield and `dot` as damage over time. Trim and normalize typed labels to Unicode NFC. Compare normalized labels case-insensitively, preserve the saved spelling and reject duplicate names. Map an unascended save to null. Known names must use the roster pairing, even on the custom path. An unknown custom pair remains usable when the engine identifies the same build. Resolve `skill` and protected names against enabled groups in the specified set. Accept the English gem or granted skill name only if it resolves uniquely. Use the group and active effect IDs in the comparison. Never choose the first same-named gem. A different active set, main group or class blocks activation. Show **Update the active selection in PoB2 and save**, then recheck. A later mismatch gives **REVIEW**.

**Slot identity.** Store [PoB2 slot names][slots], never the display label. The two hand slots are `Weapon 1` and `Weapon 2` in set 1. [PoB2 appends][suffix] ` Swap` in set 2 and ` Set 3` in set 3. The schema rejects labels for the wrong set. Other slots use the shared names in the schema. Show only slots present in the active configuration. On a set change clear hand locks and recheck shared locks. Reject unknown names. A valid but missing slot, such as Ring 3 on a two-ring build, blocks activation until resolved. A lock protects its current occupancy, including an empty hand.

### Navigation and saving

Tab and Shift+Tab move focus. Space selects. Enter advances a valid step and saves only on the focused final button. Focus the first error and explain the range or missing choice inline. Back preserves answers. Changing an earlier branch clears hidden values and rechecks dependent choices. A set or skill change rechecks payment, metric, skills and locks.

Escape or Cancel offers **Discard draft** and **Keep editing** if dirty. F9, close and loss of game focus hide the form and retain its in-memory draft. Quit discards it. New copies still use the last saved profile. Show a pending-result count without replacing the draft.

Store the file at `%LOCALAPPDATA%\poe\profiles\<build-key>\build_profile.json`. The build key is the full SHA-256 hex digest of the UTF-8 `normcase(realpath(save_path))` on Windows. Updating the same save keeps the profile. A moved save starts unbound. Use owned file pickers for import and export, suspend the panel's hide-on-blur only for its own picker and resume on return. Preserve the overlay's paste restrictions.

Import reads one UTF-8 JSON object up to 64 KiB. Reject duplicate keys, non-finite numbers, invalid text, unknown versions or fields and schema failures before changing state. Show the failing field and keep the old profile. Schema validation precedes the name, pairing and save checks above. A valid import opens step 8 as a draft. Show any save mismatch and require a compatible selection before activation. Export writes the last saved profile only, with overwrite confirmation. Never export a draft or local settings.

Write a validated temporary file beside the destination, flush, sync, close and replace atomically. On failure retain the prior file and draft. A corrupt file at startup offers **Repair** or **Use saved build only**. Do not overwrite it automatically. Resolve defaults before save. An unsupported version requires an explicit migration or a new draft.

**Local settings** contains independent switches for **Use Client.txt** and **Load wiki art**, both off until opted in. Explain what leaves the device. A shared profile cannot grant either permission. Codex remains a separate, explicit action.

## Live stage

**Use Client.txt** asks for the local `logs\Client.txt` file and the current character's exact name. Show **Read level, area and session events locally. Ignore chat.** Require **Use this character** for the current game session. The file path and binding stay in local settings. Display the bound name locally with **Switch character**. A silent in-game switch can go undetected. Require rebind on a switch. A class label can change to its ascendancy as a character progresses.

### Event contract

The first 18,388 lines checked in an English Windows client log on 17 December contained 83 named level events, 285 generated areas and zero `You have entered` events. These are redacted observed payloads. A generated area can differ from the player's level.

```text
[DEBUG Client <pid>] Generating level 35 area "Conquerors_Ziggurat" with seed <n>
[INFO Client <pid>] : <character> (Stormweaver) is now level 34
```

1. Read in a worker with shared read, write and delete access. At opt-in, inspect the last 256 KiB, skip a partial first line, then tail by byte offset. Buffer split UTF-8 and incomplete final lines. Publish immutable events. Never retain chat, IPs, seeds or raw lines.
2. Require a full English line with local `YYYY/MM/DD HH:MM:SS`, decimal counter, hexadecimal field and the exact severity and payload above. Match the game PID. Require decimal levels and seed, a quoted ASCII area ID (`[A-Za-z0-9_]+`) and character level 1 through 100. Reject chat prefixes and trailing text. Unsupported locales use fallback.
3. Match the escaped bound name exactly and accept its base class or chosen ascendancy. Ignore other names, including possible party events. A conflicting class or level regression for the **bound name** invalidates the session. A zone alone cannot identify a character.
4. Reset on **Switch character**, new game PID, log replacement, truncation, a timestamp followed by `***** LOG FILE OPENING *****`, or an INFO payload starting `Abnormal disconnect: `. `Connecting to instance server` is an ordinary transfer. On reset clear live evidence, session override and confirmation, then require a new confirmation. On read failure clear live evidence, show **Log unavailable** and retry with backoff.
5. Bootstrap only after the last reset in the scanned window. Discard future or out-of-order timestamps. Break ties by byte offset. At bootstrap skip events more than 30 minutes old. Keep the last matched level until reset. Expire combat evidence after 30 minutes of event age using a monotonic clock after ingestion. Show level, area, stage, source and age. Label retained levels as last known.

### Area classification

Resolve exact IDs in [PoB2's world area registry][areas]. Apply the first matching row. Use case-sensitive matches. Regular expressions must match the entire ID. Unknown IDs always clear area evidence.

| Match in priority order | Effect |
| --- | --- |
| `CharacterSelect` or `G_login` | Reset the session. |
| `isHideout`, IDs ending in `_WorldMap` or `_town`, or starting with `MapHideout`, `PlayerAtlasHideout`, `Conquerors_TownMap`, `Sanctum_` or `IncursionHub` | Hold the previous combat stage without extending its lifetime. |
| `CurrentTown`, `PersonalHideout`, `GuildHideout__`, `Abyss_Hub`, `MapLeaguePortal`, `MapVoidReliquary`, `Conquerors_Endgame_Recruit`, `G2_13`, `G3_10`, `G3_10_Airlock` or `G4_4_3` | Hold as above. |
| Exact tag `pinnacle_boss` | Pinnacle, including non-map bosses. |
| `isMap` or indexed act 10 | Use generated **area level** for the maps or endgame band. This includes [logbooks][book] and [castle encounters][castle]. |
| Indexed act 1 through 6 and full match `G[1-6]_[0-9][A-Za-z0-9_]*`, `Conquerors_.*`, `ExpeditionSubArea_Kalguur_Act[1-4]` or `Abyss_Intro` | Use the indexed act. [`Conquerors_Ziggurat`][side] gives Act 3. |
| Every other known area, including [`IncursionTemplePresent`][temple] | Clear combat evidence and fall back. A database act field alone can mislead. |

### Stage selection and weights

Show **Auto** and **Override for this session** on the stage label in the header. The override lists all six stages. At copy time use the first available source and freeze it for that comparison.

1. **Override for this session** until **Auto**, a session reset or a build change.
2. Fresh combat area.
3. Last confirmed **character level** using the fallback bands below.
4. `fallback_stage`, then saved PoB level. If both are absent, show **Choose stage** and only the saved comparison. Mark all estimates. Level alone never proves a pinnacle fight.

| Stage | Combat evidence | Character-level fallback | Elemental / chaos guide (%) | Damage | Defence | Speed | First check |
| --- | --- | --- | --- | ---: | ---: | ---: | --- |
| `early` | Acts 1 and 2 | 1 to 31 | 25 / 0 | 4 | 3 | 3 | Usable weapon, first reservation, boots |
| `mid` | Acts 3 and 4 | 32 to 53 | 50 / 0 | 4 | 4 | 2 | Main skill costs, largest resistance hole |
| `transition` | Acts 5 and 6 | 54 to 64 | 75 / 20 | 3 | 6 | 1 | Recheck all caps and maximum hits before maps |
| `maps` | Endgame area below 79 | 65 to 84 | 75 / 30 | 4 | 5 | 1 | Sustain, caps, clear speed and craftable gaps |
| `endgame` | Endgame area 79 or higher | 85 to 100 | 75 / 50 | 5 | 4 | 1 | Damage under the saved conditions, overcap and weak hits |
| `pinnacle` | Tagged boss area | No automatic band | 75 / 75 | 4 | 5 | 1 | Single-hit survival, boss uptime and resource buffer |

The percentages are soft targets for each elemental resistance and for chaos. The next three columns are relative score weights. Early speed matters for travel. The transition gives survival the largest weight as penalties accumulate. The boss preset keeps more weight on defence than ordinary endgame. [`G3_1`][town] selects mid. `G3_town` cannot set character level to 44. Two synthetic map events exercise the registry. [`MapRustbowl`][rust] at area level 80 selects endgame. [`MapUberBoss_Monolith`][maps] selects pinnacle even at 74.

Keep **Missing Spirit reward in save** under the stage menu. It marks Spirit evidence incomplete for this save until the player clears it or confirms a new save. Keep this flag local and show it beside the signed balance. It never changes a stat.

Stage changes priorities only. Show **Saved level X · live Y** on disagreement. If a level requirement would pass on just one side, keep the saved result labelled and request a fresh PoB save before recommending the swap. Never substitute a live level into a calculation with the old tree and gear.

## Gear breakpoints

Evaluate the whole equipped set twice. Report both values, their units and the limiting condition. A threshold comes from the game, the saved configuration or a player's stated floor. Label the source.

### Spirit and active skills

[Spirit and weapon sets][spirit] govern persistent effects, including many minions. The three [campaign skulls][skulls] add 30 in [Act 1, Freythorn][firstquest], 30 in [Act 3, Azak Bog][secondquest] and 40 in [Act 5, Blighted Crypt][crypt]. That gives 30, 60 and 100 cumulative Spirit if claimed. The [1.0 reward list][quests] also shows **Uhtred's Boon**, a separate +10 from Expedition Remnant encounters. All four together give 110 before other modifiers.

The [pinned reward table][oldquest] still labels the third skull Interlude 3. Trust the simulated balance for the saved comparison. Never grant rewards from a zone or add them to an existing total. If the player reports a missing reward that could change a gate, mark that margin unknown and request an updated save.

An [Omen Sceptre][sceptre] supplies 100 base Spirit. Ordinary [body armour and amulet prefixes][spiritmod] start at item level 16. Check the active weapon set, support costs, minion count, efficiency and granted skills after a swap. For [1.0][patch], read the [selected spectre's cost][spectre]. [Embrace the Night][night] removes Spirit. Invoker and Shaman can change which slots supply it.

Use the signed [`SpiritUnreserved`][reserve] on each side. `SpiritReserved` is clamped to available Spirit and can hide a shortfall. For `spare_spirit = s`, margin = unreserved − s. Zero protects the current reservation total. Null reports free Spirit without a floor. Never subtract active reservations twice. With 90 reserved, a change from 100 to 89 total changes free Spirit from +10 to −1. A planned extra 30 requires 120 total. If the swap drops a skill or a minion to make the budget fit, compare the protected skill identities and configured counts separately.

### Skill costs and recovery

Use [PoB's cost per second][cost] for the selected action, including its modeled attack, cast, cooldown or reload cadence. Recheck it after skill levels and speed change. [Base mana regeneration][constants] in the pin is 240% per minute, or 4% per second before modifiers. Use [calculated recovery][recovery] for the verdict. Leech, flasks, on-kill recovery and downtime need separate evidence.

For each paying resource let `P` be its payable pool, `U` its upfront cost, `C` its cost per second, `R` its regeneration recovery per second, and `B` the requested buffer. Use [`ManaCostPayablePool`][payable] or [`LifeUnreserved`][reserve]. Set `B = max(1, keep)` for Life. Use `keep` for mana. Compare these margins on both sides.

| Choice | Hard margins | Meaning |
| --- | --- | --- |
| No spend | None | Verify zero spend. Newly required spending or a conflicting build needs review. |
| Regeneration | `P − B − U` and `R − C` | Pay once and sustain continuous use. Equality passes. |
| Burst for T seconds | `P − B − U − T × max(0, C − R)` | Conservative estimate. Hold one upfront use in addition to the projected drain. |
| Conditional | `P − B − U` only | State the assumed source and show `R − C` if known. Never promise uptime against a boss. |

Test both Life and mana when both pay. Treat missing rates, percentage costs without a conversion, alternative resources, uncertain trigger frequency or an unmodeled rotation as unknown wherever needed. A zero cost is distinct from missing data. [Blood Magic][bloodmagic] can remove mana. [Mind Over Matter][mom] can make mana part of survival. Preserve a defensive buffer when appropriate. A regeneration deficit alone cannot veto an explicitly conditional build.

### Defences and resistances

* **Life, Energy Shield and hit size.** Compare unreserved Life, Energy Shield (ES), recovery and the [maximum hit taken][maxhit] for each relevant damage type. Use the same enemy, distance, buffs and uptime. A 4,000 physical hit floor fails at 3,999 even if average effective hit pool (EHP) rises. Check [ES recharge and chaos damage][es]. With [Chaos Inoculation][ci], skip chaos damage and chaos resistance scoring, confirm immunity and never value extra Life as a larger pool.
* **Armour and avoidance.** In the [pinned armour model][armour] with [ratio 10][caps], 10,000 armour alone mitigates 50% of a 1,000 physical hit and 25% of a 3,000 hit. [Evasion][evade] can avoid a hit. [Deflection][deflect] prevents part of a hit. [The game constants][baseavoid] give a 95% default evasion cap and 40% base damage prevention on deflect. [Both chances][chances] depend on attacker accuracy. For [block][block], check the [calculated maximum][blockcalc] and bypass cases. Keep maximum hits visible when avoidance improves. Report changes to the chosen layers, including ward, without adding raw ratings to EHP.
* **Caps.** Fire, cold, lightning and chaos normally cap at [75%][constants], with a [90% maximum][maxres] in the [pinned constants][caps]. Read each effective resistance and its own missing points. In this engine `cap = Resist + MissingResist` per element. Use [ResistTotal and ResistOverCap][rescalc] for excess. At 75% resistance a 100-point elemental hit leaves 25 before other mitigation. At 65% it leaves 35, a 40% increase. An uncapped change from 90 to 80 at a 75 cap loses 10 buffer points and leaves effective resistance unchanged.
* **Progression.** The [PoB2 penalty selector][penalty] offers 0, −10, −20, −30, −40 and −50 percentage points for Acts 1 through 6, then −60 for endgame. [Setup defaults to −60][setup] for elemental resistances if unset. Chaos starts without this penalty. At −60, 135 before penalty reaches a 75 cap absent other effects. These are simulation inputs. Never subtract a penalty again. Flag a mismatch with the expected act and ask the player to verify the character sheet and save settings. A backtrack does not prove a penalty change.

### Movement and crafting

The ordinary [boot speed prefix tiers][boots] are 10, 15, 20, 25, 30 and 35% at **item levels** 1, 16, 33, 46, 65 and 82 respectively. These are eligibility breakpoints. Read the item's level separately from the level needed to equip it. Compare the [effective movement multiplier][movement] after body armour, shield and action speed effects. Express net speed as `100 × (EffectiveMovementSpeedMod − 1)`. A move from 1.15 to 1.25 adds 10 percentage points. Keep sprint, temporary buffs and movement while using a skill distinct.

Craft potential is a second result per item. It never pays a current shortfall or reverses an equip verdict.

1. For ordinary modifiable equipment, start with [one prefix and one suffix on magic, three of each on rare][rarity]. Apply explicit limit changes and [base exceptions][affix]. Restrict v1 to understood magic and rare equipment. Treat unique, normal, corrupted, mirrored or explicitly unmodifiable items as outside this craft path. This rule makes no claim about special currencies.
2. Count verified **modifier groups**, including fractured and desecrated explicits, once each. A hybrid prefix can have two lines. Implicits, runes, enchantments, sockets and quality do not occupy ordinary affixes. Apply any change they make to the legal limit first. For each side, open = legal limit − occupied. Negative counts, ambiguous groups, unidentified items or incomplete ordinary copies give **Unknown**. Ask for an advanced copy. Never infer three open slots from three visible stat lines.
3. With `craft = []` hide the result. Otherwise return **Unavailable** for a closed or excluded item, **Open** for known room, or **Target possible** for the first ordered target with a legal candidate mod. Require the correct side, base tags, positive spawn weight, item level, no group conflict and a supported add-mod operation. Name the side, target and eligible tier. An [Exalted Orb][exalt] adds a random modifier to a rare. Never promise a roll, price or deterministic fix.
4. Within one equip grade, rank **Target possible** above **Open**, then **Unavailable**. Prefer an earlier matching target, then more open slots on its side. Preserve copy order on ties. Unknown stays unranked. During leveling point out an immediately usable base. In maps highlight room for a specific missing stat. At endgame show the exact tier and conflict that limits the craft.

For example, [Life and mana][basicmods], [local armour][defencemod], [weapon physical damage][weaponmod], [spell levels][spellmod] and [minion levels][minionmod] can be prefixes. [Attributes][attrs], [resistances][basicmods] and [mana regeneration][regenmod] can be suffixes.

At item level 65 an eligible rare boot with two prefixes, three suffixes and no existing speed group can roll up to 30% ordinary speed. A resist suffix cannot fit. [Miracle Charm](../fixtures/focus.txt) already shows three of each, including a desecrated suffix. [Eagle Bane](../fixtures/upgrade.txt) has three prefixes and four suffixes. Its rune raises the suffix limit to four, leaving no room. [Havoc Strap](../fixtures/belt.txt) lacks group labels. Its open sides are unknown.

## Build coverage

Use [GGG's class roster][classes] and the [1.0 passive tree][tree]. The pin has ten classes and 26 regular ascendancies plus the switchable Abyssal Lich variant. Before ascending, route solely by the answers and save. Any class can take any questionnaire route. A name suggests a question. Only an allocated node, equipped item or enabled skill establishes a mechanic.

### What changes as the build develops

| Delivery or defence | Leveling | Transition into maps | Endgame and bosses |
| --- | --- | --- | --- |
| Weapon hit, melee or projectile | Compare usable base damage, attack speed, accuracy and skill compatibility | Recheck hit chance, conversion, reload or stun cadence, and the cost of the faster weapon | Check range, crit conditions and sustained boss damage. Extra projectiles alone do not prove extra hits. |
| Spell, channel or trigger | Skill levels help only if the next cast remains payable | Check repeat and trigger rate, cooldowns, Spirit and mana buffer | Compare the configured rotation at sustainable uptime. Show a separate weak maximum hit on mana-first builds. |
| Poison, bleed, ignite or other damage over time | Check application and the relevant damage type | Check duration, stack limit, ramp and chance to apply | Require a matching combined or full metric. A larger first hit cannot prove more sustained damage. |
| Minion, companion or command | Protect summon source, count, reservation and main-hand dependencies | Check replacement sceptre, minion levels and command cost | Compare one minion or the configured army explicitly. Flag missing survival or target uptime. |
| Totem, trap or delayed attack | Check placement, arming and usable weapon | Compare active limit, cooldown, duration and repeatable cost | Require credible overlap and target uptime for a full rotation. Never multiply the reported total again. |
| Shapeshift, unarmed or set swap | Preserve the enabled form and required or empty slots | Recheck granted skills, weapon set and per-set reservations | Report only the tested set. A second required set needs a separate calculation. |
| Life, hybrid, ES or mana-first | Keep the build's functional pool and recovery | Recheck caps, armour, avoidance and recharge after changing bases | Check each dangerous hit and costs under the same encounter. Explicitly model conversions and immunities. |
| Support, mixed or custom | Ask which effect must survive | Protect skills, gear and resource budgets | Utility skips personal DPS. Unmodeled party benefit stays qualitative. |

### Ascendancy checks

Each link identifies a concrete node in the pinned tree. Apply these checks only where the save uses that interaction. Missing support for an interaction that could decide the swap requires review.

| Class | Ascendancy | Gear question |
| --- | --- | --- |
| Sorceress | [Stormweaver][a98724] | With Force of Will, can the build still pay for casts and absorb damage with mana? |
| Sorceress | [Chronomancer][a45990] | Does Now and Again change repeats for the selected spell? Check the modeled cadence. |
| Sorceress | [Disciple of Varashta][a30914] | With Varashta's Intuition, what mana remains for elemental hits? Verify the selected damage source. |
| Witch | [Infernalist][a112406] | Does Beidat's Will trade reserved Life for enough Spirit to preserve the army? |
| Witch | [Blood Mage][a40755] | With Sanguimancy, can the build cover both Life and mana costs? |
| Witch | [Lich][a87396] | With Soulless Form, check Life-based mana recovery and damage bypassing ES. |
| Witch | [Abyssal Lich][a30535] | Check the replacement node. Steward of Kulemak can trigger Abyssal Apparition on charge use. |
| Warrior | [Titan][a70927] | With Stone Skin, compare the equipped chest's actual contribution to armour. |
| Warrior | [Warbringer][a67800] | With Renly's Training, compare calculated block after the shield base override. |
| Warrior | [Smith of Kitava][a43876] | Smith's Masterwork requires normal body armour. A rare chest fails that restriction. |
| Ranger | [Deadeye][a48132] | With Endless Munitions, distinguish coverage from single-target overlap. |
| Ranger | [Pathfinder][a78827] | With Overwhelming Toxicity, can the build reach the poison limit before stacks expire? |
| Mercenary | [Tactician][a107824] | With Polish That Gear, inspect armour-derived deflection and the ailment threshold. |
| Mercenary | [Witchhunter][a97396] | With Obsessive Rituals, compare Sorcery Ward alongside the armour and evasion loss. |
| Mercenary | [Gemling Legionnaire][a124187] | Adaptive Capability changes gem attribute checks. Keep item requirements separate. |
| Monk | [Martial Artist][a99445] | With Way of the Stonefist, verify the transformed gloves and their effective mods. |
| Monk | [Invoker][a40352] | Lead me through Grace derives Spirit from chest ES and evasion and prevents direct gear Spirit. |
| Monk | [Acolyte of Chayula][a136669] | With Chayula's Gift, recheck the chaos cap and physical damage taken as chaos. |
| Huntress | [Amazon][a42774] | With Critical Strike, check accuracy beyond ordinary hit saturation for crit gains. |
| Huntress | [Ritualist][a89961] | Unfurled Finger adds a ring slot. Evaluate every slot PoB emits independently. |
| Huntress | [Spirit Walker][a27633] | With The Mórrigan's Balance, does main-hand damage change companion attacks? |
| Druid | [Oracle][a123020] | With Unnamed Heartwood, check totem lifetime and active count together. |
| Druid | [Shaman][a55574] | With Sacred Flow, does a belt change the number of empty charm slots and available Spirit? |
| Duelist | [Master at Arms][a118548] | With Manifold Master, check the selected third set and martial weapon requirements. |
| Duelist | [Knight][a137456] | With Righteous Bastion, distinguish Guard gained after blocking from first-hit protection. |
| Shadow | [Assassin][a66259] | With Lethal Venom, verify poison duration and reapplication restrictions. |
| Shadow | [Infiltrator][a28482] | With Perfect Crime, is a Shade present to take damage in the chosen encounter? |

## Hybrid judge

### Input and ownership

Freeze a comparison ID, validated profile and revision, build fingerprint, engine pin, active group, set, level, encounter, stage with provenance, and parsed item identity at the accepted copy. Reject a changed save between snapshot and calculation. Evaluate each returned slot independently, including empty offhands, [additional rings and weapon sets][multislot]. A result arriving late belongs only to its original turn.

Keep the current JSON's `profile` string as the **legacy ranker name**. Never place the imported object there. Preserve `comparisons[].verdict`, `reason`, `factors`, `unmet_requirements`, `tooltip` and `warnings` in the engine result. A separate `judgement` supplies the displayed recommendation for a validated profile. If the two differ, show both and name the deciding player rule. Without a valid active profile use the existing saved-build result, labelled **Saved build only**.

| Available in this checkout | Required additions for a full v1 judgement |
| --- | --- |
| [Lua snapshot](../compare.lua) supplies `Life`, `EnergyShield`, finite `TotalEHP` when available, four `*Resist` and `Missing*Resist` pairs, `ManaRegenRecovery`, `ManaPerSecondCost` and damage keys. | Use the same tooltip comparison. Export `env.override.repSlotName` as `slot_id` alongside the current display label. Keep missing values unknown. Include level, class, actual group and set, penalty, skill and reservation identities, minion counts, item requirements, slot occupancy before and after, and relevant passive flags. |
| [Python ranker](../compare.py) selects DPS, ranks resistance gaps and EHP, and gives Stormweaver a regeneration crossing rule. | Add `Spirit`, `SpiritUnreserved`, `ManaCostPayablePool`, `LifeUnreserved`, `ManaCost`, `LifeCost`, `LifePerSecondCost`, `LifeRegenRecovery`, `*ResistTotal`, `*ResistOverCap`, `*MaximumHitTaken`, `EffectiveMovementSpeedMod` and the selected defence layers. Record item base, class, rarity, item level, mod-group evidence and restrictions separately. |
| [Overlay header](../overlay.py) shows a belt or crest. [Ask Codex](../chat.py) uses the comparison history. | Keep text and placeholder immediately available. Put profile advice, bounded model interpretation and optional art on the same turn. |

These additions are design requirements. Today's JSON cannot prove Spirit, affixes or effective speed. Never scrape rounded tooltip deltas into missing numerical fields. An item that cannot be parsed, no compatible slot or an engine error produces an error with a retry action. Flasks and charms with only activation comparisons get no equip grade.

### Decision order

The engine verdict always describes the save. For the personalized grade apply the **first matching rule** below. Build the evidence first. An unsupported effect makes only the affected evidence unknown. If the only reason a group is disabled is a disputed level requirement, treat it as a level conflict. For example, an uncertain spell modifier need not invalidate a measured cold resistance loss.

1. **REVIEW** if the profile, active group, weapon set or build snapshot does not match. Never apply another character's locks.
2. **UNUSABLE** for any proven non-level equipment failure, or when the level requirement fails on the save and no confirmed live level contradicts it. Check candidate attributes without either item in the replaced slot, new or worse deficits on remaining gear and gems, a disabled or lost main skill, weapon compatibility and explicit equipment restrictions. Keep unchanged old deficits as warnings.
3. **REVIEW** if the saved and confirmed live levels disagree about meeting a requirement, in either direction. Preserve the saved verdict and request a fresh save. Also stop here for unknown legality. Never parse a free-text reason to guess which requirement failed. Add structured requirement kinds and required levels.
4. **WORSE** for any proven hard loss, even when an unrelated margin or score input is missing. Check protection first, then Spirit, payment, resistances, maximum hits and speed. Report every failure. A loss wins over a restoration.
5. **REVIEW** if any applicable protection or hard margin is unresolved. This includes a new payment on a no-spend route. Missing art and craft evidence never block ranking.
6. **BETTER** if a failed hard margin recovers to passing. Keep any outstanding shortfall visible.
7. **REVIEW** if required score evidence is missing. Otherwise apply the weighted comparison below.

Protect the selected skill via legality. For additional protected skills compare the enabled effect ID, group, set and configured count. A new loss, disablement or count drop fails. An unchanged negative Spirit balance is a separate warning. A lock fails if a swap targets that slot, empties it indirectly or changes its occupant. A missing baseline selection needs review.

For numerical margins, `shortfall = max(0, −margin)`. An increase is a hard loss. A move from positive shortfall to zero is a restoration. A partial repair alone does not override the score.

`limits.elemental` applies separately to fire, cold and lightning. `chaos` stands alone. `stage` uses the soft guide up to the actual cap. `cap` sets a hard target equal to each side's own cap. A number sets a fixed hard minimum. Resistance margin is effective resistance minus target. Report a lower maximum even when both sides are capped. Skip a confirmed immunity on both sides. A change in immunity requires review of the damage model.

For `max_hit` subtract the chosen floor from the corresponding maximum hit. For `speed_pct` subtract the floor from net speed. Skip unset limits.

### Score and evidence

| `metric` | Comparable pair |
| --- | --- |
| `player` | `CombinedDPS` for the selected skill, including modeled ailments |
| `hit` | `TotalDPS`, only for a player who explicitly wants hit DPS |
| `minion` | `MinionCombinedDPS` for the same minion and attack. Use `MinionTotalDPS` only for a verified hit-only minion. |
| `full` | `FullDPS` for the same configured groups, counts and rotation assumptions |
| `utility` | Omit the damage term and weight. State that party output is unscored. |

Require compatible finite values on both sides. Do not substitute player DPS for minion damage or derive a rotation from one hit. The profile's delivery and damage tags select applicable build checks and craft targets. They never grant a modifier. Show the selected defence layers, recovery changes and the weakest relevant maximum hit beside EHP. Do not count these ratings again in the score.

```text
rel(a,b) = 0 if a = b, otherwise (b − a) / max(abs(a),abs(b))
D = rel(old damage, new damage)
pool_change = rel(old TotalEHP, new TotalEHP)
G = sqrt(mean(max(0, target − effective resistance)^2)) / 100
gap_change = G_before − G_after
H = max(0, pool_change, gap_change) + min(0, pool_change, gap_change)
M = new EffectiveMovementSpeedMod − old EffectiveMovementSpeedMod
score = (wD × D + wH × H + wM × M) / (wD + wH + wM)
```

Calculate `G` across the same applicable elements on both sides. Remove omitted terms from both sums before division. Use unrounded inputs for every gate and score, and round only for display. `H` keeps only the largest gain and largest loss because resistance already affects [EHP][ehp]. Use the stage weights. Double only the matching weight for a damage, defence or speed focus. Balanced leaves them unchanged. Above +0.005 means **BETTER**. Below −0.005 means **WORSE**. Both endpoints belong to **UNCHANGED**. These are policy units, never a predicted DPS percentage.

If EHP is missing or infinite, allow `LifeUnreserved + EnergyShield` only for an ordinary additive pool with both values known and no conversion, immunity or damage redirection. Label the proxy. Drop an unavailable soft speed term and its weight. Require selected damage unless using utility, a safe pool pair and every applicable resistance. With no applicable resistances set `gap_change = 0`. Never coerce missing stats to zero.

Produce one record per slot. `id` binds the comparison ID, weapon set and canonical slot. Map **UNUSABLE**, **REVIEW**, **WORSE**, **BETTER** and **UNCHANGED** to `grade` values `unusable`, `review`, `downgrade`, `upgrade` and `unchanged` respectively. Include `stage`, `stage_source`, `metric_key`, `score` (null before scoring), `reason_id`, ordered `facts[]`, `warnings[]`, `craft` and `confidence`. Each fact has a stable ID, source, unit, paired values where known, target if relevant and a direction. Lead with the winning gate or largest absolute weighted term. Break ties in defence, damage, speed order. Show a material loss alongside a gain.

Use **high** for complete matching evidence, **limited** for inferred context, conditional recovery, unchanged deficits, known normalization, non-decisive warnings or a permitted proxy, and **unknown** for review. Highlight changed quality, missing rune lines and unallocated passives. If such a change could decide the result, mark the affected evidence unknown before applying the gates and request a corrected comparison.

### Model role

**Explain tradeoff** is an explicit per-slot request through the existing restricted Codex worker. First show what will be shared. Send only a version, turn-slot ID, computed grade and reason, stage, relevant profile tags and limits, whitelisted facts, uncertainty codes and craft result. Exclude file paths, log text, names of players, raw clipboard, XML, chat history and credentials. Treat all item and profile strings as untrusted data. Keep tools, web and game actions disabled.

The model chooses which secondary tradeoff matters for this build and which follow-up is useful. It cannot compute stats, change the grade or certify a craft. Render local fact text in at most three short sentences. The deterministic reason stays first. The following abbreviated example uses actual Deadeye ring values.

```text
request  {"v":1,"id":"c7/r1","grade":"downgrade","reason":"cold","stage":"endgame",
          "tags":["attack","cold"],"limits":{"elemental":"cap"},
          "facts":[{"id":"cold","unit":"%","before":75,"after":-10,"target":75},
                   {"id":"damage","unit":"DPS","before":45942.07,"after":50187.21}],
          "uncertainty":["leech"],"craft":"unknown"}
response {"v":1,"id":"c7/r1","secondary":"damage","action":"check_resists"}
```

Accept only the four response keys shown. Require the matching version and ID, one distinct supplied secondary fact ID or null, and one allowed action. Offer `check_resists` for a resistance gap, `test_sustain` for uncertain recovery, `check_reservations` for Spirit risk, `inspect_craft` for a target match, `compare_in_game` for a tie or review, or `none`. Reject unsupported actions, free text, new numbers, extra keys, duplicate keys, wrong slots and stale responses.

On invalid output, timeout, unavailable login, cancellation or offline use, keep the complete local result. Never retry automatically. Existing free-form follow-ups remain a separate action.

## Item artwork

If wiki art is enabled, request only the canonical English unique or base title. Explain that the wiki receives this title and the network request. Keep a belt or crest until a valid image arrives. Attribute the linked item page to poe2wiki and the game art to GGG. Do not redistribute an image bundle.

1. Take the structured item **base** for normal, magic and rare items. Resolve `Havoc Strap, Plate Belt` to `Plate Belt` and `Sol Turn, Breach Ring` to `Breach Ring`. For an identified unique try its exact unique name first, then its verified base. Label base art as such. Use the known base only for an unidentified item. With no trustworthy title, stop at the placeholder. Never send the random rare name or an entire clipboard line.
2. Normalize NFC, underscores to spaces and surrounding whitespace. Preserve punctuation and case. Reject control characters, namespace separators, pipes, URLs and titles outside the known item identity. Encode query parameters once. Use HTTPS `https://www.poe2wiki.net/w/api.php` with an identifying User-Agent, `action=query`, `format=json`, `formatversion=2`, `redirects=1` and [`prop=images`][images]. Resolve `normalized` and `redirects` by key. Require one unambiguous main-namespace page. Follow API continuation within the request budget.
3. Match `File:<canonical title> inventory icon.png` exactly among the page's files. A vetted override may supply the filename for [wiki template exceptions][template]. Never select the first image. The live `pageimages` query returned an unrecognized-property warning. Goldrim's first inventory file was Felt Cap. Use [`prop=imageinfo`][imageinfo] with `iiprop=url|mime|size|sha1` on the matched file. The API supplies the URL, including its hash directories.
4. Accept only HTTPS on `www.poe2wiki.net` under `/images/`, with no credentials, alternate port or HTTP redirects. Set a two-second per-request timeout and a six-second overall deadline. Stream at most 1 MiB per response. Require 200, PNG content type and signature, declared byte count, matching SHA-1, dimensions up to 1024 by 1024 and successful decode. A checksum checks consistency with metadata. Reject an HTML challenge even on HTTP 200.
5. Use one bounded background queue. Coalesce identical requests. Key the disk cache by a hash of site, language, normalized title, variant and resolver version. Store the file identity and checksum. Use atomic writes, a seven-day positive lifetime, a one-hour miss lifetime and a 32 MiB least-recently-used limit. Discard corrupt entries. Respect `Retry-After` on 429. Network failures, timeouts and API errors leave the placeholder or last validated image. Retry only on a later request after backoff.
6. Return validated PNG bytes to the Tk thread. Build and retain a `PhotoImage` there, fit it proportionally into the existing art box and release it when the turn expires. Check turn, slot and item identity before painting. Quit cancels pending work. No image result changes the grade or keyboard focus.

### Live probe

The following output came from the [poe2wiki API](https://www.poe2wiki.net/w/api.php) and seven individual image GETs. Columns are title, HTTP status, MIME type, bytes, decoded dimensions, first 16 SHA-256 hex digits and final URL. The fake title is a negative control.

```text
2026-12-17T20:56:38+00:00
MISS Gear Check Unknown Base ZZZ
Plate Belt 200 image/png 41673 212x108 5aa580f306793d19 https://www.poe2wiki.net/images/6/69/Plate_Belt_inventory_icon.png
Breach Ring 200 image/png 18431 108x108 2243869cdd68197e https://www.poe2wiki.net/images/7/77/Breach_Ring_inventory_icon.png
Omen Sceptre 200 image/png 30264 212x316 0c8873a04c9539b8 https://www.poe2wiki.net/images/b/b6/Omen_Sceptre_inventory_icon.png
Goldrim 200 image/png 61911 212x212 3a14fbd4699eb2a6 https://www.poe2wiki.net/images/5/58/Goldrim_inventory_icon.png
Wanderlust 200 image/png 75575 212x212 42af1f1f19cf6d24 https://www.poe2wiki.net/images/c/c1/Wanderlust_inventory_icon.png
Lifesprig 200 image/png 12891 108x316 ff4ba59a78989b47 https://www.poe2wiki.net/images/d/d3/Lifesprig_inventory_icon.png
Blackheart 200 image/png 25200 108x108 243e9229f4a479a0 https://www.poe2wiki.net/images/b/b8/Blackheart_inventory_icon.png
```

<details>
<summary>Replay the artwork probe with Python, requests and Pillow</summary>

This diagnostic uses fixed titles and requires complete batch responses. Run with assertions enabled. A later wiki upload can change the digest. Compare against the returned metadata on that run.

```python
import datetime, hashlib, io, requests
from PIL import Image

wiki = "https://www.poe2wiki.net"
titles = ["Plate Belt", "Breach Ring", "Omen Sceptre", "Goldrim",
          "Wanderlust", "Lifesprig", "Blackheart"]
missing = "Gear Check Unknown Base ZZZ"
http = requests.Session()
http.headers["User-Agent"] = "GearCheckDocumentationProbe/1.0 (PoE2 inventory icon test)"

def query(prop, names, **extra):
    params = dict(action="query", format="json", formatversion=2, redirects=1,
                  prop=prop, titles="|".join(names), **extra)
    r = http.get(wiki + "/w/api.php", params=params, timeout=12, allow_redirects=False)
    data = r.json()
    assert r.status_code == 200 and not ({"warnings","error","continue"} & data.keys())
    return {p["title"]: p for p in data["query"]["pages"]}

print(datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"))
pages = query("images", titles + [missing], imlimit=500)
assert pages[missing].get("missing")
print("MISS", missing)
files = {t: "File:" + t + " inventory icon.png" for t in titles}
for t, f in files.items():
    assert f in {i["title"] for i in pages[t]["images"]}, t
info = query("imageinfo", files.values(), iiprop="url|mime|size|sha1")
for t, f in files.items():
    d = info[f]["imageinfo"][0]
    assert d["url"].startswith(wiki + "/images/") and d["mime"] == "image/png"
    r = http.get(d["url"], timeout=12, allow_redirects=False)
    b = r.content
    mime = r.headers["Content-Type"].split(";")[0]
    assert r.status_code == 200 and mime == d["mime"] and len(b) == d["size"]
    assert hashlib.sha1(b).hexdigest() == d["sha1"]
    with Image.open(io.BytesIO(b), formats=["PNG"]) as im:
        im.load()
        assert im.size == (d["width"], d["height"])
        print(t, r.status_code, mime, len(b), f"{im.width}x{im.height}",
              hashlib.sha256(b).hexdigest()[:16], r.url)
```

</details>

## Portable profile

This [JSON Schema Draft 2020-12][draft] is the wire format for `build_profile.json`. Each following example is a complete file. Version 1 uses English game labels, whole resource units, seconds and percentages as displayed. All top-level keys are required. An explicit null and an absent field have different meanings.

<details>
<summary>Normative JSON Schema</summary>

```json
{
  "$schema": "https://json-schema.org/draft/2020-12/schema",
  "title": "Gear Check build_profile.json v1",
  "type": "object", "additionalProperties": false,
  "required": ["version","character","skill","weapon_set","delivery","damage","metric","defences",
               "mana","life","spare_spirit","protected_skills","locked_slots","limits","focus",
               "fallback_stage","craft"],
  "properties": {
    "version": {"const": 1},
    "character": {"$ref": "#/$defs/character"},
    "skill": {"$ref": "#/$defs/name"},
    "weapon_set": {"type": "integer", "minimum": 1, "maximum": 3},
    "delivery": {
      "type": "array", "uniqueItems": true, "minItems": 1,
      "items": {"enum": ["attack","spell","minion","companion","totem","trap","trigger",
                         "ailment","dot","support","shapeshift","other"]}
    },
    "damage": {
      "type": "array", "uniqueItems": true,
      "items": {"enum": ["physical","fire","cold","lightning","chaos","other"]}
    },
    "metric": {"enum": ["player","hit","minion","full","utility"]},
    "defences": {
      "type": "array", "uniqueItems": true, "minItems": 1,
      "items": {"enum": ["life","es","mana","armour","evasion","block","deflection","ward","other"]}
    },
    "mana": {"$ref": "#/$defs/cost"},
    "life": {"$ref": "#/$defs/cost"},
    "spare_spirit": {"type": ["integer","null"], "minimum": 0, "maximum": 100000},
    "protected_skills": {"$ref": "#/$defs/names"},
    "locked_slots": {"type": "array", "uniqueItems": true},
    "limits": {
      "type": "object", "additionalProperties": false,
      "required": ["elemental","chaos","speed_pct","max_hit"],
      "properties": {
        "elemental": {"$ref": "#/$defs/resist"},
        "chaos": {"$ref": "#/$defs/resist"},
        "speed_pct": {"type": ["number","null"], "minimum": -100, "maximum": 1000},
        "max_hit": {
          "type": "object", "additionalProperties": false,
          "properties": {
            "physical": {"$ref": "#/$defs/hit"}, "fire": {"$ref": "#/$defs/hit"},
            "cold": {"$ref": "#/$defs/hit"}, "lightning": {"$ref": "#/$defs/hit"},
            "chaos": {"$ref": "#/$defs/hit"}
          }
        }
      }
    },
    "focus": {"enum": ["balanced","damage","defence","speed"]},
    "fallback_stage": {"enum": [null,"early","mid","transition","maps","endgame","pinnacle"]},
    "craft": {
      "type": "array", "uniqueItems": true,
      "items": {"enum": ["life","mana","spirit","speed","resist","attributes","regen",
                         "defence","weapon_damage","skill_levels"]}
    }
  },
  "oneOf": [
    {"properties": {"weapon_set": {"const": 1}, "locked_slots": {"items": {"anyOf": [
      {"$ref": "#/$defs/shared_slot"}, {"enum": ["Weapon 1","Weapon 2"]}
    ]}}}},
    {"properties": {"weapon_set": {"const": 2}, "locked_slots": {"items": {"anyOf": [
      {"$ref": "#/$defs/shared_slot"}, {"enum": ["Weapon 1 Swap","Weapon 2 Swap"]}
    ]}}}},
    {"properties": {"weapon_set": {"const": 3}, "locked_slots": {"items": {"anyOf": [
      {"$ref": "#/$defs/shared_slot"}, {"enum": ["Weapon 1 Set 3","Weapon 2 Set 3"]}
    ]}}}}
  ],
  "$defs": {
    "shared_slot": {"enum": ["Helmet","Body Armour","Gloves","Boots","Amulet","Belt",
      "Ring 1","Ring 2","Ring 3","Charm 1","Charm 2","Charm 3","Flask 1","Flask 2",
      "Arm 1","Arm 2","Leg 1","Leg 2","Prospero's Coin 1","Prospero's Coin 2"]},
    "name": {"type": "string", "minLength": 1, "maxLength": 80,
             "pattern": "^(?!\\s)(?!.*\\s$)[^\\u0000-\\u001f\\u007f]+$"},
    "names": {"type": "array", "uniqueItems": true, "maxItems": 16, "items": {"$ref": "#/$defs/name"}},
    "hit": {"type": "integer", "minimum": 1, "maximum": 1000000000},
    "resist": {"oneOf": [{"enum": ["stage","cap"]}, {"type": "integer", "minimum": -200, "maximum": 90}]},
    "cost": {
      "oneOf": [
        {"type": "null"},
        {
          "type": "object", "additionalProperties": false, "required": ["mode","keep"],
          "properties": {
            "mode": {"enum": ["regen","burst","conditional"]},
            "keep": {"type": "integer", "minimum": 0, "maximum": 1000000},
            "seconds": {"type": "integer", "minimum": 1, "maximum": 60},
            "source": {"enum": ["leech","flask","on_hit","other"]}
          },
          "allOf": [
            {"if": {"properties": {"mode": {"const": "burst"}}},
             "then": {"required": ["seconds"]}, "else": {"not": {"required": ["seconds"]}}},
            {"if": {"properties": {"mode": {"const": "conditional"}}},
             "then": {"required": ["source"]}, "else": {"not": {"required": ["source"]}}}
          ]
        }
      ]
    },
    "character": {
      "type": "object",
      "oneOf": [
        {
          "required": ["class","ascendancy"], "additionalProperties": false,
          "properties": {"class": true, "ascendancy": true},
          "oneOf": [
            {"properties": {"class": {"const": "Witch"}, "ascendancy": {"enum": [null,"Infernalist","Blood Mage","Lich","Abyssal Lich"]}}},
            {"properties": {"class": {"const": "Ranger"}, "ascendancy": {"enum": [null,"Deadeye","Pathfinder"]}}},
            {"properties": {"class": {"const": "Duelist"}, "ascendancy": {"enum": [null,"Master at Arms","Knight"]}}},
            {"properties": {"class": {"const": "Shadow"}, "ascendancy": {"enum": [null,"Assassin","Infiltrator"]}}},
            {"properties": {"class": {"const": "Warrior"}, "ascendancy": {"enum": [null,"Titan","Warbringer","Smith of Kitava"]}}},
            {"properties": {"class": {"const": "Sorceress"}, "ascendancy": {"enum": [null,"Stormweaver","Chronomancer","Disciple of Varashta"]}}},
            {"properties": {"class": {"const": "Huntress"}, "ascendancy": {"enum": [null,"Amazon","Spirit Walker","Ritualist"]}}},
            {"properties": {"class": {"const": "Mercenary"}, "ascendancy": {"enum": [null,"Tactician","Witchhunter","Gemling Legionnaire"]}}},
            {"properties": {"class": {"const": "Monk"}, "ascendancy": {"enum": [null,"Martial Artist","Invoker","Acolyte of Chayula"]}}},
            {"properties": {"class": {"const": "Druid"}, "ascendancy": {"enum": [null,"Oracle","Shaman"]}}}
          ]
        },
        {
          "required": ["custom_class","custom_ascendancy"], "additionalProperties": false,
          "properties": {
            "custom_class": {"$ref": "#/$defs/name"},
            "custom_ascendancy": {"anyOf": [{"type": "null"}, {"$ref": "#/$defs/name"}]}
          }
        }
      ]
    }
  }
}
```

</details>

### Stormweaver leveling

Level 34, Act 3, [Ember Fusillade fixture](../fixtures/stormweaver.xml). The player wants continuous casting and keeps Arctic Armour selected. The active configuration has a pre-existing Spirit warning, discussed below.

```json
{
  "version": 1, "character": {"class": "Sorceress", "ascendancy": "Stormweaver"},
  "skill": "Ember Fusillade", "weapon_set": 1,
  "delivery": ["spell"], "damage": ["fire"], "metric": "player",
  "defences": ["life","es"], "mana": {"mode": "regen", "keep": 0}, "life": null,
  "spare_spirit": 0, "protected_skills": ["Arctic Armour"], "locked_slots": [],
  "limits": {"elemental": "stage", "chaos": "stage", "speed_pct": null, "max_hit": {}},
  "focus": "balanced", "fallback_stage": "mid", "craft": ["resist","life","regen"]
}
```

### Deadeye endgame

Level 96, [Ice Shot fixture](../fixtures/deadeye.xml). The player chooses leech as a conditional assumption and locks elemental caps. These choices are illustrative, even when the numbers come from a save.

```json
{
  "version": 1, "character": {"class": "Ranger", "ascendancy": "Deadeye"},
  "skill": "Ice Shot", "weapon_set": 1,
  "delivery": ["attack"], "damage": ["cold","physical"], "metric": "player",
  "defences": ["life","es","evasion","deflection"],
  "mana": {"mode": "conditional", "source": "leech", "keep": 0}, "life": null,
  "spare_spirit": 0, "protected_skills": [], "locked_slots": [],
  "limits": {"elemental": "cap", "chaos": 40, "speed_pct": 20, "max_hit": {"physical": 4000}},
  "focus": "damage", "fallback_stage": "endgame", "craft": ["weapon_damage","speed","resist"]
}
```

### Infernalist entering maps

Schema-only example. A minion player protects the main-hand source, keeps Bone Offering available and wants 30 more free Spirit. This example judges the summoned minion alone. A paid command rotation needs its own cost settings.

```json
{
  "version": 1, "character": {"class": "Witch", "ascendancy": "Infernalist"},
  "skill": "Skeletal Arsonist", "weapon_set": 1,
  "delivery": ["minion"], "damage": ["fire"], "metric": "minion",
  "defences": ["life","es","block"], "mana": null, "life": null,
  "spare_spirit": 30, "protected_skills": ["Bone Offering"], "locked_slots": ["Weapon 1"],
  "limits": {"elemental": "cap", "chaos": "stage", "speed_pct": 10, "max_hit": {}},
  "focus": "defence", "fallback_stage": "maps", "craft": ["spirit","skill_levels","life"]
}
```

### Blood Mage boss setup

Schema-only example. A Bonestorm player chooses set 2, full rotation damage, a three-second mana burst and conditional Life recovery. Both reserves matter. Craft advice is off.

```json
{
  "version": 1, "character": {"class": "Witch", "ascendancy": "Blood Mage"},
  "skill": "Bonestorm", "weapon_set": 2,
  "delivery": ["spell"], "damage": ["physical"], "metric": "full",
  "defences": ["life","armour"],
  "mana": {"mode": "burst", "seconds": 3, "keep": 100},
  "life": {"mode": "conditional", "source": "leech", "keep": 1200},
  "spare_spirit": null, "protected_skills": [], "locked_slots": ["Amulet"],
  "limits": {"elemental": "cap", "chaos": 60, "speed_pct": null, "max_hit": {"physical": 5000}},
  "focus": "defence", "fallback_stage": "pinnacle", "craft": []
}
```

### Schema replay

Run this block at the repository root with Python 3.11 or newer, assertions enabled and `jsonschema` 4.x. It reads the JSON fences in this document. Run it separately from the app.

```python
import json, re
from pathlib import Path
from jsonschema import Draft202012Validator as Validator

doc = Path("docs/gear-evaluation-contract.md").read_text(encoding="utf-8")
def unique(pairs):
    assert len(dict(pairs)) == len(pairs), "duplicate key"
    return dict(pairs)

schema, *profiles = [json.loads(s, object_pairs_hook=unique)
                     for s in re.findall(r"^```json\n(.*?)\n```$", doc, re.M | re.S)]
Validator.check_schema(schema)
v = Validator(schema)
assert len(profiles) == 4
for p in profiles:
    v.validate(p)
    print("VALID", p["character"]["ascendancy"], p["skill"], p["fallback_stage"])
first = profiles[0]
bad = [
    {"version": 2}, {"character": {"class": "Witch", "ascendancy": "Deadeye"}},
    {"mana": {"mode": "burst", "keep": 0}},
    {"life": {"mode": "regen", "keep": 20, "seconds": 3}},
    {"spare_spirit": -1}, {"delivery": []}, {"defences": ["life","life"]},
    {"locked_slots": ["Rign 1"]}, {"weapon_set": 2, "locked_slots": ["Weapon 1"]},
    {"limits": {**first["limits"], "chaos": 91}}, {"client_path": "private"}
]
assert not any(v.is_valid({**first, **patch}) for patch in bad)
print("REJECTED", len(bad))
```

```text
VALID Stormweaver Ember Fusillade mid
VALID Deadeye Ice Shot endgame
VALID Infernalist Skeletal Arsonist maps
VALID Blood Mage Bonestorm pinnacle
REJECTED 11
```

## Acceptance checks

**Measured on the pinned engine.** `python verify.py fixtures/stormweaver.xml` passed the four stock tooltip comparisons and the input-integrity check at `2393995` and in a separate replay of `98d12d7`. A temporary Lua probe read `SpiritUnreserved`, speed and maximum hits. Both revisions retained the two enabled effect IDs on the belt swap. Independent rule checks covered all 100 character levels, classified 543 registry IDs, and exercised 28 area cases, 16 verdict cases and 96 slot inputs. The table below defines acceptance tests for a future implementation. UI steps, model replies and failure handling are design requirements.

| Replay | Required outcome |
| --- | --- |
| Level 34 Stormweaver, [Havoc Strap](../fixtures/belt.txt), mid stage | Regen 38.4 to 34.5 against 23.375 mana/s still passes. EHP rises from 611.24 to 697.34. The saved configuration reports 1 Spirit and −29 free on both sides. Warn about the existing shortfall and the saved −60 penalty. Ember Fusillade and Arctic Armour stay selected. `pool_change = 0.12347`, `gap_change = 0.12088` and `D = M = 0`. Score +0.04939 gives **BETTER**, limited. |
| Same swap without the staff's 66% increased mana regeneration | 25.5 to 22.9 against 23.375. The new −0.475 mana/s margin gives **WORSE** despite +86 EHP. At exactly 23.375 no crossing occurs. |
| [Honour Shroud](../fixtures/armour.txt) or the verifier's Dexterity belt variant | **UNUSABLE**. Armour needs level 63 and calculated Dexterity 54 versus 34 and 7. The belt variant breaks Freezing Mark at 28 required versus 7. Keep hypothetical gains separate. |
| Deadeye, [Sol Turn](../fixtures/ring.txt) | Two distinct **WORSE** results with the example cap locks. Ring 1 drops cold from 75 to −10. Ring 2 drops fire from 75 to 43. Higher selected DPS cannot repair either breach. |
| Saved level 34, confirmed level 60, requirement 40, no other equip failure | Keep the saved **UNUSABLE**. Personalized grade is **REVIEW**. Reverse the two levels for the same grade. If a separate attribute failure is proven, **UNUSABLE** wins. |
| Cold falls from 75 to −10 under a cap lock. Spirit and EHP are missing. | **WORSE**. The cap failure is known. Without that failure the unresolved Spirit floor requires **REVIEW**. |
| [Rhoa Mount](../fixtures/rhoa.pob) with Sol Turn | Both slots retain 179.07 minion combined DPS. The player attack gain cannot count as a minion gain. |
| [Gas Arrow](../fixtures/pathfinder.pob) with Eagle Bane | Full DPS rises from 323,757.65 to 488,119.66. Surface the unsupported projectile range penalty. If range determines the comparison, **REVIEW**. |
| [Lich](../fixtures/lich.pob) with Miracle Charm | Weapon 2 was empty. Show PoB2's 2% to 20% quality normalization. Flag the changed basis even if combined DPS rises. |
| Planned 30 Spirit free, 90 reserved | 119 to 120 total restores the floor. A concurrent loss of a protected skill wins and yields **WORSE**. No Spirit evidence means **REVIEW** for this profile. |
| The save has 100 Spirit and reserves 90. The player wants 20 free and flags an omitted Expedition boon. No other gate fails. | The saved margin is −10. A verified total of 110 would meet the floor. Keep **REVIEW** until the save reflects the reward. Entering a logbook cannot prove it. |
| Paid burst with `U = 20`, `C = 50`, `R = 30`, `T = 3`, `B = 100` | A payable pool of 180 passes. At 179 it fails. A separate Life failure still wins. |
| Set 2 and `Weapon 1 Swap` locked | Replacing the locked main hand is **WORSE**. Reject `Weapon 1` as a set 2 lock. A set 1 hand label cannot identify the set 2 weapon. |
| Revisit Act 3, enter town, see someone else level up, then choose **Switch character** | Use mid, retain mid until expiry, ignore the other name, then clear live evidence. Level 96 alone cannot prove a pinnacle encounter. |
| Edit from burst to regeneration, cancel an import, then copy | Strip `seconds` in the changed draft. Cancel leaves the saved profile and comparison unchanged. The next copy uses that saved revision. |
| Wrong-slot model output, 429 from the wiki, or a late image | Keep the local grade and correct slot. No new copy, focus change or automatic model retry. |

## Decision log

| Date | Decision | Evidence and consequence |
| --- | --- | --- |
| 2026-12-17 | Keep one Tkinter panel and portable intent | The [current overlay](../overlay.py) already manages focus and workers. A shared profile never selects a log file or enables networking. |
| 2026-12-17 | Prefer matched log events and the pinned area registry | The observed client emits generated areas and named levels separately. Ignore other names. Retain the confirmed level across town visits. Clear unmapped combat areas and reset on session boundaries. |
| 2026-12-17 | Bind checks to the active mechanics | [The tree][tree] has alternate slots, resource conversions and a Lich replacement. Class-wide stat weights would miss those cases. |
| 2026-12-17 | Use signed Spirit and explicit sustain policies | The same belt reverses the mana result in [the verifier](../verify.py). Clamped reservations can conceal an existing deficit. |
| 2026-12-17 | Separate present value, craft potential and model advice | [Advanced](../fixtures/focus.txt) and [ordinary](../fixtures/belt.txt) copies expose different evidence. Hypothetical rolls and model guesses cannot equip a failed swap. |
| 2026-12-17 | Resolve gates in order and key locks by weapon set | A known cap breach can decide a swap when DPS is missing. A level conflict requires review. The same weapon label can refer to [three different slots][suffix]. |
| 2026-12-17 | Match inventory files and verify the image bytes | The [live probe](#live-probe) resolved seven images. PageImages was unsupported and the first file could be the wrong item. |

[policy]: https://www.pathofexile.com/developer/docs
[town]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L2529-L2552
[rust]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L3866-L3881
[side]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L8444-L8467
[baseavoid]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/Misc.lua#L123-L126
[chances]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L41-L55
[blockcalc]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L1003-L1036
[payable]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcOffence.lua#L2561-L2563
[ehp]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L3384-L3400
[weaponmod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L613-L619
[attrs]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L14-L19
[defencemod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L127-L136
[book]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L6832-L6842
[castle]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L8895-L8907
[temple]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L7702-L7714
[slots]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Classes/ItemsTab.lua#L230-L255
[suffix]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/Common.lua#L604-L612
[patch]: https://pathofexile2.com/community/post/683
[release]: https://pathofexile2.com/en/news/1758
[pin]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/tree/3d6df1a6600976d50131baa5698e606f31e51db5
[classes]: https://pathofexile2.com/about
[tree]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L274-L876
[areas]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L1476-L1501
[maps]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L6697-L6707
[spirit]: https://poe2db.tw/us/Spirit
[skulls]: https://poe2db.tw/us/Quest_Items
[quests]: https://poe2db.tw/us/Quest
[crypt]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/WorldAreas.lua#L3564-L3578
[oldquest]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/QuestRewards.lua#L276-L284
[firstquest]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/QuestRewards.lua#L21-L29
[secondquest]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/QuestRewards.lua#L100-L108
[spectre]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L210-L215
[night]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L53287-L53294
[sceptre]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/Bases/sceptre.lua#L38-L48
[spiritmod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L1202-L1210
[reserve]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L337-L350
[cost]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcOffence.lua#L6605-L6627
[constants]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/Misc.lua#L281-L289
[recovery]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L1701-L1738
[bloodmagic]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L121652-L121670
[mom]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L110991-L111009
[maxhit]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L3767-L3788
[es]: https://poe2db.tw/us/Energy_Shield
[ci]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L130602-L130620
[armour]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L57-L69
[caps]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/Data.lua#L254-L273
[evade]: https://poe2db.tw/us/Evasion
[deflect]: https://poe2db.tw/us/Deflect
[block]: https://poe2db.tw/us/Block
[maxres]: https://poe2db.tw/us/Maximum_Resistances
[rescalc]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L927-L976
[penalty]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/ConfigOptions.lua#L112-L114
[setup]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcSetup.lua#L972-L984
[boots]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L450-L455
[movement]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcDefence.lua#L1893-L1904
[rarity]: https://poe2db.tw/us/Item_Rarity
[affix]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Classes/Item.lua#L1832-L1859
[exalt]: https://poe2db.tw/us/Exalted_Orb
[basicmods]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L41-L101
[regenmod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L981-L986
[spellmod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L861-L868
[minionmod]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Data/ModItem.lua#L914-L917
[multislot]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/Modules/CalcSetup.lua#L1227-L1238
[images]: https://www.mediawiki.org/wiki/API:Images
[template]: https://www.poe2wiki.net/wiki/Template:Item
[imageinfo]: https://www.mediawiki.org/wiki/API:Imageinfo
[draft]: https://json-schema.org/draft/2020-12
[a98724]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L98724-L98744
[a45990]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L45990-L46010
[a30914]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L30914-L30937
[a112406]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L112406-L112426
[a40755]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L40755-L40796
[a87396]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L87396-L87427
[a30535]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L30535-L30552
[a70927]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L70927-L70946
[a67800]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L67800-L67823
[a43876]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L43876-L43945
[a48132]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L48132-L48151
[a78827]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L78827-L78847
[a107824]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L107824-L107848
[a97396]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L97396-L97420
[a124187]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L124187-L124210
[a99445]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L99445-L99465
[a40352]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L40352-L40377
[a136669]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L136669-L136694
[a42774]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L42774-L42797
[a89961]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L89961-L89992
[a27633]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L27633-L27652
[a123020]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L123020-L123041
[a55574]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L55574-L55593
[a118548]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L118548-L118598
[a137456]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L137456-L137475
[a66259]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L66259-L66281
[a28482]: https://github.com/PathOfBuildingCommunity/PathOfBuilding-PoE2/blob/3d6df1a6600976d50131baa5698e606f31e51db5/src/TreeData/1_0/tree.lua#L28482-L28503
