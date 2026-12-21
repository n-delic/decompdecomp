// The project header's compiler chip (project.js renderHeader), against a stand-in for the page: it shows the name
// the overview gives (forkengine's _compiler_label), so a PC game's reads Visual C++, not "CodeWarrior MSVC/14.16".
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");
const { FAMILIES, family } = require("./gui_scripts.js");
const read = (file) => (FAMILIES[file] ? family(file) : fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js", file + ".js"), "utf8")).replace(/\r\n/g, "\n");
function element() {
  return { hidden: false, textContent: "", innerHTML: "", title: "", style: {}, classList: { toggle() {} } };
}
const elements = new Map();
const get = (id) => { if (!elements.has(id)) elements.set(id, element()); return elements.get(id); };
const ctx = {
  $: get, S: { roomSig: "" }, platformStatus: () => "stable", codePct: () => 0, pctNum: (n) => `${n}%`,
  cFunctions: (ov) => ov.functions, linkedText: () => "", plural: (n, word) => `${n} ${word}s`,
  workingAgents: () => ({ n: 0, running: [] }), renderRoomCover() {}, retintFeed() {},
  renderQuietProgressSync() {}, renderVariantSelector() {}, refreshMap() {}, toast() {}, api: async () => ({}),
};
vm.createContext(ctx);
const base = read("base");
vm.runInContext(base.slice(base.indexOf("const esc ="), base.indexOf("\n", base.indexOf("const esc ="))), ctx);
const source = read("project");
vm.runInContext(source.slice(source.indexOf("function renderHeader(ov) {"), source.indexOf("// a guest's pill")), ctx);
const project = (platform, id, label) => ({
  kind: "fork", origin: "scratch", layout: "decomp", platform, platform_name: platform, title: "Demo", ready: true,
  compiler_name: id, compiler_label: label, matched: 0, functions: 19, attempts: 0, room: null,
});
const chips = () => get("phChips").innerHTML;
const show = (ov) => { ctx.S.ov = ov; ctx.renderHeader(ov); };

show(project("pc", "MSVC/14.16", "Visual C++ 14.16 (2017)"));
assert.match(chips(), />Visual C\+\+ 14\.16 \(2017\)</);
assert.doesNotMatch(chips(), /CodeWarrior/);
show(project("nds", "DS/2.0", "CodeWarrior for DS 2.0"));
assert.match(chips(), />CodeWarrior for DS 2\.0</);
show(project("gc", "GC/1.3.2", "CodeWarrior GC/1.3.2"));
assert.match(chips(), />CodeWarrior GC\/1\.3\.2</);
show(project("pc", null, ""));  // (a project without a compiler: no chip for it)
assert.doesNotMatch(chips(), /Visual C\+\+|CodeWarrior|undefined|null/);
show({ ...project("n64", "ido", "IDO 5.3"), kind: "rom", compiler: { name: "IDO 5.3", flags: [] }, globals: 1665 });
assert.equal(get("gTabCount").textContent, (1665).toLocaleString());
show({ ...project("pc", "MSVC/14.16", "Visual C++ 14.16 (2017)"), globals: 0 });
assert.equal(get("gTabCount").textContent, "");
// the GUI's scripts name no compiler of their own: the header shows what the server says
for (const file of ["project", "steering"]) assert.doesNotMatch(read(file), /CodeWarrior/, file);
