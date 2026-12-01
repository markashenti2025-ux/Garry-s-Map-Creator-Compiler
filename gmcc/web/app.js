// GMCC window logic. Talks to the Python side through pywebview (or /api/ in browser mode).
"use strict";

const $ = (id) => document.getElementById(id);
const inWindow = () => !!(window.pywebview && window.pywebview.api && typeof window.pywebview.api.state === "function");

function api(name, ...args) {
  if (inWindow()) return window.pywebview.api[name](...args);
  return fetch("/api/" + name, { method: "POST", body: JSON.stringify(args) }).then((r) => r.json());
}

let S = null;          // last state from Python
let selected = null;   // save name
let chosenIcon = null; // { path, preview } or "auto" or null (keep)
let iconFor = null;    // when changing the icon of an already compiled map
let logLen = 0;

// ------------------------------------------------------------ helpers
function esc(s) { return String(s == null ? "" : s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c])); }
function ago(t) {
  if (!t) return "never";
  const s = Math.max(0, Date.now() / 1000 - t);
  if (s < 60) return "just now";
  if (s < 3600) return Math.floor(s / 60) + " min ago";
  if (s < 86400) return Math.floor(s / 3600) + " h ago";
  const d = new Date(t * 1000);
  return d.toLocaleDateString(undefined, { month: "short", day: "numeric" }) + " " + d.toLocaleTimeString(undefined, { hour: "numeric", minute: "2-digit" });
}
function show(id) { $(id).hidden = false; }
function hide(id) { $(id).hidden = true; }

// ------------------------------------------------------------ state
async function refresh() {
  S = await api("state");
  $("ver").textContent = S.version;
  document.documentElement.classList.toggle("dark", !!S.dark);
  $("bDark").setAttribute("aria-pressed", S.dark ? "true" : "false");
  $("bHardy").setAttribute("aria-pressed", S.hardy ? "true" : "false");
  $("hardy").hidden = !S.hardy;

  const chip = $("gmodChip");
  // Linux / Mac: compiling needs Wine and Garry's Mod's Windows compile tools
  $("toolsBox").hidden = !(S.gmod && S.toolsProblem);
  $("gmodBox").hidden = !!(S.gmod && S.toolsProblem);
  $("toolsClose").hidden = !(S.gmod && S.toolsProblem);
  $("setupTitle").textContent = S.gmod && S.toolsProblem ? "Can't compile yet" : "Find Garry's Mod";
  $("gmodPath").placeholder = S.platform === "win" ? "C:\\Program Files (x86)\\Steam\\steamapps\\common\\GarrysMod" : "/path/to/steamapps/common/GarrysMod";
  $("toolsText").textContent = S.toolsProblem || "";
  if (S.toolsDir && document.activeElement !== $("toolsPath")) $("toolsPath").value = S.toolsDir;
  $("gmodUsual").textContent = S.platform === "linux" ? "Usually: ~/.local/share/Steam/steamapps/common/GarrysMod"
    : S.platform === "mac" ? "Usually: ~/Library/Application Support/Steam/steamapps/common/GarrysMod"
    : "Usually: C:\\Program Files (x86)\\Steam\\steamapps\\common\\GarrysMod";
  if (S.gmod) {
    chip.textContent = S.tools ? "Garry's Mod: " + S.gmod : (S.toolsProblem ? "Can't compile yet - click to see why" : "Found Garry's Mod, but not its compile tools");
    chip.className = "chip " + (S.tools ? "ok" : "bad");
    chip.title = S.gmod;
  } else {
    chip.textContent = "Garry's Mod not found - click to fix";
    chip.className = "chip bad";
    show("mSetup");
  }
  renderSaves();
  renderMaps();
  if (selected && !S.saves.find((s) => s.name === selected)) selectSave(null);
}

function renderSaves() {
  const box = $("saveList");
  if (!S.gmod) { box.innerHTML = '<div class="listempty">Set your Garry\'s Mod folder first.</div>'; return; }
  if (!S.saves.length) {
    box.innerHTML = '<div class="listempty">No saves yet.<br>Build something in Garry\'s Map Creator and press Ctrl+S.</div>';
    return;
  }
  box.innerHTML = S.saves.map((s) => {
    const tag = s.compiledAs.length ? '<span class="tag">compiled</span>' : "";
    return `<div class="item${s.name === selected ? " sel" : ""}" role="option" tabindex="0" data-n="${esc(s.name)}">
      <span class="n">${esc(s.name)}</span>${tag}
      <span class="m">${esc(s.map)} · ${s.count} objects · ${ago(s.mtime)}</span></div>`;
  }).join("");
  box.querySelectorAll(".item").forEach((el) => {
    el.onclick = () => selectSave(el.dataset.n);
    el.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); selectSave(el.dataset.n); } };
  });
}

