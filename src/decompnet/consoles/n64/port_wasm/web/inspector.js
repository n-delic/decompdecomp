/* The browser build's inspector (port/wasm/inspector.py, docs/PORTING.md, "The inspector"): F3 or the backquote opens a panel
   over the game with two views, so a bug in a port can be looked at while it happens:
   - Watch: a live table of chosen game variables and structs, read from the game's RAM (big-endian, at the game's own
     addresses) as often as the panel is open. The list comes from the project (inspector.json: names, types and struct
     fields, resolved to addresses when exported); a name or address typed in the box adds one, kept in the browser.
   - Display list: the newest graphics task's commands (the host's port_web_last_task), decoded by name, with the display
     lists it calls indented under the call, and the counts a frame needs reading by (triangles, textures, calls).
   Nothing here changes the game; the game gets no input while the panel is open. A release export leaves this file out
   (play.js loads it only if it is there). The decoding has no page in it, so it runs under node. */

export const TYPES = { u8: 1, s8: 1, u16: 2, s16: 2, u32: 4, s32: 4, f32: 4, ptr: 4 };
const KSEG0 = 0x80000000;

/* ---------------------------------------------------------------- reading RAM */

/* A value of `type` at the game's address `addr` in `view` (a DataView over the host's memory; the game's bytes are big-endian). */
export function readValue(view, addr, type) {
  try {
    switch (type) {
      case "u8": return view.getUint8(addr);
      case "s8": return view.getInt8(addr);
      case "u16": return view.getUint16(addr);
      case "s16": return view.getInt16(addr);
      case "s32": return view.getInt32(addr);
      case "f32": return view.getFloat32(addr);
      default: return view.getUint32(addr); // u32 and ptr
    }
  } catch { return null; } // outside the memory
}

export function formatValue(value, type) {
  if (value === null || value === undefined) return "?";
  if (type === "ptr") return value ? "0x" + (value >>> 0).toString(16).toUpperCase().padStart(8, "0") : "NULL";
  if (type === "f32") return Number.isFinite(value) ? String(Math.round(value * 1000) / 1000) : String(value);
  const n = TYPES[type] * 2;
  const hex = (value >>> 0).toString(16).toUpperCase().padStart(n, "0").slice(-n);
  return `${value} (0x${hex})`;
}

const hex8 = (a) => (a >>> 0).toString(16).toUpperCase().padStart(8, "0");

/* The rows one watched entry shows: [{label, text}]. A struct (fields) shows each field; an array its items, each at its stride. */
export function readEntry(view, entry) {
  const size = TYPES[entry.type] || 4, count = entry.count || 1, stride = entry.stride || (entry.fields ? 4 : size);
  const rows = [];
  for (let i = 0; i < count; i++) {
    const base = entry.address + i * stride, tag = count > 1 ? `${entry.name}[${i}]` : entry.name;
    if (entry.fields) {
      for (const f of entry.fields) {
        rows.push({ label: `${tag}.${f.name}`, addr: base + f.offset,
          text: formatValue(readValue(view, base + f.offset, f.type), f.type) });
      }
    } else rows.push({ label: tag, addr: base, text: formatValue(readValue(view, base, entry.type), entry.type) });
  }
  return rows;
}

/* The address a typed name or number means: a project symbol (inspector.json's `symbols`, [name, address] pairs) or 80123456 / 0x80123456. */
export function resolve(text, symbols = []) {
  const t = String(text).trim();
  if (!t) return null;
  const found = symbols.find(([name]) => name === t);
  if (found) return found[1] >>> 0;
  if (/^(0x)?[0-9a-fA-F]{8}$/.test(t)) {
    const a = parseInt(t.replace(/^0x/, ""), 16);
    return a >= KSEG0 && a < KSEG0 + 0x800000 ? a : null;
  }
  return null;
}

/* ---------------------------------------------------------------- display lists */

const RDP = { 0xE4: "TEXRECT", 0xE5: "TEXRECTFLIP", 0xE6: "RDPLOADSYNC", 0xE7: "RDPPIPESYNC", 0xE8: "RDPTILESYNC",
  0xE9: "RDPFULLSYNC", 0xEA: "SETKEYGB", 0xEB: "SETKEYR", 0xEC: "SETCONVERT", 0xED: "SETSCISSOR", 0xEE: "SETPRIMDEPTH",
  0xEF: "RDPSETOTHERMODE", 0xF0: "LOADTLUT", 0xF2: "SETTILESIZE", 0xF3: "LOADBLOCK", 0xF4: "LOADTILE", 0xF5: "SETTILE",
  0xF6: "FILLRECT", 0xF7: "SETFILLCOLOR", 0xF8: "SETFOGCOLOR", 0xF9: "SETBLENDCOLOR", 0xFA: "SETPRIMCOLOR",
  0xFB: "SETENVCOLOR", 0xFC: "SETCOMBINE", 0xFD: "SETTIMG", 0xFE: "SETZIMG", 0xFF: "SETCIMG" };
