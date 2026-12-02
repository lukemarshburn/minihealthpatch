-- Mini Health Panel  x  The Only Cure+ (Field Surgery)
-- Compatibility patch:
--   * amputated limbs are removed from the mini panel's body; the outline closes at the stump, which is
--     red while it heals, orange when dirty and blinks when dirty / septic
--   * a fitted prosthesis is drawn in place of the limb (peg, plated, hook, mechanical hand, blade, chainsaw...)
--   * a dirty / septic stump keeps the panel from auto-hiding
--   * the mini panel's right-click menu lists stumps and offers TOC+'s actions
--     (Amputate, Clean Stump, Examine Wound), the same ones the vanilla health panel gets

require "MiniHealth/ISMiniHealth"
require "MiniHealth/MiniHealthTreatments"

if not ISMiniHealth or not MiniHealthTreatment then
    print("[MHP x TOC+] Mini Health Panel not found, patch disabled")
    return
end

local okStatic, StaticData = pcall(require, "TOC/StaticData")
local okDC, DataController = pcall(require, "TOC/Controllers/DataController")
if not okStatic or not okDC or not StaticData or not DataController then
    print("[MHP x TOC+] The Only Cure+ not found, patch disabled")
    return
end

-- TOC+ thresholds (see TOC/Plus/PostOp.lua): above these the stump starts hurting the player
local DIRTY_ALERT = 0.45
local SEPSIS_ALERT = 10

-- limb chains, from the far end to the body: hand, forearm, upper arm / foot, calf, thigh.
-- Same order as tools/make_body_variants.py: chain k is digit k of the body_<abcd> texture names, and
-- cap_<k-1>_<n> is its stump with n parts gone.
local CHAINS = {
    { 1, 3, 5, arm = true }, { 0, 2, 4, arm = true },
    { 16, 14, 12 }, { 15, 13, 11 },
}

local IDX_LIMB = {}     -- BodyPartType index -> TOC+ limb name
for i = 0, 16 do
    IDX_LIMB[i] = StaticData.LIMBS_IND_STR[BodyPartType.ToString(BodyPartType.FromIndex(i))]
end

local MATERIAL = {
    steel   = { 0.70, 0.76, 0.83 },
    wood    = { 0.66, 0.47, 0.30 },
    scrap   = { 0.66, 0.52, 0.42 },
    medical = { 0.95, 0.96, 0.98 },
    cyber   = { 0.40, 0.44, 0.55 },
}
local WHITE = { 1, 1, 1 }
local COLOR_NONE = Color.new(0, 0, 0, 0)
local STUMP_DIRTY = { 1.00, 0.57, 0.11 }   -- same orange Mini Health Panel uses for dirty bandages

local texCache = {}
local function tex(isFemale, name)
    local path = "media/ui/MHPTOC/" .. (isFemale and "female" or "male") .. "/" .. name .. ".png"
    local t = texCache[path]
    if t == nil then
        t = getTexture(path) or false
        texCache[path] = t
    end
    return t or nil
end

local function getDC(player)
    if not player then return nil end
    local ok, dc = pcall(DataController.GetReady, player:getUsername())
    if ok then return dc end
    return nil
end

local function limbNameOf(bodyPart)
    return StaticData.LIMBS_IND_STR[BodyPartType.ToString(bodyPart:getType())]
end

---@return boolean needsAttention
local function stumpNeedsAttention(dc, limbName)
    if dc:getIsCicatrized(limbName) then return dc:getSepsis(limbName) > SEPSIS_ALERT end
    return dc:getWoundDirtyness(limbName) > DIRTY_ALERT or dc:getSepsis(limbName) > SEPSIS_ALERT
end

--* Prosthesis look, from TOC+'s item types (TOC_prosthesis_items.txt) *--

local function has(s, word) return string.find(s, word, 1, true) ~= nil end

local function prosthesisLook(dc, limbName)
    local group = StaticData.LIMBS_TO_AMP_GROUPS_MATCH_IND_STR[limbName]
    local ptype = string.lower(group and dc:getProstType(group) or "")
    local head = string.lower(group and dc:getProstHead(group) or "")
    local all = ptype .. "|" .. head

    local material = "steel"
    if has(all, "wood") or has(ptype, "peg") then material = "wood"
    elseif has(all, "scrap") then material = "scrap"
    elseif has(all, "cyber") then material = "cyber"
    elseif has(all, "medical") or has(all, "basemed") or has(all, "medhand") then material = "medical" end

    local rod = has(ptype, "peg") or has(ptype, "basewood")

    local handEnd
    if head ~= "" then
        if has(head, "hook") then handEnd = "hook"
        elseif has(head, "chainsaw") then handEnd = "saw"
        elseif has(head, "bayonet") or has(head, "knife") then handEnd = "blade"
        elseif has(head, "knob") then handEnd = "knob"
        else handEnd = "hand" end
    elseif has(ptype, "hook") then handEnd = "hook"
    elseif has(ptype, "chainsaw") then handEnd = "saw"
    elseif has(ptype, "knife") then handEnd = "blade"
    elseif has(ptype, "peg") or has(ptype, "base") then handEnd = "knob"
    else handEnd = "hand" end

    return MATERIAL[material], rod, handEnd
