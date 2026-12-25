"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ agents & models page */
async function showAgentsPage() {
  show("agentsPage");
  $("agList").innerHTML = `<p class="muted small">Looking for your agents…</p>`;
  await loadState();
  loadManualMcp();
  loadGlobalPrompts();
  loadGlobalAgentTools();
  renderAgentsPage();  // again when the search for agents ends (base.js agentsFound)
}
function renderAgentsPage() {
  const rows = S.st.agents.filter((a) => !a.uses_endpoints);
  disclosureContext('agAppsContext', `${rows.filter(a => a.installed).length} installed${S.st.agents_detecting ? ' · checking…' : ''}`);
  const savedEndpoints = (S.st.settings.endpoints || []).length;
  disclosureContext('agApiContext', `${savedEndpoints} saved endpoint${savedEndpoints === 1 ? '' : 's'}`);
  $("agList").innerHTML = rows.map((a) => `<div class="agent-row">
      <div class="ar-head"><b>${esc(a.name)}</b><span class="muted small">${esc(a.vendor)}</span><span class="grow"></span>
        ${a.installed ? `<span class="ok-mark">installed</span>` : `<button class="primary small-btn" data-inst="${esc(a.id)}" type="button" ${a.needs ? "disabled" : ""}>Install</button>`}</div>
      ${a.installed ? `<dl class="facts"><div><dt>Version</dt><dd>${esc(a.version || (S.st.agents_detecting ? "checking…" : "unknown"))}</dd></div><div><dt>Default model</dt><dd>${esc(a.default_model || "the app's own")}</dd></div><div><dt>Models offered</dt><dd>${(a.models || []).length ? (a.models || []).length : "any you type"}</dd></div></dl>
        ${(a.models || []).length ? `<details class="models"><summary>${a.models.length} model${a.models.length === 1 ? "" : "s"}</summary><div class="model-chips">${a.models.map((m) => `<span class="chip-s mono" title="${esc(m.note || "")}">${esc(m.name)}</span>`).join("")}</div></details>` : ""}
        <p class="muted small">${esc(a.signin)}</p>`
      : `<p class="muted small">${a.needs ? `Needs ${esc(a.needs)} first. ` : ""}Or install it yourself:</p>${cmdBox(a.install)}`}
      ${a.uses_accounts ? `<details class="models"><summary>Additional accounts</summary><div id="agentAccounts-${esc(a.id)}"></div></details>` : ""}
      <pre class="joblog" data-ilog="${esc(a.id)}" hidden></pre></div>`).join("");
  wireCopies($("agList"));
  $("agList").querySelectorAll("[data-inst]").forEach((b) => {
    b.onclick = async () => {
      const log = $("agList").querySelector(`[data-ilog="${b.dataset.inst}"]`);
      showJobError(log, "");
      const finish = beginWork(log, "Installing agent", [b], "Agent installed.");
      try {
        const { job } = await api("/api/agents/install", { method: "POST", body: { kind: b.dataset.inst } });
        await followJob(job, log);
        toast("Installed.", "match");
        showAgentsPage();
      } catch (e) { showJobError(log, e.message); b.disabled = false; } finally { finish(); }
    };
  });
  rows.filter((a) => a.uses_accounts).forEach((a) => renderAgentAccounts(a.id));
  const eps = S.st.settings.endpoints || [];
  const card = (e) => `<div class="ep-card" data-id="${esc(e.id || "")}">
      ${e.id ? `<div class="ar-head"><b>${esc(e.name)}</b><span class="muted small mono">${esc(e.model)} · ${esc(hostOf(e.base_url))}</span></div>` : `<div class="ar-head"><b>A new endpoint</b></div>`}
      <div class="lz-fields">${endpointFields(e)}</div>
      <div class="row"><button class="primary small-btn" data-save type="button">${e.id ? "Save" : "Add"}</button>
        ${e.has_key ? `<button class="ghost small-btn" data-forget type="button">Forget the key</button>` : ""}
        ${e.id ? `<button class="ghost small-btn danger" data-remove type="button">Remove</button>` : eps.length ? `<button class="ghost small-btn" data-cancel type="button">Cancel</button>` : ""}</div></div>`;
  $("apiBox").innerHTML = `<p class="muted small">Anthropic's API and any OpenAI-compatible one run through decompdecomp's built-in agent loop: DeepSeek, OpenRouter, OpenAI, or models on your own machines with llama.cpp, Ollama or LM Studio. Save one endpoint per machine or provider: when you start agents you tick the ones to use, and the sessions are spread across them. Each key stays on this computer and is only sent to its own endpoint.</p>
    ${eps.map(card).join("")}
    <div id="epNew" ${eps.length && !S.addingEndpoint ? "hidden" : ""}>${card({ provider: "custom" })}</div>
    ${eps.length && !S.addingEndpoint ? `<div class="row"><button class="ghost small-btn" id="epAdd" type="button">Add an endpoint</button></div>` : ""}
    <p class="muted small">Context size, for a local model: what you started it with (found by itself from llama.cpp). The agent keeps its conversation within it. Give it at least 16384 (llama.cpp: <code>-c 16384</code>; Ollama: <code>OLLAMA_CONTEXT_LENGTH=16384</code>, or it quietly cuts the start off). Sessions at once: for a machine that serves one request at a time, 1.</p>`;
  wireEndpointFields($("apiBox"));
  const post = async (body, said) => {
    try {
      S.st.settings = await api("/api/settings", { method: "POST", body });
      S.addingEndpoint = false;
      if (said) toast(said);
      renderAgentsPage();
    } catch (e) { toast(esc(e.message), "err"); }
  };
  $("apiBox").querySelectorAll(".ep-card").forEach((c) => {
    const id = c.dataset.id;
    c.querySelector("[data-save]").onclick = () => post({ endpoint: endpointData(c, id) }, id ? "Saved." : "Added. Tick it when you start agents (“API key”).");
    const forget = c.querySelector("[data-forget]"), remove = c.querySelector("[data-remove]"), cancel = c.querySelector("[data-cancel]");
    if (forget) forget.onclick = () => post({ endpoint: { id, clear_key: true } }, "The key is gone from this computer.");
    if (remove) remove.onclick = () => post({ remove_endpoint: id }, "Removed.");
    if (cancel) cancel.onclick = () => { S.addingEndpoint = false; renderAgentsPage(); };
  });
  if ($("epAdd")) $("epAdd").onclick = () => { S.addingEndpoint = true; renderAgentsPage(); };
}
function accountUsageText(row) {
  return row ? `${Number(row.tokens).toLocaleString()} tokens · ${money(row.usd)} reported cost` : "No recorded usage yet";
}
function renderAgentAccounts(kind) {
  const box = $(`agentAccounts-${kind}`);
  const accounts = (S.st.settings.agent_accounts || []).filter((a) => a.kind === kind);
  const usage = (S.st.account_usage || []).filter((r) => r.kind === kind);
  box.innerHTML = `<div class="account-list"><div class="account-item"><div><b>Default sign-in</b><span>Uses your existing login</span></div></div>
    ${accounts.map((p) => `<button class="account-item account-link" data-account-open="${esc(p.id)}" type="button"><div><b>${esc(p.name)}</b>
      <span>${accountUsageText(usage.find((r) => r.account_id === p.id))}</span></div><span aria-hidden="true">›</span></button>`).join("")}</div>
    <button class="ghost small-btn" data-account-add type="button">+ Add account</button>`;
  box.querySelectorAll("[data-account-open]").forEach((button) => {
    button.onclick = () => openAgentAccount(kind, button.dataset.accountOpen);
  });
  box.querySelector("[data-account-add]").onclick = () => openAgentAccount(kind);
}
function openAgentAccount(kind, id = "") {
  const agent = S.st.agents.find((a) => a.id === kind);
  const account = (S.st.settings.agent_accounts || []).find((a) => a.kind === kind && a.id === id);
  const usage = (S.st.account_usage || []).filter((r) => r.kind === kind);
  const labelHelp = "This is a label used only in decompdecomp to help you recognize the account. It does not change your sign-in or the account name with your provider.";
  const body = dialog(account ? account.name : `Add ${agent.name} account`, account ? `
    <label class="field"><span>Account label</span><input data-account-name value="${esc(account.name)}" maxlength="80" autocomplete="off"></label>
    <p class="muted small">${labelHelp}</p>
    <button class="primary" data-account-rename type="button">Save label</button>
    <p>Run this command in a terminal, then sign in with <code>/login</code>. Use <code>/status</code> to check the account.</p>
    ${cmdBox(account.signin)}
    <label class="field"><span>Configuration directory</span><code>${esc(account.config_dir)}</code></label>
    <p>${accountUsageText(usage.find((r) => r.account_id === id))}</p>
    <p class="muted small">Usage covers finished sessions in decompdecomp across your projects. Reported cost is a model estimate, not your subscription bill or remaining allowance.</p>
    <p class="muted small">Removing this account stops its helpers. Login files and recorded usage are kept.</p>
    <p class="bad small" data-account-error hidden></p>
    <button class="ghost danger" data-account-remove type="button">Remove account and stop its helpers</button>` : `
    <p>Keep another subscription login separate from your default account. After adding it, you’ll get a command to sign in.</p>
    <label class="field"><span>Account label</span><input data-account-name placeholder="A name you’ll recognize" maxlength="80" autocomplete="off"></label>
    <p class="muted small">${labelHelp}</p>
    <details><summary>Use an existing configuration directory</summary><label class="field"><span>Directory (optional)</span><input data-account-dir placeholder="Absolute path to an existing account directory"></label></details>
    <p class="muted small">Leave the directory blank to create a separate sign-in. Credentials stay with ${esc(agent.name)}.</p>
    <p class="bad small" data-account-error hidden></p>
    <div class="row"><button class="primary" data-account-save type="button">Add account</button><button class="ghost" data-close type="button">Cancel</button></div>
    ${usage.some((r) => r.account_id && !(S.st.settings.agent_accounts || []).some((a) => a.id === r.account_id)) ? `<details><summary>Removed accounts’ usage</summary>${usage.filter((r) => r.account_id && !(S.st.settings.agent_accounts || []).some((a) => a.id === r.account_id)).map((r) => `<p><b>${esc(r.name)}</b><br>${accountUsageText(r)}</p>`).join("")}</details>` : ""}`, "agent-account");
  const save = async (button, remove = false) => {
    button.disabled = true;
    const error = body.querySelector("[data-account-error]");
    error.hidden = true;
    const before = new Set((S.st.settings.agent_accounts || []).map((a) => a.id));
    try {
      S.st.settings = await api("/api/agent-accounts", { method: "POST", body: remove ? { remove: id } : account ? { id, name: body.querySelector("[data-account-name]").value } : {
        kind, name: body.querySelector("[data-account-name]").value, config_dir: body.querySelector("[data-account-dir]").value } });
      renderAgentAccounts(kind);
      // A save can finish after this drawer was closed or replaced. Never reopen it over another task.
      if (!$("dialog").hidden && $("dialogBody") === body && body.querySelector(remove ? "[data-account-remove]" : account ? "[data-account-rename]" : "[data-account-save]") === button) {
        if (remove) closeDialog();
        else if (account) openAgentAccount(kind, id);
        else {
          const added = S.st.settings.agent_accounts.find((a) => a.kind === kind && !before.has(a.id));
          if (added) openAgentAccount(kind, added.id);
        }
      }
    } catch (e) { error.textContent = e.message; error.hidden = false; } finally { button.disabled = false; }
  };
  if (account) {
    const rename = body.querySelector("[data-account-rename]"), remove = body.querySelector("[data-account-remove]");
    rename.onclick = () => save(rename);
    remove.onclick = () => save(remove, true);
  } else {
    const add = body.querySelector("[data-account-save]");
    add.onclick = () => save(add);
  }
}
$("agRefresh").onclick = async event => {
  event.preventDefault();
  event.stopPropagation();
  const button = $("agRefresh");
  button.disabled = true;
  try { await showAgentsPage(); }
  catch (error) { toast(esc(error.message), 'err'); }
  finally { button.disabled = false; }
};

