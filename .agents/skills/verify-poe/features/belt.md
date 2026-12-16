# Compare a belt

Check whether Havoc Strap improves the selected Stormweaver build.

## Sub-features

- `file` reads a copied item and displays the stat changes.
- `paste` accepts interactive text.
- `tooltip` shows the original PoB2 comparison.

## How to get to it (user POV)

Pass a build and an optional item file to `compare.py`. Add `--tooltip` to see the full comparison.

## Driving it with PowerShell

Preconditions: Select the level 34 Stormweaver with Ember Fusillade and Onslaught Tether equipped.

- **File.** Run `python compare.py $build fixtures/belt.txt`. Expect UPGRADE and effective hit pool rising from 611 to 697.
- **Paste.** Run `python compare.py $build` in a terminal. Paste the contents of `fixtures/belt.txt` and enter a blank line. Expect the same belt and verdict.
- **Tooltip and verdicts.** Run `python verify.py $build`. It runs `--tooltip` and `--json` with the same belt on two builds. Require exit 0 and a match on all 27 lines per build, including +86 effective hit pool and +36 life.
- **Mana.** On the saved build, the belt leaves 34.5 mana regeneration per second. Expect an upgrade. The verifier removes only the staff's 66% increased Mana Regeneration Rate in a temporary copy. Regeneration now falls from 25.5 to 22.9 per second. Ember Fusillade costs 23.375 per second in both builds. Expect a downgrade with a Stormweaver mana explanation.

## Gotchas

A pipe bypasses the paste prompt. Record an unavailable interactive terminal separately. PoB2 supplies the numbers. The CLI ranks the swap.