function renderMaps() {
  const box = $("mapList");
  if (!S.maps.length) {
    box.innerHTML = '<div class="listempty">Maps you compile show up here, so you can update them after you change your build.</div>';
    return;
  }
  const label = { ok: "Up to date", changed: "Save changed", missing: "Map file missing", nosave: "Save deleted" };
  box.innerHTML = S.maps.map((m) => `
    <div class="mapcard">
      <img src="${m.icon || "img/g64.png"}" alt="">
      <span class="n">${esc(m.map)}</span>
      <span class="m">from "${esc(m.save)}" · ${ago(m.compiled)} · <span class="pill ${m.status}">${label[m.status]}</span></span>
      <span class="acts">
        ${m.status !== "nosave" ? `<button class="btn small" data-a="update" data-m="${esc(m.map)}">${m.status === "changed" ? "Update" : m.status === "missing" ? "Compile again" : "Recompile"}</button>` : ""}
        <button class="btn small" data-a="icon" data-m="${esc(m.map)}">Change icon</button>
        ${m.status !== "missing" ? `<button class="btn small steam" data-a="workshop" data-m="${esc(m.map)}"><img src="img/steam.png" alt="">${m.workshopId ? "Update on Workshop" : "Upload to Workshop"}</button>` : ""}
        ${m.workshopId ? `<button class="btn small" data-a="wsview" data-m="${esc(m.map)}">View</button>` : ""}
        <button class="btn small" data-a="remove" data-m="${esc(m.map)}">Remove</button>
      </span>
    </div>`).join("");
  box.querySelectorAll("button").forEach((b) => (b.onclick = () => mapAction(b.dataset.a, b.dataset.m)));
}

// ------------------------------------------------------------ selecting a save
async function selectSave(name) {
  selected = name;
  chosenIcon = null;
  renderSaves();
  if (!name) { show("noSel"); hide("sel"); return; }
  const s = S.saves.find((x) => x.name === name);
  hide("noSel"); show("sel");
  $("sName").textContent = s.name;
  $("sMap").textContent = s.map;
  $("sCount").textContent = s.count;
  $("sTime").textContent = ago(s.mtime);
  $("mapName").value = await api("map_name_for", name);
  const prev = S.maps.find((m) => m.map === $("mapName").value);
  if (prev) { $("quality").value = prev.quality; $("ground").checked = !!prev.ground; }
  else { $("quality").value = "normal"; $("ground").checked = s.map !== "mc_baseplate"; }
  // remix: built on a real map (not the baseplate) -> offer to merge into that map's VMF
  baseVmf = null; $("baseName").textContent = ""; $("bBaseClear").hidden = true;
  $("remixMap").textContent = s.map;
  $("remixBox").hidden = !s.map || s.map === "mc_baseplate" || s.map === "?";
  await checkName();
  if (!s.ok) hardySay("Hmm, I can't read that save. It might be broken - try saving it again in Map Creator.", "worried");
}

async function checkName() {
  const r = await api("check_name", $("mapName").value, selected);
  const note = $("nameNote");
  note.textContent = r.warn || r.msg || "";
  note.className = "note" + (r.warn ? " warn" : r.ok ? "" : " err");
  $("bCompile").disabled = !r.ok || !S.tools;
  $("bVmf").disabled = !r.ok;
  $("bCompile").textContent = S.maps.find((m) => m.map === r.name) ? "Update map" : "Compile map";
  // icon preview: the one it already has, a new pick, or the GMC-style one
  const existing = S.maps.find((m) => m.map === r.name);
  if (chosenIcon && chosenIcon !== "auto") $("iconPrev").src = chosenIcon.preview;
  else if (!chosenIcon && existing && existing.icon) $("iconPrev").src = existing.icon;
  else $("iconPrev").src = await api("auto_icon_preview", r.name || "mc_map");
}
let nameTimer = 0;
$("mapName").addEventListener("input", () => { clearTimeout(nameTimer); nameTimer = setTimeout(checkName, 250); });

