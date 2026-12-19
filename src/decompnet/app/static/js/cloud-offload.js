"use strict";
/* Deep permuter in the cloud (app/cloud_offload.py): the worker's address and token, and sending a share of the queue to
   it. A run is a server job: reopening the project finds it again (GET's `job`) and follows it with the same bar. */
let offloadFollowing = null;
async function renderOffload() {
  const slug = S.slug, panel = $("offloadPanel");
  if (!slug || !panel) return;
  let data;
  try { data = await api(`/api/permuter/offload?slug=${encodeURIComponent(slug)}`); }
  catch { panel.hidden = true; return; }
  if (S.slug !== slug) return;
  panel.hidden = !data.supported;
  const settings = data.settings || {};
  const url = $("offloadUrl");
  if (document.activeElement !== url) url.value = settings.url || "";
  $("offloadParallel").value = settings.parallel || 8;
  $("offloadState").textContent = settings.url && settings.has_token ? "Ready" : "Not set up";
  $("offloadSave").onclick = () => saveOffload(slug);
  $("offloadStart").onclick = () => startOffload(slug);
  $("offloadSetup").textContent = data.target === "run" ? "Update the Cloud Run worker" : data.target === "spot" ? "Switch to Cloud Run" : "Set up on Cloud Run instead";
  $("offloadSetupSpot").textContent = data.target === "spot" ? "Update the spot VM" : data.target === "run" ? "Switch to a spot VM (cheaper)" : "Set up a spot VM (cheapest)";
  $("offloadSetup").onclick = () => setupOffload(slug, "run");
  $("offloadSetupSpot").onclick = () => setupOffload(slug, "spot");
  if (data.target) $("offloadState").textContent = data.target === "spot" ? "Ready · spot VM" : "Ready · Cloud Run";
  renderOffloadCost(data.cost);
  if (data.setup_job && offloadSetupFollowing !== data.setup_job) followOffloadSetup(slug, data.setup_job);
  if (data.job && offloadFollowing !== data.job) followOffload(slug, data.job);
}

let offloadSetupFollowing = null;
async function setupOffload(slug, target) {
  const buttons = [$("offloadSetup"), $("offloadSetupSpot")];
  buttons.forEach(b => { b.disabled = true; });
  try {
    const {job} = await api("/api/permuter/offload", {method: "POST", body: {slug, action: "setup", target}});
    await followOffloadSetup(slug, job);
  } catch (e) { $("offloadSetupLog").hidden = false; showJobError($("offloadSetupLog"), e.message); buttons.forEach(b => { b.disabled = false; }); }
}

async function followOffloadSetup(slug, job) {
  const log = $("offloadSetupLog");
  offloadSetupFollowing = job;
  log.hidden = false;
  const finish = beginWork(log, "Setting up the cloud worker", [$("offloadSetup"), $("offloadSetupSpot"), $("offloadStart")], "Cloud worker ready");
  const stop = $("offloadSetupStop");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop setup";
  stop.onclick = async () => {
    stop.disabled = true; stop.textContent = "Stopping…";
    try { await api("/api/job/cancel", {method: "POST", body: {id: job}}); }
    catch (e) { showJobError(log, e.message); stop.disabled = false; stop.textContent = "Stop setup"; }
  };
  try {
    await followJob(job, log, (lines, state) => { if (state.progress) updateWorkProgress(log, state.progress); });
  } catch (e) { showJobError(log, e.message); }
  finally {
    finish(); stop.hidden = true;
    [$("offloadSetup"), $("offloadSetupSpot"), $("offloadStart")].forEach(b => { b.disabled = false; });
    if (offloadSetupFollowing === job) offloadSetupFollowing = null;
    if (S.slug === slug) renderOffload();
  }
}

async function saveOffload(slug) {
  const button = $("offloadSave"), log = $("offloadLog");
  log.hidden = false;
  const finish = beginWork(log, "Checking the worker", [button], "Worker answered");
  try {
    const token = $("offloadToken").value;
    await api("/api/permuter/offload", {method: "POST", body: {slug, action: "settings", url: $("offloadUrl").value,
      token: token === "" ? null : token, parallel: Number($("offloadParallel").value)}});
    $("offloadToken").value = "";
    const {health} = await api("/api/permuter/offload", {method: "POST", body: {slug, action: "test"}});
    $("offloadState").textContent = `Ready · worker ${health.version || ""}`.trim();
  } catch (e) { showJobError(log, e.message); }
  finally { finish(); }
}

