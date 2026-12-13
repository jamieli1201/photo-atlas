"use strict";

// Desktop controls reuse the browser catalog, filters, selection and review actions.
let desktop, deskData, task, deskQuery = "", gridActive = false, zones = [], scan, sources = [];
let savedTimer, previewDraft, mapInset, insetTicket = 0, zoom = 1, currentTab, publicSelection;
const panel = el("panel");
const handle = (id, fn) => { el(id).onclick = guard(fn); };
const guard = fn => async event => {
  try { await fn(event); } catch (err) { notify(err.message); }
};
function make(tag, text, action) {
  const element = document.createElement(tag);
  element.textContent = text;
  if (action) element.onclick = guard(action);
  return element;
}
function notify(message) {
  message = plainWords(message);
  if (panel.open) el("panel-error").textContent = message;
  else {
    el("notice").hidden = false;
    el("notice").firstElementChild.textContent = message;
  }
}
function reopen(message) {
  if (message) sessionStorage.setItem("notice", message);
  location.reload();
}
async function command(action, body = {}) {
  const res = await fetch("./desktop", {method:"POST", headers:{"Content-Type":"application/json"},
                                        body:JSON.stringify({action,...body})});
  if (!res.ok && !res.headers.get("Content-Type")?.includes("json")) throw new Error("Restart Photo Atlas to reconnect.");
  const result = await res.json();
  if (!res.ok) throw new Error(result.error || "Please try again.");
  return result;
}
const pick = kind => command("pick", {kind});
async function follow(id, title) {
  for (;;) {
    const state = await command("status");
    if (state.id !== id) throw new Error("Task changed. Check your trip.");
    task = state;
    const bar = el("task-progress");
    el("task").hidden = false;
    bar.max = state.total || 1;
    if (state.total) bar.value = state.done;
    else bar.removeAttribute("value");
    const frozen = ["paused","pausing"].includes(state.status);
    const phase = plainWords(state.phase);
    el("task-label").textContent = title + " · " + phase + (state.total ?
      " · " + state.done.toLocaleString() + " / " + state.total.toLocaleString() : "") +
      (state.status === "running" ? "" : " · " + state.status);
    el("pause-task").textContent = frozen ? "Resume" : "Pause";
    el("pause-task").disabled = el("stop-task").disabled = state.status === "cancelling";
    if (state.status === "finished") return state.result;
    if (["cancelled", "failed"].includes(state.status)) throw new Error(phase);
    await new Promise(resolve => setTimeout(resolve, 300));
  }
}
async function job(name, args = {}, background = false, existing = null) {
  if (task) throw new Error("A task is already running.");
  task = {};
  el("panel-error").textContent = "";
  el("notice").hidden = true;
  try {
    const {id, title} = existing || await command(name, args);
    if (background) panel.close();
    const value = await follow(id, title);
    if (typeof value === "string" && !["demo","import","select-public"].includes(name)) {
      if (name === "download-update" && panel.open && currentTab === "health") {
        el("update-result").textContent = value;
        el("update-result").scrollIntoView({block:"center"});
      } else notify(value);
    }
    return value;
  } catch (error) {
    if (["import","tracks","index"].includes(name) && task?.id) reopen(error.message);
    throw error;
  } finally {
    task = null;
    el("task").hidden = true;
  }
}
function showPanel(id, title) {
  pauseJourney();
  releaseMap();
  el("panel-error").textContent = "";
  el("panel-title").textContent = title;
  for (const child of el("panel-body").children) child.hidden = child.id !== id;
  if (id !== "share-home") restorePrivacy();
  panel.dataset.screen = id;
  if (id !== "clocks") el("clock-answers").hidden = true;
  panelSteps(id);
  panel.append(el("task"));
  if (!panel.open) panel.showModal();
  panel.scrollTop = 0;
}
function gridMode(on) {
  gridActive = on;
  el("grid").hidden = !on || !strip.length;
  el("map-shell").hidden = on;
  el("show-map").setAttribute("aria-pressed", String(!on));
  el("show-grid").setAttribute("aria-pressed", String(on));
  if (on) fillGrid();
  else refreshMap();
}
function syncGrid(index) {
  const last = el("grid").querySelector('[aria-pressed="true"]');
  last?.setAttribute("aria-pressed","false");
  if (gridActive) {
    const active = el("grid").children[index];
    active?.setAttribute("aria-pressed","true");
    active?.scrollIntoView({block:"nearest"});
  }
  el("zoom-open").hidden = !strip[index]?.has_preview;
  el("detail").scrollTop = 0;
}
function fillGrid() {
  const group = document.createDocumentFragment();
  strip.forEach((p,i) => {
    const button = make("button", p.has_preview ? "" : p.kind === "video" ? "Video" : "No preview", () => choose(i));
    button.title = p.name;
    button.setAttribute("aria-label",p.name);
    button.setAttribute("aria-pressed", String(i === selected));
    if (p.has_preview) {
      const image = new Image();
      image.loading = "lazy";
      image.decoding = "async";
      image.alt = "";
      image.src = thumbnail(p);
      button.append(image);
      button.ondblclick = openLight;
    }
    group.append(button);
  });
  el("grid").replaceChildren(group);
  syncGrid(selected);
}
function tripsList() {
  return [...new Map(items.map(p => [p.trip,p.trip_label]))];
}
function refreshDesktop() {
  const scope = el("scope").value, review = scope === "review";
  const active = scope === "public" ? "public-open" :
    ranking || deskQuery ? "search-open" : "all-trips";
  for (const b of document.querySelectorAll("#sidebar nav button")) {
    if (b.id === active) b.setAttribute("aria-current","page");
    else b.removeAttribute("aria-current");
  }
  el("section-name").textContent = review ? (unplacedOnly ? "Unplaced photos" : "Check pins") : active === "public-open" ? "Website picks" :
    active === "search-open" ? "Search results" : el("trip").value ? el("trip").selectedOptions[0].text : "Trips";
  el("pending").textContent = items.filter(p => p.confidence !== "Verified").length;
  el("marked").textContent = items.filter(p => p.public).length;
  el("totals").textContent = strip.length + (strip.length === 1 ? " item · " : " items · ") +
    strip.filter(located).length + " mapped" +
    (desktop.demo ? " · Sample trip" : "");
  el("queue-tip").hidden = !review;
  refreshGuide(review);
  renderResult();
  el("nothing").hidden = !!strip.length;
  el("nothing").textContent = review ? "No more photos to review in this selection." :
    scope === "public" ? "Choose Include on website map on a photo to include it here." : "No matches. Reset the filters or change your search.";
  el("clock-open").hidden = !groups.length;
  el("clock-open").textContent = "Camera clocks · " + el("clock-count").textContent;
  el("grid").hidden = !gridActive || !strip.length;
  if (gridActive) fillGrid();
  const photos = new Map();
  for (const p of items) if (!photos.has(p.trip) || !photos.get(p.trip).has_preview) photos.set(p.trip,p);
  el("trip-list").replaceChildren(...tripsList().reverse().map(([id,name]) => {
    const b = make("button", "", () => {
      resetView();
      el("trip").value = String(id);
      applyFilters();
    });
    if (String(id) === el("trip").value) b.setAttribute("aria-current","page");
    if (photos.get(id).has_preview) {
      const image = new Image();
      image.loading = "lazy";
      image.src = thumbnail(photos.get(id));
      image.alt = "";
      b.append(image);
    }
    b.append(make("span",name));
    return b;
  }));
}
function magnify(level) {
  zoom = Math.min(8,Math.max(1,level));
  const scroller = el("light-scroll");
  el("large").style.width = el("large").style.height = (zoom*100)+"%";
  el("zoom-fit").textContent = zoom === 1 ? "Fit" : Math.round(zoom*100)+"%";
  scroller.scrollTo((scroller.scrollWidth-scroller.clientWidth)/2,(scroller.scrollHeight-scroller.clientHeight)/2);
}
function openLight() {
  const photo = strip[selected];
  if (!photo?.has_preview) return;
  el("light-title").textContent = photo.name;
  el("large").alt = photo.name;
  el("large").src = "./large/"+photo.id+".jpg";
  if (!el("light").open) el("light").showModal();
  magnify(1);
}
function browse(delta) {
  let i = selected + delta;
  if (el("light").open) while (strip[i] && !strip[i].has_preview) i += delta;
  if (!strip[i]) return;
  choose(i);
  if (el("light").open) openLight();
}
function deskKeys(event) {
  if (event.key === "Enter" && event.target.matches("button") && event.target.id !== "queue-open" &&
      event.target.id !== "check-more" && !event.target.closest("#pin-actions")) return;
  if (event.defaultPrevented || event.ctrlKey || event.metaKey || event.altKey ||
      event.target.matches("input, select, textarea") || document.querySelector("dialog[open]:not(#light)")) return;
  const key = event.key.toLowerCase();
  if (key === "arrowright" || key === "arrowleft") browse(key === "arrowright" ? 1 : -1);
  else if (el("light").open) {
    if (key === "+" || key === "=" || key === "-") magnify(zoom * (key === "-" ? .67 : 1.5));
    else return;
  } else if (el("scope").value === "review" && strip.length && !saving && el("position").hidden) {
    if (key === "enter") el(el("confirm").hidden ? "move-pin" : "right-pin").click();
    else if (key === "m") el("move-pin").click();
    else if (key === "s") el("skip").click();
    else return;
  } else return;
  event.preventDefault();
}

