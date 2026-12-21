'use strict';
// The Overview's next step: once agents run it used to hide, with nothing saying that their proposals, function-end
// reports, suggestions or compiler changes were waiting. It counts them now and links to where they are decided.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const source = fs.readFileSync('src/decompnet/app/static/js/project.js', 'utf8');
const box = {hidden: true, html: ''}, link = {}, panels = {suggestPanel: {hidden: false, scrollIntoView() { panels.scrolled = 'suggestPanel'; }},
  compilerWaiting: {hidden: false, scrollIntoView() { panels.scrolled = 'compilerWaiting'; }}};
let working = 1;
const location = {hash: ''};
const ctx = vm.createContext({
  S: {slug: 'my game', st: {}}, $: id => ({nextStep: box, nextWaiting: link, nextGo: {}, nextExport: {}, ...panels})[id], location,
  esc: s => String(s).replaceAll('&', '&amp;').replaceAll('<', '&lt;'), setHtml: (node, html) => { node.html = html; },
  plural: (n, word) => `${n.toLocaleString()} ${word}${n === 1 ? '' : 's'}`, workingAgents: () => ({n: working}),
  setTimeout: fn => fn(), encodeURIComponent, showLaunch() {}, openExport() {},
});
vm.runInContext(source.slice(source.indexOf('const compilerSuggestions'), source.indexOf('/* ------------------------------------------------------------------ team (rooms)')), ctx);
const next = ov => { box.hidden = true; box.html = ''; vm.runInContext(`renderNext(${JSON.stringify({kind: 'rom', functions: 100, matched: 10, compiler: {installed: true}, ...ov})})`, ctx); };

next({});
assert.equal(box.hidden, true, 'agents working and nothing waiting: no strip');

next({proposals: 2, boundaries: [{}], suggestions: [{}, {toolchain: 'gcc'}]});
assert.equal(box.hidden, false);
assert.match(box.html, /<b>5 decisions waiting for you<\/b>/);
assert.match(box.html, /2 proposed changes · 1 function-end report · 1 suggestion · 1 compiler change\./);
link.onclick();
assert.equal(location.hash, '#/p/my game/agents', 'most are decided in the Agents view');
assert.equal(panels.scrolled, 'suggestPanel');

next({suggestions: [{toolchain: 'gcc'}]});
assert.match(box.html, /<b>1 decision waiting for you<\/b>/);
link.onclick();
assert.equal(location.hash, '#/p/my game/settings', 'a compiler change alone is decided in Settings');
assert.equal(panels.scrolled, 'compilerWaiting');

working = 0;
next({proposals: 1});
assert.match(box.html, /1 decision waiting/, 'decisions come before starting more agents');
next({});
assert.match(box.html, /Next: start your agents/, 'the first-run step is unchanged');
next({matched: 100, proposals: 3});
assert.match(box.html, /Every function matches/, 'a finished game still says so');
next({build_problem: 'no compiler', proposals: 3});
assert.match(box.html, /doesn't build on this computer/, 'a build problem still comes first');
