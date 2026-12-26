"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ now working */
function spark(points, w = 240, h = 34) {
  const vals = points.filter((p) => p.score != null);
  if (!vals.length) return `<svg viewBox="0 0 ${w} ${h}"></svg>`;
  const max = Math.max(...vals.map((p) => p.score), 1);
  const step = vals.length > 1 ? w / (vals.length - 1) : 0;
  const pts = vals.map((p, i) => [i * step, 3 + (h - 6) * (p.score / max)]);
  const d = pts.map(([x, y], i) => `${i ? "L" : "M"}${x.toFixed(1)},${y.toFixed(1)}`).join("");
  const last = pts[pts.length - 1];
  const done = vals[vals.length - 1].score === 0;
  return `<svg viewBox="0 0 ${w} ${h}" preserveAspectRatio="none"><path d="${d}" fill="none" stroke="var(${done ? "--match" : "--work"})" stroke-width="1.6" vector-effect="non-scaling-stroke"/>
    <circle cx="${last[0]}" cy="${last[1]}" r="2.6" fill="var(${done ? "--match" : "--work"})"/></svg>`;
}

/* No compile yet: the agent is reading (the function, its file, look-alikes), for this long so far */
function reading(c) {
  const min = c.claimed_at ? Math.floor((Date.now() / 1000 - c.claimed_at) / 60) : 0;
  return min >= 1 ? `reading · ${min} min` : "reading";
}

function renderNow(claims) {
  const box = $("now");
  claims = claims.filter((c) => c.agent !== AUTO);
  if (!claims.length) { box.innerHTML = ""; return; }
  box.innerHTML = claims.map((c) => {
    const sc = S.scores.get(c.name) || [];
    const p = pctOf(c.best_score, c.n_insns);
    const [sym, unit] = c.name.split(/@(.*)/s);  // a fork's symbol@file: the symbol first, the file after it
    return `<div class="job" data-fn="${esc(c.name)}" role="button" tabindex="0" aria-label="${esc(c.name)}, ${esc(c.agent)} works on it"><div class="job-top"><span class="job-name" title="${esc(c.name)}">${esc(sym)}${unit ? `<small>@${esc(unit)}</small>` : ""}</span>${whoHtml(c.agent, "job-who")}</div>
      ${spark(sc)}<div class="job-foot"><span>${c.n_insns} insns · ${c.attempts} tries</span><b>${p == null ? reading(c) : pctText(p)}</b></div></div>`;
  }).join("");
  box.querySelectorAll(".job").forEach((j) => { j.onclick = () => openFn(j.dataset.fn); });
}

/* ------------------------------------------------------------------ agents on this project */
/* Every agent here is a helper this app runs (nobody connects from outside), each in one state: working on a function,
   waiting (why, until when), stopped (by whom) or paused on an error it can't get past (what to do). Its own last words
   are on its row; everything it said and did is one click in. */
const LIVE = ["starting", "working", "waiting"];
const FEED_KEEP = 400;  // lines of each helper's log kept here (the app keeps as many)
const ACTIVITY_ROWS = 300;  // lines "What's happening" keeps: older ones scroll away
const SAID_SHOWN = 1600, THOUGHT_SHOWN = 1200;  // characters of a helper's message and thought its log shows
const MAX_PER_SESSION = 20;  // functions a helper takes in one session, at most
const MAX_AT_ONCE = 8;
const MAX_PER_START = 24;  // helpers one start may begin in total (models × count), as on the server
const hhmm = (t) => clock(t).slice(0, 5);
const sentence = (text) => (text ? text[0].toUpperCase() + text.slice(1) : "");

function helperState(s, claim) {
  if (s.state === "working") return claim ? `Working on ${fnLink(claim.name)} · ${claim.attempts ? plural(claim.attempts, "compile") : reading(claim)}` : "Working: picking its next function";
  if (s.state === "starting") return s.why ? `Starting: ${esc(s.why)}` : "Starting…";
  if (s.state === "waiting") return `Waiting: ${esc(s.why || "a moment")}${s.until ? ` · carries on at ${hhmm(s.until)}` : ""}`;
  if (s.state === "paused") return `Paused: ${esc(s.why)}`;
  return s.stopped_by === "you" || !s.why ? "Stopped by you" : `Stopped: ${esc(s.why)}`;
}

/* What each model cost on this game (helper_sessions), now and then: which models to run more of. */
const COSTS_EVERY_MS = 30000;
const MODEL_ADVICE_KEY = "decomp-wtf-model-advice-";  // a project's dismissed models, by slug
const MODEL_ADVICE_MS = 24 * 60 * 60 * 1000;  // the advice covers the last day: a dismissal lasts as long
const MODEL_ADVICE_KEPT = 50;  // at most this many models remembered for a project
function dismissedModelAdvice(slug = S.slug, now = Date.now()) {
  try {
    const saved = JSON.parse(localStorage.getItem(MODEL_ADVICE_KEY + slug) || "{}");
    if (!saved || typeof saved !== "object" || Array.isArray(saved)) return {};
    const fresh = {};
    for (const [model, at] of Object.entries(saved)) {
      if (typeof at === "number" && Number.isFinite(at) && now - at < MODEL_ADVICE_MS) fresh[model] = at;
    }
    return fresh;
  } catch { return {}; }
}
function rememberDismissedModelAdvice(advice, slug = S.slug, now = Date.now()) {
  try {
    const dismissed = dismissedModelAdvice(slug, now);
    for (const { model } of advice) if (model) dismissed[model] = now;
    const kept = Object.entries(dismissed).sort(([, a], [, b]) => b - a).slice(0, MODEL_ADVICE_KEPT);
    localStorage.setItem(MODEL_ADVICE_KEY + slug, JSON.stringify(Object.fromEntries(kept)));
  } catch { /* storage off: it stays dismissed for this opening only */ }
}
function dismissModelAdvice() {
  if (!S.modelAdvice || !S.modelAdvice.length) return;
  rememberDismissedModelAdvice(S.modelAdvice);
  S.modelAdvice = [];
  $("modelAdvice").hidden = true;
  setHtml($("modelAdviceText"), "");
}
$("modelAdviceClose").onclick = dismissModelAdvice;
async function renderCosts(force = false) {
  if (!force && S.costsAt && Date.now() - S.costsAt < COSTS_EVERY_MS && S.costsSlug === S.slug) return;
  S.costsAt = Date.now(); S.costsSlug = S.slug;
  let rows;
  try { rows = await api(`/api/modelcosts?slug=${encodeURIComponent(S.slug)}`); } catch { return; }
  const box = $("modelCosts");
  $("costPanel").hidden = !rows.length;
  const per = (r) => r.matches ? (r.usd ? `${money(r.usd / r.matches)} a match` : `${Math.round(r.tokens / r.matches / 1000)}k tokens a match`) : "no match yet";
  setHtml(box, `<ul class="mini-list">${rows.map((r) => `<li><b>${esc(r.model || r.kind)}</b> <span class="muted small">${esc(r.kind)}</span>
      <span class="small">${r.matches.toLocaleString()} ${r.matches === 1 ? "match" : "matches"} · ${per(r)}${r.usd ? ` · ${money(r.usd)} in all` : ""}</span></li>`).join("")}</ul>`);
  // a model spinning here lately (agents.py spin_advice): advice to weigh, above the helpers it's about. #131: its
  // sentence carries counts that change as helpers work, so dismiss it by the model it is about; another model's
  // advice still shows, and after a day this model's may show again if it still applies.
  const advice = rows.filter((r) => r.advice && r.advice_model)
    .map((r) => ({ model: r.advice_model, text: r.advice }));
  const dismissed = dismissedModelAdvice();
  S.modelAdvice = advice.filter((a) => !(a.model in dismissed));
  $("modelAdvice").hidden = !S.modelAdvice.length;
  setHtml($("modelAdviceText"), S.modelAdvice.map((a) => `<p>${esc(a.text)}</p>`).join(""));
}

