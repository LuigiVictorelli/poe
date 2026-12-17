# Check equipment requirements

Use the level 34 Stormweaver from [verify-poe](../SKILL.md).

1. Run `python compare.py $build fixtures/armour.txt --tooltip`. Honour Shroud adds 151 effective hit pool. Expect `UNUSABLE` because the character needs level 63 and 54 Dexterity. PoB2 omits the lightning rune line.
2. Run `python compare.py $build fixtures/armour.txt --json`. Check the Body Armour comparison. Its `reason` must name both requirements and its `unmet_requirements` must list the blockers.
3. Run `python verify.py $build`. The verifier also replaces the equipped belt's Strength with 21 Dexterity on a temporary copy. Equipping Havoc Strap drops Dexterity from 28 to 7. Expect `UNUSABLE` for Freezing Mark at 28 Dexterity and Support Gems at 15.
4. Check the saved build in the same run. Freezing Mark already lacks Dexterity before the swap. Havoc Strap leaves that gap unchanged. Expect `UPGRADE` and an empty `unmet_requirements` list.

PoB2 calculates the jacket's requirements from the parsed item. The copied text lists different attribute values.
