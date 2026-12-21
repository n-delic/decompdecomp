"use strict";  // each script is strict on its own (see base.js)
/* The Export drawer and the project's source and layout cards. Split from steering.js; loaded right after it. */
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
