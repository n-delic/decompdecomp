"use strict";  // each script is strict on its own (see base.js)
/* Public decomps: the catalog and forking one. Split from project.js; loaded after rooms.js. */
/* ------------------------------------------------------------------ public decomps */

/* A community decomp, forked by its repository address (decomp.dev, which listed them, is gone). */
function showCatalog() {
  show("catalog");
  if (S.st) {
    if (directoryProjects) syncDirectoryLibrary();
  } else {
    loadState().then(() => { if (directoryProjects) syncDirectoryLibrary(); }).catch(() => {});
  }
}

/* What's wrong with a repository address, in a sentence, or "" when it's one decompdecomp can fork: the shape the
   app accepts (forkengine._REPO). Anything else reached git, whose answers ("could not read Username") say nothing
   to most people. */
const REPO_ADDRESS = /^https:\/\/(github\.com|gitlab\.com|codeberg\.org|git\.[\w.-]+)\/[\w.-]+\/[\w.-]+?(\.git)?\/?$/;
function repoProblem(text) {
  const url = text.trim();
  if (!url) return "Paste the address of the project's repository.";
  if (REPO_ADDRESS.test(url)) return "";
  if (/^(git@|ssh:\/\/)/.test(url)) return "Use the repository's https address, like https://github.com/owner/repo.";
  if (/^https?:\/\/[^/\s]+\/[^/\s]+\/[^/\s]+/.test(url)) return "decompdecomp forks from GitHub, GitLab, Codeberg or a git.… server, at an https address like https://github.com/owner/repo.";
  return "That isn't a repository's address. It looks like https://github.com/owner/repo.";
}

const checkRepo = () => { const why = repoProblem($("repoUrl").value); $("repoFork").disabled = !!why; $("repoWhy").textContent = $("repoUrl").value.trim() ? why : ""; };
$("repoUrl").addEventListener("input", checkRepo);
$("repoUrl").addEventListener("keydown", (e) => { if (e.key === "Enter") $("repoFork").click(); });
$("repoFork").onclick = () => {
  const url = $("repoUrl").value.trim();
  if (repoProblem(url)) return checkRepo();
  openForkDialog({ name: url.replace(/\/+$/, "").split("/").pop().replace(/\.git$/, ""), repo_url: url, platform: "", platform_name: "", id: url });
};

/* RetroReversing's directory of community decomps: only decompilations, each imported with a click. */
let directoryLoading = false, directoryProjects = null, directoryLibraryFolder;
let directoryLibraryJob = null, directoryLibraryBusy = false, directoryMatches = new Set();
let directorySort = { key: "name", direction: 1 };
const directoryKey = (platform, repo) => JSON.stringify([platform, repo]);

function renderDecompDirectory() {
  const platform = $("decompDirectoryPlatform").value;
  const rows = directoryProjects.filter(p => !platform || p.platform === platform);
  const headings = [["name", "Game"], ["platform_name", "Console"], ["status", "Status"], ["last_commit_at", "Last commit"]];
  const status = p => p.archived ? "Archived" : p.status || "";
  const { key, direction } = directorySort;
  const value = p => key === "status" ? status(p) : p[key] || "";
  rows.sort((a, b) => Number(!value(a)) - Number(!value(b)) || direction * value(a).localeCompare(value(b)));
  const count = platform ? `${rows.length} of ${directoryProjects.length}` : rows.length;
  $("decompDirectoryCount").textContent = `${count} decompilations`;
  const list = $("decompDirectoryList");
  setHtml(list, rows.length ? `<table class="data"><thead><tr>${headings.map(([column, label]) =>
    `<th scope="col" aria-sort="${column === key ? direction === 1 ? "ascending" : "descending" : "none"}"><button class="table-sort" type="button" data-dir-sort="${column}">${label}<span aria-hidden="true">${column === key ? direction === 1 ? " ↑" : " ↓" : " ↕"}</span></button></th>`).join("")}
    <th scope="col"></th></tr></thead><tbody>${rows.map((p, i) => `<tr>
      <td><div class="directory-game">${p.artwork_url ? `<img src="${esc(p.artwork_url)}" alt="" width="44" height="44" loading="lazy" decoding="async" referrerpolicy="no-referrer">` : ""}
        <div><b>${esc(p.name)}</b>${directoryMatches.has(directoryKey(p.platform, p.repo_url)) ? ' <span class="small ok">ROM available</span>' : ""}<br><span class="mono small muted">${esc(p.repo_url)}</span></div>
      </div></td>
      <td>${esc(p.platform_name)}</td>
      <td>${esc(status(p))}${p.ai_used === true ? " · uses AI" : p.ai_used === false ? " · no AI" : ""}</td>
      <td>${esc((p.last_commit_at || "").slice(0, 10))}</td>
      <td><button class="ghost small-btn" type="button" data-dir-import="${i}">Import</button></td></tr>`).join("")}</tbody></table>` : "");
  list.querySelectorAll(".directory-game img").forEach(img => {
    img.addEventListener("error", () => { img.hidden = true; }, { once: true });
    if (img.complete && !img.naturalWidth) img.hidden = true;
  });
  list.querySelectorAll("[data-dir-sort]").forEach(b => {
    b.onclick = () => {
      const column = b.dataset.dirSort;
      directorySort = { key: column, direction: column === key ? -direction : column === "last_commit_at" ? -1 : 1 };
      renderDecompDirectory();
      list.querySelector(`[data-dir-sort="${column}"]`).focus();
    };
  });
  list.querySelectorAll("[data-dir-import]").forEach(b => {
    const p = rows[Number(b.dataset.dirImport)];
    b.onclick = () => openForkDialog({ name: p.repo_url.replace(/\/+$/, "").split("/").pop().replace(/\.git$/, ""), repo_url: p.repo_url, platform: p.platform, platform_name: p.platform_name, id: p.repo_url });
  });
}

