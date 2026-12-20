"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ home */
let picked = null;

/* Once, after this version's first start: the old `decomp mcp` entries it took out of the agents' settings
   (app/cleanup.py), each a sentence from the app, until the user dismisses them. Those entries started decompdecomp
   again whenever it was closed. */
function renderBridgesNotice() {
  const st = S.st || {}, removed = Array.isArray(st.bridges_removed) ? st.bridges_removed : [];
  const box = $("bridgesNotice");
  box.hidden = !removed.length || !!(st.settings && st.settings.bridges_removed_seen);
  if (box.hidden) return;
  setHtml(box, `<span><b>decompdecomp removed its old connection from your agents.</b> It isn't needed any more: helpers get
    what they need from the app itself.<ul class="small">${removed.map((s) => `<li>${esc(s)}</li>`).join("")}</ul></span>
    <button class="ghost small-btn" type="button" id="bridgesOk">Dismiss</button>`);
  $("bridgesOk").onclick = async () => {
    box.hidden = true;
    try { S.st.settings = await api("/api/settings", { method: "POST", body: { bridges_removed_seen: true } }); } catch { /* it shows again next time */ }
  };
}

async function showHome() {
  show("home");
  resetDrop();
  syncLibraryPick();
  loadState().then(syncLibraryPick).catch(() => {});  // the version and the compiler lists: the projects don't wait for them
  let projects;
  try { projects = S.projects = await api("/api/projects"); } catch { projects = S.projects || []; }
  renderNav();
  const box = $("projects");
  box.innerHTML = "";
  $("recent").hidden = !projects.length;
  $("home").classList.toggle("returning", projects.length > 0);
  /* With hundreds of projects, appending each card to the live page laid it out once per card: the cards go in
     together, and their meters fill in one frame. */
  const cards = [], meters = [];
  for (const p of projects) {
    const pct = codePct(p);
    if (p.missing) {
      const card = document.createElement("article");
      card.className = "card missing";
      card.innerHTML = missingProjectHtml(p);
      card.querySelector("[data-remove-project]").onclick = () => removeMissingProject(p);
      cards.push(card);
      continue;
    }
    const a = document.createElement("a");
    a.className = "card";
    a.href = `#/p/${p.slug}`;
    if (p.broken) {
      a.innerHTML = `<div class="cc-top"><span class="plat">?</span></div><div><h4>${esc(p.title)}</h4>
        <p class="meta err-text">Can't be opened: ${esc(p.broken)}</p></div>`;
      cards.push(a);
      continue;
    }
    const meta = p.kind === "fork"
      ? `${p.origin === "scratch" ? "from scratch" : "public decomp"}${p.version ? " · " + esc(p.version) : ""}${p.ready ? "" : " · needs setup"}`
      : `${esc(p.rom?.game_code || "")}${p.rom?.region ? " · " + esc(p.rom.region) : ""} · ${esc(p.compiler?.name || "")}`;
    if (p.progress_error) a.title = p.progress_error;
    a.innerHTML = `<div class="cc-top"><span class="plat">${esc(p.platform_name || "?")}</span><span class="grow"></span><span class="meta">${esc(since(p.last_activity))}</span><span class="swatch pc-${colourOf(p.slug)}" aria-hidden="true"></span></div>
      <div><h4>${esc(p.title)}</h4><p class="meta ${p.progress_error ? "err-text" : ""}">${p.progress_error ? "Progress needs attention: " + esc(p.progress_error) : meta}</p></div>
      <div class="meter"><i></i></div><p class="meta"><b>${pctNum(pct)}%</b> of code · ${(p.matched || 0).toLocaleString()} / ${cFunctions(p).toLocaleString()} functions</p>`;
    cards.push(a);
    meters.push([a.querySelector(".meter i"), pct]);
  }
  box.append(...cards);
  requestAnimationFrame(() => { for (const [bar, pct] of meters) bar.style.width = pct + "%"; });
}

/* A project whose folder was deleted from the computer: its database records can still be removed here. */
function missingProjectHtml(p) {
  return `<div class="cc-top"><span class="plat">${esc(p.platform_short || p.platform_name || "?")}</span><span class="grow"></span><span class="swatch pc-${colourOf(p.slug)}" aria-hidden="true"></span></div>
    <div><h4>${esc(p.title)}</h4><p class="meta err-text">${esc(p.missing)}</p></div>
    <div class="row"><button class="ghost small-btn" type="button" data-remove-project="${esc(p.slug)}">Remove project…</button></div>`;
}

function removeMissingProject(p) {
  dialog("Remove project", `<p>Remove <b>${esc(p.title)}</b> from decompdecomp? Its folder is missing, so only decompdecomp's records of it (its matches and notes) are deleted.</p>
    <p class="muted small">${esc(p.missing || "")}</p>
    <div class="row"><button class="primary" id="rmMissingGo" type="button">Remove</button><button class="ghost" data-close type="button">Cancel</button></div>`);
  const go = $("rmMissingGo");
  go.onclick = async () => {
    if (go.disabled) return;  // (one removal at a time: a second click waits for the first's answer)
    go.disabled = true; go.textContent = "Removing…";
    try {
      await api("/api/delete", { method: "POST", body: { slug: p.slug } });
      closeDialog();
      await showHome();
      loadNav();
      toast("Project removed from decompdecomp.");
    } catch (e) {
      go.disabled = false; go.textContent = "Remove";
      toast(esc(e.message), "err");
    }
  };
}

function resetDrop() {
  picked = null;
  $("errRetry").onclick = null;
  $("dropIdle").hidden = false;
  $("dropPicked").hidden = true;
  $("dropBusy").hidden = true;
  $("dropError").hidden = true;
  $("own").checked = false;
  $("analyse").disabled = true;
  $("file").value = "";
}

const drop = $("drop");
drop.addEventListener("click", (e) => { if (!$("dropIdle").hidden && !e.target.closest("button")) $("file").click(); });
drop.addEventListener("keydown", (e) => { if ((e.key === "Enter" || e.key === " ") && !$("dropIdle").hidden && e.target === drop) { e.preventDefault(); $("file").click(); } });
drop.addEventListener("dragover", (e) => { e.preventDefault(); drop.classList.add("over"); });
drop.addEventListener("dragleave", () => drop.classList.remove("over"));
drop.addEventListener("drop", (e) => {
  e.preventDefault(); drop.classList.remove("over");
  // a folder doesn't come through the browser: the path dialog reads it where it is (a PC game's .exe and its DLLs)
  if (e.dataTransfer.items?.[0]?.webkitGetAsEntry?.()?.isDirectory) return askPath("That's a folder: give its path here, and decompdecomp reads the game from it where it is.");
  pickFiles(e.dataTransfer.files);
});
$("file").addEventListener("change", () => pickFiles($("file").files));
/* A file dropped anywhere on the page goes to the same place: the panel is a small target, and a browser's default is
   to navigate away from the app and lose the view. Only while the add-game panel is the one showing. */
document.addEventListener("dragover", (e) => {
  if (e.dataTransfer?.types?.includes("Files") && !$("dropIdle").hidden) e.preventDefault();
});
document.addEventListener("drop", (e) => {
  if (!e.dataTransfer?.files?.length || $("dropIdle").hidden || drop.contains(e.target)) return;
  e.preventDefault();
  pickFiles(e.dataTransfer.files);
});
/* A disc image is read where it is when it can be: copying it through the browser sends every byte, and only the
   game's boot executable is wanted. */
const DISC_PLATFORMS = new Set(["xbox360", "xbox", "playstation", "ps2", "psp", "ps3"]);
const NO_COPY_ABOVE = 1024 ** 3;
/* A game with its PC debug symbols or PS4 function map. */
const DEBUG_FILE = /\.(pdb|map)$|(?:^|\.)functions\.jsonl$/i;
function pickFiles(list) {
  const files = [...list], debug = files.filter((f) => DEBUG_FILE.test(f.name));
  const game = files.find((f) => !debug.includes(f)) || files[0];
  if (game) pickFile(game, debug.filter((f) => f !== game));
}
$("own").addEventListener("change", updateAnalyse);
$("cancelPick").onclick = resetDrop;

/* Read the header in the browser so the user sees what they picked before anything happens. */
function parseRom(buf) {
  const b = new Uint8Array(buf);
  const magic = [b[0], b[1], b[2], b[3]].map((x) => x.toString(16).padStart(2, "0")).join("");
  const order = { "80371240": "z64", "37804012": "v64", "40123780": "n64" }[magic];
  if (!order) throw new Error("This doesn't look like an N64 ROM (.z64, .n64 or .v64).");
  const z = new Uint8Array(Math.min(b.length, 0x101000));
  for (let i = 0; i < z.length; i += 4) {
    const w = order === "z64" ? [b[i], b[i + 1], b[i + 2], b[i + 3]] : order === "v64" ? [b[i + 1], b[i], b[i + 3], b[i + 2]] : [b[i + 3], b[i + 2], b[i + 1], b[i]];
    z.set(w, i);
  }
  const text = (from, to) => Array.from(z.slice(from, to)).map((c) => (c >= 32 && c < 127 ? String.fromCharCode(c) : "")).join("").trim();
  const dv = new DataView(z.buffer);
  let jumps = 0, branches = 0;
  for (let i = 0x1000; i + 4 <= z.length; i += 4) {
    const w = dv.getUint32(i);
    if (w >>> 26 === 2) jumps++;
    else if ((w & 0xffff0000) >>> 0 === 0x10000000) branches++;
  }
  const regions = { E: "North America", J: "Japan", P: "Europe", D: "Germany", F: "France", U: "Australia", I: "Italy", S: "Spain", A: "All regions", X: "Europe", Y: "Europe" };
  const code = text(0x3b, 0x3f);
  return {
    title: text(0x20, 0x34) || "Untitled", code, region: regions[code[3]] || "Unknown",
    size: b.length, order, entry: dv.getUint32(8), compiler: branches > jumps ? "IDO" : "KMC",
  };
}