function releaseMap() {
  insetTicket++;
  mapInset?.remove();
  mapInset = null;
}
function circles(rows) {
  return rows.map(z => ({type:"Feature",properties:{},geometry:{type:"Polygon",coordinates:[
    Array.from({length:97},(_,i) => {
      const a = 2*Math.PI*i/96;
      const arc = z.radius_m/6371000, lat = z.lat*Math.PI/180;
      const y = Math.asin(Math.sin(lat)*Math.cos(arc)+Math.cos(lat)*Math.sin(arc)*Math.cos(a));
      const x = Math.atan2(Math.sin(a)*Math.sin(arc)*Math.cos(lat),Math.cos(arc)-Math.sin(lat)*Math.sin(y));
      return [z.lon+x*180/Math.PI,y*180/Math.PI];
    })]}}));
}
function candidateZone() {
  const [lat,lon,radius_m] = ["zone-lat","zone-lon","zone-size"].map(id => el(id).valueAsNumber);
  return Math.abs(lat)<=90 && Math.abs(lon)<=180 && radius_m>0 && radius_m<=21000000 ? {lat,lon,radius_m} : null;
}
function paintZones() {
  const pending = candidateZone();
  mapInset?.getSource("atlas-zones")?.setData({type:"FeatureCollection",features:circles(pending ? [...zones,pending] : zones)});
  el("zones").replaceChildren(...zones.map((z,i) => {
    const row = make("div","");
    row.append(make("button",placeName(z) + " · " + z.radius_m + " m", () =>
      mapInset?.jumpTo({center:[z.lon,z.lat],zoom:13})), make("button","Remove", () => {
      zones.splice(i,1);
      paintZones();
    }));
    return row;
  }));
}
async function inset(container, draft) {
  releaseMap();
  const ticket = insetTicket;
  const area = el(container);
  area.replaceChildren();
  try {
    const api = await import("./vendor/maplibre-gl.mjs");
    if (!document.querySelector('link[href="./vendor/maplibre-gl.css"]')) {
      const css = document.createElement("link");
      css.rel = "stylesheet"; css.href = "./vendor/maplibre-gl.css"; document.head.append(css);
    }
    api.setWorkerUrl(new URL("./vendor/maplibre-gl-worker.mjs", location.href).href);
    const points = draft ? draft.photos.filter(located) : zones.length ? zones : items.filter(located);
    const pack = deskData.packs.find(p => p.id === el("basemap").value) || deskData.packs[0];
    let style = {version:8, sources:{}, layers:[]};
    if (pack) {
      const {Protocol} = await import("./offline/pmtiles.mjs");
      api.addProtocol("pmtiles", new Protocol().tile);
      style = packStyle(pack);
    }
    if (ticket !== insetTicket) return;
    const v = new api.Map({container:area,style,center:[-98,39],zoom:2,dragRotate:false});
    if (!pack && (desktop.offline || el("local-only").checked)) {
      const readout = make("span","");
      readout.className = "map-readout";
      const center = () => {
        const p = v.getCenter().wrap();
        readout.textContent = "Center · "+p.lat.toFixed(4)+", "+p.lng.toFixed(4)+" · Load a pack for streets";
      };
      v.on("move",center);
      center();
      area.append(readout);
    }
    mapInset = v;
    satelliteControl(v,area);
    v.addControl(new api.NavigationControl({showCompass:false}));
    if (points.length) v.fitBounds(bounds(points),{padding:40,maxZoom:13,animate:false});
    else if (pack) v.fitBounds(pack.bounds,{padding:20,animate:false});
    if (!draft) v.on("click", e => {
      el("zone-lat").value = e.lngLat.lat.toFixed(6);
      el("zone-lon").value = nearby(e.lngLat.lng,0).toFixed(6);
      paintZones();
    });
    const accent = getComputedStyle(document.documentElement).getPropertyValue("--accent").trim();
    const draw = () => {
      if (ticket !== insetTicket || v.getSource("atlas-zones")) return;
      v.addSource("atlas-zones",{type:"geojson",data:{type:"FeatureCollection",features:[]}});
      v.addLayer({id:"circles",type:"fill",source:"atlas-zones",paint:{"fill-color":accent,"fill-opacity":.28}});
      v.addLayer({id:"rings",type:"line",source:"atlas-zones",paint:{"line-color":accent,"line-width":2}});
      if (!draft) return paintZones();
      const features = (draft.routes || []).map(line => ({type:"Feature",properties:{},geometry:{
        type:"LineString",coordinates:line.points.map(p=>[p.lon,p.lat])}}));
      v.addSource("atlas-routes",{type:"geojson",data:{type:"FeatureCollection",features}});
      v.addLayer({id:"public-lines",type:"line",source:"atlas-routes",paint:{"line-color":accent,"line-width":3}});
    };
    v.on("style.load",draw);
    if (v.isStyleLoaded()) draw();
    if (draft) draft.photos.forEach((p,i) => {
      if (!located(p)) return;
      const pin = make("button",String(i+1),()=>selectPublic(i));
      pin.className = "draft-pin";
      pin.title = "Show website photo " + (i+1);
      new api.Marker({element:pin}).setLngLat([p.lon,p.lat]).addTo(v);
    });
    if (!pack && !desktop.offline && !el("local-only").checked) {
      try {
        const response = await fetch(styleUrl,{referrerPolicy:"no-referrer"});
        if (response.ok && ticket === insetTicket) v.setStyle(await response.json(),{diff:false});
      } catch { /* Coordinates and circles remain usable offline. */ }
    }
  } catch {
    if (ticket === insetTicket) area.textContent = draft ? "Map unavailable. Rounded coordinates appear below." :
      "Map unavailable. Enter the center coordinates below.";
  }
}
function preferences(tab = "storage") {
  showPanel("preferences", "Settings");
  el("current-path").textContent = desktop.root;
  el("remember-trips").checked = desktop.remember;
  el("sat-key").value = "";
  el("sat-key").placeholder = desktop.hasKey ? "Key saved" : "Paste key";
  el("clear-key").disabled = !desktop.hasKey;
  el("local-only").checked = desktop.offline;
  el("local-only").disabled = desktop.locked;
  el("app-version").textContent = desktop.version;
  el("allow-updates").checked = desktop.updates;
  resetUpdates();
  el("use-ai").checked = desktop.enabled;
  el("gpu-option").hidden = !desktop.windows;
  el("ai-summary").textContent = desktop.weights ? "Search model saved locally." : "Search model not downloaded.";
  el("run-index").disabled = !desktop.enabled || !desktop.tools || !desktop.weights || !items.length;
  el("config-error").textContent = desktop.configError;
  el("grid-km").value = desktop.grid;
  zones = desktop.zones.slice();
  el("pack-list").textContent = desktop.maps.map(p=>p.name + " · " + (p.size/1e6).toFixed(1) + " MB").join(" / ") || "No packs yet. Coordinates work without a map.";
  for (const id of ["zone-lat","zone-lon"]) el(id).value = "";
  el("xmp").disabled = !items.length;
  tabTo(tab);
}
function tabTo(tab) {
  currentTab = tab;
  for (const button of document.querySelectorAll("[data-tab]")) {
    const selected = button.dataset.tab === tab;
    el(button.dataset.tab).hidden = !selected;
    button.setAttribute("aria-pressed",String(selected));
  }
  if (tab === "privacy") {
    paintZones();
    inset("zone-map");
  } else releaseMap();
}
function resetUpdates() {
  const offline = desktop.offline || el("local-only").checked;
  el("allow-updates").disabled = offline;
  el("check-update").disabled = offline || !desktop.updates;
  el("update-hint").textContent = offline ? "Update checks are off in Offline only mode." :
    "Check GitHub for stable releases on request. Your photos stay on this device. You install updates yourself.";
  el("release").hidden = el("download-update").disabled = true;
  el("release-notes").textContent = el("update-result").textContent = el("expected-sum").textContent = "";
}
function bindUpdates() {
  el("local-only").onchange = resetUpdates;
  const consent = el("allow-updates");
  consent.onchange = guard(async () => {
    consent.disabled = true;
    try {
      const result = await command("update-consent",{allow:consent.checked});
      desktop.updates = result.updates;
    } finally {
      consent.checked = desktop.updates;
      resetUpdates();
    }
  });
  handle("check-update", async () => {
    resetUpdates();
    el("check-update").disabled = consent.disabled = true;
    try {
      const result = await job("check-update");
      if (!result.tag) {
        el("update-result").textContent = "You’re up to date.";
        return;
      }
      const size = result.size < 100000 ? "under 0.1 MB" : (result.size/1e6).toFixed(1) + " MB";
      el("update-result").textContent = result.tag + " available · " + size;
      el("release-notes").textContent = result.notes;
      el("expected-sum").textContent = result.sha256;
      el("download-update").dataset.tag = result.tag;
      el("release").hidden = el("download-update").disabled = false;
      el("release").scrollIntoView({block:"nearest"});
    } finally {
      if (el("local-only").checked) resetUpdates();
      else el("check-update").disabled = consent.disabled = false;
    }
  });
  handle("download-update",async () => {
    const button = el("download-update");
    button.disabled = consent.disabled = el("check-update").disabled = true;
    try {
      await job("download-update",{tag:button.dataset.tag});
    } finally {
      if (el("local-only").checked) resetUpdates();
      else button.disabled = consent.disabled = el("check-update").disabled = false;
    }
  });
}
function bindSettings() {
  bindUpdates();
  handle("settings-open", () => preferences());
  document.querySelectorAll("[data-tab]").forEach(b => b.onclick = () => tabTo(b.dataset.tab));
  handle("pick-library", async () => {
    const [path] = await pick("library");
    if (path) {
      await command("library",path);
      reopen();
    }
  });
  handle("save-settings", async () => {
    if (candidateZone()) {
      tabTo("privacy");
      throw new Error("Add the pending circle, or clear the latitude first.");
    }
    if (el("use-ai").checked && !desktop.tools) {
      tabTo("extras"); throw new Error("Choose Download AI pack, or uncheck Enable AI tools.");
    }
    await command("settings",{grid:el("grid-km").valueAsNumber,zones,
      offline:el("local-only").checked,enabled:el("use-ai").checked,remember:el("remember-trips").checked});
    reopen("Settings saved.");
  });
  handle("config-import",async () => {
    const [file] = await pick("config");
    if (file) {
      const result = await command("config",file);
      zones = result.zones;
      el("grid-km").value = result.grid;
      paintZones(); inset("zone-map");
    }
  });
  handle("add-zone",() => {
    const zone = candidateZone();
    if (!zone) throw new Error("Choose a center and a positive radius.");
    zones.push(zone);
    el("zone-lat").value = el("zone-lon").value = "";
    paintZones();
  });
  for (const id of ["zone-lat","zone-lon","zone-size"]) el(id).oninput = paintZones;
  handle("check",async () => {
    const result = await job("check");
    el("check-report").textContent = result.lines.map(plainWords).join("\n");
    el("fix").hidden = !result.fix;
  });
  handle("fix", () => tabTo("extras"));
  handle("download-ai", async () => {
    if (el("local-only").checked) throw new Error("Disable Offline only and save settings before downloading.");
    await job("ai",{cuda:el("cuda").checked});
    desktop = await command("info");
    el("use-ai").checked = true;
    el("ai-summary").textContent = "Search model saved. Save settings to use it.";
  });
  el("run-index").disabled = !desktop.enabled || !desktop.tools || !desktop.weights || !items.length;
  handle("run-index", async () => reopen(await job("index",{},true)));
  handle("index", () => {
    if (el("run-index").disabled) preferences("extras");
    else el("run-index").click();
  });
  handle("xmp",async () => {
    const [folder] = desktop.remember ? [{}] : await pick("destination");
    if (folder) await job("xmp",{key:folder.key},true);
  });
  handle("get-regions", async () => {
    if (el("local-only").checked) throw new Error("Disable Offline only and save settings before downloading.");
    const list = await job("regions");
    el("regions").replaceChildren(...list.map(([name,size])=>new Option(name+" · "+(size/1e6).toFixed(1)+" MB",JSON.stringify([name,size]))));
    el("region-row").hidden = false;
  });
  async function packReady() {
    desktop = await command("info");
    deskData = await readCatalog();
    el("pack-list").textContent = desktop.maps.map(p=>p.name).join(", ")+". Save settings to apply.";
  }
  handle("download-region",async () => {
    if (el("local-only").checked) throw new Error("Offline only is on.");
    const [region,size] = JSON.parse(el("regions").value);
    await job("download",{region,size});
    await packReady();
  });
  handle("pick-map",async () => {
    const files = await pick("pack");
    if (files.length) { await job("pack",{keys:files.map(f=>f.key)}); await packReady(); }
  });
  for (const key of ["demo-start","demo-signs","first-demo"]) handle(key, async () => {
    importFinished(await job("demo",{signs:key === "demo-signs"},true));
  });
  handle("end-demo",async () => {await command("home");reopen();});
}

