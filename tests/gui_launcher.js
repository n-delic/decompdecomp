// Exercise the launcher's model controls and events without a browser or an installed agent.
"use strict";
const fs = require("fs");
const path = require("path");
const vm = require("vm");

class Element {
  constructor(tag = "div", attrs = {}) {
    this.tag = tag;
    this.dataset = {};
    this.attributes = attrs;
    for (const [key, value] of Object.entries(attrs)) {
      if (key.startsWith("data-")) this.dataset[key.slice(5).replace(/-([a-z])/g, (_, c) => c.toUpperCase())] = value;
      else this[key] = value;
    }
    this.checked = Object.hasOwn(attrs, "checked");
    this.hidden = Object.hasOwn(attrs, "hidden");
    this.disabled = Object.hasOwn(attrs, "disabled");
    this.value = attrs.value || "";
    this.textContent = "";
    this.isConnected = true;
  }
  focus() {}
  closest(selector) { return selector === ".lz-body" ? this.parentBox || null : null; }
  setAttribute(key, value) { this.attributes[key] = value; }
  querySelectorAll(selector) { return []; }
  querySelector() { return null; }
}

// the launcher's agent dropdown, the way the cards were picked: choose it, then fire its change
function pickKind(box, id) {
  const kind = box.querySelector('[data-f="kind"]');
  requireOk(kind && kind.options.includes(id), `the agent dropdown should offer ${id}`);
  kind.value = id;
  kind.onchange();
}