/* ------------------------------------------------------------------ compilers & tools page */
let toolFilter = "";
async function showToolsPage() {
  show("toolsPage");
  await loadState();
  renderTools();
}
function renderTools() {
  const all = S.st.toolchains;
  const group = (t) => t.platform || "tool";  // a compiler or a pack of them says its platform (toolchains.toml, kits/)
  // a chip per platform the list has, in its order (a console added later has its own), then the tools
  const groups = [["", "All"], ...[...new Set(all.map(group))].filter((g) => g !== "tool").map((g) => [g, g.replace("/", ", ")]),
    ["tool", "Tools"]];
  $("toolChips").innerHTML = groups.map(([k, label]) => `<button class="chip ${toolFilter === k ? "on" : ""}" data-g="${k}" type="button">${label} <span>${k ? all.filter((t) => group(t) === k).length : all.length}</span></button>`).join("");
  $("toolChips").querySelectorAll("[data-g]").forEach((b) => { b.onclick = () => { toolFilter = b.dataset.g; renderTools(); }; });
  const rows = all.filter((t) => !toolFilter || group(t) === toolFilter);
  const vm = S.st.linux_vm;
  const vmCard = vm && (!toolFilter || rows.some((t) => t.linux_vm)) ? `<div class="tool-card ${vm.ready ? "ok" : ""}"><div class="tc-top"><b>Local Linux compiler runner</b><span class="chip-s">macOS</span></div>
    <p class="muted small">Runs Linux-only compiler packs in a dedicated Colima VM. Compiles stay local and have no network access.</p>
    <p class="small">${vm.ready ? "✓ Ready" : esc(vm.why)}</p>
    <button class="ghost small-btn" id="prepareLinuxVm" type="button">${vm.ready ? "Check Linux runner" : "Prepare Linux runner"}</button></div>` : "";
  $("toolGrid").innerHTML = vmCard + rows.map((t) => `<div class="tool-card ${t.installed ? "ok" : ""}">
      <div class="tc-top"><b>${esc(t.name)}</b>${t.license === "proprietary" ? `<span class="chip-s warn">proprietary</span>` : ""}${t.platform ? `<span class="chip-s">${esc(t.platform)}</span>` : ""}${t.linux_vm ? `<span class="chip-s">Linux VM</span>` : ""}</div>
      <p class="muted small">${esc(t.use)}</p>
      ${(t.copies || []).map((c) => `<div class="row copy"><span class="grow copy-text"><span class="ok-mark">✓ ${esc(c.build || "your copy")}</span>`
        + `${c.verified ? `<span class="muted small">${esc(c.verified)}</span>` : ""}`
        // (the folder's last parts: a full path is long; it's on hover)
        + `<span class="muted small copy-path" title="${esc(c.folder)}">…/${esc(c.folder.split(/[\\/]/).slice(-3).join("/"))}</span></span>`
        + `<button class="ghost small-btn" data-remove="${esc(t.id)}" data-folder="${esc(c.folder)}" type="button">Remove</button></div>`).join("")}
      <div class="row">${!t.supported ? `<span class="muted small">not available for this computer</span>`
        : t.local ? `<span class="grow"></span><button class="ghost small-btn" data-local="${esc(t.id)}" type="button">${t.installed ? "Add a copy" : "Choose your folder"}</button>`
        : t.installed ? `<span class="ok-mark">✓ installed</span>`
        : `${t.changed ? `<span class="muted small grow">changed since you installed it</span>` : ""}`
          + `<button class="ghost small-btn" data-tc="${esc(t.id)}" data-prop="${t.license === "proprietary" ? 1 : ""}"`
          + ` type="button">${t.changed ? "Install again" : "Install"}</button>`}</div></div>`).join("");
  if ($("prepareLinuxVm")) $("prepareLinuxVm").onclick = prepareLinuxVm;
  $("toolGrid").querySelectorAll("[data-tc]").forEach((b) => { b.onclick = () => { b.disabled = true; installToolchain(b.dataset.tc, !!b.dataset.prop).finally(() => { b.disabled = false; }); }; });
  $("toolGrid").querySelectorAll("[data-local]").forEach((b) => { b.onclick = () => useLocalToolchain(b.dataset.local); });
  $("toolGrid").querySelectorAll("[data-remove]").forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      try { await api("/api/toolchain/remove", { method: "POST", body: { id: b.dataset.remove, folder: b.dataset.folder } }); await loadState(); renderTools(); }
      catch (e) { toast(e.message, "err"); b.disabled = false; }
    };
  });
}
/* A local toolchain (a kit: the Xbox XDK, Visual C++): nothing is downloaded; decompdecomp checks the user's own
   folder and reads it where it is. Each copy is listed (its build, whether decompdecomp knows it) with Remove; "Add a
   copy" adds another. The folder and the licence are asked for in the tool's card (prompt() and confirm() are cramped for a
   Windows path, and some browsers block them). */