/* Whether the import offers a compiler for what was dropped: only those for the program's processor (a 32-bit PC
   game's, never the 64-bit compiler, whose code can't match it; Compiler.target). The import refuses another all the
   same (scratch.create). */
const compilerFits = (info, compiler) => !info?.target || !compiler.target || compiler.target === info.target;

/* What the user dropped, from its first bytes (nothing is uploaded until they confirm). */
const platformName = (p) => ({ gcwii: "GameCube or Wii", playstation: "PlayStation 1, 2 or PSP" }[p] || consoleOf(p)?.name || "");
/* What installing a console's proprietary compiler pack (its first pack) means, and how its compiler is picked. */
const CW_PACK = {
  mwcc: { title: "CodeWarrior", text: "Install CodeWarrior, the compilers GameCube and Wii games were built with (about 80 MB). It's proprietary software, kept by the decomp community: only if you accept that.",
    note: "Not sure? Keep the default; you can change it later in configure.py if functions don't match." },
  msvc: { title: "Visual C++", text: "Install Visual C++ 6.0, 7.0 and 7.1, the compilers most PC games of 1998-2005 were built with (about 50 MB). It's proprietary software, kept by the decomp community: only if you accept that.",
    note: "decompdecomp reads which Visual C++ built the game from the program itself when it can; you can change it later in tools/configure.py. The functions are found by Ghidra (installed once, 540 MB, needs Java 21+)." },
  msvc2015: { title: "Visual C++ 2017",
    text: "Install Visual C++ 2017 and its Windows 10 SDK, the compiler PC games of 2015-2019 were built with (about "
      + "220 MB): this game's program says it builds with it. It's proprietary software, kept by the decomp "
      + "community: only if you accept that. On Linux and macOS it runs through wine, which you install.",
    note: "decompdecomp reads which Visual C++ built the game from the program itself (a version it doesn't have yet "
      + "builds with the nearest it has, and the import says so); you can change it later in tools/configure.py. The "
      + "functions are found by Ghidra (installed once, 540 MB, needs Java 21+); a 64-bit program lists its own, and "
      + "Ghidra names them." },
  msvc2005: { title: "Visual C++ 2005-2010", text: "Install Visual C++ 2005, 2008 and 2010, the compilers PC games of 2005-2012 were built with (about 600 MB): this game's program says it's one of them. It's proprietary software, kept by the decomp community: only if you accept that.",
    note: "decompdecomp reads which Visual C++ built the game from the program itself; you can change it later in tools/configure.py. The functions are found by Ghidra (installed once, 540 MB, needs Java 21+)." },
  mwccarm: { title: "CodeWarrior for DS", text: "Install CodeWarrior for DS, the 24 compiler versions DS games were built with (about 50 MB). It's proprietary software, kept by the decomp community: only if you accept that.",
    note: "Not sure? Keep the default. Games mix versions: a file the game built with another one gets it later, when a helper finds the version its functions match with." },
};
// a pack not written up above (a newer Visual C++'s): its toolchain's own name and description say what it is
const cwPack = (id) => CW_PACK[id] || ((tc) => ({ title: tc?.name || id, note: CW_PACK.msvc2015.note,
  text: `Install ${tc?.name || id}: ${tc?.description || ""} It's proprietary software, kept by the decomp community: `
    + "only if you accept that." }))((S.st?.toolchains || []).find((t) => t.id === id));
// the pack the game's program asks for (a PC game's Visual C++: pcPack), else its console's first
const packOf = (info) => {
  const id = info?.pack || consoleOf(info?.platform)?.packs[0];
  return CW_PACK[id] || (S.st?.toolchains || []).some((t) => t.id === id && t.license === "proprietary") ? id : "";
};

/* Which Visual C++ pack a 32-bit Windows program needs, from the head bytes the drop has read: scratch.describe in
   short, and the pack its version builds with the server's (the PC console's pack_by_version, its 2015-and-newer
   builds' vc14_builds), so a new pack needs nothing here. A game of 2005-2010 was offered the 6.0-7.1 pack, and its
   import then asked for 2005-2010's. Its Rich header
   counts the files each tool built (product id << 16 | build, XORed with its key): the compiler whose build is also
   the linker's built the game's own code, else the version that built the most files; without a Rich header, the
   linker's version says. (tests/test_pc_debug.py keeps these ids scratch.RICH_COMPILERS' and RICH_LINKERS'.) */
const RICH_COMPILERS = {  // version -> its compilers' product ids (whole-program ones too), as [from, to) ranges
  "6.0": [[0x0a, 0x0c], [0x15, 0x19], [0x23, 0x25], [0x30, 0x36]], "7.0": [[0x1c, 0x1e], [0x39, 0x3b], [0x2b, 0x2d], [0x41, 0x45]],
  "7.1": [[0x4c, 0x56], [0x5f, 0x69]], "8.0": [[0x6d, 0x77], [0x82, 0x83]], "9.0": [[0x83, 0x87], [0x89, 0x90]],
  "10.0": [[0xaa, 0xac], [0xbc, 0xbe], [0xae, 0xb5], [0xc0, 0xc7]], "11.0": [[0xce, 0xd0], [0xd2, 0xd9]],
  "12.0": [[0xe0, 0xe2], [0xf2, 0xf4], [0xe4, 0xeb], [0xf6, 0xfd]], "14": [[0x104, 0x106], [0x108, 0x10f]],
};
const RICH_LINKERS = [0x04, 0x13, 0x1e, 0x20, 0x25, 0x28, 0x3c, 0x3d, 0x47, 0x56, 0x5a, 0x78, 0x91, 0x9d, 0xba, 0xcc,
  0xde, 0xf0, 0x102];
function pcPack(head, pe) {
  const pc = consoleOf("pc") || {};
  const word = (at) => new DataView(head.buffer).getUint32(at, true);
  const find = (bytes, from, to, back) => {
    for (let at = back ? to - 4 : from; back ? at >= from : at <= to - 4; at += back ? -1 : 1)
      if (bytes.every((b, i) => head[at + i] === b)) return at;
    return -1;
  };
  const end = find([0x52, 0x69, 0x63, 0x68], 0x80, pe, false);  // "Rich", then its key
  const start = end > 0 ? find([..."DanS"].map((c, i) => c.charCodeAt(0) ^ head[end + 4 + i]), 0, end, true) : -1;
  const files = new Map(), linkers = new Set();  // "version build" -> files it compiled; the linkers' builds
  for (let at = start + 16; start >= 0 && at + 8 <= end; at += 8) {
    const comp = (word(at) ^ word(end + 4)) >>> 0, count = (word(at + 4) ^ word(end + 4)) >>> 0;
    const product = comp >>> 16, build = comp & 0xffff;
    if (RICH_LINKERS.includes(product)) linkers.add(build);
    let version = Object.keys(RICH_COMPILERS)
      .find((v) => RICH_COMPILERS[v].some(([lo, hi]) => product >= lo && product < hi));
    // 2015 and newer share ids: their builds say which
    if (version === "14") version = (pc.vc14_builds || []).find(([first]) => build >= first)?.[1] || "14.0";
    if (version) files.set(`${version} ${build}`, (files.get(`${version} ${build}`) || 0) + count);
  }
  const most = (counts) => [...counts].reduce((best, kv) => (kv[1] > best[1] ? kv : best))[0];
  let version;
  if (!files.size) {  // the linker's version: 6.0, 7.10, 8.0, 14.16...
    const major = head[pe + 24 + 2], minor = head[pe + 24 + 3];
    version = major === 6 ? "6.0" : major === 7 ? (minor >= 10 ? "7.1" : "7.0")
      : `${major}.${major === 14 ? Math.floor(minor / 10) : 0}`;
  }
  else if ([...files.keys()].some((k) => linkers.has(+k.split(" ")[1])))
    version = most([...files].filter(([k]) => linkers.has(+k.split(" ")[1]))).split(" ")[0];
  else {
    const byVersion = new Map();
    for (const [k, n] of files) byVersion.set(k.split(" ")[0], (byVersion.get(k.split(" ")[0]) || 0) + n);
    version = most(byVersion);
  }
  const packs = pc.pack_by_version || {};
  return packs[version] || packs[""] || "msvc";
}
const MB = (n) => (n < 1048576 ? `${Math.max(1, Math.round(n / 1024))} KiB` : `${(n / 1048576).toFixed(n < 10485760 ? 1 : 0)} MiB`);

/* A DS ROM (consoles/nds/scratch.is_nds): the header's own CRC-16 is right and the ARM9 program sits in main RAM. */
function isNds(head, dv) {
  if (head.length < 0x200) return false;
  let crc = 0xffff;
  for (let i = 0; i < 0x15e; i++) {
    crc ^= head[i];
    for (let b = 0; b < 8; b++) crc = crc & 1 ? (crc >>> 1) ^ 0xa001 : crc >>> 1;
  }
  const off = dv.getUint32(0x20, true), entry = dv.getUint32(0x24, true), ram = dv.getUint32(0x28, true), size = dv.getUint32(0x2c, true);
  return crc === dv.getUint16(0x15e, true) && off >= 0x200 && ram >= 0x02000000 && ram < 0x02400000 && entry >= ram && entry < ram + size;
}

/* A .cso (a compressed UMD or PlayStation disc; a .zso is its LZ4 kind): its CISO header starts with its own size
   (0x18, or 0 from older tools) where a GameCube or Wii CISO has its block size, 2 MiB by default
   (consoles/ps2/cso.py and consoles/gc_wii/scratch.py tell them apart the same way). */
const PSP_CISO_HEADER_SIZES = [0, 0x18];
const isPspCiso = (head, magic = "CISO") => head.length >= 8 && String.fromCharCode(...head.slice(0, 4)) === magic
  && PSP_CISO_HEADER_SIZES.includes(new DataView(head.buffer).getUint32(4, true));
