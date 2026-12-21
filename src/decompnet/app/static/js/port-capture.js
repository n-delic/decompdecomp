/* The Porting tab's screenshot sheet and playthrough script. Split from port.js; loaded after port-checks.js. */
/* Screenshot sheet (port/screenshot_sheet.py): capture a grid PNG of frames every N seconds. */
let screenshotSheetJob = null;
let screenshotSheetLoaded = { slug: null, at: null };

async function renderScreenshotSheet(report) {
  const panel = $("portSheetPanel");
  if (!panel) return;
  const available = !!report?.screenshot_sheet_available;
  panel.hidden = !available;
  if (!available) return;
  const sheet = report.screenshot_sheet;
  const ctx = $("portSheetContext"), preview = $("portSheetPreview"), dl = $("portSheetDownload");
  if (!sheet) {
    if (ctx) ctx.textContent = "Capture a contact sheet of frames from the port";
    if (preview) preview.hidden = true;
    if (dl) dl.hidden = true;
    screenshotSheetLoaded = { slug: S.slug, at: null };
    return;
  }
  const s = sheet.settings || {};
  if (ctx) ctx.textContent = `${sheet.tiles} frames (${sheet.cols}×${sheet.rows}, every ${s.interval}s)`;
  if ($("portSheetMeta")) {
    $("portSheetMeta").textContent = `${sheet.tiles} screenshots (${sheet.width}×${sheet.height}), every ${s.interval}s · ${new Date(sheet.at * 1000).toLocaleString()}`;
  }
  if (screenshotSheetLoaded.slug === S.slug && screenshotSheetLoaded.at === sheet.at) return;
  screenshotSheetLoaded = { slug: S.slug, at: sheet.at };
  const slug = S.slug;
  try {
    const got = await api(`/api/screenshot-sheet/image?slug=${encodeURIComponent(slug)}`);
    if (S.slug !== slug || !got?.url) return;
    if ($("portSheetImage")) $("portSheetImage").src = got.url;
    if (preview) preview.hidden = false;
    if (dl) { dl.href = got.url; dl.download = `${slug}_sheet.png`; dl.hidden = false; }
  } catch (_) { /* ignore if deleted between poll and load */ }
}

async function captureScreenshotSheet(existing = null) {
  if (screenshotSheetJob) return;
  const slug = S.slug, log = $("portSheetLog"), stop = $("portSheetStop");
  if (!log || !stop) return;
  screenshotSheetJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop capturing";
  const finish = beginWork(log, "Capturing screenshot sheet from the port", [$("portSheetRun")], "Captured.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const body = {
      slug,
      count: Number($("portSheetCount")?.value) || 12,
      interval: Number($("portSheetInterval")?.value) || 2,
      cols: Number($("portSheetCols")?.value) || 4,
      input: $("portSheetInput")?.value || "",
    };
    const result = existing ? { job: existing.id } : await api("/api/screenshot-sheet", { method: "POST", body });
    if (result.job) { screenshotSheetJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    screenshotSheetJob = null; finish();
    stop.hidden = true;
  }
  screenshotSheetLoaded = { slug: null, at: null };
  if (S.slug === slug) loadPortReadiness();
}

async function stopScreenshotSheet() {
  const stop = $("portSheetStop");
  if (!screenshotSheetJob || screenshotSheetJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: screenshotSheetJob } }); }
  catch (error) { showJobError($("portSheetLog"), error.message); stop.disabled = false; stop.textContent = "Stop capturing"; }
}

let activePlaythroughId = "default";
let playthroughNameMode = null;  // "rename" | "create" | null