function useLocalToolchain(id) {
  const t = (S.st.toolchains || []).find((x) => x.id === id) || {};
  const card = $("toolGrid").querySelector(`[data-local="${CSS.escape(id)}"]`)?.closest(".tool-card");
  if (!card || card.querySelector(".local-form")) return;
  const form = document.createElement("form");
  form.className = "local-form";
  form.innerHTML = `<label class="field"><span>The folder of your own copy (the one holding the files it needs, or the folder above it)</span>
      <input name="folder" type="text" spellcheck="false" placeholder="C:\\Program Files\\Microsoft Visual Studio"></label>
    ${t.license === "proprietary" ? `<label class="check"><input type="checkbox" name="accept"><span>This is proprietary software. decompdecomp reads your copy where it is and never copies or uploads it. I accept that.</span></label>` : ""}
    <div class="row"><button class="small-btn" type="submit">Use this folder</button><button class="ghost small-btn" type="button" data-cancel>Cancel</button></div>
    <pre class="joblog" hidden></pre>`;
  card.appendChild(form);
  const input = form.querySelector("[name=folder]");
  input.focus();
  form.querySelector("[data-cancel]").onclick = () => form.remove();
  form.onsubmit = async (ev) => {
    ev.preventDefault();
    const folder = input.value.trim();
    if (!folder) { input.focus(); return; }
    const accept = form.querySelector("[name=accept]");
    if (accept && !accept.checked) { toast("Tick the box to accept the licence first.", "err"); return; }
    form.querySelector("[type=submit]").disabled = true;
    const log = form.querySelector(".joblog");
    log.hidden = false;
    const finish = beginWork(log, "Checking your folder", [], "Your copy is set up.");
    try {
      const { job } = await api("/api/toolchain", { method: "POST", body: { id, accept_license: true, folder } });
      await followJob(job, log);
      toast("Your copy is set up.", "match");
      await loadState();
      renderTools();
    } catch (e) {
      showJobError(log, e.message);
      form.querySelector("[type=submit]").disabled = false;
    } finally { finish(); }
  };
}

