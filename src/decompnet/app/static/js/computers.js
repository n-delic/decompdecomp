"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ your other computers' projects
   The projects your other computers on the tailnet show are rows of the project list like any other (S.remote, drawn by
   sidebar.js). A click opens one here: that computer shares it, the game is copied if this computer hasn't got it, and
   from then on it is a normal project whose work is kept in step with that computer (room_peers.open_project). */
const COMPUTERS_EVERY = 30000, COMPUTERS_RETRY = 300000;
let computersTimer = 0;
const remoteJobs = new Map();  // row -> {job, text, failed}: being opened, or why it couldn't be

function remoteRows(found) {
  const rows = [];
  for (const c of found?.computers || []) {
    for (const r of c.rooms) {
      if (r.joined) continue;  // its own project is in the list already
      const slug = `@${r.computer_address}/${r.room}`;
      const colour = [...slug].reduce((sum, ch) => (sum * 31 + ch.charCodeAt(0)) % 9973, 0) % PROJECT_COLOURS;
      // (a computer on an older version sends counts of functions only)
      const size = r.bytes == null ? { bytes: r.functions || 0, matched_bytes: r.matched || 0 } : {};
      rows.push({ ...r, ...size, slug, title: r.title || r.room, computer: c.name, remote: true, colour, ready: true });
    }
  }
  return rows;
}
function drawRemote() {
  S.remote = (S.remote || []).map((p) => {
    const at = remoteJobs.get(p.slug);
    return { ...p, opening: at && !at.failed ? at.text : "", before: at?.before, failed: at?.failed || "" };
  });
  renderNav();
}

async function loadComputers() {
  clearTimeout(computersTimer);
  let wait = COMPUTERS_EVERY;
  try {
    if (!document.hidden) {
      const found = await api("/api/collab/mine");
      S.remote = remoteRows(found);
      drawRemote();
      for (const p of S.remote) if (p.job && !remoteJobs.has(p.slug)) followRemote(p, p.job);
      if (!found.tailscale) wait = COMPUTERS_RETRY;
    }
  } catch { wait = COMPUTERS_RETRY; }
  clearTimeout(computersTimer);
  computersTimer = setTimeout(loadComputers, wait);
}

function openingText(progress) {
  if (!progress?.phase) return "Opening…";
  const share = progress.total && progress.done !== undefined ? ` ${Math.floor((100 * progress.done) / progress.total)}%` : "";
  return `${progress.phase.replace(" from your other computer", "")}…${share}`;
}
/* Follow the job that opens a row, on the row itself; `from`: the page the click was made on, so that the project only
   comes up if the user is still there. */
async function followRemote(p, job, from = null) {
  const at = { job, text: "Opening…", failed: "", before: job ? null : new Set(S.projects.map((x) => x.slug)) };
  remoteJobs.set(p.slug, at);
  drawRemote();
  try {
    if (!at.job) at.job = (await api("/api/collab/open", { method: "POST", body: { computer: p.computer_address, room: p.room, merge: !!p.merge } })).job;
    const res = await followJob(at.job, null, (_log, state) => {
      const text = openingText(state.progress);
      if (text !== at.text) { at.text = text; drawRemote(); }
    });
    remoteJobs.delete(p.slug);
    S.remote = S.remote.filter((r) => r.slug !== p.slug);
    await loadNav();
    renderNav();
    if (from !== null && location.hash === from) location.hash = `#/p/${res.slug}`;
    else toast(`${esc(p.title)} is open.`, "match");
  } catch (e) {
    if (e.job?.state === "cancelled") remoteJobs.delete(p.slug);
    else { at.failed = e.message; toast(`${esc(p.title)}: ${esc(e.message)}`); }
    drawRemote();
  }
}
function openRemote(p) {
  const at = remoteJobs.get(p.slug);
  if (at && !at.failed) return remoteProgress(p, at);
  if (p.have && p.kind !== "fork") return confirmMerge(p);  // one project per game here: opening it joins the two
  followRemote(p, null, location.hash);
}
function confirmMerge(p) {
  const body = dialog(`Open ${p.title} from ${p.computer}`, `<p>This computer already has its own project of this game. Opening ${esc(p.computer)}'s joins the two: they become one project kept in step on both computers.</p>
    <p class="muted">Your matches and best attempts here are sent to ${esc(p.computer)}, which checks each one, and its work comes here. Names and headers follow ${esc(p.computer)}'s.</p>
    <div class="row"><button class="primary" id="mergeGo" type="button">Join the two projects</button><button class="ghost" id="mergeKeep" type="button">Keep them separate</button></div>`);
  body.querySelector("#mergeKeep").onclick = () => closeDialog();
  body.querySelector("#mergeGo").onclick = () => { closeDialog(); followRemote({ ...p, merge: true }, null, location.hash); };
}
/* A click on a row that is being opened: what it is doing, and Stop. */
function remoteProgress(p, at) {
  if (!at.job) return;
  const body = dialog(`Opening ${p.title}`, `<p class="muted">From ${esc(p.computer)}. The first time takes a while: the game is copied and split here; after that it opens at once.</p>
    <div class="row"><button class="ghost danger" id="remoteStop" type="button">Stop</button></div><pre class="joblog" id="remoteLog"></pre>`);
  const log = body.querySelector("#remoteLog"), stop = body.querySelector("#remoteStop");
  log._showJobProgress = true;
  const finish = beginWork(log, "Opening the project", [], "Opened.");
  const here = () => log.isConnected && $("dialogBody").contains(log);
  stop.onclick = async () => {
    stop.disabled = true; stop.textContent = "Stopping…";
    try { await api("/api/job/cancel", { method: "POST", body: { id: at.job } }); }
    catch (e) { stop.disabled = false; stop.textContent = "Stop"; showJobError(log, e.message); }
  };
  followJob(at.job, log, null, here).then((res) => { if (res && here()) closeDialog(); }, (e) => { if (here()) showJobError(log, e.message); })
    .finally(() => { stop.disabled = true; finish(); });
}
$("navProjects").addEventListener("click", (event) => {
  const slug = event.target.closest?.("[data-slug]")?.dataset.slug;
  const p = slug?.startsWith("@") && (S.remote || []).find((r) => r.slug === slug);
  if (!p) return;
  event.preventDefault();
  openRemote(p);
});
loadComputers();

