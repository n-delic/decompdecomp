/* One read at a time, only while visible. Inventory requests never load project overviews. */
let backgroundReading=false, backgroundReady=false, backgroundThreadDetails=[];
// Several row actions can overlap. Share one indicator until the entire batch settles.
const backgroundRequests=new Map();
let backgroundFinish=null;
function beginBackgroundWork(label,controls=[],completed='Activity updated.'){
  const host=$('backgroundWorkStatus'), token=Symbol(label);
  if(!backgroundRequests.size){
    host.textContent='';host.hidden=true;
    showJobError(host,'');
    backgroundFinish=beginWork(host,label,[],completed);
  }
  const disabled=controls.map(control=>control.disabled);
  controls.forEach(control=>{control.disabled=true;});
  backgroundRequests.set(token,label);
  const update=()=>{
    if(host._workStatus?.dataset.state==='error')return;
    const labels=[...backgroundRequests.values()];
    if(host._workStatus)host._workStatus.textContent=labels.length>1 ? `Updating activity · ${labels.length} requests in progress…` : `${labels[0]}…`;
  };
  update();
  let finished=false;
  return ()=>{
    if(finished)return;
    finished=true;backgroundRequests.delete(token);
    controls.forEach((control,index)=>{control.disabled=disabled[index];});
    if(backgroundRequests.size){update();return;}
    const finish=backgroundFinish;backgroundFinish=null;
    finish();
    if(host._workStatus?.dataset.state==='done')host._workStatus.textContent=completed;
  };
}
async function showBackgroundWork(){
  show('backgroundPage');
  backgroundReady=false;
  await readBackgroundWork();
}
function renderBackgroundWork(data){
  if(!backgroundReady){$('backgroundLimit').value=data.worker_setting || 0;$('maintenanceCpuLimit').value=data.maintenance_cpu_percent || 0;}
  $('backgroundCpu').textContent=data.cpu_percent==null ? 'Measuring…' : `${data.cpu_percent.toFixed(1)}%`;
  $('backgroundThreads').textContent=data.threads.length.toLocaleString();
  $('backgroundCount').textContent=`— ${data.items.length} active jobs & services`;
  $('backgroundCpuNote').textContent=data.cpu_note;
  $('backgroundLatency').textContent=(data.slow_operations || []).slice(-20).reverse().map(row=>`${row.kind} ${row.route || ''}: ${row.seconds.toFixed(2)}s`).join(' · ') || 'No slow operations recorded.';
  renderBackgroundRepairs(data.app_repairs || []);
  backgroundThreadDetails=mergeBackgroundActivity(data);
  renderBackgroundActivity();
}
function renderBackgroundRepairs(repairs) {
  $('backgroundRepairs').hidden = !repairs.length;
  const active = repairs.filter(row => ['running', 'stopping'].includes(row.state)).length;
  $('backgroundRepairCount').textContent = active ? `${active} active` : String(repairs.length);
  const list = $('backgroundRepairRows');
  const labels = {running: 'Running', stopping: 'Stopping', done: 'Completed', error: 'Failed', cancelled: 'Cancelled'};
  const content = repairs.map(row => `<div class="row">
    <span class="grow"><b>${esc(row.task)}</b><br><span class="small muted">${esc(labels[row.state] || row.state)} · ${esc(new Date(row.started * 1000).toLocaleString())}</span></span>
    <button class="ghost small-btn" type="button" data-repair-source="${esc(row.source)}">Open conversation</button>
  </div>`).join('');
  if (list._repairContent === content) return;
  list._repairContent = content;
  list.innerHTML = content;
  list.querySelectorAll('[data-repair-source]').forEach(button => {
    button.onclick = () => openAppRepair(button.dataset.repairSource);
  });
}
function mergeBackgroundActivity(data){
  const threads=data.thread_details || data.threads.map(name=>({name,role:'Other',purpose:'Thread details unavailable; update the app.',cpu_state:'unavailable'}));
  const used=new Set(), rows=[];
  for(const item of data.items){
    const associated=threads.filter(t=>t.native_id!=null && (item.thread_ids || []).includes(t.native_id) && !used.has(t.native_id));
    associated.forEach(t=>used.add(t.native_id));
    const complete=associated.length && associated.every(t=>t.cpu_percent!=null);
    rows.push({...item,role:item.title,threads:associated,cpu_percent:complete ? associated.reduce((n,t)=>n+t.cpu_percent,0) : null,
      cpu_state:complete ? 'measured' : associated.some(t=>t.cpu_state==='measuring') ? 'measuring' : 'unavailable'});
  }
  for(const thread of threads){
    if(thread.native_id!=null && used.has(thread.native_id))continue;
    rows.push({title:thread.name,role:thread.role,detail:thread.purpose,threads:[thread],cpu_percent:thread.cpu_percent,cpu_state:thread.cpu_state,state:'thread',stoppable:false,threadOnly:true,project:thread.status?.project||'',status:thread.status||null,where:thread.where||''});
  }
  return rows;
}
function renderBackgroundActivity(){
  const sort=$('backgroundThreadSort').value;
  const rows=[...backgroundThreadDetails].sort((a,b)=>sort==='name' ? a.title.localeCompare(b.title) : sort==='role' ? a.role.localeCompare(b.role) || a.title.localeCompare(b.title) : (b.cpu_percent ?? -1)-(a.cpu_percent ?? -1) || a.title.localeCompare(b.title));
  const grouped=$('backgroundGroupBy').value==='project';
  if(grouped)rows.sort((a,b)=>a.project && b.project ? a.project.localeCompare(b.project) : a.project ? -1 : b.project ? 1 : 0);
  const sections=[];
  rows.forEach((item,index)=>{
    const project=item.project || '';
    let section=sections.at(-1);
    if(!section || (grouped && section.project!==project)){section={project,items:[]};sections.push(section);}
    section.items.push({item,index});
  });
  // What a thread says it is doing (thread_status.py), its counts as a bar, and where a busy one is in the code.
  const threadStatusHtml=item=>{
    const st=item.status; let html='';
    if(st && st.text){
      const counted=st.total ? ` (${Number(st.done||0).toLocaleString()} of ${Number(st.total).toLocaleString()})` : '';
      html+=`<div class="small">${esc(st.text)}${counted}</div>`;
      html+=st.total ? `<div class="workbar counted" role="progressbar" aria-label="${esc(st.text)}" aria-valuemin="0" aria-valuemax="${Number(st.total)}" aria-valuenow="${Number(st.done||0)}" style="--work-progress:${Math.min(100,100*Number(st.done||0)/Number(st.total)).toFixed(1)}%"><i></i></div>` : '';
    }
    if(item.where) html+=`<div class="small muted mono">Now in ${esc(item.where)}</div>`;
    return html;
  };
  const renderRow=(item,index)=>`<tr><td><b>${esc(item.title)}</b></td><td>${item.threadOnly ? `<b>${esc(item.role)}</b>` : ''}<div class="small muted">${esc(item.detail)}</div>${threadStatusHtml(item)}${item.kind === "startup" && ["running","stopping"].includes(item.state) ? '<div class="workbar" role="progressbar" aria-label="Startup task"><i></i></div>' : ""}${item.threads.map(t=>`<div class="small mono">${item.threadOnly ? '' : esc(t.name)+' · '}ID ${esc(String(t.native_id ?? 'unavailable'))}</div>${!item.threadOnly && t.purpose ? `<div class="small muted">${esc(t.purpose)}</div>` : ''}`).join('')}</td><td>${item.project ? `<a href="#/p/${encodeURIComponent(item.project)}/settings">${esc(item.project)}</a>` : 'App'}</td><td>${esc(item.state)}</td><td class="thread-cpu">${item.cpu_percent!=null ? `${item.cpu_percent.toFixed(1)}%` : item.cpu_state==='measuring' ? 'Measuring…' : 'Unavailable'}${!item.threadOnly && item.threads.length ? '<div class="small muted">Listed threads</div>' : ''}</td><td>${item.stoppable ? `<button class="ghost small-btn" type="button" data-stop-background="${index}"${['stopping','pausing'].includes(item.state) ? ' disabled' : ''}>${item.kind==='autosave' ? (item.state==='paused' ? 'Resume' : item.state==='pausing' ? 'Pausing…' : 'Pause') : item.state==='stopping' ? 'Stopping…' : 'Stop'}</button>` : item.threadOnly ? '<span class="small muted">Read only</span>' : (item.project ? `<a class="small" href="#/p/${encodeURIComponent(item.project)}/settings">Project controls</a>` : '<span class="small muted">Read only</span>')}</td></tr>`;
  const body=sections.map(section=>`<tbody>${grouped ? `<tr><th scope="rowgroup" colspan="6">${section.project ? `<a href="#/p/${encodeURIComponent(section.project)}/settings">${esc(section.project)}</a>` : 'App'} <span class="small muted">· ${section.items.length} ${section.items.length===1 ? 'item' : 'items'}</span></th></tr>` : ''}${section.items.map(({item,index})=>renderRow(item,index)).join('')}</tbody>`).join('');
  $('backgroundRows').innerHTML=rows.length ? `<div class="background-table"><table><thead><tr><th>Work / thread</th><th>Purpose &amp; threads</th><th>Project</th><th>Status</th><th>CPU</th><th>Action</th></tr></thead>${body}</table></div>` : '<p class="muted">No background work or Python-managed threads are visible.</p>';
  $('backgroundRows').querySelectorAll('[data-stop-background]').forEach(button=>{
    button.onclick=async()=>{
      const item=rows[Number(button.dataset.stopBackground)], label=button.textContent;button.disabled=true;
      const resume=item.kind==='autosave' && item.state==='paused';
      button.textContent=item.kind==='autosave' ? (resume ? 'Resuming…' : 'Pausing…') : 'Stopping…';
      const finish=beginBackgroundWork(resume ? 'Resuming autosave' : item.kind==='autosave' ? 'Pausing autosave' : 'Requesting stop',[],resume ? 'Autosave resumed.' : item.kind==='autosave' ? 'Pause requested; the current operation stops at a safe checkpoint.' : 'Stop requested. Saved work is kept.');
      try{await api('/api/background-work',{method:'POST',body:{kind:item.kind,key:item.key,action:resume ? 'resume' : 'stop'}});await readBackgroundWork();}
      catch(error){showJobError($('backgroundWorkStatus'),error.message);button.disabled=false;button.textContent=label;}
      finally{finish();}
    };
  });
}

