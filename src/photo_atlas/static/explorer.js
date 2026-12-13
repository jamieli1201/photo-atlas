"use strict";

let cursor = null;
function paintCursor() {
  const marker = el("traveler");
  marker.hidden = !cursor;
  if (cursor) {
    const {x, y} = project(cursor, el("pins").clientWidth, el("pins").clientHeight);
    marker.style.transform = "translate(" + x + "px," + y + "px)";
  }
}

let journeyData;
let spots = new Map();
let profileRows = [];
let activeTrips = new Set();
let events = [];
let frames = [];
let travel = 0;
let animation = null;
let previousTick = 0;
let timelineEnd = 0;
const when = t => new Date(t * 1000).toISOString().slice(0, 16).replace("T", " ");
const stamp = t => when(t).slice(5);
const duration = s => {
  const mins = Math.round(s / 60);
  if (!mins) return s ? "<1 min" : "0 min";
  return mins < 60 ? mins + " min" : Math.floor(mins/60) + " h " + (mins % 60 ? mins % 60 + " min" : "");
};
const placeName = p => p.lat.toFixed(4) + ", " + p.lon.toFixed(4);
const visitsOf = rows => [...new Set(rows.map(p => p.visit).filter(Boolean))];
const settingFields = {focal: "All lengths", aperture: "All apertures", lens: "All lenses"};
function setting(key, value) {
  if (!value) return "—";
  if (key === "shutter") return value < .5 ? "1/" + Math.round(1/value) + " s" : value + " s";
  return key === "focal" ? value + " mm" : key === "aperture" ? "f/" + value : String(value);
}

function loadExplorer(data) {
  journeyData = data;
  for (const [key, label] of Object.entries(settingFields)) {
    const menu = el(key);
    const value = menu.value;
    const choices = [...new Set(items.map(p => p[key]).filter(Boolean))];
    choices.sort((a, b) => typeof a === "number" ? a-b : a.localeCompare(b));
    menu.replaceChildren(new Option(label, ""));
    for (const choice of choices) menu.add(new Option(setting(key, choice), String(choice)));
    if (choices.some(c => String(c) === value)) menu.value = value;
  }
}

function matchesSettings(p) {
  return (!el("minimum").value || p.rating >= Number(el("minimum").value)) &&
    Object.keys(settingFields).every(k => !el(k).value || String(p[k]) === el(k).value);
}

function groupSpots(rows) {
  const groups = new Map();
  for (const p of rows) {
    if (!p.place) continue;
    if (!groups.has(p.place)) groups.set(p.place, []);
    groups.get(p.place).push(p);
  }
  return groups;
}

function repeatSelection(rows) {
  if (!el("returns").checked) return rows;
  const keys = new Set([...groupSpots(rows)].filter(([, group]) => visitsOf(group).length > 1).map(([k]) => k));
  return rows.filter(p => keys.has(p.place));
}

function profiles() {
  const menu = el("place");
  const previous = Number(menu.value);
  spots = new Map([...groupSpots(strip)].sort((a, b) => b[1].length-a[1].length));
  menu.replaceChildren();
  el("profile-count").textContent = spots.size + (spots.size === 1 ? " place" : " places") +
    " · " + [...spots.values()].filter(list => visitsOf(list).length > 1).length + " revisited";
  el("profile-content").hidden = !spots.size;
  for (const [id, list] of spots) {
    const visits = visitsOf(list).length;
    menu.add(new Option(list.length + " photos · " + placeName(list[0]) + " · " +
      visits + (visits === 1 ? " visit" : " visits"), String(id)));
  }
  if (spots.has(previous) && saving) menu.value = String(previous);
  if (spots.size) selectPlace();
}

