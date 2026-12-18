const $ = selector => document.querySelector(selector)
const label = key => ({es:"Energy shield", dot:"Damage over time", regen:"Regeneration"}[key] ||
    key.charAt(0).toUpperCase() + key.slice(1).replaceAll("_", " "))
let statusData, draft, page = "home", chatReady = false
let queue = Promise.resolve()
function send(command, data = null) {
    queue = queue.then(() => pywebview.api.dispatch(command, data))
}
function node(tag, text, cls) {
    const el = document.createElement(tag)
    if (text != null) el.textContent = text
    if (cls) el.className = cls
    return el
}
function button(title, action, cls) {
    const b = node("button", title, cls)
    b.onclick = action
    return b
}
function select(options, value, change) {
    const el = node("select")
    for (const [key, title] of options) el.add(new Option(title, key ?? "", false, key === value))
    el.onchange = () => change(el.value || null)
    return el
}
function field(value, placeholder = "") {
    const el = node("input")
    el.value = value ?? ""
    el.placeholder = placeholder
    return el
}
function check(parent, title, value) {
    const input = node("input")
    input.type = "checkbox"
    input.checked = value
    const row = node("label")
    row.append(input, title)
    parent.append(row)
    return input
}
function view(name, ...actions) {
    page = name
    for (const el of document.querySelectorAll("main>section")) el.hidden = el.id !== page
    $("nav").hidden = name !== "home"
    $(".actions").hidden = !actions.length
    $(".actions").replaceChildren(...actions)
    $("main").scrollTop = 0
    updateStatus()
}
function updateStatus() {
    const s = statusData
    $("#title").textContent = s.title[0]
    $("#title").className = s.error ? "error" : s.live ? "live" : ""
    $("#zone").textContent = s.title[1]
    $("#refresh").hidden = !s.live
    $("#settings").disabled = s.busy || page === "editor"
    $("#edit").textContent = s.skill ? "Edit build" : s.problem || "Set up build"
    $("#edit").disabled = !s.local || !s.ready || s.busy
    $("#stage").textContent = s.skill ? [s.skill, label(s.focus), s.stage && label(s.stage)].filter(Boolean).join(" · ") : "Basic comparison"
    $("#welcomeTip").textContent = s.skill ? "Gear checks use your skill and priorities." :
        "Set up your build for advice tailored to your skill, or copy an item now for a basic comparison."
    const message = s.busy ? "Checking your build…" : s.notice || s.status ||
        (s.pending ? "New comparison ready. Your changes are still here." : "")
    $("#notice").textContent = message
    $("#notice").hidden = !message
    $("form").hidden = !chatReady || page !== "home"
    $("#hint").textContent = !$("form").hidden ? "Ask sends recent comparisons and chat to Codex." :
        page === "editor" ? "F9 hides this panel and keeps your changes." : "Ctrl+C compares an item  ·  F9 hides this panel"
    for (const el of document.querySelectorAll("#editor button, #editor select, .actions button")) el.disabled = s.busy
}
const priorities = [
    ["balanced", "Balanced", "A bit of everything", "M12 3v17M6 21h12M3 7l9-2 9 2M5 7l-4 8h8zM19 7l-4 8h8z"],
    ["damage", "More damage", "Hit harder", "M4 20l5-5M5 11l8 8M8 14L18 3l4-1-1 5-10 10M2 18l4 4"],
    ["defence", "Stay alive", "Survive bigger hits", "M12 2L3 6v5q1 7 9 11 8-4 9-11V6zM12 6v11"],
    ["speed", "Move faster", "Get around quickly", "M3 7h14l-4-4M1 12h22l-5-5M4 17h12l-4 4"]
]
function setup(data) {
    const editor = $("#editor"), v = data.values
    const name = v.ascendancy || v.custom_ascendancy || v.class || v.custom_class
    editor.replaceChildren(node("div", "Level " + data.level + "  ·  " + name, "kicker"),
        node("h1", data.imported ? "Review your build" : "Your build"),
        node("p", "We found your gear and skills. Choose what to focus on.", "intro"))
    const skill = select(data.skills.map(s => [s, s]), v.skill, value => send("skill", value))
    skill.id = "skill"
    const focus = node("div")
    focus.id = "priorities"
    for (const [key, title, detail, path] of priorities) {
        const b = button("", () => send("change", ["focus", key]))
        b.dataset.focus = key
        b.setAttribute("aria-label", title)
        b.innerHTML = '<svg viewBox="0 0 24 24"><path d="' + path + '"/></svg>'
        const text = node("div")
        text.append(node("strong", title), node("small", detail))
        b.append(text)
        focus.append(b)
    }
    const advanced = node("details")
    advanced.id = "advanced"
    advanced.append(node("summary", "Advanced"), node("div"))
    advanced.ontoggle = () => {
        if (advanced.open) advanced.scrollIntoView({block:"start"})
    }
    editor.append(node("h3", "Which skill do you use most?"), skill,
        node("h3", "What matters most to you?"), focus, node("p", "", "note"), advanced)
    const cancel = button("Cancel", () => {
        if (draft.dirty) {
            $(".actions").replaceChildren(button("Keep editing", actions), button("Discard changes", () => send("cancel")))
        } else send("cancel")
    })
    function actions() {
        view("editor", cancel, button("Save build", () => send("save"), "primary"))
    }
    actions()
    fields(data)
}
function fields(data) {
    const v = data.values
    draft = data
    $("#skill").value = v.skill
    for (const b of document.querySelectorAll("[data-focus]")) {
        b.classList.toggle("on", b.dataset.focus === v.focus)
        b.setAttribute("aria-pressed", b.dataset.focus === v.focus)
    }
    $("#editor .note").textContent = v.metric === "utility" ?
        "No damage estimate for this skill. We’ll compare your other stats." :
        "We’ll check " + v.skill + " and protect your " + v.defences.map(label).join(", ").toLowerCase() + "."
    const box = $("#advanced>div")
    const active = document.activeElement.dataset.field
    const scroll = $("main").scrollTop
    box.replaceChildren()
    const heading = title => box.append(node("h3", title))
    function choose(key, title, options) {
        box.append(node("label", title), select(options, v[key], value => send("change", [key, value])))
    }
    function number(key, title) {
        const el = field(v[key], "Optional")
        el.dataset.field = key
        el.onchange = () => send("change", [key, el.value])
        box.append(node("label", title), el)
    }
    function many(key, title, items) {
        if (!items.length && !v[key].length) return
        heading(title)
        const row = node("div", null, "wrap")
        for (const item of new Set([...items, ...v[key]])) {
            const on = v[key].includes(item)
            const b = button(label(item), () => send("toggle", [key, item]), on ? "on" : "")
            b.setAttribute("aria-pressed", on)
            row.append(b)
        }
        box.append(row)
    }
    heading("Weapon set " + v.weapon_set)
    many("delivery", "How your skill works", data.delivery)
    many("damage", "Damage types", data.damage)
    const metrics = Object.entries(data.metrics)
    if (!(v.metric in data.metrics)) metrics.unshift([v.metric, "Unavailable. Choose another option."])
    choose("metric", "Damage to compare", metrics)
    many("protected_skills", "Other skills to keep", data.protection)
    many("locked_slots", "Gear you won’t replace", data.slots)
    choose("spirit", "Spirit", [["keep","Keep skills active"],["extra","Keep extra Spirit free"],["report","Show changes only"]])
    if (v.spirit === "extra") number("extra", "Spare Spirit")
    for (const key of ["mana","life"]) {
        choose(key, label(key) + " use", Object.entries(data.costs))
        if (v[key] !== "none") number(key + "_keep", "Amount to keep")
        if (v[key] === "burst") number(key + "_seconds", "Seconds of use")
        if (v[key] === "conditional") choose(key + "_source", "Recovery source",
            [[null,"Choose a source"], ...data.sources.map(s => [s,label(s)])])
    }
    many("defences", "Defences", data.defences)
    for (const key of ["elemental","chaos"]) {
        choose(key, label(key) + " resistance", [["stage","Follow my progress"],["cap","Stay at the cap"],["minimum","Set a minimum"]])
        if (v[key] === "minimum") number(key + "_pct", "Minimum %")
    }
    number("speed_pct", "Minimum movement speed bonus %")
    for (const kind of data.damage.slice(0,5)) number("hit_" + kind, label(kind) + " hit to survive")
    choose("fallback_stage", "When the current area is unknown", data.stages)
    many("craft", "Crafting goals in priority order", data.craft)
    v.craft.forEach((key, i) => {
        const row = node("p", null, "row")
        row.append(node("span", (i+1) + ". " + label(key), "grow"))
        if (i) row.append(button("Move up", () => send("move", [key,-1])))
        box.append(row)
    })
    box.append(button("Review details", () => send("review")))
    if (active) box.querySelector('[data-field="' + active + '"]')?.focus()
    $("main").scrollTop = scroll
}
function settings() {
    const s = statusData, box = $("#options")
    box.replaceChildren(node("h1","Settings"))
    const wiki = check(box, "Load wiki art", s.settings.wiki)
    box.append(node("small","poe2wiki receives item and skill names. Artwork by Grinding Gear Games."))
    const spirit = check(box, "My build is missing a Spirit reward", s.settings.missing_spirit)
    const stage = select([["","Automatic"], ...["early","mid","transition","maps","endgame","pinnacle"].map(k => [k,label(k)])], s.override, () => {})
    box.append(node("h3","Progress for this session"), stage, node("h3","Track level and area"))
    if (s.unavailable) box.append(node("p","Log unavailable. Choose Client.txt again.","error"))
    if (s.tracking) box.append(node("p","Level " + (s.level || "?") + " · " + (s.area || "No combat area")),
        button("Switch character", () => send("reset")))
    const log = check(box, "Use Client.txt", !!s.settings.path)
    log.id = "useLog"
    const path = node("p", s.settings.path, "note")
    path.id = "logPath"
    const name = field(s.settings.character, "Exact character name")
    name.id = "character"
    function save(bind) {
        if (log.checked && !path.textContent) return send("log")
        send("settings", {wiki:wiki.checked, missing_spirit:spirit.checked, path:log.checked ? path.textContent : "",
            character:name.value, bind, override:stage.value || null})
    }
    box.append(node("small","Only local level and area events are read. Confirm again after switching characters."),
        path, name, node("p"))
    const row = node("div",null,"row")
    row.append(button("Choose Client.txt", () => send("log")), button("Use this character", () => save(true)))
    box.append(row, node("h3","Build profile"), button("Import JSON", () => send("import")))
    if (s.skill) box.append(" ", button("Export JSON", () => send("export")),
        button("Start over from current gear", () => send("fresh")))
    view("options", button("Back", () => view("home")), button("Save settings", () => save(false),"primary"))
}

