"use strict";

let photos = [];

function dateText(item) {
  return item.date ? new Date(item.date + "T12:00:00").toLocaleDateString("en-US", {
    month: "long", day: "numeric", year: "numeric"
  }) : "Undated";
}

function choose(index, center = true) {
  if (!strip[index]) return;
  const rail = el("strip");
  rail.children[selected]?.setAttribute("aria-pressed", "false");
  selected = index;
  const item = strip[index];
  const tile = rail.children[index];
  tile.setAttribute("aria-pressed", "true");
  rail.scrollLeft += tile.getBoundingClientRect().left - rail.getBoundingClientRect().left
    - (rail.clientWidth - tile.offsetWidth) / 2;
  el("prev").disabled = index === 0;
  el("next").disabled = index === strip.length - 1;
  el("photo").src = item.src;
  el("photo").alt = tile.getAttribute("aria-label");
  el("count").textContent = (index + 1) + " / " + strip.length;
  el("date").textContent = dateText(item) + (located(item) ? "" : " · Unmapped");
  el("equipment").textContent = [item.camera, item.lens].filter(Boolean).join(" · ");
  const facts = [];
  if (item.focal) facts.push(item.focal + " mm");
  if (item.aperture) facts.push("ƒ/" + item.aperture);
  if (item.shutter > 0) facts.push((item.shutter < .5 ?
    "1/" + Math.round(1 / item.shutter) : item.shutter) + " s");
  if (item.iso) facts.push("ISO " + item.iso);
  el("settings").textContent = facts.join(" · ");
  if (center && located(item)) focusMap(item);
  else if (center) fitMap();
  schedulePins();
}

function showStrip(group = null) {
  strip = group || photos;
  el("clear").hidden = !group;
  const rail = el("strip");
  rail.replaceChildren();
  strip.forEach((item, index) => {
    const tile = document.createElement("button");
    tile.setAttribute("aria-label", "Photo " + item.id + ", " + dateText(item));
    tile.setAttribute("aria-pressed", "false");
    const preview = document.createElement("img");
    preview.alt = "";
    preview.loading = "lazy";
    preview.src = item.src;
    tile.append(preview);
    tile.onclick = () => choose(index);
    rail.append(tile);
  });
  choose(0, false);
}

async function start() {
  el("help").onclick = () => el("guide").showModal();
  const response = await fetch("./photos.json");
  if (!response.ok) throw new Error("Missing gallery");
  const data = await response.json();
  photos = data.photos.map((item, index) => ({...item, id: index + 1}));
  places = photos.filter(located);
  if (data.routes?.length) {
    el("routes").hidden = el("route-note").hidden = false;
    paths = data.routes;
    el("routes").onclick = () => {
      paths = paths.length ? [] : data.routes;
      el("routes").setAttribute("aria-pressed", String(!!paths.length));
      el("routes").textContent = paths.length ? "Hide routes" : "Show routes";
      fitMap();
    };
  }
  el("privacy").textContent = "Locations are approximate. I round them to a " +
    data.grid_km + " km grid. The JPEGs have no GPS tags.";
  el("status").textContent = !photos.length ? "No public photos yet." :
    photos.length + (photos.length === 1 ? " photograph" : " photographs") +
    (places.length ? " · Approximate locations" : "");
  if (!photos.length) return;
  el("gallery").hidden = false;
  el("map-shell").hidden = !places.length;
  el("prev").onclick = () => choose(selected - 1);
  el("next").onclick = () => choose(selected + 1);
  el("strip").onkeydown = event => {
    if (!["ArrowLeft", "ArrowRight"].includes(event.key)) return;
    event.preventDefault();
    const index = Array.from(el("strip").children).indexOf(event.target);
    choose(index + (event.key === "ArrowLeft" ? -1 : 1));
    el("strip").children[selected].focus({preventScroll: true});
  };
  el("open").onclick = () => {
    el("large").src = el("photo").src;
    el("large").alt = el("photo").alt;
    el("lightbox").showModal();
  };
  el("clear").onclick = () => { showStrip(); fitMap(); };
  el("fit").onclick = fitMap;
  showStrip();
  if (places.length) {
    watchLayout();
    fitMap();
    try {
      await loadMap();
    } catch {
      offline = true;
      refreshMap();
    }
  }
}

start().catch(() => {
  el("status").textContent = "Couldn’t load photos. Try refreshing the page.";
  el("status").className = "error";
});
