"""Finding Garry's Mod, reading Map Creator saves, running the compile tools."""
import json
import os
import re
import shutil
import subprocess
import sys
import time

APP_NAME = "GMCC"


# ---------------------------------------------------------------- settings file
def config_dir():
    base = os.environ.get("APPDATA") or os.path.join(os.path.expanduser("~"), ".config")
    d = os.path.join(base, APP_NAME)
    os.makedirs(d, exist_ok=True)
    return d


def load_config():
    try:
        with open(os.path.join(config_dir(), "config.json"), encoding="utf-8") as fh:
            c = json.load(fh)
            if isinstance(c, dict):
                c.setdefault("maps", {})
                return c
    except (OSError, ValueError):
        pass
    return {"gmod": "", "maps": {}, "hardy": True}


def save_config(c):
    path = os.path.join(config_dir(), "config.json")
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(c, fh, indent=1)
    os.replace(tmp, path)


# ---------------------------------------------------------------- finding the game
def _steam_paths():
    paths = []
    if sys.platform == "win32":
        try:
            import winreg
            for hive, key, val in ((winreg.HKEY_CURRENT_USER, r"Software\Valve\Steam", "SteamPath"),
                                   (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Valve\Steam", "InstallPath"),
                                   (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Valve\Steam", "InstallPath")):
                try:
                    with winreg.OpenKey(hive, key) as k:
                        paths.append(winreg.QueryValueEx(k, val)[0])
                except OSError:
                    pass
        except ImportError:
            pass
        paths += [r"C:\Program Files (x86)\Steam", r"C:\Program Files\Steam"]
    else:
        home = os.path.expanduser("~")
        paths += [os.path.join(home, ".steam", "steam"), os.path.join(home, ".local", "share", "Steam")]
    out = []
    for p in paths:
        p = os.path.normpath(p)
        if p not in out and os.path.isdir(p):
            out.append(p)
    return out


def _libraries(steam):
    libs = [steam]
    vdf = os.path.join(steam, "steamapps", "libraryfolders.vdf")
    try:
        with open(vdf, encoding="utf-8", errors="replace") as fh:
            for m in re.finditer(r'"path"\s+"([^"]+)"', fh.read()):
                libs.append(m.group(1).replace("\\\\", "\\"))
    except OSError:
        pass
    return libs


def is_garrysmod_folder(p):
    return bool(p) and os.path.isfile(os.path.join(p, "gameinfo.txt")) and os.path.isdir(os.path.join(p, "..", "bin"))


def normalize_gmod(p):
    """Accepts the GarrysMod folder or the garrysmod folder inside it."""
    if not p:
        return ""
    p = os.path.normpath(p)
    if is_garrysmod_folder(p):
        return p
    inner = os.path.join(p, "garrysmod")
    if is_garrysmod_folder(inner):
        return inner
    return ""


def find_gmod():
    for steam in _steam_paths():
        for lib in _libraries(steam):
            g = normalize_gmod(os.path.join(lib, "steamapps", "common", "GarrysMod"))
            if g:
                return g
    return ""


def tools_dir(gmod):
    root = os.path.normpath(os.path.join(gmod, ".."))
    for d in (os.path.join(root, "bin", "win64"), os.path.join(root, "bin")):
        if os.path.isfile(os.path.join(d, "vbsp.exe")):
            return d
    return ""


def find_tool(gmod, name):
    """gmad.exe / gmpublish.exe live in Garry's Mod's bin folder (sometimes bin/win64)."""
    root = os.path.normpath(os.path.join(gmod, ".."))
    for d in (os.path.join(root, "bin"), os.path.join(root, "bin", "win64")):
        p = os.path.join(d, name)
        if os.path.isfile(p):
            return p
    return ""


WORKSHOP_TAGS = ["build", "fun", "scenic", "roleplay", "realism", "movie", "cartoon", "comic", "water"]


# ---------------------------------------------------------------- saves
def saves_dir(gmod): return os.path.join(gmod, "data", "mapcreator")
def maps_dir(gmod): return os.path.join(gmod, "maps")
def thumb_path(gmod, mapname): return os.path.join(gmod, "maps", "thumb", mapname + ".png")


def list_saves(gmod):
    out = []
    d = saves_dir(gmod)
    if not os.path.isdir(d):
        return out
    for f in sorted(os.listdir(d)):
        if not f.endswith(".json") or f.startswith("_"):
            continue
        path = os.path.join(d, f)
        info = {"name": f[:-5], "path": path, "mtime": os.path.getmtime(path), "map": "?", "count": 0, "ok": True}
        try:
            with open(path, encoding="utf-8", errors="replace") as fh:
                data = json.load(fh)
            info["map"] = data.get("map") or "?"
            info["count"] = len(data.get("objects") or [])
        except (OSError, ValueError):
            info["ok"] = False
        out.append(info)
    return out


def clean_map_name(name):
    n = re.sub(r"[^a-z0-9_]", "_", (name or "").lower()).strip("_")[:40]
    if not n:
        return ""
    if not n.startswith("mc_"):
        n = "mc_" + n
    return n


# ---------------------------------------------------------------- compiling
QUALITY = {
    "fast": {"vvis": ["-fast"], "vrad": ["-fast"], "label": "Fast preview"},
    "normal": {"vvis": ["-fast"], "vrad": [], "label": "Normal"},
    "final": {"vvis": [], "vrad": ["-final"], "label": "Final (best lighting, slow)"},
}

# compile-tool messages people actually hit, in plain words
FRIENDLY = [
    (r"LEAKED", "The map leaked (there's a hole to the outside). This shouldn't happen with GMCC's sky box, so please send the log."),
    (r"MAX_MAP_BRUSHES|MAX_MAP_SIDES|MAX_MAP_PLANES", "The map has too many parts for Source. Try removing some, or merging small ones into bigger ones."),
    (r"MAX_MAP_ENTITIES|num_entities", "Too many props / nodes for one map. Source allows about 2000."),
    (r"Brush.*outside world|exceeds the world bounds|outside of the world", "Something is too far from the middle of the map. Source maps can only be about 32,000 units wide."),
    (r"displacement.*error|Displacement", "A terrain couldn't be built. Try a smaller terrain or a different size."),
    (r"Material not found|missing material|couldn't find material", "A texture couldn't be found. It will show as a missing (purple and black) texture."),
]


def explain(log):
    tips = []
    for pat, msg in FRIENDLY:
        if re.search(pat, log, re.I) and msg not in tips:
            tips.append(msg)
    return tips


def _kill(proc):
    """Stops a compile tool right away (and anything it started)."""
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/PID", str(proc.pid), "/T", "/F"], stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           creationflags=0x08000000)
        else:
            proc.kill()
    except Exception:
        pass
    try:
        proc.kill()
    except Exception:
        pass


def run_tool(exe, args, cwd, on_line, stop_flag, on_progress=None):
    """Runs one compile tool, sending each line of its output to on_line. Returns the exit code.
    The output is read on its own thread, so Cancel works even while the tool is busy and quiet."""
    import threading
    flags = 0x08000000 if sys.platform == "win32" else 0  # CREATE_NO_WINDOW: no black console windows popping up
    proc = subprocess.Popen([exe] + args, cwd=cwd, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, creationflags=flags)

    def reader():
        buf = b""
        while True:
            ch = proc.stdout.read(1)
            if not ch:
                break
            if ch in (b"\n", b"\r"):
                if buf.strip():
                    on_line(buf.decode("utf-8", "replace").rstrip())
                buf = b""
            else:
                buf += ch
                # the tools print progress as "0...1...2...10" on one line
                if ch == b"." and on_progress and buf.endswith(b"..."):
                    m = re.search(rb"(\d+)\.\.\.$", buf)
                    if m:
                        on_progress(int(m.group(1)))
        if buf.strip():
            on_line(buf.decode("utf-8", "replace").rstrip())

    t = threading.Thread(target=reader, daemon=True)
    t.start()
    while proc.poll() is None:
        if stop_flag():
            _kill(proc)
            on_line("Cancelled.")
            return -9
        time.sleep(0.1)
    t.join(timeout=2)
    return proc.returncode


def bspzip_pack(tools, bsp, files, work, on_line, stop_flag):
    """Packs extra files (your own textures) inside the .bsp so other players get them."""
    exe = os.path.join(tools, "bspzip.exe")
    if not os.path.isfile(exe) or not files:
        return 0 if not files else 1
    lst = os.path.join(work, "packlist.txt")
    with open(lst, "w", encoding="utf-8") as fh:
        for internal, external in files:
            fh.write(internal.replace("\\", "/") + "\n" + external + "\n")
    out = bsp + ".packed"
    code = run_tool(exe, ["-addlist", bsp, lst, out], work, on_line, stop_flag)
    if code == 0 and os.path.isfile(out):
        os.replace(out, bsp)
    return code
