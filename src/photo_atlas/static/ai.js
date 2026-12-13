"use strict";

let aiEnabled = false;
let ranking = null;
let resultLimit = 100;
let searchLabel = "";
let requestNumber = 0;
let indexRunning = false;
let polling;
let canSearch = false;

async function aiRequest(body) {
  const response = await fetch("./ai", body ? {
    method: "POST", headers: {"Content-Type": "application/json"}, body: JSON.stringify(body)
  } : {});
  const data = await response.json();
  if (!response.ok) throw new Error(data.error || "Local AI is unavailable.");
  return data;
}

function clearRanking() {
  requestNumber++;
  ranking = null;
  if (!aiEnabled) return;
  el("query").value = "";
  el("ai-error").textContent = "";
  el("ranking").hidden = el("clear-search").hidden = true;
  el("search").disabled = !canSearch;
  el("search").textContent = "Search";
}

function rankSelection(selection) {
  if (!ranking) return selection;
  const matches = selection.filter(p => ranking.has(p.id))
    .sort((a, b) => ranking.get(a.id).order - ranking.get(b.id).order);
  el("result-label").textContent = searchLabel + " · " + Math.min(resultLimit, matches.length) +
    " of " + matches.length + " ranked photos";
  el("more").hidden = matches.length <= resultLimit;
  return matches.slice(0, resultLimit);
}

async function searchPhotos(body, label) {
  const ticket = ++requestNumber;
  el("ai-error").textContent = "";
  el("search").disabled = true;
  el("search").textContent = "Searching…";
  el("clear-search").hidden = false;
  try {
    const data = await aiRequest({action: "search", ...body});
    if (ticket !== requestNumber) return;
    ranking = new Map(data.results.map(([id, score], order) => [id, {score, order}]));
    resultLimit = 100;
    searchLabel = label;
    if (desktop) { deskQuery = ""; panel.close(); gridMode(true); }
    el("ranking").hidden = false;
    if (body.like) el("query").value = "";
    applyFilters();
  } catch (error) {
    if (ticket === requestNumber) el("ai-error").textContent = plainWords(error.message);
  } finally {
    if (ticket === requestNumber) {
      el("search").disabled = !canSearch;
      el("search").textContent = "Search";
    }
  }
}

async function updateIndex(action) {
  clearTimeout(polling);
  const refresh = indexRunning || !!action;
  const button = el("index");
  button.disabled = true;
  try {
    const state = await aiRequest(action ? {action} : null);
    indexRunning = state.running;
    canSearch = !indexRunning && state.indexed > 0;
    el("search").disabled = el("similar").disabled = !canSearch;
    el("progress").hidden = !indexRunning;
    if (indexRunning) {
      el("progress").max = Math.max(1, state.total);
      el("progress").value = state.done;
      el("ai-state").textContent = [plainWords(state.phase), state.done + " / " + state.total,
        state.device?.toUpperCase()].filter(Boolean).join(" · ");
      button.textContent = "Pause";
      polling = setTimeout(() => updateIndex(), 800);
    } else {
      el("ai-state").textContent = state.indexed + " / " + state.eligible + " indexed";
      button.textContent = state.phase === "Paused" ? "Resume" :
        state.indexed ? "Update index" : "Index photos";
      if (state.phase.startsWith("Index failed")) el("ai-error").textContent = plainWords(state.phase);
      if (refresh) {
        const response = await fetch("./catalog");
        if (!response.ok) throw new Error("Reload the catalog to see new matches.");
        loadReview(await response.json());
        applyFilters();
      }
    }
  } catch (error) {
    el("ai-error").textContent = plainWords(error.message);
    if (indexRunning) polling = setTimeout(() => updateIndex(), 2500);
  } finally {
    button.disabled = false;
  }
}

function setupAI() {
  aiEnabled = true;
  el("scope").add(new Option("Visual matches", "visual"));
  el("scope").add(new Option("Location conflicts", "conflict"));
  el("ai-tools").hidden = el("ai-guide").hidden = false;
  el("index").onclick = () => {
    clearRanking();
    applyFilters();
    return updateIndex(indexRunning ? "pause" : "index");
  };
  el("search-form").onsubmit = event => {
    event.preventDefault();
    const text = el("query").value.trim();
    if (text) return searchPhotos({text}, "“" + text + "”");
    clearRanking();
    applyFilters();
  };
  el("clear-search").onclick = () => { clearRanking(); applyFilters(); };
  el("query").oninput = () => {
    if (!el("query").value && (ranking || !el("clear-search").hidden)) el("clear-search").click();
  };
  el("more").onclick = () => { resultLimit += 100; applyFilters(); };
  el("similar").onclick = () => {
    const item = strip[selected];
    return searchPhotos({like: item.id}, "Similar to " + item.name);
  };
  el("points").onclick = () => {
    const hidden = el("pair").classList.toggle("no-points");
    el("points").setAttribute("aria-pressed", String(!hidden));
    el("points").textContent = hidden ? "Show points" : "Hide points";
  };
  updateIndex();
}