function selectPlace() {
  const group = spots.get(Number(el("place").value));
  group.sort((a, b) => (a.t ?? Infinity) - (b.t ?? Infinity));
  const choices = el("visit");
  const previous = choices.value;
  choices.replaceChildren(new Option("All visits", ""));
  const visits = new Map();
  for (const p of group) if (p.visit && !visits.has(p.visit)) visits.set(p.visit, p);
  for (const p of [...visits.values()].reverse()) {
    choices.add(new Option((choices.length === 1 ? "Latest · " : "") + when(p.t) + " · " + p.trip_label, String(p.visit)));
  }
  if (saving && visits.has(Number(previous))) choices.value = previous;
  el("seasons").disabled = visitsOf(group.filter(p => p.has_preview)).length < 2;
  stats();
}

function frequency(rows, key) {
  const counts = new Map();
  for (const p of rows) if (p[key]) counts.set(p[key], (counts.get(p[key]) || 0)+1);
  return [...counts].sort((a,b) => b[1]-a[1]);
}

function stats() {
  const group = spots.get(Number(el("place").value));
  const visit = Number(el("visit").value);
  profileRows = group.filter(p => !visit || p.visit === visit);
  const iso = profileRows.map(p => p.iso).filter(Boolean).sort((a,b) => a-b);
  const mid = Math.floor(iso.length/2);
  const names = key => frequency(profileRows, key).map(([s,n]) => s + " (" + n + ")").join(", ") || "—";
  const mode = key => {
    const counts = frequency(profileRows, key);
    return counts.filter(x => x[1] === counts[0][1]).map(([v]) => setting(key, v)).join(", ") || "—";
  };
  const spans = new Map();
  for (const p of profileRows) {
    if (!p.visit) continue;
    if (!spans.has(p.visit)) spans.set(p.visit, [p.t,p.t]);
    spans.get(p.visit)[1] = p.t;
  }
  for (const stop of journeyData.stops) {
    if (stop.inferred || !spans.has(stop.visit)) continue;
    const range = spans.get(stop.visit);
    range[0] = Math.min(range[0], stop.start);
    range[1] = Math.max(range[1], stop.end);
  }
  const seconds = [...spans.values()].reduce((n,[a,b]) => n+b-a, 0);
  const facts = [
    ["Photos", profileRows.length], ["Visits", spans.size], ["Time observed", seconds ? duration(seconds) : "—"],
    ["Focal length", mode("focal")], ["Aperture", mode("aperture")], ["Shutter", mode("shutter")],
    ["Median ISO", !iso.length ? "—" : iso.length%2 ? iso[mid] : (iso[mid-1]+iso[mid])/2],
    ["Cameras", names("camera")], ["Lenses", names("lens")]
  ];
  const list = el("stats");
  list.replaceChildren();
  for (const [name,value] of facts) {
    const entry = document.createElement("div");
    const strong = document.createElement("strong");
    strong.textContent = value;
    entry.append(name, strong);
    list.append(entry);
  }
  const best = el("best");
  best.replaceChildren();
  const rated = profileRows.filter(p => p.rating && p.has_preview).sort((a,b) => b.rating-a.rating).slice(0,6);
  best.append(rated.length ? "Top rated" : "No rated photos here yet");
  for (const p of rated) {
    const btn = document.createElement("button");
    const img = document.createElement("img");
    img.alt = p.name;
    img.src = thumbnail(p);
    btn.append(img, p.rating + "/5");
    btn.onclick = () => choose(strip.indexOf(p));
    best.append(btn);
  }
}

let comparisonPhotos = [];
function openVisits() {
  pauseJourney();
  comparisonPhotos = spots.get(Number(el("place").value)).filter(p => p.visit && p.has_preview);
  el("before").replaceChildren();
  el("after").replaceChildren();
  for (const p of comparisonPhotos) el("before").add(new Option(when(p.t) + " · " + p.name, String(p.id)));
  el("overlap").checked = true;
  el("layout").value = "pair";
  el("wipe").value = "50";
  otherVisit();
  el("revisit").showModal();
}

