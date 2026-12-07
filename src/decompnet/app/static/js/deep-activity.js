"use strict";
/* Keep cards and expanded logs mounted while snapshots arrive. */
let deepActivitySnapshot = {};
function renderDeepActivity(progress = {}) {
  deepActivitySnapshot = progress;
  const throughput = $("deepSweepThroughput");
  if (throughput && typeof deepThroughputText === "function") {
    throughput.hidden = !progress.throughput;
    renderDeepThroughput(throughput, progress.throughput);
  }
  const sort = $("deepActivitySort");
  sort.onchange = () => renderDeepActivity(deepActivitySnapshot);
  const host = $("deepActivity"), slug = S.slug;
  if (host.dataset.slug !== slug) { host.replaceChildren(); host.dataset.slug = slug; }
  const rows = [...(progress.workers || [])];
  const key = sort.value || "improvements";
  rows.sort((a, b) => (key === "function" ? 0 : (Number(b[key]) || 0) - (Number(a[key]) || 0)) ||
    a.function.localeCompare(b.function));
  const keep = new Set(rows.map(w => w.function));
  host.querySelectorAll("[data-worker]").forEach(card => { if (!keep.has(card.dataset.worker)) card.remove(); });
  for (const worker of rows) {
    let card = Array.from(host.children).find(c => c.dataset.worker === worker.function);
    if (!card) {
      card = document.createElement("article"); card.className = "deep-worker"; card.dataset.worker = worker.function;
      card.innerHTML = `<header><button class="link-btn mono" data-function type="button"></button><span data-change></span></header><p data-phase></p><div class="deep-worker-metrics" data-metrics></div><progress max="1" value="0" aria-label="Function search budget"></progress><p class="small muted" data-duration></p><details><summary>Recent output</summary><pre class="joblog" data-output></pre></details>`;
      card.querySelector("[data-function]").textContent = worker.function;
      card.querySelector("[data-function]").onclick = () => { if(S.slug === slug) openFn(worker.function); };
      host.append(card);
    }
    // Move existing cards into order, preserving expanded output and node identity.
    const position = rows.indexOf(worker);
    if (host.children[position] !== card) host.insertBefore(card, host.children[position] || null);
    card.querySelector("[data-phase]").textContent = [worker.phase, worker.current_family].filter(Boolean).join(" · ");
    const percent = n => n == null ? "—" : `${Number(n) === 100 ? "100.0" : (Math.floor(Math.min(99.9, Number(n)) * 10 + 1e-8) / 10).toFixed(1)}%`;
    const count = worker.n_insns;
    const instructions = count == null ? "Instruction count unavailable" :
      `${count.toLocaleString()} ${count === 1 ? "instruction" : "instructions"}`;
    // All-repairs mode tries every known repair once: an unknown count and time, so no total, bar or time left.
    const allRepairs = Boolean(worker.all_repairs);
    // Same start and best: one value, no arrow. Improved: bold, with the improvement count in brackets.
    const start = percent(worker.starting_percent), best = percent(worker.best_percent), change = card.querySelector("[data-change]");
    const improved = best !== start && worker.best_percent != null;
    change.textContent = improved ? `${start} → ${best}${worker.improvements ? ` (${worker.improvements})` : ""}` : best;
    change.style.fontWeight = improved ? "bold" : "";
    card.querySelector("[data-metrics]").textContent = `${instructions} · ${worker.tested || 0}${allRepairs ? "" : ` / ${worker.variant_limit || "—"}`} tested${worker.extensions && !allRepairs ? ` · budget renewed ${worker.extensions}×` : ""}`;
    const bar = card.querySelector("progress");
    bar.hidden = allRepairs;
    bar.max = worker.variant_limit || 1; bar.value = Math.min(bar.max, worker.tested || 0);
    const duration = seconds => {
      if (seconds == null || !Number.isFinite(Number(seconds))) return "—";
      const n = Math.max(0, Math.floor(Number(seconds)));
      return n < 60 ? `${n}s` : `${Math.floor(n / 60)}m ${n % 60}s`;
    };
    card.querySelector("[data-duration]").textContent =
      `Elapsed ${duration(worker.elapsed_seconds)}` +
      (worker.seconds_left != null && !allRepairs ? ` · ${duration(worker.seconds_left)} left` : "") +
      (worker.since_improvement_seconds != null ? ` · last improvement ${duration(worker.since_improvement_seconds)} ago` : " · no improvement yet");
    card.querySelector("[data-output]").textContent = (worker.lines || []).join("\n");
  }
  $("deepActivityEmpty").hidden = rows.length > 0;
  $("deepActivityEmpty").textContent = "No function searches are active.";
  $("deepActivityCount").textContent = `${rows.length} active`;
}
