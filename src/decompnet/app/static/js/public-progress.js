/* A project's Settings card for the public progress page (app/public_progress.py). */
let publicProgressDrawn = 0;

/* Nothing here does anything without a sign-in, so signed out there is only the button that signs in (and, for a page
   of your own, its address, which the sign-in needs first). */
function publicProgressSignedOut(info) {
  return `<div class="row"><button class="primary" type="button" id="publicProgressSignIn">Sign in with GitHub</button><button class="ghost" type="button" id="publicProgressStop" hidden>Stop</button></div>
    <p class="small muted">Your GitHub name is shown beside your games. No access to your repositories is asked for. Until the page's owner verifies your account, 10 functions go up a day.</p>
    <p class="small" id="publicProgressCode" hidden></p>
    <details ${info.url === "https://decompile.wtf" ? "" : "open"}><summary class="small muted">Use your own page instead of decompile.wtf</summary>
      <label class="field"><span>Page address</span><input id="publicProgressUrl" type="url" value="${esc(info.url)}"></label></details>`;
}

function publicProgressSignedIn(info) {
  return `<div class="row"><span class="small">Signed in as <b>${esc(info.login)}</b></span><button class="ghost" type="button" id="publicProgressSignOut">Sign out</button></div>
    <p class="small" id="publicProgressCode" hidden></p>
    <label class="field"><span>Page address</span><input id="publicProgressUrl" type="url" value="${esc(info.url)}"></label>
    <label class="check"><input type="checkbox" id="publicProgressOn" ${info.published ? "checked" : ""}><span><b>Publish this project</b> and keep it up to date while you work on it.</span></label>
    <label class="check"><input type="checkbox" id="publicProgressNames" ${info.names ? "checked" : ""}><span><b>Include function names</b> and their C or links. Off: totals only.</span></label>
    <div class="row"><button class="primary" type="button" id="publicProgressPublish">Save and publish</button><button class="ghost" type="button" id="publicProgressSave">Save</button>${info.page ? `<button class="ghost" type="button" id="publicProgressRemove">Remove from the page</button><a class="link" href="${esc(info.page)}" target="_blank" rel="noopener">Open the page</a>` : ""}<button class="ghost" type="button" id="publicProgressStop" hidden>Stop</button></div>`;
}

async function renderPublicProgress(slug = S.slug) {
  const box = $("publicProgressBody");
  const drawn = ++publicProgressDrawn;
  if (!box || box.dataset.busy === slug) return;  // a followed job owns the card until it ends
  const info = await api(`/api/public-progress?slug=${encodeURIComponent(slug)}`);
  if (drawn !== publicProgressDrawn || slug !== S.slug) return;
  box.innerHTML = `<p class="small">Show this game's matched functions on your own public page. Anyone can open it. It gets their names and sizes, never assembly or values. Its maps also show every function's address and size, and every global's name and address; unmatched functions get no name. With a public GitHub repository each name links to its file; with no repository the C is published too; with a private one, neither.</p>
    ${info.login ? publicProgressSignedIn(info) : publicProgressSignedOut(info)}
    <p class="small muted" role="status">${esc(info.last)}</p>
    <pre class="joblog" id="publicProgressLog" hidden></pre>`;
  const buttons = ["publicProgressSignIn", "publicProgressSignOut", "publicProgressPublish", "publicProgressSave", "publicProgressRemove"].map($).filter(Boolean);
  const send = action => api("/api/public-progress", { method: "POST", body: {
    slug, action, url: $("publicProgressUrl").value,
    // Signed out, the card has no switches: signing in must not turn the saved ones off.
    published: $("publicProgressOn")?.checked ?? info.published, names: $("publicProgressNames")?.checked ?? info.names } });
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
    const seen = (_lines, state) => {
      updateWorkProgress(log, state.progress);
      const code = state.progress?.code, line = $("publicProgressCode");
      line.hidden = !code;
      // Drawn once per code: a redraw on every poll would undo a selection and the button's "Copied".
      if (!code || line.dataset.code === code) return;
      line.dataset.code = code;
      line.innerHTML = `Enter <b class="mono">${esc(code)}</b> <button class="ghost" type="button" id="publicProgressCopy">Copy code</button> at <a class="link" href="https://github.com/login/device" target="_blank" rel="noopener">github.com/login/device</a>`;
      $("publicProgressCopy").onclick = async event => {
        const button = event.currentTarget;
        button.textContent = await copyText(code) ? "Copied" : "Couldn't copy: select the code";
      };
    };
    try { await followJob(job, log, seen, () => slug === S.slug); }
    catch (error) { showJobError(log, error.message); }
    finally { done(); stop.hidden = true; $("publicProgressCode").hidden = true; delete box.dataset.busy; }
    // Here, not in the click: a card redrawn while the job ran follows it too, and must show how it ended.
    if (!log.classList.contains("err")) await renderPublicProgress(slug);
  };
  const run = async (action, button) => {
    buttons.forEach(b => { b.disabled = true; });
    const label = button.textContent; button.textContent = "Saving…";
    try {
      let state = await send("save");
      if (action !== "save") {
        button.textContent = label;
        state = await send(action);
        if (state.job) return await follow(state.job);
      } else toast("Saved.");
      await renderPublicProgress(slug);
    } catch (error) { toast(esc(error.message), "err"); }
    finally { button.textContent = label; buttons.forEach(b => { b.disabled = false; }); }
  };
  if ($("publicProgressSave")) $("publicProgressSave").onclick = event => run("save", event.currentTarget);
  if ($("publicProgressSignIn")) $("publicProgressSignIn").onclick = event => run("signin", event.currentTarget);
  if ($("publicProgressSignOut")) $("publicProgressSignOut").onclick = event => run("signout", event.currentTarget);
  if ($("publicProgressPublish")) $("publicProgressPublish").onclick = event => { $("publicProgressOn").checked = true; run("publish", event.currentTarget); };
  if ($("publicProgressRemove")) $("publicProgressRemove").onclick = event => run("remove", event.currentTarget);
  if (info.job) await follow(info.job);
}
