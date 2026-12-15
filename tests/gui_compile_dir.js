"use strict";
// Settings' Compile folder panel and the home page's notice (pages.js diskSpace, compileDirText; home.js
// renderCompileDirNotice), run in a bare context with stand-ins for the page's helpers. Run by test_gui.py.
const fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");

const elements = new Map();
const get = (id) => {
  if (!elements.has(id)) {
    elements.set(id, { id, value: "", checked: false, hidden: true, innerHTML: "", textContent: "",
      querySelectorAll: () => [], querySelector: () => null });
  }
  return elements.get(id);
};

const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const setHtml = (el, html) => { if (el._html !== html) { el.innerHTML = html; el._html = html; } };

let statusAnswer = { folder: "/Volumes/DecompRAM", source: "settings", free: 0, total: 2 * 1024 ** 4, problem: null, stopped: false };
const calls = [];
const ctx = {
  $: get,
  S: { st: { settings: { compile_dir: "", compile_dir_required: false }, compile_dir: null } },
  esc, setHtml,
  api: async (url, opts) => {
    calls.push([url, opts]);
    if (url === "/api/compile-dir") return statusAnswer;
    return {};
  },
};
vm.createContext(ctx);

const pagesSrc = fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js/pages.js"), "utf8");
const homeSrc = fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js/home.js"), "utf8");
const start = pagesSrc.indexOf("function diskSpace(");
const end = pagesSrc.indexOf("/* ------------------------------------------------------------------ updates");
vm.runInContext(pagesSrc.slice(start, end), ctx);
const hStart = homeSrc.indexOf("function renderCompileDirNotice(");
const hEnd = homeSrc.indexOf("async function showHome(");
vm.runInContext(homeSrc.slice(hStart, hEnd), ctx);

// Disk space formatting: 0 bytes, KB, MB, GB, TB
assert.equal(ctx.diskSpace(0), "0 B");
assert.equal(ctx.diskSpace(512 * 1024), "512 KB");
assert.equal(ctx.diskSpace(64 * 1024 * 1024), "64 MB");
assert.equal(ctx.diskSpace(2 * 1024 ** 3), "2.0 GB");
assert.equal(ctx.diskSpace(2 * 1024 ** 4), "2.0 TB");

// compileDirText handles normal, fallback, stopped, and HTML escaping
const okHtml = ctx.compileDirText({ folder: "/Volumes/RAM<1>", source: "settings", free: 512 * 1024 ** 2, total: 1024 ** 3, problem: null, stopped: false });
assert.match(okHtml, /\/Volumes\/RAM&lt;1&gt;/);
assert.match(okHtml, /512 MB free of 1\.0 GB/);
assert(!okHtml.includes("Not used:"));

const fallbackHtml = ctx.compileDirText({ folder: "/tmp", source: "system", free: 100 * 1024 ** 3, total: 2 * 1024 ** 4, problem: "/Volumes/RAM isn't there", stopped: false });
assert.match(fallbackHtml, /Not used:.*isn&#39;t there/);
assert.match(fallbackHtml, /100\.0 GB free of 2\.0 TB/);

const stopHtml = ctx.compileDirText({ folder: null, source: "", free: null, total: null, problem: "/Volumes/RAM is full", stopped: true });
assert.match(stopHtml, /Compiles stop:.*is full/);

// Home notice hides when healthy, shows when there's a problem
ctx.S.st.compile_dir = { folder: "/dev/shm", source: "shared memory", free: 1024 ** 3, total: 2 * 1024 ** 3, problem: null, stopped: false };
ctx.renderCompileDirNotice();
assert.equal(get("compileDirNotice").hidden, true);

ctx.S.st.compile_dir = { folder: null, source: "", free: null, total: null, problem: "/Volumes/RAM isn't there", stopped: true };
ctx.renderCompileDirNotice();
assert.equal(get("compileDirNotice").hidden, false);
assert.match(get("compileDirNotice").innerHTML, /Compiles stop:.*Settings, Compile folder/);
