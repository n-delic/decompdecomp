"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ project */
const POLL_MS = 1000;  // the open project's live poll while things change: claims, attempts, events
const POLL_IDLE_MS = 5000;  // ... and once nothing has changed for a while (it slows down step by step)
const POLL_MAX_MS = 15000;  // the slowest it gets after errors or slow answers
const STREAM_SAFETY_MS = 15000;  // with /api/stream telling us what changed, a poll this often all the same
const STREAM_HELLO_MS = 8000;  // a stream that hasn't said hello by then (a webview buffering it): poll instead
const SLOW_POLL_MS = 2000;
const STATS_EVERY_MS = 8000;  // its numbers that change slowly (pace, cost)
const MAP_EVERY_MS = 20000;  // its whole map again, even when nothing said it changed
let projectLoad = null, projectLoadTimer = null;
function cancelProjectLoad() {
  projectLoad?.abort(); projectLoad = null;
  clearInterval(projectLoadTimer); projectLoadTimer = null;
}
function showProjectLoadError(slug, error, step, retry) {
  clearInterval(projectLoadTimer); projectLoadTimer = null;
  $("project").setAttribute("aria-busy", "false");
  $("projectLoadingText").textContent = `Could not load ${slug}: ${error.message}`;
  $("projectLoading").querySelector(".workbar").hidden = true;
  $("projectLoadError").hidden = false;
  $("projectLoadRecovery").textContent = error.connectionFailure
    ? "Wait for the app server to finish restarting, then choose Retry. If it stays unavailable, reopen the app."
    : "Choose Retry. If it fails again, include the error details below when reporting the problem.";
  $("projectLoadDiagnostic").textContent = [
    `Project: ${slug}`, `Failed step: ${step}`, error.request && `Request: ${error.request}`,
    error.status != null && `HTTP status: ${error.status}`, `Error: ${error.message}`,
    error.diagnostic && `Underlying error: ${error.diagnostic}`, `Time: ${new Date().toISOString()}`,
    $("projectLoadingDetail").textContent
  ].filter(Boolean).join("\n");
  $("projectRetry").hidden = false;
  $("projectRetry").onclick = retry;
}

async function openProject(slug, tab = "overview") {
  cancelProjectLoad();
  if (typeof resetVariantView === "function") resetVariantView(slug);
  const controller = projectLoad = typeof AbortController !== "undefined" ? new AbortController() : null;
  stopPolling();
  show("project");
  const gen = ++S.gen;
  $("projFacts").replaceChildren();
  S.ov = null; S.fnDetail = null; S.fn = null; S.tab = tab;
  $("codeCoveragePanel").hidden=true;
  $("project").setAttribute("data-loading", "");
  $("project").setAttribute("aria-busy", "true");
  $("projectLoading").hidden = false;
  $("projectLoadingText").textContent = `Loading ${(S.projects || []).find(p => p.slug === slug)?.name || slug}…`;
  $("projectRetry").hidden = true;
  $("projectLoadError").hidden = true;
  $("projectLoadDiagnostic").textContent = "";
  $("projectLoading").querySelector(".workbar").hidden = false;
  S.slug = slug; S.lastEvent = 0; S.lastAttempt = 0; S.seq = {}; S.scores = new Map(); S.flash = new Map(); S.sessions = []; S.claims = []; S.covered = false; S.roomSig = null;
  $("coverageAuditStop").hidden=true;
  $("missedFunctionsStop").hidden=true;
  $("missedFunctionsStatus").hidden=true;
  const missedLog=$("missedFunctionsLog");
  missedLog._workBar?.remove();missedLog._workBar=null;
  missedLog._workStatus?.remove();missedLog._workStatus=null;
  if (missedLog._errorBox) missedLog._errorBox.hidden=true;
  missedLog.textContent='';missedLog.hidden=true;$("missedFunctionsBtn").disabled=false;
  void discoverCoverageAudit(slug);
  void discoverMissedFunctions(slug);
  S.apFeed = null; S.stats = null; S.map = []; S.byName = new Map(); S.mapSig = null; resetMap();
  S.mapPending = false; S.liveVersions = {}; S.primed = false; S.openedAt = Date.now() / 1000;
  $("activity").innerHTML = ""; $("thoughts").innerHTML = ""; $("now").innerHTML = ""; S.logFor = null; renderLog();
  const expectedFunctions = (S.projects || []).find(p => p.slug === slug)?.functions;
  const startedAt = Date.now(), steps = {settings:!!S.st, summary:false, functions:false, view:false};
  let verification = null, statusPending = false;
  const paintLoading = () => {
    if (gen !== S.gen || $("projectLoading").hidden) return;
    const done = Object.values(steps).filter(Boolean).length;
    const pending = [!steps.settings && "reading app settings", !steps.summary && "reading project summary",
      !steps.functions && (expectedFunctions ? `loading ${Number(expectedFunctions).toLocaleString()} functions and map details` : "loading function list"), steps.summary && steps.functions && !steps.view && "drawing project view"].filter(Boolean);
    $("projectLoadBar").setAttribute("aria-valuenow", String(done));
    $("projectLoadFill").style.width = `${done * 25}%`;
    const checking = verification ? ` Saved files: ${verification.phase || "verification"}${verification.total ? ` (${verification.done || 0} / ${verification.total} functions checked)` : ""}.` : "";
    $("projectLoadingDetail").textContent = `${done} / 4 loading steps complete · ${pending.join("; ")} · ${Math.floor((Date.now()-startedAt)/1000)}s elapsed.${checking}`;
  };
  paintLoading();
  projectLoadTimer = setInterval(async () => {
    paintLoading();
    if (statusPending || gen !== S.gen) return;
    statusPending = true;
    try {
      const info = await api(`/api/project-loading?slug=${encodeURIComponent(slug)}`, {signal:controller?.signal});
      if (gen === S.gen) { verification = info.verification; paintLoading(); }
    } catch { /* Loading requests retain their own errors and retry controls. */ }
    finally { statusPending = false; }
  }, 1000);
  // Overview and function-map reads are independent. Do not serialize their latency.
  const mapRequest = api(`/api/map?slug=${slug}&quick=1`, {signal:controller?.signal}).then(data => { steps.functions = true; paintLoading(); return data; });
  mapRequest.catch(() => {});  // setup-only projects may not need this response
  try {
    const [ov] = await Promise.all([
      api(`/api/project?slug=${slug}&quick=1`, {signal:controller?.signal}).then(data => { steps.summary = true; paintLoading(); return data; }),
      S.st ? null : loadState().then(() => { steps.settings = true; paintLoading(); })]);
    if (gen !== S.gen) return;  // another project opened meanwhile
    S.ov = ov;
  } catch (e) {
    if (gen !== S.gen) return;
    showProjectLoadError(slug, e, "Reading project summary or app settings", () => openProject(slug, tab));
    return;
  }
  if (S.ov.missing) { renderMissingProject(S.ov); return; }
  document.querySelectorAll("#ptabs [data-ptab]").forEach((a) => { a.href = `#/p/${slug}/${a.dataset.ptab}`; });
  const fork = S.ov.kind === "fork";
  $("mapHint").textContent = fork ? "Every square is a function, grouped by source file. Click one to see it." : "Every square is a function, in ROM order. Click one to see it.";
  $("thAddr").textContent = fork ? "File" : "Address";
  groups.clear(); S.claimSig = "";
  L.q = ""; L.filter = "all"; L.scene = "all"; S.trace = null; L.limit = FUNCTION_ROWS; $("fnSearch").value = "";
  $("instrEdit").value = S.ov.instructions || "";
  renderClaimOrder(S.ov);
  renderRoutingExperiment(S.ov);
  renderHeader(S.ov);
  markNav();
  const setup = fork && !S.ov.ready;
  $("ptabs").hidden = setup;
  $("forkSetup").hidden = !setup;
  document.querySelectorAll("[data-pane]").forEach((p) => { p.hidden = true; });
  if (setup) { finishProjectLoading(gen); renderForkSetup(); return; }
  setTab(S.tab || tab);
  renderStats(S.ov);
  try { await refreshMap(true, mapRequest); }
  catch (e) {
    if (gen !== S.gen) return;
    showProjectLoadError(slug, e, "Loading functions and map details", () => openProject(slug, S.tab));
    return;
  }
  if (gen !== S.gen) return;
  steps.view = true; paintLoading();
  finishProjectLoading(gen);
  // Paint saved rows before fetching history/SDK/other-project annotations.
  refreshMap(true).catch(() => { if (gen === S.gen) S.mapPending = true; });
  await poll();
  if (gen !== S.gen) return;  // (or its timers would poll the next project too)
  startLive();
  S.statsTimer = setInterval(loadStats, STATS_EVERY_MS);
  loadStats();
}

