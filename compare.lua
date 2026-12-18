package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error(__mainObject__.promptMsg or "PoB requested input", 0) end
if jit then jit.off() end
collectgarbage("stop")
dofile("_SimpleGraphic.def.lua")

__callbackTable__ = {}
function runCallback(name, ...)
    if __callbackTable__[name] then
        return __callbackTable__[name](...)
    elseif __mainObject__ and __mainObject__[name] then
        return __mainObject__[name](__mainObject__, ...)
    end
end

local originalRequire = require
function require(name)
    if name ~= "lcurl.safe" then
        return originalRequire(name)
    end
end

dofile("Launch.lua")
__mainObject__.continuousIntegrationMode = os.getenv("CI")

local loadModule = LoadModule
local deferredUniqueModules = {}
local lazyRuneModsMT = {
    __index = function(rune, key)
        if key ~= "mods" then
            return nil
        end
        local mods = {}
        for _, modLine in ipairs(rune.modLines or {}) do
            if not modLine.bonded then
                local modList = modLib.parseMod(modLine.line)
                for _, mod in ipairs(modList or {}) do
                    table.insert(mods, modLib.setSource(mod, "Rune:" .. rune.name))
                end
            end
        end
        rawset(rune, "mods", mods)
        return mods
    end,
}

function LoadModule(name, ...)
    if name == "Data/Rares" then
        return {}
    end
    if name:sub(1, 13) == "Data/Uniques/" then
        table.insert(deferredUniqueModules, name)
        return {}
    end
    if name == "Modules/ModTools" then
        local module = loadModule(name, ...)
        local formatFlags, cache = modLib.formatFlags, {}
        function modLib.formatFlags(flags, src)
            if flags == 0 then
                return "-"
            end
            local names = cache[src]
            if not names then
                names = {}
                cache[src] = names
            end
            names[flags] = names[flags] or formatFlags(flags, src)
            return names[flags]
        end
        return module
    end
    if name == "Classes/ItemsTab" then
        local parseMod = modLib.parseMod
        modLib.parseMod = function() end
        local ok, r1, r2 = pcall(loadModule, name, ...)
        modLib.parseMod = parseMod
        if not ok then
            error(r1, 0)
        end
        local itemsTabClass = common and common.classes and common.classes.ItemsTab
        if itemsTabClass and itemsTabClass.ItemsTab then
            local initItemsTab = itemsTabClass.ItemsTab
            function itemsTabClass:ItemsTab(...)
                local result = initItemsTab(self, ...)
                for _, slot in pairs(self.runeSlots or {}) do
                    for _, rune in ipairs(slot.list or {}) do
                        if rune.name ~= "None" and not getmetatable(rune) then
                            rune.mods = nil
                            setmetatable(rune, lazyRuneModsMT)
                        end
                    end
                end
                return result
            end
        end
        return r1, r2
    end
    if name == "Classes/PassiveTreeView" then
        local r1, r2 = loadModule(name, ...)
        if common and common.classes and common.classes.PassiveTreeView then
            common.classes.PassiveTreeView.Draw = function() end
        end
        return r1, r2
    end
    return loadModule(name, ...)
end
runCallback("OnInit")
assert(not __mainObject__.promptMsg, __mainObject__.promptMsg)

local mainObj = __mainObject__.main
mainObj.onFrameFuncs["LoadItems"] = nil
mainObj.uniqueDB.loading = nil
mainObj.rareDB.loading = nil

local function indexUniques()
    for _, moduleName in ipairs(deferredUniqueModules) do
        local loaded = loadModule(moduleName)
        if type(loaded) == "table" then
            data.uniques[moduleName] = loaded
        end
    end
    deferredUniqueModules = {}
    local byTitle = {}
    for _, typeList in pairs(data.uniques) do
        for _, raw in pairs(typeList) do
            for line in sanitiseText(raw):gmatch("%s*([^\n]*%S)") do
                local title = escapeGGGString(line)
                if not title:match("^Item Class:") and not title:match("^Rarity:") and title ~= "--------" then
                    byTitle[title] = byTitle[title] or {}
                    table.insert(byTitle[title], raw)
                    break
                end
            end
        end
    end
    return byTitle
end

