"use strict";  // each script is strict on its own (see base.js)
/* Decompiling together: rooms, in the project header's panel. Split from project.js; loaded right after it. */
/* ------------------------------------------------------------------ team (rooms), in the header's panel */
function paintRoomReconciliation(box, state) {
  const output=box.querySelector('[data-reconcile-results]');
  if(!output || !state)return;
  const members=Object.entries(state.members || {});
  box._reconciliationState=state;
  const order=box._reconcileSort || {key:'client',direction:1};
  const rows=[...(Array.isArray(state.results) ? state.results : Object.values(state.results || {}))].sort((a,b)=>String(a[order.key] || '').localeCompare(String(b[order.key] || ''),undefined,{numeric:true})*order.direction);
  const headings=[['client','Client'],['function','Function'],['status','Outcome']].map(([key,label])=>`<th scope="col" aria-sort="${order.key===key ? order.direction===1 ? 'ascending' : 'descending' : 'none'}"><button class="ghost small-btn" data-reconcile-sort="${key}" type="button">${label}${order.key===key ? order.direction===1 ? ' ↑' : ' ↓' : ''}</button></th>`).join('');
  const labels={waiting:'Waiting for client',running:'Comparing and sending matches',done:'Uploads complete',offline:'Offline — reconnect and run again',update_required:'Update this client to support reconciliation',unresponsive:'Client did not respond — reconnect and run again',interrupted:'Interrupted — run again to resume'};
  output.innerHTML=`<p class="small muted">${members.map(([name,m])=>`${esc(name)}: ${esc(labels[m.status] || m.status)} · ${m.checked || 0} / ${m.total ?? '?'} inventoried · ${m.shared || 0} already on host${m.error ? ' · '+esc(m.error) : ''}`).join('<br>') || 'No room clients have joined yet.'}</p>
    <p><b>${rows.filter(r=>r.status==='applied').length} applied</b> · ${rows.filter(r=>r.status==='not_applied').length} not applied · ${rows.filter(r=>['waiting','queued','verifying'].includes(r.status)).length} waiting</p>
    ${rows.length ? `<div class="project-peer-table"><table><thead><tr>${headings}</tr></thead><tbody>${rows.map(r=>`<tr><td>${esc(r.client)}</td><td class="mono">${r.host_function ? fnLink(r.host_function) : esc(r.function)}</td><td>${esc(({applied:'Applied — host verified',not_applied:'Not applied',waiting:'Waiting for bundle',queued:'Uploaded — queued on host',verifying:'Verifying on host'})[r.status] || r.status)}<br><span class="small muted">${esc(r.reason)}</span></td></tr>`).join('')}</tbody></table></div>` : ''}`;
  output.querySelectorAll('[data-reconcile-sort]').forEach(button=>{button.onclick=()=>{const key=button.dataset.reconcileSort;box._reconcileSort={key,direction:order.key===key ? -order.direction : 1};paintRoomReconciliation(box,box._reconciliationState);};});
}
async function followRoomReconciliation(box, slug, job) {
  const log=box.querySelector('[data-reconcile-log]');
  if(!log || log._jobId===job)return;
  log._jobId=job;log.hidden=false;log._showJobProgress=true;
  const button=box.querySelector('[data-reconcile-room]'),stop=box.querySelector('[data-reconcile-stop]');
  button.disabled=true;stop.hidden=false;
  stop.onclick=async()=>{stop.disabled=true;try{await api('/api/job/cancel',{method:'POST',body:{id:job}});}catch(e){showJobError(log,e.message);}finally{stop.disabled=false;}};
  const done=beginWork(log,'Comparing client matches and verifying missing bundles',[button]);
  const active=()=>log.isConnected && S.slug===slug;
  try {
    const result=await followJob(job,log,(_lines,state)=>{
      if(!active())return;
      if(state.progress)paintRoomReconciliation(box,{members:state.progress.members,results:state.progress.results});
    },active);
    if(active() && result)paintRoomReconciliation(box,result);
  }catch(e){if(active())showJobError(log,e.message);}
  finally{done();if(active()){stop.hidden=true;button.disabled=false;}}
}
async function openRoomMatchReview() {
  const slug=S.slug;
  const box=dialog('Room match verification','<pre class="joblog" hidden></pre>');
  const loaded=beginWork(box.firstElementChild,'Loading pending submissions',[],'');
  let retryResults=[], reviewRows=[];
  const renderResults=()=>{
    for (const row of box.querySelectorAll('[data-room-match-row]')) {
      const result=retryResults.find(r=>r.key ? r.key===row.dataset.roomMatchRow : r.function===row.dataset.function);
      if (!result) continue;
      const status=row.querySelector('[data-room-match-status]');
      status.replaceChildren();
      const label=document.createElement('b');
      label.className=result.matched ? 'ok' : 'muted';
      label.textContent=result.matched ? 'Applied — host verified' : result.rejected ? 'Removed — no compiler profile matched' : 'Not applied — still pending';
      const reason=document.createElement('p');reason.className='small';reason.textContent=result.reason;
      status.append(label,reason);
      if(result.compiler){const compiler=document.createElement('p');compiler.className='mono small muted';compiler.textContent=`${result.compiler.toolchain} ${result.compiler.flags.join(' ')}`;status.append(compiler);}
      const button=row.querySelector('[data-retry-match]');
      button.hidden=!!(result.matched || result.rejected);
    }
  };
  const load=async () => {
    const data=await api('/api/collab/matches?slug='+encodeURIComponent(slug));
    reviewRows=[...data.rows,...reviewRows.filter(r=>!data.rows.some(n=>n.key===r.key) && retryResults.some(result=>result.key===r.key && (result.matched || result.rejected)))];
    box.innerHTML=`<p class="muted small">Client matches count on the host only after its own byte verification. Compiler profiles and private headers travel with new submissions. Older submissions can be recovered using bounded searches of installed host compilers.</p>
      <section data-room-retry-progress class="default-profile-test" role="status" hidden><b data-room-retry-title>Preparing verification…</b><p class="mono small" data-room-retry-function></p><p class="small muted" data-room-retry-detail></p><progress class="deep-sweep-bar" data-room-retry-bar aria-label="Room submissions verified"></progress></section>
      ${!data.guest ? `<section><p>Compare every client’s local matches with the host and resend missing source, headers and compiler settings for byte verification. Clients need the updated app.</p><div class="row"><button class="primary" data-reconcile-room type="button">Reconcile room matches</button><button class="ghost" data-reconcile-stop type="button" hidden>Stop</button></div><div data-reconcile-results aria-live="polite"></div><pre class="joblog" data-reconcile-log hidden></pre></section>` : ''}
      ${reviewRows.length ? `<div class="row"><button class="primary" type="button" data-retry-all-matches>Retry all · ${data.rows.length}</button></div><div class="project-peer-table"><table><thead><tr><th>Function</th><th>Agent</th><th>Status</th><th></th></tr></thead><tbody>${reviewRows.map(r=>`<tr data-room-match-row="${esc(r.key)}" data-function="${esc(r.function)}"><td class="mono">${esc(r.function)}</td><td>${esc(r.agent)}</td><td data-room-match-status aria-live="polite">${esc(r.reason)}</td><td><button class="ghost small-btn" data-retry-match="${esc(r.key)}">Retry</button></td></tr>`).join('')}</tbody></table></div>` : '<p>No pending submissions.</p>'}
      <div class="row"><button class="ghost" data-refresh-matches>Refresh</button>${!data.guest ? '<button class="ghost" data-recover-matches>Recover older submissions</button>' : ''}</div><pre class="joblog" id="roomMatchLog" hidden></pre>`;
    renderResults();
    if(!data.guest){
      paintRoomReconciliation(box,data.reconciliation);
      const reconcile=box.querySelector('[data-reconcile-room]');
      reconcile.onclick=async()=>{
        reconcile.disabled=true;
        const log=box.querySelector('[data-reconcile-log]');log.hidden=false;
        const done=beginWork(log,'Requesting inventories from room clients',[reconcile]);
        try{const {job}=await api('/api/collab/matches',{method:'POST',body:{slug,reconcile:true}});done();await followRoomReconciliation(box,slug,job);}
        catch(e){showJobError(log,e.message);}finally{done();reconcile.disabled=false;}
      };
      if(data.reconcile_job)followRoomReconciliation(box,slug,data.reconcile_job);
    }
    let retrying=false;
    const run=async (payload,button)=>{
      if(retrying)return;
      retrying=true;retryResults=[];renderResults();
      const log=box.querySelector('#roomMatchLog');log.hidden=false;log._showJobProgress=true;
      const section=box.querySelector('[data-room-retry-progress]');section.hidden=false;
      const started=Date.now();let progress={phase:'Starting verification job',finished:0,total:payload.all ? data.rows.length : payload.key ? 1 : 0};
      const paint=()=>{
        box.querySelector('[data-room-retry-title]').textContent=progress.phase || 'Verifying saved match';
        box.querySelector('[data-room-retry-function]').textContent=progress.function || '';
        const profile=progress.toolchain ? `${progress.profile_source ? progress.profile_source+' · ' : ''}${progress.toolchain} ${(progress.flags || []).join(' ')}` : '';
        box.querySelector('[data-room-retry-detail]').textContent=[progress.total ? `${progress.finished || 0} / ${progress.total} submissions checked` : 'Preparing submission queue',progress.profile_total ? `Compiler profile ${progress.profile_index} / ${progress.profile_total}` : '',profile,`${Math.floor((Date.now()-started)/1000)}s elapsed`].filter(Boolean).join(' · ');
        if(progress.results){retryResults=progress.results;renderResults();}
        const bar=box.querySelector('[data-room-retry-bar]');
        if(progress.total){bar.max=progress.total;bar.value=progress.finished || 0;}else{bar.removeAttribute('value');}
      };
      paint();const timer=setInterval(paint,1000);
      const original=button.innerHTML;
      const done=beginWork(log,'Verifying saved room matches',[...box.querySelectorAll('button')]);
      button.innerHTML='<span class="spin-dot" aria-hidden="true"></span> Retrying…';
      button.setAttribute('aria-busy','true');
      try { const {job}=await api('/api/collab/matches',{method:'POST',body:{slug,...payload}}); const result=await followJob(job,log,(_lines,state)=>{if(state.progress){progress=state.progress;paint();}});if(result?.results)retryResults=result.results;await load(); }
      catch(error){progress={...progress,phase:'Verification stopped — see the error below'};paint();showJobError(log,error.message);}finally{clearInterval(timer);done();button.innerHTML=original;button.removeAttribute('aria-busy');retrying=false;}
    };
    box.querySelectorAll('[data-retry-match]').forEach(b=>{b.onclick=()=>run({key:b.dataset.retryMatch},b);});
    const retryAll=box.querySelector('[data-retry-all-matches]');
    if(retryAll)retryAll.onclick=()=>run({all:true},retryAll);
    box.querySelector('[data-refresh-matches]').onclick=()=>load().catch(e=>toast(e.message));
    if(box.querySelector('[data-recover-matches]'))box.querySelector('[data-recover-matches]').onclick=(event)=>run({recover:true},event.currentTarget);
  };
  try{await load();}catch(error){box.textContent=error.message;}finally{loaded();}
}
function wireRoomMatchReview(box) {
  const button=box.querySelector('[data-room-matches]');
  if(button)button.onclick=openRoomMatchReview;
}