function finishProjectLoading(gen) {
  if (gen !== S.gen) return;
  clearInterval(projectLoadTimer); projectLoadTimer = null;
  $("project").removeAttribute("data-loading");
  $("project").setAttribute("aria-busy", "false");
  $("projectLoading").hidden = true;
  // data-loading hides the map's ancestors: only measure after removing it.
  if (S.tab === "overview" && S.map.length) layoutMap();
}

function stopPolling() {
  if (S.timer) clearTimeout(S.timer);
  if (S.statsTimer) clearInterval(S.statsTimer);
  S.timer = null; S.statsTimer = null;
  LIVEFEED.gen = -1; LIVEFEED.wanted = null;
  closeStream();
}

/* The live feed's schedule. With /api/stream open the server says which sections moved and the page asks for only
   those (and polls every STREAM_SAFETY_MS all the same). Without it (no EventSource, a webview that buffers the stream,
   a proxy): polls, every POLL_MS while something changes, slowing to POLL_IDLE_MS when nothing does and further after
   errors or slow answers. A change the user makes asks at once (base.js api). */
const LIVEFEED = { gen: -1, delay: POLL_MS, wanted: null, stream: null, streaming: false, streamFails: 0, noStream: false, hello: null };
const LIVE_SECTIONS = ["feed", "claims", "overview", "sessions"];
function startLive() {
  LIVEFEED.gen = S.gen; LIVEFEED.delay = POLL_MS; LIVEFEED.wanted = null;
  openStream();
  scheduleLive(POLL_MS);
}
function scheduleLive(ms) {
  if (S.timer) clearTimeout(S.timer);
  S.timer = LIVEFEED.gen === S.gen ? setTimeout(() => liveTick(), ms) : null;
}
async function liveTick(only) {
  const gen = S.gen;
  if (LIVEFEED.gen !== gen || !S.slug) return;
  if (pollingGen === gen) { livePollSoon(only); return; }  // (one in flight: it asks again when it ends)
  const started = Date.now();
  const result = await poll(only);
  if (LIVEFEED.gen !== gen || gen !== S.gen) return;
  const took = Date.now() - started;
  if (!result) LIVEFEED.delay = POLL_IDLE_MS;  // hidden or offline: nothing was asked
  else if (!result.ok) LIVEFEED.delay = Math.min(POLL_MAX_MS, Math.max(2 * LIVEFEED.delay, 2000));
  else if (result.news) LIVEFEED.delay = POLL_MS;
  else LIVEFEED.delay = Math.min(POLL_IDLE_MS, Math.round(LIVEFEED.delay * 1.5));
  if (took > SLOW_POLL_MS) LIVEFEED.delay = Math.max(LIVEFEED.delay, Math.min(POLL_MAX_MS, took));
  if (LIVEFEED.wanted) {
    const wanted = LIVEFEED.wanted; LIVEFEED.wanted = null;
    return liveTick(wanted === "all" ? undefined : [...wanted]);
  }
  scheduleLive(LIVEFEED.streaming && result?.ok ? STREAM_SAFETY_MS : LIVEFEED.delay);
}
/* Ask for the live feed now: `only` the sections named (the stream's news), or everything. */
function livePollSoon(only) {
  if (LIVEFEED.gen !== S.gen || !S.slug) return;
  if (pollingGen === S.gen) {
    if (!only || LIVEFEED.wanted === "all") LIVEFEED.wanted = "all";
    else { LIVEFEED.wanted ||= new Set(); only.forEach((x) => LIVEFEED.wanted.add(x)); }
    return;
  }
  if (S.timer) clearTimeout(S.timer);
  S.timer = null;
  liveTick(only);
}
function closeStream() {
  clearTimeout(LIVEFEED.hello); LIVEFEED.hello = null;
  if (LIVEFEED.stream) { try { LIVEFEED.stream.close(); } catch { /* already closed */ } }
  LIVEFEED.stream = null; LIVEFEED.streaming = false;
}
function openStream() {
  closeStream();
  if (LIVEFEED.noStream || typeof EventSource !== "function" || document.hidden || window.decompIsOffline?.() || !S.slug) return;
  const gen = S.gen;
  let es;
  try { es = new EventSource(`/api/stream?slug=${encodeURIComponent(S.slug)}`); } catch { LIVEFEED.noStream = true; return; }
  LIVEFEED.stream = es;
  const giveUp = () => {
    if (LIVEFEED.stream !== es) return;
    closeStream();
    if (++LIVEFEED.streamFails >= 3) LIVEFEED.noStream = true;  // this page polls from now on
    else setTimeout(() => { if (LIVEFEED.gen === gen && !LIVEFEED.stream) openStream(); }, STREAM_SAFETY_MS * 2);
    if (LIVEFEED.gen === gen && pollingGen !== gen) scheduleLive(POLL_MS);
  };
  LIVEFEED.hello = setTimeout(giveUp, STREAM_HELLO_MS);
  es.addEventListener("hello", () => {
    if (LIVEFEED.stream !== es) return;
    clearTimeout(LIVEFEED.hello); LIVEFEED.hello = null;
    LIVEFEED.streaming = true; LIVEFEED.streamFails = 0;
    livePollSoon();  // (what changed while it connected)
  });
  es.addEventListener("changed", (e) => {
    if (LIVEFEED.stream !== es || gen !== S.gen) return;
    let news = {};
    try { news = JSON.parse(e.data); } catch { /* a malformed message: ask for everything */ }
    const moved = Array.isArray(news.sections) ? news.sections : LIVE_SECTIONS;
    // claims carry each function's best and tries, which a new attempt moves too
    const only = LIVE_SECTIONS.filter((x) => moved.includes(x) || (x === "claims" && moved.includes("feed")));
    if (only.length) livePollSoon(only);
  });
  es.addEventListener("gone", giveUp);
  es.onerror = () => {
    if (LIVEFEED.stream !== es) return;
    // EventSource reconnects by itself (the server ends each stream after a few minutes); until it says hello
    // again, poll. A stream that keeps failing is given up for this page.
    LIVEFEED.streaming = false;
    if (es.readyState === 2) { giveUp(); return; }
    if (!LIVEFEED.hello) LIVEFEED.hello = setTimeout(giveUp, STREAM_HELLO_MS);
    if (LIVEFEED.gen === gen && pollingGen !== gen) scheduleLive(Math.min(LIVEFEED.delay, POLL_MS * 2));
  };
}
document.addEventListener("visibilitychange", () => {
  if (LIVEFEED.gen !== S.gen || !S.slug) return;
  if (document.hidden) { closeStream(); return; }  // (minimised: nobody sees it, and nothing is sent)
  openStream();
  livePollSoon();
});


