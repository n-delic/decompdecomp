/* The overview's map picker: the panel title is a dropdown of Function Map (map.js), Global Map (a box per global,
   coloured by named / polished) and ROM Map (the ROM Explorer's region boxes, drawn by drawRomTypeMap). */
let mapKind = "function";
let mapKindSlug = null;
const GLOBAL_MAP_STATES = [["not named", "open"], ["named", "match"], ["polished", "polished"]];
let globalMapRows = [], globalMapGeo = null;

function showMapKind() {
  if (mapKindSlug !== S.slug) { mapKindSlug = S.slug; mapKind = "function"; }
  const panel = $("mapPanel");
  panel.dataset.kind = mapKind;
  $("mapKind").value = mapKind;
  $("globalMapPane").hidden = mapKind !== "global";
  $("romMapPane").hidden = mapKind !== "rom";
  if (mapKind === "function") { if (S.map.length) layoutMap(); return; }
  if (mapKind === "global") { drawGlobalMap(); if (G.slug !== S.slug || !G.rows.length) loadGlobals(S.slug); }
  if (mapKind === "rom") loadRomMap();
}

function globalState(r) { return r.polished ? 2 : r.name !== r.original ? 1 : 0; }

function drawGlobalMap() {
  if (S.tab !== "overview" || mapKind !== "global") return;
  const canvas = $("globalMap"), note = $("globalMapNote");
  const loaded = G.slug === S.slug;
  globalMapRows = loaded ? [...G.rows].sort((a, b) => a.address - b.address) : [];
  const counts = [0, 0, 0];
  globalMapRows.forEach((r) => counts[globalState(r)]++);
  $("globalMapLegend").innerHTML = GLOBAL_MAP_STATES.map(([label, cls], i) => `<span><i class="sw ${cls}"></i>${label} (${counts[i].toLocaleString()})</span>`).join("");
  canvas.hidden = !globalMapRows.length;
  note.textContent = !loaded ? "Loading globals…" : !G.rows.length ? (G.supported ? "No data symbols recorded for this project." : G.reason) : "";
  if (!globalMapRows.length) return;
  const width = canvas.clientWidth || 800, layout = squareMapLayout(width, globalMapRows.length), ratio = window.devicePixelRatio || 1;
  canvas.width = Math.round(width * ratio); canvas.height = Math.round(layout.h * ratio); canvas.style.height = layout.h + "px";
  const ctx = canvas.getContext("2d"); ctx.scale(ratio, ratio);
  const fills = [...$("globalMapLegend").querySelectorAll(".sw")].map((sw) => getComputedStyle(sw).backgroundColor);
  globalMapRows.forEach((r, i) => { ctx.fillStyle = fills[globalState(r)]; squareMapCell(ctx, layout, i); });
  globalMapGeo = { width, layout };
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
  const i = globalMapIndexAt(ev), r = globalMapRows[i];
  $("globalMap").title = i < 0 ? "" : `${r.name} · ${hex8(r.address)} · ${["not named", "named", "polished"][globalState(r)]}${r.type ? ` · ${r.type}` : ""}`;
});
$("globalMap").addEventListener("click", (ev) => { const i = globalMapIndexAt(ev); if (i >= 0) openGlobal(globalMapRows[i].name); });

/* The ROM Map shares the ROM Explorer's report and drawing code. It reads the saved map only; scanning stays the
   ROM Explorer tab's job. */
const OV_ROM_IDS = { panel: "romMapPane", canvas: "ovRomTypeMap", status: "ovRomTypeStatus" };
let romMapRequest = 0;
async function loadRomMap() {
  const slug = S.slug, request = ++romMapRequest, view = romView(slug), note = $("romMapNote");
  const current = () => request === romMapRequest && S.slug === slug && S.tab === "overview" && mapKind === "rom";
  const message = (text) => { note.innerHTML = text; $("ovRomTypeMap").hidden = true; $("ovRomTypeLegend").replaceChildren(); $("ovRomTypeStatus").textContent = ""; };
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
  $("ovRomTypeLegend").innerHTML = [...types.values()].map(({ label, count, color }) => `<span><i class="sw" data-rom-color="${color}"></i>${label} (${count})</span>`).join("");
  $("ovRomTypeLegend").querySelectorAll("[data-rom-color]").forEach((n) => { n.style.background = `var(${n.dataset.romColor})`; });
}

$("mapKind").addEventListener("change", () => { mapKind = $("mapKind").value; showMapKind(); });
window.addEventListener("resize", () => { if (S.tab === "overview") { drawGlobalMap(); drawRomMapKind(); } });
new MutationObserver(() => { if (S.tab === "overview") { drawGlobalMap(); drawRomMapKind(); } })
  .observe(document.documentElement, { attributes: true, attributeFilter: ["data-theme"] });
