'use strict';
// The GUI's largest scripts are split into files that index.html loads one after another. A test whose code under
// test spans more than one of them reads the whole family, in load order, as the page runs it.
const fs = require('node:fs'), path = require('node:path');
const FAMILIES = {
  steering: ['steering', 'project-export', 'project-settings', 'compiler-panel', 'deep-sweep', 'project-jobs'],
  project: ['project', 'rooms', 'public-decomps', 'coverage-scan'],
  port: ['port', 'port-checks', 'port-capture', 'port-play', 'port-devtools'],
};
const read = name => fs.readFileSync(path.join(__dirname, '../src/decompnet/app/static/js', `${name}.js`), 'utf8');
exports.FAMILIES = FAMILIES;
exports.family = name => FAMILIES[name].map(read).join('\n');
