/* The Porting tab's Play, export options and job reattachment. Split from port.js; loaded after port-capture.js. */
/* Play: build the game for the PC and open it in the browser (port/wasm/play.py). The first build takes minutes,
   later ones only rebuild what changed; a game already running opens again at once. The bar counts the build's
   steps and each step's files; Stop cancels the build, then stops the game. A build still running when the panel
   is drawn again (another project, another window) is followed, not started again (report.play.job). */
let playJob = null;

function playStopLabel() {
  $("portStop").textContent = playJob ? "Stop the build" : "Stop the game";
}

async function playGame(existing = null, beside = false, recordPlaythrough = null, replayPlaythrough = null) {
  if (playJob || (!existing && !portBuildAvailable())) return;
  const slug = S.slug, log = $("portPlayLog");
  playJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Building the game for the PC", [$("portPlay"), $("portBeside")].filter(Boolean), "Playing.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  $("portStop").hidden = false; $("portStop").disabled = false; playStopLabel();
  let playing = false;
  try {
    const body = { slug, ...portBuildRequest(), ...(beside ? { compare: true } : {}),
      ...(recordPlaythrough ? { record_playthrough: recordPlaythrough } : {}),
      ...(replayPlaythrough ? { replay_playthrough: replayPlaythrough } : {}) };
    let result = existing ? { job: existing.id } : await api("/api/play", { method: "POST", body });
    if (result.job) { playJob = result.job; result = await followJob(result.job, log, null, () => S.slug === slug); }
    if (result?.native) {
      log.append("\nThe game opened in the RT64 window.");
      playing = true;
    } else if (result && result.url) {
      const link = document.createElement("a");
      link.href = result.url; link.target = "_blank"; link.rel = "noopener"; link.textContent = result.url;
      if (result.compare) log.append("\nThe port and the console run side by side in one page (the port on the left, the console on the right, one pad for both, the RAM that differs listed below). ");
      if (result.recording) {
        activePlaythroughId = result.recording.playthrough_id;
        LZ.playthroughSlug = null;
        log.append(`\nRecording inputs into "${result.recording.name}". Close the game window or click Stop & save recording when done.`);
      }
      if (result.replaying) {
        log.append(`\nReplaying "${result.replaying.name}" at 1× speed (read-only). Close the game window or click Stop replay when done.`);
      }
      if (result.window) log.append("\nThe game opened in its own window; closing it stops the game. Or play in the browser at ", link, ".");
      else { log.append("\nThe game runs at ", link, " (opened in your browser)."); window.open(result.url, "_blank", "noopener"); }
      playing = true;
    }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    playJob = null; finish();
    updatePortBuildActions();
    $("portStop").hidden = !playing; $("portStop").disabled = false; playStopLabel();
    if ((recordPlaythrough || replayPlaythrough) && S.slug === slug) loadPortReadiness();
  }
}

async function stopGame() {
  const slug = S.slug, stop = $("portStop"), recStop = $("portPlaythroughRecordStop"), repStop = $("portPlaythroughReplayStop");
  stop.disabled = true;
  if (recStop) recStop.disabled = true;
  if (repStop) repStop.disabled = true;
  if (playJob) {
    stop.textContent = "Stopping the build…";
    // the build ends at its next step or file, and playGame's finally gives the buttons back
    try { if (playJob !== "starting") await api("/api/job/cancel", { method: "POST", body: { id: playJob } }); }
    catch (error) { showJobError($("portPlayLog"), error.message); stop.disabled = false; playStopLabel(); }
    finally { if (recStop) recStop.disabled = false; if (repStop) repStop.disabled = false; }
    return;
  }
  stop.textContent = "Stopping the game…";
  try {
    const res = await api("/api/play", { method: "POST", body: { slug, stop: true } });
    stop.hidden = true;
    if (res?.recording) {
      LZ.playthroughSlug = null;
      if (res.recording.saved) {
        activePlaythroughId = res.recording.playthrough_id;
        toast(`Saved "${esc(res.recording.name)}" (${plural(res.recording.live_events, "input change")} up to VI ${res.recording.max_vi}).`, "match");
      } else {
        toast(esc(res.recording.reason || "No inputs were recorded."), "err");
      }
      if (S.slug === slug) loadPortReadiness();
    } else if (lastPortReport?.play?.replaying && S.slug === slug) {
      loadPortReadiness();
    }
  } catch (error) { showJobError($("portPlayLog"), error.message); }
  finally { stop.disabled = false; if (recStop) recStop.disabled = false; if (repStop) repStop.disabled = false; playStopLabel(); }
}