async function checkDirectoryLibrary() {
  const button = $("decompDirectoryLibrary"), log = $("decompDirectoryLibraryLog");
  if (directoryLibraryBusy) return;
  directoryLibraryBusy = true;
  $("decompDirectoryChecking").hidden = false;
  const finish = beginWork(log, "Checking the ROM library", [button], "ROM library checked.");
  showJobError(log, "");
  log.hidden = true;
  log.textContent = "";
  try {
    const { job } = await api("/api/fork/directory/library", { method: "POST" });
    if (!job) {
      log._workStatus.textContent = "Set a ROM library folder in Settings to check for games.";
      log._workStatus.dataset.state = "done";
      return;
    }
    directoryLibraryJob = job;
    button.textContent = "Stop ROM library check";
    button.disabled = false;
    const result = await followJob(job);
    if (directoryLibraryFolder !== (S.st?.settings?.rom_library || "")) return;
    showJobError(log, "");
    log.hidden = true;
    directoryMatches = new Set(result.matches.map(([platform, repo]) => directoryKey(platform, repo)));
    log._workStatus.textContent = result.message;
    log._workStatus.dataset.state = "done";
    renderDecompDirectory();
  } catch (e) {
    showJobError(log, e.message);
  } finally {
    directoryLibraryJob = null;
    directoryLibraryBusy = false;
    $("decompDirectoryChecking").hidden = true;
    button.textContent = "Check ROM library";
    finish();
    syncDirectoryLibrary();
  }
}

$("decompDirectoryPlatform").onchange = renderDecompDirectory;
$("decompDirectoryLibrary").onclick = async () => {
  if (!directoryLibraryJob) return checkDirectoryLibrary();
  const button = $("decompDirectoryLibrary"), log = $("decompDirectoryLibraryLog");
  const job = directoryLibraryJob;
  button.disabled = true;
  button.textContent = "Stopping ROM library check…";
  try {
    await api("/api/job/cancel", { method: "POST", body: { id: job } });
  } catch (e) {
    if (directoryLibraryJob !== job) return;
    showJobError(log, e.message);
    button.textContent = "Stop ROM library check";
    button.disabled = false;
  }
};

$("decompDirectory").addEventListener("toggle", async () => {
  if (!$("decompDirectory").open || directoryLoading) return;
  if (!directoryProjects) {
    directoryLoading = true;
    $("decompDirectoryWork").hidden = false;
    $("decompDirectoryStatus").textContent = "Reading the directory…";
    try {
      const { projects } = await api("/api/fork/directory");
      directoryProjects = projects;
      const platforms = new Map(projects.map(p => [p.platform, p.platform_name]));
      for (const [id, name] of [...platforms].sort((a, b) => a[1].localeCompare(b[1]))) {
        $("decompDirectoryPlatform").add(new Option(name, id));
      }
      $("decompDirectoryFilters").hidden = !projects.length;
      $("decompDirectoryStatus").textContent = projects.length ? "" : "The directory lists no decompilations for the consoles decompdecomp supports.";
      renderDecompDirectory();
    } catch (e) {
      $("decompDirectoryStatus").textContent = e.message;
      return;
    } finally {
      directoryLoading = false;
      $("decompDirectoryWork").hidden = true;
    }
  }
  syncDirectoryLibrary();
});

function syncDirectoryLibrary() {
  if (!S.st) return;
  const folder = S.st.settings?.rom_library || "";
  $("decompDirectoryLibrary").hidden = !folder && !directoryLibraryBusy;
  if (folder === directoryLibraryFolder || directoryLibraryBusy || $("catalog").hidden || !$("decompDirectory").open) return;
  directoryLibraryFolder = folder;
  directoryMatches.clear();
  renderDecompDirectory();
  const log = $("decompDirectoryLibraryLog");
  if (log._workStatus) log._workStatus.textContent = "";
  showJobError(log, "");
  log.hidden = true;
  if (folder && directoryProjects.length) void checkDirectoryLibrary();
}

