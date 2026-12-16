# Reject invalid inputs

Check that a failed comparison leaves standard output empty for scripts.

## Sub-features

- `build` rejects a file that is not a PoB2 build.
- `item` rejects blank or unparseable item text.

## How to get to it (user POV)

Run a JSON comparison with a wrong file or invalid piped input.

## Driving it with PowerShell

Preconditions: Doctor passes. Check `$LASTEXITCODE` immediately after each command.

- **Build.** Run `python compare.py fixtures/upgrade.txt fixtures/belt.txt --json`. Expect a build error.
- **Blank.** Run `"" | python compare.py $build --json`. Expect the missing item diagnostic.
- **Malformed.** Run `"invalid" | python compare.py $build --json`. Expect a parse error.

## Gotchas

Require exit 2, a diagnostic on stderr and no traceback or stdout. Run `python -m unittest -v test_compare.TooltipParity.test_invalid_inputs` to check the streams separately on the public fixtures.
