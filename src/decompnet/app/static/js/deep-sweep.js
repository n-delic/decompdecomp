"use strict";  // each script is strict on its own (see base.js)
/* Local Matching's Deep Permuter queue: its options, metrics, threads and the source queue. Split from steering.js; loaded after compiler-panel.js. */
let deepSweepFollowing = null, deepSweepProjectVersion = 0, deepSweepSnapshot = null, deepSweepRetryTimer = null;
// Keep the actual inputs when the shared drawer closes or changes tasks, so a poll never loses edits.
function openDeepOptions(startLabel = "") {
  const settings = $("deepSweepSettings"), slug = S.slug;
  dialog("Deep permuter search options", `<p class="small muted" id="deepSweepOptionsHelp"></p><div id="deepSweepOptionsHost"></div><div class="row"><button type="button" class="primary" id="deepSweepOptionsDone">${startLabel ? esc(startLabel) : "Done"}</button></div>`, "deep-options");
  $("deepSweepOptionsHost").append(settings);
  $("deepSweepOptionsDone").dataset.start = startLabel;
  $("deepSweepOptionsHelp").textContent = settings.disabled
    ? "These settings are in use. Stop the search to change them."
    : "Changes apply when you start the next search.";
  S.dialogCleanup = () => {
    $("deepSweepSettingsHome").append(settings);
    renderDeepOptionsSummary();
  };
  const edited = () => {
    if (S.slug !== slug) return;
    settings.dataset.editedSlug = slug;
    renderDeepOptionsSummary();
  };
  settings.oninput = edited;
  settings.onchange = edited;
  $("deepSweepOptionsDone").onclick = () => {
    if (S.slug !== slug || (startLabel && settings.disabled)) return;
    if (![...settings.querySelectorAll("input")].every(input => input.reportValidity())) return;
    closeDialog();
    if (startLabel) return startDeepSweep();
  };
  (settings.disabled ? $("deepSweepOptionsDone") : ($("deepSweepAllRepairs").checked ? $("deepSweepAllRepairs") : $("deepSweepMinutes"))).focus();
}
function retryDeepUpdates(slug, version) {
  clearTimeout(deepSweepRetryTimer);
  deepSweepRetryTimer = setTimeout(() => {
    if (S.slug === slug && version === deepSweepProjectVersion && (!S.tab || S.tab === "matching")) return renderDeepSweep();
  }, 5000);
}
let deepMetricRows = [], deepMetricSlug = null, deepMetricResultStatus = {}, deepDoneRows = null, deepDoneSlug = null, deepDoneLoading = false, deepDoneError = "";
function deepAttentionReason(issue) {
  const error=String(issue.error || "Search stopped");
  if (/^no function ['"]/.test(error)) return "Function lookup failed during search";
  return issue.function ? error.replace(/[A-Za-z_$][\w$]*/g, token=>token===issue.function ? "This function" : token) : error;
}
function deepAttentionAction(issue) {
  return /^no function ['"]/.test(String(issue.error || ""))
    ? "The search could not resolve a function name. It may have changed, or be missing on the room host. Open the current function and retry the search with fresh inputs. The suggested names are lookup hints, not required replacements."
    : issue.action || "Open the function to inspect its saved C and compiler settings.";
}

async function loadDeepDone(slug) {
  deepDoneSlug = slug;
  deepDoneLoading = true;
  deepDoneError = "";
  renderDeepMetricDrawer();
  try {
    const data = await api(`/api/permuter/pass?slug=${encodeURIComponent(slug)}&view=done`);
    if (S.slug !== slug || deepDoneSlug !== slug) return;
    deepDoneRows = data.functions || [];
    deepDoneError = "";
  } catch (err) {
    if (S.slug !== slug || deepDoneSlug !== slug) return;
    deepDoneError = err.message || "Could not load completed functions.";
  } finally {
    if (deepDoneSlug === slug) {
      deepDoneLoading = false;
      renderDeepMetricDrawer();
    }
  }
}

function openDeepMetric(kind) {
  const slug = S.slug;
  if (!slug || $("deepSweepPanel").dataset.slug !== slug) return;
  const titles = {matched:"Matched by deep permuter", improved:"Improved by deep permuter", done:"Functions done", active:"Searching now", eligible:"Eligible functions", attention:"Functions needing attention"};
  if (!titles[kind]) return;
  dialog(titles[kind], "", "deep-metric:" + kind);
  deepMetricSlug = slug;
  $("dialogBody")._deepMetricHtml = null;
  if (kind === "done") { loadDeepDone(slug); return; }
  renderDeepMetricDrawer();
  if (deepSweepSnapshot?.state === "running" && ["matched", "improved", "attention"].includes(kind)) renderDeepSweep();
}
function renderDeepMetricDrawer() {
  if (!S.dialogKind?.startsWith("deep-metric:") || $("dialog").hidden) return;
  if (deepMetricSlug !== S.slug) { closeDialog(); return; }
  const kind = S.dialogKind.slice("deep-metric:".length), status = deepSweepSnapshot || {};
  const active = kind === "active", attention = kind === "attention", eligible = kind === "eligible", doneView = kind === "done", body = $("dialogBody");
  if (kind === "improved") {
    if (body._deepMetricHtml && body._deepMetricSource === deepMetricResultStatus && body._deepMetricKind === kind) return;
    renderDeepImprovementTable(deepMetricResultStatus, body);
    body._deepMetricHtml = body.innerHTML; body._deepMetricSource = deepMetricResultStatus; body._deepMetricKind = kind;
    return;
  }
  const source = doneView ? (deepDoneSlug === S.slug ? deepDoneRows : null) : active ? status.state === "running" ? status.progress?.workers : null : attention ? status.attention : eligible ? status.progress?.preparation : deepMetricRows;
  if (body._deepMetricHtml && body._deepMetricSource === source && body._deepMetricKind === kind && (!eligible || body._deepMetricState === status.state) && (!doneView || (body._deepDoneLoading === deepDoneLoading && body._deepDoneError === deepDoneError))) return;
  body._deepMetricState = status.state;
  body._deepDoneLoading = deepDoneLoading; body._deepDoneError = deepDoneError;
  body._deepMetricSource = source; body._deepMetricKind = kind;
  const rows = doneView ? (source || []) : eligible ? (source?.candidates || []).map(name => ({function:name}))
    : active || attention ? source || [] : deepMetricRows.filter(row => kind === "matched" ? row.new_score === 0 : row.new_score < row.starting_score);
  const checked = source?.checked || 0, total = source?.total || 0;
  const checkLabel = source?.done ? "Candidates checked" : status.state === "running" ? "Checking candidates" : "Candidate check ended";
  const checkPercent = total ? Math.floor(100 * checked / total) : source?.done ? 100 : 0;
  const checkDetails = source
    ? `<div class="compiler-queue-count"><span>${checkLabel} · ${checked.toLocaleString()} / ${total.toLocaleString()} · ${checkPercent}% · ${(source.eligible || 0).toLocaleString()} eligible${source.done ? "" : " so far"}</span><progress class="deep-sweep-bar" max="${Math.max(1, total)}" value="${total ? checked : Number(!!source.done)}" aria-label="Functions checked for search eligibility"></progress></div>`
    : "";
  const intro = doneView ? "Functions that finished a deep permuter search turn, most recent first. Select a function to inspect it."
    : eligible ? "Functions found eligible in the latest candidate check. Select a function to inspect it."
    : attention ? "Searches that stopped for the current inputs. Open a function to inspect it; the reason and next step are shown below." : active ? "Live searches for this project. Select a function to inspect it."
    : "Saved deep-permuter results since the last metrics reset, across runs. Improved includes functions that reached a match.";
  // Failed searches and functions with no saved C are different problems with different fixes (the
  // panel's "need attention" count is the first group only), so the drawer names each group.
  const attentionHead = (row, i) => !attention ? "" : (i && (row.kind === "source") === (rows[i - 1].kind === "source") ? "" :
    `<li class="deep-attention-heading"><h4>${row.kind === "source" ? "No saved C to search" : "Searches that failed"} · ${rows.filter(r => (r.kind === "source") === (row.kind === "source")).length.toLocaleString()}</h4></li>`);
  const html = `<p class="small muted">${intro}</p>` + (doneView && deepDoneLoading && !rows.length
    ? `<p class="deep-metric-empty">Loading completed functions…</p>`
    : doneView && deepDoneError && !rows.length
    ? `<p class="deep-metric-empty">${esc(deepDoneError)}</p>`
    : (eligible ? checkDetails
    : `<p><b>${rows.length.toLocaleString()} function${rows.length === 1 ? "" : "s"}</b>${doneView && deepDoneLoading ? ' <span class="small muted">· refreshing…</span>' : ""}</p>`) + (rows.length
    ? `<ul class="${eligible ? "deep-issue-functions" : "deep-metric-list"}">${rows.map((row, i) => {
      if (eligible) return `<li><button type="button" class="deep-issue-link mono" data-deep-metric-function="${i}">${esc(row.function)}<span aria-hidden="true">↗</span></button></li>`;
      const percent = n => n == null ? "—" : `${Number(n).toFixed(1)}%`;
      if (doneView) {
        const before = row.starting_percent_text || percent(row.starting_percent);
        const after = row.best_percent_text || percent(row.best_percent);
        const perms = `${(row.tested || 0).toLocaleString()} permutation${row.tested === 1 ? "" : "s"}`;
        const gain = row.score_gain > 0 ? `Score ${row.starting_score.toLocaleString()} → ${row.best_score.toLocaleString()} (−${row.score_gain.toLocaleString()}${row.matched ? ", byte-for-byte match" : ""})`
          : row.matched ? "Byte-for-byte match"
          : row.starting_score != null && row.best_score != null ? `No score improvement (${row.best_score.toLocaleString()})`
          : row.best_score != null ? `Score ${row.best_score.toLocaleString()}` : "No score recorded";
        const reason = row.reason ? `<p class="small muted">Stopped: ${esc(row.reason)}</p>` : "";
        const finished = row.completed_at ? `<p class="small muted">Completed: <time datetime="${esc(new Date(row.completed_at * 1000).toISOString())}">${esc(new Date(row.completed_at * 1000).toLocaleString())}</time></p>` : "";
        return `<li><header><button type="button" class="ghost small-btn mono" data-deep-metric-function="${i}">${esc(row.function)}</button><span class="deep-metric-match">${esc(before)} → <b>${esc(after)}</b></span></header><p><b>${esc(perms)}</b> · ${esc(gain)}</p>${reason}${finished}</li>`;
      }
      const before = active ? percent(row.starting_percent) : row.starting_percent_text || "—";
      const after = active ? percent(row.best_percent) : row.new_percent_text || "—";
      const info = attention ? deepAttentionReason(row) : active ? `${row.phase || "Searching"}${row.current_family ? " · " + row.current_family : ""} · ${(row.tested || 0).toLocaleString()} candidates tested`
        : `Score ${row.starting_score} → ${row.new_score}${row.new_score === 0 ? " · Byte-for-byte match" : ""}`;
      const updated = !active && row.updated_at ? `<p class="small muted">Last improvement: <time datetime="${esc(new Date(row.updated_at * 1000).toISOString())}">${esc(new Date(row.updated_at * 1000).toLocaleString())}</time></p>` : "";
      return `${attentionHead(row, i)}<li><header><button type="button" class="ghost small-btn mono" data-deep-metric-function="${i}">${esc(row.function)}</button>${attention ? "" : `<span class="deep-metric-match">${esc(before)} → <b>${esc(after)}</b></span>`}</header><p><b>${esc(info)}</b></p>${attention ? `<p class="small muted">${esc(deepAttentionAction(row))}</p><details><summary>Technical details</summary><p class="small mono">${esc(row.error || "No additional details.")}</p></details>` : updated}</li>`;
    }).join("")}</ul>` : `<p class="deep-metric-empty">${doneView ? "No functions have finished a deep permuter search yet." : eligible ? source ? "No eligible functions found in this check." : "Start a search to check candidates." : attention ? "No functions currently need attention." : active ? "No functions are being searched right now." : kind === "matched" ? "No matches from the deep permuter yet. Verified matches will appear here." : "No improvements from the deep permuter yet. Verified improvements will appear here."}</p>`));
  if (body._deepMetricHtml === html) return;
  const scrollTop = body.scrollTop;
  const focused = document.activeElement?.dataset?.deepMetricFunction;
  const focusedFunction = focused != null ? body.querySelector(`[data-deep-metric-function="${focused}"]`)?.textContent : null;
  body.innerHTML = html; body._deepMetricHtml = html; body.scrollTop = scrollTop;
  body.querySelectorAll("[data-deep-metric-function]").forEach(button => {
    const name = rows[Number(button.dataset.deepMetricFunction)].function;
    button.onclick = () => { if (S.slug === deepMetricSlug) { closeDialog(); openFn(name); } };
    if (focusedFunction === name) button.focus({preventScroll:true});
  });
}
function renderDeepSweepResults(status) {
  deepMetricResultStatus = status;
  deepMetricRows = status.improvements || [];
  renderDeepMetricDrawer();
  const attention = status.attention || [];
  $("deepSweepAttention").hidden = !attention.length;
  $("deepSweepAttentionTitle").textContent = `${attention.length} function${attention.length === 1 ? "" : "s"} could not be searched — view reasons`;
  const issueGroups = new Map();
  attention.forEach((issue, index) => {
    // A function name embedded in an otherwise identical error should not repeat the guidance.
    const reason = deepAttentionReason(issue);
    const key = JSON.stringify([reason, issue.action || ""]);
    if (!issueGroups.has(key)) issueGroups.set(key, {reason, action:deepAttentionAction(issue), functions:[]});
    issueGroups.get(key).functions.push({issue,index});
  });
  $("deepSweepAttentionList").innerHTML = [...issueGroups.values()].map((group, groupIndex) => `<section class="deep-issue-group" aria-labelledby="deepIssueReason${groupIndex}"><header><h4 id="deepIssueReason${groupIndex}">${esc(group.reason)}</h4><span class="deep-issue-count">${group.functions.length} function${group.functions.length === 1 ? "" : "s"}</span></header>${group.action ? `<p class="deep-issue-action">${esc(group.action)}</p>` : ""}<ul class="deep-issue-functions">${group.functions.map(({issue,index}) => `<li><button type="button" class="deep-issue-link mono" data-deep-attention="${index}" title="${esc(issue.error)}" aria-describedby="deepIssueReason${groupIndex}">${esc(issue.function)}<span aria-hidden="true">↗</span></button></li>`).join("")}</ul></section>`).join("");
  $("deepSweepAttentionList").querySelectorAll("[data-deep-attention]").forEach(button => {
    button.onclick = () => openFn(attention[Number(button.dataset.deepAttention)].function);
  });

  const visible = status.has_activity ?? (status.state === "running" || !!status.completed || !!status.errors
    || !!status.improvements?.length || !!status.recipe_wins?.length || !!status.measurements?.length);
  $("deepSweepBar").hidden = !visible;
  setDeepRunVisibility(status.state === "running");
  if (!visible) {
    $("deepSweepLog").textContent = "";
    $("deepActivity").replaceChildren();
  }

  const scrollPositions = [...$("deepSweepRecipes").querySelectorAll(".compiler-table")].map(table => [table.scrollTop, table.scrollLeft]);
  const detailsOpen = new Map([...$("deepSweepRecipes").querySelectorAll("details")].map((d,i) => [d.dataset?.performanceFamily || d.dataset?.kind || i,d.open]));
  renderRewritePerformance(status);
  $("deepSweepRecipes").querySelectorAll("details").forEach((detail, i) => { detail.open = !!detailsOpen.get(detail.dataset?.performanceFamily || detail.dataset?.kind || i); });
  $("deepSweepRecipes").querySelectorAll(".compiler-table").forEach((table, i) => {
    const position = scrollPositions[i];
    if (position) [table.scrollTop, table.scrollLeft] = position;
  });
  $("deepSweepMatched").textContent = (status.improvements || []).filter(r => r.new_score === 0).length.toLocaleString();
  $("deepSweepImproved").textContent = (status.improved || (status.improvements || []).length || 0).toLocaleString();
}
function renderDeepImprovementTable(status, resultHost) {
  const scrollPositions = [...resultHost.querySelectorAll(".compiler-table")].map(t => [t.scrollTop, t.scrollLeft]);
  const resultDetailsOpen = new Map([...resultHost.querySelectorAll("details[data-result-detail]")].map(d => [d.dataset.resultDetail, d.open]));
  const wins = status.recipe_wins || [];
  const histories = new Map();
  for (const win of wins) {
    if (!histories.has(win.function)) histories.set(win.function, []);
    histories.get(win.function).push(win);
  }
  const merged = (status.improvements || []).map(row => {
    const history = (histories.get(row.function) || []).sort((a,b) => b.created_at - a.created_at);
    return {...row, match_gain: parseFloat(row.new_percent_text) - parseFloat(row.starting_percent_text), history, created_at: history[0]?.created_at || 0,
      rewrite: history.map(w => (w.provenance?.lineage || []).join(" → ") || w.family.replaceAll("_", " ")).join("; ")};
  });
  if (resultHost.dataset.slug !== S.slug) {
    resultHost.dataset.slug = S.slug; resultHost.dataset.sortKey = "match_gain"; resultHost.dataset.sortDirection = "desc";
  }
  const sortKey = resultHost.dataset.sortKey || "match_gain", descending = resultHost.dataset.sortDirection !== "asc";
  const value = (row, key) => key === "difference" ? row.starting_score - row.new_score
    : key === "starting_percent_text" || key === "new_percent_text" ? parseFloat(row[key]) : row[key];
  const rows = merged.sort((a,b) => {
    const x = value(a, sortKey), y = value(b, sortKey);
    const comparison = typeof x === "string" ? x.localeCompare(String(y)) : (Number.isFinite(x) ? x : -Infinity) - (Number.isFinite(y) ? y : -Infinity);
    return (descending ? -comparison : comparison) || a.function.localeCompare(b.function);
  });
  const columns = [["function", "Function"], ["new_percent_text", "Match before → now"], ["match_gain", "Improvement"]];
  const headings = columns.map(([key,label]) => `<th scope="col" aria-sort="${sortKey === key ? descending ? "descending" : "ascending" : "none"}"><button class="table-sort" type="button" data-deep-sort="${key}">${label}${sortKey === key ? descending ? " ↓" : " ↑" : ""}</button></th>`).join("");
  const time = stamp => `<time datetime="${esc(new Date(stamp * 1000).toISOString())}">${esc(new Date(stamp * 1000).toLocaleString())}</time>`;
  resultHost.innerHTML = '<div class="deep-sweep-results">' + (rows.length || status.improved ? `<p><b>${status.improved || rows.length} functions improved</b><span class="small muted"> · saved results</span></p>` : "")
    + (rows.length ? `<div class="compiler-table"><table><thead><tr>${headings}<th scope="col">Details</th></tr></thead><tbody>${rows.map((r, i) => {
      const gain = Number.isFinite(r.match_gain) ? `${r.match_gain > 0 ? "+" : ""}${r.match_gain > 0 && r.match_gain < 0.1 ? "<0.1" : Number(r.match_gain.toFixed(1))} points` : "—";
      return `<tr><td><button type="button" class="ghost small-btn mono" data-deep-result="${i}">${esc(r.function)}</button></td><td class="deep-match-change">${esc(r.starting_percent_text || "—")} <span class="muted">→</span> <b>${esc(r.new_percent_text || "—")}</b></td><td class="deep-match-gain">${esc(gain)}</td><td><details class="deep-result-detail" data-result-detail="${esc(r.function)}"><summary>Scores & rewrites</summary><p>Score: ${esc(r.starting_score)} → <b>${esc(r.new_score)}</b><br>${esc(r.starting_score - r.new_score)} lower</p>${r.created_at ? `<p>Latest improvement<br>${time(r.created_at)}</p>` : ""}${r.history.length ? `<p>${r.history.length} verified improvement${r.history.length === 1 ? "" : "s"}</p>${r.history.map(w => `<p>${time(w.created_at)} · ${esc(w.previous_score)} → ${esc(w.new_score)}<br>${esc((w.provenance?.lineage || []).join(" → ") || w.family.replaceAll("_", " "))}</p>`).join("")}` : ""}</details></td></tr>`;
    }).join("")}</tbody></table></div><details class="deep-result-help"><summary>About these results</summary><p>Saved across runs and restarts. Each function shows its first recorded match percentage and best deep-permuter result. Improvement is measured in percentage points. Lower scores are better. Rewrite details cover the latest 50 improvements; older evidence stays stored locally.</p></details>` : '<p class="deep-metric-empty">No improvements yet. Verified results will appear here.</p>') + "</div>";
  resultHost.querySelectorAll(".compiler-table").forEach((t,i) => { if (scrollPositions[i]) [t.scrollTop,t.scrollLeft] = scrollPositions[i]; });
  resultHost.querySelectorAll("details[data-result-detail]").forEach(d => { d.open = !!resultDetailsOpen.get(d.dataset.resultDetail); });
  resultHost.querySelectorAll("[data-deep-sort]").forEach(button => { button.onclick = () => {
    const key = button.dataset.deepSort;
    resultHost.dataset.sortDirection = key === sortKey ? descending ? "asc" : "desc" : key === "function" ? "asc" : "desc";
    resultHost.dataset.sortKey = key;
    renderDeepImprovementTable(status, resultHost);
  }; });
  resultHost.querySelectorAll("[data-deep-result]").forEach(button => {
    button.onclick = () => { closeDialog(); openFn(rows[Number(button.dataset.deepResult)].function); };
  });
}
// What "Functions at a time" means when it is left empty depends on the mode: the app's cores less two in balanced mode, and
// in maximum throughput one and a half per core (each is a process of its own that mostly waits for its compiles).
let deepSweepThreadDefaults = {};
function renderDeepThreadPlaceholder() {
  const count = $("deepSweepMaximum").checked ? deepSweepThreadDefaults.maximum || deepSweepThreadDefaults.balanced : deepSweepThreadDefaults.balanced;
  $("deepSweepThreads").placeholder = count ? `auto (${count})` : "auto";
}
function renderDeepOptionsSummary() {
  if (typeof renderDeepThreadPlaceholder === "function") renderDeepThreadPlaceholder();
  const minutes = Number($("deepSweepMinutes").value) || 5;
  const allRepairs = $("deepSweepAllRepairs").checked;
  $("deepSweepMinutes").disabled = $("deepSweepVariants").disabled = allRepairs;
  $("deepSweepMinutes").required = $("deepSweepVariants").required = !allRepairs;
  if ($("deepSweepBudgetFields")) $("deepSweepBudgetFields").hidden = allRepairs;
  // The cloud run searches the same way: with every repair on, it has no per-function minutes or candidates
  // (each function runs in hour-long chunks until its repairs run out, it matches or the run's time is up).
  if ($("offloadBudgetFields")) $("offloadBudgetFields").hidden = allRepairs;
  if ($("offloadOptions")) $("offloadOptions").textContent = "Uses the Deep permuter's search options above (Try every known repair, compiler profiles, threads per function, Maximum throughput)." + (allRepairs
    ? " Every repair is on, so a function has no time or candidate limit of its own: it runs in hour-long chunks, each going on where the last stopped, until its repairs run out, it matches or the run's time limit comes."
    : "");
  if ($("deepSweepFirstLook")) $("deepSweepFirstLook").disabled = !allRepairs;
  $("deepSweepOptionsSummary").textContent = `${allRepairs ? "every known repair" : `${minutes} min`} per function${$("deepSweepMaximum").checked ? " · maximum CPU" : ""}${$("deepSweepRankCandidates").checked ? " · CPU ranking" : ""}${$("deepSweepLoop").checked ? " · looping" : ""}`;
}
function setDeepRunVisibility(running) {
  $("deepSweepSettings").disabled = running;
  renderDeepOptionsSummary();
  if (S.dialogKind === "deep-options") {
    $("deepSweepOptionsDone").disabled = running && !!$("deepSweepOptionsDone").dataset.start;
    $("deepSweepOptionsHelp").textContent = running
      ? "These settings are in use. Stop the search to change them."
      : "Changes apply when you start the next search.";
  }
  for (const id of ["deepActivitySection", "deepSweepLogSection"]) $(id).hidden = !running;
}
function renderDeepQueueState(status) {
  if (status.control_only === true) status = {...deepSweepSnapshot, ...status, statistics_pending:status.statistics_pending ?? deepSweepSnapshot?.statistics_pending ?? true};
  if (status.control_only !== true && status.statistics_pending == null) status = {...status, statistics_pending:false};
  const seconds = Math.max(status.runtime_seconds || 0, deepSweepSnapshot?.runtime_seconds || 0);
  status = {...status, runtime_seconds:seconds};
  deepSweepSnapshot = status;
  const runtime = $("deepSweepRuntime"), wholeSeconds = Math.floor(seconds);
  const hours = Math.floor(wholeSeconds / 3600);
  const minutes = Math.floor(wholeSeconds / 60) % 60;
  runtime.hidden = !seconds && status.state !== "running";
  runtime.textContent = `Total runtime: ${hours ? hours + "h " : ""}${minutes || hours ? minutes + "m " : ""}${wholeSeconds % 60}s`;
  renderDeepMetricDrawer();
  const running = status.state === "running", left = status.queue_left || 0;
  setDeepRunVisibility(running);
  // A previous job's error must never contradict the current live state.
  $("deepSweepStatus").textContent = "";
  $("deepSweepStatus").hidden = true;
  const error = running ? "" : (status.error || "").replace(/^(?:Deep pass stopped:\s*)+/i, "");
  const stopped = status.state === "cancelled" || /^Deep pass stopped(?:[.!]|$)/i.test(error);
  const rotated = status.queue_rotated || 0, blocked = status.queue_blocked || 0, waiting = status.awaiting_source || 0;
  const active = running ? (status.progress?.workers || []).length : 0;
  const preparation = status.progress?.preparation;
  const preparing = running && preparation && !preparation.done;
  $("deepSweepEligible").textContent = preparation ? (preparation.eligible || 0).toLocaleString() : "—";
  const done = status.completed ?? status.queue_done ?? 0, queueDone = status.queue_done || 0, total = queueDone + left + blocked;
  $("deepSweepQueueState").dataset.state = running ? "running" : stopped ? "stopped" : error ? "error" : "idle";
  $("deepSweepQueueTitle").textContent = running ? ""
    : stopped ? "Search stopped" : error ? "Search needs attention" : left && status.has_activity ? `Paused — ${left} function${left === 1 ? "" : "s"} available`
    : blocked ? "Paused — remaining functions need attention" : status.statistics_pending ? "Ready to search" : status.has_activity ? "Finished — no eligible functions left" : "Ready to search";
  const waitingForWork = running && !active && status.progress?.phase === "waiting for host claims or scored C";
  $("deepSweepQueueReason").textContent = running
    ? waitingForWork ? "Waiting for available functions or saved C. The queue is checked automatically." : ""
    : stopped ? "Your improvements and completed searches are saved." : error ? error : left ? `${rotated ? `${rotated} paused early without further progress. ` : ""}Continue gives remaining functions a fresh search; completed turns stay saved.`
    : blocked ? "Open the reasons below, fix the affected functions, then run again."
    : waiting ? "Start a search to try recovering missing saved C automatically."
    : status.statistics_pending ? "Saved totals are loading. You can start a search now." : status.has_activity ? "Each eligible function finished a bounded turn. Run again repeats completed turns to try more rewrites." : "Start with untested or changed functions that have saved C.";
  $("deepSweepQueueReason").hidden = running ? !waitingForWork : !error && !stopped && !blocked && !waiting;
  $("deepSweepStart").hidden = running;
  $("deepSweepStart").textContent = left && status.has_activity ? "Continue search" : status.has_activity ? "Run again" : "Start search";
  $("deepSweepStart").disabled = false;
  $("deepSweepStop").hidden = !running;
  if (!running) { $("deepSweepStop").disabled = false; $("deepSweepStop").textContent = "Stop"; }
  $("deepSweepReset").disabled = running;
  $("deepSweepActive").textContent = status.statistics_pending && !running ? "—" : active.toLocaleString();
  $("deepSweepDone").textContent = status.statistics_pending ? "—" : done.toLocaleString();
  $("deepSweepLeft").textContent = left.toLocaleString();
  for (const [id, count] of [["Paused", rotated], ["Blocked", blocked]]) {
    $("deepSweep" + id).textContent = count.toLocaleString();
    $("deepSweep" + id + "Group").hidden = !count;
  }
  const recovering = running && status.progress?.phase === "Rechecking saved matches";
  const recoveryTotal = recovering ? status.progress.total || 0 : 0;
  const checked = status.progress?.functions_tested, liveMatches = status.progress?.matches;
  const run = running && status.loop ? `Pass ${status.progress?.cycle || 1} (looping)` : running ? "This run" : "Last run";
  $("deepSweepBar").max = Math.max(1, recovering ? recoveryTotal : total);
  $("deepSweepBar").value = recovering ? status.progress.completed || 0 : queueDone;
  $("deepSweepBar").ariaLabel = recovering ? "Rechecking saved matches" : "Saved completed search turns";
  $("deepSweepBar").hidden = recovering ? !recoveryTotal : !total || !status.has_activity || status.statistics_pending;
  const savedProgress = status.statistics_pending ? "Loading saved totals…"
    : total && status.has_activity
    ? `Saved progress: ${queueDone.toLocaleString()} of ${total.toLocaleString()} search turns completed · ${left.toLocaleString()} remaining${blocked ? ` · ${blocked.toLocaleString()} need attention` : ""}`
    : "";
  const emptyProgress = running ? preparing ? "" : "Preparing search…"
    : status.has_activity ? "No eligible functions remaining." : "No searches yet.";
  $("deepSweepProgressText").textContent = [
    savedProgress,
    recovering ? recoveryTotal
      ? `Rechecking saved matches: ${(status.progress.completed || 0).toLocaleString()} / ${recoveryTotal.toLocaleString()} · ${status.progress.matched || 0} recovered`
      : "Looking for saved matches…" : "",
    checked != null ? `${run}: ${checked.toLocaleString()} functions checked` : "",
    running && liveMatches != null ? `${liveMatches.toLocaleString()} ${liveMatches === 1 ? "match" : "matches"} this run` : "",
    waiting ? `${waiting.toLocaleString()} waiting for saved C` : "",
  ].filter(Boolean).join(" · ") || emptyProgress;
  $("deepSweepLoadingBar").hidden = recovering ? !!recoveryTotal : preparing || !(status.statistics_pending || (running && !total));
  $("deepSweepLoadingBar").ariaLabel = recovering ? "Looking for saved matches"
    : status.statistics_pending ? "Loading saved search totals" : "Searching functions";
  if (status.statistics_pending) {
    for (const id of ["deepSweepMatched", "deepSweepImproved", "deepSweepDone", "deepSweepLeft"]) $(id).textContent = "—";
    $("deepSweepStart").textContent = "Start search";
  }
}

async function renderDeepSweep() {
  const slug = S.slug;
  if (!slug) return;
  const panel = $("deepSweepPanel");
  if (panel.dataset.slug !== slug) {
    if (S.dialogKind === "deep-options") closeDialog();
    const settings = $("deepSweepSettings");
    delete settings.dataset.editedSlug;
    for (const input of settings.querySelectorAll("input")) {
      if (input.type === "checkbox") input.checked = input.defaultChecked;
      else input.value = input.defaultValue;
    }
    clearTimeout(deepSweepRetryTimer);
    if (deepSweepFollowing) deepSweepFollowing.finish();
    deepSweepFollowing = null;
    panel.dataset.slug = slug;
    deepSweepProjectVersion++;
    deepSweepSnapshot = null;
    $("deepSweepThroughput").hidden = true; $("deepSweepThroughput").textContent = "";
    deepMetricRows = [];
    deepDoneRows = null; deepDoneSlug = null; deepDoneLoading = false; deepDoneError = "";
    renderDeepMetricDrawer();
    delete panel.dataset.loadedSlug;
    for (const id of ["deepSweepBar", "deepActivitySection", "deepSweepLogSection"]) $(id).hidden = true;
    $("deepActivity").replaceChildren();
    $("deepSweepAttention").hidden = true;
    $("deepSweepAttentionList").replaceChildren();
    $("deepSweepLog").replaceChildren();
    renderDeepQueueState({control_only:true, statistics_pending:true});
    $("deepSweepQueueTitle").textContent = "Getting ready…";
    $("deepSweepStatus").textContent = "";
    $("deepSweepStart").disabled = false;
    $("deepSweepQueueReason").textContent = "Loading saved progress. You can start a search now.";
    $("deepSweepStop").hidden = true;
    $("deepSweepStop").disabled = false; $("deepSweepStop").textContent = "Stop";
    $("deepSweepStart").hidden = false;
    $("deepSweepActive").textContent = "—";
    $("deepSweepRecipes").replaceChildren();
    $("deepSweepDone").textContent = "—";
    $("deepSweepBar").value = 0;
    $("deepSweepProgressText").textContent = "";
    $("deepSweepLeft").textContent = "—";
  }
  const version = deepSweepProjectVersion;
  if (panel.dataset.resetting === slug || panel.dataset.statusLoading === slug) return;
  panel.dataset.statusLoading = slug;
  panel.dataset.statusVersion = String(version);
  const controller = new AbortController();
  const timeout = setTimeout(() => controller.abort(), 15000);
  let controlsLoaded = false;
  try {
    const control = await api(`/api/permuter/pass?slug=${encodeURIComponent(slug)}&view=control`, {signal:controller.signal});
    if (S.slug !== slug || version !== deepSweepProjectVersion || panel.dataset.resetting === slug) return;
    controlsLoaded = true;
    const status = {...deepSweepSnapshot, ...control, statistics_pending:deepSweepSnapshot?.statistics_pending !== false};
    if (panel.dataset.loadedSlug !== slug && $("deepSweepSettings").dataset.editedSlug !== slug) {
      panel.dataset.loadedSlug = slug;
      $("deepSweepMinutes").value = status.minutes;
      $("deepSweepVariants").value = status.max_variants;
      $("deepSweepProfiles").value = status.compiler_profiles || 1;
      $("deepSweepThreads").value = status.threads || "";
      $("deepSweepFunctionThreads").value = status.threads_per_function || 1;
      $("deepSweepMaximum").checked = !!status.maximum_throughput;
      $("deepSweepRankCandidates").checked = !!status.rank_candidates;
      $("deepSweepAllRepairs").checked = status.all_repairs !== false;
      if ($("deepSweepFirstLook")) $("deepSweepFirstLook").checked = status.first_look !== false;
      $("deepSweepOrder").value = status.function_order || "smart";
      $("deepSweepCompileSlots").value = status.compile_slots || "";
      $("deepSweepRepeat").checked = false;
      $("deepSweepLoop").checked = !!status.loop;
    }
    renderDeepQueueState(status);
    renderDeepActivity(status.state === "running" ? status.progress || {} : {...(status.progress || {}), workers:[]});
    deepSweepThreadDefaults = {balanced:status.threads_default, maximum:status.threads_default_maximum};
    renderDeepThreadPlaceholder();
    if (status.state === "running" && deepSweepFollowing?.job !== status.job) followDeepSweep(slug, status.job);
    clearTimeout(timeout);
    const totalsTimeout = setTimeout(() => controller.abort(), 15000);
    try {
      const totals = await api(`/api/permuter/pass?slug=${encodeURIComponent(slug)}`, {signal:controller.signal});
      if (S.slug !== slug || version !== deepSweepProjectVersion || panel.dataset.resetting === slug) return;
      // Job updates can arrive while saved statistics are loading. Keep their newer state.
      const live = deepSweepSnapshot || {};
      const combined = {...totals, statistics_pending:false};
      if (live.job === totals.job) Object.assign(combined, {state:live.state, progress:live.progress, error:live.error});
      renderDeepSweepResults(combined);
      renderDeepQueueState(combined);
      if (combined.state === "running" && deepSweepFollowing?.job !== combined.job) followDeepSweep(slug, combined.job);
    } finally { clearTimeout(totalsTimeout); }
    clearTimeout(deepSweepRetryTimer);
  } catch (error) {
    if (S.slug === slug && version === deepSweepProjectVersion) {
      if (!controlsLoaded) {
        if (deepSweepSnapshot?.state === "running") {
          $("deepSweepQueueTitle").textContent = "Running — reconnecting to progress updates";
        } else {
          $("deepSweepQueueTitle").textContent = "Reconnecting to search…";
          $("deepSweepQueueReason").textContent = "Progress updates are delayed. Retrying automatically; you can still start a search.";
        }
        if (!deepSweepFollowing && deepSweepSnapshot?.state !== "running") { $("deepSweepStart").hidden = false; $("deepSweepStart").disabled = false; }
      } else if (deepSweepSnapshot?.statistics_pending) {
        $("deepSweepQueueReason").textContent += " Saved totals are still loading and will update automatically.";
      }
      $("deepSweepQueueReason").hidden = false;
      retryDeepUpdates(slug, version);
    }
  } finally {
    clearTimeout(timeout);
    if (panel.dataset.statusLoading === slug && panel.dataset.statusVersion === String(version)) delete panel.dataset.statusLoading;
  }
}
async function followDeepSweep(slug, job) {
  if (deepSweepFollowing) deepSweepFollowing.finish();
  for (const id of ["deepSweepBar", "deepActivitySection", "deepSweepLogSection"]) $(id).hidden = false;
  const host = $("deepSweepLog"), log = document.createElement("pre");
  log.className = "joblog";
  host.textContent = ""; host.append(log);
  const section = $("deepSweepLogSection");
  section.ontoggle = async () => {
    if (!section.open || S.slug !== slug) return;
    try {
      const state = await api(`/api/job?id=${job}`);
      if (section.open && S.slug === slug && host.contains(log)) log.textContent = state.log.join("\n");
    } catch (error) {
      if (section.open && S.slug === slug && host.contains(log)) showJobError(log, error.message);
    }
  };
  $("deepSweepStart").hidden = true;
  $("deepSweepStop").hidden = false;
  $("deepSweepReset").disabled = true;
  const done = beginWork(log, "Deep permutation pass", [], "Deep pass finished");
  let finished = false;
  const following = {job, finish: () => { if (!finished) { finished = true; done(); } }};
  deepSweepFollowing = following;
  renderDeepQueueState({...deepSweepSnapshot, state:"running"});
  try {
    await followJob(job, log, (_, state) => {
      const progress = state.progress || {};
      if (S.slug !== slug || deepSweepFollowing !== following) return;
      if (document.hidden || (S.tab && S.tab !== "matching")) return;
      renderDeepActivity((state.state || deepSweepSnapshot?.state) !== "running" ? {...progress, workers:[]} : progress);
      if (deepSweepSnapshot?.state === "running") {
        renderDeepQueueState({...deepSweepSnapshot, state:state.state || "running", progress, error:state.error || ""});
      }
    }, () => S.slug === slug && deepSweepFollowing === following, () => section.open);
  } catch (error) {
    if (S.slug === slug && deepSweepFollowing === following) {
      if (error.job) showJobError(log, error.message);
      else {
        following.reconnecting = true;
        $("deepSweepQueueTitle").textContent = "Reconnecting to progress updates…";
        $("deepSweepQueueReason").textContent = "The search may still be running. Updates will reconnect automatically; Stop remains available.";
        $("deepSweepQueueReason").hidden = false;
        retryDeepUpdates(slug, deepSweepProjectVersion);
      }
    }
  }
  finally {
    following.finish();
    if (deepSweepFollowing === following) {
      deepSweepFollowing = null;
      if (S.slug === slug && !following.reconnecting) { setDeepRunVisibility(false); renderDeepSweep(); }
    }
  }
}
$("deepSweepBlockedGroup").onclick = () => openDeepMetric("attention");
$("deepSweepMetricMatched").onclick = () => openDeepMetric("matched");
$("deepSweepMetricImproved").onclick = () => openDeepMetric("improved");
$("deepSweepMetricDone").onclick = () => openDeepMetric("done");
$("deepSweepMetricActive").onclick = () => openDeepMetric("active");
$("deepSweepMetricEligible").onclick = () => openDeepMetric("eligible");
$("deepSweepOptions").onclick = () => openDeepOptions();
$("deepSweepStart").onclick = () => {
  if (!$("deepSweepStart").disabled) openDeepOptions($("deepSweepStart").textContent);
};
async function startDeepSweep() {
  if ($("deepSweepStart").disabled || $("deepSweepSettings").disabled) return;
  $("deepSweepPanel").open = true;
  const slug = S.slug, log = $("deepSweepLog");
  deepSweepProjectVersion++; clearTimeout(deepSweepRetryTimer);
  delete $("deepSweepPanel").dataset.statusLoading;
  setDeepRunVisibility(true);
  $("deepSweepQueueTitle").textContent = "Starting search…";
  $("deepSweepLoadingBar").hidden = false;
  $("deepSweepLoadingBar").ariaLabel = "Starting search";
  const done = beginWork(log, "Starting deep pass", [$("deepSweepStart")], "Deep pass started");
  let job = null;
  const runAgain = deepSweepSnapshot?.has_activity && !deepSweepSnapshot.queue_left && !!deepSweepSnapshot.queue_done;
  try {
    const allRepairs = $("deepSweepAllRepairs").checked;
    const body = {slug, action:"start", compiler_profiles:Number($("deepSweepProfiles").value), repeat:$("deepSweepRepeat").checked || runAgain, loop:$("deepSweepLoop").checked, threads:Number($("deepSweepThreads").value) || 0, threads_per_function:Number($("deepSweepFunctionThreads").value), maximum_throughput:$("deepSweepMaximum").checked, rank_candidates:$("deepSweepRankCandidates").checked, all_repairs:allRepairs, first_look:$("deepSweepFirstLook").checked, compile_slots:Number($("deepSweepCompileSlots").value) || 0, function_order:$("deepSweepOrder").value};
    if (!allRepairs) { body.minutes = Number($("deepSweepMinutes").value); body.max_variants = Number($("deepSweepVariants").value); }
    const result = await api("/api/permuter/pass", {method:"POST", body});
    job = result.job;
    if (S.slug === slug) renderDeepQueueState(result);
  } catch (error) {
    showJobError(log, error.message);
    if (S.slug === slug) {
      setDeepRunVisibility(false);
      $("deepSweepLoadingBar").hidden = true;
      $("deepSweepQueueTitle").textContent = "Search could not start";
      $("deepSweepQueueReason").textContent = error.message;
      $("deepSweepQueueReason").hidden = false;
    }
  }
  finally { done(); }
  if (job && S.slug === slug) { $("deepSweepStop").hidden = false; followDeepSweep(slug, job); }
}
$("deepSweepStop").onclick = async () => {
  const button = $("deepSweepStop");
  if (button.disabled) return;
  button.disabled = true; button.textContent = "Stopping…";
  const slug = S.slug, job = deepSweepSnapshot?.job;
  try {
    const status = await api("/api/permuter/pass", {method:"POST", body:{slug, action:"stop"}});
    if (S.slug === slug && deepSweepSnapshot?.job === job && deepSweepSnapshot?.state === "running") {
      renderDeepQueueState(status);
    }
  } catch (error) {
    if (S.slug !== slug || deepSweepSnapshot?.job !== job) return;
    button.disabled = false; button.textContent = "Stop";
    $("deepSweepQueueReason").textContent = "Could not stop: " + error.message;
    $("deepSweepQueueReason").hidden = false;
    showJobError($("deepSweepLog"), error.message);
  }
};

$("deepSweepReset").onclick = async () => {
  const button = $("deepSweepReset"), panel = $("deepSweepPanel");
  if (button.disabled || panel.dataset.resetting) return;
  if (!confirm("Reset this project’s deep permuter totals and visible improvement lists? Saved code, matches, completed passes and rewrite evidence are kept. Stop active deep searches first.")) return;
  const slug = S.slug, log = $("deepSweepStatus");
  log.hidden = false;
  panel.dataset.resetting = slug;
  deepSweepProjectVersion++; // Discard status requests that started before this reset.
  const previousLabel = button.innerHTML;
  button.innerHTML = '<span class="spin-dot" aria-hidden="true"></span> Resetting…';
  button.setAttribute("aria-busy", "true");
  const done = beginWork(log, "Resetting deep permuter metrics", [button, $("deepSweepStart")], "Metrics reset");
  try {
    const status = await api("/api/permuter/pass", {method:"POST", body:{slug, action:"reset-metrics"}});
    if (S.slug === slug) { renderDeepSweepResults(status); renderDeepQueueState(status); renderDeepActivity({}); }
  } catch (error) { showJobError(log, error.message); }
  finally {
    done();
    delete panel.dataset.resetting;
    button.innerHTML = previousLabel;
    button.removeAttribute("aria-busy");
  }
};
