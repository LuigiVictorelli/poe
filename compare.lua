local xml, raw = ...
package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error(__mainObject__.promptMsg or "PoB requested input", 0) end
dofile("HeadlessWrapper.lua")
local json = require("dkjson")

loadBuildFromXML(xml, "Comparison")
runCallback("OnFrame")
if __mainObject__.promptMsg then
    error(StripEscapes(__mainObject__.promptMsg), 0)
end
if not build.targetVersion or not (build.calcsTab and build.calcsTab.mainEnv) then
    error("Cannot load this build. Open and save it in Path of Building 2 first.", 0)
end

local mainSkill = build.calcsTab.mainEnv.player.mainSkill
local effect = mainSkill and mainSkill.activeEffect
if not (effect and effect.grantedEffect and effect.grantedEffect.name) then
    error("Select a main skill in PoB2 and save the build first.", 0)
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
local comparisons = {}
local original = build.AddStatComparesToTooltip
function build:AddStatComparesToTooltip(tooltip, before, after, header, ...)
    local text = StripEscapes(header)
    local slot = text:match("^Equipping this item in (.-) will give you:")
    if tooltip == items.displayItemTooltip and slot then
        table.insert(comparisons, {
            slot = slot,
            replaced = text:match("%(replacing (.*)%)$") or json.null,
            before = snapshot(before),
            after = snapshot(after),
        })
    end
    return original(self, tooltip, before, after, header, ...)
end

items:CreateDisplayItemFromRaw(raw, true)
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
