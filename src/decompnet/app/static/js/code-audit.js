/* Saved human code-boundary reviews; a classification never adopts or pauses a function. */
let codeAuditRequest=0, codeAuditPage=0, codeAuditPageSlug=null, codeAuditShowReviewed=false;
const CODE_AUDIT_PAGE_SIZE=50;
function renderCodeAudit(result) {
  codeAuditRequest++;
  const panel=$("codeAuditResult"), slug=S.slug;
  if (codeAuditPageSlug!==slug) { codeAuditPageSlug=slug;codeAuditPage=0;codeAuditShowReviewed=false; }
  if (!result.available && !result.candidates?.length) {panel.replaceChildren();if(result.stale) panel.textContent="The saved audit predates a project layout or ROM change. Run the audit again.";return;}
  const boundaries=result.boundary_candidates || [];
  const boundaryHtml=boundaries.length ? `<h4>Incomplete detected entries (${boundaries.length})</h4>${boundaries.map(r=>`<p><button class="link-btn" data-audit-source="${esc(r.function)}">${esc(r.function)}</button> · ${r.size} bytes · continuation at ROM <code>${hex8(r.continuation_offset)}</code><br>${esc(r.reason)}</p>`).join("")}` : "";
  const candidates=result.candidates || [];
  const eligible=result.paged ? candidates : codeAuditShowReviewed ? candidates : candidates.filter(r=>!["confirmed_code","dismissed"].includes(r.review?.state));
  const count=result.paged ? result.eligible_count : eligible.length;
  const pages=Math.max(1,Math.ceil(count/CODE_AUDIT_PAGE_SIZE));
  codeAuditPage=Math.min(codeAuditPage,pages-1);
  panel.dataset.auditPage=String(codeAuditPage);panel.dataset.auditShowReviewed=String(codeAuditShowReviewed);
  const visible=result.paged ? eligible : eligible.slice(codeAuditPage*CODE_AUDIT_PAGE_SIZE,(codeAuditPage+1)*CODE_AUDIT_PAGE_SIZE);
  const navigation=pages>1 ? `<div class="row"><button type="button" class="ghost small-btn" data-audit-prev ${codeAuditPage===0 ? "disabled" : ""}>Previous</button><span class="small muted" data-audit-page-status>Page ${codeAuditPage+1} of ${pages} · ${count} candidates</span><button type="button" class="ghost small-btn" data-audit-next ${codeAuditPage+1===pages ? "disabled" : ""}>Next</button></div>` : "";
  const states={unreviewed:"Not reviewed",needs_investigation:"Needs investigation",confirmed_code:"Confirmed code",dismissed:"Dismissed"};
  panel.innerHTML=`<div class="coverage-result-heading"><b>${result.candidate_count ?? result.candidates.length} possible code regions</b><span class="small muted">${result.gaps} raw gaps · ${result.interior_regions || 0} interior ranges</span></div><p class="small muted">Closed direct transfers on the caller’s mapping appear first. Expand a candidate to inspect its evidence and save a review.</p>${codeAuditUnmappedHTML(result)}<details class="coverage-help"><summary>Scan scope and limits</summary><p>${esc(result.note)}${result.pointer_probe_limit || result.candidate_limit || result.mapping_limit || result.callback_scan_limit || result.hint_scan_limit ? " Search limits reached; results are incomplete." : ""}</p></details><label class="small"><input type="checkbox" data-audit-show-reviewed ${codeAuditShowReviewed ? "checked" : ""}> Show confirmed and dismissed reviews</label>`+
    boundaryHtml+navigation+visible.map(r=>`<details class="card coverage-candidate" data-audit-row data-state="${esc(r.review?.state || "unreviewed")}"><summary><code>${hex8(r.vram)}</code><span>${esc(r.evidence)}</span><span class="small muted" data-coverage-review-label>${esc(states[r.review?.state || "unreviewed"])}</span></summary><div class="coverage-candidate-body"><p class="muted small">${esc(r.region || "raw gap")}${r.overlapping_function ? ` · overlaps <button class="link-btn" data-audit-source="${esc(r.overlapping_function)}">${esc(r.overlapping_function)}</button>` : ""} · ${r.decoded_instructions} decoded instructions · ${r.direct_flow_closed ? "direct flow closes" : r.flow_closed ? "bounded flow closes with reviewed table edges" : "flow unresolved"}${(r.unresolved_transfers || []).map(t=>" · indirect jump at "+hex8(t.address)+" via register "+t.register).join("")}</p>${r.runtime_scope ? `<p class="small">The caller and body appeared together in ${Number(r.runtime_scope.co_resident_snapshots)} RAM snapshots in overlay ${esc(r.runtime_scope.scope)}. Execution and boundaries still need review.</p>` : ""}${(r.runtime_locations || []).map(location=>location.executed ? `<p class="small">Execution reached <code>${hex8(location.vram)}</code> at retrace ${Number(location.execution_retrace)} with the full body matching.${location.direct_call_site !== undefined ? ` The saved return address points to a direct call at <code>${hex8(location.direct_call_site)}</code> targeting this address; this does not prove that call was the last edge taken.` : ""} Its boundary and classification still need review.</p>` : `<p class="small">The full body appeared at <code>${hex8(location.vram)}</code> in ${Number(location.snapshots)} RAM snapshot(s). Its execution and boundary still need review.</p>`).join("")}<p>${r.incoming.map(i=>`${i.source_kind==="entry" ? esc(i.function)+" at <code>"+hex8(i.address)+"</code>" : `<button class="link-btn" data-audit-source="${esc(i.function)}">${esc(i.function)}</button>`}${i.mapping_relation==="alternative" ? " (different ROM mapping; review placement)" : ""}`).join(", ")}${(r.pointer_references || []).map(p=>` ROM pointer word: <code>${hex8(p.rom_offset)}</code>`).join(", ")}</p>${(r.jump_tables || []).map(t=>`<p class="small">Jump table at <code>${hex8(t.table_address || 0)}</code> · ${t.entry_count || 0} entries · ${esc(t.state)} · ${esc(t.reason)}</p>`).join("")}${(r.callback_consumers || []).map(c=>`<p class="small">${c.state==="cell_load_call" ? "Cell load followed by indirect call" : "Possible callback consumer"}: <button class="link-btn" data-audit-source="${esc(c.function)}">${esc(c.function)}</button> at <code>${hex8(c.address)}</code> · ${c.mapping_verified ? "reviewed mapping" : "mapping hypothesis"}${c.indexed ? " · possible index "+c.possible_index+", stride "+c.stride : ""} · ${esc(c.reason || "")}${(c.evidence_chain || []).map(e=>`<br><code>${hex8(e.address)}</code> → ${esc(e.operation)}`).join("")}</p>`).join("")}<label>Review state <select data-review-state>${Object.entries(states).map(([id,label])=>`<option value="${id}"${(r.review?.state || "unreviewed")===id ? " selected" : ""}>${label}</option>`).join("")}</select></label><label>Evidence / next steps<textarea data-review-notes rows="3" maxlength="4000">${esc(r.review?.notes || "")}</textarea></label><button type="button" class="ghost small-btn" data-review-save="${esc(r.review_id || "")}">Save review</button><p class="muted small">Review only. Confirming does not import code; dismissing does not pause a function.</p></div></details>`).join("");
  if (result.unresolved_callbacks?.length) panel.insertAdjacentHTML("beforeend",`<details><summary>Unlinked indirect calls (${result.unresolved_callbacks.length})</summary><p class="muted small">These chains have no established link to a candidate. Runtime pointer contents and reachability remain unresolved.</p>${result.unresolved_callbacks.map(c=>`<section class="card"><button class="link-btn" data-audit-source="${esc(c.function)}">${esc(c.function)}</button> · <code>${hex8(c.address)}</code>${(c.evidence_chain || []).map(e=>`<p class="small"><code>${hex8(e.address)}</code> → ${esc(e.operation)}</p>`).join("")}</section>`).join("")}</details>`);
  const filter=()=>panel.querySelectorAll("[data-audit-row]").forEach(row=>row.hidden=!panel.querySelector("[data-audit-show-reviewed]").checked && ["confirmed_code","dismissed"].includes(row.dataset.state));
  panel.querySelector("[data-audit-show-reviewed]").onchange=()=>{codeAuditShowReviewed=panel.querySelector("[data-audit-show-reviewed]").checked;codeAuditPage=0;if(result.paged) fetchCodeAuditPage(slug);else renderCodeAudit(result);};filter();
  if (pages>1) {
    panel.querySelector("[data-audit-prev]").onclick=()=>{if(codeAuditPage>0){codeAuditPage--;if(result.paged) fetchCodeAuditPage(slug);else renderCodeAudit(result);}};
    panel.querySelector("[data-audit-next]").onclick=()=>{if(codeAuditPage+1<pages){codeAuditPage++;if(result.paged) fetchCodeAuditPage(slug);else renderCodeAudit(result);}};
  }
  panel.querySelectorAll("[data-audit-source]").forEach(b=>b.onclick=()=>openFn(b.dataset.auditSource));
  panel.querySelectorAll("[data-review-save]").forEach(button=>button.onclick=async()=>{
    const row=button.closest("[data-audit-row]");button.disabled=true;
    const controls=[...row.querySelectorAll("select,textarea")];controls.forEach(c=>c.disabled=true);
    try {
      const updated=await api("/api/code-audit-review",{method:"POST",body:{slug,review_id:button.dataset.reviewSave,state:row.querySelector("[data-review-state]").value,notes:row.querySelector("[data-review-notes]").value,compact:true}});
      if (S.slug===slug) {
        codeAuditRequest++;
        const saved=updated.candidate || updated.candidates?.find(r=>r.review_id===button.dataset.reviewSave);
        if (saved) { const current=candidates.find(r=>r.review_id===saved.review_id);if(current)current.review=saved.review;row.dataset.state=saved.review.state; row.querySelector("[data-coverage-review-label]").textContent=states[saved.review.state] || saved.review.state; }
        filter();toast("Review saved.");if(result.paged) fetchCodeAuditPage(slug);
      }
    } catch(e) {toast(esc(e.message),"err");} finally {button.disabled=false;controls.forEach(c=>c.disabled=false);}
  });
}