/* The project's folder was deleted: show why instead of a page whose polls and maps need it, with the way to remove
   its database records (the only thing left). */
function renderMissingProject(ov) {
  renderHeader(ov);
  markNav();
  $("ptabs").hidden = true;
  $("forkSetup").hidden = true;
  $("phStart").hidden = $("phExport").hidden = $("phTogether").hidden = true;
  document.querySelectorAll("[data-pane]").forEach((p) => { p.hidden = true; });
  const notice = $("compilerNotice");
  notice.hidden = false;
  notice.className = "notice bad";
  setHtml(notice, `<span><b>This project's folder is missing.</b> ${esc(ov.missing)}</span><span class="grow"></span><button class="primary small-btn" id="missingRemove" type="button">Remove project…</button>`);
  $("missingRemove").onclick = () => removeMissingProject(ov);
}

function setTab(tab) {
  if(tab!=='rom' && typeof stopRomAssetBrowser==='function')stopRomAssetBrowser();
  if (!TABS.includes(tab)) tab = "overview";
  S.tab = tab;
  document.querySelectorAll("#ptabs [data-ptab]").forEach((a) => {
    a.classList.toggle("on", a.dataset.ptab === tab);
    if (a.dataset.ptab === tab) a.setAttribute("aria-current", "page"); else a.removeAttribute("aria-current");
  });
  if (S.ov && S.ov.kind === "fork" && !S.ov.ready) return;
  document.querySelectorAll("[data-pane]").forEach((p) => { p.hidden = p.dataset.pane !== tab; });
  if (tab === "overview") { if (S.map.length) layoutMap(); renderOverview(); if (typeof showMapKind === "function") showMapKind(); }
  if (tab === "functions") renderList();
  if (tab === "globals") loadGlobals(S.slug);
  if (tab === "rom") loadRomExplorer();
  if (tab === "porting" && typeof loadPortReadiness === "function") loadPortReadiness();
  if (tab === "agents") {
    renderPolishChecklist(S.slug, S.ov?.kind === "fork");
    renderSessions(S.sessions);
    renderLog();
    loadStats();
  }
  if (tab === "matching") { renderDeepSweep(); renderOffload(); renderLocalMatchingSettings().catch(() => {}); }
  if (tab === "settings") { renderProjectSettings(); renderPublicProgress().catch(error => toast(esc(error.message), "err")); }
  if (tab === "variants") loadVariants(S.slug);
  if ((tab === "overview" || tab === "functions") && S.primed &&
      (S.mapPending || Date.now() - S.lastMapFetch > MAP_EVERY_MS)) {
    refreshMap(!!S.mapPending).catch(() => {});
  }
}
document.querySelectorAll("[data-goto]").forEach((a) => {
  a.onclick = (e) => {
    e.preventDefault();
    if (a.dataset.filter) { L.filter = a.dataset.filter; L.limit = FUNCTION_ROWS; }
    location.hash = `#/p/${S.slug}/${a.dataset.goto}`;
  };
});

/* The whole map only when something changed (`force`: a rename or a split, which the signature can't see). */
async function refreshMap(force = true, prefetched = null) {
  const slug = S.slug, gen = S.gen;
  const request = S.mapRequestToken = (S.mapRequestToken || 0) + 1;
  const data = await (prefetched || api(`/api/map?slug=${slug}${!force && S.mapSig ? `&since=${encodeURIComponent(S.mapSig)}&delta=1` : ""}`));
  if (slug !== S.slug || gen !== S.gen || request !== S.mapRequestToken) return;
  S.lastMapFetch = Date.now();
  if (data.same) return;
  if (data.delta) {
    if (data.base !== S.mapSig) return refreshMap(true);
    for (const [index, row] of data.delta) {
      const f = S.map[index];
      if (!f) return refreshMap(true);
      data.keys.forEach((key, i) => { f[key] = row[i]; });
      mapChanged(index);
    }
    S.mapSig = data.sig;
    applyClaims(false, true);  // (the changed rows came with the server's statuses)
    if (S.tab === "overview") drawMap();
    renderList(); renderProgress(); renderOverview();
    return;
  }
  S.mapSig = data.sig;
  const was = new Map(S.map.map((f) => [f.vram, f]));  // its compiler colours until loadMapColumns brings new ones
  S.map = data.rows.map((r) => {
    const f = {}; data.keys.forEach((k, i) => { f[k] = r[i]; });
    const old = f.vram != null && was.get(f.vram);
    if (old && old.cc) { f.cc = old.cc; f.ccx = old.ccx; }
    return f;
  });
  S.byName = new Map(S.map.map((f, i) => [f.name, i]));
  S.map.forEach((f, i) => { f.i = i; });
  baseDirty = true;
  renderMapView();
  $("fnTabCount").textContent = S.map.length.toLocaleString();
  // Initial rows arrive under the loading cover; finishProjectLoading performs
  // their first layout once the panel has a measurable width.
  if (S.tab === "overview" && !prefetched) layoutMap(); else applyClaims(false);
  renderList();
  renderProgress();
  renderOverview();
  if (S.mapView === "compiler" && S.ov && S.ov.kind !== "fork") loadMapColumns(slug);
}

/* A poll belongs to the opening of the project it was made for (S.gen). With one flag for all of them, the left
   project's slow poll (agents at work on two games) kept the new project's first poll from running; its next poll
   then fetched the last 60 events with nothing seen yet and toasted each as new. News is the notification centre's
   now (sidebar.js), for every project at once: a project's poll only redraws the project, and flashes its fresh
   matches on the map. */
let pollingGen = -1;
/* `only`: the sections to ask for (feed, claims, overview, sessions; the stream's news), or all of them. Answers
   {ok, news} (whether anything came that wasn't there before), or nothing when it didn't ask. */
