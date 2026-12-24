"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ sidebar */
/* The page's CSP allows no inline style attributes: widths are set through the DOM instead. */
function setWidths(root) { root.querySelectorAll("[data-w]").forEach((el) => { el.style.width = el.dataset.w + "%"; }); }

function markNav() {
  const h = location.hash || "#/";
  const route = h.startsWith("#/p/") ? "project" : (h.replace("#/", "") || "home");
  document.querySelectorAll(".nav [data-route]").forEach((a) => a.classList.toggle("on", a.dataset.route === route));
  document.querySelectorAll(".nav-proj").forEach((a) => a.classList.toggle("on", (a.dataset.slug === S.slug || (S.projects.find(p => p.slug === a.dataset.slug)?.variants || []).some(v => v.project === S.slug)) && route === "project"));
}
/* One ask at a time: when the list took longer than 5 s (11 s with two projects whose game file was gone), the
   timer's asks piled up and kept the app's workers busy. One asked for meanwhile (a project renamed) goes after it. */
let navLoading = false, navAgain = false, navSig = "";
async function loadNav(timer = false) {
  if (document.hidden && S.projects.length) return;  // the window is minimised: nobody sees the list
  if (navLoading) { navAgain = navAgain || !timer; return; }
  navLoading = true;
  try {
    /* With hundreds of projects the list is ~80 KB and rarely changes between two asks: the timer sends the
       signature it has and an unchanged list answers "same" (anything else asks for the whole list). */
    const answer = await api(`/api/projects?since=${timer ? encodeURIComponent(navSig) : ""}`);
    if (Array.isArray(answer)) { S.projects = answer; navSig = ""; }  // (a server from before signatures)
    else if (answer.same) return;
    else { S.projects = answer.projects; navSig = answer.sig; }
    navColours = null;
  } catch (e) {
    if (!S.projects?.length) {
      const msg = `<p class="nav-empty">Couldn't load your projects: ${esc(e.message)}</p>`;
      navEmptyState = msg;
      $("navProjects").innerHTML = msg;
    }
    return false;
  } finally {
    navLoading = false;
    if (navAgain) { navAgain = false; loadNav(); }
  }
  renderNav();
}
/* Each project's colour, the same in the sidebar and in every notification, so a glance says which game it was. In
   the order the projects were made (app.css orders the colours so that neighbours differ most): a new project never
   changes the colours of the ones before it. Past six projects the colours come round again. */
const PROJECT_COLOURS = 6;  // app.css: .pc-0 ... .pc-5
let navColours = null;  // slug -> colour, made once per list (a search per row was quadratic in the projects)
function colourOf(slug) {
  if (!navColours || navColours.list !== S.projects) {
    const n = S.projects.length;  // (the list is newest first)
    navColours = {list: S.projects, map: new Map(S.projects.map((p, i) => [p.slug, (n - 1 - i) % PROJECT_COLOURS]))};
  }
  return navColours.map.get(slug) ?? 0;
}
/* With hundreds of projects a rebuild every 5 s cost the page more than the ask, and replacing box.innerHTML
   dropped in-progress clicks and reset off-screen row layout. Rows are reconciled in place by slug instead. */
