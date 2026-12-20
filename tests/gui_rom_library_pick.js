'use strict';
// The home screen's ROM library picker (home.js): no folder set opens setup, saving lists the library's games as a
// job, a game's Start opens the path import with its path, and reopening mid-scan doesn't start a second follower.
const fs = require('fs'), vm = require('vm'), assert = require('assert/strict');
const elements = new Map();
const el = (id) => {
  if (!elements.has(id)) {
    const node = {id, hidden: false, textContent: '', title: '', value: '', disabled: false, dataset: {}, isConnected: true,
      _html: '', set innerHTML(v) { this._html = v; }, get innerHTML() { return this._html; },
      querySelector: (sel) => el(sel.replace(/^#/, '')),
      querySelectorAll(sel) {
        const attr = sel.slice(1, -1), out = [];
        for (const m of this._html.matchAll(new RegExp(`${attr}="([^"]*)"`, 'g'))) {
          const key = attr.replace(/^data-/, '').replace(/-(\w)/g, (_, c) => c.toUpperCase());
          out.push({dataset: {[key]: m[1]}});
        }
        return out;
      }, focus() {}};
    elements.set(id, node);
  }
  return elements.get(id);
};
const calls = [], asked = [];
let finishJob, followers = 0;
const S = {st: {settings: {rom_library: ''}}, dialogKind: ''};
const ctx = {
  $: el, S, esc: String, MB: (n) => `${n} B`, toast() {}, loadState: async () => {},
  dialog(title, html, kind) { S.dialogKind = kind; for (const id of [...elements.keys()]) if (id !== 'libraryPick') elements.delete(id); const body = el('dialogBody'); body.title = title; body.innerHTML = html; return body; },
  beginWork: (log) => { log._workStatus = {textContent: '', dataset: {}}; return () => {}; },
  updateWorkProgress() {}, showJobError(log, message) { log.error = message; },
  followJob: () => { followers += 1; return new Promise((resolve) => { finishJob = resolve; }); },
  askPath: (why, path) => asked.push(path),
  api: async (url, options) => {
    calls.push(url);
    if (url === '/api/settings') return {rom_library: options.body.rom_library};
    if (url === '/api/rom-library/games') return S.st.settings.rom_library ? {job: 'j1', folder: S.st.settings.rom_library} : {job: null, folder: ''};
    return {};
  },
};
vm.createContext(ctx);
const source = fs.readFileSync('src/decompnet/app/static/js/home.js', 'utf8');
vm.runInContext(source.slice(source.indexOf('const romLib = '), source.indexOf('$("demoBtn").onclick')), ctx);
const tick = () => new Promise((resolve) => setImmediate(resolve));
(async () => {
  ctx.syncLibraryPick();
  assert.match(el('libraryPick').textContent, /Set up a ROM library/);
  await el('libraryPick').onclick({stopPropagation() {}});
  assert.equal(el('dialogBody').title, 'Set up your ROM library');
  el('rlFolder').value = '/games';
  await el('rlSave').onclick();
  await tick();
  assert.deepEqual(calls, ['/api/settings', '/api/rom-library/games']);
  assert.equal(el('libraryPick').textContent, 'Choose from your ROM library');
  assert.equal(el('rlRun').textContent, 'Stop');
  // Reopened while it runs: the same job is followed, not started again.
  ctx.openRomLibrary();
  await tick();
  assert.equal(followers, 1);
  assert.equal(calls.filter((u) => u === '/api/rom-library/games').length, 1);
  finishJob({games: [
    {path: '/games/b.z64', name: 'b.z64', folder: '.', size: 2, platform: 'n64', platform_name: 'Nintendo 64', platform_short: 'N64'},
    {path: '/games/ps2/a.iso', name: 'a.iso', folder: 'ps2', size: 9, platform: 'ps2', platform_name: 'PlayStation 2', platform_short: 'PS2'},
  ], message: 'Found 2 games in 3 files.'});
  await tick(); await tick();
  assert.equal(el('rlRun').textContent, 'Look again');
  const html = el('rlList').innerHTML;
  assert.ok(html.indexOf('a.iso') < html.indexOf('b.z64'), 'sorted by name');
  assert.match(html, /aria-sort="ascending"/);
  // Start on the first row (a.iso, index 1 in the list) opens the path import with that path.
  const starts = el('rlList').querySelectorAll('[data-rl-start]');
  assert.equal(starts[0].dataset.rlStart, '1');
  // Filtering by console narrows the list.
  vm.runInContext('romLib', ctx).filter = 'nintendo';
  ctx.renderRomLibrary();
  assert.match(el('rlList').innerHTML, /1 of 2 games/);
  // Opening again with the list cached asks nothing of the server.
  ctx.openRomLibrary();
  assert.equal(calls.filter((u) => u === '/api/rom-library/games').length, 1);
  vm.runInContext('romLib', ctx).filter = '';
  ctx.renderRomLibrary();
  const row = el('rlList').querySelectorAll('[data-rl-start]')[0];
  const lib = vm.runInContext('romLib', ctx);
  assert.equal(row.dataset.rlStart, '1');
  ctx.askPath('', lib.games[Number(row.dataset.rlStart)].path);
  assert.deepEqual(asked, ['/games/ps2/a.iso']);
  // Every game already imported: say so, rather than "no games found".
  lib.games = []; lib.hidden = 2;
  ctx.renderRomLibrary();
  assert.match(el('rlList').innerHTML, /Every game here already has a project/);
})().catch((error) => { console.error(error); process.exitCode = 1; });
