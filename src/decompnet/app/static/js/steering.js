"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ drawers, keys */
/* A drawer (the function, a dialog) takes the keyboard while it's open and gives it back where it was when it closes:
   whoever works with the keyboard isn't left at the top of the page. */
function releaseDialogContent() {
  const cleanup = S.dialogCleanup;
  S.dialogCleanup = null;
  if (cleanup) cleanup();
}
function showDrawer(id) {
  const d = $(id);
  if (d.hidden) S[id + "From"] = document.activeElement;
  d.hidden = false;
  document.body.classList.add("locked");
  const field = id === "dialog" && [...d.querySelectorAll(".drawer-body input, .drawer-body textarea, .drawer-body select")].find((x) => x.offsetParent);
  if (!d.contains(document.activeElement)) (field || d.querySelector("[data-close]")).focus();
}
function hideDrawer(id) {
  const d = $(id);
  if (d.hidden) return;
  if (id === "drawer") { if (typeof cancelFunctionRead === "function") cancelFunctionRead(); giveBack(null); S.fn = null; S.fnDetail = null; S.fnNav = (S.fnNav || 0) + 1; if (S.map.length) drawMap(); }
  if (id === "dialog") { releaseDialogContent(); if(typeof stopRomAssetAudio=== "function")stopRomAssetAudio(); S.dialogKind = ""; }
  d.hidden = true;
  if ($("drawer").hidden && $("dialog").hidden) document.body.classList.remove("locked");
  const back = S[id + "From"];
  if (back && back.isConnected && !back.closest("[hidden]")) back.focus();
}
function closeAll() {
  hideDrawer("dialog");
  hideDrawer("drawer");
  S.fn = null;
}
document.querySelectorAll(".drawer").forEach((d) => {
  d.addEventListener("click", (e) => {
    if (e.target === d || e.target.closest("[data-close]")) hideDrawer(d.id);
  });
});
document.addEventListener("keydown", (e) => {
  if (e.key === "Escape") {
    if (!$("launchPop").hidden) hideLaunch(true);
    else if (!$("notifPanel").hidden) closeNotes();
    else if (!$("dialog").hidden) hideDrawer("dialog");
    else hideDrawer("drawer");
    return;
  }
  // what looks like a button and isn't one (a function's card on the overview) works like one from the keyboard
  if ((e.key === "Enter" || e.key === " ") && e.target.matches("[role=button]:not(button)")) { e.preventDefault(); e.target.click(); return; }
  if (e.target.closest("input, textarea, select") || e.metaKey || e.ctrlKey || e.altKey) return;  // typing
  if (!$("drawer").hidden && (e.key === "j" || e.key === "k")) { e.preventDefault(); stepFn(e.key === "j" ? 1 : -1); return; }
  if (e.key === "/" && S.slug && $("drawer").hidden) {
    e.preventDefault();
    if (S.tab !== "functions") location.hash = `#/p/${S.slug}/functions`;
    setTimeout(() => $("fnSearch").focus(), 50);
  }
});

function cmdBox(cmd) {
  return `<div class="cmd"><code>${esc(cmd)}</code><button type="button" data-copy="${esc(cmd)}">Copy</button></div>`;
}
function wireCopies(root) {
  root.querySelectorAll("[data-copy]").forEach((b) => { b.onclick = () => navigator.clipboard.writeText(b.dataset.copy).then(() => { b.textContent = "Copied"; setTimeout(() => (b.textContent = "Copy"), 1500); }); });
}

/* The side panel for one task (decompiling together, the export, a rename...). `kind` says which, for what keeps it
   up to date while it's open. */
function dialog(title, html, kind = "") {
  releaseDialogContent();
  $("dialogBody")._romAssetBusy=false;
  if(typeof stopRomAssetAudio=== "function")stopRomAssetAudio();
  $("dialogBody").classList.remove("rom-region-body");
  $("dialogTitle").textContent = title;
  $("dialogSubtitle").hidden = true;
  $("dialogSubtitle").textContent = "";
  $("dialogBody").innerHTML = html;
  $("dialogBody")._html = null;  // (setHtml's memory of what another panel showed here)
  S.dialogKind = kind;
  showDrawer("dialog");
  wireCopies($("dialogBody"));
  return $("dialogBody");
}
const closeDialog = () => hideDrawer("dialog");

$("joinBtn").onclick = openJoin;

/* The window asks the page before it closes (app/gtkwindow.py). Nothing working: quit. Helpers or a job working:
   the user chooses between stopping them and quitting, and keeping them working without the window. The answer
   "wait" tells the window the page takes it from here; if this throws, the window closes by itself. */
function decompClose() {
  api("/api/close").then((st) => {
    if (!st.busy) return api("/api/close", { method: "POST", body: {} });
    const what = st.helpers ? `${plural(st.helpers, "worker")} ${st.helpers === 1 ? "is" : "are"} still active on your games.`
      : "Background work is still running.";
    const workers = st.workers || [], tasks = st.tasks || [];
    const context = (workers.length ? `<div class="compiler-table"><table><thead><tr><th>Worker</th><th>Project</th><th>Status</th></tr></thead><tbody>${workers.map(w => `<tr><td class="mono">${esc(w.name)}</td><td>${esc(w.project)}</td><td>${esc(w.state)}${w.why ? `<br><span class="muted small">${esc(w.why)}</span>` : ""}</td></tr>`).join("")}</tbody></table></div>` : "")
      + (tasks.length ? `<h3>Background tasks</h3><ul>${tasks.map(t => `<li>${esc(t.name)}${t.phase ? ` · ${esc(t.phase)}` : ""}${t.function ? ` · ${esc(t.function)}` : ""}</li>`).join("")}</ul>` : "");
    const back = st.tray ? "The decompdecomp icon in the tray brings the window back." : "Open decompdecomp again to come back to them.";
    const body = dialog("Close decompdecomp?", `<p>${what}</p>${context}
      <p class="muted small">They can keep working without the window. ${back}</p>
      <div class="row"><button class="ghost" id="closeKeep" type="button">Keep them working</button>
        <button class="primary" id="closeQuit" type="button">Stop them and quit</button>
        <button class="ghost" data-close type="button">Cancel</button></div>`);
    body.querySelector("#closeKeep").onclick = () => api("/api/close", { method: "POST", body: { keep: true } }).catch((e) => toast(esc(e.message), "err"));
    body.querySelector("#closeQuit").onclick = () => api("/api/close", { method: "POST", body: {} }).catch((e) => toast(esc(e.message), "err"));
    body.querySelector("#closeQuit").focus();
  }).catch(() => api("/api/close", { method: "POST", body: {} }));
  return "wait";
}

/* ------------------------------------------------------------------ steering: instructions, what waits for you */
function renderSteering(ov) {
  const sp = ov.spend;
  const n = ov.helper_matches || 0;
  $("spendLine").textContent = sp && sp.usd ? `· ${money(sp.usd)} spent${n ? ` · ${money(sp.usd / n)}/match` : ""}`
    : sp && sp.tokens ? `· ${(sp.tokens / 1000).toFixed(0)}k tokens` : "";
  $("instrState").textContent = ov.instructions ? "agents get these" : "none yet";
  // a project-mode game's matched C is its own git project's files: Save now writes its best attempts (#43)
  $("saveTitle").textContent = ov.kind === "fork" ? "Save the closest attempts" : "Save your progress";
  $("saveAbout").hidden = ov.kind === "fork";
  $("saveAboutFork").hidden = ov.kind !== "fork";
  $("repositorySync").hidden = false;
  if (typeof renderRepositoryControls === "function") renderRepositoryControls();
  $("repositorySyncActions").hidden = ov.kind === "fork";
  $("repositorySyncHelp").hidden = ov.kind === "fork";
  $("repositorySyncTitle").textContent = ov.kind === "fork" ? "Push your project commits" : "Version history and sharing";
  $("repositorySyncAbout").textContent = ov.kind === "fork" ? "Review and push existing project commits to origin. Uncommitted changes stay local." : "Keep a local history of your work. Connect a remote to share commits.";
  loadRepositoryFolder(S.slug);
  if (typeof refreshRepositorySetup === "function") refreshRepositorySetup();
  refreshRepositoryPush();
  if (typeof refreshPullRequests === "function") refreshPullRequests();
  renderRepositoryAutoCommit(ov.auto_commit);
  if (typeof renderRepositoryScoreCommits === "function") renderRepositoryScoreCommits(ov.score_commits);
  if (typeof renderRepositoryAutoPush === "function") renderRepositoryAutoPush(ov.auto_push);
  renderKnowledge();
  // what agents can't change themselves: where a function ends, and suggestions; a compiler's are in Settings → Compiler
  const sg = (ov.suggestions || []).filter((s) => !s.toolchain), bd = ov.boundaries || [], proposed = ov.proposals || 0;
  $("suggestPanel").hidden = !sg.length && !bd.length && !proposed;
  // (changes agents proposed: their count opens the drawer that lists them, js/agent-proposals.js)
  const proposals = proposed ? `<div class="note">${saidHead("agents propose", [], 0, true)}
    <button class="link-btn" type="button" data-open-proposals>${plural(proposed, "change")} waiting for your approval</button>: functions to set aside and boundaries to fix, each with the agents' evidence. Nothing changes until you approve it.</div>` : "";
  setHtml($("suggestList"), proposals + bd.map((r) => `<div class="note">${saidHead("where a function ends", [r.agent], r.t, true)}
    <b class="mono">${esc(r.function)}</b> ends at <span class="mono">${hex8(r.end)}</span>: the ${r.cut} bytes after it aren't code. ${esc(r.reason)}
    <p class="small muted mono">after ${hex8(r.end)}: ${esc(r.rest)}</p>
    <div class="row"><button class="primary small-btn" type="button" data-bapply="${r.id}">Cut it there</button><button class="ghost small-btn" type="button" data-bdismiss="${r.id}">Dismiss</button></div></div>`).join("") + sg.map(suggestionHtml).join(""));
  if (S.tab === "settings") renderCompilerWaiting(ov);
}
let repositoryAutoCommitBusy = false;
let repositoryAutoCommitState = {};
let repositoryAutoCommitSlug = null;
function renderRepositoryAutoCommit(state = {}) {
  if (repositoryAutoCommitBusy) return;
  if (repositoryAutoCommitSlug !== S.slug) {
    repositoryAutoCommitSlug = S.slug;
    $("repositoryAutoCommitLog").textContent = "";
    $("repositoryAutoCommitLog").hidden = true;
  }
  repositoryAutoCommitState = state;
  $("repositoryAutoCommit").checked = !!state.enabled;
  $("repositoryPolishedCommit").checked = !!state.polished_enabled;
  $("repositoryAutoCommitDetails").hidden = !state.pending;
  $("repositoryAutoCommitDetails").textContent = `Pending commits (${state.pending || 0})`;
  const status = $("repositoryAutoCommitState");
  status.textContent = state.error || (state.awaiting_checkout
    ? `${state.pending || 0} pending · Automatic commits start once a Git checkpoint is linked.`
    : state.enabled || state.polished_enabled
    ? `${state.pending || 0} pending · ${state.last_commit ? "Last commit: " + state.last_commit.slice(0, 8) : "Waiting for new matches or polished functions."}`
    : "Off. Matches and polished functions will not be committed automatically.");
  const sync = state.enabled && state.repository_sync;
  if (sync && !state.error) {
    // A full repository's build (src/, build.json, the ByteMatch report) follows the committed matches.
    const note = sync.error ? `Build sync: ${sync.error}`
      : sync.paused ? "Build sync paused; it resumes when automatic commits are turned on again."
      : sync.phase ? `Build sync: ${sync.phase}`
      : sync.last_run ? `Build sync: ${sync.accepted || 0} match(es) added${sync.skipped ? `, ${sync.skipped} skipped` : ""} at ${new Date(sync.last_run * 1000).toLocaleTimeString()}${sync.last_commit ? " · " + sync.last_commit.slice(0, 8) : ""}.`
      : "";
    if (note) status.textContent += ` · ${note}`;
    if (sync.in_c != null) status.textContent += ` · C in build: ${sync.in_c.toLocaleString()} of ${sync.matched.toLocaleString()} matched`;
  }
  status.classList.toggle("err", !!state.error || !!(sync && sync.error));
}
$("repositoryAutoCommitDetails").onclick = () => {
  const state = repositoryAutoCommitState;
  dialog("Pending function commits", `<p>Matches use agent notes or “Match &lt;function&gt;”. Polished rewrites use “Polish &lt;function&gt;” and identify the polishing author.</p>${(state.items || []).map(item => `<p>${fnLink(item.name)}${item.agent || item.method ? `<br><span class="small muted">${esc([item.agent, item.method].filter(Boolean).join(" · "))}</span>` : ""}<br><span class="small muted">${esc(item.error || "Queued for the automatic commit worker.")}</span></p>`).join("")}<button class="ghost" type="button" data-close>Close</button>`);
};
for (const [id, kind] of [["repositoryAutoCommit", "match"], ["repositoryPolishedCommit", "polished"]]) $(id).onchange = async () => {
  const field = $(id), slug = S.slug, enabled = field.checked;
  repositoryAutoCommitBusy = true;
  const finish = beginWork($("repositoryAutoCommitLog"), "Saving automatic commit preference", [$("repositoryAutoCommit"), $("repositoryPolishedCommit")], "Automatic commit preference saved.");
  showJobError($("repositoryAutoCommitLog"), "");
  try {
    if (enabled && typeof prepareRepositoryCommits === "function") await prepareRepositoryCommits(slug, $("repositoryAutoCommitLog"));
    const state = await api("/api/repository-auto-commit", {method:"POST", body:{slug, enabled, kind, folder:(typeof repositorySaveRoot === "undefined" ? "" : repositorySaveRoot) || $("repositoryFolder").value.trim()}});
    if (S.slug === slug) {
      repositoryAutoCommitBusy = false;
      if (S.ov) S.ov.auto_commit = state;
      renderRepositoryAutoCommit(state);
    }
  } catch (error) {
    if (S.slug === slug) { field.checked = !enabled; showJobError($("repositoryAutoCommitLog"), error.message); }
  } finally {
    repositoryAutoCommitBusy = false; finish();
    if (S.slug !== slug) renderRepositoryAutoCommit(S.ov?.auto_commit);
    if (typeof refreshRepositorySetup === "function") { repositorySetupChecked = 0; refreshRepositorySetup(); }
  }
};