async function readBackgroundWork(){
  if(backgroundReading || $('backgroundPage').hidden || document.hidden)return;
  backgroundReading=true;
  const finish=backgroundReady ? ()=>{} : beginBackgroundWork('Reading background work',[],'Activity refreshed.');
  try{
    const data=await api('/api/background-work');
    if(!$('backgroundPage').hidden){renderBackgroundWork(data);backgroundReady=true;}
  }catch(error){showJobError($('backgroundWorkStatus'),error.message);}
  finally{backgroundReading=false;finish();}
}
$('backgroundRefresh').onclick=readBackgroundWork;
$('backgroundLimitSave').onclick=async()=>{
  const value=Number($('backgroundLimit').value);
  if(!Number.isInteger(value) || value<0){showJobError($('backgroundWorkStatus'),'Enter a whole number of threads, or 0 for automatic.');return;}
  const finish=beginBackgroundWork('Updating background limit',[$('backgroundLimitSave')],'Thread default saved; new task groups use this limit.');
  try{await api('/api/settings',{method:'POST',body:{worker_threads:value}});await readBackgroundWork();}
  catch(error){showJobError($('backgroundWorkStatus'),error.message);}
  finally{finish();}
};
setInterval(readBackgroundWork,3000);

$('backgroundThreadSort').onchange=renderBackgroundActivity;
$('backgroundGroupBy').onchange=renderBackgroundActivity;

$('maintenanceCpuSave').onclick=async()=>{
  const value=Number($('maintenanceCpuLimit').value);
  if(!Number.isInteger(value) || value<0 || value>100){showJobError($('backgroundWorkStatus'),'Enter a whole CPU percentage from 1 to 100, or 0 for unlimited.');return;}
  const finish=beginBackgroundWork('Updating maintenance CPU limit',[$('maintenanceCpuSave')],'CPU limit saved; running maintenance uses it at its next safe checkpoint.');
  try{await api('/api/settings',{method:'POST',body:{maintenance_cpu_percent:value}});await readBackgroundWork();}
  catch(error){showJobError($('backgroundWorkStatus'),error.message);}
  finally{finish();}
};