function strength(hit) {
  const label = hit.dismissed ? "Ignored" : !hit.distinctive ? "Generic or uncertain scene" :
    hit.strong ? "Strong match" : "Limited match";
  return label + " · " + hit.inliers + "/" + hit.pairs + " points agree · similarity " +
    hit.similarity.toFixed(2);
}

function comparePhotos(item, hit) {
  const pair = el("pair");
  pair.replaceChildren();
  pair.classList.remove("no-points");
  el("points").textContent = "Hide points";
  el("points").setAttribute("aria-pressed", "true");
  [item, hit].forEach((photo, side) => {
    const figure = document.createElement("figure");
    const frame = document.createElement("div");
    const caption = document.createElement("figcaption");
    const image = document.createElement("img");
    image.src = thumbnail(photo);
    image.alt = (side ? "Location reference " : "Selected photo ") + photo.name;
    frame.append(image);
    hit.marks.forEach((point, i) => {
      const dot = document.createElement("span");
      dot.setAttribute("aria-hidden", "true");
      dot.style.left = point[side * 2] * 100 + "%";
      dot.style.top = point[side * 2 + 1] * 100 + "%";
      dot.textContent = i + 1;
      frame.append(dot);
    });
    caption.textContent = photo.name;
    figure.append(frame, caption);
    pair.append(figure);
  });
  el("metrics").textContent = strength(hit) + " · " + Math.round(hit.area * 100) +
    "% frame coverage · Model sees " + hit.scene + ".";
  el("comparison").showModal();
}

function showVisual(item, keep) {
  if (!aiEnabled) return;
  el("similar").hidden = !item?.has_preview;
  const hits = [...(item?.visual || [])].sort((a, b) => a.dismissed - b.dismissed ||
    b.strong - a.strong || b.similarity - a.similarity);
  el("match").hidden = !hits.length;
  if (!hits.length) return;
  let i = Math.max(0, hits.findIndex(hit => hit.id === keep));
  function render() {
    const hit = hits[i];
    el("match-note").textContent = plainWords(item.visual_note);
    el("candidate").src = thumbnail(item);
    el("reference").src = thumbnail(hit);
    el("candidate").alt = item.name;
    el("reference").alt = hit.name;
    el("strength").textContent = hit.name + " · " + strength(hit);
    el("compare").onclick = () => comparePhotos(item, hit);
    el("cycle").hidden = hits.length === 1;
    el("cycle").textContent = "Next match · " + (i + 1) + "/" + hits.length;
    el("dismiss").textContent = hit.dismissed ? "Restore match" : "Ignore match";
    el("dismiss").onclick = async () => {
      await persist({action: hit.dismissed ? "restore" : "dismiss", id: item.id, anchor: hit.id});
      if (strip[selected]?.id === item.id) showVisual(strip[selected], hit.id);
    };
  }
  el("cycle").onclick = () => { i = (i + 1) % hits.length; render(); };
  render();
}

function clockVisual(group) {
  if (!aiEnabled) return;
  const container = el("clock-visual");
  container.replaceChildren();
  container.hidden = !group.visual_count;
  if (container.hidden) return;
  const note = document.createElement("p");
  note.textContent = group.visual_count + " visual pairs · " + (group.visual_zone === null ?
    "No reliable zone" : "Approximate clock error " + clockText(group.visual_zone));
  container.append(note);
  for (const pair of group.visual_pairs) {
    const button = document.createElement("button");
    button.textContent = pair.camera + " / " + pair.anchor + " · " +
      clockText(pair.delta) + " · " + pair.inliers + " points";
    button.onclick = () => {
      const item = items.find(photo => photo.id === pair.photo_id);
      comparePhotos(item, item.visual.find(hit => hit.id === pair.anchor_id));
    };
    container.append(button);
  }
}
