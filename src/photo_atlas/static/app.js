"use strict";

let busy = false;
let screen = "home";
let group = [];
let current = 0;

function preview(photos, index = 0) {
  group = photos;
  current = (index + group.length) % group.length;
  const photo = group[current];
  el("name").textContent = photo.name;
  el("previous").hidden = el("next").hidden = group.length < 2;
  el("image").hidden = false;
  el("image").alt = photo.name;
  el("image").src = "./photo/" + photo.id;
  if (!el("preview").open) el("preview").showModal();
}

el("previous").onclick = () => preview(group, current - 1);
el("next").onclick = () => preview(group, current + 1);
el("image").onerror = () => {
  if (group.length) {
    el("image").hidden = true;
    el("name").textContent = group[current].name + " · No preview";
  }
};
el("close").onclick = () => el("preview").close();
el("preview").onclose = () => {
  group = [];
  el("image").removeAttribute("src");
  el("image").alt = el("name").textContent = "";
};

function message(text) {
  el("message").hidden = !text;
  el("message").textContent = text || "";
}

function result(data) {
  const n = data.pins.length;
  const noun = data.total === 1 ? "photo" : "photos";
  let summary = "Added locations to " + (n - data.existing) + " of " + data.total + " " + noun;
  let hint = "A new copy will be saved. Your originals stay untouched.";
  if (!n) {
    summary = data.total ? "No locations found" : "No supported photos found";
    hint = "Your folder will be copied unchanged.";
  } else if (n === data.total && n === data.existing) {
    summary = data.total === 1 ? "This photo already has a location" : "All photos already have locations";
  } else if (data.existing) {
    hint = data.existing + (data.existing === 1 ? " photo already had" : " photos already had") +
           " a location. Your originals stay untouched.";
  }
  el("summary").textContent = summary;
  el("hint").textContent = hint;
  el("map-shell").hidden = !n;
  if (n) showMap(data.pins, data.online);
}

function show(data) {
  const working = ["reading", "saving"].includes(data.screen);
  screen = working ? "busy" : data.screen;
  for (const section of document.querySelectorAll("section")) section.hidden = section.id !== screen;
  message(data.message);
  if (working) {
    el("task").textContent = data.screen === "reading" ? "Reading photos" : "Saving to Downloads";
    if (data.progress) el("progress").value = data.progress;
    else el("progress").removeAttribute("value");
    return;
  }
  if (screen === "ready") result(data);
  if (screen === "done") {
    const lines = [data.name];
    if (data.missing) lines.push(data.missing + (data.missing === 1 ? " photo" : " photos") + " copied without locations");
    if (data.skipped) lines.push(data.skipped + (data.skipped === 1 ? " item couldn’t" : " items couldn’t") + " be copied");
    el("outcome").textContent = data.skipped ? "Some items couldn’t be saved" : "Saved to Downloads";
    el("details").textContent = lines.join("\n");
  } else el("details").textContent = "";
  document.body.dataset.ready = "atlas-ready";
}

async function run(action) {
  if (busy) return;
  busy = true;
  try {
    if (action) {
      const request = await fetch("./" + action, {method: "POST"});
      if (!request.ok && request.status !== 409) throw new Error();
    }
    clearMap();
    do {
      const response = await fetch("./status", {cache: "no-store"});
      if (!response.ok) throw new Error();
      show(await response.json());
      if (screen === "busy") await new Promise(resolve => setTimeout(resolve, 125));
    } while (screen === "busy");
    if (action) el({home: "pick", ready: "export", done: "reset"}[screen]).focus({preventScroll: true});
  } catch {
    message("Reconnecting…");
    setTimeout(() => run(), 800);
  } finally {
    busy = false;
  }
}

for (const action of ["pick", "export", "reset"]) el(action).onclick = () => run(action);
document.addEventListener("dragover", e => {
  e.preventDefault();
  if (!busy) document.body.classList.add("drag");
});
document.addEventListener("dragleave", e => {
  if (!e.relatedTarget) document.body.classList.remove("drag");
});
document.addEventListener("drop", e => {
  e.preventDefault();
  document.body.classList.remove("drag");
  if (busy) return;
  if (el("preview").open) el("preview").close();
  if (e.isTrusted && e.dataTransfer?.files && window.chrome?.webview?.postMessageWithAdditionalObjects) {
    window.chrome.webview.postMessageWithAdditionalObjects("FilesDropped", e.dataTransfer.files);
  }
  run("drop");
});
run();
