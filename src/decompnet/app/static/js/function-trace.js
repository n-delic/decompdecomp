"use strict";
/* The function trace (app/function_trace.py): which of the game's functions run in each scene. Three places show it:
   the Function trace card in the Porting tab (run it, read each scene's counts), the function list (a "Runs at" column and
   a scene filter, drawn by renderList in function.js through traceForList, renderSceneFilter, inScene and runsAt) and the
   agents' brief and get_function_trace tool (the server's). The trace is kept per project; S.trace caches it for the
   open one: {slug, data} with data from GET /api/function-trace ({ran: false} when there is none). */

let traceLoading = null, traceJob = null;

/* The saved trace of the open project for the function list, or null while it loads or when there is none. */
function traceForList() {
  if (!S.slug) return null;
  if (S.trace?.slug !== S.slug) traceLoad(S.slug);
  return S.trace?.slug === S.slug && S.trace.data?.ran ? S.trace.data : null;
}

async function traceLoad(slug, force = false) {
  if (!force && traceLoading === slug) return null;
  traceLoading = slug;
  let data = { ran: false };
  try { data = await api("/api/function-trace?slug=" + encodeURIComponent(slug)); }
  catch (_) { /* a project that can't be traced has none */ }
  if (traceLoading === slug) traceLoading = null;
  if (S.slug !== slug) return null;
  S.trace = { slug, data };
  if (S.tab === "functions") renderList();
  renderTraceSummary();
  return data;
}

const traceSceneNames = (trace, mask) => trace.scenes.filter((s) => (mask >> s.index) & 1).map((s) => s.name);
const inScene = (trace, f, scene) => {
  const t = trace.functions[f.vram];
  return scene === "never" ? !t : !!t && ((t[0] >> Number(scene)) & 1) === 1;
};
function runsAt(trace, f) {
  const t = trace.functions[f.vram];
  if (!t) return `<span class="dim" title="Not reached in the traced run: that doesn't make it dead, only that this run's input never got there">–</span>`;
  const names = traceSceneNames(trace, t[0]);
  return `<span title="${esc(`Runs in ${names.join(", ")}; first at VI ${t[1]}`)}">${esc(names[0])}${names.length > 1 ? ` <span class="dim">+${names.length - 1}</span>` : ""}</span>`;
}

/* The scene filter beside the list's filters: every scene with its count, and what no scene reached. */
function renderSceneFilter(trace) {
  const select = $("fnScene");
  select.hidden = !trace;
  if (!trace) { L.scene = "all"; return; }
  if (L.scene !== "all" && L.scene !== "never" && !trace.scenes[Number(L.scene)]) L.scene = "all";
  const options = [["all", "Any scene"], ...trace.scenes.map((s) => [String(s.index), `Runs in ${s.name} (${s.functions.toLocaleString()})`]),
    ["never", `Never reached (${Math.max(0, S.map.length - trace.reached).toLocaleString()})`]];
  setHtmlIfChanged(select, options.map(([v, label]) => `<option value="${v}">${esc(label)}</option>`).join(""));
  select.value = L.scene;
}

/* ------------------------------------------------------------------ the Porting card */
const vtime = (vi) => { const s = vi / 60; return s < 120 ? `${Math.round(s)} s` : `${(s / 60).toFixed(1)} min`; };

function renderTraceCard(report) {
  const card = $("traceCard");
  if (!card) return;
  card.hidden = !report.behaviour_available;  // a ROM project of a console with a reversing emulator
  if (card.hidden) return;
  if (S.trace?.slug !== S.slug) traceLoad(S.slug); else renderTraceSummary();
  const running = report.play?.trace_job;
  if (running && !traceJob) runTrace(running);
}

function renderTraceSummary() {
  const box = $("traceSummary");
  if (!box || !S.trace || S.trace.slug !== S.slug) return;
  const data = S.trace.data;
  $("traceClear").hidden = !data.ran || !!traceJob;
  $("traceContext").textContent = data.ran ? `${data.reached.toLocaleString()} of ${data.watched.toLocaleString()} functions ran in ${data.scenes.length} scenes` : "not run yet";
  if (!data.ran) { box.replaceChildren(); return; }
  const head = document.createElement("p");
  head.className = "small muted";
  head.textContent = `Ran ${data.vis.toLocaleString()} VIs (${vtime(data.vis)}) on ${new Date(data.at * 1000).toLocaleString()}`
    + (data.input ? " with a controller script" : " with no input")
    + (data.truncated ? "; only the first functions by address were watched" : "")
    + (data.timed_out ? "; cut short, it took too long" : "") + ".";
  const table = document.createElement("table");
  table.className = "compiler-table";
  table.innerHTML = `<thead><tr><th scope="col">Scene</th><th scope="col">Time</th><th scope="col" class="r">Ran</th><th scope="col" class="r">To do</th><th scope="col" class="r">First seen here</th></tr></thead><tbody></tbody>`;
  const count = (scene, kind, n) => n
    ? `<button type="button" class="link small" data-trace-scene="${scene.index}" data-trace-kind="${kind}">${n.toLocaleString()}</button>` : `<span class="dim">0</span>`;
  table.tBodies[0].innerHTML = data.scenes.map((s) => `<tr><td>${esc(s.name)}</td><td class="mono small">${vtime(s.start)} to ${vtime(s.end)}</td>`
    + `<td class="r mono">${count(s, "all", s.functions)}</td><td class="r mono">${count(s, "open", s.open)}</td>`
    + `<td class="r mono">${count(s, "first", s.first_here)} <span class="dim">(${s.open_first_here.toLocaleString()} to do)</span></td></tr>`).join("");
  table.onclick = (event) => {
    const b = event.target.closest("[data-trace-scene]");
    if (b) openTraceScene(data, Number(b.dataset.traceScene), b.dataset.traceKind);
  };
  box.replaceChildren(head, table);
}

