"use strict";

// Keep the desktop guide on top of the same catalog and review operations as the CLI.
let reviewTrips = null, checkIds = null, picks, shareRows, unplacedOnly = false;
const checking = () => Boolean(desktop && el("scope").value === "review");
const stageNames = ["Add photos", "Check", "Save"];
const stepButtons = ["new-trip", "queue-open", "save-open"];

function plainWords(text) {
  return String(text ?? "").replace(/PMTiles/gi,"offline map").replace(/embedding photos/gi,"Reading photos")
    .replace(/embeddings?/gi,"photo matches").replace(/OpenCLIP/g,"photo search")
    .replace(/anchors?/gi,"reference photos").replace(/segments?/gi,"route sections")
    .replace(/\bpublic\b/gi,"website").replace(/\bprivate\b/gi,"local").replace(/\blibrary\b/gi,"trip")
    .replace(/\bexported\b/gi,"saved for your website").replace(/\bexporting\b/gi,"saving").replace(/\bexport\b/gi,"website folder")
    .replace(/offset/gi,"time difference").replace(/No clock approval/g,"Check the camera clock first");
}

function locationReason(item) {
  const text = plainWords(item.reason);
  if (!checking() || document.body.classList.contains("advanced") || item.conflict || item.track_warning) return text;
  if (item.gpx) return "Matched your recorded route";
  if (text.startsWith("Nearest location")) return "Used the nearest recorded location";
  if (text.includes(" → ")) return "Estimated between two recorded locations";
  return text.replace("No bracketing GPS photos","No GPS photos on both sides of this time")
    .replace("Implausible travel speed","The locations are too far apart for the time between photos");
}

function stage(number) {
  stepButtons.forEach((id, i) => {
    if (i + 1 === number) el(id).setAttribute("aria-current", "step");
    else el(id).removeAttribute("aria-current");
  });
}

function panelSteps(id) {
  const number = id === "wizard" ? 1 : id === "clocks" ? 2 :
    ["finish", "confirm-files", "share-picks", "share-home", "publication"].includes(id) ? 3 : 0;
  const bar = el("panel-steps");
  bar.hidden = !number;
  bar.replaceChildren();
  if (!number) return;
  stage(number);
  stageNames.forEach((name, i) => {
    const label = make("span", (i + 1) + " " + name);
    if (number === i + 1) label.setAttribute("aria-current", "step");
    if (i) bar.append(make("span", "→"));
    bar.append(label);
  });
}

function advanced(open) {
  document.body.classList.toggle("advanced", open);
  el("sidebar").hidden = !open;
  el("options").setAttribute("aria-expanded", String(open));
  if (strip[selected]) el("reason").textContent = locationReason(strip[selected]);
  refreshMap();
}

function openClock(group) {
  if (group) el("group").value = String(groups.indexOf(group));
  showPanel("clocks", "Camera clocks");
  el("clocks").open = true;
  panel.querySelector("#manual-clock").open = false;
  panel.append(el("message"));
  showClock();
}

function clockSummary(group) {
  const name = /^ILCE-|^DSC-/i.test(group.camera) ? "Sony" : group.camera;
  const seconds = Math.abs(group.approved);
  const time = group.timing_margin && seconds >= 60 ? Math.round(seconds / 60) * 60 : seconds;
  if (time === 0) return "Your " + name + "’s clock was already on time.";
  const units = [[Math.floor(time/3600),"hour"],[Math.floor(time/60)%60,"minute"],[time%60,"second"]];
  const duration = units.filter(([n]) => n).map(([n,u]) => n+" "+u+(n===1?"":"s")).join(" ");
  const approximate = group.timing_margin || group.approximate ? "about " : "";
  return "Your " + name + "’s clock was " + approximate + duration +
    (group.approved > 0 ? " ahead." : " behind.") + " Fixed.";
}

function canPair(group) {
  return items.some(p=>p.trip===group.trip && p.clock_reference && p.has_preview && p.camera!==group.camera) &&
    items.some(p=>p.trip===group.trip && p.clock_target && p.has_preview && p.camera===group.camera);
}

