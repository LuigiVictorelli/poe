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
- **Tooltip and verdicts.** Run `python verify.py $build`. It checks `--tooltip` and `--json` for Havoc Strap on the saved build and two temporary copies. Require exit 0 and all 27 stock tooltip lines to match for each belt swap.
- **Mana.** On the saved build, the belt leaves 34.5 mana regeneration per second. Expect an upgrade. The verifier removes only the staff's 66% increased Mana Regeneration Rate in a temporary copy. Regeneration now falls from 25.5 to 22.9 per second. Ember Fusillade costs 23.375 per second in both builds. Expect a downgrade with a Stormweaver mana explanation.
- **Dexterity.** The saved and reduced-regeneration swaps each gain 86 effective hit pool and 36 life. The [Dexterity variant](requirements.md) gains 107 effective hit pool and 60 life, but the swap is `UNUSABLE` because it breaks skill requirements.

## Gotchas

The paste prompt goes to stderr. A pipe bypasses it. Use a file for items with internal blank lines. Record an unavailable interactive terminal separately. PoB2 supplies the numbers. The CLI ranks the swap.