function swapCard(item, swap) {
    const section = node("div", null, "swap")
    const judgement = swap.judgement
    const grade = swap.active ? "active" : judgement?.grade || swap.verdict
    const grades = {upgrade:"BETTER", downgrade:"WORSE", review:"REVIEW", unusable:"UNUSABLE", unchanged:"UNCHANGED", active:"ACTIVE"}
    const hero = node("div", null, "hero")
    const art = node("div", null, "art")
    if (!item.icons.item) art.classList.add(swap.slot === "Belt" ? "belt" : "crest")
    for (const [key, icon] of Object.entries(item.icons)) {
        const img = node("img", null, key)
        img.src = icon.image
        img.alt = icon.title
        art.append(img)
    }
    const title = node("div",null,"grow")
    const [name, base] = item.item.split(", ")
    title.append(node("div", swap.slot, "kicker"), node("h2", name), node("small", base || item.skill))
    hero.append(art, title, node("span",grades[grade],"badge " + grade))
    let reason = judgement?.reason || swap.reason
    if (judgement?.reason_id === "gap") {
        const gap = judgement.facts.find(f => f.id === "gap")
        reason = gap.direction === "gain" ? "Your resistances get closer to your targets." :
            "Your resistances fall further below your targets."
        const life = swap.rows.find(row => row[0] === "Life")
        if (life && !life[4]) reason += " You lose " + life[3].slice(1) + " life."
    }
    section.append(hero, node("div", "Replaces " + (swap.replaced || "an empty slot"),"muted"),
        node("p", reason, "reason"))
    if (swap.rows.length) {
        const table = node("table")
        const head = table.createTHead().insertRow()
        for (const title of ["Stat","Now","New","Change"]) head.append(node("th",title))
        const body = table.createTBody()
        for (const [stat, now, after, delta, gain] of swap.rows) {
            const row = body.insertRow()
            for (const value of [stat,now,after]) row.append(node("td",value))
            row.append(node("td", delta, gain ? "gain" : "loss"))
        }
        section.append(table)
    }
    if (Object.keys(item.icons).length) {
        const credits = node("div","poe2wiki · Art © GGG","note")
        for (const icon of Object.values(item.icons)) {
            const link = node("a",icon.title)
            link.href = icon.url
            link.target = "_blank"
            link.rel = "noopener noreferrer"
            credits.append("  ·  ",link)
        }
        section.append(credits)
    }
    if (judgement) {
        section.append(node("p", item.skill + " · " + label(judgement.stage) + " · " +
            judgement.stage_source.replaceAll("_"," ") + " · " + judgement.confidence + " confidence","note"))
        if (judgement.grade !== swap.verdict) section.append(node("p","Basic comparison · " + grades[swap.verdict] + " · " + swap.reason))
        if (judgement.craft) section.append(node("p",judgement.craft.text))
        if (swap.advice && swap.advice !== "confirm") section.append(node("p",swap.advice))
        else {
            if (swap.advice) section.append(node("p","Codex receives this slot, grade, progress, build tags, limits, numeric facts, uncertainties and crafting status.","note"))
            section.append(button(swap.advice ? "Send to Codex" : "Explain tradeoff", () => send("explain", judgement.id)))
        }
    }
    const facts = judgement ? judgement.facts.map(f => f.text) : swap.factors
    const warnings = [...new Set([...(judgement?.warnings || []), ...item.warnings])]
    const details = node("details")
    details.append(node("summary",warnings.length ? "Details and warnings (" + warnings.length + ")" : "Comparison details"))
    for (const line of warnings) details.append(node("p",line))
    for (const line of facts) if (line !== reason) details.append(node("p",line,"note"))
    section.append(details)
    return section
}
function results(data) {
    const history = $("#history")
    const scroll = $("main").scrollTop
    chatReady = data.ready
    $("#welcome").hidden = true
    history.replaceChildren()
    for (const card of data.cards.toReversed()) {
        const article = node("article")
        if (card.question) article.append(node("h3",card.question))
        if (card.error) article.append(node("p",card.error,"error"))
        else if (card.waiting) article.append(node("h2",card.question ? "Asking Codex…" : "Comparing gear…"))
        else if (card.answer) article.append(node("p",card.answer))
        else for (const swap of card.swaps) article.append(swapCard(card,swap))
        history.append(article)
    }
    if (page === "home") $("main").scrollTop = data.preserve ? scroll : 0
    if (statusData) updateStatus()
}
function receive(event, data) {
    if (event === "status") {
        statusData = data
        updateStatus()
    } else if (event === "setup") setup(data)
    else if (event === "fields") fields(data)
    else if (event === "home") view("home")
    else if (event === "results") results(data)
    else if (event === "review") {
        const box = $("#advanced>div")
        box.querySelector("section")?.remove()
        const review = node("section")
        for (const [key, text] of data) review.append(node("h3",key),node("p",text))
        box.append(review)
        review.scrollIntoView()
    } else if (event === "log") {
        $("#logPath").textContent = data
        $("#useLog").checked = true
    }
}
$("#hide").onclick = () => send("hide")
$("#edit").onclick = () => send("edit")
$("#settings").onclick = settings
$("#refresh").onclick = () => send("refresh")
$("#notice").onclick = () => send("dismiss")
$("form").onsubmit = event => {
    event.preventDefault()
    const question = $("#question")
    if (!question.value.trim()) return
    send("ask",question.value)
    question.value = ""
}
document.addEventListener("click", event => {
    if (event.target.matches("input[type=text],input:not([type])")) send("focus")
})
document.addEventListener("paste", event => event.preventDefault())
const grip = $("#grip")
function drag(phase, event) {
    send("drag",[phase,Math.round(event.screenX * devicePixelRatio),Math.round(event.screenY * devicePixelRatio)])
}
grip.onpointerdown = event => {
    if (event.button !== 0) return
    grip.setPointerCapture(event.pointerId)
    drag("start",event)
}
grip.onpointermove = event => {
    if (grip.hasPointerCapture(event.pointerId)) drag("move",event)
}
grip.onlostpointercapture = event => drag("end",event)
function fit() {
    $("#panel").style.zoom = Math.min(innerWidth / 536,innerHeight / 726)
}
window.onresize = fit
fit()