local function loadUniques(list, raws)
    for _, raw in ipairs(raws) do
        local item = new("Item"):Item(raw, "UNIQUE", true)
        if item.base then
            itemLib.addRuneforgingBaseVariants(item)
            rawset(list, item.name, item)
        end
    end
end

local uniqueRawByTitle, loadingTitle = nil, {}
setmetatable(mainObj.uniqueDB.list, {
    __index = function(list, name)
        if type(name) ~= "string" then
            return
        end
        local pos = name:find(", ", 1, true)
        while pos do
            local title = name:sub(1, pos - 1)
            uniqueRawByTitle = uniqueRawByTitle or indexUniques()
            local raws = uniqueRawByTitle[title]
            if raws and not loadingTitle[title] then
                loadingTitle[title] = true
                local ok, err = pcall(loadUniques, list, raws)
                loadingTitle[title] = nil
                if not ok then
                    error(err, 0)
                end
                uniqueRawByTitle[title] = nil
                local item = rawget(list, name)
                if item then
                    return item
                end
            end
            pos = name:find(", ", pos + 2, true)
        end
    end,
})

build = mainObj.modes["BUILD"]

function loadBuildFromXML(xmlText, name)
    mainObj:SetMode("BUILD", false, name or "", xmlText)
    runCallback("OnFrame")
end

local json = require("dkjson")

local statKeys = {
    "TotalDPS", "CombinedDPS", "FullDPS", "TotalEHP", "Str", "Dex", "Int",
    "Life", "LifeUnreserved", "LifeCost", "LifePerSecondCost", "LifeRegenRecovery",
    "Mana", "ManaUnreserved", "ManaCostPayablePool", "ManaCost", "ManaPerSecondCost", "ManaRegenRecovery",
    "LifePercentCost", "ManaPercentCost", "LifePercentPerSecondCost", "ManaPercentPerSecondCost",
    "ESCost", "ESPerSecondCost", "ESPercentCost", "ESPercentPerSecondCost",
    "RageCost", "SoulCost", "WardCost", "WardPerSecondCost", "WardPercentCost",
    "Spirit", "SpiritUnreserved", "SpiritReserved", "EffectiveMovementSpeedMod",
    "EnergyShield", "EnergyShieldRecharge", "EnergyShieldRechargeDelay", "EnergyShieldRegenRecovery",
    "Armour", "Evasion", "EvadeChance", "AverageEvadeChance", "BlockChance", "BlockChanceMax",
    "EffectiveBlockChance", "DeflectionRating", "DeflectChance", "DeflectEffect", "Ward",
    "sharedMindOverMatter", "PhysicalMaximumHitTaken", "PhysicalMindOverMatter",
}
for _, element in ipairs({ "Fire", "Cold", "Lightning", "Chaos" }) do
    table.insert(statKeys, "Missing" .. element .. "Resist")
    for _, suffix in ipairs({ "Resist", "ResistTotal", "ResistOverCap", "MaximumHitTaken", "MindOverMatter" }) do
        table.insert(statKeys, element .. suffix)
    end
end

local function finite(value)
    if type(value) == "number" and math.abs(value) < math.huge then
        return value
    end
end

local function snapshot(output, skill)
    local stats = { ChaosImmune = not not output.ChaosInoculation }
    for _, key in ipairs(statKeys) do
        stats[key] = finite(output[key])
    end
    if skill.minion and output.Minion then
        stats.MinionTotalDPS = finite(output.Minion.TotalDPS)
        stats.MinionCombinedDPS = finite(output.Minion.CombinedDPS)
    end
    return stats
end

local function equippedSlots(env)
    local slots = {}
    for _, slot in ipairs(build.itemsTab.orderedSlots) do
        -- Calculations use unsuffixed hand names even for set 2 and set 3.
        if not slot.nodeId and not slot.parentSlot and not slot.inactive
            and (slot.weaponSet == env.weaponSet or not slot.weaponSet and slot.shown()) then
            local name = slot.slotName
            local item = env.player.itemList[baseWeaponSlotName(name)]
            if name:match("^Flask ") or name:match("^Charm ") then
                -- PoB tracks activation separately from occupancy for these slots.
                item = build.itemsTab.items[slot.selItemId]
            end
            if item and item == env.override.repItem then
                slots[name] = "candidate"
            else
                slots[name] = item and item.id and tostring(item.id) or json.null
            end
        end
    end
    return slots