// a PSP's ELF: a PRX module by its type, or a program whose flags name the Allegrex (a PS2's name the R5900)
const ELF_TYPE_PSP_PRX = 0xffa0, ELF_MACH_BITS = 0x00ff0000, ELF_MACH_ALLEGREX = 0x00a20000;
// a GBA cartridge: an ARM `b` at 0, the fixed 0x96 at 0xB2, and the header's complement checksum at 0xBD
function isGbaHead(head) {
  if (head.length < 0xc0 || head[0xb2] !== 0x96 || head[3] !== 0xea) return false;
  let sum = 0x19;
  for (let i = 0xa0; i < 0xbd; i++) sum += head[i];
  return ((-sum) & 0xff) === head[0xbd];
}

/* An original Xbox program (XBE): "XBEH", and a base address on a 4 KiB boundary at 0x104. */
function isXbe(head, dv) {
  return head.length >= 0x178 && dv.getUint32(0, true) === 0x48454258 && dv.getUint32(0x104, true) % 0x1000 === 0;
}

/* An Xbox disc image (XDVDFS): its descriptor is at 64 KiB in an XISO or a game-partition rip, and past the video
   partition in a full dump. A full dump starts like a DVD video disc, so this is asked before the other disc checks.
   An Xbox 360 dump keeps its game partition at a fixed offset per generation: 0xFD90000 (XGD2) or 0x2080000 (XGD3).
   Where the filesystem sits at the XISO offset, the boot executable's name says which console it is (default.xex is
   Xbox 360, default.xbe the original Xbox) — a 360 disc's video partition is ISO 9660, which the checks below would
   otherwise read as a PlayStation disc. */
async function identifyXboxDisc(file) {
  const MAGIC = "MICROSOFT*XBOX*MEDIA";
  const stem = file.name.replace(/\.[^.]*$/, "");
  const readAt = async (at, length) => new Uint8Array(await file.slice(at, at + length).arrayBuffer());
  const magicAt = async (at) => {
    if (file.size < at + MAGIC.length) return false;
    return String.fromCharCode(...await readAt(at, MAGIC.length)) === MAGIC;
  };
  const bootName = async (descriptor) => {  // the boot executable in the root directory: default.xex or default.xbe
    // The root directory is a binary tree (each entry: left/right child offsets in 4-byte units from the table's
    // start), as iso.py walks it. Its first entry is the tree's root, which is not the boot executable when it sorts
    // elsewhere ("Media"): reading only that one tagged such a 360 rip as an original Xbox disc.
    const head = await readAt(descriptor, 0x20);
    const view = new DataView(head.buffer);
    const sector = view.getUint32(0x14, true);
    const size = Math.min(Math.max(view.getUint32(0x18, true), 2048), 1 << 20);
    if (!sector || file.size < sector * 2048 + 14) return "";
    const table = await readAt(sector * 2048, size);
    const names = [], seen = new Set(), pending = [0];
    while (pending.length && names.length < 4096) {
      const at = pending.pop();
      if (seen.has(at) || at + 14 > table.length) continue;
      seen.add(at);
      const entry = new DataView(table.buffer, table.byteOffset + at, 14);
      const nameLength = table[at + 13];  // left/right (4), sector (4), size (4), attributes (1), name length (1)
      if (nameLength) names.push(String.fromCharCode(...table.slice(at + 14, at + 14 + nameLength)).toLowerCase());
      for (const child of [entry.getUint16(0, true), entry.getUint16(2, true)]) if (child && child !== 0xffff) pending.push(child * 4);
    }
    return names.find((name) => name === "default.xex") || names.find((name) => name === "default.xbe")
      || names.find((name) => name.endsWith(".xex") || name.endsWith(".xbe")) || "";
  };
  for (const at of [0xFD90000 + 0x10000, 0x2080000 + 0x10000]) {
    if (await magicAt(at)) return { title: stem, size: file.size, platform: "xbox360", order: "Xbox 360 disc image" };
  }
  for (const at of [0x10000, 0x18310000]) {
    if (!await magicAt(at)) continue;
    const boot = at === 0x10000 ? await bootName(at).catch(() => "") : "";
    return boot.endsWith(".xex")
      ? { title: stem, size: file.size, platform: "xbox360", order: "Xbox 360 disc image" }
      : { title: stem, size: file.size, platform: "xbox", order: "Xbox disc image" };
  }
  return null;
}

function identifyHead(head, file) {
  const dv = new DataView(head.buffer);
  const text = (a, b) => String.fromCharCode(...head.slice(a, b));
  const ascii = (a, b) => text(a, b).split("\0")[0].replace(/[^\x20-\x7e]/g, "").trim();
  const stem = file.name.replace(/\.[^.]*$/, "");
  const base = { title: stem, size: file.size };
  const pe = text(0, 2) === "MZ" && head.length >= 0x40 ? dv.getUint32(0x3c, true) : 0;
  if (isNds(head, dv)) return { ...base, platform: "nds", order: "DS ROM", code: ascii(12, 16), title: ascii(0, 12) || stem, entry: dv.getUint32(0x24, true) };
  if (isGbaHead(head)) return { ...base, platform: "gba", order: "GBA ROM", code: ascii(0xac, 0xb0), title: ascii(0xa0, 0xac) || stem, entry: dv.getUint32(0, true) };
  // a 32-bit x86 Windows program (PE32) or a 64-bit x64 one (PE32+, its image base 8 bytes at 24 of its optional
  // header): every 64-bit game builds with 2017's 64-bit compiler, the packs' only one (the server says which pack)
  const machine = pe && pe + 0x40 <= head.length && text(pe, pe + 4) === "PE\0\0" ? dv.getUint16(pe + 4, true) : 0;
  const pe32 = machine === 0x14c && dv.getUint16(pe + 24, true) === 0x10b;
  const pe64 = machine === 0x8664 && dv.getUint16(pe + 24, true) === 0x20b;
  if (pe32 || pe64) {
    const imageBase = pe64 ? dv.getUint32(pe + 52, true) * 2 ** 32 + dv.getUint32(pe + 48, true)
      : dv.getUint32(pe + 52, true);
    return { ...base, platform: "win32", order: pe64 ? "64-bit Windows program (.exe)" : "Windows program (.exe)",
      entry: imageBase + dv.getUint32(pe + 40, true),
      pack: pe64 ? consoleOf("pc")?.pack_x64 || "msvc2015" : pcPack(head, pe), target: pe64 ? "x64" : "x86" };
  }
  if (isXbe(head, dv)) return { ...base, platform: "xbox", order: "Xbox program (XBE)" };
  // an XEX2's header directory, security header and payload must fit in that order (big-endian offsets, as the
  // server's is_xex2 checks); an entry lives in a header directory, not the first bytes, so say "from the disc"
  if (head.length >= 24 && text(0, 4) === "XEX2") {
    const payload = dv.getUint32(8), security = dv.getUint32(16), count = dv.getUint32(20);
    if (count <= 4096 && 24 + count * 8 <= security && security + 8 <= payload)
      return { ...base, platform: "xbox360", order: "Xbox 360 program (XEX2)" };
  }
  if (head.length >= 64 && text(0, 4) === "\x7fELF" && head[4] === 2 && head[5] === 1
      && [0xfe10, 0xfe04].includes(dv.getUint16(16, true)) && dv.getUint16(18, true) === 62)
    return { ...base, platform: "ps4", order: "decrypted Orbis ELF", entry: Number(dv.getBigUint64(24, true)) };
  if (text(0, 8) === "PS-X EXE") return { ...base, platform: "ps", order: "PS-X EXE program", entry: dv.getUint32(0x10, true) };
  // a PSP's UMD image names its system in the volume descriptor ("PSP GAME"); which other PlayStation a disc is
  // for, its SYSTEM.CNF says (the server reads it, and a CHD's too, which the browser can't look into)
  if (text(0x8001, 0x8006) === "CD001" && ascii(0x8008, 0x8028) === "PSP GAME") return { ...base, platform: "psp", order: "UMD disc image" };
  if (text(0x8001, 0x8006) === "CD001" || text(0x9319, 0x931e) === "CD001" || text(0x9311, 0x9316) === "CD001") return { ...base, platform: "playstation", order: "disc image" };
  if (text(0, 8) === "MComprHD") return { ...base, platform: "playstation", order: "CHD disc image" };
  // which PlayStation's disc a CSO holds is inside its compressed blocks: the server reads them
  if (isPspCiso(head)) return { ...base, platform: "playstation", order: "CSO disc image" };
  if (text(0, 4) === "\x7fELF" && head[5] === 1 && dv.getUint16(18, true) === 8) {
    const prx = dv.getUint16(16, true) === ELF_TYPE_PSP_PRX, psp = prx || (dv.getUint32(36, true) & ELF_MACH_BITS) === ELF_MACH_ALLEGREX;
    return { ...base, platform: psp ? "psp" : "ps2", order: prx ? "PRX module" : "ELF program", entry: dv.getUint32(24, true) };
  }
  // a PS3's program: a big-endian ELF64 executable for the 64-bit PowerPC (a retail EBOOT.BIN is a SELF: notSupported says so)
  if (text(0, 4) === "\x7fELF" && head[4] === 2 && head[5] === 2 && head.length >= 0x20 && dv.getUint16(16) === 2 && dv.getUint16(18) === 21)
    return { ...base, platform: "ps3", order: "ELF program", entry: Number(dv.getBigUint64(24)) };
  if (head.length > 0x60 && dv.getUint32(0x1c) === 0xc2339f3d) return { ...base, platform: "gc", order: "disc image", code: ascii(0, 6), title: ascii(0x20, 0x80) || stem };
  if (head.length > 0x60 && dv.getUint32(0x18) === 0x5d1c9ea3) return { ...base, platform: "wii", order: "disc image", code: ascii(0, 6), title: ascii(0x20, 0x80) || stem };
  const packed = { "RVZ\x01": "RVZ", "WIA\x01": "WIA", WBFS: "WBFS", CISO: "CISO" }[text(0, 4)] || (dv.getUint32(0, true) === 0xb10bc001 ? "GCZ" : null);
  if (packed) return { ...base, platform: "gcwii", order: `${packed} disc image` };
  if (head.length >= 0x100) {  // a DOL: section offsets, addresses and sizes that make sense, entry in RAM
    const entry = dv.getUint32(0xe0);
    let used = 0, ok = entry >= 0x80000000 && entry < 0x81800000;
    for (let i = 0; i < 18 && ok; i++) {
      const off = dv.getUint32(i * 4), addr = dv.getUint32(72 + i * 4), size = dv.getUint32(144 + i * 4);
      if (!size) continue;
      used++;
      ok = off >= 0x100 && off + size <= file.size && addr >= 0x80000000 && addr < 0x81800000;
    }
    if (ok && used) return { ...base, platform: "gc", order: "program (DOL)", entry };
  }
  return null;
}

