"use strict";
/* The deep permuter's throughput line, shown by the project's Deep permuter activity (deep-activity.js). */
function deepThroughputText(value) {
  if (!value) return "";
  const rate = n => Number(n || 0).toFixed(1);
  const waiting = ["search", "background", "shared"].map(name => Number(value[`compiler_waiting_${name}`] || 0));
  const queued = waiting.some(n => n > 0) ? ` · waiting now ${waiting.reduce((a,b) => a+b,0)} (search ${waiting[0]}, background ${waiting[1]}, shared ${waiting[2]})` : "";
  const shared = value.shared_compile_slots ? ` · ${value.shared_active_compiles || 0}/${value.shared_compile_slots} shared compiler slots busy` : "";
  const rank = value.rank_batches ? ` · literal extraction ${Number(value.rank_literals_cpu_seconds || 0).toFixed(3)} CPU s across ${value.rank_batches} ranked batches (${(1000 * (value.rank_literals_cpu_seconds || 0) / value.rank_batches).toFixed(2)} ms/batch)` : "";
  // How many compiler runs a judged candidate costs: candidates per compile group (a run of the compiler's three
  // programs takes up to eight of one function), those that had to compile alone after it, and what the lookahead
  // window compiled that nobody used.
  const groups = Number(value.compile_groups || 0), tickets = Number(value.compile_group_tickets || 0);
  const ahead = Number(value.ahead_submitted || 0);
  const pipeline = groups ? ` · ${(tickets / groups).toFixed(1)} candidates per compile group, ${Number(value.batch_alone || 0)} compiled alone after a batch (${Number(value.batch_alone_local || 0)} use file-local data), ${Number(value.batch_ineligible || 0)} not batchable${ahead ? `, lookahead: ${Number(value.ahead_used || 0)} used, ${Number(value.ahead_wasted || 0)} compiled and dropped, ${Number(value.ahead_cancelled || 0)} cancelled queued` : ""}` : "";
  const rust = value.rust_searches ? `${value.rust_searches} Rust ${value.rust_searches === 1 ? "search" : "searches"}: ${rate(value.rust_candidates_per_second)} candidates/s, ${rate(value.rust_compiles_per_second)} compiles/s (their own compilers, not counted below) · ` : "";
  return `${rust}${value.active_proposal_workers || 0} proposal workers · ${value.active_compiles || 0}/${value.compile_slots || 0} compiles active${rank} · ${rate(value.compiler_slot_utilization_percent)}% average slots busy · ${rate(value.candidates_per_second)} candidates/s · ${rate(value.compiles_per_second)} compiles/s · ${rate(value.generation_seconds)}s random proposals · ${rate(value.local_proposal_generation_seconds)}s local proposals · ${rate(value.cleanup_generation_seconds)}s cleanup · ${rate(value.compiler_execute_seconds)}s compiler work (summed workers) · ${rate(value.link_seconds)}s linking · ${rate(value.compiler_queue_seconds)}s compiler wait${queued}${shared} · ${rate(value.compiler_setup_seconds)}s setup · ${rate(value.history_write_seconds)}s history writes (${value.history_transactions || 0} transactions) · ${rate(value.app_cpu_percent)}% app CPU (100% = one core; compiler and generator processes excluded)${pipeline}`;
}

/* The same figures as labelled tiles in fixed groups, so each number keeps its place as values change: the line
   above reflowed on every refresh and a figure jumped as its neighbours gained or lost digits. Optional figures show
   "—" instead of disappearing. */
function deepThroughputGroups(value) {
  if (!value) return [];
  const n = x => Number(x || 0), r = x => n(x).toFixed(1);
  const waiting = ["search", "background", "shared"].map(name => n(value[`compiler_waiting_${name}`]));
  const groups = n(value.compile_groups);
  const groupsOut = [];
  if (value.rust_searches) groupsOut.push({title: `Rust ${value.rust_searches === 1 ? "search" : "searches"} (${value.rust_searches}, own compilers)`, items: [
    ["Candidates/s", r(value.rust_candidates_per_second)], ["Compiles/s", r(value.rust_compiles_per_second)]]});
  groupsOut.push({title: "Throughput", items: [
    ["Candidates/s", r(value.candidates_per_second)], ["Compiles/s", r(value.compiles_per_second)],
    ["Proposal workers", String(n(value.active_proposal_workers))],
    ["App CPU", `${r(value.app_cpu_percent)}%`, "100% = one core; compiler and generator processes excluded"]]});
  groupsOut.push({title: "Compiler slots", items: [
    ["Active", `${n(value.active_compiles)}/${n(value.compile_slots)}`],
    ["Average busy", `${r(value.compiler_slot_utilization_percent)}%`],
    ["Waiting now", String(waiting.reduce((a, b) => a + b, 0)), `search ${waiting[0]}, background ${waiting[1]}, shared ${waiting[2]}`],
    ["Shared busy", value.shared_compile_slots ? `${n(value.shared_active_compiles)}/${n(value.shared_compile_slots)}` : "—"]]});
  groupsOut.push({title: "Time spent", items: [
    ["Compiler work", `${r(value.compiler_execute_seconds)}s`, "summed across workers"],
    ["Compiler wait", `${r(value.compiler_queue_seconds)}s`], ["Linking", `${r(value.link_seconds)}s`],
    ["Setup", `${r(value.compiler_setup_seconds)}s`], ["Random proposals", `${r(value.generation_seconds)}s`],
    ["Local proposals", `${r(value.local_proposal_generation_seconds)}s`], ["Cleanup", `${r(value.cleanup_generation_seconds)}s`],
    ["History writes", `${r(value.history_write_seconds)}s`, `${n(value.history_transactions)} transactions`]]});
  if (groups || value.rank_batches) groupsOut.push({title: "Batching", items: [
    ["Per compile group", groups ? (n(value.compile_group_tickets) / groups).toFixed(1) : "—", "candidates"],
    ["Compiled alone", String(n(value.batch_alone)), `${n(value.batch_alone_local)} use file-local data`],
    ["Not batchable", String(n(value.batch_ineligible))],
    ["Lookahead used", value.ahead_submitted ? `${n(value.ahead_used)}` : "—", value.ahead_submitted ? `${n(value.ahead_wasted)} dropped, ${n(value.ahead_cancelled)} cancelled` : ""],
    ["Literal extraction", value.rank_batches ? `${(1000 * n(value.rank_literals_cpu_seconds) / value.rank_batches).toFixed(2)} ms` : "—", value.rank_batches ? `per batch, ${value.rank_batches} batches` : ""]]});
  return groupsOut;
}

/* Fill `host` with the groups, reusing its tiles so a refresh only changes the numbers. */
function renderDeepThroughput(host, value) {
  const groups = deepThroughputGroups(value);
  const html = groups.map(g => `<section class="deep-metric-group"><h4>${esc(g.title)}</h4><dl>${g.items.map(([label, v, note]) =>
    `<div${note ? ` title="${esc(note)}"` : ""}><dt>${esc(label)}</dt><dd>${esc(v)}</dd></div>`).join("")}</dl></section>`).join("");
  if (host.innerHTML !== html) host.innerHTML = html;
  host.title = deepThroughputText(value);
}