/* #99: helpers go between waiting and working all the time (compiling), and the rows swapped under the user's eye:
   decompiling then polishing, live ones before ended ones, then by name. Only starting or stopping one moves it. */
function sessionOrder(a, b) {
  const ended = (s) => (LIVE.includes(s.state) ? 0 : 1);
  return (a.task === "readable") - (b.task === "readable") || ended(a) - ended(b) || a.label.localeCompare(b.label);
}

function renderSessions(sessions) {
  renderCosts();
  const box = $("sessions");
  const board = new Map((S.stats?.agents || []).map((r) => [r.agent, r]));
  const running = sessions.filter((s) => LIVE.includes(s.state));
  const paused = sessions.filter((s) => s.state === "paused");
  $("stopAll").hidden = running.length < 2;
  $("restartPaused").hidden = paused.length === 0;
  $("restartPaused").textContent = paused.length ? `Restart all paused (${paused.length})` : "Restart all paused";
  $("removePaused").hidden = paused.length === 0;
  $("removePaused").textContent = paused.length ? `Remove paused (${paused.length})` : "Remove paused";
  // decompiling helpers, then polishing ones (task "readable"), each group under its heading when both are at work
  const sorted = [...sessions].sort(sessionOrder);
  const both = sorted.some((s) => s.task === "readable") && sorted.some((s) => s.task !== "readable");
  const html = sorted.map((s, i) => {
    const group = s.task === "readable" ? "Polishing" : "Decompiling";
    const head = both && (i === 0 || (sorted[i - 1].task === "readable") !== (s.task === "readable"))
      ? `<h3 class="session-group">${group}</h3>` : "";
    const claim = S.claims.find((c) => c.agent === s.agent);
    const dot = s.state === "paused" ? "err" : s.state === "working" ? "on" : s.state === "stopped" ? "" : "work";
    const live = LIVE.includes(s.state), id = esc(s.id), b = board.get(s.agent);
    const facts = [s.task === "readable" ? `<b>polishing</b>` : "", esc(s.kind_name), s.account_name ? `account: ${esc(s.account_name)}` : "", s.model ? esc(s.model) : "its default model", b && b.matched ? `<b class="ok">${b.matched} matched</b>` : "", b ? plural(b.compiles, "compile") : "",
      s.usd ? money(s.usd) : s.tokens ? `${(s.tokens / 1000).toFixed(0)}k tokens` : "", s.runs ? plural(s.runs, "session") : "",
      s.restarts ? `started again ${plural(s.restarts, "time")}` : "", live && s.started_at ? `since ${hhmm(s.started_at)}` : ""].filter(Boolean);
    const todo = s.todo ? `${sentence(s.todo.replace(/\.$/, ""))}.${s.state === "paused" ? " Then press Start again." : ""}` : "";
    return `${head}<div class="session${rowTint(s.agent)}" data-state="${esc(s.state)}"><div class="session-top"><span class="dot ${dot}"></span><b title="${esc(s.agent)}">${esc(s.label)}</b>
        ${live ? `<button class="ghost" data-stop="${id}" type="button">Stop</button>`
          : `<button class="ghost" data-again="${id}" type="button">Start again</button><button class="ghost" data-remove="${id}" type="button">Remove</button>`}</div>
      <span class="state ${s.state === "paused" ? "err" : ""}">${helperState(s, claim)}</span>
      ${todo ? `<span class="todo-line">${esc(todo)}</span>` : ""}
      ${s.last_message ? `<q class="said" title="${esc(s.last_message)}">${esc(s.last_message)}</q>` : ""}
      <span class="facts-line">${facts.join(" · ")}</span>
      <span class="row"><button class="link-btn" data-agent-prompts="${id}" type="button">Prompts</button>
      <button class="link-btn" data-agent-tools="${id}" type="button">Tools</button>
      <button class="link-btn" data-log="${id}" type="button" aria-pressed="${S.logFor === s.id}">${S.logFor === s.id ? "Back to everything" : "What it said and did"}</button></span></div>`;
  }).join("");
  setHtml(box, html);
  box.querySelectorAll(".fn").forEach((x) => { x.onclick = () => openFn(x.dataset.fn); });
  $("noSessions").hidden = sessions.length > 0;
  renderRoomAgents();
  const act = (sel, path, body) => box.querySelectorAll(sel).forEach((b) => {
    b.onclick = async () => {
      b.disabled = true;
      await api(path, { method: "POST", body: body(b) }).catch((e) => toast(esc(e.message), "err"));
      poll(false);
    };
  });
  act("[data-stop]", "/api/agents/stop", (b) => ({ id: b.dataset.stop }));
  act("[data-remove]", "/api/agents/stop", (b) => ({ id: b.dataset.remove, remove: true }));
  act("[data-again]", "/api/agents/restart", (b) => ({ id: b.dataset.again }));
  box.querySelectorAll('[data-agent-prompts]').forEach((b) => {
    b.onclick = () => showAgentPrompts(sessions.find((s) => s.id === b.dataset.agentPrompts));
  });
  box.querySelectorAll('[data-agent-tools]').forEach((b) => {
    b.onclick = () => showAgentTools(sessions.find((s) => s.id === b.dataset.agentTools));
  });
  box.querySelectorAll("[data-log]").forEach((b) => {
    b.onclick = () => { S.logFor = S.logFor === b.dataset.log ? null : b.dataset.log; renderLog(); renderSessions(S.sessions || []); };
  });
}
$("helperLogClose").onclick = () => { S.logFor = null; renderLog(); renderSessions(S.sessions || []); $("feedTitle").focus(); };
const clearing = new Set();  // the helpers whose log is being cleared: the button stays off until the answer
const canClear = (sid) => !clearing.has(sid) && !!(S.feeds[sid] || []).length;
$("helperLogClear").onclick = async () => {
  const sid = S.logFor, gen = S.gen;
  if (!sid || clearing.has(sid)) return;
  clearing.add(sid);
  $("helperLogClear").disabled = true;
  try {
    const res = await api("/api/agents/clear-log", { method: "POST", body: { id: sid } });
    if (gen !== S.gen) return;
    const seq = Number(res && res.seq) || 0;
    const cleared = (S.clearedSeq[sid] = Math.max(S.clearedSeq[sid] || 0, seq));
    S.seq[sid] = Math.max(S.seq[sid] || 0, cleared);
    S.feeds[sid] = (S.feeds[sid] || []).filter((f) => f.seq > cleared);
    if (S.logFor === sid) renderLog();
  } catch (e) {
    if (gen === S.gen) toast(esc(e.message), "err");
  } finally {
    clearing.delete(sid);
    if (S.logFor === sid) $("helperLogClear").disabled = !canClear(sid);
  }
};
$("stopAll").onclick = async () => {
  await api("/api/agents/stop", { method: "POST", body: { slug: S.slug } }).catch((e) => toast(esc(e.message), "err"));
  toast("Stopping every agent on this project.");
  poll(false);
};
$("restartPaused").onclick = async () => {
  const button = $("restartPaused");
  button.disabled = true;
  try {
    const { restarted, errors = [] } = await api("/api/agents/restart", { method: "POST", body: { slug: S.slug, restart_paused: true } });
    if (errors.length) {
      const shown = errors.slice(0, 3);
      const more = errors.length - shown.length;
      const summary = `${shown.join("; ")}${more ? `; ... and ${more} more` : ""}`;
      const msg = restarted
        ? `Restarted ${plural(restarted, "paused agent")}; ${errors.length} failed: ${summary}`
        : `Could not restart ${plural(errors.length, "paused agent")}: ${summary}`;
      toast(esc(msg), "err");
    } else {
      toast(`Restarted ${plural(restarted, "paused agent")}.`);
    }
  } catch (e) {
    toast(esc(e.message), "err");
  } finally {
    button.disabled = false;
    poll(false);
  }
};
$("removePaused").onclick = async () => {
  const button = $("removePaused");
  button.disabled = true;
  try {
    const { removed } = await api("/api/agents/stop", { method: "POST", body: { slug: S.slug, remove_paused: true } });
    toast(`Removed ${plural(removed, "paused agent")}.`);
    poll(false);
  } catch (e) {
    toast(esc(e.message), "err");
  } finally {
    button.disabled = false;
  }
};

