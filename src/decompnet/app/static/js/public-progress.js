/* A project's Settings card for the public progress page (app/public_progress.py). */
let publicProgressDrawn = 0;

async function renderPublicProgress(slug = S.slug) {
  const box = $("publicProgressBody");
  const drawn = ++publicProgressDrawn;
  if (!box || box.dataset.busy === slug) return;  // a followed job owns the card until it ends
  const info = await api(`/api/public-progress?slug=${encodeURIComponent(slug)}`);
  if (drawn !== publicProgressDrawn || slug !== S.slug) return;
  box.innerHTML = `<p class="small">Show this game's matched functions on your own public page. Anyone can open it. It gets their names and sizes, never assembly or unmatched functions. With a public GitHub repository each name links to its file; with no repository the C is published too; with a private one, neither.</p>
    <label class="field"><span>Page address</span><input id="publicProgressUrl" type="url" value="${esc(info.url)}" placeholder="https://decompdecomp-progress.you.workers.dev"></label>
    <label class="field"><span>Upload token</span><input id="publicProgressToken" type="password" autocomplete="off" placeholder="${info.has_token ? "Saved. Leave empty to keep it" : "The page's UPLOAD_TOKEN"}"><small>The address and token are shared by all your projects.</small></label>
    <label class="check"><input type="checkbox" id="publicProgressOn" ${info.published ? "checked" : ""}><span><b>Publish this project</b> and keep it up to date while you work on it.</span></label>
    <label class="check"><input type="checkbox" id="publicProgressNames" ${info.names ? "checked" : ""}><span><b>Include function names</b> and their C or links. Off: totals only.</span></label>
    <div class="row"><button class="primary" type="button" id="publicProgressPublish">Save and publish</button><button class="ghost" type="button" id="publicProgressSave">Save</button>${info.page ? `<button class="ghost" type="button" id="publicProgressRemove">Remove from the page</button><a class="link" href="${esc(info.page)}" target="_blank" rel="noopener">Open the page</a>` : ""}<button class="ghost" type="button" id="publicProgressStop" hidden>Stop</button></div>
    <p class="small muted" role="status">${esc(info.last)}</p>
    <pre class="joblog" id="publicProgressLog" hidden></pre>`;
  const buttons = ["publicProgressPublish", "publicProgressSave", "publicProgressRemove"].map($).filter(Boolean);
  const send = action => api("/api/public-progress", { method: "POST", body: {
    slug, action, url: $("publicProgressUrl").value, token: $("publicProgressToken").value,
    published: $("publicProgressOn").checked, names: $("publicProgressNames").checked } });
  const follow = async job => {
    box.dataset.busy = slug;
    const log = $("publicProgressLog"), stop = $("publicProgressStop");
    const done = beginWork(log, "Updating the public page", buttons, "Done.");
    stop.hidden = false; stop.disabled = false;
    stop.onclick = async () => {
      stop.disabled = true;
      try { await api("/api/job/cancel", { method: "POST", body: { id: job } }); }
      catch (error) { stop.disabled = false; toast(esc(error.message), "err"); }
    };
    try { await followJob(job, log, (_lines, state) => updateWorkProgress(log, state.progress), () => slug === S.slug); }
    catch (error) { showJobError(log, error.message); }
    finally { done(); stop.hidden = true; delete box.dataset.busy; }
  };
  const run = async (action, button) => {
    buttons.forEach(b => { b.disabled = true; });
    const label = button.textContent; button.textContent = "Saving…";
    try {
      let state = await send("save");
      if (action !== "save") {
        button.textContent = label;
        state = await send(action);
        if (state.job) await follow(state.job);
      } else toast("Saved.");
      if ($("publicProgressLog")?.classList.contains("err")) return;
      await renderPublicProgress(slug);
    } catch (error) { toast(esc(error.message), "err"); }
    finally { button.textContent = label; buttons.forEach(b => { b.disabled = false; }); }
  };
  $("publicProgressSave").onclick = event => run("save", event.currentTarget);
  $("publicProgressPublish").onclick = event => { $("publicProgressOn").checked = true; run("publish", event.currentTarget); };
  if ($("publicProgressRemove")) $("publicProgressRemove").onclick = event => run("remove", event.currentTarget);
  if (info.job) await follow(info.job);
}
