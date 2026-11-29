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

local made = {}
local function find(id)
	id = tonumber(id) or 0
	if id == 0 then return game.GetWorld() end
	if IsValid(made[id]) then return made[id] end
	local t = ents.FindByName("mc_" .. id)
	return t[1]
end
local function vec(v) if isvector(v) then return v end return Vector(0, 0, 0) end
local function ang(a) if isangle(a) then return a end return Angle(0, 0, 0) end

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
		e:SetKeyValue("additionalequipment", n.enemy and "weapon_smg1" or "weapon_pistol")
		e:SetKeyValue("spawnflags", "9216")
		e:SetPos(vec(n.p)) e:SetAngles(Angle(0, ang(n.a).y, 0))
		e:Spawn() e:Activate()
		e:SetModel(n.mdl)
		if n.enemy then e:AddRelationship("player D_HT 99") end
	end)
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
local function vec(v) if isvector(v) then return v end return Vector(0, 0, 0) end
local function ang(a) if isangle(a) then return a end return Angle(0, 0, 0) end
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
	if clipN then render.PushCustomClipPlane(clipN, clipD) end
	inRender = true
	render.RenderView({ origin = origin, angles = a, fov = fov, aspect = 1, x = 0, y = 0, w = SIZE, h = SIZE,
		drawviewmodel = false, drawhud = false, dopostprocess = false, drawmonitors = false, znear = 2 })
	inRender = false
	if clipN then render.PopCustomClipPlane() end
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
	if sky then return end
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
'''

# what the lua_run entity itself runs (short: a keyvalue can't be very long, and can't contain double quotes)
LOADER = "local s=file.Read('gmcc/%MAP%_run.txt','BSP') or file.Read('gmcc/%MAP%_run.txt','GAME') if s then RunString(s,'GMCC') else print('[GMCC] dupe script missing') end"


def runtime(mapname): return RUNTIME.replace("%MAP%", mapname)
def client(mapname): return CLIENT.replace("%MAP%", mapname)
def loader(mapname): return LOADER.replace("%MAP%", mapname)
