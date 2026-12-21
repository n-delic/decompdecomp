/* The Porting tab's checks: behaviour, rendering, pictures, byte order, state, sound, shiftability. Split from port.js; loaded right after it. */
/* Check behaviour (app/behaviour.py): every matched function's first call through its recompiled and decompiled C.
   Long: its bar counts functions; Stop keeps what was checked; a check running when the panel is drawn again is
   followed, not started again (report.play.behaviour_job). */
let behaviourJob = null;

async function checkBehaviour(existing = null) {
  if (behaviourJob) return;
  const slug = S.slug, log = $("portBehaviourLog"), stop = $("portBehaviourStop");
  behaviourJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Checking each matched function against the original", [$("portBehaviour")],
                           "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const vis = Number($("portBehaviourVis").value) || 3600, input = $("portBehaviourInput").value || "";
    let result = existing ? { job: existing.id }
      : await api("/api/behaviour-check", { method: "POST", body: { slug, vis, input } });
    if (result.job) { behaviourJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    behaviourJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopBehaviour() {
  const stop = $("portBehaviourStop");
  if (!behaviourJob || behaviourJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: behaviourJob } }); }
  catch (error) { showJobError($("portBehaviourLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

// The frames Scan for rendering faults flagged, in the shared side drawer: the picture, why it was flagged and the graphics
// task it came after (tools/n64_frame_compare.py --frames draws that task on the console's side). Columns sort by heading.
async function openRenderFaults() {
  const slug = S.slug;
  let saved;
  try { saved = await api("/api/render-scan?slug=" + encodeURIComponent(slug)); }
  catch (error) { toast(error.message); return; }
  if (S.slug !== slug) return;
  const found = saved.findings || [];
  let key = "frame", dir = 1;
  const body = dialog(`${found.length.toLocaleString()} findings in the scan`,
    `<p class="small muted">Frames the port showed that can't be right; a screen that stays broken is one row, from its first frame to
     its last. To see what the console draws there, run the reversing emulator to the first frame's retrace with the same
     controller script: <code>python tools/n64_frame_compare.py ROM --port GAME --vis RETRACE --input @SCRIPT --out DIR</code>
     (the console's picture is the reference; the task is the graphics task that frame came after).${saved.stopped ? ` The game stopped early: ${saved.stopped}.` : ""}</p>
     <table class="compiler-table port-failure-table"><thead><tr></tr></thead><tbody></tbody></table>`, "port-failures");
  const cols = [["frame", "Frames"], ["retrace", "Retrace"], ["task", "Graphics task"], ["why", "What's wrong"], ["picture", "Picture"]];
  const value = (f, k) => k === "why" ? f.details.join("; ") : k === "picture" ? (f.picture ? 1 : "") : f[k] ?? "";
  const draw = () => {
    const rows = [...found].sort((x, y) => {
      const a = value(x, key), b = value(y, key);
      if (a === "") return b === "" ? 0 : 1;
      if (b === "") return -1;
      return (typeof a === "number" && typeof b === "number" ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true})) * dir;
    });
    body.querySelector("tr").replaceChildren(...cols.map(([k, label]) => {
      const th = document.createElement("th"); th.scope = "col";
      th.setAttribute("aria-sort", k === key ? (dir > 0 ? "ascending" : "descending") : "none");
      const sort = document.createElement("button"); sort.type = "button"; sort.className = "ghost small-btn";
      sort.textContent = label + (k === key ? (dir > 0 ? " ▲" : " ▼") : "");
      sort.onclick = () => { dir = k === key ? -dir : 1; key = k; draw(); };
      th.append(sort); return th;
    }));
    body.querySelector("tbody").replaceChildren(...rows.map((f) => {
      const tr = document.createElement("tr");
      const cells = [f.count > 1 ? `${f.frame}–${f.last} (${f.count})` : f.frame, f.retrace ?? "", f.task ?? "", f.details.join("; ")].map((text) => {
        const td = document.createElement("td"); td.className = "small"; td.textContent = text; return td;
      });
      const pic = document.createElement("td");
      if (f.picture) {
        const img = document.createElement("img"); img.src = f.picture; img.alt = `Frame ${f.frame}`; img.width = 160;
        pic.append(img);
      } else pic.textContent = "not kept";
      tr.append(...cells, pic); return tr;
    }));
  };
  draw();
}

/* Scan for rendering faults (port/render_scan.py): the game run headless with a scripted controller, its frames looked
   through. The bar counts the game's own time; Stop ends the run; a scan running when the panel is drawn again is
   followed, not started again (report.play.render_scan_job). */
let scanJob = null;

async function scanRenderFaults(existing = null) {
  if (scanJob) return;
  const slug = S.slug, log = $("portScanLog"), stop = $("portScanStop");
  scanJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop scanning";
  const finish = beginWork(log, "Scanning the game's frames for rendering faults", [$("portScan")], "Scanned.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, seconds: Number($("portScanSeconds").value) || 60, every: Number($("portScanEvery").value) || 6,
                   input: $("portScanInput").value || "" };
    const result = existing ? { job: existing.id } : await api("/api/render-scan", { method: "POST", body });
    if (result.job) { scanJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    scanJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopScan() {
  const stop = $("portScanStop");
  if (!scanJob || scanJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: scanJob } }); }
  catch (error) { showJobError($("portScanLog"), error.message); stop.disabled = false; stop.textContent = "Stop scanning"; }
}

