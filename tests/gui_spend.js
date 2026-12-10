// The overview's Agents card (project.js renderAgentsKpi) and the agents panel's header (steering.js renderSteering)
// show a project's dollar figure as what it is: the helper agents' tokens, priced as each agent reports them. A user
// on a subscription, with no API key, read "$14 spent" as a charge on their card.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
// GUI_JS: another copy of the scripts (an older one, to see the test fail there)
const js = process.env.GUI_JS || path.join(__dirname, "..", "src", "decompnet", "app", "static", "js");
const read = (file) => fs.readFileSync(path.join(js, file + ".js"), "utf8").replace(/\r\n/g, "\n");
function element() {
  return { hidden: false, textContent: "", innerHTML: "", title: "" };
}
const elements = new Map();
const get = (id) => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
const ctx = {
  $: get, S: { claims: [], sessions: [], tab: "agents" }, APP_WORKERS: new Set(),
  workingAgents: () => ({ n: 0, running: [], outside: [] }), renderKnowledge() {}, setHtml() {},
  saidHead() {}, suggestionHtml() {},
};
vm.createContext(ctx);
// money, the wording of the figure and its tooltip (base.js), and the two lines that show them
const base = read("base");
vm.runInContext(base.slice(base.indexOf("function money(usd)"), base.indexOf("\n\nasync function api(")), ctx);
const project = read("project");
vm.runInContext(project.slice(project.indexOf("function renderAgentsKpi(ov) {"), project.indexOf("/* The compiler, as one line")), ctx);
const steering = read("steering");
vm.runInContext(steering.slice(steering.indexOf("function renderSteering(ov) {"), steering.indexOf("/* What agents said")), ctx);
// what the card and the panel's header say for an overview, and what each says on hover
const spend = (ov) => {
  ctx.renderAgentsKpi(ov); ctx.renderSteering(ov);
  return { card: get("spendSub").textContent, cardAbout: get("spendSub").title,
           panel: get("spendLine").textContent, panelAbout: get("spendLine").title };
};
const tokens = { usd: 13.68, tokens: 2400000 };  // what the helpers reported for their sessions
// the reporter's project: its helpers matched 19 functions, and there is no budget
const reported = spend({ spend: tokens, helper_matches: 19 });
assert.equal(reported.card, "≈\u00a0$14 in tokens · $0.72 per match");
assert.equal(reported.panel, "· ≈\u00a0$14 in tokens · $0.72/match");
// both say on hover where the figure comes from, and that it isn't a charge (an API key is billed by the provider,
// a subscription has its limits)
const about = vm.runInContext("TOKEN_COST_ABOUT", ctx);
assert.deepEqual([reported.cardAbout, reported.panelAbout], [about, about]);
assert.match(about, /helper agents' tokens/);
assert.match(about, /agents that report no price aren't in it/);
assert.match(about, /decompdecomp takes no payment/);
// an API key's tokens are billed, about this much: the tooltip mustn't read as "free" to that user either
assert.match(about, /With an API key your provider bills the tokens, about this much/);
assert.match(about, /subscription/);
// no helper match yet, and a budget set: the figure and the budget, as before
ctx.S.st = { settings: { budget_usd: 20 } };
const noMatch = spend({ spend: tokens, helper_matches: 0 });
assert.deepEqual(noMatch, { card: "≈\u00a0$14 in tokens · budget $20", cardAbout: about,
                            panel: "· ≈\u00a0$14 in tokens", panelAbout: about });
// an agent that reports no price: its tokens, and nothing on hover about dollars
const unpriced = spend({ spend: { usd: 0, tokens: 250000 }, helper_matches: 3 });
assert.deepEqual(unpriced, { card: "250k tokens used", cardAbout: "", panel: "· 250k tokens", panelAbout: "" });
// nothing reported yet: the budget alone
const nothing = spend({ helper_matches: 0 });
assert.deepEqual(nothing, { card: "budget $20", cardAbout: "", panel: "", panelAbout: "" });
for (const lines of [reported, noMatch, unpriced, nothing]) {
  for (const text of Object.values(lines)) assert.doesNotMatch(text, /spent/i);
}
