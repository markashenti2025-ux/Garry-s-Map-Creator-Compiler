<p align="center"><img src="logo.png" alt="GMCC - Garry's Map Creator Compiler" width="620"></p>

# GMCC - Garry's Map Creator Compiler

Turns your **Garry's Map Creator** saves into real Source maps (`.bsp`) that work in Sandbox, with friends, anywhere. No Hammer needed.

![GMCC](screenshot.png)

## Download

Grab **GMCC.exe** from the [Releases](../../releases) page and run it. No installing needed.

> Windows may say **"Windows protected your PC"** the first time, because the program isn't signed. Click **More info → Run anyway**.

## How to use

1. Build something in **Garry's Map Creator** and save it (Ctrl+S).
2. Open GMCC. It finds Garry's Mod by itself (or click the red box at the top to point it there).
3. Pick your save, give the map a name, choose an icon and press **Compile map**.
4. In Garry's Mod, start a new game and pick your map (it starts with `mc_`).
5. Changed your build? Save again in Map Creator and press **Update** next to the map in GMCC.

## What it does

- Uses Garry's Mod's own compile tools (vbsp, vvis, vrad), with a progress bar and plain-English errors
- Parts, terrain, water, props, NPCs, vehicles, lights, doors, buttons, zones, timers, teleporters, music, weather and more
- Links between nodes become real Hammer outputs, and moving parts become sliding doors
- Your own pictures from the Assets tab get turned into real textures and packed inside the map
- Map icons for Garry's Mod's map list, from a picture, a screenshot or a GMC-style icon
- Remembers your compiled maps so you can update them later
- **Upload to Workshop** button: packs your map and uploads it (or updates it) on the Steam Workshop, with its icon as the Workshop picture
- Hardy is here too

- Dupes and constraints (welds, ropes, elastics, ball sockets, sliders, no-collides) are packed into the map and rebuilt when it loads, the same way Map Creator does it
- Signs, checkpoints, item spawners (that respawn), mirrors, security cameras and screens all work in the compiled map too
- Health / armor chargers, ammo crates and headcrab canisters
- "Can be grabbed" off really means it: no physics gun, gravity gun or E-pickup in the compiled map
- Hint zones show the whole time you're inside (long text wraps), and jump pads launch you even when you're standing still
- Playermodel ragdolls and NPCs from the Characters tab, and addon cars with their own handling
- Tells you which Workshop addons your map's models come from, so you can add them as required items

If anything ever gets skipped, GMCC tells you.

## Running from source

```
pip install -r requirements.txt
python run_gmcc.py
```

`python run_gmcc.py --browser --fake-tools` opens it in your web browser and pretends to compile, which is handy for working on the window.

---

Made by John for [Garry's Map Creator](https://steamcommunity.com/sharedfiles/filedetails/?id=3846661918).