/* Export options belong to the project. The server owns the batch and continues it across navigation. */
const EXPORT_CHOICES = ["App", "Window", "Web", "WebSimd", "Ios", "Miyoo", "SteamDeck", "Retroid", "Android"];
const EXPORT_LABELS = { app: "Standalone app (browser)", window: "Standalone app (Mac window via SDL3)",
  web: "Website", ios: "iPhone / iPad", miyoo: "Miyoo Mini", steamdeck: "Steam Deck", retroid: "Retroid Pocket", android: "Android" };
let exportState = null;

function exportChoices() {
  return EXPORT_CHOICES.map((suffix) => $(`portExport${suffix}`));
}

function currentExport(state) {
  return state === exportState && S.slug === state.slug;
}

function renderExportControls(state) {
  const unavailable = !portBuildAvailable() || (portBuild.slug === S.slug && !portBuild.exportable);
  const busy = !!state.job || !state.ready || unavailable;
  $("portExportBuildHint").hidden = !unavailable;
  $("portExportWindowChoice").hidden = !state.mac;
  for (const input of exportChoices()) {
    input.checked = state.targets.includes(input.value);
    input.disabled = busy || (input.value === "window" && !state.mac)
      || (input.value === "simd" && !state.targets.includes("web"));
  }
  $("portExportStart").disabled = busy || state.saving || !exportChoices().some((input) => input.checked && !input.disabled);
}

async function loadPortExportOptions(slug) {
  const log = $("portExportLog"), panel = $("portExportPanel");
  if (exportState?.slug !== slug) {
    exportState?.finish?.();
    exportState = {slug, targets: [], ready: false, revision: 0, read: 0};
    panel.hidden = true;
    log.hidden = true;
    log.textContent = "";
    showJobError(log, "");
    if (log._workStatus) log._workStatus.textContent = "";
    $("portExportStatus").textContent = "";
    $("portExportStop").hidden = true;
    $("portExportNext").hidden = true;
    $("portExportNext").replaceChildren();
    renderExportControls(exportState);
  }
  const state = exportState, revision = state.revision, read = ++state.read;
  try {
    const options = await api("/api/port-export-options?slug=" + encodeURIComponent(slug));
    if (!currentExport(state) || state.revision !== revision || state.read !== read || state.saving) return;
    if (state.loadError) $("portExportStatus").textContent = "";
    state.loadError = false;
    state.targets = options.targets || [];
    state.ready = true;
    state.mac = options.mac;
    panel.hidden = !options.available;
    if (typeof loadTouchControls === "function") loadTouchControls(slug, options.available);  // touch.js
    if (typeof loadPortOptions === "function") loadPortOptions(slug, options.available);  // port-options.js
    renderExportControls(state);
    if (options.job && !state.job) exportGame(options.job);
  } catch (error) {
    if (!currentExport(state) || state.revision !== revision || state.read !== read) return;
    state.loadError = true;
    $("portExportStatus").textContent = `Could not load export options. Refresh to retry. ${error.message}`;
    panel.hidden = false;
  }
}

async function saveExportTargets() {
  const state = exportState;
  if (!state || !currentExport(state) || state.job || !state.ready) return;
  let saved = state.targets;
  const status = $("portExportStatus");
  state.targets = exportChoices().filter((input) => input.checked).map((input) => input.value)
    .filter((value, _, targets) => value !== "simd" || targets.includes("web"));
  state.revision++;
  if (state.saving) { renderExportControls(state); return; }
  state.saving = true;
  status.textContent = "Saving export selections…";
  renderExportControls(state);
  try {
    // Keep changes in click order even if the user ticks another target before the first save returns.
    while (saved !== state.targets) {
      const pending = state.targets;
      const {targets} = await api("/api/port-export-options", {
        method: "POST", body: {slug: state.slug, targets: pending},
      });
      saved = targets;
      if (state.targets === pending) state.targets = targets;
    }
    if (currentExport(state)) status.textContent = "Export selections saved.";
  } catch (error) {
    state.targets = saved;
    if (currentExport(state)) status.textContent = `Could not save export selections. Try again. ${error.message}`;
  } finally {
    state.saving = false;
    state.revision++;
    if (currentExport(state)) renderExportControls(state);
  }
}

