<p align="center"><img src="logo.png" alt="GMCC - Garry's Map Creator Compiler" width="620"></p>

# GMCC - Garry's Map Creator Compiler

Turns your **Garry's Map Creator** saves into real Source maps (`.bsp`) that work in Sandbox, with friends, anywhere. No Hammer needed.

![GMCC](screenshot.png)

## Download

Grab the one for your computer from the [Releases](../../releases) page. No installing needed.

| Your computer | Download |
|---|---|
| Windows | **GMCC-Windows.exe** |
| Linux | **GMCC-Linux** |
| Mac (Apple Silicon) | **GMCC-Mac.zip** *(experimental)* |

> **Windows** may say **"Windows protected your PC"** the first time, because the program isn't signed. Click **More info → Run anyway**.

### Linux and Mac

Garry's Mod's map compile tools (vbsp, vvis, vrad) are Windows programs, so GMCC runs them with **[Wine](https://www.winehq.org/)**. Install it first:

- **Linux:** `sudo apt install wine` (or `sudo dnf install wine`, `sudo pacman -S wine`)
- **Mac:** `brew install --cask wine-stable` (Apple Silicon Macs may also need Rosetta)

The Linux and Mac versions of Garry's Mod don't always come with those tools. If GMCC says it can't find them, either turn on Proton for Garry's Mod in Steam (right-click it → Properties → Compatibility), which downloads the Windows version that has them, or copy the `bin` folder from a Windows install and pick it in GMCC.

- **Linux:** after downloading, make it runnable: `chmod +x GMCC-Linux`, then `./GMCC-Linux`. GMCC opens in your web browser.
- **Mac:** unzip it. If macOS says the app is damaged or from an unidentified developer, run `xattr -cr GMCC.app` in Terminal (it isn't signed), then open it. Mac support is experimental. If something breaks, open an issue.

Workshop upload uses Garry's Mod's own Linux / Mac versions of gmad and gmpublish, so it doesn't need Wine.

## How to use

1. Build something in **Garry's Map Creator** and save it (Ctrl+S).
2. Open GMCC. It finds Garry's Mod by itself (or click the red box at the top to point it there).
3. Pick your save, give the map a name, choose an icon and press **Compile map**.
4. In Garry's Mod, start a new game and pick your map (it starts with `mc_`).
5. Changed your build? Save again in Map Creator and press **Update** next to the map in GMCC.
6. Want to keep working in Hammer? Press **Save as VMF**. It goes in `garrysmod/mapsrc`.

## What it does

- Uses Garry's Mod's own compile tools (vbsp, vvis, vrad), with a progress bar and plain-English errors
- Parts, terrain, water, props, NPCs, vehicles, lights, doors, buttons, zones, timers, teleporters, music, weather and more
- Links between nodes become real Hammer outputs, and moving parts become sliding doors
- Your own pictures from the Assets tab get turned into real textures and packed inside the map
- Map icons for Garry's Mod's map list, from a picture, a screenshot or a GMC-style icon
- Remembers your compiled maps so you can update them later
- **Save as VMF** to open your build in Hammer and keep working on it
- **3D skyboxes and skybox textures** from Map Creator's Sky tab (the skybox area becomes a real sky_camera room)
- Windows, Linux and Mac (Linux and Mac use Wine for the compile tools)
- **Upload to Workshop** button: packs your map and uploads it (or updates it) on the Steam Workshop, with its icon as the Workshop picture
- Hardy is here too

- Dupes and constraints (welds, ropes, elastics, ball sockets, sliders, no-collides) are packed into the map and rebuilt when it loads, the same way Map Creator does it
- Signs, checkpoints, item spawners (that respawn), mirrors, security cameras and screens all work in the compiled map too
- Health / armor chargers, ammo crates and headcrab canisters
- "Can be grabbed" off really means it: no physics gun, gravity gun or E-pickup in the compiled map
- Hint zones show the whole time you're inside (long text wraps), and jump pads launch you even when you're standing still
- Playermodel ragdolls and NPCs from the Characters tab, and addon cars with their own handling
- Tells you which Workshop addons your map's models come from, so you can add them as required items

**New in 1.7.3** (for Map Creator 2.4.3):
- Mirrors and signs show up again
- Cutscene cameras work (you see through the camera, not third person)
- NPC spawners actually spawn NPCs (they were starting inside the floor)
- Ragdoll poses load more reliably
- 3D skybox back to its normal size, so it no longer shows up in your sky

**New in 1.7.2** (for Map Creator 2.4.2):
- Remix real maps: built on gm_construct or another map? Decompile it with BSPSource and pick its .vmf, and your build goes into the original map instead of an empty box
- NPC weapons picked in Map Creator (Half-Life 2 or addon weapons) carry over

**New in 1.7** (for Map Creator 2.4):
- Change level nodes: compiled maps link up into a campaign, and players keep their weapons, health, armor and items
- AI nodes and air nodes you place (or generate) in Map Creator go into the map as info_node / info_node_air
- Retextured props (whole model or single parts) keep their textures
- Posed ragdolls keep their pose, and bodygroups carry over
- Your own music and sounds (from garrysmod/sound) get packed into the map
- Headcrab canisters launch from inside the map instead of crashing into the sky

**New in 1.6** (for Map Creator 2.3):
- Teleport zones, player clips, NPC clips, ladders and dust motes become real Hammer brushes
- Swinging doors (func_door_rotating on the hinge), looping / self-starting platforms and breakable parts (func_breakable)
- Gate (logic_branch), Compare (logic_compare hooked to its counter), Respawn copies (point_template), NPC "go here and act" (scripted_sequence), NPC relationships, electric beams, wind and splashes
- The Sun node sets the map's sunlight and shadows, and the Sky tab's Darkness dims it
- Collectibles and key doors, give / take weapons, patrol points, cutscene cameras, jumpscares, colour correction, day / night and the win screen run in the map through GMCC's Lua
- Your navmesh from Map Creator is rebuilt in the map (nextbots walk right away), with AI nodes for Half-Life 2 NPCs
- Cubemaps get placed for you (type `buildcubemaps` in the console once)
- Upload to Workshop can add **[GMC]** to the title so people can find maps made with Map Creator

If anything ever gets skipped, GMCC tells you.

## Running from source

```
pip install -r requirements.txt
python run_gmcc.py
```

On Linux you can skip pywebview (`pip install Pillow`): GMCC then opens in your web browser.

`python run_gmcc.py --browser --fake-tools` opens it in your web browser and pretends to compile, which is handy for working on the window.

---

Made by John for [Garry's Map Creator](https://steamcommunity.com/sharedfiles/filedetails/?id=3846661918).