function teamJoinHtml() {
  return `<div class="note"><h3>Join an existing room</h3>
    <p class="muted small">Have an invite link or a public room address? Join someone else's room using your own copy of the game. Your existing projects stay in the sidebar.</p>
    <button class="ghost" type="button" data-team-join>Join room…</button></div>`;
}
function wireTeamJoin(box) {
  const button = box.querySelector('[data-team-join]');
  if (button) button.onclick = () => openJoin(S.slug);
}

async function renderTeam(box) {
  clearInterval(teamTimer);
  if (!S.ov) return;
  const room = S.ov.room;
  if (room && room.role === "guest") {
    renderGuest(box, room);
    teamTimer = setInterval(() => { if (!teamOpen()) clearInterval(teamTimer); else if (S.ov.room) renderGuest(box, S.ov.room); }, TEAM_GUEST_EVERY_MS);
    return;
  }
  if (S.ov.kind === "fork" && !S.ov.ready) {
    box.innerHTML = `${teamJoinHtml()}<p class="muted">Set the project up first (Overview): then friends who own the game can join it from their own decompdecomp.</p>`;
    wireTeamJoin(box);
    return;
  }
  const info = await api(`/api/collab?slug=${S.slug}`).catch((e) => {
    if (teamOpen()) {
      setHtml(box, `${teamJoinHtml()}<p class="bad">${esc(e.message)}</p>`);
      wireTeamJoin(box);
    }
    return null;
  });
  if (!info || !teamOpen()) return;
  // The overview can be older than the room (joined after it loaded): trust the server's answer, so a guest
  // always sees Leave room instead of the host's Start sharing.
  if (info.room && info.room.role === "guest") {
    S.ov.room = info.room;
    return renderTeam(box);
  }
  renderHost(box, info);
  teamTimer = setInterval(async () => {
    if (!teamOpen()) { clearInterval(teamTimer); return; }
    if (globalThis.document?.hidden) return;  // nobody is looking; the next tick after showing it refreshes
    if (box._editingAddress || box._working || box._hostActionError) return;
    const revision=box._hostActionRevision || 0;
    if (box.contains(document.activeElement) && document.activeElement.matches("input")) return;  // typing
    const inf = await api(`/api/collab?slug=${S.slug}`).catch(() => null);
    if (revision!==(box._hostActionRevision || 0)) return;
    if (inf && (inf.sharing || inf.restoring || inf.restore_error || info.restoring) && teamOpen()) renderHost(box, inf);
  }, TEAM_HOST_EVERY_MS);
}