const navTitleOrder = new Intl.Collator(undefined, { sensitivity: "base", numeric: true });
let navEmptyState = "";
/* This computer's projects, then those of your other computers (computers.js), which look and behave the same. */
function navAll() {
  if (!S.remote?.length) return S.projects;
  // one being opened is imported before it is joined: its unfinished project isn't a second row meanwhile
  const opening = S.remote.filter((r) => r.opening && r.before);
  const half = (p) => opening.some((r) => p.title === r.title && !r.before.has(p.slug));
  return [...(opening.length ? S.projects.filter((p) => !half(p)) : S.projects), ...S.remote];
}
function navShown() {
  const words = String($("navFilter").value).trim().toLowerCase();
  const all = navAll();
  const projects = words
    ? all.filter((p) => `${p.title} ${p.slug} ${p.platform_short || ""} ${p.platform_name || ""} ${p.computer || ""}`.toLowerCase().includes(words))
    : all;
  const shown = projects.map((project) => {
    const selected = project.variants?.find(v => v.project === S.slug);
    const p = selected ? {...project, ...selected.summary, slug:project.slug, title:project.title, working:project.working} : project;
    return {p, pct: codePct(p), showPct: !p.missing && !p.broken && !(p.kind === "fork" && !p.ready)};
  });
  const order = $("navSort").value;
  if (order === "oldest") return [...shown.filter((x) => !x.p.remote).reverse(), ...shown.filter((x) => x.p.remote)];
  if (order === "newest") return shown;
  const byTitle = (a, b) => navTitleOrder.compare(a.p.title, b.p.title)
    || a.p.slug.localeCompare(b.p.slug);
  if (order === "progress-desc" || order === "progress-asc") {
    const direction = order === "progress-desc" ? -1 : 1;
    return shown.sort((a, b) => Number(b.showPct) - Number(a.showPct)
      || (a.showPct ? direction * (a.pct - b.pct) : 0) || byTitle(a, b));
  }
  return shown.sort(order === "za" ? (a, b) => byTitle(b, a) : byTitle);
}
function navRowSpec({p, pct, showPct}) {
  if (p.missing) return {
    broken: true,
    title: p.missing,
    inner: `<span class="np-top"><span class="np-name">${esc(p.title)}</span></span><span class="np-meta"><span>folder is missing: remove it from the home page</span></span>`,
  };
  if (p.broken) return {
    broken: true,
    title: p.broken,
    inner: `<span class="np-top"><span class="np-name">${esc(p.title)}</span></span><span class="np-meta"><span>can't be opened: hover for why</span></span>`,
  };
  const short = p.platform_short || p.platform_name || "?";
  const pub = p.kind === "fork" && p.origin !== "scratch"
    ? `<span class="np-pub" title="Public decomp" aria-label="Public decomp"><svg viewBox="0 0 16 16" aria-hidden="true"><circle cx="4" cy="3.5" r="2"/><circle cx="12" cy="3.5" r="2"/><circle cx="8" cy="12.5" r="2"/><path d="M3.25 5h1.5v1.5a.75.75 0 0 0 .75.75h5a.75.75 0 0 0 .75-.75V5h1.5v1.5a2.25 2.25 0 0 1-2.25 2.25H8.75V11h-1.5V8.75H5.5A2.25 2.25 0 0 1 3.25 6.5V5Z"/></svg></span>`
    : "";
  const deep = p.deep_permuter ? `<span class="np-deep" title="Deep permuter running">deep</span>` : "";
  const about = p.opening || (p.failed ? "couldn't open: click to try again" : p.progress_error ? "progress needs attention"
    : p.remote ? [p.platform_short, p.computer].filter(Boolean).join(" · ") : short);
  const state = p.opening ? `<span class="dot work" title="Opening"></span>` : p.working ? `<span class="dot on" title="${p.working} agent${p.working === 1 ? "" : "s"} working"></span>`
    : p.autopilot === "running" ? `<span class="dot work" title="${p.autopilot_phase === "queued" ? "autopilot waiting for its turn" : "autopilot running"}"></span>` : "";
  return {
    broken: false,
    title: p.failed || p.progress_error || (p.remote ? `${p.title}, on ${p.computer}` : p.title),
    inner: `<span class="np-top"><span class="swatch pc-${p.remote ? p.colour : colourOf(p.slug)}" aria-hidden="true"></span><span class="np-name">${esc(p.title)}</span>${state}${deep}${p.room && !p.remote ? `<span class="np-room" title="${p.room === "host" ? "you share this project" : "in a team room"}">●●</span>` : ""}</span>`
      + `<span class="np-meta"><span class="np-about">${esc(about)}</span>${pub}<span class="grow"></span><span>${showPct ? pctNum(pct) + "%" : "set up"}</span></span>`
      + `<span class="np-bar"><i data-w="${pct.toFixed(2)}"></i></span>`,
  };
}
function renderNav() {
  const box = $("navProjects"), count = $("navCount");
  const shown = navShown(), total = navAll().length;
  $("navControls").hidden = !total;
  const label = shown.length === total ? ` (${total})` : ` (${shown.length} of ${total})`;
  if (count.textContent !== label) count.textContent = label;
  if (!total || !shown.length) {
    const empty = !total ? `<p class="nav-empty">None yet: drop in a game.</p>` : `<p class="nav-empty">No project matches.</p>`;
    if (navEmptyState !== empty) { box.innerHTML = empty; navEmptyState = empty; }
    markNav();
    return;
  }
  navEmptyState = "";
  const existing = new Map();
  for (const child of [...box.children]) {
    const slug = child.dataset?.slug;
    if (slug && !existing.has(slug)) existing.set(slug, child);
    else child.remove();
  }
  const desired = [];
  const keep = new Set();
  for (const item of shown) {
    const slug = item.p.slug;
    const spec = navRowSpec(item);
    let el = existing.get(slug);
    if (!el) {
      el = document.createElement("a");
      el.className = "nav-proj";
      el.href = item.p.remote ? "#/" : `#/p/${slug}`;  // (a click on another computer's project: computers.js)
      el.dataset.slug = slug;
    }
    const sig = `${spec.broken ? 1 : 0}\u0000${spec.title}\u0000${spec.inner}`;
    if (el._navSig !== sig) {
      el.classList.toggle("broken", spec.broken);
      el.title = spec.title;
      el.innerHTML = spec.inner;
      setWidths(el);
      el._navSig = sig;
    }
    desired.push(el);
    keep.add(el);
  }
  for (const child of [...box.children]) {
    if (!keep.has(child)) child.remove();
  }
  if (!box.firstElementChild) {
    const frag = document.createDocumentFragment();
    for (const el of desired) frag.appendChild(el);
    box.appendChild(frag);
  } else {
    let cursor = box.firstElementChild;
    for (const el of desired) {
      if (el === cursor) cursor = cursor.nextElementSibling;
      else box.insertBefore(el, cursor);
    }
  }
  markNav();
}
$("navFilter").addEventListener("input", renderNav);
/* The chosen sort order is remembered between launches. */
const NAV_SORT_KEY = "decomp.navSort";
try {
  const saved = localStorage.getItem(NAV_SORT_KEY);
  if (saved && [...$("navSort").options].some((o) => o.value === saved)) $("navSort").value = saved;
} catch { /* storage off */ }
$("navSort").addEventListener("change", () => {
  try { localStorage.setItem(NAV_SORT_KEY, $("navSort").value); } catch { /* storage off */ }
  renderNav();
});
/* The list every NAV_MS (not while the window is hidden), less often after errors or slow answers. */
const NAV_MS = 5000, NAV_MAX_MS = 30000;
let navDelay = NAV_MS;
async function navTick() {
  const started = Date.now();
  let ok = true;
  if (!document.hidden) { try { ok = await loadNav(true) !== false; } catch { ok = false; } }
  const took = Date.now() - started;
  navDelay = !ok ? Math.min(NAV_MAX_MS, navDelay * 2) : Math.max(NAV_MS, Math.min(NAV_MAX_MS, took * 3));
  setTimeout(navTick, navDelay);
}
setTimeout(navTick, NAV_MS);
function openNav() { document.body.classList.add("nav-open"); $("navShade").hidden = false; }
function closeNav() { document.body.classList.remove("nav-open"); $("navShade").hidden = true; }
$("navOpen").onclick = openNav;
$("navClose").onclick = closeNav;
$("navShade").onclick = closeNav;
// New project: every way to start, in one menu (it used to be split between the sidebar and the home screen)
const newMenu = $("newMenu"), navNew = $("navNew");
const closeNew = () => { newMenu.hidden = true; navNew.setAttribute("aria-expanded", "false"); };
navNew.onclick = (e) => {
  e.stopPropagation();
  const open = newMenu.hidden;
  newMenu.hidden = !open;
  navNew.setAttribute("aria-expanded", String(open));
  if (open) newMenu.querySelector("button").focus();
};
newMenu.onclick = (e) => {
  const b = e.target.closest("[data-new]");
  if (!b) return;
  closeNew();
  closeNav();
  const what = b.dataset.new;
  if (what === "file") { if (location.hash && location.hash !== "#/") location.hash = "#/"; $("file").click(); }
  else if (what === "fork") location.hash = "#/catalog";
  else if (what === "restore") openRestore();
  else if (what === "join") openJoin();
  else if (what === "demo") $("demoBtn").click();
};
newMenu.addEventListener("keydown", (e) => {
  const items = [...newMenu.querySelectorAll("button")];
  if (e.key === "Escape") { closeNew(); navNew.focus(); }
  else if (e.key === "ArrowDown" || e.key === "ArrowUp") {
    e.preventDefault();
    const i = items.indexOf(document.activeElement);
    items[(i + (e.key === "ArrowDown" ? 1 : items.length - 1)) % items.length].focus();
  }
});
document.addEventListener("click", (e) => { if (!newMenu.hidden && !e.target.closest(".nav-new-wrap")) closeNew(); });

