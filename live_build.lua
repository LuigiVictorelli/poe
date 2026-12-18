runCallback("OnFrame")
collectgarbage("restart")
assert(not __mainObject__.promptMsg, __mainObject__.promptMsg)
build = __mainObject__.main.modes["BUILD"]
local json = require("dkjson")
local body = ...
local character = json.decode(body)
local passives = character.passives
character.jewels = character.jewels or {}
passives.jewel_data = passives.jewel_data or {}
passives.specialisations = passives.specialisations or {}
passives.skill_overrides = passives.skill_overrides or {}
passives.quest_stats = passives.quest_stats or {}

build.importTab:ImportPassiveTreeAndJewels(character)
build.calcsTab:BuildOutput()
build.importTab:ImportItemsAndSkills(character)
runCallback("OnFrame")
assert(not __mainObject__.promptMsg, "PoB2 could not import the character")
return json.encode(assert(build:SaveDB("code")))