end

local function hasGrant(env, group)
    if group.sourceItem or group.sourceNode then
        local grants = group.sourceItem and env.grantedSkillsItems or env.grantedSkillsNodes
        for _, grant in ipairs(grants) do
            if grant.slotName == group.slot and grant.skillId == group.gemList[1].skillId then
                return true
            end
        end
        return false
    end
    if group.source == "Default Attack" and group.usingSkillSet == env.weaponSet then
        local hands = env.player.itemList
        local main, off = itemLib.getDefaultSkills(hands["Weapon 1"], hands["Weapon 2"])
        for _, gem in ipairs(baseWeaponSlotName(group.slot) == "Weapon 1" and main or off) do
            if gem.grantedEffectId == group.gemList[1].skillId then
                return true
            end
        end
        return false
    end
    return true
end

local function skillProfile(skill, output)
    local flags, types = skill.activeEffect.statSet.skillFlags, skill.skillTypes
    local stats = skill.minion and output.Minion or output
    local delivery, damage = {}, {}
    local function positive(key)
        return (stats[key] or 0) > 0
    end
    local function hitDamage(source, key)
        -- PoB keeps per-type values for ailment calculations even on a fake hit.
        return source and (source.AverageHit or 0) > 0 and (source[key] or 0) > 0
    end
    local ailments = {
        Physical = positive("BleedDPS"), Fire = positive("IgniteDPS"), Chaos = positive("PoisonDPS"),
    }
    for _, element in ipairs({ "Physical", "Fire", "Cold", "Lightning", "Chaos" }) do
        local hit = element .. "HitAverage"
        if ailments[element] or positive(element .. "Dot") or hitDamage(stats, hit)
            or hitDamage(stats.MainHand, hit) or hitDamage(stats.OffHand, hit) then
            table.insert(damage, element:lower())
        end
    end

    if types[SkillType.Companion] then
        table.insert(delivery, "companion")
    elseif skill.minion or types[SkillType.CreatesMinion] then
        table.insert(delivery, "minion")
    elseif flags.totem or types[SkillType.SummonsTotem] or types[SkillType.UsedByTotem] then
        table.insert(delivery, "totem")
    elseif flags.trap or types[SkillType.ThrowsTrap] then
        table.insert(delivery, "trap")
    elseif #damage == 0 and not types[SkillType.Damage] and not types[SkillType.DamageOverTime] then
        table.insert(delivery, "support")
    elseif types[SkillType.Attack] then
        table.insert(delivery, "attack")
    elseif types[SkillType.Spell] then
        table.insert(delivery, "spell")
    end
    if flags.triggered or types[SkillType.Triggered] or types[SkillType.Triggers] then
        table.insert(delivery, "trigger")
    end
    if ailments.Physical or ailments.Fire or ailments.Chaos then
        table.insert(delivery, "ailment")
    end
    if types[SkillType.DamageOverTime] or positive("TotalDot") then
        table.insert(delivery, "dot")
    end
    if types[SkillType.Shapeshift] then
        table.insert(delivery, "shapeshift")
    end
    if #delivery == 0 then
        table.insert(delivery, "other")
    end
    return delivery, damage
end

local function enabledSkills(env)
    local groupIds, skills = {}, {}
    for index, group in ipairs(build.skillsTab.socketGroupList) do
        groupIds[group] = index
    end
    for _, skill in ipairs(env.player.activeSkillList) do
        local group, active = skill.socketGroup, skill.activeEffect
        local effect, gem = active.grantedEffect, active.srcInstance
        -- The tooltip calculator reuses saved groups even after their granting item is gone.
        if group and group.enabled and group["set" .. group.usingSkillSet] ~= false
            and gem and gem.enabled and not skill.disableReason
            and not active.statSet.skillFlags.disable and hasGrant(env, group) then
            local gemName = active.gemData and active.gemData.name
            local name = effect.name ~= "" and effect.name or gemName or gem.nameSpec
            local aliases = {}
            if gemName and gemName ~= name then
                table.insert(aliases, gemName)
            end
            local minion = skill.minion
            local attack = minion and minion.mainSkill and minion.mainSkill.activeEffect
            local entry = {
                name = name, aliases = aliases, effect = effect.id, group = groupIds[group],
                set = group.usingSkillSet, count = gem.count or 1, main = skill == env.player.mainSkill,
                spirit_reserved = finite(skill.skillData.SpiritReservedBase),
                full_dps = not not group.includeInFullDPS,
                minion = minion and minion.minionData and minion.minionData.name,
                minion_effect = attack and attack.grantedEffect.id,
            }
            if entry.main then
                entry.delivery, entry.damage = skillProfile(skill, env.player.output)
            end
            table.insert(skills, entry)
        end
    end
    return skills
