'use strict';
// The function drawer's header keeps its main actions visible and groups the occasional ones in a ⋮ menu that
// closes on selection, returns focus to its trigger, and shows what a chosen action is doing beside it.
const assert = require('node:assert/strict'), fs = require('node:fs'), vm = require('node:vm');
const page = fs.readFileSync('src/decompnet/app/static/index.html', 'utf8');
const source = fs.readFileSync('src/decompnet/app/static/js/function.js', 'utf8');

const header = page.slice(page.indexOf('class="row fn-header-actions"'), page.indexOf('class="row fn-header-navigation"'));
const menu = header.slice(header.indexOf('<details class="agent-menu" id="fnMoreMenu">'), header.indexOf('</details>'));
assert.ok(menu, 'the header has the shared overflow menu');
assert.match(menu, /<summary aria-label="More actions for this function"/, 'the trigger says what it opens');
for (const id of ['fnRename', 'fnSourceFolder', 'fnRomData', 'fnSetAside'])
  assert.ok(menu.includes(`id="${id}"`), `${id} is in the menu`);
const visible = header.replace(menu, '');
for (const id of ['fnStatus', 'fnClaimHandover', 'fnPin', 'fnMenuStatus'])
  assert.ok(visible.includes(`id="${id}"`), `${id} stays visible in the header`);
assert.equal(page.split('id="fnRomData"').length, 2, 'Explore referenced data appears once');

let focused = 0;
const status = {textContent: '', hidden: true}, handlers = [];
const details = {open: true, querySelector: () => ({focus: () => { focused++; }}),
  querySelectorAll: () => [{addEventListener: (_event, handler) => handlers.push(handler)}]};
const ctx = vm.createContext({$: id => ({fnMenuStatus: status, fnMoreMenu: details})[id]});
vm.runInContext(source.slice(source.indexOf('function fnMenuBusy'), source.indexOf('$("fnPrev").onclick')), ctx);
handlers[0]();
assert.equal(details.open, false, 'choosing an action closes the menu');
assert.equal(focused, 1, 'focus returns to the trigger');
vm.runInContext('fnMenuBusy("Setting aside…")', ctx);
assert.deepEqual([status.textContent, status.hidden], ['Setting aside…', false]);
vm.runInContext('fnMenuBusy("")', ctx);
assert.equal(status.hidden, true, 'the status clears when the action ends');
assert.match(source, /fnMenuBusy\("Setting aside…"\);[\s\S]*?finally \{ \$\("fnSetAside"\)\.disabled = false; fnMenuBusy\(""\); \}/,
  'set aside acknowledges at once and restores its control');
assert.match(source, /fnMenuBusy\("Saving folder…"\)/, 'the source folder acknowledges at once');
