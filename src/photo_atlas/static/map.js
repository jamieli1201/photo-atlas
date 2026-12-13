"use strict";

// Shared by the private viewer and static gallery. Each supplies showStrip().
const el = id => document.getElementById(id);
const located = item => item.lat !== null && item.lon !== null;
const styleUrl = "https://tiles.openfreemap.org/styles/liberty";
let places = [];
let strip = [];
let selected = -1;
let map;
let offline = true;
let queued = false;

// A tall viewport normally forces the whole world to fill its height, which
// clips widely separated longitudes on phones. Allow space above the poles.
const mercator = lat => Math.max(-85.05112878, Math.min(85.05112878, lat));
function constrain(center, zoom) {
  const clamped = center.wrap();
  clamped.lat = mercator(center.lat);
  return {center: clamped, zoom: Math.max(-2, Math.min(22, zoom))};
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
  return [[west, south], [west + (360 - largest), north]];
}

function nearby(lon, center) {
  return lon + 360 * Math.round((center - lon) / 360);
}

// A simple relative position plot for machines without WebGL.
let plotCenter = [0, 0];
let plotSpan = [1, 1];
let overview = true;
function watchLayout() {
  if ("ResizeObserver" in window) {
    new ResizeObserver(refreshMap).observe(el("map-shell"));
  } else {
    window.addEventListener("resize", refreshMap);
  }
}

// MapLibre loads its style and container dimensions asynchronously. Measure
// again after layout, keeping a deliberate photo zoom or manual pan intact.
function refreshMap() {
  requestAnimationFrame(() => {
    if (overview) fitMap();
    else {
      map?.resize();
      schedulePins();
    }
  });
}

function fitMap() {
  overview = true;
  map?.stop();
  map?.resize();
  const visible = places.concat(paths.flatMap(line => line.points), stopLabels);
  if (visible.length) {
    const [sw, ne] = bounds(visible);
    if (map) {
      sw[1] = mercator(sw[1]);
      ne[1] = mercator(ne[1]);
    }
    plotCenter = [(sw[0] + ne[0]) / 2, (sw[1] + ne[1]) / 2];
    plotSpan = [Math.max(.001, ne[0] - sw[0]), Math.max(.001, ne[1] - sw[1])];
    if (map) {
      if (sw[0] === ne[0] && sw[1] === ne[1]) map.jumpTo({center: plotCenter, zoom: 14});
      else {
        const pad = Math.min(72, el("pins").clientHeight / 4, el("pins").clientWidth / 4);
        map.fitBounds([sw, ne], {padding: pad, maxZoom: 14, animate: false});
      }
    }
  }
  schedulePins();
}

function focusMap(item) {
  overview = false;
  if (map) {
    map.jumpTo({center: [item.lon, mercator(item.lat)], zoom: Math.max(map.getZoom(), 12)});
  } else {
    plotCenter = [item.lon, item.lat];
  }
}

function project(item, width, height) {
  if (map) return map.project([nearby(item.lon, map.getCenter().lng), mercator(item.lat)]);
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
    drawPaths(layer.clientWidth, layer.clientHeight);
    const review = document.body.classList.contains("checking");
    let shown = review ? (strip[selected] && located(strip[selected]) ? [strip[selected]] : []) : places;
    if (review && strip[selected] && !el("position").hidden) {
      const lat = el("latitude").valueAsNumber, lon = el("longitude").valueAsNumber;
      if (Math.abs(lat) <= 90 && Math.abs(lon) <= 180) shown = [{...strip[selected],lat,lon}];
    }
    const pins = clusters(shown, layer.clientWidth, layer.clientHeight);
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
      if (review || pin.photos.includes(strip[selected])) button.className = "active";
      button.addEventListener("click", () => review ? focusMap(pin.photos[0]) : showStrip(pin.photos));
      layer.append(button);
      if (button.dataset.id === focus) button.focus({preventScroll: true});
    }
    const note = el("map-note");
    note.hidden = !!shown.length && !offline;
    note.textContent = shown.length ? "Coordinate view · Basemap unavailable" : "No GPS in this selection";
  });
}

