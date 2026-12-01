"""Everything the window can ask for. Every method returns plain JSON-able data."""
import base64
import glob
import io
import os
import re
import shutil
import sys
import threading
import time
import traceback

from PIL import Image, ImageDraw, ImageFont

from . import gmod, vmf, vtf

VERSION = "1.7.2"
HERE = os.path.dirname(os.path.abspath(__file__))


def _data_url(img, fmt="PNG"):
    buf = io.BytesIO()
    img.save(buf, fmt)
    return "data:image/%s;base64,%s" % (fmt.lower(), base64.b64encode(buf.getvalue()).decode())


def _font(size, bold=True):
    for name in (("tahomabd.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf") if bold else ("tahoma.ttf", "arial.ttf", "DejaVuSans.ttf")):
        for d in (os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts"), "/usr/share/fonts/truetype/dejavu"):
            p = os.path.join(d, name)
            if os.path.isfile(p):
                return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def make_square_icon(src, size=256):
    """Crops a picture to a square from the middle and resizes it for a map icon."""
    im = Image.open(src).convert("RGB")
    s = min(im.width, im.height)
    im = im.crop(((im.width - s) // 2, (im.height - s) // 2, (im.width - s) // 2 + s, (im.height - s) // 2 + s))
    return im.resize((size, size), Image.LANCZOS)


def make_auto_icon(mapname, size=256):
    """A map icon in the GMC look, for maps without a picture."""
    im = Image.new("RGB", (size, size))
    d = ImageDraw.Draw(im)
    for y in range(size):
        k = y / (size - 1)
        d.line([(0, y), (size, y)], fill=(int(0 + 61 * k), int(84 + 65 * k), int(227 + 28 * k)))
    # ground strip
    d.rectangle([0, int(size * 0.72), size, size], fill=(86, 140, 60))
    d.rectangle([0, int(size * 0.72), size, int(size * 0.72) + 4], fill=(120, 175, 80))
    try:
        g = Image.open(os.path.join(HERE, "web", "img", "g.png")).convert("RGBA").resize((size // 3, size // 3), Image.LANCZOS)
        im.paste(g, (size // 2 - g.width // 2, int(size * 0.14)), g)
    except OSError:
        pass
    label = re.sub(r"^mc_", "", mapname).replace("_", " ").strip() or mapname
    f = _font(max(14, int(size * 0.11)))
    while d.textlength(label, font=f) > size - 20 and f.size > 10:
        f = _font(f.size - 2)
    w = d.textlength(label, font=f)
    x, y = (size - w) / 2, int(size * 0.55)
    d.text((x + 2, y + 2), label, font=f, fill=(0, 0, 0))
    d.text((x, y), label, font=f, fill=(255, 255, 255))
    return im


class Api:
    def __init__(self, fake_tools=False):
        self._cfg = gmod.load_config()
        if not gmod.normalize_gmod(self._cfg.get("gmod", "")):
            self._cfg["gmod"] = gmod.find_gmod()
            gmod.save_config(self._cfg)
        self._window = None
        self._fake = fake_tools
        self._job = None
        self._lock = threading.Lock()

    # ------------------------------------------------------------ state
    def _gm(self): return gmod.normalize_gmod(self._cfg.get("gmod", ""))

    def state(self):
        gm = self._gm()
        tools = gmod.tools_dir(gm, self._cfg.get("tools", "")) if gm else ""
        problem = "" if self._fake else gmod.tools_problem(gm, self._cfg.get("tools", ""))
        saves = gmod.list_saves(gm) if gm else []
        maps = []
        for name, m in sorted(self._cfg.get("maps", {}).items(), key=lambda kv: -kv[1].get("compiled", 0)):
            bsp = os.path.join(gmod.maps_dir(gm), name + ".bsp") if gm else ""
            save = next((s for s in saves if s["name"] == m.get("save")), None)
            if not gm or not os.path.isfile(bsp):
                status = "missing"
            elif not save:
                status = "nosave"
            elif save["mtime"] > m.get("save_mtime", 0) + 1:
                status = "changed"
            else:
                status = "ok"
            icon = ""
            tp = gmod.thumb_path(gm, name) if gm else ""
            if tp and os.path.isfile(tp):
                try:
                    icon = _data_url(Image.open(tp).convert("RGB").resize((96, 96), Image.LANCZOS))
                except OSError:
                    pass
            maps.append({"map": name, "save": m.get("save"), "compiled": m.get("compiled", 0), "quality": m.get("quality", "normal"),
                         "ground": m.get("ground", False), "status": status, "icon": icon, "warnings": m.get("warnings", []), "needs": m.get("needs", []),
                         "workshopId": m.get("workshop_id")})
        for s in saves:
            s["compiledAs"] = [m["map"] for m in maps if m["save"] == s["name"]]
        return {"version": VERSION, "gmod": gm, "tools": (bool(tools) and not problem) or self._fake, "toolsProblem": problem,
                "platform": gmod.PLATFORM, "toolsDir": self._cfg.get("tools", ""), "saves": saves, "maps": maps,
                "hardy": self._cfg.get("hardy", True), "dark": self._cfg.get("dark", False), "busy": bool(self._job and not self._job.get("done"))}

    def set_pref(self, key, value):
        if key in ("hardy", "dark"):
            self._cfg[key] = bool(value)
            gmod.save_config(self._cfg)
        return True

    # ------------------------------------------------------------ the game folder
    def set_gmod(self, path):
        g = gmod.normalize_gmod(path)
        if not g:
            return {"ok": False, "error": "That isn't a Garry's Mod folder. Pick the GarrysMod folder (the one with the garrysmod folder and bin folder in it)."}
        self._cfg["gmod"] = g
        gmod.save_config(self._cfg)
        return {"ok": True, "gmod": g}

    def set_tools(self, path):
        """A folder with vbsp.exe etc. picked by hand (Linux / Mac without the Windows tools)."""
        path = (path or "").strip()
        if not path:
            self._cfg.pop("tools", None)
            gmod.save_config(self._cfg)
            return {"ok": True}
        if not gmod.tools_dir("", os.path.normpath(path)):
            return {"ok": False, "error": "There's no vbsp.exe in that folder. Pick the bin folder from a Windows Garry's Mod install."}
        self._cfg["tools"] = os.path.normpath(path)
        gmod.save_config(self._cfg)
        return {"ok": True}

    def browse_tools(self):
        path = self._dialog("folder")
        if not path:
            return {"ok": False, "cancelled": True}
        return self.set_tools(path)

    def browse_gmod(self):
        path = self._dialog("folder")
        if not path:
            return {"ok": False, "cancelled": True}
        return self.set_gmod(path)

    def find_gmod_again(self):
        g = gmod.find_gmod()
        if not g:
            return {"ok": False, "error": "Couldn't find Garry's Mod automatically. Use Browse to pick its folder."}
        return self.set_gmod(g)

    # ------------------------------------------------------------ icons
    def _dialog(self, kind):
        if not self._window:
            return None
        try:
            import webview
            if kind == "folder":
                t = getattr(webview, "FOLDER_DIALOG", None)
                if t is None:
                    t = webview.FileDialog.FOLDER
                r = self._window.create_file_dialog(t)
            elif kind == "vmf":
                t = getattr(webview, "OPEN_DIALOG", None)
                if t is None:
                    t = webview.FileDialog.OPEN
                r = self._window.create_file_dialog(t, file_types=("Hammer maps (*.vmf)", "All files (*.*)"))
            else:
                t = getattr(webview, "OPEN_DIALOG", None)
                if t is None:
                    t = webview.FileDialog.OPEN
                r = self._window.create_file_dialog(t, file_types=("Pictures (*.png;*.jpg;*.jpeg;*.bmp)", "All files (*.*)"))
            if not r:
                return None
            return r[0] if isinstance(r, (list, tuple)) else r
        except Exception:
            traceback.print_exc()
            return None

    def screenshots(self):
        """Your recent Garry's Mod screenshots (a quick way to pick a map icon)."""
        gm = self._gm()
        if not gm:
            return []
        files = []
        for pat in ("screenshots/*.jpg", "screenshots/*.png"):
            files += glob.glob(os.path.join(gm, pat))
        files.sort(key=os.path.getmtime, reverse=True)
        out = []
        for f in files[:12]:
            try:
                im = make_square_icon(f, 96)
                out.append({"path": f, "preview": _data_url(im, "JPEG")})
            except OSError:
                pass
        return out

    def browse_icon(self):
        path = self._dialog("file")
        if not path:
            return {"ok": False, "cancelled": True}
        return self.preview_icon(path)

    def preview_icon(self, path):
        try:
            return {"ok": True, "path": path, "preview": _data_url(make_square_icon(path, 128))}
        except Exception:
            return {"ok": False, "error": "Couldn't open that picture."}

    def auto_icon_preview(self, mapname):
        return _data_url(make_auto_icon(gmod.clean_map_name(mapname) or "mc_map", 128))

    def set_icon(self, mapname, path):
        """path = a picture, or "auto" for the GMC-style icon."""
        gm = self._gm()
        if not gm:
            return {"ok": False, "error": "Garry's Mod folder isn't set."}
        try:
            im = make_auto_icon(mapname) if path == "auto" else make_square_icon(path)
            dst = gmod.thumb_path(gm, mapname)
            os.makedirs(os.path.dirname(dst), exist_ok=True)
            im.save(dst)
            return {"ok": True}
        except Exception as e:
            return {"ok": False, "error": "Couldn't save the icon: %s" % e}

    # ------------------------------------------------------------ compiled maps
    def forget_map(self, mapname, delete_file=False):
        gm = self._gm()
        self._cfg.get("maps", {}).pop(mapname, None)
        gmod.save_config(self._cfg)
        if delete_file and gm:
            for p in (os.path.join(gmod.maps_dir(gm), mapname + ".bsp"), gmod.thumb_path(gm, mapname)):
                try:
                    os.remove(p)
                except OSError:
                    pass
        return True

    def open_folder(self, which):
        gm = self._gm()
        d = {"maps": gmod.maps_dir(gm), "saves": gmod.saves_dir(gm), "screenshots": os.path.join(gm, "screenshots"),
             "logs": os.path.join(gmod.config_dir(), "work")}.get(which)
        if not d or not os.path.isdir(d):
            return False
        if sys.platform == "win32":
            os.startfile(d)
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", d])
        return True

    def map_name_for(self, save_name):
        """The map name to suggest for a save (the one it was compiled as before, if any)."""
        for name, m in self._cfg.get("maps", {}).items():
            if m.get("save") == save_name:
                return name
        return gmod.clean_map_name(save_name)

    def check_name(self, mapname, save_name):
        n = gmod.clean_map_name(mapname)
        if not n:
            return {"ok": False, "name": n, "msg": "Type a map name."}
        gm = self._gm()
        exists = gm and os.path.isfile(os.path.join(gmod.maps_dir(gm), n + ".bsp"))
        mine = self._cfg.get("maps", {}).get(n)
        if exists and not mine:
            return {"ok": True, "name": n, "warn": "There's already a map called %s that GMCC didn't make. Compiling will replace it." % n}
        if mine and mine.get("save") != save_name:
            return {"ok": True, "name": n, "warn": "%s was made from the save \"%s\". Compiling will replace it." % (n, mine.get("save"))}
        if mine:
            return {"ok": True, "name": n, "msg": "This updates your existing map %s." % n}
        return {"ok": True, "name": n, "msg": "Will be saved as maps/%s.bsp" % n}

    # ------------------------------------------------------------ compiling
    def pick_base_vmf(self):
        """Remix: the original map's VMF (decompiled with BSPSource), so its buildings go into the new map too."""
        p = self._dialog("vmf")
        if not p:
            return {"ok": False}
        try:
            with open(p, "r", encoding="utf-8", errors="replace") as fh:
                head = fh.read(4000)
        except OSError as e:
            return {"ok": False, "error": "Couldn't read that file: %s" % e}
        if "world" not in head and "versioninfo" not in head:
            return {"ok": False, "error": "That doesn't look like a Hammer map (.vmf)."}
        return {"ok": True, "path": p, "name": os.path.basename(p)}

    def _read_base(self, base):
        if not base:
            return None
        if not os.path.isfile(base):
            raise vmf.ExportError("The original map's VMF is gone (%s). Pick it again or clear it." % base)
        with open(base, "r", encoding="utf-8", errors="replace") as fh:
            return fh.read()

    def compile(self, save_name, mapname, quality="normal", ground=False, icon=None, base=None):
        with self._lock:
            if self._job and not self._job.get("done"):
                return {"ok": False, "error": "Already compiling."}
            gm = self._gm()
            if not gm:
                return {"ok": False, "error": "Garry's Mod folder isn't set."}
            n = gmod.clean_map_name(mapname)
            if not n:
                return {"ok": False, "error": "Type a map name."}
            if quality not in gmod.QUALITY:
                quality = "normal"
            self._job = {"kind": "compile", "save": save_name, "map": n, "quality": quality, "stage": "Getting ready...", "step": 0, "pct": 0, "log": [],
                        "done": False, "ok": False, "error": "", "tips": [], "warnings": [], "needs": [], "started": time.time(), "cancel": False}
            self._base = base or None
            threading.Thread(target=self._compile, args=(gm, save_name, n, quality, bool(ground), icon), daemon=True).start()
            return {"ok": True}

    def cancel(self):
        if self._job and not self._job.get("done"):
            self._job["cancel"] = True
        return True

    def progress(self, since=0):
        j = self._job
        if not j:
            return None
        out = {k: v for k, v in j.items() if k != "log"}
        out["log"] = j["log"][since:]
        out["logLen"] = len(j["log"])
        out["elapsed"] = int(time.time() - j["started"])
        return out

    def _log(self, line):
        if not self._job:
            return
        self._job["log"].append(line)
        if len(self._job["log"]) > 4000:
            del self._job["log"][:1000]

    def export_vmf(self, save_name, mapname, ground=False, base=None):
        """Save as VMF: a Hammer file of the build, to open in Hammer and keep working on.
        Goes in garrysmod/mapsrc/. Pictures go in garrysmod/materials/gmcc/<map>/ and the
        GMCC extras (dupes, signs, mirrors...) in garrysmod/gmcc/, so a Hammer compile still finds them."""
        gm = self._gm()
        if not gm:
            return {"ok": False, "error": "Set your Garry's Mod folder first."}
        mapname = gmod.clean_map_name(mapname)
        if not mapname:
            return {"ok": False, "error": "Give the map a name first (letters, numbers and _ only)."}
        save_path = os.path.join(gmod.saves_dir(gm), (save_name or "") + ".json")
        if not os.path.isfile(save_path):
            return {"ok": False, "error": "That save is gone. Press Refresh."}
        try:
            save = vmf.load_save(save_path)
            work = os.path.join(gmod.config_dir(), "work", mapname)
            os.makedirs(work, exist_ok=True)
            j = {"warnings": [], "needs": []}
            self._base = base or None
            text, count, packed = self._prepare(gm, save, mapname, ground, work, j)
            src = os.path.join(gm, "mapsrc")
            os.makedirs(src, exist_ok=True)
            out = os.path.join(src, mapname + ".vmf")
            with open(out, "w", encoding="utf-8") as fh:
                fh.write(text)
            extras = 0
            for internal, external in packed:
                if internal.startswith("gmcc/"):  # (pictures are already in garrysmod/materials)
                    dest = os.path.join(gm, *internal.split("/"))
                    os.makedirs(os.path.dirname(dest), exist_ok=True)
                    shutil.copyfile(external, dest)
                    extras += 1
            return {"ok": True, "path": out, "count": count, "warnings": j["warnings"], "needs": j["needs"], "extras": extras > 0,
                    "mapname": mapname}
        except vmf.ExportError as e:
            return {"ok": False, "error": str(e)}
        except Exception as e:
            return {"ok": False, "error": "Something went wrong: %s" % e}

    def open_vmf_folder(self):
        gm = self._gm()
        d = os.path.join(gm, "mapsrc") if gm else ""
        if not d or not os.path.isdir(d):
            return False
        if sys.platform == "win32":
            os.startfile(d)
        else:
            import subprocess
            subprocess.Popen(["open" if sys.platform == "darwin" else "xdg-open", d])
        return True

    def _prepare(self, gm, save, mapname, ground, work, j):
        """Save -> VMF text + the extra files packed into the map (pictures, dupes, signs...).
        Fills j["warnings"] and j["needs"]. Shared by Compile and Save as VMF."""
        # your own pictures -> real textures inside garrysmod/materials/gmcc/<map>/
        mat_dir = os.path.join(gm, "materials", "gmcc", mapname)
        packed = []

        def image_info(rel):
            src = os.path.normpath(os.path.join(gm, "data", rel))
            if not os.path.isfile(src):
                return None
            safe = re.sub(r"[^a-z0-9_]", "_", os.path.splitext(os.path.basename(rel))[0].lower()) or "pic"
            os.makedirs(mat_dir, exist_ok=True)
            vtf_path = os.path.join(mat_dir, safe + ".vtf")
            vmt_path = os.path.join(mat_dir, safe + ".vmt")
            w, h = vtf.image_to_vtf(src, vtf_path)
            vtf.write_vmt(vmt_path, "gmcc/%s/%s" % (mapname, safe))
            packed.append(("materials/gmcc/%s/%s.vtf" % (mapname, safe), vtf_path))
            packed.append(("materials/gmcc/%s/%s.vmt" % (mapname, safe), vmt_path))
            return {"mat": "gmcc/%s/%s" % (mapname, safe), "w": w, "h": h}

        j.update(stage="Turning your save into a map file...", step=1, pct=3)
        cache = {}
        base_text = self._read_base(getattr(self, "_base", None))
        if base_text:
            self._log("Remix: adding your build to the original map's VMF")
        text, count, warns, _, lua = vmf.build_vmf(save, ground=ground and not base_text, image_info=lambda r: cache.setdefault(r, image_info(r)),
                                                   mapname=mapname, base_text=base_text)
        # your own sounds / music (loose files in garrysmod/sound, like sound/mapcreator/...) go inside the map
        snd_keys = {"sound": ("sound",), "music": ("custom", "track"), "overlay": ("sound",), "collect": ("sound",)}
        snds = set()
        for o in save.get("objects") or []:
            ks = snd_keys.get(o.get("key") or "") if o.get("kind") == "node" else None
            props = ((o.get("node") or {}).get("props") or {}) if ks else {}
            for k in ks or ():
                v = str(props.get(k) or "").replace("\\", "/").lstrip("/")
                if v and ".." not in v and os.path.isfile(os.path.join(gm, "sound", v)):
                    snds.add(v)
        for v in sorted(snds):
            packed.append(("sound/" + v, os.path.join(gm, "sound", v)))
        if snds:
            self._log("Packing %d of your own sounds into the map" % len(snds))
        if lua:
            # dupes + constraints: packed into the map, rebuilt by a lua_run when it loads
            import json as _json
            from . import lua_runtime
            dpath = os.path.join(work, mapname + "_data.txt")
            rpath = os.path.join(work, mapname + "_run.txt")
            with open(dpath, "w", encoding="utf-8") as fh:
                _json.dump(lua, fh, separators=(",", ":"))
            with open(rpath, "w", encoding="utf-8") as fh:
                fh.write(lua_runtime.runtime(mapname))
            packed.append(("gmcc/%s_data.txt" % mapname, dpath))
            packed.append(("gmcc/%s_run.txt" % mapname, rpath))
            if lua.get("client"):
                cpath = os.path.join(work, mapname + "_cl.txt")
                with open(cpath, "w", encoding="utf-8") as fh:
                    fh.write(lua_runtime.client(mapname))
                packed.append(("gmcc/%s_cl.txt" % mapname, cpath))
            self._log("Packing extras into the map: %d dupe entities, %d constraints, %d signs, %d mirrors, %d screens, %d checkpoints, %d item spawners, %d music players" % (
                len(lua["dupes"]), len(lua["constraints"]), len(lua["signs"]), len(lua["mirrors"]), len(lua["screens"]), len(lua["checkpoints"]), len(lua["items"]), len(lua["music"])))
            new = [(k, len(lua.get(k) or [])) for k in ("collects", "keydoors", "weapons", "patrols", "cuts", "overlays", "colorfx", "wins", "daynight")]
            if any(n for _, n in new):
                self._log("Map Creator 2.3 nodes run by GMCC's Lua: " + ", ".join("%d %s" % (n, k) for k, n in new if n))
            if lua.get("nav"):
                self._log("Navmesh: %d squares (rebuilt when the map loads, plus AI nodes)" % len(lua["nav"][0]["list"]))
        j["warnings"] = warns
        # models from addons: which Workshop items players need for this map
        try:
            from . import addons
            j["needs"] = addons.needed(gm, addons.models_in(save), self._log)
            for a in j["needs"]:
                self._log("Uses models from the addon \"%s\"%s" % (a["title"], (" (Workshop " + a["id"] + ")") if a["id"] else ""))
        except Exception as e:  # never stop a compile over this
            self._log("Couldn't check which addons the map uses: %s" % e)
            j["needs"] = []
        return text, count, packed

    def _compile(self, gm, save_name, mapname, quality, ground, icon):
        j = self._job
        try:
            save_path = os.path.join(gmod.saves_dir(gm), save_name + ".json")
            save = vmf.load_save(save_path)
            save_mtime = os.path.getmtime(save_path)
            work = os.path.join(gmod.config_dir(), "work", mapname)
            os.makedirs(work, exist_ok=True)

            text, count, packed = self._prepare(gm, save, mapname, ground, work, j)
            vmf_path = os.path.join(work, mapname + ".vmf")
            with open(vmf_path, "w", encoding="utf-8") as fh:
                fh.write(text)
            self._log("Wrote %s (%d objects, %d KB)" % (vmf_path, count, len(text) // 1024))
            for w in j["warnings"]:
                self._log("Note: " + w)

            q = gmod.QUALITY[quality]
            tools = gmod.tools_dir(gm, self._cfg.get("tools", ""))
            problem = "" if self._fake else gmod.tools_problem(gm, self._cfg.get("tools", ""))
            if problem:
                raise vmf.ExportError(problem)
            steps = [("vbsp", [], "Building the walls and floors (vbsp)...", 5, 30),
                     ("vvis", q["vvis"], "Working out what you can see from where (vvis)...", 30, 55),
                     ("vrad", q["vrad"], "Lighting the map (vrad) - this one takes the longest...", 55, 95)]
            for i, (tool, extra, label, lo, hi) in enumerate(steps):
                if j["cancel"]:
                    raise vmf.ExportError("Cancelled.")
                j.update(stage=label, step=2 + i, pct=lo)

                def on_prog(k, lo=lo, hi=hi):
                    j["pct"] = lo + (hi - lo) * min(10, k) / 10.0

                if self._fake:
                    code = self._fake_tool(tool, work, mapname, on_prog)
                else:
                    if not tools:
                        raise vmf.ExportError("Couldn't find Garry's Mod's compile tools (vbsp.exe) in its bin folder.")
                    exe = os.path.join(tools, tool + ".exe")
                    code = gmod.run_tool(exe, extra + ["-game", gm, os.path.join(work, mapname)], work, self._log, lambda: j["cancel"], on_prog)
                if j["cancel"]:
                    raise vmf.ExportError("Cancelled.")
                if code != 0 or (tool == "vbsp" and not os.path.isfile(os.path.join(work, mapname + ".bsp"))):
                    j["tips"] = gmod.explain("\n".join(j["log"]))
                    raise vmf.ExportError("%s stopped with an error." % tool)

            bsp = os.path.join(work, mapname + ".bsp")
            if packed and not self._fake:
                j.update(stage="Packing pictures, dupes and constraints into the map...", pct=96)
                if gmod.bspzip_pack(tools, bsp, packed, work, self._log, lambda: j["cancel"]) != 0:
                    j["warnings"].append("Extra files (your own pictures, dupes and constraints) couldn't be packed into the map, so those might be missing")

            j.update(stage="Copying the map into Garry's Mod...", pct=98)
            os.makedirs(gmod.maps_dir(gm), exist_ok=True)
            dst = os.path.join(gmod.maps_dir(gm), mapname + ".bsp")
            try:
                shutil.copyfile(bsp, dst)
            except PermissionError:
                raise vmf.ExportError("Couldn't replace maps/%s.bsp - it's probably open in Garry's Mod. Leave the map (or close the game) and press Update again." % mapname)

            # map icon
            tp = gmod.thumb_path(gm, mapname)
            if icon:
                r = self.set_icon(mapname, icon)
                if not r.get("ok"):
                    j["warnings"].append(r.get("error", "Couldn't save the icon"))
            elif not os.path.isfile(tp):
                self.set_icon(mapname, "auto")

            # (update the entry, so the Workshop link from an earlier upload is kept)
            entry = self._cfg.setdefault("maps", {}).setdefault(mapname, {})
            entry.update({"save": save_name, "save_mtime": save_mtime, "compiled": time.time(), "quality": quality,
                          "ground": ground, "warnings": j["warnings"], "needs": j.get("needs", [])})
            gmod.save_config(self._cfg)
            j.update(stage="Done! Your map is ready.", pct=100, ok=True)
        except vmf.ExportError as e:
            j.update(error=str(e), stage=str(e))
        except Exception as e:
            self._log(traceback.format_exc())
            j.update(error="Something went wrong: %s" % e, stage="Something went wrong.")
        finally:
            j["done"] = True

    # ------------------------------------------------------------ Steam Workshop
    def workshop_info(self, mapname):
        m = self._cfg.get("maps", {}).get(mapname) or {}
        gm = self._gm()
        icon = ""
        tp = gmod.thumb_path(gm, mapname) if gm else ""
        if tp and os.path.isfile(tp):
            icon = _data_url(Image.open(tp).convert("RGB").resize((160, 160), Image.LANCZOS), "JPEG")
        pretty = re.sub(r"^mc_", "", mapname).replace("_", " ").strip().title() or mapname
        return {"map": mapname, "id": m.get("workshop_id"), "title": m.get("workshop_title") or pretty,
                "tags": m.get("workshop_tags") or ["build", "fun"], "allTags": gmod.WORKSHOP_TAGS, "icon": icon, "needs": m.get("needs", []),
                "tools": bool(gm and gmod.find_tool(gm, "gmad.exe") and gmod.find_tool(gm, "gmpublish.exe")) or self._fake}

    def workshop_upload(self, mapname, title, tags, changes="", as_new=False):
        with self._lock:
            if self._job and not self._job.get("done"):
                return {"ok": False, "error": "Busy with something else - wait for it to finish."}
            gm = self._gm()
            if not gm:
                return {"ok": False, "error": "Garry's Mod folder isn't set."}
            bsp = os.path.join(gmod.maps_dir(gm), mapname + ".bsp")
            if not os.path.isfile(bsp):
                return {"ok": False, "error": "maps/%s.bsp isn't there. Compile it first." % mapname}
            title = (title or "").strip()[:120] or mapname
            tags = [t for t in (tags or []) if t in gmod.WORKSHOP_TAGS][:2] or ["build"]
            self._job = {"kind": "workshop", "map": mapname, "stage": "Getting ready...", "step": 0, "pct": 0, "log": [], "done": False, "ok": False,
                         "error": "", "tips": [], "warnings": [], "started": time.time(), "cancel": False, "workshopId": None}
            if as_new:
                self._cfg.setdefault("maps", {}).setdefault(mapname, {}).pop("workshop_id", None)
            threading.Thread(target=self._upload, args=(gm, mapname, title, tags, (changes or "").strip()), daemon=True).start()
            return {"ok": True}

    def _upload(self, gm, mapname, title, tags, changes):
        j = self._job
        try:
            m = self._cfg.setdefault("maps", {}).setdefault(mapname, {})
            wid = m.get("workshop_id")
            work = os.path.join(gmod.config_dir(), "workshop", mapname)
            folder = os.path.join(work, "addon")
            shutil.rmtree(folder, ignore_errors=True)
            os.makedirs(os.path.join(folder, "maps", "thumb"), exist_ok=True)

            # 1. an addon folder: addon.json + the map + its icon
            j.update(stage="Packing the map into a Workshop addon (gmad)...", step=1, pct=10)
            shutil.copyfile(os.path.join(gmod.maps_dir(gm), mapname + ".bsp"), os.path.join(folder, "maps", mapname + ".bsp"))
            tp = gmod.thumb_path(gm, mapname)
            if not os.path.isfile(tp):
                self.set_icon(mapname, "auto")
            icon_img = Image.open(tp).convert("RGB") if os.path.isfile(tp) else make_auto_icon(mapname)
            icon_img.resize((256, 256), Image.LANCZOS).save(os.path.join(folder, "maps", "thumb", mapname + ".png"))
            with open(os.path.join(folder, "addon.json"), "w", encoding="utf-8") as fh:
                import json as _json
                _json.dump({"title": title, "type": "map", "tags": tags, "ignore": ["*.psd", "*.vcproj", "*.svn*"]}, fh, indent=1)
            # the Workshop picture: a 512x512 .jpg
            icon_jpg = os.path.join(work, "workshop_icon.jpg")
            icon_img.resize((512, 512), Image.LANCZOS).save(icon_jpg, "JPEG", quality=90)
            gma = os.path.join(work, mapname + ".gma")

            if self._fake:
                for k in range(5):
                    time.sleep(0.2)
                    self._log("gmad (pretend) %d..." % k)
                with open(gma, "wb") as fh:
                    fh.write(b"GMAD")
            else:
                gmad = gmod.find_tool(gm, "gmad.exe")
                if not gmad:
                    raise vmf.ExportError("Couldn't find gmad.exe in Garry's Mod's bin folder.")
                code = gmod.run_tool(gmad, ["create", "-folder", folder, "-out", gma], work, self._log, lambda: j["cancel"])
                if code != 0 or not os.path.isfile(gma):
                    raise vmf.ExportError("gmad couldn't pack the map.")

            # 2. upload with gmpublish (Steam has to be running and signed in)
            j.update(stage=("Updating it on the Workshop (gmpublish)..." if wid else "Uploading it to the Workshop (gmpublish)...") + " Steam has to be open.", step=2, pct=45)
            out_lines = []

            def grab(line):
                out_lines.append(line)
                self._log(line)
            if self._fake:
                for k in range(6):
                    time.sleep(0.25)
                    grab("Uploading (pretend)... %d%%" % (k * 20))
                    j["pct"] = 45 + k * 9
                if not wid:
                    grab("UID: 1234567890")
                code = 0
            else:
                gmp = gmod.find_tool(gm, "gmpublish.exe")
                if not gmp:
                    raise vmf.ExportError("Couldn't find gmpublish.exe in Garry's Mod's bin folder.")
                if wid:
                    args = ["update", "-addon", gma, "-id", str(wid)]
                    if changes:
                        args += ["-changes", changes]
                else:
                    args = ["create", "-addon", gma, "-icon", icon_jpg]
                code = gmod.run_tool(gmp, args, work, grab, lambda: j["cancel"])
            text = "\n".join(out_lines)
            if j["cancel"]:
                raise vmf.ExportError("Cancelled.")
            if code != 0 or re.search(r"\b(error|failed|couldn't|could not)\b", text, re.I) and not re.search(r"UID:\s*\d+|success", text, re.I):
                tips = []
                if re.search(r"steam", text, re.I):
                    tips.append("Make sure Steam is open and you're signed in, then try again.")
                if re.search(r"icon", text, re.I):
                    tips.append("The Workshop picture couldn't be used. Try picking a different map icon.")
                if not tips:
                    tips.append("Make sure Steam is open and you're signed in. The log below has the details.")
                j["tips"] = tips
                raise vmf.ExportError("The upload didn't go through.")
            if not wid:
                mm = re.search(r"UID:\s*(\d+)", text) or re.search(r"\b(\d{8,})\b", text)
                if mm:
                    wid = mm.group(1)
                else:
                    j["warnings"].append("Uploaded, but GMCC couldn't read the Workshop ID. Find it in your Workshop items and use Update from there.")
            m.update(workshop_id=wid, workshop_title=title, workshop_tags=tags, workshop_uploaded=time.time())
            gmod.save_config(self._cfg)
            j.update(stage="Done! It's on the Workshop.", pct=100, ok=True, workshopId=wid)
        except vmf.ExportError as e:
            j.update(error=str(e), stage=str(e))
        except Exception as e:
            self._log(traceback.format_exc())
            j.update(error="Something went wrong: %s" % e, stage="Something went wrong.")
        finally:
            j["done"] = True

    def open_url(self, url):
        if not re.match(r"^https://steamcommunity\.com/|^https://github\.com/", url or ""):
            return False
        import webbrowser
        webbrowser.open(url)
        return True

    def _fake_tool(self, tool, work, mapname, on_prog):
        """For testing the window without Garry's Mod: pretends to compile."""
        self._log("%s.exe (pretend) - %s" % (tool, mapname))
        for k in range(11):
            if self._job["cancel"]:
                return -9
            time.sleep(0.12)
            on_prog(k)
            self._log("%d..." % k)
        if tool == "vbsp":
            with open(os.path.join(work, mapname + ".bsp"), "wb") as fh:
                fh.write(b"VBSP fake")
        return 0
