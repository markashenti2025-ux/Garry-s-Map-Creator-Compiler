"""Which Workshop addons a map needs.

Props, playermodels, cars and dupes can use models from addons. A compiled map
doesn't carry those models, so anyone without the same addon sees ERROR signs.
This reads the file lists inside your installed addons (.gma files) and finds
which ones the models in a save come from, so you can list them on the map's
Workshop page as required items.
"""
import json
import os
import re
import struct

from . import gmod

MODEL_RE = re.compile(r"models[/\\][^\"|<>*?\r\n]+?\.mdl", re.I)


def models_in(save):
    """Every model path used anywhere in a save (props, ragdolls, NPCs, cars, dupes)."""
    text = json.dumps(save)
    out = set()
    for m in MODEL_RE.findall(text):
        out.add(m.replace("\\\\", "/").replace("\\", "/").lower())
    return out


def _cstr(fh):
    b = bytearray()
    while True:
        c = fh.read(1)
        if not c or c == b"\0":
            return b.decode("utf-8", "replace")
        b += c


def read_gma(path):
    """(title, [model paths]) from a .gma file's header. Only the file list is read, not the files."""
    with open(path, "rb") as fh:
        if fh.read(4) != b"GMAD":
            return None
        ver = fh.read(1)[0]
        fh.read(16)  # steamid + timestamp
        if ver > 1:
            while _cstr(fh):
                pass
        title = _cstr(fh)
        _cstr(fh)  # description
        _cstr(fh)  # author
        fh.read(4)  # addon version
        models = []
        for _ in range(200000):
            raw = fh.read(4)
            if len(raw) < 4:
                break
            if struct.unpack("<I", raw)[0] == 0:
                break
            name = _cstr(fh).lower()
            fh.read(12)  # size (8) + crc (4)
            if name.endswith(".mdl"):
                models.append(name)
    try:
        title = json.loads(title).get("title", title) if title.startswith("{") else title
    except ValueError:
        pass
    return title or os.path.basename(path), models


def _sources(gm):
    """(path, workshop id or None, is_folder) for every installed addon."""
    out = []
    steamapps = os.path.dirname(os.path.dirname(os.path.dirname(os.path.normpath(gm))))
    ws = os.path.join(steamapps, "workshop", "content", "4000")
    if os.path.isdir(ws):
        for wid in os.listdir(ws):
            d = os.path.join(ws, wid)
            if os.path.isdir(d):
                for f in os.listdir(d):
                    if f.lower().endswith(".gma"):
                        out.append((os.path.join(d, f), wid if wid.isdigit() else None, False))
    ad = os.path.join(gm, "addons")
    if os.path.isdir(ad):
        for f in os.listdir(ad):
            p = os.path.join(ad, f)
            if f.lower().endswith(".gma"):
                m = re.search(r"(\d{6,})\.gma$", f)
                out.append((p, m.group(1) if m else None, False))
            elif os.path.isdir(os.path.join(p, "models")):
                out.append((p, None, True))
    return out


def _folder_models(p):
    out = []
    base = os.path.join(p, "models")
    for root, _, files in os.walk(base):
        for f in files:
            if f.lower().endswith(".mdl"):
                out.append(os.path.relpath(os.path.join(root, f), p).replace("\\", "/").lower())
    return out


def needed(gm, models, log=None):
    """[{id, title, models}] for the addons the given models come from."""
    if not models or not gm:
        return []
    cache_path = os.path.join(gmod.config_dir(), "addons_cache.json")
    try:
        with open(cache_path, encoding="utf-8") as fh:
            cache = json.load(fh)
    except (OSError, ValueError):
        cache = {}
    new_cache = {}
    found = {}
    for path, wid, folder in _sources(gm):
        try:
            st = os.stat(path)
            key = "%s|%d|%d" % (path, int(st.st_mtime), st.st_size)
            ent = cache.get(key)
            if ent is None:
                if folder:
                    ent = {"title": os.path.basename(path), "models": _folder_models(path)}
                else:
                    r = read_gma(path)
                    ent = {"title": r[0], "models": r[1]} if r else {"title": "", "models": []}
            new_cache[key] = ent
        except (OSError, struct.error, IndexError) as e:
            if log:
                log("Couldn't read addon %s (%s)" % (path, e))
            continue
        hits = models.intersection(ent["models"])
        if hits:
            k = wid or path
            if k not in found:
                found[k] = {"id": wid, "title": ent["title"] or os.path.basename(path), "models": []}
            found[k]["models"].extend(sorted(hits))
    try:
        with open(cache_path, "w", encoding="utf-8") as fh:
            json.dump(new_cache, fh)
    except OSError:
        pass
    return sorted(found.values(), key=lambda a: a["title"].lower())