async function prepareLinuxVm() {
  const body = dialog("Prepare Linux compiler runner", `<pre class="joblog tall" id="linuxVmLog"></pre>`);
  const log = body.querySelector("#linuxVmLog");
  const finish = beginWork(log, "Preparing local Linux runner", [], "Linux runner ready.");
  try {
    const { job } = await api("/api/linux-vm", { method: "POST", body: {} });
    await followJob(job, log);
    await loadState();
    renderTools();
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
}

/* ------------------------------------------------------------------ settings page */
async function showSettingsPage() {
  show("settingsPage");
  const st = await loadState();
  $("setAgents").innerHTML = `
    <label class="field"><span>Functions per agent session (a fresh session keeps the agent's context small)</span><input id="perSession" type="number" min="1" max="20" value="${st.settings.per_session}"></label>
    <label class="field"><span>Budget: stop helper agents when a project's agents report this much for their tokens (US dollars, the agents' own estimate, not a bill; 0 = no limit)</span><input id="budgetSet" type="number" min="0" step="0.5" value="${st.settings.budget_usd || 0}"></label>
    <label class="check"><input type="checkbox" id="autopilotSet" ${st.settings.autopilot !== false ? "checked" : ""}><span><b>Autopilot after each import</b>: try every function's machine draft first, so free matches cost no agent time.</span></label>`;
  const theme = savedTheme();
  $("setComputer").innerHTML = `
    <div class="field"><span>Appearance</span><div class="seg" id="themeSeg">${THEMES.map(([k, l]) => `<button type="button" data-theme="${k}" class="${theme === k ? "on" : ""}">${l}</button>`).join("")}</div></div>
    <div class="field"><span>Projects live in</span>${cmdBox(st.home)}</div>`;
  const inst = st.install || {};
  const from = inst.channel === "branch" ? `the ${esc(inst.branch)} branch @ <code>${esc((inst.commit || "?").slice(0, 7))}</code>` : "releases on GitHub";
  $("setAbout").innerHTML = `<p class="small">decompdecomp ${esc(st.version)} on ${esc(st.platform)}. Free and open source (AGPL-3.0): <a class="link" href="https://github.com/decompteam/decompdecomp" target="_blank" rel="noopener">its source</a>. Everything runs on this computer: no account, nothing sent to us.</p>
    <p class="small muted">A continuation of <a class="link" href="https://github.com/i12bp8/decomp.wtf" target="_blank" rel="noopener">decomp.wtf</a> by Sam Wolfs, who built it up to 0.10.6. Thank you, Sam.</p>
    ${st.dev ? `<div class="field"><span>Updates</span><p class="muted small">A development copy: no updates. Update it with <code>git pull</code>.</p></div>` : `
    <div class="field"><span>Updates come from ${from}</span><div class="row"><span class="muted small grow" id="upText">Checking…</span><button class="ghost small-btn" id="upCheck" type="button">Check now</button></div></div>
    <label class="check"><input type="checkbox" id="checkUpdateSet" ${st.settings.check_updates ? "checked" : ""}><span><b>Look for updates</b> now and then (it only asks ${inst.channel === "branch" ? "GitHub for the branch's newest commit" : "GitHub which version is current"}; nothing about you or your projects is sent).</span></label>
    <label class="check"><input type="checkbox" id="autoUpdateSet" ${st.settings.auto_update ? "checked" : ""}><span><b>Install updates by itself</b> when no helper agent is working (it restarts in a few seconds; agents carry on).</span></label>
    <div class="field"><span>Get decompdecomp from a branch</span><div class="row"><input id="srcBranch" class="mono grow" placeholder="its name on GitHub" value="${inst.channel === "branch" ? esc(inst.branch) : ""}">
      <button class="ghost small-btn" id="srcBranchGo" type="button">Switch to it</button>${inst.channel === "branch" ? `<button class="ghost small-btn" id="srcRelease" type="button">Back to releases</button>` : ""}</div>
      <p class="muted small">A branch is a change being tested before it's released: it can break. Use one when you're asked to, and say so when you report a problem.</p></div>`}
    <div class="row"><a class="link small" href="https://github.com/decompteam/decompdecomp" target="_blank" rel="noopener">Source code</a></div>`;
  const showUpdate = (u) => {
    if (!$("upText") || !u) return;
    $("upText").textContent = u.error ? u.error : u.available ? `New: ${updateName(u)}` : u.disabled ? "Not looking for updates." : "Up to date.";
    if (u.available && !$("upGo2")) {
      const b = document.createElement("button");
      b.className = "primary small-btn"; b.id = "upGo2"; b.type = "button"; b.textContent = "Update now";
      b.onclick = offerUpdate;
      $("upCheck").before(b);
    }
  };
  if (!st.dev) {  // (a development copy shows no update controls)
    checkUpdate(false, false).then(showUpdate);
    $("upCheck").onclick = async () => { $("upText").textContent = "Checking…"; showUpdate(await checkUpdate(true, false)); };
    $("checkUpdateSet").onchange = () => save({ check_updates: $("checkUpdateSet").checked }, $("checkUpdateSet").checked ? "decompdecomp looks for updates." : "decompdecomp won't look for updates (Check now still does).");
    $("srcBranchGo").onclick = () => switchSource("branch", $("srcBranch").value.trim());
    if ($("srcRelease")) $("srcRelease").onclick = () => switchSource("release", "");
    $("autoUpdateSet").onchange = () => save({ auto_update: $("autoUpdateSet").checked }, $("autoUpdateSet").checked ? "decompdecomp installs updates by itself." : "decompdecomp asks before updating.");
  }
  wireCopies($("setComputer"));
  $("themeSeg").querySelectorAll("[data-theme]").forEach((b) => { b.onclick = () => { setTheme(b.dataset.theme); $("themeSeg").querySelectorAll("button").forEach((x) => x.classList.toggle("on", x === b)); }; });
  const save = (body, msg) => api("/api/settings", { method: "POST", body }).then((s) => { S.st.settings = s; toast(msg); }).catch((e) => toast(esc(e.message), "err"));
  $("romLibrary").value = st.settings.rom_library || "";
  $("romLibrarySave").onclick = () => save({ rom_library: $("romLibrary").value.trim() }, "ROM library saved.");
  $("romLibraryPick").onclick = async () => {
    try {
      const { path } = await api("/api/pick", { method: "POST", body: { kind: "folder", title: "ROM library folder" } });
      if (path) $("romLibrary").value = path;
    } catch (e) { toast(esc(e.message), "err"); }
  };
  $("compileDir").value = st.settings.compile_dir || "";
  $("compileDirRequired").checked = !!st.settings.compile_dir_required;
  const system = (st.platform || "").split("-")[0];  // examples in this system's own form, and what empty means here
  $("romLibrary").placeholder = { macos: "/Volumes/Data/ROMs", windows: "D:\\ROMs", linux: "~/ROMs" }[system] || "";
  $("compileDir").placeholder = { macos: "/Volumes/DecompRAM", windows: "R:\\", linux: "/dev/shm" }[system] || "";
  $("compileDirDefault").textContent = system === "linux" ? "Left empty, compiles work in /dev/shm, Linux's own RAM disk."
    : `Left empty, compiles work in the app's own folder, ${[st.home, ".decomp", "tmp"].join(system === "windows" ? "\\" : "/")}, on the disk.`;
  const showCompileDir = async () => {
    try {
      S.st.compile_dir = await api("/api/compile-dir");
      renderCompileDirNotice();
      setHtml($("compileDirStatus"), compileDirText(S.st.compile_dir));
    } catch (e) { $("compileDirStatus").textContent = e.message; }
  };
  showCompileDir();
  $("compileDirCheck").onclick = showCompileDir;
  $("compileDirSave").onclick = () => save({ compile_dir: $("compileDir").value.trim(), compile_dir_required: $("compileDirRequired").checked }, "Compile folder saved.").then(showCompileDir);
  $("compileDirPick").onclick = async () => {
    try {
      const { path } = await api("/api/pick", { method: "POST", body: { kind: "folder", title: "Compile folder" } });
      if (path) $("compileDir").value = path;
    } catch (e) { toast(esc(e.message), "err"); }
  };
  $("perSession").onchange = () => save({ per_session: Number($("perSession").value) }, "Saved.");
  $("autopilotSet").onchange = () => save({ autopilot: $("autopilotSet").checked }, "Saved.");
  $("budgetSet").onchange = () => save({ budget_usd: Number($("budgetSet").value) || 0 }, "Budget saved.");
}

/* Where compiles work now (compiler.compile_dir_status), as Settings and the home page say it. */
function compileDirText(d) {
  if (d.stopped) return `<b class="err-text">Compiles stop:</b> ${esc(d.problem)}.`;
  const room = (n) => n == null ? "?" : n >= 1024 ** 3 ? `${(n / 1024 ** 3).toFixed(1)} GB` : `${Math.floor(n / 1024 ** 2)} MB`;
  return `${d.problem ? `<b class="err-text">Problem:</b> ${esc(d.problem)}. ` : ""}Compiles work in <span class="mono">${esc(d.folder)}</span> (${esc(d.source)}): ${room(d.free)} free of ${room(d.total)}.`;
}

/* ------------------------------------------------------------------ updates (app/updates.py)
   The app checks now and then; when there's something newer, it asks once (per version) and installs it with one
   click: it restarts in place, and this tab reloads itself once the new version answers. */
const UPDATE_SKIP = "decomp-wtf-skip-update";
let updateInfo = null;
const updateTarget = (u) => (u && u.latest ? u.latest.commit || u.latest.version || "" : "");
function updateName(u) {
  const l = u.latest || {}, c = u.current || {};
  if (c.channel === "branch") return `${c.branch} @ ${(l.commit || "").slice(0, 7)}${l.version && l.version !== c.version ? ` (${l.version})` : ""}`;
  return `decompdecomp ${l.version}`;
}
async function checkUpdate(refresh = false, ask = true) {
  if (S.st && S.st.dev) return null;  // a development copy never offers an update (Settings says so)
  try { updateInfo = await api(`/api/update${refresh ? "?refresh=1" : ""}`); } catch { return null; }
  $("navUpdate").hidden = !updateInfo.available;
  const job = updateInfo.job || {};
  if (job.state === "installing" || job.state === "restarting") { showUpdating(); return updateInfo; }
  let skipped = "";
  try { skipped = localStorage.getItem(UPDATE_SKIP) || ""; } catch { /* storage off */ }
  if (ask && updateInfo.available && skipped !== updateTarget(updateInfo) && $("dialog").hidden && $("drawer").hidden) offerUpdate();
  return updateInfo;
}
function offerUpdate() {
  const u = updateInfo;
  if (!u) return;
  const c = u.current || {}, set = (S.st && S.st.settings) || {};
  // With "Install updates by itself" on, the user has answered already: the question says what happens, and its second
  // button turns the setting off. A "Later" that left it on was ignored: the app installed the update anyway (#316).
  const byItself = Boolean(u.can_apply && set.auto_update && set.check_updates);
  const asked = () => { try { localStorage.setItem(UPDATE_SKIP, updateTarget(u)); } catch { /* storage off */ } };
  if (byItself) asked();  // said once per version, however long the helpers work
  const notes = (u.notes || []).map((n) => `<li>${esc(n)}</li>`).join("");
  const body = dialog("A new decompdecomp is ready", `<p>${c.channel === "branch"
      ? `New on the <b>${esc(c.branch)}</b> branch: <code>${esc((u.latest.commit || "").slice(0, 7))}</code> (you have <code>${esc((c.commit || "?").slice(0, 7))}</code>).`
      : `decompdecomp <b>${esc(u.latest.version)}</b> is out. You have ${esc(c.version)}.`}</p>
    ${notes ? `<ul class="up-notes">${notes}</ul>` : ""}
    ${u.link ? `<p class="small"><a class="link" href="${esc(u.link)}" target="_blank" rel="noopener">Every change</a></p>` : ""}
    <p class="muted small">${u.can_apply ? "One click: decompdecomp installs it and restarts by itself, and this tab follows along. Helper agents pause for a moment and carry on." : esc(u.why_not)}</p>
    ${byItself ? `<p class="small"><b>Install updates by itself</b> is on: this installs as soon as no helper agent is working.</p>` : ""}
    <div class="row"><button class="primary" id="upGo" type="button" ${u.can_apply ? "" : "disabled"}>Update now</button><button class="ghost" id="upLater" type="button">${byItself ? "Turn that off" : "Later"}</button></div>`);
  body.querySelector("#upLater").onclick = async () => {
    if (byItself) {
      try { S.st.settings = await api("/api/settings", { method: "POST", body: { auto_update: false } }); }
      catch (err) { return toast(esc(err.message), "err"); }  // still on: the dialog stays and says so
      toast("decompdecomp asks before updating.");
    }
    asked();
    closeAll();
    if (byItself) checkUpdate(false, false);  // an install that had begun by then goes on: follow it
  };
  body.querySelector("#upGo").onclick = async (e) => {
    const log = document.createElement("pre");
    log.className = "joblog"; body.append(log);
    const finish = beginWork(log, "Starting update", [e.target], "Update started.");
    try { await api("/api/update", { method: "POST", body: { apply: true } }); } catch (err) { e.target.disabled = false; showJobError(log, err.message); return; } finally { finish(); }
    showUpdating();
  };
}
/* Settings: get decompdecomp from a branch, or from releases again (updates.switch_to). It installs and restarts
   like an update, and updates follow the new source from then on. */
function switchSource(channel, branch) {
  if (channel === "branch" && !branch) return toast("Type the branch's name first.", "err");
  const what = channel === "branch" ? `the <b>${esc(branch)}</b> branch` : "releases";
  const body = dialog("Switch where decompdecomp comes from", `<p>decompdecomp installs the newest from ${what}, restarts by itself, and
    takes its updates from there from now on. Helper agents pause for a moment and carry on.</p>
    ${channel === "branch" ? `<p class="muted small">A branch can break. The sidebar shows its name while you use it, and Report a problem says so.</p>` : ""}
    <div class="row"><button class="primary" id="srcGo" type="button">Switch</button><button class="ghost" id="srcCancel" type="button">Cancel</button></div>`);
  body.querySelector("#srcCancel").onclick = closeAll;
  body.querySelector("#srcGo").onclick = async (e) => {
    e.target.disabled = true;
    try { await api("/api/update", { method: "POST", body: { channel, branch } }); } catch (err) { e.target.disabled = false; return toast(esc(err.message), "err"); }
    showUpdating();
  };
}
async function showUpdating() {
  if (S.updating) return;
  S.updating = true;
  const was = { version: S.st ? S.st.version : "", build: S.st ? S.st.build || "" : "" };
  dialog("Updating decompdecomp", `<p id="upStep">Installing the update…</p><pre class="joblog tall" id="upLog"></pre>
    <p class="muted small">This tab reloads by itself once the new version is running.</p>`);
  const log = $("upLog");
  const finish = beginWork(log, "Updating decompdecomp", [], "Update installed. Reloading the app.");
  let away = 0;
  try {
    for (;;) {
      await sleep(1000);
      let u = null;
      try { u = await api("/api/update"); away = 0; } catch { away++; }
      const job = (u && u.job) || {};
      if (u && $("upLog")) { $("upLog").textContent = (job.log || []).join("\n"); $("upLog").scrollTop = $("upLog").scrollHeight; }
      if (job.state === "error") {
        S.updating = false;
        showJobError(log, `The update didn't go through: ${job.error}`);
        if ($("upStep")) $("upStep").textContent = `The update didn't go through: ${job.error}`;
        return;
      }
      if (job.state === "restarting" && $("upStep")) $("upStep").textContent = "Restarting…";
      try {
        const h = await (await fetch("/health", { cache: "no-store" })).json();
        if (h.version !== was.version || (h.build || "") !== was.build) { finish(); location.reload(); return; }
      } catch { /* not back yet */ }
      if (away > 180) {
        S.updating = false;
        showJobError(log, "The update could not finish restarting. Start decompdecomp again.");
        if ($("upStep")) $("upStep").textContent = "decompdecomp didn't come back after the update. Start it again (decompdecomp in your apps, or the decomp command).";
        return;
      }
    }
  } finally { finish(); S.updating = false; }
}
$("navUpdate").onclick = () => (updateInfo && updateInfo.available ? offerUpdate() : checkUpdate(true, true));

$("quitBtn").onclick = () => {
  const body = dialog("Quit decompdecomp?", `<p>Agents that are working stop, and so does everything decompdecomp started. Your work is saved.</p>
    <div class="row"><button class="primary" id="quitGo" type="button">Quit</button><button class="ghost" data-close type="button">Cancel</button></div>`);
  body.querySelector("#quitGo").onclick = async () => {
    await api("/api/quit", { method: "POST" }).catch(() => {});
    closeDialog();
    showStopped();
  };
};

/* The app has quit. The page stops asking it (its polls only filled the window with errors) and says what's left to
   do; the page stays underneath, so nothing still running finds its elements gone (replacing the page did: "null
   is not an object (evaluating 'width')"). */
function showStopped() {
  const newest = setTimeout(() => {}, 0);
  for (let id = 0; id <= newest; id++) { clearTimeout(id); clearInterval(id); }  // timer ids count up: this is every poll
  document.body.insertAdjacentHTML("beforeend", `<div class="stopped" role="alert"><p><b>decompdecomp has stopped.</b> Close this window.</p></div>`);
}

loadNav();
route();
pollEvents();  // where the notification centre's feed starts: nothing from before is news
setTimeout(() => checkUpdate(false, true), 4000);
setInterval(() => checkUpdate(false, true), 10 * 60 * 1000);

/* Manual clients have project-scoped credentials, independent of managed helper processes. */
let manualMcpRead = 0, manualMcpProjectsRead = 0;
async function loadManualMcp() {
  const select = $("mcpProject"), previous = select.value;
  $("mcpRefresh").onclick = loadManualMcp;
  $("mcpCreate").disabled = true;
  select.innerHTML = '<option value="">Loading projects…</option>';
  select.disabled = true;
  const read = ++manualMcpProjectsRead, log = $("mcpLog");
  const done = beginWork(log, 'Loading MCP projects');
  let projects;
  try { projects = await api('/api/projects'); }
  catch (error) {
    if (read === manualMcpProjectsRead) {
      select.innerHTML = '<option value="">Could not load projects — try Refresh</option>';
      showJobError(log, error.message);
    }
    return;
  } finally { done(); }
  if (read !== manualMcpProjectsRead) return;
  select.innerHTML = projects.map(p => `<option value="${esc(p.slug)}">${esc(p.title || p.name || p.slug)}</option>`).join('');
  select.disabled = !projects.length;
  if (!projects.length) select.innerHTML = '<option value="">No open projects</option>';
  select.value = projects.some(p => p.slug === previous) ? previous : projects[0]?.slug || '';
  $("mcpCreate").disabled = !select.value;
  select.onchange = () => { $("mcpCreate").disabled = !select.value; $("mcpConfig").replaceChildren(); refreshManualMcp(); };
  $("mcpCreate").onclick = async () => {
    const slug = select.value, button = $("mcpCreate"), log = $("mcpLog");
    if (!slug || select.disabled) return;
    const finish = beginWork(log, "Creating MCP connection", [], "Connection created.");
    button.disabled = true;
    try {
      const connection = await api("/api/manual-mcp", {method:"POST", body:{action:"create", slug}});
      if (select.value !== slug) return;
      const config = JSON.stringify({mcpServers:{decompdecomp:{type:"http",url:connection.url,headers:{Authorization:`Bearer ${connection.token}`}}}}, null, 2);
      $("mcpConfig").innerHTML = `<h3>Configure your AI tool</h3><ol class="steps"><li>Add a remote MCP server using Streamable HTTP at the URL below.</li><li>Set the Authorization header to the bearer value in this configuration. Some clients use different configuration keys; use their remote MCP settings.</li><li>Connect, then ask the AI to read project_info and follow the server instructions before claiming work.</li></ol><p class="small">This credential can read and change this project's work. Keep it private. It is shown only now; create another connection if you lose it. Connections survive app restarts; if the server port changes, update the URL.</p>${cmdBox(config)}<details><summary>Instructions for your AI tool</summary>${cmdBox(connection.instructions)}</details>`;
      wireCopies($("mcpConfig"));
      await refreshManualMcp();
    } catch(e) { showJobError(log,e.message); }
    finally { finish(); button.disabled = !select.value || select.disabled; }
  };
  await refreshManualMcp();
}
async function refreshManualMcp() {
  const read = ++manualMcpRead, slug = $("mcpProject").value, log = $("mcpLog");
  const finish = beginWork(log, "Reading MCP server information", [], "MCP server information loaded.");
  try {
    const info = await api(`/api/manual-mcp${slug ? `?slug=${encodeURIComponent(slug)}` : ""}`);
    if (read !== manualMcpRead) return;
    const port = new URL(info.url).port;
    disclosureContext('agMcpContext', `${info.connections.length} connection${info.connections.length === 1 ? '' : 's'} · local server`);
    $("mcpStatus").innerHTML = `<p><b>Running locally</b> · ${esc(info.transport)} · Port ${esc(port)}</p>${cmdBox(info.url)}<p class="small muted">Local clients only (127.0.0.1). No public endpoint or OAuth sign-in. Choose a project to see its tools.</p>`;
    wireCopies($("mcpStatus"));
    $("mcpToolCount").textContent = `(${info.tools.length})`;
    $("mcpTools").innerHTML = info.tools.map(t => `<details class="mcp-tool"><summary><code>${esc(t.name)}</code></summary><p>${esc(t.description || "")}</p><details><summary>Input schema</summary><pre class="joblog">${esc(JSON.stringify(t.inputSchema,null,2))}</pre></details></details>`).join("");
    $("mcpConnections").innerHTML = info.connections.length ? info.connections.map(c => `<div class="row mcp-connection"><code class="grow">${esc(c.name)} · ${esc(c.slug)}</code><button class="ghost small-btn" data-revoke-mcp="${c.id}" type="button">Revoke</button></div>`).join("") : `<p class="muted small">No manual connections yet.</p>`;
    $("mcpConnections").querySelectorAll("[data-revoke-mcp]").forEach(button => { button.onclick = async () => {
      button.disabled = true;
      const done = beginWork(log,"Revoking MCP connection",[],"Connection revoked.");
      try {
        await api("/api/manual-mcp",{method:"POST",body:{action:"revoke",id:Number(button.dataset.revokeMcp)}});
        $("mcpConfig").replaceChildren(); await refreshManualMcp();
      } catch(e) { showJobError(log,e.message); button.disabled=false; }
      finally { done(); }
    }; });
  } catch(e) { if(read === manualMcpRead) showJobError(log,e.message); }
  finally { finish(); }
}
