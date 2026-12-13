"use strict";  // each script is strict on its own (see base.js)
/* ------------------------------------------------------------------ map */
let colors = null, geo = null, animating = false;

function resetMap() {
  geo = null; base = null; baseDirty = true; shown = null;
  moving = []; dirtyCells.clear(); ccIndex = new Map();
  const canvas = $("map");
  // Resetting dimensions clears pixels immediately, including a previous project's map.
  canvas.width = 1; canvas.height = 1; canvas.style.height = "0px";
}

// a 1×1 canvas turns any CSS colour (oklch, color-mix, color(srgb …)) into the sRGB bytes the map is drawn with
const swatch = document.createElement("canvas").getContext("2d", { willReadFrequently: true });
function cssColor(name) {
  const probe = document.createElement("i");
  probe.style.color = `var(${name})`;
  document.body.append(probe);
  swatch.clearRect(0, 0, 1, 1);
  swatch.fillStyle = getComputedStyle(probe).color;
  swatch.fillRect(0, 0, 1, 1);
  probe.remove();
  return [...swatch.getImageData(0, 0, 1, 1).data.slice(0, 3)];
}
function readColors() {
  colors = { open: cssColor("--todo"), tried: cssColor("--tried"), work: cssColor("--hl"), boundary: cssColor("--boundary-review"), match: cssColor("--match"), polished: cssColor("--polished"), hi: cssColor("--match-hi"), ink: cssColor("--ink"),
             notC: cssColor("--not-c"), sdk: cssColor("--sdk"), cc: CC_COLORS.map(cssColor) };
}

/* The compiler map (MIPS ROM projects): each square in the colour of the compiler its code looks like, the game's
   main compiler in grey; a ringed square looks built by another compiler than the one it's built with today. */
const CC_COLORS = ["--cc-0", "--cc-1", "--cc-2", "--cc-3", "--cc-4", "--cc-5", "--cc-6", "--cc-7"];  // app.css
let ccIndex = new Map();
const PROGRESS_LEGEND = $("mapLegend").innerHTML;
function compilerKinds() {
  const n = new Map();
  for (const f of S.map) if (f.cc) n.set(f.cc, (n.get(f.cc) || 0) + 1);
  const kinds = [...n.entries()].sort((a, b) => b[1] - a[1]);
  // past eight compilers the colours come round again, never the main compiler's grey
  ccIndex = new Map(kinds.map(([k], i) => [k, i < CC_COLORS.length ? i : 1 + (i - 1) % (CC_COLORS.length - 1)]));
  return kinds;
}
function renderMapView() {
  if (typeof mapKind !== "undefined" && (mapKind === "global" || mapKind === "rom")) return;  // their legends are map-kinds.js's
  const has = S.map.some((f) => f.cc);
  $("mapView").hidden = true;  // the map picker's dropdown chooses the colours now
  const opt = $("mapKind").querySelector('option[value="compiler"]');
  if (opt) opt.hidden = S.ov?.kind === "fork";
  $("mapView").querySelectorAll("button").forEach((b) => { b.classList.toggle("on", b.dataset.view === S.mapView); b.setAttribute("aria-checked", b.dataset.view === S.mapView); });
  const note = $("mapCompilerNote");  // (compilerNote is the import screen's)
  if (S.mapView !== "compiler") { $("mapLegend").innerHTML = PROGRESS_LEGEND; note.hidden = true; return; }
  const kinds = compilerKinds();
  $("mapLegend").innerHTML = kinds.map(([k, n]) => `<span><i class="sw" data-cc="${ccIndex.get(k)}"></i>${esc(k)} (${n.toLocaleString()})</span>`).join("");
  // the page's CSP refuses inline style attributes: the swatches get their colour through the DOM
  $("mapLegend").querySelectorAll("[data-cc]").forEach((sw) => { sw.style.background = `var(${CC_COLORS[sw.dataset.cc]})`; });
  const unknown = S.map.filter((f) => !f.cc).length;
  if (unknown) {
    $("mapLegend").insertAdjacentHTML("beforeend", `<span title="no compiler could be guessed from its code"><i class="sw open" data-unknown="1"></i>no guess (${unknown.toLocaleString()})</span>`);
    $("mapLegend").querySelector("[data-unknown]").style.opacity = "0.3";
  }
  // the colours only: the answer and the app's checking are Settings → Compiler
  const odd = S.map.filter((f) => f.ccx).length;
  setHtml(note, `Each square in the colour of the compiler its code looks like. ${odd ? `${odd.toLocaleString()} ringed ${odd === 1 ? "one looks" : "ones look"} built by another compiler than the one used for ${odd === 1 ? "it" : "them"} today.` : "The code agrees with the compilers used for it today."}`
    + ` <a class="link" href="#/p/${esc(S.slug)}/settings">The compiler answer</a>`);
  note.hidden = false;
}