end

--* State, rebuilt in update() *--

local function newState() return { any = false, cut = {}, stumps = {}, prost = {} } end

local function buildState(self, dc)
    local st = self.mhptoc
    if not st then st = newState(); self.mhptoc = st end
    st.any = false
    table.wipe(st.cut); table.wipe(st.stumps); table.wipe(st.prost)
    if not dc or self.player_isDead or not dc:getIsAnyLimbCut() then return st end

    local fem = self.isFemale
    for _, chain in ipairs(CHAINS) do
        local visible = nil
        for _, i in ipairs(chain) do
            local limbName = IDX_LIMB[i]
            if limbName and dc:getIsCut(limbName) then
                st.cut[i] = true
                st.any = true
                if dc:getIsVisible(limbName) then visible = i end
            end
        end
        if visible then
            local limbName = IDX_LIMB[visible]
            if dc:getIsProstEquipped(limbName) then
                local color, rod, handEnd = prosthesisLook(dc, limbName)
                -- far end first so the joints of the upper pieces sit on top
                for k, i in ipairs(chain) do
                    if st.cut[i] then
                        local name, c = nil, color
                        if k == 1 and chain.arm then
                            name = "end_" .. handEnd .. "_" .. i
                            if handEnd == "hook" or handEnd == "blade" or handEnd == "saw" then c = WHITE end
                        elseif k == 1 then
                            name = (rod and "foot_peg_" or "foot_mech_") .. i
                        else
                            name = (rod and "seg_rod_" or "seg_plated_") .. i
                        end
                        table.insert(st.prost, { tex(fem, name), c })
                    end
                end
                table.insert(st.prost, { tex(fem, "socket_" .. visible), WHITE })
                st.stumps[visible] = { color = nil, alert = stumpNeedsAttention(dc, limbName) }
            else
                local color = nil   -- nil = closed like a normal outline (healed)
                if not dc:getIsCicatrized(limbName) then
                    local cic = math.max(0, dc:getCicatrizationTime(limbName))
                    local max = math.max(1, dc:getCicatrizationMax(limbName))
                    local t = math.max(0, math.min(1, cic / max))    -- 1 = fresh, 0 = closed
                    color = { 0.45 + 0.50 * t, 0.06, 0.06 }
                    if dc:getWoundDirtyness(limbName) > DIRTY_ALERT then color = STUMP_DIRTY end
                end
                st.stumps[visible] = { color = color, alert = stumpNeedsAttention(dc, limbName) }
            end
        end
    end
    return st
end

--* Hooks *--

local og_update = ISMiniHealth.update
function ISMiniHealth:update()
    og_update(self)

    local st = buildState(self, getDC(self.player))
    if not st.any then return end

    local alert = false
    for i in pairs(st.cut) do
        local limb = self.mhpBodyParts[i + 1]
        limb.alpha = 0
        limb.doBlink = false
        limb.color = COLOR_NONE
        local strain = self.mhpBodyStrains[i + 1]
        if strain then strain.strainAlpha = 0 end
    end
    for _, s in pairs(st.stumps) do
        if s.alert then alert = true end
    end
    if alert then
        self.canHide = false
        self.hideTimer = 30
    end
end

-- count of parts gone in each chain -> "abcd"; cuts always start at the far end of a chain
local function bodyKey(st)
    local key = ""
    for _, chain in ipairs(CHAINS) do
        local n = 0
        for _, i in ipairs(chain) do if st.cut[i] then n = n + 1 end end
        key = key .. n
    end
    return key
end

local og_prerender = ISMiniHealth.prerender
function ISMiniHealth:prerender()
    local st = self.mhptoc
    if not self.mhptocOrigBg then
        self.mhptocOrigBg, self.mhptocOrigOutline = self.backgroundTex, self.outlineTex
    end
    local bg, ol
    if st and st.any then
        -- a pre-rendered body for this exact set of amputations (tools/make_body_variants.py)
        local key = bodyKey(st)
        bg = tex(self.isFemale, "body_" .. key .. "_bg")
        ol = tex(self.isFemale, "body_" .. key .. "_ol")
    end
    if bg and ol then
        -- Mini Health Panel draws these with its own alpha and health tint
        self.mhptocBg = self.mhptocBg or {}
        self.mhptocOl = self.mhptocOl or {}
        self.mhptocBg[self.isFemale], self.mhptocOl[self.isFemale] = bg, ol
        self.backgroundTex, self.outlineTex = self.mhptocBg, self.mhptocOl
    else
        self.backgroundTex, self.outlineTex = self.mhptocOrigBg, self.mhptocOrigOutline
    end
    return og_prerender(self)
end

