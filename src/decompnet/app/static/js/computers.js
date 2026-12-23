"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ your other computers (sidebar)
   The projects your other computers on the tailnet are sharing, under the project list: one click joins one (the
   game is copied from that computer if this one hasn't got it) and opens it as a normal project here, so its agents,
   matchers and the Deep Permuter run on this computer's processors. Hidden when Tailscale isn't running or none of
   them shares a project (collab.mine, "Share with my computers"). */
const COMPUTERS_EVERY = 30000, COMPUTERS_RETRY = 300000;
let computersTimer = 0;

function renderComputers(found) {
  const box = $("navComputers");
  const rooms = (found?.computers || []).flatMap((c) => c.rooms.map((r) => ({ ...r, computer: c.name })));
  if (!found?.tailscale) { box.hidden = true; box.textContent = ""; return; }
  box.hidden = false;
  if (!rooms.length) {  // say why, so a computer that doesn't show up can be fixed
    const quiet = found.quiet || [];
    box.innerHTML = `<p class="nav-label">Your computers</p><p class="nav-empty">${quiet.length
      ? quiet.map((c) => `${esc(c.name)}: ${c.answered ? "isn't showing its projects (Settings → Projects on your other computers)" : "didn't answer: open decompdecomp there and update it"}`).join("<br>")
      : "None of your other computers is online on Tailscale."}</p>`;
    return;
  }
  box.innerHTML = `<p class="nav-label">Your computers<span>${found.computers.length > 1 ? ` (${found.computers.length})` : ""}</span></p>`
    + rooms.map((r, i) => `<a class="nav-proj nav-remote" href="${r.joined ? `#/p/${esc(r.project)}` : "#"}" data-remote="${i}"
        title="${r.joined ? "Open it here: its matchers and Deep Permuter use this computer" : `Join it from ${esc(r.computer)}, copying its game if you don't have it`}">
        <b>${esc(r.title || r.room)}</b>
        <span class="muted small">on ${esc(r.computer)} · ${(r.matched || 0).toLocaleString()} / ${(r.functions || 0).toLocaleString()} matched${r.joined ? " · joined" : r.shared ? "" : " · not shared yet"}</span></a>`).join("");
  box.querySelectorAll("[data-remote]").forEach((a) => {
    const r = rooms[Number(a.dataset.remote)];
    if (!r.joined) a.onclick = (event) => { event.preventDefault(); openJoin(null, `${r.computer}/${r.room}`); };
  });
}

async function loadComputers() {
  clearTimeout(computersTimer);
  let wait = COMPUTERS_EVERY;
  try {
    if (!document.hidden) {
      const found = await api("/api/collab/mine");
      renderComputers(found);
      if (!found.tailscale) wait = COMPUTERS_RETRY;
    }
  } catch { wait = COMPUTERS_RETRY; }
  computersTimer = setTimeout(loadComputers, wait);
}
document.addEventListener("DOMContentLoaded", loadComputers);
if (document.readyState !== "loading") loadComputers();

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
    <p class="muted small">Let your other computers on this Tailscale account see all of this computer's projects under <b>Your computers</b>, and open any of them with one click: matchers and the Deep Permuter then run on that computer's processors, while this one checks every match. Only computers signed in to your own Tailscale account can; nothing is sent until one opens a project, and a computer never gets the game unless it asks for that project.</p>
    ${state.tailscale ? "" : `<p class="small muted">Tailscale isn't running on this computer.</p>`}
    <div class="row"><button type="button" class="${state.enabled ? "" : "primary "}small-btn" id="ownToggle"${state.tailscale || state.enabled ? "" : " disabled"}>${state.enabled ? "Stop showing my projects" : "Show my projects to my computers"}</button></div>
    <pre id="ownLog" class="joblog" hidden></pre></div></details>`;
  const open = root._open; if (open) root.querySelector("details").open = true;
  root.querySelector("details").ontoggle = (e) => { root._open = e.target.open; };
  $("ownToggle").onclick = async () => {
    const log = $("ownLog"); log.hidden = false; showJobError(log, "");
    const finish = beginWork(log, state.enabled ? "Stopping" : "Opening this computer to your others", [$("ownToggle")], "Done.");
    try { await api("/api/collab/own", { method: "POST", body: { enabled: !state.enabled } }); await renderOwnProjects(); }
    catch (e) { showJobError(log, e.message); } finally { finish(); }
  };
}
