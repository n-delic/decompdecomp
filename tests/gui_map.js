// A big game's project page while agents work, in node against a stand-in page (tests/gui_polls.js's way): what each
// poll redraws on the map, and that the polls don't pile up or run for a minimised window. No browser, no game data.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const FUNCTIONS = 2000;
function stub() {
  const props = {};
  return new Proxy(function () { return stub(); }, {
    get(_, key) {
      if (key in props) return props[key];
      if (key === Symbol.toPrimitive) return () => "";
      if (key === Symbol.iterator) return function* () {};
      if (key === "then") return undefined;
      if (key === "clientWidth") return 600;  // on screen: the map is laid out
      if (["width", "height", "length", "scrollHeight"].includes(key)) return 0;
      if (key === "hidden") return false;
      return (props[key] = stub());
    },
    set(_, key, value) { props[key] = value; return true; },
    apply() { return stub(); },
  });
}
// a canvas whose drawing calls are counted: `base` (the still cells) and the map shown on the page
const drawn = { base: [], map: [] };
function canvas(name) {
  const ctx = new Proxy({}, {
    get(_, key) {
      if (key === "getImageData") return () => ({ data: [1, 2, 3, 255] });
      return (...args) => { drawn[name].push([key, args.length]); };
    },
    set() { return true; },
  });
  const heard = {};  // the page's own listeners, so a test can move the mouse over the map
  return { width: 0, height: 0, style: {}, getContext: () => ctx, getBoundingClientRect: () => ({ left: 0, top: 0 }),
    heard, addEventListener(type, fn) { heard[type] = fn; } };
}
const page = canvas("map");
const document = stub();
function navNode(tag) {
  let inner = "";
  const classes = new Set();
  const node = {
    tagName: tag.toUpperCase(),
    dataset: {},
    href: "",
    title: "",
    parentNode: null,
    children: [],
    classList: {
      toggle(name, force) { if (force === undefined ? !classes.has(name) : force) classes.add(name); else classes.delete(name); },
      contains(name) { return classes.has(name); },
    },
    get className() { return [...classes].join(" "); },
    set className(v) { classes.clear(); for (const c of String(v).split(/\s+/).filter(Boolean)) classes.add(c); },
    get firstElementChild() { return node.children[0] || null; },
    get nextElementSibling() {
      if (!node.parentNode) return null;
      const list = node.parentNode.children;
      const i = list.indexOf(node);
      return i >= 0 && i + 1 < list.length ? list[i + 1] : null;
    },
    get innerHTML() { return inner; },
    set innerHTML(v) {
      inner = String(v);
      for (const c of node.children) c.parentNode = null;
      node.children.length = 0;
      node._onInnerHTML?.(inner);
    },
    querySelectorAll() { return []; },
    remove() {
      if (!node.parentNode) return;
      const list = node.parentNode.children;
      const i = list.indexOf(node);
      if (i >= 0) list.splice(i, 1);
      node.parentNode = null;
    },
    appendChild(child) { return node.insertBefore(child, null); },
    insertBefore(child, before) {
      if (child.tagName === "#FRAGMENT") {
        for (const c of [...child.children]) node.insertBefore(c, before);
        return child;
      }
      child.remove();
      child.parentNode = node;
      const i = before ? node.children.indexOf(before) : -1;
      if (i >= 0) node.children.splice(i, 0, child);
      else node.children.push(child);
      node._onMove?.(child);
      return child;
    },
  };
  return node;
}
document.createElement = (tag) => (tag === "canvas" ? canvas("base") : tag === "a" ? navNode("a") : stub());
document.createDocumentFragment = () => navNode("#fragment");
const navEvents = {};
const navControl = (value) => ({ value, addEventListener(event, handler) { navEvents[event] = handler; } });
const filterBox = navControl(""), sortBox = navControl("az");
const elements = new Map([["map", page], ["navFilter", filterBox], ["navSort", sortBox]]);
document.getElementById = (id) => { if (!elements.has(id)) elements.set(id, stub()); return elements.get(id); };

