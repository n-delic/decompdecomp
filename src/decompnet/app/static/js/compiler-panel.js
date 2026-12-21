"use strict";  // each script is strict on its own (see base.js)
/* The compiler panel (profiles, ranges, suggestions, tests) and local source preparation. Split from steering.js;
   loaded after project-settings.js. */
/* ------------------------------------------------------------------ the compiler, as one answer
   "This game was built with X; these parts with another compiler." The app checks by itself (the judge's survey,
   each applied part against its neighbours: /api/compilermap starts them when they're old); the details are one
   click in, for whoever wants to look. It was a panel of Survey again, Check applied ranges, suggestions, range
   checks and auto-adjust side by side that nobody could explain, the owner and its author included. */
const COMPILER_ANSWER_EVERY_MS = 5000;  // while the app checks, the answer is asked again this often
const PART_STATE = {
  confirmed: ["checked", "its neighbours agree"],
  function_applied: ["function applied", "exact source and compiler settings saved for this function only"],
  quirk: ["doubtful", "its neighbours don't agree: it may be one function's quirk"],
  checking: ["being checked", "the app tries its neighbours with that compiler"],
  waiting: ["waiting", "agents try its neighbours when they take them"],
  "": ["not checked yet", ""],
};
async function loadCompilerProfileEvidence(slug) {
  const box = $("compilerProfileEvidence");
  if (!box) return;
  const request = {};
  box._request = request;
  if (box._slug !== slug) {
    box._slug = slug;
    box._items = null;
    setHtml(box, '<p class="small muted">Loading compiler profile evidence…</p>');
  }
  try {
    const {items} = await api(`/api/knowledge/profile?slug=${encodeURIComponent(slug)}`);
    if (S.slug !== slug || S.tab !== "settings" || box._request !== request) return;
    box._items = items;
    drawCompilerProfileEvidence();
  } catch (error) {
    if (S.slug === slug && box._request === request) {
      box._items = null;
      setHtml(box, `<p role="alert">${esc(error.message)}</p>`);
    }
  }
}
function drawCompilerProfileEvidence() {
  const box = $("compilerProfileEvidence");
  if (!box || box._slug !== S.slug || S.tab !== "settings" || !box._items) return;
  const items = box._items;
  const opened = new Set(Array.from(box.querySelectorAll('details[data-knowledge-example][open]'),
    el => el.dataset.knowledgeExample));
  setHtml(box, items.map(it => {
    const busy = knowledgePending.has(`${S.slug}/${it.id}`);
    const merge = items.length > 1 ? `<button type="button" class="ghost small-btn" data-profile-merge="${it.id}"${busy ? ' disabled' : ''}>Merge…</button>` : '';
    return `<div class="note">${saidHead("reported", it.models, it.t, true)}${saidText(it.text)}${knowledgeExamples(it)}
      ${merge}${busy ? '<span role="status">Merging…</span>' : ''}</div>`;
  }).join("") || '<p class="small muted">No compiler profile evidence has been moved here.</p>');
  for (const el of box.querySelectorAll('details[data-knowledge-example]')) {
    if (opened.has(el.dataset.knowledgeExample)) el.open = true;
  }
}
$("compilerProfileEvidence")?.addEventListener("click", event => {
  const link = event.target.closest(".fn[data-fn]");
  if (link) {
    openFn(link.dataset.fn);
    return;
  }
  const merge = event.target.closest("[data-profile-merge]");
  const box = $("compilerProfileEvidence");
  if (!merge || merge.disabled || box._slug !== S.slug) return;
  const target = box._items?.find(it => it.id === Number(merge.dataset.profileMerge));
  if (target) openKnowledgeMerge(target, box._items, S.slug, true);
});
const hexShort = (n) => "0x" + n.toString(16).toUpperCase();
async function loadCompilerAnswer() {
  clearTimeout(S.answerTimer);
  // only for the open project's Settings: while a part was being checked, the timer asked again after the project
  // was left, with no slug ("no project 'null' here" in the panel)
  const slug = S.slug;
  if (!slug || S.tab !== "settings") return;
  let a;
  try { a = await api(`/api/compilermap?slug=${encodeURIComponent(slug)}`); } catch (e) {
    if (slug === S.slug) $("compilerAnswer").textContent = e.message;
    return;
  }
  if (slug !== S.slug || S.tab !== "settings") return;
  renderCompilerAnswer(a);
  loadCompilerProfileEvidence(slug);
  if (S.ov?.kind !== "fork") loadCompilerOutliers(slug);
  if (!compilerRecheckJob && S.ov?.kind !== "fork") loadCompilerRecheck();
  if (a.checking) S.answerTimer = setTimeout(loadCompilerAnswer, COMPILER_ANSWER_EVERY_MS);
}

$("compilerAnswer").addEventListener("click", e => {
  const fn = e.target.closest("[data-compiler-function]");
  if (fn) openFn(fn.dataset.compilerFunction);
});
// The count of functions a cleanup left where they were opens each one with its reason (assembly set aside, not
// matched yet, no saved C, an overlay twin at its address, or claimed), instead of one vague total.
function cleanupSkippedButton(out) {
  const rows = out.skipped_functions || [];
  const label = `${(out.skipped || 0).toLocaleString()} ${out.skipped === 1 ? "function" : "functions"}`;
  if (!rows.length) return label;
  const button = document.createElement("button");
  button.type = "button"; button.className = "ghost small-btn"; button.textContent = label;
  button.title = "Show each function that stayed on its profile, and why";
  button.onclick = () => openPortTable(`${rows.length.toLocaleString()} functions that stayed on their compiler profile`,
    "The cleanup can only move a match it can recompile and judge on its own. These could not be tried; a profile that holds one of them stays.",
    rows, [
      {label: "Function", get: (r) => r.function},
      {label: "Status", get: (r) => r.status},
      {label: "Profile", get: (r) => r.profile},
      {label: "Reason", get: (r) => r.reason}]);
  return button;
}
$("compilerCleanupGo").onclick = async () => {
  const slug = S.slug, button = $("compilerCleanupGo"), log = $("compilerCleanupLog"), result = $("compilerCleanupResult");
  const shrink = Boolean($("compilerCleanupShrink")?.checked);
  const repair = Boolean($("compilerCleanupRepair")?.checked);
  result.textContent = "";
  const finish = beginWork(log, "Looking for the fewest compiler profiles", [button], "Compiler cleanup finished.");
  try {
    const {job} = await api("/api/compiler/cleanup", {method:"POST", body:{slug, shrink, repair}});
    const out = await followJob(job, log);
    if (S.slug !== slug) return;
    const repairedText = out.repaired ? ` (${out.repaired} via local repair)` : "";
    const overridesText = out.overrides_before != null ? ` · ${out.overrides_before} → ${out.overrides_after} overrides` : "";
    result.textContent = `${out.changed.length} functions moved${repairedText} · ${out.profiles_before} → ${out.profiles_after} used profiles · ${out.ranges_before} → ${out.ranges_after} ranges${overridesText} · ${out.tested} trial comparisons · ${out.unchanged} unchanged · `;
    result.append(cleanupSkippedButton(out), " that could not move");
    await loadCompilerAnswer();
  } catch (error) { if (S.slug === slug) showJobError(log, error.message); }
  finally { finish(); }
};