end

local function passiveFlags(env)
    local flags = {}
    for _, key in ipairs({ "ChaosInoculation", "CannotGainSpiritFromEquipment", "NoManaRegen",
        "IgnoreAttributeRequirements", "GemAttributeRequirementsSatisfiedByHighestAttribute",
        "StrengthSatisfiesMeleeWeaponsAndSkills", "AdditionalRingSlot", "AdditionalWeaponSet" }) do
        flags[key] = not not env.modDB:Flag(nil, key)
    end
    return flags
end

local function selection(env)
    local sets = {}
    for set = 1, build.itemsTab:GetWeaponSetCount(env.modDB) do
        table.insert(sets, set)
    end
    local output = env.player.output
    local stats = snapshot(output, env.player.mainSkill)
    -- MAIN writes a zero even when the tooltip calculator has no rotation.
    if not (output.SkillDPS and next(output.SkillDPS)) then
        stats.FullDPS = nil
    end
    return {
        class = build.spec.curClassName,
        ascendancy = build.spec.curAscendClassId ~= 0 and build.spec.curAscendClassName or json.null,
        level = build.characterLevel, weapon_set = env.weaponSet, sets = sets,
        skills = enabledSkills(env), slots = equippedSlots(env),
        stats = stats, flags = passiveFlags(env),
        penalty = env.configInput.resistancePenalty or -60,
    }
end

local craftGroups = {
    IncreasedLife = "life", MaximumLifeIncreasePercent = "life",
    IncreasedMana = "mana", MaximumManaIncreasePercent = "mana",
    BaseSpirit = "spirit", LocalIncreasedSpiritPercent = "spirit", MovementVelocity = "speed",
    FireResistance = "resist", ColdResistance = "resist", LightningResistance = "resist",
    ChaosResistance = "resist", AllResistances = "resist",
    Strength = "attributes", Dexterity = "attributes", Intelligence = "attributes", AllAttributes = "attributes",
    ManaRegeneration = "regen", LifeRegeneration = "regen",
    LocalPhysicalDamageReductionRating = "defence", LocalPhysicalDamageReductionRatingPercent = "defence",
    LocalEvasionRating = "defence", LocalEvasionRatingIncreasePercent = "defence",
    LocalEnergyShield = "defence", LocalEnergyShieldPercent = "defence",
    LocalArmourAndEvasion = "defence", LocalArmourAndEnergyShield = "defence", LocalEvasionAndEnergyShield = "defence",
    LocalPhysicalDamage = "weapon_damage", LocalPhysicalDamagePercent = "weapon_damage",
    LocalFireDamage = "weapon_damage", LocalColdDamage = "weapon_damage", LocalLightningDamage = "weapon_damage",
}

local function craftTargets(item, counts, occupied)
    local candidates, best = {}, {}
    for id, mod in pairs(item.affixes) do
        local target = craftGroups[mod.group]
        if mod.group and mod.group:match("^GlobalIncrease%a*SkillGemLevel") then
            target = "skill_levels"
        end
        if target and not occupied[mod.group] and (mod.type == "Prefix" or mod.type == "Suffix")
            and item:GetModSpawnWeight(mod) > 0 then
            local side = mod.type:lower()
            if counts[side] < counts[side .. "_limit"] then
                table.insert(candidates, mod)
                local old = best[target]
                if mod.level <= item.itemLevel and (not old or mod.level > item.affixes[old].level
                    or mod.level == item.affixes[old].level and id < old) then
                    best[target] = id
                end
            end
        end
    end
    local targets = setmetatable({}, { __jsontype = "object" })
    for target, id in pairs(best) do
        local mod, tier = item.affixes[id], 1
        -- As in PoB's crafting list, rank within the base's series, including higher item levels.
        for _, other in ipairs(candidates) do
            if other.type == mod.type and other.group == mod.group and other.level > mod.level
                and tableDeepEquals(other.statOrder, mod.statOrder) then
                tier = tier + 1
            end
        end
        targets[target] = {
            side = mod.type:lower(),
            tier = ("T%d %s (%s)"):format(tier, mod.affix, table.concat(mod, ", ")),
        }
    end
    return targets