/* ------------------------------------------------------------------ report a problem
   Always one click away, on every page: a new GitHub issue in the user's own browser (the window sends links there),
   already holding the version and this computer, and a report on the clipboard to paste in. The end of the log
   stays out of the address: too long, and it can hold the user's paths. */
const ISSUES_URL = "https://github.com/RetroReversing/decompdecomp/issues/new";
function reportLink() {
  const st = S.st || {};
  const body = ["**What happened?**", "", "", "**What did you expect?**", "", "", "**What were you doing?** (which game's platform, which screen)", "", "",
    "---", versionLine(st),
    "Paste the copied report here (decompdecomp put it on your clipboard when you clicked Report a problem).",
    "If it crashed or hung: drag the logs zip decompdecomp showed you here (or run `decomp diagnostics`)."].join("\n");
  $("reportLink").href = `${ISSUES_URL}?body=${encodeURIComponent(body)}`;
}
$("reportLink").addEventListener("click", () => {
  const log = fetch("/api/log").then((r) => r.text()).catch(() => "(the log couldn't be read)");
  copyText(log.then((text) => bugReport([`Page: ${location.hash || "#/"}`], text))).then((ok) => toast(ok
    ? "A new issue opens in your browser. A report is on your clipboard: paste it into the issue."
    : "A new issue opens in your browser. The report couldn't be copied: the log is at Settings → This computer."));
  // the logs, zipped, are what a crash or hang report needs: shown in the file manager to drag into the issue
  api("/api/diagnostics", { method: "POST" }).then((r) => toast(r.shown
    ? "Your logs are zipped (no keys, no personal folder names). Drag the zip that just appeared into the issue."
    : `Your logs are zipped at ${esc(r.path)}. Attach that file to the issue.`)).catch(() => {});
});