async function loadMap(onClick, configure) {
  const css = document.createElement("link");
  css.onload = refreshMap;
  css.rel = "stylesheet";
  css.href = "./vendor/maplibre-gl.css";
  document.head.append(css);
  const api = await import("./vendor/maplibre-gl.mjs");
  api.setWorkerUrl(new URL("./vendor/maplibre-gl-worker.mjs", location.href).href);
  map = new api.Map({
    container: "map", style: {version: 8, sources: {}, layers: []},
    minZoom: -2, transformConstrain: constrain,
    center: [0, 15], zoom: 1, dragRotate: false, pitchWithRotate: false
  });
  map.addControl(new api.NavigationControl({showCompass: false}));
  map.on("style.load", refreshMap);
  map.on("load", refreshMap);
  map.on("movestart", event => { if (event.originalEvent) overview = false; });
  map.on("move", schedulePins);
  map.on("resize", schedulePins);
  if (onClick) map.on("click", onClick);
  map.on("error", event => {
    if (event.sourceId || !event.tile) {
      offline = true;
      schedulePins();
    }
  });
  fitMap();
  if (configure) return configure(api);
  return onlineMap();
}

async function onlineMap(signal) {
  const response = await fetch(styleUrl, {signal, referrerPolicy: "no-referrer"});
  if (!response.ok) throw new Error("Basemap unavailable");
  const style = await response.json();
  if (signal?.aborted) return;
  map.setStyle(style, {diff: false});
  offline = false;
  refreshMap();
}

// Both viewers draw on the same projection, including the offline coordinate grid.
let paths = [];
let stopLabels = [];
let shade = false;
let onProject = null;

function drawPaths(width, height) {
  const canvas = el("paths");
  const dpr = Math.min(2, window.devicePixelRatio || 1);
  canvas.width = width * dpr;
  canvas.height = height * dpr;
  const ctx = canvas.getContext("2d");
  if (!ctx) return;
  ctx.scale(dpr, dpr);
  const css = getComputedStyle(document.documentElement);
  const ink = css.getPropertyValue("--ink");
  const accent = css.getPropertyValue("--accent");
  const bg = css.getPropertyValue("--bg");
  ctx.lineJoin = ctx.lineCap = "round";
  for (const line of paths) {
    const first = line.points[0];
    const estimated = line.source !== "GPX";
    let prev;
    ctx.beginPath();
    for (const p of line.points) {
      const pos = project(p, width, height);
      const center = map ? map.getCenter().lng : plotCenter[0];
      const lon = nearby(p.lon, center);
      if (prev === undefined || Math.abs(lon - prev) > 180) ctx.moveTo(pos.x, pos.y);
      else ctx.lineTo(pos.x, pos.y);
      prev = lon;
    }
    ctx.setLineDash([]);
    if (shade && line.radius) {
      const north = project({...first, lat: first.lat + line.radius / 111195}, width, height);
      ctx.lineWidth = Math.max(9, Math.min(140, 2 * Math.abs(north.y - project(first, width, height).y)));
      ctx.globalAlpha = .15;
      ctx.strokeStyle = accent;
      ctx.stroke();
      ctx.globalAlpha = 1;
    }
    ctx.strokeStyle = bg;
    ctx.lineWidth = 5;
    if (estimated) ctx.setLineDash([6, 7]);
    ctx.stroke();
    ctx.lineWidth = 2.6;
    ctx.strokeStyle = estimated ? ink : accent;
    ctx.stroke();
  }
  ctx.font = "600 12px system-ui";
  ctx.textAlign = "center";
  const drawn = [];
  for (const p of stopLabels) {
    const {x, y} = project(p, width, height);
    if (x < 0 || x > width || y < 0 || y > height) continue;
    const label = p.label;
    const w = ctx.measureText(label).width + 14;
    const cx = Math.max(w/2, Math.min(width-w/2, x));
    const cy = y < 55 || (cx+w/2 > width-50 && y < 128) ? y+35 : y-35;
    if (drawn.some(r => Math.abs(r.x-cx) < (w+r.w)/2 && Math.abs(r.y-cy) < 24)) continue;
    drawn.push({x:cx, y:cy, w});
    ctx.fillStyle = ink;
    ctx.fillRect(cx-w/2, cy-11, w, 22);
    ctx.fillStyle = bg;
    ctx.fillText(label, cx, cy+4);
  }
  onProject?.();
}