/* The compiler map's colours come in a request of their own, after the map is drawn: after a match the compiler map
   is built again, and the ROM map waited for it (GTA San Andreas: 710-800 ms). */
async function loadMapColumns(slug) {
  const gen = S.gen;
  let data;
  try { data = await api(`/api/mapcolumns?slug=${slug}`); } catch { return; }
  if (gen !== S.gen || slug !== S.slug || !data.rows.length) return;
  const col = Object.fromEntries(data.keys.map((k, i) => [k, i]));
  const at = new Map(S.map.map((f, i) => [f.vram, i]));
  for (const r of data.rows) {
    const i = at.get(r[col.vram]);
    if (i != null) { S.map[i].cc = r[col.cc]; S.map[i].ccx = r[col.ccx]; }
  }
  renderMapView();
  if (S.mapView === "compiler") { mapChanged(); drawMap(); }
}

$("mapView").addEventListener("click", (ev) => {
  const b = ev.target.closest("button[data-view]");
  if (!b) return;
  S.mapView = b.dataset.view;
  renderMapView(); mapChanged(); drawMap();
  if (S.mapView === "compiler" && S.slug && S.ov?.kind !== "fork") loadMapColumns(S.slug);
});
const mix = (a, b, t) => a.map((v, i) => Math.round(v + (b[i] - v) * t));
const rgb = (c, a = 1) => `rgba(${c[0]},${c[1]},${c[2]},${a})`;

// Shared by the function map and ROM region map: equal rounded squares in reading order.
function squareMapLayout(w, n) {
  let size = Math.floor(Math.sqrt((w * 300) / n));
  size = Math.max(5, Math.min(26, size));
  const gap = size >= 12 ? 3 : 2;
  const cols = Math.max(1, Math.floor((w + gap) / (size + gap)));
  const rows = Math.ceil(n / cols);
  const h = rows * (size + gap) - gap;
  return {size, gap, cols, h};
}
function squareMapCell(ctx, layout, i) {
  const {size, gap, cols}=layout;
  const x=(i%cols)*(size+gap),y=Math.floor(i/cols)*(size+gap);
  ctx.beginPath();ctx.roundRect(x,y,size,size,size>=10 ? 2.5 : size>=7 ? 1.5 : 1);ctx.fill();
}

function layoutMap() {
  const wrap = $("mapWrap"), canvas = $("map");
  if (!wrap.clientWidth) return;  // not on screen: laid out when the overview shows
  const w = Math.max(200, wrap.clientWidth - 32), n = Math.max(1, S.map.length);
  const { size, gap, cols, h } = squareMapLayout(w, n);
  const dpr = window.devicePixelRatio || 1;
  canvas.width = Math.round(w * dpr); canvas.height = Math.round(h * dpr);
  canvas.style.height = h + "px";
  geo = { size, gap, cols, w, h, dpr };
  mapChanged();
  applyClaims(true, true);
}

/* The claims onto the map's functions. Only the functions whose claim came, went or changed hands since the last
   time are touched (`full`: every one, as after rows came from the server). S.claimsApplied: {map: the S.map they
   went onto, working: name -> agent}. */
function applyClaims(draw = true, full = false) {
  const working = new Map(S.claims.map((c) => [c.name, c.agent]));
  const apply = (f, i) => {
    const status = f.status === "matched" || f.status === "asm" ? f.status : working.has(f.name) ? "working" : "open";
    if (status !== f.status) { f.status = status; mapChanged(i); }
    f.agent = working.get(f.name) || null;
  };
  const applied = S.claimsApplied;
  const before = !full && applied && applied.map === S.map && S.byName ? applied.working : null;
  if (before) {
    const names = new Set();
    // (each claimed one is looked at, a handful: a row the server sent since may have come without its claim)
    for (const [name, agent] of working) if (before.get(name) !== agent || S.map[S.byName.get(name)]?.status !== "working") names.add(name);
    for (const name of before.keys()) if (!working.has(name)) names.add(name);
    for (const name of names) { const i = S.byName.get(name); if (i != null && S.map[i]) apply(S.map[i], i); }
  } else S.map.forEach(apply);
  S.claimsApplied = { map: S.map, working };
  if (draw) drawMap();
}

/* New attempts, as the live feed brings them: each function's tries and best score, without a refetch. */
function applyAttempts(attempts) {
  for (const at of attempts) {
    const i = S.byName && S.byName.get(at.function);
    if (i == null) continue;
    const f = S.map[i];
    f.attempts = (f.attempts || 0) + 1;
    f.last_checked = Math.max(f.last_checked || 0, at.created_at || 0) || null;
    if (at.compiled === 1 && at.score != null && at.score < (f.best ?? f.insns * 100)) {
      f.last_improved = Math.max(f.last_improved || 0, at.created_at || 0) || null;
    }
    if (at.compiled === 1 && at.score != null && (f.best == null || at.score < f.best)) { f.best = at.score; mapChanged(i); }
  }
}

