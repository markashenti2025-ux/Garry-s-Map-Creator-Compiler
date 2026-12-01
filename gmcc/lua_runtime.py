"""The bit of Lua that goes inside a compiled map to bring back dupes and constraints.

A map can't run addons' Lua, but Garry's Mod maps can have a lua_run entity.
GMCC packs two files into the .bsp:
  gmcc/<map>_data.txt  - the dupe entities + constraints, in Garry's Mod's own JSON
  gmcc/<map>_run.txt   - the script below
and a lua_run (fired by a logic_auto when the map starts) runs the script.
It rebuilds everything the same way Map Creator does when it loads a save.
"""

RUNTIME = r'''-- GMCC: brings back dupes and constraints from Garry's Map Creator
if not SERVER then return end
local MAP = "%MAP%"
local function rd(p) return file.Read(p, "BSP") or file.Read(p, "GAME") end
local raw = rd("gmcc/" .. MAP .. "_data.txt")
local data = raw and util.JSONToTable(raw)
if not data then print("[GMCC] Couldn't read the extra data for " .. MAP) return end
GMCC_LastRun = CurTime()

local made = {}
local function find(id)
	id = tonumber(id) or 0
	if id == 0 then return game.GetWorld() end
	if IsValid(made[id]) then return made[id] end
	local t = ents.FindByName("mc_" .. id)
	return t[1]
end
local function nums3(v) if istable(v) then return tonumber(v[1] or v.x or v.p) or 0, tonumber(v[2] or v.y) or 0, tonumber(v[3] or v.z or v.r) or 0 end local t = {} for n in tostring(v or ""):gmatch("[-%d%.eE+]+") do t[#t + 1] = tonumber(n) or 0 end return t[1] or 0, t[2] or 0, t[3] or 0 end
local function vec(v) if isvector(v) then return v end if isangle(v) then return Vector(v.p, v.y, v.r) end return Vector(nums3(v)) end
local function ang(a) if isangle(a) then return a end if isvector(a) then return Angle(a.x, a.y, a.z) end return Angle(nums3(a)) end

-- dupe entities (thrusters, wheels, lamps, balloons, addon entities...)
local nd = 0
for _, t in ipairs(data.dupes or {}) do
	local ok, err = pcall(function()
		local d = table.Copy(t.dupe or {})
		local p, a = vec(t.p), ang(t.a)
		d.Pos, d.Angle = p, a
		if d.PhysicsObjects and d.PhysicsObjects[0] then d.PhysicsObjects[0].Pos = p d.PhysicsObjects[0].Angle = a end
		local e = duplicator.CreateEntityFromTable(NULL, d)
		if not IsValid(e) then return end
		e:SetPos(p)
		e:SetAngles(a)
		e:SetName("mc_" .. t.id)
		pcall(duplicator.ApplyEntityModifiers, NULL, e)
		pcall(duplicator.ApplyBoneModifiers, NULL, e)
		if t.col then e:SetColor(Color(t.col[1] or 255, t.col[2] or 255, t.col[3] or 255, t.col[4] or 255)) if (t.col[4] or 255) < 255 then e:SetRenderMode(RENDERMODE_TRANSCOLOR) end end
		if t.mat and t.mat ~= "" then e:SetMaterial(t.mat) end
		local ph = e:GetPhysicsObject()
		if IsValid(ph) then ph:EnableMotion(false) end -- held still until the constraints are on
		made[tonumber(t.id)] = e
		nd = nd + 1
	end)
	if not ok then print("[GMCC] A dupe entity (" .. tostring(t.dupe and t.dupe.Class) .. ") couldn't be made: " .. tostring(err)) end
end

-- constraints (same settings Map Creator uses)
local nc = 0
for _, c in ipairs(data.constraints or {}) do
	local a, b = find(c.id1), find(c.id2)
	if (IsValid(a) or a == game.GetWorld()) and (IsValid(b) or b == game.GetWorld()) and a ~= b then
		local lp1, lp2 = vec(c.lp1), vec(c.lp2)
		local ok = pcall(function()
			local len = (a:LocalToWorld(lp1) - b:LocalToWorld(lp2)):Length()
			if c.type == "weld" then constraint.Weld(a, b, 0, 0, 0, true, false)
			elseif c.type == "rope" then constraint.Rope(a, b, 0, 0, lp1, lp2, len, 0, 0, 1.5, "cable/rope", false)
			elseif c.type == "elastic" then constraint.Elastic(a, b, 0, 0, lp1, lp2, 200, 10, 0, "cable/cable2", 2, false)
			elseif c.type == "ballsocket" then constraint.Ballsocket(a, b, 0, 0, lp2, 0, 0, 0)
			elseif c.type == "slider" then constraint.Slider(a, b, 0, 0, lp1, lp2, 1.5, "cable/cable2")
			elseif c.type == "nocollide" then constraint.NoCollide(a, b, 0, 0)
			end
		end)
		if ok then nc = nc + 1 end
	end
end

-- now let unanchored things move (anchored ones stay frozen, like in Map Creator)
timer.Simple(0.2, function()
	for _, id in ipairs(data.unfreeze or {}) do
		local e = find(id)
		if IsValid(e) then local ph = e:GetPhysicsObject() if IsValid(ph) then ph:EnableMotion(true) ph:Wake() end end
	end
	for _, id in ipairs(data.freeze or {}) do
		local e = find(id)
		if IsValid(e) then local ph = e:GetPhysicsObject() if IsValid(ph) then ph:EnableMotion(false) end end
	end
end)
if nd > 0 or nc > 0 then print("[GMCC] Brought back " .. nd .. " dupe entities and " .. nc .. " constraints.") end

-- "Can be grabbed" off in Map Creator: no physics gun, gravity gun or E-pickup for these
local nograb = {}
for _, id in ipairs(data.nograb or {}) do nograb["mc_" .. id] = true end
if next(nograb) then
	local function blocked(ply, ent) if IsValid(ent) and nograb[ent:GetName()] then return false end end
	hook.Add("PhysgunPickup", "GMCC_NoGrab", blocked)
	hook.Add("GravGunPickupAllowed", "GMCC_NoGrab", blocked)
	hook.Add("GravGunPunt", "GMCC_NoGrab", blocked)
	hook.Add("AllowPlayerPickup", "GMCC_NoGrab", blocked)
	hook.Add("CanPlayerUnfreeze", "GMCC_NoGrab", blocked)
end

-- checkpoints: walk past one and you respawn there
local cps = data.checkpoints or {}
if #cps > 0 then
	timer.Create("GMCC_Checkpoints", 0.25, 0, function()
		for _, c in ipairs(cps) do
			local p, r = vec(c.p), tonumber(c.r) or 64
			for _, ply in ipairs(player.GetAll()) do
				if ply:Alive() and ply.GMCC_Checkpoint ~= c and ply:GetPos():DistToSqr(p) < r * r then
					ply.GMCC_Checkpoint = c
					ply:EmitSound("buttons/bell1.wav", 70, 110)
					ply:PrintMessage(HUD_PRINTCENTER, "Checkpoint!")
				end
			end
		end
	end)
	hook.Add("PlayerSpawn", "GMCC_Checkpoints", function(ply)
		local c = ply.GMCC_Checkpoint
		if not c then return end
		timer.Simple(0, function()
			if IsValid(ply) then ply:SetPos(vec(c.p) + Vector(0, 0, 4)) ply:SetEyeAngles(Angle(0, ang(c.a).y, 0)) end
		end)
	end)
end

-- item spawners: put the item down, and bring it back after it's taken
local items = data.items or {}
if #items > 0 then
	local function spawnItem(it)
		local e = ents.Create(it.item or "item_healthkit")
		if not IsValid(e) then return end
		e:SetPos(vec(it.p) + Vector(0, 0, 8))
		e:SetAngles(ang(it.a))
		e:Spawn()
		e:Activate()
		it.ent, it.gone = e, nil
	end
	for _, it in ipairs(items) do spawnItem(it) end
	timer.Create("GMCC_Items", 0.5, 0, function()
		for _, it in ipairs(items) do
			local taken = not IsValid(it.ent) or IsValid(it.ent:GetOwner())
			if taken then
				it.gone = it.gone or CurTime()
				local rs = tonumber(it.respawn) or 0
				if rs > 0 and CurTime() - it.gone >= rs then spawnItem(it) end
			end
		end
	end)
end

-- music players: looping music for everyone. Buttons / zones still control them (their inputs are caught here).
local music = data.music or {}
if #music > 0 then
	util.AddNetworkString("GMCC_Music")
	local byName = {}
	for _, m in ipairs(music) do m.on = m.auto == true byName["mc_" .. m.id] = m end
	local function send(m, to)
		net.Start("GMCC_Music") net.WriteUInt(tonumber(m.id) or 0, 16) net.WriteBool(m.on)
		if to then net.Send(to) else net.Broadcast() end
	end
	hook.Add("AcceptInput", "GMCC_Music", function(ent, input)
		local m = byName[ent:GetName()]
		if not m then return end
		input = string.lower(input)
		if input == "playsound" then m.on = true elseif input == "stopsound" then m.on = false elseif input == "togglesound" then m.on = not m.on else return end
		send(m)
		return true
	end)
	-- a player's game asks for the music once its script is running
	net.Receive("GMCC_Music", function(_, ply) for _, m in ipairs(music) do if m.on then send(m, ply) end end end)
end

-- a box check that counts if ANY part of you touches the zone (works for flat zones on the floor)
local function inBox(z, e)
	local p, a, s = vec(z.p), ang(z.a), vec(z.s) / 2
	local mn, mx = e:WorldSpaceAABB()
	local lmn, lmx = Vector(math.huge, math.huge, math.huge), Vector(-math.huge, -math.huge, -math.huge)
	for i = 0, 7 do
		local c = WorldToLocal(Vector(bit.band(i, 1) > 0 and mx.x or mn.x, bit.band(i, 2) > 0 and mx.y or mn.y, bit.band(i, 4) > 0 and mx.z or mn.z), angle_zero, p, a)
		lmn.x, lmn.y, lmn.z = math.min(lmn.x, c.x), math.min(lmn.y, c.y), math.min(lmn.z, c.z)
		lmx.x, lmx.y, lmx.z = math.max(lmx.x, c.x), math.max(lmx.y, c.y), math.max(lmx.z, c.z)
	end
	return lmx.x >= -s.x and lmn.x <= s.x and lmx.y >= -s.y and lmn.y <= s.y and lmx.z >= -s.z and lmn.z <= s.z
end

-- hint zones: a message on screen the whole time you stand inside (the last one you walked into wins)
local hints = data.hints or {}
if #hints > 0 then
	timer.Create("GMCC_Hints", 0.15, 0, function()
		for _, ply in ipairs(player.GetAll()) do
			local now, prev = {}, ply.GMCC_InHint or {}
			if ply:Alive() then for _, h in ipairs(hints) do if inBox(h, ply) then now[h] = true end end end
			for h in pairs(now) do if not prev[h] then ply.GMCC_HintZone = h end end
			if not now[ply.GMCC_HintZone or false] then ply.GMCC_HintZone = next(now) end
			ply.GMCC_InHint = now
			local want = ply.GMCC_HintZone and tostring(ply.GMCC_HintZone.msg or "") or ""
			if ply:GetNWString("GMCC_Hint", "") ~= want then ply:SetNWString("GMCC_Hint", want) end
		end
	end)
end

-- jump pads: Source can't push a player who's standing still on the ground, so launch them here
local pads = data.jumppads or {}
if #pads > 0 then
	timer.Create("GMCC_JumpPads", 0.05, 0, function()
		for _, ply in ipairs(player.GetAll()) do
			if ply:Alive() and ply:IsOnGround() and ply:GetMoveType() == MOVETYPE_WALK then
				for _, z in ipairs(pads) do
					if inBox(z, ply) then
						local sp = tonumber(z.speed) or 600
						ply:SetGroundEntity(NULL)
						ply:SetVelocity(Vector(0, 0, sp - ply:GetVelocity().z))
						break
					end
				end
			end
		end
	end)
end

-- playermodel ragdolls: stand where they were in Map Creator (frozen unless they were unanchored)
for _, r in ipairs(data.ragdolls or {}) do
	pcall(function()
		if not util.IsValidModel(r.mdl or "") then print("[GMCC] Missing model (is its addon installed?): " .. tostring(r.mdl)) return end
		local e = ents.Create("prop_ragdoll")
		if not IsValid(e) then return end
		e:SetModel(r.mdl)
		local p, a = vec(r.p), ang(r.a)
		e:SetPos(p) e:SetAngles(a)
		e:Spawn() e:Activate()
		if r.skin then e:SetSkin(tonumber(r.skin) or 0) end
		if r.mat and r.mat ~= "" then e:SetMaterial(r.mat) end
		for _, b in ipairs(r.bg or {}) do if istable(b) then e:SetBodygroup(tonumber(b[1]) or 0, tonumber(b[2]) or 0) end end
		if istable(r.col) then e:SetColor(Color(r.col[1] or 255, r.col[2] or 255, r.col[3] or 255, r.col[4] or 255)) end
		local root = e:GetPhysicsObjectNum(0)
		local op, oa = IsValid(root) and root:GetPos() or e:GetPos(), IsValid(root) and root:GetAngles() or e:GetAngles()
		for i = 0, e:GetPhysicsObjectCount() - 1 do
			local ph = e:GetPhysicsObjectNum(i)
			if IsValid(ph) then
				local lp, la = WorldToLocal(ph:GetPos(), ph:GetAngles(), op, oa)
				local wp, wa = LocalToWorld(lp, la, p, a)
				ph:SetPos(wp) ph:SetAngles(wa)
				ph:EnableMotion(not r.frozen)
				if not r.frozen then ph:Wake() end
			end
		end
		-- the pose from Map Creator's poser (every bone, relative to the root bone)
		for _, b in ipairs(r.pose or {}) do
			local ph = istable(b) and e:GetPhysicsObjectNum(tonumber(b[1]) or -1)
			if IsValid(ph) and b[2] and b[3] then
				local wp, wa = LocalToWorld(vec(b[2]), ang(b[3]), p, a)
				ph:EnableMotion(true) ph:SetPos(wp) ph:SetAngles(wa) ph:EnableMotion(not r.frozen)
				if not r.frozen then ph:Wake() end
			end
		end
	end)
end

-- playermodel NPCs: a citizen wearing the model (friendly with a pistol, or an enemy with an SMG)
for _, n in ipairs(data.npcs or {}) do
	pcall(function()
		if not util.IsValidModel(n.mdl or "") then print("[GMCC] Missing model (is its addon installed?): " .. tostring(n.mdl)) return end
		local e = ents.Create("npc_citizen")
		if not IsValid(e) then return end
		e:SetKeyValue("citizentype", "4")
		e:SetKeyValue("model", n.mdl)
		local w = (n.wep and n.wep ~= "") and n.wep or (n.enemy and "weapon_smg1" or "weapon_pistol")
		if w ~= "none" then e:SetKeyValue("additionalequipment", w) end
		e:SetKeyValue("spawnflags", "9216")
		e:SetPos(vec(n.p)) e:SetAngles(Angle(0, ang(n.a).y, 0))
		e:Spawn() e:Activate()
		e:SetModel(n.mdl)
		if n.enemy then e:AddRelationship("player D_HT 99") end
	end)
end

-- ================= 2.3 nodes (collectibles, keys, weapons, patrols, win screen, cutscenes, jumpscares...) =================
local function alive(p) return IsValid(p) and p:IsPlayer() and p:Alive() end
local function who(w, act)
	if w == "all" then
		local t = {}
		for _, p in ipairs(player.GetAll()) do if p:Alive() then t[#t + 1] = p end end
		return t
	end
	return alive(act) and { act } or {}
end
local function fireOut(name, act) local r = ents.FindByName(name .. "_out")[1] if IsValid(r) then r:Fire("Trigger", "", 0, act) end end
-- links into these nodes hit named logic_relays; the inputs are caught here
local relays = {}
local FIRE = { trigger = true, enable = true, toggle = true }
hook.Add("AcceptInput", "GMCC_Nodes", function(ent, input, activator)
	local f = relays[ent:GetName()]
	if not f then return end
	f(string.lower(input), activator)
	return true
end)

-- collectibles + the inventory
local function sendInv(p) p:SetNWString("GMCC_Inv", util.TableToJSON(p.GMCC_Inv or {})) end
for _, p in ipairs(player.GetAll()) do p.GMCC_Inv = {} sendInv(p) end
hook.Add("PlayerInitialSpawn", "GMCC_Inv", function(p) p.GMCC_Inv = {} end)
local cols = data.collects or {}
local function spawnCol(c)
	local mdl = util.IsValidModel(c.mdl or "") and c.mdl or "models/props_junk/PopCan01a.mdl"
	local e = ents.Create("prop_dynamic")
	if not IsValid(e) then return end
	e:SetModel(mdl)
	e:SetPos(vec(c.p) + Vector(0, 0, 16))
	e:SetAngles(ang(c.a))
	e:SetKeyValue("solid", "0")
	e:Spawn()
	e:SetNotSolid(true)
	e:SetNWBool("GMCC_Spin", c.spin == true)
	local g = c.color or { 255, 220, 60 }
	e:SetNWVector("GMCC_Glow", Vector(g[1] or 255, g[2] or 220, g[3] or 60))
	c.ent, c.gone = e, nil
end
if #cols > 0 then
	for _, c in ipairs(cols) do spawnCol(c) end
	timer.Create("GMCC_Collect", 0.1, 0, function()
		for _, c in ipairs(cols) do
			if IsValid(c.ent) then
				local ip = c.ent:GetPos()
				for _, p in ipairs(player.GetAll()) do
					if p:Alive() and (p:GetPos() + Vector(0, 0, 36)):DistToSqr(ip) < 3600 then
						c.ent:Remove()
						c.gone = CurTime()
						p.GMCC_Inv = p.GMCC_Inv or {}
						local name = c.item or "Item"
						p.GMCC_Inv[name] = (p.GMCC_Inv[name] or 0) + 1
						sendInv(p)
						if c.sound and c.sound ~= "" then p:EmitSound(c.sound, 75, 100) end
						p:PrintMessage(HUD_PRINTCENTER, name .. "  x" .. p.GMCC_Inv[name])
						local goal = tonumber(c.goal) or 0
						if goal <= 0 or p.GMCC_Inv[name] == goal then fireOut(c.name, p) end
						break
					end
				end
			elseif c.gone and (tonumber(c.respawn) or 0) > 0 and CurTime() - c.gone >= tonumber(c.respawn) then
				spawnCol(c)
			end
		end
	end)
end

-- doors that open with an item (a key)
local keyd = {}
for _, d in ipairs(data.keydoors or {}) do keyd[d.name] = d end
if next(keyd) then
	hook.Add("PlayerUse", "GMCC_KeyDoors", function(p, e)
		local d = IsValid(e) and keyd[e:GetName()]
		if not d or e.GMCC_Opened then return end
		if (p.GMCC_UseCD or 0) > CurTime() then return false end
		p.GMCC_UseCD = CurTime() + 0.6
		local inv = p.GMCC_Inv or {}
		if (inv[d.needs] or 0) > 0 then
			if d.useup then inv[d.needs] = inv[d.needs] - 1 if inv[d.needs] <= 0 then inv[d.needs] = nil end sendInv(p) end
			e.GMCC_Opened = true
			e:Fire("Unlock", "", 0) e:Fire("Open", "", 0.05, p)
			p:PrintMessage(HUD_PRINTCENTER, "Used " .. d.needs)
		else
			e:EmitSound("doors/default_locked.wav", 70, 100)
			p:PrintMessage(HUD_PRINTCENTER, "You need: " .. d.needs)
		end
		return false
	end)
end

-- give / take weapons
for _, w in ipairs(data.weapons or {}) do
	local function apply(p)
		local list = w.list or {}
		if w.mode == "take" then
			if #list == 0 then p:StripWeapons() else for _, x in ipairs(list) do p:StripWeapon(x) end end
		else
			for _, x in ipairs(list) do p:Give(x) end
			if list[1] then p:SelectWeapon(list[1]) end
		end
	end
	relays[w.name] = function(i, act) if FIRE[i] then for _, p in ipairs(who(w.who, act)) do apply(p) end end end
	if w.auto then
		hook.Add("PlayerSpawn", "GMCC_Weapons" .. w.id, function(p) timer.Simple(0.3, function() if alive(p) then apply(p) end end) end)
		for _, p in ipairs(player.GetAll()) do if p:Alive() then apply(p) end end
	end
end

-- patrol points: NPCs near one walk the route
local pts = data.patrols or {}
if #pts > 0 then
	local byN = {}
	for _, p in ipairs(pts) do p.pos = vec(p.p) if (p.pname or "") ~= "" then byN[p.pname] = p end end
	timer.Create("GMCC_Patrol", 0.5, 0, function()
		for _, p in ipairs(pts) do
			local r = tonumber(p.grab) or 0
			if r > 0 then for _, n in ipairs(ents.FindInSphere(p.pos, r)) do if n:IsNPC() and not n.GMCC_Patrol then n.GMCC_Patrol = { pt = p } end end end
		end
		for _, n in ipairs(ents.GetAll()) do
			local pr = n.GMCC_Patrol
			if pr and n:IsNPC() and not IsValid(n:GetEnemy()) then
				local pt = pr.pt
				if n:GetPos():DistToSqr(pt.pos) < 72 * 72 then
					if not pr.arrived then pr.arrived = true pr.leave = CurTime() + (tonumber(pt.wait) or 0) end
					if CurTime() >= pr.leave then
						local nx = byN[pt.next or ""]
						if nx and nx ~= pt then pr.pt = nx pr.arrived = false end
					end
				elseif not n:IsCurrentSchedule(SCHED_FORCED_GO) and not n:IsCurrentSchedule(SCHED_FORCED_GO_RUN) then
					n:SetLastPosition(pt.pos)
					n:SetSchedule(pt.run and SCHED_FORCED_GO_RUN or SCHED_FORCED_GO)
				end
			end
		end
	end)
end

-- win / end screen: everyone sees it, then the map starts over
if #(data.wins or {}) > 0 then
	util.AddNetworkString("GMCC_Win")
	for _, w in ipairs(data.wins) do
		relays[w.name] = function(i)
			if not FIRE[i] or GMCC_Won then return end
			GMCC_Won = true
			local c = w.color or { 255, 210, 60 }
			net.Start("GMCC_Win") net.WriteString(w.msg or "") net.WriteString(w.sub or "") net.WriteColor(Color(c[1], c[2], c[3])) net.WriteFloat(tonumber(w.after) or 6) net.Broadcast()
			timer.Simple(tonumber(w.after) or 6, function()
				GMCC_Won = nil
				local at = CurTime()
				game.CleanUpMap()
				for _, p in ipairs(player.GetAll()) do p.GMCC_Inv = {} sendInv(p) p:SetViewEntity(p) p:Freeze(false) p:Spawn() end
				-- the map's logic_auto runs this script again after a clean-up; if it didn't, run it here
				timer.Simple(2, function()
					if (GMCC_LastRun or 0) < at then
						local s = rd("gmcc/" .. MAP .. "_run.txt")
						if s then RunString(s, "GMCC") end
					end
				end)
			end)
		end
	end
end

-- cutscene cameras
for _, c in ipairs(data.cuts or {}) do
	relays[c.name] = function(i, act)
		if not FIRE[i] then return end
		local cam = ents.Create("prop_dynamic")
		if not IsValid(cam) then return end
		cam:SetModel("models/editor/camera.mdl")
		cam:SetPos(vec(c.p))
		cam:SetAngles(c.look and (vec(c.look) - vec(c.p)):Angle() or ang(c.a))
		cam:Spawn()
		-- invisible but still sent to players (SetNoDraw would stop it being sent, and the view never moved)
		cam:SetRenderMode(RENDERMODE_TRANSCOLOR)
		cam:SetColor(Color(255, 255, 255, 0))
		cam:DrawShadow(false)
		cam:SetNotSolid(true)
		cam:SetMoveType(MOVETYPE_NONE)
		GMCC_Cams = GMCC_Cams or {}
		GMCC_Cams[cam] = true
		local ps = who(c.who, act)
		for _, p in ipairs(ps) do p:SetViewEntity(cam) if c.freeze then p:Freeze(true) end end
		timer.Simple(tonumber(c.hold) or 4, function()
			for _, p in ipairs(ps) do if IsValid(p) then p:SetViewEntity(p) if c.freeze then p:Freeze(false) end end end
			if IsValid(cam) then GMCC_Cams[cam] = nil cam:Remove() end
			fireOut(c.name, act)
		end)
	end
end

-- what a cutscene camera sees has to be loaded for the players watching
hook.Add("SetupPlayerVisibility", "GMCC_CutscenePVS", function()
	for cam in pairs(GMCC_Cams or {}) do if IsValid(cam) then AddOriginToPVS(cam:GetPos()) end end
end)

-- jumpscares / overlays
if #(data.overlays or {}) > 0 then
	util.AddNetworkString("GMCC_Overlay")
	for _, o in ipairs(data.overlays) do
		relays[o.name] = function(i, act)
			if not FIRE[i] then return end
			local ps = who(o.who, act)
			if #ps == 0 then return end
			net.Start("GMCC_Overlay") net.WriteUInt(tonumber(o.id) or 0, 16) net.Send(ps)
			if o.shake then for _, p in ipairs(ps) do util.ScreenShake(p:GetPos(), 12, 30, math.min(1.5, tonumber(o.secs) or 1), 64) end end
		end
	end
end

-- colour correction (switched with links; the player's game draws it)
for _, c in ipairs(data.colorfx or {}) do
	SetGlobalBool("GMCC_CFX" .. c.id, c.on == true)
	relays[c.name] = function(i)
		local on = GetGlobalBool("GMCC_CFX" .. c.id, false)
		if i == "enable" then on = true elseif i == "disable" then on = false elseif i == "toggle" or i == "trigger" then on = not on else return end
		SetGlobalBool("GMCC_CFX" .. c.id, on)
	end
end

-- day / night: the sky goes round, and it gets darker at night
local dnd = (data.daynight or {})[1]
if dnd then
	local P = {
		day = { top = Vector(0.2, 0.5, 1), bottom = Vector(0.8, 0.9, 1), sun = Vector(1, 0.95, 0.8), dusk = Vector(1, 0.6, 0.3), duskI = 0.3 },
		sunset = { top = Vector(0.15, 0.2, 0.45), bottom = Vector(1, 0.5, 0.25), sun = Vector(1, 0.6, 0.2), dusk = Vector(1, 0.3, 0.1), duskI = 1.5 },
		night = { top = Vector(0, 0, 0.03), bottom = Vector(0.02, 0.03, 0.08), sun = Vector(0, 0, 0), dusk = Vector(0, 0, 0), duskI = 0, stars = true } }
	local function lerp(a, b, k)
		local o = {}
		for _, f in ipairs({ "top", "bottom", "sun", "dusk" }) do o[f] = LerpVector(k, a[f], b[f]) end
		o.duskI = Lerp(k, a.duskI, b.duskI)
		o.stars = (k < 0.5 and a or b).stars
		return o
	end
	local function at(h)
		if h < 5 then return P.night, 0.85 end
		if h < 6 then return lerp(P.night, P.sunset, h - 5), Lerp(h - 5, 0.85, 0.35) end
		if h < 7 then return lerp(P.sunset, P.day, h - 6), Lerp(h - 6, 0.35, 0) end
		if h < 17 then return P.day, 0 end
		if h < 19 then return lerp(P.day, P.sunset, (h - 17) / 2), Lerp((h - 17) / 2, 0, 0.3) end
		if h < 21 then return lerp(P.sunset, P.night, (h - 19) / 2), Lerp((h - 19) / 2, 0.3, 0.85) end
		return P.night, 0.85
	end
	local dn = { h = (tonumber(dnd.start) or 10) % 24, mins = tonumber(dnd.minutes) or 6, on = dnd.on == true }
	relays[dnd.name] = function(i)
		if i == "enable" then dn.on = true elseif i == "disable" then dn.on = false elseif i == "toggle" or i == "trigger" then dn.on = not dn.on end
	end
	local function apply()
		local sky, dark = at(dn.h)
		local k = (dn.h - 6) / 12 * math.pi
		local s = ents.FindByClass("env_skypaint")[1]
		if IsValid(s) then
			pcall(function()
				s:SetTopColor(sky.top) s:SetBottomColor(sky.bottom) s:SetSunColor(sky.sun) s:SetDuskColor(sky.dusk)
				s:SetDuskIntensity(sky.duskI) s:SetDrawStars(sky.stars == true) s:SetSunNormal(Vector(math.cos(k), 0.25, math.sin(k)):GetNormalized())
			end)
		end
		SetGlobalFloat("GMCC_DayDark", dark)
		-- night: the map's real light dims (light style "m" = normal ... "b" = almost black)
		local st = string.char(109 - math.Round(math.Clamp(dark, 0, 1) * 11))
		if st ~= dn.style then dn.style = st engine.LightStyle(0, st) end
	end
	apply()
	timer.Create("GMCC_DayNight", 0.5, 0, function()
		if dn.on then dn.h = (dn.h + 0.5 * 24 / math.max(30, dn.mins * 60)) % 24 end
		apply()
	end)
end

-- the navmesh from Toolbox > Navmesh (nextbots + NPCs walk on it). A real .nav file next to the map wins.
local nav = (data.nav or {})[1]
if nav and navmesh and navmesh.CreateNavArea then
	timer.Simple(1, function()
		if navmesh.GetNavAreaCount and navmesh.GetNavAreaCount() > 0 then return end
		local cell = tonumber(nav.cell) or 64
		local columns, list = {}, {}
		for _, t in ipairs(nav.list or {}) do
			local c = { x = t[1], y = t[2], z = t[3] }
			local ok, a = pcall(navmesh.CreateNavArea, Vector(c.x * cell, c.y * cell, c.z), Vector((c.x + 1) * cell, (c.y + 1) * cell, c.z))
			if ok and a then
				c.area = a
				list[#list + 1] = c
				local k = c.x .. " " .. c.y
				columns[k] = columns[k] or {}
				table.insert(columns[k], c)
			end
		end
		for _, c in ipairs(list) do
			for _, d in ipairs({ { 1, 0 }, { -1, 0 }, { 0, 1 }, { 0, -1 } }) do
				for _, n in ipairs(columns[(c.x + d[1]) .. " " .. (c.y + d[2])] or {}) do
					local dz = n.z - c.z
					if math.abs(dz) <= 20 then pcall(c.area.ConnectTo, c.area, n.area)
					elseif dz < -20 and dz > -220 then pcall(c.area.ConnectTo, c.area, n.area) end
				end
			end
		end
		print("[GMCC] Navmesh rebuilt: " .. #list .. " areas")
	end)
end

-- ================= 2.4: change level (keeps weapons, health, armor, items) =================
local function pkey(p) return (game.SinglePlayer() and "sp") or p:SteamID64() or tostring(p:UserID()) end
local function carryOf(p)
	local t = { hp = p:Health(), ar = p:Armor(), inv = p.GMCC_Inv, w = {}, ammo = {} }
	local aw = p:GetActiveWeapon()
	if IsValid(aw) then t.act = aw:GetClass() end
	for _, w in ipairs(p:GetWeapons()) do t.w[#t.w + 1] = { c = w:GetClass(), c1 = w:Clip1(), c2 = w:Clip2() } end
	for id, n in pairs(p:GetAmmo()) do t.ammo[game.GetAmmoName(id) or tostring(id)] = n end
	return t
end
for _, lv in ipairs(data.levels or {}) do
	relays[lv.name] = function(i)
		if not FIRE[i] or GMCC_Changing or (lv.map or "") == "" then return end
		if not file.Exists("maps/" .. lv.map .. ".bsp", "GAME") then
			for _, p in ipairs(player.GetAll()) do p:PrintMessage(HUD_PRINTCENTER, "Next level \"" .. lv.map .. "\" isn't installed") end
			return
		end
		GMCC_Changing = true
		local c = { t = os.time(), map = lv.map, arrive = lv.arrive or "", players = {} }
		if lv.keep then for _, p in ipairs(player.GetAll()) do if p:Alive() then c.players[pkey(p)] = carryOf(p) end end end
		file.Write("gmcc_carry.txt", util.TableToJSON(c))
		if lv.fade then for _, p in ipairs(player.GetAll()) do p:ScreenFade(SCREENFADE.OUT, color_black, 0.7, 3) end end
		timer.Simple(lv.fade and 0.9 or 0.1, function() RunConsoleCommand("changelevel", lv.map) end)
	end
end
-- arriving from the level before: hand everything back (once per player)
do
	local c = util.JSONToTable(file.Read("gmcc_carry.txt", "DATA") or "")
	if c and (c.map == MAP or c.map == game.GetMap()) and os.time() - (tonumber(c.t) or 0) < 300 then
		local given = {}
		local function give(p, idx)
			if not IsValid(p) or given[pkey(p)] then return end
			local t = c.players and (c.players[pkey(p)] or c.players["sp"])
			given[pkey(p)] = true
			if t then
				p:StripWeapons() p:StripAmmo()
				for _, w in ipairs(t.w or {}) do
					local x = p:Give(w.c, true)
					if IsValid(x) then
						if (w.c1 or -1) >= 0 then x:SetClip1(w.c1) end
						if (w.c2 or -1) >= 0 then x:SetClip2(w.c2) end
					end
				end
				for name, n in pairs(t.ammo or {}) do p:SetAmmo(n, name) end
				if t.act then p:SelectWeapon(t.act) end
				if (t.hp or 0) > 0 then p:SetHealth(t.hp) end
				if t.ar then p:SetArmor(t.ar) end
				if t.inv then p.GMCC_Inv = t.inv p:SetNWString("GMCC_Inv", util.TableToJSON(t.inv)) end
			end
			local a = (data.arrives or {})[c.arrive or ""]
			if a then
				p:SetPos(Vector(a[1], a[2], a[3] + 4) + Vector(((idx or 1) - 1) % 3 * 40, math.floor(((idx or 1) - 1) / 3) * 40, 0))
				p:SetEyeAngles(Angle(0, a[4] or 0, 0))
			end
			p:ScreenFade(SCREENFADE.IN, color_black, 0.8, 0)
		end
		hook.Add("PlayerSpawn", "GMCC_Carry", function(p) timer.Simple(0.5, function() give(p) end) end)
		for i, p in ipairs(player.GetAll()) do if p:Alive() then timer.Simple(0.3, function() give(p, i) end) end end
		timer.Simple(300, function() hook.Remove("PlayerSpawn", "GMCC_Carry") end)
	end
end

-- ================= 2.4: retextured props =================
for _, r in ipairs(data.retex or {}) do
	for _, e in ipairs(ents.FindByName(r.name)) do
		if (r.mat or "") ~= "" then e:SetMaterial(r.mat) end
		for _, s in ipairs(r.sub or {}) do e:SetSubMaterial(tonumber(s[1]) or 0, s[2] or "") end
		for _, b in ipairs(r.bg or {}) do if istable(b) then e:SetBodygroup(tonumber(b[1]) or 0, tonumber(b[2]) or 0) end end
	end
end

-- signs, mirrors, screens and music are handled by each player's game: tell it to run its script
if data.client then
	local code = "local s=file.Read('gmcc/" .. MAP .. "_cl.txt','BSP') or file.Read('gmcc/" .. MAP .. "_cl.txt','GAME') if s then RunString(s,'GMCC') end"
	local function send(ply) if IsValid(ply) and not ply.GMCC_Sent then ply.GMCC_Sent = true ply:SendLua(code) end end
	hook.Add("PlayerInitialSpawn", "GMCC_Client", function(ply) timer.Simple(3, function() send(ply) end) end)
	timer.Simple(1, function() for _, ply in ipairs(player.GetAll()) do send(ply) end end)
end
'''

