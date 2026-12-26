// The GUI's scripts, run in node against a stand-in for the page, to test what tests/test_gui.py asks: the live
// polls of two projects, and the notification centre that tells their news. Every element is a stub that takes any
// property and any call; fetch answers from the scenario below, and an answer can be held back to play a slow poll.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

function stub() {
  const props = {};
  const fn = function () { return stub(); };
  return new Proxy(fn, {
    get(_, key) {
      if (key in props) return props[key];
      if (key === Symbol.toPrimitive) return () => "";
      if (key === Symbol.iterator) return function* () {};
      if (key === "then") return undefined;  // not a promise
      if (["clientWidth", "width", "height", "length", "scrollHeight"].includes(key)) return 0;
      if (key === "hidden") return false;
      return (props[key] = stub());
    },
    set(_, key, value) { props[key] = value; return true; },
    apply() { return stub(); },
  });
}

const held = [];  // fetches held back: [url, release]
const answers = {};  // url prefix -> answer
let hold = null;  // url prefix whose next fetch is held back
function fetch(url) {
  const prefix = Object.keys(answers).sort((a, b) => b.length - a.length).find((p) => url.startsWith(p));
  const body = prefix ? answers[prefix](url) : {};
  const res = { ok: true, json: async () => body };
  if (hold && url.startsWith(hold)) { hold = null; return new Promise((resolve) => held.push([url, () => resolve(res)])); }
  return Promise.resolve(res);
}

const toasts = [], errors = [];
const savedLocal = new Map();  // localStorage: the GUI keeps its own choices there (base.js, pages.js, agents.js)
process.on("unhandledRejection", (e) => errors.push(String(e && e.stack || e)));
const ctx = {
  console, fetch, Promise, Map, Set, JSON, Math, Date, Object, Array, String, Number, Symbol, Error, RegExp, Uint8Array, URLSearchParams,
  setTimeout: () => 0, clearTimeout: () => {}, setInterval: () => 0, clearInterval: () => {},
  requestAnimationFrame: () => 0, performance: { now: () => 0 }, navigator: stub(), URLSearchParams,
  localStorage: {
    getItem: (key) => (savedLocal.has(String(key)) ? savedLocal.get(String(key)) : null),
    setItem: (key, value) => savedLocal.set(String(key), String(value)),
    removeItem: (key) => savedLocal.delete(String(key)),
  },
  matchMedia: () => stub(), getComputedStyle: () => stub(), location: { hash: "", href: "" }, confirm: () => false,
  addEventListener: () => {}, scrollTo: () => {}, devicePixelRatio: 1, document: stub(),
};
ctx.window = ctx;
ctx.costs = [];  // /api/modelcosts rows: the model advice check below sets them
const now = Date.now() / 1000;
const overview = (slug) => ({
  slug, title: slug, kind: "rom", platform: "ps2", platform_name: "PlayStation 2", ready: true, rom: { game_code: "X" },
  compiler: { name: "EE-GCC", flags: [], installed: true, supported: true }, functions: 1, matched: 0, bytes: 1,
  matched_bytes: 0, attempts: 0, priority: [], suggestions: [], boundaries: [], compiler_ranges: [],
});
const live = (slug, events) => ({ overview: overview(slug), events, attempts: [], claims: [], sessions: [] });
// the other game's agents matched 60 functions before it was opened: none of them is news
const old = Array.from({ length: 60 }, (_, i) => ({ id: i + 1, kind: "match", detail: `func_${i}`, agent: "claude", created_at: now - 60 }));
let liveB = [];
answers["/api/state"] = () => ({ version: "test", settings: {}, agents: [], toolchains: [] });
answers["/api/projects"] = () => [];
answers["/api/agents/detected"] = () => [];
answers["/api/mapcolumns"] = () => ({ keys: ["vram", "cc", "ccx"], rows: [] });
answers["/api/knowledge"] = () => ({ auto: false, items: [] });
answers["/api/stats"] = () => ({ agents: [], matches_per_hour: new Array(24).fill(0), compiles_last_hour: 0 });
answers["/api/modelcosts?slug="] = () => ctx.costs;
answers["/api/project?slug="] = (url) => overview(url.split("=")[1]);
answers["/api/map?slug="] = () => ({ sig: "s", keys: ["name", "vram"], rows: [] });
answers["/api/live?slug=a"] = () => live("a", []);
answers["/api/live?slug=b"] = (url) => live("b", liveB.filter((e) => e.id > Number(new URL("http://x" + url).searchParams.get("e"))));
// the app-wide feed (/api/events): every project's notable events, with the project's name
let feed = old.map((e) => ({ ...e, slug: "b", project: "Ridge Racer V" }));
answers["/api/events"] = (url) => {
  const after = new URL("http://x" + url).searchParams.get("after");
  const last = Math.max(0, ...feed.map((e) => e.id));
  return after == null ? { last, events: [] } : { last, events: feed.filter((e) => e.id > Number(after)) };
};

