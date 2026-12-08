/* The open pull requests of the GitHub repository this project syncs to (repository_pulls.py): a sortable table,
   Merge for a clean one, Resolve conflicts for a contributor's progress save. Actions queue for the repository. */
let pullRequestsSlug = "", pullRequestsState = null, pullRequestsRequest = 0, pullRequestsFollowing = null;
let pullRequestsSort = {key:"number", descending:true};
const PULL_COLUMNS = [["number", "#"], ["title", "Title"], ["author", "Author"], ["state", "Mergeable"], ["checks", "Checks"], ["updated_at", "Updated"]];
function sortedPulls(pulls) {
  const {key, descending} = pullRequestsSort;
  return [...pulls].sort((a, b) => {
    const x = a[key], y = b[key];
    if (x == null || x === "") return 1;
    if (y == null || y === "") return -1;
    const order = typeof x === "number" && typeof y === "number" ? x - y : String(x).localeCompare(String(y));
    return descending ? -order : order;
  });
}
function renderPullRequests(state) {
  pullRequestsState = state;
  const panel = $("pullRequestsPanel");
  panel.hidden = !state;
  if (!state) return;
  const repo = $("pullRequestsRepo");
  repo.href = state.url; repo.textContent = `github.com/${state.repository} ↗`;
  const pulls = state.pulls || [], conflicts = pulls.filter(p => p.state === "conflicts").length;
  $("pullRequestsCount").textContent = pullRequestsFollowing ? "Working…" : pulls.length ? `${pulls.length} open${conflicts ? ` · ${conflicts} with conflicts` : ""}` : "None open";
  const busy = !!pullRequestsFollowing;
  if (!pulls.length) { $("pullRequestsTable").innerHTML = `<p class="small muted">No open pull requests.</p>`; return; }
  const head = PULL_COLUMNS.map(([key, label]) => {
    const on = pullRequestsSort.key === key;
    return `<th scope="col" aria-sort="${on ? pullRequestsSort.descending ? "descending" : "ascending" : "none"}"><button type="button" class="table-sort" data-pull-sort="${key}">${label}<span aria-hidden="true">${on ? pullRequestsSort.descending ? " ↓" : " ↑" : " ↕"}</span></button></th>`;
  }).join("") + `<th scope="col"><span class="sr-only">Actions</span></th>`;
  const mergeable = {clean:"Clean", conflicts:"Conflicts", unknown:"Checking…"};
  const rows = sortedPulls(pulls).map(p => `<tr><td>${p.number}</td><td><a class="link" href="${esc(p.url)}" target="_blank" rel="noopener noreferrer">${esc(p.title)}</a>${p.draft ? ` <span class="small muted">draft</span>` : ""}${p.progress_save ? ` <span class="small muted">progress save</span>` : ""}</td><td>${esc(p.author)}</td><td>${mergeable[p.state] || esc(p.state)}</td><td>${esc(p.checks)}</td><td class="small muted">${esc((p.updated_at || "").slice(0, 10))}</td><td>${p.can_merge ? `<button class="primary small-btn" type="button" data-pull-merge="${p.number}"${busy ? " disabled" : ""}>Merge</button>` : ""}${p.can_resolve ? `<button class="ghost small-btn" type="button" data-pull-resolve="${p.number}"${busy ? " disabled" : ""}>Resolve conflicts</button>` : ""}</td></tr>`).join("");
  $("pullRequestsTable").innerHTML = `<table class="table"><thead><tr>${head}</tr></thead><tbody>${rows}</tbody></table>`;
}
async function refreshPullRequests() {
  if (!S.slug) return;
  if (S.slug !== pullRequestsSlug) {
    pullRequestsSlug = S.slug; pullRequestsState = null; renderPullRequests(null);
    if (pullRequestsFollowing) { pullRequestsFollowing.finish(); pullRequestsFollowing = null; }
    const log = $("pullRequestsLog"); log.textContent = ""; log.hidden = true;
    if (log._workStatus) log._workStatus.hidden = true;
    $("pullRequestsStop").hidden = true;
  }
  const slug = S.slug, request = ++pullRequestsRequest, refresh = $("pullRequestsRefresh");
  refresh.disabled = true;
  $("pullRequestsState").textContent = "Checking GitHub…";
  try {
    const state = await api(`/api/repository-pulls?slug=${encodeURIComponent(slug)}`);
    if (slug !== S.slug || request !== pullRequestsRequest) return;
    $("pullRequestsState").textContent = "";
    renderPullRequests(state);
    if (state.active) followPullRequest(slug, state.active.action, state.active.number, state.active.job);
  } catch (error) {
    if (slug !== S.slug || request !== pullRequestsRequest) return;
    // No GitHub origin: the card stays hidden. Another error keeps the card with what went wrong.
    if (pullRequestsState) $("pullRequestsState").textContent = error.message;
  } finally {
    if (request === pullRequestsRequest) refresh.disabled = false;
  }
}
async function followPullRequest(slug, action, number, existingJob = null) {
  if (pullRequestsFollowing) return;
  const log = $("pullRequestsLog"), stop = $("pullRequestsStop");
  const following = {slug, job:existingJob};
  const active = () => pullRequestsFollowing === following && slug === S.slug;
  pullRequestsFollowing = following;
  renderPullRequests(pullRequestsState);
  if (log._workStatus) log._workStatus.hidden = false;
  const label = action === "merge" ? `Merging #${number}` : `Resolving #${number}`;
  const done = beginWork(log, label, [$("pullRequestsRefresh")], action === "merge" ? `Merged #${number}.` : `Resolved #${number}; review it, then Merge.`);
  let finished = false;
  following.finish = () => { if (!finished) { finished = true; done(); } };
  showJobError(log, ""); log.hidden = false; log.textContent = "";
  try {
    if (!following.job) {
      const job = await api("/api/repository-pulls", {method:"POST", body:{slug, action, number}});
      following.job = job.job;
    }
    if (!active()) return;
    stop.hidden = false; stop.disabled = false; stop.textContent = "Stop";
    await followJob(following.job, null, (lines, snapshot) => {
      if (active()) { log.textContent = lines.join("\n"); updateWorkProgress(log, snapshot.progress); }
    }, active);
  } catch (error) {
    if (active()) showJobError(log, error.message);
  } finally {
    following.finish();
    if (pullRequestsFollowing === following) {
      pullRequestsFollowing = null; stop.hidden = true;
      if (slug === S.slug) refreshPullRequests();
    }
  }
}
$("pullRequestsRefresh").onclick = () => refreshPullRequests();
$("pullRequestsStop").onclick = async () => {
  const stop = $("pullRequestsStop"), job = pullRequestsFollowing?.job;
  if (!job || stop.disabled) return;
  stop.disabled = true; stop.textContent = "Stopping…";
  try { await api("/api/job/cancel", {method:"POST", body:{id:job}}); }
  catch (error) { stop.disabled = false; stop.textContent = "Stop"; showJobError($("pullRequestsLog"), error.message); }
};
$("pullRequestsTable").onclick = (event) => {
  const sort = event.target.closest("[data-pull-sort]");
  if (sort) {
    const key = sort.dataset.pullSort;
    pullRequestsSort = {key, descending:pullRequestsSort.key === key ? !pullRequestsSort.descending : key === "number" || key === "updated_at"};
    renderPullRequests(pullRequestsState); return;
  }
  const merge = event.target.closest("[data-pull-merge]"), resolve = event.target.closest("[data-pull-resolve]");
  const button = merge || resolve;
  if (!button || button.disabled || pullRequestsFollowing) return;
  button.disabled = true;
  followPullRequest(S.slug, merge ? "merge" : "resolve", Number(button.dataset.pullMerge || button.dataset.pullResolve));
};