export const GBI2 = { ...RDP, 0x00: "NOOP", 0x01: "VTX", 0x02: "MODIFYVTX", 0x03: "CULLDL", 0x04: "BRANCH_Z", 0x05: "TRI1",
  0x06: "TRI2", 0x07: "QUAD", 0x08: "LINE3D", 0xD7: "TEXTURE", 0xD9: "GEOMETRYMODE", 0xDA: "MTX", 0xDB: "MOVEWORD",
  0xDC: "MOVEMEM", 0xDD: "LOAD_UCODE", 0xDE: "DL", 0xDF: "ENDDL", 0xE0: "SPNOOP", 0xE1: "RDPHALF_1", 0xE2: "SETOTHERMODE_L",
  0xE3: "SETOTHERMODE_H", 0xF1: "RDPHALF_2" };
export const GBI1 = { ...RDP, 0x00: "NOOP", 0x01: "MTX", 0x03: "MOVEMEM", 0x04: "VTX", 0x06: "DL", 0xAF: "LOAD_UCODE",
  0xB0: "BRANCH_Z", 0xB1: "TRI2", 0xB2: "MODIFYVTX", 0xB3: "RDPHALF_2", 0xB4: "RDPHALF_1", 0xB5: "QUAD", 0xB6: "CLEARGEOMETRYMODE",
  0xB7: "SETGEOMETRYMODE", 0xB8: "ENDDL", 0xB9: "SETOTHERMODE_L", 0xBA: "SETOTHERMODE_H", 0xBB: "TEXTURE", 0xBC: "MOVEWORD",
  0xBD: "POPMTX", 0xBE: "CULLDL", 0xBF: "TRI1", 0xF1: "RDPHALF_2" };

/* The microcode a task runs, from the signature in its data (render.c's identify_ucode): 2 for F3DEX2 and the like (and when
   nothing says), 1 for a 1.x version or Fast3D. S2DEX is named so, and its commands are shown raw. */
export function ucodeOf(view, task) {
  const data = view.getUint32(task + 24);
  const text = [];
  if ((data & 0x1FFFFFFF) + 0x800 > 0x800000) return { gbi: 2, name: "F3DEX2" };
  try { for (let i = 0; i < 0x800; i++) text.push(view.getUint8(KSEG0 + (data & 0x1FFFFFFF) + i)); } catch { /* unreadable: as before microcodes were told apart */ }
  const s = String.fromCharCode(...text.map((c) => (c >= 32 && c < 127 ? c : 0x0A)));
  if (s.includes("RSP SW Version")) return { gbi: 1, name: "Fast3D" };
  const at = s.indexOf("RSP Gfx ucode ");
  if (at < 0) return { gbi: 2, name: "F3DEX2" };
  const rest = s.slice(at + 14, at + 40), twoD = rest.startsWith("S2DEX"), one = /\s1\./.test(rest);
  const name = rest.split("\n")[0].trim().split(/\s+/)[0] || "microcode";
  return { gbi: one ? 1 : 2, name, twoD };
}

const physical = (segments, a) => (a >>> 0) >= KSEG0 ? (KSEG0 | (a & 0x1FFFFFFF)) >>> 0
  : (KSEG0 | (((segments[(a >>> 24) & 15] || 0) + (a & 0xFFFFFF)) & 0x1FFFFFFF)) >>> 0;

/* The newest task's display list as lines {depth, addr, op, name, text}, and its counts. Follows G_DL calls (a branch
   continues in place), tracks segment registers as the renderer does, stops at the end, `limit` commands, or `depth` calls deep. */
