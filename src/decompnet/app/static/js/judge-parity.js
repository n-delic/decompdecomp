/* Rust judge vs the app's judge (app/judge_parity.py): agreement per console, and every disagreement in the side drawer. */
const judgeParityView={sort:{key:'at',descending:true},report:null};
function judgeParityPercent(agreed,compared){return compared ? `${(100*agreed/compared).toLocaleString(undefined,{maximumFractionDigits:2})}%` : '—';}
function renderJudgeParity(data) {
  judgeParityView.report=data;
  const count=Number(data.disagreement_count||0);
  $('judgeParityContext').textContent=data.compared ? `— ${judgeParityPercent(data.agreed,data.compared)} agree · ${Number(data.compared).toLocaleString()} compared` : '— Nothing compared yet';
  if(!data.compared){$('judgeParityStats').innerHTML='<p class="small muted">No comparisons yet. They are recorded while the Deep Permuter runs with the Rust judge.</p>';return;}
  const rows=data.consoles.map(c=>`<tr><td>${esc(c.platform)}</td><td>${Number(c.compared).toLocaleString()}</td><td>${judgeParityPercent(c.agreed,c.compared)}</td><td>${Number(c.compared-c.agreed).toLocaleString()}</td></tr>`).join('');
  $('judgeParityStats').innerHTML=`<table class="small"><thead><tr><th scope="col">Console</th><th scope="col">Compared</th><th scope="col">Agree</th><th scope="col">Disagree</th></tr></thead><tbody>${rows}</tbody></table>
    <p class="small">${count ? `<button type="button" class="ghost small-btn" id="judgeParityOpen" title="List every disagreement">${count.toLocaleString()} disagreement${count===1?'':'s'}</button>` : 'No disagreements.'}</p>`;
  if(count)$('judgeParityOpen').onclick=openJudgeParity;
}
async function loadJudgeParity(){renderJudgeParity(await api('/api/judge-parity'));}
const judgeParityScore=score=>score==null ? 'did not compile' : score===0 ? 'match' : String(score);
function judgeParityDrawer() {
  const data=judgeParityView.report||{disagreements:[]};
  const columns=[['at','When'],['platform','Console'],['project','Project'],['function','Function'],['native','Rust judge'],['app','App judge'],['origin','Where']];
  const rows=crossSortedRows(data.disagreements,judgeParityView.sort);
  const body=rows.map(r=>{const i=data.disagreements.indexOf(r);return `<tr><td>${esc(new Date(r.at*1000).toLocaleString())}</td><td>${esc(r.platform||'')}</td><td>${esc(r.project||'')}</td><td><button type="button" class="fn" data-parity-open="${i}">${esc(r.function||'')}</button></td><td>${esc(judgeParityScore(r.native))}</td><td>${esc(judgeParityScore(r.app))}</td><td>${esc(r.origin||'')}</td></tr>${r.source ? `<tr><td colspan="7"><details><summary class="small">Candidate C</summary><pre class="small">${esc(r.source)}</pre></details></td></tr>` : ''}`;}).join('');
  const more=data.disagreement_count>data.disagreements.length ? `<p class="small muted">Showing the latest ${data.disagreements.length.toLocaleString()} of ${Number(data.disagreement_count).toLocaleString()}.</p>` : '';
  return `<p class="small muted">Candidates the two judges scored differently. The app's score was kept; each one is a test case for the Rust judge. Full records: <code>.decomp/judge-parity.jsonl</code> in the data folder.</p>${more}<table class="small"><thead><tr>${crossSortHeads(columns,judgeParityView.sort,'data-parity-sort')}</tr></thead><tbody>${body}</tbody></table>`;
}
function openJudgeParity() {
  dialog('Rust judge disagreements',judgeParityDrawer());
  const box=$('dialogBody');
  box.onclick=event=>{
    const sort=event.target.closest('button[data-parity-sort]');
    if(sort){const key=sort.dataset.paritySort,s=judgeParityView.sort;judgeParityView.sort={key,descending:s.key===key ? !s.descending : key==='at'};box.innerHTML=judgeParityDrawer();return;}
    const open=event.target.closest('button[data-parity-open]');
    if(open){const r=judgeParityView.report.disagreements[Number(open.dataset.parityOpen)];if(r)openNoted(r.project,r.function);}
  };
}