/* What the project's own files say about AI, word for word, before anything is cloned. */
function policyHtml(pol, acknowledge = true) {
  if (pol.missing) return `<div class="notice bad"><span>${esc(pol.error)}</span></div>`;
  if (pol.error) return `<div class="notice"><span>Couldn't read what the project says about AI: ${esc(pol.error)} Look at its README and contribution rules yourself before you fork it.</span></div>`;
  const quotes = pol.lines.map((l) => `<blockquote class="policy-line">“${esc(l.text)}” <span class="muted small">${esc(l.file)}</span></blockquote>`).join("");
  if (pol.lean === "no") return `<div class="notice bad"><span><b>This project says it doesn't want AI-made code.</b> Respect that: keep this fork for yourself, to study the game, and send it nothing your agents wrote.</span></div>${quotes}
    ${acknowledge ? `<label class="check"><input type="checkbox" id="forkOk"><span>I'll keep this fork to myself and won't send AI-made code to this project.</span></label>` : ""}`;
  if (pol.lean === "silent") return `<p class="muted small">Its README and contribution files (${esc(pol.files.join(", ") || "none")}) say nothing about AI. Ask the project's team before you send it anything your agents wrote.</p>`;
  if (pol.lean === "rules") return `<p class="small"><b>This project allows AI, with rules of its own.</b> Follow them in anything you send it:</p>${quotes}`;
  return `<p class="small"><b>What the project says about AI:</b></p>${quotes}`;
}

function openForkDialog(p) {
  const body = dialog(`Fork ${p.name}`, `<p>decompdecomp clones <a class="link" href="${esc(p.repo_url)}" target="_blank" rel="noopener">${esc(p.id)}</a> to this computer and sets it up for your agents.</p>
    <div id="forkPolicy"><p class="muted small">Reading what the project says about AI and contributions…</p></div>
    <p class="muted small">Next you add <b>your own copy of the game</b>. Its code stays on your computer; your agent's provider sees the functions it works on. Setting up runs the project's own build scripts, as building it yourself would, so fork projects you trust. Matches are committed to the checkout&rsquo;s main branch, and decompdecomp never pushes it anywhere: anything you send upstream is up to you and the project's rules.</p>
    <div class="row"><button class="primary" id="forkGo" type="button" disabled>Fork it</button><button class="ghost" data-close type="button">Cancel</button></div>
    <div class="workbar" id="forkWork" role="progressbar" aria-label="Importing project" hidden><i></i></div>
    <pre class="joblog" id="forkLog" hidden></pre>`);
  api("/api/fork/policy", { method: "POST", body: { repo: p.repo_url } }).catch((e) => ({ error: e.message, lines: [], files: [], lean: "silent" })).then((pol) => {
    if (!$("forkPolicy")) return;  // (the dialog was closed meanwhile)
    $("forkPolicy").innerHTML = policyHtml(pol);
    const ok = $("forkOk");
    $("forkGo").disabled = !!ok || !!pol.missing;  // nothing to clone at an address with no repository
    if (ok) ok.onchange = () => { $("forkGo").disabled = !ok.checked; };
  });
  body.querySelector("#forkGo").onclick = async () => {
    $("forkGo").disabled = true;
    showJobError($("forkLog"), "");
    try {
      const { job } = await api("/api/fork", { method: "POST", body: { repo: p.repo_url, name: p.name, platform: p.platform, version: p.version } });
      $("forkWork").hidden = false;
      const r = await followJob(job, $("forkLog"));
      $("forkWork").hidden = true;
      closeDialog();
      await loadState();
      loadNav();
      location.hash = `#/p/${r.slug}`;
    } catch (e) { if ($("forkLog")) { $("forkWork").hidden = true; showJobError($("forkLog"), e.message); $("forkGo").disabled = !!$("forkOk") && !$("forkOk").checked; } }
  };
}

function uploadFile(url, file, onProgress) {
  return new Promise((resolve, reject) => {
    const x = new XMLHttpRequest();
    x.open("POST", url);
    x.setRequestHeader("X-Decomp", "1");
    x.setRequestHeader("Content-Type", "application/octet-stream");
    x.upload.onprogress = (e) => { if (e.lengthComputable) onProgress(e.loaded / e.total); };
    x.onload = () => {
      let data = null;
      try { data = JSON.parse(x.responseText); } catch { /* not json */ }
      if (x.status >= 200 && x.status < 300) resolve(data); else reject(new Error((data && data.error) || `upload failed (${x.status})`));
    };
    x.onerror = () => reject(new Error("upload failed"));
    x.send(file);
  });
}

function closeUnfinishedProject(slug, title) {
  dialog("Close project", `<p>Close <b>${esc(title)}</b> and remove it from the active projects in decompdecomp?</p>
    <p>The project folder and all files stay on disk. You can import the folder again later. Verified matches stay in your local match library. Any app-only notes for this import will be removed.</p>
    <div class="row"><button class="primary" id="fsCloseGo" type="button">Close project</button><button class="ghost" data-close type="button">Cancel</button></div>
    <pre class="joblog" id="fsCloseLog" hidden></pre>`);
  $("fsCloseGo").onclick = async () => {
    const button = $("fsCloseGo"), log = $("fsCloseLog"), gen = S.gen;
    button.disabled = true;
    const finish = beginWork(log, "Closing project", [], "Project closed.");
    try {
      await api("/api/delete", { method: "POST", body: { slug, files: false } });
      closeDialog();
      loadNav();
      if (S.slug === slug && S.gen === gen) location.hash = "#/";
    } catch (e) { showJobError(log, e.message); }
    finally { finish(); button.disabled = false; }
  };
}