function renderPlaythrough(report) {
  const panel = $("portPlaythroughPanel");
  if (!panel) return;
  const available = !!report?.playthrough_available;
  panel.hidden = !available;
  if (!available) return;
  const raw = report.playthrough || { inputs: "", milestones: [], notes: [], issues: [], playthroughs: [], complete: false };
  const all = raw.playthroughs || [];
  if (all.length && !all.some((p) => p.id === activePlaythroughId)) activePlaythroughId = all[0].id;
  const pt = all.find((p) => p.id === activePlaythroughId) || raw;
  const bar = $("portPlaythroughBar"), sel = $("portPlaythroughSelect");
  if (bar && sel) {
    bar.hidden = !all.length;
    sel.innerHTML = all.map((p) =>
      `<option value="${esc(p.id)}" ${p.id === pt.id ? "selected" : ""}>${esc(p.name)}${p.dev_boot ? " [dev boot]" : ""} (${plural((p.milestones || []).length, "milestone")})</option>`).join("");
  }
  const milestones = pt.milestones || [];
  const notes = pt.notes || [];
  const issues = pt.issues || [];
  const ctx = $("portPlaythroughContext"), list = $("portPlaythroughMilestones");
  const notesWrap = $("portPlaythroughNotesWrap"), notesList = $("portPlaythroughNotes");
  const issuesWrap = $("portPlaythroughIssuesWrap"), issuesList = $("portPlaythroughIssues");
  const wrap = $("portPlaythroughScriptWrap"), box = $("portPlaythroughScript");
  const apply = $("portPlaythroughApply"), reset = $("portPlaythroughReset");
  if (ctx) {
    const parts = [];
    if (all.length > 1) parts.push(`${all.length} playthroughs`);
    if (pt.dev_boot) parts.push("dev boot");
    if (milestones.length) parts.push(`${plural(milestones.length, "verified milestone")}${pt.complete ? " · complete" : pt.dead_end ? " · dead end" : ""}`);
    else if (pt.dead_end) parts.push("dead end");
    if (issues.length) parts.push(plural(issues.length, "visual issue"));
    if (!parts.length && notes.length) parts.push(plural(notes.length, "saved finding"));
    ctx.textContent = parts.length ? parts.join(" · ") : "No verified controller script yet";
  }
  const imgTag = (file) => {
    if (!file || !S.slug) return "";
    const url = `/api/playthrough/image?slug=${encodeURIComponent(S.slug)}&file=${encodeURIComponent(file)}`;
    return `<a href="${url}" target="_blank" rel="noopener" title="Open full screenshot"><img src="${url}" alt="" style="height:44px;border-radius:4px;vertical-align:middle;margin-right:8px;border:1px solid var(--line)"></a>`;
  };
  if (list) {
    list.hidden = !milestones.length;
    list.innerHTML = milestones.map((m) =>
      `<li style="margin:6px 0">${imgTag(m.screenshot)}<span class="mono dim">VI ${esc(String(m.vi))}</span> · <b>${esc(m.name)}</b>${m.final ? ` <span class="st polished">final</span>` : ""}${m.note ? ` — ${esc(m.note)}` : ""}</li>`).join("");
  }
  if (notesWrap && notesList) {
    notesWrap.hidden = !notes.length;
    notesList.innerHTML = notes.map((n) => `<li>${esc(n)}</li>`).join("");
  }
  if (issuesWrap && issuesList) {
    issuesWrap.hidden = !issues.length;
    issuesList.innerHTML = issues.map((iss) =>
      `<li style="margin:6px 0">${imgTag(iss.snapshot)}<span class="mono dim">VI ${esc(String(iss.vi || 0))}</span> · <span class="st">${esc(iss.severity || "medium")}</span> <b>${esc(iss.title || "")}</b> — ${esc(iss.description || "")}</li>`).join("");
  }
  const hasScript = !!(pt.inputs && pt.inputs.trim());
  if (wrap) wrap.hidden = !hasScript;
  if (box) box.value = pt.inputs || "";
  if (apply) apply.hidden = !hasScript;
  if (reset) reset.hidden = !hasScript && !milestones.length && !notes.length && !issues.length && !all.length;
  const activeRec = report?.play?.recording || null;
  const activeRep = report?.play?.replaying || null;
  const recBtn = $("portPlaythroughRecordBtn"), recStop = $("portPlaythroughRecordStop");
  const repBtn = $("portPlaythroughReplayBtn"), repStop = $("portPlaythroughReplayStop");
  const recActive = $("portPlaythroughRecordActive"), recForm = $("portPlaythroughRecordForm");
  if (recBtn) recBtn.hidden = !!activeRec || !!activeRep;
  if (recStop) recStop.hidden = !activeRec;
  if (repBtn) repBtn.hidden = !hasScript || !!activeRec || !!activeRep;
  if (repStop) repStop.hidden = !activeRep;
  if (recForm && (activeRec || activeRep)) recForm.hidden = true;
  if (recActive) {
    recActive.hidden = !activeRec && !activeRep;
    if (activeRec) {
      recActive.textContent = `● Recording into "${activeRec.name}" — play in the game window, then close it or click Stop & save recording.`;
    } else if (activeRep) {
      recActive.textContent = `▶ Replaying "${activeRep.name}" at 1× speed (read-only) — close the game window or click Stop replay when done.`;
    }
  }
}

function playthroughEndVi(pt) {
  let maxVi = 0;
  for (const part of String(pt?.inputs || "").split(",")) {
    const idx = part.indexOf(":");
    if (idx > 0) {
      const v = parseInt(part.slice(0, idx).trim(), 10);
      if (!Number.isNaN(v) && v > maxVi) maxVi = v;
    }
  }
  for (const m of pt?.milestones || []) {
    const v = parseInt(String(m?.vi ?? ""), 10);
    if (!Number.isNaN(v) && v > maxVi) maxVi = v;
  }
  return maxVi;
}