/* Files people try that decompdecomp can't start from: say what they are and why, not just "no". */
function notSupported(head, file) {
  const text = (a, b) => String.fromCharCode(...head.slice(a, b));
  const ext = (file.name.match(/\.([^.]+)$/) || [])[1]?.toLowerCase() || "";
  if (text(0, 2) === "MZ") {  // (a 32-bit x86 or 64-bit x64 one is identifyHead's): which machine, from its PE header
    const dv = new DataView(head.buffer), pe = head.length >= 0x40 ? dv.getUint32(0x3c, true) : 0;
    const machine = pe && pe + 6 <= head.length && text(pe, pe + 4) === "PE\0\0" ? dv.getUint16(pe + 4, true) : 0;
    if (machine === 0x14c || machine === 0x8664) {
      return "That Windows program's header is damaged: its optional header isn't a 32-bit or 64-bit program's. "
        + "Try a clean copy of the game's .exe.";
    }
    if (machine) {
      return "That Windows program isn't for an x86 processor (it's for ARM or another one). decompdecomp starts PC "
        + "games from their 32-bit or 64-bit x86 .exe.";
    }
    return "That's a DOS program, not a Windows one. decompdecomp starts PC games from their 32-bit or 64-bit "
      + "Windows .exe.";
  }
  if (ext === "nds") return "That doesn't look like a DS ROM: its header's checksum is wrong. Try a clean dump of your cartridge.";
  if (ext === "gba") return "That doesn't look like a Game Boy Advance ROM: its header's branch, fixed 0x96 byte or checksum is wrong. Try a clean dump of your cartridge.";
  if (ext === "xex") return "That doesn't look like an XEX2 program: try a clean copy.";
  if (["nsp", "xci", "nso", "nro", "nca"].includes(ext) || text(0, 4) === "NSO0" || text(0, 4) === "PFS0") return "That's a Nintendo Switch file. Switch games aren't supported yet.";
  if (["sfc", "smc"].includes(ext)) return "That's a Super Nintendo ROM. SNES games were written in assembly, not compiled from C, so there's no C source to match.";
  if (["nes", "gb", "gbc", "md", "gen", "sms", "gg", "pce"].includes(ext)) return "Games for that console were written in assembly, not compiled from C, so there's no C source to match.";
  if (ext === "cue") return "That's the .cue sheet: pick the .bin file next to it (the track with the game's data, usually Track 1).";
  if (["zip", "7z", "rar"].includes(ext)) return "That's an archive: unpack it first, then drop the game file inside.";
  if (ext === "apk") return "Android apps aren't supported yet.";
  if (isPspCiso(head, "ZISO") || ext === "zso") return "That's a ZSO image (LZ4-compressed), which decompdecomp can't read yet: decompress it to .iso first (maxcso --decompress does that), then drop the .iso.";
  if (text(0, 4) === "\0PBP" || ext === "pbp") return "That's a PSP EBOOT.PBP, a container: its program (DATA.PSP inside) is encrypted. Drop the game's UMD image (.iso) instead, or extract and decrypt the program first and drop that (.elf or .prx).";
  if (text(0, 4) === "SCE\0") return "That's a PlayStation 3 SELF (an encrypted EBOOT.BIN). decompdecomp never decrypts games: decrypt your own copy first with your own tools and keys (RPCS3 can do it for a game you installed), then drop the resulting EBOOT.ELF.";
  if (text(0, 4) === "~PSP") return "That's an encrypted PSP program. Decrypt it first and drop the decrypted .elf or .prx, or drop the game's UMD image (.iso).";
  return null;
}
// 1.0.3 rewrote most of the app: every platform is being tested again, and reports are how a platform moves up
const TRY_AND_TELL = `This version is new, so <a href="https://github.com/RetroReversing/decompdecomp/issues" target="_blank" rel="noopener">tell us how it goes</a> on your game.`;
const NOT_A_GAME = "That isn't a game file decompdecomp can start from scratch (yet). For other platforms, continue a public decomp.";

async function pickFile(file, extras = []) {
  const head = new Uint8Array(await file.slice(0, 0x9400).arrayBuffer());
  // dropped before the page finished loading: the state first, as what the file is needs it (a PC program's pack is
  // the server's table: pcPack), and so do the compiler lists
  if (!S.st) await loadState().catch(() => {});
  let info = await identifyXboxDisc(file).catch(() => null) || identifyHead(head, file), buf = file;
  if (!info) {
    const why = notSupported(head, file);
    if (why || file.size > 64 * 1024 * 1024) return toast(esc(why || NOT_A_GAME), "err");
    buf = await file.arrayBuffer();
    try { info = parseRom(buf); info.platform = "n64"; } catch (e) {
      return toast(esc(NOT_A_GAME), "err");
    }
  }
  // Send only the sidecars this console reads beside its uploaded program.
  picked = { buf, info, name: file.name, extras: extras.filter((f) => info.platform === "win32" ? /\.(pdb|map)$/i.test(f.name)
    : (info.platform === "ps4" || info.platform === "xbox360") && /(?:^|\.)functions\.jsonl$/i.test(f.name)) };
  $("romFile").textContent = file.name;
  $("romTitle").textContent = info.title;
  const p = info.platform;
  const facts = p === "n64"
    ? [["Game code", info.code || "—"], ["Region", info.region], ["Size", MB(info.size)], ["Format", info.order],
       ["Entry", hex8(info.entry)], ["Looks like", info.compiler === "IDO" ? "IDO" : "GCC (KMC)"]]
    : [["Platform", platformName(p)], ["Format", info.order], ["Size", MB(info.size)],
       info.code ? ["Game ID", info.code] : ["Entry", info.entry != null ? hex8(info.entry) : "from the disc"],
       ["Project", consoleOf(p)?.layout || ""], ...(picked.extras.length ? [["Function maps / debug symbols", picked.extras.map((f) => f.name).join(", ")]] : [])];
  $("romFacts").innerHTML = facts.map(([k, v]) => `<div><dt>${k}</dt><dd>${esc(v)}</dd></div>`).join("");
  const level = platformStatus(p);
  $("romStatus").hidden = !level;
  $("romStatus").className = `plat-status ${level || ""}`;
  $("romStatus").innerHTML = level === "recommended"
    ? `<b>★ Recommended platform.</b> The most tested path to a full decomp you can port and mod. ${TRY_AND_TELL}`
    : `<b>Beta.</b> ${esc(platformName(p) || "This platform")} works, and needs more games tried on it. ${TRY_AND_TELL}`;
  if (consoleOf(p)?.games_in_folders) {  // a dropped .exe comes alone: its path brings the game's own DLLs along
    $("romStatus").insertAdjacentHTML("beforeend", ` A dropped file comes alone: for the game's own DLLs too, <button class="link-btn" type="button" id="romByPath">use its path</button> (its folder, or the .exe) instead.`);
    $("romByPath").onclick = (e) => { e.stopPropagation(); resetDrop(); askPath(); };
  }
  // A disc image would be copied through the browser byte for byte, and only its boot executable is wanted: read it
  // where it is instead. Also offered for any large file, whichever console it turns out to be.
  if (typeof Blob !== "undefined" && file instanceof Blob && (DISC_PLATFORMS.has(p) || info.size >= NO_COPY_ABOVE)) {
    $("romStatus").insertAdjacentHTML("beforeend",
      ` Copying ${MB(info.size)} through the browser is slow: <button class="link-btn" type="button" id="romNoCopy">read it where it is</button> instead.`);
    $("romNoCopy").onclick = (e) => {
      e.stopPropagation(); resetDrop();
      askPath("That image stays where it is: decompdecomp reads the game out of it in place, without copying it.");
    };
  }
  setupCompilers(info);
  $("dropIdle").hidden = true;
  $("dropPicked").hidden = false;
  updateAnalyse();
}