async function poll(only) {
  if (pollingGen === S.gen || !S.slug || ((document.hidden || window.decompIsOffline?.()) && S.primed)) return;  // (minimised: nobody sees it)
  const gen = pollingGen = S.gen, slug = S.slug, first = !S.primed;
  const sections = first || !Array.isArray(only) ? "" : `&only=${only.join(",")}`;
  try {
    const live = await api(`/api/live?slug=${slug}&e=${S.lastEvent}&a=${S.lastAttempt}&s=${encodeURIComponent(JSON.stringify(S.seq))}&compact=1&v=${encodeURIComponent(JSON.stringify(S.liveVersions || {}))}${sections}`);
    if (gen !== S.gen) return;
    const changed = {overview: !!live.overview, claims: !!live.claims, sessions: !!live.sessions};
    S.liveVersions = {...(S.liveVersions || {}), ...(live.versions || {})};
    live.events = live.events || []; live.attempts = live.attempts || [];
    live.overview = live.overview || S.ov;
    live.claims = live.claims || S.claims;
    live.sessions = live.sessions || S.sessions;
    S.ov = live.overview;
    let mapDirty = false;
    for (const ev of live.events) {
      S.lastEvent = Math.max(S.lastEvent, ev.id);
      // (the first poll brings the last events from before the page opened: the map it just loaded has them)
      if (!first && ["match", "split", "rename", "compiler", "reopen", "not_c", "reimport", "analysis", "readable"].includes(ev.kind)) mapDirty = true;
      // (most changes come as a delta against the map the page has; a new layout as the whole map)
      if (!first && ["split", "reimport"].includes(ev.kind)) S.mapForce = true;
      if (ev.kind === "match" && !first && ev.created_at >= S.openedAt) S.flash.set(ev.detail, performance.now());
    }
    for (const at of live.attempts) {
      S.lastAttempt = Math.max(S.lastAttempt, at.id);
      if (!S.scores.has(at.function)) S.scores.set(at.function, []);
      S.scores.get(at.function).push({ score: at.score, t: at.created_at, insns: at.n_insns });
    }
    S.primed = true;
    if (!first) applyAttempts(live.attempts);
    addActivity(live.events, live.attempts, first);
    S.claims = live.claims;
    S.sessions = live.sessions;
    if (S.fnDetail && !$("drawer").hidden) renderFunctionFocusedAgents(S.fnDetail, slug);
    for (const s of live.sessions) {
      if (s.feed.length) S.seq[s.id] = Math.max(S.seq[s.id] || 0, s.feed[s.feed.length - 1].seq);  // (a late poll can't move it back)
    }
    addThoughts(live.sessions, first);
    if (S.tab === "agents" && (changed.sessions || changed.claims)) renderSessions(live.sessions);
    if (changed.claims || live.claims.some(c => c.best_score == null && !c.attempts)) renderNow(live.claims);
    if (changed.overview) renderStats(live.overview);
    const claimSig = live.claims.map((c) => c.name + "\u0000" + c.agent).join("\n");
    if (live.cut && !first) mapDirty = S.mapForce = true;  // (attempts it didn't send: the map's counts come again, whole: they don't move its signature)
    S.mapPending = S.mapPending || mapDirty;
    const mapVisible = S.tab === "overview" || S.tab === "functions";
    if (mapVisible && (S.mapPending || Date.now() - S.lastMapFetch > MAP_EVERY_MS)) {
      const force = !!S.mapForce;
      S.mapForce = false;
      await refreshMap(force || !S.mapSig);
      if (gen === S.gen) S.mapPending = false;
    }
    else {
      if (changed.claims || claimSig !== S.claimSig) applyClaims();
      if (S.tab === "functions" && (claimSig !== S.claimSig || live.attempts.length)) renderListSoon();
    }
    if (gen !== S.gen) return;
    S.claimSig = claimSig;
    if (S.fn && !$("drawer").hidden) {
      const touched = live.attempts.some((a) => a.function === S.fn) || live.events.some((e) => e.detail === S.fn);
      if (touched) refreshFn(false); else fnBadge();
    }
    return { ok: true, news: !!(live.events.length || live.attempts.length || changed.overview || changed.claims || changed.sessions) };
  } catch { /* the app is busy or restarting: the next poll tries again */
    return { ok: false };
  } finally {
    if (pollingGen === gen) pollingGen = -1;
  }
}

let statsLoading = null;
async function loadStats() {
  const slug = S.slug, gen = S.gen;
  // the overview's charts and the Agents tab's "N matched" per agent both come from these
  if (!S.slug || document.hidden || (S.tab !== "overview" && S.tab !== "agents")) return;
  if (statsLoading && statsLoading.slug === slug && statsLoading.gen === gen) return;
  const request = api(`/api/stats?slug=${slug}`);
  const loading = { slug, gen, request };
  statsLoading = loading;
  let stats;
  try { stats = await request; } catch { return; }
  finally { if (statsLoading === loading) statsLoading = null; }
  if (gen !== S.gen || slug !== S.slug) return;
  S.stats = stats;
  if (S.tab === "overview") renderOverview();
  else renderSessions(S.sessions || []);
}

/* Agents at work on this project: the helpers this app runs, plus outside agents (yours, the room's) with a claim. */
function workingAgents() {
  const running = S.sessions.filter((s) => ["starting", "working", "waiting"].includes(s.state));
  const own = new Set(S.sessions.map((s) => s.agent));
  const outside = [...new Set(S.claims.filter((c) => c.agent && !own.has(c.agent)
    && !APP_WORKERS.has(c.agent.replace(/^@/, ""))).map((c) => c.agent))];
  return { running, outside, n: running.length + outside.length };
}

/* A console (consoles/ in the app: its name, status, layout, compilers), by the id or an old id a project or the
   browser's look at a file names it with. */
function consoleOf(p) {
  const key = { gcwii: "gc", playstation: "ps2" }[p] || p;  // (a PlayStation disc not read yet: all are ROM consoles)
  return ((S.st && S.st.consoles) || []).find((c) => c.id === key || c.aliases.includes(key));
}
/* recommended | beta | "" for a platform key. */
function platformStatus(p) {
  const status = consoleOf(p)?.status;
  return status === "recommended" || status === "beta" ? status : "";
}
function markPlatforms() {
  const any = ((S.st && S.st.consoles) || []).length;
  document.querySelectorAll("#platRow [data-p]").forEach((s) => {
    const rec = platformStatus(s.dataset.p) === "recommended";
    s.classList.toggle("rec", rec);
    s.title = rec ? "Recommended: the most tested path to a full decomp you can port and mod" : "Beta";
    if (rec && !s.querySelector(".rec-mark")) s.insertAdjacentHTML("afterbegin", `<span class="rec-mark">★</span>`);
  });
  $("platLegend").hidden = !any;
}

// Routine autosave checks stay in the header; only a full rebuild needs a page banner.
let quietSyncDialog = null;
function renderQuietProgressSync(sync) {
  const indicator = $("progressSyncIndicator");
  indicator.hidden = !sync || !!sync.full_recheck;
  indicator.classList.toggle("paused", !!sync?.paused);
  const counted = sync && Number.isFinite(sync.total) && sync.total > 0;
  const summary = sync ? [sync.phase, counted ? `${sync.done} / ${sync.total} functions` : "", sync.function].filter(Boolean).join(" · ") : "Saved progress is up to date";
  indicator.title = `${summary}. Show saved-progress details`;
  indicator.setAttribute("aria-label", indicator.title);
  indicator.onclick = () => {
    const body = dialog("Saved progress", `<p class="small muted">Background checks keep saved work in sync with this project.</p>
      <p data-sync-phase role="status"></p><progress class="deep-sweep-bar" data-sync-bar aria-label="Saved progress verification"></progress>
      <p class="small muted" data-sync-function></p><button class="ghost small-btn" type="button" data-sync-pause>Pause verification</button><p class="err-msg" data-sync-error role="alert" hidden></p>`, 'saved-progress');
    quietSyncDialog = {body, slug:S.slug, sync, pending:false};
    body.querySelector('[data-sync-pause]').onclick = async () => {
      const detail = quietSyncDialog;
      if (!detail.sync || detail.pending) return;
      detail.pending = true;
      const button = body.querySelector('[data-sync-pause]');
      const errorBox = body.querySelector('[data-sync-error]');
      errorBox.hidden = true;
      button.disabled = true;
      try {
        await api('/api/verification', {method:'POST', body:{slug:detail.slug, paused:!detail.sync.paused}});
        if (S.slug === detail.slug) await refreshMap(true);
      } catch (error) {
        errorBox.textContent = error.message; errorBox.hidden = false;
      } finally { detail.pending = false; button.disabled = false; }
    };
    renderQuietProgressSync(sync);
  };
  const detail = quietSyncDialog;
  if (!detail?.body.isConnected || S.dialogKind !== "saved-progress") { quietSyncDialog = null; return; }
  const sameProject = detail.slug === S.slug;
  detail.sync = sameProject ? sync : null;
  detail.body.querySelector('[data-sync-phase]').textContent = sameProject ? summary : 'Select the original project to see its saved-progress details.';
  detail.body.querySelector('[data-sync-function]').textContent = sameProject && sync ? [sync.reason, `${sync.elapsed_seconds || 0}s elapsed`, sync.function].filter(Boolean).join(' · ') : '';
  const bar = detail.body.querySelector('[data-sync-bar]');
  bar.hidden = !detail.sync;
  if (counted && sameProject) { bar.max = sync.total; bar.value = sync.done; } else { bar.removeAttribute('value'); }
  const pause = detail.body.querySelector('[data-sync-pause]');
  pause.hidden = !detail.sync;
  pause.disabled = detail.pending;
  pause.textContent = sync?.paused ? 'Resume verification' : 'Pause verification';
}