function updatePlaythroughRecordForm(preserveStart = false) {
  const modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName"), hint = $("portPlaythroughRecordHint");
  const presetSel = $("portPlaythroughRecordPreset"), startIn = $("portPlaythroughRecordStartVi");
  const devBootWrap = $("portPlaythroughRecordDevBootWrap"), devBootCb = $("portPlaythroughRecordDevBoot"), devBootLbl = $("portPlaythroughRecordDevBootLabel");
  if (!modeSel || !nameIn || !hint) return;
  const isCreate = modeSel.value === "create";
  const hasDevBoot = !!lastPortReport?.playthrough?.has_dev_boot;
  const devBootState = lastPortReport?.playthrough?.dev_boot_state || "";
  nameIn.hidden = !isCreate;
  if (devBootWrap) {
    devBootWrap.hidden = !(isCreate && hasDevBoot);
    if (devBootLbl) devBootLbl.textContent = devBootState ? `Start from dev boot (${devBootState})` : "Start from dev boot";
    if (!preserveStart && devBootCb) devBootCb.checked = false;
  }
  if (isCreate) {
    if (presetSel) presetSel.hidden = true;
    if (startIn && !preserveStart) startIn.value = "0";
    const sv = parseInt(startIn?.value || "0", 10) || 0;
    const usingBoot = hasDevBoot && !!devBootCb?.checked;
    hint.textContent = sv > 0
      ? `Fast-forwards to VI ${sv}${usingBoot ? " (from dev boot)" : ""}, then records your keyboard or gamepad inputs into a new playthrough.`
      : usingBoot
        ? "Starts from the project's dev boot and records your keyboard or gamepad inputs into a new playthrough."
        : "Starts from a fresh boot and records your keyboard or gamepad inputs into a new playthrough.";
    if (!preserveStart) nameIn.focus();
  } else {
    const all = lastPortReport?.playthrough?.playthroughs || [];
    const cur = all.find((p) => p.id === modeSel.value);
    const endVi = playthroughEndVi(cur);
    if (presetSel && !preserveStart) {
      const opts = [`<option value="0">Start (VI 0)</option>`];
      for (const m of cur?.milestones || []) {
        opts.push(`<option value="${esc(String(m.vi))}">Milestone: ${esc(m.name)} (VI ${esc(String(m.vi))})</option>`);
      }
      if (endVi > 0) opts.push(`<option value="${endVi}" selected>End of script (VI ${endVi})</option>`);
      presetSel.innerHTML = opts.join("");
      presetSel.hidden = opts.length <= 1;
      if (startIn) startIn.value = String(endVi);
    }
    const sv = parseInt(startIn?.value || "0", 10) || 0;
    const bootNote = cur?.dev_boot ? " (starts from dev boot)" : "";
    hint.textContent = sv > 0
      ? `Fast-forwards and replays saved inputs up to VI ${sv}${bootNote}, then hands control to you (press any button earlier to take over).`
      : `Starts from VI 0${bootNote} and records your keyboard or gamepad inputs into this playthrough.`;
  }
}

function openPlaythroughRecordForm() {
  const form = $("portPlaythroughRecordForm"), modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName");
  if (!form || !modeSel || !nameIn) return;
  const all = lastPortReport?.playthrough?.playthroughs || [];
  const opts = all.map((p) => `<option value="${esc(p.id)}" ${p.id === activePlaythroughId ? "selected" : ""}>Add to: ${esc(p.name)}</option>`);
  opts.push(`<option value="create"${all.length ? "" : " selected"}>+ Create new playthrough…</option>`);
  modeSel.innerHTML = opts.join("");
  nameIn.value = all.length ? "" : "Main playthrough";
  form.hidden = false;
  updatePlaythroughRecordForm(false);
}

async function submitPlaythroughRecordForm(e) {
  e.preventDefault();
  const slug = S.slug, modeSel = $("portPlaythroughRecordMode"), nameIn = $("portPlaythroughRecordName"), form = $("portPlaythroughRecordForm");
  const startIn = $("portPlaythroughRecordStartVi");
  if (!slug || !modeSel) return;
  const isCreate = modeSel.value === "create";
  const name = (nameIn?.value || "").trim();
  if (isCreate && name.length < 2) {
    toast("Give the new playthrough a name (at least 2 characters).", "err");
    nameIn?.focus();
    return;
  }
  const startVi = Math.max(0, parseInt(startIn?.value || "0", 10) || 0);
  const devBoot = isCreate && !!lastPortReport?.playthrough?.has_dev_boot && !!$("portPlaythroughRecordDevBoot")?.checked;
  const recPayload = isCreate
    ? { mode: "create", name, start_vi: startVi, ...(devBoot ? { dev_boot: true } : {}) }
    : { mode: "extend", id: modeSel.value, start_vi: startVi };
  if (form) form.hidden = true;
  await playGame(null, false, recPayload);
}

