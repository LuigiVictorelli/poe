package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error(__mainObject__.promptMsg or "PoB requested input", 0) end
if jit then jit.off() end
collectgarbage("stop")
dofile("HeadlessWrapper.lua")
collectgarbage("restart")

local function numbers(output)
    local stats = { ChaosImmune = not not output.ChaosInoculation }
    for key, value in pairs(output) do
        if type(key) == "string" and type(value) == "number" and math.abs(value) < math.huge then
            stats[key] = value
        end
    end
    return stats
end

local loadedXml
local function calculate(xml, raw)
    __mainObject__.promptMsg = nil
    if xml ~= loadedXml then
        if GlobalCache and GlobalCache.cachedData then
            wipeGlobalCache()
        end
        loadedXml = nil
        loadBuildFromXML(xml, "Stormweaver")
        runCallback("OnFrame")
        assert(not __mainObject__.promptMsg, __mainObject__.promptMsg)
        loadedXml = xml
    end

    local items = build.itemsTab
    items.showStatDifferences = true
    items:SetDisplayItem(nil)
    items:CreateDisplayItemFromRaw(raw, true)
    assert(items.displayItem, "PoB2 could not parse the item")

    local lines = {}
    for _, entry in ipairs(items.displayItemTooltip.lines) do
        if entry.text then
            table.insert(lines, StripEscapes(entry.text))
        end
    end
    local calc, base = build.calcsTab:GetMiscCalculator()
    local before = numbers(base)
    local after = calc({ repSlotName = items.displayItem:GetPrimarySlot(), repItem = items.displayItem })
    return require("dkjson").encode({ tooltip = lines, before = before, after = numbers(after) })
end

if ... then
    return calculate(...)
end
return calculate