const keys = ["name", "vram", "size", "insns", "unit", "status", "best", "attempts", "agent", "matched_at", "matched_by", "not_c", "polished"];
const rows = Array.from({ length: FUNCTIONS }, (_, i) => [`f${i}`, 0x1000 + 16 * i, 16, 4, "", "open", null, 0, null, null, null, false, false]);
// four the hover tip tells apart: compiled 12 times with no best, set aside, not C, and set aside after compiles
rows[1][7] = 12;
rows[2][5] = "asm";
rows[3][5] = "asm"; rows[3][11] = true;
rows[4][5] = "asm"; rows[4][7] = 5;
const ov = { slug: "a", title: "a", kind: "rom", platform: "ps2", platform_name: "PlayStation 2", ready: true, rom: { game_code: "X" },
  compiler: { name: "gcc", flags: [], installed: true, supported: true, missing: [] }, functions: FUNCTIONS, matched: 0, bytes: 1,
  matched_bytes: 0, attempts: 0, priority: [], suggestions: [], boundaries: [], compiler_ranges: [], compilers: [] };
let live = { overview: ov, events: [], attempts: [], claims: [], sessions: [], cut: false };
const asked = [], held = [];
let hold = null;
const answers = {
  "/api/state": () => ({ version: "t", settings: {}, agents: [], toolchains: [], consoles: [] }),
  "/api/projects": () => [], "/api/mapcolumns": () => ({ keys: ["vram", "cc", "ccx"], rows: [] }),
  "/api/stats": () => ({ agents: [], matches_per_hour: new Array(24).fill(0), compiles_last_hour: 0 }),
  "/api/knowledge": () => ({ auto: false, items: [] }), "/api/events": () => ({ last: 0, events: [] }),
  "/api/project?slug=": () => ov, "/api/map?slug=": () => ({ sig: "s", keys, rows }), "/api/live?slug=": () => live,
};
function fetch(url) {
  asked.push(url);
  const prefix = Object.keys(answers).sort((a, b) => b.length - a.length).find((p) => url.startsWith(p));
  const res = { ok: true, json: async () => (prefix ? answers[prefix](url) : {}) };
  if (hold && (url.startsWith(hold) || (hold === 'annotations' && url.startsWith('/api/map?') && !url.includes('quick=1')))) { hold = null; return new Promise((resolve) => held.push(() => resolve(res))); }
  return Promise.resolve(res);
}
const ctx = {
  console, fetch, Promise, Map, Set, JSON, Math, Date, Object, Array, String, Number, Symbol, Error, RegExp, Uint8Array, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {}, requestAnimationFrame: () => 0,
  performance: { now: () => 0 }, navigator: stub(), localStorage: { getItem: () => null, setItem() {}, removeItem() {} },
  matchMedia: () => stub(), getComputedStyle: () => stub(), location: { hash: "", href: "" }, confirm: () => false,
  addEventListener: () => {}, scrollTo: () => {}, devicePixelRatio: 1, document,
};
ctx.window = ctx;
vm.createContext(ctx);
const js = process.env.GUI_JS || path.join(__dirname, "..", "src", "decompnet", "app", "static", "js");
for (const name of ["base", "sidebar", "home", "project", "rooms", "public-decomps", "coverage-scan", "map", "agents", "function", "compiler-groups", "repository-setup", "repository-push", "steering", "project-export", "project-settings", "compiler-panel", "deep-sweep", "project-jobs", "pages"]) {
  vm.runInContext(fs.readFileSync(path.join(js, `${name}.js`), "utf8"), ctx, { filename: `${name}.js` });
}
const settle = async () => { for (let i = 0; i < 50; i++) await new Promise((r) => setImmediate(r)); };
const fills = (name) => drawn[name].filter(([k]) => k === "fill").length;
const reset = () => { drawn.base.length = 0; drawn.map.length = 0; };

