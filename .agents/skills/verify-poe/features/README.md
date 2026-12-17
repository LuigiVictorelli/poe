# PoE2 verification map

Run Launch and Doctor in [verify-poe](../SKILL.md) first. Keep the same `$build` throughout a CLI journey.
Capture each command, input source, output and exit code in a separate log under `.audit/`.
Report each missing input or failed entry point with its reason.

- [Belt verdict](belt.md) checks file input, terminal paste and the stock tooltip.
- [Equipment requirements](requirements.md) checks a blocked jacket and a belt that breaks a skill.
- [JSON and ring slots](json.md) checks pipes, export codes, warnings and both ring replacements.
- [Invalid inputs](errors.md) checks exit codes and diagnostics.
- [Gear Check overlay](overlay.md) checks Reliquary, F9, the red X, focus, the desktop shortcut, relaunch, and tray Quit.
