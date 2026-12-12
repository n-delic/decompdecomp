/* Crash reports: asked about once, then a switch in Settings (app/error_reports.py). Without a place to send them
   (no address in this build) neither shows. */
const ERROR_REPORTS_WHAT = "When something breaks, decompdecomp can send the kind of error, where in the app's code it happened, its version and your operating system. Paths and quoted text are removed, and your log, projects and game files are never sent. A name of yours could still appear in an error's message.";

async function setErrorReports(enabled) {
  await api("/api/error-reports", { method: "POST", body: { enabled } });
  toast(enabled ? "Error reports are on. Thank you." : "Error reports are off.");
}

async function renderErrorReportSetting() {
  const box = $("errorReportSetting");
  const info = await api("/api/error-reports");
  if (!box || !info.available) return;
  box.innerHTML = `<label class="check"><input type="checkbox" id="errorReportsEnabled" ${info.enabled ? "checked" : ""}><span><b>Send error reports</b>: ${esc(ERROR_REPORTS_WHAT)}</span></label>`;
  $("errorReportsEnabled").onchange = async event => {
    const control = event.target; control.disabled = true;
    try { await setErrorReports(control.checked); }
    catch (error) { control.checked = !control.checked; toast(esc(error.message), "err"); }
    finally { control.disabled = false; }
  };
}

async function askAboutErrorReports() {
  const info = await api("/api/error-reports");
  if (!info.available || info.enabled !== null) return;
  const body = dialog("Send error reports?", `<p>${esc(ERROR_REPORTS_WHAT)}</p><p class="small muted">You can change this in Settings.</p>
    <div class="row"><button class="primary" type="button" data-answer="yes">Send reports</button><button class="ghost" type="button" data-answer="no">Don't send</button></div>`);
  const buttons = [...body.querySelectorAll("[data-answer]")];
  for (const button of buttons) button.onclick = async () => {
    buttons.forEach(b => { b.disabled = true; });
    try { await setErrorReports(button.dataset.answer === "yes"); closeDialog(); }
    catch (error) { buttons.forEach(b => { b.disabled = false; }); toast(esc(error.message), "err"); }
  };
}

setTimeout(() => askAboutErrorReports().catch(() => {}), 2000);