function fetchCodeAuditPage(slug) {
  const request=++codeAuditRequest;
  const panel=$("codeAuditResult"),controls=[...panel.querySelectorAll("[data-audit-prev], [data-audit-next], [data-audit-show-reviewed]")];
  const disabled=controls.map(control=>control.disabled),status=panel.querySelector("[data-audit-page-status]");
  const previousStatus=status?.textContent;controls.forEach(control=>control.disabled=true);if(status) status.textContent="Loading page…";
  api("/api/code-audit-results?slug="+encodeURIComponent(slug)+"&page="+codeAuditPage+"&show_reviewed="+(codeAuditShowReviewed ? "1" : "0")).then(result=>{
    if (S.slug===slug && request===codeAuditRequest) {codeAuditPage=result.page ?? codeAuditPage;renderCodeAudit(result);}
  }).catch(e=>{if(S.slug===slug && request===codeAuditRequest) {codeAuditPage=Number(panel.dataset.auditPage);codeAuditShowReviewed=panel.dataset.auditShowReviewed==="true";const checkbox=panel.querySelector("[data-audit-show-reviewed]");if(checkbox) checkbox.checked=codeAuditShowReviewed;controls.forEach((control,i)=>control.disabled=disabled[i]);if(status) status.textContent=previousStatus;toast(esc(e.message),"err");}});
}