function setupCompilers(info) {
  const p = info.platform, select = $("compilerPick"), note = $("compilerNote");
  const con = consoleOf(p) || { mode: "", compilers: [], packs: [], default_compiler: "" };
  $("compilerRow").hidden = false; note.hidden = true; $("mwConsent").hidden = true; $("mwAccept").checked = false;
  $("allCompilers").hidden = true;
  // where the import recognises library code: the project covers the game's own code, or the whole program
  $("scopeRow").hidden = !con.sets_aside; $("scopePick").value = "game";
  // a ROM-mode game can also be laid out as a project folder where its console exports a rebuildable tree
  $("layoutRow").hidden = !(con.mode === "rom" && (con.features || []).includes("export")); $("layoutPick").checked = false;
  // the console's own import questions (Console.import_options: Xbox asks about link-time code generation)
  $("importOptions").innerHTML = (con.import_options || []).map((o) => `<div class="row"><label class="field grow"><span>${esc(o.label)}</span><select data-option="${esc(o.id)}">${o.choices.map((c) => `<option value="${esc(c.value)}">${esc(c.text)}</option>`).join("")}</select></label></div>`).join("");
  if (con.mode === "rom" || p === "playstation") {
    // every compiler of its console first, so the import's test tries them all (a guess from the program can miss)
    const missing = missingCompilers(p), owned = missing.filter((t) => t.license === "proprietary");
    $("allCompilers").hidden = !missing.length;
    $("allAccept").checked = !owned.length;  // consent to proprietary software is the user's tick, never ours
    $("allText").textContent = `Install the ${plural(missing.length, "missing compiler")} first, so the import tests which one built the game`
      + (owned.length ? `. ${owned.map((t) => t.name).join(" and ")} ${owned.length > 1 ? "are" : "is"} proprietary software, kept by the decomp community: tick this only if you accept that.` : ".");
  }
  if (con.mode === "rom") {
    if (info.order.endsWith("disc image")) {
      $("compilerRow").hidden = true; note.hidden = false;
      note.textContent = "The compiler is picked from the disc's program, then tested on its code. You can change it later.";
    } else fillCompilers(select, info.compiler === "IDO" ? "ido-7.1" : con.default_compiler, con.id);
    return;
  }
  // a project of the community's kind: the compiler versions its build knows (a compressed GameCube or Wii disc: both)
  const shown = p === "gcwii" ? [consoleOf("gc"), consoleOf("wii")].filter(Boolean) : [con];
  const chosen = (c, v) => v.id === c.default_compiler && (p !== "gcwii" || c.id === "gc");
  const options = (c) => c.compilers.filter((v) => compilerFits(info, v))
    .map((v) => `<option value="${esc(v.id)}" ${chosen(c, v) ? "selected" : ""}>${esc(v.name)}</option>`).join("");
  select.innerHTML = shown.map((c) => `<optgroup label="${esc(c.name)}">${options(c)}</optgroup>`).join("")
    + (con.default_compiler ? "" : `<option value="" selected>Let decompdecomp pick (from the program itself)</option>`);
  const pack = packOf(info);
  note.hidden = false;
  note.textContent = con.import_error || con.import_note || (pack ? cwPack(pack).note : "This project uses its console's compiler. Install it in Compilers & tools before importing.");
  if (!pack || con.import_error) return;
  $("mwText").textContent = cwPack(pack).text;
  $("mwConsent").hidden = !!(S.st?.toolchains || []).find((t) => t.id === pack && t.installed);
}

/* The compilers of a game's console this computer doesn't have (every PlayStation's for a disc not read yet: a CHD
   can be a PSP game's too). */
function missingCompilers(p) {
  const cons = p === "playstation" ? ["ps", "ps2", "psp"].map(consoleOf) : [consoleOf(p)];
  const tcs = S.st?.toolchains || [];
  return cons.filter(Boolean).flatMap((c) => c.installable || []).map((id) => tcs.find((t) => t.id === id)).filter((t) => t && !t.installed);
}

function updateAnalyse() {
  const needsConsent = !$("mwConsent").hidden;
  $("analyse").disabled = !!consoleOf(picked?.info?.platform)?.import_error || !$("own").checked || (needsConsent && !$("mwAccept").checked);
}
$("mwAccept").addEventListener("change", updateAnalyse);

/* `only`: the project's own (its overview's compilers: a 32-bit PC game's 32-bit ones, a 64-bit game's 64-bit one). */
function fillCompilers(select, current, platform, only) {
  // the console's compilers
  const own = (consoleOf(platform)?.compilers || []).map((c) => c.id).filter((id) => !only || only.includes(id));
  const tcs = (S.st?.toolchains || []).filter((t) => t.kind === "compiler" && (!own.length || own.includes(t.id)));
  if (own.length && !tcs.length) {  // versions of a compiler pack (DS's CodeWarriors), not toolchains of their own
    select.innerHTML = consoleOf(platform).compilers.filter((c) => own.includes(c.id))
      .map((c) => `<option value="${esc(c.id)}" ${c.id === current ? "selected" : ""}>${esc(c.name)}</option>`)
      .join("");
    return;
  }
  select.innerHTML = tcs.map((t) => {
    const note = !t.supported ? " (not available on this computer)" : t.installed ? "" : t.license === "proprietary" ? " (install in Compilers & tools)" : " (will be installed)";
    return `<option value="${esc(t.id)}" ${t.id === current ? "selected" : ""} ${t.supported ? "" : "disabled"}>${esc(t.name)} · ${esc(t.use)}${note}</option>`;
  }).join("");
}

let importRunning = false;
async function runImport(query, file, title, name = "") {
  if (importRunning) return;
  importRunning = true;
  $("dropError").hidden = true;
  $("errRetry").onclick = null;
  $("dropIdle").hidden = true;
  $("dropPicked").hidden = true;
  $("dropBusy").hidden = false;
  $("busyTitle").textContent = title;
  $("busyStep").textContent = "starting";
  const logEl = $("jobLog");
  const workBar = $("impWork");
  logEl.textContent = "";
  logEl._workBar = workBar;
  logEl._workStatus = $("busyStep");
  workBar.className = "workbar";
  workBar.setAttribute("aria-label", "Importing project");
  for (const attr of ["aria-valuemin", "aria-valuemax", "aria-valuenow"]) workBar.removeAttribute(attr);
  $("impUp").hidden = !(file instanceof Blob);
  $("impWork").hidden = file instanceof Blob;
  const t0 = Date.now();
  const tick = setInterval(() => {
    const s = Math.round((Date.now() - t0) / 1000);
    $("busyTime").textContent = s >= 3 ? ` · ${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}` : "";
  }, 1000);
  try {
    let started;
    if (file instanceof Blob) {
      started = await uploadFile(`/api/import?${query}&name=${encodeURIComponent(name || file.name || "game.bin")}`, file,
        (p) => { $("impUp").firstElementChild.style.width = (p * 100).toFixed(1) + "%"; $("busyTitle").textContent = p < 1 ? `Copying ${title.replace(/^\w+ /, "")} into decompdecomp… ${(p * 100).toFixed(0)}%` : title; });
    } else {
      started = await api(`/api/import?${query}`, { method: "POST", raw: file ?? new ArrayBuffer(0) });
    }
    $("impUp").hidden = true;
    $("impWork").hidden = false;
    const res = await followJob(started.job, logEl, (log, job) => {
      if (job?.progress?.steps) {
        updateWorkProgress(logEl, job.progress);
        return;
      }
      const last = log.filter((l) => l.trim()).pop();
      if (last) $("busyStep").textContent = last.trim().replace(/\s+/g, " ").slice(0, 120);
    });
    loadNav();
    location.hash = `#/p/${res.slug}`;
    if (res.repository_warning) toast(esc(res.repository_warning), "err");
  } catch (e) {
    importFailed(name || title.replace(/^\w+ |…$/g, ""), e, $("jobLog").textContent, () => runImport(query, file, title, name));
  } finally {
    importRunning = false;
    clearInterval(tick);
    $("busyTime").textContent = "";
    workBar.hidden = true;
    delete logEl._workBar;
    delete logEl._workStatus;
  }
}

/* A failed import stays on screen with what happened, ready to report: a toast is gone before it's read. */
function importFailed(name, e, logText, retry) {
  $("errRetry").hidden = !retry;
  $("errRetry").onclick = retry ? (event) => {
    event.stopPropagation();
    // Consume the action immediately, before any upload or prerequisite request.
    $("errRetry").onclick = null;
    $("dropError").hidden = true;
    return retry();
  } : null;
  const job = e.job || {};
  const log = (job.log ? job.log.join("\n") : logText || "").trim();
  $("dropIdle").hidden = true; $("dropPicked").hidden = true; $("dropBusy").hidden = true;
  $("dropError").hidden = false;
  $("errName").textContent = name || "the game";
  $("errMsg").textContent = e.message;
  $("errLog").textContent = [log, job.trace].filter(Boolean).join("\n\n") || "(nothing was logged)";
  // the log shows here: a link would leave the app's window for the user's browser, which the app doesn't answer
  $("errLogLink").onclick = async () => {
    try {
      const res = await fetch("/api/log");
      $("errLog").textContent = await res.text();
      $("errLog").closest("details").open = true;
      $("errLog").scrollTop = $("errLog").scrollHeight;
    } catch (e) { toast(esc(e.message), "err"); }
  };
  $("errCopy").onclick = async () => {
    if (await copyText(bugReport([`Importing: ${name}`, `Error: ${e.message}`], [log, job.trace].filter(Boolean).join("\n")))) toast("Copied: paste it into a GitHub issue");
    else toast("Couldn't reach the clipboard: select the text under What happened instead", "err");
  };
}
$("errBack").onclick = (e) => { e.stopPropagation(); resetDrop(); };

async function ensureCodeWarrior() {
  if ($("mwConsent").hidden) return;
  const id = packOf(picked?.info);
  if (!id) return;
  $("busyTitle").textContent = `Installing ${cwPack(id).title}…`;
  const { job } = await api("/api/toolchain", { method: "POST", body: { id, accept_license: true } });
  await followJob(job, $("jobLog"));
  await loadState();
}

