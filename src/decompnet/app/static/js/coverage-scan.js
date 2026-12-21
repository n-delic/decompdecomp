"use strict";  // each script is strict on its own (see base.js)
/* The project page after a reconnect, and its code coverage and missed-function scans. Split from project.js; loaded after public-decomps.js. */
// A failed initial load has no polling timer yet. Resume it when the host returns,
// while leaving any open editor and its unsent changes alone after a successful load.
window.addEventListener('decomp-reconnected', () => {
  if (!S.slug || $("project").hidden) return;
  if (!$("projectRetry").hidden) openProject(S.slug, S.tab);
  else if (S.ov) poll();
});

// Completion runs the bounded CPU audit once per layout revision in this page.
// Failures remain visible and require an explicit retry, never a polling loop.
const completionAuditAttempts=new Set();
const coverageAuditSessions=new Map();
let coverageAuditSlug=null;
// The function list's completeness from the last scan (app/code_coverage.py verdict): whether a progress percentage
// over it means anything. Scans recorded before the verdict existed have none until they run again.
function completenessLine(v) {
  if (!v) return "";
  const label={complete:"The function list looks complete",doubtful:"The function list may be missing code",incomplete:"The function list is missing code"}[v.state];
  const why=v.reasons.length ? `: ${v.reasons.join("; ")}.` : `: detected functions cover ${(v.share*100).toFixed(0)}% of the code found, with no called or frame-shaped code outside them.`;
  return `<p class="${v.state==="complete" ? "" : "coverage-warning"}"><b>${esc(label)}</b>${esc(why)}${v.state==="complete" ? "" : " Progress over this list overstates how much of the game is done."}</p>`;
}
function renderCodeCoverage(ov) {
  const c=ov.code_coverage, panel=$("codeCoveragePanel"), box=$("codeCoverageSummary");
  panel.hidden=!c;
  if (!c) return;
  const sameAudit=coverageAuditSlug===ov.slug;
  $("coverageAuditLog").hidden=!sameAudit;
  if (!sameAudit) { $("coverageAuditStatus").textContent=""; $("coverageAuditStatus").hidden=true; }
  const states={required:"Ready for a first scan",needs_review:"Findings need your review",no_pending_findings:"No pending findings",unsupported:"Scan unavailable for this project format"};
  const entries=c.incomplete_entries || [], candidates=c.unresolved_candidates || 0;
  $("boundaryReviewBtn").hidden=!c.supported;
  $("coverageReviewContext").textContent=states[c.audit_state] || "Coverage not established";
  const guidance=!c.supported ? "You can inspect incomplete functions below. Raw-region scanning is not supported for this project format yet."
    : c.raw_bytes==null ? "Run a scan to find possible code outside the detected functions."
    : entries.length || candidates ? "Review incomplete functions below, or inspect raw-region candidates and record what you find."
    : "No unresolved findings in this bounded scan. This is not a whole-game coverage guarantee.";
  setHtml(box, `<section class="coverage-verdict"><h3>${esc(states[c.audit_state] || "Coverage not established")}</h3><p>${esc(guidance)}</p>${completenessLine(c.completeness)}${c.audit_stale ? '<p class="coverage-warning">The saved scan predates layout changes. Scan again for current findings.</p>' : ""}${c.search_limited ? '<p class="coverage-warning">Search limits were reached. Some regions remain unchecked.</p>' : ""}</section><div class="coverage-counts"><div><b>${entries.length}</b><span>Incomplete functions</span></div><div><b>${candidates}</b><span>Unresolved candidates</span></div><div><b>${c.raw_bytes==null ? "—" : bytes((c.raw_bytes || 0)+(c.interior_bytes || 0))}</b><span>Unclassified bytes · not all code</span></div></div>${c.classified_noncode?.n ? `<p class="small muted">${c.classified_noncode.n} reviewed padding/data entries (${bytes(c.classified_noncode.bytes)}) are excluded from detected-code totals; they are not matches.</p>` : ""}${c.reviewed_entries ? `<p class="small muted">${c.reviewed_entries} suspicious entries explicitly kept for agent work.</p>` : ""}${entries.length ? `<details class="coverage-boundaries"><summary>Incomplete functions <span class="muted">(${entries.length})</span></summary><p class="small muted">Inspect the function and its reachable paths. Extend its boundary only when you have evidence for the additional bytes.</p><ul>${entries.map(r=>`<li><header><button class="link-btn mono" data-coverage-function="${esc(r.function)}">${esc(r.function)}</button><span class="small muted">${r.size} bytes · saved as ${esc(r.stored_status)}</span></header><p>${esc(r.reason)}</p><button class="ghost small-btn" data-recover-function="${esc(r.function)}" data-recover-start="${r.vram}" data-recover-size="${r.size}">Review boundary extension</button></li>`).join("")}</ul></details>` : ""}`);
  box.querySelectorAll("[data-coverage-function]").forEach(b=>b.onclick=()=>openFn(b.dataset.coverageFunction));
  box.querySelectorAll("[data-recover-function]").forEach(b=>b.onclick=()=>reviewCodeExtension(b.dataset.recoverFunction,Number(b.dataset.recoverStart),Number(b.dataset.recoverSize)));
  const button=$("coverageAuditBtn");button.hidden=!c.supported;
  button.onclick=()=>runCoverageAudit(true);
  const review=$("coverageReviewBtn"); review.hidden=!c.supported || !candidates;
  review.textContent=`Review ${candidates} candidate${candidates===1 ? "" : "s"}`;
  review.onclick=()=>{ $("codeAuditPanel").open=true; $("codeAuditPanel").scrollIntoView({behavior:"smooth",block:"start"}); };
  const missed=$("missedFunctionsBtn");missed.hidden=!ov.missed_functions;$("missedFunctionsCalledField").hidden=!ov.missed_functions;
  missed.onclick=()=>addMissedFunctions();
  $("donorCodeBtn").hidden=!ov.donor_layout;
  $("donorCodeBtn").onclick=openDonorCode;
  const key=ov.slug+":"+c.audit_revision;
  if (c.completion_audit_required && !coverageAuditSessions.has(ov.slug) && !completionAuditAttempts.has(key)) {
    completionAuditAttempts.add(key);
    void runCoverageAudit();
  }
}
async function discoverCoverageAudit(slug) {
  try {
    const data=await api('/api/code-audit?slug='+encodeURIComponent(slug));
    if (S.slug!==slug) return;
    if (data.job) {
      const session=coverageAuditSessions.get(slug) || {job:data.job.id};
      session.job=data.job.id;coverageAuditSessions.set(slug,session);
      if (session.following) {
        coverageAuditSlug=slug;$("coverageAuditBtn").disabled=true;
        $("coverageAuditStatus").hidden=false;$("coverageAuditStatus").textContent="Coverage scan is running…";
        showCoverageAuditStop(slug,session);
      }
      void followCoverageAudit(slug,session);
    } else if (coverageAuditSessions.get(slug)?.job && !coverageAuditSessions.get(slug)?.following) {
      // The job may have finished while this project was closed; follow it once to receive its result or error.
      void followCoverageAudit(slug,coverageAuditSessions.get(slug));
    }
  } catch(error) {
    if (S.slug===slug) {coverageAuditSlug=slug;const status=$("coverageAuditStatus");status.hidden=false;status.textContent="Could not check for a running coverage scan: "+error.message;}
  }
}
function showCoverageAuditStop(slug,session) {
  const stop=$("coverageAuditStop"), status=$("coverageAuditStatus"), log=$("coverageAuditLog");
  stop.hidden=false;stop.disabled=!!session.stopping;
  stop.onclick=async()=>{
    if (session.stopping) return;
    session.stopping=true;stop.disabled=true;status.textContent="Stopping coverage scan…";
    try {await api('/api/job/cancel',{method:'POST',body:{id:session.job}});}
    catch(error) {
      session.stopping=false;
      if (S.slug===slug && coverageAuditSessions.get(slug)===session) {
        stop.disabled=false;showJobError(log,error.message);status.textContent="Could not stop the scan: "+error.message;
      }
    }
  };
}
async function runCoverageAudit(fullScan=false) {
  const slug=S.slug;
  if (coverageAuditSessions.has(slug)) {
    const current=coverageAuditSessions.get(slug);
    if (!current.following) await followCoverageAudit(slug,current);
    return;
  }
  const session={job:null,following:false};coverageAuditSessions.set(slug,session);
  await followCoverageAudit(slug,session,fullScan);
}
async function followCoverageAudit(slug,session,fullScan=false) {
  if (session.following || S.slug!==slug) return;
  session.following=true;coverageAuditSlug=slug;
  const button=$("coverageAuditBtn"), stop=$("coverageAuditStop"), log=$("coverageAuditLog");
  const status=$("coverageAuditStatus");status.hidden=false;
  status.innerHTML='<span class="spin-dot" aria-hidden="true"></span> Scanning original bytes for possible missing code…';
  const finish=beginWork(log,"Auditing code coverage",[button,$("codeAuditBtn")],"Coverage scan complete.");
  try {
    if (!session.job) {
      const {job}=await api("/api/code-audit",{method:"POST",body:{slug,full_scan:fullScan}});
      session.job=job;
    }
    if (S.slug!==slug) return;
    showCoverageAuditStop(slug,session);
    const result=await followJob(session.job,log,null,()=>S.slug===slug);
    if (S.slug!==slug || !result) return;
    coverageAuditSessions.delete(slug);
    renderCodeAudit(result);
    const limited=result.pointer_probe_limit || result.candidate_limit || result.mapping_limit || result.callback_scan_limit || result.hint_scan_limit;
    status.textContent=limited ? `Scan incomplete: a search limit was reached. ${result.candidates?.length || 0} candidates are available to review.` :
      result.candidates?.length ? `Scan complete. ${result.candidates.length} candidate${result.candidates.length===1 ? "" : "s"} found. Open Raw-region candidates to review the evidence.` : "Scan complete. No raw-region candidates found in this bounded scan.";
    const ov=await api("/api/project?slug="+encodeURIComponent(slug));
    if (S.slug!==slug) return;
    S.ov=ov;renderStats(ov);renderNext(ov);
  } catch(error) {
    const terminal=!!error.job || !session.job;
    if (terminal) coverageAuditSessions.delete(slug);
    if(S.slug===slug) {
      status.textContent=error.job?.state==='cancelled' ? "Coverage scan stopped." : terminal ?
        "Scan failed: "+error.message+". You can try again." :
        "Lost contact with the scan: "+error.message+". Select Scan for missing code to reconnect.";
      showJobError(log,error.message);
    }
  } finally {
    session.following=false;
    if(S.slug===slug) stop.hidden=!coverageAuditSessions.has(slug) || !session.job;
    finish();
  }
}

