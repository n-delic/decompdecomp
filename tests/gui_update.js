// The update question with "Install updates by itself" on (#316): its "Later" kept the version in this page's storage
// and the app installed it anyway. The question says the app installs by itself now, and its second button turns that
// off. The updates part of pages.js runs as it is, on stand-ins for the page and for `api`.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
// GUI_JS: another copy of the scripts (an older one, to see the test fail there)
const js = process.env.GUI_JS || path.join(__dirname, "..", "src", "decompnet", "app", "static", "js");
const pages = fs.readFileSync(path.join(js, "pages.js"), "utf8").replace(/\r\n/g, "\n");

function page({ auto = false, look = true, canApply = true, fails = false } = {}) {
  const elements = new Map(), buttons = new Map(), kept = {};
  const seen = { asked: [], sent: [], toasts: [], closed: 0, followed: 0 };
  const job = { state: "idle", log: [], error: null };
  const $ = (id) => { if (!elements.has(id)) elements.set(id, { hidden: true, onclick: null }); return elements.get(id); };
  const body = { append() {}, querySelector: (s) => { if (!buttons.has(s)) buttons.set(s, { onclick: null }); return buttons.get(s); } };
  const ctx = {
    $, S: { st: { dev: false, settings: { auto_update: auto, check_updates: look } } }, console,
    esc: (s) => String(s ?? ""), toast: (html, kind) => seen.toasts.push([String(html), kind]),
    localStorage: { getItem: (k) => kept[k] ?? null, setItem: (k, v) => { kept[k] = String(v); } },
    api: async (url, opts = {}) => {
      if (opts.method === "POST") {
        seen.sent.push([url, JSON.parse(JSON.stringify(opts.body))]);
        if (fails) throw new Error("request failed (500)");
        return { ...ctx.S.st.settings, ...opts.body };
      }
      return { available: true, can_apply: canApply, why_not: "a development copy", error: null, notes: [], link: null, job,
               current: { channel: "release", version: "1.0.11" }, latest: { version: "1.0.12", commit: "" } };
    },
    dialog: (title, html) => { seen.asked.push(html); return body; },
    closeAll: () => { seen.closed++; },
  };
  vm.createContext(ctx);
  vm.runInContext(pages.slice(pages.indexOf("/* ------------------------------------------------------------------ updates (app/updates.py)"),
                              pages.indexOf('$("quitBtn").onclick')), ctx, { filename: "pages.js" });
  ctx.showUpdating = () => { seen.followed++; };  // (after the script, whose own declaration replaces an earlier one)
  return { seen, job, ctx, check: () => ctx.checkUpdate(false, true), second: () => buttons.get("#upLater").onclick() };
}
const BY_ITSELF = /Install updates by itself<\/b> is on/;

(async () => {
  // On: the question says the app installs it, offers no Later, and is asked once however long the helpers work
  const on = page({ auto: true });
  await on.check();
  await on.check();
  assert.equal(on.seen.asked.length, 1);
  assert.match(on.seen.asked[0], BY_ITSELF);
  assert.doesNotMatch(on.seen.asked[0], />Later</);
  // Its second button turns the setting off, in the app's settings, where the watcher reads it
  await on.second();
  assert.deepEqual(on.seen.sent, [["/api/settings", { auto_update: false }]]);
  assert.equal(on.ctx.S.st.settings.auto_update, false);
  assert.equal(on.seen.closed, 1);
  assert.equal(on.seen.followed, 0);

  // Turned off after the install had begun: too late, so the page follows it
  const late = page({ auto: true });
  await late.check();
  late.job.state = "installing";
  await late.second();
  await new Promise(setImmediate);
  assert.equal(late.seen.followed, 1);

  // The app couldn't be told: the question stays open and the error shows
  const unheard = page({ auto: true, fails: true });
  await unheard.check();
  await unheard.second();
  assert.equal(unheard.seen.closed, 0);
  assert.deepEqual(unheard.seen.toasts, [["request failed (500)", "err"]]);

  // Off, or nothing looks for updates, or this copy can't install them: Later, as before, and nothing is sent
  for (const how of [{}, { auto: true, look: false }, { auto: true, canApply: false }]) {
    const asks = page(how);
    await asks.check();
    assert.doesNotMatch(asks.seen.asked[0], BY_ITSELF);
    assert.match(asks.seen.asked[0], />Later</);
    await asks.second();
    await asks.check();
    assert.equal(asks.seen.asked.length, 1);
    assert.deepEqual(asks.seen.sent, []);
  }
})().catch((e) => { console.error(e); process.exit(1); });