function showExportResults(state, results) {
  const box = $("portExportNext"), log = $("portExportLog");
  for (const result of results) {
    const label = EXPORT_LABELS[result.kind];
    log.append(`\nExported ${label} to ${result.path}.`);
    const entry = document.createElement("section");
    const head = document.createElement("b"); head.textContent = label;
    const show = document.createElement("button");
    show.className = "ghost small-btn"; show.type = "button"; show.textContent = "Show folder";
    show.setAttribute("aria-label", `Show folder for ${label}`);
    show.onclick = () => showExport(state, result.kind, show);
    const actions = document.createElement("div"); actions.className = "row port-actions";
    actions.append(head, show);
    entry.append(actions);
    if (result.instructions?.length) {
      const list = document.createElement("ol");
      for (const step of result.instructions) {
        const li = document.createElement("li"); li.textContent = step; list.append(li);
      }
      entry.append(list);
    }
    box.append(entry);
  }
  box.hidden = !results.length;
}

async function exportGame(existing = null) {
  const state = exportState, start = $("portExportStart");
  if (!state || !currentExport(state) || state.job || (!existing && start.disabled)) return;
  const log = $("portExportLog"), stop = $("portExportStop"), next = $("portExportNext");
  const targets = exportChoices().filter((input) => input.checked && !input.disabled).map((input) => input.value);
  const active = () => currentExport(state);
  state.revision++;
  state.job = existing?.id || "starting";
  renderExportControls(state);
  log.hidden = false; log.textContent = ""; log._showJobProgress = true;
  showJobError(log, "");
  next.replaceChildren(); next.hidden = true;
  stop.hidden = false; stop.disabled = !existing; stop.textContent = "Stop the export";
  state.finish = beginWork(log, "Exporting selected targets", [], "Exported selected targets.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    if (!existing) {
      const result = await api("/api/play-export", {method: "POST", body: {slug: state.slug, targets, ...portBuildRequest()}});
      if (!active()) return;
      state.job = result.job;
      stop.disabled = false;
    }
    const result = await followJob(state.job, log, null, active);
    if (!active() || !result) return;
    showExportResults(state, result.exports || (result.path ? [result] : []));
    if (result.failures?.length) showJobError(log, result.failures.join("\n"));
  } catch (error) {
    if (active()) showJobError(log, error.message);
  } finally {
    state.job = null;
    state.revision++;
    if (state === exportState) {
      state.finish();
      state.finish = null;
      stop.hidden = true;
      renderExportControls(state);
    }
  }
}

async function stopExport() {
  const state = exportState, stop = $("portExportStop");
  if (!state?.job || stop.disabled || !currentExport(state)) return;
  stop.disabled = true;
  stop.textContent = "Stopping the export…";
  try { await api("/api/job/cancel", {method: "POST", body: {id: state.job}}); }
  catch (error) {
    if (!currentExport(state) || !state.job) return;
    showJobError($("portExportLog"), error.message);
    stop.disabled = false; stop.textContent = "Stop the export";
  }
}

async function showExport(state, kind, button) {
  if (!currentExport(state)) return;
  button.disabled = true;
  try {
    const result = await api("/api/play-export", {method: "POST", body: {slug: state.slug, kind, show: true}});
    if (currentExport(state) && result?.ok === false) showJobError($("portExportLog"), result.message);
  } catch (error) {
    if (currentExport(state)) showJobError($("portExportLog"), error.message);
  } finally { button.disabled = false; }
}

/* Reattach to the project's running Play or behaviour job from the readiness report. */
function attachPlay(play) {
  if (!play) return;
  if (play.behaviour_job && !behaviourJob) checkBehaviour(play.behaviour_job);
  if (play.render_scan_job && !scanJob) scanRenderFaults(play.render_scan_job);
  if (play.pictures_job && !picturesJob) checkPictures(play.pictures_job);
  if (play.render_selftest_job && !selftest.job) runSelftest(play.render_selftest_job);
  if (play.byte_order_job && !byteOrderJob) checkByteOrder(play.byte_order_job);
  if (play.state_job && !stateJob) checkState(play.state_job);
  if (play.sound_job && !soundJob) checkSound(play.sound_job);
  if (play.shiftability_job && !shiftabilityJob) checkShiftability(play.shiftability_job);
  if (play.screenshot_sheet_job && !screenshotSheetJob) captureScreenshotSheet(play.screenshot_sheet_job);
  if (playJob) return;
  if (play.job) { playGame(play.job); return; }
  $("portStop").hidden = !play.url; playStopLabel();
}