function otherVisit() {
  const first = comparisonPhotos.find(p => p.id === Number(el("before").value));
  const last = el("after").value;
  el("after").replaceChildren();
  for (const p of comparisonPhotos.slice().reverse()) {
    if (p.visit !== first.visit) el("after").add(new Option(when(p.t) + " · " + p.name, String(p.id)));
  }
  if ([...el("after").options].some(o => o.value === last)) el("after").value = last;
  drawVisit();
}

let alignmentRequest;
function clearAlignment() {
  alignmentRequest?.abort();
  el("frames").classList.remove("aligned");
  el("overlap-mask").hidden = el("overlap-label").hidden = true;
  el("alignment").textContent = "";
}

async function alignVisits() {
  const notice = el("alignment");
  const controller = new AbortController();
  alignmentRequest = controller;
  const {signal} = controller;
  const first = Number(el("before").value), second = Number(el("after").value);
  function fallback(reason) {
    if (signal.aborted) return;
    el("layout").value = "slider";
    notice.textContent = reason + " Showing the original slider.";
  }
  notice.textContent = "Checking shared details…";
  try {
    const response = await fetch("./align", {method:"POST", signal,
      headers:{"Content-Type":"application/json"}, body:JSON.stringify({first,second})});
    const result = await response.json();
    if (!response.ok || !result.aligned) return fallback(result.reason || result.error || "Alignment unavailable.");
    const image = new Image();
    image.src = result.image;
    await image.decode();
    if (signal.aborted) return;
    const mask = el("overlap-mask");
    mask.width = result.width;
    mask.height = result.height;
    const ctx = mask.getContext("2d");
    ctx.fillStyle = getComputedStyle(document.documentElement).getPropertyValue("--ink");
    ctx.fillRect(0,0,mask.width,mask.height);
    ctx.globalCompositeOperation = "destination-out";
    ctx.drawImage(image,0,0);
    el("right-photo").src = result.image;
    el("frames").classList.add("aligned");
    el("overlap-label").hidden = false;
    mask.hidden = !el("overlap").checked;
    notice.textContent = result.overlap + "% of first frame shared · " + result.inliers +
      " matches · Shading marks areas outside the overlap.";
  } catch {
    fallback("Alignment unavailable.");
  }
}

function drawVisit() {
  clearAlignment();
  const notes = [];
  for (const [name, target] of [["before","left-photo"], ["after","right-photo"]]) {
    const p = comparisonPhotos.find(q => q.id === Number(el(name).value));
    el(target).src = thumbnail(p);
    el(target).alt = p.name + " · " + when(p.t);
    notes.push([p.trip_label, setting("focal",p.focal), setting("aperture",p.aperture),
      p.iso ? "ISO " + p.iso : ""].filter(Boolean).join(" · "));
  }
  el("exposures").textContent = notes.join("   /   ");
  el("wipe").hidden = el("layout").value === "pair";
  el("frames").classList.toggle("wipe", !el("wipe").hidden);
  el("frames").style.setProperty("--split", el("wipe").value + "%");
  if (el("layout").value === "aligned") alignVisits();
}

function drawRoutes() {
  const enabled = line => activeTrips.has(line.trip) && el(line.source === "GPX" ? "recorded" : "estimated").checked;
  paths = journeyData.lines.filter(enabled);
  shade = el("uncertainty").checked;
  stopLabels = el("stops").checked ? journeyData.stops.filter(s => activeTrips.has(s.trip))
    .sort((a,b) => Number(b.overnight)-Number(a.overnight))
    .map(s => ({...s, label: (s.overnight ? "Overnight · " : "") + duration(s.end-s.start) + (s.inferred ? "?" : "")})) : [];
  schedulePins();
}