// the server's consoles (/api/state's), as tests/test_gui.py's fixture describes them: the drop's pack table is theirs
ctx.SERVER_CONSOLES = JSON.parse(process.env.GUI_CONSOLES || "[]");
vm.createContext(ctx);
// GUI_JS: another copy of the scripts (an older one, to see the test fail there)
const js = process.env.GUI_JS || path.join(__dirname, "..", "src", "decompnet", "app", "static", "js");
for (const name of ["base", "sidebar", "home", "project", "map", "agents", "function", "deep-permuter", "compiler-groups", "steering", "pages"]) {
  vm.runInContext(fs.readFileSync(path.join(js, `${name}.js`), "utf8"), ctx, { filename: `${name}.js` });
}
ctx.toast = (html) => toasts.push(html);
const tick = () => new Promise((r) => setImmediate(r));
const SETTLE_TICKS = 50;  // turns of the event loop: enough for a chain of awaits to finish
const settle = async () => { for (let i = 0; i < SETTLE_TICKS; i++) await tick(); };

(async () => {
  await ctx.openProject("a");
  await settle();
  hold = "/api/live?slug=a";  // game A's next poll is slow (its agents keep the app busy)
  ctx.poll();
  await settle();
  liveB = old;
  const opening = ctx.openProject("b");
  await settle();
  await opening;
  for (const [, release] of held) release();  // A's slow poll comes back, after B opened
  await settle();
  liveB = old.concat([{ id: 61, kind: "match", detail: "func_new", agent: "gemini", created_at: Date.now() / 1000 + 1 }]);
  await ctx.poll();  // B's next poll: news is the notification centre's, never a project's own toast
  await settle();
  // the notification centre began where the feed was when the window opened (pages.js): 60 old matches aren't news.
  // Then B's agent matches 13 functions and A's helper pauses: two lines, a burst counted, not 14 toasts
  const t = Date.now() / 1000;
  const news = Array.from({ length: 13 }, (_, i) => ({ id: 61 + i, kind: "match", detail: `func_${100 + i}`, agent: "gemini-3.8-flash-2",
    created_at: t + i, slug: "b", project: "Ridge Racer V" }));
  news.push({ id: 74, kind: "paused", detail: "the provider is out of credit", agent: "claude-1", created_at: t + 13, slug: "a", project: "Demo Quest 64" });
  feed = feed.concat(news);
  await ctx.pollEvents();
  await settle();
  // one more match in the same burst: the same line counts up
  feed.push({ id: 75, kind: "match", detail: "func_200", agent: "claude-2", created_at: t + 14, slug: "b", project: "Ridge Racer V" });
  await ctx.pollEvents();
  await settle();
  const notes = vm.runInContext("N.live.map((x) => x.el.innerHTML.replace(/<[^>]+>/g, '').replace(/\\s+/g, ' ').trim())", ctx);
  const unread = vm.runInContext("N.unread", ctx);
  // a 32-bit Windows program's first 0x400 bytes, made by hand: the DOS header, a Rich header of [product id, build,
  // files] entries XORed with its key, the PE header with the linker's [major, minor] version (h.used: its length)
  vm.runInContext(`function pcProgram(rich, linker) {
    const key = [0x5a, 0x17, 0x3c, 0x91], bytes = [0x4d, 0x5a, ...new Array(0x3e + 0x40).fill(0)];
    if (rich.length) {
      const plain = [..."DanS"].map((c) => c.charCodeAt(0)).concat(new Array(12).fill(0));
      for (const [product, build, count] of rich) {
        const w = [((product << 16) | build) >>> 0, count];
        for (const v of w) plain.push(v & 0xff, (v >>> 8) & 0xff, (v >>> 16) & 0xff, v >>> 24);
      }
      bytes.push(...plain.map((b, i) => b ^ key[i % 4]), 0x52, 0x69, 0x63, 0x68, ...key);
    }
    while (bytes.length % 8) bytes.push(0);
    const pe = bytes.length;
    bytes.push(0x50, 0x45, 0, 0, 0x4c, 0x01, 3, 0, ...new Array(12).fill(0), 0xe0, 0, 0x02, 0x01);
    bytes.push(0x0b, 0x01, ...linker, ...new Array(0xe0 - 4).fill(0));
    const h = new Uint8Array(0x400);
    h.set(bytes);
    h[0x3c] = pe;
    h.used = bytes.length;
    return h;
  }`, ctx);
  // the page's small pure helpers, for tests of their own
  const checks = vm.runInContext(`({
    repo: ["", "hello", "git@github.com:zeldaret/oot.git", "https://example.com/owner/repo", "https://github.com/zeldaret/oot",
           "https://gitlab.com/owner/repo.git/"].map(repoProblem),
    invite: ["hello", "https://abc.trycloudflare.com/join/CODE1#room=game", "http://192.168.1.5:6481"].map(inviteProblem),
    join: [{ link: "https://abc.trycloudflare.com/join/CODE1", name: "alex", copy: "", own: true },
           { link: "https://abc.trycloudflare.com/join/CODE1", name: "a b", copy: "/x.iso", own: true },
           { link: "https://abc.trycloudflare.com/join/CODE1", name: "alex", copy: "/x.iso", own: true }].map(joinProblem),
    themes: ["", "light", "dark"].map(nextTheme),
    computers: (() => {
      const before = S.ov, members = [{ name: "alex" }, { name: "kim" }];
      S.ov = { room: { role: "guest", member: "kim", members } };
      const guest = ["@claude-1", "@alex.claude-2", "claude-3", "autopilot", "@deepseek-v4.1-2"].map((a) => computerColour(computerOf(a)));
      S.ov = { room: { role: "host", members } };
      const host = ["claude-1", "alex.claude-2", "kim.claude-3", "opencode-deepseek-v4.1-flash-1"].map((a) => computerColour(computerOf(a)));
      S.ov = { room: null };
      const alone = computerColour(computerOf("claude-1"));
      S.ov = before;
      return { guest, host, alone };
    })(),
    ps4: (() => {
      const h = new Uint8Array(64), dv = new DataView(h.buffer);
      h.set([0x7f, 0x45, 0x4c, 0x46, 2, 1]);
      dv.setUint16(18, 62, true);
      const file = { name: "eboot.elf", size: 256 };
      return [0xfe10, 0xfe04, 2, 0xfe18].map((type) => {
        dv.setUint16(16, type, true);
        return identifyHead(h, file)?.platform ?? null;
      });
    })(),
    dropped: (() => {
      const head = (at, text) => { const h = new Uint8Array(0x10000); [...text].forEach((c, i) => (h[at + i] = c.charCodeAt(0))); return h; };
      const file = { name: "SLUS_000.01", size: 0x10000 };
      return [identifyHead(head(0, "PS-X EXE"), file).platform, identifyHead(head(0x9319, "CD001"), file).platform,
              platformName("playstation"), notSupported(head(0, "PS-X EXE"), file)];
    })(),
    // Windows programs: a 64-bit one (which the PC console starts now), one for another processor, a 32-bit one, a
    // DOS one, and a 64-bit one whose optional header is a 32-bit program's (a damaged header)
    windows: [0x8664, 0xaa64, 0x14c, null, -0x8664].map((machine) => {
      const h = new Uint8Array(0x200), dv = new DataView(h.buffer);
      h.set([0x4d, 0x5a]);
      if (machine !== null) {
        dv.setUint32(0x3c, 0x80, true); h.set([0x50, 0x45, 0, 0], 0x80); dv.setUint16(0x84, Math.abs(machine), true);
      }
      if (machine === 0x14c || machine === -0x8664) dv.setUint16(0x98, 0x10b, true);
      if (machine === 0x8664) {  // PE32+: its entry at 0x1000, its image base the usual 0x140000000
        dv.setUint16(0x98, 0x20b, true); dv.setUint32(0xa8, 0x1000, true);
        dv.setUint32(0xb0, 0x40000000, true); dv.setUint32(0xb4, 1, true);
      }
      const file = { name: "game.exe", size: 0x200 };
      const info = identifyHead(h, file);
      return [info?.platform ?? null, notSupported(h, file),
              info && [info.order, hex8(info.entry), info.pack, packOf(info), info.target]];
    }),
    // the Visual C++ pack a dropped program asks for, from its Rich header or linker version: [head as hex, pack, what
    // the drop says]. tests/test_gui.py asks scratch.describe about the same bytes
    pcPack: (S.st = { ...(S.st || {}), consoles: SERVER_CONSOLES }, [
             [[0xab, 40219, 503], [0xaa, 40219, 171], [0x30, 9044, 121], [0x9d, 40219, 1]],
             [[0x0a, 8047, 169], [0x0b, 8966, 148], [0x0b, 8447, 38], [0x13, 8034, 23]],
             [[0x5d, 3077, 40], [0x5f, 3077, 300], [0x78, 50727, 1]],  // 2003's code, linked by 2005's linker
             [[0x6d, 50727, 30], [0x0b, 8168, 10]],  // no linker entry: the version that built the most files
             [], [[0x01, 0, 5]],
             [[0x105, 27027, 300], [0x102, 27027, 1]],  // 2017's own build
             [[0x105, 24210, 300], [0x102, 24210, 1]],  // 2015's: the nearest pack, 2017's
             [[0xe1, 40629, 300], [0xde, 40629, 1]],  // 2013's: still 2010's
             [], [[0x105, 30137, 300], [0x102, 30137, 1]]].map((rich, k) => {
      const h = pcProgram(rich, { 4: [9, 0], 9: [14, 16] }[k] || [6, 0]);
      const info = identifyHead(h, { name: "game.exe", size: 0x400 });
      const hex = [...h.slice(0, h.used)].map((b) => b.toString(16).padStart(2, "0")).join("");
      return [hex, info.pack, packOf(info), info.target];
    })),
    // a PSP's UMD image and programs are told apart from the PS2's; what can't be read yet says what to do instead
    psp: (() => {
      const head = (writes) => {
        const h = new Uint8Array(0x9400), dv = new DataView(h.buffer);
        writes.forEach(([at, v]) => (typeof v === "string" ? [...v].forEach((c, i) => (h[at + i] = c.charCodeAt(0))) : dv.setUint32(at, v, true)));
        return h;
      };
      const iso = { name: "game.iso", size: 0x9400 }, elf = (type, flags) => head([[0, "\x7fELF"], [5, "\x01"], [16, type], [18, "\x08"], [36, flags]]);
      const umd = head([[0x8001, "CD001"], [0x8008, "PSP GAME                        "]]);
      const ps2 = head([[0x8001, "CD001"], [0x8008, "PLAYSTATION                     "]]);
      const cso = head([[0, "CISO"], [4, 0x18], [8, 0x4000000], [16, 0x800]]);
      const zso = head([[0, "ZISO"], [4, 0x18], [8, 0x4000000], [16, 0x800]]);
      const gcCiso = head([[0, "CISO"], [4, 0x200000], [8, 0x00010101]]);
      const pbp = head([[0, "\0PBP"]]);
      const platform = (h, f = iso) => identifyHead(h, f)?.platform ?? null;
      return {
        platforms: [platform(umd), platform(ps2), platform(gcCiso), platform(cso, { name: "game.cso", size: 0x9400 }),
                    platform(elf(0xffa0, 0x10a23001)), platform(elf(2, 0x10a23001)), platform(elf(2, 0x20924001))],
        said: [notSupported(zso, { name: "game.bin", size: 0x9400 }), notSupported(pbp, { name: "EBOOT.PBP", size: 0x9400 })],
        cso: identifyHead(cso, { name: "game.cso", size: 0x9400 })?.order ?? null,
        name: platformName("playstation"),
      };
    })(),
    // the import offers every compiler of the game's console this computer lacks (every PlayStation's for a disc not read yet)
    missing: (() => {
      const before = S.st;
      S.st = { consoles: [{ id: "ps", aliases: [], installable: ["gcc-2.7.2-psx", "gcc-2.6.3-psx"] },
                          { id: "ps2", aliases: [], installable: ["ee-gcc-2.96", "mwcps2-3.0.1"] },
                          { id: "nds", aliases: [], installable: [] }],
               toolchains: [{ id: "gcc-2.7.2-psx", installed: true }, { id: "gcc-2.6.3-psx", installed: false },
                            { id: "ee-gcc-2.96", installed: false }, { id: "mwcps2-3.0.1", installed: false, license: "proprietary" }] };
      const out = [missingCompilers("ps2").map((t) => t.id), missingCompilers("playstation").length, missingCompilers("nds").length];
      S.st = before;
      return out;
    })(),
    // a GBA cartridge: the ARM branch at 0, the fixed 0x96 at 0xB2 and the complement checksum at 0xBD
    gba: (() => {
      const h = new Uint8Array(0x200), dv = new DataView(h.buffer);
      dv.setUint32(0, 0xea00002e, true);  // b 0x080000C0
      [..."DEMOQUEST\0\0\0"].forEach((c, i) => { h[0xa0 + i] = c.charCodeAt(0); });
      [..."ADQE"].forEach((c, i) => { h[0xac + i] = c.charCodeAt(0); });
      h[0xb2] = 0x96;
      let sum = 0x19;
      for (let i = 0xa0; i < 0xbd; i++) sum += h[i];
      h[0xbd] = (-sum) & 0xff;
      const file = { name: "game.gba", size: 0x200 };
      const good = identifyHead(h, file);
      h[0xbd] ^= 1;
      return { good: good && [good.platform, good.code, good.title], broken: identifyHead(h, file), said: notSupported(h, file) };
    })(),
    // a PS3's decrypted program is a big-endian ELF64 PowerPC executable; its encrypted EBOOT.BIN (a SELF) says what to do
    ps3: (() => {
      const h = new Uint8Array(0x9400), dv = new DataView(h.buffer);
      [..."\x7fELF"].forEach((c, i) => { h[i] = c.charCodeAt(0); });
      h[4] = 2; h[5] = 2;
      dv.setUint16(16, 2); dv.setUint16(18, 21); dv.setBigUint64(24, 0x13000n);
      const self = new Uint8Array(0x9400);
      [..."SCE\0"].forEach((c, i) => { self[i] = c.charCodeAt(0); });
      const good = identifyHead(h, { name: "EBOOT.ELF", size: 0x9400 });
      return { good: good && [good.platform, good.order, good.entry], self: identifyHead(self, { name: "EBOOT.BIN", size: 0x9400 }),
               said: notSupported(self, { name: "EBOOT.BIN", size: 0x9400 }) };
    })(),
    // tests/test_ds.py's header, whose checksum (0xB4DE) the server's crc16 computed: the page agrees on what's a DS ROM
    nds: (() => {
      const h = new Uint8Array(0x200), dv = new DataView(h.buffer);
      [..."DEMOQUESTDS\0ADQE"].forEach((c, i) => { h[i] = c.charCodeAt(0); });
      [0x4000, 0x02000800, 0x02000000, 0x1000].forEach((v, i) => dv.setUint32(0x20 + 4 * i, v, true));
      dv.setUint16(0x15e, 0xb4de, true);
      const file = { name: "game.nds", size: 0x4200 };
      const good = identifyHead(h, file);
      h[0] ^= 1;
      return { good: good && [good.platform, good.code, good.title], broken: identifyHead(h, file), said: notSupported(h, file) };
    })(),
    // the launcher keeps the last effort picked: Claude Code's xhigh isn't one opencode offers
    efforts: (() => {
      LZ.effort = "xhigh";
      const claude = { takes_effort: true, efforts: ["low", "medium", "high", "xhigh", "max"] };
      const opencode = { takes_effort: true, efforts: ["low", "medium", "high", "max"] };
      return [withEffort(claude, "opus"), withEffort(opencode, "deepseek/v4"), withEffort({ takes_effort: false }, "m")];
    })(),
    systemThemes: ["", "?system-theme=light", "?system-theme=dark", "?system-theme=invalid"].map((search) => {
      location.search = search;
      return systemTheme();
    }),
    search: (() => {
      const fns = [{ name: "func_80000400", vram: 0x80000400, unit: "main" }, { name: "lerp", vram: 0x80000500, unit: "main" },
                   { name: "main_loop", vram: 0x80000600, unit: "main" }];
      return [searchFunctions(fns, "ma", false), searchFunctions(fns, "main", true), searchFunctions(fns, "mai", false).length,
              searchFunctions(fns, "zzz", false)].map((r) => (Array.isArray(r) ? r.map((f) => f.name) : r));
    })(),
    // Polish is offered once half the game's own code matches: set-aside functions count on neither side
    polish: [{ functions: 274, set_aside: 241, matched: 33 }, { functions: 274, set_aside: 0, matched: 33 },
             { functions: 5, set_aside: 5, matched: 0 }, null].map(polishOffered),
    // #118: a project from another tool names a compiler decompdecomp doesn't have: the banner says so, instead of
    // taking it for a compiler with no build for this computer
    unknownCompiler: (() => {
      const before = S.ov, original = document.getElementById;
      const notice = { hidden: null, className: null, innerHTML: "", _html: null, _working: false };
      document.getElementById = (id) => (id === "compilerNotice" ? notice : original(id));
      S.ov = { slug: "a", kind: "rom", matched: 0, compiler: { toolchain: "msvcxx-x86_64", name: "msvcxx-x86_64",
        flags: ["/O2"], installed: false, supported: false, known: false, missing: [] } };
      renderCompilerNotice(S.ov);
      const said = { hidden: notice.hidden, className: notice.className, text: String(notice.innerHTML).replace(/<[^>]+>/g, "") };
      document.getElementById = original;
      S.ov = before;
      return said;
    })(),
    autopilot: burstLines([
      { id: 1, slug: "a", project: "Demo", kind: "match", agent: "autopilot", detail: "func_1", created_at: 100 },
      { id: 2, slug: "a", project: "Demo", kind: "match", agent: "autopilot", detail: "func_2", created_at: 101 },
      { id: 3, slug: "a", project: "Demo", kind: "autopilot", agent: "", detail: "2 of 95 functions matched from machine drafts", created_at: 102 },
      { id: 4, slug: "a", project: "Demo", kind: "match", agent: "claude-1", detail: "func_3", created_at: 103 },
      { id: 5, slug: "a", project: "Demo", kind: "autopilot", agent: "", detail: "0 of 1 functions matched from machine drafts", created_at: 104 },
    ]).map((g) => noteHtml(g).replace(/<[^>]+>/g, "")),
    // #99: the app's own workers' claims outlive a stopped helper (the permuter's by half an hour) and one helper
    // going between waiting and working mustn't swap the rows
    agents: (() => {
      const was = { sessions: S.sessions, claims: S.claims };
      const claim = (agent) => ({ name: "func_1", agent });
      S.sessions = [];
      S.claims = ["permuter", "@permuter", "decompdecomp", "@autopilot"].map(claim);
      const ownOnly = workingAgents().n;
      S.claims = [claim("alex.claude-1")];
      const outside = workingAgents().n;
      S.claims = [claim(null), claim(undefined)];
      const nameless = workingAgents().n;
      const at = (label, state, task = "decompile") => ({ id: label, label, state, task });
      const flip = (first, second) => [at("alpha", first), at("beta", second)].sort(sessionOrder).map((s) => s.label);
      const flipped = flip("waiting", "working"), again = flip("working", "waiting");
      const rows = [at("stopped-one", "stopped"), at("working-one", "working"), at("polishing", "waiting", "readable"),
                    at("paused-one", "paused", "readable")].sort(sessionOrder).map((s) => s.label);
      S.sessions = was.sessions; S.claims = was.claims;
      return { ownOnly, outside, nameless, flipped, again, rows };
    })(),
  })`, ctx);
  // #131: model advice shows, can be dismissed by model, stays hidden when its counts move, returns for another
  // model or after a day, and is remembered per project
  const advice = await vm.runInContext(`(async () => {
    const was = { slug: S.slug, costsAt: S.costsAt, costsSlug: S.costsSlug, modelAdvice: S.modelAdvice };
    const box = { hidden: null };
    const text = { innerHTML: "", _html: null };
    const close = { onclick: null };
    const original = document.getElementById;
    const realNow = Date.now;
    let now = 1_700_000_000_000;
    Date.now = () => now;
    document.getElementById = (id) => id === "modelAdvice" ? box : id === "modelAdviceText" ? text : id === "modelAdviceClose" ? close : original(id);
    close.onclick = dismissModelAdvice;
    try {
      const render = async (slug, model, sentence) => {
        S.slug = slug;
        costs = [{ kind: "api", model, matches: 1, usd: 1, tokens: 10, compiles: 100, advice: sentence, advice_model: model }];
        S.costsAt = 0; S.costsSlug = "";
        await renderCosts(true);
        return { hidden: box.hidden, text: text.innerHTML };
      };
      const shown = await render("advice-a", "model-a", "model-a: 100 compiles, give it fewer helpers");
      close.onclick();
      const dismissed = { hidden: box.hidden, stored: dismissedModelAdvice("advice-a") };
      const sameModel = await render("advice-a", "model-a", "model-a: 900 compiles, give it fewer helpers");
      const otherProject = await render("advice-b", "model-a", "model-a: 900 compiles, give it fewer helpers");
      const otherModel = await render("advice-a", "model-b", "model-b: a stronger model could get further");
      now += MODEL_ADVICE_MS + 1;
      const expired = await render("advice-a", "model-a", "model-a: 900 compiles, give it fewer helpers");
      return { shown, dismissed, sameModel, otherProject, otherModel, expired };
    } finally {
      Date.now = realNow;
      document.getElementById = original;
      costs = [];
      Object.assign(S, was);
    }
  })()`, ctx);
  checks.advice = advice;
  // #205: the owner's order for helpers is a project setting; the select saves it and puts the server's answer back
  // when the save is refused
  checks.claimOrder = await vm.runInContext(`(async () => {
    const was = { slug: S.slug, ov: S.ov, api, toast };
    const elements = {};
    const original = document.getElementById;
    const notes = [];
    document.getElementById = (id) => {
      if (id !== "claimOrder" && id !== "claimOrderHint") return original(id);
      return elements[id] || (elements[id] = { value: "", textContent: "" });
    };
    const calls = [];
    try {
      toast = (html) => notes.push(String(html));
      S.slug = "a"; S.ov = { slug: "a", kind: "rom", claim_order: "" };
      api = async (url, opts) => { calls.push([url, opts]); return { ...S.ov, claim_order: opts.body.order }; };
      await setClaimOrder("untried");
      const saved = { url: calls[0][0], body: calls[0][1].body, value: elements.claimOrder.value };
      api = async () => { throw new Error("The project is read-only."); };
      await setClaimOrder("hardest");
      return { saved, reverted: elements.claimOrder.value, text: elements.claimOrderHint.textContent, notes };
    } finally {
      api = was.api; toast = was.toast; S.slug = was.slug; S.ov = was.ov;
      document.getElementById = original;
    }
  })()`, ctx);
  // a project whose folder was deleted: its home card says so and Remove sends its database records away
  checks.missingProject = await vm.runInContext(`(async () => {
    const was = { projects: S.projects, dialog, api, showHome, loadNav, toast };
    const go = { onclick: null }, body = { title: "", text: "" }, calls = [], notes = [];
    const original = document.getElementById;
    document.getElementById = (id) => (id === "rmMissingGo" ? go : original(id));
    try {
      S.projects = [{ slug: "gone", title: "Gone <Game>", platform_short: "N64",
        missing: "Its folder is missing: /tmp/gone. Put it back where it was, or remove the project from decompdecomp." }];
      const html = missingProjectHtml(S.projects[0]);
      dialog = (title, text) => { body.title = title; body.text = text; return body; };
      api = async (url, options) => { calls.push([url, options]); return { ok: true }; };
      showHome = async () => { calls.push(["home"]); };
      loadNav = () => { calls.push(["nav"]); };
      toast = (html) => notes.push(String(html));
      removeMissingProject(S.projects[0]);
      await go.onclick();
      return { html, title: body.title, text: body.text, calls, notes };
    } finally {
      S.projects = was.projects; dialog = was.dialog; api = was.api;
      showHome = was.showHome; loadNav = was.loadNav; toast = was.toast;
      document.getElementById = original;
    }
  })()`, ctx);
  // a 2017 game's program dropped before the page's state arrived (review of #138): pickFile waits for the state,
  // whose PC table names the pack (it was offered 6.0-7.1's), and the import's dialog lists that 32-bit program's
  // own compilers, never the 64-bit one (setupCompilers, compilerFits)
  const state = answers["/api/state"];
  answers["/api/state"] = () => ({ ...state(), consoles: ctx.SERVER_CONSOLES });
  checks.pcDrop = await vm.runInContext(`(async () => {
    const was = S.st, original = document.getElementById, pick = { innerHTML: "" };
    document.getElementById = (id) => (id === "compilerPick" ? pick : original(id));
    try {
      S.st = null;
      const h = pcProgram([[0x105, 27027, 300], [0x102, 27027, 1]], [14, 16]);
      await pickFile({ name: "game.exe", size: h.length, slice: () => ({ arrayBuffer: async () => h.buffer }) });
      const options = [...String(pick.innerHTML).matchAll(/<option value="([^"]*)"/g)].map((m) => m[1]);
      return { pack: picked.info.pack, options };
    } finally {
      document.getElementById = original;
      S.st = was;
    }
  })()`, ctx);
  checks.pcOwnCompiler = await vm.runInContext(`(async () => {
    const was = S.st, original = document.getElementById, oldPicked = picked;
    const nodes = {};
    document.getElementById = (id) => nodes[id] || (nodes[id] = { hidden: false, checked: false, disabled: false, innerHTML: "", textContent: "", value: "", insertAdjacentHTML() {} });
    try {
      const pc = SERVER_CONSOLES.find((c) => c.id === "pc");
      const ownCompiler = { id: "MSVC/own-17.0.50727", name: "your Visual C++ 2012 (17.0.50727.1)", built: "your own copy", target: "x86", pack: "" };
      const compilers = [...pc.compilers, ownCompiler];
      const h = pcProgram([[0xce, 50727, 200], [0xcc, 50727, 1]], [11, 0]);
      const file = { name: "game.exe", size: h.length, slice: () => ({ arrayBuffer: async () => h.buffer }) };
      // Case 1: pack_by_version["11.0"] still asks for msvc2005 (no auto-own kit)
      S.st = {
        consoles: [{ ...pc, compilers, pack_by_version: { ...pc.pack_by_version, "11.0": "msvc2005" } }],
        toolchains: [{ id: "msvc", license: "proprietary", installed: false }, { id: "msvc2005", license: "proprietary", installed: false }],
      };
      await pickFile(file);
      $("own").checked = true; $("compilerPick").value = ""; updatePackConsent(picked.info);
      const autoMissing = { pack: selectedPack(picked.info), consent: !$("mwConsent").hidden, disabled: $("analyse").disabled };
      $("compilerPick").value = "MSVC/own-17.0.50727"; updatePackConsent(picked.info);
      const pickedOwn = { pack: selectedPack(picked.info), consent: !$("mwConsent").hidden, disabled: $("analyse").disabled, note: $("compilerNote").textContent };
      $("compilerPick").value = "MSVC/6.0"; updatePackConsent(picked.info);
      const pickedSix = { pack: selectedPack(picked.info), consent: !$("mwConsent").hidden, disabled: $("analyse").disabled };
      // Case 2: pack_by_version["11.0"] is "" (user has a configured VS 2012 copy)
      S.st = {
        consoles: [{ ...pc, compilers, pack_by_version: { ...pc.pack_by_version, "11.0": "" } }],
        toolchains: [{ id: "msvc", license: "proprietary", installed: false }, { id: "msvc2005", license: "proprietary", installed: false }],
      };
      await pickFile(file);
      $("own").checked = true; $("compilerPick").value = ""; updatePackConsent(picked.info);
      const autoOwn = { infoPack: picked.info.pack, packOf: packOf(picked.info), consent: !$("mwConsent").hidden, disabled: $("analyse").disabled };
      return { autoMissing, pickedOwn, pickedSix, autoOwn };
    } finally {
      document.getElementById = original;
      S.st = was;
      picked = oldPicked;
    }
  })()`, ctx);
  checks.ps4Drop = await vm.runInContext(`(async () => {
    const was = S.st, original = document.getElementById, oldPicked = picked;
    const nodes = {};
    document.getElementById = (id) => nodes[id] || (nodes[id] = { hidden: false, checked: false, innerHTML: "", textContent: "", value: "", insertAdjacentHTML() {} });
    try {
      const h = new Uint8Array(64), dv = new DataView(h.buffer);
      h.set([0x7f, 0x45, 0x4c, 0x46, 2, 1]); dv.setUint16(16, 0xfe10, true); dv.setUint16(18, 62, true);
      const out = [];
      for (const installed of [false, true]) {
        const con = { ...SERVER_CONSOLES.find((c) => c.id === "ps4"), import_error: "" };
        S.st = { consoles: [con], toolchains: [{ id: "mwcc", license: "proprietary", installed }] };
        await pickFile({ name: "eboot.elf", size: h.length, slice: () => ({ arrayBuffer: async () => h.buffer }) }, [{ name: "game.functions.jsonl", size: 20 }]);
        $("own").checked = true; updateAnalyse();
        out.push({ pack: packOf(picked.info), consent: !$("mwConsent").hidden, disabled: $("analyse").disabled,
                   note: $("compilerNote").textContent, extras: picked.extras.map((f) => f.name) });
      }
      S.st.consoles[0] = { ...S.st.consoles[0], import_error: "Run the Linux app inside WSL 2." };
      setupCompilers(picked.info); updateAnalyse();
      return { drops: out, unsupported: { disabled: $("analyse").disabled, note: $("compilerNote").textContent, consent: !$("mwConsent").hidden } };
    } finally { document.getElementById = original; S.st = was; picked = oldPicked; }
  })()`, ctx);
  answers["/api/state"] = state;
  // an Xbox program (XBEH, base address on a 4 KiB boundary), an XISO and a full dump's disc, and the 360's XEX2 refused
  checks.xbox = await vm.runInContext(`(async () => {
      const xbe = new Uint8Array(0x200), dv = new DataView(xbe.buffer);
      [..."XBEH"].forEach((c, i) => { xbe[i] = c.charCodeAt(0); });
      dv.setUint32(0x104, 0x10000, true);
      const file = { name: "default.xbe", size: 0x200 };
      const good = identifyHead(xbe, file);
      dv.setUint32(0x104, 0x10001, true);
      const disc = (at) => ({ name: "game.iso", size: at + 0x800, slice: (a, b) => ({ arrayBuffer: async () => {
        const out = new Uint8Array(b - a);
        if (a === at) [..."MICROSOFT*XBOX*MEDIA"].forEach((c, i) => { out[i] = c.charCodeAt(0); });
        return out.buffer;
      } }) });
      const x360 = new Uint8Array(0x200);
      [..."XEX2"].forEach((c, i) => { x360[i] = c.charCodeAt(0); });
      return { good: good && [good.platform, good.order], misaligned: identifyHead(xbe, file),
               iso: (await identifyXboxDisc(disc(0x10000)))?.platform, dump: (await identifyXboxDisc(disc(0x18310000)))?.platform,
               plain: await identifyXboxDisc(disc(0x20000)), x360: notSupported(x360, { name: "a.xex" }) };
    })()`, ctx);
  // Compiler comparison is available to all ROM consoles, including non-MIPS GBA and PS3.
  checks.compilerComparisonConsoles = vm.runInContext(`(() => {
    const previous = S.ov, original = document.getElementById, elements = new Map();
    document.getElementById = id => {
      if (!elements.has(id)) elements.set(id, { hidden: false, textContent: '', innerHTML: '', querySelector: () => null, querySelectorAll: () => [] });
      return elements.get(id);
    };
    try {
      return ['gba', 'ps3', 'n64', 'pc'].map(platform => {
        S.ov = { kind: platform === 'pc' ? 'fork' : 'rom' };
        renderCompilerAnswer({ compiler: 'test', flags: '', parts: [], elsewhere: [], checks: [], survey: {} });
        return [platform, elements.get('installedCompilerTest').hidden];
      });
    } finally { S.ov = previous; document.getElementById = original; }
  })()`, ctx);
  // #241: the start disabled the button until the job existed, and only the end of the job enabled it again, so its
  // Stop comparison couldn't be clicked while a comparison ran. The job here stays running (the poll's sleep never
  // ends), as a long comparison's does.
  const cancelled = [];
  answers["/api/compilermap"] = (url) => (url.includes("compiler_results") ? { results: [], ran: true, job: null } : { job: "cmp1" });
  answers["/api/job?id=cmp1"] = () => ({ id: "cmp1", state: "running", log: [], result: null,
    progress: { phase: "testing", function: "f", tested: 1, combinations: 4, completed: 0, total: 3 } });
  answers["/api/job/cancel"] = (url) => { cancelled.push(url); return { ok: true }; };
  ctx.cancelledJobs = cancelled;
  checks.compilerStop = await vm.runInContext(`(async () => {
    const original = document.getElementById, elements = new Map();
    document.getElementById = (id) => { if (!elements.has(id)) elements.set(id, makeStub(id)); return elements.get(id); };
    function makeStub(id) {
      const el = { id, hidden: false, disabled: false, checked: false, textContent: '', dataset: {},
                   querySelector: () => ({ textContent: '', dataset: {} }) };
      return el;
    }
    try {
      const button = $('testInstalledCompilers');
      const starting = startOrStopCompilerComparison();
      const whileStarting = button.disabled;
      await starting;
      for (let i = 0; i < 50; i++) await null;  // the job's first poll (fetch answers at once)
      const running = { disabled: button.disabled, text: button.textContent };
      await startOrStopCompilerComparison();
      return { whileStarting, running, stopping: button.textContent, cancels: cancelledJobs.length };
    } finally { document.getElementById = original; }
  })()`, ctx);
  // #316: a GameCube user whose disc was too big to copy through the window gave the game's folder twice. The path
  // dialog takes any game's folder, and under a dropped game only a PC game's is offered its path for what the file
  // leaves out (games_in_folders): an Xbox game has no DLLs beside it, whatever it inherits from the PC.
  const stateAnswer = answers["/api/state"];
  answers["/api/state"] = () => ({ ...stateAnswer(), consoles: ctx.SERVER_CONSOLES });
  checks.pathDialog = await vm.runInContext(`(async () => {
    const was = { st: S.st, dialog, picked }, original = document.getElementById, notes = [];
    const status = { insertAdjacentHTML(_where, html) { notes.push(html); } };
    document.getElementById = (id) => (id === "romStatus" ? status : original(id));
    const body = { title: "", text: "", querySelector: () => ({}) };
    try {
      dialog = (title, text) => { body.title = title; body.text = text; return body; };
      askPath("That's a folder");
      const xbe = new Uint8Array(0x200), dv = new DataView(xbe.buffer);
      [..."XBEH"].forEach((c, i) => { xbe[i] = c.charCodeAt(0); });
      dv.setUint32(0x104, 0x10000, true);
      const offered = {}, exe = pcProgram([[0x105, 27027, 300], [0x102, 27027, 1]], [14, 16]);
      const dll = exe.slice(), at = new DataView(dll.buffer);  // the same program, a DLL by its header
      at.setUint16(at.getUint32(0x3c, true) + 22, 0x2102, true);
      for (const [platform, name, bytes] of [["pc", "game.exe", exe], ["dll", "engine.bin", dll], ["xbox", "default.xbe", xbe]]) {
        notes.length = 0;
        S.st = null;  // the state loads as on the page: /api/state's consoles
        await pickFile({ name, size: bytes.length, slice: () => ({ arrayBuffer: async () => bytes.buffer }) });
        offered[platform] = [picked.info.platform, [...notes], picked.info.order];
      }
      return { title: body.title, text: body.text, offered };
    } finally { S.st = was.st; dialog = was.dialog; picked = was.picked; document.getElementById = original; }
  })()`, ctx);
  answers["/api/state"] = stateAnswer;
  process.stdout.write(JSON.stringify({ toasts, notes, unread, errors, checks }));
})().catch((e) => { console.error(e); process.exit(1); });