/* Check pictures (app/picture_check.py): the port's pictures against the console's at chosen frames. Long: the console's
   run, then the port's; Stop keeps nothing of the run; a check running when the panel is drawn again is followed, not
   started again (report.play.pictures_job). */
let picturesJob = null;

/* The settings are kept per project (/api/picture-check/options): read when the panel is drawn, saved when one changes.
   A reply for a project the user has left is dropped. */
let picturesOptionsSlug = null;  // the project whose saved settings the fields show: read once, then the fields are the truth
const picturesFields = { tasks: "portPicturesTasks", input: "portPicturesInput", tolerance: "portPicturesTolerance", lockstep: "portPicturesLockstep", dev_boot: "portPicturesDevBoot" };

function picturesBody() {
  return { tasks: Number($("portPicturesTasks").value) || 6000, input: $("portPicturesInput").value || "",
           tolerance: Number($("portPicturesTolerance").value), lockstep: !!$("portPicturesLockstep")?.checked,
           dev_boot: !!$("portPicturesDevBoot")?.checked };
}

async function loadPictureOptions(slug) {
  try {
    const { options } = await api("/api/picture-check/options?slug=" + encodeURIComponent(slug));
    if (S.slug !== slug || !options) return;
    for (const [key, id] of Object.entries(picturesFields)) {
      const field = $(id);
      if (!field || options[key] === undefined) continue;
      if (field.type === "checkbox") field.checked = !!options[key]; else field.value = options[key];
    }
  } catch (error) { /* the defaults stay; a run still works */ }
}

async function savePictureOptions() {
  const slug = S.slug;
  try { await api("/api/picture-check/options", { method: "POST", body: { slug, ...picturesBody() } }); }
  catch (error) { toast(error.message); }
}

function wirePictureOptions() {
  for (const id of Object.values(picturesFields)) {
    const field = $(id);
    if (field && !field.dataset.saves) { field.dataset.saves = "1"; field.addEventListener("change", savePictureOptions); }
  }
}

