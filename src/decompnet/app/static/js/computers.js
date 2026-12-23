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
  box.hidden = !rooms.length;
  if (!rooms.length) { box.textContent = ""; return; }
  box.innerHTML = `<p class="nav-label">Your computers<span>${found.computers.length > 1 ? ` (${found.computers.length})` : ""}</span></p>`
    + rooms.map((r, i) => `<a class="nav-proj nav-remote" href="${r.joined ? `#/p/${esc(r.project)}` : "#"}" data-remote="${i}"
        title="${r.joined ? "Open it here: its matchers and Deep Permuter use this computer" : `Join it from ${esc(r.computer)}, copying its game if you don't have it`}">
        <b>${esc(r.title || r.room)}</b>
        <span class="muted small">on ${esc(r.computer)} · ${(r.matched || 0).toLocaleString()} / ${(r.functions || 0).toLocaleString()} matched${r.joined ? " · joined" : ""}</span></a>`).join("");
  box.querySelectorAll("[data-remote]").forEach((a) => {
    const r = rooms[Number(a.dataset.remote)];
    if (!r.joined) a.onclick = (event) => { event.preventDefault(); openJoin(null, r.link); };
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