// Per-function permuter identities can number in the thousands; the room needs a count.
function roomAgentSummary(agents = []) {
  const names = [...new Set(agents || [])];
  const permuters = names.filter(name => /^@?permuter-\d+$/.test(name));
  const others = names.filter(name => !/^@?permuter-\d+$/.test(name));
  return [others.join(', '), permuters.length ? `${permuters.length.toLocaleString()} ${permuters.length === 1 ? 'permuter' : 'permuters'}` : ''].filter(Boolean).join(' · ') || 'no agents yet';
}

function renderGuest(box, room) {
  const members = room.members || [];
  const waiting = room.state === "waiting";
  const people = members.map((m) => `<div class="line-item"><span class="dot ${m.online ? "on" : ""}"></span><div class="txt"><b>${esc(m.name)}${m.name === room.member ? " (you)" : ""}</b>
      <span>${esc(roomAgentSummary(m.agents))} · ${m.matched || 0} matched · <span title="Distinct functions improved by this person’s agents, including matches">${m.improved || 0} improved</span>${m.working && m.working.length ? ` · on ${esc(m.working.slice(0, 3).join(", "))}` : ""}</span></div></div>`).join("");
  $("dialogTitle").textContent = waiting ? "Waiting for the host to let you in" : room.state === "out" ? "Not in the room"
    : room.connected ? "In a team room" : "The room is offline";
  setHtml(box, `${teamJoinHtml()}<p class="muted">${waiting ? `You asked to join as <b>${esc(room.member)}</b>. Your agents start working with the room as soon as the host lets you in.`
      : room.connected ? `You're <b>${esc(room.member)}</b>. Your agents claim functions through the room, so nobody does the same one twice; matches are checked and shared by the host.`
      : `${esc(room.error || "Waiting for the host…")} Your agents wait and carry on when it's back.`}</p>
    <dl class="facts"><div><dt>Host</dt><dd>${esc(room.host)}</dd></div><div><dt>Members</dt><dd>${members.length}</dd></div><div><dt>Online</dt><dd>${members.filter((m) => m.online).length}</dd></div></dl>
    ${people ? `<div class="setup-group"><h3>In the room</h3>${people}</div>` : ""}
    <div class="row"><button class="ghost" data-room-matches>Review pending matches</button><button class="ghost" id="roomReconnect" type="button">${room.connected ? "The host shared a new link?" : "Reconnect with a new link"}</button><button class="ghost danger" id="roomLeave" type="button">Leave room</button></div>`);
  wireRoomMatchReview(box);
  wireTeamJoin(box);
  $("roomReconnect").onclick = openReconnect;
  $("roomLeave").onclick = async () => {
    if (!confirm("Leave this room? Your local copy of the project stays; it stops syncing.")) return;
    const button = $("roomLeave");
    button.disabled = true;
    button.textContent = "Leaving…";
    try {
      await api("/api/collab/leave", { method: "POST", body: { slug: S.slug } });
      clearInterval(teamTimer);
      S.ov.room = null;
      toast("Left the room. Your local copy stays.");
      renderTeam(box);
    } catch (e) {
      toast(esc(e.message), "err");
      button.disabled = false;
      button.textContent = "Leave room";
    }
  };
}

// Sharing preferences belong to this computer; each project's saved room still takes precedence.
function roomAddressPreferences() {
  try { return JSON.parse(localStorage.getItem("room-address-preferences") || "null") || {}; }
  catch { return {}; }
}

function rememberRoomAddress(box) {
  const value = {mode: box.querySelector('[name="mode"]:checked')?.value || "tunnel",
    address: box.querySelector("#addrIn").value, port: box.querySelector("#addrPort").value};
  try { localStorage.setItem("room-address-preferences", JSON.stringify(value)); } catch { /* storage off */ }
}

function renderHost(box, info) {
  if (box._working) return;
  if (info.restoring && !info.sharing) {
    setHtml(box, `${teamJoinHtml()}<p role="status">Reopening your hosted room… Saved members and the invite are being restored.</p><div class="workbar" role="progressbar" aria-label="Reopening room"><i></i></div>`);
    wireTeamJoin(box);
    return;
  }
  const intro = `${info.sharing ? `<p class="notice">${info.stable_link ? "This room reopens automatically after restart. Clients can reconnect using this same link while the configured address remains reachable." : "This room reopens automatically after restart and remembers members. Quick tunnels get a new address each time; for a permanent reconnect link, use an address you control (LAN, Tailscale or a server)."}</p>` : ""}<p class="muted">Your team works on this game from their own computers, each with <b>their own copy of exactly this game</b> (decompdecomp checks it's identical) using a browser or their own app and agents. This computer is the room's host: it keeps the shared work and checks every match against your copy.${S.ov.kind === "fork" ? " Members get this project's source tree from you (only what git tracks: never your game or its extracted files) and follow every commit made here." : ""} Only the work travels, never ROM data. You host the room and decide who's in.</p>`;
  const opts = (inf) => `<div class="setup-group"><h3>Who can join</h3>
      <div class="seg" id="visSeg"><button type="button" data-vis="private" class="${inf.settings.visibility !== "public" ? "on" : ""}">Private: invite link</button><button type="button" data-vis="public" class="${inf.settings.visibility === "public" ? "on" : ""}">Public: anyone with the address</button></div>
      <label class="check"><input type="checkbox" id="apprChk" ${inf.settings.approve ? "checked" : ""}><span>I let each new member in (they wait until you approve)</span></label></div>`;
  if (!info.sharing) {
    if (!info.address && !info.was_sharing) {
      const saved = roomAddressPreferences();
      info = {...info, mode: saved.mode === "address" ? "address" : info.mode,
        address: typeof saved.address === "string" ? saved.address : "", port: saved.port || info.port};
    }
    const tailnetAddress = (info.addresses || []).find((a) => /^Tailscale/.test(a.label));
    const sugg = (info.addresses || []).map((a) => `<button type="button" class="chip" data-addr="${esc(a.address)}">${esc(a.label)}: <span>${esc(a.address)}</span></button>`).join("");
    setHtml(box, `${teamJoinHtml()}${intro}${info.was_sharing ? `<div class="notice"><span>${info.changing_address ? "Choose a reachable fixed address. The room stays online while you edit; members and the invite will be kept." : info.restore_error ? `Automatic room restore failed: ${esc(info.restore_error)}. Retry below; members and the invite are kept.` : "This saved room is not online. Reopen it below; members and the invite are kept."}</span></div>` : ""}
      <div class="setup-group"><h3>How teammates reach this computer</h3>
        <label class="check"><input type="radio" name="mode" value="tunnel" ${info.mode !== "address" ? "checked" : ""} ${info.tunnel_supported ? "" : "disabled"}><span><b>Quick tunnel</b>: works from anywhere, nothing to set up (Cloudflare's free tunnel). Reopens automatically after restart and keeps members and the invite, but Cloudflare assigns a new address; members must paste the new link. Choose an address you control to keep the same link.</span></label>
        <label class="check"><input type="radio" name="mode" value="address" ${info.mode === "address" ? "checked" : ""}><span><b>An address you control</b>: this network, Tailscale, or a server with its own domain. It stays the same, so the room reopens by itself after a restart.</span></label>
        <div id="addrBox" ${info.mode === "address" ? "" : "hidden"}>
          <label class="field"><span>The address teammates use (the room listens on port <input id="addrPort" class="mono port" type="number" value="${info.port || ROOM_PORT}">)</span><input id="addrIn" class="mono" placeholder="http://192.168.1.20:6481" value="${esc(info.address || "")}"></label>
          <div class="chips">${sugg}</div></div></div>
      ${opts(info)}
      <div class="row"><button class="ghost" data-room-matches>Review pending matches</button><button class="primary" id="startShare" type="button">${info.changing_address ? "Use this address" : "Start sharing"}</button>${tailnetAddress && !info.changing_address ? `<button class="ghost" id="shareMine" type="button" title="Opens the room at ${esc(tailnetAddress.address)}. Your other computers on this Tailscale account list it under Join → one of your computers, with no invite link to send.">Share with my computers</button>` : ""}${info.changing_address ? `<button class="ghost" id="cancelAddress" type="button">Keep current link</button>` : ""}</div><pre class="joblog" id="shareLog" hidden></pre>`);
    wireRoomMatchReview(box);
    wireTeamJoin(box);
    if (info.changing_address) box.querySelector('#cancelAddress').onclick = async () => {
      box._editingAddress = false;
      renderHost(box, await api(`/api/collab?slug=${S.slug}`));
    };
    box.querySelectorAll('[name="mode"]').forEach((r) => { r.onchange = () => { box.querySelector("#addrBox").hidden = r.value !== "address" || !r.checked; rememberRoomAddress(box); }; });
    box.querySelectorAll("[data-addr]").forEach((b) => { b.onclick = () => { box.querySelector("#addrIn").value = b.dataset.addr; rememberRoomAddress(box); }; });
    ["#addrIn", "#addrPort"].forEach((id) => { box.querySelector(id).oninput = () => rememberRoomAddress(box); });
    box.querySelectorAll("[data-vis]").forEach((b) => { b.onclick = () => box.querySelectorAll("[data-vis]").forEach((x) => x.classList.toggle("on", x === b)); });
    const shareMine = box.querySelector("#shareMine");
    if (shareMine) shareMine.onclick = () => {  // the usual case in one click: a private room at this computer's tailnet address
      box.querySelector('[name="mode"][value="address"]').checked = true;
      box.querySelector("#addrBox").hidden = false;
      box.querySelector("#addrIn").value = tailnetAddress.address;
      box.querySelector("#addrPort").value = ROOM_PORT;
      box.querySelectorAll("[data-vis]").forEach((x) => x.classList.toggle("on", x.dataset.vis === "private"));
      rememberRoomAddress(box);
      box.querySelector("#startShare").click();
    };
    box.querySelector("#startShare").onclick = async () => {
      const mode = box.querySelector('[name="mode"]:checked')?.value || "tunnel";
      const visibility = box.querySelector("[data-vis].on")?.dataset.vis || "private";
      showJobError(box.querySelector("#shareLog"), "");
      const log = box.querySelector("#shareLog");
      box._working = true;
      const finish = beginWork(log, "Starting room sharing", [box.querySelector("#startShare")], "Room sharing started.");
      try {
        const { job } = await api("/api/collab/start", { method: "POST", body: { slug: S.slug, mode, visibility,
          approve: box.querySelector("#apprChk").checked, address: box.querySelector("#addrIn")?.value || "",
          port: Number(box.querySelector("#addrPort")?.value) || ROOM_PORT, keep: info.was_sharing } });
        await followJob(job, log);
        const shared = await api(`/api/collab?slug=${S.slug}`);
        box._working = false; box._editingAddress = false;
        renderHost(box, shared);
        toast("Room sharing started.", "match");
      } catch (e) { showJobError(log, e.message); } finally { finish(); box._working = false; }
    };
    return;
  }
  const members = info.room?.members || [];
  const online = members.filter((m) => m.online).length;
  const people = members.map((m) => `<div class="line-item"><span class="dot ${m.online ? "on" : ""}"></span><div class="txt"><b>${esc(m.name)}</b>
      <span>${esc(roomAgentSummary(m.agents))} · ${m.matched} matched · <span title="Distinct functions improved by this person’s agents, including matches">${m.improved || 0} improved</span>${m.working.length ? ` · on ${esc(m.working.slice(0, 3).join(", "))}` : ""}</span></div>
      <button class="ghost small-btn danger" data-remove="${esc(m.name)}" type="button">Remove</button></div>`).join("");
  const waiting = (info.pending || []).map((p) => `<div class="line-item"><div class="txt"><b>${esc(p.name)}</b><span>asks to join</span></div>
      <button class="primary small-btn" data-approve="${esc(p.name)}" type="button">Let in</button><button class="ghost small-btn" data-decline="${esc(p.name)}" type="button">Decline</button></div>`).join("");
  setHtml(box, `${teamJoinHtml()}${intro}<label class="field"><span>${info.settings.visibility === "public" ? "The room's address (anyone with it and their own copy of the game can join)" : "Invite link (send it to teammates who own this game)"}</span></label>${cmdBox(info.link || "")}
    ${info.link ? `<a class="btn ghost" href="${esc(info.link)}" target="_blank" rel="noopener noreferrer">Open browser workspace ↗</a>` : ""}
    <p class="muted small">${info.mode === "address" ? "Shared at your own address: the room reopens by itself when this app restarts." : "Shared through a quick tunnel: the address changes if this app restarts."} Teammates can open this link in a browser and contribute without installing the app. They need their own copy of the game; checks run on your computer. Desktop users can also choose <i>New project → Join a team's room</i>.</p>
    ${waiting ? `<div class="setup-group"><h3>Waiting to join</h3>${waiting}</div>` : ""}
    <div class="setup-group"><h3>In the room · ${members.length} member${members.length === 1 ? "" : "s"}, ${online} online</h3>${people || `<p class="muted small">Nobody yet.</p>`}</div>
    ${opts(info)}
    <div class="row"><button class="ghost" data-room-matches>Review pending matches</button>${!info.stable_link ? `<button class="ghost" id="stableAddress" type="button">Use stable address…</button>` : ""}<button class="ghost" id="rotate" type="button">New invite link</button><button class="ghost danger" id="stopShare" type="button">Stop sharing</button></div><pre class="joblog" data-host-action-log hidden></pre>`);
  wireCopies(box);
  wireRoomMatchReview(box);
  wireTeamJoin(box);
  const manage = async (payload) => {
    try { await api("/api/collab/manage", { method: "POST", body: { slug: S.slug, ...payload } }); renderHost(box, await api(`/api/collab?slug=${S.slug}`)); }
    catch (e) { toast(esc(e.message), "err"); }
  };
  box.querySelectorAll("[data-remove]").forEach((b) => { b.onclick = () => { if (confirm(`Remove ${b.dataset.remove} from the room? Their agents stop working with it.`)) manage({ action: "remove", name: b.dataset.remove }); }; });
  box.querySelectorAll("[data-approve]").forEach((b) => { b.onclick = () => manage({ action: "approve", name: b.dataset.approve }); });
  box.querySelectorAll("[data-decline]").forEach((b) => { b.onclick = () => manage({ action: "decline", name: b.dataset.decline }); });
  box.querySelectorAll("[data-vis]").forEach((b) => { b.onclick = () => manage({ action: "settings", visibility: b.dataset.vis }); });
  box.querySelector("#apprChk").onchange = (e) => manage({ action: "settings", approve: e.target.checked });
  if (box.querySelector('#stableAddress')) box.querySelector('#stableAddress').onclick = () => {
    box._editingAddress = true;
    renderHost(box, {...info, sharing:false, was_sharing:true, mode:'address', changing_address:true});
  };
  box.querySelector("#rotate").onclick = () => { if (confirm("Make a new invite link? The old one stops working for people who haven't joined yet; members stay in.")) manage({ action: "rotate" }); };
  box.querySelector("#stopShare").onclick = () => stopRoomSharing(box,S.slug);
}

async function stopRoomSharing(box,slug) {
  if(box._working)return;
  box._working=true;
  box._hostActionError=false;
  box._hostActionRevision=(box._hostActionRevision || 0)+1;
  const button=box.querySelector('#stopShare'),log=box.querySelector('[data-host-action-log]');
  const original=button.textContent;
  log.hidden=false;
  showJobError(log,'');
  button.textContent='Stopping sharing…';
  const finish=beginWork(log,'Stopping sharing',[...box.querySelectorAll('button,input')],'Sharing stopped.');
  let info;
  try {
    await api('/api/collab/stop',{method:'POST',body:{slug}});
    info=await api('/api/collab?slug='+encodeURIComponent(slug));
  } catch(error) {
    box._hostActionError=true;
    showJobError(log,error.message);
  } finally {
    finish();
    button.textContent=original;
    box._working=false;
  }
  if(info && S.slug===slug && button.isConnected)renderHost(box,info);
}

function openReconnect() {
  const body = dialog("Reconnect to the room", `<p class="muted">When the host restarts decompdecomp with a quick tunnel, their invite link changes. Paste the new one; you stay the same member and keep everything you've done.</p>
    <label class="field"><span>New invite link</span><input id="rLink" class="mono" placeholder="https://….trycloudflare.com/join/…"></label>
    <div class="row"><button class="primary" id="rGo" type="button" disabled>Reconnect</button><span class="muted small" id="rWhy"></span></div><pre class="joblog" id="rLog" hidden></pre>`);
  const check = () => { const why = inviteProblem($("rLink").value); $("rGo").disabled = !!why; $("rWhy").textContent = $("rLink").value.trim() ? why : ""; };
  body.querySelector("#rLink").oninput = check;
  body.querySelector("#rGo").onclick = async () => {
    const log = body.querySelector("#rLog");
    showJobError(log, "");
    const finish = beginWork(log, "Reconnecting to room", [...body.querySelectorAll("input"), $("rGo")], "Reconnected to the room.");
    try {
      const { job } = await api("/api/collab/reconnect", { method: "POST", body: { slug: S.slug, link: $("rLink").value.trim() } });
      await followJob(job, log);
      if ($("rLog") === log) closeDialog();
      toast("Back in the room.", "match");
    } catch (e) { showJobError(log, e.message); } finally { finish(); if ($("rLog") === log) check(); }
  };
}

/* What's wrong with an invite link, in a sentence, or "" when it has an invite's shape: the shapes the app accepts
   (collab.parse_invite), a room's link or a public room's bare address. */
const INVITE_LINK = /^https?:\/\/[^/\s]+(\/join\/[A-Za-z0-9_-]{4,}(#room=[\w-]+)?)?\/?$/;
function inviteProblem(text) {
  if (!text.trim()) return "Paste the invite link the room's host gave you.";
  return INVITE_LINK.test(text.trim()) ? "" : "That isn't an invite link. It looks like https://….trycloudflare.com/join/….";
}

/* What's still missing before Join can start, in a sentence, or "" when everything is there. */
function joinProblem({ link, name, copy, own }) {
  return inviteProblem(link)
    || (!name ? "Pick a name for yourself in the room."
      : !/^[A-Za-z0-9_-]{1,24}$/.test(name) ? "Your name can have letters, digits, - and _ only."
      : !copy ? "Choose your copy of the game, or type its path."
      : !own ? "Confirm it's your own copy of the game." : "");
}

function openJoin(project = null, preselect = "") {
  project = typeof project === "string" ? project : null;
  const body = dialog("Join a team's room", `<p class="muted">${project ? "Using the game copy already stored in your current project. Paste the invite link or public room address; decompdecomp will check your game matches the host's." : "Paste the invite link (or a public room's address), then pick <b>your own copy</b> of the same game. decompdecomp checks it's identical to the host's; your copy itself is never sent."}</p>
    <div id="jMine" hidden><label class="field"><span>One of your computers is sharing</span><select id="jMineRoom"></select></label>
      <p class="muted small" id="jMineNote"></p></div>
    <label class="field"><span>Invite link</span><input id="jLink" class="mono" placeholder="https://….trycloudflare.com/join/…"></label>
    <label class="field"><span>Your name in the room</span><input id="jName" maxlength="24" placeholder="e.g. alex"></label>
    <label class="field" ${project ? "hidden" : ""}><span>Your copy of the game: its path on this computer (it's read where it is)</span><span class="pick-row"><input id="jPath" class="mono" placeholder="/home/you/games/game.iso"><button class="ghost small-btn" type="button" data-pick="file" data-for="jPath" data-title="Your copy of the game">Choose…</button></span></label>
    <label class="check"><input type="checkbox" id="jOwn"><span>This is my own copy of this game, obtained legally. I'll keep what the room makes private.</span></label>
    <p class="muted small">A GameCube, Wii or PC project comes with its whole source tree from the host, and is then built here with your copy and your compilers: the first time takes a few minutes.</p>
    <p class="muted small">If you have saved work, the host checks it before sharing it. This can take a few minutes; progress below shows the current stage and function.</p>
    <div class="row"><button class="primary" id="jGo" type="button" disabled>Join</button><span class="muted small" id="jWhy"></span></div><pre class="joblog" id="jLog" hidden></pre>`);
  let mineProject = null;  // your own project of the game a picked room is for: its copy is used, so no file is asked for
  const fields = () => ({ link: $("jLink").value, name: $("jName").value, copy: project || mineProject || $("jPath").value.trim(), own: $("jOwn").checked });
  // the sentence waits until something is typed: a fresh dialog shouldn't open on a complaint
  const check = () => { const f = fields(), why = joinProblem(f); $("jGo").disabled = !!why; $("jWhy").textContent = f.link.trim() || f.name ? why : ""; };
  body.querySelectorAll("input").forEach((el) => { el.oninput = check; el.onchange = check; });
  body.querySelector("#jGo").onclick = async () => {
    const fromHost = mineProject === "@host";
    const existingProject = (typeof project === "string" ? project : null) || (fromHost ? null : mineProject);
    const path = $("jPath").value.trim();
    if (joinProblem(fields())) return check();
    const log = body.querySelector("#jLog");
    showJobError(log, "");
    log._showJobProgress = true;
    const finish = beginWork(log, "Joining room", [...body.querySelectorAll("input"), $("jGo")], "Joined the room.");
    try {
      // by its path, never through the page: a GameCube disc picked as a file turned the window black on Join
      const q = `link=${encodeURIComponent($("jLink").value.trim())}&name=${encodeURIComponent($("jName").value)}`
        + `&confirmed=1&${existingProject ? `project=${encodeURIComponent(existingProject)}` : fromHost ? "from_host=1" : `path=${encodeURIComponent(path)}`}`;
      const { job } = await api(`/api/collab/join?${q}`, { method: "POST", raw: new Blob([]) });
      const res = await followJob(job, log);
      if ($("jLog") === log) closeDialog();
      loadNav();
      location.hash = `#/p/${res.slug}`;
      toast("Joined the room.", "match");
    } catch (e) { showJobError(log, e.message); } finally { finish(); if ($("jLog") === log) check(); }
  };
  loadMyComputers(body, project, preselect, (room, name, have) => {
    $("jLink").value = room ? room.link : "";
    mineProject = room && !project ? (have || "@host") : null;  // "@host": copy the game from that computer
    $("jPath").closest("label").hidden = !!(project || mineProject);
    if (room && !$("jName").value) $("jName").value = name;
    check();
  });
}

/* The Join dialog's "one of your computers is sharing" list: the rooms your other computers on the tailnet share, so
   there is no invite link to paste (collab.mine). Hidden when Tailscale isn't running or none of them shares one. */
async function loadMyComputers(body, project, preselect, choose) {
  let found;
  try { found = await api("/api/collab/mine"); } catch { return; }
  if (!found.tailscale || !body.isConnected) return;
  const rooms = found.computers.flatMap((c) => c.rooms.map((r) => ({ ...r, computer: c.name })));
  const box = body.querySelector("#jMine"), pick = body.querySelector("#jMineRoom"), note = body.querySelector("#jMineNote");
  if (!rooms.length) return;
  pick.innerHTML = `<option value="">Choose a room…</option>` + rooms.map((r, i) => `<option value="${i}" ${r.joined ? "disabled" : ""}>${esc(r.title || r.room)} · on ${esc(r.computer)}${r.joined ? " (you're already in)" : ""}</option>`).join("");
  box.hidden = false;
  const first = rooms.findIndex((r) => `${r.computer}/${r.room}` === preselect && !r.joined);
  // a project its computer hasn't shared yet: ask that computer to open its room (it makes the invite link), then go on
  async function shareFirst(room) {
    note.textContent = `Asking ${room.computer} to share ${room.title || room.room}…`;
    pick.disabled = true;
    try {
      room.link = (await api("/api/collab/share-request", { method: "POST", body: { computer: room.computer_address, room: room.room } })).link;
      room.shared = true;
      if (pick.isConnected) pick.onchange();
    } catch (e) { note.textContent = e.message; choose(null, found.name, null); }
    finally { pick.disabled = false; }
  }
  pick.onchange = () => {
    const room = rooms[Number(pick.value)];
    if (room && !room.link) { shareFirst(room); return; }
    note.textContent = !room || project ? "" : room.have ? "You already have this game here, so its copy is used."
      : `Your game will be copied from ${room.computer} (your own computer, over your tailnet), so you needn't find a file.`;
    choose(room || null, found.name, room ? room.have : null);
  };
  if (first >= 0) { pick.value = String(first); pick.onchange(); }
}

/* Every compiler of the project's console, then the compiler test again with all of them (install_compilers). */
async function installAllCompilers(owned) {
  if (owned.length && !confirm(`${owned.join(", ")} ${owned.length > 1 ? "are" : "is"} proprietary software, kept by the decomp community. Install only if you accept that. Continue?`)) return;
  // Downloading every compiler and then rerunning the compiler test takes minutes: a toast alone left the banner's
  // button looking like it did nothing, and clicking it again started a second install
  const body = dialog("Install the console's compilers", `<pre class="joblog tall" id="tcAllLog"></pre>`);
  const log = body.querySelector("#tcAllLog");
  const button = $("tcInstall");
  const finish = beginWork(log, "Installing the compilers, then testing which one built this game", button ? [button] : [], "Compilers installed and tested.");
  try {
    const { job } = await api("/api/toolchain/all", { method: "POST", body: { slug: S.slug, accept_license: owned.length > 0 } });
    const res = await followJob(job, log);
    const test = Object.entries(res?.test || {}).map(([id, n]) => `${id} ${n}`).join(", ");
    toast(test ? `Installed. The compiler test: ${esc(test)} drafts matched.` : "Installed.", "match");
    await loadState();
    if (S.slug) renderStats(await api(`/api/project?slug=${S.slug}`));
    if (!$("toolsPage").hidden) renderTools();
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
}

async function installToolchain(id, proprietary, force = false) {
  if (proprietary && !confirm("This downloads a proprietary compiler, kept by the decomp community. Install it only if you accept that. Continue?")) return;
  const body = dialog("Install compiler or tool", `<pre class="joblog tall" id="toolLog"></pre>`);
  const log = body.querySelector("#toolLog");
  const finish = beginWork(log, "Installing compiler or tool", [], "Compiler or tool installed.");
  try {
    const { job } = await api("/api/toolchain", { method: "POST", body: { id, accept_license: proprietary, force } });
    await followJob(job, log);
    toast("Installed.", "match");
    await loadState();
    if (S.slug) renderStats(await api(`/api/project?slug=${S.slug}`));
    if (!$("toolsPage").hidden) renderTools();
  } catch (e) { showJobError(log, e.message); } finally { finish(); }
}
