/* The Porting tab's "Port options" card (docs/PORTING.md, "Port options"): optional features of the exported port, each a
   choice kept per project (port/wasm/options.py). The rows come from the server, so a new option is a line there. A
   choice is saved the moment it is made; the control is unavailable until the server has answered, and a failure puts
   the previous choice back with the reason. */
let portOptionsState = null;

const PORT_OPTION_TARGETS = {web: "the web build", ios: "the iPhone / iPad project", window: "the Mac window app",
  steamdeck: "the Steam Deck folder", retroid: "the Retroid Pocket (ROCKNIX) port"};

/* A picture the user chose, as a PNG of at most 640 x 480 (the card's own size) in a data URL: the server only reads PNGs, and a
   phone's photograph would be far too large. */
async function portOptionsPicture(file) {
  const bitmap = await createImageBitmap(file);
  const scale = Math.min(1, 640 / bitmap.width, 480 / bitmap.height);
  const canvas = document.createElement("canvas");
  canvas.width = Math.max(1, Math.round(bitmap.width * scale));
  canvas.height = Math.max(1, Math.round(bitmap.height * scale));
  canvas.getContext("2d").drawImage(bitmap, 0, 0, canvas.width, canvas.height);
  return canvas.toDataURL("image/png");
}

function portOptionsControl(state, row) {
  const value = state.options[row.key];
  if (row.kind === "text") {
    const input = document.createElement("input");
    input.type = "text";
    input.id = "portOption_" + row.key;
    input.maxLength = row.max || 60;
    input.value = value;
    input.setAttribute("aria-label", row.label);
    input.addEventListener("change", () => portOptionsSave(state, row, input.value));
    return [input];
  }
  if (row.kind === "image") {
    const input = document.createElement("input");
    input.type = "file";
    input.accept = "image/*";
    input.id = "portOption_" + row.key;
    input.setAttribute("aria-label", row.label);
    input.addEventListener("change", async () => {
      const file = input.files && input.files[0];
      if (!file) return;
      try { await portOptionsSave(state, row, await portOptionsPicture(file)); }
      catch (error) { $("portOptionsStatus").textContent = `Could not read that picture. ${error.message || error}`; }
    });
    const parts = [input];
    if (value) {
      const preview = document.createElement("img");
      preview.src = value;
      preview.alt = "The splash image";
      preview.style.cssText = "max-width:160px;max-height:120px;display:block;margin-top:6px";
      const remove = document.createElement("button");
      remove.type = "button";
      remove.className = "ghost small-btn";
      remove.textContent = "Remove the image";
      remove.addEventListener("click", () => portOptionsSave(state, row, ""));
      parts.push(preview, remove);
    }
    return parts;
  }
  const select = document.createElement("select");
  select.id = "portOption_" + row.key;
  select.setAttribute("aria-label", row.label);
  for (const choice of row.values) {
    const option = document.createElement("option");
    option.value = choice;
    option.textContent = row.names?.[choice] || choice.charAt(0) + choice.slice(1).toLowerCase();
    select.append(option);
  }
  select.value = value;
  select.addEventListener("change", () => portOptionsSave(state, row, select.value));
  return [select];
}

function portOptionsDraw(state) {
  const box = $("portOptionsRows");
  box.replaceChildren();
  for (const row of state.rows) {
    const field = document.createElement("label");
    field.className = "field";
    field.hidden = !!row.when && state.options[row.when] === "ORIGINAL"; // the splash's words and picture matter once a splash is chosen
    const name = document.createElement("span");
    name.textContent = row.label;
    const controls = portOptionsControl(state, row);
    for (const control of controls) control.disabled = !!state.saving;
    const hint = document.createElement("small");
    const where = (row.applies || []).map((kind) => PORT_OPTION_TARGETS[kind]).filter(Boolean);
    hint.textContent = row.hint + (where.length ? ` Reaches ${where.join(", ")}.` : "");
    field.append(name, ...controls, hint);
    box.append(field);
  }
  const changed = state.rows.filter((row) => state.options[row.key] !== row.default).length;
  $("portOptionsContext").textContent = changed ? `${changed} changed` : "Optional features of the exported port";
}

async function portOptionsSave(state, row, value) {
  const status = $("portOptionsStatus"), before = state.options[row.key];
  if (state.saving) { portOptionsDraw(state); return; }
  state.saving = true;
  for (const el of $("portOptionsRows").querySelectorAll("select, input, button")) el.disabled = true;
  status.textContent = "Saving…";
  try {
    const reply = await api("/api/port-options", {method: "POST", body: {slug: state.slug, options: {...state.options, [row.key]: value}}});
    if (portOptionsState !== state) return;
    state.options = reply.options;
    status.textContent = "Saved. The next export carries it.";
  } catch (error) {
    if (portOptionsState !== state) return;
    state.options[row.key] = before;
    status.textContent = `Could not save ${row.label}. ${error.message}`;
  } finally {
    state.saving = false;
    if (portOptionsState === state) portOptionsDraw(state);
  }
}

async function loadPortOptions(slug, available) {
  const panel = $("portOptionsPanel");
  if (!panel) return;
  panel.hidden = !available;
  if (!available || portOptionsState?.slug === slug) return;
  const state = portOptionsState = {slug, rows: [], options: {}, saving: false};
  $("portOptionsStatus").textContent = "";
  try {
    const reply = await api("/api/port-options?slug=" + encodeURIComponent(slug));
    if (portOptionsState !== state) return;
    state.rows = reply.rows; state.options = reply.options;
    portOptionsDraw(state);
  } catch (error) {
    if (portOptionsState === state) $("portOptionsStatus").textContent = `Could not read the port options. ${error.message}`;
  }
}