end

local function statPattern(line)
    return (line:gsub("%(%-?[%d%.]+%-%-?[%d%.]+%)", "#"):gsub("%-?%d+%.?%d*", "#"))
end

local function verifiedAffixes(item, raw)
    if not item.crafted or not item.affixes or not item.itemLevel or item.itemLevel < 1
        or item.type == "Charm" or item.type == "Flask"
        or (item.rarity ~= "RARE" and item.rarity ~= "MAGIC") then
        return
    end
    -- Normalisation can reserialize the item, clearing advancedCopy. Cross-check
    -- original headings against PoB's resolved groups instead of counting stat lines.
    local headings = { prefix = {}, suffix = {} }
    for line in raw:gmatch("[^\r\n]+") do
        local side, name = line:match('^%s*{ [^"]-(%a+) Modifier "([^"]+)"')
        local sideNames = side and headings[side:lower()]
        if sideNames then
            table.insert(sideNames, name)
        end
    end
    local counts = {
        prefix = 0, suffix = 0,
        prefix_limit = item.prefixes.limit or item.affixLimit / 2,
        suffix_limit = item.suffixes.limit or item.affixLimit / 2,
    }
    local occupied, expected = {}, { prefix = 0, suffix = 0 }
    local open = #headings.prefix < counts.prefix_limit or #headings.suffix < counts.suffix_limit
    local patterns = {}
    for side, list in pairs({ prefix = item.prefixes, suffix = item.suffixes }) do
        for _, entry in ipairs(list) do
            if entry.modId ~= "None" then
                local mod = item.affixes[entry.modId]
                counts[side] = counts[side] + 1
                if not mod or not mod.group or occupied[mod.group] or mod.type:lower() ~= side
                    or mod.affix ~= headings[side][counts[side]] then
                    return
                end
                occupied[mod.group] = true
                expected[side] = expected[side] + #mod
                -- Only infer available groups if the parsed stats confirm the
                -- headings. PoB can fall back to a same-named mod on another base.
                if open then
                    if item:GetModSpawnWeight(mod) <= 0 then
                        return
                    end
                    for _, text in ipairs(mod) do
                        local key = side .. statPattern(text)
                        patterns[key] = (patterns[key] or 0) + 1
                    end
                end
            end
        end
        if counts[side] ~= #headings[side] or counts[side] > counts[side .. "_limit"] then
            return
        end
    end
    for _, line in ipairs(item.explicitModLines) do
        local side = line.prefix and "prefix" or line.suffix and "suffix"
        if not side then
            return
        end
        expected[side] = expected[side] - 1
        if open then
            local key = side .. statPattern(line.line)
            if not patterns[key] or patterns[key] == 0 then
                return
            end
            patterns[key] = patterns[key] - 1
        end
    end
    if not next(occupied) or expected.prefix ~= 0 or expected.suffix ~= 0 then
        return
    end
    counts.targets = craftTargets(item, counts, occupied)
    return counts
end

local function identified(item, raw)
    return item.name ~= "Unidentified item" and not ("\n" .. raw .. "\n"):find("\nUnidentified\r?\n")
end

local function itemInfo(item, raw)
    local known = identified(item, raw)
    local unique = known and item:GetUniqueDBItem()
    local info = {
        base = item.base.name, unique = unique and unique.title or json.null,
        rarity = item.rarity:lower(), identified = known,
        item_level = item.itemLevel, type = item.type, required_level = item.requirements.level or 0,
        required_class = item.classRestriction, corrupted = not not item.corrupted,
        mirrored = not not item.mirrored, unmodifiable = not not item.sanctified,
    }
    for line in raw:gmatch("[^\r\n]+") do
        local text = line:lower()
        if text == "unmodifiable" or text == "cannot be modified" then
            info.unmodifiable = true
        end
    end
    if info.identified and not (info.corrupted or info.mirrored or info.unmodifiable) then
        info.affixes = verifiedAffixes(item, raw)
    end
    return info
