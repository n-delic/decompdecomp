// The function inspector's Unmatch control (function.js), against a stand-in for the page: visible only for matched
// functions, asks confirmation (naming the source-file commit for fork mode), posts to /api/unmatch, and refreshes.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const read = (file) => fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js", file + ".js"), "utf8").replace(/\r\n/g, "\n");
const html = fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/index.html"), "utf8");
assert.match(html, /id="fnActionsMenu"[\s\S]*id="fnSetAside"[\s\S]*id="fnUnmatch"/);

function element() {
  return {
    hidden: false, open: false, textContent: "", innerHTML: "", value: "", title: "", style: {},
    onclick: null,
    classList: { toggle() {} },
    setAttribute() {},
    addEventListener() {},
    querySelectorAll() { return []; },
  };
}
const elements = new Map();
const get = (id) => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
const calls = [];
const confirms = [];
const toasts = [];
let confirmAnswer = true;
let refreshedMap = 0;
let detail = null;

const ctx = {
  $: get,
  S: { slug: "game", fn: "bad", ov: { kind: "rom", priority: [] }, claims: [], ftab: "code", which: "latest", editDirty: true, diffKey: "k" },
  document: { querySelectorAll: () => [], querySelector: () => null },
  navigator: { clipboard: { writeText: async () => {} } },
  api: async (url, opts) => {
    calls.push([url, opts]);
    if (url.startsWith("/api/function")) return detail;
    return { ok: true };
  },
  esc: (s) => String(s),
  hex8: (n) => `0x${(n || 0).toString(16)}`,
  pctText: (n) => `${n}%`,
  pctOf: () => 0,
  noBest: () => "no match yet",
  fnLink: (x) => String(x),
  clock: () => "now",
  plural: (n, w) => `${n} ${w}`,
  toast: (msg, kind) => toasts.push([msg, kind]),
  refreshMap: async () => { refreshedMap += 1; },
  togglePrio: async () => {},
  renderDeepSearch: () => {},
  reconnectDeepSearch: () => {},
  confirm: (msg) => { confirms.push(msg); return confirmAnswer; },
  prompt: () => null,
  setInterval: () => 0,
};
vm.createContext(ctx);
const source = read("function");
vm.runInContext(source, ctx);

async function run() {
  detail = {
    name: "bad", vram: 0x1000, rom_offset: 0, insns: 4, status: "matched",
    asm: "", source: "int bad(){}", source_kind: "matched", scores: [], notes: [],
    calls: [], called_by: [], set_aside: null, best_differs: false, unit: "src/game.c",
  };
  await ctx.refreshFn(true);
  assert.equal(get("fnUnmatch").hidden, false);
  assert.equal(get("fnSetAside").hidden, true);
  assert.equal(get("fnActionsMenu").hidden, false);

  // Cancel confirmation: no request made
  confirmAnswer = false;
  get("fnActionsMenu").open = true;
  await get("fnUnmatch").onclick();
  assert.equal(get("fnActionsMenu").open, false);
  assert.equal(calls.filter(([u]) => u === "/api/unmatch").length, 0);

  // Confirm in ROM mode: posts to /api/unmatch and resets editor/tab state
  confirmAnswer = true;
  await get("fnUnmatch").onclick();
  const post = calls.find(([u]) => u === "/api/unmatch");
  assert.ok(post);
  assert.equal(post[1].method, "POST");
  assert.equal(JSON.stringify(post[1].body), JSON.stringify({ slug: "game", name: "bad" }));
  assert.equal(ctx.S.editDirty, false);
  assert.equal(ctx.S.ftab, null);
  assert.equal(ctx.S.diffKey, null);
  assert.equal(refreshedMap, 1);
  assert.match(confirms[1], /removes bad's match/);

  // Fork mode confirmation mentions removing from source file and committing
  ctx.S.ov.kind = "fork";
  await get("fnUnmatch").onclick();
  assert.match(confirms[2], /source file, commits the change/);

  // Open function: Set aside visible, Unmatch hidden
  detail = { ...detail, status: "open" };
  await ctx.refreshFn(false);
  assert.equal(get("fnUnmatch").hidden, true);
  assert.equal(get("fnSetAside").hidden, false);
  assert.equal(get("fnActionsMenu").hidden, false);

  // Set-aside (asm) function: menu hidden and closed
  get("fnActionsMenu").open = true;
  detail = { ...detail, status: "asm", set_aside: "hand-written" };
  await ctx.refreshFn(false);
  assert.equal(get("fnActionsMenu").hidden, true);
  assert.equal(get("fnActionsMenu").open, false);
}

run().catch((e) => { console.error(e); process.exit(1); });