class Box extends Element {
  elements = [];
  set innerHTML(html) {
    this.html = html;
    this.elements = [];
    const tagPattern = /<(details|button|input|select|option|output|a|span|pre|p)\b([^>]*)>/g;
    for (const match of html.matchAll(tagPattern)) {
      const attrs = {};
      for (const item of match[2].matchAll(/([\w-]+)(?:="([^"]*)")?/g)) attrs[item[1]] = item[2] ?? "";
      const element = new Element(match[1], attrs);
      element.parentBox = this;
      if (match[1] === "span") element.textContent = html.slice(match.index + match[0].length, html.indexOf("</span>", match.index));
      this.elements.push(element);
    }
    for (const select of this.elements.filter((element) => element.tag === "select")) {
      const start = html.indexOf(`<select${select.attributes["data-f"] ? ` data-f="${select.attributes["data-f"]}"` : ""}`);
      const tail = start < 0 ? html : html.slice(start, html.indexOf("</select>", start));
      select.options = [...tail.matchAll(/<option\b[^>]*value="([^"]*)"[^>]*>/g)].map(([, value]) => value);
      const chosen = tail.match(/<option\b(?=[^>]*selected)[^>]*value="([^"]*)"/);
      select.value = chosen ? chosen[1] : (select.options[0] || "");
    }
  }
  get innerHTML() { return this.html || ""; }
  querySelectorAll(selector) {
    const checked = selector.endsWith(":checked");
    const base = checked ? selector.slice(0, -8) : selector;
    return this.elements.filter((element) => {
      let found = false;
      const attr = base.match(/^(\w+)?\[data-([\w-]+)(?:="([^"]*)")?\]$/);
      if (attr) {
        const key = attr[2].replace(/-([a-z])/g, (_, c) => c.toUpperCase());
        found = (!attr[1] || element.tag === attr[1]) && Object.hasOwn(element.dataset, key) &&
          (attr[3] === undefined || element.dataset[key] === attr[3]);
      } else if (base.startsWith(".")) found = (element.attributes.class || "").split(" ").includes(base.slice(1));
      else if (base.includes(",")) found = base.split(",").map((part) => part.trim()).includes(element.tag);
      return found && (!checked || element.checked);
    });
  }
  querySelector(selector) {
    if (selector === ".stepper output") return this.elements.find((e) => e.tag === "output") || null;
    if (selector === "button, input, select") return this.elements.find((e) => ["button", "input", "select"].includes(e.tag)) || null;
    return this.querySelectorAll(selector)[0] || null;
  }
}

const nodes = new Map();
const get = (id) => {
  if (!nodes.has(id)) nodes.set(id, new Element());
  return nodes.get(id);
};
const box = new Box();
nodes.set("launchPopBody", box);
const calls = [];
const endpoint = { id: "e1", name: "Local", model: "base", base_url: "http://127.0.0.1:8080/v1", max_sessions: 4 };
const ctx = {
  console, Promise, Map, Set, JSON, Math, Date, Object, Array, String, Number, Symbol, Error, RegExp, encodeURIComponent,
  setInterval:()=>1, clearInterval(){},
  document: { addEventListener() {}, getElementById: get },
  $: get, S: { slug: "game", settings: {}, st: { settings: { endpoints: [endpoint], per_session: 4 }, agents: [] } },
  AUTO: "autopilot", esc: (value) => String(value ?? ""), setHtml: (el, html) => { el.innerHTML = html; },
  wireCopies() {}, wireEndpointFields() {}, endpointFields: () => "", hostOf: () => "127.0.0.1",
  polishOffered: () => false, cFunctions: () => 0, cmdBox: () => "", effortOf: () => "", EFFORT_NAMES: {},
  MAX_PER_SESSION: 20, MAX_AT_ONCE: 8, poll() {}, loadNav() {}, hideLaunch() {}, toast() {},
  beginWork() { return () => {}; }, showJobError() {}, followJob: async (job,log,update) => {
    if(update) update(['Preparing project in test'],{state:'running'});
    return {started:['helper']};
  },
  api: async (url, options = {}) => {
    if (url.startsWith("/api/endpoints/models")) return { models: [{ id: "m-one", name: "Model one" }, { id: "m-two", name: "Model two" }] };
    calls.push({ url, body: options.body });
    return url === "/api/agents/start" ? {job:"creation-job"} : { started: ["helper"] };
  },
  TASKS: [["", "Decompile", "decompile"]], location: { hash: "" },
};
ctx.window = ctx;
vm.createContext(ctx);
vm.runInContext(fs.readFileSync(path.join(__dirname, "..", "src", "decompnet", "app", "static", "js", "agents.js"), "utf8"), ctx);

const discovered = {takes_effort:true, efforts:["low","high"], models:[{id:"example",efforts:["high"]}]};
ctx.discovered=discovered;
vm.runInContext('LZ.model="example"; LZ.effort="low";',ctx);
requireOk(vm.runInContext('effortOf(discovered)',ctx)==="", "unsupported discovered effort must not be sent");
requireOk(!vm.runInContext('effortField(discovered)',ctx).includes('value="low"'), "only supported model efforts are offered");
vm.runInContext('LZ.model=""; LZ.effort="";',ctx);
const apiAgent = { id: "api", name: "API", uses_endpoints: true, installed: true, recommended: true, takes_effort: false };
const cliAgent = { id: "claude", name: "Claude Code", uses_accounts: true, installed: true, recommended: false, takes_effort: false,
  models: [{ id: "opus", name: "Opus" }, { id: "sonnet", name: "Sonnet" }, { id: "haiku", name: "Haiku" }] };
const manualAgent = { id: "manual", name: "Manual provider", installed: true, recommended: false, takes_effort: false, models: [] };
ctx.S.st.agents = [apiAgent, cliAgent, manualAgent];
ctx.renderLauncher(box);

async function settle() { for (let i = 0; i < 20; i++) await new Promise((resolve) => setImmediate(resolve)); }
function requireOk(test, message) { if (!test) throw new Error(message); }

(async () => {
  await settle();
  requireOk(box.html.includes("Multiple models") && box.html.includes("Default · base"), "API provider must show a model mode dropdown");
  const mode = box.querySelector('[data-f="api-model"]');
  requireOk(mode.options.includes("__multiple"), "API dropdown must expose multiple models");
  mode.value = "__multiple";
  mode.onchange();
  const choices = box.querySelectorAll("[data-model-choice]");
  requireOk(choices.length === 2, "discovered API models should be selectable");
  choices[0].checked = true;
  choices[0].onchange();
  const apiBefore = box.html;
  pickKind(box, "claude");
  requireOk(box.html.includes("Opus") && box.html.includes("Multiple models"), "CLI provider must show known models and the shared multiple mode");
  const cliSelect = box.querySelector('[data-f="model"]');
  requireOk(cliSelect.options.includes("opus") && cliSelect.options.includes("sonnet"), "single dropdown must contain known CLI models");
  cliSelect.value = "__multiple";
  cliSelect.onchange();
  const cliChoices = box.querySelectorAll("[data-model-choice]");
  cliChoices[0].checked = true;
  cliChoices[0].onchange();
  pickKind(box, "api");
  requireOk(box.html === apiBefore || box.html.includes("checked"), "switching providers should retain API model selection");
  const workSettings = box.querySelector("[data-launch-selection]");
  requireOk(workSettings && !Object.hasOwn(workSettings.attributes, "open"), "agent work settings start collapsed");
  const workSettingsMarkup = box.html.match(/<details data-launch-selection[^>]*>([\s\S]*?)<\/details>/)?.[1];
  requireOk(workSettingsMarkup?.includes("<summary>Agent work settings</summary>"), "the launcher labels the work settings disclosure");
  for (const option of ["automatic-assignment", "focus-near-matches"]) {
    requireOk(workSettingsMarkup.includes(`data-${option}`), `${option} belongs inside agent work settings`);
    requireOk(box.querySelectorAll(`[data-${option}]`).length === 1, `${option} appears only once`);
    const checkbox = box.querySelector(`[data-${option}]`);
    requireOk(checkbox.checked === (option === "automatic-assignment"), `${option} starts ${option === "automatic-assignment" ? "checked" : "unchecked"}`);
    checkbox.checked = true;
    checkbox.onchange();
  }
  workSettings.open = true;
  ctx.renderLauncher(box);
  requireOk(Object.hasOwn(box.querySelector("[data-launch-selection]").attributes, "open"), "refresh keeps agent work settings open");
  requireOk(box.querySelector("[data-automatic-assignment]").checked && box.querySelector("[data-focus-near-matches]").checked,
    "refresh preserves both checkbox values");
  const apiStart = box.querySelector('[data-act="start"]');
  await apiStart.onclick();
  const apiCall = calls.find((call) => call.url === "/api/agents/start" && call.body.kind === "api");
  requireOk(apiCall.body.options.automatic_assignment === true, "the launch sends the selected assignment mode");
  requireOk(apiCall.body.options.selection.model_untried === true, "the launch defaults to functions this model has not tried");
  requireOk(apiCall.body.options.focus_near_matches === true, "the launch sends the selected near-match mode");
  requireOk(apiCall.body.background === true, "launcher must use nonblocking agent creation");
  requireOk(apiCall && apiCall.body.options.multiple_models && apiCall.body.options.models[0].endpoint === "e1" &&
    apiCall.body.options.models[0].model === "m-one", "API launch must send only selected endpoint/model pairs");

  const apiModeAgain = box.querySelector('[data-f="api-model"]');
  apiModeAgain.value = "__other";
  apiModeAgain.onchange();
  const apiCustomSelect = box.querySelector('[data-f="api-model"]');
  requireOk(apiCustomSelect.value === "__other", "API custom mode must remain visibly selected");
  const apiCustom = box.querySelector('[data-f="api-custom"]');
  apiCustom.value = "manual-api-model";
  apiCustom.oninput();
  await box.querySelector('[data-act="start"]').onclick();
  const apiSingleCall = calls.filter((call) => call.url === "/api/agents/start" && call.body.kind === "api").at(-1);
  requireOk(apiSingleCall.body.options.automatic_assignment === true, "a subsequent launch defaults to automatic assignment again");
  requireOk(apiSingleCall.body.options.model === "manual-api-model" && apiSingleCall.body.options.endpoints[0] === "e1",
    "API single-model fallback must send the typed model on its saved endpoint");

  box.querySelectorAll("[data-ep]")[0].checked = false;
  box.querySelectorAll("[data-ep]")[0].onchange();
  await box.querySelector('[data-act="start"]').onclick();
  requireOk(calls.filter((call) => call.url === "/api/agents/start" && call.body.kind === "api").length === 2,
    "deselecting the selected API endpoint must prevent starting against it");

  pickKind(box, "manual");
  requireOk(box.querySelector('[data-f="model"]') && box.html.includes("Another model"), "provider without a model list keeps single-model fallback");
  const manualMode = box.querySelector('[data-f="model"]');
  manualMode.value = "__other";
  manualMode.onchange();
  requireOk(box.querySelector('[data-f="model"]').value === "__other", "CLI custom mode must remain visibly selected");
  const cliCustom = box.querySelector('[data-f="custom"]');
  cliCustom.value = "manual-cli-model";
  cliCustom.oninput();
  await box.querySelector('[data-act="start"]').onclick();
  const cliSingleCall = calls.find((call) => call.url === "/api/agents/start" && call.body.kind === "manual");
  requireOk(cliSingleCall.body.options.model === "manual-cli-model", "CLI single-model fallback must start the typed name");

  pickKind(box, "manual");
  const manualMultiSelect = box.querySelector('[data-f="model"]');
  manualMultiSelect.value = "__multiple";
  manualMultiSelect.onchange();
  requireOk(box.querySelector('[data-act="start"]').disabled, "empty Multiple models selection must disable start");
  for (const name of ["first-custom", "second-custom"]) {
    const input = box.querySelector('[data-f="manual-model"]');
    input.value = name;
    box.querySelector('[data-act="add-cli-model"]').onclick();
  }
  requireOk(box.querySelectorAll("[data-model-choice]:checked").length === 2, "manual model names must remain visible and removable");
  await box.querySelector('[data-act="start"]').onclick();
  const manualCall = calls.filter((call) => call.url === "/api/agents/start" && call.body.kind === "manual").at(-1);
  requireOk(JSON.stringify(manualCall.body.options.models) === JSON.stringify(["first-custom", "second-custom"]),
    `no-list Multiple mode must send only typed model names: ${JSON.stringify(manualCall.body.options.models)}`);

  const selections = {
    api: [{ endpoint: "e1", model: "m-one" }, { endpoint: "e1", model: "m-two" }, { endpoint: "e1", model: "m-three" }],
    claude: ["opus", "sonnet", "haiku"],
    manual: ["first-custom", "second-custom", "third-custom"],
  };
  for (const kind of Object.keys(selections)) for (const count of [1, 2, 4, 8]) {
    vm.runInContext(`LZ.kind=${JSON.stringify(kind)}; LZ.eps=["e1"]; LZ.count=${count}; LZ.model=""; LZ.multiple=true; LZ.models=${JSON.stringify(selections[kind])};`, ctx);
    ctx.renderLauncher(box);
    requireOk(!box.querySelector('[data-act="start"]').disabled,
      `${kind} should allow ${selections[kind].length} selected models with ${count} sessions each`);
    requireOk(box.html.includes(`Each selected model gets ${count} session`), "multiple mode should explain per-model session count");
    requireOk(box.querySelector('[data-act="start"]').textContent.includes(`= ${selections[kind].length * count} agents`),
      "the start label must show the total number of helpers");
  }
  const overCapModels = Array.from({ length: 7 }, (_, index) => ({ endpoint: "e1", model: `model-${index}` }));
  vm.runInContext(`LZ.kind="api"; LZ.eps=["e1"]; LZ.count=4; LZ.multiple=true; LZ.models=${JSON.stringify(overCapModels)};`, ctx);
  ctx.renderLauncher(box);
  const overCap = box.querySelector('[data-act="start"]');
  requireOk(overCap.disabled, "more than 24 helpers in one start must disable Start");
  requireOk(overCap.textContent.includes("= 28 agents") && overCap.textContent.includes("at most 24") &&
    overCap.textContent.includes("pick fewer models"), `the label must say why Start is disabled: ${overCap.textContent}`);
  calls.length = 0;
  ctx.S.st.settings.launcher = {
    kind: "api", multiple: true, count: 2, endpoints: ["e1", "gone"],
    models: [{ endpoint: "gone", model: "removed-model" }, { endpoint: "e1", model: "m-two" }],
  };
  vm.runInContext("LZ.kind=null; LZ.models=[]; LZ.apiSingleModel=null; LZ.multiple=false; LZ.eps=[];", ctx);
  ctx.renderLauncher(box);
  await settle();
  const restored = box.querySelectorAll("[data-model-choice]:checked");
  requireOk(restored.length === 1 && restored[0].dataset.modelChoice === "e1::m-two",
    "a saved launcher must restore only models of endpoints that still exist");
  requireOk(box.html.includes("Start 1 model") && box.html.includes("= 2 agents"),
    "the restored launcher's label must count only the models it will start");
  requireOk(!box.querySelector('[data-act="start"]').disabled, "a restored selection under the cap must start");
  await box.querySelector('[data-act="start"]').onclick();
  const restoredCall = calls.filter((call) => call.url === "/api/agents/start" && call.body.kind === "api").at(-1);
  requireOk(restoredCall && restoredCall.body.count === 2 &&
    JSON.stringify(restoredCall.body.options.models) === JSON.stringify([{ endpoint: "e1", model: "m-two" }]),
    `a restored launcher must send only current endpoint/model pairs: ${JSON.stringify(restoredCall && restoredCall.body)}`);
  vm.runInContext(`LZ.kind="api"; LZ.eps=["e1"]; LZ.count=1; LZ.multiple=true; LZ.models=${JSON.stringify(selections.api)};`, ctx);
  ctx.renderLauncher(box);
  box.querySelectorAll("[data-step]").find((button) => button.dataset.step === "1").onclick();
  requireOk(box.querySelector("[data-model-limit]").textContent.includes("2 sessions"),
    "API per-model count guidance must update with the How many control");
  let accepted, submissions=0;
  const initialApi = ctx.api;
  ctx.api=()=>{submissions++;return new Promise(resolve=>{accepted=resolve;});};
  const pending=ctx.startAgents(cliAgent,'opus',1,null);
  await ctx.startAgents(cliAgent,'opus',1,null);
  requireOk(submissions===1,'a pending creation must not submit duplicates');
  ctx.renderLauncher(box);
  requireOk(box.html.includes('Creating agents for') && box.html.includes('request continues'), 'reopening launcher must show pending creation');
  accepted({started:['new-worker']});await pending;
  ctx.api = initialApi;
  ctx.renderLauncher(box);
  console.log("launcher model selections passed");
  ctx.S.st.settings.agent_accounts = [{ id: "a1", kind: "claude", name: "Personal" },
    { id: "a2", kind: "claude", name: "Work" }];
  pickKind(box, "claude");
  let account = box.querySelector('[data-f="account"]');
  requireOk(account.options.includes("a1") && account.options.includes("a2"), "named accounts must appear in the launcher");
  account.value = "a2"; account.onchange();
  await box.querySelector('[data-act="start"]').onclick();
  requireOk(calls.at(-1).body.options.account_id === "a2", "selected account must accompany the model choices");
  requireOk(ctx.S.st.settings.launcher.account_id === "a2", "launcher must remember the selected account");
  pickKind(box, "manual");
  requireOk(!box.querySelector('[data-f="account"]'), "agents without account support must not show a picker");
  await box.querySelector('[data-act="start"]').onclick();
  requireOk(!calls.at(-1).body.options.account_id, "another agent must not inherit a Claude account");
  pickKind(box, "claude");
  account = box.querySelector('[data-f="account"]');
  requireOk(account.value === "a2", "switching agents must retain the account choice");
  account.value = ""; account.onchange();
  await box.querySelector('[data-act="start"]').onclick();
  requireOk(!calls.at(-1).body.options.account_id, "default sign-in must not force a named profile");
  ctx.S.st.settings.launcher.account_id = "removed-account";
  vm.runInContext("LZ.kind=null;", ctx);
  ctx.renderLauncher(box);
  requireOk(box.html.includes("Account removed"), "a removed saved account must require an explicit new choice");

  const accountBox = new Box(); nodes.set("agentAccounts-claude", accountBox);
  ctx.money = (value) => `$${value}`;
  ctx.plural = (count, noun) => `${count} ${noun}s`;
  ctx.cmdBox = (command) => `<pre>${command}</pre>`;
  ctx.loadState = async () => {};
  ctx.S.st.settings.agent_accounts.push({ id: "other", kind: "manual", name: "Other agent account" });
  ctx.S.st.account_usage = [{ kind: "claude", account_id: "a1", name: "Personal", tokens: 100, usd: 0.25, sessions: 2 },
    { kind: "claude", account_id: "old", name: "Previous", tokens: 200, usd: 0.5, sessions: 1 }];
  const pages = fs.readFileSync(path.join(__dirname, "..", "src", "decompnet", "app", "static", "js", "pages.js"), "utf8");
  vm.runInContext(pages.slice(pages.indexOf("function accountUsageText(row)"), pages.indexOf("/* ------------------------------------------------------------------ compilers & tools page")), ctx);
  ctx.renderAgentAccounts("claude");
  requireOk(accountBox.html.includes("100 tokens") && accountBox.html.includes("Default sign-in"),
    "account list must show named accounts and the existing default login");
  requireOk(!accountBox.html.includes("Other agent account") && !accountBox.querySelector("[data-account-name]"),
    "agent cards must list only their accounts without an inline form");
  requireOk(pages.includes("<summary>Additional accounts</summary>") && pages.includes('a.uses_accounts ? `<details'),
    "only agents supporting accounts should have the inline setting");
  ctx.dialog = (title, html) => {
    const body = new Box(); body.innerHTML = html;
    nodes.set("dialogBody", body); get("dialog").hidden = false;
    get("dialogTitle").textContent = title;
    return body;
  };
  ctx.closeDialog = () => { get("dialog").hidden = true; };
  ctx.api = async (url, options) => {
    calls.push({ url, body: options.body });
    const settings = ctx.S.st.settings;
    if (options.body.id) return { ...settings, agent_accounts: settings.agent_accounts.map((a) => a.id === options.body.id ? { ...a, name: options.body.name } : a) };
    if (options.body.remove) return { ...settings, agent_accounts: settings.agent_accounts.filter((a) => a.id !== options.body.remove) };
    return { ...settings, agent_accounts: [...settings.agent_accounts, { id: "new", kind: options.body.kind,
      name: options.body.name, config_dir: options.body.config_dir, signin: "CLAUDE_CONFIG_DIR=/tmp/new claude" }] };
  };
  accountBox.querySelector("[data-account-add]").onclick();
  let form = get("dialogBody");
  requireOk(get("dialogTitle").textContent === "Add Claude Code account" && form.querySelector("[data-account-name]"),
    "Add account must open the form in the shared side drawer");
  requireOk(form.html.includes("Previous"), "removed accounts' recorded usage must remain accessible");
  form.querySelector("[data-account-name]").value = "New account";
  form.querySelector("[data-account-dir]").value = "/tmp/new account";
  await form.querySelector("[data-account-save]").onclick();
  requireOk(calls.at(-1).url === "/api/agent-accounts" && calls.at(-1).body.kind === "claude" && calls.at(-1).body.name === "New account" &&
    calls.at(-1).body.config_dir === "/tmp/new account", "adding an account must submit its name and directory");
  requireOk(accountBox.html.includes("New account") && get("dialogBody").html.includes("CLAUDE_CONFIG_DIR=/tmp/new claude"),
    "saving must update the list and show the new account's login command in the drawer");
  requireOk(get("dialogBody").html.includes("label used only in decompdecomp"), "the name must be explained as a local label");
  get("dialogBody").querySelector("[data-account-name]").value = "My second subscription";
  await get("dialogBody").querySelector("[data-account-rename]").onclick();
  requireOk(calls.at(-1).body.id === "new" && calls.at(-1).body.name === "My second subscription" &&
    !calls.at(-1).body.config_dir && accountBox.html.includes("My second subscription") &&
    get("dialogTitle").textContent === "My second subscription", "renaming must update the label without changing the login directory");
  accountBox.querySelector('[data-account-open="a2"]').onclick();
  await get("dialogBody").querySelector("[data-account-remove]").onclick();
  requireOk(calls.at(-1).body.remove === "a2" && get("dialog").hidden,
    "removing an account must target its saved id and close the drawer");
  accountBox.querySelector("[data-account-add]").onclick();
  form = get("dialogBody");
  form.querySelector("[data-account-name]").value = "Keep this name";
  ctx.api = async () => { throw new Error("Could not save account"); };
  await form.querySelector("[data-account-save]").onclick();
  requireOk(!form.querySelector("[data-account-error]").hidden && form.querySelector("[data-account-name]").value === "Keep this name" &&
    !form.querySelector("[data-account-save]").disabled, "a failed save must retain the form and allow retry");
  let finishSave;
  ctx.api = () => new Promise((resolve) => { finishSave = resolve; });
  const pendingSave = form.querySelector("[data-account-save]").onclick();
  ctx.closeDialog();
  finishSave({ ...ctx.S.st.settings, agent_accounts: [...ctx.S.st.settings.agent_accounts,
    { id: "later", kind: "claude", name: "Saved after closing", signin: "claude" }] });
  await pendingSave;
  requireOk(get("dialog").hidden && accountBox.html.includes("Saved after closing"),
    "a save finishing after the drawer closes must update the list without reopening it");
  // opencode models name their signed-in account, and creating an agent shows it.
  ctx.opencodeAgent = { id: "opencode", name: "opencode", installed: true, takes_effort: false, uses_accounts: false,
    models: [{ id: "opencode/beam-free", name: "beam-free", note: "OpenCode Zen (console)", group: "OpenCode", account: "OpenCode Zen (console)" },
      { id: "opencode-go/beam", name: "beam", note: "OpenCode Go (API)", group: "OpenCode Go", account: "OpenCode Go (API)" }] };
  requireOk(vm.runInContext('modelName(opencodeAgent, "opencode-go/beam")', ctx).includes("OpenCode Go (API)"),
    "the Start button must name the model's account");
  ctx.S.st.agents = [ctx.opencodeAgent];
  vm.runInContext('LZ.kind="opencode"; LZ.model="opencode-go/beam"; LZ.multiple=false; LZ.replacement=null; LZ.task="";', ctx);
  ctx.renderLauncher(box);
  await settle();
  requireOk(box.html.includes("Account · OpenCode Go (API)"), "creating an agent must show which account the model uses");
  requireOk(box.html.includes("isolated to this account and model"), "creating an agent must explain the limit scope");

  console.log("launcher model selections and accounts passed");
})().catch((error) => { console.error(error); process.exitCode = 1; });
