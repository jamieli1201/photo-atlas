"use strict";

const el = id => document.getElementById(id);
const located = item => item.lat !== null && item.lon !== null;
const thumbnail = item => "./thumb/" + item.id + ".jpg";
const styleUrl = "https://tiles.openfreemap.org/styles/liberty";
let items = [];
let filtered = [];
let places = [];
let area = null;
let strip = [];
let selected = -1;
let map;
let offline = true;
let queued = false;

function displayDate(item) {
  if (!item.taken) return "Date unknown";
  return item.taken.replace("T", "  ") + (item.offset ? " " + item.offset : "");
}

function showDetails(item) {
  const photo = el("preview");
  photo.hidden = !item?.has_preview;
  if (item?.has_preview) {
    photo.src = thumbnail(item);
    photo.alt = "Preview of " + item.name;
  } else {
    photo.removeAttribute("src");
    photo.alt = "";
  }
  el("placeholder").hidden = !photo.hidden;
  el("placeholder").textContent = !item ? "No matching items" :
    item.kind === "video" ? "Video · metadata only" : "Preview unavailable";
  el("filename").textContent = item?.name || "";
  el("date").textContent = item ? displayDate(item) : "";
  const facts = el("facts");
  facts.replaceChildren();
  if (!item) return;
  const settings = [];
  if (item.focal) settings.push(item.focal + " mm");
  if (item.aperture) settings.push("f/" + item.aperture);
  if (item.shutter > 0) {
    settings.push(item.shutter < 0.5 ? "1/" + Math.round(1 / item.shutter) + " s" : item.shutter + " s");
  }
  if (item.iso) settings.push("ISO " + item.iso);
  const values = {
    Camera: item.camera || "Unknown",
    Lens: item.lens,
    Exposure: settings.join(" · "),
    Duration: item.duration != null ? item.duration.toFixed(1) + " s" : "",
    GPS: located(item) ? item.lat.toFixed(5) + ", " + item.lon.toFixed(5) : "No GPS",
    Reader: item.reader
  };
  for (const [name, value] of Object.entries(values)) {
    if (!value) continue;
    const label = document.createElement("dt");
    label.textContent = name;
    const text = document.createElement("dd");
    text.textContent = value;
    facts.append(label, text);
  }
}

function choose(index, center = true) {
  const oldButton = el("strip").children[selected];
  if (oldButton) oldButton.setAttribute("aria-pressed", "false");
  selected = index;
  const item = strip[index];
  const button = el("strip").children[index];
  if (button) {
    button.setAttribute("aria-pressed", "true");
    const rail = el("strip");
    rail.scrollLeft += button.getBoundingClientRect().left - rail.getBoundingClientRect().left
      - (rail.clientWidth - button.offsetWidth) / 2;
  }
  el("prev").disabled = index <= 0;
  el("next").disabled = index < 0 || index >= strip.length - 1;
  showDetails(item);
  if (center && item && located(item)) focusMap(item);
  schedulePins();
}

function showStrip(group = null) {
  area = group;
  strip = area || filtered;
  el("clear").hidden = !area;
  el("count").textContent = (area ? "At this location · " : "Timeline · ") +
    strip.length + (strip.length === 1 ? " item" : " items");
  const rail = el("strip");
  rail.replaceChildren();
  strip.forEach((item, index) => {
    const button = document.createElement("button");
    button.setAttribute("aria-label", item.name + ", " + displayDate(item));
    button.setAttribute("aria-pressed", "false");
    button.title = item.name;
    const tile = document.createElement(item.has_preview ? "img" : "span");
    if (item.has_preview) {
      tile.alt = "";
      tile.loading = "lazy";
      tile.src = thumbnail(item);
    } else {
      tile.textContent = item.kind === "video" ? "Video" : "No preview";
    }
    button.append(tile, item.taken ? item.taken.slice(5, 16).replace("T", " · ") : "Undated");
    button.addEventListener("click", () => choose(index));
    rail.append(button);
  });
  choose(strip.length ? 0 : -1, false);
}

function applyFilters() {
  const scope = el("scope").value;
  const camera = el("camera").value;
  filtered = items.filter(item => (!camera || (item.camera || "Unknown") === camera) &&
    (scope === "all" || located(item) === (scope === "gps")));
  places = filtered.filter(located);
  el("fit").disabled = !places.length;
  showStrip();
  fitMap();
}

function resetView() {
  el("scope").value = "all";
  el("camera").value = "";
  applyFilters();
}

// Keep shots near the date line together by cutting at the widest empty arc.
function bounds(points) {
  const lons = points.map(p => p.lon).sort((a, b) => a - b);
  let west = lons[0];
  let largest = west + 360 - lons.at(-1);
  for (let i = 1; i < lons.length; i++) {
    if (lons[i] - lons[i - 1] > largest) {
      largest = lons[i] - lons[i - 1];
      west = lons[i];
    }
  }
  let south = 90;
  let north = -90;
  for (const point of points) {
    south = Math.min(south, point.lat);
    north = Math.max(north, point.lat);
  }
  return [[west, south], [west + 360 - largest, north]];
}

function nearby(lon, center) {
  return lon + 360 * Math.round((center - lon) / 360);
}

// A simple relative position plot for machines without WebGL.
let plotCenter = [0, 0];
let plotSpan = [1, 1];
function fitMap() {
  if (places.length) {
    const [sw, ne] = bounds(places);
    plotCenter = [(sw[0] + ne[0]) / 2, (sw[1] + ne[1]) / 2];
    plotSpan = [Math.max(.001, ne[0] - sw[0]), Math.max(.001, ne[1] - sw[1])];
    if (map) {
      if (plotSpan.every(n => n === .001)) map.jumpTo({center: plotCenter, zoom: 14});
      else map.fitBounds([sw, ne], {padding: 72, maxZoom: 14, duration: 0});
    }
  }
  schedulePins();
}