function clockBanners() {
  const host = el("clock-banners");
  host.replaceChildren();
  if (checking()) {
    const relevant = groups.filter(g => (!reviewTrips || reviewTrips.has(g.trip)) &&
      (!el("trip").value || String(g.trip) === el("trip").value));
    for (const group of relevant) {
      const row = make("div", "");
      if (relevant.length > 1) row.append(make("strong", group.label));
      if (group.automatic) {
        row.append(make("span",clockSummary(group)),
          make("button","Undo",()=>persist({action:"revoke",trip:group.trip,camera:group.camera})),
          make("button","See why",()=>openClock(group)));
      } else if (group.approved === null) {
        const match = !group.declined && canPair(group);
        const text = group.declined ? "Clock correction removed for " + group.camera + "." :
          "Using " + group.camera + "’s recorded time.";
        row.append(make("span",text), make("button",match ? "Match photos" : "Check clock",()=>openClock(group)));
      } else continue;
      host.append(row);
    }
    const missing = items.filter(p=>!located(p) && (!reviewTrips || reviewTrips.has(p.trip)) &&
      (!el("trip").value || String(p.trip) === el("trip").value));
    if (missing.length || unplacedOnly) {
      const row = make("div","");
      const dated = missing.filter(p=>p.taken).length;
      if (dated) row.append(make("span",dated + " · Couldn't place (no phone photo within 1.5 hours)"));
      if (missing.length > dated) row.append(make("span",(missing.length-dated) + " without a capture time"));
      row.append(make("button",unplacedOnly ? "Show all pins" : "Show unplaced photos",()=>{
        unplacedOnly = !unplacedOnly;
        applyFilters();
      }));
      host.append(row);
    }
  }
  host.hidden = !host.childElementCount;
}

function showCheckPhoto(item) {
  if (!checking()) return;
  const hasPin = Boolean(item && located(item));
  el("right-pin").disabled = !hasPin;
  el("right-pin").title = hasPin ? "Confirm this location" : "Move the pin first or skip this photo";
  el("pin-actions").hidden = !item;
  el("purpose").textContent = !item ? "Choose Save to write locations or return to your photos." :
    hasPin ? "Save now or check individual pins." :
    "No location yet. Move the pin to where you took this photo or skip it.";
  if (hasPin) focusEstimate(item);
  if (item && !desktop.remember && !desktop.demo && desktop.cursor !== item.id) {
    desktop.cursor = item.id;
    command("cursor",{id:item.id}).catch(()=>{});
  }
}

function refreshGuide(review) {
  document.body.classList.toggle("checking", review);
  stage(2);
  if (!review) {
    unplacedOnly = false;
    checkIds = reviewTrips = null;
    el("purpose").textContent = "Choose a photo to see where it was taken.";
  } else {
    if (!checkIds) checkIds = new Set(filtered.map(p=>p.id));
    const total = checkIds.size;
    const checked = items.filter(p=>checkIds.has(p.id) && p.confidence === "Verified").length;
    el("checked").textContent = checked + " of " + total + " checked";
    el("check-progress").max = total || 1;
    el("check-progress").value = checked;
    showCheckPhoto(strip[selected]);
  }
  clockBanners();
}

function beginCheck(recent=false) {
  resetView();
  advanced(false);
  gridMode(false);
  reviewTrips = recent && desktop.recent.length ? new Set(desktop.recent) : null;
  const cursor = desktop.cursor;
  if (recent && desktop.queue.length) checkIds = new Set(desktop.queue);
  el("scope").value = "review";
  applyFilters();
  const prior = recent ? strip.findIndex(p=>p.id===cursor) : -1;
  if (prior > 0) choose(prior);
}

function importFinished(result) {
  sessionStorage.setItem("check-import","yes");
  reopen(/unavailable|skipped|matching iPhone photos/i.test(result) ? result : "");
}

function bindGuide() {
  el("sidebar").before(el("steps"));
  el("steps").hidden = false;
  document.body.classList.toggle("first-run", !items.length);
  stage(items.length ? 2 : 1);
  advanced(false);
  el("options").hidden = !items.length;
  el("check-more").disabled = !items.length;
  handle("options",()=>advanced(el("sidebar").hidden));
  handle("open-tools",()=>preferences("extras"));
  handle("check-more",()=>beginCheck());
  handle("queue-open",()=>beginCheck());
  handle("done-check",()=>{ resetView(); advanced(false); });
  handle("right-pin",()=>el("confirm").click());
  handle("move-pin",()=>{
    el("edit").click();
    el("position").scrollIntoView({block:"nearest"});
    el("latitude").focus({preventScroll:true});
  });
  for (const button of document.querySelectorAll("[data-open]")) {
    const id = button.dataset.open;
    button.disabled = (!items.length && id !== "more-help") || (id === "clock-open" && !groups.length);
    button.onclick = () => {
      if (["organize","clock-open","layers-open","search-open","places-open"].includes(id)) {
        el(id).click();
      } else {
        panel.close();
        if (id === "options") { resetView(); advanced(true); }
        else el(id).click();
      }
    };
  }
  for (const button of document.querySelectorAll("button[aria-label]")) {
    if (!button.title) button.title = button.getAttribute("aria-label");
  }
}

