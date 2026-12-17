# PoE2 verification map

Run Launch and Doctor in [verify-poe](../SKILL.md) first. Keep the same `$build` throughout a CLI journey.
Capture each command, input source, output and exit code in a separate log under `.audit/`.
Report each missing input or failed entry point with its reason.

- [Belt verdict](belt.md) checks file input, terminal paste and the stock tooltip.
- [Equipment requirements](requirements.md) checks a blocked jacket, a belt that breaks a skill and an incompatible weapon.
- [JSON and ring slots](json.md) checks pipes, export codes, warnings, both ring replacements and damage stats across builds.
- [Invalid inputs](errors.md) checks exit codes and diagnostics.
- [Gear Check overlay](overlay.md) checks Reliquary, F9, the red X, focus, resizing, the desktop shortcut, relaunch and tray Quit. Online follow-ups are optional.