async function startOffload(slug) {
  const start = $("offloadStart"), log = $("offloadLog");
  start.disabled = true;
  log.hidden = false;
  try {
    const {job} = await api("/api/permuter/offload", {method: "POST", body: {slug, action: "start",
      percent: Number($("offloadPercent").value), minutes: Number($("offloadMinutes").value),
      variants: Number($("offloadVariants").value), hours: offloadHours(), options: offloadSearchOptions()}});
    await followOffload(slug, job);
  } catch (e) { showJobError(log, e.message); start.disabled = false; }
}

// This month's worker time and its estimated price (app/cloud_cost.py), with a link to the real bill.
function renderOffloadCost(cost) {
  const line = $("offloadCost");
  if (!line) return;
  line.hidden = !cost || !cost.hours;
  if (line.hidden) return;
  const money = value => `$${Number(value).toFixed(2)}`;
  let text = `This month: ${cost.hours.toFixed(1)} worker hours`;
  if (cost.cost) text += `, about ${money(cost.cost)} at Google's list prices`;
  if (cost.free) text += ` (the free allowance may cover up to ${money(cost.free)} of it)`;
  if (cost.unpriced_hours) text += `; ${cost.unpriced_hours.toFixed(1)} hours on your own worker, not priced`;
  line.innerHTML = `${esc(text)}. An estimate from the time searches ran; <a href="https://console.cloud.google.com/billing" target="_blank" rel="noopener">your Google Cloud billing</a> has the real figure, a few hours later.`;
}

async function followOffload(slug, job) {
  const start = $("offloadStart"), stop = $("offloadStop"), log = $("offloadLog"), fields =
    [start, $("offloadPercent"), $("offloadMinutes"), $("offloadVariants"), $("offloadHours")];
  offloadFollowing = job;
  log.hidden = false;
  const finish = beginWork(log, "Sending functions to the cloud", fields, "Cloud run ended");
  $("offloadState").textContent = "Running";
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop";
  let stopped = false;
  stop.onclick = async () => {
    stop.disabled = true; stop.textContent = "Stopping…";
    if (S.slug === slug) $("offloadState").textContent = "Stopping…";
    try { await api("/api/job/cancel", {method: "POST", body: {id: job}}); stopped = true; }
    catch (e) { showJobError(log, e.message); stop.disabled = false; stop.textContent = "Stop"; }
  };
  try {
    await followJob(job, log, (lines, state) => {
      if (S.slug === slug && state.progress) updateWorkProgress(log, state.progress);
    }, () => S.slug === slug);
  } catch (e) { showJobError(log, e.message); }
  finally {
    finish(); stop.hidden = true;
    if (offloadFollowing === job) offloadFollowing = null;
    if (S.slug === slug) api(`/api/permuter/offload?slug=${encodeURIComponent(slug)}`).then(data => renderOffloadCost(data.cost), () => {});
    if (S.slug === slug) $("offloadState").textContent = stopped
      ? "Stopped" : "Ready";
  }
}

// The Deep permuter card's own search options, so a cloud search searches the way a local one would.
function offloadSearchOptions() {
  const checked = id => Boolean($(id)?.checked), number = id => {
    const value = Number($(id)?.value);
    return $(id)?.value !== "" && Number.isInteger(value) ? value : undefined;
  };
  const options = {all_repairs: checked("deepSweepAllRepairs"), rank_candidates: checked("deepSweepRankCandidates"),
    maximum_throughput: checked("deepSweepMaximum"), compiler_profiles: number("deepSweepProfiles"),
    threads_per_function: number("deepSweepFunctionThreads"), compile_slots: number("deepSweepCompileSlots")};
  return Object.fromEntries(Object.entries(options).filter(([, value]) => value !== undefined));
}

function offloadHours() {
  const value = $("offloadHours").value.trim();
  return value === "" ? null : Number(value);
}