/* ------------------------------------------------------------------ the launcher: agent, model, how many */
const LZ = { account: "", kind: null, model: "", customModel: false, apiSingleModel: null, apiCustomModel: "", models: [], multiple: false, endpointModels: {}, byKind: {}, count: 1, per: null, effort: "", task: "" };
const EFFORT_NAMES = { minimal: "Minimal", low: "Low", medium: "Medium", high: "High", xhigh: "Extra high", max: "Max" };
const effortField = (a) => (a.takes_effort ? `<label class="field"><span>Effort (how hard the model thinks, for models that offer it)</span><select data-f="effort">${[["", "Model's default"], ...(a.efforts || []).map((e) => [e, EFFORT_NAMES[e] || e])].map(([v, l]) => `<option value="${v}" ${effortOf(a) === v ? "selected" : ""}>${l}</option>`).join("")}</select></label>` : "");
// an agent that takes an effort (opencode 2, Claude Code) gets it with the model's name: provider/model#high. The
// launcher keeps the last one picked, which another agent may not offer (Claude Code's xhigh)
const effortOf = (a) => (a.takes_effort && (a.efforts || []).includes(LZ.effort) ? LZ.effort : "");
const withEffort = (a, model) => (effortOf(a) && model ? `${model.split("#")[0]}#${effortOf(a)}` : model);
function launcherInit() {
  if (LZ.kind || !S.st) return;
  const l = S.st.settings.launcher || {};
  const known = S.st.agents.find((a) => a.id === l.kind && (a.installed || a.uses_endpoints));
  // the recommended agent first (the API helper: decompdecomp runs its whole loop, and no other program's update
  // can break it)
  const first = S.st.agents.find((a) => a.recommended) || S.st.agents[0];
  LZ.kind = known ? known.id : first ? first.id : null;
  LZ.model = known && l.model !== "__all_models" ? (l.model || "") : "";
  LZ.models = known && Array.isArray(l.models) ? l.models.map((m) => typeof m === "string" ? m : ({ endpoint: String(m.endpoint), model: String(m.model) })) : [];
  LZ.multiple = !!(known && (l.multiple || l.model === "__all_models" || LZ.models.length));
  LZ.apiSingleModel = known && l.api_model ? { endpoint: String(l.api_model.endpoint), model: String(l.api_model.model) } : null;
  LZ.count = l.count || 1;
  LZ.account = l.account_id || "";
  const eps = S.st.settings.endpoints || [];
  LZ.eps = (l.endpoints || []).filter((id) => eps.some((e) => e.id === id));
  if (!LZ.eps.length && eps.length) LZ.eps = [eps[0].id];
  const live = new Set(eps.map((e) => e.id));
  LZ.models = LZ.models.filter((m) => typeof m === "string" || (m && live.has(m.endpoint)));
  if (LZ.apiSingleModel && !live.has(LZ.apiSingleModel.endpoint)) LZ.apiSingleModel = null;
}
function modelOptions(a) {
  const recent = (S.st.settings.recent_models || {})[a.id] || [];
  const opts = [{ id: "", name: a.uses_accounts && LZ.account ? "Account’s default" : a.default_model ? `Default · ${a.default_model}` : "Default", note: "" }];
  for (const m of a.models || []) opts.push({ id: m.id, name: m.name, note: m.note || "" });
  for (const r of recent) if (!opts.some((o) => o.id === r)) opts.push({ id: r, name: r, note: "used before" });
  opts.push({ id: "__multiple", name: "Multiple models", note: "" });
  opts.push({ id: "__other", name: "Another model…", note: "" });
  return opts;
}
function selectableModels(a) {
  if (a.uses_endpoints) {
    const eps = (S.st.settings.endpoints || []).filter((e) => (LZ.eps || []).includes(e.id));
    const listed = eps.flatMap((e) => (LZ.endpointModels[e.id] || []).map((m) => ({
      id: `${e.id}::${m.id}`, endpoint: e.id, model: m.id, name: `${e.name} · ${m.name}`,
    })));
    for (const chosen of LZ.models) if (typeof chosen === "object" && eps.some((e) => e.id === chosen.endpoint) &&
      !listed.some((m) => m.endpoint === chosen.endpoint && m.model === chosen.model)) {
      const endpoint = eps.find((e) => e.id === chosen.endpoint);
      listed.push({ id: `${chosen.endpoint}::${chosen.model}`, endpoint: chosen.endpoint, model: chosen.model,
        name: `${endpoint.name} · ${chosen.model}`, note: "typed model" });
    }
    return listed;
  }
  const listed = [...(a.models || [])];
  if (!listed.length) for (const model of LZ.models) if (typeof model === "string" && !listed.some((m) => m.id === model)) {
    listed.push({ id: model, name: model, note: "typed model" });
  }
  return listed;
}
function modelName(a, model) {
  if (!model) return "";
  const m = (a.models || []).find((x) => x.id === model);
  return m ? m.name : model;
}
function launchLabel(a, model, count, models = []) {
  let label;
  if (models.length) {
    const total = models.length * count;
    const effort = effortOf(a) ? ` · ${EFFORT_NAMES[effortOf(a)] || effortOf(a)}` : "";
    label = `Start ${models.length} ${models.length === 1 ? "model" : "models"}${effort} × ${count} = ${total} ${total === 1 ? "agent" : "agents"}`;
  } else if (a.uses_endpoints) {
    const picked = (S.st.settings.endpoints || []).filter((e) => (LZ.eps || []).includes(e.id));
    const single = LZ.apiSingleModel && (S.st.settings.endpoints || []).find((e) => e.id === LZ.apiSingleModel.endpoint);
    const shown = single ? [single] : picked;
    const eff = effortOf(a) ? ` · ${EFFORT_NAMES[effortOf(a)] || effortOf(a)}` : "";
    if (shown.length > 1) label = `Start ${count} across ${shown.length} endpoints${eff}`;
    else label = `Start ${shown[0] ? shown[0].name : "API model"}${single ? ` · ${LZ.apiSingleModel.model}` : ""}${eff}${count > 1 ? ` × ${count}` : ""}`;
  } else {
    label = `Start ${a.name}${model ? ` · ${modelName(a, model)}` : ""}${effortOf(a) && model ? ` · ${EFFORT_NAMES[effortOf(a)] || effortOf(a)}` : ""}${count > 1 ? ` × ${count}` : ""}`;
  }
  return models.length * count > MAX_PER_START
    ? `${label} — one start can begin at most ${MAX_PER_START} helpers: pick fewer models or fewer of each`
    : label;
}

async function startAgents(a, model, count, btn, extra = {}, models = []) {
  if (btn) btn.disabled = true;
  try {
    const options = { ...extra };
    if (a.uses_accounts && LZ.account) options.account_id = LZ.account;
    if (models.length) options.models = models;
    if (LZ.multiple) options.multiple_models = true;
    else if (model && !a.uses_endpoints) options.model = withEffort(a, model);
    if ((a.uses_endpoints || models.length) && effortOf(a)) options.effort = effortOf(a);
    else if (effortOf(a) && !model && !models.length) throw new Error("pick a model to set its effort");
    if (LZ.per) options.per_session = LZ.per;
    if (LZ.task) options.task = LZ.task;
    await api("/api/agents/start", { method: "POST", body: { kind: a.id, slug: S.slug, count, options } });
    S.st.settings.launcher = { account_id: options.account_id || "", kind: a.id, model: model || "", models, multiple: LZ.multiple, count,
      ...(a.uses_endpoints && LZ.apiSingleModel ? { api_model: LZ.apiSingleModel } : {}),
      ...(a.uses_endpoints ? { endpoints: LZ.eps || [] } : {}) };
    if (model && !a.uses_endpoints) {
      const rec = (S.st.settings.recent_models ||= {});
      rec[a.id] = [model, ...(rec[a.id] || []).filter((m) => m !== model)].slice(0, 8);
    }
    hideLaunch();
    const total = LZ.multiple ? models.length * count : count;
    toast(`${esc(a.uses_endpoints ? "Your API model" : a.name)}: ${total} ${total === 1 ? "agent is" : "agents are"} starting. ${LZ.task === "readable" ? "Matched functions get real names, types and a comment, one by one" : "Watch the map fill in"}; Agents says what each one does.`, "match");
    poll(false);
    loadNav();
  } catch (e) { toast(esc(e.message), "err"); } finally { if (btn) btn.disabled = false; }
}

