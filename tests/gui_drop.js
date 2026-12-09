// A game too big to copy through the window is read where it is (#154): dropping a 792 MB disc image used to send it
// through WebView2, whose browser process died and took the app with it. A PC game's debug files ride the same copy,
// so they count towards the limit too. Only the app's own Windows window is WebView2: other windows and browsers copy.
"use strict";
const assert = require("node:assert/strict");
const fs = require("node:fs");
const path = require("node:path");
const vm = require("node:vm");

const asked = [], toasts = [], resets = [];
let loaded = 0, head = null;
const ctx = {
  chrome: { webview: {} },  // the app's own Windows window (WebView2)
  $: (id) => ({ hidden: false, value: "", textContent: "", checked: false, addEventListener() {} }),
  S: {},
  askPath(why) { asked.push(why); },
  resetDrop() { resets.push(1); },
  toast(text, kind) { toasts.push([text, kind]); },
  esc: (text) => text,
  MB: (bytes) => `${Math.round(bytes / 1e6)} MB`,
  loadState: async () => { loaded++; },
  identifyXboxDisc: async () => null,
  identifyHead: () => head,
  notSupported: (_head, file) => (/\.7z$/.test(file.name) ? "That's an archive: unpack it first" : null),
  parseRom: () => { throw new Error("not a ROM"); },
  NOT_A_GAME: "not a game",
  // what a picked game's facts need, past the copy check
  TRY_AND_TELL: "", hex8: String, platformName: () => "", platformStatus: () => null, consoleOf: () => null,
  setupCompilers() {}, updateAnalyse() {},
};
vm.createContext(ctx);
const source = fs.readFileSync(path.join(__dirname, "../src/decompnet/app/static/js/home.js"), "utf8");
vm.runInContext(source.slice(source.indexOf("const COPY_LIMIT"), source.indexOf("function setupCompilers")), ctx);

const file = (size, name) => ({ size, name, arrayBuffer: async () => new ArrayBuffer(16),
  slice: () => ({ arrayBuffer: async () => new ArrayBuffer(16) }) });
const MB = 1024 * 1024;

async function main() {
  // a disc image bigger than the copy limit: the path dialog, and nothing read from the file
  await ctx.pickFile(file(792788992, "big-game.iso"));
  assert.equal(asked.length, 1, "the user is asked for a path instead of the file being copied in");
  assert.match(asked[0], /big-game\.iso comes to 793 MB/);
  assert.match(asked[0], /too big to copy through this window/);
  assert.match(asked[0], /copying nothing/);
  assert.equal(resets.length, 1, "the picked file is cleared");
  assert.equal(loaded, 0, "nothing of the game is read: it isn't the window's to copy");

  // a big archive isn't a game: it hears what it is, not "give its path"
  await ctx.pickFile(file(792788992, "big-game.7z"));
  assert.equal(asked.length, 1, "an archive isn't sent to the path dialog");
  assert.deepEqual(toasts.pop(), ["That's an archive: unpack it first", "err"]);

  // a small program whose debug files make the copy big: the same dialog, before anything is picked
  head = { platform: "win32", title: "Big Game", order: "Windows program (.exe)" };
  await ctx.pickFile(file(2 * MB, "game.exe"), [file(200 * MB, "game.pdb")]);
  assert.equal(asked.length, 2, "the debug files are part of the copy, and it is too big");
  assert.match(asked[1], /with the files sent beside it/);
  assert.equal(ctx.picked, undefined, "nothing was picked: the path dialog is the way in");

  // files that aren't sent (only .pdb and .map are, for a PC game) don't count towards the copy
  await ctx.pickFile(file(2 * MB, "game.exe"), [file(200 * MB, "game.dat")]);
  assert.equal(asked.length, 2, "a file that isn't sent isn't part of the copy");
  assert.equal(ctx.picked?.name, "game.exe", "the program is picked, without the file it doesn't send");

  // a ROM small enough to copy in still is: it goes on to be identified
  head = null;
  const identified = loaded;
  await ctx.pickFile(file(4 * MB, "small.n64"));
  assert.equal(asked.length, 2, "a small game isn't sent to the path dialog");
  assert.equal(loaded, identified + 1, "it is identified as before");
  assert.deepEqual(toasts, [["not a game", "err"]]);

  // the macOS and Linux windows, and `decomp serve`'s browsers, aren't WebView2: a big disc image is copied as before
  delete ctx.chrome;
  head = { platform: "ps2", title: "Big Game", order: "disc image" };
  await ctx.pickFile(file(792788992, "big-game.iso"));
  assert.equal(asked.length, 2, "only WebView2 sends a big game to the path dialog");
  assert.equal(ctx.picked?.name, "big-game.iso", "the disc image is picked, to be copied in");
  console.log("gui_drop: ok");
}
main().catch((e) => { console.error(e); process.exit(1); });