/* ------------------------------------------------------------------ the notification centre
   One feed for the whole app (/api/events): every project's news, each in its project's colour with its name, the
   agent and what happened. A burst (an agent's or the autopilot's run of matches) is one line that counts up ("+12
   more matches"). The feed starts where it is when the window opens: what happened before is history in the panel,
   never news. Two games with agents at work used to stall the window, then flood it with toasts of the past. */
const NOTIFY_POLL_MS = 2000;
const BURST_SECONDS = 30;  // the same kind of news from one project this close together is one line
const HISTORY_KEEP = 300;  // events the panel keeps
const NOTE_TOAST_MS = 6000, NOTE_TOASTS_SHOWN = 3;
const N = { last: null, polling: false, history: new Map(), live: [], unread: 0, loaded: false, loading: null, epoch: 0 };

/* The autopilot's summary ("20 of 95 functions matched from machine drafts") ends the burst of its own matches: one
   line, not a line of matches and another saying the same thing. */
const endsAutopilotRun = (g, ev) => ev.kind === "autopilot" && g.kind === "match" && !g.summary
  && g.events.every((e) => e.agent === AUTO) && ev.created_at - g.t <= BURST_SECONDS;
/* Events into lines: news of one kind from one project, close in time, is one line. Oldest first. */
function burstLines(events) {
  const lines = [];
  for (const ev of events) {
    const run = lines.findLast((x) => x.slug === ev.slug && x.kind === "match");
    if (run && endsAutopilotRun(run, ev)) { run.summary = ev; run.t = ev.created_at; continue; }
    const g = lines.findLast((x) => x.slug === ev.slug && x.kind === ev.kind);
    if (g && !g.summary && ev.created_at - g.t <= BURST_SECONDS) { g.events.push(ev); g.t = ev.created_at; continue; }
    lines.push({ slug: ev.slug, project: ev.project, kind: ev.kind, t: ev.created_at, events: [ev] });
  }
  return lines;
}
const MORE = { match: ["more match", "more matches"], link: ["more file linked", "more files linked"], reopen: ["more function reopened", "more functions reopened"] };
/* A line in words: the newest event of the burst, "+N more" for the rest (everything from the server is escaped). */
function noteHtml(g) {
  const ev = g.events[g.events.length - 1], who = esc(ev.agent || "an agent"), d = ev.detail || "";
  const fn = (name) => `<button type="button" class="fn" data-slug="${esc(g.slug)}" data-fn="${esc(name)}">${esc(name)}</button>`;
  const what = {
    match: () => `${who} matched ${fn(d)}`,
    link: () => `${esc(d)} is linked: the game builds from its C`,
    autopilot: () => `Autopilot: ${esc(d)}`,
    compiler: () => `Compiler: ${esc(d)}`,
    reopen: () => esc(d),
    regression: () => `Previously exact source failed recheck: ${fn(d)}. Open its last exact verification for changed inputs.`,
    not_c: () => esc(d),
    knowledge: () => `Agents agree on something every agent should know (${esc(d)})`,
    collab: () => esc(sentence(d)),
    import: () => `Game analysed: ${esc(d)}`,
    analysis: () => `Game analysed again: ${esc(d)}`,
    files: () => `${who} gave code without a source file one: ${esc(d)}`,
    paused: () => `${who} paused: ${esc(d)}`,
    stopped: () => `${who} stopped: ${esc(d)}`,
  }[g.kind] || (() => `${who} ${esc(g.kind)} ${esc(d)}`);
  if (g.summary) return `Autopilot: ${esc(g.summary.detail)}`;
  const n = g.events.length - 1, more = MORE[g.kind] || ["more", "more"];
  return `${what()}${n ? ` <span class="n-more">+${n.toLocaleString()} ${n === 1 ? more[0] : more[1]}</span>` : ""}`;
}
function noteLine(g, tag = "li") {
  const all = g.kind === "match" && g.events.length > 1
    ? `<details class="n-all"><summary>Which ones</summary><span>${g.events.map((e) => `<button type="button" class="fn" data-slug="${esc(g.slug)}" data-fn="${esc(e.detail)}">${esc(e.detail)}</button>`).join(" ")}</span></details>` : "";
  return `<${tag} class="note-line${g.kind === "paused" ? " bad" : ""}"><span class="swatch pc-${colourOf(g.slug)}" aria-hidden="true"></span>
    <span class="n-body"><span class="n-head"><a href="#/p/${esc(g.slug)}">${esc(g.project)}</a><time>${clock(g.t).slice(0, 5)}</time></span>
    <span class="n-text">${noteHtml(g)}</span>${tag === "li" ? all : ""}</span></${tag}>`;
}