/* The launcher, in the header's Start agents popover: the one place agents start from. `compact`: an API endpoint
   typed in here asks only what starting needs (the rest is on Agents & models). */
const TASKS = [["", "Decompile", "match functions the game has, byte for byte"],
  ["readable", "Polish matched code", "give matched functions real names, types and a comment; they still match"]];
const POLISH_FROM_SHARE = 0.5;  // polishing comes once most of the work is matching: before that, agents decompile
// of the game's own code (cFunctions, as the header counts): an Xbox game whose 33 functions all matched had no Polish
// to choose, its 241 set-aside ones (library code, assembly) counted against it
const polishOffered = (ov) => !!ov && cFunctions(ov) > 0 && ov.matched >= cFunctions(ov) * POLISH_FROM_SHARE;
function renderLauncher(box, compact = true) {
  if (!box || !S.st) return;
  launcherInit();
  const list = [...S.st.agents].sort((x, y) => y.recommended - x.recommended);
  const a = list.find((x) => x.id === LZ.kind) || list[0];
  const kinds = list.map((x) => `<button type="button" class="lz-kind ${x.id === a.id ? "on" : ""}" data-k="${esc(x.id)}">
      <b>${esc(x.name)}</b><span>${x.uses_endpoints ? `${x.recommended ? "Recommended · " : ""}any model with an API key` : x.installed ? esc(x.version ? x.version.replace(/\s*\(.*\)/, "") : x.vendor) : "not installed"}</span>
      ${x.installed || x.uses_endpoints ? "" : `<em>install</em>`}</button>`).join("");
  let body = "";
  if (!a.installed) {
    body = `<p class="small"><b>${esc(a.name)}</b> isn't installed on this computer.${a.needs ? ` It needs ${esc(a.needs)} first.` : ""}</p>
      ${a.install ? cmdBox(a.install) : ""}
      <div class="row"><button class="primary" data-act="install" type="button" ${a.needs ? "disabled" : ""}>Install it for me</button><button class="link-btn" data-act="detect" type="button">Installed it already? Look again</button><a class="link small" href="${esc(a.docs)}" target="_blank" rel="noopener">About ${esc(a.name)}</a></div>
      <p class="muted small">${esc(a.signin)}</p><pre class="joblog" data-log hidden></pre>`;
  } else if (a.uses_endpoints) {
    const eps = S.st.settings.endpoints || [];
    const why = `<p class="muted small">The app talks to the model itself: nothing else to install, and no other program's update can break it. Anthropic and any OpenAI-compatible provider work (OpenAI, DeepSeek, OpenRouter), or a model on this computer; you pay your provider for what it uses.</p>`;
    LZ.eps = (LZ.eps || []).filter((id) => eps.some((e) => e.id === id));
    const live = new Set(eps.map((e) => e.id));
    LZ.models = LZ.models.filter((m) => typeof m === "object" && live.has(m.endpoint));
    if (LZ.apiSingleModel && !live.has(LZ.apiSingleModel.endpoint)) LZ.apiSingleModel = null;
    for (const e of eps) if (LZ.eps.includes(e.id) && !LZ.endpointModels[`loaded:${e.id}`] && !LZ.endpointModels[`loading:${e.id}`]) {
      LZ.endpointModels[`loading:${e.id}`] = true;
      api(`/api/endpoints/models?id=${encodeURIComponent(e.id)}`).then((result) => {
        LZ.endpointModels[e.id] = result.models || [];
        LZ.endpointModels[`loaded:${e.id}`] = true;
        if (box.isConnected) renderLauncher(box, compact);
      }).catch(() => { LZ.endpointModels[e.id] = []; LZ.endpointModels[`loaded:${e.id}`] = true; if (box.isConnected) renderLauncher(box, compact); });
    }
    body = eps.length && !LZ.adding ? `<div class="ep-pick">${eps.map((e) => `<label class="check inline"><input type="checkbox" data-ep="${esc(e.id)}" ${LZ.eps.includes(e.id) ? "checked" : ""}>
        <span><b>${esc(e.name)}</b> <span class="mono small">${esc(e.model)}</span><br><span class="muted small mono">${esc(hostOf(e.base_url))}${e.max_sessions ? ` · at most ${e.max_sessions} at once` : ""}</span></span></label>`).join("")}</div>
      <p class="muted small">${eps.length > 1 ? "Tick several to spread the sessions across them. " : ""}<a class="link" href="#/agents">Manage endpoints</a> · <button type="button" class="link-btn" data-act="add-ep">Add one</button></p>`
      : `<div class="lz-fields">${endpointFields({ provider: "deepseek" }, compact)}</div>${eps.length ? `<p class="muted small"><button type="button" class="link-btn" data-act="pick-ep">Back to your endpoints</button></p>` : ""}`;
    const apiModels = selectableModels(a);
    const singleOptions = [{ id: "", name: `Default · ${eps.find((e) => LZ.eps.includes(e.id))?.model || "endpoint model"}` },
      ...apiModels.map((m) => ({ id: m.id, name: m.name })), { id: "__multiple", name: "Multiple models" }, { id: "__other", name: "Another model…" }];
    const selectedApi = LZ.apiSingleModel ? `${LZ.apiSingleModel.endpoint}::${LZ.apiSingleModel.model}` : "";
    const singleCustom = LZ.apiSingleModel && !apiModels.some((m) => m.id === selectedApi);
    body = why + body + (eps.length && !LZ.adding ? `<label class="field"><span>Model</span><select data-f="api-model">${singleOptions.map((o) => `<option value="${esc(o.id)}" ${(LZ.multiple ? o.id === "__multiple" : singleCustom ? o.id === "__other" : o.id === selectedApi) ? "selected" : ""}>${esc(o.name)}</option>`).join("")}</select></label>
      ${LZ.multiple ? `<div class="field"><span>Choose models</span><div class="lz-models">${apiModels.map((m) => `<label class="check inline"><input type="checkbox" data-model-choice="${esc(m.id)}" ${LZ.models.some((x) => x.endpoint === m.endpoint && x.model === m.model) ? "checked" : ""}><span>${esc(m.name)}</span></label>`).join("")}</div>${apiModels.length ? `<span class="muted small" data-model-limit>Each selected model gets ${LZ.count} session${LZ.count === 1 ? "" : "s"}.</span>` : `<span class="muted small">Model listing unavailable; type a model name below and add it for the selected endpoints.</span>`}</div>` : ""}
      ${!LZ.multiple && (singleCustom || LZ.apiCustomModel) ? `<input data-f="api-custom" class="mono lz-custom" placeholder="API model name" value="${esc(LZ.apiCustomModel || LZ.apiSingleModel?.model || "")}">` : ""}
      ${LZ.multiple ? `<div class="row"><input data-f="api-custom" class="mono" placeholder="API model name"><button type="button" class="ghost small-btn" data-act="add-api-model">Add model to selected endpoints</button></div>` : ""}${effortField(a)}` : "");
  } else {
    const opts = modelOptions(a), available = selectableModels(a);
    const known = opts.some((o) => o.id === LZ.model);
    const custom = LZ.customModel || (!known && !!LZ.model);
    LZ.models = LZ.models.filter((id) => available.some((m) => m.id === id));
    body = `<label class="field"><span>Model</span><select data-f="model">${opts.map((o) => `<option value="${esc(o.id)}" ${(!LZ.multiple && (custom ? o.id === "__other" : o.id === LZ.model)) || (LZ.multiple && o.id === "__multiple") ? "selected" : ""}>${esc(o.name)}${o.note ? ` — ${esc(o.note)}` : ""}</option>`).join("")}</select></label>
      ${LZ.multiple ? `<div class="field"><span>Choose models</span><div class="lz-models">${available.map((m) => `<label class="check inline"><input type="checkbox" data-model-choice="${esc(m.id)}" ${LZ.models.includes(m.id) ? "checked" : ""}><span><b>${esc(m.name)}</b>${m.note ? ` <span class="muted small">${esc(m.note)}</span>` : ""}</span></label>`).join("")}</div>
      <span class="muted small" data-model-limit>Each selected model gets ${LZ.count} session${LZ.count === 1 ? "" : "s"}.</span>
      ${!(a.models || []).length ? `<div class="row"><input data-f="manual-model" class="mono" placeholder="Model name"><button type="button" class="ghost small-btn" data-act="add-cli-model">Add model</button></div>` : ""}</div>` : ""}
      <input data-f="custom" class="mono lz-custom" placeholder="model name, as ${esc(a.name)} calls it" value="${custom ? esc(LZ.model) : ""}" ${custom ? "" : "hidden"}>
      ${effortField(a)}`;
  }
  if (a.uses_accounts && a.installed) {
    const accounts = (S.st.settings.agent_accounts || []).filter((p) => p.kind === a.id);
    const missing = LZ.account && !accounts.some((p) => p.id === LZ.account);
    body = `<label class="field"><span>Account</span><select data-f="account"><option value="" ${!LZ.account ? "selected" : ""}>Default sign-in</option>
      ${missing ? `<option value="${esc(LZ.account)}" selected>Account removed — choose another</option>` : ""}
      ${accounts.map((p) => `<option value="${esc(p.id)}" ${p.id === LZ.account ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select>
      <span class="muted small">Add accounts under ${esc(a.name)} → Additional accounts on Agents &amp; models. Start another group to use a different account.</span></label>` + body;
  }
  const ready = a.installed;
  // helpers can also polish matched C (app/readable.py), once half the game matches
  const tasks = polishOffered(S.ov) ?`<div class="field"><span>What they do</span><div class="seg" role="radiogroup" aria-label="What they do">${
    TASKS.map(([k, label, what]) => `<button type="button" role="radio" aria-checked="${LZ.task === k}" class="${LZ.task === k ? "on" : ""}" data-task="${k}" title="${what}">${label}</button>`).join("")}</div>
    <span class="muted small">${esc(TASKS.find(([k]) => k === LZ.task)[2])}</span></div>` : "";
  if (!tasks) LZ.task = "";
  box.innerHTML = `${tasks}<div class="lz-kinds">${kinds}</div>
    <div class="lz-body">${body}
      ${ready ? `<div class="lz-row">
        <div class="field"><span>How many</span><span class="stepper"><button type="button" data-step="-1">−</button><output>${LZ.count}</output><button type="button" data-step="1">+</button></span></div>
        <label class="field"><span>Functions per session</span><input data-f="per" type="number" min="1" max="${MAX_PER_SESSION}" value="${LZ.per || S.st.settings.per_session}"></label>
        <span class="grow"></span>
        <button class="primary" data-act="start" type="button">${esc(launchLabel(a, LZ.model, LZ.count, LZ.models))}</button></div>
        <p class="muted small">${a.uses_endpoints ? "A built-in agent loop drives the model through the decomp tools." : esc(a.signin)} Each agent takes a different function; a fresh session every few functions keeps its context small.</p>` : ""}
    </div>`;
  wireCopies(box);
  const account = box.querySelector('[data-f="account"]');
  if (account) account.onchange = () => { LZ.account = account.value; renderLauncher(box, compact); };
  const rerender = () => renderLauncher(box, compact);
  box.querySelectorAll("[data-task]").forEach((b) => { b.onclick = () => { LZ.task = b.dataset.task; rerender(); }; });
  box.querySelectorAll(".lz-kind").forEach((b) => { b.onclick = () => {
    LZ.byKind[LZ.kind] = { model: LZ.model, customModel: LZ.customModel, apiSingleModel: LZ.apiSingleModel,
      apiCustomModel: LZ.apiCustomModel, models: LZ.models, multiple: LZ.multiple, eps: LZ.eps };
    LZ.kind = b.dataset.k;
    const cached = LZ.byKind[LZ.kind];
    if (cached) {
      Object.assign(LZ, cached);
      rerender();
      return;
    }
    const saved = S.st.settings.launcher || {};
    LZ.model = saved.kind === LZ.kind && saved.model !== "__all_models" ? saved.model || "" : "";
    LZ.customModel = false;
    LZ.apiSingleModel = saved.kind === LZ.kind && saved.api_model ? { ...saved.api_model } : null;
    LZ.models = saved.kind === LZ.kind && Array.isArray(saved.models) ? saved.models.map((m) => typeof m === "string" ? m : ({ endpoint: String(m.endpoint), model: String(m.model) })) : [];
    LZ.multiple = saved.kind === LZ.kind && !!(saved.multiple || LZ.models.length);
    rerender();
  }; });
  const sel = box.querySelector('select[data-f="model"]'), custom = box.querySelector('[data-f="custom"]');
  const apiSel = box.querySelector('[data-f="api-model"]');
  const label = () => {
    const btn = box.querySelector('[data-act="start"]');
    if (btn) {
      btn.textContent = launchLabel(a, LZ.model, LZ.count, LZ.models);
      const total = (LZ.multiple ? LZ.models.length : 1) * LZ.count;
      btn.disabled = (LZ.multiple && !LZ.models.length) || total > MAX_PER_START;
    }
    const limit = box.querySelector("[data-model-limit]");
    if (limit) limit.textContent = `Each selected model gets ${LZ.count} session${LZ.count === 1 ? "" : "s"}.`;
    box.querySelectorAll("[data-model-choice]").forEach((c) => { c.disabled = !!LZ.model; });
  };
  label();
  if (sel) sel.onchange = () => {
    LZ.multiple = sel.value === "__multiple";
    if (!LZ.multiple) LZ.models = [];
    if (sel.value === "__other") { LZ.customModel = true; LZ.model = ""; }
    else { LZ.customModel = false; LZ.model = LZ.multiple ? "" : sel.value; }
    rerender();
    label();
  };
  if (custom) custom.oninput = () => { LZ.customModel = true; LZ.model = custom.value.trim(); label(); };
  if (apiSel) apiSel.onchange = () => {
    LZ.multiple = apiSel.value === "__multiple";
    LZ.model = "";
    LZ.models = [];
    LZ.apiCustomModel = "";
    if (apiSel.value === "__other") LZ.apiSingleModel = { endpoint: (LZ.eps || [])[0] || "", model: "" };
    else if (apiSel.value) {
      const item = selectableModels(a).find((m) => m.id === apiSel.value);
      LZ.apiSingleModel = item ? { endpoint: item.endpoint, model: item.model } : null;
    } else LZ.apiSingleModel = null;
    rerender();
  };
  const apiCustom = box.querySelector('[data-f="api-custom"]');
  if (apiCustom && !LZ.multiple) apiCustom.oninput = () => {
    LZ.apiCustomModel = apiCustom.value.trim();
    if (LZ.apiSingleModel) LZ.apiSingleModel.model = LZ.apiCustomModel;
  };
  box.querySelectorAll("[data-model-choice]").forEach((c) => {
    c.onchange = () => {
      LZ.models = [...box.querySelectorAll("[data-model-choice]:checked")].map((x) => {
        const item = selectableModels(a).find((m) => m.id === x.dataset.modelChoice);
        return a.uses_endpoints ? { endpoint: item.endpoint, model: item.model } : x.dataset.modelChoice;
      });
      label();
    };
  });
  const eff = box.querySelector('[data-f="effort"]');
  if (eff) eff.onchange = () => { LZ.effort = eff.value; label(); };
  box.querySelectorAll("[data-step]").forEach((b) => { b.onclick = () => { LZ.count = Math.max(1, Math.min(MAX_AT_ONCE, LZ.count + Number(b.dataset.step))); box.querySelector(".stepper output").textContent = LZ.count; label(); }; });
  const per = box.querySelector('[data-f="per"]');
  if (per) per.onchange = () => { LZ.per = Math.max(1, Math.min(MAX_PER_SESSION, Number(per.value) || S.st.settings.per_session)); };
  wireEndpointFields(box);
  box.querySelectorAll("[data-ep]").forEach((c) => { c.onchange = () => {
    LZ.eps = [...box.querySelectorAll("[data-ep]:checked")].map((x) => x.dataset.ep);
    LZ.models = LZ.models.filter((m) => LZ.eps.includes(m.endpoint));
    if (LZ.apiSingleModel && !LZ.eps.includes(LZ.apiSingleModel.endpoint)) LZ.apiSingleModel = null;
    rerender();
  }; });
  const addModel = box.querySelector('[data-act="add-api-model"]');
  if (addModel) addModel.onclick = () => {
    const name = box.querySelector('[data-f="api-custom"]').value.trim();
    if (!name) return toast("Type an API model name first.", "err");
    for (const endpoint of LZ.eps || []) if (!LZ.models.some((m) => m.endpoint === endpoint && m.model === name)) LZ.models.push({ endpoint, model: name });
    const input = box.querySelector('[data-f="api-custom"]');
    if (input) input.value = "";
    rerender();
  };
  const addCliModel = box.querySelector('[data-act="add-cli-model"]');
  if (addCliModel) addCliModel.onclick = () => {
    const input = box.querySelector('[data-f="manual-model"]'), model = input.value.trim();
    if (!model) return toast("Type a model name first.", "err");
    if (!LZ.models.includes(model)) LZ.models.push(model);
    rerender();
  };
  const addEp = box.querySelector('[data-act="add-ep"]'), pickEp = box.querySelector('[data-act="pick-ep"]');
  if (addEp) addEp.onclick = () => { LZ.adding = true; rerender(); };
  if (pickEp) pickEp.onclick = () => { LZ.adding = false; rerender(); };
  const inst = box.querySelector('[data-act="install"]');
  if (inst) inst.onclick = async () => {
    const log = box.querySelector("[data-log]");
    showJobError(log, "");
    const finish = beginWork(log, "Installing agent", [inst], "Agent installed.");
    try {
      const { job } = await api("/api/agents/install", { method: "POST", body: { kind: a.id } });
      await followJob(job, log);
      toast(`${esc(a.name)} installed. ${esc(a.signin)}`, "match");
      await loadState();
      rerender();
    } catch (e) { showJobError(log, e.message); inst.disabled = false; } finally { finish(); }
  };
  const again = box.querySelector('[data-act="detect"]');
  if (again) again.onclick = async () => {
    again.disabled = true;
    await api("/api/agents/detect", { method: "POST" }).catch((e) => toast(esc(e.message), "err"));
    await loadState();  // (it asks again by itself until the look is done)
  };
  const go = box.querySelector('[data-act="start"]');
  if (go) go.onclick = async () => {
    if (a.uses_endpoints) {
      if (box.querySelector('[data-f="prov"]')) {  // a new endpoint, typed in here: saved, then started on
        const before = new Set((S.st.settings.endpoints || []).map((e) => e.id));
        try { S.st.settings = await api("/api/settings", { method: "POST", body: { endpoint: endpointData(box) } }); } catch (e) { return toast(esc(e.message), "err"); }
        const added = (S.st.settings.endpoints || []).find((e) => !before.has(e.id));
        LZ.eps = added ? [added.id] : LZ.eps;
        LZ.adding = false;
      }
      if (!(LZ.eps || []).length) return toast("Tick an endpoint to start on.", "err");
      if (LZ.multiple) return startAgents(a, "", LZ.count, go, {}, LZ.models);
      if (LZ.apiSingleModel) {
        if (!LZ.apiSingleModel.model.trim()) return toast("Choose or type an API model name.", "err");
        return startAgents(a, "", LZ.count, go, { endpoints: [LZ.apiSingleModel.endpoint], model: LZ.apiSingleModel.model });
      }
      return startAgents(a, "", LZ.count, go, { endpoints: LZ.eps });
    }
    startAgents(a, LZ.model, LZ.count, go, {}, LZ.models);
  };
}

/* API endpoints: OpenAI-compatible servers (DeepSeek, a llama.cpp box on the network...) and Anthropic's own API, each
   with its own address, model and key. The same fields in the launcher and on the Agents & models page. */
function hostOf(url) { return String(url || "").replace(/^\w+:\/\//, "").split("/")[0]; }
function endpointFields(e, compact = false) {
  const presets = S.st.api_presets, prov = presets[e.provider] ? e.provider : "custom";
  return `<label class="field"><span>Provider</span><select data-f="prov">${Object.entries(presets).map(([k, p]) => `<option value="${k}" ${k === prov ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></label>
    <label class="field"><span>Model</span><input data-f="model" class="mono" value="${esc(e.model || presets[prov].model)}"></label>
    <label class="field wide"><span>API address</span><input data-f="base" class="mono" value="${esc(e.base_url || presets[prov].base_url)}" placeholder="http://gpu-box:8080/v1"></label>
    <label class="field wide"><span>API key (stored only on this computer, sent only to this address)</span><input data-f="key" type="password" placeholder="${e.has_key ? esc(e.api_key) : "paste your key (none for local models)"}" autocomplete="off"></label>
    ${compact ? "" : `<label class="field"><span>Name</span><input data-f="name" value="${esc(e.id ? e.name : "")}" placeholder="${esc(e.id ? e.name : "e.g. gpu-box")}"></label>
    <label class="field"><span>Context size (tokens)</span><input data-f="ctx" class="mono" inputmode="numeric" placeholder="automatic" value="${esc(String(e.context_tokens || ""))}"></label>
    <label class="field"><span>Sessions at once</span><input data-f="max" class="mono" inputmode="numeric" placeholder="no limit" value="${esc(String(e.max_sessions || ""))}"></label>`}`;
}
function wireEndpointFields(box) {
  box.querySelectorAll('[data-f="prov"]').forEach((sel) => {
    sel.onchange = () => {
      const p = S.st.api_presets[sel.value], scope = sel.closest(".ep-card, .lz-fields") || box;
      scope.querySelector('[data-f="model"]').value = p.model;
      scope.querySelector('[data-f="base"]').value = p.base_url;
    };
  });
}
function endpointData(scope, id = "") {
  const f = (k) => scope.querySelector(`[data-f="${k}"]`);
  const out = { provider: f("prov").value, base_url: f("base").value, model: f("model").value, api_key: f("key").value };
  if (id) out.id = id;
  if (f("name")) Object.assign(out, { name: f("name").value, context_tokens: f("ctx").value, max_sessions: f("max").value });
  return out;
}

function showLaunch() {
  if (!S.st || !S.slug) return;
  $("launchPop").hidden = false;
  $("phStart").setAttribute("aria-expanded", "true");
  renderLauncher($("launchPopBody"));
  $("launchPopBody").querySelector("button, input, select")?.focus();
}
function hideLaunch(back = false) {
  if ($("launchPop").hidden) return;
  $("launchPop").hidden = true;
  $("phStart").setAttribute("aria-expanded", "false");
  if (back) $("phStart").focus();
}
$("phStart").onclick = (e) => { e.stopPropagation(); if ($("launchPop").hidden) showLaunch(); else hideLaunch(); };
// (the path as clicked: choosing an agent re-renders the popover, so the clicked tile isn't in the page any more)
document.addEventListener("click", (e) => {
  if (!$("launchPop").hidden && !e.composedPath().some((el) => el.classList && el.classList.contains("pop-wrap"))) hideLaunch();
});

/* ------------------------------------------------------------------ which computer */
/* Decompiling together: each computer has a colour, on its agents' names everywhere, so in a busy room you see who
   does what. A name says whose agent it is: the host's are plain on the host (claude-1) and "@claude-1" on a guest;
   a member's are "alex.claude-1" on the host and "@alex.claude-1" on another guest; your own are always plain. The
   host first, then the members in the order they joined: the same colours on every computer. */
const HOST_COMPUTER = "\u0000host";
function computerOf(agent) {
  const room = S.ov && S.ov.room;
  if (!room || !agent || agent === AUTO) return null;
  const remote = agent.startsWith("@"), name = remote ? agent.slice(1) : agent;
  // (a member's name has no dot, a model's may: opencode-deepseek-v4.1-flash-1 is the host's own)
  const member = name.slice(0, Math.max(0, name.indexOf(".")));
  if (member && (room.members || []).some((m) => m.name === member)) return member;
  return remote || room.role === "host" ? HOST_COMPUTER : room.member;
}
function computerColour(c) {
  if (c == null) return null;
  if (c === HOST_COMPUTER) return 0;
  const i = (S.ov.room.members || []).findIndex((m) => m.name === c);
  return i < 0 ? null : (i + 1) % PROJECT_COLOURS;
}
// a whole row in its computer's colour (a feed line, a helper's card): the name alone was lost in a busy feed
function rowTint(agent) {
  const c = computerColour(computerOf(agent));
  return c == null ? "" : ` tint-row pc-${c}`;
}
/* The room reopens a few seconds after the app starts, and members join: lines drawn before had no colour, or an
   old one. Each line keeps its agent, and takes its colour again when the room changes (renderHeader). */
function retintFeed() {
  $("activity").querySelectorAll("li").forEach((li) => {
    li.className = li.className.replace(/ ?tint-row pc-\d/g, "") + rowTint(li.dataset.agent);
  });
}
function whoHtml(agent, cls = "who") {
  const c = computerColour(computerOf(agent));
  return `<span class="${cls}${c == null ? "" : ` tint pc-${c}`}" title="${esc(agent || "")}">${esc(agent || "")}</span>`;
}

/* The room's other computers and what their agents are on (each computer's own helpers are on its own screen): the
   host sees its guests', a guest sees the host's and the other guests'. */
function renderRoomAgents() {
  const box = $("roomAgents"), room = S.ov && S.ov.room;
  const mine = room && (room.role === "host" ? HOST_COMPUTER : room.member);
  const computers = !room ? [] : [
    ...(room.role === "guest" ? [{ key: HOST_COMPUTER, name: "Host", online: room.connected }] : []),
    ...(room.members || []).map((m) => ({ key: m.name, name: m.name, online: m.online, matched: m.matched })),
  ].filter((c) => c.key !== mine);
  $("roomPanel").hidden = !computers.length;
  if (!computers.length) return;
  setHtml(box, computers.map((c) => {
    const jobs = S.claims.filter((j) => computerOf(j.agent) === c.key), col = computerColour(c.key);
    return `<div class="line-item"><span class="swatch${col == null ? "" : ` pc-${col}`}" aria-hidden="true"></span><div class="txt"><b>${esc(c.name)}</b>
      <span>${c.online ? "online" : "away"}${c.matched ? ` · ${c.matched} matched` : ""}</span>
      ${jobs.length ? jobs.map((j) => `<span class="room-job">${whoHtml(j.agent)} on ${fnLink(j.name)}${j.attempts ? ` · ${plural(j.attempts, "compile")}` : ""}</span>`).join("")
        : `<span class="room-job">no agent working right now</span>`}</div></div>`;
  }).join(""));
  box.querySelectorAll(".fn").forEach((x) => { x.onclick = () => openFn(x.dataset.fn); });
}

/* ------------------------------------------------------------------ feeds */
// a button, so the keyboard reaches every function named on the page
function fnLink(name) { return `<button type="button" class="fn" data-fn="${esc(name)}">${esc(name)}</button>`; }
function eventHtml(ev) {
  const who = whoHtml(ev.agent);
  const d = ev.detail || "";
  switch (ev.kind) {
    case "claim": return `${who} started ${fnLink(d)}`;
    case "polish": return `${who} started polishing ${fnLink(d)} ${POLISH_TAG}`;
    case "readable": return `<span class="ok">✎</span> ${who} polished ${fnLink(d)} ${POLISH_TAG}`;
    // a source file tidied once its functions are polished (app/readable.py: its types, names and declarations)
    case "tidy": return `${who} started tidying ${esc(d)} ${POLISH_TAG}`;
    case "tidied": return `<span class="ok">✎</span> ${who} tidied ${esc(d)} ${POLISH_TAG}`;
    case "tidy_summary": return `${who}: ${esc(d)} ${POLISH_TAG}`;
    case "match": return `<span class="ok">✓</span> ${who} matched ${fnLink(d)}`;
    case "link": return `<span class="ok">🔗</span> ${esc(d)} is linked: the game builds from its C, byte for byte`;
    case "release": return `${who} set ${fnLink(d)} aside, with notes for the next agent`;
    // (#55: a release before compile_and_diff's move-on rule says so is refused, with what to try instead)
    case "release_pushed": return `${who} wanted to give up ${fnLink(d)} too early, and was told to compile it or stop`;
    case "expired": return `${fnLink(d)} was left unfinished`;
    case "freed": return d ? `${fnLink(d)} is free again: ${who} stopped` : `${who} stopped`;
    case "context": return `${who} updated ${ev.agent ? "shared code" : "context"}: ${esc(d)}`;
    case "source": return `${who} updated ${esc(d)}`;
    case "rename": return `${who} renamed ${esc(d)}`;
    case "split": return `${who} split ${esc(d)}`;
    case "files": return `${who ? who + " " : ""}gave code without a source file one: ${esc(d)}`;
    case "import": return `ROM analysed: ${esc(d)}`;
    case "compiler": return `compiler set to ${esc(d)}`;
    case "collab": return esc(d);
    case "paused": return `<span class="bad">${who} paused: ${esc(d)}</span>`;
    case "stopped": return `${who} stopped: ${esc(d)}`;
    case "autopilot": return `<span class="who">autopilot</span> ${esc(d)}`;
    case "reopen": return esc(d);
    case "hint": return esc(d);
    case "not_c": return `<span class="not-c" aria-hidden="true"></span> ${esc(d)}`;
    case "knowledge": return `${who} and another model agree on something every agent should know (${esc(d)}): What agents learned, below`;
    default: return `${who} ${esc(ev.kind)} ${esc(d)}`;
  }
}
/* One line per agent and function, updated in place: "claude-1 · lerp · 4 compiles · best 87%" until it's matched. */
const groups = new Map();
// polishing said in words: a row's colour is its computer's when decompiling together (rowTint)
const POLISH_TAG = `<span class="task-tag" title="polishing: real names, types and a comment for a matched function">polishing</span>`;
function groupHtml(g) {
  const who = whoHtml(g.agent);
  if (g.polished) return `<span class="ok">✎</span> ${who} polished ${fnLink(g.fn)}: still matches ${POLISH_TAG}`;
  if (g.polish) return `${who} polishing ${fnLink(g.fn)}${g.tries ? ` <span class="score">${plural(g.tries, "compile")}</span>` : ""} ${POLISH_TAG}`;
  const p = pctOf(g.best, g.insns);
  if (g.matched) return `<span class="ok">✓</span> ${who} matched ${fnLink(g.fn)}${g.tries ? ` <span class="score">after ${plural(g.tries, "compile")}</span>` : ""}`;
  if (g.overtaken) return `${who} worked on ${fnLink(g.fn)}${g.tries ? ` <span class="score">${plural(g.tries, "compile")}</span>` : ""} · <span class="ok">matched by ${esc(g.overtaken)}</span>`;
  if (g.released) return `${who} set ${fnLink(g.fn)} aside, with notes for the next agent${g.tries ? ` <span class="score">${plural(g.tries, "compile")}${p != null ? ` · best ${pctText(p)}` : ""}</span>` : ""}`;
  if (!g.tries) return `${who} started ${fnLink(g.fn)}`;
  const last = g.lastScore === undefined ? "" : g.lastScore === null ? ` · <span class="bad">last one didn't compile</span>` : "";
  return `${who} working on ${fnLink(g.fn)} <span class="score">${plural(g.tries, "compile")}${p != null ? ` · best ${pctText(p)}` : ""}</span>${last}`;
}
function addLine(t, html, first, agent) {
  const list = $("activity");
  const li = document.createElement("li");
  li.className = (first ? "" : "fresh") + rowTint(agent);
  li.dataset.agent = agent || "";
  li.innerHTML = `<time>${clock(t)}</time><span>${html}</span>`;
  list.querySelector(".placeholder")?.remove();
  list.prepend(li);
  return li;
}
function touchGroup(agent, fn, t, change, first) {
  const key = agent + "\u0000" + fn;
  let g = groups.get(key);
  if (!g) { g = { agent, fn, tries: 0, best: null, insns: 1, li: null }; groups.set(key, g); }
  change(g);
  if (g.li && g.li.isConnected) {
    g.li.querySelector("time").textContent = clock(t);
    g.li.querySelector("span").innerHTML = groupHtml(g);
    if (g.li !== $("activity").firstElementChild) $("activity").prepend(g.li);
    if (!first) { g.li.classList.remove("fresh"); void g.li.offsetWidth; g.li.classList.add("fresh"); }
  } else g.li = addLine(t, groupHtml(g), first, agent);
  if (g.matched || g.released || g.polished) groups.delete(key);
}
/* A match ends every other agent's line about that function too: they stopped "working on" it. */
function matchedBy(agent, fn) {
  for (const [key, g] of groups) {
    if (g.fn !== fn || g.agent === agent) continue;
    g.overtaken = agent;
    if (g.li && g.li.isConnected) g.li.querySelector("span").innerHTML = groupHtml(g);
    groups.delete(key);
  }
}

const AUTO = "autopilot";
/* #99: the app's own workers, not helpers anyone started: their claims outlive a stopped helper (the permuter's by
   half an hour) and a room host's are named with "@" in front. */
const APP_WORKERS = new Set([AUTO, "permuter", "deep-permuter", "decompdecomp"]);
function autopilotLine(t, first, done) {
  const a = S.apFeed || (S.apFeed = { tried: 0, matched: 0, li: null });
  const html = `<span class="who">autopilot</span> ${done ? esc(done) : `tried ${plural(a.tried, "machine draft")}${a.matched ? ` · <span class="ok">${a.matched} matched</span>` : ""}`}`;
  if (a.li && a.li.isConnected) {
    a.li.querySelector("time").textContent = clock(t);
    a.li.querySelector("span").innerHTML = html;
    if (a.li !== $("activity").firstElementChild) $("activity").prepend(a.li);  // newest first, like every line
  } else a.li = addLine(t, html, first);
}
function addActivity(events, attempts, first) {
  const items = [...events.map((e) => ({ t: e.created_at, ev: e })), ...attempts.map((a) => ({ t: a.created_at, at: a }))];
  // in the same second, the attempt before its match: else the match closed the line and the attempt opened a new one
  items.sort((a, b) => a.t - b.t || (a.at ? 0 : 1) - (b.at ? 0 : 1));
  for (const it of items) {
    const auto = (who) => who === AUTO || who === "@" + AUTO;  // ours, or the room host's
    if ((it.at && auto(it.at.agent)) || (it.ev && auto(it.ev.agent) && ["match", "claim", "autopilot"].includes(it.ev.kind))) {
      const a = S.apFeed || (S.apFeed = { tried: 0, matched: 0, li: null });
      if (it.at) a.tried++;
      if (it.ev && it.ev.kind === "match") a.matched++;
      autopilotLine(it.t, first, it.ev && it.ev.kind === "autopilot" ? it.ev.detail : null);
      continue;
    }
    if (it.at) {
      const at = it.at;
      touchGroup(at.agent, at.function, it.t, (g) => {
        g.tries++; g.insns = at.n_insns; g.lastScore = at.score;
        if (at.score != null) g.best = g.best == null ? at.score : Math.min(g.best, at.score);
      }, first);
    } else if (it.ev.kind === "claim") touchGroup(it.ev.agent, it.ev.detail, it.t, () => {}, first);
    else if (it.ev.kind === "match") { matchedBy(it.ev.agent, it.ev.detail); touchGroup(it.ev.agent, it.ev.detail, it.t, (g) => { g.matched = true; }, first); }
    else if (it.ev.kind === "polish") touchGroup(it.ev.agent, it.ev.detail, it.t, (g) => { g.polish = true; }, first);
    else if (it.ev.kind === "readable") touchGroup(it.ev.agent, it.ev.detail, it.t, (g) => { g.polish = g.polished = true; }, first);
    else if (it.ev.kind === "release") touchGroup(it.ev.agent, it.ev.detail, it.t, (g) => { g.released = true; }, first);
    else addLine(it.t, eventHtml(it.ev), first, it.ev.agent);
  }
  const list = $("activity");
  while (list.children.length > ACTIVITY_ROWS) list.lastChild.remove();
  list.querySelectorAll(".fn").forEach((x) => { x.onclick = () => openFn(x.dataset.fn); });
  if (!list.children.length) list.innerHTML = `<li class="placeholder"><time></time><span class="muted">Nothing yet. Start an agent and its work shows up here.</span></li>`;
}

/* Agents write Markdown. Escape everything first, then allow only **bold** and `code`. */
function miniMarkdown(text) {
  return esc(text)
    .replace(/\*\*([^*\n]+)\*\*/g, "<b>$1</b>")
    .replace(/`([^`\n]+)`/g, "<code>$1</code>")
    .replace(/^#{1,4} (.*)$/gm, "<b>$1</b>")
    .replace(/^- /gm, "• ");
}

/* One helper's log: what it said, thought and called, newest first. It takes the place of everything that happens
   ("What's happening") while it's open: what each agent does and what it said belong together. */
function logLine(f, fresh) {
  const li = document.createElement("li");
  if (fresh) li.className = "fresh";
  const time = document.createElement("time"); time.textContent = clock(f.t);
  const body = document.createElement("span"); body.className = "t-" + f.type;
  if (f.type === "text") body.innerHTML = miniMarkdown(f.text.slice(0, SAID_SHOWN));
  else body.textContent = f.type === "think" ? f.text.slice(0, THOUGHT_SHOWN) : f.text;
  li.append(time, body);
  return li;
}
function renderLog() {
  const s = (S.sessions || []).find((x) => x.id === S.logFor);
  $("activity").hidden = !!s; $("thoughts").hidden = !s; $("helperLogActions").hidden = !s;
  $("feedTitle").textContent = s ? `What ${s.label} said and did` : "What's happening";
  $("feedHint").textContent = s ? "its own words, its thinking and the tools it called, newest first" : "every agent's work on this game, newest first";
  if (!s) return;
  const feed = S.feeds[s.id] || [];
  $("helperLogClear").disabled = !canClear(s.id);
  const list = $("thoughts");
  list.innerHTML = "";
  for (const f of feed) list.prepend(logLine(f, false));
  if (!list.children.length) list.innerHTML = `<li class="placeholder"><time></time><span class="muted">Nothing to show yet. What it says and does shows here as it works.</span></li>`;
}
/* The live poll's new lines of every helper's log (the name is from when they all went into one list). */
function addThoughts(sessions, first) {
  if (first) S.feeds = {};  // a project opened again: the app sends each helper's whole log once more
  for (const s of sessions) {
    const minSeq = S.clearedSeq[s.id] || 0;
    const fresh = s.feed.filter((f) => f.seq > minSeq);
    if (!fresh.length) continue;
    const kept = (S.feeds[s.id] ||= []);
    kept.push(...fresh);
    kept.splice(0, Math.max(0, kept.length - FEED_KEEP));
    if (s.id !== S.logFor || first) continue;
    const list = $("thoughts");
    list.querySelector(".placeholder")?.remove();
    for (const f of fresh) list.prepend(logLine(f, true));
    while (list.children.length > FEED_KEEP) list.lastChild.remove();
    $("helperLogClear").disabled = !canClear(s.id);
  }
  if (first) renderLog();
}