function renderHeader(ov) {
  if (typeof renderVariantSelector === "function") renderVariantSelector(ov.slug);
  const sync = ov.progress_sync;
  $("progressSyncNotice").hidden = !sync?.full_recheck;
  renderQuietProgressSync(sync);
  if (sync) {
    $("progressSyncNotice").classList.toggle("paused", !!sync.paused);
    $("progressSyncReason").textContent = sync.reason || "Saved project files are being compared with this checkout before their matches can be confirmed.";
    const pause = $("progressSyncPause");
    pause.textContent = sync.paused ? "Resume verification" : "Pause verification";
    const syncSlug = S.slug;
    pause.onclick = async () => {
      pause.disabled = true;
      try { await api("/api/verification", {method:"POST",body:{slug:syncSlug,paused:!sync.paused}}); if (S.slug === syncSlug) await refreshMap(true); }
      catch (error) { toast(esc(error.message), "err"); }
      finally { pause.disabled = false; }
    };
    const counted = Number.isFinite(sync.total) && sync.total > 0;
    $("progressSyncText").textContent = `${sync.phase}${counted ? ` · ${sync.done.toLocaleString()} / ${sync.total.toLocaleString()} functions (${Math.floor(100 * sync.done / sync.total)}%)` : ""}`;
    $("progressSyncDetails").textContent = [sync.function ? `Checking ${sync.function}` : sync.message,
      `${sync.elapsed_seconds}s elapsed`, sync.paused ? "Time estimate paused" :
        Number.isFinite(sync.remaining_seconds) ? `About ${sync.remaining_seconds < 60 ? `${sync.remaining_seconds}s` : `${Math.ceil(sync.remaining_seconds / 60)} min`} remaining (estimate)` : "Estimating time remaining…", sync.matched != null ? `${sync.matched} matches confirmed · ${sync.lost} no longer match` : null,
      sync.idle_seconds >= 30 ? `No step completed for ${sync.idle_seconds}s; the current operation may still be running.` : null].filter(Boolean).join(" · ");
    const bar = $("progressSyncBar");
    bar.classList.toggle("determinate", counted);
    bar.firstElementChild.style.width = counted ? `${100 * sync.done / sync.total}%` : "";
    if (counted) {
      bar.setAttribute("aria-valuenow", sync.done);
      bar.setAttribute("aria-valuemax", sync.total);
    } else {
      bar.removeAttribute("aria-valuenow"); bar.removeAttribute("aria-valuemax");
    }
  }
  const fork = ov.kind === "fork";
  const chips = [`<span class="plat">${esc(ov.platform_name || "?")}</span>`];
  if (platformStatus(ov.platform) === "beta") chips.push(`<span class="chip-s beta" title="This platform works and needs more games tried on it: tell us how it goes">beta</span>`);
  if (ov.rom && ov.rom.game_code) chips.push(`<span class="chip-s mono">${esc(ov.rom.game_code)}</span>`);
  if (fork) chips.push(`<span class="chip-s">${ov.origin === "scratch" ? `from scratch · ${esc(ov.layout || "decomp")}` : "public decomp"}</span>`);
  else if (ov.rom && ov.rom.region) chips.push(`<span class="chip-s">${esc(ov.rom.region)}</span>`);
  const comp = fork ? ov.compiler_label || "" : ov.compiler.name; // (the server names it: forkengine's _compiler_label)
  if (comp) chips.push(`<span class="chip-s" title="${esc(fork ? "" : ov.compiler.flags.join(" "))}">${esc(comp)}</span>`);
  $("phChips").innerHTML = chips.join("");
  $("phTitle").textContent = ov.title;
  $("projectDetailsPending").hidden = !ov.overview_pending;
  const pct = codePct(ov);
  $("phPct").textContent = pctNum(pct);
  $("phBar").style.width = pct + "%";
  $("phSub").textContent = fork && !ov.ready ? "set up the project to start"
    : `${ov.matched.toLocaleString()} / ${cFunctions(ov).toLocaleString()} functions${ov.readable ? ` · ${readableText(ov)}` : ""}${linkedText(ov)} · ${plural(ov.attempts || 0, "compile")}${S.today ? ` · ${S.today} matched today` : ""}`;
  $("phSub").title = ov.readable ? "Readable: matched functions renamed, typed and commented by agents, and still matching byte for byte" : "";
  const w = workingAgents();
  $("phWorking").hidden = !w.n;
  $("phWorkingText").textContent = `${w.n} agent${w.n === 1 ? "" : "s"} working`;
  $("phStartText").textContent = w.running.length ? "Add agents" : "Start agents";
  $("phStart").hidden = $("phExport").hidden = fork && !ov.ready;
  const room = ov.room;
  const pill = $("phRoom");
  pill.hidden = !room;
  // a project nobody shares yet: one click opens a room (a git project once it's set up)
  $("phTogether").hidden = !!room || (S.ov.kind === "fork" && !S.ov.ready);
  if (room) {
    const members = room.members || [];
    const online = members.filter((m) => m.online).length;
    const [dot, text] = room.role === "host" ? [online ? "on" : "", `Sharing · ${online} online`] : ROOM_PILL[room.state](room);
    pill.classList.toggle("off", dot === "err");
    pill.innerHTML = `<span class="dot ${dot}"></span>${esc(text)}`;
  }
  renderRoomCover(room);
  const roomSig = room ? `${room.role}:${(room.members || []).map((m) => m.name).join(",")}` : "";
  if (roomSig !== S.roomSig) { S.roomSig = roomSig; retintFeed(); }
  $("gTabCount").textContent = ov.globals ? ov.globals.toLocaleString() : "";
  $("agTabCount").textContent = w.n || "";
}
// a guest's pill, by the room's state (collab.Link.status): [its dot, its words]
const ROOM_PILL = {
  waiting: () => ["work", "Waiting to be let in"],
  out: () => ["err", "Not in the room"],
  syncing: (r) => ["work", r.cached ? "Updating room" : "Getting the host's work"],
  connected: (r) => ["on", `In a room as ${r.member}`],
  offline: () => ["err", "Room offline"],
};