/* Live news as toasts: a burst's toast counts up in place instead of a new toast per event. */
function showNews(events) {
  for (const g of burstLines(events)) {
    const key = g.slug + "\u0000" + g.kind;
    let t = N.live.find((x) => x.key === key && !x.g.summary && g.events[0].created_at - x.g.t <= BURST_SECONDS && x.el.isConnected);
    const run = g.kind === "autopilot" && N.live.find((x) => x.el.isConnected && x.g.slug === g.slug && endsAutopilotRun(x.g, g.events[0]));
    if (run) { run.g.summary = g.events[0]; run.g.t = g.t; t = run; }  // (its matches came in an earlier poll)
    else if (t) { t.g.events.push(...g.events); t.g.t = g.t; }
    else {
      N.unread++;
      t = { key, g, el: document.createElement("div") };
      t.el.className = "toast note";
      N.live.push(t);
      $("toasts").prepend(t.el);  // newest first, as toast() does
      const shown = N.live.filter((x) => x.el.isConnected);
      for (const old of shown.slice(0, Math.max(0, shown.length - NOTE_TOASTS_SHOWN))) old.el.remove();
    }
    t.el.innerHTML = noteLine(t.g, "div");
    clearTimeout(t.timer);
    const done = t;
    t.timer = setTimeout(() => { done.el.remove(); N.live = N.live.filter((x) => x !== done); }, NOTE_TOAST_MS);
  }
  markUnread();
}
function markUnread() {
  document.querySelectorAll(".notif-count").forEach((c) => { c.hidden = !N.unread; c.textContent = N.unread > 99 ? "99+" : N.unread; });
  document.querySelectorAll("[data-notif]").forEach((b) => b.setAttribute("aria-label", N.unread ? `Notifications, ${N.unread} new` : "Notifications"));
}