async function checkPictures(existing = null) {
  if (picturesJob) return;
  const slug = S.slug, log = $("portPicturesLog"), stop = $("portPicturesStop");
  picturesJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's pictures with the console's", [$("portPictures")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, ...picturesBody() };
    const result = existing ? { job: existing.id } : await api("/api/picture-check", { method: "POST", body });
    if (result.job) { picturesJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    picturesJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopPictures() {
  const stop = $("portPicturesStop");
  if (!picturesJob || picturesJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: picturesJob } }); }
  catch (error) { showJobError($("portPicturesLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* The pictures that differ in the side drawer: each row opens its console | port | difference image. */
function openPortPictures(pictures) {
  const rows = pictures.differing.map((p) => `<tr><td>${p.task}</td><td>${p.differ_pct.toFixed(2)}%</td>`
    + `<td>${p.near_pct == null ? "—" : p.near_pct.toFixed(2) + "%"}</td>`
    + `<td><button class="ghost small-btn" type="button" data-picture="${esc(p.file)}">Show</button></td></tr>`).join("");
  const drawer = dialog("Pictures that differ",
    `<p class="small muted">Each image is the console's picture, the port's and their difference (brightened four times).</p>`
    + `<table class="data-table"><thead><tr><th scope="col">Frame</th><th scope="col">Pixels that differ</th>`
    + `<th scope="col">No match within ${pictures.settings.tolerance} px</th><th></th></tr></thead><tbody>${rows}</tbody></table>`
    + `<div id="portPictureView"></div>`);
  const root = drawer;
  root.querySelectorAll("[data-picture]").forEach((button) => { button.onclick = async () => {
    button.disabled = true;
    try {
      const got = await api(`/api/picture-check/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(button.dataset.picture)}`);
      const view = root.querySelector("#portPictureView");
      view.innerHTML = `<img alt="the console's picture, the port's and their difference" style="max-width:100%;image-rendering:pixelated" src="${got.url}">`;
    } catch (error) { toast(error.message); } finally { button.disabled = false; }
  }; });
}

/* Renderer self-test (consoles/n64/render_selftest.py): one homemade picture through the port's renderer, a verdict per cell.
   A short job (a C compile and a draw): the card follows it, offers no Stop, and takes the last result from the server. */
const selftest = {slug: null, job: null, sort: "place", dir: 1, result: null};
const SELFTEST_COLUMNS = [["name", "Cell"], ["place", "Place"], ["expected", "Expected"], ["ok", "Result"]];

function selftestValue(cell, key) {
  if (key === "place") return cell.col < 0 ? 1e6 : cell.row * 100 + cell.col;
  if (key === "ok") return cell.ok ? 1 : 0;
  return cell[key];
}

function drawSelftest() {
  const result = selftest.result;
  $("selftestResult").hidden = !result;
  if (!result) return;
  const bad = result.cells.filter((cell) => !cell.ok).length;
  $("selftestSummary").textContent = bad ? `${bad} of ${result.cells.length} cells are wrong: the renderer no longer draws them as it should.`
    : `All ${result.cells.length} cells are right.`;
  $("selftestContext").textContent = bad ? `${bad} wrong` : "all cells right";
  $("selftestPicture").src = result.picture;
  const key = selftest.sort, dir = selftest.dir;
  const rows = [...result.cells].sort((x, y) => {
    const a = selftestValue(x, key), b = selftestValue(y, key);
    return (typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, {numeric: true})) * dir;
  });
  $("selftestHead").replaceChildren(...SELFTEST_COLUMNS.map(([k, label]) => {
    const th = document.createElement("th"); th.scope = "col";
    th.setAttribute("aria-sort", k === key ? (dir > 0 ? "ascending" : "descending") : "none");
    const button = document.createElement("button"); button.type = "button"; button.className = "table-sort";
    button.textContent = label + (k === key ? (dir > 0 ? " ↑" : " ↓") : " ↕");
    button.onclick = () => { selftest.dir = k === selftest.sort ? -selftest.dir : 1; selftest.sort = k; drawSelftest(); };
    th.append(button); return th;
  }));
  $("selftestRows").replaceChildren(...rows.map((cell) => {
    const tr = document.createElement("tr");
    tr.dataset.cell = cell.name;
    const place = cell.col < 0 ? "the rest of the grid" : `column ${cell.col}, row ${cell.row}`;
    for (const text of [cell.name, place, cell.expected, cell.ok ? "Right" : `Wrong: ${cell.detail}`]) {
      const td = document.createElement("td"); td.textContent = text; tr.append(td);
    }
    return tr;
  }));
}

async function loadSelftest() {
  if (!$("selftestPanel") || S.tab !== "porting" || !S.slug) return;
  const slug = S.slug;
  let reply;
  try { reply = await api("/api/render-selftest?slug=" + encodeURIComponent(slug)); } catch (error) { reply = null; }
  if (S.slug !== slug) return;  // a reply for a project the user has left
  $("selftestPanel").hidden = !reply || !reply.available;
  if (!reply || !reply.available) return;
  if (selftest.slug !== slug) { selftest.slug = slug; selftest.result = null; }
  if (reply.last && !selftest.result) selftest.result = reply.last;
  drawSelftest();
  if (reply.job && !selftest.job) runSelftest(reply.job);
}

async function runSelftest(existing = null) {
  if (selftest.job) return;
  const slug = S.slug, log = $("selftestLog"), button = $("selftestRun");
  selftest.job = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Drawing the renderer's test picture", [button], "Drawn.");
  try {
    const started = existing ? {job: existing.id} : await api("/api/render-selftest", {method: "POST", body: {slug}});
    selftest.job = started.job;
    const result = await followJob(started.job, log, null, () => S.slug === slug);
    if (result && S.slug === slug) { selftest.slug = slug; selftest.result = result; drawSelftest(); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    selftest.job = null; finish();
  }
}

/* Check byte order (port/byte_order_build.py): the port built again with every multi-byte access recorded, played with a
   scripted controller. Long (a second build, then a slow run); Stop ends the run; a check running when the panel is
   drawn again is followed, not started again (report.play.byte_order_job). */
let byteOrderJob = null;

async function checkByteOrder(existing = null) {
  if (byteOrderJob) return;
  const slug = S.slug, log = $("portByteOrderLog"), stop = $("portByteOrderStop");
  byteOrderJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Checking the byte order of the game's reads", [$("portByteOrder")], "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, seconds: Number($("portByteOrderSeconds").value) || 60, input: $("portByteOrderInput").value || "" };
    const result = existing ? { job: existing.id } : await api("/api/byte-order-check", { method: "POST", body });
    if (result.job) { byteOrderJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    byteOrderJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopByteOrder() {
  const stop = $("portByteOrderStop");
  if (!byteOrderJob || byteOrderJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: byteOrderJob } }); }
  catch (error) { showJobError($("portByteOrderLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* Check state (app/state_check.py): the first frame, object and field where the port's structs differ from the console's. */
let stateJob = null;

async function checkState(existing = null) {
  if (stateJob) return;
  const slug = S.slug, log = $("portStateLog"), stop = $("portStateStop");
  stateJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's game state with the console's", [$("portState")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, tasks: Number($("portStateTasks").value) || 6000, input: $("portStateInput").value || "",
                   regions: $("portStateRegions").value || "", pointers: $("portStatePointers").checked,
                   dev_boot: !!$("portStateDevBoot")?.checked };
    const result = existing ? { job: existing.id } : await api("/api/state-check", { method: "POST", body });
    if (result.job) { stateJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    stateJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopState() {
  const stop = $("portStateStop");
  if (!stateJob || stateJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: stateJob } }); }
  catch (error) { showJobError($("portStateLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

/* The fields that differ in the side drawer, sortable: the first difference leads. */
function openPortState(state) {
  const cols = [["frame", "Frame"], ["key", "Struct and field"], ["address", "Address"], ["console", "Console"], ["port", "Port"]];
  const value = (d, k) => k === "address" ? d.address : d[k];
  let sort = ["frame", 1];
  const drawer = dialog("Game state that differs",
    `<p class="small muted">${esc(state.sentence || "")} Pointer fields are skipped unless the check was asked to compare them. `
    + `${state.list.length < state.differences ? `The first ${state.list.length} of ${state.differences.toLocaleString()} are listed. ` : ""}</p>`
    + `<table class="data-table"><thead><tr>${cols.map(([k, t]) => `<th scope="col" aria-sort="none"><button class="ghost small-btn" type="button" data-sort="${k}">${t}</button></th>`).join("")}</tr></thead><tbody></tbody></table>`
    + `<h3>Where each struct first goes wrong</h3><ul>${Object.entries(state.by_region).map(([name, r]) =>
      `<li>${esc(name)}${r.description ? ` <span class="small muted">— ${esc(r.description)}</span>` : ""}: frame ${r.first_frame}, ${r.differences.toLocaleString()} differences</li>`).join("")}</ul>`);
  const draw = () => {
    const rows = [...state.list].sort((a, b) => {
      const x = value(a, sort[0]), y = value(b, sort[0]);
      if (x == null) return 1; if (y == null) return -1;
      return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, {numeric: true})) * sort[1];
    });
    drawer.querySelector("tbody").innerHTML = rows.map((d) => `<tr><td>${d.frame}</td><td>${esc(d.key)}${d.description ? `<div class="small muted">${esc(d.description)}</div>` : ""}</td>`
      + `<td>0x${d.address.toString(16).toUpperCase().padStart(8, "0")}</td><td>${esc(d.console)}</td><td>${esc(d.port)}</td></tr>`).join("");
    drawer.querySelectorAll("th").forEach((th) => th.setAttribute("aria-sort", th.querySelector("[data-sort]").dataset.sort === sort[0] ? (sort[1] > 0 ? "ascending" : "descending") : "none"));
  };
  drawer.querySelectorAll("[data-sort]").forEach((b) => { b.onclick = () => { sort = [b.dataset.sort, sort[0] === b.dataset.sort ? -sort[1] : 1]; draw(); }; });
  draw();
}

/* Check sound (app/sound_check.py): the first moment where the port's sound differs from the console's, and a clip of each to hear. */
let soundJob = null;

async function checkSound(existing = null) {
  if (soundJob) return;
  const slug = S.slug, log = $("portSoundLog"), stop = $("portSoundStop");
  soundJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Comparing the port's sound with the console's", [$("portSound")], "Compared.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = { slug, tasks: Number($("portSoundTasks").value) || 6000, input: $("portSoundInput").value || "",
                   align: $("portSoundAlign").checked, dev_boot: !!$("portSoundDevBoot")?.checked };
    const result = existing ? { job: existing.id } : await api("/api/sound-check", { method: "POST", body });
    if (result.job) { soundJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    soundJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopSound() {
  const stop = $("portSoundStop");
  if (!soundJob || soundJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: soundJob } }); }
  catch (error) { showJobError($("portSoundLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

const SOUND_KINDS = { missing: "Port silent", extra: "Port plays, console silent", loudness: "Loudness", spectrum: "Spectrum",
  clipping: "Clipping", late: "Starts late", early: "Starts early", rate: "Sample rate" };

/* The moments the sound differs in the side drawer, sortable: the first leads. Listen loads the console's clip and the port's. */
function openPortSound(sound) {
  const cols = [["at", "At (s)"], ["kind", "Kind"], ["console_db", "Console (dBFS)"], ["port_db", "Port (dBFS)"], ["detail", "What differs"]];
  let sort = ["at", 1];
  const slug = S.slug;
  const kinds = Object.entries(sound.by_kind).map(([k, v]) => `<li>${esc(SOUND_KINDS[k] || k)}: ${v.count.toLocaleString()}, first at ${v.first_at.toFixed(2)} s</li>`).join("");
  const drawer = dialog("Sound that differs",
    `<p class="small muted">${esc(sound.sentence || "")} ${sound.list.length < sound.differences ? `The first ${sound.list.length} of ${sound.differences.toLocaleString()} are listed. ` : ""}`
    + `Listen plays the console's clip and the port's of the same moment, a second either side.</p>`
    + `<table class="data-table"><thead><tr>${cols.map(([k, t]) => `<th scope="col" aria-sort="none"><button class="ghost small-btn" type="button" data-sort="${k}">${t}</button></th>`).join("")}<th scope="col">Listen</th></tr></thead><tbody></tbody></table>`
    + `<h3>By kind</h3><ul>${kinds}</ul>`);
  const draw = () => {
    const rows = [...sound.list].sort((a, b) => {
      const x = a[sort[0]], y = b[sort[0]];
      if (x == null) return 1; if (y == null) return -1;
      return (typeof x === "number" ? x - y : String(x).localeCompare(String(y), undefined, {numeric: true})) * sort[1];
    });
    drawer.querySelector("tbody").innerHTML = rows.map((d, i) => `<tr><td>${d.at.toFixed(2)}</td><td>${esc(SOUND_KINDS[d.kind] || d.kind)}</td>`
      + `<td>${d.console_db ?? ""}</td><td>${d.port_db ?? ""}</td><td>${esc(d.detail)}</td>`
      + `<td>${d.clip ? `<button class="ghost small-btn" type="button" data-listen="${d.clip}">Listen</button><span class="sound-clips"></span>` : ""}</td></tr>`).join("");
    drawer.querySelectorAll("th").forEach((th) => { const b = th.querySelector("[data-sort]"); if (b) th.setAttribute("aria-sort", b.dataset.sort === sort[0] ? (sort[1] > 0 ? "ascending" : "descending") : "none"); });
    drawer.querySelectorAll("[data-listen]").forEach((b) => { b.onclick = () => listenSound(slug, b); });
  };
  drawer.querySelectorAll("[data-sort]").forEach((b) => { b.onclick = () => { sort = [b.dataset.sort, sort[0] === b.dataset.sort ? -sort[1] : 1]; draw(); }; });
  draw();
}

async function listenSound(slug, button) {
  button.disabled = true; button.textContent = "Loading…";
  const holder = button.nextElementSibling;
  try {
    const urls = await Promise.all(["console", "port"].map((side) =>
      api(`/api/sound-check/clip?slug=${encodeURIComponent(slug)}&clip=${encodeURIComponent(button.dataset.listen)}&side=${side}`)));
    holder.replaceChildren(...urls.flatMap((u, i) => {
      const label = document.createElement("span"); label.textContent = i ? "Port " : "Console ";
      const audio = document.createElement("audio"); audio.controls = true; audio.src = u.url;
      return [label, audio];
    }));
    button.remove();
  } catch (error) { button.disabled = false; button.textContent = "Listen"; toast(error.message); }
}

/* Check shiftability (app/shiftability_check.py): rebuild with padded sections and compare emulator frames. */
let shiftabilityJob = null;

async function checkShiftability(existing = null) {
  if (shiftabilityJob) return;
  const slug = S.slug, log = $("portShiftabilityLog"), stop = $("portShiftabilityStop");
  shiftabilityJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop checking";
  const finish = beginWork(log, "Testing shifted ROM builds in the emulator", [$("portShiftability")], "Checked.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    let sections = ($("portShiftabilitySections").value || "text,data,rodata,bss,rom").trim();
    if ($("portShiftabilityPortData")?.checked && !sections.split(",").map((s) => s.trim().toLowerCase()).includes("port_data")) {
      sections = sections ? `${sections},port_data` : "port_data";
    }
    const body = {
      slug,
      delta: Number($("portShiftabilityDelta").value) || 4096,
      sections,
      tasks: Number($("portShiftabilityTasks").value) || 2000,
      input: $("portShiftabilityInput").value || "",
      tolerance: Number($("portShiftabilityTolerance").value),
      bisect: !!$("portShiftabilityBisect")?.checked,
    };
    const result = existing ? { job: existing.id } : await api("/api/shiftability-check", { method: "POST", body });
    if (result.job) { shiftabilityJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    shiftabilityJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) loadPortReadiness();
}

async function stopShiftability() {
  const stop = $("portShiftabilityStop");
  if (!shiftabilityJob || shiftabilityJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: shiftabilityJob } }); }
  catch (error) { showJobError($("portShiftabilityLog"), error.message); stop.disabled = false; stop.textContent = "Stop checking"; }
}

function openPortShiftability(shift) {
  const fnLink = (name) => `<button class="ghost small-btn mono" type="button" data-shift-fn="${esc(name)}">${esc(name)}</button>`;
  const rows = (shift.probes || []).map((p) => {
    const firstDiff = (p.differing || []).find((d) => d.file);
    const diffBtn = firstDiff
      ? `<button class="ghost small-btn" type="button" data-shift-picture="${esc(firstDiff.file)}">Show diff</button>`
      : "";
    let pinnedCell = "0";
    if (p.pinned_count) {
      const items = (p.pinned || []).map((s) => {
        const label = s.is_function ? fnLink(s.name) : `<span class="mono">${esc(s.name)}</span>`;
        return `<li>${label} <span class="muted mono">${esc(s.address)}</span> <span class="muted">(${esc(s.kind)})</span></li>`;
      }).join("");
      pinnedCell = `<details><summary>${p.pinned_count} pinned</summary><ul class="small">${items}</ul></details>`;
    }
    const notes = [esc(p.detail || "")];
    const faults = (p.emulator?.faults || []).filter((f) => f.name);
    if (faults.length) {
      notes.push(`Fault: ${faults.slice(0, 3).map((f) => `${fnLink(f.name)} <span class="muted mono">${esc(f.offset || "")}</span>`).join(", ")}`);
    }
    if (p.bisect) {
      const who = p.bisect.symbol ? `${fnLink(p.bisect.symbol)} <span class="muted mono">(${esc(p.bisect.vram_hex)})</span>` : `<span class="mono">${esc(p.bisect.vram_hex)}</span>`;
      notes.push(`Bisect boundary: ${who} (${p.bisect.steps} steps)`);
    }
    const sectionLabel = p.section === "port_data" ? "port data" : `.${p.section}`;
    return `<tr><td class="mono">${esc(sectionLabel)}</td><td class="mono">+0x${(p.delta || 0).toString(16).toUpperCase()}</td>`
      + `<td>${esc((p.status || "").replace("_", " "))}</td><td>${pinnedCell}</td>`
      + `<td class="small">${notes.join("<br>")}</td><td>${diffBtn}</td></tr>`;
  }).join("");
  const drawer = dialog("Shiftability check",
    `<p class="small muted">Each probe inserts padding into one section (or between ROM segments for .rom), relinks the ROM, updates its boot checksum, and compares emulator frames against the original ROM.</p>`
    + `<table class="data-table"><thead><tr><th scope="col">Section</th><th scope="col">Shift</th>`
    + `<th scope="col">Result</th><th scope="col">Pinned</th><th scope="col">Details</th><th></th></tr></thead>`
    + `<tbody>${rows}</tbody></table><div id="portShiftPictureView"></div>`);
  drawer.querySelectorAll("[data-shift-fn]").forEach((button) => { button.onclick = () => {
    closeDialog(); openFn(button.dataset.shiftFn);
  }; });
  drawer.querySelectorAll("[data-shift-picture]").forEach((button) => { button.onclick = async () => {
    button.disabled = true;
    try {
      const got = await api(`/api/shiftability-check/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(button.dataset.shiftPicture)}`);
      const view = drawer.querySelector("#portShiftPictureView");
      view.innerHTML = `<img alt="original ROM, shifted ROM, and their difference" style="max-width:100%;image-rendering:pixelated" src="${got.url}">`;
    } catch (error) { toast(error.message); } finally { button.disabled = false; }
  }; });
}
