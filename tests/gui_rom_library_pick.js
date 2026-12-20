'use strict';
// The home screen's ROM library picker (home.js): no folder set opens setup, saving lists the library's games as a
// job, a game's Start opens the path import with its path, and reopening mid-scan doesn't start a second follower.
// Each game shows how far decompile.wtf has it (sortable, unknown games last), and ticked games import together in
// one job that the drawer finds again when it reopens.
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
        (this._found ||= {})[sel] = out;
        return out;
      }, focus() {}};
    elements.set(id, node);
  }
  return elements.get(id);
};
const calls = [], asked = [], bodies = [];
let batchRunning = null;
let finishJob, followers = 0;
const S = {st: {settings: {rom_library: ''}}, dialogKind: ''};
const ctx = {
  $: el, S, esc: String, MB: (n) => `${n} B`, toast() {}, loadState: async () => {},
  dialog(title, html, kind) { S.dialogKind = kind; for (const id of [...elements.keys()]) if (id !== 'libraryPick') elements.delete(id); const body = el('dialogBody'); body.title = title; body.innerHTML = html; return body; },
  beginWork: (log) => { log._workStatus = {textContent: '', dataset: {}}; return () => {}; },
  updateWorkProgress() {}, showJobError(log, message) { log.error = message; }, loadNav() { calls.push('loadNav'); },
  followJob: () => { followers += 1; return new Promise((resolve) => { finishJob = resolve; }); },
  askPath: (why, path) => asked.push(path),
  api: async (url, options) => {
    calls.push(url);
    if (options?.body) bodies.push(options.body);
    if (url === '/api/rom-library/import') return options?.method === 'POST' ? {job: 'b1'} : {job: batchRunning};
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
  assert.deepEqual(calls, ['/api/settings', '/api/rom-library/import', '/api/rom-library/games']);  // (a batch running?)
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

  // decompile.wtf's progress: a percent linking to the game's page, a dash where it has none, and sorted with the
  // unknown games last whichever way.
  lib.hidden = 0;
  lib.games = [
    {path: '/g/x.z64', name: 'x.z64', folder: '.', size: 1, platform: 'n64', platform_name: 'Nintendo 64', platform_short: 'N64',
     progress: {percent: 41, matched: 2288, functions: 2816, page: 'https://decompile.wtf/g/aa'}},
    {path: '/g/y.z64', name: 'y.z64', folder: '.', size: 1, platform: 'n64', platform_name: 'Nintendo 64', platform_short: 'N64'},
    {path: '/g/z.z64', name: 'z.z64', folder: '.', size: 1, platform: 'n64', platform_name: 'Nintendo 64', platform_short: 'N64',
     progress: {percent: 99.8, matched: 3576, functions: 3579, page: 'https://decompile.wtf/g/bb'}},
  ];
  lib.sort = {key: 'progress', descending: true};
  ctx.renderRomLibrary();
  let list = el('rlList').innerHTML;
  assert.match(list, /href="https:\/\/decompile.wtf\/g\/bb"[^>]*>99.8%</);
  assert.ok(list.indexOf('z.z64') < list.indexOf('x.z64') && list.indexOf('x.z64') < list.indexOf('y.z64'), 'highest first, unknown last');
  lib.sort = {key: 'progress', descending: false};
  ctx.renderRomLibrary();
  list = el('rlList').innerHTML;
  assert.ok(list.indexOf('x.z64') < list.indexOf('z.z64') && list.indexOf('z.z64') < list.indexOf('y.z64'), 'lowest first, unknown still last');

  // Ticking games: the import waits for the ownership box, then imports them all in one job.
  ctx.openRomLibrary();
  await tick();
  assert.equal(el('rlImport').textContent, 'Import selected');
  assert.equal(el('rlImport').disabled, true);
  el('rlAll').checked = true;
  el('rlAll').onchange();
  assert.equal(lib.selected.size, 3);
  assert.equal(el('rlImport').textContent, 'Import 3 games');
  assert.equal(el('rlImport').disabled, true, 'not before the games are confirmed as the user\'s own');
  const pick = el('rlList')._found['[data-rl-pick]'].find((c) => lib.games[Number(c.dataset.rlPick)].path === '/g/y.z64');
  pick.checked = false;
  pick.onchange();
  assert.equal(el('rlImport').textContent, 'Import 2 games');
  el('rlOwn').checked = true;
  el('rlOwn').onchange();
  assert.equal(el('rlImport').disabled, false);
  const imported = el('rlImport').onclick();
  assert.equal(el('rlImport').disabled, true, 'disabled before the request goes out');
  await tick();
  assert.equal(JSON.stringify(bodies.at(-1)), JSON.stringify({paths: ['/g/x.z64', '/g/z.z64'], confirmed: true}));
  assert.equal(el('rlImport').textContent, 'Stop importing');
  assert.equal(el('rlImport').disabled, false);
  // Reopened while it imports: followed again, not started again.
  batchRunning = 'b1';
  const before = followers;
  ctx.openRomLibrary();
  await tick();
  assert.equal(followers, before, 'one follower per batch');
  assert.equal(el('rlImport').textContent, 'Stop importing');
  assert.equal(bodies.filter((b) => b.paths).length, 1, 'started once');
  const listed = calls.filter((u) => u === '/api/rom-library/games').length;
  finishJob({imported: [{path: '/g/x.z64', name: 'x.z64', slug: 'x'}], failed: [{path: '/g/z.z64', name: 'z.z64', error: 'not a game'}]});
  await imported; await tick(); await tick();
  assert.match(el('rlBatchResult').innerHTML, /Imported 1 of 2 games/);
  assert.match(el('rlBatchResult').innerHTML, /z.z64<\/b>: not a game/);
  assert.match(el('rlBatchResult').innerHTML, /href="#\/p\/x"/);
  assert.equal(lib.selected.size, 0);
  assert.ok(calls.includes('loadNav'), 'the sidebar shows the new projects');
  assert.equal(calls.filter((u) => u === '/api/rom-library/games').length, listed + 1, 'listed again without the imported games');
})().catch((error) => { console.error(error); process.exitCode = 1; });