// ------------------------------------------------------------ remix (original map's VMF)
let baseVmf = null;
$("bBase").onclick = async () => {
  const r = await api("pick_base_vmf");
  if (!r.ok) { if (r.error) hardySay(r.error, "worried"); return; }
  baseVmf = r.path; $("baseName").textContent = r.name; $("bBaseClear").hidden = false;
  $("ground").checked = false;
  hardySay("Nice! Your build goes into " + r.name + ", so the original map's buildings stay.", "happy");
};
$("bBaseClear").onclick = () => { baseVmf = null; $("baseName").textContent = ""; $("bBaseClear").hidden = true; };

// ------------------------------------------------------------ compiling
async function startCompile(save, map, quality, ground, icon, base) {
  const r = await api("compile", save, map, quality, ground, icon, base || null);
  if (!r.ok) { hardySay(r.error || "Couldn't start compiling.", "worried"); return; }
  openProgress("Compiling " + map, ["Save → map file", "Walls (vbsp)", "Visibility (vvis)", "Lighting (vrad)"]);
  hardySay("Compiling! The lighting step takes the longest, so grab a snack.", "think");
  poll();
}

$("bCompile").onclick = () => {
  if (!selected) return;
  const icon = chosenIcon === "auto" ? "auto" : chosenIcon ? chosenIcon.path : null;
  startCompile(selected, $("mapName").value, $("quality").value, $("ground").checked, icon, baseVmf);
};

// Save as VMF: a Hammer file of the build
$("bVmf").onclick = async () => {
  if (!selected) return;
  const r = await api("export_vmf", selected, $("mapName").value, $("ground").checked, baseVmf);
  if (!r.ok) { hardySay(r.error || "Couldn't save the VMF.", "worried"); return; }
  let text = "Saved " + r.path + "\n\nOpen it in Hammer to keep working on it. Compile it with the same name (" + r.mapname + ") so the extras still work.";
  if (r.extras) text += "\n\nDupes, signs, mirrors and other Map Creator-only things are rebuilt by a lua_run when the map loads. Their files went into garrysmod/gmcc - pack that folder into the map (like you pack custom content) if you share it.";
  if (r.warnings.length) text += "\n\nSkipped / changed:\n- " + r.warnings.join("\n- ");
  $("cYes").textContent = "Open folder";
  $("cNo").textContent = "OK";
  const a = await confirmBox("Saved as VMF", text);
  $("cYes").textContent = "Yes";
  $("cNo").textContent = "Cancel";
  if (a.yes) api("open_vmf_folder");
  hardySay("There's your VMF! Now you can open it in Hammer.", "grin");
};

function openProgress(title, steps) {
  logLen = 0;
  $("pLog").textContent = "";
  $("pTitle").textContent = title;
  $("pSteps").style.gridTemplateColumns = "repeat(" + steps.length + ", 1fr)";
  $("pSteps").innerHTML = steps.map((s, i) => `<span data-s="${i + 1}">${esc(s)}</span>`).join("");
  $("pBar").classList.remove("fail");
  hide("pResult"); hide("bClose"); hide("bOpenMaps"); hide("bLogs"); hide("bWsOpen"); show("bCancel"); $("bCancel").disabled = false;
  $("pLogBox").open = false;
  show("mProgress");
}

async function poll() {
  const p = await api("progress", logLen);
  if (!p) return;
  $("pStage").textContent = p.stage;
  $("pFill").style.width = Math.round(p.pct) + "%";
  $("pBar").setAttribute("aria-valuenow", Math.round(p.pct));
  document.querySelectorAll("#pSteps span").forEach((el) => {
    const s = +el.dataset.s;
    el.className = s < p.step || (p.done && p.ok) ? "done" : s === p.step && !p.done ? "now" : "";
  });
  const m = Math.floor(p.elapsed / 60), sec = p.elapsed % 60;
  $("pTime").textContent = "Time: " + (m ? m + " min " : "") + sec + " s";
  if (p.log.length) {
    const pre = $("pLog");
    pre.textContent += p.log.join("\n") + "\n";
    pre.scrollTop = pre.scrollHeight;
  }
  logLen = p.logLen;
  if (!p.done) { setTimeout(poll, 400); return; }
  finishCompile(p);
}

