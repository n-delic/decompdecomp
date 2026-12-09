/* The overview's map picker: the panel title is a dropdown of Function Map (map.js), Global Map (a box per global,
   coloured by named / polished) and ROM Map (the ROM Explorer's region boxes, drawn by drawRomTypeMap). */
let mapKind = "function";
let mapKindSlug = null;
// state index = globalState(r); the "polishing now" swatch comes last, after these
const GLOBAL_MAP_STATES = [["not named", "open"], ["named", "match"], ["polished", "polished"],
  ["tried, agent moved on", "tried"], ["set aside (can't be polished)", "not-c"]];
const GLOBAL_WORKING = GLOBAL_MAP_STATES.length;
const globalWorker = (r) => G.working?.get(r.address);
let globalMapRows = [], globalMapGeo = null;

function showMapKind() {
  if (mapKindSlug !== S.slug) { mapKindSlug = S.slug; mapKind = "function"; S.mapView = "progress"; }
  if (mapKind === "compiler" && S.ov?.kind === "fork") mapKind = "function";
  const panel = $("mapPanel");
  // the compiler map is the function map's squares in compiler colours
  panel.dataset.kind = mapKind === "compiler" ? "function" : mapKind;
  $("mapKind").value = mapKind;
  $("globalMapPane").hidden = mapKind !== "global";
  $("romMapPane").hidden = mapKind !== "rom";
  if (mapKind === "function" || mapKind === "compiler") {
    S.mapView = mapKind === "compiler" ? "compiler" : "progress";
    renderMapView();
    if (S.map.length) layoutMap();
    mapChanged(); drawMap();
    if (mapKind === "compiler" && S.slug) loadMapColumns(S.slug);
    return;
  }
  if (mapKind === "global") { drawGlobalMap(); loadGlobals(S.slug); }
  if (mapKind === "rom") loadRomMap();
}

function globalState(r) {
  return r.polished ? 2 : G.aside?.has(r.address) ? 4 : G.tried?.has(r.address) ? 3 : r.name !== r.original ? 1 : 0;
}
const GLOBAL_STATE_NAMES = ["not named", "named", "polished", "tried by an agent that moved on", "set aside"];

function drawGlobalMap() {
  if (S.tab !== "overview" || mapKind !== "global") return;
  const canvas = $("globalMap"), note = $("globalMapNote");
  const loaded = G.slug === S.slug;
  globalMapRows = loaded ? [...G.rows].sort((a, b) => a.address - b.address) : [];
  const counts = GLOBAL_MAP_STATES.map(() => 0);
  globalMapRows.forEach((r) => counts[globalState(r)]++);
  const working = globalMapRows.filter(globalWorker).length;
  $("mapLegend").innerHTML = GLOBAL_MAP_STATES.map(([label, cls], i) => `<span><i class="sw ${cls}"></i>${label} (${counts[i].toLocaleString()})</span>`).join("")
    + (working ? `<span><i class="sw work"></i>polishing now (${working})</span>` : "");
  canvas.hidden = !globalMapRows.length;
  note.textContent = !loaded ? "Loading globals…" : !G.rows.length ? (G.supported ? "No data symbols recorded for this project." : G.reason) : "";
  if (!globalMapRows.length) return;
  const width = canvas.clientWidth || 800, layout = squareMapLayout(width, globalMapRows.length), ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio); canvas.height = Math.round(layout.h * ratio); canvas.style.height = layout.h + "px";
  const ctx = canvas.getContext("2d"); ctx.scale(ratio, ratio);
  const fills = [...$("mapLegend").querySelectorAll(".sw")].map((sw) => getComputedStyle(sw).backgroundColor);
  globalMapRows.forEach((r, i) => { if (!globalWorker(r)) { ctx.fillStyle = fills[globalState(r)]; squareMapCell(ctx, layout, i); } });
  globalMapGeo = { width, layout, ratio, fills: { work: fills[GLOBAL_WORKING] }, moving: globalMapRows.flatMap((r, i) => globalWorker(r) ? [i] : []) };
  pulseGlobalMap();
}

/* The globals a polishing agent holds blink, as the function map's working squares do: only those cells are redrawn
   (about 30 frames a second), the rest stays as drawGlobalMap painted it. */
let globalPulsing = false;
function pulseGlobalMap() {
  const geo = globalMapGeo;
  if (!geo || !geo.moving.length || S.tab !== "overview" || mapKind !== "global") return;
  const ctx = $("globalMap").getContext("2d"), { size, gap } = geo.layout, now = performance.now();
  ctx.setTransform(geo.ratio, 0, 0, geo.ratio, 0, 0);
  for (const i of geo.moving) {
    ctx.clearRect((i % geo.layout.cols) * (size + gap) - 0.5, Math.floor(i / geo.layout.cols) * (size + gap) - 0.5, size + 1, size + 1);
    ctx.globalAlpha = 0.55 + 0.45 * Math.sin(now / 260 + i);
    ctx.fillStyle = geo.fills.work; squareMapCell(ctx, geo.layout, i);
  }
  ctx.globalAlpha = 1;
  if (!globalPulsing) {
    globalPulsing = true;
    setTimeout(() => requestAnimationFrame(() => { globalPulsing = false; pulseGlobalMap(); }), 33);
  }
}

