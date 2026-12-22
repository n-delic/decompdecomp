"use strict";  // each script is strict on its own (see base.js)
/* The project's Settings view. Split from steering.js; loaded after project-export.js. */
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
    return `<article class="blocker-review-card"><header><h3 class="mono">${esc(item.function)}</h3><span class="blocker-state">${state}</span></header><div class="blocker-facts"><span><b>${item.no_compile_releases}</b> ${item.no_compile_releases===1 ? 'report' : 'reports'} without a compile</span>${item.score!=null ? `<span>Saved score <b>${esc(item.score)}</b></span>` : ''}</div><p class="blocker-guidance">${guidance}</p>${!item.historical && changed.length ? `<p class="small muted">Changed: ${esc(changed.join(', '))}.</p>` : ''}<details class="blocker-evidence"><summary>Read agent notes <span class="muted">(${releases.length})</span></summary><ol>${releases.map(r=>`<li><header><b>${esc(r.agent)}</b>${r.at ? `<time datetime="${esc(new Date(r.at*1000).toISOString())}">${esc(new Date(r.at*1000).toLocaleString())}</time>` : ''}</header><span class="small muted">${r.compiled ? 'Compiled during this turn' : 'No compile during this turn'}</span><p>${esc(r.notes)}</p></li>`).join('')}</ol></details><footer><button type="button" class="primary small-btn" aria-label="Open ${esc(item.function)}" data-blocker-function="${esc(item.function)}">Open function <span aria-hidden="true">↗</span></button><button type="button" class="ghost small-btn" title="Hide this report; matching status and paused work stay unchanged" aria-label="Dismiss the report for ${esc(item.function)}" data-dismiss-blocker="${esc(item.function)}">Dismiss</button></footer></article>`;
  }).join('');
}
let blockerReviewRequest=0, blockerLoadedAt=0, blockerDismissing=null;
async function loadBlockerReviews() {
  const slug=S.slug, gen=S.gen, request=++blockerReviewRequest;
  if (!slug) return;
  const items=$("agentBlockerItems");
  if(items.dataset.slug!==slug){items.dataset.slug=slug;items.innerHTML='<p class="small muted">Loading reports…</p>';$("agentBlockerContext").textContent='— Loading';$("agentBlockerDismissAll").hidden=true;}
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
    blockerLoadedAt=result.loaded_at;
    $("agentBlockerDismissAll").hidden=!result.items.length && !result.more;
    $("agentBlockerDismissAll").disabled=blockerDismissing===slug;
  }catch(error){if(S.slug===slug && S.gen===gen && request===blockerReviewRequest){$("agentBlockerContext").textContent='— Could not load';showJobError(work,error.message);}}
  finally{finish();if(request===blockerReviewRequest){refresh.disabled=false;refresh.textContent='↻ Refresh';refresh.removeAttribute("aria-busy");}}
}
$("agentBlockerRefresh").onclick=event=>{event.preventDefault();event.stopPropagation();loadBlockerReviews();};
async function dismissBlockers(button, name) {
  const slug=S.slug, gen=S.gen, work=$("agentBlockerWork"), label=button.textContent;
  if(button.disabled || blockerDismissing===slug)return;
  blockerDismissing=slug;
  button.innerHTML='<span class="spin-dot" aria-hidden="true"></span> Dismissing…';
  button.setAttribute("aria-busy","true");
  const finish=beginWork(work,name===null ? 'Dismissing all reports' : 'Dismissing report',[button],'');
  const status=$("agentBlockerStatus");status.hidden=true;
  try{
    const result=await api('/api/agent-review',{method:'POST',body:{slug,before:blockerLoadedAt,...(name===null ? {all:true} : {function:name})}});
    blockerDismissing=null;
    if(S.slug!==slug || S.gen!==gen)return;
    await loadBlockerReviews();
    if(S.slug===slug && S.gen===gen){status.textContent=`Dismissed ${result.dismissed} ${result.dismissed===1 ? 'report' : 'reports'}. Function status and paused work are unchanged.`;status.hidden=false;}
  }catch(error){if(S.slug===slug && S.gen===gen)showJobError(work,error.message);}
  finally{if(blockerDismissing===slug)blockerDismissing=null;finish();button.textContent=label;button.removeAttribute("aria-busy");}
}
$("agentBlockerDismissAll").onclick=()=>dismissBlockers($("agentBlockerDismissAll"),null);
$("agentBlockerItems").onclick=async event=>{
  const link=event.target.closest('[data-blocker-function]');
  if(link){openFn(link.dataset.blockerFunction);return;}
  const button=event.target.closest('[data-dismiss-blocker]');
  if(button)await dismissBlockers(button,button.dataset.dismissBlocker);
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