async function pollEvents() {
  if (N.polling) return;
  N.polling = true;
  const started = Date.now();
  let failed = false;
  try {
    const r = await api(`/api/events${N.last == null ? "" : `?after=${N.last}`}`);
    const first = N.last == null;
    N.last = r.last;
    if (first || !r.events.length) return;
    for (const ev of r.events) N.history.set(ev.id, ev);
    trimHistory();
    showNews(r.events);
    if (!$("notifPanel").hidden) renderNotes();
  } catch {  /* the app is restarting: the next poll carries on where this one stopped, a little later each time */
    failed = true;
  } finally {
    N.polling = false;
    N.delay = failed ? Math.min(NOTIFY_MAX_MS, Math.max(2 * (N.delay || NOTIFY_POLL_MS), 4000))
      : Math.max(NOTIFY_POLL_MS, Math.min(NOTIFY_MAX_MS, Date.now() - started));  // (a slow answer: ask less often)
  }
}
/* The feed's own timer: nothing is asked while the window is hidden (what happened meanwhile comes all at once when it
   shows again, from where the feed stopped), and errors or slow answers space the asks out. */
const NOTIFY_MAX_MS = 30000;
async function eventsTick() {
  if (!document.hidden) await pollEvents();
  setTimeout(eventsTick, document.hidden ? NOTIFY_MAX_MS : (N.delay || NOTIFY_POLL_MS));
}
document.addEventListener("visibilitychange", () => { if (!document.hidden) { pollEvents(); loadNav(true); } });
function trimHistory() {
  const ids = [...N.history.keys()].sort((a, b) => a - b);
  for (const id of ids.slice(0, Math.max(0, ids.length - HISTORY_KEEP))) N.history.delete(id);
}
function renderNotes() {
  const lines = burstLines([...N.history.values()].sort((a, b) => a.id - b.id)).reverse();
  $("notifClear").hidden = !lines.length;
  setHtml($("notifList"), lines.length ? lines.map((g) => noteLine(g)).join("")
    : `<li class="note-empty muted small">Nothing yet. Matches, paused agents and compiler news from all your projects show up here.</li>`);
}
async function openNotes() {
  $("notifPanel").hidden = false;
  document.querySelectorAll("[data-notif]").forEach((b) => b.setAttribute("aria-expanded", "true"));
  N.unread = 0; markUnread();
  for (const t of N.live) t.el.remove();  // (their news is in the panel now)
  N.live = [];
  renderNotes();
  $("notifClose").focus();
  if (N.loaded || N.loading) return;
  const epoch = N.epoch, log = $("notifLoading");
  log.hidden = false; showJobError(log, "");
  const finish = beginWork(log, "Loading recent events", []);
  N.loading = (async () => {
    try {
      const result = await api("/api/events?recent=1");
      if (epoch !== N.epoch) return; // Clear all while the request was in flight.
      for (const ev of result.events) N.history.set(ev.id, ev);
      N.loaded = true; trimHistory(); renderNotes();
      log.hidden = true;
    } catch (error) {
      if (epoch !== N.epoch) return;
      showJobError(log, error);
      const retry = document.createElement("button");
      retry.type = "button"; retry.textContent = "Retry loading events";
      retry.onclick = () => { retry.remove(); openNotes(); };
      log.append(retry);
    } finally { finish(); N.loading = null; }
  })();
  await N.loading;
}
function closeNotes(back = true) {
  if ($("notifPanel").hidden) return;
  $("notifPanel").hidden = true;
  document.querySelectorAll("[data-notif]").forEach((b) => b.setAttribute("aria-expanded", "false"));
  if (back) (S.notesFrom || document.querySelector("[data-notif]")).focus();
}
document.querySelectorAll("[data-notif]").forEach((b) => {
  b.onclick = (e) => { e.stopPropagation(); S.notesFrom = b; if ($("notifPanel").hidden) openNotes(); else closeNotes(); };
});
$("notifClose").onclick = () => closeNotes();
/* Clear all: the history up to the newest event goes, and stays gone after a restart (the server keeps where) */
$("notifClear").onclick = async () => {
  const upTo = Math.max(N.last || 0, ...N.history.keys());
  N.epoch++; N.loaded = true; $("notifLoading").hidden = true;
  N.history.clear();
  for (const t of N.live) t.el.remove();
  N.live = [];
  renderNotes();
  $("notifClose").focus();
  try { S.st.settings = await api("/api/settings", { method: "POST", body: { notes_cleared_to: upTo } }); } catch { /* back after a restart */ }
};
document.addEventListener("click", (e) => {
  if (!$("notifPanel").hidden && !e.target.closest("#notifPanel, [data-notif]")) closeNotes(false);
});
/* A function named in a notification: its project opens, then the function. */
const OPEN_WAIT_TRIES = 50, OPEN_WAIT_MS = 100;
async function openNoted(slug, name) {
  closeNotes(false);
  if (S.slug !== slug || $("project").hidden) location.hash = `#/p/${slug}`;
  for (let i = 0; i < OPEN_WAIT_TRIES && !(S.slug === slug && S.ov && S.ov.slug === slug); i++) await sleep(OPEN_WAIT_MS);
  if (S.slug === slug) openFn(name);
}
for (const box of [$("notifList"), $("toasts")]) {
  box.addEventListener("click", (e) => {
    const b = e.target.closest("button.fn[data-slug]");
    if (b) { e.preventDefault(); openNoted(b.dataset.slug, b.dataset.fn); return; }
    if (e.target.closest("a[href^='#/p/']")) closeNotes(false);
  });
}
setTimeout(eventsTick, NOTIFY_POLL_MS);

