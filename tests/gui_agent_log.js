"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

function makeEl(tag = "div") {
  const el = {
    tagName: tag.toUpperCase(),
    className: "",
    textContent: "",
    _innerHTML: "",
    hidden: false,
    disabled: false,
    focused: false,
    children: [],
    dataset: {},
    set innerHTML(v) {
      this._innerHTML = String(v);
      this.children = [];
      if (v && String(v).includes("placeholder")) {
        const ph = makeEl("li");
        ph.className = "placeholder";
        ph._innerHTML = String(v);
        ph.parent = this;
        this.children.push(ph);
      }
    },
    get innerHTML() { return this._innerHTML; },
    append(...nodes) { this.children.push(...nodes); },
    prepend(...nodes) { this.children.unshift(...nodes); },
    remove() {
      if (this.parent) {
        const i = this.parent.children.indexOf(this);
        if (i >= 0) this.parent.children.splice(i, 1);
      }
    },
    focus() { this.focused = true; },
    querySelector(sel) {
      if (sel === ".placeholder") return this.children.find((c) => c.className === "placeholder") || null;
      return null;
    },
    querySelectorAll() { return []; },
    get lastChild() { return this.children[this.children.length - 1]; },
  };
  return el;
}

const elements = new Map();
const $ = (id) => {
  if (!elements.has(id)) elements.set(id, makeEl());
  return elements.get(id);
};
const document = {
  createElement(tag) {
    const el = makeEl(tag);
    el.remove = function () {
      const list = $("thoughts");
      const i = list.children.indexOf(this);
      if (i >= 0) list.children.splice(i, 1);
    };
    return el;
  },
  addEventListener() {},
  getElementById: $,
};

const requests = [];
const toasts = [];
const S = {
  slug: "game",
  gen: 1,
  claims: [],
  sessions: [
    { id: "1", label: "agent-1", agent: "agent-1", kind: "api", kind_name: "API", state: "working", feed: [] },
    { id: "2", label: "agent-2", agent: "agent-2", kind: "api", kind_name: "API", state: "working", feed: [] },
  ],
  feeds: {},
  seq: {},
  clearedSeq: {},
  logFor: null,
};
const ctx = vm.createContext({
  $, document, S, Math, Date, Number, String, Array, Object, Map, Set, Promise, Error,
  esc: (s) => String(s ?? ""),
  clock: (t) => `00:00:${String(t).padStart(2, "0")}`,
  plural: (n, w) => `${n} ${w}${n === 1 ? "" : "s"}`,
  setHtml: (el, html) => { el.innerHTML = html; },
  toast: (msg, kind) => toasts.push({ msg, kind }),
  api: (url, opts) => new Promise((resolve, reject) => requests.push({ url, opts, resolve, reject })),
});
const agentsJs = path.join(__dirname, "..", "src", "decompnet", "app", "static", "js", "agents.js");
vm.runInContext(fs.readFileSync(agentsJs, "utf8"), ctx, { filename: "agents.js" });

const html = fs.readFileSync(path.join(__dirname, "..", "src", "decompnet", "app", "static", "index.html"), "utf8");
assert.match(html, /id="helperLogActions"[^>]*hidden[^>]*>.*id="helperLogClear".*id="helperLogClose"/);

const flush = () => new Promise((r) => setImmediate(r));

(async () => {
  // Initial poll populates two helpers' logs.
  ctx.addThoughts([
    { id: "1", feed: [{ seq: 1, t: 1, type: "info", text: "old one" }, { seq: 2, t: 2, type: "text", text: "old two" }] },
    { id: "2", feed: [{ seq: 1, t: 1, type: "info", text: "other helper" }] },
  ], true);
  assert.equal($("helperLogActions").hidden, true);
  assert.equal($("activity").hidden, false);

  // Open helper 1's log: both buttons visible, Clear log enabled.
  S.logFor = "1";
  ctx.renderLog();
  assert.equal($("helperLogActions").hidden, false);
  assert.equal($("thoughts").hidden, false);
  assert.equal($("helperLogClear").disabled, false);
  assert.equal($("thoughts").children.length, 2);

  // Failed clear leaves the displayed log intact, shows an error toast, and re-enables the button.
  const failClear = $("helperLogClear").onclick();
  assert.equal($("helperLogClear").disabled, true);
  assert.equal(requests[0].url, "/api/agents/clear-log");
  assert.equal(requests[0].opts.body.id, "1");
  requests[0].reject(new Error("clear failed"));
  await failClear;
  assert.equal(toasts.length, 1);
  assert.equal(toasts[0].kind, "err");
  assert.equal(S.feeds["1"].length, 2);
  assert.equal($("thoughts").children.length, 2);
  assert.equal($("helperLogClear").disabled, false);

  // Successful clear wipes only helper 1's log and records clearedSeq.
  const okClear = $("helperLogClear").onclick();
  assert.equal($("helperLogClear").disabled, true);
  // A new line, or the log opened again, doesn't turn the button on while the app hasn't answered.
  ctx.addThoughts([{ id: "1", feed: [{ seq: 2, t: 2, type: "text", text: "said meanwhile" }] }], false);
  assert.equal($("helperLogClear").disabled, true);
  ctx.renderLog();
  assert.equal($("helperLogClear").disabled, true);
  // Nor is it asked twice, however the button is pressed.
  $("helperLogClear").onclick();
  assert.equal(requests.length, 2);
  requests[1].resolve({ ok: true, seq: 2 });
  await okClear;
  assert.equal(S.feeds["1"].length, 0);
  assert.equal(S.clearedSeq["1"], 2);
  assert.equal(S.seq["1"], 2);
  assert.equal(S.feeds["2"].length, 1);  // helper 2 untouched
  assert.equal($("helperLogClear").disabled, true);
  assert.equal($("thoughts").children.length, 1);
  assert.equal($("thoughts").children[0].className, "placeholder");
  assert.equal(toasts.length, 1);

  // A stale poll carrying seq <= clearedSeq is ignored; a newer line re-enables Clear log and renders.
  ctx.addThoughts([{ id: "1", feed: [{ seq: 1, t: 1, type: "info", text: "stale" }, { seq: 2, t: 2, type: "text", text: "stale 2" }] }], false);
  assert.equal(S.feeds["1"].length, 0);
  assert.equal($("helperLogClear").disabled, true);
  ctx.addThoughts([{ id: "1", feed: [{ seq: 3, t: 3, type: "info", text: "fresh session" }] }], false);
  await flush();
  assert.equal(S.feeds["1"].length, 1);
  assert.equal(S.feeds["1"][0].text, "fresh session");
  assert.equal($("helperLogClear").disabled, false);
  assert.equal($("thoughts").children.length, 1);
  assert.notEqual($("thoughts").children[0].className, "placeholder");

  // Closing the log hides both buttons again and focuses the feed title.
  $("helperLogClose").onclick();
  assert.equal(S.logFor, null);
  assert.equal($("helperLogActions").hidden, true);
  assert.equal($("feedTitle").focused, true);

  // Helper 2's log is still intact when opened.
  S.logFor = "2";
  ctx.renderLog();
  assert.equal(S.feeds["2"].length, 1);
  assert.equal($("thoughts").children.length, 1);
  assert.equal($("helperLogClear").disabled, false);
})().catch((e) => { console.error(e); process.exitCode = 1; });