function loadCodeAudit() {
  const panel=$("codeAuditResult"), slug=S.slug;
  if (codeAuditPageSlug!==slug) { codeAuditPageSlug=slug;codeAuditPage=0;codeAuditShowReviewed=false; }
  if (panel.dataset.slug===slug) return;
  const request=++codeAuditRequest;
  panel.dataset.slug=slug;panel.replaceChildren();
  if (!S.ov?.code_audit) return;
  api("/api/code-audit-results?slug="+encodeURIComponent(slug)).then(result=>{
    if (S.slug===slug && request===codeAuditRequest) renderCodeAudit(result);
  }).catch(e=>{if(S.slug===slug){panel.dataset.slug="";toast(esc(e.message),"err");}});
}

// Calls into no loaded segment (arch/mips_gaps.py): code the mapping never placed, with the ROM ranges whose stack
// frames those calls land on under one load base. Evidence for a new segment, never one.
function codeAuditUnmappedHTML(result) {
  if (!result.unmapped_calls) return "";
  const places=result.unmapped_placements || [];
  return `<details class="coverage-help"><summary>${result.unmapped_calls} called address${result.unmapped_calls===1 ? "" : "es"} lie in no loaded segment${places.length ? ` · ${places.length} possible ROM placement${places.length===1 ? "" : "s"}` : ""}</summary><p class="small muted">The game calls these addresses, but no segment loads code there, so the code behind them is missing from the function list. For example: ${(result.unmapped_examples || []).map(a=>`<code>${hex8(a)}</code>`).join(", ")}.</p>${places.map(p=>`<p class="small">ROM <code>${hex8(p.rom_start)}</code>–<code>${hex8(p.rom_end)}</code> loaded at <code>${hex8(p.vram)}</code>: ${p.landed} of ${p.calls} calls it would hold land on stack-frame starts.</p>`).join("")}${result.placement_limit ? '<p class="small muted">Too many stack frames in the raw gaps to place these calls.</p>' : ""}<p class="small muted">Review only: a placement is evidence for a new segment, not one.</p></details>`;
}
