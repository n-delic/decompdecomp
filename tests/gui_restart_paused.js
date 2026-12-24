// Exercise the "Restart all paused" button in agents.js without a browser or live server.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class Element {
  constructor() {
    this.hidden = true;
    this.disabled = false;
    this.textContent = "";
    this.dataset = {};
    this.innerHTML = "";
    this.onclick = null;
  }
  querySelectorAll() { return []; }
  focus() {}
}

function requireOk(cond, message) {
  if (!cond) throw new Error(message);
}

const staticDir = path.join(__dirname, "..", "src", "decompnet", "app", "static");
const html = fs.readFileSync(path.join(staticDir, "index.html"), "utf8");
requireOk(html.includes('id="restartPaused"'), "index.html must include #restartPaused");
requireOk(/<button[^>]*id="restartPaused"[^>]*\bhidden\b/.test(html), "#restartPaused must start hidden");

const nodes = new Map();
const get = (id) => {
  if (!nodes.has(id)) nodes.set(id, new Element());
  return nodes.get(id);
};

const apiCalls = [];
const toasts = [];
let polls = 0;
let nextApi = null;
const esc = (s) => String(s ?? "").replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;").replace(/"/g, "&quot;");

const ctx = {
  console, Promise, Map, Set, JSON, Math, Date, Object, Array, String, Number, Symbol, Error, RegExp, encodeURIComponent,
  document: { addEventListener() {}, getElementById: get },
  $: get,
  S: { slug: "game", claims: [], stats: { agents: [] }, sessions: [], settings: {}, st: { settings: {}, agents: [] } },
  LIVE: ["starting", "working", "waiting"],
  AUTO: "autopilot",
  esc,
  setHtml: (el, markup) => { el.innerHTML = markup; },
  plural: (n, word) => `${n} ${word}${n === 1 ? "" : "s"}`,
  sentence: (s) => s,
  hhmm: () => "12:00",
  money: (n) => `$${n}`,
  rowTint: () => "",
  renderCosts() {},
  renderRoomAgents() {},
  renderLog() {},
  toast: (message, kind = "") => toasts.push({ message, kind }),
  poll: (full) => { polls += 1; },
  loadNav() {},
  hideLaunch() {},
  wireCopies() {},
  wireEndpointFields() {},
  endpointFields: () => "",
  hostOf: () => "127.0.0.1",
  polishOffered: () => false,
  cFunctions: () => 0,
  cmdBox: () => "",
  effortOf: () => "",
  EFFORT_NAMES: {},
  MAX_PER_SESSION: 20,
  MAX_AT_ONCE: 8,
  beginWork() { return () => {}; },
  showJobError() {},
  followJob: async () => {},
  TASKS: [["", "Decompile", "decompile"]],
  location: { hash: "" },
  api: (url, opts) => {
    if (url.startsWith("/api/modelcosts")) return Promise.resolve([]);
    apiCalls.push({ url, opts });
    return nextApi();
  },
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(staticDir, "js", "agents.js"), "utf8"), ctx);

const makeSession = (id, state, label = id) => ({
  id, state, label, agent: label, kind_name: "CLI", task: "", model: "m", restarts: 0, runs: 1,
  usd: 0, tokens: 0, started_at: 0, why: state === "paused" ? "error" : "", todo: "", last_message: "",
});

(async () => {
  const btn = get("restartPaused");
  const removeBtn = get("removePaused");

  // Hidden when no sessions are paused
  ctx.renderSessions([makeSession("w1", "working"), makeSession("s1", "stopped")]);
  requireOk(btn.hidden === true, "#restartPaused must be hidden when no paused agents exist");
  requireOk(removeBtn.hidden === true, "#removePaused must be hidden when no paused agents exist");

  // Shown with count when paused sessions exist
  ctx.renderSessions([makeSession("p1", "paused"), makeSession("p2", "paused"), makeSession("w1", "working")]);
  requireOk(btn.hidden === false, "#restartPaused must be visible when paused agents exist");
  requireOk(btn.textContent === "Restart all paused (2)", `unexpected label: ${btn.textContent}`);
  requireOk(removeBtn.hidden === false && removeBtn.textContent === "Remove paused (2)", "#removePaused must stay in sync");

  // Double-click guard + success path
  let resolveReq;
  nextApi = () => new Promise((resolve) => { resolveReq = resolve; });
  const clickPromise = btn.onclick();
  requireOk(btn.disabled === true, "#restartPaused must disable while request is in flight");
  resolveReq({ ok: true, restarted: 2, errors: [] });
  await clickPromise;
  requireOk(btn.disabled === false, "#restartPaused must re-enable after success");
  requireOk(apiCalls.length === 1, "expected 1 API call");
  requireOk(apiCalls[0].url === "/api/agents/restart", `unexpected URL: ${apiCalls[0].url}`);
  requireOk(apiCalls[0].opts.method === "POST", "expected POST method");
  requireOk(JSON.stringify(apiCalls[0].opts.body) === JSON.stringify({ slug: "game", restart_paused: true }),
    `unexpected body: ${JSON.stringify(apiCalls[0].opts.body)}`);
  requireOk(toasts[0].message === "Restarted 2 paused agents." && toasts[0].kind === "", `unexpected toast: ${JSON.stringify(toasts[0])}`);
  requireOk(polls === 1, "expected poll(false) after success");

  // Partial failure path with HTML escaping
  nextApi = async () => ({ ok: true, restarted: 1, errors: ["agent-b: <removed>"] });
  await btn.onclick();
  requireOk(btn.disabled === false, "#restartPaused must re-enable after partial failure");
  requireOk(toasts[1].kind === "err", "partial failure must use error toast");
  requireOk(toasts[1].message.includes("Restarted 1 paused agent") && toasts[1].message.includes("1 failed:") &&
    toasts[1].message.includes("agent-b: &lt;removed&gt;"), `unexpected partial toast: ${JSON.stringify(toasts[1])}`);
  requireOk(polls === 2, "expected poll(false) after partial failure");

  // All failed path
  nextApi = async () => ({ ok: true, restarted: 0, errors: ["agent-a: account removed"] });
  await btn.onclick();
  requireOk(toasts[2].kind === "err" && toasts[2].message.includes("Could not restart 1 paused agent"),
    `unexpected all-failed toast: ${JSON.stringify(toasts[2])}`);
  requireOk(polls === 3, "expected poll(false) after all-failed");

  // Many failures are capped in the toast
  nextApi = async () => ({ ok: true, restarted: 1, errors: ["a: e1", "b: e2", "c: e3", "d: e4", "e: e5"] });
  await btn.onclick();
  requireOk(toasts[3].kind === "err" && toasts[3].message.includes("5 failed:") &&
    toasts[3].message.includes("a: e1; b: e2; c: e3; ... and 2 more") &&
    !toasts[3].message.includes("d: e4") && !toasts[3].message.includes("e: e5"),
  `unexpected capped toast: ${JSON.stringify(toasts[3])}`);
  requireOk(polls === 4, "expected poll(false) after capped failure");

  // Network/API error path
  nextApi = async () => { throw new Error("server <down>"); };
  await btn.onclick();
  requireOk(btn.disabled === false, "#restartPaused must re-enable after thrown error");
  requireOk(toasts[4].kind === "err" && toasts[4].message === "server &lt;down&gt;",
    `unexpected error toast: ${JSON.stringify(toasts[4])}`);
  requireOk(polls === 5, "expected poll(false) after thrown error");
})();