// Imported saves already remember their Git checkout; do not overwrite a path the user is editing.
function loadRepositoryFolder(slug) {
  const field = $("repositoryFolder"), hint = $("repositorySyncHint");
  if (field.dataset.slug === slug) return;
  field.dataset.slug = slug;
  field.value = "";
  field.dataset.progressFolder = "";
  const setMode = progress => {
    $("repositorySyncGo").textContent = progress ? "Review saved progress" : "Verify and update build files";
  };
  setMode(false);
  const defaultHint = "Commit or move any existing checkout changes first.";
  hint.textContent = defaultHint;
  field.oninput = () => {
    const progress = field.value.trim() === field.dataset.progressFolder;
    setMode(progress);
    hint.textContent = progress ? "App-saved progress can be committed; newer helper edits stay local." : defaultHint;
    refreshRepositoryPush(true);
  };
  api(`/api/repository-sync?slug=${encodeURIComponent(slug)}`).then(result => {
    if (S.slug !== slug || field.dataset.slug !== slug) return;
    if (!field.value) {
      field.value = result.folder || "";
      field.dataset.progressFolder = result.mode === "progress" ? field.value : "";
      setMode(result.mode === "progress");
      hint.textContent = result.message || defaultHint;
      refreshRepositoryPush(true);
    }
  }).catch(() => {});
}

/* What agents said, for the user to read (suggestions, what they learned): a status, who (as chips) and when on a
   line of their own, then what they said with its `code` and **bold**. It was one run of plain text, hard to tell
   where one agent's words ended and the next began. */
function saidHead(badge, agents, t, quiet = false) {
  return `<div class="said-head">${badge ? `<span class="said-badge${quiet ? " quiet" : ""}">${esc(badge)}</span>` : ""}${agents.map((a) => `<span class="said-who">${esc(a)}</span>`).join("")}${t ? `<time>${clock(t)}</time>` : ""}</div>`;
}
const saidText = (text) => `<div class="said-text">${miniMarkdown(text)}</div>`;
const tcName = (id) => (S.st?.toolchains || []).find((t) => t.id === id)?.name || id;
function suggestionHtml(s) {
  const ok = s.check && s.check.includes("matches the game");
  const single = s.function_scope?.function;
  return `<div class="note">${saidHead(s.agents.length > 1 ? `${s.agents.length} agents agree` : "suggested", s.agents, s.t, true)}${saidText(s.text)}
    ${s.check ? `<p class="said-check${ok ? " ok" : ""}">${ok ? "✓ " : ""}${esc(s.check)}</p>` : ""}
    ${s.toolchain ? `<p class="small muted">${single ? `Scope: ${esc(single)} only. Rechecks and saves its exact source, header and flags together; neighbours are unchanged.` : (s.ranges || []).length ? 'Scope: selected address ranges. Only functions whose settings change are checked.' : 'Scope: project default. This can require checking thousands of existing matches; use a range suggestion for a local change.'}</p>` : ''}
    <div class="row">${s.toolchain ? `<button class="primary small-btn" type="button" data-apply="${s.id}">Use ${esc(tcName(s.toolchain))} ${esc(s.flags.join(" "))}${single ? ` for ${esc(single)} only` : (s.ranges || []).length ? ` for ${plural(s.ranges.length, "part")}` : ""}</button>` : ""}<button class="ghost small-btn" type="button" data-dismiss="${s.id}">${s.toolchain ? "Not now" : "Dismiss"}</button></div></div>`;
}
function compilerSuggestionHtml(s) {
  const single = s.function_scope?.function;
  const scope = single ? `Only ${single}` : (s.ranges || []).length ? plural(s.ranges.length, "address range") : "Project default";
  const verified = (s.check || "").includes("matches the game");
  return `<article class="compiler-inbox-item">
    <div class="compiler-inbox-item-head"><h4>${esc(tcName(s.toolchain))}</h4><span class="said-badge quiet">${esc(scope)}</span></div>
    <code class="compiler-inbox-flags">${esc((s.flags || []).join(" "))}</code>
    ${saidHead("", s.agents || [], s.t, true)}
    <p class="small ${verified ? "ok" : "muted"}">${verified ? "✓ Matching C checked" : "Verification required"} · Existing matches are checked before applying.</p>
    <div class="row"><button class="primary small-btn" type="button" data-apply="${s.id}">Apply suggestion</button><button class="ghost small-btn" type="button" data-dismiss="${s.id}">Dismiss</button></div>
    <details class="compiler-inbox-evidence"><summary>Why this was suggested</summary>${saidText(s.text)}${s.check ? `<p class="small muted">${esc(s.check)}</p>` : ""}</details>
  </article>`;
}