let compilerOutlierGroups = [];
async function loadCompilerOutliers(slug) {
  const box = $("compilerOutliers");
  if (!box) return;
  let data;
  try { data = await api(`/api/compiler/outliers?slug=${encodeURIComponent(slug)}`); } catch { box.hidden = true; return; }
  if (slug !== S.slug) return;
  compilerOutlierGroups = data.groups || [];
  if (!compilerOutlierGroups.length) { box.hidden = true; setHtml(box, ""); return; }
  box.hidden = false;
  const rows = compilerOutlierGroups.map((g, i) => {
    const label = `${g.profile.toolchain} ${(g.profile.flags || []).join(" ")}`.trim();
    const names = g.functions.map(f => `<button class="linkish" type="button" data-compiler-function="${esc(f.name)}">${esc(f.name)}</button>`).join(", ");
    return `<div class="row" style="justify-content:space-between;gap:8px;margin-top:6px"><span class="small"><b>${g.count}</b> · <code>${esc(label)}</code> (${names})</span><button class="ghost small" type="button" data-rematch-outlier="${i}">Reopen under neighbours' profile</button></div>`;
  }).join("");
  setHtml(box, `<hr style="margin:10px 0;opacity:.2"><p class="small muted">Rare outlier profiles (1–${data.max_group} functions). Reopening moves them to their neighbours' profile with their previous C preserved in <code>best_source</code> so agents can rematch them under the real compiler.</p>${rows}`);
}
$("compilerOutliers")?.addEventListener("click", async (e) => {
  const fnBtn = e.target.closest("[data-compiler-function]");
  if (fnBtn) { openFn(fnBtn.dataset.compilerFunction); return; }
  const btn = e.target.closest("[data-rematch-outlier]");
  if (!btn) return;
  const g = compilerOutlierGroups[Number(btn.dataset.rematchOutlier)];
  if (!g) return;
  const slug = S.slug, log = $("compilerCleanupLog"), result = $("compilerCleanupResult");
  const label = `${g.profile.toolchain} ${(g.profile.flags || []).join(" ")}`.trim();
  if (!confirm(`Move ${g.count} function(s) from "${label}" to their neighbours' compiler profile and reopen any that need rematching? Their current C stays saved in best_source.`)) return;
  result.textContent = "";
  const finish = beginWork(log, `Moving ${g.count} outlier function(s) to neighbours' profile`, [btn, $("compilerCleanupGo")], "Outlier rematch queued.");
  try {
    const {job} = await api("/api/compiler/outliers", {method:"POST", body:{slug, profile: g.profile}});
    const out = await followJob(job, log);
    if (S.slug !== slug) return;
    result.textContent = `${out.moved.length} moved to neighbours' profile · ${out.reopened.length} reopened for rematch · ${out.skipped} skipped`;
    await loadCompilerAnswer();
  } catch (error) { if (S.slug === slug) showJobError(log, error.message); }
  finally { finish(); }
});

/* Function-only settings no match supports (app/unverified_profiles.py): recheck them, or restore the removed ones.
   The job belongs to the server: a returning panel finds it (GET .job) and follows it again. */
let compilerRecheckJob = null;
function renderCompilerRecheck(data) {
  const panel = $("compilerRecheck"), n = Number(data.unverified || 0), kept = Number(data.hypotheses || 0);
  panel.hidden = !n && !kept && !compilerRecheckJob;
  $("compilerRecheckContext").textContent = compilerRecheckJob ? "— running" : n ? `— ${n.toLocaleString()} unverified` : "";
  $("compilerRecheckGo").textContent = n ? `Recheck ${n.toLocaleString()} settings` : "Recheck settings";
  $("compilerRecheckGo").disabled = !n || Boolean(compilerRecheckJob);
  $("compilerRecheckUndo").hidden = !kept;
  $("compilerRecheckUndo").textContent = `Restore ${kept.toLocaleString()} removed settings`;
  $("compilerRecheckUndo").disabled = Boolean(compilerRecheckJob);
}
async function loadCompilerRecheck() {
  const slug = S.slug;
  let data;
  try { data = await api(`/api/compiler/unverified?slug=${encodeURIComponent(slug)}`); } catch { return; }
  if (slug !== S.slug) return;
  if (compilerRecheckJob) return;
  renderCompilerRecheck(data);
  if (data.job) followCompilerRecheck(data.job.kind === "function-settings-undo" ? "undo" : "recheck", data.job);
}
async function followCompilerRecheck(action, existing = null) {
  if (compilerRecheckJob) return;
  compilerRecheckJob = "starting";
  const slug = S.slug, log = $("compilerRecheckLog"), stop = $("compilerRecheckStop"), result = $("compilerRecheckResult");
  showJobError(log, ""); result.textContent = "";
  $("compilerRecheck").open = true; $("compilerRecheck").hidden = false;
  $("compilerRecheckContext").textContent = "— running";
  log._showJobProgress = true;
  const done = beginWork(log, action === "undo" ? "Restoring removed settings" : "Rechecking function settings",
                         [$("compilerRecheckGo"), $("compilerRecheckUndo")],
                         action === "undo" ? "Removed settings restored." : "Function settings rechecked.");
  try {
    const job = existing?.id || (await api("/api/compiler/unverified", {method:"POST", body:{slug, action}})).job;
    compilerRecheckJob = job; stop.hidden = false;
    if (existing?.progress) updateWorkProgress(log, existing.progress);
    const out = await followJob(job, log, null, () => slug === S.slug);
    if (out && slug === S.slug) {
      result.textContent = action === "undo"
        ? `${out.restored.length} settings restored · ${out.skipped.length} functions matched or have other settings now and keep them`
        : `${out.reset.length} removed and kept as hypotheses · ${out.kept.length} kept (they match only with them) · ${out.matched.length} newly matched · ${out.skipped.length} skipped (busy, changed or no C)` + (out.failed.length ? ` · ${out.failed.length} not saved (code changed meanwhile: run again)` : "");
    }
  } catch (error) { if (slug === S.slug) showJobError(log, error.message); }
  finally {
    compilerRecheckJob = null; stop.hidden = true; stop.disabled = false; done();
    if (slug === S.slug) { await loadCompilerRecheck(); await loadCompilerAnswer(); }
  }
}
$("compilerRecheckGo").onclick = () => followCompilerRecheck("recheck");
$("compilerRecheckUndo").onclick = () => followCompilerRecheck("undo");
$("compilerRecheckStop").onclick = async () => {
  if (!compilerRecheckJob || compilerRecheckJob === "starting") return;
  $("compilerRecheckStop").disabled = true;
  try { await api("/api/job/cancel", {method:"POST", body:{id:compilerRecheckJob}}); }
  catch (error) { $("compilerRecheckStop").disabled = false; showJobError($("compilerRecheckLog"), error.message); }
};

function compilerFunctionLinks(functions) {
  return (functions || []).map(f => `<button class="link mono" type="button" data-compiler-function="${esc(f.name)}" title="${esc(f.status || "")}">${esc(f.name)}</button>`).join("");
}
let compilerPartsAnswer = null;
let compilerPartsSlug = null;
let compilerDisplayedGroups = [];
const compilerProfileJobs = new Map();
async function compareProfileWithDefault(button) {
  const group = compilerDisplayedGroups[Number(button.dataset.profileDefault)], part = group?.parts[0];
  if (!part || group.default) return;
  const slug = S.slug, key = `${slug}:${group.id}`;
  if (compilerProfileJobs.get(key)?.running) return;
  const profile = {toolchain:part.toolchain, flags:part.flag_list || part.flags.split(/\s+/).filter(Boolean)};
  const item = {running:true, message:"Comparing matched functions against the default…"};
  compilerProfileJobs.set(key, item); renderCompilerParts(compilerPartsAnswer);
  try {
    const {job} = await api("/api/compiler/cleanup", {method:"POST", body:{slug,profile}});
    const out = await followJob(job, null, lines => {
      item.message = lines[lines.length - 1] || "Comparing against default…";
      if (S.slug === slug) renderCompilerParts(compilerPartsAnswer);
    });
    item.message = `${out.changed.length} moved to default · ${out.unchanged} kept their settings · ${out.skipped} could not move · ${out.tested} comparisons`;
    if (S.slug === slug) toast(esc(item.message), out.changed.length ? "match" : undefined);
  } catch (error) { item.message = error.message; }
  finally {
    item.running = false;
    if (S.slug === slug) { renderCompilerParts(compilerPartsAnswer); await loadCompilerAnswer(); }
  }
}
function profileFailureGroups(failures) {
  const groups = new Map();
  const titles = {affected_matches:"Other matches affected by this compiler range", busy:"Functions currently claimed", overlay:"Shared overlay addresses", no_source:"No saved C", changed:"Inputs or status changed", verification:"Verification or compiler error"};
  const link = name => `<button type="button" class="link mono" data-profile-function="${esc(name)}">${esc(name)}</button>`;
  for (const failure of failures || []) {
    const key = failure.category || (failure.reason?.startsWith('Different bytes') ? 'Different compiled bytes' : failure.reason || 'Verification failed');
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(failure);
  }
  return [...groups].map(([key, rows]) => `<details class="panel settings-disclosure profile-failure-group" open><summary class="panel-head"><h3>${esc(titles[key] || key)} <span class="disclosure-context">— ${rows.length}</span></h3></summary><div class="profile-failure-body">
    ${key==='affected_matches' ? `<div class="profile-range-toolbar"><p class="small muted">Narrow each override to its function. Existing matches keep their profiles and are protected by verification. Affected functions are not necessarily callers.</p><button class="primary small-btn" type="button" data-safe-profile-ranges="${esc(JSON.stringify(rows.map(f=>f.function)))}">Fix all ${rows.length} ranges &amp; apply matches</button></div>` : ''}
    <div class="profile-failure-cards">${rows.map(f => `<article class="profile-failure-card"><div class="profile-failure-heading">${link(f.function)}<span class="small muted">${f.blockers?.length ? 'Range blocked' : 'Needs review'}</span></div>${f.blockers?.length ? `<p class="small muted">Protect these existing matches</p><div class="profile-related-functions">${f.blockers.map(b=>link(b.function)).join('')}</div><div class="profile-failure-actions"><button class="primary small-btn" type="button" data-safe-profile-range="${esc(f.function)}">Fix range &amp; apply match</button><button class="ghost small-btn" type="button" data-check-profile-blockers="${esc(JSON.stringify(f.blockers.map(b=>b.function)))}">Check affected functions</button></div><div data-blocker-result class="small" role="status"></div>` : `<p class="small muted">${esc(f.reason)}</p>`}</article>`).join('')}</div></div></details>`).join('');
}

