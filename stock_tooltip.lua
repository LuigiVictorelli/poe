local xml, raw = ...
package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error(__mainObject__.promptMsg or "PoB requested input", 0) end
dofile("HeadlessWrapper.lua")

loadBuildFromXML(xml, "Stormweaver")
runCallback("OnFrame")
assert(not __mainObject__.promptMsg, __mainObject__.promptMsg)
local items = build.itemsTab
items.showStatDifferences = true
items:CreateDisplayItemFromRaw(raw, true)
assert(items.displayItem, "PoB2 could not parse the belt")

local lines = {}
for _, entry in ipairs(items.displayItemTooltip.lines) do
    if entry.text then
        table.insert(lines, StripEscapes(entry.text))
    end
end
return require("dkjson").encode(lines)
