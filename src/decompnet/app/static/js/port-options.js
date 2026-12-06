/* The Porting tab's "Port options" card (docs/PORTING.md, "Port options"): optional features of the exported port, each a
   choice kept per project (port/wasm/options.py). The rows come from the server, so a new option is a line there. A
   choice is saved the moment it is made; the control is unavailable until the server has answered, and a failure puts
   the previous choice back with the reason. */
let portOptionsState = null;

const PORT_OPTION_TARGETS = {web: "the web build", ios: "the iPhone / iPad project", window: "the Mac window app",
  steamdeck: "the Steam Deck folder", retroid: "the Retroid Pocket (ROCKNIX) port"};

function portOptionsDraw(state) {
  const box = $("portOptionsRows");
  box.replaceChildren();
  for (const row of state.rows) {
    const field = document.createElement("label");
    field.className = "field";
    const name = document.createElement("span");
    name.textContent = row.label;
    const select = document.createElement("select");
    select.id = "portOption_" + row.key;
    select.setAttribute("aria-label", row.label);
    for (const value of row.values) {
      const option = document.createElement("option");
      option.value = value;
      option.textContent = row.names?.[value] || value.charAt(0) + value.slice(1).toLowerCase();
      select.append(option);
    }
    select.value = state.options[row.key];
    select.disabled = !!state.saving;
    select.addEventListener("change", () => portOptionsSave(state, row, select));
    const hint = document.createElement("small");
    const where = (row.applies || []).map((kind) => PORT_OPTION_TARGETS[kind]).filter(Boolean);
    hint.textContent = row.hint + (where.length ? ` Reaches ${where.join(", ")}.` : "");
    field.append(name, select, hint);
    box.append(field);
  }
  const changed = state.rows.filter((row) => state.options[row.key] !== row.default).length;
  $("portOptionsContext").textContent = changed ? `${changed} changed` : "Optional features of the exported port";
}

async function portOptionsSave(state, row, select) {
  const status = $("portOptionsStatus"), value = select.value, before = state.options[row.key];
  if (state.saving) { select.value = before; return; }
  state.saving = true;
  for (const el of $("portOptionsRows").querySelectorAll("select")) el.disabled = true;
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