function focusMap(item) {
  if (map) {
    map.jumpTo({center: [item.lon, item.lat], zoom: Math.max(map.getZoom(), 12)});
  } else {
    plotCenter = [item.lon, item.lat];
  }
}

function project(item, width, height) {
  if (map) return map.project([nearby(item.lon, map.getCenter().lng), item.lat]);
  const scale = Math.min((width - 132) / plotSpan[0], (height - 132) / plotSpan[1]);
  return {
    x: width / 2 + (nearby(item.lon, plotCenter[0]) - plotCenter[0]) * scale,
    y: height / 2 - (item.lat - plotCenter[1]) * scale
  };
}

// A screen-space grid lets clusters update on zoom without reclustering distant pins.
function clusters(points, width, height) {
  const groups = new Map();
  const distance = 42;
  for (const item of points) {
    const {x, y} = project(item, width, height);
    if (x < 0 || x > width || y < 0 || y > height) continue;
    const col = Math.floor(x / distance);
    const row = Math.floor(y / distance);
    let found;
    for (let i = col - 1; i <= col + 1 && !found; i++) {
      for (let j = row - 1; j <= row + 1 && !found; j++) {
        const cell = groups.get(i + ":" + j);
        found = cell?.find(pin => Math.hypot(pin.x - x, pin.y - y) < distance);
      }
    }
    if (found) {
      found.photos.push(item);
    } else {
      const key = col + ":" + row;
      if (!groups.has(key)) groups.set(key, []);
      groups.get(key).push({x, y, photos: [item]});
    }
  }
  return Array.from(groups.values()).flat();
}

function schedulePins() {
  if (queued) return;
  queued = true;
  requestAnimationFrame(() => {
    queued = false;
    const layer = el("pins");
    const pins = clusters(places, layer.clientWidth, layer.clientHeight);
    const focus = layer.contains(document.activeElement) ? document.activeElement.dataset.id : null;
    layer.replaceChildren();
    for (const pin of pins) {
      const button = document.createElement("button");
      button.style.left = pin.x + "px";
      button.style.top = pin.y + "px";
      button.dataset.id = String(pin.photos[0].id);
      button.textContent = pin.photos.length;
      button.setAttribute("aria-label", "Show " + pin.photos.length + " at " +
        pin.photos[0].lat.toFixed(4) + ", " + pin.photos[0].lon.toFixed(4));
      if (pin.photos.includes(strip[selected])) button.className = "active";
      button.addEventListener("click", () => showStrip(pin.photos));
      layer.append(button);
      if (button.dataset.id === focus) button.focus({preventScroll: true});
    }
    const note = el("map-note");
    note.hidden = !!places.length && !offline;
    note.textContent = places.length ? "Coordinate view · Basemap unavailable" : "No GPS in this selection";
  });
}

async function loadMap() {
  const css = document.createElement("link");
  css.rel = "stylesheet";
  css.href = "./maplibre-gl.css";
  document.head.append(css);
  const api = await import("./maplibre-gl.mjs");
  api.setWorkerUrl(new URL("./maplibre-gl-worker.mjs", location.href).href);
  map = new api.Map({
    container: "map", style: {version: 8, sources: {}, layers: []},
    center: [0, 15], zoom: 1, dragRotate: false, pitchWithRotate: false
  });
  map.addControl(new api.NavigationControl({showCompass: false}));
  map.on("move", schedulePins);
  map.on("resize", schedulePins);
  map.on("error", event => {
    if (event.sourceId || !event.tile) {
      offline = true;
      schedulePins();
    }
  });
  fitMap();
  const response = await fetch(styleUrl, {referrerPolicy: "no-referrer"});
  if (!response.ok) throw new Error("Basemap unavailable");
  map.setStyle(await response.json(), {diff: false});
  offline = false;
  schedulePins();
}

async function start() {
  el("help").onclick = () => document.querySelector("dialog").showModal();
  const response = await fetch("./catalog");
  if (!response.ok) throw new Error("Catalog unavailable");
  const data = await response.json();
  items = data.items;
  el("library").textContent = data.demo ? "Demo library" : "Local library";
  el("demo-note").hidden = !data.demo;
  el("status").textContent = items.length
    ? items.length + " items · " + items.filter(located).length + " geotagged · Reader: " + data.reader
    : "No items yet. Run photo-atlas import with your folder path, then reload.";
  if (!items.length) return;
  el("viewer").hidden = false;
  for (const name of [...new Set(items.map(item => item.camera || "Unknown"))].sort()) {
    el("camera").add(new Option(name, name));
  }
  el("scope").onchange = el("camera").onchange = applyFilters;
  el("clear").onclick = () => showStrip();
  el("fit").onclick = fitMap;
  el("reset").onclick = resetView;
  el("prev").onclick = () => choose(selected - 1);
  el("next").onclick = () => choose(selected + 1);
  el("strip").onkeydown = event => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const from = Array.from(el("strip").children).indexOf(event.target);
    const to = from + (event.key === "ArrowLeft" ? -1 : 1);
    if (strip[to]) {
      choose(to);
      el("strip").children[to].focus({preventScroll: true});
    }
  };
  window.addEventListener("resize", schedulePins);
  resetView();
  if (data.map) {
    try {
      await loadMap();
    } catch {
      offline = true;
      schedulePins();
    }
  }
}

start().catch(() => {
  el("status").textContent = "Couldn’t open this library. Restart Photo Atlas and reload.";
});