async function openDonorCode() {
  const slug=S.slug;
  const body=dialog("Review code from imported decomp", `<div data-donor-code>
    <p class="small muted">Compare function bytes from a decomp that uses your exact ROM. Review the results before adding functions.</p>
    <label class="field">Imported decomp <select data-donor disabled></select></label>
    <div class="row"><button class="primary" data-preview disabled>Preview</button>
    <button class="primary" data-apply hidden>Add verified functions</button>
    <button class="ghost" data-stop hidden>Stop</button></div>
    <div data-results aria-live="polite"></div><pre class="joblog" data-log hidden></pre>
  </div>`, "donor-code");
  const pane=body.querySelector("[data-donor-code]");
  const active=()=>S.slug===slug && pane.isConnected && S.dialogKind==="donor-code";
  const select=pane.querySelector("[data-donor]"), preview=pane.querySelector("[data-preview]");
  projectPicker(select, { placeholder: "Search imported decomps…" });
  const add=pane.querySelector("[data-apply]"), stop=pane.querySelector("[data-stop]");
  const results=pane.querySelector("[data-results]"), log=pane.querySelector("[data-log]");
  let report=null;
  select.onchange=()=>{report=null; add.hidden=true; results.textContent="";};
  function show(data) {
    report=data;
    const banks=new Map(data.overlays.map(row=>[row.id,row]));
    const coverage=data.coverage || {};
    const group=(title, rows)=>rows.length ? `<details><summary>${esc(title)} (${rows.length})</summary>
      <ul>${rows.map(row=>`<li><code>${esc(row.name)}</code> · ${esc(banks.get(row.region)?.name || "Raw ROM")}
      · ${hex8(row.vram)} · ${row.size} bytes${row.overlaps.length ? " · overlaps " + esc(row.overlaps.join(", ")) : ""}${row.review_reason ? " · " + esc(row.review_reason) : ""}</li>`).join("")}</ul></details>` : "";
    results.innerHTML=`<p>${data.counts.raw} new raw functions · ${data.counts.overlay} new overlay functions · ${data.counts.review} need review</p>
      ${coverage.unavailable_units || coverage.uncompared_functions || coverage.unlocated_functions ? `<p class="small">Comparison incomplete: ${plural(coverage.unavailable_units || 0,"unit")} unavailable, ${plural(coverage.uncompared_functions || 0,"indexed function")} could not be compared, and ${(coverage.unlocated_functions || 0).toLocaleString()} ${coverage.unlocated_functions === 1 ? "body" : "bodies"} could not be located uniquely.</p>` : ''}
      ${coverage.units_without_indexed_functions ? `<p class="small muted">${plural(coverage.units_without_indexed_functions,"donor unit")} ${coverage.units_without_indexed_functions === 1 ? "has" : "have"} no indexed functions; they may contain data or unfinished analysis.</p>` : ''}
      ${data.counts.overlay ? '<p class="small muted"><label><input type="checkbox" data-include-overlays> Add overlay functions too</label><br>Overlay banks use module-relative addresses. Export keeps the cartridge’s original bytes for these banks.</p>' : ''}
      ${data.overlays.length ? `<details><summary>Verified overlay sections (${data.overlays.length})</summary><ul>${data.overlays.map(bank=>`<li>${esc(bank.name)} · ${bank.size} bytes${bank.compressed?' · Yay0':''}</li>`).join('')}</ul></details>` : ''}
      ${group("New raw functions",data.functions.filter(row=>row.state==="new" && row.region==="raw"))}
      ${group("New overlay functions",data.functions.filter(row=>row.state==="new" && row.region!=="raw"))}
      ${group("Entries needing review",data.functions.filter(row=>row.state==="review"))}`;
    add.hidden=data.counts.raw+data.counts.overlay===0;
    add.disabled=!data.counts.raw;
    const options=results.querySelector("[data-include-overlays]");
    if(options) options.onchange=()=>{add.disabled=!options.checked && !data.counts.raw;};
  }
  async function run(action, existing=null) {
    const finish=beginWork(log,action==="apply" ? "Adding verified functions" : "Verifying donor bytes",[preview,select,add]);
    try {
      const request=existing || await api("/api/donor-code",{method:"POST",body:{slug,action,
        donor:action==="apply"?report?.donor:select.value,token:report?.token,
        include_overlays:results.querySelector("[data-include-overlays]")?.checked===true}});
      if (!active()) return;
      const id=request.job || request.id;
      stop.hidden=false;
      stop.onclick=async()=>{
        stop.disabled=true;
        try {await api("/api/job/cancel",{method:"POST",body:{id}});}
        catch(error){showJobError(log,error.message);stop.disabled=false;}
      };
      const result=await followJob(id,log,null,active);
      if (!active() || !result) return;
      if (request.kind==="donor-code-apply") {
        report=null;
        add.hidden=true;
        results.textContent=`Added ${result.added} functions. Recognized SDK and assembly code is set aside.`;
        await refreshMap(true);
        if (active()) {
          const ov=await api("/api/project?slug="+encodeURIComponent(slug));
          if(active()){S.ov=ov;renderStats(ov);renderNext(ov);}
        }
      } else show(result);
    } catch(error) {if(active())showJobError(log,error.message);}
    finally {stop.hidden=true;stop.disabled=false;finish();
      if(report) add.disabled=!report.counts.raw && !results.querySelector("[data-include-overlays]")?.checked;}
  }
  preview.onclick=()=>run("preview");
  add.onclick=()=>run("apply");
  const finish=beginWork(log,"Finding imports of this ROM");
  try {
    let state=await api("/api/donor-code?slug="+encodeURIComponent(slug));
    if (!active()) return;
    if (state.job) {
      const existing=state.job;
      finish();
      await run(existing.kind==="donor-code-apply" ? "apply" : "preview",existing);
      if (!active()) return;
      state=await api("/api/donor-code?slug="+encodeURIComponent(slug));
    }
    if (!active()) return;
    select.replaceChildren(...(state.donors || []).map(row=>new Option(row.name,row.slug)));
    if (report) select.value=report.donor;
    select.disabled=preview.disabled=!select.options.length;
    if (!select.options.length && !report) results.textContent="Import a public decomp with the same local base ROM first.";
  } catch(error){if(active())showJobError(log,error.message);} finally {finish();}
}