async function replayPlaythrough() {
  if (!S.slug) return;
  await playGame(null, false, null, { id: activePlaythroughId || "default" });
}

function startPlaythroughAgent() {
  LZ.task = "playthrough";
  LZ.playthroughSlug = null;
  LZ.playthroughId = activePlaythroughId || "default";
  showLaunch();
}

function openPlaythroughNameForm(mode) {
  playthroughNameMode = mode;
  const form = $("portPlaythroughNameForm"), input = $("portPlaythroughNameInput"), save = $("portPlaythroughNameSave");
  const devBootWrap = $("portPlaythroughNameDevBootWrap"), devBootCb = $("portPlaythroughNameDevBoot"), devBootLbl = $("portPlaythroughNameDevBootLabel");
  if (!form || !input) return;
  const all = lastPortReport?.playthrough?.playthroughs || [];
  const cur = all.find((p) => p.id === activePlaythroughId);
  input.value = mode === "rename" ? (cur?.name || "") : "";
  input.placeholder = mode === "rename" ? "New name for this playthrough" : "Name for new playthrough";
  if (save) save.textContent = mode === "rename" ? "Rename" : "Create";
  if (devBootWrap) {
    const hasDevBoot = !!lastPortReport?.playthrough?.has_dev_boot;
    const state = lastPortReport?.playthrough?.dev_boot_state || "";
    devBootWrap.hidden = !(mode === "create" && hasDevBoot);
    if (devBootLbl) devBootLbl.textContent = state ? `Start from dev boot (${state})` : "Start from dev boot";
    if (devBootCb) devBootCb.checked = false;
  }
  form.hidden = false;
  input.focus();
}

async function submitPlaythroughNameForm(e) {
  e.preventDefault();
  const slug = S.slug, input = $("portPlaythroughNameInput"), form = $("portPlaythroughNameForm");
  const name = (input?.value || "").trim();
  if (!slug || !name || !playthroughNameMode) return;
  try {
    const devBoot = playthroughNameMode === "create" && !!lastPortReport?.playthrough?.has_dev_boot && !!$("portPlaythroughNameDevBoot")?.checked;
    const body = playthroughNameMode === "rename"
      ? { slug, action: "rename", id: activePlaythroughId, name }
      : { slug, action: "create", name, ...(devBoot ? { dev_boot: true } : {}) };
    const res = await api("/api/playthrough", { method: "POST", body });
    if (res?.playthrough?.id) activePlaythroughId = res.playthrough.id;
    LZ.playthroughSlug = null;
    if (form) form.hidden = true;
    playthroughNameMode = null;
    toast(body.action === "rename" ? `Renamed playthrough to "${esc(name)}".` : `Created playthrough "${esc(name)}".`, "match");
    if (S.slug === slug) loadPortReadiness();
  } catch (error) {
    toast(esc(error.message), "err");
  }
}

function applyPlaythroughScript() {
  const script = ($("portPlaythroughScript")?.value || "").trim();
  if (!script) return;
  const targets = ["portSheetInput", "portScanInput", "portBehaviourInput", "portByteOrderInput", "traceInput"];
  let filled = 0;
  for (const id of targets) {
    const el = $(id);
    if (el) { el.value = script; filled++; }
  }
  toast(`Copied verified playthrough script into ${filled} porting check inputs.`, "match");
}

async function resetPlaythroughScript() {
  const slug = S.slug;
  if (!slug) return;
  try {
    await api(`/api/playthrough?slug=${encodeURIComponent(slug)}&id=${encodeURIComponent(activePlaythroughId || "default")}`, { method: "DELETE" });
    LZ.playthroughSlug = null;
    toast("Playthrough cleared.", "match");
    if (S.slug === slug) loadPortReadiness();
  } catch (error) {
    toast(esc(error.message), "err");
  }
}

async function fixRenamedCalls() {
  const slug = S.slug, log = $("portRenameLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Rewriting calls by old names", [$("portRenameCalls"), $("portReload")], "Done.");
  try {
    const { job } = await api("/api/rename-calls", { method: "POST", body: { slug } });
    await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (S.slug === slug) loadPortReadiness();
}

async function fixDisagreeingCalls() {
  const slug = S.slug, log = $("portFixCallsLog");
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  const finish = beginWork(log, "Making functions agree with their callers", [$("portFixCalls"), $("portReload")], "Done.");
  let result = null;
  try {
    const { job } = await api("/api/fix-calls", { method: "POST", body: { slug } });
    result = await followJob(job, log, null, () => S.slug === slug);
  } catch (error) {
    showJobError(log, error.message);
  } finally { finish(); }
  if (result?.summary && log._workStatus && log._workStatus.dataset.state === "done") {
    log._workStatus.textContent = result.summary;
  }
  if (S.slug === slug) loadPortReadiness();
}
