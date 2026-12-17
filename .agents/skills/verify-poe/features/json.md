# Read structured comparisons

Use JSON to inspect both ring slots and see how the selected build changes the verdict.

## Sub-features

- `pipe` reads item text from standard input.
- `slots` reports each compatible slot and level warnings.
- `export` accepts a compressed build code in a file.
- `dps_key` identifies the damage stat used for each comparison.

## How to get to it (user POV)

Add `--json` to a piped or file comparison. Supply an XML save or an export file as the first argument.

## Driving it with PowerShell

Preconditions: Use the Stormweaver save for the rings and the Lich export for the focus.

- **Pipe.** Run `Get-Content -Raw fixtures/ring.txt | python compare.py $build --json`. Expect exit 0 and a level 60 warning for the level 34 build. Both slots must report `unusable` and name Sol Turn in `reason`. The rounded losses in `factors` are 13 effective hit pool for Ring 1 and 12 for Ring 2.
- **Export.** Run `python compare.py fixtures/lich.pob fixtures/focus.txt --json`. Expect exit 0, `replaced` set to `null`, +912 energy shield and a warning that PoB2 applied 20% quality to a 2% copy.

## Check how the build changes the ranking

Run `python compare.py fixtures/BUILD fixtures/ITEM --json` with each pair below. Expect the `generic` profile and exit 0.

| Build | Item | Expected result |
| --- | --- | --- |
| `deadeye.xml` | `ring.txt` | Both slots gain `CombinedDPS` but rank as downgrades. Check `factors` for resistance shortfalls and `reason` for the loss of effective hit pool. |
| `pathfinder.pob` | `upgrade.txt` | Gas Arrow uses `FullDPS` and gains 164,362.0 DPS. The tooltip flags reduced projectile range as unsupported. |
| `rhoa.pob` | `ring.txt` | Rhoa Mount uses `MinionCombinedDPS` in both slots. Ring 1 is an upgrade and Ring 2 is a downgrade. |

## Gotchas

Match by `slot` because ring order can vary. For raw JSON stats, subtract `before` from `after` before rounding.
