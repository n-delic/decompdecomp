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
  if (data.job && offloadFollowing !== data.job) followOffload(slug, data.job);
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