function cellColor(f) {
  if (S.mapView === "compiler" && f.cc) return [colors.cc[ccIndex.get(f.cc) ?? 0], 1];
  if (S.mapView === "compiler") return [colors.open, 0.3];  // no compiler guess for it: never a progress colour
  if (f.status === "matched") return [f.polished ? colors.polished : colors.match, 1];
  if (f.analysis_state === "boundary_review") return [colors.boundary, 1];
  // Set-aside assessments are not assembly provenance; incomplete extents stay yellow.
  if (f.status === "asm" && f.sdk_verified) return [colors.sdk, 1];  // library code: done, not the game's work
  if (f.status === "asm") return [colors.notC, f.not_c ? 1 : 0.45];
  if (f.best != null) return [mix(colors.tried, colors.hi, Math.pow(pctOf(f.best, f.insns) || 0, 3)), 1];
  return [colors.open, 1];
}

/* Cell i into `base`, over what it showed: a working one stays empty there (drawn every frame, pulsing). */
function drawCell(ctx, i) {
  const { size, gap, cols } = geo, f = S.map[i];
  const r = size >= 10 ? 2.5 : size >= 7 ? 1.5 : 1;
  const x = (i % cols) * (size + gap), y = Math.floor(i / cols) * (size + gap);
  ctx.clearRect(x - 0.5, y - 0.5, size + 1, size + 1);  // (the gap between cells is 2 px or more)
  if (f.status === "working") return;
  const [c, a] = cellColor(f);
  ctx.fillStyle = rgb(c, a);
  squareMapCell(ctx, geo, i);
  if (S.mapView === "compiler" && f.ccx) {
    ctx.strokeStyle = rgb(colors.ink, 1); ctx.lineWidth = size >= 10 ? 1.5 : 1;
    ctx.beginPath(); ctx.roundRect(x + 0.75, y + 0.75, size - 1.5, size - 1.5, r); ctx.stroke();
  }
}

/* `base` again: every cell, or (`cells`) the few that changed. */
function drawBase(cells = null) {
  const fresh = !cells;
  if (fresh) {
    base = base || document.createElement("canvas");
    base.width = $("map").width; base.height = $("map").height;
  }
  const ctx = base.getContext("2d");
  ctx.setTransform(geo.dpr, 0, 0, geo.dpr, 0, 0);
  for (const i of cells || S.map.keys()) if (i < S.map.length) drawCell(ctx, i);
  moving = [];
  S.map.forEach((f, i) => { if (f.status === "working") moving.push(i); });
  if (fresh) baseDirty = false;
  dirtyCells.clear();
}

/* What the canvas shows besides `base`: a frame where only working cells pulse redraws just those, not the whole
   canvas (megapixels for a big game, 30 times a second while agents work). */
let shown = null;
let mapTimingAt=0;
function drawMap() {
  if (!geo || S.tab !== "overview") return;
  const timing=typeof uiTimingEnabled==='function' && uiTimingEnabled() && performance.now()-mapTimingAt>1000 ? performance.now() : null;
  if (timing!=null) mapTimingAt=timing;
  if (!colors) readColors();
  let whole = !shown;
  if (baseDirty || !base || base.width !== $("map").width || base.height !== $("map").height) { drawBase(); whole = true; }
  else if (dirtyCells.size) { drawBase(dirtyCells); whole = true; }
  const ctx = $("map").getContext("2d");
  const { size, gap, cols, dpr } = geo;
  const now = performance.now();
  const at = (i) => [(i % cols) * (size + gap), Math.floor(i / cols) * (size + gap)];
  const sel = S.fn && S.byName ? S.byName.get(S.fn) : null;
  whole = whole || shown.sel !== sel || shown.flash || S.flash.size > 0;  // (a flash's ring reaches over its neighbours)
  ctx.setTransform(1, 0, 0, 1, 0, 0);
  if (whole) {
    ctx.clearRect(0, 0, $("map").width, $("map").height);
    ctx.drawImage(base, 0, 0);
  }
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  // `base` over a square round a cell, inside the canvas (with a margin: an edge drawn over and over would darken)
  const restore = (i, m) => {
    const [x, y] = at(i), x0 = Math.max(0, x - m), y0 = Math.max(0, y - m);
    const w = Math.min(geo.w, x + size + m) - x0, h = Math.min(geo.h, y + size + m) - y0;
    ctx.clearRect(x0, y0, w, h);
    ctx.drawImage(base, x0 * dpr, y0 * dpr, w * dpr, h * dpr, x0, y0, w, h);
  };
  if (!whole && sel != null) restore(sel, 3);  // its outline is drawn again last
  const r = size >= 10 ? 2.5 : size >= 7 ? 1.5 : 1;
  let live = moving.length > 0, flashed = false;
  for (const i of moving) {
    const [x, y] = at(i);
    if (!whole) restore(i, 1);
    ctx.fillStyle = rgb(S.map[i].analysis_state === "boundary_review" ? colors.boundary : colors.work, 0.55 + 0.45 * Math.sin(now / 260 + i));
    squareMapCell(ctx, geo, i);
  }
  for (const [name, fl] of S.flash) {
    const i = S.byName && S.byName.get(name), t = (now - fl) / 1600;
    if (i == null || t >= 1) { S.flash.delete(name); continue; }
    live = flashed = true;
    const [x, y] = at(i), g = size * (0.6 + 1.8 * t);
    ctx.strokeStyle = rgb(colors.match, 1 - t);
    ctx.lineWidth = 2;
    ctx.beginPath(); ctx.roundRect(x - g / 2, y - g / 2, size + g, size + g, r + 2); ctx.stroke();
  }
  if (sel != null) { const [x, y] = at(sel); ctx.strokeStyle = rgb(colors.ink, 0.9); ctx.lineWidth = 1.5; ctx.strokeRect(x - 1.5, y - 1.5, size + 3, size + 3); }
  shown = { sel, flash: flashed };
  if (timing!=null) uiTiming('map render',timing,{cells:S.map.length,whole});
  if (live && !animating) {  // about 30 frames a second is plenty for a pulse
    animating = true;
    setTimeout(() => requestAnimationFrame(() => { animating = false; drawMap(); }), 33);
  }
}