(async () => {
  hold = 'annotations';
  await ctx.openProject("a");
  await settle();
  assert.equal(elements.get('projectLoading').hidden, true, 'Project is usable while annotations are pending');
  assert.equal(fills('base'), FUNCTIONS, 'Basic map paints without annotations');
  assert.equal(held.length, 1);
  held.shift()();
  await settle();
  // Saved rows paint first, then the complete annotation snapshot replaces them.
  assert.equal(fills("base"), FUNCTIONS * 2);
  const mapReads = asked.filter(u => u.startsWith('/api/map?'));
  assert.ok(mapReads[0].includes('quick=1'));
  assert.ok(!mapReads[1].includes('quick=1'));
  assert.equal(asked.filter(u=>u.startsWith('/api/mapcolumns')).length,0,'Progress view does not request compiler analysis');

  // the hover tip: a function compiled with no best says so (it said "not started"), one nobody compiled is not
  // started, and one set aside says why, whatever its compiles
  const hover = (i) => {
    const { size, gap, cols } = vm.runInContext("geo", ctx);
    page.heard.mousemove({ clientX: (i % cols) * (size + gap) + 1, clientY: Math.floor(i / cols) * (size + gap) + 1 });
    return document.getElementById("tip").innerHTML;
  };
  assert.ok(hover(0).endsWith("<br>not started"), hover(0));
  assert.ok(hover(1).startsWith("<b>f1</b>") && hover(1).endsWith("<br>12 compiles, no best yet"), hover(1));
  assert.ok(hover(2).endsWith("<br>set aside: assembly"), hover(2));
  assert.ok(hover(3).endsWith("<br>set aside by agents"), hover(3));
  assert.ok(hover(4).endsWith("<br>set aside: assembly"), hover(4));

  // a poll that brings a better score for one function and a claim on another: those two cells, not all 2,000
  reset();
  live = { ...live, attempts: [{ id: 1, function: "f7", score: 3, compiled: 1, created_at: 0, n_insns: 4 }],
    claims: [{ name: "f9", agent: "claude", n_insns: 4 }] };
  await ctx.poll();
  await settle();
  assert.equal(fills("base"), 1);  // f7, in its new colour (f9 is working: it pulses on the page, not in `base`)
  assert.equal(drawn.base.filter(([k]) => k === "clearRect").length, 2);
  assert.ok(drawn.map.some(([k, n]) => k === "drawImage" && n === 3), "the page shows the changed base whole once");

  // a frame where only f9 pulses: f9's square comes back from `base`, the whole map isn't copied again
  reset();
  vm.runInContext("drawMap()", ctx);
  assert.deepEqual(drawn.map.filter(([k]) => k === "drawImage").map(([, n]) => n), [9]);
  assert.equal(fills("map"), 1);
  assert.equal(fills("base"), 0);

  // a match's flash rings reach over the neighbours: those frames draw the whole map
  reset();
  vm.runInContext("S.flash.set('f3', performance.now()); drawMap()", ctx);
  assert.ok(drawn.map.some(([k, n]) => k === "drawImage" && n === 3));

  // a poll that couldn't bring every attempt (`cut`): the whole map comes again
  live = { ...live, attempts: [], cut: true };
  asked.length = 0;
  await ctx.poll();
  await settle();
  assert.ok(asked.some((u) => u.startsWith("/api/map?slug=a") && !u.includes("since=")), asked.join(" "));
  live = { ...live, cut: false };

  // a minimised window: no live poll, no stats
  document.hidden = true;
  asked.length = 0;
  await ctx.poll();
  await vm.runInContext("loadStats()", ctx);
  await settle();
  assert.deepEqual(asked, []);
  document.hidden = false;

  // the project list: the timer's asks wait for the one under way; one asked for meanwhile (a rename) goes after it
  asked.length = 0;
  hold = "/api/projects";
  ctx.loadNav(true);
  ctx.loadNav(true);
  ctx.loadNav(true);
  await settle();
  assert.equal(asked.filter((u) => u.startsWith("/api/projects")).length, 1);
  ctx.loadNav();
  held.shift()();
  await settle();
  assert.equal(asked.filter((u) => u.startsWith("/api/projects")).length, 2);

  // hundreds of projects: the timer asks with the list's signature, and "the same" redraws nothing;
  // when one project changes, rows are reconciled in place so existing anchors stay mounted and steady
  const nav = navNode("div");
  let navMoves = 0, navEmptyHtml = "", rowWrites = 0;
  nav._onMove = () => { navMoves++; };
  nav._onInnerHTML = (html) => { navEmptyHtml = html; };
  const origCreateElement = document.createElement;
  document.createElement = (tag) => {
    const el = origCreateElement(tag);
    if (tag === "a") el._onInnerHTML = () => { rowWrites++; };
    return el;
  };
  elements.set("navProjects", nav);
  const many = Array.from({ length: 300 }, (_, i) => ({ slug: `g${i}`, title: `Game ${i}`, functions: 10, matched: i % 10,
    bytes: 10, matched_bytes: i % 10, platform_short: "PS2" }));
  many[12].title = "alpha";
  answers["/api/projects"] = (url) => (url.includes("since=s1") ? { sig: "s1", same: true } : { sig: "s1", projects: many });
  asked.length = 0;
  await ctx.loadNav();
  await ctx.loadNav(true);
  await ctx.loadNav(true);
  assert.deepEqual(asked.filter((u) => u.startsWith("/api/projects")),
    ["/api/projects?since=", "/api/projects?since=s1", "/api/projects?since=s1"]);
  assert.equal(navMoves, 300);
  assert.equal(rowWrites, 300);
  assert.equal(vm.runInContext("S.projects.length", ctx), 300);
  const count = document.getElementById("navCount");
  const slugs = () => nav.children.map((c) => c.dataset.slug);
  const navHtml = () => nav.children.length ? nav.children.map((c) => c.innerHTML).join("") : navEmptyHtml;
  assert.equal(document.getElementById("navControls").hidden, false);
  assert.equal(count.textContent, " (300)");
  assert.deepEqual(slugs().slice(0, 13), ["g12", ...many.slice(0, 12).map((p) => p.slug)]);
  assert.equal(vm.runInContext("colourOf('g299')", ctx), 0);  // the oldest keeps the first colour
  navMoves = 0; rowWrites = 0;
  vm.runInContext("renderNav()", ctx);  // the same list again (another page asked for it) touches nothing
  assert.equal(navMoves, 0);
  assert.equal(rowWrites, 0);
  // a background refresh where one project progresses updates only that row and keeps every anchor mounted
  const beforeNodes = [...nav.children];
  const updated = many.map((p) => (p.slug === "g5" ? { ...p, matched: 9, matched_bytes: 9 } : p));
  answers["/api/projects"] = () => ({ sig: "s2", projects: updated });
  await ctx.loadNav(true);
  assert.equal(navMoves, 0);
  assert.equal(rowWrites, 1);
  assert.equal(nav.children.length, 300);
  for (let i = 0; i < 300; i++) assert.strictEqual(nav.children[i], beforeNodes[i]);
  filterBox.value = "game 29";  // the filter box: only the projects whose name has what's typed
  navEvents.input();
  assert.equal(slugs().length, 11);  // Game 29, 290-299
  assert.equal(count.textContent, " (11 of 300)");
  sortBox.value = "za";
  navEvents.change();
  assert.equal(slugs()[0], "g299");
  assert.equal(count.textContent, " (11 of 300)");
  filterBox.value = "nothing matches";
  navEvents.input();
  assert.equal(count.textContent, " (0 of 300)");
  assert.match(navHtml(), /No project matches/);
  // an older server answers with the plain list
  answers["/api/projects"] = () => many.slice(0, 2);
  filterBox.value = "";
  await ctx.loadNav();
  assert.equal(vm.runInContext("S.projects.length", ctx), 2);

  assert.deepEqual(slugs(), ["g1", "g0"]);  // the selected order survives a refresh
  assert.equal(count.textContent, " (2)");
  assert.equal(document.getElementById("navControls").hidden, false);
  // projects of your other computers are rows like any other: sorted, filtered and counted with them
  ctx.remoteRow = { slug: "@mini.ts.net/volt", title: "Game 0b", room: "volt", remote: true, computer: "mini", colour: 2, functions: 10, bytes: 10,
    matched_bytes: 5, platform_short: "N64" };
  vm.runInContext("S.remote = [remoteRow]; renderNav()", ctx);
  assert.deepEqual(slugs(), ["g1", "@mini.ts.net/volt", "g0"]);
  assert.equal(count.textContent, " (3)");
  const far = nav.children[1], near = nav.children[0];
  assert.equal(far.className, near.className);
  const shape = (html) => html.replace(/title="[^"]*"/g, "").match(/<\w+ class="[a-z-]+/g).join();
  assert.equal(shape(far.innerHTML), shape(near.innerHTML));  // the same parts in the same order
  assert.match(far.innerHTML, /N64 · mini/);
  assert.match(far.innerHTML, /50\.0%/);
  vm.runInContext("S.remote = [{ ...remoteRow, opening: 'Copying the game… 40%' }]; renderNav()", ctx);
  assert.strictEqual(nav.children[1], far);  // the row stays put while it is being opened
  assert.match(far.innerHTML, /Copying the game… 40%/);
  // it is imported before it is joined: the unfinished project isn't a second row meanwhile
  vm.runInContext("S.remote = [{ ...remoteRow, title: 'Game 1', opening: 'Opening…', before: new Set(['g0']) }]; renderNav()", ctx);
  assert.deepEqual(slugs().sort(), ["@mini.ts.net/volt", "g0"]);
  vm.runInContext("S.remote = [remoteRow]; renderNav()", ctx);
  sortBox.value = "oldest";
  navEvents.change();
  assert.equal(slugs().at(-1), "@mini.ts.net/volt");  // its age isn't known here: last either way
  sortBox.value = "za";
  vm.runInContext("S.remote = []; renderNav()", ctx);
  assert.deepEqual(slugs(), ["g1", "g0"]);

  filterBox.value = "game 0";
  navEvents.input();
  assert.equal(count.textContent, " (1 of 2)");
  filterBox.value = "";
  sortBox.value = "oldest";
  navEvents.change();
  assert.deepEqual(slugs(), ["g1", "g0"]);
  sortBox.value = "newest";
  navEvents.change();
  assert.deepEqual(slugs(), ["g0", "g1"]);

  // identical titles break ties deterministically by slug regardless of backend order
  sortBox.value = "az";
  answers["/api/projects"] = () => [
    { ...many[0], slug: "banjo-b", title: "Banjo-Tooie" },
    { ...many[1], slug: "banjo-a", title: "BANJO-TOOIE" },
  ];
  await ctx.loadNav();
  assert.deepEqual(slugs(), ["banjo-a", "banjo-b"]);
  answers["/api/projects"] = () => [
    { ...many[1], slug: "banjo-a", title: "BANJO-TOOIE" },
    { ...many[0], slug: "banjo-b", title: "Banjo-Tooie" },
  ];
  await ctx.loadNav();
  assert.deepEqual(slugs(), ["banjo-a", "banjo-b"]);

  const variants = [{ project: "active-release", summary: { matched_bytes: 9 } }];
  answers["/api/projects"] = () => [
    {...many[0], variants},
    {...many[1], matched_bytes: 5},
    {...many[2], kind: "fork", ready: false},
  ];
  vm.runInContext('S.slug = "active-release"', ctx);
  await ctx.loadNav();
  sortBox.value = "progress-desc";
  navEvents.change();
  assert.deepEqual(slugs(), ["g0", "g1", "g2"]);
  assert.match(navHtml(), /90\.0%/);
  sortBox.value = "progress-asc";
  navEvents.change();
  assert.deepEqual(slugs(), ["g1", "g0", "g2"]);
  filterBox.value = "game 1";
  navEvents.input();
  assert.deepEqual(slugs(), ["g1"]);
  assert.equal(count.textContent, " (1 of 3)");

  // the stats: one ask at a time
  asked.length = 0;
  hold = "/api/stats";
  vm.runInContext("loadStats(); loadStats()", ctx);
  await settle();
  assert.equal(asked.filter((u) => u.startsWith("/api/stats")).length, 1);
  held.shift()();
  await settle();
  // the compiler answer's survey line: a console with no compiler map says that, not "it reads MIPS code only"; a
  // map with nothing tried yet says the survey will run
  const evidence = document.getElementById("compilerEvidence");
  const answer = { compiler: "gcc", flags: "", parts: [], elsewhere: [], elsewhere_count: 0, checking: false,
    survey: {}, checks: [], unit: "source file" };
  ctx.renderCompilerAnswer({ ...answer, compiler_map: false });
  assert.ok(evidence.innerHTML.includes("this console has no compiler map") &&
    !evidence.innerHTML.includes("MIPS"), evidence.innerHTML);
  ctx.renderCompilerAnswer({ ...answer, compiler_map: true });
  assert.ok(evidence.innerHTML.includes("not run yet: it runs once the game uses two compilers"), evidence.innerHTML);

  console.log("ok");
})().catch((e) => { console.error(e); process.exit(1); });
