"use strict";  // each script is strict on its own (see base.js)
/* Jobs the project's panels start: repository sync, local source preparation's reviews and queues, and accepting or
   dismissing every waiting suggestion. Split from steering.js; loaded after deep-sweep.js. */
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
