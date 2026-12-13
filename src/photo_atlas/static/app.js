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
  mapLinks(item);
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
  el("date").textContent = item ? displayDate(item) + (showingResult() && !located(item) ? " · No location" : "") : "";
  const facts = el("facts");
  facts.replaceChildren();
  el("review").hidden = !item;
  el("position").hidden = true;
  if (!item) return;
  el("public").hidden = item.kind !== "photo" || !item.has_preview;
  el("public").textContent = item.public ? "On website map · Remove" : "Include on website map";
  el("public").setAttribute("aria-pressed", String(item.public));
  el("reason").textContent = locationReason(item);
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
  if (desktop) {
    syncGrid(index);
    showCheckPhoto(item);
  }
  if (center && item && located(item) && !checking()) focusEstimate(item);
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
    if (desktop && showingResult() && !inRecentTrip(item)) return false;
    if (trip && String(item.trip) !== trip) return false;
    if (camera && (item.camera || "Unknown") !== camera) return false;
    if (!matchesSettings(item)) return false;
    if (scope === "gpx") return !!item.gpx;
    if (scope === "visual") return !!item.visual?.length;
    if (scope === "conflict") return !!item.conflict;
    if (scope === "review") return item.confidence !== "Verified" &&
      (!desktop || ((!reviewTrips || reviewTrips.has(item.trip)) && (!unplacedOnly || !located(item))));
    if (scope === "public") return item.public;
    if (scope === "gps") return located(item);
    if (scope === "missing") return !located(item);
    return scope === "all" || scope === item.confidence;
  });
  if (desktop && deskQuery) filtered = filtered.filter(p => [p.name,p.trip_label,p.camera,p.lens,p.taken].some(v => v?.toLowerCase().includes(deskQuery)));
  filtered = rankSelection(repeatSelection(filtered));
  if (desktop && scope === "review") filtered.sort((a,b)=>Number(located(a))-Number(located(b)));
  places = filtered.filter(located);
  el("fit").disabled = !places.length;
  showStrip();
  fitMap();
  if (checking() && strip[selected] && located(strip[selected])) focusMap(strip[selected]);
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
    ? items.length + " items · " + items.filter(item => item.public).length + " on website map · " + items.filter(located).length + " mapped · " +
      items.filter(item => !located(item)).length + " unplaced · Reader: " + reader
    : "No items yet. Run photo-atlas import with your folder path, then reload.";
  el("clocks").hidden = !groups.length || Boolean(desktop && panel.dataset.screen !== "clocks");
  el("clock-count").textContent = pending ? pending + " to review" : "Approved";
  el("group").replaceChildren();
  groups.forEach((group, index) => {
    el("group").add(new Option(group.label + " · " + group.camera, String(index)));
  });
  const same = groups.findIndex(g => g.trip === previous?.trip && g.camera === previous.camera);
  el("group").value = String(Math.max(0, same));
  showClock();
}