/* "Let my other computers see my projects": the switch on this computer, in the Lend computers page. Off by default:
   with it on, a computer signed in to the same Tailscale account lists all of this one's projects and can open any of
   them as a room (collab.host_app: /collab/mine, /collab/share). */
async function renderOwnProjects() {
  const root = $("ownProjectsPanel");
  if (!root) return;
  let state;
  try { state = await api("/api/collab/own"); } catch { return; }
  if (!root.isConnected) return;
  root.innerHTML = `<details class="panel settings-disclosure"><summary class="panel-head"><h2>Projects on your other computers</h2>
    <span class="disclosure-context muted small">${state.enabled ? "this computer's projects are visible to them" : ""}</span></summary><div class="pad">
    <p class="muted small">Let your other computers on this Tailscale account see all of this computer's projects in their own project list, and open any of them with one click: matchers and the Deep Permuter then run on that computer's processors, while this one checks every match. Only computers signed in to your own Tailscale account can; nothing is sent until one opens a project, and a computer never gets the game unless it asks for that project.</p>
    ${state.tailscale ? "" : `<p class="small muted">Tailscale isn't running on this computer.</p>`}
    <div class="row"><button type="button" class="${state.enabled ? "" : "primary "}small-btn" id="ownToggle"${state.tailscale || state.enabled ? "" : " disabled"}>${state.enabled ? "Stop showing my projects" : "Show my projects to my computers"}</button></div>
    <div class="small muted" id="ownOthers" aria-live="polite">Looking for your other computers…</div>
    <pre id="ownLog" class="joblog" hidden></pre></div></details>`;
  api("/api/collab/mine").then((found) => {  // why a computer's projects aren't in the list, where the switch is
    const lines = [...found.computers.map((c) => `${esc(c.name)}: ${plural(c.rooms.length, "project")} in your list`),
      ...found.quiet.map((c) => `${esc(c.name)}: ${c.answered ? "isn't showing its projects; turn this on there too" : "didn't answer; open decompdecomp there and update it"}`)];
    if ($("ownOthers")) $("ownOthers").innerHTML = lines.join("<br>") || (found.tailscale ? "None of your other computers is online on Tailscale." : "");
  }, (e) => { if ($("ownOthers")) $("ownOthers").textContent = e.message; });
  const open = root._open; if (open) root.querySelector("details").open = true;
  root.querySelector("details").ontoggle = (e) => { root._open = e.target.open; };
  $("ownToggle").onclick = async () => {
    const log = $("ownLog"); log.hidden = false; showJobError(log, "");
    const finish = beginWork(log, state.enabled ? "Stopping" : "Opening this computer to your others", [$("ownToggle")], "Done.");
    try { await api("/api/collab/own", { method: "POST", body: { enabled: !state.enabled } }); await renderOwnProjects(); }
    catch (e) { showJobError(log, e.message); } finally { finish(); }
  };
}