async function compareProfileWithAnother(button) {
  const group = compilerDisplayedGroups[Number(button.dataset.profileCompare)], part = group?.parts[0];
  if (!part || group.default) return;
  const slug = S.slug, key = `${slug}:${group.id}`;
  const settings = p => ({toolchain:p.toolchain, flags:p.flag_list || p.flags.split(/\s+/).filter(Boolean)});
  const profile = settings(part);
  // The default comes first and is sent as "no target", so the server reads today's default.
  const others = compilerDisplayedGroups.filter(g => g !== group && !g.default && g.parts[0]?.toolchain);
  const body = dialog('Compare with another profile', `<p class="profile-test-intro">See whether this profile's matches also match byte for byte with another one.</p>
    <div class="profile-test-selection"><span class="small muted">Matches from</span><strong>${esc(group.compiler)}</strong><code class="compiler-arguments">${esc(profile.flags.join(' '))}</code></div>
    <label class="field"><span>Compare against</span><select data-compare-target><option value="">Project default — ${esc(`${compilerPartsAnswer?.compiler || ''} ${compilerPartsAnswer?.flags || ''}`)}</option>${others.map((g, i) => `<option value="${i}">${esc(`${g.compiler} ${g.flags}`)}</option>`).join('')}</select></label>
    <p class="small muted">Comparing changes nothing. You can move the passing matches afterward.</p>
    <button type="button" class="primary" data-compare-start>Compare matches</button> <button type="button" class="ghost" data-compare-stop hidden>Stop</button>
    <div data-compare-work></div><p class="err-msg" data-compare-error role="alert" hidden></p><p class="profile-test-verdict" data-compare-verdict role="status"></p>
    <button type="button" class="primary" data-compare-move hidden></button><div class="profile-failure-list" data-compare-failures></div>`, 'compiler-profile-compare');
  const get = selector => body.querySelector(selector);
  const start = get('[data-compare-start]'), stop = get('[data-compare-stop]'), move = get('[data-compare-move]');
  const picker = get('[data-compare-target]'), work = get('[data-compare-work]'), verdict = get('[data-compare-verdict]');
  const active = () => S.dialogKind === 'compiler-profile-compare' && !$("dialog").hidden && get('[data-compare-start]') === start;
  work._errorBox = get('[data-compare-error]');
  let jobId = null;
  const chosen = () => picker.value === '' ? null : settings(others[Number(picker.value)].parts[0]);
  const run = async (action, label, controls) => {
    if (compilerProfileJobs.get(key)?.running) { showJobError(work, 'This profile is already being compared.'); return null; }
    const item = {running:true, message:`${label}…`};
    compilerProfileJobs.set(key, item); renderCompilerParts(compilerPartsAnswer);
    const done = beginWork(work, label, [...controls, picker], '');
    work._errorBox.hidden = true;
    try {
      const {job} = await api('/api/compiler/compare', {method:'POST', body:{slug, profile, target:chosen(), action}});
      jobId = job; stop.hidden = false; stop.disabled = false;
      const out = await followJob(job, null, (lines, state) => {
        const p = state?.progress;
        item.message = p?.total != null ? `${label} · ${p.checked} / ${p.total}` : lines[lines.length - 1] || item.message;
        if (active()) verdict.textContent = item.message;
      });
      item.message = '';
      return out;
    } catch (error) {
      item.message = error.message;
      if (active()) { verdict.textContent = ''; showJobError(work, error.message); }
      return null;
    } finally {
      jobId = null; stop.hidden = true; item.running = false; done();
      if (S.slug === slug) renderCompilerParts(compilerPartsAnswer);
    }
  };
  const reset = () => { move.hidden = true; verdict.textContent = ''; get('[data-compare-failures]').innerHTML = ''; };
  picker.onchange = reset;
  stop.onclick = async () => {
    if (jobId == null || stop.disabled) return;
    stop.disabled = true;
    try { await api('/api/job/cancel', {method:'POST', body:{id:jobId}}); }
    catch (error) { stop.disabled = false; showJobError(work, error.message); }
  };
  body.onclick = event => {
    const fn = event.target.closest('[data-profile-function]');
    if (fn) { $("dialog").hidden = true; openFn(fn.dataset.profileFunction); }
  };
  start.onclick = async () => {
    reset();
    const out = await run('compare', 'Comparing matches', [start]);
    if (!out || !active()) return;
    verdict.textContent = !out.total ? 'This profile has no matched functions to compare.'
      : !out.failed ? `All ${out.total} matches can move to this profile.`
      : `${out.passed} of ${out.total} matches can move. ${out.failed} cannot; they are listed below.`;
    get('[data-compare-failures]').innerHTML = profileFailureGroups(out.failures);
    move.hidden = !out.passed;
    move.textContent = `Move ${out.passed} ${out.passed === 1 ? 'match' : 'matches'} to this profile`;
  };
  move.onclick = async () => {
    const out = await run('move', 'Rechecking and moving matches', [start, move]);
    if (!out) return;
    if (active()) { move.hidden = true; verdict.textContent = `${out.changed.length} moved · ${out.unchanged} kept their settings · `; verdict.append(cleanupSkippedButton(out), " could not move."); }
    if (S.slug === slug) await loadCompilerAnswer();
  };
}

