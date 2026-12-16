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


/* ------------------------------------------------------------------ export: the base for ports and mods
   The header's Export button opens it in the side panel (it was a Source tab). */
function openExport() {
  const fork = S.ov.kind === "fork";
  dialog(fork ? "The source code" : "Export the source code", `<p id="srcText"></p><p class="muted small" id="srcWhen"></p><div class="src-state" id="srcState"></div>
    <div class="row"><button class="primary" id="srcExport" type="button">Export project</button><button class="ghost" id="srcOpen" type="button">Open folder</button><button class="ghost" id="srcOriginal" type="button" hidden>Open original checkout</button></div>
    <pre class="joblog tall" id="expLog" hidden></pre><div id="expResult"></div>`, "export");
  $("srcOpen").onclick = () => openFolder();
  $("srcExport").onclick = exportNow;
  $("srcOriginal").onclick = async () => {
    const button = $("srcOriginal");
    button.disabled = true; button.textContent = "Opening…";
    try {
      const result = await api("/api/open", { method: "POST", body: { slug: S.slug, original: true } });
      if (!result.ok) throw new Error(result.message || "Could not open the original checkout.");
      toast("Opened the original checkout.");
    } catch (e) { toast(e.message, "error"); }
    finally { button.disabled = false; button.textContent = "Open original checkout"; }
  };
  renderSource(S.ov);
}
const exportOpen = () => S.dialogKind === "export" && !$("dialog").hidden;
function renderSource(ov) {
  const ex = ov.export, fork = ov.kind === "fork";
  $("srcExport").hidden = fork || !ov.exportable;
  $("srcOriginal").hidden = !ov.rom_reference;
  $("srcWhen").textContent = !fork && ex ? `exported ${since(ex.t)}` : "";
  if (fork) {
    const rb = ov.rebuild;
    $("srcText").innerHTML = ov.rom_reference
      ? `This local analysis compares functions with your game. The original public checkout is preserved, and <code>reference/</code> contains a copy of its source for investigation. Matches are committed locally; rebuilding the whole game with those matches is not available yet.`
      : ov.origin === "scratch"
      ? `This project <b>is</b> the source tree: a ${ov.layout || "decomp"} project that rebuilds your game on every build. Every match is committed to git in the project folder.`
        + (rb ? `<p class="small ${rb.identical ? "ok" : "warn-text"}">${rb.identical ? `✓ ${esc(rb.what || "The rebuilt game")} is your copy, byte for byte` + (/padding/.test(rb.detail) ? " (up to the padding at its end: your copy is trimmed)." : ".")
          : `The rebuilt game isn't your copy byte for byte yet: ${esc(rb.detail)}. Decompiling works anyway: every function is compared with your copy's own code.`}</p>` : "")
      : `This project <b>is</b> the source tree${ov.repo_url ? ` (a fork of <a class="link" href="${esc(ov.repo_url)}" target="_blank" rel="noopener">${esc(ov.repo_url.replace(/^https?:\/\//, ""))}</a>)` : ""}. Every match is committed to its main branch: a buildable repository you can push as your own.`;
    if ($("srcState")._working) return;
    setHtml($("srcState"), `<div class="row"><button class="ghost small-btn" id="forkMeasure" type="button">Re-measure with objdiff</button>${rb ? `<button class="ghost small-btn" id="romCheck" type="button">Rebuild the game and compare</button>` : ""}</div><pre class="joblog" id="sourceCheckLog" hidden></pre>`);
    if (rb) $("romCheck").onclick = async () => {
      const panel = $("srcState"), log = $("sourceCheckLog");
      panel._working = true;
      showJobError(log, "");
      const finish = beginWork(log, "Rebuilding and comparing game", [...panel.querySelectorAll("button")], "Game rebuild and comparison finished.");
      toast("Rebuilding the game and comparing it with your copy…");
      try {
        const { job } = await api("/api/fork/rom-check", { method: "POST", body: { slug: S.slug } });
        const r = await followJob(job, log);
        toast(r.identical ? `${r.what || "The rebuilt game"} is your copy, byte for byte.` : `Not identical yet: ${esc(r.detail)}`, r.identical ? "match" : "");
        S.ov = await api(`/api/project?slug=${S.slug}`);
        panel._working = false;
        if (panel === $("srcState")) renderSource(S.ov);
      } catch (e) { showJobError(log, e.message); } finally { finish(); panel._working = false; }
    };
    $("forkMeasure").onclick = async () => {
      const panel = $("srcState"), log = $("sourceCheckLog");
      panel._working = true;
      showJobError(log, "");
      const finish = beginWork(log, "Measuring project", [...panel.querySelectorAll("button")], "Project measurement finished.");
      toast("Measuring the whole project with objdiff…");
      try { const { job } = await api("/api/fork/check", { method: "POST", body: { slug: S.slug } }); await followJob(job, log); toast("Progress updated.", "match"); refreshMap(); }
      catch (e) { showJobError(log, e.message); } finally { finish(); panel._working = false; }
    };
    return;
  }
  if (!ov.exportable) {
    $("srcText").textContent = `Exporting a rebuildable project isn't available for ${ov.platform_name || "this platform"} yet. Your matched C is kept in the project.`;
    $("srcState").innerHTML = "";
    return;
  }
  $("srcText").innerHTML = "decompdecomp writes a complete decompilation project: the matched functions as C, everything else as assembly, a linker script and <code>build.py</code>. Then it builds it to prove it rebuilds your game <b>byte for byte</b>. It's the base for ports and mods; game code and data stay out of git, so the tree is safe to put in a repository.";
  const stale = ex && ex.matched != null && ex.matched < ov.matched;
  $("srcState").innerHTML = !ex ? `<span class="muted small">Not exported yet.</span>`
    : `<div class="src-line ${ex.identical === false ? "bad" : "ok"}">${ex.identical === false ? "✕ the last rebuild differed" : "✓ rebuilds byte for byte"}</div>
       <div class="src-line">${ex.matched != null ? `${ex.matched.toLocaleString()} of ${ex.functions.toLocaleString()} functions in C` : ""}${stale ? ` · <b>${ov.matched - ex.matched} new matches since</b>` : ""}</div>
       ${ex.path ? `<div class="src-line">${esc(ex.path)}</div>` : ""}`;
  $("srcExport").textContent = ex ? "Export again" : "Export project";
  renderProjectLayout(ov);
}
/* A ROM project laid out as a project folder: the export plus guessed source files (rom/project_layout.py). */
function renderProjectLayout(ov) {
  const pl = ov.project_layout, state = $("srcState");
  if (!state || state._working) return;
  const ed = pl && pl.edits, kept = ed ? ed.kept || [] : [];
  const edits = !ed || !(ed.judged || ed.waiting) ? "" : `<p class="small">Your edits, last refresh: ${ed.judged.toLocaleString()} files judged, ${ed.matched.toLocaleString()} functions matched${ed.waiting ? `, ${ed.waiting.toLocaleString()} files waiting (an agent held a function)` : ""}.</p>${kept.length ? `<details class="small"><summary>${kept.length.toLocaleString()} not taken, kept in the folder</summary><ul>${kept.map(k => `<li><code>${esc(k.path)}</code>: ${esc(k.said)}</li>`).join("")}</ul></details>` : ""}`;
  state.insertAdjacentHTML("beforeend", `<div class="src-layout"><p class="small">${pl
      ? `Project folder: <b>${pl.units.toLocaleString()}</b> guessed source files, ${pl.confirmed.toLocaleString()} fully matched (<code>units.json</code>), set up ${since(pl.t)}. Edit or add <code>src/&lt;segment&gt;/&lt;function&gt;.c</code> there; Refresh judges each changed file like Try.`
      : "Also lay this game out as a project folder: the export plus a guess at its source files, refined as functions match. Agents keep working as they do now."}</p>${edits}
    <button class="ghost small-btn" id="srcLayout" type="button">${pl ? "Refresh project folder" : "Set up as a project folder"}</button></div>`);
  $("srcLayout").onclick = layoutNow;
}
async function layoutNow() {
  const log = $("expLog"), state = $("srcState");
  state._working = true;
  const finish = beginWork(log, "Setting up project folder", [$("srcExport"), $("srcLayout")], "Project folder ready.");
  showJobError(log, "");
  try {
    const { job } = await api("/api/project-layout", { method: "POST", body: { slug: S.slug } });
    const r = await followJob(job, log);
    toast(`Project folder ready: ${r.units} guessed source files.`, "match");
    S.ov = await api(`/api/project?slug=${S.slug}`);
  } catch (e) { showJobError(log, e.message); if (!exportOpen()) toast(esc(e.message), "err"); }
  finally { finish(); state._working = false; if (exportOpen()) renderSource(S.ov); }
}
async function exportNow() {
  const log = $("expLog");
  const finish = beginWork(log, "Exporting project", [$("srcExport")], "Project export finished.");
  showJobError($("expLog"), "");
  $("expResult").innerHTML = "";
  try {
    const { job } = await api("/api/export", { method: "POST", body: { slug: S.slug } });
    const r = await followJob(job, $("expLog"));
    if (!exportOpen()) return toast(r.identical === false ? "Exported, but the rebuild differs: Export says why." : "Exported: it rebuilds your game byte for byte.", r.identical === false ? "err" : "match");
    $("expResult").innerHTML = r.identical === false
      ? `<div class="notice bad"><span><b>Exported, but the rebuild differs.</b> ${esc(r.log.split("\n").filter(Boolean).pop() || "")}</span></div>`
      : `<div class="notice room"><span><b>Rebuilds byte for byte.</b> ${r.matched != null ? `${r.matched} of ${r.functions} functions are C.` : ""}</span></div>${cmdBox(`cd "${r.path}" && python build.py`)}`;
    wireCopies($("expResult"));
    S.ov = await api(`/api/project?slug=${S.slug}`);
    renderSource(S.ov);
  } catch (e) { showJobError(log, e.message); if (!exportOpen()) toast(esc(e.message), "err"); } finally { finish(); }
}

/* ------------------------------------------------------------------ project settings */
function projectCompilerFacts(ov) {
  const c = ov.project_compiler;
  if (ov.kind !== "fork" || !c) return [];
  return [c.name ? ["Compiler (declared)", c.name] : null,
    c.command ? ["Compiler command (declared)", c.command] : null,
    ...(c.flags || []).map(f => [f.variable + " (declared)", f.value]),
    c.overrides?.length ? ["Per-file flags (declared)", c.overrides.map(f => `${f.pattern}: ${f.variable} ${f.operator} ${f.value}`).join("; ")] : null,
    c.sources?.length ? ["Compiler settings read from", c.sources.join(", ") + ". " + c.note] : null].filter(Boolean);
}

function blockerReviewHTML(items) {
  if (!items.length) return '<div class="blocker-empty"><b>No blocker reports to review</b><p>Reports appear here when agents repeatedly report a blocker without compiling. You can keep working as usual.</p></div>';
  return items.map(item=>{
    const changed=item.changed || [], releases=item.releases || [];
    const state=item.historical ? 'Older reports · recheck needed' : item.needs_review ? 'Needs your review' : 'Build inputs changed';
    const guidance=item.historical ? 'Older notes are not tied to the current build. Open the function and recheck the concern against its current source and compiler.'
      : changed.length ? 'The build inputs changed since these reports. Inspect the updated function before deciding whether the blocker still applies.'
      : 'Check the saved C and compiler settings against the agent notes before deciding the next experiment.';
    return `<article class="blocker-review-card"><header><h3 class="mono">${esc(item.function)}</h3><span class="blocker-state">${state}</span></header><div class="blocker-facts"><span><b>${item.no_compile_releases}</b> ${item.no_compile_releases===1 ? 'report' : 'reports'} without a compile</span>${item.score!=null ? `<span>Saved score <b>${esc(item.score)}</b></span>` : ''}</div><p class="blocker-guidance">${guidance}</p>${!item.historical && changed.length ? `<p class="small muted">Changed: ${esc(changed.join(', '))}.</p>` : ''}<details class="blocker-evidence"><summary>Read agent notes <span class="muted">(${releases.length})</span></summary><ol>${releases.map(r=>`<li><header><b>${esc(r.agent)}</b>${r.at ? `<time datetime="${esc(new Date(r.at*1000).toISOString())}">${esc(new Date(r.at*1000).toLocaleString())}</time>` : ''}</header><span class="small muted">${r.compiled ? 'Compiled during this turn' : 'No compile during this turn'}</span><p>${esc(r.notes)}</p></li>`).join('')}</ol></details><footer><button type="button" class="primary small-btn" aria-label="Open ${esc(item.function)}" data-blocker-function="${esc(item.function)}">Open function <span aria-hidden="true">↗</span></button>${item.needs_review ? `<button type="button" class="ghost small-btn" title="Record this review; matching status and paused work stay unchanged" aria-label="Mark ${esc(item.function)} reviewed" data-ack-blocker="${esc(item.function)}">Mark reviewed</button>` : ''}</footer></article>`;
  }).join('');
}
let blockerReviewRequest=0;
async function loadBlockerReviews() {
  const slug=S.slug, gen=S.gen, request=++blockerReviewRequest;
  if (!slug) return;
  const items=$("agentBlockerItems");
  if(items.dataset.slug!==slug){items.dataset.slug=slug;items.innerHTML='<p class="small muted">Loading reports…</p>';$("agentBlockerContext").textContent='— Loading';}
  const refresh=$("agentBlockerRefresh");
  refresh.disabled=true; refresh.innerHTML='<span class="spin-dot" aria-hidden="true"></span> Refreshing…';
  refresh.setAttribute("aria-busy","true");
  const work=$("agentBlockerWork"), finish=beginWork(work,'Loading blocker reports',[], '');
  const status=$("agentBlockerStatus");status.textContent="";status.hidden=true;
  try{
    const result=await api(`/api/agent-reviews?slug=${encodeURIComponent(slug)}`);
    if(S.slug!==slug || S.gen!==gen || request!==blockerReviewRequest)return;
    const count=result.items.filter(i=>i.needs_review).length;
    $("agentBlockerContext").textContent=count ? `— ${count} ${count===1 ? "needs" : "need"} review` : result.items.length ? '— Updated inputs to inspect' : '— Nothing to review';
    $("agentBlockerItems").innerHTML=blockerReviewHTML(result.items);
  }catch(error){if(S.slug===slug && S.gen===gen && request===blockerReviewRequest){$("agentBlockerContext").textContent='— Could not load';showJobError(work,error.message);}}
  finally{finish();if(request===blockerReviewRequest){refresh.disabled=false;refresh.textContent='↻ Refresh';refresh.removeAttribute("aria-busy");}}
}
$("agentBlockerRefresh").onclick=event=>{event.preventDefault();event.stopPropagation();loadBlockerReviews();};
$("agentBlockerItems").onclick=async event=>{
  const link=event.target.closest('[data-blocker-function]');
  if(link){openFn(link.dataset.blockerFunction);return;}
  const ack=event.target.closest('[data-ack-blocker]');
  if(!ack || ack.disabled)return;
  const slug=S.slug, gen=S.gen, work=$("agentBlockerWork");
  ack.innerHTML='<span class="spin-dot" aria-hidden="true"></span> Marking reviewed…';
  ack.setAttribute("aria-busy","true");
  const finish=beginWork(work,'Saving review',[ack],'');
  try{
    await api('/api/agent-review',{method:'POST',body:{slug,function:ack.dataset.ackBlocker}});
    if(S.slug!==slug || S.gen!==gen)return;
    await loadBlockerReviews();
    if(S.slug===slug && S.gen===gen){const status=$("agentBlockerStatus");status.textContent='Marked reviewed. Function status and paused work are unchanged.';status.hidden=false;}
  }catch(error){if(S.slug===slug && S.gen===gen)showJobError(work,error.message);}
  finally{finish();ack.textContent='Mark reviewed';ack.removeAttribute("aria-busy");}
};

function dataRegionHTML(items) {
  return items.length ? items.map(item=>`<article class="profile-failure-card"><div class="profile-failure-heading"><b>${esc(item.unit || 'Default unit')}</b><span class="small muted">${item.stale ? 'Changed inputs · pause lifted' : item.status==='paused' ? 'New claims paused' : item.status==='dismissed' ? 'Dismissed' : 'Needs review'}</span></div><p class="mono small">0x${Number(item.start).toString(16).toUpperCase()}–0x${Number(item.end).toString(16).toUpperCase()} <span class="muted">· exclusive end · ${item.functions.length} entries</span></p><p class="small muted">ROM ${item.rom_start==null ? 'address unavailable' : '0x'+Number(item.rom_start).toString(16).toUpperCase()} · ${item.evidence.length} ${item.evidence.length===1 ? 'report' : 'reports'}</p><details class="more"><summary>Evidence and affected entries</summary>${item.evidence.map(e=>`<p class="small"><b>${esc(e.agent)}</b><br>${esc(e.reason)}</p>`).join('')}<div class="row wrap">${item.functions.map(f=>`<button type="button" class="link mono small" data-region-function="${esc(f.name)}">${esc(f.name)}</button><span class="small muted">${esc(f.status)}</span>`).join('')}</div></details><div class="row wrap">${item.status!=='dismissed' ? `<button type="button" class="ghost small-btn" data-region-id="${esc(item.id)}" data-region-action="${item.status==='paused' ? 'resume' : 'pause'}" ${item.stale ? 'disabled' : ''}>${item.status==='paused' ? 'Resume new claims' : 'Pause new claims for review'}</button><button type="button" class="ghost small-btn" data-region-id="${esc(item.id)}" data-region-action="dismiss">Dismiss report</button>` : ''}</div></article>`).join('') : '<p class="small muted">No data regions reported. Agents can report a whole suspected table with its overlay and byte evidence.</p>';
}
async function loadDataRegions() {
  const slug=S.slug, gen=S.gen, work=$('dataRegionWork'), finish=beginWork(work,'Loading data region reviews',[], '');
  try {
    const result=await api(`/api/data-regions?slug=${encodeURIComponent(slug)}`);
    if(S.slug!==slug || S.gen!==gen)return;
    const reviewCount=result.items.filter(i=>i.status==='review').length;
    $('dataRegionContext').textContent=`— ${reviewCount} ${reviewCount===1 ? 'needs' : 'need'} review · ${result.items.filter(i=>i.status==='paused'&&!i.stale).length} paused`;
    $('dataRegionItems').innerHTML=dataRegionHTML(result.items);
  }catch(error){if(S.slug===slug)showJobError(work,error.message);}finally{finish();}
}
$('dataRegionRefresh').onclick=event=>{event.preventDefault();event.stopPropagation();loadDataRegions();};
$('dataRegionItems').onclick=async event=>{
  const link=event.target.closest('[data-region-function]');
  if(link){openFn(link.dataset.regionFunction);return;}
  const button=event.target.closest('[data-region-action]');
  if(!button)return;
  const slug=S.slug, work=$('dataRegionWork'), finish=beginWork(work,'Updating region review',[button],'');
  try {await api('/api/data-regions',{method:'POST',body:{slug,id:button.dataset.regionId,action:button.dataset.regionAction}});if(S.slug===slug)await loadDataRegions();}
  catch(error){showJobError(work,error.message);}finally{finish();}
};

function renderProjectFacts(ov) {
  const fork = ov.kind === "fork";
  const totalSize = ov.rom?.size;
  const codeSize = ov.bytes || 0;
  const hasSize = Number.isSafeInteger(totalSize) && totalSize > 0;
  const sizeFacts = hasSize ? [
    [ov.rom?.byte_order === "elf" ? "Total program size" : "Total ROM size", bytes(totalSize)],
    ["Estimated non-code data", totalSize >= codeSize
      ? `${bytes(totalSize - codeSize)} (total minus detected code; includes padding and unidentified code)`
      : "Unavailable: detected code exceeds the stored image size"]
  ] : [];
  const facts = [["Platform", ov.platform_name], ["Game", ov.rom?.title || ov.title], [fork ? "Version" : "Game code", ov.rom?.game_code || ov.version],
    !fork && ov.rom?.region ? ["Region", ov.rom.region] : null, fork ? ["Layout", ov.origin === "scratch" ? (ov.layout || "decomp") + " (from scratch)" : ov.fork_kind] : ["Compiler", `${ov.compiler.name} ${ov.compiler.flags.join(" ")}`],
    ...projectCompilerFacts(ov),
    ov.libultra ? ["Libultra (header)", ov.libultra.header_version || "Unknown"] : null,
    ov.libultra ? ["Libultra detection", ov.libultra.summary || ov.libultra.note] : null,
    ov.libultra ? ["Libultra signatures", ov.libultra.signature_candidates.slice(0, 3).map(r => `${r.corpus.split(" / ").slice(0, 2).join(" / ")}: ${r.fingerprints} exact fingerprints (${r.version_specific_fingerprints} specific to this version among local archives)`).join("; ") || "No matching local archive signatures indexed"] : null,
    fork && ov.repo_url ? ["Repository", ov.repo_url.replace(/^https?:\/\//, "")] : null,
    ["Functions", `${ov.functions.toLocaleString()} (${bytes(ov.bytes || 0)} of code)`],
    ...sizeFacts, ["Folder", ov.folder]].filter(Boolean);
  $("projFacts").innerHTML = facts.map(([k, v]) => `<div><dt>${esc(k)}</dt><dd>${esc(v || "—")}</dd></div>`).join("");
  renderScope(ov);
}

function renderPolishChecklist(slug, fork) {
  const panel = $("polishChecklist");
  if (panel.dataset.slug === slug) return;
  panel.dataset.slug = slug;
  $("polishChecklistPc").hidden = !fork;
  // Give pending requests their own elements when the user switches games.
  const oldForm = $("polishChecklistForm");
  panel.checklistForms ||= new Map();
  const existing = panel.checklistForms.get(slug);
  if (existing) {
    oldForm.replaceWith(existing.form);
    panel.ontoggle = existing.open;
    existing.open();
    return;
  }
  const form = oldForm.cloneNode(false);
  form.innerHTML = (panel.checklistTemplate ||= oldForm.innerHTML);
  oldForm.replaceWith(form);
  const log = form.querySelector("[data-checklist-log]");
  const checks = [...form.querySelectorAll("input")];
  const format = form.querySelector("select");
  const naming = checks.find(input => input.name === "require_name");
  const controls = [...checks, format, form.querySelector("button")];
  let loaded = false, pending = false;

  async function updateOptions(save) {
    if (pending || (save && !loaded)) return;
    pending = true;
    const selected = checks.filter(input => input.checked).map(input => input.name);
    showJobError(log, "");
    log.hidden = true;
    const finish = beginWork(log, save ? "Saving checklist" : "Loading checklist", controls,
      save ? "Checklist saved." : "");
    try {
      const options = await api(save ? "/api/polishing-checklist" : `/api/polishing-checklist?slug=${encodeURIComponent(slug)}`,
        save ? {method: "POST", body: {slug, selected, name_format: format.value}} : undefined);
      checks.forEach(input => { input.checked = options.selected.includes(input.name); });
      format.value = options.name_format;
      loaded = true;
    } catch (error) {
      const retry = save ? "" : " Close and reopen the checklist to try again.";
      showJobError(log, (error.message || String(error)) + retry);
    } finally {
      finish();
      controls.forEach(control => { control.disabled = !loaded; });
      pending = false;
      naming.onchange();
    }
  }

  naming.onchange = () => { format.disabled = pending || !loaded || !naming.checked; };
  panel.ontoggle = () => { if (panel.open && !loaded) updateOptions(false); };
  form.onsubmit = event => {
    event.preventDefault();
    if (S.slug === slug) updateOptions(true);
  };
  panel.checklistForms.set(slug, {form, open: panel.ontoggle});
  panel.ontoggle();
}

async function renderProjectSettings(keepRemoved = false) {
  const ov = S.ov;
  if (!ov) return;
  if (!keepRemoved) S.removedParts = [];  // a Removed part stays only for the remove that made it, not the next redraw
  $("reimportGame").hidden = ov.kind === "fork" && !ov.reimports;
  refreshReimport();
  renderProjectFacts(ov);
  loadDataRegions();
  loadBlockerReviews();
  $("codeAuditPanel").hidden = !S.ov?.code_audit;
  loadCodeAudit();
  const settingsGen = S.gen, settingsSlug = S.slug;
  if ($("compilerImprovements").dataset.slug !== S.slug) $("compilerImprovements").replaceChildren();
  if ($("compilerProgress").dataset.slug !== S.slug) {
    $("compilerProgress").hidden = true;
    $("compilerApplyMatches").checked = true;
    $("compilerAutoApply").checked = false;
    $("compilerLogDetails").hidden = true;
  }
  const fork = ov.kind === "fork";
  if (!fork) refreshCompilerComparison();
  $("reimportGame").hidden = fork && !ov.reimports;  // (a PC project analyses its program again)
  // a fork's build sets its compilers, except where each source file has one (DS): then the same panel, with the
  // project's flags its build's and nothing for the ROM engine's survey to check
  $("installedCompilerTest").hidden = fork;
  $("compilerPanel").hidden = !(ov.compilers || []).length;
  for (const id of ["setFlagsRow", "setTcReset", "autoAdjustRow", "compilerHow"]) $(id).hidden = fork;
  $("setTcWhat").textContent = fork
    ? "Every source file is built with this compiler, except the parts above. Saving one for the whole game, or for address ranges, keeps it only for the files whose matched functions still match with it."
    : "Every function is built with this compiler and these flags. If almost nothing matches, the game was probably built with another compiler or flags.";
  if (!$("compilerPanel").hidden) {
    if (!S.st) await loadState();
    if (settingsGen !== S.gen || settingsSlug !== S.slug) return;
    fillCompilers($("setTc"), ov.compiler.toolchain, ov.platform);
    for (const option of $("setTc").options) if (option.value === ov.compiler.toolchain) option.textContent += " · Default";
    $("setFlags").value = ov.compiler.flags.join(" ");
    $("autoAdjust").checked = !!ov.auto_compiler;
    $("releasedYear").value = ov.released || "";
    $("setRanges").value = "";
    renderCompilerWaiting(ov);
    loadCompilerAnswer();
  }
  await renderLocalMatchingSettings(ov);
}

/* Local Matching's settings panels (Local source preparation, Libraries for this game): filled when Local
   Matching or Settings opens, so a save from Local Matching never sends empty fields. */
async function renderLocalMatchingSettings(ov = S.ov) {
  if (!ov) return;
  const prep = ov.source_preparation || {};
  $("sourcePrepEnabled").checked = !!prep.enabled;
  $("sourcePrepAutoExact").checked = !!prep.auto_exact;
  for (const [id, key] of [["Root", "root"], ["Header", "header"], ["Includes", "include_roots"], ["Mappings", "mappings"], ["Overrides", "overrides"], ["Aliases", "aliases"], ["Definitions", "definitions"], ["Contexts", "contexts"], ["Helpers", "helpers"], ["AssemblyHeader", "assembly_header"], ["AssemblyMappings", "assembly_mappings"]]) $("sourcePrep" + id).value = prep[key] || "";
  await renderSdkSelection();
}

/* What the project covers (forks/project.py SCOPES): the game's own code, with the library and middleware code its
   import recognised left out of agents' work and progress, or the whole program. Shown where there's such code. */
function renderScope(ov) {
  const aside = ov.scope_list, panel = $("scopePanel");
  panel.hidden = !(ov.kind === "fork" && ov.scope && (aside || ov.unanalysed || ov.scope === "program"));
  if (panel.hidden) return;
  // code the project's import left unanalysed (an older import's): a new analysis brings it in, once
  $("unanalysedRow").hidden = !ov.unanalysed;
  if (ov.unanalysed) $("unanalysedGo").textContent = `Analyse ${ov.unanalysed}`;
  const game = ov.scope !== "program", n = aside ? aside.functions : 0;
  $("scopeSeg").querySelectorAll("[data-scope]").forEach((b) => {
    const on = b.dataset.scope === ov.scope;
    b.classList.toggle("on", on);
    b.setAttribute("aria-checked", String(on));
  });
  const lines = [game
    ? `${plural(n, "function")} of library and middleware code ${n === 1 ? "is" : "are"} left out: agents don't work on ${n === 1 ? "it" : "them"} and progress doesn't count ${n === 1 ? "it" : "them"}. Choosing the whole program opens ${n === 1 ? "it" : "them"} to agents and counts ${n === 1 ? "it" : "them"}.`
    : `Every function is open to agents and counted${n ? `, the ${plural(n, "function")} of library and middleware code included` : ""}. Choosing the game's own code leaves ${n === 1 ? "it" : "them"} out again.`];
  if (aside?.without_source) lines.push(`${plural(aside.without_source, "of these function")} ${aside.without_source === 1 ? "has" : "have"} no source file in this project, so agents can't work on ${aside.without_source === 1 ? "it" : "them"} either way: the whole program only counts ${aside.without_source === 1 ? "it" : "them"}.`);
  if (ov.unanalysed) lines.push(`This project's import didn't analyse ${ov.unanalysed}. Analysing that code now gives its functions source files of their own (${game ? "left out like the rest of the library code" : "open to agents and counted"}) and keeps every match, note and name; choosing the whole program analyses it too.`);
  lines.push("Hand-written assembly stays assembly either way.");
  $("scopeWhat").textContent = lines.join(" ");
}
$("scopeSeg").onclick = async (e) => {
  const b = e.target.closest("button[data-scope]");
  if (!b || !S.ov || b.dataset.scope === S.ov.scope) return;
  const buttons = $("scopeSeg").querySelectorAll("button");
  buttons.forEach((x) => { x.disabled = true; });
  try {
    const { job } = await api("/api/scope", { method: "POST", body: { slug: S.slug, scope: b.dataset.scope } });
    $("scopeLog").hidden = false;
    S.ov = await followJob(job, $("scopeLog"));
    $("scopeLog").hidden = true;
    renderStats(S.ov);
    renderProjectSettings();
    toast(b.dataset.scope === "program" ? "This project covers the whole program now." : "This project covers the game's own code now.");
  } catch (err) { toast(esc(err.message), "err"); } finally { buttons.forEach((x) => { x.disabled = false; }); }
};
$("unanalysedGo").onclick = async () => {
  const b = $("unanalysedGo");
  if (!S.ov || !S.ov.unanalysed) return;
  b.disabled = true;
  try {
    const { job } = await api("/api/unanalysed", { method: "POST", body: { slug: S.slug } });
    $("scopeLog").hidden = false;
    S.ov = await followJob(job, $("scopeLog"));
    $("scopeLog").hidden = true;
    renderStats(S.ov);
    renderProjectSettings();
    toast(S.ov.unanalysed ? "The new analysis didn't bring that code in: the project's feed says why." : "Analysed: its functions are in the project now.", S.ov.unanalysed ? "err" : undefined);
  } catch (err) { toast(esc(err.message), "err"); } finally { b.disabled = false; }
};
$("setTcReset").onclick = () => { $("setFlags").value = ""; };
$("releasedYear").onchange = async () => {
  const box = $("releasedYear"), before = S.ov && S.ov.released || "";
  box.disabled = true;  // (acknowledged at once: no second change while this one saves)
  try {
    S.ov = await api("/api/compiler", { method: "POST", body: { slug: S.slug, released: box.value.trim() } });
    box.value = S.ov.released || "";
    toast(S.ov.released ? `Compilers released after ${S.ov.released} are not used for this game.` : "Every compiler is allowed for this game.");
  } catch (err) { box.value = before; toast(esc(err.message), "err"); } finally { box.disabled = false; }
};
$("autoAdjust").onchange = async () => {
  const on = $("autoAdjust").checked;
  try {
    S.ov = await api("/api/compiler", { method: "POST", body: { slug: S.slug, auto: on } });
    toast(on ? "This game's proven compiler suggestions now apply by themselves." : "This game's compiler suggestions wait for you.");
  } catch (err) { $("autoAdjust").checked = !on; toast(esc(err.message), "err"); }
};
$("compilerParts").onclick = async (e) => {
  const menuAction = e.target.closest('.compiler-profile-menu button');
  if (menuAction) {
    const menu = menuAction.closest('details');
    menu.open = false;
    menu.querySelector('summary').focus();
  }
  const fn = e.target.closest("[data-compiler-function]");
  if (fn) { openFn(fn.dataset.compilerFunction); return; }
  const testDefault = e.target.closest("button[data-profile-test-default]");
  if (testDefault) { await testProfileAsDefault(testDefault, testDefault.dataset.profileAction || "test"); return; }
  const compareButton = e.target.closest("button[data-profile-compare]");
  if (compareButton) { await compareProfileWithAnother(compareButton); return; }
  const profileButton = e.target.closest("button[data-profile-default]");
  if (profileButton) { await compareProfileWithDefault(profileButton); return; }
  const undo = e.target.closest("button[data-revert]");
  if (undo) {
    const part = (S.removedParts || [])[Number(undo.dataset.revert)];
    if (!part || part.slug !== S.slug) return;
    undo.disabled = true;
    try {
      const r = await api("/api/compiler", { method: "POST", body: {
        slug: S.slug, ranges: `${hexShort(part.start)}-${hex8(part.end)}`, toolchain: part.toolchain, flags: part.flags,
      } });
      S.removedParts = (S.removedParts || []).filter((p) => p !== part);
      S.ov = r;
      renderStats(S.ov);
      renderProjectSettings();
      const n = part.reopened || 0;
      toast(n
        ? `That range is built with ${esc(part.compiler)} again. ${n === 1 ? "The function" : `The ${plural(n, "function")}`} it had reopened ${n === 1 ? "stays" : "stay"} open: agents redo ${n === 1 ? "it" : "them"} with that compiler.`
        : `That range is built with ${esc(part.compiler)} again.`);
    } catch (err) { undo.disabled = false; toast(esc(err.message), "err"); }
    return;
  }
  const b = e.target.closest("button[data-unrange]");
  if (!b) return;
  const [start, end] = b.dataset.unrange.split("-").map((n) => parseInt(n, 16));
  const file = b.dataset.file || "";
  const known = S.ov?.compiler_ranges || [];
  const found = known.find((r) => r.start === start && r.end === end && (r.file || "") === file)
    || known.find((r) => r.start === start && r.end === end);
  const remove = (reopen) => api("/api/compiler", { method: "POST", body: { slug: S.slug, ranges: b.dataset.unrange, remove: true, reopen } });
  try {
    let r;
    try {
      r = await remove(false);
    } catch (err) {  // matched functions need the range: the user may judge it a quirk and redo them
      if (!/wouldn't match/.test(err.message) || !confirm(`${err.message.split(":")[0]}.\n\nRemove the range anyway and reopen them? Their C stays as their best attempt, and agents redo them with the game's compiler.`)) throw err;
      r = await remove(true);
    }
    S.ov = r;
    if (found) {
      const reopened = Array.isArray(r.reopened) ? r.reopened.length : 0;
      S.removedParts = (S.removedParts || []).filter((p) => p.slug !== S.slug || p.start !== start || p.end !== end || (p.file || "") !== file);
      S.removedParts.push({ slug: S.slug, start, end, toolchain: found.toolchain, flags: found.flags || [],
        compiler: found.name || found.compiler || found.toolchain, file: found.file || "", reopened });
    }
    renderStats(S.ov);
    renderProjectSettings(true);
    const n = found ? (Array.isArray(r.reopened) ? r.reopened.length : 0) : 0;
    const puts = found ? " Revert below puts it back." : "";
    toast(n
      ? `That range is built with the project's compiler again.${puts} ${n === 1 ? "The function" : `The ${plural(n, "function")}`} it reopened ${n === 1 ? "stays" : "stay"} open for agents to redo with that compiler.`
      : `That range is built with the project's compiler again.${puts}`);
  } catch (err) { toast(esc(err.message), "err"); }
};
$("setTc").onchange = () => { $("setFlags").value = ""; };  // one compiler's flags aren't another's (-G8 vs -sdatathreshold): its defaults
$("setTcSave").onclick = async () => {
  const wholeProject = !$("setRanges").value.trim();
  const finish = wholeProject ? beginWork($("setTcLog"), "Changing project compiler", [$("setTcSave")], "Project compiler change finished.") : () => {};
  $("setTcSave").disabled = true;
  if (wholeProject) showJobError($("setTcLog"), "");
  try {
    const flags = $("setFlags").value.trim();
    const r = await api("/api/compiler", { method: "POST", body: { slug: S.slug, toolchain: $("setTc").value, flags: flags ? flags.split(/\s+/) : null, ranges: $("setRanges").value.trim() } });
    let said = r.said || "Compiler settings saved.";
    if (r.job) {  // the whole game, where each source file has a compiler: every file is tried in turn
      $("setTcLog").hidden = false;
      const res = await followJob(r.job, $("setTcLog"));
      said = res.said || `${plural(res.switched, "source file")} built with it now${res.stayed.length ? `; ${plural(res.stayed.length, "file")} kept theirs (their matches need it)` : ""}.`;
      S.ov = await api(`/api/project?slug=${S.slug}`);
    } else S.ov = r;
    renderStats(S.ov);
    renderProjectSettings();
    toast(esc(said));
  } catch (e) { if (wholeProject) showJobError($("setTcLog"), e.message); else toast(esc(e.message), "err"); } finally { finish(); $("setTcSave").disabled = false; }
};
$("folderBtn").onclick = () => openFolder();
let reimportFollower = null, reimportPreparation = null, reimportView = 0, reimportStarting = false;
const reimportHandled = new Set();
function resetReimportView(slug) {
  const panel=$("reimportGame");
  if (panel.dataset.slug===slug && panel.dataset.gen===String(S.gen)) return;
  reimportView++;
  reimportFollower?.finish(); reimportPreparation?.(); reimportPreparation=null;
  reimportFollower=null; reimportStarting=false;
  panel.dataset.slug=slug; panel.dataset.gen=String(S.gen);
  const log=$("reimportLog"); log.textContent=""; log.hidden=true;
  if(log._workStatus){log._workStatus.textContent="";delete log._workStatus.dataset.state;}
  $("reimportBtn").disabled=false; $("reimportStop").hidden=true; $("reimportStop").disabled=false;
  $("reimportStatus").textContent="";
}
async function followReimport(job, slug, gen) {
  if (reimportFollower?.job===job) return;
  const token=++reimportView, log=$("reimportLog"), button=$("reimportBtn"), stop=$("reimportStop");
  reimportFollower?.finish();
  showJobError(log, ""); log.hidden=false; log._showJobProgress=true;
  const finish=beginWork(log,"Reimporting game",[button],"Game analysis updated.");
  reimportFollower={job,finish}; stop.hidden=false;
  $("reimportStatus").textContent="Reimporting…";
  const active=()=>S.slug===slug && S.gen===gen && token===reimportView;
  stop.onclick=async()=>{
    stop.disabled=true;
    try { await api("/api/job/cancel",{method:"POST",body:{id:job}}); }
    catch(e) { if(active())showJobError(log,e.message); }
    finally { if(active())stop.disabled=false; }
  };
  try {
    const result=await followJob(job,log,null,active);
    if(!active() || !result)return;
    reimportHandled.add(job);
    const overview=await api(`/api/project?slug=${encodeURIComponent(slug)}`);
    if(!active())return;
    S.ov=overview; renderStats(S.ov); renderProjectSettings(); await refreshMap(true);
    if(active())toast(`Reimported ${plural(result.functions,"function")}; ${plural(result.matched,"matched function")} still match.`,"match");
  } catch(e) {
    if(active()){reimportHandled.add(job);showJobError(log,e.message);}
  } finally {
    if(token===reimportView){finish();reimportFollower=null;stop.hidden=true;stop.disabled=false;$("reimportStatus").textContent="";}
  }
}
async function refreshReimport() {
  const slug=S.slug, gen=S.gen;
  resetReimportView(slug);
  if(reimportFollower || reimportStarting || $("reimportGame").hidden)return;
  const token=reimportView;
  try {
    const state=await api(`/api/reimport?slug=${encodeURIComponent(slug)}`);
    if(S.slug!==slug || S.gen!==gen || token!==reimportView || reimportStarting)return;
    if(state.job && !reimportHandled.has(state.job))await followReimport(state.job,slug,gen);
  } catch(e) { if(S.slug===slug && S.gen===gen)showJobError($("reimportLog"),e.message); }
}
$("reimportAttemptHistory").onclick = async () => {
  const slug=S.slug;
  dialog('Earlier attempts and evidence','<p class="small muted">These records were saved before a function changed or was removed. Scores refer to the earlier target.</p><div id="reimportHistoryRows"></div><button id="reimportHistoryOlder" class="ghost small-btn" type="button">Load records</button><div id="reimportHistoryLog"></div><pre id="reimportHistorySource" hidden></pre><details id="reimportHistoryHeader" hidden><summary>Header used for this attempt</summary><pre></pre></details><details id="reimportHistoryDetails" hidden><summary>Saved details</summary><pre></pre></details>','reimport-history');
  const rows=$('reimportHistoryRows'), older=$('reimportHistoryOlder'), log=$('reimportHistoryLog');
  const source=$('reimportHistorySource'), header=$('reimportHistoryHeader'), details=$('reimportHistoryDetails');
  let before=0, request=0;
  const current=()=>S.dialogKind==='reimport-history' && rows.isConnected && S.slug===slug;
  const query=`/api/reimport-attempt-history?slug=${encodeURIComponent(slug)}`;
  older.onclick=async()=>{
    const done=beginWork(log,'Loading earlier records',[older],'Records loaded');
    try {
      const page=await api(query+`&before=${before}`); if(!current())return;
      rows.replaceChildren();request++;source.hidden=true;header.hidden=true;details.hidden=true;
      if(!page.attempts.length)rows.textContent='No earlier attempts or repair evidence are saved for this project.';
      for(const item of page.attempts){
        const evidence=item.kind==='repair_evidence';
        const row=document.createElement('div');row.className='agent-result-row small';
        const label=document.createElement('span');label.className='grow reimport-history-label';
        label.textContent=evidence ? `${item.function_name} · Saved repair evidence` : `${item.function_name} · ${clock(item.attempted_at)} · ${item.agent || 'Unknown agent'} · ${item.score==null ? 'Did not compile' : `Earlier score ${item.score}`}`;
        const button=document.createElement('button');button.type='button';button.className='ghost';button.textContent=evidence ? 'View evidence' : 'View attempt';
        button.onclick=async()=>{
          const read=++request, ready=beginWork(log,evidence ? 'Loading repair evidence' : 'Loading earlier attempt',[button],evidence ? 'Evidence loaded' : 'Attempt loaded');
          try {
            const detail=await api(query+`&attempt=${item.id}`);if(!current() || read!==request)return;
            source.textContent=detail.source ?? 'Source was not retained for this attempt.';source.hidden=evidence;
            header.querySelector('pre').textContent=detail.header ?? '';header.hidden=detail.header==null;
            details.querySelector('pre').textContent=JSON.stringify(detail.details || {},null,2);details.hidden=!Object.keys(detail.details || {}).length;
          } catch(error) {if(current())showJobError(log,error.message);} finally {ready();}
        };
        row.append(label);row.append(button);rows.append(row);
      }
      before=page.before;older.hidden=before==null;older.textContent='Older records';
    } catch(error) {if(current())showJobError(log,error.message);} finally {done();}
  };
  await older.onclick();
};

$("reimportBtn").onclick = async () => {
  const slug=S.slug, gen=S.gen, button=$("reimportBtn"), log=$("reimportLog");
  if(reimportStarting || reimportFollower)return;
  resetReimportView(slug); reimportStarting=true;
  const token=++reimportView, active=()=>S.slug===slug && S.gen===gen && token===reimportView;
  const finish=beginWork(log,"Checking the saved game",[button],"");
  reimportPreparation=finish;
  let job;
  try {
    showJobError(log,"");
    const state=await api(`/api/reimport?slug=${encodeURIComponent(slug)}`);
    if(!active())return;
    if(state.job && state.state==="running")job=state.job;
    else {
      let path;
      if(!state.available){
        showJobError(log,state.reason || "The saved original is unavailable. Choose your copy.");
        ({path}=await api("/api/pick",{method:"POST",body:{kind:"file",title:"Choose your original copy of the game"}}));
        if(!active() || !path)return;
      }
      if(!confirm(`Reimport this project using ${path ? "the selected game" : "the saved game"}?\n\nMatched C is kept where target bytes are unchanged. Changed functions reopen. Notes, settings and saved progress are kept. Helpers working on this project will stop.`))return;
      if(!active())return;
      ({job}=await api("/api/reimport",{method:"POST",body:{slug,...(path ? {path} : {})}}));
    }
  } catch(e) { if(active())showJobError(log,e.message); }
  finally { if(token===reimportView){finish();reimportPreparation=null;reimportStarting=false;} }
  if(job && active())await followReimport(job,slug,gen);
};

/* Save your progress (app/saves.py): progress/ stays authoritative and follows local work and git contributions;
   this saves now, or to a folder of the user's choice (a USB stick, a git checkout). */
$("recheckBtn").onclick = async () => {
  const b = $("recheckBtn");
  b.disabled = true;
  b.textContent = "Checking…";
  try {
    const { job } = await api("/api/recheck", { method: "POST", body: { slug: S.slug } });
    const r = await followJob(job, null);
    toast(`Checked again: ${esc(r.said)}.`, "match");
    await refreshMap(true);
  } catch (e) { toast(esc(e.message), "err"); } finally { b.disabled = false; b.textContent = "Check again"; }
};

$("saveGo").onclick = async () => {
  const slug = S.slug, log = $("saveLog"), folder = $("saveFolder").value.trim();
  const finish = beginWork(log, "Saving progress", [$("saveGo")], "Progress saved.");
  showJobError(log, "");
  log.textContent = ""; log.hidden = true;
  try {
    const r = await api("/api/save", { method: "POST", body: { slug, folder: folder || undefined } });
    if (S.slug !== slug) return;
    S.ov.save_folder = r.folder;
    if (typeof refreshRepositorySetup === "function") { rememberRepositorySave(r.folder, folder); refreshRepositorySetup(); }
    $("saveState").textContent = `saved ${clock(Date.now() / 1000).slice(0, 5)}`;
    $("saveLog").hidden = false;
    $("saveLog").textContent = S.ov.kind === "fork" ? `Saved ${plural(r.best || 0, "closest attempt")} to ${r.folder}/best.`
      : `Saved to ${r.folder}: ${plural(r.matched || 0, "matched function")}, ${plural(r.best || 0, "best attempt")}.`;
  } catch (e) { if (S.slug === slug) showJobError(log, e.message); }
  finally {
    finish();
    if (S.slug !== slug) {
      log.hidden = true;
      if (log._workStatus) log._workStatus.hidden = true;
      if (log._workBar) log._workBar.hidden = true;
    }
  }
};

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


// Repository sync is an explicit, cancellable build. Ordinary progress autosave stays independent.
let repositorySyncJob = null;
$("repositorySyncStop").onclick = async () => {
  try { if (repositorySyncJob) await api("/api/job/cancel", {method:"POST", body:{id:repositorySyncJob}}); }
  catch (error) { showJobError($("repositorySyncLog"), error.message); }
};
async function syncRepository() {
  const log = $("repositorySyncLog"), button = $("repositorySyncGo"), stop = $("repositorySyncStop");
  const finish = beginWork(log, "Verifying repository progress", [button], "Repository sync finished.");
  showJobError(log, "");
  try {
    const {job} = await api("/api/repository-sync", {method:"POST", body:{slug:S.slug, folder:$("repositoryFolder").value.trim()}});
    repositorySyncJob = job; stop.hidden = false;
    const result = await followJob(job, log);
    log.textContent += result.mode === "progress"
      ? `\nSaved progress: ${result.matched} matches and ${result.best} best drafts. No standalone rebuild was run.\n${result.commit ? "Newer helper edits remain local." : result.changes || "No Git changes."}`
      : `\n${result.verified_build ? "Full rebuilt image verified." : "No source additions; no full rebuild was needed."}\n${result.accepted.length} functions synced; ${result.skipped.length} could not be integrated.\n${result.changes || "No Git changes."}`;
    if (result.commit) log.textContent += `\nCommit: ${result.commit}\n${result.pushed ? "Pushed to " + result.upstream : result.push_error || "Saved locally."}`;
    for (const item of result.skipped) log.textContent += `\n${item.function}: ${item.reason}`;
    if (result.commit_url && /^https:\/\/github\.com\/[\w.-]+\/[\w.-]+\/commit\/[a-f0-9]+$/.test(result.commit_url)) {
      const link = document.createElement("a"); link.href = result.commit_url;
      link.textContent = "View commit"; link.target = "_blank"; link.rel = "noopener noreferrer";
      log.append(document.createTextNode("\n"), link);
    }
  } catch (error) { showJobError(log, error.message); }
  finally { repositorySyncJob = null; stop.hidden = true; finish(); }
}
$("repositorySyncGo").onclick = () => syncRepository();


$("sourcePrepReviewsRefresh").onclick = async () => {
  const panel = $("sourcePrepReviews"), button = $("sourcePrepReviewsRefresh"), slug = S.slug;
  const finish = beginWork(panel, "Loading prepared profile evidence", [button], "Evidence loaded.");
  try {
    const {reviews} = await api("/api/source-preparation", {method:"POST", body:{slug, action:"reviews"}});
    panel.innerHTML = (reviews.some(r => r.reviewable) ? `<button data-prepared-batch>Fresh check & apply up to 20 exact bundles</button><div data-prepared-batch-log></div>` : "") + (reviews.length ? reviews.map((r, i) => `<div class="card"><strong>${esc(r.function)}</strong> · ${esc(r.toolchain || "")} ${esc(r.flags.join(" "))}<p>${r.exact ? "Exact when tested" : `Score ${r.score ?? "unavailable"}`} · ${esc(r.category)}</p>${r.source ? `<details><summary>Prepared C and private header</summary><pre>${esc(r.source)}</pre><pre>${esc(r.header)}</pre></details>` : ""}${r.diagnostic ? `<pre>${esc(r.diagnostic)}</pre>` : ""}${r.reviewable ? `<button data-prepared-review="${i}">Fresh check & apply source, header & flags</button>` : "<span class=muted>Run preparation again if inputs changed.</span>"}<div data-prepared-log></div></div>`).join("") : "No prepared profile evidence yet. Run a preparation pass first.");
    panel.onclick = async (event) => {
      if (event.target.closest("[data-prepared-batch]") && S.slug === slug) {
        const batch = panel.querySelector("[data-prepared-batch]"), log = panel.querySelector("[data-prepared-batch-log]");
        const done = beginWork(log, "Rechecking exact bundles", [...panel.querySelectorAll("button")], "Bundle checks complete.");
        try {
          const {job} = await api("/api/source-preparation", {method:"POST", body:{slug, action:"recheck-exact", limit:20}});
          await followJob(job, log); batch.hidden = true; refreshMap();
        } catch (error) { showJobError(log, error.message); } finally { done(); }
        return;
      }
      const apply = event.target.closest("[data-prepared-review]");
      if (!apply || S.slug !== slug) return;
      const row = reviews[Number(apply.dataset.preparedReview)], log = apply.parentElement.querySelector("[data-prepared-log]");
      const done = beginWork(log, "Rechecking complete prepared bundle", [apply], "Bundle rechecked.");
      try {
        const {job} = await api("/api/source-preparation", {method:"POST", body:{slug, action:"recheck-review", id:row.id}});
        await followJob(job, log); apply.hidden = true; refreshMap();
      } catch (error) { showJobError(log, error.message); } finally { done(); }
    };
  } catch (error) { showJobError(panel, error.message); } finally { finish(); }
};


$("sourcePrepAnalysisRefresh").onclick = async () => {
  const slug = S.slug, button = $("sourcePrepAnalysisRefresh"), log = $("sourcePrepAnalysisLog");
  const finish = beginWork(log, "Loading source leads and measured results", [button], "Source evidence loaded.");
  try {
    const data = await api("/api/source-preparation", {method:"POST", body:{slug, action:"analysis"}});
    if (S.slug !== slug) return;
    const panel = $("sourcePrepAnalysis");
    panel.innerHTML = `<p class="muted">${esc(data.scope)}</p><div class="compiler-table"><table><thead><tr><th>Family / profile</th><th>Tested</th><th>Improved</th><th>Exact trials (functions)</th><th>Trial time</th></tr></thead><tbody>${data.families.map(r => `<tr><td>${esc(r.family)}<br>${esc(JSON.stringify(r.profile))}</td><td>${r.tested}</td><td>${r.improved}</td><td>${r.matched}</td><td>${(r.elapsed_ms/1000).toFixed(1)}s</td></tr>`).join("")}</tbody></table></div><p>Leads are ranked by compiled call, field-offset and control-flow agreement. These scores do not establish identity. An exact byte verdict still decides matching.</p>` + data.leads.map((r, i) => `<details class="card"><summary>${esc(r.function)} · ${esc(r.lead.symbol || "prepared context")} · support ${r.comparison.support}/100 · ${r.rejected ? "rejected" : r.exact ? "exact trial" : `score ${r.score ?? "unavailable"}`}</summary><p>${esc(r.lead.file || "")} · ${esc(r.family)} · ${esc(JSON.stringify(r.profile))}</p><p>${esc(r.comparison.note)}</p><pre>${esc(JSON.stringify({baseline_score:r.baseline,trial_score:r.score,target:r.comparison.target,candidate:r.comparison.candidate,missing_calls:r.comparison.missing_calls,extra_calls:r.comparison.extra_calls,source_parameters:r.comparison.source_parameters,source_alternatives:r.lead.alternatives,context_from:r.lead.context_from,shared_types:r.lead.shared_types,shared_calls:r.lead.shared_calls,incoming_entry:r.comparison.entry,next_steps:r.comparison.next_steps},null,2))}</pre><p class="muted">Incoming register/stack slots are ABI locations, not a count of C parameters. Check wide arguments, aggregates and original callers.</p><pre>${esc(r.comparison.rows.map(row => row.join(" | ")).join("\n"))}</pre>${r.error ? `<pre>${esc(r.error)}</pre>` : ""}${r.rejected ? `<p>Rejected lead: ${esc(r.rejected)}</p>` : `<label>Reason to reject this source lead<input data-lead-reason placeholder="Explain the contradictory evidence"></label><button data-reject-lead="${i}" class="ghost">Retain as rejected lead</button>`}<div data-lead-log></div></details>`).join("");
    panel.onclick = async (event) => {
      const reject = event.target.closest("[data-reject-lead]");
      if (!reject || S.slug !== slug) return;
      const card = reject.parentElement, reason = card.querySelector("[data-lead-reason]").value.trim(), output = card.querySelector("[data-lead-log]");
      if (!reason) { output.textContent = "Give the contradictory evidence first."; return; }
      const done = beginWork(output, "Saving rejected source lead", [reject], "Rejection retained.");
      try {
        await api("/api/source-preparation", {method:"POST",body:{slug,action:"reject-lead",id:data.leads[Number(reject.dataset.rejectLead)].id,reason}});
        output.textContent = `Rejected lead retained: ${reason}`; reject.hidden = true;
      } catch (error) { showJobError(output,error.message); } finally { done(); }
    };
  } catch (error) { showJobError(log,error.message); } finally { finish(); }
};


$("sourcePairTry").onclick = async () => {
  const slug = S.slug, button = $("sourcePairTry"), log = $("sourcePairLog");
  const functionName = $("sourcePairFunction").value.trim();
  const body = {slug, action:"try-pair", function:functionName, source:$("sourcePairBody").value, header:$("sourcePairHeader").value};
  const flags = $("sourcePairFlags").value.trim();
  const finish = beginWork(log, "Checking separate source and header", [button], "Pair checked.");
  try {
    if (flags) {
      const fn = await api(`/api/function?slug=${encodeURIComponent(slug)}&name=${encodeURIComponent(functionName)}`);
      body.settings = {toolchain:fn.compiler_profile.toolchain, flags:flags.split(/\s+/)};
    }
    const {job} = await api("/api/source-preparation", {method:"POST", body});
    const result = await followJob(job, log);
    log.textContent += `\n${result.matched ? "Exact bundle saved." : `Score ${result.score}; working candidate unchanged.`}`;
    if (S.slug === slug) refreshMap();
  } catch (error) { showJobError(log, error.message); } finally { finish(); }
};


$("codeAuditBtn").onclick = () => runCoverageAudit(true);


async function sourceQueueProgress() {
  const data = await api("/api/source-preparation", {method:"POST",body:{slug:S.slug,action:"queue-status"}});
  const items = data.items || [], done = items.filter(r => !["pending","running"].includes(r.state)).length;
  $("sourceQueueResults").innerHTML = `<p>${esc(data.state || "Not started")} · ${done}/${items.length} checked · ${items.filter(r => r.matched && !r.already_matched).length} matched</p><progress value="${done}" max="${Math.max(1,items.length)}"></progress>` + items.map(r => `<div class="card"><strong>${esc(r.function)}</strong> · ${esc(r.state)}${r.starting_score != null ? ` · score ${esc(r.starting_score)} → ${esc(r.new_score ?? "—")}` : ""}${r.error ? `<p>${esc(r.error)}</p>` : ""}</div>`).join("");
  return data;
}
$("sourceQueueRefresh").onclick = async () => {
  const done = beginWork($("sourceQueueLog"), "Loading saved source queue", [$("sourceQueueRefresh")], "Saved progress loaded.");
  try { await sourceQueueProgress(); } catch(error) { showJobError($("sourceQueueLog"),error.message); } finally { done(); }
};
$("sourceQueueStart").onclick = async () => {
  const log = $("sourceQueueLog"), slug = S.slug;
  const done = beginWork(log, "Recovering local source", [$("sourceQueueStart")], "Source queue finished.");
  try {
    const data = await api("/api/source-preparation", {method:"POST",body:{slug,action:"queue-start",include_assembly:$("sourceQueueAssembly").checked}});
    await sourceQueueProgress();
    if (data.job) await followJob(data.job, log);
    if (S.slug === slug) { await sourceQueueProgress(); refreshMap(); }
  } catch(error) { showJobError(log,error.message); } finally { done(); }
};
$("sourceQueueStop").onclick = async () => {
  const done = beginWork($("sourceQueueLog"), "Pausing source queue", [$("sourceQueueStop")], "Pause requested; current check will finish.");
  try { await api("/api/source-preparation", {method:"POST",body:{slug:S.slug,action:"queue-stop"}}); await sourceQueueProgress(); }
  catch(error) { showJobError($("sourceQueueLog"),error.message); } finally { done(); }
};

$("sourceAssemblyScan").onclick = async () => {
  const log=$("sourceAssemblyLog"), button=$("sourceAssemblyScan");
  const finish=beginWork(log,"Reading assembly labels",[button],"Scan finished.");
  try {
    const result=await api("/api/source-preparation",{method:"POST",body:{slug:S.slug,action:"assembly-scan"}});
    log.textContent=result.candidates.length ? result.candidates.map(c=>`${c.function} = ${c.symbol} @ ${c.file} — unverified`).join("\n") : "No known source assembly labels found. Save source settings first.";
  } catch(error) { showJobError(log,error.message); } finally { finish(); }
};
$("sourceAssemblyRun").onclick = async () => {
  const log=$("sourceAssemblyLog"), button=$("sourceAssemblyRun");
  const finish=beginWork(log,"Verifying supplied assembly",[button],"Assembly pass finished.");
  try { const result=await api("/api/source-preparation",{method:"POST",body:{slug:S.slug,action:"assembly-run"}}); await followJob(result.job,log); await refreshMap(true); }
  catch(error) { showJobError(log,error.message); } finally { finish(); }
};


function renderSuggestionBatchProgress(body, p, complete = false) {
  const total = p.total || 0, checked = p.done || 0;
  body.querySelector('[data-batch-status]').textContent = complete ? (total ? 'Compiler suggestions checked' : 'No waiting compiler suggestions') : 'Checking compiler suggestions';
  body.querySelector('[data-batch-checked]').textContent = `${checked} / ${total}`;
  body.querySelector('[data-batch-applied]').textContent = p.applied || 0;
  body.querySelector('[data-batch-skipped]').textContent = p.skipped || 0;
  const bar = body.querySelector('[data-batch-bar]');
  bar.max = total || 1; bar.value = total ? checked : complete ? 1 : 0;
  const current = p.current || {};
  const parts = [p.suggestion != null ? `Suggestion #${p.suggestion}` : '', p.compiler, current.phase,
    current.total > 0 ? `${current.done || 0} / ${current.total}` : '', current.function].filter(Boolean);
  body.querySelector('[data-batch-current]').textContent = complete
    ? (p.skipped ? 'Applied changes are saved. Expand skipped suggestions to see what needs attention.' : 'All applied changes are verified and saved.')
    : parts.join(' · ') || 'Preparing verification…';
}

async function acceptWaitingSuggestions(button) {
  const slug=S.slug;
  const body=dialog('Accept waiting compiler suggestions', `<p class="small muted">Verify and apply waiting suggestions. Existing matches stay protected.</p>
    <section class="compiler-progress suggestion-batch-progress" aria-label="Applying compiler suggestions">
      <div class="compiler-progress-heading"><b data-batch-status role="status">Preparing suggestions…</b><span class="small muted" data-batch-current role="status"></span></div>
      <dl class="compiler-progress-stats"><div><dt>Checked</dt><dd data-batch-checked>—</dd></div><div><dt>Applied</dt><dd class="ok" data-batch-applied>0</dd></div><div><dt>Skipped</dt><dd data-batch-skipped>0</dd></div></dl>
      <progress class="deep-sweep-bar" data-batch-bar max="1" aria-label="Compiler suggestions checked"></progress>
    </section>
    <p class="err-msg" data-batch-error role="alert" hidden></p><div data-batch-results></div>
    <details class="collapsible-box"><summary>Technical log</summary><div class="collapsible-box-body"><pre class="joblog" data-batch-log></pre></div></details>`);
  const log=body.querySelector('[data-batch-log]');
  const done=beginWork(log,'Checking and applying suggestions',[button],'');
  // The visible card owns progress; the shared worker still owns cleanup and error handling.
  if(log._workBar)log._workBar.hidden=true;
  if(log._workStatus)log._workStatus.hidden=true;
  log._errorBox=body.querySelector('[data-batch-error]');
  try {
    const {job}=await api('/api/suggestion',{method:'POST',body:{slug,action:'apply-all',background:true}});
    const result=await followJob(job,log,(_lines,state)=>{
      if(state.progress?.phase==='Applying waiting suggestions')renderSuggestionBatchProgress(body,state.progress);
    });
    if(!result)return;
    const results=result.results || [];
    renderSuggestionBatchProgress(body,{total:results.length,done:results.length,applied:result.applied,skipped:result.skipped},true);
    const skipped=results.filter(r=>!r.applied);
    body.querySelector('[data-batch-results]').innerHTML=skipped.length ? `<details class="collapsible-box"><summary>${skipped.length} skipped suggestions — view reasons</summary><div class="collapsible-box-body">${skipped.map(r=>`<div><b class="small">Suggestion #${esc(r.id)}</b><p class="small muted">${esc(r.reason)}</p></div>`).join('')}</div></details>` : '';
    // The suggestions are applied either way: a failed page refresh is its own message, and the job button frees now.
    if(S.slug===slug)api(`/api/project?slug=${encodeURIComponent(slug)}`)
      .then(overview=>{if(S.slug===slug){S.ov=overview;renderStats(S.ov);renderProjectSettings();}})
      .catch(error=>toast(`Suggestions saved, but the page could not refresh: ${error.message}`));
  }catch(error){
    body.querySelector('[data-batch-status]').textContent='Could not finish applying suggestions';
    body.querySelector('[data-batch-current]').textContent='Completed changes are saved. Review the error before retrying.';
    showJobError(log,error.message);
  }finally{done();}
}

async function dismissWaitingSuggestions(button) {
  const slug = S.slug, host = $("compilerWaiting");
  if (host.dataset.dismissing) return;
  const ids = compilerSuggestions(S.ov).map(s => s.id);
  const log = host.querySelector('[data-inbox-status]');
  host.dataset.dismissing = slug;
  const label = button.textContent;
  const done = beginWork(log, 'Dismissing suggestions', [...host.querySelectorAll('button')], '');
  button.textContent = 'Dismissing…';
  let failed = false;
  try {
    const result = await api('/api/suggestion', {method:'POST', body:{slug, action:'dismiss-all', ids}});
    if (S.slug === slug) { S.ov = result.overview; renderStats(S.ov); }
    toast(`${result.dismissed} suggestions dismissed.`);
  } catch (error) { failed = true; showJobError(log, error.message); }
  finally {
    done(); button.textContent = label; delete host.dataset.dismissing;
    // Preserve visible errors until retry; successful dismissal refreshes the inbox.
    if (S.slug === slug && !failed) renderCompilerWaiting(S.ov);
  }
}