$("analyse").onclick = async () => {
  if (!picked || $("analyse").disabled) return;
  const tc = $("compilerRow").hidden ? "" : $("compilerPick").value;
  const title = `Analysing ${picked.info.title}…`;
  if (!$("mwConsent").hidden) {
    $("dropPicked").hidden = true; $("dropBusy").hidden = false; $("impUp").hidden = true;
    try { await ensureCodeWarrior(); } catch (e) {
      importFailed(cwPack(packOf(picked.info)).title, e, $("jobLog").textContent, () => $("analyse").onclick());
      return;
    }
  }
  // the debug files go after the game in the same upload; the server cuts them off and puts them beside it
  const body = new Blob([picked.buf, ...picked.extras]);
  const scope = $("scopeRow").hidden ? "" : $("scopePick").value;
  const all = !$("allCompilers").hidden && $("allAccept").checked ? "&all_compilers=1&accept=1" : "";
  const extras = picked.extras.length ? `&extras=${encodeURIComponent(JSON.stringify(picked.extras.map((f) => [f.name, f.size])))}` : "";
  const chosen = Object.fromEntries([...$("importOptions").querySelectorAll("select[data-option]")].map((s) => [s.dataset.option, s.value]));
  const options = Object.keys(chosen).length ? `&options=${encodeURIComponent(JSON.stringify(chosen))}` : "";
  const layout = !$("layoutRow").hidden && $("layoutPick").checked ? "&layout=project" : "";
  runImport(`confirmed=1${tc ? `&toolchain=${encodeURIComponent(tc)}` : ""}${scope ? `&scope=${scope}` : ""}${options}${layout}${all}${extras}`, body, title, picked.name);
};
$("pathPick").onclick = (e) => { e.stopPropagation(); askPath(); };
function askPath(why = "", path = "") {
  // the game isn't known yet: the scope question shows when any platform's import recognises library code
  const asks = (S.st?.consoles || []).some((c) => c.sets_aside);
  const body = dialog("Use a file or folder on this computer", `${why ? `<p>${esc(why)}</p>` : ""}<p class="muted">For big disc images, and for a Windows game with DLLs of its own: decompdecomp reads the game where it is instead of copying it through the browser. A Windows game's folder, or its .exe, brings the game's own DLLs along (the import says which it found, and which it left out).</p>
    <label class="field"><span>Path to the game file, or a Windows game's folder</span><span class="pick-row"><input id="ppPath" class="mono" placeholder="/home/me/games/my-game.iso"><button class="ghost small-btn" type="button" data-pick="file" data-for="ppPath" data-title="Your copy of the game">File…</button><button class="ghost small-btn" type="button" data-pick="folder" data-for="ppPath" data-title="The game's folder">Folder…</button></span></label>
    ${asks ? `<label class="field"><span>What should this project cover? (where decompdecomp recognises library code)</span><select id="ppScope">
      <option value="game" selected>The game's own code: library and middleware code it recognises is left out of agents' work and progress</option>
      <option value="program">The whole program: every function is decompiled and counted</option></select></label>` : ""}
    <label class="check"><input type="checkbox" id="ppOwn"><span>This is my own copy of this game, obtained legally. The results stay with me for my own use.</span></label>
    <div class="row"><button class="primary" id="ppGo" type="button" disabled>Start decompiling</button><button class="ghost" data-close type="button">Cancel</button></div>`);
  if (path) body.querySelector("#ppPath").value = path;
  body.querySelector("#ppOwn").onchange = () => { $("ppGo").disabled = !$("ppOwn").checked; };
  body.querySelector("#ppGo").onclick = () => {
    const path = $("ppPath").value.trim();
    if (!path) return;
    const scope = asks ? $("ppScope").value : "";
    closeDialog();
    runImport(`confirmed=1&path=${encodeURIComponent(path)}${scope ? `&scope=${scope}` : ""}`, undefined, "Analysing your game…");
  };
}
/* The ROM library (Settings) on the home screen: pick a game from the folder the user keeps their games in, or set that
   folder up right here when there's none yet. Listing reads only each file's first bytes (romlibrary.games), as a job
   with progress and Stop; the list is kept per folder, so opening the panel again is instant. */
const romLib = { job: null, folder: "", games: null, message: "", filter: "", sort: { key: "name", descending: false }, error: "",
  selected: new Set(), batch: { job: null, stopping: false, result: null, error: "" } };
function syncLibraryPick() {
  const folder = S.st?.settings?.rom_library || "";
  $("libraryPick").textContent = folder ? "Choose from your ROM library" : "Set up a ROM library to pick games from";
  $("libraryPick").title = folder || "Keep your games in one folder and pick them from a list here";
}
$("libraryPick").onclick = async (e) => {
  e.stopPropagation();
  if (!S.st) await loadState().catch(() => {});
  openRomLibrary();
};
function openRomLibrary() {
  const folder = S.st?.settings?.rom_library || "";
  if (!folder) return romLibrarySetup();
  const body = dialog("Your ROM library", `<p class="muted">Start one of your games, or tick several and import them together. Games that already have a project aren't listed. decompdecomp reads each game where it is, without copying it, and starts from what others published for it on decompile.wtf: its function names and its matches.</p>
    <p class="small"><span class="muted">Folder:</span> <span class="mono">${esc(folder)}</span> · <button class="link-btn" type="button" id="rlChange">Change folder</button></p>
    <div class="row"><input id="rlFilter" class="grow" type="search" placeholder="Filter games" aria-label="Filter games" value="${esc(romLib.filter)}">
      <button class="ghost" type="button" id="rlRun">Look again</button></div>
    <pre class="joblog" id="rlLog" hidden></pre>
    <div class="rl-batch" id="rlBatch" hidden>
      <label class="check"><input type="checkbox" id="rlOwn"><span>These are my own copies of these games, obtained legally. The results stay with me for my own use.</span></label>
      <div class="row"><button class="primary" type="button" id="rlImport" disabled>Import selected</button><span class="muted small" id="rlPicked"></span></div>
      <pre class="joblog" id="rlBatchLog" hidden></pre>
      <div id="rlBatchResult"></div>
    </div>
    <div id="rlList"></div>`, "rom-library");
  body.querySelector("#rlChange").onclick = () => romLibrarySetup(folder);
  body.querySelector("#rlFilter").oninput = (ev) => { romLib.filter = ev.target.value; renderRomLibrary(); };
  body.querySelector("#rlRun").onclick = () => romLib.job ? stopRomLibrary() : listRomLibrary();
  body.querySelector("#rlOwn").onchange = () => renderRomBatch();
  body.querySelector("#rlImport").onclick = () => romLib.batch.job ? stopRomBatch() : importRomLibrary();
  // A batch import started earlier (in this window or another) is found again and followed here.
  if (romLib.batch.job) followRomBatch(romLib.batch.job);
  else api("/api/rom-library/import").then(({ job }) => { if (job && !romLib.batch.job) { romLib.batch.job = job; followRomBatch(job); } }).catch(() => {});
  if (romLib.job) followRomLibrary(romLib.job);
  else if (romLib.folder !== folder || !romLib.games) listRomLibrary();
  else { renderRomLibrary(); romLibraryStatus(romLib.message); }
}
function romLibrarySetup(current = "") {
  const body = dialog(current ? "Change the ROM library folder" : "Set up your ROM library", `<p>Keep your own copies of your games in one folder (subfolders are fine), and pick them from a list here instead of finding each file. decompdecomp only reads the folder: it never moves, copies or uploads your games.</p>
    <p class="muted small">The same folder finds the game a community decomp needs when you set one up.</p>
    <label class="field"><span>ROM library folder</span><span class="pick-row"><input id="rlFolder" class="mono" placeholder="/Volumes/Data/ROMs" value="${esc(current)}"><button class="ghost small-btn" type="button" data-pick="folder" data-for="rlFolder" data-title="ROM library folder">Folder…</button></span></label>
    <p class="err-msg" id="rlSetupErr" role="alert" hidden></p>
    <div class="row"><button class="primary" id="rlSave" type="button" ${current ? "" : "disabled"}>Save and show my games</button><button class="ghost" data-close type="button">Cancel</button></div>`, "rom-library");
  const input = body.querySelector("#rlFolder"), save = body.querySelector("#rlSave"), err = body.querySelector("#rlSetupErr");
  input.oninput = () => { save.disabled = !input.value.trim(); };
  save.onclick = async () => {
    const folder = input.value.trim();
    if (!folder) return;
    save.disabled = true;
    save.textContent = "Saving…";
    err.hidden = true;
    try {
      S.st.settings = await api("/api/settings", { method: "POST", body: { rom_library: folder } });
      if (romLib.job) api("/api/job/cancel", { method: "POST", body: { id: romLib.job } }).catch(() => {});
      romLib.job = null;
      romLib.games = null;
      syncLibraryPick();
      toast("ROM library saved.");
      openRomLibrary();
    } catch (e) {
      err.textContent = e.message;
      err.hidden = false;
      save.disabled = false;
      save.textContent = "Save and show my games";
    }
  };
  input.focus();
}
const romLibraryOpen = () => S.dialogKind === "rom-library" && $("rlLog");
function romLibraryStatus(text, state = "done") {
  const log = $("rlLog");
  if (!log || !text) return;
  if (!log._workStatus) beginWork(log, text)();
  log._workStatus.textContent = text;
  log._workStatus.dataset.state = state;
}
async function listRomLibrary() {
  if (romLib.job) return;
  const button = $("rlRun");
  if (button) button.disabled = true;  // before the request: no second start
  romLib.error = "";
  try {
    const { job, folder } = await api("/api/rom-library/games", { method: "POST" });
    if (!job) { syncLibraryPick(); return romLibrarySetup(); }
    romLib.job = job;
    romLib.folder = folder;
    romLib.games = null;
    await followRomLibrary(job);
  } catch (e) {
    if (romLibraryOpen()) { showJobError($("rlLog"), e.message); $("rlRun").disabled = false; }
  }
}
/* One follower per job: the drawer can be closed and opened again (or replaced by another panel) while it runs, so
   every update looks up the drawer that is showing now and gives it the bar and Stop. */