function finishCompile(p) {
  hide("bCancel"); show("bClose");
  const box = $("pResultBox");
  let html = "";
  if (p.ok && p.kind === "workshop") {
    $("pTitle").textContent = "It's on the Workshop!";
    html = p.workshopId
      ? `<b>${esc(p.map)} is on the Steam Workshop.</b><br>Open its page to check the visibility (Public / Friends / Hidden), add a description and screenshots.`
      : `<b>${esc(p.map)} was uploaded.</b>`;
    if (p.workshopId) { show("bWsOpen"); $("bWsOpen").onclick = () => api("open_url", "https://steamcommunity.com/sharedfiles/filedetails/?id=" + p.workshopId); }
    hardySay("You're published! Go share the link with your friends!", "love");
  } else if (p.ok) {
    $("pTitle").textContent = "Done!";
    html = `<b>maps/${esc(p.map)}.bsp is ready.</b><br>In Garry's Mod, start a new game and pick <b>${esc(p.map)}</b>, or type <code>map ${esc(p.map)}</code> in the console.`;
    show("bOpenMaps");
    hardySay(p.warnings.length ? "Your map's done! A few things got skipped, they're listed in the window." : "Your map's done! Go try it out!", p.warnings.length ? "wink" : "love");
  } else {
    $("pBar").classList.add("fail");
    $("pTitle").textContent = p.error === "Cancelled." ? "Cancelled" : "Something went wrong";
    html = `<b>${esc(p.error)}</b>`;
    if (p.tips.length) html += "<ul>" + p.tips.map((t) => `<li>${esc(t)}</li>`).join("") + "</ul>";
    if (p.error !== "Cancelled.") {
      html += '<p class="note">The log below has the details. If you\'re stuck, send a screenshot of it.</p>';
      $("pLogBox").open = true;
      show("bLogs");
      hardySay(p.kind === "workshop" ? "The upload didn't work. Is Steam open?" : "Uh oh. Check the log in the window - the first error is usually the important one.", "worried");
    } else hardySay("Okay, stopped.", "sleepy");
  }
  if (p.warnings.length) html += '<p style="margin:8px 0 0"><b>Skipped / changed:</b></p><ul>' + p.warnings.map((w) => `<li>${esc(w)}</li>`).join("") + "</ul>";
  if (p.ok && p.kind !== "workshop") html += needsHtml(p.needs, "This map uses models from these addons:");
  box.innerHTML = html;
  show("pResult");
  refresh().then(() => { if (selected) checkName(); });
}

$("bCancel").onclick = () => { $("bCancel").disabled = true; $("pStage").textContent = "Cancelling..."; api("cancel"); };
$("bClose").onclick = () => hide("mProgress");
$("bOpenMaps").onclick = () => api("open_folder", "maps");
$("bLogs").onclick = () => api("open_folder", "logs");

// ------------------------------------------------------------ compiled map actions
function confirmBox(title, text, checkText) {
  return new Promise((resolve) => {
    $("cTitle").textContent = title;
    $("cText").textContent = text;
    $("cCheckRow").hidden = !checkText;
    $("cCheck").checked = false;
    $("cCheckText").textContent = checkText || "";
    show("mConfirm");
    $("cYes").onclick = () => { hide("mConfirm"); resolve({ yes: true, check: $("cCheck").checked }); };
    $("cNo").onclick = () => { hide("mConfirm"); resolve({ yes: false }); };
  });
}

async function mapAction(a, map) {
  const m = S.maps.find((x) => x.map === map);
  if (a === "update") {
    startCompile(m.save, map, m.quality, m.ground, null);
  } else if (a === "icon") {
    iconFor = map;
    openIconPicker();
  } else if (a === "workshop") {
    openWorkshop(map);
  } else if (a === "wsview") {
    api("open_url", "https://steamcommunity.com/sharedfiles/filedetails/?id=" + m.workshopId);
  } else if (a === "remove") {
    const r = await confirmBox("Remove " + map + "?", "Take this map off GMCC's list?", "Also delete maps/" + map + ".bsp and its icon");
    if (r.yes) { await api("forget_map", map, r.check); refresh(); }
  }
}