CLIENT = r'''-- GMCC: signs, mirrors and security-camera screens from Garry's Map Creator
local MAP = "%MAP%"
local raw = file.Read("gmcc/" .. MAP .. "_data.txt", "BSP") or file.Read("gmcc/" .. MAP .. "_data.txt", "GAME")
local data = raw and util.JSONToTable(raw)
if not data then return end
local function nums3(v) if istable(v) then return tonumber(v[1] or v.x or v.p) or 0, tonumber(v[2] or v.y) or 0, tonumber(v[3] or v.z or v.r) or 0 end local t = {} for n in tostring(v or ""):gmatch("[-%d%.eE+]+") do t[#t + 1] = tonumber(n) or 0 end return t[1] or 0, t[2] or 0, t[3] or 0 end
local function vec(v) if isvector(v) then return v end if isangle(v) then return Vector(v.p, v.y, v.r) end return Vector(nums3(v)) end
local function ang(a) if isangle(a) then return a end if isvector(a) then return Angle(a.x, a.y, a.z) end return Angle(nums3(a)) end
local function col(c, d) c = c or d return Color(c[1] or 255, c[2] or 255, c[3] or 255, c[4] or 255) end
local function lw(o, v) return o.pos + o.ang:Forward() * v.x - o.ang:Right() * v.y + o.ang:Up() * v.z end

surface.CreateFont("GMCC_Sign", { font = "Tahoma", size = 64, weight = 800, antialias = true })

-- ---------- music players (looping) ----------
local music, playing = {}, {}
for _, m in ipairs(data.music or {}) do music[tonumber(m.id) or 0] = m end
if next(music) then
	net.Receive("GMCC_Music", function()
		local id, on = net.ReadUInt(16), net.ReadBool()
		local m = music[id]
		if not m then return end
		if IsValid(playing[id]) then playing[id]:Stop() end
		playing[id] = nil
		if not on then return end
		sound.PlayFile("sound/" .. m.track, "noblock", function(ch)
			if not IsValid(ch) then return end
			if IsValid(playing[id]) then playing[id]:Stop() end
			ch:SetVolume(tonumber(m.volume) or 0.6)
			ch:EnableLooping(m.loop == true)
			ch:Play()
			playing[id] = ch
		end)
	end)
	net.Start("GMCC_Music") net.SendToServer()
end

local signs, mirrors, screens, cams = {}, {}, {}, {}
for _, s in ipairs(data.signs or {}) do signs[#signs + 1] = { pos = vec(s.p), ang = ang(s.a), text = s.text or "", color = col(s.color, { 255, 255, 255 }), size = tonumber(s.size) or 0.5, bg = s.bg } end
for _, m in ipairs(data.mirrors or {}) do mirrors[#mirrors + 1] = { pos = vec(m.p), ang = ang(m.a), h = vec(m.s) / 2, tint = col(m.tint, { 255, 255, 255 }) } end
for _, m in ipairs(data.screens or {}) do screens[#screens + 1] = { pos = vec(m.p), ang = ang(m.a), h = vec(m.s) / 2, camera = m.camera or "" } end
for _, c in ipairs(data.cameras or {}) do cams[#cams + 1] = { pos = vec(c.p), ang = ang(c.a), fov = tonumber(c.fov) or 75, name = c.name or "" } end

-- ---------- signs (floating text) ----------
local function drawSigns()
	for _, s in ipairs(signs) do
		local a = Angle(s.ang.p, s.ang.y, s.ang.r)
		a:RotateAroundAxis(a:Up(), 90)
		a:RotateAroundAxis(a:Forward(), 90)
		cam.Start3D2D(s.pos + s.ang:Up() * 2, a, s.size * 0.25)
			surface.SetFont("GMCC_Sign")
			local tw, th = surface.GetTextSize(s.text)
			if s.bg then draw.RoundedBox(8, -tw / 2 - 16, -th - 8, tw + 32, th + 16, Color(0, 0, 0, 180)) end
			draw.SimpleText(s.text, "GMCC_Sign", 0, -th / 2, s.color, TEXT_ALIGN_CENTER, TEXT_ALIGN_CENTER)
		cam.End3D2D()
	end
end

-- ---------- mirrors + screens: the scene drawn a second time into a texture ----------
local rts, inRender = {}, false
local SIZE = 512
local function getRT(i)
	if not rts[i] then
		local tex = GetRenderTargetEx("gmcc_rt_" .. i, SIZE, SIZE, RT_SIZE_NO_CHANGE, MATERIAL_RT_DEPTH_SEPARATE, 0, 0, IMAGE_FORMAT_RGB888)
		local mat = CreateMaterial("gmcc_rtmat_" .. i, "UnlitGeneric", { ["$basetexture"] = tex:GetName(), ["$vertexcolor"] = 1 })
		rts[i] = { tex = tex, mat = mat }
	end
	return rts[i]
end
local function face(o) return lw(o, Vector(o.h.x, 0, 0)), o.ang:Forward() end
local function visible(o, eye)
	local d = o.pos - eye
	if d:Length() > 3000 then return false end
	if d:Length() < o.h:Length() + 32 then return true end
	return d:GetNormalized():Dot(EyeAngles():Forward()) > 0.2
end
local function renderInto(rt, origin, a, fov, clipN, clipD)
	render.PushRenderTarget(rt.tex)
	render.Clear(0, 0, 0, 255, true, true)
	local oldClip
	if clipN then oldClip = render.EnableClipping(true) render.PushCustomClipPlane(clipN, clipD) end
	inRender = true
	render.RenderView({ origin = origin, angles = a, fov = fov, aspect = 1, x = 0, y = 0, w = SIZE, h = SIZE,
		drawviewmodel = false, drawhud = false, dopostprocess = false, drawmonitors = false, znear = 2 })
	inRender = false
	if clipN then render.PopCustomClipPlane() render.EnableClipping(oldClip) end
	render.PopRenderTarget()
end
hook.Add("RenderScene", "GMCC_Surfaces", function(eye, eyeAng)
	if inRender then return end
	local frame, slot = FrameNumber(), 0
	local list = {}
	for _, m in ipairs(mirrors) do
		local p0, n = face(m)
		if (eye - p0):Dot(n) > 1 and visible(m, eye) then list[#list + 1] = m end
	end
	table.sort(list, function(a, b) return a.pos:DistToSqr(eye) < b.pos:DistToSqr(eye) end)
	for i = 1, math.min(#list, 2) do
		local m = list[i]
		local p0, n = face(m)
		local d = (eye - p0):Dot(n)
		local e2 = eye - n * (2 * d)
		local fwd = (p0 - e2):GetNormalized()
		local up = eyeAng:Up() - n * (2 * eyeAng:Up():Dot(n))
		local a = fwd:AngleEx(up)
		local maxA = 5
		for _, c in ipairs({ Vector(m.h.x, m.h.y, m.h.z), Vector(m.h.x, -m.h.y, m.h.z), Vector(m.h.x, m.h.y, -m.h.z), Vector(m.h.x, -m.h.y, -m.h.z) }) do
			local v = (lw(m, c) - e2):GetNormalized()
			maxA = math.max(maxA, math.deg(math.acos(math.Clamp(v:Dot(fwd), -1, 1))))
		end
		local fov = math.Clamp(maxA * 2 + 4, 10, 160)
		slot = slot + 1
		local rt = getRT(slot)
		renderInto(rt, e2, a, fov, n, n:Dot(p0))
		m.rt = { rt = rt, origin = e2, ang = a, fov = fov, frame = frame }
	end
	local sl, done = {}, 0
	for _, s in ipairs(screens) do
		local p0, n = face(s)
		if (eye - p0):Dot(n) > 1 and visible(s, eye) then sl[#sl + 1] = s end
	end
	table.sort(sl, function(a, b) return a.pos:DistToSqr(eye) < b.pos:DistToSqr(eye) end)
	for _, s in ipairs(sl) do
		if done >= 2 then break end
		local c
		for _, k in ipairs(cams) do if s.camera == "" or k.name == s.camera then c = k break end end
		if c then
			done = done + 1
			slot = slot + 1
			local rt = getRT(slot)
			renderInto(rt, c.pos + c.ang:Forward() * 8, c.ang, math.Clamp(c.fov, 20, 130))
			s.rt = { rt = rt, frame = frame }
		end
	end
end)

local GRID = 8
local function drawFace(o, uvFn, tint)
	local pts = {}
	for j = 0, GRID do
		pts[j] = {}
		for i = 0, GRID do
			local wp = lw(o, Vector(o.h.x + 0.15, -o.h.y + 2 * o.h.y * i / GRID, o.h.z - 2 * o.h.z * j / GRID))
			local u, v = uvFn(wp, i / GRID, j / GRID)
			pts[j][i] = { wp, u, v }
		end
	end
	mesh.Begin(MATERIAL_TRIANGLES, GRID * GRID * 2)
	local function vtx(p) mesh.Position(p[1]) mesh.TexCoord(0, p[2], p[3]) mesh.Color(tint.r, tint.g, tint.b, 255) mesh.AdvanceVertex() end
	for j = 0, GRID - 1 do
		for i = 0, GRID - 1 do
			local a, b, c, d = pts[j][i], pts[j][i + 1], pts[j + 1][i + 1], pts[j + 1][i]
			vtx(a) vtx(c) vtx(b)
			vtx(a) vtx(d) vtx(c)
		end
	end
	mesh.End()
end
local white, silver = Color(255, 255, 255), Color(185, 195, 205)
local function drawSurface(o, kind)
	render.SetColorMaterial()
	render.DrawBox(o.pos, o.ang, -o.h, o.h, kind == "mirror" and Color(70, 70, 75) or Color(25, 25, 28))
	local live = not inRender and o.rt and o.rt.frame == FrameNumber()
	if live then
		local r = o.rt
		render.SetMaterial(r.rt.mat)
		if kind == "mirror" then
			local F, R, U = r.ang:Forward(), r.ang:Right(), r.ang:Up()
			local t = math.tan(math.rad(r.fov / 2))
			drawFace(o, function(wp)
				local v = wp - r.origin
				local z = math.max(v:Dot(F), 0.01)
				return 0.5 + 0.5 * v:Dot(R) / (z * t), 0.5 - 0.5 * v:Dot(U) / (z * t)
			end, o.tint)
		else
			drawFace(o, function(wp, fu, fv) return fu, fv end, white)
		end
	else
		render.SetColorMaterial()
		render.DrawQuadEasy(lw(o, Vector(o.h.x + 0.2, 0, 0)), o.ang:Forward(), o.h.y * 2, o.h.z * 2, kind == "mirror" and silver or Color(20, 30, 40), o.ang.r)
	end
end

hook.Add("PostDrawOpaqueRenderables", "GMCC_Surfaces", function(depth, sky)
	if sky or inRender then return end
	for _, m in ipairs(mirrors) do drawSurface(m, "mirror") end
	for _, s in ipairs(screens) do drawSurface(s, "screen") end
end)
hook.Add("PostDrawTranslucentRenderables", "GMCC_Signs", function(depth, sky)
	if sky or inRender then return end
	drawSigns()
end)
-- ---------- hint zones (wrapped text, the whole time you're inside) ----------
if #(data.hints or {}) > 0 then
	local function wrapLines(text, font, maxW)
		surface.SetFont(font)
		local out = {}
		text = string.gsub(text, "|", "\n")
		for _, para in ipairs(string.Explode("\n", text)) do
			local line = ""
			for word in string.gmatch(para, "%S+") do
				local try = line == "" and word or (line .. " " .. word)
				if surface.GetTextSize(try) > maxW and line ~= "" then out[#out + 1] = line line = word else line = try end
			end
			out[#out + 1] = line
		end
		return out
	end
	local hintA, lastHint, lines, key = 0, "", {}, ""
	hook.Add("HUDPaint", "GMCC_Hint", function()
		local h = LocalPlayer():GetNWString("GMCC_Hint", "")
		if h ~= "" then lastHint = h end
		hintA = math.Approach(hintA, h ~= "" and 1 or 0, FrameTime() * 4)
		if hintA <= 0 then return end
		local font = "DermaLarge"
		if lastHint .. ScrW() ~= key then key = lastHint .. ScrW() lines = wrapLines(lastHint, font, math.floor(ScrW() * 0.6)) end
		surface.SetFont(font)
		local tw, lh = 0, select(2, surface.GetTextSize("Ag"))
		for _, l in ipairs(lines) do tw = math.max(tw, (surface.GetTextSize(l))) end
		local w, hh = tw + 40, lh * #lines + 20
		local x, y = ScrW() / 2 - w / 2, math.min(ScrH() * 0.72, ScrH() - hh - 20)
		draw.RoundedBox(6, x, y, w, hh, Color(20, 20, 30, 210 * hintA))
		surface.SetDrawColor(255, 200, 60, 255 * hintA)
		surface.DrawOutlinedRect(x, y, w, hh, 2)
		for i, l in ipairs(lines) do
			draw.SimpleText(l, font, ScrW() / 2, y + 10 + (i - 1) * lh, Color(255, 255, 255, 255 * hintA), TEXT_ALIGN_CENTER, TEXT_ALIGN_TOP)
		end
	end)
end
-- ---------- 2.4: world textures on props need a model copy ("!mc/<texture>") ----------
if #(data.retex or {}) > 0 then
	local made = {}
	local function need(m)
		if not m or not string.StartWith(m, "!mc/") then return end
		local name = string.sub(m, 5)
		if made[name] then return end
		made[name] = true
		local src = Material(name)
		local tex = (src and not src:IsError() and src:GetTexture("$basetexture")) or nil
		CreateMaterial("mc/" .. name, "VertexLitGeneric", { ["$basetexture"] = (tex and not tex:IsError()) and tex:GetName() or name })
	end
	for _, r in ipairs(data.retex) do
		need(r.mat)
		for _, s in ipairs(r.sub or {}) do need(s[2]) end
	end
end
-- ---------- 2.3: collectibles (spin + glow) + what you're carrying ----------
if #(data.collects or {}) > 0 or #(data.keydoors or {}) > 0 then
	local glowMat = Material("sprites/light_glow02_add")
	local items = {}
	timer.Create("GMCC_CollectScan", 0.5, 0, function()
		items = {}
		for _, e in ipairs(ents.FindByClass("prop_dynamic")) do if e:GetNWVector("GMCC_Glow", vector_origin) ~= vector_origin then items[#items + 1] = e end end
	end)
	hook.Add("Think", "GMCC_CollectSpin", function()
		for _, e in ipairs(items) do
			if IsValid(e) and e:GetNWBool("GMCC_Spin", false) then
				e:SetRenderAngles(Angle(0, (CurTime() * 120) % 360, 0))
				e:SetRenderOrigin(e:GetPos() + Vector(0, 0, math.sin(CurTime() * 2.5) * 4))
			end
		end
	end)
	hook.Add("PostDrawTranslucentRenderables", "GMCC_CollectGlow", function(_, sky)
		if sky or #items == 0 then return end
		render.SetMaterial(glowMat)
		for _, e in ipairs(items) do
			if IsValid(e) then
				local c = e:GetNWVector("GMCC_Glow")
				local s = 40 + math.sin(CurTime() * 4) * 6
				render.DrawSprite(e:WorldSpaceCenter(), s, s, Color(c.x, c.y, c.z, 160))
			end
		end
	end)
	hook.Add("HUDPaint", "GMCC_Inventory", function()
		local raw = LocalPlayer():GetNWString("GMCC_Inv", "")
		if raw == "" or raw == "[]" then return end
		local inv = util.JSONToTable(raw)
		if not inv or not next(inv) then return end
		local names = table.GetKeys(inv)
		table.sort(names)
		surface.SetFont("DermaLarge")
		local y = 20
		for _, n in ipairs(names) do
			local txt = n .. "  x" .. inv[n]
			local w, h = surface.GetTextSize(txt)
			draw.RoundedBox(6, ScrW() - w - 36, y, w + 20, h + 8, Color(20, 20, 30, 190))
			draw.SimpleText(txt, "DermaLarge", ScrW() - 26, y + 4, Color(255, 225, 90), TEXT_ALIGN_RIGHT, TEXT_ALIGN_TOP)
			y = y + h + 14
		end
	end)
end

-- ---------- win screen ----------
if #(data.wins or {}) > 0 then
	surface.CreateFont("GMCC_WinBig", { font = "Roboto", size = 96, weight = 900, antialias = true })
	surface.CreateFont("GMCC_WinSmall", { font = "Roboto", size = 34, weight = 600, antialias = true })
	local winS
	net.Receive("GMCC_Win", function()
		winS = { msg = net.ReadString(), sub = net.ReadString(), col = net.ReadColor(), after = net.ReadFloat(), t = RealTime() }
		surface.PlaySound("ui/achievement_earned.wav")
	end)
	hook.Add("HUDPaint", "GMCC_WinScreen", function()
		if not winS then return end
		local k = RealTime() - winS.t
		if k > winS.after + 1 then winS = nil return end
		local a = math.Clamp(k * 2, 0, 1) * math.Clamp(winS.after + 1 - k, 0, 1)
		surface.SetDrawColor(0, 0, 0, 200 * a)
		surface.DrawRect(0, 0, ScrW(), ScrH())
		local c = winS.col
		draw.SimpleText(winS.msg, "GMCC_WinBig", ScrW() / 2, ScrH() * 0.42, Color(c.r, c.g, c.b, 255 * a), TEXT_ALIGN_CENTER, TEXT_ALIGN_CENTER)
		draw.SimpleText(winS.sub, "GMCC_WinSmall", ScrW() / 2, ScrH() * 0.42 + 80, Color(255, 255, 255, 230 * a), TEXT_ALIGN_CENTER, TEXT_ALIGN_CENTER)
		local left = math.max(0, math.ceil(winS.after - k))
		if left > 0 then draw.SimpleText("Starting over in " .. left, "DermaLarge", ScrW() / 2, ScrH() * 0.75, Color(255, 255, 255, 180 * a), TEXT_ALIGN_CENTER, TEXT_ALIGN_CENTER) end
	end)
end

-- ---------- jumpscares / overlays ----------
if #(data.overlays or {}) > 0 then
	surface.CreateFont("GMCC_Scare", { font = "Impact", size = 220, weight = 900, antialias = true })
	local byId, scare = {}, nil
	for _, o in ipairs(data.overlays) do byId[tonumber(o.id) or 0] = o end
	local mats = {}
	local function matFor(o)
		if not o.mat or o.mat == "" then return nil end
		if mats[o.mat] == nil then
			-- the packed picture, drawn flat on the screen
			local m = CreateMaterial("gmcc_scare_" .. (tonumber(o.id) or 0), "UnlitGeneric", { ["$basetexture"] = o.mat, ["$vertexcolor"] = 1, ["$vertexalpha"] = 1 })
			mats[o.mat] = (m and not m:IsError()) and m or false
		end
		return mats[o.mat] or nil
	end
	net.Receive("GMCC_Overlay", function()
		local o = byId[net.ReadUInt(16)]
		if not o then return end
		local c = o.color or { 255, 30, 30 }
		scare = { mat = matFor(o), text = o.text or "", col = Color(c[1], c[2], c[3]), secs = tonumber(o.secs) or 1.2, t = RealTime() }
		if o.sound and o.sound ~= "" then surface.PlaySound(o.sound) end
	end)
	hook.Add("HUDPaint", "GMCC_Overlay", function()
		if not scare then return end
		local k = RealTime() - scare.t
		if k > scare.secs then scare = nil return end
		local a = math.Clamp((scare.secs - k) * 4, 0, 1)
		local z = 1 + math.min(k, 0.15) * 1.2
		if scare.mat then
			surface.SetDrawColor(255, 255, 255, 255 * a)
			surface.SetMaterial(scare.mat)
			local w, h = ScrW() * z, ScrH() * z
			surface.DrawTexturedRect(ScrW() / 2 - w / 2 + math.Rand(-6, 6), ScrH() / 2 - h / 2 + math.Rand(-6, 6), w, h)
		else
			surface.SetDrawColor(0, 0, 0, 160 * a)
			surface.DrawRect(0, 0, ScrW(), ScrH())
		end
		if scare.text ~= "" then
			local c = scare.col
			draw.SimpleTextOutlined(scare.text, "GMCC_Scare", ScrW() / 2 + math.Rand(-4, 4), ScrH() / 2 + math.Rand(-4, 4), Color(c.r, c.g, c.b, 255 * a), TEXT_ALIGN_CENTER, TEXT_ALIGN_CENTER, 4, Color(0, 0, 0, 255 * a))
		end
	end)
end

-- ---------- night: reload the lightmaps when the server dims the map's light ----------
if #(data.daynight or {}) > 0 then
	local last = "m"
	timer.Create("GMCC_NightLight", 0.5, 0, function()
		local st = string.char(109 - math.Round(math.Clamp(GetGlobalFloat("GMCC_DayDark", 0), 0, 1) * 11))
		if st ~= last then last = st render.RedownloadAllLightmaps(true) end
	end)
end

-- ---------- colour correction + night darkness ----------
if #(data.colorfx or {}) > 0 or #(data.daynight or {}) > 0 then
	hook.Add("RenderScreenspaceEffects", "GMCC_ColorFX", function()
		local br, ct, co, mr, mg, mb = 0, 1, 1, 0, 0, 0
		local any = false
		for _, c in ipairs(data.colorfx or {}) do
			if GetGlobalBool("GMCC_CFX" .. c.id, false) then
				any = true
				br = br + (tonumber(c.bright) or 0)
				ct = ct * (tonumber(c.contrast) or 1)
				co = co * (tonumber(c.colour) or 1)
				local t = c.tint or { 255, 255, 255 }
				mr, mg, mb = mr + (t[1] / 255 - 1), mg + (t[2] / 255 - 1), mb + (t[3] / 255 - 1)
				break
			end
		end
		if not any then return end
		DrawColorModify({ ["$pp_colour_addr"] = 0, ["$pp_colour_addg"] = 0, ["$pp_colour_addb"] = 0, ["$pp_colour_brightness"] = br, ["$pp_colour_contrast"] = ct,
			["$pp_colour_colour"] = co, ["$pp_colour_mulr"] = mr * 2, ["$pp_colour_mulg"] = mg * 2, ["$pp_colour_mulb"] = mb * 2 })
	end)
end
'''

# what the lua_run entity itself runs (short: a keyvalue can't be very long, and can't contain double quotes)
LOADER = "local s=file.Read('gmcc/%MAP%_run.txt','BSP') or file.Read('gmcc/%MAP%_run.txt','GAME') if s then RunString(s,'GMCC') else print('[GMCC] dupe script missing') end"


def runtime(mapname): return RUNTIME.replace("%MAP%", mapname)
def client(mapname): return CLIENT.replace("%MAP%", mapname)
def loader(mapname): return LOADER.replace("%MAP%", mapname)