async function testProfileAsDefault(button, action="test") {
  const group = compilerDisplayedGroups[Number(button.dataset.profileTestDefault)], part = group?.parts[0];
  if (!part || group.default) return;
  const slug = S.slug;
  const profile = {toolchain:part.toolchain, flags:part.flag_list || part.flags.split(/\s+/).filter(Boolean)};
  const replacing=action==='replace', nonmatches=action==='nonmatches';
  const body = dialog(replacing ? 'Replace project default compiler' : nonmatches ? 'Test all non-matches' : 'Test compiler profile as default', `<p class="profile-test-intro">${replacing ? 'Check compatibility and replace the project default.' : nonmatches ? 'Find exact matches for currently unmatched functions.' : 'Check whether this profile preserves matches using the project default.'}</p>
    <div class="profile-test-selection"><span class="small muted">Compiler to test</span><strong>${esc(group.compiler)}</strong><code class="compiler-arguments">${esc(profile.flags.join(' '))}</code></div>
    <p class="small muted">${replacing ? 'Make this profile the default. Existing matches that need the previous default keep it as a non-default override. Other profiles keep their settings. Saved attempts are rescored before settings are saved.' : nonmatches ? 'Includes all compiler profiles. Passing functions are rechecked and saved as matches automatically when the test ends. Ready functions are tested while others load. Functions without saved C are reported.' : 'Test only. Compiler settings, ranges and saved matches stay unchanged. Functions using other profiles are excluded.'}</p>
    <section class="default-profile-test" aria-label="Compiler profile test progress"><div class="profile-test-heading"><p data-default-status role="status">${nonmatches ? 'Preparing non-matching functions…' : 'Preparing default-profile matches…'}</p><span class="small muted" data-default-count></span><button class="ghost small-btn" type="button" data-default-stop hidden>Stop</button></div>
    <div data-default-work></div><progress class="deep-sweep-bar" data-default-bar hidden max="1" aria-label="Functions checked"></progress><p class="small muted profile-test-current" data-default-function></p>
    <dl class="default-profile-counts"><div><dt>Passed</dt><dd class="ok" data-default-passed>0</dd></div><div><dt>Did not pass</dt><dd data-default-failed>0</dd></div><div><dt>Remaining</dt><dd data-default-left>—</dd></div></dl></section>
    <p class="err-msg" data-default-error role="alert" hidden></p><p class="profile-test-verdict" data-default-verdict></p><div data-apply-matches hidden><button type="button" class="primary" data-apply-matches-button>Apply verified matches</button><p class="small muted">Rechecks the saved C, assigns this profile to passing functions and saves exact byte matches. Verified matches release active claims so agents can move to another function.</p></div><details data-default-matches hidden><summary>Functions that match this profile</summary><div data-default-match-list class="mono"></div></details><details data-default-failures hidden><summary>Functions that did not pass</summary><div class="profile-failure-list" data-default-failure-list></div></details>
    <details class="profile-test-log"><summary>Technical log</summary><pre class="joblog" data-default-log></pre></details>`, 'compiler-default-test');
  const get = selector=>body.querySelector(selector), log=get('[data-default-log]'), work=get('[data-default-work]');
  const active=()=>S.dialogKind==='compiler-default-test' && !$("dialog").hidden && get('[data-default-log]')===log;
  work._errorBox = get('[data-default-error]');
  let testJob = null;
  const stop = get('[data-default-stop]');
  stop.onclick = async () => {
    if (testJob == null || stop.disabled) return;
    stop.disabled = true; stop.textContent = 'Stopping…';
    try { await api('/api/job/cancel', {method:'POST', body:{id:testJob}}); }
    catch (error) { if (active()) { showJobError(work,error.message); stop.disabled=false; stop.textContent='Stop'; } }
  };
  const followTest = async (job, update) => {
    testJob = job;
    if (active()) { stop.hidden=false; stop.disabled=false; stop.textContent='Stop'; }
    try { return await followJob(job,log,update,active); }
    finally { testJob=null; if(active())stop.hidden=true; }
  };
  const startWork = (label, controls) => {
    const done = beginWork(work, label, controls, '');
    // This drawer owns the visible progress; shared work still handles cleanup and errors.
    if (work._workBar) work._workBar.hidden = false;
    if (work._workStatus) work._workStatus.hidden = true;
    work._errorBox.hidden = true;
    get('[data-default-status]').textContent = `${label}…`;
    get('[data-default-count]').textContent = '';
    get('[data-default-function]').textContent = '';
    get('[data-default-bar]').removeAttribute('value');
    get('[data-default-bar]').hidden = true;
    return done;
  };
  const fail = error => {
    get('[data-default-status]').textContent = /stopp|cancel/i.test(error.message) ? 'Test stopped' : 'Could not finish';
    // Stop indeterminate motion on failure; keep measured progress for partial work.
    if (!get('[data-default-bar]').hasAttribute('value')) get('[data-default-bar]').value = 0;
    get('[data-default-bar]').hidden = false;
    if (work._workBar) work._workBar.hidden = true;
    showJobError(work, error.message);
  };
  let rangeBusy=false, currentResult=null;
  body.addEventListener('click', async event=>{
    const fn=event.target.closest('[data-profile-function]');
    if(fn){$("dialog").hidden=true;openFn(fn.dataset.profileFunction);return;}
    const fix=event.target.closest('[data-safe-profile-range], [data-safe-profile-ranges]');
    if(fix){
      if(rangeBusy)return;
      rangeBusy=true;
      const functions=fix.dataset.safeProfileRanges ? JSON.parse(fix.dataset.safeProfileRanges) : [fix.dataset.safeProfileRange];
      const controls=[...body.querySelectorAll('[data-safe-profile-range], [data-safe-profile-ranges], [data-check-profile-blockers]')];
      const done=startWork(`Fixing ${functions.length} compiler ranges`,controls);
      try{
        const {job}=await api('/api/compiler/test-default',{method:'POST',body:{slug,profile,action:'apply-safe-range',functions}});
        const saved=await followTest(job,(_lines,state)=>{
          if(!active() || !state.progress)return;
          const p=state.progress;
          get('[data-default-status]').textContent=`Repairing ranges · ${p.checked || 0} / ${p.total || functions.length} checked`;
          get('[data-default-bar]').max=p.total || functions.length;get('[data-default-bar]').value=p.checked || 0;
          get('[data-default-bar]').hidden=false;if(work._workBar)work._workBar.hidden=true;
        });
        if(saved && active()){
          const successful=new Set(saved.matches || []), attempted=new Set(functions);
          const failures=[...(currentResult?.failures || []).filter(f=>!successful.has(f.function) && !attempted.has(f.function)),...(saved.failures || [])];
          const previous=currentResult || {total:saved.total,checked:saved.total,passed:0,matches:[]};
          render({...previous,passed:previous.passed+saved.passed,failed:failures.length,failures,matches:[...(previous.matches || []),...(saved.matches || [])]});
          get('[data-default-verdict]').textContent=`${saved.passed} matches saved by range repair. ${saved.failed} could not be repaired; remaining issues are listed below. Existing matches remain protected.`;
        }
        if(saved?.passed && S.slug===slug){S.ov=await api(`/api/project?slug=${encodeURIComponent(slug)}`);renderStats(S.ov);renderProjectSettings();}
      }catch(error){if(active())fail(error);}finally{done();rangeBusy=false;}
      return;
    }
    const check=event.target.closest('[data-check-profile-blockers]');
    if(!check || rangeBusy)return;
    const result=check.parentElement.querySelector('[data-blocker-result]');
    const done=beginWork(result,'Checking affected functions',[check],'Read-only check complete; no settings changed.');
    try{
      const {job}=await api('/api/compiler/test-default',{method:'POST',body:{slug,profile,action:'check-affected',functions:JSON.parse(check.dataset.checkProfileBlockers)}});
      const checked=await followTest(job);
      if(checked)result.appendChild(Object.assign(document.createElement('p'),{textContent:checked.results.map(r=>`${r.function}: ${r.reason}`).join(' ')}));
    }catch(error){showJobError(result,error.message);}finally{done();}
  });
  const finish=startWork(nonmatches ? 'Preparing non-matching functions' : 'Preparing default-profile matches',[button]);
  const render=p=>{
    if(!p)return;
    if(p.checked!==undefined)currentResult=p;
    const checked = p.checked ?? p.done ?? 0, counted = Number.isFinite(p.total) && p.total > 0;
    get('[data-default-status]').textContent = p.phase || (p.total === 0 ? 'No functions to test' : p.applied ? 'Applying matches' : nonmatches ? 'Testing non-matches' : 'Testing default-profile matches');
    get('[data-default-count]').textContent = counted ? `${checked.toLocaleString()} / ${p.total.toLocaleString()} · ${Math.round(100*checked/p.total)}%` : '';
    get('[data-default-function]').textContent = p.function ? `${p.applied ? 'Checking' : 'Last checked'}: ${p.function}` : '';
    const bar = get('[data-default-bar]');
    bar.max = p.total || 1;
    bar.hidden = !counted && p.total !== 0;
    if (work._workBar) work._workBar.hidden = !bar.hidden;
    if (counted || p.total === 0) bar.value = p.total === 0 ? 1 : checked; else bar.removeAttribute('value');
    if(p.checked===undefined)return;
    get('[data-default-passed]').textContent=(p.applied && p.phase==='Verifying selected matches' ? (p.verified || 0) : p.passed).toLocaleString();get('[data-default-failed]').textContent=p.failed.toLocaleString();
    get('[data-default-left]').textContent=Number.isFinite(p.total)?Math.max(0,p.total-p.checked).toLocaleString():'—';
    get('[data-default-matches]').hidden=!p.matches?.length;
    get('[data-default-match-list]').textContent=(p.matches || []).join(', ');
    get('[data-default-failures]').hidden=!p.failures?.length;
    get('[data-default-failure-list]').innerHTML=profileFailureGroups(p.failures);
  };
  try {
    const {job}=await api('/api/compiler/test-default',{method:'POST',body:{slug,profile,action}});
    const out=await followTest(job,(_lines,state)=>{if(active())render(state.progress);});
    if(!active() || !out)return;
    if(out.replaced){get('[data-default-status]').textContent='Default compiler replaced';get('[data-default-verdict]').textContent=`Default replaced. ${out.preserved} functions kept their previous compiler profile. All existing matches remain verified.`; if(S.slug===slug){S.ov=await api(`/api/project?slug=${encodeURIComponent(slug)}`);renderStats(S.ov);renderProjectSettings();await loadCompilerAnswer();} return;}
    render(out);
    get('[data-default-status]').textContent=out.total ? 'Test complete' : 'No functions to test';
    if(nonmatches){
      // Passes are saved as the test finds them; only those that could not be saved then are applied below.
      const savedNow=new Set(out.saved || []);out.matches=(out.matches || []).filter(name=>!savedNow.has(name));
      if(savedNow.size && !out.matches.length){get('[data-default-status]').textContent='Matches saved';get('[data-default-verdict]').textContent=`${savedNow.size} of ${out.total} non-matching functions match this compiler profile and were saved as they were found.`;
        if(S.slug===slug){S.ov=await api(`/api/project?slug=${encodeURIComponent(slug)}`);renderStats(S.ov);renderProjectSettings();await loadCompilerAnswer();}
        return;}
      get('[data-default-verdict]').textContent=out.stale ? `${out.changed_matches?.length || 0} passing functions changed during testing. Unchanged exact results can be reused; changed functions will be rechecked; only functions that still match will be saved.` : `${out.passed} of ${out.total} non-matching functions match this compiler profile. No settings or saved matches changed.`;
      if(out.matches?.length){
        get('[data-apply-matches]').hidden=false;
        const apply=get('[data-apply-matches-button]');apply.textContent=out.stale ? `Recheck & apply ${out.matches.length} matches` : `Apply ${out.matches.length} matches`;
        apply.onclick=async()=>{
          const done=startWork('Rechecking and applying matches',[apply]);
          try{
            const {job}=await api('/api/compiler/test-default',{method:'POST',body:{slug,profile,action:'apply-matches',functions:out.matches,receipt:out.receipt}});
            const saved=await followTest(job,(_lines,state)=>{if(active())render(state.progress);});
            if(!active() || !saved)return;
            render(saved);get('[data-default-status]').textContent='Matches saved';get('[data-default-verdict]').textContent=`${saved.passed} new matches saved (${saved.reused || 0} unchanged checks reused). ${saved.failed} functions skipped or could not be applied; see the results below.`;
            get('[data-apply-matches]').hidden=true;
            if(S.slug===slug){S.ov=await api(`/api/project?slug=${encodeURIComponent(slug)}`);renderStats(S.ov);renderProjectSettings();await loadCompilerAnswer();}
          }catch(error){if(active())fail(error);}
          finally{done();}
        };
        // Apply right away: the apply job rechecks every function itself, so nothing unverified is saved.
        // The button stays as a retry if applying fails.
        await apply.onclick();
      }return;}
    get('[data-default-verdict]').textContent=out.stale ? 'Inputs changed while testing. Results are outdated; rerun before deciding.' : !out.total ? 'No matched functions currently use the default. No compatibility conclusion can be drawn.' : out.compatible ? 'All tested default-profile matches still match byte for byte. This profile is a compatible default candidate for this population. Nothing has been changed.' : `${out.failed} functions did not pass. These functions need their previous compiler profile if you replace the default. Nothing has been changed.`;
  } catch(error){if(active())fail(error);}
  finally{finish();}
}