function updateExplorer() {
  pauseJourney();
  profiles();
  cursor = null;
  const byTrip = new Map();
  for (let i = 0; i < strip.length; i++) {
    const p = strip[i];
    if (!located(p)) continue;
    if (!byTrip.has(p.trip)) byTrip.set(p.trip, {label:p.trip_label, shots:[], lines:[]});
    if (p.t != null) byTrip.get(p.trip).shots.push({p, i});
  }
  activeTrips = new Set(byTrip.keys());
  drawRoutes();
  const tracks = journeyData.tracks.filter(t => byTrip.has(t.trip));
  el("track-info").textContent = tracks.map(t => t.name + " · " + t.zone).join("   /   ");
  for (const line of journeyData.lines) byTrip.get(line.trip)?.lines.push(line);
  frames = [];
  events = [];
  timelineEnd = travel = 0;
  for (const trip of byTrip.values()) trip.shots.sort((a,b) => a.p.t-b.p.t);
  for (const [id, trip] of [...byTrip].sort((a,b) => (a[1].shots[0]?.p.t || 0)-(b[1].shots[0]?.p.t || 0))) {
    if (!trip.shots.length && !trip.lines.length) continue;
    const knots = new Map(trip.shots.map(s => [s.p.t, {p:s.p}]));
    for (const line of trip.lines) {
      for (const p of line.points) {
        const key = knots.get(p.t) || {p};
        key.p = p;
        if (p !== line.points.at(-1)) key.out = line;
        if (p !== line.points[0]) key.into = line;
        knots.set(p.t, key);
      }
      if (line.mode !== "Stop" && line.meters > 0) events.push({trip:id, t:line.points[0].t,
        label:line.mode + " · " + (line.meters/1000).toFixed(2) + " km · " + line.source});
    }
    for (const s of journeyData.stops) if (s.trip === id) {
      events.push({trip:id, t:s.start, label:(s.overnight ? "Overnight" : "Stop") + " · " +
        duration(s.end-s.start) + (s.inferred ? " possible" : "")});
    }
    let shot = 0;
    let prev;
    const ordered = [...knots].sort((a,b) => a[0]-b[0]);
    // A photo between two samples inherits their segment for continuous scrubbing.
    // Never join two separate recordings just because their times are close.
    let edge;
    for (let j = ordered.length-1; j >= 0; j--) {
      const knot = ordered[j][1];
      if (knot.into || knot.out) edge = knot.into;
      else knot.nextEdge = edge;
    }
    for (const [t, knot] of ordered) {
      if (prev?.out && prev.out === knot.nextEdge) knot.into = knot.out = prev.out;
      while (shot+1 < trip.shots.length && trip.shots[shot+1].p.t <= t) shot++;
      const continuous = !!prev?.out && prev.out === knot.into;
      if (frames.length) timelineEnd += continuous ? t-prev.t : Math.min(45, prev ? t-prev.t : 45);
      prev = {...knot, t, trip:id, position:timelineEnd, continuous, index:trip.shots[shot]?.i ?? selected};
      frames.push(prev);
    }
  }
  const segment = el("segment");
  events.sort((a,b) => a.t-b.t);
  segment.replaceChildren(new Option(events.length ? "All route sections (" + events.length + ")" : "No recorded journey", ""));
  events.forEach((e,i) => segment.add(new Option(stamp(e.t) + " · " + e.label + " · " + byTrip.get(e.trip).label, String(i))));
  segment.disabled = !events.length;
  el("play").disabled = el("seek").disabled = !timelineEnd;
  el("seek").value = "0";
  el("moment").textContent = frames.length ? when(frames[0].t) : "No dated locations";
}

function pauseJourney() {
  if (animation !== null) cancelAnimationFrame(animation);
  animation = null;
  el("play").textContent = "Play";
}

function syncJourney(photo) {
  pauseJourney();
  cursor = null;
  el("segment").value = "";
  const frame = frames.find(f => f.trip === photo?.trip && f.t === photo?.t);
  if (!frame) {
    el("moment").textContent = "Outside journey";
    travel = 0;
    el("seek").value = "0";
    return;
  }
  travel = frame.position;
  el("seek").value = String(Math.round(10000 * travel / (timelineEnd || 1)));
  el("moment").textContent = when(frame.t);
}

