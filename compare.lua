package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error(__mainObject__.promptMsg or "PoB requested input", 0) end
dofile("HeadlessWrapper.lua")
local json = require("dkjson")

local loadedXml = nil
local function compare(xml, raw)
    __mainObject__.promptMsg = nil
    if xml ~= loadedXml then
        if GlobalCache and GlobalCache.cachedData then
            wipeGlobalCache()
        end
        loadedXml = nil
        loadBuildFromXML(xml, "Comparison")
        runCallback("OnFrame")
        if __mainObject__.promptMsg then
            error(StripEscapes(__mainObject__.promptMsg), 0)
        end
        if not build.targetVersion or not (build.calcsTab and build.calcsTab.mainEnv) then
            error("Cannot load this build. Open and save it in Path of Building 2 first.", 0)
        end
    end

    local mainSkill = build.calcsTab.mainEnv.player.mainSkill
    local effect = mainSkill and mainSkill.activeEffect
    if not (effect and effect.grantedEffect and effect.grantedEffect.name) then
        error("Select a main skill in PoB2 and save the build first.", 0)
    end
    loadedXml = xml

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

    local keys = {
        "TotalDPS", "CombinedDPS", "FullDPS", "Life", "EnergyShield", "TotalEHP",
        "FireResist", "ColdResist", "LightningResist", "ChaosResist",
        "MissingFireResist", "MissingColdResist", "MissingLightningResist", "MissingChaosResist",
        "ManaRegenRecovery", "ManaPerSecondCost",
    }
    local function snapshot(output)
        local stats = {}
        for _, key in ipairs(keys) do
            stats[key] = output[key]
        end
        if stats.TotalEHP == math.huge then
            stats.TotalEHP = nil
        end
        if mainSkill.minion and output.Minion then
            stats.MinionTotalDPS = output.Minion.TotalDPS
            stats.MinionCombinedDPS = output.Minion.CombinedDPS
        end
        return stats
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
                        message = ("%s %s %d (have %d)"):format(requirement, label, needed, have),
                    }
                end
            end
        end
        return deficits
    end

    local existing = attributeShortfalls(build.calcsTab.mainEnv)
    local function unmetRequirements(env)
        local item = env.override.repItem
        local unmet = setmetatable({}, { __jsontype = "array" })
        local level = item.requirements.level or 0
        if level > build.characterLevel then
            table.insert(unmet, ("%s requires level %d (have %d)"):format(item.name, level, build.characterLevel))
        end
        local seen = {}
        for source, deficits in pairs(attributeShortfalls(env)) do
            for attr, deficit in pairs(deficits) do
                local old = existing[source] and existing[source][attr]
                if (not old or deficit.amount > old.amount) and not seen[deficit.message] then
                    table.insert(unmet, deficit.message)
                    seen[deficit.message] = true
                end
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
            table.insert(unmet, ("%s%s (equipped %s, %s)"):format(
                effect.grantedEffect.name, required, item.type, skill.disableReason))
        end
        local group = mainSkill.socketGroup
        if group and group.sourceItem then
            local granted = isValueInArrayPred(env.grantedSkillsItems, function(grant)
                return grant.slotName == group.slot and grant.skillId == group.gemList[1].skillId
            end)
            if not granted then
                table.insert(unmet, ("Loses %s granted by %s"):format(effect.grantedEffect.name, group.sourceItem.name))
            end
        end
        table.sort(unmet)
        return unmet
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
            table.insert(comparisons, {
                slot = slot.label or slot.slotName,
                replaced = replaced and replaced.name or json.null,
                before = snapshot(before),
                after = snapshot(after),
                unmet_requirements = unmetRequirements(env),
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
        skill = effect.grantedEffect.name,
        ascendancy = build.spec.curAscendClassName,
        comparisons = comparisons,
        tooltip = lines,
        warnings = warnings,
    })
end

local xml, raw = ...
if xml ~= nil then
    return compare(xml, raw)
end
return compare
