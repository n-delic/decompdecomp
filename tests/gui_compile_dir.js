"use strict";
// Settings' Compile folder panel and the home page's notice (pages.js compileDirText, home.js renderCompileDirNotice),
// run in a bare context with stand-ins for the page's helpers. Run by test_gui.py.
const fs = require("fs"), path = require("path"), vm = require("vm"), assert = require("assert");

const box = { hidden: true, innerHTML: "" };
const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
const ctx = { $: () => box, S: { st: {} }, esc, setHtml: (el, html) => { el.innerHTML = html; } };
vm.createContext(ctx);
for (const [file, from, to] of [["pages.js", "function compileDirText(", "/* ------------------------------------------------------------------ updates"],
  ["home.js", "function renderCompileDirNotice(", "async function showHome("]]) {
  const src = fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js", file), "utf8");
  vm.runInContext(src.slice(src.indexOf(from), src.indexOf(to)), ctx);
}

const fine = { folder: "/Volumes/RAM<1>", source: "settings", free: 512 * 1024 ** 2, total: 1024 ** 3, problem: null };
assert.match(ctx.compileDirText(fine), /RAM&lt;1&gt;.*512 MB free of 1\.0 GB/);
assert(!ctx.compileDirText(fine).includes("Problem"));
assert.match(ctx.compileDirText({ ...fine, free: null, total: null, problem: "/x isn't there" }), /Problem:.*isn&#39;t there.*\? free of \?/);
assert.equal(ctx.compileDirText({ ...fine, problem: "/x is full", stopped: true }), '<b class="err-text">Compiles stop:</b> /x is full.');

ctx.renderCompileDirNotice();  // before the first answer
assert.equal(box.hidden, true);
ctx.S.st.compile_dir = { ...fine, problem: "/x is full" };
ctx.renderCompileDirNotice();
assert.equal(box.hidden, false);
assert.match(box.innerHTML, /is full.*Settings, Compile folder/);
ctx.S.st.compile_dir = fine;
ctx.renderCompileDirNotice();
assert.equal(box.hidden, true);