$("suggestList").onclick = $("compilerWaiting").onclick = async (e) => {
  if (e.target.closest("[data-open-proposals]")) { openAgentProposals(); return; }
  const cut = e.target.closest("button[data-bapply], button[data-bdismiss]");
  if (cut) {
    const apply = cut.dataset.bapply != null;
    try {
      S.ov = await api("/api/boundary", { method: "POST", body: { slug: S.slug, id: Number(cut.dataset.bapply || cut.dataset.bdismiss), action: apply ? "apply" : "dismiss" } });
      renderStats(S.ov);
      toast(apply ? "Cut. The rest is set aside as not code." : "Dismissed.");
    } catch (err) { toast(esc(err.message), "err"); }
    return;
  }
  const dismissAll = e.target.closest('button[data-dismiss-all]');
  if (dismissAll) { await dismissWaitingSuggestions(dismissAll); return; }
  const batch = e.target.closest('button[data-apply-all]');
  if (batch) { await acceptWaitingSuggestions(batch); return; }
  const b = e.target.closest("button[data-apply], button[data-dismiss]");
  if (!b) return;
  const apply = b.dataset.apply != null;
  const slug = S.slug;
  if (apply) {
    const body = dialog("Applying compiler suggestion", `<p>Checking affected functions with the suggested compiler and flags. Existing matches must still match byte for byte; saved attempts are rescored before the settings are saved.</p>
      <p class="muted small">You can close this dialog; the checks will continue in the background.</p>
      <p class="small" data-suggestion-progress role="status">Preparing checks…</p>
      <progress class="deep-sweep-bar" data-suggestion-meter aria-label="Current compiler-check phase" max="100" value="0" hidden></progress>
      <pre class="log" id="suggestionApplyLog" aria-label="Compiler checks"></pre>
      <button class="ghost" type="button" data-close>Close</button>`);
    const log = body.querySelector("#suggestionApplyLog");
    const finish = beginWork(log, "Checking compiler settings and protecting existing matches", [b], "Compiler settings applied.");
    try {
      const { job } = await api("/api/suggestion", { method: "POST", body: { slug, id: Number(b.dataset.apply), action: "apply", background: true } });
      const overview = await followJob(job, log, (_lines, snapshot) => {
        const progress = snapshot.progress;
        if (!progress?.phase) return;
        const total = Number(progress.total || 0), done = Number(progress.done || 0);
        const percent = total ? Math.round(100 * done / total) : 100;
        body.querySelector('[data-suggestion-progress]').textContent = `${progress.phase} · ${done.toLocaleString()} / ${total.toLocaleString()} · ${percent}%${progress.affected != null ? ` · ${progress.affected.toLocaleString()} affected functions` : ''}`;
        const meter = body.querySelector('[data-suggestion-meter]'); meter.hidden=false; meter.value=percent;
        const waitingBar = log._workBar;
        if (waitingBar?.classList.contains('workbar')) waitingBar.hidden=true;
      });
      body.querySelector('[data-suggestion-progress]').textContent = 'Compiler settings applied; project progress saved.';
      body.querySelector('[data-suggestion-meter]').value = 100;
      // No overview: the settings are saved but the project view was still being prepared; load it on its own.
      const refreshed = overview || (S.slug === slug ? await api(`/api/project?slug=${encodeURIComponent(slug)}`)
        .catch(error => { toast(`Settings saved, but the page could not refresh: ${error.message}`); return null; }) : null);
      if (S.slug === slug && refreshed) {
        S.ov = refreshed;
        renderStats(S.ov);
        renderProjectSettings();
      }
      toast("Applied. Agents use the new settings from their next attempt.");
    } catch (err) { showJobError(log, err.message); }
    finally { finish(); }
    return;
  }
  try {
    const overview = await api("/api/suggestion", { method: "POST", body: { slug, id: Number(b.dataset.dismiss), action: "dismiss" } });
    if (S.slug === slug) {
      S.ov = overview;
      renderStats(S.ov);
      renderProjectSettings();
    }
    toast("Dismissed.");
  } catch (err) { toast(esc(err.message), "err"); }
};
// a disc's title is often only its serial (GTA San Andreas imports as SLES-52541): the user names it
$("phRename").onclick = () => {
  const body = dialog("Rename this project", `<label class="field"><span>Name</span><input id="renameText" maxlength="80" value="${esc(S.ov.title)}"></label>
    <p class="muted small">Only the name it shows by changes; its folder and history stay as they are.</p>
    <div class="row"><button class="primary" id="renameGo" type="button">Rename</button><button class="ghost" data-close type="button">Cancel</button></div>`);
  const input = body.querySelector("#renameText");
  input.select();
  const go = async () => {
    try {
      S.ov = await api("/api/title", { method: "POST", body: { slug: S.slug, title: input.value } });
      renderHeader(S.ov);
      closeDialog();
      loadNav();
    } catch (e) { toast(esc(e.message), "err"); }
  };
  body.querySelector("#renameGo").onclick = go;
  input.addEventListener("keydown", (e) => { if (e.key === "Enter") go(); });
};
/* What agents learned (app/knowledge.py): fetched now and then, not on every poll. */
const KNOWLEDGE_EVERY_MS = 30000;
let knowledgeView;
const knowledgePending = new Set();
async function renderKnowledge(force = false) {
  if (!force && S.knowAt && Date.now() - S.knowAt < KNOWLEDGE_EVERY_MS && S.knowSlug === S.slug) return;
  const request = {};
  const slug = S.slug;
  if (knowledgeView?.slug !== slug) {
    knowledgeView = {slug, groups: new Set(), data: null};
    setHtml($("knowList"), '<p class="small muted">Loading findings…</p>');
  }
  knowledgeView.request = request;
  S.knowAt = Date.now(); S.knowSlug = slug;
  try {
    const data = await api(`/api/knowledge?slug=${encodeURIComponent(slug)}`);
    if (S.slug !== slug || knowledgeView?.request !== request) return;
    knowledgeView.data = data;
    $("knowAuto").disabled = knowledgePending.has(slug);
    if (!knowledgePending.has(slug)) $("knowAuto").checked = data.auto;
    drawKnowledge();
  } catch (error) {
    if (S.slug === slug && knowledgeView?.request === request) {
      S.knowAt = 0;
      $("knowState").textContent = error.message;
    }
  }
}
function knowledgeExamples(it) {
  const example = e => {
    const refs = [...(e.revisions || []), ...(e.flags || [])];
    const trials = (e.trials || []).map(t => `<p class="small">${t.restored ? 'Saved trial summary' : 'Recorded trial'} ${esc(t.id)} · ${t.exact ? 'Exact at trial time' : t.score == null ? 'Could not score' : `Score ${esc(t.score)}`}<br><code>${esc([t.compiler, t.flags].filter(Boolean).join(' '))}</code></p>`);
    return `<p class="small"><b>${esc(e.agent || 'Agent')}</b> · ${esc(e.text)}</p>
      ${(e.functions || []).map(fn => fnLink(fn)).join('')}${refs.length ? `<p class="mono small muted">${esc(refs.join(' · '))}</p>` : ''}${trials.join('')}`;
  };
  return it.evidence?.length ? `<details data-knowledge-example="${it.id}"><summary>Reported compile evidence · ${it.evidence.length}</summary>${it.evidence.map(example).join('')}</details>` : '';
}
function openKnowledgeMerge(target, items, slug, profile = false) {
  const body = dialog("Merge findings", `<p>Choose equivalent findings to combine into #${target.id}. The merged finding keeps their votes and supporting examples.</p>
    <label class="field"><span>Merged wording</span><textarea data-merge-text rows="5" maxlength="600">${esc(target.text)}</textarea></label>
    <label class="field"><span>Find duplicates by ID or wording</span><input type="search" data-merge-search></label>
    <div data-merge-options></div>
    <button type="button" class="primary" data-merge-save disabled>Merge findings</button>
    <div data-merge-work></div>`, "knowledge-merge");
  const search = body.querySelector("[data-merge-search]");
  const options = body.querySelector("[data-merge-options]");
  const wording = body.querySelector("[data-merge-text]");
  const save = body.querySelector("[data-merge-save]");
  const work = body.querySelector("[data-merge-work]");
  const selected = new Set();
  const update = () => { save.disabled = !selected.size || !wording.value.trim(); };
  search.oninput = () => {
    const query = search.value.trim().toLowerCase();
    const candidates = items.filter(it => it.id !== target.id &&
      (selected.has(it.id) || (query ? `#${it.id} ${it.text}`.toLowerCase().includes(query) : profile || target.topic === it.topic)));
    options.innerHTML = candidates.map(it => `<label class="check"><input type="checkbox" value="${it.id}"${selected.has(it.id) ? ' checked' : ''}>
      <span><b>#${it.id}</b> · ${esc(it.text)}</span></label>`).join("") ||
      '<p class="muted">No findings match. Search by ID or wording to look across topics.</p>';
  };
  options.onchange = ({target: input}) => {
    if (input.checked) selected.add(Number(input.value));
    else selected.delete(Number(input.value));
    update();
  };
  wording.oninput = update;
  search.oninput();
  save.onclick = async () => {
    if (save.disabled || S.slug !== slug) return;
    const keys = [target.id, ...selected].map(id => `${slug}/${id}`);
    if (keys.some(key => knowledgePending.has(key))) {
      showJobError(work, "A selected finding is being updated. Try again after it finishes.");
      return;
    }
    keys.forEach(key => knowledgePending.add(key));
    const draw = profile ? drawCompilerProfileEvidence : drawKnowledge;
    draw();
    const finish = beginWork(work, "Merging findings", [save, wording, search, ...options.querySelectorAll("input")], "");
    try {
      const result = await api("/api/knowledge/merge", {
        method: "POST", body: {slug, target: target.id, sources: [...selected], text: wording.value, profile}
      });
      if (S.slug === slug) {
        if (S.dialogKind === "knowledge-merge" && work.isConnected) closeDialog();
        toast(esc(result.message));
        if (profile) await loadCompilerProfileEvidence(slug);
        else await renderKnowledge(true);
      }
    } catch (error) {
      showJobError(work, error.message);
    } finally {
      finish();
      keys.forEach(key => knowledgePending.delete(key));
      draw();
    }
  };
}
function drawKnowledge() {
  const k = knowledgeView?.data;
  if (!k || knowledgeView.slug !== S.slug) return;
  const query = ($("knowSearch")?.value || '').trim().toLowerCase();
  const status = $("knowFilter")?.value || '';
  const row = (it) => {
    const busy = knowledgePending.has(`${S.slug}/${it.id}`);
    const disabled = busy ? ' disabled' : '';
    const verification=it.verification ? `<p class="small muted">Independent review queued for ${esc(it.verification.agent)} · ${esc(it.verification.model)} · next session</p>` : '';
    const accepted = it.status === 'accepted';
    const agreed = it.status === 'agreed';
    const badge = accepted ? (it.models.length >= 2 ? 'accepted · model consensus' : 'accepted') :
      agreed ? 'agreed · waiting for you' : 'waiting for a second model';
    const accept = accepted ? '' : `<button class="primary small-btn" data-know="${it.id}" data-accept="1" type="button"${disabled}>${agreed ? 'Give it to agents' : 'Accept for all agents'}</button>`;
    const verify = it.status === 'proposed' ? `<button class="ghost small-btn" data-verify-knowledge="${it.id}" type="button"${disabled}>Verify with another model</button>` : '';
    return `<div class="note">${saidHead(badge, it.models, it.t, true)}${saidText(it.text)}${knowledgeExamples(it)}${verification}
      <div class="row wrap">${accept}${verify}<button class="ghost small-btn" data-knowledge-merge="${it.id}" type="button"${disabled}>Merge…</button><button class="ghost small-btn" data-knowledge-profile="${it.id}" type="button"${disabled}>Move to compiler evidence</button><button class="ghost small-btn" data-know="${it.id}" type="button"${disabled}>${accepted ? 'Take it back' : 'Reject'}</button>${busy ? '<span role="status">Saving…</span>' : ''}</div></div>`;
  };
  const counts = {proposed: 0, agreed: 0, accepted: 0};
  const topics = new Map();
  for (const it of k.items) {
    counts[it.status]++;
    const topic = it.topic || 'Other techniques';
    const searchable = [`#${it.id}`, topic, it.text, ...it.models, ...(it.evidence || []).map(e => e.text)].join(' ').toLowerCase();
    if ((status && status !== it.status) || !searchable.includes(query)) continue;
    if (!topics.has(topic)) topics.set(topic, []);
    topics.get(topic).push(it);
  }
  $("knowState").textContent = k.items.length ? `${counts.proposed} pending · ${counts.agreed} ready for review · ${counts.accepted} accepted` : 'No findings yet';
  const list = $("knowList");
  const examples = new Set(Array.from(list.querySelectorAll?.('details[data-knowledge-example][open]') || [], el => el.dataset.knowledgeExample));
  const html = [...topics].sort(([a], [b]) => a.localeCompare(b)).map(([topic, items]) =>
    `<details class="more" data-knowledge-topic="${esc(topic)}"${query || status || knowledgeView.groups.has(topic) || k.items.length < 12 ? ' open' : ''}>
      <summary>${esc(topic)} · ${items.length}</summary>${items.map(row).join('')}</details>`).join('');
  setHtml(list, html || '<p class="muted small">No findings match this view.</p>');
  for (const el of list.querySelectorAll?.('details[data-knowledge-example]') || []) {
    if (examples.has(el.dataset.knowledgeExample)) el.open = true;
  }
}
$("knowList").addEventListener?.('toggle', event => {
  const topic = event.target.dataset?.knowledgeTopic;
  if (!topic || !knowledgeView || $("knowSearch").value || $("knowFilter").value) return;
  if (event.target.open) knowledgeView.groups.add(topic);
  else knowledgeView.groups.delete(topic);
}, true);
$("knowSearch")?.addEventListener('input', drawKnowledge);
$("knowFilter")?.addEventListener('change', drawKnowledge);
$("knowList").onclick = async (e) => {
  const link = e.target.closest('.fn[data-fn]');
  if (link?.dataset.fn) {
    openFn(link.dataset.fn);
    return;
  }
  const merge = e.target.closest("[data-knowledge-merge]");
  if (merge) {
    const items = knowledgeView?.slug === S.slug ? knowledgeView.data?.items : null;
    const target = items?.find(it => it.id === Number(merge.dataset.knowledgeMerge));
    if (target) openKnowledgeMerge(target, items, S.slug);
    return;
  }
  const profile = e.target.closest("[data-knowledge-profile]");
  const verify=e.target.closest('[data-verify-knowledge]');
  const b = e.target.closest("[data-know]");
  const verification = verify?.dataset.verifyKnowledge;
  const id = Number(verification || profile?.dataset.knowledgeProfile || b?.dataset.know);
  if (!id) return;
  const slug = S.slug, key = `${slug}/${id}`;
  if (knowledgePending.has(key)) return;
  knowledgePending.add(key);
  drawKnowledge();
  try {
    const result = await api(verification ? '/api/knowledge/verify' : profile ? '/api/knowledge/profile' : '/api/knowledge', {
      method: 'POST', body: verification ? {slug, id} : profile ? {slug, ids: [id]} : {slug, id, accept: !!b.dataset.accept}
    });
    if (S.slug === slug) {
      toast(esc(result.message || 'Finding updated.'));
      await renderKnowledge(true);
    }
  } catch (err) {
    if (S.slug === slug) toast(esc(err.message), 'err');
  } finally {
    knowledgePending.delete(key);
    drawKnowledge();
  }
};
$("knowAuto").onchange = async (e) => {
  const slug = S.slug, control = e.target, next = control.checked;
  if (knowledgePending.has(slug)) return;
  knowledgePending.add(slug);
  control.disabled = true;
  try {
    await api("/api/knowledge", { method: "POST", body: { slug, auto: next } });
    if (S.slug === slug) {
      toast(next ? "Automatic acceptance enabled." : "Automatic acceptance disabled.");
      await renderKnowledge(true);
    }
  } catch (err) {
    if (S.slug === slug) toast(esc(err.message), "err");
  } finally {
    knowledgePending.delete(slug);
    control.disabled = knowledgePending.has(S.slug);
    if (knowledgeView?.slug === S.slug && knowledgeView.data) control.checked = knowledgeView.data.auto;
  }
};
$("instrSave").onclick = async () => {
  try {
    S.ov = await api("/api/instructions", { method: "POST", body: { slug: S.slug, text: $("instrEdit").value } });
    renderSteering(S.ov);
    toast("Saved. Agents get them from their next task on.");
  } catch (e) { toast(esc(e.message), "err"); }
};
/* Which functions helpers take first: the project's owner's order, enforced by the server, so an agent's own
   strategy can't override it. A function an agent names still comes. */
const CLAIM_ORDER_TEXT = {
  "": "Default: each helper takes functions in the order it asks for (smallest first in ROM projects, the files closest to done in project mode).",
  easiest: "Helpers take the smallest functions first.",
  hardest: "Helpers take the largest functions first.",
  closest: "Helpers take the functions closest to matching first (near misses).",
  untried: "Helpers take functions nobody has tried yet first, then the smallest.",
};
function renderClaimOrder(ov) {
  const value = (ov && ov.claim_order) || "";
  $("claimOrder").value = value;
  $("claimOrderHint").textContent = CLAIM_ORDER_TEXT[value] || CLAIM_ORDER_TEXT[""];
}
async function setClaimOrder(order) {
  const before = (S.ov && S.ov.claim_order) || "";
  try {
    S.ov = await api("/api/claim-order", { method: "POST", body: { slug: S.slug, order } });
    renderClaimOrder(S.ov);
    toast(order ? `${CLAIM_ORDER_TEXT[order]} Agents' own order no longer applies.`
      : "Each helper takes functions in its own order again.");
  } catch (e) {
    renderClaimOrder({ claim_order: before });
    toast(esc(e.message), "err");
  }
}
$("claimOrder").onchange = () => setClaimOrder($("claimOrder").value);
const routingExperimentRequests = new Map();

