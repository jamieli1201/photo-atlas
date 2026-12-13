"use strict";

let pendingSave, planNumber = 0, pendingQuick = false;

async function discardReview() {
  if (!confirm("Clear this unfinished review? This removes your pin and clock choices. Nothing in your photo folders changes.")) return;
  await command("discard-trip",{confirmed:true});
  reopen();
}

function fileCount(count) {
  return count + (count === 1 ? " file" : " files");
}

async function countChanges() {
  const request = ++planNumber;
  pendingSave = null;
  el("in-place").disabled = el("save-copy").disabled = true;
  const label = el("save-summary");
  label.textContent = "Checking which files would change…";
  const plan = await command("save-plan",{clock:el("fix-times").checked, estimates:el("save-scope").value==="all"});
  if (request !== planNumber || panel.dataset.screen !== "finish") return;
  pendingSave = plan;
  label.textContent = plan.count ? fileCount(plan.count) + " to update · " + plan.clock + " with corrected times" :
    "No files need changes. You can still copy the folder as it is.";
  el("in-place").disabled = !plan.count;
  el("save-copy").disabled = false;
}

async function showSave() {
  showPanel("finish","Save your trip");
  const enabled = desktop.folders.length && desktop.canWrite && !desktop.demo;
  el("file-options").hidden = !enabled;
  el("website-warning").textContent = (!desktop.remember && enabled ? "Want both? Save the website folder first. " : "") + (desktop.zones.length ? "" : "Set a home circle first to hide your home. ") +
    (desktop.grid === 1 ? "" : "Your current grid is " + desktop.grid + " km. ") + "Nothing uploads automatically.";
  if (!enabled) {
    el("save-summary").textContent = desktop.demo ? "Try the website map with these sample photos. To save files, choose your own folder." :
      desktop.canWrite ? "Add a trip folder to write files. Photos from Apple Photos are for reference only." :
      "Saving files needs ExifTool. The desktop installer includes it.";
    return;
  }
  el("copy-name").textContent = "New folder" + (desktop.folders.length>1?"s":"") + " · " +
    desktop.folders.map(p=>p.split(/[\\/]/).pop()+" (with locations)").join(", ") +
    ". Keep the original folder to undo changes in the copy.";
  // If the scopes differ, include the best guesses by default. Never undo
  // the user's narrower choice when reopening Save in this session.
  const scope = el("save-scope");
  if (!scope.dataset.chosen) {
    const weak = items.some(p => p.automatic_locations && located(p) &&
      (p.confidence === "Low" || p.confidence === "Moderate"));
    scope.value = weak ? "all" : "likely";
  }
  await countChanges();
}

async function quickSave(copy) {
  if (task || saving || askingClock || pendingQuick) return;
  pendingQuick = true;
  el("export-copy").disabled = el("update-folder").disabled = true;
  try {
    const scope = el("save-scope");
    const current = revision;
    const plan = await command("save-plan",{clock:el("fix-times").checked,
      estimates:!scope.dataset.chosen || scope.value==="all"});
    if (revision !== current || panel.open || !showingResult() || saving)
      throw new Error("Your choices changed. Try saving again.");
    if (!copy && !plan.count) throw new Error("No original files need changes.");
    pendingSave = plan;
    if (copy) await finishSave(true);
    else askBeforeEdit(false, true);
  } finally {
    pendingQuick = false;
    el("export-copy").disabled = el("update-folder").disabled = false;
  }
}

async function finishSave(copy) {
  if (!pendingSave || task || saving) throw new Error("Reopen Save after the current change finishes.");
  const result = await job("save-files", {token:pendingSave.token, count:pendingSave.count,
    mode:copy?"copy":"originals", confirmed:!copy}, true);
  reopen(fileCount(result.count) + (copy?" updated in the copy. Originals untouched. ":" updated in place. ") +
    result.folders.join(" · ") + (result.count ? " · Undo last save is in Settings." : ""));
}

function askBeforeEdit(undo, fromResults=false) {
  const saved = desktop.undo;
  const n = fileCount(undo ? saved.count : pendingSave.count);
  showPanel("confirm-files",undo ? "Undo last save" : "Update my original folder");
  el("file-paths").textContent = (undo ? saved.folders : desktop.folders).join(" · ");
  el("file-warning").textContent = undo ?
    "Restore the previous tags in " + n + (saved.copy ? " in the copy? The copied folder stays in place." : " in your original folder? Missing original files will be restored from the backup.") +
      " Later edits will stop Undo." :
    "This edits " + n + " in your original folders. " +
      (pendingSave.clock ? "Capture times will change in " + fileCount(pendingSave.clock) + ". " : "Capture times stay the same. ") +
      "Keep the folders connected. Photo Atlas keeps one backup of the changed files on this device for Undo.";
  el("confirm-files-button").textContent = undo ? "Restore previous tags" : "Edit " + n + " in place";
  handle("cancel-files",()=>undo || fromResults ? panel.close() : showSave());
  handle("confirm-files-button",async()=>{
    if (!undo) return finishSave(false);
    const result = await job("undo-save",{batch:saved.batch,confirmed:true},true);
    reopen("Restored previous tags in " + fileCount(result.count) + ".");
  });
  el("cancel-files").focus();
}

function bindSave() {
  el("memory-options").hidden = !desktop.managed;
  if (!desktop.remember) {
    document.querySelector('[data-tab="extras"]').textContent = "Maps";
    el("all-trips").textContent = "This trip";
    el("organize").textContent = "Trip and GPS tracks";
  }
  document.body.classList.toggle("one-trip", !desktop.remember);
  el("resume-trip").hidden = el("discard-trip").hidden = !desktop.resume;
  el("first-trip").hidden = el("first-demo").hidden = desktop.resume;
  el("last-undo").hidden = el("undo-save").hidden = !desktop.undo;
  el("show-log").hidden = !desktop.undo;
  if (desktop.resume) {
    el("empty").querySelector("h1").textContent = "Your trip is ready to continue";
    el("empty").querySelector("p").textContent = "Nothing in your folders changes until you save";
  }
  if (desktop.undo?.interrupted) notify("The last save was interrupted. Review Undo last save in Settings.");
  el("sample-website").hidden = !desktop.demo;
  handle("sample-website",()=>choosePublic(true));
  handle("resume-trip",async()=>{await command("continue"); importFinished("");});
  handle("discard-trip",discardReview);
  handle("save-open",showSave);
  handle("export-copy",()=>quickSave(true));
  handle("update-folder",()=>quickSave(false));
  handle("website-map",()=>choosePublic(true));
  handle("in-place",()=>askBeforeEdit(false));
  handle("save-copy",()=>finishSave(true));
  handle("undo-save",()=>askBeforeEdit(true));
  handle("last-undo",()=>askBeforeEdit(true));
  handle("show-log",()=>command("show-log"));
  el("fix-times").onchange = guard(countChanges);
  el("save-scope").onchange = guard(async()=>{
    el("save-scope").dataset.chosen = "yes";
    await countChanges();
  });
  handle("save-key",async()=>{
    const key = el("sat-key").value.trim();
    if (!key) throw new Error("Paste your MapTiler key first.");
    await command("set-key",{key});
    reopen("MapTiler key saved on this device.");
  });
  handle("clear-key",async()=>{
    await command("set-key",{key:""});
    reopen("MapTiler key removed.");
  });
}