end

local function selectSkill(groupIndex, effectId)
    local group = build.skillsTab.socketGroupList[groupIndex]
    local weaponSet = build.calcsTab.mainEnv.weaponSet
    for index, skill in ipairs(group.displaySkillList) do
        if skill.activeEffect.grantedEffect.id == effectId then
            build.mainSocketGroup = groupIndex
            group.mainActiveSkill = index
            build.buildFlag = true
            runCallback("OnFrame")
            local env = build.calcsTab.mainEnv
            local main = env.player.mainSkill
            if env.weaponSet == weaponSet and main.socketGroup == group
                and main.activeEffect.grantedEffect.id == effectId then
                return
            end
            break
        end
    end
    error("PoB2 could not select that skill in the active weapon set.", 0)
end

local function loadComparison(xml)
    if GlobalCache and GlobalCache.cachedData then
        wipeGlobalCache()
    end
    loadBuildFromXML(xml, "Comparison")
    runCallback("OnFrame")
end

local loadedXml, defaultGroup, defaultSkills, activeGroup, activeEffect
local function compare(xml, raw, groupIndex, effectId)
    __mainObject__.promptMsg = nil
    if xml ~= loadedXml then
        loadedXml = nil
        local ok, err = pcall(loadComparison, xml)
        if not collectgarbage("isrunning") then
            collectgarbage("restart")
        end
        if not ok then
            error(err, 0)
        end
        if __mainObject__.promptMsg then
            error(StripEscapes(__mainObject__.promptMsg), 0)
        end
        if not build.targetVersion or not (build.calcsTab and build.calcsTab.mainEnv) then
            error("Cannot load this build. Open and save it in Path of Building 2 first.", 0)
        end
        defaultGroup, defaultSkills = build.mainSocketGroup, {}
        for index, group in ipairs(build.skillsTab.socketGroupList) do
            defaultSkills[index] = group.mainActiveSkill
        end
        activeGroup, activeEffect = nil, nil
    end

    if groupIndex ~= activeGroup or effectId ~= activeEffect then
        loadedXml = nil
        build.mainSocketGroup = defaultGroup
        for index, group in ipairs(build.skillsTab.socketGroupList) do
            group.mainActiveSkill = defaultSkills[index]
        end
        if groupIndex then
            selectSkill(tonumber(groupIndex), effectId)
        else
            build.buildFlag = true
            runCallback("OnFrame")
        end
        activeGroup, activeEffect = groupIndex, effectId
    end
    local mainSkill = build.calcsTab.mainEnv.player.mainSkill
    local effect = mainSkill and mainSkill.activeEffect
    if not (effect and effect.grantedEffect and effect.grantedEffect.name) then
        error("Select a main skill in PoB2 and save the build first.", 0)
    end
    loadedXml = xml
    local selected = selection(build.calcsTab.mainEnv)
    if raw == "" then
        return json.encode(selected)
    end

    local function savedNodes()
        for _, section in ipairs(build.xmlSectionList) do
            if section.elem == "Tree" then
                local specs = {}
                for _, spec in ipairs(section) do
                    if type(spec) == "table" and spec.elem == "Spec" then
                        table.insert(specs, spec.attrib.nodes or "")
                    end
                end
                return specs[build.treeTab.activeSpec] or ""
            end
        end
        return ""
    end

    local warnings = setmetatable({}, { __jsontype = "array" })
    local missing = {}
    for id in savedNodes():gmatch("%d+") do
        if not build.spec.allocNodes[tonumber(id)] then
            table.insert(missing, id)
        end
    end
    if #missing > 0 then
        table.insert(warnings, "PoB2 did not allocate saved passive nodes " .. table.concat(missing, ", "))
    end

    local items = build.itemsTab
    items.showStatDifferences = true
    items:SetDisplayItem(nil)
    local attributes = { Str = "Strength", Dex = "Dexterity", Int = "Intelligence" }

    local function statsWithSlotEmpty(slotName)
        local calculate = build.calcsTab:GetMiscCalculator()
        return calculate({ repSlotName = slotName }, false, nil, true)
    end

    local function attributeShortfalls(env)
        local output, mods = env.player.output, env.modDB
        local deficits = {}
        if mods:Flag(nil, "IgnoreAttributeRequirements") then
            return deficits
        end
        local highest = mods:Flag(nil, "GemAttributeRequirementsSatisfiedByHighestAttribute")
        local useStrength = mods:Flag(nil, "StrengthSatisfiesMeleeWeaponsAndSkills")
        for _, source in ipairs(env.requirementsTable) do
            local item, gem = source.sourceItem, source.sourceGem
            local stats = output
            if item and item == env.override.repItem and (source.Str > 0 or source.Dex > 0 or source.Int > 0) then
                stats = statsWithSlotEmpty(env.override.repSlotName)
            end
            local melee = useStrength and (item and item.base.weapon and env.data.weaponTypeInfo[item.base.type].melee
                or gem and gem.gemData.tags.melee)
            for attr, label in pairs(attributes) do
                local needed = source[attr] or 0
                if item then
                    needed = output[attr .. "RequirementsOn" .. source.sourceSlot] or 0
                elseif gem then
                    needed = math.floor(needed * output.GlobalGemAttributeRequirements)
                end
                local have = math.min(stats[attr], output[attr])
                if highest and gem then
                    have = math.max(stats.Str, stats.Dex, stats.Int)
                elseif melee then
                    have = math.max(have, math.min(stats.Str, output.Str))
                end
                if needed > have then
                    local key = item or gem or source.source
                    local requirement = source.source .. " require"
                    if item then
                        requirement = ("%s (%s) requires"):format(source.sourceSlot, item.name)
                    elseif gem then
                        requirement = gem.nameSpec .. " requires"
                    end
                    deficits[key] = deficits[key] or {}
                    deficits[key][attr] = {
                        amount = needed - have,
                        required = needed,
                        message = ("%s %s %d (have %d)"):format(requirement, label, needed, have),
                    }
                end
            end
        end
        return deficits
    end

    local existing = attributeShortfalls(build.calcsTab.mainEnv)
    local function profileRestrictions(env, item, group, skill, fail)
        if group and not group.sourceItem and not skill.disableReason and not hasGrant(env, group) then
            fail("skill", "Loses " .. effect.grantedEffect.name)
        end
        if item.classRestriction and item.classRestriction ~= build.spec.curClassName then
            fail("restriction", item.name .. " requires class " .. item.classRestriction)
        end
        local slot = env.override.repSlotName
        if selected.slots[slot] ~= nil and item.type ~= "Flask" and item.type ~= "Charm"
            and not env.player.itemList[baseWeaponSlotName(slot)] then
            fail("restriction", slot .. " is disabled in this configuration")
        end
        -- The pinned parser leaves the restriction on Smith's Masterwork unparsed.
        local smith = env.allocNodes[9988]
        if item.type == "Body Armour" and item.rarity ~= "NORMAL" and smith and smith.dn == "Smith's Masterwork" then
            fail("restriction", "Smith's Masterwork requires Normal Body Armour")
        end
        if not identified(item, raw) then
            fail("unknown", "Identify the item to verify its requirements")
        end
    end

    local function unmetRequirements(env)
        local item = env.override.repItem
        local unmet, failures, unchanged = {}, {}, {}
        local function fail(kind, message, required)
            table.insert(failures, { kind = kind, message = message, required = required })
        end
        local level = item.requirements.level or 0
        if level > build.characterLevel then
            fail("level", ("%s requires level %d (have %d)"):format(item.name, level, build.characterLevel), level)
        end
        local seen, prior = {}, {}
        for source, deficits in pairs(attributeShortfalls(env)) do
            for attr, deficit in pairs(deficits) do
                local old = existing[source] and existing[source][attr]
                if not old or deficit.amount > old.amount then
                    if not seen[deficit.message] then
                        fail("attribute", deficit.message, deficit.required)
                        seen[deficit.message] = true
                    end
                else
                    prior[deficit.message] = true
                end
            end
        end
        for message in pairs(prior) do
            if not seen[message] then
                table.insert(unchanged, message)
            end
        end
        local skill = env.player.mainSkill
        if skill.disableReason and not mainSkill.disableReason then
            local weapons = {}
            for weapon in pairs(effect.grantedEffect.weaponTypes or {}) do
                table.insert(weapons, weapon)
            end
            table.sort(weapons)
            local required = #weapons > 0 and (" requires " .. table.concat(weapons, " or ")) or ""
            fail("skill", ("%s%s (equipped %s, %s)"):format(
                effect.grantedEffect.name, required, item.type, skill.disableReason))
        end
        local group = mainSkill.socketGroup
        if group and group.sourceItem and not hasGrant(env, group) then
            fail("skill", ("Loses %s granted by %s"):format(effect.grantedEffect.name, group.sourceItem.name))
        end
        for _, failure in ipairs(failures) do
            table.insert(unmet, failure.message)
        end
        profileRestrictions(env, item, group, skill, fail)
        table.sort(unmet)
        table.sort(unchanged)
        table.sort(failures, function(a, b) return a.message < b.message end)
        return unmet, failures, unchanged
    end

    local calcs = build.calcsTab.calcs
    local perform = calcs.perform
    local envByOutput = {}
    function calcs.perform(env, ...)
        perform(env, ...)
        if env.override.repItem and env.override.repItem == items.displayItem then
            envByOutput[env.player.output] = env
        end
    end

    local comparisons = {}
    local original = build.AddStatComparesToTooltip
    function build:AddStatComparesToTooltip(tooltip, before, after, header, ...)
        local env = envByOutput[after]
        if tooltip == items.displayItemTooltip and env then
            local slot = items.slots[env.override.repSlotName]
            local replaced = items.items[slot.selItemId]
            local unmet, failures, unchanged = unmetRequirements(env)
            local required = setmetatable({}, { __jsontype = "object" })
            for attr in pairs(attributes) do
                required[attr] = finite(after[attr .. "RequirementsOn" .. baseWeaponSlotName(slot.slotName)])
            end
            table.insert(comparisons, {
                slot = slot.label or slot.slotName,
                slot_id = env.override.repSlotName,
                replaced = replaced and replaced.name or json.null,
                before = snapshot(before, mainSkill),
                after = snapshot(after, env.player.mainSkill),
                after_slots = equippedSlots(env),
                after_skills = enabledSkills(env),
                after_flags = passiveFlags(env),
                required_attributes = required,
                unmet_requirements = unmet,
                failures = failures,
                existing_requirements = unchanged,
            })
        end
        return original(self, tooltip, before, after, header, ...)
    end

    local ok, err = pcall(items.CreateDisplayItemFromRaw, items, raw, true)
    calcs.perform = perform
    build.AddStatComparesToTooltip = original
    if not ok then
        error(err, 0)
    end
    if not items.displayItem then
        error("PoB could not parse the item. Paste the full English Ctrl+C item text.", 0)
    end
    if #comparisons == 0 then
        error("PoB found no compatible equipment slot for this item in the active build.", 0)
    end

    local lines = {}
    for _, entry in ipairs(items.displayItemTooltip.lines) do
        if entry.text then
            for line in StripEscapes(entry.text):gmatch("[^\r\n]+") do
                table.insert(lines, line)
            end
        end
    end
    local item = items.displayItem
    local quality = tonumber(raw:match("Quality: %+(%d+)%%")) or 0
    if item.base.quality and item.quality and item.quality ~= quality then
        table.insert(warnings, ("PoB2 applied %d%% quality on paste (copied %d%%)."):format(item.quality, quality))
    end
    local tooltipText = table.concat(lines, "\n")
    for line in raw:gmatch("[^\r\n]+") do
        local mod = line:match("^%s*(.-)%s+%(rune%)%s*$")
        if mod and not tooltipText:find(mod, 1, true) then
            table.insert(warnings, "Copied rune line absent from PoB2's tooltip: " .. mod)
        end
    end
    if (item.requirements.level or 0) > build.characterLevel then
        table.insert(warnings, ("Requires level %d. Build is level %d."):format(item.requirements.level, build.characterLevel))
    end
    return json.encode({
        item = item.name,
        item_info = itemInfo(item, raw),
        selection = selected,
        skill = effect.grantedEffect.name,
        ascendancy = build.spec.curAscendClassName,
        comparisons = comparisons,
        tooltip = lines,
        warnings = warnings,
    })
end

if ... then
    return compare(...)
end
return compare