// ------------------------------------------------------------ addons the map needs
function needsHtml(needs, intro) {
  if (!needs || !needs.length) return "";
  const items = needs.map((a) => a.id
    ? `<li><a href="#" data-ws="${esc(a.id)}">${esc(a.title)}</a></li>`
    : `<li>${esc(a.title)} <em>(not from the Workshop)</em></li>`).join("");
  return `<div class="needs"><p><b>${intro}</b></p><ul>${items}</ul><p class="note">On your map's Workshop page: <b>Add/Remove Required Items</b> and add these, so players get them automatically. Without them they see ERROR signs.</p></div>`;
}
document.addEventListener("click", (ev) => {
  const a = ev.target.closest("a[data-ws]");
  if (!a) return;
  ev.preventDefault();
  api("open_url", "https://steamcommunity.com/sharedfiles/filedetails/?id=" + a.dataset.ws);
});

// ------------------------------------------------------------ Steam Workshop
let wsMap = null;
async function openWorkshop(map) {
  wsMap = map;
  const w = await api("workshop_info", map);
  $("wTitle").textContent = w.id ? "Update " + map + " on the Workshop" : "Upload " + map + " to the Workshop";
  const tagged = /\s*\[GMC\]\s*/i.test(w.title || "");
  $("wName").value = (w.title || "").replace(/\s*\[GMC\]\s*/ig, " ").trim();
  $("wGmc").checked = tagged || !w.id;
  $("wIcon").src = w.icon || "img/g.png";
  $("wChangesRow").hidden = !w.id;
  $("wNewRow").hidden = !w.id;
  $("wNew").checked = false;
  $("wChanges").value = "";
  $("wErr").textContent = w.tools ? "" : "Couldn't find gmad.exe / gmpublish.exe in Garry's Mod's bin folder.";
  $("wGo").disabled = !w.tools;
  $("wGo").lastChild.textContent = w.id ? "Update on Workshop" : "Upload to Workshop";
  const box = $("wTags");
  box.innerHTML = w.allTags.map((t) => `<label class="${w.tags.includes(t) ? "on" : ""}"><input type="checkbox" value="${t}"${w.tags.includes(t) ? " checked" : ""}>${t}</label>`).join("");
  box.querySelectorAll("input").forEach((cb) => (cb.onchange = () => {
    const on = [...box.querySelectorAll("input:checked")];
    if (on.length > 2) cb.checked = false; // the Workshop allows 2
    box.querySelectorAll("label").forEach((l) => l.classList.toggle("on", l.querySelector("input").checked));
  }));
  $("wNeeds").innerHTML = needsHtml(w.needs, "Players need these addons:");
  show("mWorkshop");
  hardySay(w.id ? "Updating your map? Write what changed so people know!" : "Ooh, going public! Make sure Steam is open.", "wow");
}
$("wCancel").onclick = () => hide("mWorkshop");
$("wGo").onclick = async () => {
  const tags = [...$("wTags").querySelectorAll("input:checked")].map((c) => c.value);
  let title = $("wName").value.trim();
  if ($("wGmc").checked) title = title + " [GMC]";
  const r = await api("workshop_upload", wsMap, title, tags, $("wChanges").value, $("wNew").checked);
  if (!r.ok) { $("wErr").textContent = r.error; return; }
  hide("mWorkshop");
  openProgress("Uploading " + wsMap, ["Pack (gmad)", "Upload to Steam (gmpublish)"]);
  hardySay("Uploading to Steam... this depends on your internet.", "think");
  poll();
};

// ------------------------------------------------------------ icons
async function useIcon(pick) {
  if (iconFor) {
    const r = await api("set_icon", iconFor, pick === "auto" ? "auto" : pick.path);
    if (!r.ok) hardySay(r.error, "worried");
    iconFor = null;
    hide("mIcon");
    refresh();
    return;
  }
  chosenIcon = pick;
  hide("mIcon");
  checkName();
}

async function openIconPicker() {
  $("iTitle").textContent = iconFor ? "New icon for " + iconFor : "Pick an icon";
  $("shotGrid").innerHTML = "";
  $("shotNote").textContent = "Loading...";
  $("pathRow").hidden = inWindow();
  show("mIcon");
  const shots = await api("screenshots");
  $("shotNote").textContent = shots.length ? "Click one to use it." : "No screenshots yet. Press F5 in Garry's Mod to take one.";
  const grid = $("shotGrid");
  const auto = document.createElement("button");
  auto.title = "GMC-style icon";
  auto.innerHTML = `<img alt="GMC-style icon" src="${await api("auto_icon_preview", iconFor || $("mapName").value || "mc_map")}">`;
  auto.onclick = () => useIcon("auto");
  grid.appendChild(auto);
  shots.forEach((s) => {
    const b = document.createElement("button");
    b.innerHTML = `<img alt="" src="${s.preview}">`;
    b.onclick = async () => { const r = await api("preview_icon", s.path); if (r.ok) useIcon(r); };
    grid.appendChild(b);
  });
}

