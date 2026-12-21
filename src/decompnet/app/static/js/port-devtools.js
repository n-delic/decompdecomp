/* The Porting tab's inspector watch list and dev boot. Split from port.js; loaded after port-play.js. */
/* Inspector watch list (docs/PORTING.md, "The inspector"): what the browser build's F3 overlay watches, edited here and
   kept per project (/api/port-inspector). Every change is saved at once; a struct's fields can be read from the code. */
const inspectorEdit = {slug: null, config: null, sort: "name", descending: false, busy: false, fields: null, types: []};
function inspectorHex(n) { return "0x" + (n >>> 0).toString(16).toUpperCase().padStart(8, "0"); }
function inspectorAddress(a) { return typeof a === "number" ? inspectorHex(a) : String(a); }
function inspectorStatus(text, bad = false) {
  const box = $("inspectorStatus"); if (!box) return;
  box.textContent = text; box.classList.toggle("error", !!bad);
}
function inspectorBusy(busy) {
  inspectorEdit.busy = busy;
  for (const id of ["inspectorAdd", "inspectorGuess"]) if ($(id)) $(id).disabled = busy;
  for (const b of document.querySelectorAll ? document.querySelectorAll("#inspectorRows button") : []) b.disabled = busy;
}
function inspectorSorted(watch) {
  const key = inspectorEdit.sort, dir = inspectorEdit.descending ? -1 : 1;
  const value = (w) => key === "name" ? w.name.toLowerCase() : key === "type" ? w.type
    : key === "address" ? (typeof w.address === "number" ? w.address : null)
    : key === "count" ? (w.count || 1) : (w.fields || []).length;
  return watch.map((w, index) => ({w, index})).sort((a, b) => {
    const x = value(a.w), y = value(b.w);
    if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;  // a symbol not yet resolved goes last
    return (x < y ? -1 : x > y ? 1 : 0) * dir;
  });
}
function drawInspectorEditor() {
  const config = inspectorEdit.config; if (!config || !$("inspectorRows")) return;
  const watch = config.watch || [];
  $("inspectorContext").textContent = watch.length ? `${watch.length} watched` : "Variables and structs the browser build shows live";
  $("inspectorTable").hidden = !watch.length; $("inspectorEmpty").hidden = !!watch.length;
  $("inspectorEnabled").checked = config.enabled !== false;
  const th = (key) => document.querySelector ? document.querySelector(`#inspectorTable [data-sort="${key}"]`) : null;
  for (const key of ["name", "address", "type", "count", "fields"]) {
    const button = th(key); if (!button) continue;
    const head = button.parentElement || button;
    head.setAttribute("aria-sort", inspectorEdit.sort === key ? (inspectorEdit.descending ? "descending" : "ascending") : "none");
    button.textContent = {name: "Name", address: "Address", type: "Type", count: "Items", fields: "Fields"}[key]
      + (inspectorEdit.sort === key ? (inspectorEdit.descending ? " ↓" : " ↑") : "");
  }
  const rows = inspectorSorted(watch).map(({w, index}) => {
    const row = document.createElement("tr");
    const cell = (text) => { const td = document.createElement("td"); td.textContent = text; return td; };
    row.append(cell(w.name), cell(inspectorAddress(w.address)), cell(w.type), cell(String(w.count || 1)),
      cell((w.fields || []).length ? String(w.fields.length) : ""));
    const act = document.createElement("td"), remove = document.createElement("button");
    remove.type = "button"; remove.className = "ghost small-btn"; remove.textContent = "Remove";
    remove.setAttribute("aria-label", `Remove ${w.name} from the watch list`);
    remove.onclick = () => removeWatched(index);
    act.append(remove); row.append(act);
    return row;
  });
  $("inspectorRows").replaceChildren(...rows);
}
async function loadInspectorEditor() {
  if (!$("inspectorPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let reply;
  try { reply = await api("/api/port-inspector?slug=" + encodeURIComponent(slug)); } catch (error) { reply = null; }
  if (S.slug !== slug || !reply || !reply.config) { if (S.slug === slug) $("inspectorPanel").hidden = !reply || !reply.config; return; }
  if (inspectorEdit.busy && inspectorEdit.slug === slug) return;  // a save is in flight: its answer is the newer list
  if (inspectorEdit.slug !== slug) inspectorEdit.fields = null;
  inspectorEdit.slug = slug; inspectorEdit.config = reply.config;
  $("inspectorPanel").hidden = false;
  if (reply.types && $("inspectorType") && !$("inspectorType").children.length) {
    inspectorEdit.types = reply.types;
    $("inspectorType").replaceChildren(...reply.types.map((t) => { const o = document.createElement("option"); o.value = o.textContent = t; return o; }));
    $("inspectorType").value = "u32";
  }
  drawInspectorEditor();
}
async function saveInspector(config, done) {
  const slug = S.slug;
  inspectorBusy(true); inspectorStatus("Saving the watch list…");
  let saved = false;
  try {
    const reply = await api("/api/port-inspector", {method: "POST", body: {slug, config}});
    if (S.slug !== slug) return;
    inspectorEdit.config = reply.config; inspectorStatus(done || "Saved. The next browser build carries it."); saved = true;
  } catch (error) { if (S.slug === slug) inspectorStatus(error.message, true); }
  finally { inspectorBusy(false); drawInspectorEditor(); }
  return saved;
}
function removeWatched(index) {
  const config = inspectorEdit.config; if (!config || inspectorEdit.busy) return;
  const gone = config.watch[index];
  saveInspector({...config, watch: config.watch.filter((_, i) => i !== index)}, `Removed ${gone.name}.`);
}
function addWatched() {
  const config = inspectorEdit.config; if (!config || inspectorEdit.busy) return;
  const text = $("inspectorAddress").value.trim();
  if (!text) { inspectorStatus("Type a symbol's name or an address like 0x80123450.", true); $("inspectorAddress").focus(); return; }
  const entry = {name: text, address: text, type: $("inspectorType").value || "u32"};
  const count = parseInt($("inspectorCount").value, 10), stride = parseInt($("inspectorStride").value, 10);
  if (count > 1) entry.count = count;
  if (stride > 0) entry.stride = stride;
  if (inspectorEdit.fields && inspectorEdit.fields.length) entry.fields = inspectorEdit.fields;
  return saveInspector({...config, watch: [...config.watch, entry]}, `Added ${text}.`).then((saved) => {
    if (saved) {  // an error keeps the box so it can be corrected
      $("inspectorAddress").value = ""; inspectorEdit.fields = null; $("inspectorFields").textContent = "";
    }
  });
}
async function guessInspectorFields() {
  const slug = S.slug, button = $("inspectorGuess");
  const argument = $("inspectorArgument").value.trim() || ($("inspectorFunction").value.trim() ? "arg0" : $("inspectorAddress").value.trim());
  if (!argument) { $("inspectorFields").textContent = "Name a global in the box above, or a function and which pointer."; return; }
  button.disabled = true; $("inspectorFields").textContent = "Reading the game's code…";
  try {
    const reply = await api("/api/port-inspector-layout", {method: "POST", body: {slug, function: $("inspectorFunction").value.trim(), argument}});
    if (S.slug !== slug) return;
    inspectorEdit.fields = reply.layout.fields; $("inspectorFields").classList.remove("error");
    $("inspectorFields").textContent = `${reply.layout.fields.length} fields of ${reply.layout.what} (${reply.layout.size} bytes seen): `
      + reply.layout.fields.map((f) => `+0x${f.offset.toString(16).toUpperCase()} ${f.type}`).join(", ") + ". They go with the next entry added.";
  } catch (error) { inspectorEdit.fields = null; if (S.slug === slug) { $("inspectorFields").textContent = error.message; $("inspectorFields").classList.add("error"); } }
  finally { button.disabled = inspectorEdit.busy; }
}
let inspectorSearchTimer = null;
function searchInspectorSymbols() {
  clearTimeout(inspectorSearchTimer);
  inspectorSearchTimer = setTimeout(async () => {
    const slug = S.slug, text = $("inspectorAddress").value.trim();
    if (text.length < 2 || /^0x/i.test(text)) return;
    try {
      const reply = await api(`/api/port-inspector?slug=${encodeURIComponent(slug)}&symbols=${encodeURIComponent(text)}`);
      if (S.slug !== slug || !reply.symbols) return;
      $("inspectorSymbols").replaceChildren(...reply.symbols.map(([name, address]) => {
        const o = document.createElement("option"); o.value = name; o.label = inspectorHex(address); return o;
      }));
    } catch (error) { /* the box still takes a typed name or address */ }
  }, 200);
}
function wireInspectorEditor() {
  $("inspectorAdd").onclick = addWatched;
  $("inspectorGuess").onclick = guessInspectorFields;
  $("inspectorAddress").oninput = searchInspectorSymbols;
  $("inspectorEnabled").onchange = () => { if (inspectorEdit.config && !inspectorEdit.busy) saveInspector({...inspectorEdit.config, enabled: $("inspectorEnabled").checked}); };
  for (const button of document.querySelectorAll ? document.querySelectorAll("#inspectorTable [data-sort]") : []) {
    button.onclick = () => {
      const key = button.dataset.sort;
      inspectorEdit.descending = inspectorEdit.sort === key ? !inspectorEdit.descending : false; inspectorEdit.sort = key;
      drawInspectorEditor();
    };
  }
}

/* Dev boot (docs/PORTING.md): start the port in a recorded state. The panel shows what is recorded, starts the agent
   that finds it (the header's launcher, task "boot"), tests it again as a background job and plays with it. */
let devBootJob = null;
function devBootBusy(busy) {
  for (const id of ["devBootFind", "devBootTest", "devBootPlay", "devBootBeside", "devBootForget"]) if ($(id)) $(id).disabled = busy || $(id).dataset.off === "1";
  $("devBootStop").hidden = !busy; $("devBootStop").disabled = false;
}

async function loadDevBoot(existing = null) {
  if (!$("devBootPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let saved;
  try { saved = await api("/api/dev-boot?slug=" + encodeURIComponent(slug)); } catch (error) { saved = null; }
  if (S.slug !== slug || !saved) return;
  $("devBootPanel").hidden = !saved.available;
  const recipe = saved.recipe;
  $("devBootContext").textContent = recipe ? `Reaches ${recipe.state} by retrace ${recipe.reach.vi}` : "Not found yet";
  $("devBootState").textContent = recipe
    ? `Recorded: ${recipe.redirect ? `calls to ${recipe.redirect.from} go to ${recipe.redirect.to}; ` : ""}${recipe.writes.length} setting${recipe.writes.length === 1 ? "" : "s"} written; ${recipe.reach.checks.length} word${recipe.reach.checks.length === 1 ? "" : "s"} of RAM show ${recipe.state}.${recipe.note ? " " + recipe.note : ""}`
    : "No dev boot is recorded for this game. Find the dev boot starts an agent that looks for one.";
  for (const [id, off] of [["devBootTest", !recipe], ["devBootPlay", !recipe], ["devBootBeside", !recipe], ["devBootForget", !recipe], ["devBootFind", !!recipe]]) {
    $(id).dataset.off = off ? "1" : "0"; $(id).disabled = off || !!devBootJob;
  }
  const tries = saved.tries || [];
  $("devBootDetails").hidden = !recipe && !tries.length;
  $("devBootRecipe").textContent = [recipe ? "Recorded recipe:\n" + JSON.stringify(recipe, null, 1) : "",
    ...tries.map((t, i) => `Try ${i + 1} (newest first): ${t.verdict.status}${t.verdict.reason ? ", " + t.verdict.reason : ""}\n` + JSON.stringify(t.recipe, null, 1))].filter(Boolean).join("\n\n");
  if (saved.job && !devBootJob && !existing) testDevBoot(saved.job);
}

async function testDevBoot(existing = null) {
  if (devBootJob) return;
  const slug = S.slug, log = $("devBootLog");
  devBootJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Running the port with the dev boot, then without it", [], "Tested.");
  devBootBusy(true);
  try {
    const result = existing ? { job: existing.id } : await api("/api/dev-boot", { method: "POST", body: { slug, action: "test" } });
    devBootJob = result.job;
    await followJob(result.job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    devBootJob = null; finish(); devBootBusy(false);
    loadDevBoot();
  }
}

async function stopDevBoot() {
  const stop = $("devBootStop");
  stop.disabled = true;
  try { if (devBootJob && devBootJob !== "starting") await api("/api/job/cancel", { method: "POST", body: { id: devBootJob } }); }
  catch (error) { showJobError($("devBootLog"), error.message); stop.disabled = false; }
}

async function forgetDevBoot() {
  const slug = S.slug, button = $("devBootForget");
  button.disabled = true;
  try {
    await api("/api/dev-boot", { method: "POST", body: { slug, action: "forget" } });
    showJobError($("devBootLog"), "");
  } catch (error) { $("devBootLog").hidden = false; showJobError($("devBootLog"), error.message); }
  finally { loadDevBoot(); }
}

function findDevBoot() {
  LZ.task = "boot";
  showLaunch();
}

async function playWithDevBoot(beside = false) {  // beside: the reversing emulator gets the same start
  if (playJob || !portBuildAvailable()) return;
  const slug = S.slug, log = $("portPlayLog"), button = $(beside ? "devBootBeside" : "devBootPlay");
  playJob = "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Building the game for the PC", [button, $("portPlay")].filter(Boolean), "Playing.");
  $("portStop").hidden = false; $("portStop").disabled = false; playStopLabel();
  let playing = false;
  try {
    let result = await api("/api/play", { method: "POST", body: { slug, ...portBuildRequest(), dev_boot: true, ...(beside ? { compare: true } : {}) } });
    if (result.job) { playJob = result.job; result = await followJob(result.job, log, null, () => S.slug === slug); }
    if (result?.url) {
      if (result.window) log.append("\nThe game opened in its own window, in the dev boot's state; closing it stops the game.");
      else { log.append("\nThe game runs at " + result.url + " (opened in your browser)."); window.open(result.url, "_blank", "noopener"); }
      playing = true;
    }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    playJob = null; finish(); updatePortBuildActions();
    $("portStop").hidden = !playing; $("portStop").disabled = false; playStopLabel();
  }
}

if ($("portPanel")) {
  $("portRecompile").onclick = () => runRecompile();
  $("portRecompileStop").onclick = stopRecompile;
  $("portDiscoveryAll").onchange = (event) => {
    const review = recompileReview;
    if (review?.slug !== S.slug) return;
    review.selected.clear();
    if (event.target.checked) for (const address of review.eligible) review.selected.add(address);
    for (const input of review.inputs) input.checked = event.target.checked;
    updateRecompileSelection();
  };
  $("portDiscoveryAdd").onclick = () => {
    const review = recompileReview;
    if (review?.slug === S.slug && review.selected.size) {
      return runRecompile(null, {revision: review.revision, addresses: [...review.selected]});
    }
  };
  $("portPlay").onclick = () => playGame();
  if ($("portBeside")) $("portBeside").onclick = () => playGame(null, true);
  $("portStop").onclick = stopGame;
  for (const input of exportChoices()) input.onchange = saveExportTargets;
  $("portExportStart").onclick = () => exportGame();
  $("portExportStop").onclick = stopExport;
  $("portRenameCalls").onclick = fixRenamedCalls;
  $("portFixCalls").onclick = fixDisagreeingCalls;
  $("portExtract").onclick = extractAssets;
  if ($("portOpenRomExplorer")) $("portOpenRomExplorer").onclick = () => { if (typeof setTab === "function") setTab("rom"); };
  if ($("portBehaviour")) $("portBehaviour").onclick = () => checkBehaviour();
  if ($("portBehaviourStop")) $("portBehaviourStop").onclick = stopBehaviour;
  if ($("portScan")) $("portScan").onclick = () => scanRenderFaults();
  if ($("portScanStop")) $("portScanStop").onclick = stopScan;
  if ($("portPictures")) $("portPictures").onclick = () => checkPictures();
  if ($("portPicturesStop")) $("portPicturesStop").onclick = stopPictures;
  if ($("selftestRun")) $("selftestRun").onclick = () => runSelftest();
  if ($("portByteOrder")) $("portByteOrder").onclick = () => checkByteOrder();
  if ($("portByteOrderStop")) $("portByteOrderStop").onclick = stopByteOrder;
  if ($("portState")) $("portState").onclick = () => checkState();
  if ($("portStateStop")) $("portStateStop").onclick = stopState;
  if ($("portSound")) $("portSound").onclick = () => checkSound();
  if ($("portSoundStop")) $("portSoundStop").onclick = stopSound;
  if ($("portShiftability")) $("portShiftability").onclick = () => checkShiftability();
  if ($("portShiftabilityStop")) $("portShiftabilityStop").onclick = stopShiftability;
  if ($("portSheetRun")) $("portSheetRun").onclick = () => captureScreenshotSheet();
  if ($("portSheetStop")) $("portSheetStop").onclick = stopScreenshotSheet;
  if ($("portPlaythroughStart")) $("portPlaythroughStart").onclick = startPlaythroughAgent;
  if ($("portPlaythroughApply")) $("portPlaythroughApply").onclick = applyPlaythroughScript;
  if ($("portPlaythroughReset")) $("portPlaythroughReset").onclick = resetPlaythroughScript;
  if ($("portPlaythroughSelect")) $("portPlaythroughSelect").onchange = (e) => { activePlaythroughId = e.target.value; if (lastPortReport) renderPlaythrough(lastPortReport); };
  if ($("portPlaythroughRenameBtn")) $("portPlaythroughRenameBtn").onclick = () => openPlaythroughNameForm("rename");
  if ($("portPlaythroughNewBtn")) $("portPlaythroughNewBtn").onclick = () => openPlaythroughNameForm("create");
  if ($("portPlaythroughNameForm")) $("portPlaythroughNameForm").onsubmit = submitPlaythroughNameForm;
  if ($("portPlaythroughNameCancel")) $("portPlaythroughNameCancel").onclick = () => { $("portPlaythroughNameForm").hidden = true; playthroughNameMode = null; };
  if ($("portPlaythroughRecordBtn")) $("portPlaythroughRecordBtn").onclick = openPlaythroughRecordForm;
  if ($("portPlaythroughRecordStop")) $("portPlaythroughRecordStop").onclick = stopGame;
  if ($("portPlaythroughReplayBtn")) $("portPlaythroughReplayBtn").onclick = replayPlaythrough;
  if ($("portPlaythroughReplayStop")) $("portPlaythroughReplayStop").onclick = stopGame;
  if ($("portPlaythroughRecordMode")) $("portPlaythroughRecordMode").onchange = () => updatePlaythroughRecordForm(false);
  if ($("portPlaythroughRecordPreset")) $("portPlaythroughRecordPreset").onchange = (e) => { if ($("portPlaythroughRecordStartVi")) $("portPlaythroughRecordStartVi").value = e.target.value; updatePlaythroughRecordForm(true); };
  if ($("portPlaythroughRecordStartVi")) $("portPlaythroughRecordStartVi").oninput = () => updatePlaythroughRecordForm(true);
  if ($("portPlaythroughRecordDevBoot")) $("portPlaythroughRecordDevBoot").onchange = () => updatePlaythroughRecordForm(true);
  if ($("portPlaythroughRecordForm")) $("portPlaythroughRecordForm").onsubmit = submitPlaythroughRecordForm;
  if ($("portPlaythroughRecordCancel")) $("portPlaythroughRecordCancel").onclick = () => { $("portPlaythroughRecordForm").hidden = true; };
  $("portAssets").onclick = writeAssetMap;
  $("portDrafts").onclick = draftPortData;
  $("portCompile").onclick = compileForPc;
  $("portReload").onclick = loadPortReadiness;
  $("devBootFind").onclick = findDevBoot;
  $("devBootTest").onclick = () => testDevBoot();
  $("devBootStop").onclick = stopDevBoot;
  $("devBootForget").onclick = forgetDevBoot;
  $("devBootPlay").onclick = () => playWithDevBoot();
  if ($("devBootBeside")) $("devBootBeside").onclick = () => playWithDevBoot(true);
  if ($("inspectorAdd")) wireInspectorEditor();
}