function pickCount() {
  const here = shareRows.filter(p=>picks.has(p.id)).length;
  const other = picks.size - here;
  el("selection-count").textContent = picks.size + " selected for the website" +
    (other ? " · " + other + " from other trips" : "") + ". Favorites have four or five stars.";
  el("next-share").disabled = !picks.size;
  el("next-share").textContent = desktop.zones.length ? "Preview website map" : "Continue to privacy";
  el("clear-picks").disabled = !picks.size;
}

function drawPicks() {
  const trip = el("pick-trip").value;
  shareRows = items.filter(p=>p.kind==="photo" && p.has_preview && (!trip || String(p.trip)===trip));
  el("favorites").disabled = !shareRows.some(p=>p.rating >= 4);
  const fragment = document.createDocumentFragment();
  for (const p of shareRows) {
    const button = make("button","",()=>{
      if (picks.has(p.id)) picks.delete(p.id);
      else picks.add(p.id);
      button.setAttribute("aria-pressed",String(picks.has(p.id)));
      pickCount();
    });
    const image = new Image();
    image.alt = "";
    image.loading = "lazy";
    image.src = thumbnail(p);
    button.title = p.trip_label + " · " + p.name;
    button.setAttribute("aria-label",button.title);
    button.setAttribute("aria-pressed",String(picks.has(p.id)));
    button.append(image, make("span", p.name));
    if (p.rating >= 4) button.append(make("small","Favorite"));
    fragment.append(button);
  }
  if (!shareRows.length) fragment.append(make("p","No photos with previews in this trip."));
  el("pick-grid").replaceChildren(fragment);
  pickCount();
}

function choosePublic(restart=false) {
  if (task) throw new Error("Wait for the current task to finish.");
  showPanel("share-picks","Pick photos");
  if (restart) {
    picks = new Set(items.filter(p=>p.public && p.has_preview).map(p=>p.id));
    el("include-routes").checked = false;
    el("pick-trip").replaceChildren(new Option("All trips",""), ...tripsList().map(([id,name])=>new Option(name,String(id))));
    el("pick-trip").value = el("trip").value;
  }
  drawPicks();
}

function homeCircle() {
  showPanel("share-home","Hide your home on the website");
  el("home-fields").append(el("privacy"));
  el("privacy").hidden = false;
  el("zone-lat").value = el("zone-lon").value = "";
  el("zone-size").value = 1000;
  el("grid-km").value = desktop.grid;
  el("local-only").checked = desktop.offline;
  zones = desktop.zones.slice();
  paintZones();
  inset("zone-map");
}

function restorePrivacy() {
  if (el("privacy").parentElement === el("home-fields")) {
    el("preferences").insertBefore(el("privacy"),el("extras"));
    el("privacy").hidden = true;
  }
}

async function previewPicks() {
  if (task) throw new Error("Wait for the current task to finish.");
  if (desktop.configError) throw new Error(desktop.configError);
  const changed = items.some(p => p.public !== picks.has(p.id));
  if (changed) {
    await job("select-public",{ids:[...picks],revision});
    loadReview(await readCatalog());
    applyFilters();
    if (!panel.open || !["share-home","share-picks"].includes(panel.dataset.screen)) return;
  }
  showPanel("publication","Preview your website");
  await showDraft();
}

function bindSharing() {
  handle("publish-open",()=>choosePublic(true));
  el("pick-trip").onchange = drawPicks;
  handle("favorites",()=>{
    for (const p of shareRows) if (p.rating >= 4) picks.add(p.id);
    drawPicks();
  });
  handle("clear-picks",()=>{picks.clear();drawPicks();});
  handle("next-share",()=>desktop.zones.length ? previewPicks() : homeCircle());
  handle("save-home",async ()=>{
    const point = candidateZone();
    if (!point) throw new Error("Choose your home on the map or enter coordinates and a radius.");
    desktop = await command("share-privacy",{previous:desktop.zones,zones:[...desktop.zones,point]});
    await previewPicks();
  });
  handle("skip-home",async ()=>{
    if (el("zone-lat").value || el("zone-lon").value) {
      throw new Error("Save the circle, or clear both coordinates before continuing without it.");
    }
    await previewPicks();
  });
  handle("back-picks",()=>choosePublic());
  handle("revise-picks",()=>choosePublic());
}