function showClockPair(group) {
  const picker = el("clock-picker");
  const prompt = el("clock-prompt");
  const lists = {phone: el("clock-phones"), shot: el("clock-shots")};
  picker.hidden = true;
  for (const list of Object.values(lists)) {
    list.replaceChildren();
    list.onscroll = null;
    list.scrollTop = 0;
  }
  const saved = group?.selected_pair;
  const offered = group && group.proposal !== null && (!desktop || (group.clear && !group.declined));
  if (!group || !el("clocks").open || (!saved && !group.needs_clock && (offered || group.approved !== null))) return;
  const photos = items.filter(p => p.trip === group.trip && p.has_preview && p.recorded && p.kind === "photo");
  const choices = {
    phone: photos.filter(p => p.clock_reference && p.camera !== group.camera),
    shot: photos.filter(p => p.clock_target && p.camera === group.camera)
  };
  picker.hidden = false;
  const available = choices.phone.length && choices.shot.length;
  el("clock-columns").hidden = !available;
  if (!available) {
    prompt.textContent = askingClock ? "No matching pair is available. Confirm the time or leave these photos unplaced." :
      "To match a moment, add dated phone and camera photos with previews to this trip. You can also enter the time difference manually.";
    return;
  }
  el("clock-phone-title").textContent = choices.phone.every(p => p.clock_reference === "phone") ? "Phone" : "Reference photo";
  el("clock-shot-title").textContent = group.camera || "Camera";
  const start = askingClock ? "Pick a phone photo and a camera photo taken at the same moment." :
    "Which two photos were taken at the same moment? Pick one on each side. The second click saves the correction.";
  prompt.textContent = saved ? "You matched these two photos. Remove approval to choose again." : start;
  const selected = {};
  async function pick(side, card, photo) {
    if (saving) return;
    const previous = selected[side];
    if (previous) previous.card.setAttribute("aria-pressed", "false");
    if (previous?.card === card) {
      delete selected[side];
      prompt.textContent = start;
      return;
    }
    card.setAttribute("aria-pressed", "true");
    selected[side] = {card, id: photo.id};
    if (!selected.phone || !selected.shot) {
      prompt.textContent = "Choose the same moment on the other side to save. Click the selected photo again to clear it.";
      return;
    }
    prompt.textContent = "Saving the clock correction…";
    await persist({action: "pair", camera: group.camera, trip: group.trip,
      phone: selected.phone.id, shot: selected.shot.id});
    // A successful save rebuilds the picker. Keep the first choice on error.
    if (card.isConnected) {
      card.setAttribute("aria-pressed", "false");
      delete selected[side];
      prompt.textContent = el("message").textContent;
    } else if (el("revoke").isConnected && !el("revoke").hidden) {
      el("revoke").focus({preventScroll: true});
    }
  }
  for (const [side, list] of Object.entries(lists)) {
    const rows = saved ? choices[side].filter(p => p.id === saved[side]) : choices[side];
    rows.sort((a,b) => a.recorded.localeCompare(b.recorded) || a.id - b.id);
    let next = 0;
    function appendCards() {
      for (const p of rows.slice(next, next + 24)) {
        const card = document.createElement(saved ? "div" : "button");
        card.className = "clock-card";
        const photo = new Image();
        photo.alt = "";
        photo.loading = "lazy";
        photo.src = thumbnail(p);
        const date = document.createElement("span");
        date.textContent = p.recorded.replace("T", " ");
        const name = document.createElement("span");
        name.textContent = p.name;
        card.append(photo, date, name);
        if (!saved) {
          card.setAttribute("aria-pressed", "false");
          card.onclick = () => pick(side, card, p);
        }
        list.append(card);
        next++;
      }
      if (next >= rows.length) list.onscroll = null;
    }
    list.onscroll = () => {
      if (list.scrollTop + list.clientHeight >= list.scrollHeight - 480) appendCards();
    };
    appendCards();
  }
}

function stopRange(start, end) {
  if (start === end) return start.replace("T", " ");
  return start.replace("T", " ") + " – " +
    (start.slice(0,10) === end.slice(0,10) ? end.slice(11) : end.replace("T", " "));
}

