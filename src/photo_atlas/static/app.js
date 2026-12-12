"use strict";

const thumbnail = item => "./thumb/" + item.id + ".jpg";
let items = [];
let filtered = [];
let area = null;
let groups = [];
let revision;
let saving = false;
let reader = "";

function displayDate(item) {
  if (!item.taken) return "Date unknown";
  if (item.recorded !== item.taken) return item.taken.replace("T", "  ") + " · corrected";
  return item.taken.replace("T", "  ") + (item.offset ? " " + item.offset : "");
}

function showDetails(item) {
  showVisual(item);
  el("rating-box").hidden = item?.kind !== "photo";
  el("rating").value = String(item?.rating || 0);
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
  el("review").hidden = !item;
  el("position").hidden = true;
  if (!item) return;
  el("public").hidden = item.kind !== "photo" || !item.has_preview;
  el("public").textContent = item.public ? "Public · Make private" : "Mark public";
  el("public").setAttribute("aria-pressed", String(item.public));
  el("reason").textContent = item.reason.replace(/anchors?/gi, "reference photos");
  el("confirm").hidden = !located(item) || item.confidence === "Verified";
  el("undo").hidden = !item.manual;
  el("edit").textContent = located(item) ? "Edit location" : "Set location";
  const settings = [];
  if (item.focal) settings.push(item.focal + " mm");
  if (item.aperture) settings.push("f/" + item.aperture);
  if (item.shutter > 0) {
    settings.push(item.shutter < 0.5 ? "1/" + Math.round(1 / item.shutter) + " s" : item.shutter + " s");
  }
  if (item.iso) settings.push("ISO " + item.iso);
  const values = {
    Similarity: ranking?.has(item.id) ? ranking.get(item.id).score.toFixed(3) : "",
    Trip: item.trip_label,
    Recorded: item.recorded !== item.taken ? item.recorded.replace("T", " ") : "",
    Camera: item.camera || "Unknown",
    Lens: item.lens,
    Exposure: settings.join(" · "),
    Duration: item.duration != null ? item.duration.toFixed(1) + " s" : "",
    GPS: located(item) ? item.lat.toFixed(5) + ", " + item.lon.toFixed(5) : "No GPS",
    Confidence: item.confidence + (item.radius ? " · ~" + item.radius + " m radius" : ""),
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
  if (center) syncJourney(strip[index]);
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
  if (desktop) syncGrid(index);
  if (center && item && located(item)) focusMap(item);
  schedulePins();
}

function showStrip(group = null) {
  area = group;
  strip = area || filtered;
  el("clear").hidden = !area;
  el("count").textContent = (area ? "At this location · " : ranking ? "Results · " : "Timeline · ") +
    strip.length + (strip.length === 1 ? " item" : " items");
  const rail = el("strip");
  rail.replaceChildren();
  strip.forEach((item, index) => {
    const button = document.createElement("button");
    button.setAttribute("aria-label", item.name + ", " + displayDate(item));
    button.setAttribute("aria-pressed", "false");
    button.title = item.name + " · " + item.confidence;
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
  updateExplorer();
  if (desktop) refreshDesktop();
}

function applyFilters() {
  const scope = el("scope").value;
  const camera = el("camera").value;
  const trip = el("trip").value;
  filtered = items.filter(item => {
    if (trip && String(item.trip) !== trip) return false;
    if (camera && (item.camera || "Unknown") !== camera) return false;
    if (!matchesSettings(item)) return false;
    if (scope === "gpx") return !!item.gpx;
    if (scope === "visual") return !!item.visual?.length;
    if (scope === "conflict") return !!item.conflict;
    if (scope === "review") return item.confidence !== "Verified";
    if (scope === "public") return item.public;
    if (scope === "gps") return located(item);
    if (scope === "missing") return !located(item);
    return scope === "all" || scope === item.confidence;
  });
  if (desktop && deskQuery) filtered = filtered.filter(p => [p.name,p.trip_label,p.camera,p.lens,p.taken].some(v => v?.toLowerCase().includes(deskQuery)));
  filtered = rankSelection(repeatSelection(filtered));
  places = filtered.filter(located);
  el("fit").disabled = !places.length;
  showStrip();
  fitMap();
}

function resetView() {
  if (desktop) { deskQuery = ""; el("find").value = ""; }
  clearRanking();
  resetExplorer();
  el("scope").value = "all";
  el("camera").value = "";
  el("trip").value = "";
  applyFilters();
}

function clockText(seconds) {
  const n = Math.abs(seconds);
  const parts = [Math.floor(n / 3600), Math.floor(n / 60) % 60, n % 60];
  return (seconds < 0 ? "-" : "+") + parts.map(x => String(x).padStart(2, "0")).join(":");
}

function loadReview(data) {
  const previous = groups[Number(el("group").value)];
  items = data.items;
  groups = data.groups;
  loadExplorer(data);
  revision = data.revision;
  const pending = groups.filter(group => group.approved === null).length;
  el("status").textContent = items.length
    ? items.length + " items · " + items.filter(item => item.public).length + " public · " + items.filter(located).length + " mapped · " +
      items.filter(item => item.confidence !== "Verified").length + " need review · Reader: " + reader
    : "No items yet. Run photo-atlas import with your folder path, then reload.";
  el("clocks").hidden = !groups.length;
  el("clock-count").textContent = pending ? pending + " to review" : "Approved";
  el("group").replaceChildren();
  groups.forEach((group, index) => {
    el("group").add(new Option(group.label + " · " + group.camera, String(index)));
  });
  const same = groups.findIndex(g => g.trip === previous?.trip && g.camera === previous.camera);
  el("group").value = String(Math.max(0, same));
  showClock();
}

function showClock() {
  const group = groups[Number(el("group").value)];
  if (!group) return;
  clockVisual(group);
  const applied = group.approved !== null;
  const value = group.approved ?? group.proposal;
  el("delta").value = value === null ? "" : clockText(value);
  el("approve").textContent = applied ? "Update offset" : "Approve offset";
  el("revoke").hidden = !applied;
  const notes = [group.photos + " photos", group.anchors + " GPS photos"];
  if (applied) notes.push("Approved " + clockText(group.approved));
  if (group.approximate) notes.push("Approximate · check each pin");
  if (group.proposal === null) {
    notes.push(group.visual_warning || "No reliable match. Enter a known error only.");
  } else {
    notes.push(group.coarse ? "Approximate zone from photos" : group.matches + " matching bursts",
               "Suggested " + clockText(group.proposal));
  }
  const slope = applied ? group.active_slope : group.slope;
  if (slope) notes.push("Drift " + (slope * 3600).toFixed(2) + " s/h");
  notes.push("Positive = camera fast");
  el("clock-note").textContent = notes.join(" · ");
  el("evidence").replaceChildren();
  for (const pair of group.evidence) {
    const row = document.createElement("div");
    for (const value of [pair.camera + " · " + pair.camera_time.replace("T", " "),
                         pair.anchor + " · " + pair.anchor_time.replace("T", " "),
                         clockText(pair.delta)]) {
      const label = document.createElement("span");
      label.textContent = value;
      row.append(label);
    }
    el("evidence").append(row);
  }
}

function saveClock(action) {
  const group = groups[Number(el("group").value)];
  const request = {action, trip: group.trip, camera: group.camera};
  if (action === "approve") {
    const match = /^([+-]?)(\d{1,2}):([0-5]\d):([0-5]\d)$/.exec(el("delta").value.trim());
    if (!match) {
      el("message").textContent = "Enter a clock error like +03:00:06 or -01:00:00.";
      return;
    }
    request.seconds = (match[1] === "-" ? -1 : 1) *
      (Number(match[2]) * 3600 + Number(match[3]) * 60 + Number(match[4]));
  }
  return persist(request);
}

async function persist(request) {
  if (saving) return;
  pauseJourney();
  saving = true;
  const last = strip[selected]?.id;
  const prior = selected;
  el("message").textContent = "Saving…";
  try {
    const response = await fetch("./review", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({...request, revision})
    });
    const result = await response.json();
    if (!response.ok) {
      el("message").textContent = result.error || "Could not save. Reload to try again.";
      return;
    }
    loadReview(result);
    applyFilters();
    const index = strip.findIndex(item => item.id === last);
    if (index >= 0) choose(index, false);
    else if (desktop && strip.length) choose(Math.min(prior,strip.length-1), false);
    el("message").textContent = "Saved in this library.";
    if (desktop) {
      clearTimeout(savedTimer);
      savedTimer = setTimeout(() => {
        if (el("message").textContent === "Saved in this library.") el("message").textContent = "";
      }, 1600);
    }
  } catch {
    el("message").textContent = "Couldn’t verify the change. Reload to check.";
  } finally {
    saving = false;
  }
}

// The document may reload while requests from the previous viewer are
// still draining. Retry only the read, never a review or a write.
async function readCatalog() {
  for (const delay of [0, 120, 400, 1000]) {
    if (delay) await new Promise(resolve => setTimeout(resolve, delay));
    const controller = new AbortController();
    const timer = setTimeout(() => controller.abort(), delay === 0 ? 8000 : 60000);
    try {
      const response = await fetch("./catalog", {cache:"no-store", signal:controller.signal});
      if (response.ok) return await response.json();
      if (response.status < 500) break;
    } catch (error) {
      if (delay === 1000) throw error;
    } finally { clearTimeout(timer); }
  }
  throw new Error("Catalog unavailable");
}

async function start() {
  el("help").onclick = () => el("help-panel").showModal();
  const data = await readCatalog();
  reader = data.reader;
  if (data.ai) setupAI();
  loadReview(data);
  el("library").textContent = data.demo ? "Demo library" : "Local library";
  el("demo-note").hidden = !data.demo;
  if (data.demo && data.tracks.length) el("demo-note").textContent =
    "Two synthetic visits. Approve +03:00:06 for Demo Camera to add ten track estimates.";
  if (data.desktop) setupDesktop(data);
  if (!items.length) return;
  el("viewer").hidden = false;
  for (const name of [...new Set(items.map(item => item.camera || "Unknown"))].sort()) {
    el("camera").add(new Option(name, name));
  }
  const trips = new Map(items.map(item => [item.trip, item.trip_label]));
  for (const [id, label] of trips) el("trip").add(new Option(label, String(id)));
  el("scope").onchange = el("camera").onchange = el("trip").onchange = applyFilters;
  el("group").onchange = showClock;
  el("approve").onclick = () => saveClock("approve");
  el("revoke").onclick = () => saveClock("revoke");
  el("public").onclick = () => {
    const item = strip[selected];
    return persist({action: item.public ? "unpublish" : "publish", id: item.id});
  };
  el("confirm").onclick = () => persist({action: "confirm", id: strip[selected].id});
  el("undo").onclick = () => persist({action: "reset", id: strip[selected].id});
  el("edit").onclick = () => {
    if (desktop) gridMode(false);
    const item = strip[selected];
    el("latitude").value = item.lat ?? "";
    el("longitude").value = item.lon ?? "";
    el("map-hint").hidden = !map;
    el("position").hidden = false;
    el("latitude").focus();
  };
  el("cancel").onclick = () => { el("position").hidden = true; };
  el("position").onsubmit = event => {
    event.preventDefault();
    return persist({action: "locate", id: strip[selected].id,
      lat: el("latitude").valueAsNumber, lon: el("longitude").valueAsNumber});
  };
  el("clear").onclick = applyFilters;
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
  setupExplorer();
  watchLayout();
  // First paint comes from the catalog, independent of restored form
  // controls, viewport size, WebGL, or the previous review selection.
  clearRanking();
  resetExplorer();
  for (const id of ["camera", "trip", "scope"]) el(id).selectedIndex = 0;
  filtered = items.slice();
  places = filtered.filter(located);
  el("fit").disabled = !places.length;
  showStrip();
  fitMap();
  if (data.map) {
    try {
      await loadMap(event => {
        if (el("position").hidden) return;
        el("latitude").value = event.lngLat.lat.toFixed(6);
        el("longitude").value = nearby(event.lngLat.lng, 0).toFixed(6);
      }, api => setupMaps(api, data));
    } catch {
      offline = true;
      schedulePins();
    }
  }
}

document.addEventListener("DOMContentLoaded", () => start().catch(error => {
  console.error("Viewer startup failed", error);
  const retry = document.createElement("button");
  retry.textContent = "Retry";
  retry.onclick = () => location.reload();
  el("status").after(retry);
  el("status").textContent = "Couldn’t open this library. Restart Photo Atlas and reload.";
}));