const compilerGroupsOpen = new Set();
const compilerReasonsOpen = new Set();
function renderCompilerParts(a) {
  if (compilerPartsSlug !== S.slug) { compilerPartsSlug = S.slug; compilerGroupsOpen.clear(); compilerReasonsOpen.clear(); }
  compilerPartsAnswer = a;
  const ranges = a.parts || [], parts = [...ranges, ...(a.function_parts || [])], mode = $("compilerGroup").value, sort = $("compilerSort").value;
  $("compilerViewControls").hidden = !parts.length;
  const row = (p, showProfile) => {
    if (p.function_only) return `<li class="compiler-range"><div class="compiler-range-heading"><code>${hexShort(p.start)}</code>
      ${compilerFunctionLinks(p.function_list)}</div>
      ${showProfile ? `<div class="small"><b>${esc(p.compiler)}</b><code class="compiler-arguments">${compilerFlagsHtml(p.flags, esc)}</code></div>` : ""}</li>`;
    const [word, why] = PART_STATE[p.check] || PART_STATE[""];
    return `<li class="compiler-range"><div class="compiler-range-heading"><code>${hexShort(p.start)}–${hexShort(p.end)}</code>
      <span class="part-state ${esc(p.check || "none")}">${esc(word)}</span>
      ${p.functions != null ? `<span class="muted small">${plural(p.functions, "function")}</span>` : ""}
      <button class="ghost small-btn" type="button" data-unrange="${hexShort(p.start)}-${hex8(p.end)}" data-file="${esc(p.file || "")}" title="Return this range to the default compiler">Remove</button></div>
      ${showProfile ? `<div class="small"><b>${esc(p.compiler)}</b><code class="compiler-arguments">${compilerFlagsHtml(p.flags, esc)}</code></div>` : ""}
      ${p.file ? `<div class="muted small mono">${esc(p.file)}</div>` : ""}
      <div class="compiler-function-links">${compilerFunctionLinks(p.function_list)}</div>
      ${p.said || why ? `<details class="compiler-range-reason" data-range-reason="${p.start}-${p.end}"${compilerReasonsOpen.has(`${p.start}-${p.end}`) ? " open" : ""}><summary>Verification details</summary><p class="small muted">${esc(p.said || why)}</p></details>` : ""}</li>`;
  };
  // #259: a part a Remove took out stays greyed with a Revert that puts back the same range, compiler and flags
  const removed = (S.removedParts || []).map((p, at) => ({ ...p, at })).filter((p) => p.slug === S.slug
    && !ranges.some((q) => q.start === p.start && q.end === p.end && (q.file || "") === (p.file || "")));
  const removedHtml = removed.length ? `<ol class="parts">${removed.map((p) => `<li class="removed"><code>${hexShort(p.start)}–${hexShort(p.end)}</code><span class="grow">${esc(p.compiler)} <span class="flags mono">${esc(Array.isArray(p.flags) ? p.flags.join(" ") : p.flags)}</span></span>
      ${p.file ? `<span class="muted small mono">${esc(p.file)}</span>` : ""}<span class="muted small">removed</span>
      <button class="ghost small-btn" type="button" data-revert="${p.at}" aria-label="Build ${hexShort(p.start)} to ${hexShort(p.end)} with ${esc(p.compiler)} again" title="Build this part with ${esc(p.compiler)} again">Revert</button></li>`).join("")}</ol>` : "";
  const groups = compilerPartGroups(parts, mode, sort);
  compilerDisplayedGroups = groups;
  setHtml($("compilerParts"), removedHtml + (mode === "range" ? `<ol class="compiler-range-list">${groups.flatMap(g => g.parts).map(p => row(p, true)).join("")}</ol>`
    : groups.map((g, index) => `<details class="compiler-profile" data-compiler-group="${esc(g.id)}"${compilerGroupsOpen.has(g.id) ? " open" : ""}>
      <summary><span><b>${esc(mode === "family" ? g.family.toUpperCase() : g.compiler)}</b>${g.default ? ` <span class="chip-s">${mode === "family" && g.profiles > 1 ? "Includes default" : "Default"}</span>` : ""}${mode === "settings" ? `<code class="compiler-arguments">${g.flags ? compilerFlagsHtml(g.flags, esc) : "No arguments"}</code>` : ""}<span class="compiler-profile-count">${[g.ranges ? plural(g.ranges, "range") : "", g.functions != null ? plural(g.functions, "function") : ""].filter(Boolean).join(" · ")}${mode === "family" ? ` · ${plural(g.profiles, "argument profile")}` : ""}</span></span></summary>
      ${mode === "settings" && !g.default && S.ov.kind !== "fork" ? `<div class="compiler-profile-action"><div class="compiler-profile-tools"><span class="small muted">Profile actions</span><details class="agent-menu compiler-profile-menu"><summary aria-label="Actions for ${esc(g.compiler)} profile" title="Compiler profile actions">⋮</summary><div class="agent-menu-items"><button type="button" data-profile-default="${index}"${compilerProfileJobs.get(`${S.slug}:${g.id}`)?.running ? " disabled" : ""}>Compare all matches with default</button><button type="button" data-profile-compare="${index}">Compare with another profile…</button><button type="button" data-profile-test-default="${index}">Test this profile as default</button><button type="button" data-profile-test-default="${index}" data-profile-action="replace">Replace default with this profile</button><button type="button" data-profile-test-default="${index}" data-profile-action="nonmatches">Test all non-matches</button></div></details></div><p class="small muted">Only exact byte matches move to the project default. Drafts and non-matches keep their settings.</p><p class="small" role="status">${esc(compilerProfileJobs.get(`${S.slug}:${g.id}`)?.message || "")}</p></div>` : ""}
      <ol class="compiler-range-list">${g.parts.map(p => row(p, mode === "family")).join("")}</ol></details>`).join("")));
  $("compilerParts").querySelectorAll("details[data-range-reason]").forEach(d => d.ontoggle = () => {
    if (!d.isConnected) return;
    if (d.open) compilerReasonsOpen.add(d.dataset.rangeReason); else compilerReasonsOpen.delete(d.dataset.rangeReason);
  });
  $("compilerParts").querySelectorAll("details[data-compiler-group]").forEach(d => d.ontoggle = () => {
    if (!d.isConnected) return;
    if (d.open) compilerGroupsOpen.add(d.dataset.compilerGroup); else compilerGroupsOpen.delete(d.dataset.compilerGroup);
  });
}
for (const id of ["compilerGroup", "compilerSort"]) $(id).onchange = () => { if (compilerPartsAnswer) renderCompilerParts(compilerPartsAnswer); };
function renderCompilerAnswer(a) {
  $("compilerCleanup").hidden = S.ov.kind === "fork";
  $("installedCompilerTest").hidden = S.ov.kind === "fork";  // every ROM console, with a compiler map or not
  const parts = a.parts || [];
  const defaultOpen = $("compilerAnswer").querySelector("[data-default-functions]")?.open;
  setHtml($("compilerAnswer"), `<div class="compiler-default"><span class="small muted">Default settings</span><div><b>${esc(a.compiler)}</b></div><code class="compiler-arguments">${esc(a.flags || "No arguments")}</code></div>
    ${a.default_function_list?.length ? `<details data-default-functions${defaultOpen ? " open" : ""}><summary>Functions using the default settings (${a.default_function_list.length})</summary><div class="compiler-function-links">${compilerFunctionLinks(a.default_function_list)}</div></details>` : ""}
    <p class="small muted">${a.default_functions != null ? `${plural(a.default_functions, "function")} use the default. ` : ""}${plural(parts.length, "explicit range")}${a.elsewhere_count ? ` · ${plural(a.elsewhere_count, "other range")} look like a different compiler; not applied.` : "."}</p>`);
  $("compilerState").textContent = a.checking ? "checking…" : "";
  renderCompilerParts(a);
  const sv = a.survey || {};
  const checks = (a.checks || []).slice(-20).reverse();
  setHtml($("compilerEvidence"), `<p class="small">The app works out which compiler built each part by itself: it tries agents' C for functions that don't match yet with the other compilers the game uses (${
      sv.state === "running" ? `running now: ${plural(sv.running_tried || 0, a.unit || "function")} tried` : sv.t ? `last run ${since(sv.t)}: ${plural(sv.tried || 0, a.unit || "function")} tried, ${sv.confirmed || 0} matched with another compiler` : (a.compiler_map ?? a.mips) ? "not run yet: it runs once the game uses two compilers" : "this console has no compiler map"}),
      and it tests each part on the functions next to it before a part counts. A part applies by itself only when you let proven changes apply.</p>
    ${a.elsewhere.length ? `<p class="col-title">Code that looks like another compiler's</p><ol class="parts">${a.elsewhere.map((r) => `<li><code>${hexShort(r.start)}–${hexShort(r.end)}</code><span class="grow">${esc(r.compiler)}</span><span class="muted small">${plural(r.functions, "function")}${r.confirmed ? `, ${r.confirmed} proven` : ""}</span></li>`).join("")}</ol>` : ""}
    ${checks.length ? `<p class="col-title">Checks</p><ol class="parts">${checks.map((c) => `<li><span class="part-state ${esc(c.status)}">${(PART_STATE[c.status] || PART_STATE[""])[0]}</span><span class="grow small">${c.audit ? "part" : "suggested"} ${c.ranges.map(([s, e]) => `${hexShort(s)}–${hexShort(e)}`).join(", ")} · ${esc(c.compiler)}${c.said ? `<br><span class="muted">${esc(c.said)}</span>` : ""}</span></li>`).join("")}</ol>` : ""}
    <div class="row"><button class="ghost small-btn" type="button" id="checkNow"${a.checking ? " disabled" : ""}>${a.checking ? "Checking…" : "Check again now"}</button></div>`);
  $("checkNow").onclick = async () => {
    try { renderCompilerAnswer(await api("/api/compilermap", { method: "POST", body: { slug: S.slug } })); } catch (e) { return toast(esc(e.message), "err"); }
    clearTimeout(S.answerTimer);
    S.answerTimer = setTimeout(loadCompilerAnswer, COMPILER_ANSWER_EVERY_MS);
  };
}
function renderCompilerWaiting(ov) {
  const sg = compilerSuggestions(ov);
  // Keep a pending batch's controls and feedback stable during overview polling.
  if ($("compilerWaiting").dataset.dismissing === S.slug) return;
  setHtml($("compilerWaiting"), sg.length ? `<section class="compiler-inbox" aria-labelledby="compilerInboxTitle">
    <header class="compiler-inbox-head"><div><h3 id="compilerInboxTitle">Waiting for you <span class="said-badge quiet">${sg.length}</span></h3><p class="small muted">Review suggested compiler settings for this game.</p></div>
    <div class="row"><button type="button" class="primary small-btn" data-apply-all>Accept all ${sg.length} suggestions</button><button type="button" class="ghost small-btn" data-dismiss-all>Dismiss all</button></div></header>
    <div data-inbox-status role="status" hidden></div>
    <div class="compiler-inbox-list">${sg.map(compilerSuggestionHtml).join("")}</div></section>` : "");
}
$("closeProjectBtn").onclick=()=>closeUnfinishedProject(S.slug,S.ov.title);
$("deleteBtn").onclick = () => {
  dialog("Remove project", `<p>Remove <b>${esc(S.ov.title)}</b> from decompdecomp? Verified matches stay in your local match library. Project notes are removed.</p>
    <label class="check"><input type="checkbox" id="delFiles"><span>Also delete the project folder (your ROM copy and exported sources in it)</span></label>
    <div class="row"><button class="primary" id="delGo" type="button">Remove</button><button class="ghost" data-close type="button">Cancel</button></div>`);
  $("delGo").onclick = async () => {
    try {
      await api("/api/delete", { method: "POST", body: { slug: S.slug, files: $("delFiles").checked } });
      closeDialog();
      loadNav();
      location.hash = "#/";
    } catch (e) { toast(esc(e.message), "err"); }
  };
};

function updateCompilerTestScope() {
  const usedOnly = $("compilerUsedProfilesOnly").checked, flagsOnly = $("compilerFlagsOnly").checked, retest = $("compilerRetest").checked;
  $("compilerTestScope").textContent = `${usedOnly ? "Only profiles used in this project, with exact flags" : flagsOnly ? "Current compiler only, with supported flag variations" : "All installed compilers and supported flag variations"} · ${retest ? "including completed attempts" : "new or changed attempts only"}.`;
  if ($("testInstalledCompilers")._compilerRun) return;
  $("testInstalledCompilers").textContent = retest ? "Retest compiler settings" : "Find better settings";
}
for (const id of ["compilerFlagsOnly", "compilerUsedProfilesOnly", "compilerRetest"]) $(id).onchange = () => {
  if (id === "compilerUsedProfilesOnly" && $(id).checked) $("compilerFlagsOnly").checked = false;
  if (id === "compilerFlagsOnly" && $(id).checked) $("compilerUsedProfilesOnly").checked = false;
  updateCompilerTestScope();
};
$("testInstalledCompilers").onclick = () => {
  const button = $("testInstalledCompilers");
  if (button._compilerRun) return button._compilerRun.cancel();
  return followCompilerComparison();
};
let compilerComparisonFollowing = null, compilerComparisonRequest = 0, compilerComparisonDiscovery = null;
const compilerComparisonSeen = new Map();
function compilerComparisonHeading(running) {
  $("installedCompilerTest").querySelector("summary").textContent = "Find better compiler settings" + (running ? " · Running" : "");
}
async function refreshCompilerComparison() {
  if (!S.slug || S.tab !== "settings") return;
  const slug = S.slug, gen = S.gen;
  if (compilerComparisonFollowing) {
    if (compilerComparisonFollowing.slug !== slug || compilerComparisonFollowing.gen !== gen)
      compilerComparisonFollowing.detach();
  }
  if (compilerComparisonDiscovery?.slug === slug && compilerComparisonDiscovery.gen === gen) return;
  const request = ++compilerComparisonRequest, discovery = {slug, gen};
  compilerComparisonDiscovery = discovery;
  try {
    const state = await api(`/api/compilermap?slug=${encodeURIComponent(slug)}&view=comparison`);
    if (request !== compilerComparisonRequest || slug !== S.slug || gen !== S.gen) return;
    if ($("compilerStopError").dataset.discoveryError) {
      delete $("compilerStopError").dataset.discoveryError; $("compilerStopError").hidden = true;
    }
    if (compilerComparisonFollowing?.slug === slug && compilerComparisonFollowing.gen === gen) {
      // The lightweight snapshot stays live even if the log follower's request stalls.
      if (state.job === compilerComparisonFollowing.jobId && state.progress) renderCompilerProgress(state.progress);
      return;
    }
    if (state.job && (state.state === "running" || compilerComparisonSeen.get(`${slug}:${gen}`) !== state.job)) {
      followCompilerComparison(state);
    }
  } catch (error) {
    if (request === compilerComparisonRequest && slug === S.slug && gen === S.gen) {
      $("compilerStopError").textContent = `Could not load compiler activity: ${error.message}. Retrying automatically.`;
      $("compilerStopError").dataset.discoveryError = "true"; $("compilerStopError").hidden = false;
    }
  } finally {
    if (compilerComparisonDiscovery === discovery) compilerComparisonDiscovery = null;
  }
}
// A hidden window skips the comparison poll; it reattaches within 5 s of being shown again.
if (typeof setInterval === "function") setInterval(() => { if (!globalThis.document?.hidden) refreshCompilerComparison(); }, 5000);
async function followCompilerComparison(existing = null) {
  const slug = S.slug, gen = S.gen;
  const button = $("testInstalledCompilers"), log = $("installedCompilerLog");
  if (compilerComparisonFollowing) {
    if (compilerComparisonFollowing.slug === slug && compilerComparisonFollowing.gen === gen) return;
    compilerComparisonFollowing.detach();
  }
  ++compilerComparisonRequest;
  const run = {slug, gen};
  compilerComparisonFollowing = run;
  const active = () => compilerComparisonFollowing === run && S.slug === slug && S.gen === gen;
  const work = $("installedCompilerWork");
  const stop = button, stopError = $("compilerStopError");
  let jobId = existing?.job || null;
  const controls = [$("compilerUsedProfilesOnly"), $("compilerFlagsOnly"), $("compilerRetest"), $("compilerApplyMatches"), $("compilerAutoApply")];
  const disabled = controls.map(control => control.disabled);
  run.detach = () => {
    if (compilerComparisonFollowing !== run) return;
    compilerComparisonFollowing = null; delete button._compilerRun;
    controls.forEach((control, index) => { control.disabled = disabled[index]; });
    button.disabled = false; compilerComparisonHeading(false); updateCompilerTestScope();
  };
  const restoreOptions = scope => {
    if (!scope) return;
    $("compilerFlagsOnly").checked = !!scope.flags_only;
    $("compilerUsedProfilesOnly").checked = !!scope.used_profiles_only;
    $("compilerRetest").checked = scope.untested_only === false;
    $("compilerApplyMatches").checked = !!scope.apply_matches;
    $("compilerAutoApply").checked = !!scope.auto_apply;
    updateCompilerTestScope();
  };
  restoreOptions(existing?.scope);
  compilerComparisonHeading(true);
  controls.forEach(control => { control.disabled = true; });
  button.disabled = true; button.textContent = "Starting…";
  stopError.hidden = true; stopError.textContent = "";
  button._compilerRun = {cancel: async () => {
    if (!jobId || !active()) return;
    stop.disabled = true; stop.textContent = "Stopping…";
    stopError.hidden = true; stopError.textContent = "";
    try {
      await api("/api/job/cancel", {method: "POST", body: {id: jobId}});
    } catch (e) {
      if (!jobId || !active()) return;
      stop.disabled = false; stop.textContent = "Stop comparison";
      stopError.textContent = `Could not stop: ${e.message}. Try again.`; stopError.hidden = false;
    }
  }};
  $("compilerLogDetails").hidden = false;
  $("compilerLogDetails").open = false;
  $("compilerFollowLog").checked = false;
  log._followTail = false;
  log.textContent = "";
  $("compilerFollowLog").onchange = (e) => {
    log._followTail = e.target.checked;
    if (log._followTail) log.scrollTop = log.scrollHeight;
  };
  log.onscroll = () => {
    if (log.scrollHeight - log.clientHeight - log.scrollTop >= 32) {
      log._followTail = false;
      $("compilerFollowLog").checked = false;
    }
  };
  $("compilerImprovements").replaceChildren();
  delete $("compilerImprovements").dataset.filter;
  $("compilerProgress").dataset.slug = slug;
  renderCompilerProgress(null);
  if (existing?.progress) renderCompilerProgress(existing.progress);
  showJobError(work, "");
  try {
    const started = existing || await api("/api/compilermap", { method: "POST", body: { slug, all_installed: true, flags_only: $("compilerFlagsOnly").checked, used_profiles_only: $("compilerUsedProfilesOnly").checked, untested_only: !$("compilerRetest").checked, apply_matches: $("compilerApplyMatches").checked, auto_apply: $("compilerAutoApply").checked } });
    if (!active()) return;
    const {job} = started;
    restoreOptions(started.scope);
    if (started.progress) renderCompilerProgress(started.progress);
    jobId = job; run.jobId = job; stop.disabled = false; stop.textContent = "Stop comparison";
    let result;
    while (active()) {
      try {
        result = await followJob(job, null, (lines, snapshot) => {
          if (active()) {
            const top = log.scrollTop;
            log.textContent = lines.join("\n");
            log.scrollTop = log._followTail ? log.scrollHeight : top;
            if (snapshot.progress) renderCompilerProgress(snapshot.progress);
          }
        }, active);
        break;
      } catch (error) {
        if (error.job || !active()) throw error;
        work.textContent = "Connection interrupted. Reconnecting to the running comparison…";
        work.hidden = false;
        await new Promise(resolve => setTimeout(resolve, 3000));
        if (!active()) return;
        try {
          const current = await api(`/api/compilermap?slug=${encodeURIComponent(slug)}&view=comparison`);
          if (current.job !== job) {
            const lost = new Error("This comparison is no longer available. Start a comparison to continue saved work.");
            lost.job = {state:"error"}; throw lost;
          }
        } catch (checkError) { if (checkError.job) throw checkError; }
        if (active()) work.textContent = "";
      }
    }
    if (!active() || !result) return;
    renderCompilerProgress(null, result);
    if (!$("compilerImprovements").dataset.filter) renderCompilerImprovements(slug, compilerResultRows(result.results || result.improvements || [], "improved"));
    log.textContent += `\n${result.tried} functions tested; ${result.skipped || 0} completed comparisons skipped. Results saved.`;
  } catch (e) {
    if (!active()) return;
    if (e.job?.state === "cancelled") {
      if (active()) {
        $("compilerProgress").querySelector("[data-current]").textContent = "Comparison stopped";
        $("compilerProgress").querySelector("[data-profile]").textContent = "Completed results remain available. Find better settings resumes with the unfinished work.";
      }
    } else showJobError(work, e.message);
  } finally {
    if (active()) {
      if (jobId) compilerComparisonSeen.set(`${slug}:${gen}`, jobId);
      jobId = null; run.detach();
    }
  }
};

function renderCompilerImprovements(slug, rows, filter = "improved") {
  const list = $("compilerImprovements");
  list.dataset.slug = slug;
  list.dataset.filter = filter;
  for (const button of $("compilerProgress").querySelectorAll("[data-results-filter]")) button.setAttribute("aria-expanded", String(button.dataset.resultsFilter === filter));
  const applied = $("compilerProgress")._compilerApplied ||= new Set();
  for (const row of rows) if (row.applied) applied.add(row.function);
  const pending = rows.filter(r => !applied.has(r.function) && r.profile && (r.improved !== false || r.exact));
  const title = { completed: "Finished functions", improved: "Better settings", exact: "Exact matches" }[filter];
  setHtml(list, `<div class="row"><h3>${esc(title)} · ${rows.length}</h3><button type="button" class="ghost small-btn" data-refresh-results>Refresh results</button>${pending.length ? `<button type="button" class="ghost small-btn" data-apply-all>Apply all · ${pending.length}</button>` : ""}</div><div data-apply-all-status role="status"></div><p class="small muted">Completed comparisons from this run, highest percentage first. Apply individually or apply all results in this group; each function is rechecked before any change. Automatically applied results are marked below. Refresh to include newly finished functions.</p>`
    + (rows.length ? `<div class="compiler-table"><table><thead><tr><th>Function</th><th>Before → tested</th><th>Compiler and flags</th><th>Action</th></tr></thead><tbody>${rows.map((r, i) => `<tr><td><button type="button" class="ghost small-btn mono" data-result-function="${i}">${esc(r.function)}</button></td><td>${r.before == null ? "—" : `${r.before.toFixed(2)}%`} → <b>${r.best == null ? "—" : `${r.best.toFixed(2)}%`}</b></td><td>${r.profile ? `${esc(r.profile[0])}<br><span class="mono">${esc(r.profile[1].join(" "))}</span>` : "No compiled result"}</td><td>${applied.has(r.function) ? '<span class="small">Applied and rechecked</span>' : r.profile && (r.improved !== false || r.exact) ? `<button type="button" class="ghost small-btn" data-apply-improvement="${i}">Apply to function</button><span class="small" role="status">${esc(r.apply_error || "")}</span>` : '<span class="small muted">No improvement</span>'}</td></tr>`).join("")}</tbody></table></div>` : '<p class="small muted">No completed results in this group yet.</p>'));
  list.onclick = async (e) => {
    if (S.slug !== slug || list._applying) return;
    const allButton = e.target.closest("[data-apply-all]");
    if (allButton) {
      const status = list.querySelector("[data-apply-all-status]");
      const controls = [...list.querySelectorAll("button")];
      const finish = beginWork(status, `Applying ${pending.length} results`, controls, "Rechecks finished.");
      list._applying = true;
      let done = 0;
      const failures = [];
      try {
        for (const r of pending) {
          if (S.slug !== slug) break;
          if (applied.has(r.function)) continue;
          status.textContent = `Rechecking ${done + failures.length + 1}/${pending.length}: ${r.function}`;
          try {
            await api("/api/compiler", {method:"POST", body:{slug, function:r.function, toolchain:r.profile[0], flags:r.profile[1]}});
            applied.add(r.function); done++;
          } catch (error) { failures.push(`${r.function}: ${error.message}`); }
        }
      } finally {
        list._applying = false; finish();
        if (S.slug === slug) {
          renderCompilerImprovements(slug, rows, filter);
          list.querySelector("[data-apply-all-status]").textContent = `${done} applied and rechecked; ${failures.length} could not be applied.${failures.length ? " " + failures.join("; ") : ""}`;
          await refreshMap(true);
        }
      }
      return;
    }
    if (e.target.closest("[data-refresh-results]")) {
      renderCompilerImprovements(slug, compilerResultRows($("compilerProgress")._compilerRows || [], filter), filter);
      return;
    }
    const fn = e.target.closest("button[data-result-function]");
    if (fn) { openFn(rows[Number(fn.dataset.resultFunction)].function); return; }
    const button = e.target.closest("button[data-apply-improvement]");
    if (!button) return;
    const r = rows[Number(button.dataset.applyImprovement)], status = button.nextElementSibling;
    const finish = beginWork(status, `Applying settings to ${r.function}`, [button], "Function updated.");
    try {
      await api("/api/compiler", { method: "POST", body: { slug, function: r.function, toolchain: r.profile[0], flags: r.profile[1] } });
      applied.add(r.function);
      button.hidden = true;
      status.textContent = "Applied and rechecked";
      if (S.slug === slug) await refreshMap(true);
    } catch (err) { status.textContent = err.message; } finally { finish(); }
  };
}


$("sourcePrepSave").onclick = async () => {
  const log = $("sourcePrepLog"), button = $("sourcePrepSave");
  const finish = beginWork(log, "Saving reference source settings", [button], "Reference source settings saved.");
  try {
    const body = { slug: S.slug, enabled: $("sourcePrepEnabled").checked, auto_exact: $("sourcePrepAutoExact").checked };
    for (const [id, key] of [["Root", "root"], ["Header", "header"], ["Includes", "include_roots"], ["Mappings", "mappings"], ["Overrides", "overrides"], ["Aliases", "aliases"], ["Definitions", "definitions"], ["Contexts", "contexts"], ["Helpers", "helpers"], ["AssemblyHeader", "assembly_header"], ["AssemblyMappings", "assembly_mappings"]]) body[key] = $("sourcePrep" + id).value;
    const saved = await api("/api/source-preparation", { method: "POST", body });
    if (S.ov) S.ov.source_preparation = saved;
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
};

$("sourcePrepRun").onclick = async () => {
  const log = $("sourcePrepLog"), button = $("sourcePrepRun");
  const finish = beginWork(log, "Preparing local source candidates", [button], "Local source preparation finished.");
  try {
    const { job } = await api("/api/source-preparation", { method: "POST", body: { slug: S.slug, action: "run" } });
    await followJob(job, log);
    refreshMap();
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
};


$("sourcePrepExportRun").onclick = async () => {
  const log = $("sourcePrepLog"), button = $("sourcePrepExportRun"), slug = S.slug;
  const functions = $("sourcePrepExportNames").value.trim().split(/[\s,]+/).filter(Boolean);
  const finish = beginWork(log, "Repairing exact functions for export", [button], "Export repair finished.");
  try {
    const { job } = await api("/api/source-preparation", { method: "POST", body: { slug, action: "repair-export", functions } });
    await followJob(job, log);
    if (S.slug === slug) await refreshMap(true);
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
};
