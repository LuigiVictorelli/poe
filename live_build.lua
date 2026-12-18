package.path = "../runtime/lua/?.lua;../runtime/lua/?/init.lua;./?.lua"
package.cpath = "../runtime/?.dll"
arg = {}
print = function() end
io.read = function() error("PoB2 requested input", 0) end
if jit then jit.off() end
collectgarbage("stop")
dofile("HeadlessWrapper.lua")
collectgarbage("restart")
local json = require("dkjson")
local body = ...
local character = json.decode(body)
local passives = character.passives
character.jewels = character.jewels or {}
passives.jewel_data = passives.jewel_data or {}
passives.specialisations = passives.specialisations or {}
passives.skill_overrides = passives.skill_overrides or {}
passives.quest_stats = passives.quest_stats or {}

newBuild()
build.importTab:ImportPassiveTreeAndJewels(character)
build.calcsTab:BuildOutput()
build.importTab:ImportItemsAndSkills(character)
runCallback("OnFrame")
assert(not __mainObject__.promptMsg, "PoB2 could not import the character")
return json.encode(assert(build:SaveDB("code")))