local og_render = ISMiniHealth.render
function ISMiniHealth:render()
    og_render(self)
    local st = self.mhptoc
    if not st or not st.any or self.alpha <= 0 then return end

    self.mhptocBlink = (self.mhptocBlink or 0) + 1
    local blink = 0.3 + 0.7 * math.abs(math.sin(self.mhptocBlink / 10))
    local oc = (self.health / 80) - 0.2       -- same outline tint as ISMiniHealth:prerender

    -- stump ends: red while healing, orange when dirty, blinking when dirty / septic
    for k, chain in ipairs(CHAINS) do
        local n = 0
        for _, i in ipairs(chain) do if st.cut[i] then n = n + 1 end end
        local s = n > 0 and st.stumps[chain[n]]
        if s and (s.color or s.alert) then
            local t = tex(self.isFemale, "cap_" .. (k - 1) .. "_" .. n)
            if t then
                local c = s.color or { 1, oc, oc }
                self:drawTexture(t, 0, 0, (s.alert and blink or 1) * self.alpha, c[1], c[2], c[3])
            end
        end
    end

    for _, p in ipairs(st.prost) do
        if p[1] then self:drawTexture(p[1], 0, 0, self.alpha, p[2][1], p[2][2], p[2][3]) end
    end
end


--* Right-click list *--

local og_haveDamagePart = ISMiniHealth.haveDamagePart
ISMiniHealth.haveDamagePart = function(playerIndex)
    local result = og_haveDamagePart(playerIndex)
    local player = getSpecificPlayer(playerIndex)
    local dc = getDC(player)
    if not dc or not dc:getIsAnyLimbCut() then return result end

    local listed = {}
    for _, bp in ipairs(result) do listed[bp] = true end

    local bodyParts = player:getBodyDamage():getBodyParts()
    for i = 0, bodyParts:size() - 1 do
        local bp = bodyParts:get(i)
        local limbName = limbNameOf(bp)
        if limbName and not listed[bp] and dc:getIsCut(limbName) and dc:getIsVisible(limbName) then
            table.insert(result, bp)
        end
    end
    return result
end

local og_getInjuryType = ISMiniHealth.getInjuryType
ISMiniHealth.getInjuryType = function(bodyPart)
    local text, redText = og_getInjuryType(bodyPart)
    local player = mhpHandle and mhpHandle.player
    local dc = getDC(player)
    local limbName = limbNameOf(bodyPart)
    if not dc or not limbName or not dc:getIsCut(limbName) then return text, redText end

    local parts = { getText("IGUI_MHPTOC_Amputated") }
    if dc:getIsProstEquipped(limbName) then
        table.insert(parts, getText("IGUI_HealthPanel_ProstEquipped"))
    elseif dc:getIsCicatrized(limbName) then
        table.insert(parts, getText(dc:getIsCauterized(limbName) and "IGUI_HealthPanel_Cauterized" or "IGUI_HealthPanel_Cicatrized"))
    else
        local cic = math.max(0, dc:getCicatrizationTime(limbName))
        local max = math.max(1, dc:getCicatrizationMax(limbName))
        table.insert(parts, getText("IGUI_HealthPanel_Cicatrization") .. string.format(" %.0f", (1 - cic / max) * 100) .. "%")
        local dirt = dc:getWoundDirtyness(limbName)
        if dirt > 0 then
            table.insert(parts, getText("IGUI_HealthPanel_WoundDirtyness") .. string.format(" %d", math.floor(dirt * 100)) .. "%")
        end
    end
    local sepsis = dc:getSepsis(limbName)
    if sepsis > 0 then
        table.insert(parts, getText("IGUI_TOC_HP_Sepsis") .. string.format(" %d", math.floor(sepsis)) .. "%")
    end

    local stumpText = table.concat(parts, " - ")
    if text ~= nil and text ~= "" then stumpText = text .. " - " .. stumpText end
    return stumpText, stumpNeedsAttention(dc, limbName) or (redText and text ~= "")
end

--* TOC+ actions in the per-part submenu *--

local NO_ACTION = "No action available"   -- hard-coded in MiniHealthTreatments.lua

local og_doBodyPartContextMenu = MiniHealthTreatment.doBodyPartContextMenu
function MiniHealthTreatment:doBodyPartContextMenu(bodyPart, context)
    og_doBodyPartContextMenu(self, bodyPart, context)

    local player = mhpHandle and mhpHandle.player
    if not player or not getDC(player) then return end

    local before = context.numOptions
    local ok, err = pcall(function()
        -- TOC+'s handlers only need a panel-like object with the patient as .character
        local fakePanel = { character = player }
        local CutLimb = require("TOC/UI/Interactions/CutLimbInteractionHandler")
        local CleanStump = require("TOC/UI/Interactions/WoundCleaningInteractionHandler")
        local Examine = require("TOC/UI/Interactions/ExamineWoundInteractionHandler")

        local cut = CutLimb:new(fakePanel, bodyPart)
        cut:checkItems()
        cut:addToMenu(context)

        local clean = CleanStump:new(fakePanel, bodyPart, player:getUsername())
        clean:checkItems()
        clean:addToMenu(context)

        Examine:new(fakePanel, bodyPart):addToMenu(context)
    end)
    if not ok then print("[MHP x TOC+] context menu error: " .. tostring(err)) end

    if context.numOptions > before and context.removeOptionByName then
        context:removeOptionByName(NO_ACTION)
    end
end

print("[MHP x TOC+] Mini Health Panel patched for The Only Cure+")