/* First joins wait for host data; restarts keep the last applied project usable during catch-up. */
function renderRoomCover(room) {
  const st = room && room.role === "guest" ? room.state : null;
  const cached = !!room?.cached;
  const notice = $("roomSyncNotice");
  notice.hidden = !(cached && (st === "syncing" || st === "offline"));
  $("roomSyncText").textContent = st === "offline"
    ? "Showing saved work. The host is unavailable; shared claims and submissions need a connection."
    : "Showing saved work while room updates load. You can browse and edit; shared claims and submissions still go through the host.";
  $("roomSyncBar").hidden = st !== "syncing";
  const on = st === "waiting" || st === "out" || (st === "syncing" && !cached);
  $("project").classList.toggle("covered", on);
  $("roomCover").hidden = !on;
  if (S.covered && !on) refreshMap();  // the room's matches came in under the cover
  S.covered = on;
  if (!on) return;
  const total = room.received + room.behind;
  $("roomCoverTitle").textContent = { waiting: "Waiting for the host to let you in", out: "You're not in this room",
    syncing: "Getting the host's work" }[st];
  $("roomCoverText").textContent = st === "waiting"
    ? `You asked to join as ${room.member}. This opens by itself once the host lets you in, and your agents start working with the room then.`
    : st === "out" ? `The host says: ${room.error}. Ask them for a new invite, or leave the room from its button above.`
    : room.error ? `Something went wrong with what the host sent: ${room.error}. Trying again…`
    : total ? `${room.received.toLocaleString()} of ${total.toLocaleString()} updates` : "What the room has done so far: matches, names and notes.";
  $("roomCoverSpin").hidden = st === "out";
  $("roomCoverBar").parentElement.hidden = !(st === "syncing" && total);
  $("roomCoverBar").style.width = total ? `${(100 * room.received) / total}%` : "0";
}
$("phWorking").onclick = () => { location.hash = `#/p/${S.slug}/agents`; };
$("phRoom").onclick = $("phTogether").onclick = () => openTeam();
$("phExport").onclick = () => openExport();

/* Decompile together, from the header: "Decompile together" while nobody shares the game, the room's pill once it's
   shared. One panel with every option, kept up to date while it's open (it was a dialog with some of them and a Team
   tab with all of them, and nobody knew which to use). */
let teamTimer = null;
const TEAM_HOST_EVERY_MS = 5000, TEAM_GUEST_EVERY_MS = 4000;
const ROOM_PORT = 6481;  // the port a room shared at your own address listens on, unless you pick another
function openTeam() {
  const box = dialog("Decompile together", `${teamJoinHtml()}<p class="muted">Looking at this computer's network…</p>`, "team");
  wireTeamJoin(box);
  renderTeam(box);
}
const teamOpen = () => S.dialogKind === "team" && !$("dialog").hidden && !!S.slug;

$("phFolder").onclick = () => openFolder();

/* Forks: how much of the game is built from linked C (decomp.dev's "linked"), next to what matches. */
function linkedText(ov) {
  const p = ov.kind === "fork" && ov.measures ? ov.measures.complete_code_percent : null;
  return p == null ? "" : ` · ${pctNum(Number(p))}% linked`;
}

function renderStats(ov) {
  renderHeader(ov);
  // the sidebar's line for this project follows the header now, not 5 s later (they disagreed after each match)
  const mine = (S.projects || []).find((p) => p.slug === ov.slug);
  if (mine && (mine.matched_bytes !== ov.matched_bytes || mine.bytes !== ov.bytes || mine.set_aside_bytes !== ov.set_aside_bytes)) {
    Object.assign(mine, { matched_bytes: ov.matched_bytes, bytes: ov.bytes, set_aside: ov.set_aside, set_aside_bytes: ov.set_aside_bytes });
    renderNav();
  }
  const pct = codePct(ov);
  $("pct").textContent = pctNum(pct);
  $("pctSub").textContent = (ov.bytes ? `${bytes(ov.matched_bytes)} of ${bytes(codeBytes(ov))}` : "") + linkedText(ov) + (S.today ? ` · ${S.today} matched today` : "");
  if (ov.status_breakdown?.total_bytes) {
    const b=ov.status_breakdown;
    $("pctSub").textContent += ` · ${pctNum(100*b.exact_c_bytes/b.total_bytes)}% of detected code bytes in C (including assembly in the total)`;
  }
  $("fnCount").textContent = `${ov.matched.toLocaleString()} / ${cFunctions(ov).toLocaleString()}`;
  renderCodeCoverage(ov);
  const coverageNotes = ov.coverage_notes || [];
  $("coverageNotice").hidden = !coverageNotes.length;
  $("coverageNotice").textContent = coverageNotes.join(" ");
  const populations = ov.progress_populations || [];
  const coverage = $("progressPopulations");
  coverage.hidden = !populations.length;
  if (populations.length) setHtml(coverage, `
    <header class="panel-head"><h2>Code coverage by image</h2></header>
    <p class="muted small image-coverage-note">Known function code, weighted by bytes; data and unidentified regions are excluded.
      Image entries are read-only: update their C through the project’s build pipeline, then Check again.</p>
    <div class="image-coverage-table"><table><thead><tr><th>Image</th><th>Matching functions</th><th>Matching code</th></tr></thead>
    <tbody>${populations.map(p => `<tr><td>${esc(p.name)}</td><td>${p.matched_functions.toLocaleString()} / ${p.total_functions.toLocaleString()}</td>
      <td>${pctNum(p.matched_code_percent)}% · ${bytes(p.matched_code)} / ${bytes(p.total_code)}</td></tr>`).join("")}</tbody></table></div>`);
  renderAutopilot(ov);
  renderSteering(ov);
  if (exportOpen()) renderSource(ov);
  renderCompilerNotice(ov);
  renderCompilerLine(ov);
  renderAgentsKpi(ov);
  renderNext(ov);
}

function renderCompilerNotice(ov) {
  const n = $("compilerNotice");
  if (n._working) return;
  const unc = ov.kind === "fork" && ov.ready ? ov.uncovered : null;
  if (unc && unc.functions) {
    n.hidden = false;
    n.className = "notice";
    setHtml(n, `<span><b>${unc.functions.toLocaleString()} functions</b> are in code no source file covers yet, so agents can't decompile them. decompdecomp can give each stretch of code a file (checked against the game's checksum, committed to git).</span><span class="grow"></span><button class="primary small-btn" id="startFiles" type="button">Give them source files</button><div class="job-feedback"><pre class="joblog" id="startFilesLog" hidden></pre></div>`);
    $("startFiles").onclick = async () => {
      n._working = true;
      const log = $("startFilesLog");
      const button = $("startFiles"), label = button.textContent;
      button.textContent = "Splitting the game…";
      showJobError(log, "");
      const finish = beginWork(log, "Giving code source files", [button], "Source files created.");
      try {
        const { job } = await api("/api/fork/start-files", { method: "POST", body: { slug: S.slug } });
        const res = await followJob(job, log);
        toast(`${(res && res.functions || 0).toLocaleString()} more functions can be decompiled now.`, "match");
        await refreshMap();
      } catch (e) { showJobError(log, e.message); } finally { finish(); button.textContent = label; n._working = false; }
    };
    return;
  }
  n._html = null;
  // the console's other compilers too, until the project has matches: the compiler test tries every one installed
  const missing = ov.compiler.missing || [];
  // libultra code library detection named, which only libultra's own source (a proprietary pack) sets aside:
  // required like the compiler, so agents and deep passes don't spend budgets on SDK code (sdk_assembly.ultralib_needed)
  const pack = ov.library_pack;
  if (ov.kind !== "fork" && pack && ov.compiler.installed && (!missing.length || ov.matched)) {
    n.hidden = false; n.className = "notice";
    const shown = (pack.examples || []).map((x) => `<code>${esc(x)}</code>`).join(", ");
    n.innerHTML = `<span>${plural(pack.functions, "function")} of this game ${pack.functions > 1 ? "are" : "is"} libultra's own code (${shown}${pack.functions > (pack.examples || []).length ? ", …" : ""}). They're set aside as SDK library code once <b>${esc(pack.name)}</b> is installed; until then they stay open work.${pack.proprietary ? " It's proprietary software (SGI's and Nintendo's C): install it only if you accept that." : ""}</span><span class="grow"></span><button class="primary small-btn" id="tcInstall" type="button">Install…</button>`;
    $("tcInstall").onclick = () => installToolchain(pack.id, pack.proprietary);
    return;
  }
  if (ov.kind === "fork" || (ov.compiler.installed && (!missing.length || ov.matched))) { n.hidden = true; return; }
  n.hidden = false;
  // #118: the project came from another tool and names a compiler decompdecomp doesn't have: it opens, and says so
  // here instead of pretending the compiler has no build for this computer
  if (ov.compiler.known === false) {
    n.className = "notice bad";
    setHtml(n, `<span><b>${esc(ov.compiler.name)}</b> isn't a compiler decompdecomp has (this project was made with another tool). Pick one in this project's Settings.</span>`);
    return;
  }
  if (!ov.compiler.supported) {
    n.className = "notice bad";
    n.innerHTML = ov.compiler.why
      ? `<span><b>${esc(ov.compiler.name)}</b> has no build for this computer: ${esc(ov.compiler.why)}.</span>`
      : `<span><b>${esc(ov.compiler.name)}</b> has no build for this computer yet. Pick another compiler in this project's Settings.</span>`;
    return;
  }
  n.className = "notice";
  if (missing.length) {
    const owned = missing.filter((c) => c.proprietary).map((c) => c.name);
    const lead = ov.compiler.installed ? `${plural(missing.length, `${ov.platform_short} compiler`)} ${missing.length > 1 ? "aren't" : "isn't"} installed`
      : `<b>${esc(ov.compiler.name)}</b> isn't installed yet`;
    n.innerHTML = `<span>${lead}. Install all of them and decompdecomp tests which one built this game.${owned.length ? ` ${esc(owned.join(", "))} ${owned.length > 1 ? "are" : "is"} proprietary software (recompiled by the decomp community): install only if you accept that.` : ""}</span><span class="grow"></span><button class="primary small-btn" id="tcInstall" type="button">Install all…</button>`;
    $("tcInstall").onclick = () => installAllCompilers(owned);
    return;
  }
  n.innerHTML = ov.compiler.proprietary
    ? `<span><b>${esc(ov.compiler.name)}</b> isn't installed. It's proprietary software (recompiled by the decomp community); install it only if you accept that.</span><span class="grow"></span><button class="primary small-btn" id="tcInstall" type="button">Install…</button>`
    : `<span><b>${esc(ov.compiler.name)}</b> isn't installed yet.</span><span class="grow"></span><button class="primary small-btn" id="tcInstall" type="button">Install now</button>`;
  $("tcInstall").onclick = () => installToolchain(ov.compiler.toolchain, ov.compiler.proprietary);
}

