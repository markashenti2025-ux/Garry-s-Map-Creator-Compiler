"""Turns a Garry's Map Creator save (.json) into a Hammer map (.vmf).

This follows the exporter that lives in the mod (sv_export.lua), plus the
nodes that were added after it. Everything works from the save file alone,
so the game doesn't need to be open.
"""
import json
import math
import os
import re

from .shapes import shape_faces
from . import lua_runtime

HERE = os.path.dirname(os.path.abspath(__file__))
with open(os.path.join(HERE, "nodes.json"), encoding="utf-8") as fh:
    NODES = json.load(fh)


# ---------------------------------------------------------------- math
def num(n):
    s = "%.3f" % float(n)
    s = s.rstrip("0").rstrip(".")
    return "0" if s in ("-0", "") else s


def vstr(v): return "%s %s %s" % (num(v[0]), num(v[1]), num(v[2]))
# 3D skybox: same numbers as Map Creator's sh_sky3d.lua
SKY_SCALE = 16
SKY_MINS = (-1024.0, -1024.0, -256.0)
SKY_MAXS = (1024.0, 1024.0, 768.0)


def add(a, b): return (a[0] + b[0], a[1] + b[1], a[2] + b[2])
def sub(a, b): return (a[0] - b[0], a[1] - b[1], a[2] - b[2])
def mul(a, s): return (a[0] * s, a[1] * s, a[2] * s)
def dot(a, b): return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]
def length(a): return math.sqrt(dot(a, a))


def angle_vectors(ang):
    p, y, r = (math.radians(v) for v in ang)
    sp, cp, sy, cy, sr, cr = math.sin(p), math.cos(p), math.sin(y), math.cos(y), math.sin(r), math.cos(r)
    fwd = (cp * cy, cp * sy, -sp)
    right = (-sr * sp * cy + cr * sy, -sr * sp * sy - cr * cy, -sr * cp)
    up = (cr * sp * cy + sr * sy, cr * sp * sy - sr * cy, cr * cp)
    return fwd, right, up


def vec_angles(v):
    """A direction -> pitch yaw roll (Source's way: pitch is + looking down)."""
    l = length(v) or 1
    pitch = math.degrees(-math.asin(max(-1, min(1, v[2] / l))))
    yaw = math.degrees(math.atan2(v[1], v[0]))
    return (pitch, yaw, 0)


def rotate(v, ang):
    f, r, u = angle_vectors(ang)
    left = mul(r, -1)
    return add(add(mul(f, v[0]), mul(left, v[1])), mul(u, v[2]))


def to_world(pos, ang, v): return add(pos, rotate(v, ang))


# Map Creator saves use Garry's Mod's JSON: vectors are "[x y z]", angles "{p y r}"
def parse3(v, default=(0.0, 0.0, 0.0)):
    if v is None:
        return default
    if isinstance(v, (list, tuple)) and len(v) >= 3:
        return (float(v[0]), float(v[1]), float(v[2]))
    if isinstance(v, dict):
        for keys in (("x", "y", "z"), ("p", "y", "r"), ("1", "2", "3")):
            if all(k in v for k in keys):
                return tuple(float(v[k]) for k in keys)
    if isinstance(v, str):
        nums = re.findall(r"-?\d+(?:\.\d+)?(?:[eE][-+]?\d+)?", v)
        if len(nums) >= 3:
            return (float(nums[0]), float(nums[1]), float(nums[2]))
    return default


def esc(s): return re.sub(r'["\r\n]', " ", str(s))


class ExportError(Exception):
    pass