function suggestedRows() {
  el("proposals").replaceChildren();
  el("pick-folder").textContent = sources.length ? "Choose more folders" : "Choose folders";
  const dates = scan.dates;
  if (scan.groups.length < 2) el("separate-trips").checked = false;
  const separate = el("separate-trips").checked && scan.groups.length > 1;
  el("separate-row").hidden = scan.groups.length < 2;
  if (sources.length) {
    const n = scan.groups.length;
    el("discovered").textContent = dates.length+" found · "+scan.unchanged+" previously imported · " +
      (separate ? n+" trips" : "One timeline for all dates");
    if (desktop.mac && !el("apple").dataset.chosen) {
      el("apple").checked = Boolean(scan.photosAccess && el("apple-from").value && !separate);
      el("apple-options").hidden = !el("apple").checked;
    }
  }
  scan.groups.forEach((group,i) => {
    const end = scan.groups[i+1]?.start ?? dates.length;
    const day = index => (dates[index] || "Undated").replace("T"," ");
    const row = make("div","");
    const input = document.createElement("input");
    input.maxLength = 100;
    input.placeholder = "Trip name";
    input.value = group.name;
    input.disabled = i > 0 && !separate;
    input.setAttribute("aria-label", "Trip name " + (i+1));
    input.oninput = () => { group.name = input.value; };
    row.append(input);
    if (dates.length) row.append(make("p", (end-group.start)+" items · "+day(group.start)+" – "+day(end-1)));
    if (i) row.append(make("button","Merge with previous", () => {scan.groups.splice(i,1);suggestedRows();}));
    if (end - group.start > 1) {
      const menu = document.createElement("select");
      menu.setAttribute("aria-label","Split before photo");
      menu.add(new Option("Split before…",""));
      for (let k=group.start+1;k<end;k++) menu.add(new Option(day(k)+" · "+(k+1),String(k)));
      menu.onchange = () => {
        if (!menu.value) return;
        el("separate-trips").checked = true;
        scan.groups.splice(i+1,0,{start:Number(menu.value),name:"Trip · "+day(Number(menu.value)).slice(0,10)});
        suggestedRows();
      };
      row.append(menu);
    }
    el("proposals").append(row);
  });
}
async function scanFolders() {
  el("begin-import").disabled = true;
  el("separate-row").hidden = true;
  scan = null;
  el("sources").replaceChildren(...sources.map((s,i) => {
    const button = make("button",s.name.split(/[\\/]/).filter(Boolean).at(-1) + "  ×",async () => {
      if (task) throw new Error("Wait for scanning to finish.");
      sources.splice(i,1);
      await scanFolders();
    });
    button.title = "Remove folder · " + s.name;
    button.setAttribute("aria-label", button.title);
    return button;
  }));
  el("proposals").replaceChildren();
  el("discovered").textContent = "";
  if (sources.length) {
    scan = await job("discover",{keys:sources.map(s=>s.key)});
    const stamped = scan.dates.filter(Boolean);
    el("apple-from").value = stamped[0]?.slice(0,10) || "";
    el("apple-to").value = stamped.at(-1)?.slice(0,10) || "";
    el("apple-options").hidden = !el("apple").checked;
    el("apple-summary").textContent = stamped.length ? el("apple-from").value + " – " + el("apple-to").value : "";
  } else {
    scan = {dates:[],groups:[{start:0,name:""}]};
    el("apple-summary").textContent = "";
    el("apple-from").value = el("apple-to").value = "";
    el("apple").checked = false;
    el("apple-options").hidden = true;
  }
  suggestedRows();
  el("begin-import").disabled = false;
}
async function addSources(paths, card=false) {
  if (task) throw new Error("Wait for scanning to finish.");
  if (!paths.length) return;
  for (const p of paths) if (!sources.some(s=>s.name === p.name)) sources.push(p);
  if (card || paths.some(p=>/(^|[\\/])DCIM([\\/]|$)/i.test(p.name))) el("copy-source").checked = true;
  await scanFolders();
}
async function detectCards() {
  const devices = await command("cards");
  el("devices").replaceChildren(...devices.map(p=>make("button","Import card · "+p.name,()=>addSources([p],true))));
}
function manage() {
  showPanel("management","Manage trips");
  const trips = tripsList();
  el("source-trip").replaceChildren(...trips.map(([id,name])=>new Option(name,String(id))));
  if (el("trip").value) el("source-trip").value = el("trip").value;
  el("source-trip").onchange = () => {
    const id = Number(el("source-trip").value);
    el("rename-value").value = el("source-trip").selectedOptions[0].text;
    el("merge-to").replaceChildren(...trips.filter(([key])=>key!==id).map(([id,name])=>new Option(name,String(id))));
    el("merge").disabled = trips.length < 2;
    const rows = items.filter(p=>p.trip===id).sort((a,b) =>
      (a.recorded || "~").localeCompare(b.recorded || "~") || a.name.localeCompare(b.name) || a.id-b.id);
    el("split-at").replaceChildren(...rows.slice(1).map(p=>new Option((p.recorded || "Undated")+" · "+p.name,String(p.id))));
    el("split").disabled = rows.length < 2;
  };
  el("source-trip").onchange();
}
function bindImport() {
  handle("new-trip",async () => {
    if (!desktop.remember && (desktop.resume || items.length) && !desktop.demo) return discardReview();
    await startFolders();
  });
  document.addEventListener("dragover",e=>{
    e.preventDefault();
    if (!items.length && !desktop.resume && !panel.open) el("empty").classList.add("dragging");
  });
  document.addEventListener("dragleave",e=>{
    if (!e.relatedTarget) el("empty").classList.remove("dragging");
  });
  document.addEventListener("drop",guard(async e=>{
    e.preventDefault();
    el("empty").classList.remove("dragging");
    if (task || saving || pendingQuick || desktop.demo || (panel.open && panel.dataset.screen !== "wizard"))
      throw new Error("Finish the current step first.");
    if (e.isTrusted && e.dataTransfer?.files && window.chrome?.webview?.postMessageWithAdditionalObjects) {
      window.chrome.webview.postMessageWithAdditionalObjects("FilesDropped", e.dataTransfer.files);
    }
    const dropped = await command("dropped");
    if (!dropped.length) throw new Error("Drop a folder or use Choose folders.");
    if (desktop.resume || (!desktop.remember && items.length)) throw new Error("Finish or clear the current review first.");
    if (panel.open && panel.dataset.screen === "wizard") await addSources(dropped);
    else {
      const info = await job("discover",{keys:dropped.map(p=>p.key)},true);
      if (!info.groups.length) throw new Error("No photos found in that folder.");
      // A drop is one trip. Only the explicit folder picker can request
      // additional Apple Photos originals or separate timelines.
      const copy = dropped.some(p=>/(^|[\\/])DCIM([\\/]|$)/i.test(p.name));
      const result = await job("import",{scan:info.scan,groups:[info.groups[0]],copy},true);
      importFinished(result);
    }
  }));
  async function startFolders() {
    if (desktop.demo) throw new Error("Return to your photos first.");
    if (task) throw new Error("Wait for the current task to finish.");
    sources = [];
    showPanel("wizard","Add photos");
    delete el("apple").dataset.chosen;
    el("import-more").open = false;
    el("separate-trips").checked = false;
    el("apple-box").hidden = !desktop.mac;
    el("apple-options").hidden = true;
    for (const id of ["apple","refresh-source","copy-source"]) el(id).checked = false;
    for (const id of ["apple-from","apple-to","album"]) el(id).value = "";
    await scanFolders();
    await detectCards();
    if (panel.open && panel.dataset.screen === "wizard") {
      const folders = await pick("folder");
      if (folders.length) await addSources(folders);
      else el("pick-folder").textContent = "Choose folders";
    }
  }
  el("separate-trips").onchange = suggestedRows;
  handle("first-trip",()=>el("new-trip").click());
  handle("detect",detectCards);
  handle("pick-folder",async () => addSources(await pick("folder")));
  el("apple").onchange = () => {
    el("apple").dataset.chosen = "yes";
    el("apple-options").hidden = !el("apple").checked;
  };
  handle("albums",async () => {
    const names = await job("albums");
    el("album").replaceChildren(new Option("Use dates",""),...names.map(n=>new Option(n,n)));
  });
  handle("begin-import",async () => {
    const groups = el("separate-trips").checked ? scan?.groups : scan?.groups.slice(0,1);
    if (!groups?.length || groups.some(g=>!g.name.trim())) throw new Error("Enter a name for each trip.");
    const apple = el("apple").checked ? {album:el("album").value,start:el("apple-from").value,end:el("apple-to").value} : null;
    if (!sources.length && !apple) throw new Error("Choose at least one camera folder or Apple Photos.");
    if (apple && groups.length > 1) throw new Error("Merge the suggested trips first, or import Apple Photos separately.");
    if (apple && !apple.album && (!apple.start || !apple.end || apple.end<apple.start)) throw new Error("Check both dates or choose an album.");
    const result = await job("import",{scan:scan.scan,groups,apple,refresh:el("refresh-source").checked,
                                     copy:el("copy-source").checked},true);
    importFinished(result);
  });
  handle("organize",manage);
  for (const operation of ["rename","split","merge"]) handle(operation,async () => {
    if (operation === "merge" && !confirm("Combine these trips and clear their clock approvals?")) return;
    reopen(await job("edit",{operation,source:Number(el("source-trip").value),name:el(operation==="rename"?"rename-value":"split-name").value,
      target:Number(el("merge-to").value),at:Number(el("split-at").value)},true));
  });
  for (const key of ["add-track","clear-tracks"]) handle(key,async () => {
    const clear = key === "clear-tracks";
    if (clear && !confirm("Remove this trip’s tracks from this review? The GPX files stay untouched.")) return;
    const files = clear ? [] : await pick("gpx");
    if (!clear && !files.length) return;
    reopen(await job("tracks",{trip:el("source-trip").selectedOptions[0].text,
      offset:clear?"":el("track-offset").value.trim(),keys:files.map(p=>p.key),clear},true));
  });
}
function selectPublic(i) {
  const p = previewDraft.photos[i];
  publicSelection?.setAttribute("aria-pressed","false");
  publicSelection = el("public-grid").children[i];
  publicSelection.setAttribute("aria-pressed","true");
  publicSelection.scrollIntoView({block:"nearest"});
  if (located(p)) mapInset?.jumpTo({center:[p.lon,p.lat],zoom:Math.max(11,mapInset.getZoom())});
}
async function showDraft() {
  if (task) throw new Error("Wait for the current task to finish.");
  el("write-export").disabled = el("include-routes").disabled = true;
  el("public-grid").replaceChildren();
  releaseMap();
  el("public-report").textContent = "Checking zones, duplicates and file sizes…";
  el("risks").textContent = "";
  try {
    const draft = await job("preview",{routes:el("include-routes").checked});
    if (!panel.open || panel.dataset.screen !== "publication") return;
    previewDraft = draft;
    el("public-report").textContent = plainWords(draft.report.replace("exported","ready for your website")) + " · " + (draft.routes?.length || 0) + " route sections";
    el("risks").textContent = draft.warnings.map(plainWords).join("\n");
    el("public-grid").replaceChildren(...draft.photos.map((p,i) => {
      const b = make("button","", () => selectPublic(i));
      const thumb = new Image();
      thumb.loading = "lazy";
      thumb.src = "./draft/"+draft.token+"/"+p.src.split("/").pop();
      thumb.alt = "Website photo "+(i+1);
      b.append(thumb,make("span",(i+1)+" · "+(p.date||"Undated")),make("span",located(p)?placeName(p):"No GPS"));
      return b;
    }));
    el("write-export").disabled = !draft.photos.length;
    if (!draft.photos.length) el("public-report").append(" · No website photos remain. Check your picks and zones.");
    inset("public-map",draft);
  } finally { el("include-routes").disabled = false; }
}
function bindPublish() {
  bindSharing();
  handle("refresh-preview",showDraft);
  el("include-routes").onchange = guard(showDraft);
  handle("edit-zones",()=>preferences("privacy"));
  handle("write-export",async () => {
    const [folder] = await pick("destination");
    if (folder) await job("export",{key:folder.key,token:previewDraft.token},true);
  });
}
function setupDesktop(data) {
  desktop = data.desktop;
  // Merging a remembered trip can retire one of the original IDs.
  const present = new Set(items.map(item=>item.trip));
  if (items.length) desktop.recent = desktop.recent.filter(id=>present.has(id));
  deskData = data;
  document.body.classList.add("studio");
  el("browser-guide").hidden = true;
  el("sidebar").hidden = el("studio-bar").hidden = el("desk-tools").hidden = false;
  el("empty").hidden = !!items.length;
  el("end-demo").hidden = !desktop.demo;
  if (desktop.demo) el("steps").querySelector(".step-options").prepend(el("end-demo"));
  el("reading").textContent = "Reader · " + reader;
  el("organize").disabled = !items.length;
  el("new-trip").hidden = el("new-trip").disabled = desktop.demo;
  for (const id of ["save-open","publish-open","show-map","show-grid","queue-open","public-open","places-open","search-open","all-trips"]) {
    el(id).disabled = !items.length;
  }
  el("ai-off").hidden = !!data.ai;
  el("search-box").append(el("ai-tools"));
  el("map-options").append(document.querySelector(".route-controls"),el("map-status"),el("track-info"));
  el("panel-body").append(el("clocks"),el("profiles"));
  const manual = document.createElement("details");
  manual.id = "manual-clock";
  const fields = make("div","");
  fields.className = "clock-form";
  fields.append(el("delta").parentElement,el("approve"));
  manual.append(make("summary","More options · Enter the camera time difference"),fields);
  el("clock-picker").after(el("clock-note"),manual);
  el("detail").querySelector(".frame").append(el("zoom-open"));
  el("sidebar").insertBefore(el("desk-tools"), el("open-tools"));
  el("viewer").append(el("queue-tip"),el("nothing"),el("grid"));
  el("notice").lastElementChild.onclick = () => {el("notice").hidden = true;};
  const note = sessionStorage.getItem("notice");
  if (note) {notify(note); sessionStorage.removeItem("notice");}
  handle("done-panel",()=>panel.close());

  panel.oncancel = event => { if (askingClock) event.preventDefault(); };
  panel.onclose = () => {
    if (panel.open) return;
    el("clocks").open = false;
    delete panel.dataset.screen;
    el("clock-answers").hidden = true;
    stage(checking() ? 2 : items.length ? 0 : 1);
    restorePrivacy();
    releaseMap();
    el("done-panel").hidden = false;
    el("studio-bar").append(el("task"));
    el("viewer").append(el("message"));
    if (checking()) el("queue-open").focus({preventScroll:true});
  };
  handle("pause-task",()=>command("control",{id:task.id,command:["paused","pausing"].includes(task.status)?"resume":"pause"}));
  handle("stop-task",()=>command("control",{id:task.id,command:"cancel"}));
  handle("analyze",async () => {await job("analyze",{},true);});
  handle("more-help",()=>el("help").click());
  handle("show-map",()=>gridMode(false));
  handle("show-grid",()=>{if (showingResult()) advanced(true); if (checking()) resetView(); gridMode(true);});
  handle("all-trips",resetView);
  handle("clock-open",()=>openClock());
  handle("layers-open",()=>showPanel("map-options","Routes & maps"));
  handle("places-open",()=>{showPanel("profiles","Places & settings");el("profiles").open=true;});
  el("isolate").addEventListener("click",()=>{panel.close();gridMode(false);});
  handle("public-open",()=>{resetView();el("scope").value="public";applyFilters();gridMode(true);});
  handle("skip",()=>{if (strip.length) choose((selected+1)%strip.length);});
  handle("search-open",()=>{showPanel("search-box","Search");el("find").focus();});
  el("find-form").onsubmit = e => {
    e.preventDefault();clearRanking();deskQuery=el("find").value.trim().toLowerCase();applyFilters();gridMode(true);panel.close();
  };
  handle("zoom-open",openLight);
  handle("preview",openLight);
  handle("zoom-more",()=>magnify(zoom*1.5));
  handle("zoom-less",()=>magnify(zoom/1.5));
  handle("zoom-fit",()=>magnify(1));
  handle("light-prev",()=>browse(-1));
  handle("light-next",()=>browse(1));
  handle("exit-light",()=>el("light").close());
  el("large").ondblclick = () => magnify(zoom === 1 ? 2 : 1);
  document.addEventListener("keydown",deskKeys);
  // A native menu action can click a button behind an open dialog.
  document.addEventListener("click",event=>{
    if (askingClock && !panel.contains(event.target)) {
      event.preventDefault();
      event.stopPropagation();
    }
  },true);
  bindImport(); bindSettings(); bindPublish();
  bindGuide(); bindSave();
  if (desktop.configError) notify(desktop.configError);
  command("status").then(s=>{
    if (s.id && !["failed","finished","cancelled"].includes(s.status) && !task) {
      job(s.name,{},false,{id:s.id,title:s.name}).then(result=>
        ["import","demo"].includes(s.name) ? importFinished(result) : reopen("Task completed.")).catch(err=>notify(err.message));
    }
  }).catch(err=>notify(err.message));
}