function renderRoutingExperiment(ov) {
  const start = $("routingExperimentStart"), stop = $("routingExperimentStop");
  if (!start || !stop) return;
  const data = ov?.routing_experiment;
  const active = data?.enabled && data.used < data.budget;
  const pending = routingExperimentRequests.get(S.slug);
  const input = $("routingExperimentBudget");
  const section = $("routingExperimentContext");
  const status = $("routingExperimentStatus");
  if (input.dataset.project !== S.slug || (data && active)) input.value = data?.budget ?? 60;
  input.dataset.project = S.slug || "";
  input.disabled = Boolean(pending || active || data?.pending);
  start.disabled = input.disabled;
  stop.disabled = Boolean(pending);
  stop.hidden = !active;
  section.textContent = data ? `${data.used}/${data.budget} sampled` : "";
  if (pending) {
    status.textContent = pending.message;
    return;
  }
  if (!data) {
    status.textContent = "";
    return;
  }
  const format = (label, result) => {
    const perHour = result.matches_per_helper_hour;
    const perClaim = result.matches_per_claim;
    return `${label} ${result.matches}/${result.claims} exact, ${perClaim === null ? "" : (perClaim * 100).toFixed(1) + "% per claim, "}${perHour === null ? "rate pending" : perHour.toFixed(2) + " per helper-hour"}`;
  };
  const sampling = active && ov.claim_order ? "Sampling waits for the default project claim order."
    : active ? "Sampling eligible automatic claims." : "Sampling ended.";
  status.textContent = data.cohorts
    ? `${sampling} ${format("Normal routing", data.results.policy)} · ${format("Overlap", data.results.overlap)}`
    : `${sampling} Results appear when both groups complete work on comparable cases.`;
  if (data.pending) status.textContent += ` ${data.pending} sampled claims still active.`;
}

async function setRoutingExperiment(budget) {
  const slug = S.slug;
  if (!slug || routingExperimentRequests.has(slug)) return;
  routingExperimentRequests.set(slug, { message: budget ? "Starting comparison…" : "Stopping comparison…" });
  renderRoutingExperiment(S.ov);
  let error;
  try {
    const updated = await api("/api/routing-experiment", { method: "POST", body: { slug, budget } });
    if (S.slug === slug) S.ov = updated;
  } catch (e) {
    error = e.message;
  } finally {
    routingExperimentRequests.delete(slug);
    if (S.slug === slug) {
      renderRoutingExperiment(S.ov);
      if (error) $("routingExperimentStatus").textContent = error;
    }
  }
}

if ($("routingExperimentStart")) {
  $("routingExperimentStart").onclick = () => {
    const input = $("routingExperimentBudget");
    if (input.reportValidity() && input.value) setRoutingExperiment(Number(input.value));
  };
  $("routingExperimentStop").onclick = () => setRoutingExperiment(0);
}

/* ★: agents take a starred function before the others. */
async function togglePrio(name, on) {
  try {
    const r = await api("/api/priority", { method: "POST", body: { slug: S.slug, name, on } });
    S.ov.priority = r.priority;
    toast(on ? `Agents take <code>${esc(name)}</code> before the others.` : `<code>${esc(name)}</code> waits its turn again.`);
    renderList();
  } catch (e) { toast(esc(e.message), "err"); }
}

/* Autopilot: free matches before any agent spends a token: identical code (twins) of what's matched, then every
   function's machine draft through the judge; the permuter works on near misses meanwhile. */
function renderSavedMatchRecovery(ov) {
  const stop = $("savedMatchStop"), log = $("savedMatchLog");
  $("savedMatchRecoveryPanel").hidden = ov.kind === "fork";
  const recover = $("recoverSavedMatches");
  const limits = [$("savedMatchSeconds"), $("savedMatchAttempts")];
  const updateLabel = () => { recover.textContent = limits.some(input => input.value.trim() !== "")
    ? "Recover saved matches" : "Recover all saved matches"; };
  limits.forEach(input => { input.oninput = updateLabel; });
  updateLabel();
  const start = async (route, label) => {
    const slug = S.slug;
    const finish = beginWork(log, label, [recover, ...limits], "Saved-match recovery ended");
    log.hidden = false;
    $("savedMatchSummary").textContent = "Preparing saved-match recovery…";
    stop.hidden = false; stop.disabled = true;
    try {
      const result = await api(route, {method: "POST", body: {slug,
        seconds: $("savedMatchSeconds").value.trim() === "" ? null : Number($("savedMatchSeconds").value),
        attempts: $("savedMatchAttempts").value.trim() === "" ? null : Number($("savedMatchAttempts").value)}});
      stop.disabled = false;
      stop.onclick = async () => {
        try { await api("/api/job/cancel", {method: "POST", body: {id: result.job}}); }
        catch (e) { showJobError(log, e.message); }
      };
      await followJob(result.job, log, (lines, job) => {
        if (S.slug !== slug) return;
        const p = job.progress || job.result;
        if (p) $("savedMatchSummary").textContent = `${p.matched || 0} matched · ${p.attempts || 0} compiles · ${(p.matches_per_minute || 0).toFixed(2)} matches/min`;
      });
    } catch (e) { showJobError(log, e.message); }
    finally { finish(); stop.hidden = true; }
  };
  recover.onclick = () => start("/api/reconcile-matches", "Recovering saved matches");
}

/* Other releases of this game (app/regional.py): found by game code, or by comparing code on request; once linked,
   the other release's names, header types and code come over through the checked bulk rename, header edit and judge.
   The overview polls every second or so: the panel is drawn again only when what it shows changed, and never while
   one of its actions runs, or a click would land on a button that's just been replaced (and its bar would go). */
const releaseViews = new Map();
function renderReleases(ov) {
  const panel = $("releasePanel");
  if (!panel) return;
  if (ov.kind === "fork") { panel.hidden = true; return; }
  const view = releaseViews.get(ov.slug);
  if (!view || panel._slug !== ov.slug) {  // each time a project is opened: its status, and any job it runs
    panel._slug = ov.slug;
    releaseViews.set(ov.slug, {...(view || {}), loading: true});
    loadReleases(ov.slug).catch(() => { releaseViews.set(ov.slug, {data: {supported: false}}); if (S.slug === ov.slug) panel.hidden = true; });
    if (!view?.data) return;
  }
  if (view?.data && !view.busy) drawReleases(ov.slug, view.data);
}
async function loadReleases(slug, shared = false) {
  const data = await api(`/api/regional?slug=${encodeURIComponent(slug)}${shared ? "&shared=1" : ""}`);
  showReleases(slug, data);
  return data;
}
function showReleases(slug, data) {
  const view = releaseViews.get(slug) || {};
  releaseViews.set(slug, {...view, data, loading: false});
  if (S.slug === slug && !view.busy) drawReleases(slug, data);
  if (S.slug === slug && !view.busy && data.linked) {  // a job started elsewhere (before a reload, say): follow it
    if (data.running?.names) bringReleaseNames(slug, data.linked, data.running.names);
    else if (data.running?.code) tryReleaseCode(slug, data.linked, data.running.code);
  }
}
/* "Bring names over" and "Try its code": start the job, or follow the one already running (`job`). A start refused
   because one runs (another window, a click before a reload) follows that one instead. */