/* One hover tooltip for every map (function, compiler, global, ROM): `tip` sits inside `wrap`, which is positioned. */
function showMapTip(tip, wrap, ev, html) {
  tip.innerHTML = html;
  tip.hidden = false;
  const box = wrap.getBoundingClientRect();
  let left = ev.clientX - box.left + 14;
  const top = ev.clientY - box.top + 14;
  if (left + 240 > box.width) left -= 260;
  tip.style.left = left + "px"; tip.style.top = top + "px";
}

function mapIndexAt(ev) {
  if (!geo) return -1;
  const rect = $("map").getBoundingClientRect();
  const x = ev.clientX - rect.left, y = ev.clientY - rect.top;
  const col = Math.floor(x / (geo.size + geo.gap)), row = Math.floor(y / (geo.size + geo.gap));
  if (col < 0 || col >= geo.cols || x % (geo.size + geo.gap) > geo.size || y % (geo.size + geo.gap) > geo.size) return -1;
  const i = row * geo.cols + col;
  return i < S.map.length ? i : -1;
}
$("map").addEventListener("mousemove", (ev) => {
  const i = mapIndexAt(ev), tip = $("tip");
  if (i < 0) { tip.hidden = true; return; }
  const f = S.map[i];
  const p = pctOf(f.best, f.insns);
  const status = f.analysis_state === "boundary_review" ? "incomplete extent — boundary review" : f.status === "matched" ? `matched${f.matched_by ? " by " + esc(f.matched_by) : ""}` : f.status === "working" ? `${esc(f.agent)} is on it` : f.status === "asm" ? (f.sdk_verified ? "SDK library code, set aside" : f.not_c ? "set aside by agents" : "set aside: assembly") : f.best != null ? `best ${pctText(p)}` : noBest(f.attempts || 0);
  const where = S.ov && S.ov.kind === "fork" ? esc(f.unit || "") : f.folder ? `${esc(`src/${f.folder}/`)} · ${hex8(f.vram)}` : hex8(f.vram);
  const cc = f.cc ? `<br>looks built by ${esc(f.cc)}${f.ccx ? ", not its compiler today" : ""}` : S.mapView === "compiler" ? "<br>no compiler guess" : "";
  tip.innerHTML = `<b>${esc(f.name)}</b><br>${where} · ${f.insns} instructions<br>${status}${cc}`;
  tip.hidden = false;
  const wrap = $("mapWrap").getBoundingClientRect();
  let left = ev.clientX - wrap.left + 14, top = ev.clientY - wrap.top + 14;
  if (left + 240 > wrap.width) left -= 260;
  tip.style.left = left + "px"; tip.style.top = top + "px";
});
$("map").addEventListener("mouseleave", () => { $("tip").hidden = true; });
$("map").addEventListener("click", (ev) => { const i = mapIndexAt(ev); if (i >= 0) openFn(S.map[i].name); });
let resizeT = null;
window.addEventListener("resize", () => { clearTimeout(resizeT); resizeT = setTimeout(() => { if (S.map.length && S.tab === "overview") layoutMap(); }, 120); });
matchMedia("(prefers-color-scheme: dark)").addEventListener("change", () => { colors = null; baseDirty = true; drawMap(); });