function seekTo(value) {
  if (!frames.length) return;
  travel = Math.min(value, timelineEnd);
  let lo = 0, hi = frames.length;
  while (lo+1 < hi) {
    const m = (lo+hi) >> 1;
    if (frames[m].position <= travel) lo = m;
    else hi = m;
  }
  const a = frames[lo], b = frames[lo+1];
  const f = b?.continuous ? (travel-a.position)/(b.position-a.position) : 0;
  cursor = f ? {lat:a.p.lat+(b.p.lat-a.p.lat)*f, lon:nearby(a.p.lon+(nearby(b.p.lon,a.p.lon)-a.p.lon)*f,0)} : a.p;
  if (selected !== a.index) choose(a.index, false);
  el("seek").value = String(Math.round(10000*travel/(timelineEnd || 1)));
  el("moment").textContent = when(a.t+(f ? f*(b.t-a.t) : 0));
  const w = el("pins").clientWidth, h = el("pins").clientHeight;
  const {x,y} = project(cursor,w,h);
  if (x < 20 || x > w-20 || y < 20 || y > h-20) {
    focusMap(cursor);
    schedulePins();
  }
  paintCursor();
}

function advance(now) {
  const dt = Math.max(0, Math.min(150, now-previousTick));
  previousTick = now;
  seekTo(travel + dt * timelineEnd / 45000 * Number(el("speed").value));
  if (travel >= timelineEnd) pauseJourney();
  else animation = requestAnimationFrame(advance);
}

function resetExplorer() {
  for (const id of [...Object.keys(settingFields), "minimum"]) el(id).value = "";
  el("returns").checked = false;
  el("speed").value = "1";
  for (const id of ["recorded","estimated","stops","uncertainty"]) el(id).checked = true;
}

function setupExplorer() {
  onProject = () => { paintCursor(); paintEstimate(); };
  for (const id of [...Object.keys(settingFields), "minimum", "returns"]) el(id).onchange = applyFilters;
  for (const id of ["recorded","estimated","stops","uncertainty"]) el(id).onchange = () => {
    drawRoutes();
    if (overview) fitMap();
  };
  el("place").onchange = selectPlace;
  el("visit").onchange = stats;
  el("rating").onchange = () => persist({action:"rate", id:strip[selected].id, stars:Number(el("rating").value)});
  el("isolate").onclick = () => {
    const rows = profileRows.slice();
    showStrip(rows);
    choose(0);
  };
  if (aiEnabled) el("layout").add(new Option("Aligned slider", "aligned"));
  el("overlap").onchange = () => { el("overlap-mask").hidden = !el("overlap").checked; };
  el("revisit").onclose = clearAlignment;
  el("seasons").onclick = openVisits;
  el("before").onchange = otherVisit;
  el("after").onchange = el("layout").onchange = drawVisit;
  el("wipe").oninput = () => el("frames").style.setProperty("--split", el("wipe").value+"%");
  el("play").onclick = () => {
    if (animation !== null) return pauseJourney();
    if (travel >= timelineEnd) travel = 0;
    el("segment").value = "";
    previousTick = performance.now();
    animation = requestAnimationFrame(advance);
    el("play").textContent = "Pause";
  };
  el("seek").oninput = () => {
    pauseJourney();
    el("segment").value = "";
    seekTo(timelineEnd * Number(el("seek").value)/10000);
  };
  el("segment").onchange = () => {
    pauseJourney();
    if (!el("segment").value) {
      seekTo(0);
      fitMap();
      return;
    }
    const e = events[Number(el("segment").value)];
    const frame = frames.find(f => f.trip === e.trip && f.t === e.t);
    if (frame) {
      seekTo(frame.position);
      focusMap(frame.p);
      schedulePins();
    }
  };
}