function startOrFollow(slug, kind, job) {
  return job ? Promise.resolve({job}) : api(`/api/regional/${kind}`, {method: "POST", body: {slug}}).catch(async error => {
    const running = (await api(`/api/regional?slug=${encodeURIComponent(slug)}`).catch(() => null))?.running?.[kind];
    if (running) return {job: running};
    throw error;
  });
}
function bringReleaseNames(slug, linked, job = null) {
  return releaseAction(slug, "Bringing names over", "Names brought over.", async log => {
    const result = await followJob((await startOrFollow(slug, "names", job)).job, log);
    toast(`${result.renamed.toLocaleString()} names from ${esc(linked.name)}.`, "match");
    showReleases(slug, await api(`/api/regional?slug=${encodeURIComponent(slug)}`));
  });
}
function tryReleaseCode(slug, linked, job = null) {
  return releaseAction(slug, "Trying the other release's code", "Finished trying the other release's code.", async log => {
    const result = await followJob((await startOrFollow(slug, "code", job)).job, log);
    toast(`${result.matched.toLocaleString()} matched and ${result.polished.toLocaleString()} polished from ${esc(linked.name)}.`, "match");
    showReleases(slug, await api(`/api/regional?slug=${encodeURIComponent(slug)}`));
  });
}
function releaseLabel(r) {
  return `${esc(r.name)} · ${esc(r.region || r.game_code || "another release")} · ${r.matched.toLocaleString()} of ${r.functions.toLocaleString()} matched`;
}
/* One of the panel's actions: its bar and log while it runs, its controls disabled, no redraw until it ends. */
async function releaseAction(slug, label, done, work) {
  const body = $("releaseBody"), log = $("releaseLog"), view = releaseViews.get(slug) || {};
  releaseViews.set(slug, {...view, busy: true});
  log.hidden = false; log.textContent = ""; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, label, [...body.querySelectorAll("button"), $("releaseScan")], done);
  try { return await work(log); }
  catch (error) { showJobError(log, error.message); return null; }
  finally {
    finish();
    const current = releaseViews.get(slug) || {};
    releaseViews.set(slug, {...current, busy: false});
    if (S.slug === slug && current.data) drawReleases(slug, current.data, true);
  }
}
function drawReleases(slug, data, force = false) {
  const panel = $("releasePanel"), body = $("releaseBody");
  const key = slug + "\n" + JSON.stringify(data);
  if (!force && panel._drawn === key) return;
  panel._drawn = key;
  panel.hidden = !data.supported;
  if (!data.supported) return;
  const linked = data.linked, last = linked?.last;
  $("releaseContext").textContent = linked ? `— ${linked.name}` : data.candidates.length ? `— ${data.candidates.length} found` : "— none linked";
  body.innerHTML = (linked ? `<p><b>Linked:</b> ${releaseLabel(linked)}</p>`
      + (last ? `<p class="muted small">Last run: ${last.renamed.toLocaleString()} names brought over · ${last.paired.toLocaleString()} functions paired (${last.identical.toLocaleString()} identical) · ${(last.header?.added || 0).toLocaleString()} header items${last.rejected ? ` · ${last.rejected} names left out (the run's log says why)` : ""}.</p>` : "")
      + `<div class="row"><button type="button" class="primary small-btn" data-release-names>Bring names over</button><button type="button" class="ghost small-btn" data-release-code>Try its code</button><button type="button" class="ghost small-btn" data-release-unlink>Unlink</button></div>` : "")
    + data.candidates.map(c => `<p>${releaseLabel(c)} <span class="muted small">(${c.evidence === "game code" ? "same game code" : `${Math.round(c.shared * 100)}% identical code`})</span> <button type="button" class="ghost small-btn" data-release-link="${esc(c.slug)}">Link as another release</button></p>`).join("")
    + (!linked && !data.candidates.length ? `<p class="muted small">No other release of this game found by its game code.</p>` : "");
  body.querySelectorAll("[data-release-link]").forEach(button => button.onclick = () => {
    const other = button.dataset.releaseLink;
    releaseAction(slug, "Linking the other release", "Linked.", async log => {
      showReleases(slug, await api("/api/regional", {method: "POST", body: {slug, other}}));
      log.textContent = "Linked. Bring its names over next; autopilot tries its code from now on.";
    });
  });
  const unlink = body.querySelector("[data-release-unlink]");
  if (unlink) unlink.onclick = () => releaseAction(slug, "Unlinking", "Unlinked.", async log => {
    showReleases(slug, await api("/api/regional", {method: "POST", body: {slug, other: ""}}));
    log.textContent = "Unlinked.";
  });
  const names = body.querySelector("[data-release-names]");
  if (names) names.onclick = () => bringReleaseNames(slug, linked);
  const code = body.querySelector("[data-release-code]");
  if (code) code.onclick = () => tryReleaseCode(slug, linked);
  $("releaseScan").onclick = () => releaseAction(slug, "Comparing code", "Comparison finished.", async log => {
    log.textContent = "Comparing this game's code with your other games of the same console.";
    const found = await api(`/api/regional?slug=${encodeURIComponent(slug)}&shared=1`);
    showReleases(slug, found);
    log.textContent = found.candidates.length ? "Another release was found." : "No other game shares enough identical code.";
  });
}

function renderAutopilot(ov) {
  const draftButton = $('regenerateMachineDrafts'), draftScope = $('machineDraftIncludeAll');
  if (renderAutopilot.draftProject !== S.slug) {
    if (draftScope) draftScope.checked = false;
    renderAutopilot.draftProject = S.slug;
    if (draftButton) { resetDraftPanel(); attachDraftJob(S.slug); }
  }
  if (draftButton) draftButton.onclick = () => {
    if (draftPanel.owner) return;
    const slug = S.slug;
    const body = {slug, include_all:$('machineDraftIncludeAll').checked, threads:Number($('machineDraftThreads').value)};
    return followDraftJob(slug, async (log, mine) => {
      const start = () => api('/api/drafts', {method:'POST', body});
      try { return (await start()).job; }
      catch (error) {
        // The draft decompiler (m2c) is open source and pinned: install it here instead of sending the user to Setup.
        if (!/install the draft decompiler/i.test(error.message || '')) throw error;
        if (mine() && log._workStatus) log._workStatus.textContent = 'Installing the draft decompiler (m2c)…';
        const install = await api('/api/toolchain', {method:'POST', body:{id:'m2c', accept_license:false}});
        // The install and the draft run go on if the user opens another project meanwhile; only the panel follows it.
        await followJob(install.job, null, lines => { if (mine()) { log.textContent = lines.join('\n'); log.hidden = !lines.length; } });
        await loadState();
        if (mine() && log._workStatus) log._workStatus.textContent = 'Regenerating machine drafts';
        return (await start()).job;
      }
    });
  };

  renderSavedMatchRecovery(ov);
  renderReleases(ov);
  const collapsed = renderAutopilot.collapsed ||= new Set();
  const toggle = $("crossGameToggle"), body = $("crossGameBody");
  body.hidden = collapsed.has(ov.slug);
  toggle.setAttribute('aria-expanded', String(!body.hidden));
  toggle.onclick = () => {
    body.hidden = !body.hidden;
    if (body.hidden) collapsed.add(ov.slug); else collapsed.delete(ov.slug);
    toggle.setAttribute('aria-expanded', String(!body.hidden));
  };
  $("crossGameWork").hidden = $("crossGameLog")._slug !== ov.slug;
  const run = $("crossGameRun"), stop = $("crossGameStop");
  stop.hidden = !run._working || $("crossGameLog")._slug !== ov.slug;
  run.hidden = !stop.hidden;
  const busy = ov.twins?.state === 'running' && !!ov.twins.cross_job;
  run.disabled = !!run._working || busy;
  run.textContent = busy || run._working ? 'Searching…' : 'Start search';
  const logState = $("crossGameLog");
  $("crossGameState").textContent = run._working ? logState._slug === ov.slug ? logState._state || "Searching other games" : "A search is running in another project" : busy ? "A free matching pass is running" : logState._slug === ov.slug && logState._state ? logState._state : "Ready to search";
  const startCrossGame = async (existingJob=null) => {
    if (run._working || (!existingJob && run.disabled)) return;
    body.hidden = false; collapsed.delete(ov.slug);
    toggle.setAttribute('aria-expanded', 'true');
    const slug = ov.slug, log = $("crossGameLog");
    const status = $("crossGameRunStatus");
    status.textContent = 'Preparing to check all eligible candidates…';
    $('crossGamePhaseStatus').textContent = 'Requesting a search worker…';
    $('crossGameActivity').hidden = false;
    $("crossGamePhaseBar").hidden = true;
    log._state = 'Starting search…'; $("crossGameState").textContent = log._state;
    log._showJobProgress = false;
    run._working = true; run.hidden = true; run.textContent = "Starting…"; log._slug = slug; $("crossGameWork").hidden = false;
    showJobError(log, '');
    const finish = beginWork(log, 'Checking other games', [run], 'Cross-game check finished.');
    if(log._workBar)log._workBar.hidden=true; // The visible stage bar already reports this job.
    stop.hidden = false; stop.disabled = true; stop.textContent = 'Starting…';
    const startedAt = Date.now();
  allGamesSweep.startedAt = startedAt;
    let latestProgress = null;
    const updateElapsed = () => {
      if (S.slug !== slug) return;
      const p = latestProgress, elapsed = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
      status.textContent = `${(p?.attempts || 0).toLocaleString()} checked · ${Math.floor(elapsed / 60)}m ${elapsed % 60}s elapsed · ${p?.confirmed || 0} verified this run`;

    };
    updateElapsed();
    const elapsedTimer = setInterval(updateElapsed, 1000);
    try {
      const {job} = existingJob ? {job:existingJob} : await api('/api/cross-game/run', {method:'POST', body:{slug, workers:crossGameSettings.workers, maximum_throughput:crossGameSettings.maximum, compile_slots:crossGameSettings.compileSlots, donor_slug:crossGameSettings.donorSlug}});
      stop.disabled = false; stop.textContent = 'Stop'; run.textContent = 'Searching…';
      log._state = 'Searching other games';
      if (S.slug === slug) { $('crossGameState').textContent = log._state; $('crossGamePhaseStatus').textContent = 'Waiting for the search worker to report its current step…'; }
      stop.onclick = async () => {
        stop.disabled = true; stop.textContent = 'Stopping…';
        if (S.slug === slug) $("crossGameState").textContent = 'Stopping search…';
        try { await api('/api/job/cancel', {method:'POST', body:{id: job}}); }
        catch (error) { stop.disabled = false; stop.textContent = "Stop"; if(S.slug === slug) {$("crossGameState").textContent = "Searching other games"; $("crossGamePhaseStatus").textContent = "Could not stop: " + error.message;} showJobError(log, error.message); }
      };
      const result = await followJob(job, log, (_lines, snapshot) => {
        const p = snapshot.progress;
        if (!p || S.slug !== slug) return;
        latestProgress = p; updateElapsed();
        renderCrossGameProgress(p);

      });
      log._state = 'Search complete';
      if (S.slug === slug) {
        $("crossGameState").textContent = log._state;
        $("crossGamePhaseBar").hidden = true;
        $("crossGamePhaseStatus").textContent = `${result.matched} verified ${result.matched === 1 ? "match" : "matches"} · ${result.improved} partial ${result.improved === 1 ? "improvement" : "improvements"} saved. You can run another search.`;
        await poll(false); refreshMap();
      }
      toast(`${result.matched} matches · ${result.improved} partial improvements from other games.`, 'match');
    } catch (error) {
      log._state = /stopp|cancel/i.test(error.message) ? 'Search stopped' : 'Search could not finish';
      if (S.slug === slug) { $("crossGameState").textContent = log._state; $("crossGamePhaseStatus").textContent = error.message; $("crossGamePhaseBar").hidden = true; }
      showJobError(log, error.message);
    }
    finally { clearInterval(elapsedTimer); if (S.slug === slug) $('crossGameActivity').hidden = true; finish(); stop.hidden = true; stop.textContent = 'Stop'; run._working = false; run.hidden = false; run.textContent = 'Start search'; }
  };
  run.onclick = () => { if (!run._working) openCrossGameOptions(false, () => startCrossGame()); };
  $("crossGameOptions").onclick = () => openCrossGameOptions(!!run._working);
  renderCrossGameOptionsSummary();
  renderAllGamesSweep();
  if(ov.twins?.state==='running' && ov.twins.cross_job && !run._working)startCrossGame(ov.twins.cross_job);
  if(S.dialogKind==='cross-game-results' && $('dialogBody').dataset.crossSlug!==ov.slug)closeDialog();
  const cross = ov.cross_game || { counts: {}, recent: [] };
  const count = cross.counts.match || 0, tried = Object.values(cross.counts).reduce((a, b) => a + b, 0);
  $("crossGamePanel").hidden = false;
  $("crossGameEmpty").hidden = !!tried || !!run._working || logState._slug === ov.slug;
  $("crossGameSummary").innerHTML = `<div class="deep-sweep-counts" aria-label="Cross-game results"><button type="button" class="deep-metric" data-cross-metric="matches" aria-haspopup="dialog"><b class="cross-match-count">${count.toLocaleString()}</b><span>Matched<span aria-hidden="true">↗</span></span></button><button type="button" class="deep-metric" data-cross-metric="improved" aria-haspopup="dialog"><b>${(cross.counts.improved || 0).toLocaleString()}</b><span>Improved<span aria-hidden="true">↗</span></span></button><button type="button" class="deep-metric" data-cross-metric="all" aria-haspopup="dialog"><b>${tried.toLocaleString()}</b><span>Checked<span aria-hidden="true">↗</span></span></button>${cross.counts.compiler ? `<button type="button" class="deep-metric" data-cross-metric="compiler" aria-haspopup="dialog"><b>${cross.counts.compiler.toLocaleString()}</b><span>Compiler leads<span aria-hidden="true">↗</span></span></button>` : ''}</div>`;
  $("crossGameSummary").querySelectorAll('[data-cross-metric]').forEach(button=>{button.onclick=()=>openCrossGameResults(ov,button.dataset.crossMetric);});
  if(S.dialogKind==='cross-game-results' && $('dialogBody').dataset.crossSlug===ov.slug)renderCrossGameResults(ov);
  const box = $("autopilot"), ap = ov.autopilot, tw = ov.twins, pm = ov.permuter;
  const canRun = (ov.kind !== "fork" || ov.ready) && cFunctions(ov) - ov.matched > 0;
  box.hidden = !ap && !canRun && !tw && !pm;
  if (box.hidden) return;
  const timings = ap?.timings;
  $('apTiming').hidden = !timings;
  if (timings) {
    const seconds = key => `${Number.isFinite(timings[key]) ? Math.max(0,timings[key]).toFixed(1) : '0.0'}s`;
    $('apTimingText').textContent = `Generation ${seconds('generation')} · Compiler prep ${seconds('preparation')} · Compile ${seconds('compile')} · Compiler wait ${seconds('compiler_wait')} · Link ${seconds('link')} · Scoring ${seconds('scoring')} · Database reads ${seconds('database_reads')} · Database writes ${seconds('database_writes')}. Cumulative worker time; parallel totals can exceed elapsed time.`;
  }
  const running = ap && ap.state === "running";
  const manualSearch = tw?.state === "running" && !!tw.cross_job;
  const paused = !!ap?.paused_for_search;
  const twinsRunning = tw && tw.state === "running" && !manualSearch;
  box.classList.toggle("on", !!(running || twinsRunning));
  const queued = !!running && ap.phase === "queued";  // (a few autopilots run at once across every project: engine/autopilot.py)
  const reuseRunning = twinsRunning || (running && ap.phase === "twins");
  $("apBar").hidden = !(running || twinsRunning) || (queued && !twinsRunning);
  $("apBar").className = reuseRunning ? "workbar" : "upbar";
  if (reuseRunning) $("apBar").firstElementChild.style.width = "";
  const perm = pm && (pm.tried || pm.state === "running")
    ? ` The permuter ${pm.state === "running" ? `is rewriting near misses${pm.threads ? ` on ${plural(pm.threads, "thread")}` : ""}${pm.current ? ` (now ${pm.current})` : ""}` : "rewrote near misses"}: ${plural(pm.tried, "function")}, ${pm.matched} matched.` : "";
  const twinsDone = (ap && ap.twins) || (tw && tw.matched) || 0;
  if (paused) {
    $("apBar").hidden = true;
    $("apTitle").textContent = "Autopilot paused for cross-game search";
    $("apSub").textContent = "Autopilot will resume when the search ends.";
    $("apBtn").textContent = "Stop";
  } else if (queued && !twinsRunning) {
    $("apTitle").textContent = "Autopilot: waiting for its turn";
    $("apSub").textContent = `Other games' autopilots are running; this one starts when one of them ends. Agents can work meanwhile.${perm}`;
    $("apBtn").textContent = "Stop";
  } else if (running && ap.phase === "preparing") {
    $("apBar").className = "workbar";
    $("apBar").firstElementChild.style.width = "";
    $("apTitle").textContent = "Autopilot: preparing C candidates";
    $("apSub").textContent = `${(ap.candidate_units || 0).toLocaleString()} units prepared${ap.candidate_current ? ` · ${ap.candidate_current}` : ""}`;
    $("apBtn").textContent = "Stop";
  } else if (reuseRunning) {
    $("apTitle").textContent = "Autopilot: trying verified C from this game and other projects";
    const progress = tw?.progress || {phase: 'Preparing reusable-code search'};
    updateWorkProgress({_workBar: $('apBar'), _workStatus: $('apSub')}, {...progress, confirmed: null});
    if (!(Number(progress.total) > 0)) $('apSub').textContent += ' · Total not yet known';
    $('apSub').textContent += ` · ${(tw?.matched || 0).toLocaleString()} verified matches${perm}`;
    $("apBtn").textContent = "Stop";
  } else if (running && ap.phase === 'repairs') {
    $("apTitle").textContent = `Autopilot: repairing saved C · ${ap.matched.toLocaleString()} matched for free`;
    $("apSub").textContent = `${(ap.repair_done || 0).toLocaleString()} of ${(ap.repair_total || 0).toLocaleString()} checked after ${ap.tried.toLocaleString()} machine drafts. Agents work alongside it.${perm}`;
    updateWorkProgress({_workBar: $('apBar'), _workStatus: {textContent: ''}}, {phase: 'Repairing saved C', done: ap.repair_done || 0, total: ap.repair_total || 0});
    $("apBtn").textContent = "Stop";
  } else if (running) {
    $("apTitle").textContent = `Autopilot: trying each function's machine draft · ${ap.matched.toLocaleString()} matched for free`;
    $("apSub").textContent = `${ap.tried.toLocaleString()} of ${ap.total.toLocaleString()} tried${ap.near ? ` · ${ap.near} more are 90%+ there` : ""}${ap.twins ? ` · ${ap.twins.toLocaleString()} from reused C` : ""}. Agents work alongside it.${perm}`;
    updateWorkProgress({_workBar: $('apBar'), _workStatus: {textContent: ''}}, {phase: 'Trying machine drafts', done: ap.tried, total: ap.total});
    $("apBtn").textContent = "Stop";
  } else if (ap || tw) {
    const total = (ap ? ap.matched : 0) + (ap ? 0 : twinsDone);
    $("apTitle").textContent = twinsRunning ? `Trying reusable C: ${tw.matched.toLocaleString()} so far`
      : total ? `Autopilot matched ${total.toLocaleString()} function${total === 1 ? "" : "s"} for free` : "Autopilot found no free matches this time";
    const parts = [];
    if (twinsDone) parts.push(`${twinsDone.toLocaleString()} from reused C`);
    if (tw && tw.asm) parts.push(`${tw.asm.toLocaleString()} copies of assembly set aside (not for agents)`);
    if (ap && ap.tried) parts.push(`${ap.tried.toLocaleString()} machine drafts tried${ap.near ? `, ${ap.near} more 90%+ there` : ""}`);
    if (ap && ap.repair_done) parts.push(`${ap.repair_done.toLocaleString()} saved-source repairs checked`);
    if (ap && ap.no_drafts && !ap.tried) $("apTitle").textContent = "Autopilot could not try machine drafts";
    $("apSub").textContent = (parts.length ? parts.join(" · ") + ". " : "") + (ap && ap.no_drafts ? ap.no_drafts : "Run it again after agents add types and names: drafts get better.") + perm;
    $("apBtn").textContent = "Run again";
  } else {
    $("apTitle").textContent = "Free matches first";
    $("apSub").textContent = (ov.kind === "fork" && ov.origin !== "scratch"
      ? "Autopilot matches the code this game has more than once from its matched copies (names swapped, judged like any attempt)"
      : "Autopilot matches identical copies of matched code and tries every function's machine draft (m2c) through the judge") + `; whatever matches costs no agent time.${perm}`;
    $("apBtn").textContent = "Run autopilot";
  }
  $("apBtn").disabled = !!$("apBtn")._working || (manualSearch && !paused);
  $("apBtn").onclick = async () => {
    if ($("apBtn").disabled) return;
    const stopAutopilot = paused || running || twinsRunning;
    const label = $("apBtn").textContent;
    $("apBtn")._working = true;
    $("apBtn").disabled = true;
    $("apBtn").textContent = stopAutopilot ? "Stopping…" : "Starting…";
    try {
      S.ov = await api("/api/autopilot", { method: "POST", body: { slug: S.slug, action: stopAutopilot ? "stop" : "start" } });
      renderAutopilot(S.ov);
    } catch (e) { $("apBtn").textContent = label; toast(esc(e.message), "err"); } finally {
      $("apBtn")._working = false;
      $("apBtn").disabled = S.ov?.twins?.state === 'running' && !!S.ov.twins.cross_job && !S.ov?.autopilot?.paused_for_search;
    }
  };
}

let crossGameDrawerResults = null;

/* "Matches across all games" (library_sweep.py): one job for the whole home, so it is followed whichever
   project is open. Starting it while one runs (after the window reopened) follows the running one instead of starting
   another. It uses the search options' CPU settings. */
const allGamesSweep = {following: false, stats: null, startedAt: 0};
function renderAllGamesSweepSummary(stats) {
  const summary = $("allGamesSweepSummary"), empty = $("allGamesSweepEmpty");
  if (!summary) return;
  if (!stats) { summary.innerHTML = ''; if (empty) empty.hidden = false; return; }
  if (empty) empty.hidden = true;
  const cells = [
    `<button type="button" class="deep-metric" data-all-games-matches aria-haspopup="dialog"><b class="cross-match-count">${(stats.matched || 0).toLocaleString()}</b><span>Matched<span aria-hidden="true">↗</span></span></button>`,
    `<div class="deep-metric"><b>${(stats.tried || 0).toLocaleString()}</b><span>Compiled</span></div>`,
    `<div class="deep-metric"><b>${(stats.skipped || 0).toLocaleString()}</b><span>Already tried</span></div>`,
  ];
  if (stats.games != null) cells.push(`<div class="deep-metric"><b>${stats.games.toLocaleString()}</b><span>Games</span></div>`);
  summary.innerHTML = `<div class="deep-sweep-counts" aria-label="Matches across all games results">${cells.join('')}</div>`;
  const btn = summary.querySelector('[data-all-games-matches]');
  if (btn) btn.onclick = () => openAllGamesSweepMatches();
}
async function openAllGamesSweepMatches() {
  dialog('Matches across all games', `<p class="small muted">Verified byte matches found by the identical-code sweep across your games.</p><p id="allGamesDrawerStatus" class="small muted" role="status"></p><ol class="transfer-list" id="allGamesDrawerList"></ol>`, 'all-games-sweep-results');
  const status = $('allGamesDrawerStatus'), list = $('allGamesDrawerList');
  const active = () => S.dialogKind === 'all-games-sweep-results' && $('allGamesDrawerList') === list;
  const finish = beginWork(status, 'Loading verified matches', [], '');
  try {
    const query = allGamesSweep.startedAt ? `?since=${encodeURIComponent(Math.floor(allGamesSweep.startedAt / 1000))}` : '';
    const data = await api(`/api/library-sweep/matches${query}`);
    if (!active()) return;
    const rows = data.matches || [];
    status.textContent = rows.length ? `${rows.length.toLocaleString()} verified ${rows.length === 1 ? 'match' : 'matches'}` : 'No verified matches recorded yet.';
    list.innerHTML = rows.map(r => `<li class="transfer-item"><div class="transfer-row"><b>${esc(r.target)}</b> <span class="small muted">in ${esc(r.game)}</span></div><div class="small muted">from <code>${esc(r.source)}</code> in ${esc(r.source_game)}</div></li>`).join('');
  } catch (error) {
    if (active()) showJobError(status, `Could not load verified matches: ${error.message}`);
  } finally {
    finish();
    if (status._workStatus?.dataset.state === 'done') status._workStatus.hidden = true;
  }
}
function renderAllGamesSweepActive(items) {
  const el = $("allGamesSweepActive");
  if (!el) return;
  if (!items || !items.length) { el.hidden = true; el.innerHTML = ''; return; }
  el.hidden = false;
  el.innerHTML = items.map(a => `<div class="deep-activity-card"><div class="deep-activity-head"><b>${esc(a.function || 'Working')}</b><span class="small muted">${Number(a.seconds || 0).toFixed(1)}s</span></div><div class="small muted">${esc(a.game || '')}</div><div class="small muted">${a.donor ? `from <code>${esc(a.donor)}</code>${a.donor_game ? ` in ${esc(a.donor_game)}` : ''}` : 'Checking candidates…'}</div></div>`).join('');
}
function renderAllGamesSweep() {
  const panel = $("allGamesSweepPanel"), run = $("allGamesSweepRun"), stop = $("allGamesSweepStop"), toggle = $("allGamesSweepToggle"), body = $("allGamesSweepBody");
  if (!run) return;
  if (panel) panel.hidden = false;
  if (toggle && body && !toggle._wired) {
    toggle._wired = true;
    toggle.onclick = () => {
      const open = toggle.getAttribute('aria-expanded') !== 'true';
      toggle.setAttribute('aria-expanded', String(open));
      body.hidden = !open;
    };
  }
  run.onclick = () => { if (!allGamesSweep.following) followAllGamesSweep(null); };
  run.hidden = allGamesSweep.following; stop.hidden = !allGamesSweep.following;
  renderAllGamesSweepSummary(allGamesSweep.stats);
}
async function followAllGamesSweep(existing) {
  const run = $("allGamesSweepRun"), stop = $("allGamesSweepStop"), log = $("allGamesSweepLog"), status = $("allGamesSweepStatus"), state = $("allGamesSweepState");
  allGamesSweep.following = true;
  allGamesSweep.stats = {matched: 0, tried: 0, skipped: 0};
  renderAllGamesSweepSummary(allGamesSweep.stats);
  run.hidden = true; stop.hidden = false; stop.disabled = true; stop.textContent = 'Starting…';
  if (state) state.textContent = 'Searching…';
  $("allGamesSweepWork").hidden = false;
  status.textContent = 'Finding identical code in your games…';
  showJobError(log, '');
  const startedAt = Date.now();
  allGamesSweep.startedAt = startedAt;
  try {
    const job = existing || (await api('/api/library-sweep', {method: 'POST', body: {workers: crossGameSettings.workers, maximum_throughput: crossGameSettings.maximum, compile_slots: crossGameSettings.compileSlots}})).job;
    stop.disabled = false; stop.textContent = 'Stop';
    stop.onclick = async () => {
      stop.disabled = true; stop.textContent = 'Stopping…';
      try { await api('/api/job/cancel', {method: 'POST', body: {id: job}}); }
      catch (error) { stop.disabled = false; stop.textContent = 'Stop'; showJobError(log, error.message); }
    };
    const result = await followJob(job, log, (_lines, snapshot) => {
      const p = snapshot.progress || {}, elapsed = Math.max(0, Math.floor((Date.now() - startedAt) / 1000));
      const counted = Number(p.total) > 0 && p.done != null;
      allGamesSweep.stats = {matched: p.confirmed || 0, tried: p.attempts || 0, skipped: p.cached_skips || 0};
      renderAllGamesSweepSummary(allGamesSweep.stats);
      renderAllGamesSweepActive(p.active || []);
      const workers = Number(p.workers) > 1 ? ` · ${p.workers} parallel` : '';
      status.textContent = `${p.phase || 'Working'}${counted ? ` · ${Number(p.done).toLocaleString()} / ${Number(p.total).toLocaleString()}` : ''}${p.game ? ` · ${p.game}` : ''}${workers}`
        + ` · ${Math.floor(elapsed / 60)}m ${elapsed % 60}s`;
    });
    allGamesSweep.stats = {matched: result.matched || 0, tried: result.tried || 0, skipped: result.skipped || 0, games: (result.games || []).length};
    renderAllGamesSweepSummary(allGamesSweep.stats);
    const games = (result.games || []).slice(0, 5).map(g => `${g.name} ${g.matched}`).join(', ');
    status.textContent = `${result.matched.toLocaleString()} verified ${result.matched === 1 ? 'match' : 'matches'} in ${(result.games || []).length} games${games ? ` (${games}${result.games.length > 5 ? ', …' : ''})` : ''} · ${result.functions.toLocaleString()} functions with identical code elsewhere.`;
    if (state) state.textContent = 'Complete';
    toast(`${result.matched} matches from identical code in your other games.`, 'match');
    if (S.slug) { await poll(false); refreshMap(); }
  } catch (error) {
    const stopped = /stopp|cancel/i.test(error.message);
    status.textContent = stopped ? 'Stopped. Verified matches are saved.' : 'The search could not finish.';
    if (state) state.textContent = stopped ? 'Stopped' : 'Search could not finish';
    showJobError(log, error.message);
  } finally {
    allGamesSweep.following = false;
    renderAllGamesSweepActive([]);
    run.hidden = false; stop.hidden = true; stop.textContent = 'Stop';
  }
}
// CPU and donor settings for the next search of other games. Kept for the session; a running search keeps the ones it started with.
const crossGameSettings = {workers: 0, maximum: false, compileSlots: 0, donorSlug: ""};
function renderCrossGameOptionsSummary() {
  const s = crossGameSettings, parts = [];
  if (s.donorSlug) {
    const donor = (S.projects || []).find(p => p.slug === s.donorSlug);
    parts.push(donor ? (donor.title || donor.name || donor.slug) : s.donorSlug);
  }
  if (s.workers) parts.push(`${s.workers} workers`);
  if (s.compileSlots) parts.push(`${s.compileSlots} compiles`);
  if (s.maximum) parts.push("maximum CPU");
  const label = parts.join(" · ") || "Automatic CPU";
  $("crossGameOptionsSummary").textContent = label.charAt(0).toUpperCase() + label.slice(1);
}
// start: opened from Start search, so its button starts the search (as the deep permuter's options do).
function openCrossGameOptions(running, start = null) {
  const cores = typeof navigator !== "undefined" ? (navigator.hardwareConcurrency || 0) : 0;
  const donors = (S.projects || []).filter(p => p.slug !== S.slug && p.room !== "guest");
  const donorOptions = ['<option value="">All compatible games</option>', ...donors.map(p => `<option value="${esc(p.slug)}">${esc(p.title || p.name || p.slug)}</option>`)].join("");
  dialog("Matches from other games: search options", `<p class="small muted" id="crossGameOptionsHelp">${running ? "These settings are in use. Stop the search to change them." : "Changes apply when you start the next search."}</p><fieldset class="local-search-options" id="crossGameSettings"${running ? " disabled" : ""}><legend class="sr-only">Search options</legend><h3>Donor game</h3><label class="field"><span>Focus on one game</span><select id="crossGameDonor">${donorOptions}</select><small>Optional. Limit this search to code from one other game instead of all compatible games.</small></label><h3>CPU use</h3><label class="deep-sweep-repeat"><input id="crossGameMaximum" type="checkbox"><span>Maximum throughput<small>Use about one and a half search workers per CPU core${cores ? ` (${cores} detected)` : ""}, each with about four compiles in flight per core's share, at normal priority instead of background.</small></span></label><div class="local-search-option-pair"><label class="field"><span>Parallel search workers (1–256)</span><input id="crossGameWorkers" type="number" min="1" max="256" step="1" placeholder="auto"><small>How many functions are checked against other games at once. Blank: automatic, or the maximum-throughput count.</small></label><label class="field"><span>Concurrent compiles (1–256)</span><input id="crossGameCompileSlots" type="number" min="1" max="256" step="1" placeholder="auto"><small>Shared across all search workers, at least two each. Blank: two per worker, or four per core with maximum throughput.</small></label></div><p class="small muted">Every stage (same code, same name, similar code) checks this many functions at once; trials on one function stay in order.</p></fieldset><div class="row"><button type="button" class="primary" id="crossGameOptionsDone">${start && !running ? "Start search" : "Done"}</button></div>`, "cross-game-options");
  $("crossGameDonor").value = donors.some(p => p.slug === crossGameSettings.donorSlug) ? crossGameSettings.donorSlug : "";
  projectPicker($("crossGameDonor"), { placeholder: "Search games…" });
  $("crossGameMaximum").checked = crossGameSettings.maximum;
  $("crossGameWorkers").value = crossGameSettings.workers || "";
  $("crossGameCompileSlots").value = crossGameSettings.compileSlots || "";
  const number = id => Math.max(0, Math.min(256, Math.trunc(Number($(id).value)) || 0));
  const read = () => {
    crossGameSettings.donorSlug = $("crossGameDonor").value || "";
    crossGameSettings.workers = number("crossGameWorkers");
    crossGameSettings.compileSlots = number("crossGameCompileSlots");
    crossGameSettings.maximum = $("crossGameMaximum").checked;
    renderCrossGameOptionsSummary();
  };
  $("crossGameSettings").oninput = read;
  $("crossGameSettings").onchange = read;
  $("crossGameOptionsDone").onclick = () => {
    if (running) return closeDialog();
    if (![...$("crossGameSettings").querySelectorAll("input")].every(input => input.reportValidity())) return;
    read(); closeDialog();
    if (start) start();
  };
  (running ? $("crossGameOptionsDone") : $("crossGameMaximum")).focus();
}
async function openCrossGameResults(ov, filter='matches') {
  const slug=ov.slug;
  crossGameDrawerResults=null;
  dialog('Matches from other games', `<p class="small muted">Saved results across searches. Only verified byte matches count toward progress.</p><label class="field"><span>Show</span><select id="crossGameFilter"><option value="matches">Verified matches</option><option value="improved">Recent improvements</option><option value="compiler">Compiler leads</option><option value="steps">What each similar-code step found</option><option value="all">Recent checks</option></select></label><p id="crossGameDrawerStatus" class="small muted" role="status"></p><div id="crossGameSteps" hidden></div><ol class="transfer-list" id="crossGameRecent"></ol>`, 'cross-game-results');
  $('dialogBody').dataset.crossSlug=slug;
  $('crossGameFilter').value=filter;
  renderCrossGameResults(ov);
  const active=()=>S.slug===slug && S.dialogKind==='cross-game-results' && $('dialogBody').dataset.crossSlug===slug;
  const status=$('crossGameDrawerStatus');
  const finish=beginWork(status,'Loading saved results',[], '');
  try {
    const data=await api(`/api/cross-game?slug=${encodeURIComponent(slug)}&all_matches=1`);
    if(active()){ crossGameDrawerResults=data.results; $('crossGameDrawerStatus').textContent=''; renderCrossGameResults({...ov,cross_game:data.results}); }
  } catch(error){if(active())showJobError(status,`Could not load saved results: ${error.message}`);}
  finally{finish();if(status._workStatus?.dataset.state==='done')status._workStatus.hidden=true;}
}
function renderCrossGameResults(ov) {
  const cross = {...(ov.cross_game || {counts:{},recent:[]})};
  if (crossGameDrawerResults) {
    for (const key of ['matches', 'compiler_leads']) {
      const rows = [...(crossGameDrawerResults[key] || []), ...(cross[key] || [])];
      const merged = new Map(rows.map(row => [JSON.stringify([row.target,row.source_slug,row.source,row.created_at]), row]));
      cross[key] = [...merged.values()].sort((a,b) => (b.created_at || 0) - (a.created_at || 0));
    }
  }
  const run = $("crossGameRun"), tried = Object.values(cross.counts).reduce((a,b)=>a+b,0);
  const filter = $("crossGameFilter").value;
  $("crossGameSteps").hidden = filter !== 'steps';
  $("crossGameRecent").hidden = filter === 'steps';
  $("crossGameFilter").onchange = () => {$("crossGameFilter")._chosen=true;crossStepView.step=null;renderCrossGameResults(ov);};
  if (filter === 'steps') { renderCrossGameSteps(ov, crossGameDrawerResults?.similar_steps); return; }
  const rows = filter === 'matches' ? (cross.matches || cross.recent.filter(r => r.outcome === 'match'))
    : filter === 'compiler' ? (cross.compiler_leads || cross.recent.filter(r => r.outcome === 'compiler'))
    : filter === 'improved' ? cross.recent.filter(r => r.outcome === 'improved') : cross.recent;
    const list = $("crossGameRecent");
    const expanded = new Set([...list.querySelectorAll('details[open]')].map(d => d.dataset.transferDetail));
    list.innerHTML = rows.map((r) => {
      const detailKey = encodeURIComponent(JSON.stringify([ov.slug, r.created_at, r.target, r.source_slug, r.source, r.reason]));
      const matched = r.outcome === 'match', improved = r.outcome === 'improved', compilerLead = r.outcome === 'compiler';
      const status = matched ? 'Verified byte match' : compilerLead ? 'Exact with alternate compiler' : improved ? 'Improved · not matched' : r.outcome === 'miss' ? 'Not matched' : r.outcome === 'skip' ? 'Skipped' : r.outcome === 'asm' ? 'Assembly only' : r.outcome;
      const similarity = (r.reason || '').match(/similar code \((\d+)%\)/);
      const score = (r.reason || '').match(/score\s+(\d+)/);
      const previous = (r.reason || '').match(/previous score\s+(\d+|None)/);
      const scoreText = matched ? 'Exact match' : compilerLead ? 'Review compiler settings' : score ? previous && previous[1] !== 'None' ? `${previous[1]} → ${score[1]}` : previous ? `First score: ${score[1]}` : `Score: ${score[1]}` : 'No score';
      const targetLink = `<button class="fn" type="button" data-transfer-function="${esc(r.target)}" data-slug="${esc(ov.slug)}" title="Open target function"><b>${esc(r.target)}</b></button>`;
      const sourceLink = r.source_slug ? `<button class="fn" type="button" data-transfer-function="${esc(r.source)}" data-slug="${esc(r.source_slug)}" title="Open original function in ${esc(r.game)}">${esc(r.source)}</button>` : esc(r.source);
      const hint = similarity ? `Assembly similarity: ${similarity[1]}%` : '';
      return `<li class="transfer-row"><div class="transfer-target">${targetLink}<span class="transfer-status ${matched ? 'verified' : improved ? 'improved' : ''}">${esc(status)}</span></div>
        <div class="transfer-source"><span>From ${esc(r.game)}</span>${sourceLink}</div>
        <div class="transfer-score ${improved ? 'improved' : ''}" title="${esc(r.reason || (matched ? 'The receiving game verified identical bytes.' : 'No scored result.'))}"><strong>${esc(scoreText)}</strong><span>${matched ? 'Byte for byte' : score ? 'Mismatch score · lower is better' : hint || 'Not compiled'}</span>${score && hint ? `<span>${hint}</span>` : ''}</div>${!matched && r.reason ? `<details class="transfer-diagnostic" data-transfer-detail="${esc(detailKey)}"${expanded.has(detailKey) ? " open" : ""}><summary>Check details</summary><p>${esc(r.reason.split(';').filter(part=>part.trim()!=='transfer').join(' · '))}</p></details>` : ''}</li>`;
    }).join('') || `<li class="transfer-empty">${filter === 'matches' ? run._working ? 'Searching indexed matches first. Candidate checks and rejection reasons appear here as they finish.' : tried ? 'No exact matches from these checks yet. Choose Recent checks to see why candidates did not pass.' : 'Start a search to check saved matches first, then other projects and local SDKs.' : filter === 'improved' ? 'No partial improvements among recent attempts.' : filter === 'compiler' ? 'No exact results under alternate compiler settings yet.' : 'No recent transfer attempts.'}</li>`;

  $("crossGameRecent").onclick = e => {
    const button = e.target.closest("button[data-transfer-function]");
    if (button) openNoted(button.dataset.slug, button.dataset.transferFunction);
  };
  $("crossGameFilter").onchange = () => {$("crossGameFilter")._chosen=true;renderCrossGameResults(ov);};
}
// Sort choices survive the drawer's refreshes; `step` is the step whose close misses are listed.
const crossStepView = {sort: {key: 'matched', descending: true}, closeSort: {key: 'percent', descending: true}, step: null};
function crossSortedRows(rows, sort) {
  return rows.map((row, index) => ({row, index})).sort((a, b) => {
    const av = a.row[sort.key], bv = b.row[sort.key];
    if (av == null || bv == null) return av == null ? bv == null ? a.index - b.index : 1 : -1;  // missing values last
    const order = typeof av === 'number' ? av - bv : String(av).localeCompare(String(bv), undefined, {numeric: true});
    return order * (sort.descending ? -1 : 1) || a.index - b.index;
  }).map(item => item.row);
}
function crossSortHeads(columns, sort, attr) {
  return columns.map(([key, label]) => `<th scope="col" aria-sort="${sort.key === key ? sort.descending ? 'descending' : 'ascending' : 'none'}"><button type="button" class="table-sort" ${attr}="${key}">${label}<span aria-hidden="true">${sort.key === key ? sort.descending ? ' ↓' : ' ↑' : ' ↕'}</span></button></th>`).join('');
}
function renderCrossGameSteps(ov, report) {
  const box = $("crossGameSteps");
  if (!report) { box.innerHTML = '<p class="small muted">Loading what each step found…</p>'; return; }
  if (!report.steps.length) { box.innerHTML = '<p class="small muted">The similar-code search has not tried this game\'s functions yet. Start a search to see which steps find matches.</p>'; return; }
  const view = crossStepView;
  if (view.step) {
    const step = report.steps.find(s => s.step === view.step);
    const rows = crossSortedRows(report.close.filter(r => r.step === view.step), view.closeSort);
    box.innerHTML = `<p><button type="button" class="ghost small-btn" data-cross-steps-back>← All steps</button></p><p class="small muted">${esc(step?.label || view.step)}: open functions whose C from this step compiled to at least 90% of the target. Open one to start from that C.</p>${rows.length ? `<div class="compiler-table"><table><thead><tr>${crossSortHeads([['function','Function'],['percent','Closest'],['similarity','Code similarity'],['donor','Donor'],['game','Game']], view.closeSort, 'data-cross-close-sort')}</tr></thead><tbody>${rows.map(r => `<tr><td><button class="fn" type="button" data-transfer-function="${esc(r.function)}" data-slug="${esc(ov.slug)}">${esc(r.function)}</button></td><td>${r.percent.toFixed(1)}%</td><td>${r.similarity == null ? '—' : `${r.similarity}%`}</td><td>${r.donor_slug ? `<button class="fn" type="button" data-transfer-function="${esc(r.donor)}" data-slug="${esc(r.donor_slug)}">${esc(r.donor)}</button>` : esc(r.donor)}</td><td>${esc(r.game)}</td></tr>`).join('')}</tbody></table></div>` : '<p class="small muted">None of them is open any more.</p>'}`;
  } else {
    const rows = crossSortedRows(report.steps, view.sort);
    box.innerHTML = `<p class="small muted">Each step of the similar-code search, from what it has recorded for this game. A close miss is a function still open whose C from that step compiled to at least 90% of the target.</p><div class="compiler-table"><table><thead><tr>${crossSortHeads([['label','Step'],['functions','Functions tried'],['matched','Matched'],['rate','Match rate'],['close','Close misses'],['unbuilt','Didn\'t build'],['checks','Checks']], view.sort, 'data-cross-step-sort')}</tr></thead><tbody>${rows.map(r => `<tr><td>${esc(r.label)}</td><td>${r.functions.toLocaleString()}</td><td><b>${r.matched.toLocaleString()}</b></td><td>${r.rate == null ? '—' : `${r.rate.toFixed(1)}%`}</td><td>${r.close ? `<button type="button" class="link-btn" data-cross-step-close="${esc(r.step)}" title="List these functions">${r.close.toLocaleString()}</button>` : '0'}</td><td>${r.unbuilt.toLocaleString()}</td><td>${r.checks.toLocaleString()}</td></tr>`).join('')}</tbody></table></div>`;
  }
  box.onclick = e => {
    const sortBy = (state, key) => { state.descending = state.key === key ? !state.descending : true; state.key = key; };
    const fn = e.target.closest("button[data-transfer-function]");
    if (fn) return openNoted(fn.dataset.slug, fn.dataset.transferFunction);
    const stepSort = e.target.closest("[data-cross-step-sort]"), closeSort = e.target.closest("[data-cross-close-sort]");
    if (stepSort) sortBy(view.sort, stepSort.dataset.crossStepSort);
    else if (closeSort) sortBy(view.closeSort, closeSort.dataset.crossCloseSort);
    else if (e.target.closest("[data-cross-step-close]")) view.step = e.target.closest("[data-cross-step-close]").dataset.crossStepClose;
    else if (e.target.closest("[data-cross-steps-back]")) view.step = null;
    else return;
    renderCrossGameSteps(ov, report);
  };
}
function renderCrossGameProgress(p) {
  const known=p.total>0 && p.done!=null;
  $('crossGamePhaseStatus').textContent=`${p.phase || 'Checking candidates'}${known ? ` · ${p.done.toLocaleString()} / ${p.total.toLocaleString()} (${Math.floor(100*p.done/p.total)}%)` : ''}${p.game ? ` · ${p.game}` : ''}${p.function ? ` · ${p.function}` : ''}`;
  $('crossGameLeadStatus').textContent=`${Number(p.indexed_candidates || 0).toLocaleString()} target functions with indexed shared code · ${Number(p.cached_skips || 0).toLocaleString()} unchanged rejected candidates skipped${p.donor ? ` · source: ${p.donor}` : ''}`;
  const phaseBar=$('crossGamePhaseBar');phaseBar.hidden=!known;
  $('crossGameActivity').hidden=known;
  $('crossGameActivity').setAttribute('aria-label',p.phase || 'Checking candidates');
  if(known){phaseBar.max=p.total;phaseBar.value=p.done;}
}

/* How often the Libraries panel asks again while the app is still preparing the project's shared metadata (a 503
   from read_cache's single-flight wait), before it says so in the panel instead of failing Settings. */
const SDK_SELECTION_RETRIES = 5;
/* Machine drafts run one job per project on the server (`draft_jobs[slug]`), so several projects can regenerate at
   once. The panel is shared, so it follows only the shown project's job: switching projects resets it and reattaches
   to that project's running job, if any; a follower for another project stops touching the panel. A job started in
   one project used to keep writing its progress into the panel after the user opened another. */
const draftPanel = {owner: null};
function draftControls() {
  return [$('regenerateMachineDrafts'), $('machineDraftIncludeAll'), $('machineDraftThreads')].filter(Boolean);
}
function resetDraftPanel() {
  const log = $('machineDraftLog'), stop = $('machineDraftStop');
  draftPanel.owner = null;
  if (!log) return;
  log._workBar?.remove?.();
  log._workBar = null;
  if (log._workStatus) { log._workStatus.textContent = ''; delete log._workStatus.dataset?.state; }
  if (log._errorBox) log._errorBox.hidden = true;
  log.textContent = '';
  log.hidden = true;
  if (stop) stop.hidden = true;
  draftControls().forEach(control => { control.disabled = false; });
}
async function followDraftJob(slug, starting) {
  const log = $('machineDraftLog'), stop = $('machineDraftStop');
  const owner = {slug, job: null};
  draftPanel.owner = owner;
  const mine = () => draftPanel.owner === owner && S.slug === slug;
  let summary = null;
  log._showJobProgress = true;
  if (stop) {
    stop.hidden = false; stop.disabled = true;
    stop.onclick = async () => {
      if (!owner.job || !mine()) return;
      stop.disabled = true;
      try { await api('/api/job/cancel', {method:'POST',body:{id:owner.job}}); }
      catch (error) { if (mine()) { stop.disabled = false; showJobError(log, error.message); } }
    };
  }
  log.hidden = false;
  const finish = beginWork(log, 'Regenerating machine drafts', draftControls(), 'Draft refresh finished');
  showJobError(log, '');
  try {
    owner.job = typeof starting === 'function' ? await starting(log, mine) : starting;
    if (!mine()) return;
    if (stop) stop.disabled = false;
    const result = await followJob(owner.job, log, lines => { if (mine()) log.hidden = lines.length === 0; }, mine);
    if (result) summary = `${result.completed} / ${result.total} functions reviewed · ${result.compiled} compiling · ${result.matched} matched · ${result.skipped} skipped · ${result.failed} failed`;
  } catch(error) { if (mine()) showJobError(log, error.message); }
  finally {
    // Another project's panel is showing now: it was reset on the switch, and this run leaves it alone.
    if (mine()) {
      draftPanel.owner = null;
      if (stop) stop.hidden = true;
      finish();
      if (summary && log._workStatus) log._workStatus.textContent = summary;
      if (!log.textContent.trim()) log.hidden = true;
    }
  }
}
async function attachDraftJob(slug) {
  let state;
  try { state = await api(`/api/drafts?slug=${encodeURIComponent(slug)}&job=1`); } catch { return; }
  if (!state?.job || S.slug !== slug || draftPanel.owner) return;
  let job;
  try { job = await api(`/api/job?id=${encodeURIComponent(state.job)}&log=0`); } catch { return; }
  if (job?.state !== 'running' || S.slug !== slug || draftPanel.owner) return;
  followDraftJob(slug, state.job);
}

async function renderSdkSelection() {
  const slug = S.slug, gen = S.gen;
  let data;
  for (let attempt = 0; ; attempt++) {
    try { data = await api(`/api/sdk-library?slug=${encodeURIComponent(slug)}`); break; }
    catch (error) {
      if (slug !== S.slug || gen !== S.gen) return;
      if (!transientPoll(error)) {
        // Any other refusal is the panel's to show: thrown, it ended renderProjectSettings (a crash report from the page).
        $("sdkDetected").textContent = `Could not read this game's libraries: ${error.message}`;
        return;
      }
      if (attempt >= SDK_SELECTION_RETRIES) {
        // Still busy: the rest of Settings stays usable, and the panel says why it's empty; reopening retries.
        $("sdkDetected").textContent = "This game's libraries are still being prepared. Reopen Settings in a moment to see them.";
        return;
      }
      await sleep(1000 * (attempt + 1));
      if (slug !== S.slug || gen !== S.gen) return;
    }
  }
  if (slug !== S.slug || gen !== S.gen) return;
  $("sdkMode").value = data.selection === null ? "auto" : "manual";
  const detected = data.libraries.filter(r => r.detected);
  $("sdkDetected").textContent = detected.length
    ? `${detected.length} SDK signature collections share function patterns with this game.`
    : "No library signatures detected yet. Add folders in global Settings or build the imported project's target objects first.";
  $("sdkChoices").innerHTML = data.libraries.map(r => `<label class="check"><input type="checkbox" data-sdk-corpus="${esc(r.corpus)}" ${r.enabled ? "checked" : ""}><span>${esc(r.corpus.split(" / sha256:")[0])} · ${r.detected} fingerprints</span></label>`).join("");
  const toggle = () => { $("sdkChoices").hidden = $("sdkMode").value === "auto"; };
  $("sdkMode").onchange = toggle; toggle();
  $("sdkSetAsideC").hidden = !data.set_aside_c_available;
  if (!$("sdkSetAsideCOn")._edited) $("sdkSetAsideCOn").checked = !!data.set_aside_c;
  $("sdkSetAsideCOn").onchange = () => { $("sdkSetAsideCOn")._edited = true; };
  $("sdkSetAsideCCount").textContent = data.set_aside_c_count ? `${data.set_aside_c_count.toLocaleString()} set aside so far.` : "";
  const log = $("sdkSelectionLog");
  if (data.job && !log._following && !log._saving) followSdkSetAside(data.job, slug);  // reattach to a running check
}
/* The check that turning the setting on starts: every identified function in one run, with progress and Stop. */
async function followSdkSetAside(job, slug) {
  const log = $("sdkSelectionLog"), stop = $("sdkSetAsideCStop");
  if (log._following === job) return;
  log._following = job; log.hidden = false; log._showJobProgress = true;
  const finish = beginWork(log, "Setting aside library functions", [$("sdkSelectionSave"), $("sdkSetAsideCOn")], "Library check finished.");
  stop.hidden = false; stop.disabled = false;
  stop.onclick = async () => {
    stop.disabled = true; log._workStatus.textContent = "Stopping…";
    try { await api("/api/job/cancel", { method: "POST", body: { id: job } }); }
    catch (e) { stop.disabled = false; showJobError(log, e.message); }
  };
  try {
    await followJob(job, log, null, () => slug === S.slug);
  } catch (e) { showJobError(log, e.message); }
  finally {
    finish(); stop.hidden = true; log._following = null;
    if (slug === S.slug) await renderSdkSelection().catch(() => {});
  }
}
$("sdkSelectionSave").onclick = async () => {
  const log = $("sdkSelectionLog"), button = $("sdkSelectionSave");
  showJobError(log, "");
  const finish = beginWork(log, "Saving this game's libraries", [button, $("sdkSetAsideCOn")], "Library selection saved.");
  let job = null;
  log._saving = true;  // Save follows the check it starts once its own status is done
  try {
    const selection = $("sdkMode").value === "auto" ? null : Array.from($("sdkChoices").querySelectorAll("input:checked"), e => e.dataset.sdkCorpus);
    const body = { slug: S.slug, selection };
    if (!$("sdkSetAsideC").hidden) body.set_aside_c = $("sdkSetAsideCOn").checked;
    ({ job } = await api("/api/sdk-library", { method: "POST", body }));
    $("sdkSetAsideCOn")._edited = false;
    S.ov = await api(`/api/project?slug=${encodeURIComponent(S.slug)}`);
    await renderProjectSettings();
  } catch (e) { showJobError(log, e.message); } finally { finish(); log._saving = false; }
  if (job) followSdkSetAside(job, S.slug);
};

$("sdkImport").onclick = async () => {
  const button = $("sdkImport"), log = $("sdkLog");
  showJobError(log, "");
  const finish = beginWork(log, "Indexing local SDK signatures", [button], "SDK signatures indexed.");
  try {
    const result = await api("/api/sdk-signatures", { method: "POST", body: {
      slug: S.slug, path: $("sdkPath").value, corpus: $("sdkCorpus").value,
      source_path: $("sdkSourcePath").value, header_path: $("sdkHeaderPath").value } });
    log.hidden = false;
    await renderSdkSelection();
    log.textContent = `${result.signatures} signatures and ${result.sources || 0} C definitions indexed from ${result.corpus}.`;
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
};