/* The import's search runs as a project job so its panel can reconnect after navigation. */
const missedFunctionSessions=new Map();
async function discoverMissedFunctions(slug) {
  try {
    const data=await api('/api/missed-functions?slug='+encodeURIComponent(slug));
    if (S.slug!==slug) return;
    if (data.job) {
      const session=missedFunctionSessions.get(slug) || {job:data.job.id};
      session.job=data.job.id;missedFunctionSessions.set(slug,session);
      if (session.following) {
        const button=$('missedFunctionsBtn'),log=$('missedFunctionsLog');
        if (!log._workBar) {
          log.hidden=false;log._showJobProgress=true;
          session.reattachFinish=beginWork(log,'Finding missed functions',[button], 'Search complete.');
          session.reattachBar=log._workBar;
        } else button.disabled=true;
        $('missedFunctionsStatus').hidden=false;$('missedFunctionsStatus').textContent='Finding missed functions…';
        showMissedFunctionsStop(slug,session);
      }
      void followMissedFunctions(slug,session);
    } else if (missedFunctionSessions.get(slug)?.job && !missedFunctionSessions.get(slug)?.following) {
      void followMissedFunctions(slug,missedFunctionSessions.get(slug));
    }
  } catch(error) {
    if (S.slug===slug) {const status=$('missedFunctionsStatus');status.hidden=false;status.textContent='Could not check for a running search: '+error.message;}
  }
}
function showMissedFunctionsStop(slug,session) {
  const stop=$('missedFunctionsStop'),status=$('missedFunctionsStatus'),log=$('missedFunctionsLog');
  stop.hidden=false;stop.disabled=!!session.stopping;
  stop.onclick=async()=>{
    if (session.stopping) return;
    session.stopping=true;stop.disabled=true;status.textContent='Stopping the search…';
    try {await api('/api/job/cancel',{method:'POST',body:{id:session.job}});}
    catch(error) {
      session.stopping=false;
      if (S.slug===slug && missedFunctionSessions.get(slug)===session) {
        stop.disabled=false;status.textContent='Could not stop the search: '+error.message;showJobError(log,error.message);
      }
    }
  };
}
async function addMissedFunctions() {
  const slug=S.slug;
  if (missedFunctionSessions.has(slug)) return;
  const session={job:null,following:false};missedFunctionSessions.set(slug,session);
  await followMissedFunctions(slug,session);
}
async function followMissedFunctions(slug,session) {
  if (session.following || S.slug!==slug) return;
  session.following=true;
  const button=$('missedFunctionsBtn'),stop=$('missedFunctionsStop'),log=$('missedFunctionsLog'),status=$('missedFunctionsStatus');
  status.hidden=false;status.textContent='Looking for functions the split left as data…';
  log.hidden=false;log._showJobProgress=true;showJobError(log,'');
  const finish=beginWork(log,'Finding missed functions',[button,$('missedFunctionsCalled')], 'Search complete.');
  const workBar=log._workBar;
  try {
    if (!session.job) {const {job}=await api('/api/missed-functions',{method:'POST',body:{slug,accept_called:$('missedFunctionsCalled').checked}});session.job=job;}
    if (S.slug!==slug) return;
    showMissedFunctionsStop(slug,session);
    const result=await followJob(session.job,log,null,()=>S.slug===slug);
    if (S.slug!==slug || !result) return;
    missedFunctionSessions.delete(slug);
    status.textContent=result.message;
    if (result.added?.length) {
      const ov=await api("/api/project?slug="+encodeURIComponent(slug));
      if (S.slug!==slug) return;
      S.ov=ov;renderStats(ov);renderNext(ov);
    }
  } catch(error) {
    const terminal=!!error.job || !session.job;
    if (terminal) missedFunctionSessions.delete(slug);
    if(S.slug===slug) {
      status.textContent=error.job?.state==='cancelled' ? 'Search stopped.' : terminal ?
        'Search failed: '+error.message+'. You can try again.' :
        'Lost contact with the search: '+error.message+'. Return to this project to reconnect.';
      showJobError(log,error.message);
    }
  } finally {
    session.following=false;
    if(S.slug===slug) stop.hidden=!missedFunctionSessions.has(slug) || !session.job;
    if (S.slug===slug && session.reattachFinish && log._workBar===session.reattachBar) {
      session.reattachFinish();session.reattachFinish=null;
    }
    if (workBar && log._workBar!==workBar) workBar.remove();
    else finish();
  }
}