export function decodeDisplayList(view, task, { limit = 4000, maxDepth = 12 } = {}) {
  const uc = ucodeOf(view, task), names = uc.gbi === 1 ? GBI1 : GBI2;
  const op_dl = uc.gbi === 1 ? 0x06 : 0xDE, op_end = uc.gbi === 1 ? 0xB8 : 0xDF;
  const segments = new Array(16).fill(0), stack = [], lines = [];
  const counts = { commands: 0, triangles: 0, calls: 0, textureLoads: 0, rects: 0, vertices: 0 };
  let pc = physical(segments, view.getUint32(task + 48)), truncated = false;
  for (; ; ) {
    if (lines.length >= limit) { truncated = true; break; }
    let w0, w1;
    try { w0 = view.getUint32(pc); w1 = view.getUint32(pc + 4); } catch { break; }
    const op = w0 >>> 24, depth = stack.length;
    const name = (uc.twoD ? null : names[op]) || `OP_${op.toString(16).toUpperCase().padStart(2, "0")}`;
    let text = `${hex8(w0)} ${hex8(w1)}`;
    counts.commands++;
    const here = pc;
    pc += 8;
    if (uc.gbi === 2 && op === 0xDB && ((w0 >>> 16) & 0xFF) === 6) segments[(((w0 & 0xFFFF) / 4) | 0) & 15] = w1 & 0x1FFFFFFF;
    else if (uc.gbi === 1 && op === 0xBC && (w0 & 0xFF) === 6) segments[((((w0 >>> 8) & 0xFFFF) / 4) | 0) & 15] = w1 & 0x1FFFFFFF;
    if (op === 0xE4 || op === 0xE5) { text += ` ${hex8(view.getUint32(pc + 4))} ${hex8(view.getUint32(pc + 12))}`; pc += 16; counts.rects++; }
    if (uc.gbi === 2 && op === 0x01) { const n = (w0 >>> 12) & 0xFF; counts.vertices += n; text += `  ${n} vertices from ${hex8(physical(segments, w1))}`; }
    else if (uc.gbi === 2 && op === 0x05) { counts.triangles++; text += `  ${((w0 >>> 16) & 0xFF) / 2},${((w0 >>> 8) & 0xFF) / 2},${(w0 & 0xFF) / 2}`; }
    else if (uc.gbi === 2 && (op === 0x06 || op === 0x07)) counts.triangles += 2;
    else if (uc.gbi === 1 && (op === 0xBF)) counts.triangles++;
    else if (uc.gbi === 1 && op === 0xB1) counts.triangles += 2;
    else if (op === 0xFD) text += `  image at ${hex8(physical(segments, w1))}`;
    else if (op === 0xF3 || op === 0xF4 || op === 0xF0) counts.textureLoads++;
    else if (op === 0xF7 || op === 0xFA || op === 0xFB || op === 0xF8 || op === 0xF9) text += `  colour ${hex8(w1)}`;
    lines.push({ depth, addr: here, op, name, text });
    if (op === op_dl) {
      const target = physical(segments, w1);
      counts.calls++;
      if ((target & 0x1FFFFFFF) < 0x400) { if ((w0 >>> 16) & 1) { if (!stack.length) break; pc = stack.pop(); } continue; } // a null call
      text = `-> ${hex8(target)}${(w0 >>> 16) & 1 ? " (branch)" : ""}`;
      lines[lines.length - 1].text += `  ${text}`;
      if (!((w0 >>> 16) & 1)) { if (stack.length >= maxDepth) continue; stack.push(pc); }
      pc = target;
    } else if (op === op_end) {
      if (!stack.length) break;
      pc = stack.pop();
    }
  }
  return { ucode: uc.name, lines, counts, truncated };
}

/* ---------------------------------------------------------------- the panel */

/* `io`: {memory: WebAssembly.Memory, task: () => the newest graphics task's address (or 0), tasks: () => how many}.
   `config`: inspector.json's {watch, symbols}. `store`: where the typed additions are kept (localStorage's shape). */
