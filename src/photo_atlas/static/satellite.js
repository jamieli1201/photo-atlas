"use strict";

// Local viewer only. No file names or trip names in outgoing links.
let appleMapsAvailable = false;
function mapLinks(item) {
  const valid = item && located(item);
  el("map-links").hidden = !valid;
  el("apple-map").hidden = !appleMapsAvailable || !valid;
  for (const id of ["apple-map","google-map"]) el(id).removeAttribute("href");
  if (!valid) return;
  const pair = item.lat.toFixed(6) + "," + item.lon.toFixed(6);
  el("google-map").href = "https://www.google.com/maps/search/?api=1&query=" + encodeURIComponent(pair);
  if (appleMapsAvailable) el("apple-map").href =
    "https://maps.apple.com/?ll=" + pair + "&q=Photo%20location&t=k";
}

function focusEstimate(item) {
  if (!item.radius || !el("uncertainty").checked || !checking()) return focusMap(item);
  const diameter = Math.max(80,Math.min(el("pins").clientWidth,el("pins").clientHeight) * .46);
  const circumference = 40030230 * Math.cos(mercator(item.lat) * Math.PI/180);
  const zoom = Math.log2(circumference * diameter / (1024 * item.radius));
  overview = false;
  if (map) {
    map.jumpTo({center:[item.lon,mercator(item.lat)],zoom:Math.max(2,Math.min(18,zoom))});
  } else {
    plotCenter = [item.lon,item.lat];
    plotSpan = [item.radius * 4 / 111195,item.radius * 4 / 111195];
    schedulePins();
  }
}

function paintEstimate() {
  const ring = el("estimate-ring"), item = strip[selected];
  ring.hidden = !item?.radius || !located(item) || !el("uncertainty").checked || !el("position").hidden;
  if (ring.hidden) return;
  const w = el("pins").clientWidth, h = el("pins").clientHeight;
  const center = project(item,w,h);
  const edge = project({...item,lat:item.lat + item.radius/111195},w,h);
  const radius = Math.abs(edge.y-center.y);
  ring.style.left = center.x+"px";
  ring.style.top = center.y+"px";
  ring.style.width = ring.style.height = (2 * radius)+"px";
}

// Each map keeps its own center, route overlays, privacy circles and original
// base layers. Returning to Map removes the raster source completely.
let imageryInfo;
async function imagery() {
  const key = await command("satellite-key");
  for (const id of ["satellite-v4","satellite-v2"]) {
    const url = "https://api.maptiler.com/tiles/"+id+"/tiles.json?key="+encodeURIComponent(key);
    const response = await fetch(url,{referrerPolicy:"no-referrer",cache:"no-store"});
    if (response.status === 404) continue;
    if (response.status === 401 || response.status === 403) throw new Error("Check your MapTiler key and its allowed addresses in Settings.");
    if (response.status === 429) throw new Error("MapTiler request limit reached. Try later.");
    if (!response.ok) throw new Error("Satellite imagery is unavailable.");
    const data = await response.json();
    const tiles = data.tiles.filter(t=>t.startsWith("https://api.maptiler.com/tiles/"))
      .map(t=>t.includes("key=") ? t : t + (t.includes("?") ? "&" : "?") + "key=" + encodeURIComponent(key));
    if (!tiles.length) break;
    return {type:"raster",tiles,tileSize:data.tileSize || 256,maxzoom:data.maxzoom ?? 19,
      minzoom:data.minzoom ?? 0,attribution:data.attribution || ""};
  }
  throw new Error("MapTiler could not provide satellite imagery.");
}

function satelliteControl(view, host) {
  if (!desktop?.hasKey || desktop.offline || el("local-only").checked) return;
  const bar = make("div",""), credit = make("div","");
  bar.className = "basemap-switch";
  bar.setAttribute("role","group");
  bar.setAttribute("aria-label","Map view");
  bar.hidden = credit.hidden = true;
  credit.className = "imagery-credit";
  const link = (url,text) => {
    const a = make("a",text);
    a.target = "_blank"; a.rel = "noreferrer noopener"; a.href = url;
    credit.append(a);
    return a;
  };
  const logo = make("img","");
  logo.alt = "MapTiler";
  link("https://www.maptiler.com/","").append(logo);
  link("https://www.maptiler.com/copyright/","© MapTiler");
  link("https://www.openstreetmap.org/copyright","© OpenStreetMap");
  let active = false, closed = false, source, original = [];
  const streets = make("button","Map",()=>toggle(false));
  const satellite = make("button","Satellite",()=>toggle(true));
  bar.append(streets,satellite);
  host.append(bar,credit);
  function selectedMode(on) {
    active = on;
    credit.hidden = !on;
    streets.setAttribute("aria-pressed",String(!on));
    satellite.setAttribute("aria-pressed",String(on));
  }
  function toggle(on) {
    if (closed || active === on) return;
    if (on) {
      if (!source || !navigator.onLine || el("local-only").checked) return;
      const layers = view.getStyle().layers;
      const overlay = l => ["atlas-zones","atlas-routes"].includes(l.source);
      original = layers.filter(l=>!overlay(l) && l.layout?.visibility!=="none").map(l=>l.id);
      view.addSource("atlas-air",source);
      view.addLayer({id:"atlas-air",type:"raster",source:"atlas-air"},layers.find(overlay)?.id);
      for (const id of original) view.setLayoutProperty(id,"visibility","none");
      if (!logo.src) logo.src = "https://api.maptiler.com/resources/logo.svg";
    } else {
      if (view.getLayer("atlas-air")) view.removeLayer("atlas-air");
      if (view.getSource("atlas-air")) view.removeSource("atlas-air");
      for (const id of original) if (view.getLayer(id)) view.setLayoutProperty(id,"visibility","visible");
      original = [];
    }
    selectedMode(on);
  }
  async function availability() {
    if (closed) return;
    if (!navigator.onLine || el("local-only").checked) {
      toggle(false); bar.hidden = true; imageryInfo = null;
      return;
    }
    try {
      source = await (imageryInfo ||= imagery());
      if (!closed && navigator.onLine && !el("local-only").checked) bar.hidden = false;
    } catch (e) {
      imageryInfo = null;
      bar.hidden = true;
      if (!closed && !(e instanceof TypeError)) notify(e.message);
    }
  }
  selectedMode(false);
  view.on("load",availability);
  view.on("style.load",()=>{
    if (!view.getSource("atlas-air")) { selectedMode(false); original=[]; }
    availability();
  });
  view.on("error",e=>{
    if (active && e.sourceId==="atlas-air") {
      toggle(false);
      bar.hidden = true;
      notify("Satellite unavailable. Check your connection and MapTiler key.");
    }
  });
  view.on("remove",()=>{
    closed = true;
    window.removeEventListener("offline",availability);
    window.removeEventListener("online",availability);
    el("local-only").removeEventListener("change",availability);
    bar.remove(); credit.remove();
  });
  window.addEventListener("offline",availability);
  window.addEventListener("online",availability);
  el("local-only").addEventListener("change",availability);
  if (view.isStyleLoaded()) availability();
}
