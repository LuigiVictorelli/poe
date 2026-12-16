# Read structured comparisons

Use JSON to inspect both ring slots and check a saved export code.

## Sub-features

- `pipe` reads item text from standard input.
- `slots` reports each compatible slot and level warnings.
- `export` accepts a compressed build code in a file.

## How to get to it (user POV)

Add `--json` to a piped or file comparison. Supply an XML save or an export file as the first argument.

## Driving it with PowerShell

Preconditions: Use the Stormweaver save for the rings and the Lich export for the focus.

- **Pipe.** Run `Get-Content -Raw fixtures/ring.txt | python compare.py $build --json`. Expect exit 0 and a warning that Sol Turn requires level 60. Both slots must report `unusable` with the level requirement. Ring 1 loses 13 effective hit pool and Ring 2 loses 12.
- **Export.** Run `python compare.py fixtures/lich.pob fixtures/focus.txt --json`. Expect exit 0, an empty replaced slot, +912 energy shield and a quality warning.

## Gotchas

Read the `slot` field. Ring order can vary. The Stormweaver cannot equip the level 60 ring yet.