function fnCounts() {
  const c = { matched: 0, working: 0, tried: 0, open: 0, sdk: 0, asm: 0, boundary: 0 };
  for (const f of S.map) c[fnState(f)]++;
  return c;
}

// Deep searches use separate identities for each function and parallel lane.
function overviewContributor(name) {
  return /^permuter-[0-9]+(?:-lane-[0-9]+)?$/.test(name) ? "deep-permuter" : name;
}

/* The overview's numbers: function states, pace, who matched what, recent matches. */
function renderOverview() {
  if (!S.ov || S.tab !== "overview") return;
  const c = fnCounts(), total = Math.max(1, S.map.length);
  const seg = (k, cls) => (c[k] ? `<i class="${cls}" data-w="${(100 * c[k]) / total}" title="${c[k]} ${k === "open" ? "to do" : k === "sdk" ? "SDK library code" : k}"></i>` : "");
  $("fnStack").innerHTML = seg("matched", "s-match") + seg("sdk", "s-sdk") + seg("working", "s-work") + seg("tried", "s-tried") + seg("asm", "s-asm") + seg("boundary", "s-work") + seg("open", "s-open");
  setWidths($("fnStack"));
  const togo = cFunctions(S.ov) - S.ov.matched;
  $("fnSub").textContent = `${togo.toLocaleString()} to go${c.tried ? ` · ${c.tried.toLocaleString()} tried` : ""}${c.working ? ` · ${c.working} in progress` : ""}${c.sdk ? ` · ${c.sdk} SDK library code` : ""}${c.asm ? ` · ${c.asm} set aside (no C makes them)` : ""}${S.ov.readable ? ` · ${readableText(S.ov)} (renamed, typed and commented, still matching)` : ""}${S.ov.left_out ? ` · ${plural(S.ov.left_out, "function")} left out: library code (see Settings)` : ""}`;
  if (S.ov.status_breakdown) {
    const b=S.ov.status_breakdown;
    $("fnSub").textContent = `${b.exact_c.toLocaleString()} exact C · ${b.verified_source_assembly.toLocaleString()} verified source assembly · ${(b.verified_sdk_assembly || 0).toLocaleString()} verified SDK assembly · ${b.other_assembly.toLocaleString()} other set-aside entries · ${b.open.toLocaleString()} open${c.boundary ? ` · ${c.boundary} require boundary review (included in saved counts)` : ""}${c.working ? ` · ${c.working} working` : ""}${S.ov.readable ? ` · ${readableText(S.ov)}` : ""}`;
    $("fnSub").title="Verified source assembly is checked against supplied local source. Other assembly includes unverified fallbacks. Zero open functions does not mean 100% C.";
  }

  const st = S.stats;
  if (st) {
    const ph = st.matches_per_hour, max = Math.max(1, ...ph);
    const last3 = ph.slice(-3).reduce((a, b) => a + b, 0) / 3;
    // an estimate needs a steady pace: a new project's autopilot burst (21 in its first hour) said "≈ 11 h to go" for
    // agents that hadn't started, and hours before the project existed counted as hours of no matches
    const steady = ph.slice(-3).every((n) => n > 0);
    $("paceNum").textContent = `${ph[23]}`;
    $("paceBars").innerHTML = ph.map((n, i) => `<rect x="${i * 10 + 1}" y="${28 - Math.max(n ? 3 : 1, (26 * n) / max)}" width="8" height="${Math.max(n ? 3 : 1, (26 * n) / max)}" rx="1.5" class="${n ? "on" : ""}"><title>${n} matched ${23 - i ? `${23 - i} h ago` : "this hour"}</title></rect>`).join("");
    $("paceSub").textContent = `matched in the last hour · ${plural(st.compiles_last_hour, "compile")}` + (steady && togo > 0 ? ` · ≈\u00a0${duration(togo / last3)} to go at this pace` : "");
    const contributors = new Map();
    for (const row of st.agents) {
      const agent = overviewContributor(row.agent);
      const totals = contributors.get(agent) || { agent, matched: 0, compiles: 0 };
      totals.matched += row.matched;
      totals.compiles += row.compiles;
      contributors.set(agent, totals);
    }
    const board = [...contributors.values()].sort((a, b) => b.matched - a.matched || b.compiles - a.compiles);
    $("board").innerHTML = board.length ? board.slice(0, 8).map((r) => `<li><span class="who">${esc(r.agent)}</span><span class="grow"></span>
        <span class="mono small">${r.matched ? `<b class="ok">${r.matched.toLocaleString()}</b> matched · ` : ""}${plural(r.compiles, "compile")}</span></li>`).join("")
      : `<li class="muted small">Nobody yet. Matches by agents, the autopilot and you show up here.</li>`;
  }
  const recent = S.map.filter((f) => f.status === "matched" && f.matched_at).sort((a, b) => b.matched_at - a.matched_at).slice(0, 8);
  $("recentMatches").innerHTML = recent.length ? recent.map((f) => `<li><span class="ok">✓</span>${fnLink(f.name)}<span class="grow"></span><span class="muted small">${esc(overviewContributor(f.matched_by || ""))} · ${esc(since(f.matched_at))}</span></li>`).join("")
    : `<li class="muted small">No matches yet.</li>`;
  $("recentMatches").querySelectorAll(".fn").forEach((x) => { x.onclick = () => openFn(x.dataset.fn); });
}