async function renderForkSetup() {
  const setupGen = S.gen, requestedSlug = S.slug;
  const box = $("forkSetup");
  box.hidden = false;
  box.innerHTML = `<p class="muted">Looking at the project…</p>`;
  let n;
  try { n = await api(`/api/fork/needs?slug=${requestedSlug}`); } catch (e) { if (setupGen !== S.gen) return; box.innerHTML = `<p class="muted">${esc(e.message)}</p>`; return; }
  if (setupGen !== S.gen || requestedSlug !== S.slug) return;
  const kinds = { manifest: "decompdecomp manifest", dtk: "dtk-template (configure.py + ninja)", configure: "configure.py + ninja", splat: "splat + make", objdiff: "objdiff project", custom: "its own setup" };
  const expectedSha1 = typeof n.sha1 === "string" && /^[0-9a-f]{40}$/i.test(n.sha1) ? n.sha1.toLowerCase() : null;
  const romVersions = Array.isArray(n.rom_versions) ? n.rom_versions.filter((v) => /^[0-9a-f]{40}$/i.test(v.sha1 || "")) : [];
  const showReference = n.rom_reference_available || n.rom_reference_pending || Boolean(n.rom_reference_job?.id);
  const facts = `<dl class="facts one">${[["Repository", (S.ov.repo_url || "").replace(/^https?:\/\//, "") || "made by decompdecomp"], ["Layout", kinds[n.kind] || n.kind], ["Version", n.version || "—"], ["Game goes to", n.path || "see the README"],
    ...(romVersions.length ? romVersions.map((v) => [`Original ROM SHA-1 (${v.version})`, v.sha1]) :
      n.kind === "splat" || expectedSha1 ? [["Expected SHA-1", expectedSha1 || "Not specified in the splat config"]] : [])]
    .map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl>
    <div class="row"><button class="ghost small-btn" id="fsFolder" type="button">Open project folder</button>
      <button class="ghost small-btn" id="fsClose" type="button">Close project…</button></div>
    <p class="muted small">Closing removes this unfinished import from the app and keeps its folder on disk.</p>
    ${showReference ? `<details class="panel settings-disclosure" id="fsRomReference"${n.rom_reference_job ? " open" : ""}>
      <summary class="panel-head"><h2>Use an exported ROM analysis</h2></summary><div class="pad">
      <p>${n.rom_reference_pending ? "Resume preparing the staged analysis to finish setup." : "Continue with a local ROM-backed analysis when this public project does not have a matching build."}</p>
      <p class="small muted">The public checkout stays intact; new matches are kept in a separate local analysis with a copy of its reference sources.</p>
      <label class="field"${n.rom_reference_pending ? " hidden" : ""}><span>Exported analysis folder</span><input id="fsReferencePath" class="mono" placeholder="Folder containing build.json"></label>
      <div class="row"><button class="ghost small-btn" id="fsReferencePick" type="button"${n.rom_reference_pending ? " hidden" : ""}>Choose folder…</button>
        <button class="primary small-btn" id="fsReferenceGo" type="button">${n.rom_reference_pending ? "Resume setup" : "Set up analysis"}</button>
        <button class="ghost small-btn" id="fsReferenceStop" type="button" hidden>Stop</button></div>
      <pre class="joblog" id="fsReferenceLog" hidden></pre></div></details>` : ""}`;
  let findRom = null, usingGame = false;
  const setImportStatus = (state, detail = "") => {
    const status = $("fsImportStatus");
    if (!status || S.slug !== requestedSlug || S.gen !== setupGen) return;
    status.textContent = `${state}${detail ? " · " + detail : ""}`;
    status.dataset.state = state === "Import stopped" ? "error" : "running";
  };
  const run = async (start) => {
    if (usingGame) return;
    usingGame = true;
    for (const id of ["fsVerifyCount", "fsVerifyProgress"]) if ($(id)) $(id).hidden = true;
    setImportStatus(n.saved_progress ? "Importing saved progress — please wait" : "Setting up project — please wait",
      n.saved_progress ? "A temporary game entry may appear in the sidebar. This page will open the finished project automatically." : "This page will open the project when setup finishes.");
    showJobError($("fsLog"), "");
    const work = box.querySelector('[aria-label="Building project"]');
    if (work) work.hidden = false;
    box.querySelectorAll("button, input").forEach((b) => { b.disabled = true; });
    try {
      const { job } = await start();
      const result = await followJob(job, $("fsLog"), (lines, jobState) => {
        const progress = jobState?.progress;
        const bar = $("fsVerifyProgress"), count = $("fsVerifyCount");
        if (bar && count && S.slug === requestedSlug && S.gen === setupGen) {
          const total = Number(progress?.total), done = Number(progress?.done);
          const measured = Number.isFinite(total) && total > 0 && Number.isFinite(done);
          bar.hidden = count.hidden = !measured;
          if (measured) {
            const checked = Math.max(0, Math.min(done, total)), percent = 100 * checked / total;
            bar.max = total; bar.value = checked;
            count.textContent = `${percent.toFixed(1)}% · ${checked.toLocaleString()} / ${total.toLocaleString()} functions checked`;
            if (work) work.hidden = true;
          }
        }
        const latest = lines.filter(line => line.trim()).at(-1);
        setImportStatus(n.saved_progress ? "Import still running" : "Setup still running", latest || "Preparing project…");
      });
      loadNav();
      if (S.slug !== requestedSlug || S.gen !== setupGen) return;
      if (work) work.hidden = true;
      setImportStatus("Import complete", "Opening the finished project…");
      toast("Import complete. The project is ready for your agents.", "match");
      if (result?.slug && result.slug !== requestedSlug) location.hash = `#/p/${result.slug}`;
      else openProject(requestedSlug);
    } catch (e) {
      if (work) work.hidden = true;
      setImportStatus("Import stopped", "Setup did not finish. See the error below, then retry. Any existing project work is kept.");
      loadNav();
      showJobError($("fsLog"), e.message);
      box.querySelectorAll("button, input").forEach((b) => { b.disabled = false; });
      if ($("fsOwn")) $("fsGo").disabled = !$("fsOwn").checked;
      usingGame = false;
      if (findRom) findRom();
    }
  };
  if (n.auto) {
    box.innerHTML = `<div class="fs-main">
        <p class="eyebrow">Awaiting your game file</p>
        <h2>Add your copy of the game</h2>
        <p class="notice" id="fsImportStatus" role="status" aria-live="polite">${n.saved_progress ? "Ready to restore saved progress. Import starts after you choose your game and confirm ownership. A temporary game entry may appear in the sidebar while verification runs; this page opens the finished project automatically." : "Setup has not started. Choose your game file to continue."}</p>
        <p class="muted">${esc(n.what)}. ${esc(n.help || "")}</p>
        <label class="check"><input type="checkbox" id="fsOwn"><span>This is my own copy of this game, obtained legally (for example, dumped from my console). The results stay with me for my own use.</span></label>
        <div class="row"><button class="primary" id="fsGo" type="button" disabled>Choose the game file…</button>
          <span class="muted small">or</span><input id="fsPath" class="mono grow" placeholder="paste its path on this computer"><button class="ghost" id="fsPathGo" type="button">Use path</button></div>
        <p class="muted small" id="fsFound"></p><pre class="joblog" id="fsFindLog" hidden></pre>
        <div class="workbar" role="progressbar" aria-label="Building project" hidden><i></i></div>
        <p class="small" id="fsVerifyCount" role="status" hidden></p>
        <progress id="fsVerifyProgress" aria-label="Saved functions checked" style="width:100%" hidden></progress>
        <pre class="joblog tall" id="fsLog" hidden></pre>
        <p class="muted small">Then decompdecomp runs the project's setup and build, which can download its tools and take a few minutes. Supported splat projects also get verified reference objects for measuring progress automatically. Put the game in place yourself? <button class="link-btn" id="fsBuild" type="button">Just build</button></p>
      </div><aside class="fs-side">${facts}</aside>`;
    $("fsOwn").onchange = () => { $("fsGo").disabled = !$("fsOwn").checked; };
    const usePath = () => {
      if (!$("fsOwn").checked) return toast("Confirm that this is your own copy of the game first.", "err");
      if (!$("fsPath").value.trim()) return;
      return run(() => api("/api/fork/setup", { method: "POST", body: { slug: S.slug, path: $("fsPath").value.trim(), confirmed: true } }));
    };
    // the system's chooser (app/picker.py) gives the file's path, and the game is read where it is: sent through
    // the page, a GameCube or Wii disc can take the window down
    $("fsGo").onclick = async () => {
      $("fsGo").disabled = true;
      try {
        const { path } = await api("/api/pick", { method: "POST", body: { kind: "file", title: "Your copy of the game" } });
        if (path) { $("fsPath").value = path; await usePath(); }
      } catch (e) { toast(esc(e.message), "err"); } finally { if (S.slug === requestedSlug && S.gen === setupGen && $("fsOwn")) $("fsGo").disabled = usingGame || !$("fsOwn").checked; }
    };
    $("fsPathGo").onclick = usePath;
    $("fsBuild").onclick = () => run(() => api("/api/fork/setup", { method: "POST", body: { slug: S.slug } }));
    const setupSlug = S.slug, searchToken = Symbol();
    box._romSearch = searchToken;
    findRom = async () => {
      const logEl = $("fsFindLog"), statusEl = $("fsFound"), input = $("fsPath");
      const finish = beginWork(logEl, "Looking for your ROM", [], "ROM search finished.");
      try {
        const { job } = await api("/api/fork/find-rom", { method: "POST", body: { slug: setupSlug } });
        const found = await followJob(job, logEl);
        if (S.slug !== setupSlug || box._romSearch !== searchToken || usingGame) return;
        if (found.path) {
          if (!input.value.trim() || found.in_project) input.value = found.path;
          statusEl.textContent = found.in_project ? "Your verified ROM is already in the project. Retry setup without choosing it again." : "Found a ROM with the expected SHA-1. Confirm ownership above, then click Use path.";
          if (found.in_project) { $("fsBuild").textContent = "Retry setup"; $("fsBuild").className = "primary"; }
        } else statusEl.textContent = found.reason || "No matching ROM found.";
      } catch (e) {
        if (S.slug === setupSlug && box._romSearch === searchToken) showJobError(logEl, e.message);
      } finally { finish(); }
    };
    findRom();
  } else {
    box.innerHTML = `<div class="fs-main">
        <p class="eyebrow">Last step</p>
        <h2>Set up this project</h2>
        <div class="row"><select id="fsAgent" aria-label="Coding agent" hidden></select><button class="primary" id="fsFix" type="button" disabled>Set up with agent</button></div>
        <p class="muted small" id="fsFixNote">Looking for installed coding agents…</p>
        <p class="col-title">Or set it up yourself</p>
        <p class="muted">${esc(n.help)}</p>
        <ol class="steps"><li>Open a terminal in the project folder.</li><li>Follow the README: it says where your copy of the game goes and how to build.</li><li>Come back and click <b>Check again</b>.</li></ol>
        ${cmdBox(`cd "${S.ov.folder}"`)}
        ${n.readme ? `<p class="col-title">From the project's README</p><pre class="readme" id="fsReadme"></pre>` : ""}
        <div class="row"><button class="ghost" id="fsCheck" type="button">Check again</button></div>
        <div class="workbar" role="progressbar" aria-label="Building project" hidden><i></i></div>
        <p class="small" id="fsVerifyCount" role="status" hidden></p>
        <progress id="fsVerifyProgress" aria-label="Saved functions checked" style="width:100%" hidden></progress>
        <pre class="joblog tall" id="fsLog" hidden></pre>
      </div><aside class="fs-side">${facts}</aside>`;
    const setupSlug = S.slug;
    api("/api/fork/fix-setup").then(({ agents: list }) => {
      const pick = $("fsAgent"), ready = list.filter((a) => a.installed);
      if (!pick || S.slug !== setupSlug) return;
      if (!ready.length) {
        $("fsFixNote").textContent = "Install and sign in to a coding agent such as Codex or Claude Code, then reopen this project to use assisted setup.";
        return;
      }
      pick.innerHTML = ready.map((a) => `<option value="${esc(a.id)}">${esc(a.name)}</option>`).join("");
      pick.hidden = false;
      $("fsFix").disabled = false;
      $("fsFixNote").textContent = "Opens your coding agent in a terminal in this project folder. It reads the README and helps install dependencies and build the project, using its own account and allowance. It may run commands and edit project files. Then come back and click Check again.";
      $("fsFix").onclick = async () => {
        const log = $("fsLog"), error = (log.hidden ? "" : log.textContent);
        $("fsFix").disabled = true;
        try {
          const { job } = await api("/api/fork/fix-setup", { method: "POST", body: { slug: S.slug, agent: pick.value, error } });
          const result = await followJob(job, log);
          toast(esc(result.message), "match");
        } catch (e) { toast(esc(e.message), "err"); } finally { $("fsFix").disabled = false; }
      };
    }).catch((error) => {
      if (S.slug === setupSlug && $("fsFixNote")) $("fsFixNote").textContent = `Could not list coding agents: ${error.message}. Reopen the project to retry.`;
    });
    if (n.readme) $("fsReadme").textContent = n.readme;
    wireCopies(box);
    $("fsCheck").onclick = () => run(() => api("/api/fork/check", { method: "POST", body: { slug: S.slug } }));
  }
  if (showReference) {
    const referenceLog = $("fsReferenceLog"), stop = $("fsReferenceStop"), go = $("fsReferenceGo");
    let referenceJob = null;
    const active = () => referenceLog.isConnected && S.slug === requestedSlug && S.gen === setupGen;
    const followReference = async (start) => {
      if (usingGame) return;
      usingGame = true;
      const controls = [...box.querySelectorAll("button, input")].filter((button) => button !== stop);
      referenceLog._showJobProgress = true;
      const finish = beginWork(referenceLog, "Preparing ROM-backed analysis", controls, "Analysis is ready.");
      showJobError(referenceLog, "");
      try {
        referenceJob = await start();
        if (!active()) return;
        stop.hidden = false;
        stop.onclick = async () => {
          if (stop.disabled || !referenceJob) return;
          stop.disabled = true; stop.textContent = "Stopping…";
          try { await api("/api/job/cancel", { method: "POST", body: { id: referenceJob } }); }
          catch (error) { stop.disabled = false; stop.textContent = "Stop"; showJobError(referenceLog, error.message); }
        };
        for (;;) {
          try {
            const result = await followJob(referenceJob, referenceLog, null, active);
            if (!active() || !result) return;
            loadNav(); openProject(requestedSlug); break;
          } catch (error) {
            if (error.job) throw error;
            if (!active()) return;
            showJobError(referenceLog, `Reconnecting to setup: ${error.message}`);
            await sleep(2000);
          }
        }
      } catch (error) {
        if (active()) showJobError(referenceLog, error.message);
      } finally {
        finish();
        if (active()) { stop.hidden = true; stop.disabled = false; stop.textContent = "Stop"; }
        usingGame = false;
      }
    };
    $("fsReferencePick").onclick = async () => {
      const pick = $("fsReferencePick"); pick.disabled = true;
      try { const { path } = await api("/api/pick", { method: "POST", body: { kind: "folder", title: "Exported ROM analysis" } });
        if (active() && path) $("fsReferencePath").value = path;
      } catch (error) { if (active()) showJobError(referenceLog, error.message); }
      finally { if (active()) pick.disabled = false; }
    };
    go.onclick = () => {
      const path = $("fsReferencePath").value.trim();
      if (!n.rom_reference_pending && !path) { showJobError(referenceLog, "Choose the exported analysis folder first."); return; }
      const body = n.rom_reference_pending ? { slug: requestedSlug, action: "resume" } : { slug: requestedSlug, path };
      return followReference(async () => (await api("/api/fork/rom-reference", {
        method: "POST", body
      })).job);
    };
    if (n.rom_reference_job?.id) followReference(async () => n.rom_reference_job.id);
  }
  $("fsFolder").onclick = () => openFolder();
  const setupTitle = S.ov.title;
  $("fsClose").onclick = () => closeUnfinishedProject(requestedSlug, setupTitle);
}


/* Local collections: preview first, then import only the checkouts the reader chooses. */
$("localScan").onclick = async () => {
  const folder = $("localFolder").value.trim(), log = $("localScanLog"), button = $("localScan");
  const results = $("localResults");
  results.innerHTML = "";
  const finish = beginWork(log, "Scanning repositories", [button], "Repository scan finished.");
  showJobError(log, "");
  try {
    const { job } = await api("/api/fork/local/scan", { method: "POST", body: { folder } });
    const scan = await followJob(job, log);
    renderLocalProjects(results, scan);
  } catch (error) { showJobError(log, error.message); }
  finally { finish(); }
};

function localProjectGroups(projects, query = "", showImported = false) {
  const words = query.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const groups = new Map();
  projects.forEach((p, index) => {
    if (p.existing && !showImported) return;
    const text = `${p.name} ${p.path} ${p.kind}`.toLowerCase();
    if (!words.every(word => text.includes(word))) return;
    const kind = p.kind || "custom";
    if (!groups.has(kind)) groups.set(kind, []);
    groups.get(kind).push({ project: p, index });
  });
  return [...groups].sort(([a], [b]) => a.localeCompare(b)).map(([kind, rows]) => ({
    kind, rows: rows.sort((a, b) => a.project.name.localeCompare(b.project.name) || a.project.path.localeCompare(b.project.path))
  }));
}

function renderLocalProjects(box, scan) {
  const imported = scan.projects.filter(p => p.existing).length;
  const available = scan.projects.length - imported;
  box.innerHTML = `${scan.limited ? '<p class="notice small">Scan limit reached. Choose a smaller folder to find the remaining repositories.</p>' : ""}
    ${(scan.errors || []).length ? `<details class="local-scan-notes"><summary>Scan notes (${scan.errors.length})</summary>${scan.errors.map(e => `<p class="muted small">${esc(e.path)}: ${esc(e.error)}</p>`).join("")}</details>` : ""}
    ${scan.projects.length ? `<div class="local-import-summary" data-import-summary><strong>${available} new projects</strong><span class="muted small">${imported} already imported · ${scan.projects.length} found</span></div>
    <div class="local-import-tools"><label class="field"><span>Find a project</span><input type="search" data-search placeholder="Search name, folder or project type…"></label>
    <label class="check"><input type="checkbox" data-show-imported><span>Show already imported (${imported})</span></label></div>
    <div class="row"><button class="ghost small-btn" type="button" data-select>Select visible projects</button><button class="ghost small-btn" type="button" data-clear>Clear selection</button><span class="muted small" data-selection aria-live="polite"></span></div>
    <div data-project-groups></div><p class="muted small" data-empty hidden>No projects match your search.</p>
    <div class="local-import-footer">
    <label class="field"><span>Where to work</span><select data-copy><option value="copy">Clone separate copies</option><option value="existing">Use the existing checkouts</option></select></label>
    <details class="muted small"><summary>How copies and setup work</summary><p>Existing checkouts keep their files, tools, uncommitted work and current branch. Agent changes are committed on that branch. Separate clones contain committed files; supply ignored game files and tools again. Nothing is pushed.</p><p>After importing, open each project to review setup and measure progress. Unsupported builds need manual setup.</p></details>
    <label class="check"><input type="checkbox" data-rules><span>I have reviewed the selected projects' contribution rules and will follow them.</span></label>
    <button class="primary" type="button" data-import disabled>Import selected projects</button>
    <pre class="joblog" data-local-log hidden></pre><div data-local-outcome></div></div>` : '<p>No checked-out repositories found in this folder.</p>'}`;
  if (!scan.projects.length) return;
  const picked = new Set();
  const selected = () => [...picked].map(index => scan.projects[index]).filter(p => !p.existing);
  const go = box.querySelector("[data-import]"), rules = box.querySelector("[data-rules]");
  const search = box.querySelector("[data-search]"), showImported = box.querySelector("[data-show-imported]");
  let visible = [];
  const update = () => {
    const count = selected().length, hidden = [...picked].filter(index => !visible.includes(index)).length;
    go.disabled = !rules.checked || !count;
    go.textContent = count ? `Import ${count} selected project${count === 1 ? "" : "s"}` : "Import selected projects";
    box.querySelector("[data-selection]").textContent = `${count} selected${hidden ? ` · ${hidden} hidden by filters` : ""}`;
  };
  const renderList = () => {
    const importedNow = scan.projects.filter(p => p.existing).length;
    box.querySelector("[data-import-summary]").innerHTML = `<strong>${scan.projects.length - importedNow} new projects</strong><span class="muted small">${importedNow} already imported · ${scan.projects.length} found</span>`;
    const groups = localProjectGroups(scan.projects, search.value, showImported.checked);
    visible = groups.flatMap(group => group.rows.map(row => row.index));
    const host = box.querySelector("[data-project-groups]");
    host.innerHTML = groups.map(group => `<section class="local-project-group"><header><h3>${esc(group.kind)}</h3><span class="badge">${group.rows.length}</span></header>
      <div class="local-project-grid">${group.rows.map(({ project: p, index }) => `<article class="local-repo-card${p.existing ? " imported" : ""}">
        <label class="local-repo-choice"><input type="checkbox" data-local="${index}" ${p.existing ? "disabled" : picked.has(index) ? "checked" : ""}><span><b>${esc(p.name)}</b>
        <span class="muted small">${p.existing ? "Already imported" : p.kind === "custom" ? "Manual setup needed" : "Available to import"}</span></span></label>
        <div class="local-repo-path mono small" title="${esc(p.path)}">${esc(p.path)}</div>
        <details class="local-repo-policy"><summary>AI and contribution rules</summary>${policyHtml(p.policy, false)}</details></article>`).join("")}</div></section>`).join("");
    box.querySelector("[data-empty]").hidden = visible.length > 0;
    box.querySelector("[data-empty]").textContent = importedNow === scan.projects.length && !showImported.checked
      ? "All found projects are already imported. Turn on Show already imported to see them." : "No projects match your search.";
    host.querySelectorAll("[data-local]").forEach(input => { input.onchange = () => {
      const index = Number(input.dataset.local);
      if (input.checked) picked.add(index); else picked.delete(index);
      update();
    }; });
    update();
  };
  search.oninput = renderList; showImported.onchange = renderList; rules.onchange = update;
  box.querySelector("[data-select]").onclick = () => { visible.forEach(index => { if (!scan.projects[index].existing) picked.add(index); }); renderList(); };
  box.querySelector("[data-clear]").onclick = () => { picked.clear(); renderList(); };
  renderList();
  go.onclick = async () => {
    const paths = selected().map((p) => p.path), copies = box.querySelector("[data-copy]").value === "copy";
    const log = box.querySelector("[data-local-log]"), outcome = box.querySelector("[data-local-outcome]");
    const controls = [$("localScan"), ...box.querySelectorAll("input, button, select")];
    const finish = beginWork(log, "Importing repositories", controls, "Repository import finished.");
    showJobError(log, "");
    try {
      const { job } = await api("/api/fork/local/import", { method: "POST", body: { folder: scan.folder, paths, copies } });
      const result = await followJob(job, log);
      outcome.innerHTML = `<p>${result.imported.length} imported or already present; ${result.errors.length} failed.</p>
        <ul>${result.imported.map((p) => `<li><a href="#/p/${encodeURIComponent(p.slug)}">${esc(p.slug)}</a></li>`).join("")}</ul>
        ${result.errors.map((e) => `<p class="err">${esc(e.path)}: ${esc(e.error)}</p>`).join("")}`;
      for (const item of result.imported) {
        const project = scan.projects.find(p => p.path === item.path);
        if (project) project.existing = item.slug;
      }
      for (const index of [...picked]) if (scan.projects[index].existing) picked.delete(index);
      renderList();
      await loadState();
      loadNav();
    } catch (error) { showJobError(log, error.message); }
    finally { finish(); update(); }
  };
}