function showClock() {
  const group = groups[Number(el("group").value)];
  showClockPair(group);
  if (!group) return;
  el("clock-answers").hidden = !desktop || !group.needs_clock;
  clockVisual(group);
  const applied = group.approved !== null;
  const value = group.approved ?? group.proposal;
  el("delta").value = value === null ? "" : clockText(value);
  el("approve").textContent = applied ? "Update correction" : "Apply correction";
  el("clock-intro").hidden = !el("clock-picker").hidden;
  el("revoke").hidden = !applied;
  const notes = [group.photos + " photos", group.anchors + " GPS photos"];
  if (applied) notes.push("Approved " + clockText(group.approved));
  if (group.approximate || group.timing_margin) notes.push("Approximate camera time");
  if (!applied && group.proposal === null) {
    notes.push(group.visual_warning || "No reliable time match");
  } else if (!group.selected_pair && group.proposal !== null) {
    notes.push(group.coarse ? "Approximate zone from photos" : group.matches + " matching stops");
    if (group.method === "sessions") {
      if (group.refined) notes.push("Close shots at " + group.refined + " stops");
      if (!applied) notes.push("Approximate time · check before approving");
    }
    notes.push("Suggested " + clockText(group.proposal));
  }
  const slope = applied ? group.active_slope : group.slope;
  if (slope) notes.push("Drift " + (slope * 3600).toFixed(2) + " s/h");
  notes.push("Positive = camera fast");
  el("clock-note").textContent = plainWords(notes.join(" · "));
  el("evidence").replaceChildren();
  if (group.selected_pair) return;
  for (const pair of group.evidence) {
    const row = document.createElement("div");
    const cells = group.method === "sessions" ?
      ["Camera · " + stopRange(pair.camera_time, pair.camera_end),
       "Reference · " + stopRange(pair.anchor_time, pair.anchor_end),
       pair.overlap ? Math.floor(pair.overlap / 60) + "m " + pair.overlap % 60 + "s overlap" : "Within stop"] :
      [pair.camera + " · " + pair.camera_time.replace("T", " "),
       pair.anchor + " · " + pair.anchor_time.replace("T", " "), clockText(pair.delta)];
    for (const value of cells) {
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
      el("message").textContent = plainWords(result.error || "Could not save. Reload to try again.");
      return;
    }
    // Undo re-evaluates the recorded times. Surface the first pin this
    // correction actually lost, even if the previous pin is still in range.
    const affected = checking() && request.action === "revoke" ?
      new Set(strip.filter(p=>p.trip===request.trip && p.camera===request.camera && located(p)).map(p=>p.id)) : null;
    loadReview(result);
    applyFilters();
    if (askingClock) {
      el("message").textContent = "";
      nextClock();
      return true;
    }
    const lost = affected && strip.find(p=>affected.has(p.id) && !located(p));
    const index = strip.findIndex(item => item.id === (lost?.id ?? last));
    if (index >= 0) choose(index, false);
    else if (desktop && strip.length) choose(Math.min(prior,strip.length-1), false);
    el("message").textContent = desktop && checking() && !panel.open ? "" : "Saved in this review.";
    if (desktop) {
      clearTimeout(savedTimer);
      savedTimer = setTimeout(() => {
        if (el("message").textContent === "Saved in this review.") el("message").textContent = "";
      }, 1600);
    }
    return true;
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
  appleMapsAvailable = data.mac;
  reader = data.reader;
  if (data.ai) setupAI();
  loadReview(data);
  el("library").textContent = data.demo ? "Sample trip" : "My trips";
  el("demo-note").hidden = !data.demo;
  if (data.demo && data.tracks.length) el("demo-note").textContent = data.desktop ?
    "This sample uses two synthetic visits. Return to my photos brings you back to your own photos." :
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
  el("clocks").ontoggle = () => showClockPair(groups[Number(el("group").value)]);
  el("approve").onclick = () => saveClock("approve");
  el("revoke").onclick = () => saveClock("revoke");
  el("public").onclick = () => {
    const item = strip[selected];
    return persist({action: item.public ? "unpublish" : "publish", id: item.id});
  };
  el("confirm").onclick = () => persist({action: "confirm", id: strip[selected].id});
  el("undo").onclick = () => persist({action: "reset", id: strip[selected].id});
  el("position").oninput = schedulePins;
  el("edit").onclick = () => {
    if (desktop) gridMode(false);
    const item = strip[selected];
    el("latitude").value = item.lat ?? "";
    el("longitude").value = item.lon ?? "";
    el("map-hint").hidden = !map;
    el("position").hidden = false;
    schedulePins();
    if (checking()) el("pin-actions").hidden = true;
    el("latitude").focus();
  };
  el("cancel").onclick = () => {
    el("position").hidden = true;
    schedulePins();
    if (checking()) {
      showCheckPhoto(strip[selected]);
      schedulePins();
      el("move-pin").focus();
    }
  };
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
  filtered = showingResult() ? items.filter(inRecentTrip) : items.slice();
  places = filtered.filter(located);
  el("fit").disabled = !places.length;
  showStrip();
  fitMap();
  if (showingResult()) nextClock();
  if (data.map) {
    try {
      await loadMap(event => {
        if (el("position").hidden) return;
        el("latitude").value = event.lngLat.lat.toFixed(6);
        el("longitude").value = nearby(event.lngLat.lng, 0).toFixed(6);
        schedulePins();
      }, api => setupMaps(api, data));
      if (checking()) showCheckPhoto(strip[selected]);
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
  el("status").textContent = "Couldn’t open these photos. Restart Photo Atlas and reload.";
}));