export function mountInspector(root, io, config = {}, store = null) {
  const style = document.createElement("style");
  style.textContent = `.insp{position:absolute;inset:8px;display:none;flex-direction:column;background:#000d;color:#ddd;
    font:12px/1.35 ui-monospace,monospace;border:1px solid #666;border-radius:6px;z-index:20;padding:6px;overflow:hidden}
    .insp.open{display:flex}.insp header{display:flex;gap:6px;align-items:center;flex-wrap:wrap}.insp button,.insp input,.insp select{
    font:inherit;background:#222;color:#ddd;border:1px solid #666;border-radius:4px;padding:1px 6px}.insp .tab.on{background:#3a7bd5}
    .insp pre{margin:4px 0 0;overflow:auto;flex:1;white-space:pre}.insp .sp{flex:1}`;
  const panel = document.createElement("div");
  panel.className = "insp";
  panel.setAttribute("role", "dialog");
  panel.setAttribute("aria-label", "Inspector");
  panel.innerHTML = `<header><button class="tab on" data-view="watch">Watch</button><button class="tab" data-view="dl">Display list</button>
    <button data-act="freeze">Freeze</button><span class="sp"></span><span data-note></span><button data-act="close" aria-label="Close inspector">Close</button></header>
    <header data-watch-form><input data-name placeholder="symbol or 0x80123456" size="22" list="insp-symbols"><datalist id="insp-symbols"></datalist>
    <select data-type>${Object.keys(TYPES).map((t) => `<option>${t}</option>`).join("")}</select>
    <input data-count type="number" min="1" max="256" value="1" size="3" title="Items, for an array"><button data-act="add">Watch</button>
    <button data-act="clear">Clear added</button><button data-act="copy" title="Copies the list as JSON for the project's inspector settings">Copy list</button></header>
    <pre data-out></pre>`;
  root.append(style, panel);
  const $ = (s) => panel.querySelector(s);
  $("#insp-symbols").innerHTML = (config.symbols || []).slice(0, 5000).map(([n]) => `<option value="${n}">`).join("");
  let added = [];
  try { added = JSON.parse(store?.getItem("decompdecomp-n64-inspector") || "[]"); } catch {}
  const state = { open: false, view: "watch", frozen: false, timer: 0 };
  const save = () => { try { store?.setItem("decompdecomp-n64-inspector", JSON.stringify(added)); } catch {} };
  let frozenText = "";
  function draw() {
    const view = new DataView(io.memory.buffer);
    let text;
    if (state.view === "watch") {
      const list = [...(config.watch || []), ...added];
      text = list.length ? list.flatMap((e) => readEntry(view, e).map((r) => `${hex8(r.addr)}  ${r.label.padEnd(32)} ${r.text}`)).join("\n")
        : "Nothing watched yet: type a symbol's name or an address above. The project's own list is kept in its inspector settings.";
    } else {
      const task = io.task();
      if (!task) text = "No graphics task yet.";
      else {
        const d = decodeDisplayList(view, task), c = d.counts;
        text = `task ${hex8(task)}, ${d.ucode}: ${c.commands} commands, ${c.triangles} triangles, ${c.vertices} vertices, ${c.calls} calls, `
          + `${c.textureLoads} texture loads, ${c.rects} rectangles${d.truncated ? " (cut short)" : ""}\n\n`
          + d.lines.map((l) => `${hex8(l.addr)} ${"  ".repeat(l.depth)}${l.name.padEnd(16)} ${l.text}`).join("\n");
      }
    }
    if (state.frozen) text = frozenText = frozenText || text; else frozenText = "";
    $("[data-out]").textContent = text;
    $("[data-note]").textContent = `${io.tasks()} frames${state.frozen ? " (frozen)" : ""}`;
  }
  function show(open) {
    state.open = open;
    panel.classList.toggle("open", open);
    clearInterval(state.timer);
    if (open) { draw(); state.timer = setInterval(draw, 100); }
    api.onToggle?.(open);
  }
  panel.addEventListener("click", (e) => {
    const b = e.target.closest("button");
    if (!b) return;
    if (b.dataset.view) {
      state.view = b.dataset.view; frozenText = "";
      panel.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t === b));
      $("[data-watch-form]").style.display = state.view === "watch" ? "" : "none";
    } else if (b.dataset.act === "freeze") { state.frozen = !state.frozen; frozenText = ""; b.textContent = state.frozen ? "Resume" : "Freeze"; }
    else if (b.dataset.act === "close") show(false);
    else if (b.dataset.act === "clear") { added = []; save(); }
    else if (b.dataset.act === "copy") navigator.clipboard?.writeText(JSON.stringify({ watch: [...(config.watch || []), ...added] }, null, 2));
    else if (b.dataset.act === "add") {
      const text = $("[data-name]").value, address = resolve(text, config.symbols);
      if (address === null) { $("[data-note]").textContent = "not a symbol or an address in RAM"; return; }
      const count = Math.max(1, Math.min(256, Number($("[data-count]").value) || 1));
      added.push({ name: text.trim(), address, type: $("[data-type]").value, ...(count > 1 ? { count } : {}) });
      save();
    }
    draw();
  });
  const api = {
    get open() { return state.open; },
    toggle() { show(!state.open); },
    close() { show(false); },
    onToggle: null,
    draw,
  };
  addEventListener("keydown", (e) => {
    if (e.code === "F3" || (e.code === "Backquote" && !/INPUT|SELECT/.test(e.target.tagName))) { e.preventDefault(); api.toggle(); }
    else if (e.code === "Escape" && state.open) api.close();
  });
  $("[data-watch-form]").style.display = "";
  return api;
}