/* A scene's functions in the shared side drawer: each opens the function; columns sort by heading. */
function openTraceScene(data, index, kind) {
  const scene = data.scenes[index], slug = S.slug;
  const rows = S.map.filter((f) => {
    const t = S.trace.data.functions[f.vram];
    if (!t || !((t[0] >> index) & 1)) return false;
    if (kind === "first" && (t[0] & ((1 << index) - 1)) !== 0) return false;
    return kind === "all" || f.status !== "matched";
  }).map((f) => ({ f, vi: S.trace.data.functions[f.vram][1] }));
  let key = "vi", dir = 1;
  const body = dialog(`${rows.length.toLocaleString()} functions in ${scene.name}`,
    `<p class="small muted">${kind === "open" ? "Still to do, " : kind === "first" ? "First run in this scene, " : "Every one that ran, "}in the scene from ${vtime(scene.start)} to ${vtime(scene.end)}. Click a function to open it.</p>
     <table class="compiler-table port-failure-table"><thead><tr></tr></thead><tbody></tbody></table>`, "function-trace");
  const cols = [["name", "Function"], ["status", "Status"], ["insns", "Instructions"], ["vi", "First ran at"]];
  const value = (r, k) => k === "name" ? (r.f.display_name || r.f.name).toLowerCase() : k === "status" ? r.f.status : k === "insns" ? r.f.insns : r.vi;
  const draw = () => {
    const sorted = [...rows].sort((x, y) => {
      const a = value(x, key), b = value(y, key);
      return (typeof a === "number" ? a - b : String(a).localeCompare(String(b), undefined, { numeric: true })) * dir;
    });
    body.querySelector("tr").replaceChildren(...cols.map(([k, label]) => {
      const th = document.createElement("th"); th.scope = "col";
      th.setAttribute("aria-sort", k === key ? (dir > 0 ? "ascending" : "descending") : "none");
      const sort = document.createElement("button"); sort.type = "button"; sort.className = "ghost small-btn";
      sort.textContent = label + (k === key ? (dir > 0 ? " ▲" : " ▼") : "");
      sort.onclick = () => { dir = k === key ? -dir : 1; key = k; draw(); };
      th.append(sort); return th;
    }));
    body.querySelector("tbody").replaceChildren(...sorted.slice(0, 1000).map((r) => {
      const tr = document.createElement("tr");
      const name = document.createElement("td"), link = document.createElement("button");
      link.type = "button"; link.className = "link small mono"; link.textContent = r.f.display_name || r.f.name;
      link.onclick = () => { if (S.slug === slug) openFn(r.f.name); };
      name.append(link);
      const cells = [r.f.status, r.f.insns.toLocaleString(), `VI ${r.vi} (${vtime(r.vi)})`].map((text) => {
        const td = document.createElement("td"); td.className = "small"; td.textContent = text; return td;
      });
      tr.append(name, ...cells); return tr;
    }));
  };
  draw();
}

/* Trace functions: the run is a job; Stop keeps nothing of it. A trace running when the panel is drawn again is
   followed, not started again (the readiness report's play.trace_job). */
async function runTrace(existing = null) {
  if (traceJob) return;
  const slug = S.slug, log = $("traceLog"), stop = $("traceStop");
  traceJob = existing ? existing.id : "starting";
  log.hidden = false; log._showJobProgress = true;
  showJobError(log, "");
  stop.hidden = false; stop.disabled = false; stop.textContent = "Stop tracing";
  $("traceClear").hidden = true;
  const finish = beginWork(log, "Running the game with a break on every function", [$("traceRun"), $("traceVis"), $("traceScenes"), $("traceInput")],
                           "Traced.");
  if (existing?.progress) updateWorkProgress(log, existing.progress);
  try {
    const result = existing ? { job: existing.id } : await api("/api/function-trace", { method: "POST", body: {
      slug, vis: Number($("traceVis").value) || 3600, scenes: $("traceScenes").value, input: $("traceInput").value || "" } });
    if (result.job) { traceJob = result.job; await followJob(result.job, log, null, () => S.slug === slug); }
  } catch (error) {
    showJobError(log, error.message);
  } finally {
    traceJob = null; finish();
    stop.hidden = true;
  }
  if (S.slug === slug) await traceLoad(slug, true);
}

async function stopTrace() {
  const stop = $("traceStop");
  if (!traceJob || traceJob === "starting") return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", { method: "POST", body: { id: traceJob } }); }
  catch (error) { showJobError($("traceLog"), error.message); stop.disabled = false; stop.textContent = "Stop tracing"; }
}

async function clearTrace() {
  const slug = S.slug, button = $("traceClear");
  button.disabled = true;
  try { await api("/api/function-trace", { method: "POST", body: { slug, clear: true } }); await traceLoad(slug, true); }
  catch (error) { showJobError($("traceLog"), error.message); }
  finally { button.disabled = false; }
}

if ($("traceRun")) {
  $("traceRun").onclick = () => runTrace();
  $("traceStop").onclick = stopTrace;
  $("traceClear").onclick = clearTrace;
}