$("bIconShots").onclick = () => { iconFor = null; openIconPicker(); };
$("bIconAuto").onclick = () => { chosenIcon = "auto"; checkName(); };
$("bIconPick").onclick = async () => {
  if (!inWindow()) { iconFor = null; openIconPicker(); return; }
  const r = await api("browse_icon");
  if (r.ok) { chosenIcon = r; checkName(); } else if (r.error) hardySay(r.error, "worried");
};
$("bIconPath").onclick = async () => { const r = await api("preview_icon", $("iconPath").value); if (r.ok) useIcon(r); else $("shotNote").textContent = r.error; };
$("bIconCancel").onclick = () => { iconFor = null; hide("mIcon"); };
$("bShotsFolder").onclick = () => api("open_folder", "screenshots");

// ------------------------------------------------------------ setup / toolbar
$("gmodChip").onclick = () => { if (!S.gmod || !S.tools) show("mSetup"); };
$("bSetupClose").onclick = () => hide("mSetup");
$("bToolsUse").onclick = async () => toolsResult(await api("set_tools", $("toolsPath").value));
$("bToolsBrowse").onclick = async () => { const r = await api("browse_tools"); if (!r.cancelled) toolsResult(r); else $("toolsErr").textContent = "No folder picker here - paste the folder's path in the box."; };
function toolsResult(r) {
  $("toolsErr").textContent = r.ok ? "" : (r.error || "");
  if (r.ok) refresh().then(() => { if (S.tools) { hide("mSetup"); hardySay("Compile tools found! You're good to go.", "grin"); } });
}
$("bFindAgain").onclick = async () => { const r = await api("find_gmod_again"); setupResult(r); };
$("bBrowse").onclick = async () => {
  if (!inWindow()) { $("setupErr").textContent = "Paste the folder path in the box above."; return; }
  const r = await api("browse_gmod"); if (!r.cancelled) setupResult(r);
};
$("bUsePath").onclick = async () => setupResult(await api("set_gmod", $("gmodPath").value));
function setupResult(r) {
  if (r.ok) { hide("mSetup"); $("setupErr").textContent = ""; refresh(); hardySay("Found it! Now pick a save on the left.", "grin"); }
  else $("setupErr").textContent = r.error || "";
}
$("bRefresh").onclick = () => { if (!started) tryStart(); else refresh(); };
$("bMaps").onclick = () => api("open_folder", "maps");
$("bSaves").onclick = () => api("open_folder", "saves");
$("bDark").onclick = async () => { await api("set_pref", "dark", !S.dark); refresh(); };
$("bHardy").onclick = async () => { await api("set_pref", "hardy", !S.hardy); await refresh(); if (S.hardy) hardySay("I'm back!", "grin"); };
$("bHelp").onclick = () => show("mHelp");
$("bHelpClose").onclick = () => hide("mHelp");
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    ["mHelp", "mIcon", "mConfirm"].forEach(hide);
    hide("hardyMenu");
  }
  if (e.key === "F5") { e.preventDefault(); refresh(); }
});