function globalMapIndexAt(ev) {
  if (!globalMapGeo) return -1;
  const { width, layout } = globalMapGeo, rect = $("globalMap").getBoundingClientRect(), step = layout.size + layout.gap;
  const x = (ev.clientX - rect.left) * width / rect.width, y = (ev.clientY - rect.top) * layout.h / rect.height;
  if (x < 0 || y < 0 || x % step >= layout.size || y % step >= layout.size) return -1;
  const col = Math.floor(x / step), i = Math.floor(y / step) * layout.cols + col;
  return col < layout.cols && i < globalMapRows.length ? i : -1;
}
$("globalMap").addEventListener("mousemove", (ev) => {
  const i = globalMapIndexAt(ev), tip = $("globalTip");
  if (i < 0) { tip.hidden = true; return; }
  const r = globalMapRows[i], state = GLOBAL_STATE_NAMES[globalState(r)] + (G.aside?.has(r.address) && G.aside.get(r.address) ? `: ${G.aside.get(r.address)}` : "");
  showMapTip(tip, $("globalMapPane"), ev, `<b>${esc(r.name)}</b><br>${hex8(r.address)}${r.size ? ` · ${r.size.toLocaleString()} bytes` : ""}${r.type ? ` · ${esc(r.type)}` : ""}<br>${globalWorker(r) ? `${esc(globalWorker(r))} is polishing it` : state}${r.name !== r.original ? ` (was ${esc(r.original)})` : ""}`);
});
$("globalMap").addEventListener("mouseleave", () => { $("globalTip").hidden = true; });
$("globalMap").addEventListener("click", (ev) => { const i = globalMapIndexAt(ev); if (i >= 0) openGlobal(globalMapRows[i].name); });

/* The ROM Map shares the ROM Explorer's report and drawing code. It reads the saved map only; scanning stays the
   ROM Explorer tab's job. */
const OV_ROM_IDS = { panel: "romMapPane", canvas: "ovRomTypeMap", status: "ovRomTypeStatus", tip: "ovRomTip" };
let romMapRequest = 0;
async function loadRomMap() {
  const slug = S.slug, request = ++romMapRequest, view = romView(slug), note = $("romMapNote");
  const current = () => request === romMapRequest && S.slug === slug && S.tab === "overview" && mapKind === "rom";
  const message = (text) => { note.innerHTML = text; $("ovRomTypeMap").hidden = true; $("mapLegend").replaceChildren(); $("ovRomTypeStatus").textContent = ""; };
  if (!view.report?.available) {
    note.textContent = "Loading the ROM map…";
    try {
      const status = await api("/api/rom-explorer?view=status&slug=" + encodeURIComponent(slug));
      if (!current()) return;
      if (!status.supported) return message("This project uses an object build; the ROM Map needs an original-image mapping.");
      const saved = await api("/api/rom-explorer?cached=1&slug=" + encodeURIComponent(slug));
      if (!current()) return;
      if (saved.cache_miss || !saved.available) return message(`No ROM map has been scanned yet. Open <a href="#/p/${esc(slug)}/rom">ROM Explorer</a> to scan it.`);
      view.report = saved;
    } catch (error) { if (current()) message(`Could not load the ROM map: ${esc(error.message)}`); return; }
  }
  if (current()) drawRomMapKind(view);
}
function drawRomMapKind(view = romView()) {
  if (S.tab !== "overview" || mapKind !== "rom" || !view.report?.available) return;
  $("romMapNote").textContent = view.report.stale ? "The imported layout changed. Scan again in ROM Explorer before inspecting regions." : "";
  $("ovRomTypeMap").hidden = false;
  drawRomTypeMap(view, OV_ROM_IDS);
  const types = romMapTypes(romTypeRows(view));
  $("mapLegend").innerHTML = [...types.values()].map(({ label, count, color }) => `<span><i class="sw" data-rom-color="${color}"></i>${label} (${count})</span>`).join("");
  $("mapLegend").querySelectorAll("[data-rom-color]").forEach((n) => { n.style.background = `var(${n.dataset.romColor})`; });
}

$("mapKind").addEventListener("change", () => { mapKind = $("mapKind").value; showMapKind(); });
window.addEventListener("resize", () => { if (S.tab === "overview") { drawGlobalMap(); drawRomMapKind(); } });
new MutationObserver(() => { if (S.tab === "overview") { drawGlobalMap(); drawRomMapKind(); } })
  .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });

/* The numbers move as agents polish: while the Global Map is showing, ask for the globals again every few seconds. */
setInterval(() => {
  if (S.tab === "overview" && mapKind === "global" && S.slug && !document.hidden) loadGlobals(S.slug);
}, 6000);