let romLibFollowing = null;
function romLibraryRunning() {
  if (!romLibraryOpen()) return null;
  const log = $("rlLog"), button = $("rlRun");
  if (!log._romFinish) log._romFinish = beginWork(log, "Looking for games in your ROM library", [], "ROM library listed.");
  if (!button.dataset.stopping) { button.textContent = "Stop"; button.disabled = false; }
  return log;
}
async function followRomLibrary(job) {
  romLibraryRunning();
  renderRomLibrary();
  if (romLibFollowing === job) return;
  romLibFollowing = job;
  let message = "", failed = "";
  try {
    const result = await followJob(job, null, (_, j) => { if (romLib.job !== job) return; const log = romLibraryRunning(); if (log) updateWorkProgress(log, j.progress); });
    if (romLib.job !== job) return;  // the folder changed while it ran: its list is someone else's now
    romLib.games = result.games;
    romLib.hidden = result.hidden || 0;
    const listed = new Set(result.games.map((g) => g.path));  // a ticked game that's gone (imported, moved) isn't
    romLib.selected = new Set([...romLib.selected].filter((path) => listed.has(path)));
    message = romLib.message = result.message;
  } catch (e) {
    failed = romLib.error = e.message;
  } finally {
    if (romLibFollowing === job) romLibFollowing = null;
    if (romLib.job === job) romLib.job = null;
    if (romLibraryOpen() && !romLib.job) {
      const log = $("rlLog"), button = $("rlRun");
      log._romFinish?.();
      log._romFinish = null;
      if (failed) showJobError(log, failed);
      else romLibraryStatus(message);
      delete button.dataset.stopping;
      button.textContent = "Look again";
      button.disabled = false;
      renderRomLibrary();
    }
  }
}
async function stopRomLibrary() {
  const job = romLib.job, button = $("rlRun");
  button.disabled = true;
  button.dataset.stopping = "1";
  button.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: job } }); }
  catch (e) {
    if (romLibraryOpen()) showJobError($("rlLog"), e.message);
    if (romLib.job === job && button.isConnected) { delete button.dataset.stopping; button.textContent = "Stop"; button.disabled = false; }
  }
}
function renderRomLibrary() {
  const box = $("rlList");
  if (!box || S.dialogKind !== "rom-library") return;
  if (!romLib.games) { box.innerHTML = ""; renderRomBatch(); return; }
  if (!romLib.games.length && romLib.hidden) {
    renderRomBatch();
    box.innerHTML = `<p class="muted">Every game here already has a project. Add more games to the folder, or <button class="link-btn" type="button" id="rlChange2">choose another folder</button>.</p>`;
    box.querySelector("#rlChange2").onclick = () => romLibrarySetup(romLib.folder);
    return;
  }
  if (!romLib.games.length) {
    renderRomBatch();
    box.innerHTML = `<p class="muted">No game files decompdecomp can start from were found here. Games inside .zip or .7z archives need unpacking first, or <button class="link-btn" type="button" id="rlChange2">choose another folder</button>.</p>`;
    box.querySelector("#rlChange2").onclick = () => romLibrarySetup(romLib.folder);
    return;
  }
  const words = romLib.filter.trim().toLowerCase().split(/\s+/).filter(Boolean);
  const rows = romLib.games.map((g, i) => ({ ...g, i })).filter((g) => {
    const hay = `${g.name} ${g.folder} ${g.platform_name} ${g.platform_short}`.toLowerCase();
    return words.every((w) => hay.includes(w));
  });
  const { key, descending } = romLib.sort;
  const value = (g) => key === "size" ? g.size : key === "progress" ? g.progress?.percent : key === "platform" ? g.platform_name.toLowerCase() : key === "folder" ? g.folder.toLowerCase() : g.name.toLowerCase();
  rows.sort((a, b) => {
    const x = value(a), y = value(b);
    if ((x == null) !== (y == null)) return x == null ? 1 : -1;  // a game decompile.wtf doesn't have: last either way
    return (x < y ? -1 : x > y ? 1 : 0) * (descending ? -1 : 1) || a.i - b.i;
  });
  const cols = [["name", "Game file"], ["platform", "Console"], ["progress", "decompile.wtf"], ["folder", "Folder"], ["size", "Size"]];
  const head = cols.map(([k, label]) => `<th scope="col" aria-sort="${key === k ? descending ? "descending" : "ascending" : "none"}"><button type="button" class="table-sort" data-rl-sort="${k}"${k === "progress" ? ` title="How much of the game's code others have matched, on decompile.wtf"` : ""}>${label}<span aria-hidden="true">${key === k ? descending ? " ↓" : " ↑" : " ↕"}</span></button></th>`).join("");
  const busy = Boolean(romLib.batch.job);
  const shown = rows.filter((g) => romLib.selected.has(g.path)).length;
  const progress = (p) => p ? `<a class="link" href="${esc(p.page)}" target="_blank" rel="noopener" title="${p.matched.toLocaleString()} of ${p.functions.toLocaleString()} functions matched on decompile.wtf">${p.percent}%</a>` : `<span class="muted" title="Nobody has published this game on decompile.wtf">—</span>`;
  box.innerHTML = `<p class="muted small">${rows.length === romLib.games.length ? `${romLib.games.length.toLocaleString()} games` : `${rows.length.toLocaleString()} of ${romLib.games.length.toLocaleString()} games`}</p>
    <div class="compiler-table"><table><thead><tr><th scope="col"><input type="checkbox" id="rlAll" aria-label="Select every game shown" ${rows.length && shown === rows.length ? "checked" : ""} ${busy || !rows.length ? "disabled" : ""}></th>${head}<th scope="col"><span class="sr-only">Start</span></th></tr></thead><tbody>${rows.map((g) =>
      `<tr><td><input type="checkbox" data-rl-pick="${g.i}" aria-label="Import ${esc(g.name)}" ${romLib.selected.has(g.path) ? "checked" : ""} ${busy ? "disabled" : ""}></td><td>${esc(g.name)}</td><td>${esc(g.platform_short)}</td><td>${progress(g.progress)}</td><td class="mono small">${esc(g.folder === "." ? "" : g.folder)}</td><td>${MB(g.size)}</td>
       <td><button class="primary small-btn" type="button" data-rl-start="${g.i}" ${busy ? "disabled" : ""}>Start</button></td></tr>`).join("")}</tbody></table></div>`;
  const all = box.querySelector("#rlAll");
  if (all) all.indeterminate = shown > 0 && shown < rows.length;
  if (all) all.onchange = () => {
    for (const g of rows) all.checked ? romLib.selected.add(g.path) : romLib.selected.delete(g.path);
    renderRomLibrary();
  };
  box.querySelectorAll("[data-rl-pick]").forEach((c) => {
    c.onchange = () => {
      const path = romLib.games[Number(c.dataset.rlPick)].path;
      c.checked ? romLib.selected.add(path) : romLib.selected.delete(path);
      renderRomLibrary();
    };
  });
  renderRomBatch();
  box.querySelectorAll("[data-rl-sort]").forEach((b) => {
    b.onclick = () => {
      const k = b.dataset.rlSort;
      romLib.sort = { key: k, descending: romLib.sort.key === k ? !romLib.sort.descending : k === "size" };
      renderRomLibrary();
    };
  });
  box.querySelectorAll("[data-rl-start]").forEach((b) => {
    b.onclick = () => {
      const path = romLib.games[Number(b.dataset.rlStart)].path;
      romLib.games = null;  // once it's imported it has a project: the next look leaves it out
      askPath("", path);
    };
  });
}
/* Import every ticked game, one after another, in one job (POST /api/rom-library/import): the bar shows which game
   it is on, Stop ends it after the current game's step, and the drawer finds it again when reopened. */
function renderRomBatch() {
  const bar = $("rlBatch");
  if (!bar || S.dialogKind !== "rom-library") return;
  const b = romLib.batch, n = romLib.selected.size, button = $("rlImport"), own = $("rlOwn");
  bar.hidden = !(b.job || b.result || b.error || n || romLib.games?.length);
  own.disabled = Boolean(b.job);
  $("rlPicked").textContent = b.job ? "" : n ? (own.checked ? "" : "Tick the box above to import them.") : "Tick the games to import together.";
  if (b.job) { button.textContent = b.stopping ? "Stopping…" : "Stop importing"; button.disabled = b.stopping; }
  else { button.textContent = n ? `Import ${n.toLocaleString()} game${n === 1 ? "" : "s"}` : "Import selected"; button.disabled = !n || !own.checked; }
  const result = $("rlBatchResult");
  if (b.job || !b.result) { result.innerHTML = ""; return; }
  const { imported = [], failed = [] } = b.result;
  result.innerHTML = `<p class="small">Imported ${imported.length.toLocaleString()} of ${(imported.length + failed.length).toLocaleString()} games${failed.length ? "; these weren't:" : "."}</p>`
    + (failed.length ? `<ul class="small">${failed.map((f) => `<li><b>${esc(f.name)}</b>: ${esc(f.error)}</li>`).join("")}</ul>` : "")
    + (imported.length ? `<p class="small">${imported.map((g) => `<a class="link" href="#/p/${encodeURIComponent(g.slug)}">${esc(g.name)}</a>`).join(" · ")}</p>` : "");
}
async function importRomLibrary() {
  if (romLib.batch.job) return;
  const paths = [...romLib.selected], button = $("rlImport");
  if (!paths.length || !$("rlOwn")?.checked) return;
  button.disabled = true;  // before the request: no second start
  button.textContent = "Starting…";
  Object.assign(romLib.batch, { result: null, error: "" });
  const log = $("rlBatchLog");
  if (log._errorBox) log._errorBox.hidden = true;
  try {
    const { job } = await api("/api/rom-library/import", { method: "POST", body: { paths, confirmed: true } });
    romLib.batch.job = job;
    await followRomBatch(job);
  } catch (e) {
    if (romLibraryOpen()) { showJobError($("rlBatchLog"), e.message); renderRomBatch(); }
  }
}
let romBatchFollowing = null;
function romBatchRunning() {
  if (!romLibraryOpen()) return null;
  const log = $("rlBatchLog");
  if (!log._batchFinish) log._batchFinish = beginWork(log, "Importing the games you chose", [], "Games imported.");
  log.hidden = false;
  renderRomBatch();
  return log;
}
async function followRomBatch(job) {
  romBatchRunning();
  renderRomLibrary();
  if (romBatchFollowing === job) return;
  romBatchFollowing = job;
  let result = null, failed = "";
  try {
    result = await followJob(job, null, (lines, j) => {
      if (romLib.batch.job !== job) return;
      const log = romBatchRunning();
      if (!log) return;
      updateWorkProgress(log, j.progress);
      log.textContent = (lines || []).slice(-200).join("\n");
      log.scrollTop = log.scrollHeight;
    });
  } catch (e) {
    failed = e.message;
  } finally {
    if (romBatchFollowing === job) romBatchFollowing = null;
    if (romLib.batch.job === job) {
      Object.assign(romLib.batch, { job: null, stopping: false, result, error: failed });
      romLib.selected.clear();
      romLib.games = null;  // the games imported have projects now: the next look leaves them out
      loadNav();
      if (romLibraryOpen()) {
        const log = $("rlBatchLog");
        log._batchFinish?.();
        log._batchFinish = null;
        if (failed) showJobError(log, failed);
        else if (log._workStatus) { log._workStatus.textContent = "Batch import finished."; log._workStatus.dataset.state = "done"; }
        renderRomBatch();
        listRomLibrary();
      }
    }
  }
}
async function stopRomBatch() {
  const job = romLib.batch.job;
  if (!job || romLib.batch.stopping) return;
  romLib.batch.stopping = true;
  renderRomBatch();
  try { await api("/api/job/cancel", { method: "POST", body: { id: job } }); }
  catch (e) {
    romLib.batch.stopping = false;
    if (romLibraryOpen()) { showJobError($("rlBatchLog"), e.message); renderRomBatch(); }
  }
}
$("demoBtn").onclick = () => runImport("demo=1", undefined, "Opening Demo Quest 64…");