# ---------------------------------------------------------------- the builder
class Builder:
    def __init__(self, save, opts, image_info=None):
        self.save = save
        self.opts = opts
        self.image_info = image_info or (lambda path: None)
        self.id = 1
        self.world = []
        self.ents = []
        self.warns = {}
        self.targets = set()
        self.spawns = 0
        self.auto_outs = []
        self.mins = [math.inf] * 3
        self.maxs = [-math.inf] * 3
        self.images_used = {}
        self.objs = [o for o in save.get("objects") or [] if isinstance(o, dict)]
        self.by_id = {}
        for o in self.objs:
            try:
                self.by_id[int(o.get("id") or 0)] = o
            except (TypeError, ValueError):
                pass
        self.water_lod = False
        self.detail = []
        self.phys_ids = set()     # things a constraint holds: must be real physics objects
        self.lua_dupes = []       # dupe entities, rebuilt by Lua when the map loads
        self.lua_cons = []
        self.lua = None
        self.nograb = set()      # "Can be grabbed" off: blocked for the physics gun + gravity gun
        self.extra = {"signs": [], "mirrors": [], "screens": [], "cameras": [], "checkpoints": [], "items": [], "music": [],
                      "hints": [], "jumppads": [], "ragdolls": [], "npcs": [],
                      # 2.3 nodes that GMCC's Lua runs in the map (collectibles, cutscenes, the win screen...)
                      "collects": [], "weapons": [], "patrols": [], "wins": [], "cuts": [], "overlays": [], "colorfx": [],
                      "daynight": [], "keydoors": [], "levels": [], "retex": []}
        self.sun = None           # a Sun node: (direction to the sun, colour, brightness)
        self.nav_cells = []       # Toolbox > Navmesh squares: [(x, y, z) middle of each]
        self.fog = False
        self.weather = None
        self.biggest_floor = None
        self.tp_made = set()
        self.canisters = []
        self.cube_spots = []

    # -- basics
    def nid(self):
        self.id += 1
        return self.id

    def warn(self, msg): self.warns[msg] = self.warns.get(msg, 0) + 1

    def grow(self, p, r=0.0):
        for i in range(3):
            self.mins[i] = min(self.mins[i], p[i] - r)
            self.maxs[i] = max(self.maxs[i], p[i] + r)

    # -- brushes
    def side(self, p1, p2, p3, mat, u, v, fit=None, disp=None):
        ushift, vshift, uscale, vscale = 0, 0, 0.25, 0.25
        if fit:
            ushift, vshift, uscale, vscale = fit
        s = '\t\tside\n\t\t{\n\t\t\t"id" "%d"\n' % self.nid()
        s += '\t\t\t"plane" "(%s) (%s) (%s)"\n' % (vstr(p1), vstr(p2), vstr(p3))
        s += '\t\t\t"material" "%s"\n' % mat.upper()
        s += '\t\t\t"uaxis" "[%s %s] %s"\n\t\t\t"vaxis" "[%s %s] %s"\n' % (vstr(u), num(ushift), num(uscale), vstr(v), num(vshift), num(vscale))
        s += '\t\t\t"rotation" "0"\n\t\t\t"lightmapscale" "16"\n\t\t\t"smoothing_groups" "0"\n'
        if disp:
            s += disp
        return s + "\t\t}\n"

    def fit_face(self, pts, u, v, img):
        """Stretch a picture across one face exactly once."""
        if not img:
            return None
        us = [dot(p, u) for p in pts]
        vs = [dot(p, v) for p in pts]
        eu, ev = max(us) - min(us), max(vs) - min(vs)
        if eu < 0.01 or ev < 0.01:
            return None
        su, sv = eu / img["w"], ev / img["h"]
        return (-min(us) / su, -min(vs) / sv, su, sv)

    def box_brush(self, pos, ang, h, mats, top_disp=None, img=None):
        if isinstance(mats, str):
            mats = {"top": mats, "bottom": mats, "sides": mats}
        x1, y1, z1, x2, y2, z2 = -h[0], -h[1], -h[2], h[0], h[1], h[2]
        W = lambda x, y, z: to_world(pos, ang, (x, y, z))
        f, r, up = angle_vectors(ang)
        lx, ly, lz = f, mul(r, -1), up
        faces = [
            ((W(x1, y2, z2), W(x2, y2, z2), W(x2, y1, z2)), [W(x1, y1, z2), W(x2, y1, z2), W(x2, y2, z2), W(x1, y2, z2)], mats["top"], lx, mul(ly, -1), top_disp),
            ((W(x1, y1, z1), W(x2, y1, z1), W(x2, y2, z1)), [W(x1, y1, z1), W(x2, y1, z1), W(x2, y2, z1), W(x1, y2, z1)], mats["bottom"], lx, mul(ly, -1), None),
            ((W(x1, y2, z2), W(x1, y1, z2), W(x1, y1, z1)), [W(x1, y1, z1), W(x1, y2, z1), W(x1, y2, z2), W(x1, y1, z2)], mats["sides"], ly, mul(lz, -1), None),
            ((W(x2, y2, z1), W(x2, y1, z1), W(x2, y1, z2)), [W(x2, y1, z1), W(x2, y2, z1), W(x2, y2, z2), W(x2, y1, z2)], mats["sides"], ly, mul(lz, -1), None),
            ((W(x2, y2, z2), W(x1, y2, z2), W(x1, y2, z1)), [W(x1, y2, z1), W(x2, y2, z1), W(x2, y2, z2), W(x1, y2, z2)], mats["sides"], lx, mul(lz, -1), None),
            ((W(x2, y1, z1), W(x1, y1, z1), W(x1, y1, z2)), [W(x1, y1, z1), W(x2, y1, z1), W(x2, y1, z2), W(x1, y1, z2)], mats["sides"], lx, mul(lz, -1), None),
        ]
        s = '\tsolid\n\t{\n\t\t"id" "%d"\n' % self.nid()
        for (p1, p2, p3), corners, mat, u, v, disp in faces:
            s += self.side(p1, p2, p3, mat, u, v, self.fit_face(corners, u, v, img), disp)
        return s + "\t}\n"

    def aabb(self, mins, maxs, mats):
        return self.box_brush(mul(add(mins, maxs), 0.5), (0, 0, 0), mul(sub(maxs, mins), 0.5), mats)

    def shape_brush(self, pos, ang, shape, h, mat, img=None):
        s = '\tsolid\n\t{\n\t\t"id" "%d"\n' % self.nid()
        for f in shape_faces(shape, h):
            p = f["pts"]
            a, b, c = p[0], p[len(p) // 3], p[(len(p) * 2) // 3]
            wn = rotate(f["n"], ang)
            ax, ay, az = abs(wn[0]), abs(wn[1]), abs(wn[2])
            if az >= ax and az >= ay:
                u, v = (1, 0, 0), (0, -1, 0)
            elif ax >= ay:
                u, v = (0, 1, 0), (0, 0, -1)
            else:
                u, v = (1, 0, 0), (0, 0, -1)
            world = [to_world(pos, ang, q) for q in p]
            s += self.side(to_world(pos, ang, a), to_world(pos, ang, c), to_world(pos, ang, b), mat, u, v, self.fit_face(world, u, v, img))
        return s + "\t}\n"

    def grab_kv(self, o):
        if not o.get("nophys"):
            return {}
        self.nograb.add(self.oid(o))
        return {"gmod_allowphysgun": 0}

    def no_grab(self, o, kv):
        """Properties -> "Can be grabbed" off. The map entity gets Garry's Mod's own no-physgun key, and
        GMCC's Lua blocks the physics gun, gravity gun and E-pickup for it too (belt and braces)."""
        if not o.get("nophys"):
            return
        kv["gmod_allowphysgun"] = 0
        kv["targetname"] = kv.get("targetname") or self.tname(o)
        self.nograb.add(self.oid(o))

    def entity(self, cls, kv, solids=None, outputs=None):
        s = 'entity\n{\n\t"id" "%d"\n\t"classname" "%s"\n' % (self.nid(), cls)
        items = kv if isinstance(kv, list) else sorted(kv.items())
        for k, v in items:
            if v is None:
                continue
            if isinstance(v, bool):
                v = 1 if v else 0
            if isinstance(v, float):
                v = num(v)
            s += '\t"%s" "%s"\n' % (k, esc(v))
        if outputs:
            s += "\tconnections\n\t{\n"
            for o in outputs:
                s += '\t\t"%s" "%s"\n' % (o[0], esc(o[1]))
            s += "\t}\n"
        for so in solids or []:
            s += so
        self.ents.append(s + "}\n")

    # -- object helpers
    def oid(self, o):
        try:
            return int(o.get("id") or 0)
        except (TypeError, ValueError):
            return 0

    def tname(self, o): return "mc_%d" % self.oid(o)
    def pos(self, o): return parse3(o.get("p"))
    def ang(self, o): return parse3(o.get("a"))
    def size(self, o): return parse3(o.get("s"), (64, 64, 64))

    def color(self, o):
        c = o.get("col") or [255, 255, 255, 255]
        c = list(c) + [255] * (4 - len(c))
        return [int(float(v)) for v in c[:4]]

    def rgb(self, c): return "%d %d %d" % (c[0], c[1], c[2])

    def links(self, o):
        node = o.get("node") or {}
        raw = node.get("links") or "[]"
        try:
            ls = json.loads(raw) if isinstance(raw, str) else raw
        except ValueError:
            ls = []
        return [l for l in ls or [] if isinstance(l, dict)]

    def find(self, i):
        try:
            return self.by_id.get(int(i))
        except (TypeError, ValueError):
            return None

    def node_key(self, o): return o.get("key") if o.get("kind") == "node" else None

    def prop(self, o, k):
        """A node setting as text (the save keeps them all as text)."""
        node = o.get("node") or {}
        props = node.get("props") or {}
        if k in props and props[k] is not None:
            return str(props[k])
        d = NODES.get(self.node_key(o) or "", {}).get("props", {}).get(k)
        return d["def"] if d else ""

    def pnum(self, o, k):
        try:
            return float(self.prop(o, k))
        except ValueError:
            return 0.0

    def pint(self, o, k): return int(round(self.pnum(o, k)))
    def pbool(self, o, k): return self.prop(o, k) == "true"

    def pcolor(self, o, k):
        m = re.match(r"\s*(\d+)\s+(\d+)\s+(\d+)", self.prop(o, k))
        return [int(m.group(i)) for i in (1, 2, 3)] if m else [255, 255, 255]

    def world_mat(self, m, fallback):
        if not m or m.startswith("!"):
            return fallback, None
        if m.startswith("img:"):
            info = self.image_info(m[4:])
            if not info:
                self.warn("A picture from your Assets tab couldn't be found, so those parts use the default texture")
                return fallback, None
            self.images_used[m[4:]] = info
            return info["mat"], info
        return m, None

    # -- links -> Hammer outputs
    def inputs_for(self, tgt, action):
        key = self.node_key(tgt)
        c = tgt.get("c")
        if action == "remove":
            return [("Kill", "")]
        if c == "prop_door_rotating":
            m = {"toggle": "Toggle", "open": "Open", "on": "Open", "close": "Close", "off": "Close", "lock": "Lock", "unlock": "Unlock"}
            return [(m[action], "")] if action in m else []
        if tgt.get("slide") or tgt.get("swing"):
            # moving parts (slide / swing): func_door / func_door_rotating
            if action in ("slide", "toggle"):
                return [("Toggle", "")]
            if action in ("open", "on"):
                return [("Open", "")]
            if action in ("close", "off"):
                if tgt.get("sloop") and action == "off":
                    self.warn("Stopping a looping part with a link only works in Map Creator")
                    return [("Close", "")]
                return [("Close", "")]
        if action == "slide":
            return []
        if key == "light":
            m = {"on": "TurnOn", "off": "TurnOff", "toggle": "Toggle"}
            return [(m[action], "")] if action in m else []
        if key in ("sound", "music"):
            m = {"on": "PlaySound", "fire": "PlaySound", "off": "StopSound", "toggle": "ToggleSound"}
            return [(m[action], "")] if action in m else []
        if key == "spawner":
            if action in ("spawn", "fire", "on"):
                return [("Spawn", "")] * max(1, self.pint(tgt, "count"))
            if action == "off":
                return [("Disable", "")]
            return []
        if key == "random":
            return [("PickRandom", "")] if action in ("fire", "on", "toggle") else []
        if key:
            d = NODES.get(key, {})
            inp = (d.get("inputs") or {}).get(action)
            return [(inp[0], inp[1])] if inp else []
        if action == "unfreeze":
            return [("EnableMotion", "")]
        return []

    def link_outputs(self, src, out_name, delay=0, numbered=False):
        out = []
        i = 0
        for l in self.links(src):
            tgt = self.find(l.get("id"))
            a = l.get("a", "")
            if not tgt or a == "teleport":
                continue
            lst = self.inputs_for(tgt, a)
            if not lst:
                self.warn('A link ("%s") that has no Hammer version was skipped' % a)
            if numbered:
                i += 1
                if i > 16:
                    self.warn("A Random node can only pick from its first 16 links")
                    break
            for name, param in lst:
                out.append((("OnCase%02d" % i) if numbered else out_name, "%s,%s,%s,%s,-1" % (self.tname(tgt), name, param, num(delay))))
        return out

    def named_destination(self, name):
        """Somewhere to teleport to: the object with this Name."""
        for t in self.objs:
            if name and t.get("name") == name:
                if self.node_key(t) == "dest":
                    return self.tname(t)
                n = "mc_tp_%d" % self.oid(t)
                if n not in self.tp_made:
                    self.tp_made.add(n)
                    self.entity("info_teleport_destination", {"origin": vstr(add(self.pos(t), (0, 0, 4))), "angles": "0 %s 0" % num(self.ang(t)[1]), "targetname": n})
                return n
        return None

    def named_all(self, name):
        return [t for t in self.objs if name and t.get("name") == name]

    def teleport_target(self, src):
        for l in self.links(src):
            if l.get("a") == "teleport":
                tgt = self.find(l.get("id"))
                if tgt:
                    if self.node_key(tgt) == "dest":
                        return self.tname(tgt)
                    n = "mc_tp_%d" % self.oid(tgt)
                    self.entity("info_teleport_destination", {"origin": vstr(add(self.pos(tgt), (0, 0, 4))), "angles": "0 %s 0" % num(self.ang(tgt)[1]), "targetname": n})
                    return n
        return None

    # ---------------------------------------------------------- each kind of object
    def touch_trigger(self, o, mode):
        brush = self.box_brush(self.pos(o), self.ang(o), add(mul(self.size(o), 0.5), (4, 4, 4)), "tools/toolstrigger")
        if mode == "bounce":
            self.entity("trigger_push", {"pushdir": "-90 0 0", "speed": 700, "spawnflags": 1, "StartDisabled": 0}, [brush])
        else:
            dmg = 100000 if mode == "kill" else 20 if mode == "hurt" else -20
            self.entity("trigger_hurt", {"damage": dmg, "damagetype": 0, "spawnflags": 1 if mode == "heal" else 3, "StartDisabled": 0}, [brush])

    def export_water(self, o):
        h = mul(self.size(o), 0.5)
        a = (0, self.ang(o)[1], 0)
        self.world.append(self.box_brush(self.pos(o), a, h, {"top": "nature/water_canals_water2", "bottom": "tools/toolsnodraw", "sides": "tools/toolsnodraw"}))
        self.grow(self.pos(o), length(h))
        if not self.water_lod:
            self.water_lod = True
            self.entity("water_lod_control", {"origin": vstr(self.pos(o)), "cheapwaterstartdistance": 1000, "cheapwaterenddistance": 2000})

    def export_part(self, o):
        s = mul(self.size(o), 0.5)
        c = self.color(o)
        pos, ang = self.pos(o), self.ang(o)
        shape = o.get("shape") or "block"
        invis = bool(o.get("invis"))
        img = None
        if invis:
            mat = "tools/toolsinvisible"
        else:
            mat, img = self.world_mat(o.get("mat") or "", "dev/dev_measuregeneric01b")
        if shape == "block":
            brush = self.box_brush(pos, ang, s, mat, img=img)
        else:
            brush = self.shape_brush(pos, ang, shape, s, mat, img=img)
        self.grow(pos, length(s))
        moving = o.get("frozen") is False
        solid = o.get("collide", True) is not False
        plain = invis or (((c[0], c[1], c[2]) in ((255, 255, 255), (200, 200, 200))) and c[3] == 255)
        touch = o.get("touch") or ""
        if touch:
            self.touch_trigger(o, touch)
        mode = 2 if c[3] < 255 else 0
        # remember the biggest flat thing, in case we need somewhere to put the spawn
        area = s[0] * s[1]
        if shape == "block" and abs(ang[0]) < 1 and abs(ang[2]) < 1 and (not self.biggest_floor or area > self.biggest_floor[0]):
            self.biggest_floor = (area, add(pos, (0, 0, s[2])))
        spin = float(o.get("spin") or 0)
        if spin:
            self.entity("func_rotating", {**self.grab_kv(o), "targetname": self.tname(o), "origin": vstr(pos), "maxspeed": abs(spin), "fanfriction": 20,
                                          "spawnflags": 1 + (2 if spin < 0 else 0), "rendercolor": self.rgb(c), "renderamt": c[3], "rendermode": mode, "solidbsp": 0, "dmg": 0}, [brush])
            return
        swing = float(o.get("swing") or 0)
        loop, auto, wait = bool(o.get("sloop")), bool(o.get("sauto")), max(0.0, float(o.get("swait") or 1))
        tn = self.tname(o)

        def mover_outs():
            outs = []
            if loop:
                # back and forth forever: it comes back by itself after "wait", then this sends it out again
                outs.append(("OnFullyClosed", "%s,Open,,%s,-1" % (tn, num(wait))))
            if auto:
                self.auto_outs.append(("OnMapSpawn", "%s,Open,,0.3,-1" % tn))
            return outs
        if swing:
            # a door that swings around one edge: func_door_rotating with its origin on the hinge
            if abs(ang[0]) > 1 or abs(ang[2]) > 1:
                self.warn("A swinging part that's tilted swings around the world's up axis in the compiled map")
            hinge = to_world(pos, ang, (0, s[1] if o.get("hinge") == "right" else -s[1], 0))
            t = max(0.05, float(o.get("slidet") or 1))
            kv = {**self.grab_kv(o), "targetname": tn, "origin": vstr(hinge), "distance": num(abs(swing)), "speed": num(abs(swing) / t),
                  "wait": num(wait) if loop else -1, "spawnflags": (0 if loop else 32) + (2 if swing < 0 else 0), "rendercolor": self.rgb(c),
                  "renderamt": c[3], "rendermode": mode, "noise1": "", "noise2": "", "dmg": 0, "solidbsp": 0}
            self.entity("func_door_rotating", kv, [brush], mover_outs())
            return
        slide = parse3(o.get("slide"), None) if o.get("slide") else None
        if slide and length(slide) >= 1:
            # a moving part: a func_door that slides by the offset and back (link action "Slide it" = Toggle)
            d = rotate(slide, ang)
            dist = length(d)
            dn = mul(d, 1 / dist)
            # a door moves its own size minus "lip" along its direction
            fwd, right, up = angle_vectors(ang)
            ext = abs(dot(dn, fwd)) * s[0] * 2 + abs(dot(dn, right)) * s[1] * 2 + abs(dot(dn, up)) * s[2] * 2
            pitch = math.degrees(-math.asin(max(-1, min(1, dn[2]))))
            yaw = math.degrees(math.atan2(dn[1], dn[0]))
            t = max(0.05, float(o.get("slidet") or 1))
            self.entity("func_door", {**self.grab_kv(o), "targetname": self.tname(o), "movedir": "%s %s 0" % (num(pitch), num(yaw)), "lip": num(ext - dist),
                                      "speed": num(dist / t), "wait": num(wait) if loop else -1, "spawnflags": 0 if loop else 32, "rendercolor": self.rgb(c),
                                      "renderamt": c[3], "rendermode": mode, "locked_sound": 0, "unlocked_sound": 0, "noise1": "", "noise2": ""}, [brush], mover_outs())
            return
        brk = float(o.get("brk") or 0)
        bmat = {"glass": 0, "wood": 1, "metal": 2, "concrete": 4}.get(o.get("brkmat") or "glass", 0)
        if brk > 0 and not moving and self.oid(o) not in self.phys_ids:
            # breakable: shoot / hit it enough and it smashes
            self.entity("func_breakable", {**self.grab_kv(o), "targetname": tn, "health": int(max(1, brk)), "material": bmat, "rendercolor": self.rgb(c),
                                           "renderamt": c[3], "rendermode": mode, "spawnflags": 0, "propdata": 0, "explodemagnitude": 0,
                                           "ExplodeRadius": 0, "PerformanceMode": 0, "minhealthdmg": 0, "disableshadows": 0}, [brush])
            return
        if self.oid(o) in self.phys_ids:
            # held by a weld / rope: a physics box that starts asleep; GMCC's Lua freezes or frees it once the constraint is on
            self.entity("func_physbox", {**self.grab_kv(o), "targetname": self.tname(o), "rendercolor": self.rgb(c), "renderamt": c[3], "rendermode": mode,
                                         "spawnflags": 4096, "Damagetype": 0, "health": 0, "material": 0}, [brush])
        elif moving:
            self.entity("func_physbox", {**self.grab_kv(o), "targetname": self.tname(o), "rendercolor": self.rgb(c), "renderamt": c[3], "rendermode": mode,
                                         "spawnflags": 0, "Damagetype": 0, "health": int(brk) if brk > 0 else 0, "material": bmat}, [brush])
        elif plain and solid and self.oid(o) not in self.targets:
            # func_detail: solid like a wall, but doesn't cut the map up for vvis (much faster compiles)
            self.detail.append(brush)
        else:
            self.entity("func_brush", {**self.grab_kv(o), "targetname": self.tname(o), "rendercolor": self.rgb(c), "renderamt": c[3], "rendermode": mode,
                                       "Solidity": 2 if solid else 1, "solidbsp": 0, "spawnflags": 2, "StartDisabled": 0, "disableshadows": 0}, [brush])

    def export_terrain(self, o):
        t = o.get("terrain") or {}
        heights = t.get("h") or []
        res, cell = int(t.get("res") or 0), float(t.get("cell") or 32)
        if res < 2 or len(heights) < res * res:
            self.warn("A terrain had no height data and was skipped")
            return
        cells = res - 1
        power = next((p for p in (4, 3, 2) if cells % (2 ** p) == 0), None)
        if not power:
            self.warn("A terrain had an odd size and was skipped")
            return
        n = 2 ** power + 1
        half = cells / 2 * cell
        base, ang = self.pos(o), self.ang(o)
        mat, _ = self.world_mat(o.get("mat") or "", "nature/grassfloor002a")
        H = lambda i, j: float(heights[j * res + i])
        tiles = cells // (n - 1)
        yaw = (0, ang[1], 0)
        for tj in range(tiles):
            for ti in range(tiles):
                i0, j0 = ti * (n - 1), tj * (n - 1)
                x0, y0 = -half + i0 * cell, -half + j0 * cell
                x1, y1 = x0 + (n - 1) * cell, y0 + (n - 1) * cell
                rows = {k: [] for k in ("normals", "distances", "offsets", "offset_normals", "alphas", "triangle_tags")}
                for r in range(n):
                    hs = [H(i0 + col, j0 + r) for col in range(n)]
                    rows["normals"].append(" ".join("0 0 1" if h >= 0 else "0 0 -1" for h in hs))
                    rows["distances"].append(" ".join(num(abs(h)) for h in hs))
                    rows["offsets"].append(" ".join(["0 0 0"] * n))
                    rows["offset_normals"].append(" ".join(["0 0 1"] * n))
                    rows["alphas"].append(" ".join(["0"] * n))
                    if r < n - 1:
                        rows["triangle_tags"].append(" ".join(["9"] * ((n - 1) * 2)))
                d = '\t\t\tdispinfo\n\t\t\t{\n\t\t\t\t"power" "%d"\n\t\t\t\t"startposition" "[%s]"\n' % (power, vstr(to_world(base, yaw, (x0, y0, 0))))
                d += '\t\t\t\t"flags" "0"\n\t\t\t\t"elevation" "0"\n\t\t\t\t"subdiv" "0"\n'
                for sec in ("normals", "distances", "offsets", "offset_normals", "alphas", "triangle_tags"):
                    d += "\t\t\t\t%s\n\t\t\t\t{\n" % sec
                    for r, row in enumerate(rows[sec]):
                        d += '\t\t\t\t\t"row%d" "%s"\n' % (r, row)
                    d += "\t\t\t\t}\n"
                d += '\t\t\t\tallowed_verts\n\t\t\t\t{\n\t\t\t\t\t"10" "-1 -1 -1 -1 -1 -1 -1 -1 -1 -1"\n\t\t\t\t}\n\t\t\t}\n'
                self.world.append(self.box_brush(to_world(base, yaw, ((x0 + x1) / 2, (y0 + y1) / 2, -8)), yaw, ((x1 - x0) / 2, (y1 - y0) / 2, 8),
                                                 {"top": mat, "bottom": "tools/toolsnodraw", "sides": "tools/toolsnodraw"}, d))
        lo, hi = min([0.0] + [float(v) for v in heights]), max([0.0] + [float(v) for v in heights])
        self.grow(add(base, (0, 0, lo - 16)), half * 1.42)
        self.grow(add(base, (0, 0, hi)), half * 1.42)
        area = (half * 2) ** 2
        if not self.biggest_floor or area > self.biggest_floor[0]:
            self.biggest_floor = (area, add(base, (0, 0, H(res // 2, res // 2))))

    def export_prop(self, o):
        c = self.color(o)
        solid = o.get("collide", True) is not False
        mdl = o.get("mdl") or ""
        if not mdl:
            return
        kv = {"targetname": self.tname(o), "model": mdl, "origin": vstr(self.pos(o)), "angles": vstr(self.ang(o)), "skin": int(o.get("skin") or 0),
              "rendercolor": self.rgb(c), "renderamt": c[3], "rendermode": 1 if c[3] < 255 else 0}
        sc = float(o.get("sc") or 1)
        if abs(sc - 1) > 0.001:
            kv["modelscale"] = num(sc)
        if o.get("mat") or o.get("submat") or o.get("bg"):
            # retextured props: GMCC's Lua puts the textures back on when the map loads
            mat = o.get("mat") or ""
            subs = [[int(sm[0]), str(sm[1])] for sm in (o.get("submat") or []) if isinstance(sm, (list, tuple)) and len(sm) >= 2]
            if mat.startswith("img:") or any(s[1].startswith("img:") for s in subs):
                self.warn("Your own pictures on props don't carry over (only on parts / terrain)")
            else:
                self.extra["retex"].append({"name": self.tname(o), "mat": mat, "sub": subs, "bg": o.get("bg")})
        self.no_grab(o, kv)
        if o.get("nophys"):
            kv["_nograb"] = True
        moving = o.get("frozen") is False
        ng = 512 if kv.pop("_nograb", False) else 0  # 512 = "Prevent pickup" (E / gravity gun)
        if self.oid(o) in self.phys_ids:
            kv["spawnflags"] = 8 + ng  # held still until GMCC's Lua puts the constraints on, then let go if it's unanchored
            self.entity("prop_physics", kv)
        elif moving or self.oid(o) in self.targets:
            kv["spawnflags"] = (0 if moving else 8) + ng
            self.entity("prop_physics", kv)
        else:
            kv["solid"] = 6 if solid else 0
            self.entity("prop_dynamic", kv)
        self.grow(self.pos(o), 64)

    NPC_KEYS = {"Rebel": ("npc_citizen", {"citizentype": 3}), "Medic": ("npc_citizen", {"citizentype": 3, "spawnflags": 131072}),
                "Refugee": ("npc_citizen", {"citizentype": 2}), "npc_citizen_rebel": ("npc_citizen", {"citizentype": 3})}

    def export_npc(self, o):
        cls = o.get("c") or "npc_citizen"
        kv = {"targetname": self.tname(o), "origin": vstr(self.pos(o)), "angles": "0 %s 0" % num(self.ang(o)[1]), "spawnflags": 0}
        extra = self.NPC_KEYS.get(o.get("key") or "")
        if extra:
            kv.update(extra[1])
        if o.get("mdl") and cls not in ("npc_citizen",):
            kv["model"] = o["mdl"]
        # the weapon picked in Map Creator ("none" = empty-handed); addon weapons need their addon installed
        if o.get("wep"):
            kv["additionalequipment"] = "" if o["wep"] == "none" else o["wep"]
        self.no_grab(o, kv)
        self.entity(cls, kv)
        self.grow(self.pos(o), 64)

    VEHICLE_SCRIPTS = {"prop_vehicle_jeep": "scripts/vehicles/jeep_test.txt", "prop_vehicle_jeep_old": "scripts/vehicles/jeep_test.txt",
                       "prop_vehicle_airboat": "scripts/vehicles/airboat.txt", "prop_vehicle_prisoner_pod": "scripts/vehicles/prisoner_pod.txt"}

    def export_generic(self, o):
        cls = o.get("c")
        if not cls:
            return
        kv = {"targetname": self.tname(o), "origin": vstr(self.pos(o)), "angles": vstr(self.ang(o))}
        if o.get("kind") == "vehicle":
            if o.get("mdl"):
                kv["model"] = o["mdl"]
            # the car's own handling script (addon cars have their own); HL2's as a fallback
            kv["vehiclescript"] = o.get("vscript") or self.VEHICLE_SCRIPTS.get(cls, "scripts/vehicles/prisoner_pod.txt")
        self.no_grab(o, kv)
        self.entity(cls, kv)
        self.grow(self.pos(o), 64)

    def export_zone(self, o, key):
        d = NODES[key]
        zone = d.get("zone")
        half = mul(self.size(o), 0.5)
        # walls only players / NPCs bump into, ladders, dust: just brushes, no trigger
        if zone in ("pclip", "nclip"):
            self.detail.append(self.box_brush(self.pos(o), self.ang(o), half, "tools/toolsplayerclip" if zone == "pclip" else "tools/toolsnpcclip"))
            return
        if zone == "ladder":
            self.world.append(self.box_brush(self.pos(o), self.ang(o), half, "tools/toolsinvisibleladder"))
            return
        if zone == "dust":
            col = self.pcolor(o, "color")
            sz = self.pnum(o, "size")
            self.entity("func_dustmotes", {"Color": self.rgb(col), "SpawnRate": int(self.pnum(o, "amount")), "SizeMin": num(sz), "SizeMax": num(sz * 2),
                                           "Alpha": 255, "DistMax": 1024, "LifetimeMin": 3, "LifetimeMax": 5, "FallSpeed": 0, "StartDisabled": 0},
                        [self.box_brush(self.pos(o), self.ang(o), half, "tools/toolstrigger")])
            return
        brush = self.box_brush(self.pos(o), self.ang(o), half, "tools/toolstrigger")
        who = self.prop(o, "who")
        flags = 2 if who == "npcs" else 1 if who == "players" else 3
        if zone in ("heal", "grav", "hint"):
            flags = 1
        tp = self.teleport_target(o)
        if zone == "teleport":
            tp = self.named_destination(self.prop(o, "target"))
            if not tp:
                self.warn("A Teleport zone's \"Send to\" name doesn't match any object, so it does nothing")
        outs = self.link_outputs(o, "OnStartTouch")
        kv = {"targetname": self.tname(o), "spawnflags": flags, "StartDisabled": 0, "wait": 1}
        cls = "trigger_multiple"
        if tp:
            cls = "trigger_teleport"
            kv["target"] = tp
            kv.pop("wait")
        elif zone == "trigger":
            cls = "trigger_once" if self.pbool(o, "once") else "trigger_multiple"
        elif zone == "hurt":
            cls = "trigger_hurt"
            kv.update(damage=self.pnum(o, "dps"), damagetype=0, damagemodel=0)
        elif zone == "kill":
            cls = "trigger_hurt"
            kv.update(damage=100000, damagetype=0)
        elif zone == "heal":
            cls = "trigger_hurt"
            kv.update(damage=-self.pnum(o, "hps"), damagetype=0)
        elif zone == "push":
            cls = "trigger_push"
            up = self.prop(o, "dir") != "forward"
            a = self.ang(o) if not up else (-90, 0, 0)
            kv.update(pushdir="%s %s 0" % (num(a[0]), num(a[1])), speed=self.pnum(o, "force"))
            if up and flags & 1:
                # Source's trigger_push can't lift a player who's standing still on the ground
                # (known engine bug), so GMCC's Lua launches them, like in Map Creator
                self.extra["jumppads"].append({"p": o.get("p"), "a": o.get("a"), "s": o.get("s"), "speed": self.pnum(o, "force")})
        elif zone == "grav":
            cls = "trigger_gravity"
            kv["gravity"] = self.pnum(o, "gravity")
        elif zone == "hint":
            # shown by GMCC's Lua the whole time you're inside (wraps long text, keeps quotes),
            # the same as in Map Creator. The trigger is still here for its links.
            self.extra["hints"].append({"p": o.get("p"), "a": o.get("a"), "s": o.get("s"), "msg": self.prop(o, "msg") or ""})
        if cls == "trigger_once":
            kv.pop("wait", None)
        self.entity(cls, kv, [brush], outs)

    def export_node(self, o):
        key = self.node_key(o)
        d = NODES.get(key or "")
        if not d:
            self.warn("A node Map Creator knows about but this compiler doesn't (%s) was skipped" % key)
            return
        pos, ang = self.pos(o), self.ang(o)
        self.grow(pos, 64)
        if d.get("class") == "mc_trigger":
            self.export_zone(o, key)
            return
        g = lambda k: self.prop(o, k)
        if key == "spawn":
            self.entity("info_player_start", {"origin": vstr(add(pos, (0, 0, 1))), "angles": "0 %s 0" % num(ang[1])})
            self.spawns += 1
            self.cube_spots.append(add(pos, (0, 0, 64)))
        elif key in ("door", "door_metal"):
            mdl = o.get("mdl") or ("models/props_c17/door01_left.mdl" if key == "door" else "models/props_doors/door03_slotted_left.mdl")
            self.entity("prop_door_rotating", {"targetname": self.tname(o), "model": mdl, "origin": vstr(pos), "angles": vstr(ang), "skin": int(o.get("skin") or 0),
                                               "hardware": 1, "distance": 90, "speed": self.pnum(o, "speed"), "returndelay": 4 if self.pbool(o, "autoclose") else -1,
                                               "spawnflags": 8192 + (2048 if self.pbool(o, "locked") else 0), "opendir": 0, "spawnpos": 0})
            if g("needs"):
                # opens with a collectible (a key): GMCC's Lua checks what you're carrying
                self.extra["keydoors"].append({"name": self.tname(o), "needs": g("needs"), "useup": self.pbool(o, "useup")})
        elif key == "button":
            mdl = o.get("mdl") or "models/maxofs2d/button_02.mdl"
            self.entity("prop_dynamic", {"model": mdl, "origin": vstr(pos), "angles": vstr(ang), "solid": 6})
            brush = self.box_brush(pos, ang, (8, 8, 8), "tools/toolsnodraw")
            self.entity("func_button", {"targetname": self.tname(o), "spawnflags": 1 + 1024, "wait": -1 if self.pbool(o, "once") else 1, "speed": 5, "sounds": 0},
                        [brush], self.link_outputs(o, "OnPressed"))
            if self.teleport_target(o):
                self.warn("Teleport links on buttons only work in Map Creator, not in the compiled map")
        elif key == "light":
            c = self.pcolor(o, "color")
            r = self.pnum(o, "radius")
            self.entity("light", {"targetname": self.tname(o), "origin": vstr(add(pos, (0, 0, 8))), "_light": "%s %d" % (self.rgb(c), round(self.pnum(o, "brightness") * 100)),
                                  "_lightHDR": "-1 -1 -1 1", "_fifty_percent_distance": round(r * 0.4), "_zero_percent_distance": round(r),
                                  "style": 10 if self.pbool(o, "flicker") else 0, "spawnflags": 0 if self.pbool(o, "on") else 1})
        elif key == "sound":
            self.entity("ambient_generic", {"targetname": self.tname(o), "origin": vstr(pos), "message": g("sound"), "health": round(self.pnum(o, "volume") * 10),
                                            "radius": 1250, "pitch": 100, "pitchstart": 100, "spawnflags": 0 if self.pbool(o, "on") else 16})
        elif key == "music":
            # GMCC's Lua plays it (looping) for everyone; this named relay just catches the links from buttons / zones
            self.entity("logic_relay", {"targetname": self.tname(o), "origin": vstr(pos)})
            self.extra["music"].append({"id": self.oid(o), "track": g("custom") or g("track"), "volume": self.pnum(o, "volume") or 0.6,
                                        "loop": self.pbool(o, "loop"), "auto": self.pbool(o, "auto")})
        elif key == "spawner":
            npc = g("npc") or "npc_zombie"
            cls, extra = self.NPC_KEYS.get(npc, (npc, {}))
            if not cls.startswith("npc_"):
                self.warn('The NPC "%s" might not exist outside Map Creator' % npc)
            count = max(1, self.pint(o, "count"))
            # (a bit off the floor: npc_maker won't spawn if its spot starts inside the ground)
            kv = {"targetname": self.tname(o), "origin": vstr(add(pos, (0, 0, 12))), "angles": "0 %s 0" % num(ang[1]), "NPCType": cls, "MaxLiveChildren": count,
                  "spawnflags": 0}
            if self.pbool(o, "auto"):
                kv.update(StartDisabled=0, MaxNPCCount=count, SpawnFrequency=0.3)
            else:
                kv.update(StartDisabled=1, MaxNPCCount=9999, SpawnFrequency=-1)
            self.entity("npc_maker", kv)
        elif key == "random":
            self.entity("logic_case", {"targetname": self.tname(o), "origin": vstr(pos)}, None, self.link_outputs(o, None, numbered=True))
        elif key == "items":
            # GMCC's Lua puts the item down and brings it back after it's taken
            self.extra["items"].append({"p": o.get("p"), "a": o.get("a"), "item": g("item") or "item_healthkit", "respawn": self.pnum(o, "respawn")})
        elif key == "weather":
            self.weather = (g("kind"), self.pnum(o, "amount"))
        elif key == "checkpoint":
            self.extra["checkpoints"].append({"p": o.get("p"), "a": o.get("a"), "r": self.pnum(o, "radius") or 64})
        elif key == "sign":
            self.extra["signs"].append({"p": o.get("p"), "a": o.get("a"), "text": g("text"), "color": self.pcolor(o, "color"),
                                        "size": self.pnum(o, "size") or 0.5, "bg": self.pbool(o, "bg")})
        elif key in ("mirror", "screen"):
            size = self.size(o)
            entry = {"p": o.get("p"), "a": o.get("a"), "s": "[%s]" % vstr(size)}
            if key == "mirror":
                entry["tint"] = self.pcolor(o, "tint")
            else:
                entry["camera"] = g("camera")
            self.extra[key + "s"].append(entry)
            # solid like in Map Creator; the surface itself is drawn by GMCC's Lua
            self.detail.append(self.box_brush(pos, ang, mul(size, 0.5), "tools/toolsnodraw"))
            self.grow(pos, length(size))
        elif key == "camera":
            self.extra["cameras"].append({"p": o.get("p"), "a": o.get("a"), "fov": self.pnum(o, "fov") or 75, "name": o.get("name") or ""})
            self.entity("prop_dynamic", {"model": o.get("mdl") or "models/dav0r/camera.mdl", "origin": vstr(pos), "angles": vstr(ang), "solid": 0})
        elif key in self.LUA_NODES:
            self.export_lua_node(o, key)
        elif key == "sun":
            fwd = angle_vectors(ang)[0]
            self.sun = (fwd, self.pcolor(o, "color"), self.pnum(o, "bright"))
            kv = self.point_kv(o, key)
            kv.update(targetname=self.tname(o), origin=vstr(pos), angles=vstr(vec_angles(mul(fwd, -1))))
            self.entity("env_sun", kv)
        elif d.get("ent"):
            if key == "fog":
                if self.fog:
                    return
                self.fog = True
            kv = self.point_kv(o, key)
            if key != "loadout":
                kv["targetname"] = self.tname(o)  # a named game_player_equip stops equipping on spawn
            kv["origin"] = vstr(pos)
            kv["angles"] = vstr(ang) if not d.get("pitch") else "%s %s 0" % (num(d["pitch"]), num(ang[1]))
            if key == "particle" and g("pcf"):
                self.warn("Particles from a custom .pcf file also need a particle manifest for the map")
            outs = []
            for oname in d.get("outputs") or []:
                outs += self.link_outputs(o, oname, self.pnum(o, "delay") if d.get("outDelay") else 0)
            if key == "counter" and o.get("name"):
                # Compare nodes watching this counter get its number every time it changes
                for c in self.objs:
                    if self.node_key(c) == "compare" and self.prop(c, "counter") == o.get("name"):
                        outs.append(("OutValue", "%s,%s,,0,-1" % (self.tname(c), "SetValueCompare" if self.pbool(c, "auto") else "SetValue")))
            if key == "compare":
                cmp_out = {"eq": "OnEqualTo", "gt": "OnGreaterThan", "lt": "OnLessThan"}.get(g("op"), "OnEqualTo")
                outs += self.link_outputs(o, cmp_out)
                if not any(self.node_key(c) == "counter" and c.get("name") == g("counter") for c in self.objs):
                    self.warn("A Compare node's counter Name doesn't match any Counter")
            self.entity(d["ent"], kv, None, outs)
            if d.get("autoFire") and self.pbool(o, "auto"):
                for name, param in self.inputs_for(o, "fire"):
                    self.auto_outs.append(("OnMapSpawn", "%s,%s,%s,0.5,-1" % (self.tname(o), name, param)))

    # ---------------------------------------------------------- 2.3 nodes run by GMCC's Lua inside the map
    LUA_NODES = ("collect", "weapons", "patrol", "win", "cutscene", "overlay", "colorfx", "daynight", "respawn", "changelevel")

    def export_lua_node(self, o, key):
        """A named logic_relay catches the links (GMCC's Lua sees the input and does the work, like the music node).
        Its own links go on a second relay ("<name>_out") that the Lua fires when it's done."""
        g, n, b = (lambda k: self.prop(o, k)), (lambda k: self.pnum(o, k)), (lambda k: self.pbool(o, k))
        pos = self.pos(o)
        tn = self.tname(o)
        if key == "respawn":
            # Hammer's point_template: ForceSpawn makes fresh copies of the named objects
            names = [self.tname(t) for t in self.named_all(g("name"))]
            if not names:
                self.warn("A Respawn copies node's Name doesn't match any object")
                return
            if len(names) > 16:
                self.warn("A Respawn copies node can only copy 16 objects in the compiled map")
            kv = {"targetname": tn, "origin": vstr(pos), "spawnflags": 3}
            for i, t in enumerate(names[:16]):
                kv["Template%02d" % (i + 1)] = t
            self.entity("point_template", kv)
            return
        if key not in ("collect", "patrol"):
            self.entity("logic_relay", {"targetname": tn, "origin": vstr(pos)})
        if key in ("collect", "cutscene") and self.links(o):
            self.entity("logic_relay", {"targetname": tn + "_out", "origin": vstr(pos)}, None, self.link_outputs(o, "OnTrigger"))
        base = {"id": self.oid(o), "name": tn, "p": o.get("p"), "a": o.get("a")}
        if key == "collect":
            mdl = g("custom") or g("mdl")
            base.update(item=g("item") or "Item", mdl=mdl, color=self.pcolor(o, "color"), spin=b("spin"), goal=n("goal"), respawn=n("respawn"), sound=g("sound"))
            self.extra["collects"].append(base)
        elif key == "weapons":
            base.update(mode=g("mode"), list=re.findall(r"[\w]+", g("weapons")), who=g("who"), auto=b("auto"))
            self.extra["weapons"].append(base)
        elif key == "patrol":
            base.update(pname=o.get("name") or "", next=g("next"), wait=n("wait"), grab=n("grab"), run=b("run"))
            self.extra["patrols"].append(base)
        elif key == "win":
            base.update(msg=g("msg"), sub=g("sub"), color=self.pcolor(o, "color"), after=n("after"))
            self.extra["wins"].append(base)
        elif key == "cutscene":
            look = self.named_all(g("look"))
            base.update(hold=n("hold"), look=look[0].get("p") if look else None, freeze=b("freeze"), who=g("who"))
            self.extra["cuts"].append(base)
        elif key == "overlay":
            pic, mat = g("pic"), ""
            if pic and "/" not in pic:
                info = self.image_info("mapcreator/images/" + pic)
                if info:
                    self.images_used["mapcreator/images/" + pic] = info
                    mat = info["mat"]
                else:
                    self.warn('A Jumpscare picture ("%s") isn\'t in your Assets pictures, so it was left out' % pic)
            elif pic:
                mat = pic
            base.update(mat=mat, text=g("text"), color=self.pcolor(o, "color"), sound=g("sound"), secs=n("secs"), shake=b("shake"), who=g("who"))
            self.extra["overlays"].append(base)
        elif key == "colorfx":
            base.update(bright=n("bright"), contrast=n("contrast"), colour=n("colour"), tint=self.pcolor(o, "tint"), on=b("on"))
            self.extra["colorfx"].append(base)
        elif key == "changelevel":
            save = re.sub(r"[^a-z0-9_\-]", "_", (g("save") or "").lower())[:48]
            mp = re.sub(r"[^A-Za-z0-9_\-]", "", g("map") or "") or save
            if not mp:
                self.warn("A Change level node has no map name, so it does nothing")
            base.update(map=mp, arrive=g("arrive"), keep=b("keep"), fade=b("fade"))
            self.extra["levels"].append(base)
        elif key == "daynight":
            if self.extra["daynight"]:
                return
            base.update(minutes=n("minutes"), start=n("start"), on=b("on"))
            self.extra["daynight"].append(base)
            self.warn("Day / night in the compiled map: the sky changes and the map's light dims at night, but shadows stay where the baked sun put them")

    # ---------------------------------------------------------- dupes + constraints (rebuilt by Lua in the map)
    def plan_constraints(self):
        dupe_ids = {self.oid(o) for o in self.objs if o.get("kind") == "dupe" and o.get("dupe")}
        skipped = 0
        for c in self.save.get("constraints") or []:
            if not isinstance(c, dict):
                continue
            try:
                ids = [int(c.get("id1") or 0), int(c.get("id2") or 0)]
            except (TypeError, ValueError):
                continue
            ends = [None if i == 0 else self.by_id.get(i) for i in ids]
            if any(i != 0 and e is None for i, e in zip(ids, ends)) or ids[0] == ids[1]:
                skipped += 1
                continue
            moving = any(e is not None and e.get("frozen") is False for e in ends)
            to_dupe = any(i in dupe_ids for i in ids)
            # two anchored things welded together just stay put anyway
            if not (moving or to_dupe):
                # ...but you can see a rope, so make it a real Hammer rope (no Lua needed)
                if c.get("type") in ("rope", "elastic", "slider"):
                    self.static_rope(ends, c)
                continue
            for i, e in zip(ids, ends):
                if e is not None and i not in dupe_ids:
                    if e.get("kind") in ("part", "prop") or e.get("c") == "mc_block":
                        self.phys_ids.add(i)
                    else:
                        self.targets.add(i)
            self.lua_cons.append({k: c.get(k) for k in ("type", "id1", "id2", "lp1", "lp2")})
        if skipped:
            self.warn("Some constraints pointed at things that aren't in the save anymore, so they were skipped")

    def static_rope(self, ends, c):
        pts = []
        for e, lp in zip(ends, (c.get("lp1"), c.get("lp2"))):
            lp = parse3(lp)
            pts.append(lp if e is None else to_world(self.pos(e), self.ang(e), lp))
        n = "mc_rope_%d" % self.nid()
        mat = "cable/rope.vmt" if c.get("type") == "rope" else "cable/cable2.vmt"
        self.entity("keyframe_rope", {"targetname": n + "_b", "origin": vstr(pts[1]), "Slack": 0, "Type": 0, "Subdiv": 2, "Width": 1.5,
                                      "TextureScale": 1, "Collide": 0, "RopeMaterial": mat, "MoveSpeed": 64})
        self.entity("move_rope", {"targetname": n + "_a", "origin": vstr(pts[0]), "NextKey": n + "_b", "Slack": 0, "Type": 0, "Subdiv": 2,
                                  "Width": 1.5, "TextureScale": 1, "Collide": 0, "RopeMaterial": mat, "MoveSpeed": 64, "PositionInterpolator": 2})

    def finish_lua(self):
        # (always on: a map reached with a Change level node hands back the weapons, health and items people carried)
        held = set(self.phys_ids) | {d["id"] for d in self.lua_dupes}
        freeze, unfreeze = [], []
        for i in sorted(held):
            o = self.by_id.get(i)
            (unfreeze if o is not None and o.get("frozen") is False else freeze).append(i)
        self.lua = {"dupes": self.lua_dupes, "constraints": self.lua_cons, "freeze": freeze, "unfreeze": unfreeze}
        self.lua.update(self.extra)
        self.lua["nograb"] = sorted(self.nograb)
        # where named things are ("Arrive at" on a Change level node in the map before this one)
        self.lua["arrives"] = {o["name"]: [round(self.pos(o)[0]), round(self.pos(o)[1]), round(self.pos(o)[2]), round(self.ang(o)[1])]
                               for o in self.objs if o.get("name") and isinstance(o.get("name"), str)}
        x = self.extra
        self.lua["client"] = bool(x["signs"] or x["mirrors"] or x["screens"] or x["music"] or x["hints"] or x["collects"] or x["wins"] or x["overlays"]
                                  or x["colorfx"] or x["daynight"] or x["keydoors"] or x["retex"])
        self.lua["dark"] = float((self.save.get("sky") or {}).get("dark") or 0)
        if self.extra["screens"] and not self.extra["cameras"]:
            self.warn("A Screen has no Security camera to show")
        mapname = self.opts.get("map") or "map"
        self.entity("lua_run", {"targetname": "gmcc_lua", "origin": "0 0 0", "Code": lua_runtime.loader(mapname)})
        self.auto_outs.append(("OnMapSpawn", "gmcc_lua,RunCode,,1,-1"))

    def resolve_name(self, name):
        if not name:
            return ""
        for o in self.objs:
            if o.get("name") == name:
                self.targets.add(self.oid(o))
                return self.tname(o)
        return ""

    def point_kv(self, o, key):
        g, n, b, col = (lambda k: self.prop(o, k)), (lambda k: self.pnum(o, k)), (lambda k: self.pbool(o, k)), (lambda k: self.rgb(self.pcolor(o, k)))
        b01 = lambda k: 1 if b(k) else 0
        if key == "dest":
            return {}
        if key == "loadout":
            return {w: 1 for w in re.findall(r"[\w]+", g("weapons"))}
        if key == "spotlight":
            return {"spotlightlength": n("length"), "spotlightwidth": n("width"), "rendercolor": col("color"), "renderamt": 255, "HDRColorScale": 1, "spawnflags": b01("on")}
        if key == "projected":
            c = self.pcolor(o, "color")
            return {"lightcolor": "%d %d %d %d" % (c[0], c[1], c[2], n("bright")), "lightfov": n("fov"), "farz": n("dist"), "nearz": 4, "enableshadows": 1,
                    "texturename": "effects/flashlight001", "spawnflags": b01("on")}
        if key == "glow":
            return {"model": "sprites/glow01.spr", "scale": n("scale"), "rendercolor": col("color"), "renderamt": 255, "rendermode": 9, "GlowProxySize": 2, "spawnflags": b01("on")}
        if key == "fire":
            return {"firesize": n("size"), "fireattack": 2, "health": 30, "damagescale": 1 if b("hurt") else 0, "firetype": 0,
                    "spawnflags": 1 + (4 if b("on") else 0) + (0 if b("smoke") else 2)}
        if key == "smoke":
            return {"InitialState": b01("on"), "BaseSpread": 20, "SpreadSpeed": 15, "Speed": 40, "StartSize": n("start"), "EndSize": n("endsize"), "Rate": n("rate"),
                    "JetLength": n("height"), "SmokeMaterial": "particle/SmokeStack.vmt", "rendercolor": col("color"), "renderamt": 255, "twist": 0, "WindAngle": 0, "WindSpeed": 0}
        if key == "steam":
            return {"InitialState": b01("on"), "type": b01("heat"), "SpreadSpeed": 15, "Speed": 120, "StartSize": 10, "EndSize": n("size"), "Rate": 26,
                    "JetLength": n("len"), "rendercolor": col("color"), "renderamt": 255}
        if key == "sparks":
            return {"MaxDelay": n("delay"), "Magnitude": g("mag"), "TrailLength": 2, "spawnflags": (64 if b("on") else 0) + 128 + (256 if b("silent") else 0)}
        if key == "explosion":
            return {"iMagnitude": n("power"), "iRadiusOverride": n("radius"), "spawnflags": 2 + (0 if b("hurt") else 1)}
        if key == "physblast":
            return {"magnitude": n("power"), "radius": n("radius"), "spawnflags": 0 if b("hurt") else 1}
        if key == "shake":
            return {"amplitude": n("amp"), "radius": n("radius"), "duration": n("dur"), "frequency": 40, "spawnflags": b01("global")}
        if key == "fade":
            return {"duration": n("dur"), "holdtime": n("hold"), "rendercolor": col("color"), "renderamt": 255, "spawnflags": b01("fadein")}
        if key == "laser":
            return {"LaserTarget": self.resolve_name(g("target")), "rendercolor": col("color"), "renderamt": 255, "width": n("width"), "NoiseAmplitude": 0,
                    "texture": "sprites/laserbeam.spr", "TextureScroll": 35, "damage": n("dps"), "dissolvetype": -1, "spawnflags": b01("on")}
        if key == "gibs":
            return {"shootmodel": g("mdl"), "m_iGibs": n("count"), "delay": 0, "m_flVelocity": n("speed"), "m_flVariance": 0.3, "m_flGibLife": 5,
                    "gibangles": "0 0 0", "shootsounds": -1, "simulation": 1, "spawnflags": 0}
        if key == "fog":
            return {"fogenable": 1, "fogcolor": col("color"), "fogcolor2": col("color"), "fogstart": n("start"), "fogend": n("endd"),
                    "fogmaxdensity": n("density"), "fogblend": 0, "spawnflags": 1}
        if key == "particle":
            return {"effect_name": g("custom") or g("effect"), "start_active": b01("on")}
        if key == "text":
            return {"message": g("msg"), "x": -1, "y": n("y"), "effect": 0, "color": col("color"), "color2": "255 255 255", "fadein": 0.4, "fadeout": 0.6,
                    "holdtime": n("hold"), "fxtime": 0.25, "channel": 1, "spawnflags": 1}
        if key == "timer":
            return {"RefireTime": n("every"), "StartDisabled": 0 if b("on") else 1, "UseRandomTime": 0}
        if key == "relay":
            return {}
        if key == "counter":
            return {"max": n("max"), "min": 0, "startvalue": 0}
        if key == "auto":
            return {"spawnflags": 1}
        if key in ("charger_health", "charger_suit"):
            return {}
        named = lambda k: self.resolve_name(g(k)) or g(k)
        if key == "npc_action":
            return {"m_iszEntity": named("npc"), "m_flRadius": 4096, "m_fMoveTo": g("move") or "1", "m_iszPlay": g("anim"), "m_bLoopActionSequence": 0,
                    "spawnflags": 4 + (32 if b("nostop") else 0)}
        if key == "npc_rel":
            return {"subject": named("subject"), "target": named("target") if g("target") != "player" else "player", "disposition": g("feel") or "1",
                    "rank": 99, "radius": 0, "StartActive": b01("auto"), "Reciprocal": b01("both")}
        if key == "gate":
            return {"InitialValue": b01("open")}
        if key == "compare":
            return {"InitialValue": 0, "CompareValue": n("value")}
        if key == "beam":
            tgt = self.resolve_name(g("target"))
            if not tgt:
                self.warn("An Electric beam's \"To\" name doesn't match any object")
            return {"LightningStart": self.tname(o), "LightningEnd": tgt, "rendercolor": col("color"), "renderamt": 255, "BoltWidth": n("width"),
                    "NoiseAmplitude": n("noise"), "texture": "sprites/laserbeam.spr", "TextureScroll": 35, "framerate": 0, "life": 0, "StrikeTime": 0,
                    "damage": n("dps"), "Radius": 256, "spawnflags": b01("on") + 2}
        if key == "wind":
            mx = n("max")
            return {"minwind": n("min"), "maxwind": mx, "mingust": mx if b("gusts") else 0, "maxgust": mx * 1.6 if b("gusts") else 0,
                    "mingustdelay": 10, "maxgustdelay": 20, "gustduration": 5, "gustdirchange": 20}
        if key == "splash":
            return {"scale": n("scale"), "spawnflags": 0}
        if key == "sun":
            return {"use_angles": 1, "rendercolor": col("color"), "overlaycolor": col("color"), "size": n("size"), "overlaysize": n("size") * 2,
                    "material": "sprites/light_glow02_add_noz", "overlaymaterial": "sprites/light_glow02_add_noz", "HDRColorScale": 1}
        if key == "ammo_crate":
            return {"AmmoType": g("ammo") or "1"}
        if key == "canister":
            # launched from inside the map (from the skybox it used to crash into the sky): the height is
            # worked out once the size of the map is known (see build)
            self.canisters.append((self.pos(o), self.ang(o)[1]))
            return {"HeadcrabType": g("crab") or "0", "HeadcrabCount": n("count"), "FlightSpeed": 3000, "FlightTime": 3, "StartingHeight": "__CANH_%d__" % (len(self.canisters) - 1),
                    "Damage": n("dmg"), "DamageRadius": 300, "SmokeLifetime": 15, "spawnflags": 0}
        return {}

    # ---------------------------------------------------------- the whole map
    def export_obj(self, o):
        c, kind = o.get("c"), o.get("kind", "prop")
        if c == "mc_block" or kind == "part":
            self.export_part(o)
        elif c == "mc_water" or kind == "water":
            self.export_water(o)
        elif c == "mc_terrain" or kind == "terrain":
            self.export_terrain(o)
        elif kind == "node":
            self.export_node(o)
        elif kind == "prop":
            self.export_prop(o)
        elif kind == "npc":
            self.export_npc(o)
        elif kind == "ragdoll":
            # made by GMCC's Lua (a ragdoll's position is its middle bone, which Hammer can't place)
            if o.get("mdl") or o.get("key"):
                self.extra["ragdolls"].append({"p": o.get("p"), "a": o.get("a"), "mdl": o.get("mdl") or o.get("key"), "frozen": o.get("frozen") is not False,
                                               "col": o.get("col"), "mat": o.get("mat") or "", "skin": o.get("skin") or 0,
                                               "pose": o.get("pose"), "bg": o.get("bg")})
                self.grow(self.pos(o), 96)
        elif kind == "pmnpc":
            key = o.get("key") or ""
            mdl = key[2:] if key[1:2] == "|" else o.get("mdl")
            if mdl:
                self.extra["npcs"].append({"p": o.get("p"), "a": o.get("a"), "mdl": mdl, "enemy": key.startswith("e|"), "wep": o.get("wep") or ""})
                self.grow(self.pos(o), 64)
        elif kind == "dupe":
            if o.get("dupe"):
                self.lua_dupes.append({"id": self.oid(o), "p": o.get("p"), "a": o.get("a"), "dupe": o["dupe"], "col": o.get("col"), "mat": o.get("mat") or ""})
                if o.get("nophys"):
                    self.nograb.add(self.oid(o))
                self.grow(self.pos(o), 128)
            else:
                self.warn("A pasted entity had no dupe data and was skipped")
        else:
            self.export_generic(o)

    def read_nav(self):
        """Toolbox > Navmesh: GMCC's Lua rebuilds it when the map loads (so nextbots + NPCs can walk),
        and Half-Life 2 NPCs get AI nodes (info_node) on it. Cubemaps go on it too."""
        nav = self.save.get("nav") or {}
        try:
            cell = float(nav.get("cell") or 64)
            raw = [(int(t[0]), int(t[1]), float(t[2])) for t in nav.get("list") or [] if isinstance(t, (list, tuple)) and len(t) >= 3]
        except (TypeError, ValueError):
            raw = []
        # AI nodes placed in Toolbox > Navmesh (ground + air) win over the automatic ones
        ai = self.save.get("ainodes") or {}

        def pts(lst):
            out = []
            for t in lst or []:
                try:
                    out.append((float(t[0]), float(t[1]), float(t[2])))
                except (TypeError, ValueError, IndexError):
                    pass
            return out
        ground, air = pts(ai.get("g")), pts(ai.get("a"))
        nid = 0
        for p in ground[:1500]:
            nid += 1
            self.entity("info_node", {"origin": vstr(p), "nodeid": nid})
        for p in air[:1500]:
            nid += 1
            self.entity("info_node_air", {"origin": vstr(p), "nodeid": nid, "nodeheight": 0})
        if not raw:
            for p in self.cube_spots[:8]:
                self.entity("env_cubemap", {"origin": vstr(p), "cubemapsize": 0})
            return
        self.extra["nav"] = [{"cell": cell, "list": [[x, y, round(z)] for x, y, z in raw]}]
        mids = [((x + 0.5) * cell, (y + 0.5) * cell, z) for x, y, z in raw]
        # AI nodes: about one every 160 units (only if none were placed by hand)
        seen, nodes = set(), (10 ** 9 if ground else nid)
        for p in mids if not ground else []:
            k = (math.floor(p[0] / 160), math.floor(p[1] / 160), math.floor(p[2] / 64))
            if k in seen:
                continue
            seen.add(k)
            nodes += 1
            if nodes > 1000:
                self.warn("Lots of navmesh: only the first 1000 AI nodes were placed")
                break
            self.entity("info_node", {"origin": vstr(add(p, (0, 0, 8))), "nodeid": nodes})
        # cubemaps (shiny surfaces reflect the room they're in): one every ~768 units, at eye height
        seen, cubes = set(), list(self.cube_spots[:8])
        for p in mids:
            k = (math.floor(p[0] / 768), math.floor(p[1] / 768), math.floor(p[2] / 256))
            if k not in seen:
                seen.add(k)
                cubes.append(add(p, (0, 0, 64)))
        for p in cubes[:32]:
            self.entity("env_cubemap", {"origin": vstr(p), "cubemapsize": 0})

    def skyname(self):
        """The skybox texture picked in Map Creator (Toolbox > Sky), or the painted sky."""
        tex = str((self.save.get("sky") or {}).get("skytex") or "")
        return tex if re.fullmatch(r"[A-Za-z0-9_\-]{1,64}", tex) else "painted"

    def in_sky_area(self, o, p):
        l = sub(p, o)
        return all(SKY_MINS[i] <= l[i] <= SKY_MAXS[i] for i in range(3))

    def main_box(self):
        """The map's sealed box (same margins as the sky walls below)."""
        if self.mins[0] == math.inf:
            return None
        return ((self.mins[0] - 512 - 16, self.mins[1] - 512 - 16, self.mins[2] - 256 - 16),
                (self.maxs[0] + 512 + 16, self.maxs[1] + 512 + 16, self.maxs[2] + 1024 + 16))

    NAME_PROPS = {"laser": ("target",), "beam": ("target",), "npc_action": ("npc",), "npc_rel": ("subject", "target"), "respawn": ("name",)}

    def build(self):
        # first pass: which things are link / laser targets (they must stay entities)
        for o in self.objs:
            for l in self.links(o):
                if self.find(l.get("id")):
                    self.targets.add(int(l.get("id")))
            # things other nodes point at by Name must stay real entities (not func_detail)
            for k in self.NAME_PROPS.get(self.node_key(o) or "", ()):
                want = self.prop(o, k)
                for t in self.objs:
                    if want and t.get("name") == want:
                        self.targets.add(self.oid(t))
        self.plan_constraints()
        # 3D skybox: things in the skybox area are built in their own sealed room with a sky_camera
        sky3d = self.save.get("sky3d") or {}
        sky_o = parse3(sky3d.get("origin")) if sky3d.get("on") and sky3d.get("origin") is not None else None
        sky_objs, main_objs = [], []
        for o in self.objs:
            if sky_o and self.in_sky_area(sky_o, self.pos(o)):
                sky_objs.append(o)
            else:
                main_objs.append(o)
        count = 0
        for o in main_objs:
            count += 1
            self.export_obj(o)
        self.sky_room = None
        if sky_objs:
            # the skybox area must stay clear of the map (and its sky walls)
            mn, mx = add(sky_o, SKY_MINS), add(sky_o, SKY_MAXS)
            M = self.main_box()
            if M and mn[0] < M[1][0] + 32 and mx[0] > M[0][0] - 32 and mn[1] < M[1][1] + 32 and mx[1] > M[0][1] - 32 \
                    and mn[2] < M[1][2] + 32 and mx[2] > M[0][2] - 32:
                self.warn("The 3D skybox area is too close to your map, so it was skipped. Move it (Toolbox > Sky > Put the skybox area here) somewhere further away")
            elif any(abs(v) > 15900 for v in mn + mx):
                self.warn("The 3D skybox area is too close to the edge of the world, so it was skipped. Move it closer to the middle")
            else:
                # build it with its own bounds (so the map's sky walls don't swallow it)
                keep = (list(self.mins), list(self.maxs), self.biggest_floor, self.spawns)
                for o in sky_objs:
                    count += 1
                    self.export_obj(o)
                self.mins, self.maxs, self.biggest_floor, self.spawns = keep
                self.sky_room = (mn, mx)
                self.entity("sky_camera", {"origin": vstr(sky_o), "angles": "0 0 0", "scale": SKY_SCALE, "fogenable": 0, "use_angles": 0})
        self.read_nav()
        self.finish_lua()
        if count == 0 or self.mins[0] == math.inf:
            raise ExportError("This save is empty, so there's nothing to compile.")

        base = self.opts.get("base")
        has = (lambda cls: bool(base) and ('"classname" "%s"' % cls) in base)
        # somewhere to spawn
        if self.spawns == 0 and has("info_player_start"):
            pass
        elif self.spawns == 0:
            p = self.biggest_floor[1] if self.biggest_floor else ((self.mins[0] + self.maxs[0]) / 2, (self.mins[1] + self.maxs[1]) / 2, self.maxs[2])
            self.entity("info_player_start", {"origin": vstr(add(p, (0, 0, 16))), "angles": "0 0 0"})
            self.warn("No Spawn point node, so players spawn in the middle of the biggest floor")

        if self.detail:
            self.entity("func_detail", {}, self.detail)
        if self.auto_outs:
            self.entity("logic_auto", {"origin": "0 0 0", "spawnflags": 1}, None, self.auto_outs)

        # sky box around everything (seals the map: no leaks)
        M = 16000
        mins = [max(self.mins[0] - 512, -M), max(self.mins[1] - 512, -M), max(self.mins[2] - 256, -M)]
        maxs = [min(self.maxs[0] + 512, M), min(self.maxs[1] + 512, M), min(self.maxs[2] + 1024, M)]
        # headcrab canisters start inside the sky box, just under the top, back along the way they fly in
        for i, (cp, yaw) in enumerate(self.canisters):
            back = (math.cos(math.radians(yaw)) * -0.5, math.sin(math.radians(yaw)) * -0.5)  # 60 degrees: 0.5 sideways per 1 along
            h = maxs[2] - 96 - cp[2]
            for ax in (0, 1):
                if abs(back[ax]) > 1e-6:
                    edge = (maxs[ax] - 64 - cp[ax]) if back[ax] > 0 else (cp[ax] - mins[ax] - 64)
                    h = min(h, edge / abs(back[ax]) * 0.866)
            h = int(max(64, min(4000, h)))
            self.ents = [e.replace('"__CANH_%d__"' % i, '"%d"' % h) for e in self.ents]
        if self.opts.get("ground"):
            self.world.append(self.aabb((mins[0], mins[1], self.mins[2] - 64), (maxs[0], maxs[1], self.mins[2] - 32),
                                        {"top": "nature/grassfloor002a", "bottom": "tools/toolsnodraw", "sides": "tools/toolsnodraw"}))
        T, SKY = 16, "tools/toolsskybox"
        a = self.aabb
        if not base:
            # (a remix keeps the original map's own sky + walls)
            self.world.append(a((mins[0] - T, mins[1] - T, maxs[2]), (maxs[0] + T, maxs[1] + T, maxs[2] + T), SKY))
            self.world.append(a((mins[0] - T, mins[1] - T, mins[2] - T), (maxs[0] + T, maxs[1] + T, mins[2]), SKY))
            self.world.append(a((mins[0] - T, mins[1] - T, mins[2]), (mins[0], maxs[1] + T, maxs[2]), SKY))
            self.world.append(a((maxs[0], mins[1] - T, mins[2]), (maxs[0] + T, maxs[1] + T, maxs[2]), SKY))
            self.world.append(a((mins[0], mins[1] - T, mins[2]), (maxs[0], mins[1], maxs[2]), SKY))
            self.world.append(a((mins[0], maxs[1], mins[2]), (maxs[0], maxs[1] + T, maxs[2]), SKY))
        # the 3D skybox room gets its own sky walls
        if self.sky_room:
            smn, smx = self.sky_room
            self.world.append(a((smn[0] - T, smn[1] - T, smx[2]), (smx[0] + T, smx[1] + T, smx[2] + T), SKY))
            self.world.append(a((smn[0] - T, smn[1] - T, smn[2] - T), (smx[0] + T, smx[1] + T, smn[2]), SKY))
            self.world.append(a((smn[0] - T, smn[1] - T, smn[2]), (smn[0], smx[1] + T, smx[2]), SKY))
            self.world.append(a((smx[0], smn[1] - T, smn[2]), (smx[0] + T, smx[1] + T, smx[2]), SKY))
            self.world.append(a((smn[0], smn[1] - T, smn[2]), (smx[0], smn[1], smx[2]), SKY))
            self.world.append(a((smn[0], smx[1], smn[2]), (smx[0], smx[1] + T, smx[2]), SKY))
        # falling off the bottom kills you
        if not base:
          self.entity("trigger_hurt", {"spawnflags": 3, "damage": 100000, "damagetype": 0},
                    [a(tuple(mins), (maxs[0], maxs[1], mins[2] + 48), "tools/toolstrigger")])
        # rain / snow fills the whole map
        if self.weather:
            kind, amount = self.weather
            self.entity("func_precipitation", {"preciptype": 1 if kind == "snow" else 0, "renderamt": max(5, min(100, int(amount))), "rendercolor": "100 100 100"},
                        [a((mins[0] + 1, mins[1] + 1, mins[2] + 50), (maxs[0] - 1, maxs[1] - 1, maxs[2] - 1), "tools/toolstrigger")])

        # sun + sky colours (a Sun node sets where the sun is; Toolbox > Sky > Darkness dims it all)
        sky = self.save.get("sky") or {}
        try:
            dark = max(0.0, min(1.0, float(sky.get("dark") or 0)))
        except (TypeError, ValueError):
            dark = 0.0
        k = 1 - 0.92 * dark
        sun_rgb, sun_b, pk, yaw, sun_n = (255, 250, 235), 320, -50, 35, "0.4 0.4 0.8"
        if self.sun:
            fwd, sc, sb = self.sun
            pe, yaw, _ = vec_angles(mul(fwd, -1))
            pk = -pe
            sun_rgb, sun_b = sc, sb * 107
            sun_n = vstr(mul(fwd, 1 / (length(fwd) or 1)))
            if fwd[2] <= 0:
                self.warn("The Sun node points down, so the sunlight comes from below the ground")
        if not has("light_environment"):
          self.entity("light_environment", {"origin": vstr((0, 0, maxs[2] - 64)), "angles": "%s %s 0" % (num(pk), num(yaw)), "pitch": num(pk),
                                          "_light": "%d %d %d %d" % (sun_rgb[0], sun_rgb[1], sun_rgb[2], round(sun_b * k)),
                                          "_ambient": "140 160 190 %d" % round(90 * k), "_lightHDR": "-1 -1 -1 1", "_ambientHDR": "-1 -1 -1 1"})
        v3 = lambda k, d: vstr(parse3(sky.get(k))) if sky.get(k) is not None else d
        if not has("env_skypaint"):
          self.entity("env_skypaint", {"origin": vstr((0, 0, maxs[2] - 96)), "topcolor": v3("top", "0.2 0.5 1"), "bottomcolor": v3("bottom", "0.8 1 1"),
                                     "suncolor": v3("sun", "0.2 0.1 0"), "duskcolor": v3("dusk", "1 0.2 0"), "duskintensity": num(sky.get("duskI", 1)),
                                     "duskscale": 1, "sunsize": num(sky.get("sunSize", 2)), "sunnormal": sun_n, "fadebias": 1, "hdrscale": 0.66,
                                     "drawstars": 1 if sky.get("stars") else 0, "starlayers": 2, "starscale": 0.5, "starfade": 1.5, "starspeed": 0.01,
                                     "startexture": "skybox/starfield"})

        if base:
            self.warn("Remix: your build was added to the original map. If the compile says LEAK, something you built sticks out of the original map's sky")
            return merge_vmf(base, "".join(self.world), "".join(self.ents)), count
        vmf = ('versioninfo\n{\n\t"editorversion" "400"\n\t"editorbuild" "8000"\n\t"mapversion" "1"\n\t"formatversion" "100"\n\t"prefab" "0"\n}\n'
               "visgroups\n{\n}\nviewsettings\n{\n}\n"
               'world\n{\n\t"id" "1"\n\t"mapversion" "1"\n\t"classname" "worldspawn"\n\t"skyname" "%s"\n' % self.skyname() + '\t"maxpropscreenwidth" "-1"\n'
               '\t"comment" "Made with Garry\'s Map Creator + GMCC"\n'
               + "".join(self.world) + "}\n" + "".join(self.ents)
               + 'cameras\n{\n\t"activecamera" "-1"\n}\ncordon\n{\n\t"mins" "(-1024 -1024 -1024)"\n\t"maxs" "(1024 1024 1024)"\n\t"active" "0"\n}\n')
        return vmf, count


def load_save(path):
    with open(path, "r", encoding="utf-8", errors="replace") as fh:
        data = json.load(fh)
    if not isinstance(data, dict) or "objects" not in data:
        raise ExportError("That file isn't a Map Creator save.")
    return data


def merge_vmf(base, world, ents):
    """Remix: put our brushes into the original map's world, and our entities after it.
    Our ids are moved past the original's so nothing clashes."""
    ids = [int(x) for x in re.findall(r'"id"\s+"(\d+)"', base)]
    off = (max(ids) + 1) if ids else 1000000
    shift = lambda t: re.sub(r'("id"\s+")(\d+)(")', lambda m: m.group(1) + str(int(m.group(2)) + off) + m.group(3), t)
    m = re.search(r'(?mi)^\s*world\s*$', base) or re.search(r'(?i)\bworld\s*\{', base)
    if not m:
        raise ExportError("The original map's VMF has no world in it.")
    i = base.index("{", m.start())
    depth, j, quoted = 0, i, False
    while j < len(base):
        c = base[j]
        if c == '"':
            quoted = not quoted
        elif not quoted:
            if c == "{":
                depth += 1
            elif c == "}":
                depth -= 1
                if depth == 0:
                    break
        j += 1
    if depth != 0:
        raise ExportError("The original map's VMF looks broken (its world never ends).")
    return base[:j] + shift(world) + base[j:].rstrip() + "\n" + shift(ents)


def build_vmf(save, ground=False, image_info=None, mapname="map", base_text=None):
    """Returns (vmf_text, object_count, warnings, images_used, lua_data or None).
    base_text = the original map's VMF for remixes (your build goes into it)."""
    b = Builder(save, {"ground": ground, "map": mapname, "base": base_text}, image_info)
    vmf, count = b.build()
    warns = [("%s  (x%d)" % (m, n)) if n > 1 else m for m, n in b.warns.items()]
    return vmf, count, warns, b.images_used, b.lua