function reviewCodeExtension(name,start,size) {
  const slug=S.slug;
  const body=dialog("Review original code extent", `<p>Extend <code>${esc(name)}</code> beyond its current ${size} bytes. Inspect every reachable path and the original bytes first. This reopens the candidate; it does not infer a C match.</p><label>Exclusive end address (hex)<input data-reviewed-end value="${hex8(start+size)}"></label><label>Boundary evidence<textarea data-reviewed-reason rows="4"></textarea></label><button class="primary" data-reviewed-apply>Recover reviewed bytes</button><pre class="joblog" data-reviewed-log hidden></pre>`);
  const button=body.querySelector("[data-reviewed-apply]"),log=body.querySelector("[data-reviewed-log]");
  button.onclick=async()=>{
    const text=body.querySelector("[data-reviewed-end]").value.trim(), reason=body.querySelector("[data-reviewed-reason]").value.trim();
    if (!/^(?:0x)?[0-9a-f]+$/i.test(text) || !reason) {showJobError(log,"Supply an exclusive hex end and the boundary evidence.");return;}
    const end=parseInt(text.replace(/^0x/i,""),16);
    if (end<=start+size || end%4 || end>start+0x10000) {showJobError(log,"Use an aligned extension of at most 64 KiB.");return;}
    const finish=beginWork(log,"Recovering reviewed original extent",[button]);
    try {
      const {job}=await api("/api/recover-code",{method:"POST",body:{slug,changes:[{function:name,end,reason}]}});
      await followJob(job,log);
      if (S.slug===slug) {await refreshMap(true);const ov=await api("/api/project?slug="+encodeURIComponent(slug));if(S.slug===slug){S.ov=ov;renderStats(ov);renderNext(ov);}}
    } catch(error) {showJobError(log,error.message);} finally {finish();}
  };
}