/* A "Choose…" button beside a path: the system's own chooser (app/picker.py) fills it in. Typing still works. */
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-pick]");
  if (!b) return;
  e.preventDefault();  // (inside a label: not a click on its input)
  b.disabled = true;
  try {
    const { path } = await api("/api/pick", { method: "POST", body: { kind: b.dataset.pick, title: b.dataset.title || "" } });
    if (path) { $(b.dataset.for).value = path; $(b.dataset.for).dispatchEvent(new Event("input")); }
  } catch (err) { toast(esc(err.message), "err"); } finally { b.disabled = false; }
});

/* Open a saved project (app/saves.py): a save folder, or the git repository it was pushed to, and the user's own copy
   of the game (never in the save). Like an import, it runs in the background and opens the project when it's done. */
let restoreJob = null, restoreInput = { source: "", path: "", own: false }, restorePolling = false;
let restoreStarting = false, restoreCancelling = false, restoreError = "";
const restoreBusy = () => restoreStarting || restoreJob?.state === "running";
function renderRestore() {
  if (!$("rsGo")) return;
  const busy = restoreBusy();
  $("rsWork").hidden = !busy || !!restoreError;
  const message = restoreError || restoreJob?.error;
  $("rsStatus").textContent = message ? `Opening saved project stopped: ${message}`
    : restoreCancelling ? "Cancelling saved project opening…" : busy ? "Opening saved project…"
    : restoreJob?.state === "cancelled" ? "Saved project opening cancelled."
    : restoreJob?.state === "done" ? "Saved project opened." : "";
  if(busy && !message && !restoreCancelling){
    const log=$("rsLog");log._workStatus=$("rsStatus");log._workBar=$("rsWork");
    updateWorkProgress(log,restoreJob?.progress || {phase:"Opening saved project…"});
  }
  $("rsStatus").hidden = !$("rsStatus").textContent;
  $("rsGo").disabled = busy || !restoreInput.own;
  $("rsGo").textContent = busy ? "Opening…" : "Open it";
  $("rsCancel").disabled = restoreCancelling;
  $("rsCancel").textContent = restoreCancelling ? "Cancelling…" : busy ? "Cancel opening" : "Cancel";
  for (const id of ["rsSource", "rsGame", "rsOwn"]) $(id).disabled = busy;
  $("dialogBody").querySelectorAll("[data-pick]").forEach((b) => { b.disabled = busy; });
  // Paint the latest poll first so showJobError can append detail absent from the streamed lines.
  if (!message) showJobError($("rsLog"), "");
  $("rsLog").textContent = restoreStarting ? "Starting saved project…" : (restoreJob?.log || []).join("\n");
  $("rsLog").hidden = !$("rsLog").textContent;
  if (message) showJobError($("rsLog"), message);
}
function openRestore() {
  const running = restoreBusy();
  const body = dialog("Open a saved project", `<p class="muted">Your progress on a game, saved by decompdecomp (on this computer or another one): the matched C, notes, names and settings. Game files are not included in progress saves. decompdecomp checks for a matching copy in your local project or an already imported game; you can also choose one below.</p>
    <p class="muted small">From an older decompdecomp or decomp.wtf (such as <code>~/Decomp</code>): choose the game's project folder there. A GameCube, Wii, PC or DS game is copied here with its matched C and closest attempts, and measured again; the original folder is never changed.</p>
    <label class="field"><span>The save: its folder, the game's project folder, or the git address you pushed it to</span><span class="pick-row"><input id="rsSource" class="mono" placeholder="/home/you/saves/my-game, or a git address"><button class="ghost small-btn" type="button" data-pick="folder" data-for="rsSource" data-title="The saved project's folder">Choose…</button></span></label>
    <label class="field"><span>Your copy of the game (optional if available locally)</span><span class="pick-row"><input id="rsGame" class="mono" placeholder="/home/you/games/my-game.z64"><button class="ghost small-btn" type="button" data-pick="file" data-for="rsGame" data-title="Your copy of the game">Choose…</button></span></label>
    <label class="check"><input type="checkbox" id="rsOwn"><span>This is my own copy of this game, obtained legally. The results stay with me for my own use.</span></label>
    <div class="row"><button class="primary" id="rsGo" type="button" disabled>${running ? "Opening…" : "Open it"}</button><button class="ghost" id="rsCancel" type="button">${running ? "Cancel opening" : "Cancel"}</button></div>
    <p class="muted small" id="rsStatus" role="status" hidden></p>
    <div class="workbar" id="rsWork" role="progressbar" aria-label="Opening saved project" hidden><i></i></div>
    <pre class="joblog tall" id="rsLog"${running ? "" : " hidden"}></pre>`, "restore");
  $("rsSource").value = restoreInput.source;
  $("rsGame").value = restoreInput.path;
  $("rsOwn").checked = restoreInput.own;
  const remember = () => {
    restoreInput = { source: $("rsSource").value, path: $("rsGame").value, own: $("rsOwn").checked };
    renderRestore();
  };
  $("rsSource").oninput = remember;
  $("rsGame").oninput = remember;
  $("rsOwn").onchange = remember;
  body.querySelector("#rsCancel").onclick = async () => {
    if (restoreBusy()) {
      restoreCancelling = true;
      renderRestore();
      // A pending opening request has no ID yet; cancel it as soon as its ID arrives.
      if (restoreJob?.state === "running") await cancelRestore();
      return;
    }
    restoreInput = { source: "", path: "", own: false };
    restoreJob = null; restoreError = "";
    closeDialog();
  };
  body.querySelector("#rsGo").onclick = async () => {
    if (restoreBusy() || !restoreInput.own) return;
    const source = restoreInput.source.trim(), path = restoreInput.path.trim();
    if (!source) {
      restoreError = "Say where the saved project is. Leave the game path blank to check for a matching local copy.";
      renderRestore(); return;
    }
    restoreStarting = true; restoreJob = null; restoreError = "";
    renderRestore();
    try {
      const { job } = await api("/api/restore", { method: "POST", body: { source, path, confirmed: true } });
      restoreJob = { id: job, state: "running", log: [] };
      restoreStarting = false;
      if (restoreCancelling) await cancelRestore();
      renderRestore();
      await watchRestore(job);
    } catch (e) {
      restoreStarting = false; restoreCancelling = false; restoreError = e.message;
      renderRestore();
    }
  };
  renderRestore();
  if (restoreJob?.state === "running") watchRestore(restoreJob.id);
}

async function cancelRestore() {
  try {
    await api("/api/job/cancel", { method: "POST", body: { id: restoreJob.id } });
    // A failed status request must not leave an accepted cancellation invisible until the drawer is reopened.
    if (restoreJob?.state === "running") watchRestore(restoreJob.id);
  } catch (e) {
    restoreCancelling = false;
    restoreError = e.message;
    renderRestore();
  }
}

async function watchRestore(id) {
  if (restorePolling || restoreJob?.id !== id || restoreJob.state !== "running") return;
  restorePolling = true;
  let failures = 0;
  try {
    for (;;) {
      let job;
      try { job = await api(`/api/job?id=${id}`); }
      catch (error) {
        // A poll lost on the way to the app says nothing about the restore, which runs on: ask again (as followJob does).
        if (!transientPoll(error) || ++failures > JOB_POLL_RETRIES) throw error;
        await sleep(Math.min(JOB_POLL_MS * failures, 5000));
        continue;
      }
      failures = 0;
      restoreJob = job;
      if (job.state !== "running") {
        restoreCancelling = false;
        restoreError = "";
        renderRestore();
        if (job.state !== "done") return;
        restoreInput = { source: "", path: "", own: false };
        restoreJob = null; restoreError = "";
        toast(`Saved project opened: ${plural(job.result.matched || 0, "matched function")} back${job.result.lost && job.result.lost.length ? `; ${job.result.lost.length} no longer match` : ""}.`, "match");
        if (S.dialogKind === "restore") closeDialog();
        loadNav(); location.hash = `#/p/${job.result.slug}`;
        return;
      }
      renderRestore();
      await sleep(JOB_POLL_MS);
    }
  } catch (e) {
    restoreError = e.message;
    renderRestore();
  } finally { restorePolling = false; }
}