// ------------------------------------------------------------ Hardy
const TIPS = [
  "Press Update next to a map after you change your build in Map Creator. It keeps the same name and icon.",
  "Fast preview is great for checking your map quickly. Use Final when you're happy with it.",
  "Put a Spawn point node in your build, or players start in the middle of the biggest floor.",
  "Light nodes become real baked lights. They look way better in the compiled map!",
  "Take a screenshot in Garry's Mod with F5, then pick it as your map icon.",
  "If you built on top of a map like gm_flatgrass, tick 'Add grass ground' so you don't fall into the void.",
  "Compiled maps work in Sandbox and with friends, because they're real maps.",
  "Buttons, trigger zones and timers keep their links. They become real Hammer outputs.",
  "Your own pictures from the Assets tab get packed inside the map, so friends see them too.",
  "Dupes and welds come along too! They get rebuilt a second after the map loads, so contraptions might pop in.",
  "Mirrors and camera screens work in compiled maps, even with friends. Only the 2 closest of each update, to keep it smooth.",
];
const FACTS = [
  "Hammer, Valve's map editor, has been around since 1996. It used to be called Worldcraft.",
  "vbsp builds the walls, vvis works out what you can see from where, and vrad bakes the lighting. That's what the three steps are!",
  "A Source map can only be about 32,768 units wide. That's roughly 600 metres.",
  "Hippos kill about 500 people a year in Africa - way more than lions do.",
  "Octopuses have three hearts and blue blood.",
  "Honey never goes bad. Edible honey has been found in ancient Egyptian tombs.",
  "Wombat poop is cube-shaped.",
  "Garry's Mod started out as a Half-Life 2 mod in 2004.",
  "Sea otters hold hands while they sleep so they don't float apart.",
];
const JOKES = [
  "I'd tell you a Hammer joke, but it would take three hours to compile.",
  "Why did the map go to therapy? It had a leak it couldn't talk about.",
  "What's vrad's favourite song? Here Comes the Sun.",
  "My map has great lighting. It's just very... baked.",
  "Why don't skeletons build mazes? They don't have the guts to get lost.",
];
let bubbleTimer = 0;
function hardySay(text, face, buttons) {
  if (S && !S.hardy) return;
  $("hardyFace").src = "img/" + (face || "happy") + ".png";
  $("bubbleText").textContent = text;
  const bb = $("bubbleBtns");
  bb.innerHTML = "";
  (buttons || []).forEach(([label, fn]) => {
    const b = document.createElement("button");
    b.className = "btn small";
    b.textContent = label;
    b.onclick = () => { hide("bubble"); fn(); };
    bb.appendChild(b);
  });
  show("bubble");
  clearTimeout(bubbleTimer);
  bubbleTimer = setTimeout(() => { hide("bubble"); $("hardyFace").src = "img/happy.png"; }, Math.max(6000, text.length * 70));
}
const pick = (a) => a[Math.floor(Math.random() * a.length)];
$("hardyBtn").onclick = (e) => { e.stopPropagation(); $("hardyMenu").hidden = !$("hardyMenu").hidden; };
document.addEventListener("click", (e) => { if (!$("hardyMenu").contains(e.target)) hide("hardyMenu"); });
$("hardyMenu").querySelectorAll("button").forEach((b) => (b.onclick = async () => {
  hide("hardyMenu");
  const h = b.dataset.h;
  if (h === "tip") hardySay(pick(TIPS), "wink");
  else if (h === "fact") hardySay("Fun fact: " + pick(FACTS), "nerd");
  else if (h === "joke") hardySay(pick(JOKES), "laugh");
  else if (h === "what") {
    if (!S.gmod) hardySay("First, show me where Garry's Mod is. Click the red box at the top.", "think");
    else if (!S.saves.length) hardySay("You don't have any saves yet! Build something in Garry's Map Creator and press Ctrl+S, then click Refresh.", "think");
    else if (!selected) hardySay("Click one of your saves on the left, then press the green Compile button.", "happy");
    else hardySay("Give your map a name, pick an icon if you want, then press the green button. I'll wait!", "grin");
  } else if (h === "hide") { await api("set_pref", "hardy", false); refresh(); }
}));

// ------------------------------------------------------------ start
async function start() {
  await refresh();
  if (S.gmod && S.saves.length) hardySay("Hi! I'm Hardy. Pick a save and I'll help you turn it into a real map!", "happy");
  else if (S.gmod) hardySay("Hi! I'm Hardy. Make a save in Garry's Map Creator first, then it shows up here.", "think");
  setInterval(() => { if (document.visibilityState === "visible" && $("mProgress").hidden) refresh(); }, 15000);
}
// The window's link to Python can be ready before or after this script runs,
// so keep checking (and also listen for the ready event) and start once.
let started = false;
function apiReady() {
  return window.pywebview && window.pywebview.api && typeof window.pywebview.api.state === "function";
}
function tryStart() {
  if (started) return;
  if (apiReady() || window.location.protocol.startsWith("http")) {
    started = true;
    start().catch((e) => {
      $("gmodChip").textContent = "Something went wrong starting up - click Refresh";
      $("gmodChip").className = "chip bad";
      console.error(e);
    });
  }
}
window.addEventListener("pywebviewready", tryStart);
tryStart();
const startTimer = setInterval(() => { if (started) clearInterval(startTimer); else tryStart(); }, 100);