function renderAgentsKpi(ov) {
  const w = workingAgents();
  $("agNum").textContent = w.n;
  const names = [...w.running.map((s) => s.label), ...w.outside];
  $("agSub").textContent = names.length ? names.slice(0, 4).join(", ") + (names.length > 4 ? ` +${names.length - 4}` : "") : "none working right now";
  const sp = ov.spend, n = ov.helper_matches || 0, budget = S.st?.settings?.budget_usd || 0;
  $("spendSub").textContent = sp && sp.usd ? `${money(sp.usd)} spent${n ? ` · ${money(sp.usd / n)} per match` : ""}${budget ? ` · budget ${money(budget)}` : ""}`
    : sp && sp.tokens ? `${(sp.tokens / 1000).toFixed(0)}k tokens used` : budget ? `budget ${money(budget)}` : "";
}

/* The compiler, as one line: which one builds the game, how many parts another one does, and whether a change waits
   for the user. Everything else about it is one click in (Settings → Compiler). */
function renderCompilerLine(ov) {
  const box = $("compilerLine");
  box.hidden = !(ov.compilers || []).length;  // a fork's build sets its compilers, unless its files each have one (DS)
  if (box.hidden) return;
  const parts = (ov.compiler_ranges || []).length, waiting = compilerSuggestions(ov).length;
  setHtml(box, `<span class="al-label">Compiler</span><span class="al-text">Built with <b>${esc(ov.compiler.name)}</b>${parts ? `; ${plural(parts, "part")} with another compiler` : ""}.${
    waiting ? ` <b class="al-wait">${plural(waiting, "change")} waiting for you.</b>` : ""}</span><a class="link small" href="#/p/${esc(S.slug)}/settings">${waiting ? "Look at it" : "Details"}</a>`);
}
/* An agent's (or the survey's) "this part was built with another compiler": the compiler panel's, not the Agents
   view's (a suggestion without a compiler stays there). */
const compilerSuggestions = (ov) => (ov.suggestions || []).filter((s) => s.toolchain);

/* What waits for the user's decision, as the Agents view's "Waiting for you" and the compiler panel count it:
   changes agents proposed, function-end reports, suggestions, and compiler changes. `agents` is how many of them
   are in the Agents view (the rest are the compiler's, in Settings). */
function waitingForYou(ov) {
  const counts = [[ov.proposals || 0, "proposed change"], [(ov.boundaries || []).length, "function-end report"],
    [(ov.suggestions || []).filter((s) => !s.toolchain).length, "suggestion"], [compilerSuggestions(ov).length, "compiler change"]];
  const total = counts.reduce((sum, [n]) => sum + n, 0);
  return { total, agents: total - counts[3][0], parts: counts.filter(([n]) => n).map(([n, word]) => plural(n, word)) };
}

/* What to do next, so a first project is plug and play. */
function renderNext(ov) {
  const box = $("nextStep");
  const w = workingAgents();
  const done = ov.functions > 0 && ov.matched >= ov.functions;
  const compilerOk = ov.kind === "fork" || ov.compiler.installed;
  if (ov.code_coverage?.queue_empty) {
    box.hidden=false;
    setHtml(box, `<div class="next-text"><b>Detected queue resolved — coverage still needs review.</b><span class="muted small">Raw bytes and incomplete boundaries may contain undiscovered functions. Open <a href="#/p/${encodeURIComponent(S.slug)}/settings">Settings → Code coverage review</a>; exporting an identical game does not establish complete source recovery.</span></div>`);
    return;
  }
  if (done) {
    box.hidden = false;
    setHtml(box, `<div class="next-text"><b>Every function matches.</b><span class="muted small">Export the project: a source tree that rebuilds your game byte for byte.</span></div><button class="primary small-btn" id="nextExport" type="button">Export</button>`);
    $("nextExport").onclick = () => openExport();
    return;
  }
  // the project's build can't run on this computer (ForkEngine.preflight): agents don't start until it's fixed
  if (ov.build_problem) {
    box.hidden = false;
    setHtml(box, `<div class="next-text"><b>This project doesn't build on this computer</b><span class="muted small">${esc(ov.build_problem)}. decompdecomp ran its setup again and that didn't fix it, so agents won't start on it.</span></div>`);
    return;
  }
  if (ov.kind === "fork" && ov.ready && !ov.functions) {
    box.hidden = false;
    setHtml(box, `<div class="next-text"><b>Not measured yet</b><span class="muted small">objdiff compares every unit of the project with your game: it takes a moment.</span></div><button class="primary" id="nextMeasure" type="button">Measure now</button><div class="job-feedback"><pre class="joblog" id="nextMeasureLog" hidden></pre></div>`);
    $("nextMeasure").onclick = async () => {
      const log = $("nextMeasureLog");
      showJobError(log, "");
      const finish = beginWork(log, "Measuring project", [$("nextMeasure")], "Project measurement finished.");
      toast("Measuring the whole project with objdiff…");
      try { const { job } = await api("/api/fork/check", { method: "POST", body: { slug: S.slug } }); await followJob(job, log); toast("Measured.", "match"); await refreshMap(); }
      catch (e) { showJobError(log, e.message); } finally { finish(); }
    };
    return;
  }
  // What agents found and can't change themselves is listed at the foot of the Agents view and in Settings →
  // Compiler; once agents ran, nothing on the Overview said it was there. It comes before starting more agents.
  const waiting = waitingForYou(ov);
  if (waiting.total) {
    const where = waiting.agents ? "agents" : "settings";
    box.hidden = false;
    setHtml(box, `<div class="next-text"><b>${plural(waiting.total, "decision")} waiting for you</b><span class="muted small">${esc(waiting.parts.join(" · "))}. Agents found these and can't change them themselves; nothing changes until you decide.</span></div>
      <button class="primary small-btn" id="nextWaiting" type="button">Review</button>`);
    $("nextWaiting").onclick = () => {
      location.hash = `#/p/${S.slug}/${where}`;
      const panel = $(waiting.agents ? "suggestPanel" : "compilerWaiting");
      // after the route has shown the pane
      setTimeout(() => { if (panel && !panel.hidden) panel.scrollIntoView({ block: "start", behavior: "smooth" }); }, 100);
    };
    return;
  }
  if (w.n || !compilerOk || !S.st) { box.hidden = true; return; }
  const ap = ov.autopilot;
  const steps = [`<span class="ok">✓</span> ${ov.kind === "fork" ? "Project set up" : "Game analysed"}: ${plural(ov.functions, "function")}`];
  if (ap) steps.push(ap.state === "running" ? `<span class="spin-dot"></span> ${ap.phase === "queued" ? "Autopilot waiting for its turn" : "Autopilot trying machine drafts"}` : `<span class="ok">✓</span> Autopilot: ${ap.matched.toLocaleString()} free match${ap.matched === 1 ? "" : "es"}`);
  steps.push(`<span class="todo">○</span> Agents`, `<span class="todo">○</span> Export`);
  box.hidden = false;
  // the header's Start agents is the one place agents start from: this only points there
  setHtml(box, `<div class="next-text"><b>Next: start your agents</b><span class="steps-line">${steps.join("")}</span>
    <span class="muted small">AI agents decompile the rest: they work by themselves, each on a different function.</span></div>
    <button class="primary" id="nextGo" type="button">Choose your agents</button>`);
  $("nextGo").onclick = (e) => { e.stopPropagation(); showLaunch(); };
}
