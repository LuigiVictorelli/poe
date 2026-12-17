# Reject invalid inputs

Check that a failed comparison leaves standard output empty for scripts.

## Sub-features

- `build` rejects a file that is not a PoB2 build.
- `item` rejects blank or unparseable item text.

## How to get to it (user POV)

Run a JSON comparison with a wrong file or invalid piped input.

## Driving it with PowerShell

After Doctor, capture stdout and stderr separately. Check `$LASTEXITCODE` immediately after each command.
Require exit 2, empty stdout, no traceback and the indicated text on stderr.

- **Build.** Run `python compare.py fixtures/upgrade.txt fixtures/belt.txt --json`. Expect `Expected a PoB2 XML build`.
- **Blank.** Run `"" | python compare.py $build --json`. Expect `No item supplied`.
- **Malformed.** Run `"invalid" | python compare.py $build --json`. Expect `PoB could not parse the item`.

## Gotchas

`python -m unittest -v test_compare.TooltipParity.test_invalid_inputs` checks exit 2, empty stdout and absence of a traceback.
It uses Deadeye for the item errors and would pass with empty stderr. Check the messages above directly.
