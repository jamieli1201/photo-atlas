"use strict";

const el = id => document.getElementById(id);
const styleUrl = "https://tiles.openfreemap.org/styles/liberty";
let places = [];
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
  const visible = places;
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

function project(item, width, height) {
  if (map) return map.project([nearby(item.lon, map.getCenter().lng), mercator(item.lat)]);
  const scale = Math.min(Math.max(1, width - 90) / plotSpan[0], Math.max(1, height - 90) / plotSpan[1]);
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
      button.addEventListener("click", () => preview(pin.photos));
      layer.append(button);
      if (button.dataset.id === focus) button.focus({preventScroll: true});
    }
    el("map-note").hidden = !offline;
  });
}

let loading;
let generation = 0;

function clearMap() {
  generation++;
  loading?.abort();
  map?.remove();
  map = null;
  places = [];
  offline = true;
  el("pins").replaceChildren();
  el("map").replaceChildren();
}

async function showMap(points, online) {
  places = points;
  fitMap();
  if (!online || !navigator.onLine) return;
  const token = generation;
  loading = new AbortController();
  try {
    const response = await fetch(styleUrl, {signal: loading.signal, referrerPolicy: "no-referrer"});
    if (!response.ok) return;
    const style = await response.json();
    const api = await import("./vendor/maplibre-gl.mjs");
    if (token !== generation) return;
    api.setWorkerUrl(new URL("./vendor/maplibre-gl-worker.mjs", location.href).href);
    map = new api.Map({
      container: "map", style, minZoom: -2, transformConstrain: constrain,
      center: plotCenter, zoom: 1, dragRotate: false, pitchWithRotate: false
    });
    map.addControl(new api.NavigationControl({showCompass: false}));
    map.on("load", () => { offline = false; refreshMap(); });
    map.on("movestart", e => { if (e.originalEvent) overview = false; });
    map.on("move", schedulePins);
    map.on("resize", schedulePins);
    map.on("error", () => { offline = true; schedulePins(); });
    fitMap();
  } catch {
    if (token === generation) {
      map?.remove();
      map = null;
      el("map").replaceChildren();
      fitMap();
    }
  }
}

watchLayout();
