/* The N64 browser build's page (port/wasm/web.py): the player's ROM, the frames on a canvas, the sound through Web
   Audio and the keyboard or a gamepad as the first controller, as the native build's live view (live.c) does. */
import { start, supported } from "./runtime.js";
import { GpuRenderer, gpuSupported } from "./gl.js";
import { touchController } from "./touch.js";
import { menuModel, mountMenu } from "./settings.js";
import { pack, portAssigner, readPad, rumbler } from "./pads.js";
import { blender } from "./pacing.js";
import { splashPlan, showSplash } from "./splash.js";

const $ = (id) => document.getElementById(id);
const status = (text) => { $("status").textContent = text; };
const fail = (error) => { $("error").textContent = String(error && error.message || error); console.error(error); };

/* ---------------------------------------------------------------- the ROM, kept by the browser for next time */
const STORE = "decompdecomp-n64";
function db() {
  return new Promise((ok, no) => {
    const open = indexedDB.open(STORE, 1);
    open.onupgradeneeded = () => open.result.createObjectStore("files");
    open.onsuccess = () => ok(open.result);
    open.onerror = () => no(open.error);
  });
}
async function kept(name, value) {
  try {
    const d = await db();
    return await new Promise((ok, no) => {
      const t = d.transaction("files", value === undefined ? "readonly" : "readwrite").objectStore("files");
      const r = value === undefined ? t.get(name) : t.put(value, name);
      r.onsuccess = () => ok(r.result);
      r.onerror = () => no(r.error);
    });
  } catch { return undefined; }
}
/* A ROM as the console reads it: big-endian (.z64). A byte-swapped .v64 or a little-endian .n64 is put right. */
function asZ64(bytes) {
  const head = bytes[0];
  if (head === 0x37) for (let i = 0; i + 1 < bytes.length; i += 2) { const t = bytes[i]; bytes[i] = bytes[i + 1]; bytes[i + 1] = t; }
  else if (head === 0x40) for (let i = 0; i + 3 < bytes.length; i += 4) {
    const a = bytes[i], b = bytes[i + 1]; bytes[i] = bytes[i + 3]; bytes[i + 1] = bytes[i + 2]; bytes[i + 2] = b; bytes[i + 3] = a;
  }
  if (bytes[0] !== 0x80) throw new Error("That file isn't an N64 ROM.");
  return bytes;
}

/* ---------------------------------------------------------------- the controller */
const KEYS = { ArrowUp: 0x0800, ArrowDown: 0x0400, ArrowLeft: 0x0200, ArrowRight: 0x0100, KeyX: 0x8000, KeyZ: 0x4000,
  KeyC: 0x4000, Enter: 0x1000, Space: 0x2000, KeyQ: 0x0020, KeyW: 0x0010, KeyI: 0x0008, KeyK: 0x0004, KeyJ: 0x0002,
  KeyL: 0x0001 };
const down = new Set();
let menu = null; // the settings menu, made below (it needs the page's controls)
let inspector = null; // the debug inspector (inspector.js), when this build carries it and the game runs
const touch = touchController($("touch"));
// Keep controls available after rotation and when a touch device also has a mouse or trackpad.
if (navigator.maxTouchPoints > 0) document.documentElement.classList.add("touch-device");
fetch("touch.json").then((r) => (r.ok ? r.json() : null)).then((l) => { if (l) touch.apply(l); }).catch(() => {});
const typing = (e) => /^(INPUT|SELECT|TEXTAREA)$/.test(e.target.tagName); // the inspector's boxes take the keys they're given
addEventListener("keydown", (e) => { if (e.code in KEYS && !$("play").hidden && !(menu && menu.model.open) && !(inspector && inspector.open) && !typing(e)) { e.preventDefault(); down.add(e.code); } });
addEventListener("keyup", (e) => { if (e.code in KEYS) { e.preventDefault(); down.delete(e.code); } });
addEventListener("blur", () => down.clear());
/* Gamepads are the console's controllers, one to a port in the order they were plugged in (pads.js); the first also answers
   to the keyboard and touch controls. The Controls rows of the settings menu choose how many ports, the Rumble Pak and
   which gamepad button presses which console button. */
const assignPorts = portAssigner(), shaker = rumbler();
let portPads = [null, null, null, null]; // the gamepad on each port, as navigator.getGamepads() lists them
const menuChoice = (key, fallback) => (menu ? menu.model.get(key) : fallback);
const padChoices = () => Object.fromEntries(["pad_a", "pad_b", "pad_z", "pad_l", "pad_r", "pad_start"].map((k) => [k, menuChoice(k, "DEFAULT")]));
function refreshPads() {
  const list = navigator.getGamepads ? [...navigator.getGamepads()] : [];
  portPads = assignPorts(list, Number(menuChoice("players", "4")));
  return list;
}
const portPad = (port) => { const i = portPads[port]; return i === null || i === undefined ? null : navigator.getGamepads()[i] || null; };
function input() {
  const pads = refreshPads();
  if (menu) menu.ui.pads(pads);
  if (menu && menu.model.open) return 0; // the menu has the keys: the game gets none
  if (inspector && inspector.open) return 0; // so does the inspector
  const fingers = touch.read();
  let b = fingers.buttons;
  for (const k of down) b |= KEYS[k];
  let x = fingers.x || (down.has("ArrowRight") ? 80 : 0) - (down.has("ArrowLeft") ? 80 : 0);
  let y = fingers.y || (down.has("ArrowUp") ? 80 : 0) - (down.has("ArrowDown") ? 80 : 0);
  const gp = portPad(0);
  if (gp) {
    const p = readPad(gp, padChoices());
    b |= p.buttons;
    if (p.x) x = p.x;
    if (p.y) y = p.y;
    if (p.used) touch.setGamepadActive(true);
  }
  return ((b & 0xffff) << 16 | (x & 0xff) << 8 | (y & 0xff)) >>> 0;
}
/* the controllers after the first, for the host (web/live.c, runtime.js): plugged in with a gamepad, held buttons, and the
   Rumble Pak (a gamepad that can vibrate, when the player chose it) */
const padPlugged = (port) => { refreshPads(); return port > 0 && portPads[port] !== null; };
const padInput = (port) => {
  const gp = portPad(port);
  return !gp || (menu && menu.model.open) ? 0 : pack(readPad(gp, padChoices()));
};
const padPak = (port) => menuChoice("rumble", "ON") === "ON" && shaker.can(portPad(port));
const padRumble = (port, on) => shaker.set(port, portPad(port), on);

/* ---------------------------------------------------------------- frames and sound */
/* The renderer: software (render.c draws every pixel, as the console does) or WebGL (gl.js draws them on the GPU,
   at a chosen resolution). The choice is kept for next time, and can change while the game plays: the canvas is
   made again for the other kind of drawing. ?renderer=webgl or ?renderer=software chooses for one visit. */
const VIDEO = `${STORE}-video`;
/* The project's port options (options.json, port/wasm/options.py), when the export carries them: what a player who has
   chosen nothing starts with. With none (Play from the Porting tab) the page is as it always was. */
const options = await fetch("options.json").then((r) => (r.ok ? r.json() : null)).catch(() => null);
const video = (() => {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(VIDEO) || "{}"); } catch {}
  const asked = new URLSearchParams(location.search).get("renderer");
  const fps60 = options ? options.fps60 === "ON" : true; // "60 fps": in-between pictures at the screen's rate
  const renderer = [asked, saved.renderer].find((r) => r === "software" || r === "webgl") || (options && fps60 ? "webgl" : "software");
  const asked_scale = options && /^[1-4]X$/.test(options.scale) ? Number(options.scale[0]) : 2; // the project's resolution
  return { renderer, scale: [1, 2, 3, 4].includes(Number(saved.scale)) ? Number(saved.scale) : asked_scale,
    smooth: "smooth" in saved ? saved.smooth !== false : fps60 };
})();
let g = null, gpu = null;
/* In-between pictures for the software renderer: the last two frames blended at each display refresh (pacing.js). The
   WebGL renderer moves each vertex between two frames instead (gl.js). */
const mix = blender((w, h) => Object.assign(document.createElement("canvas"), { width: w, height: h }));
let mixing = 0, mixFrames = 0;
function mixLoop() {
  if (!mixing) return;
  const canvas = $("screen");
  if (canvas.width && mix.size() === `${canvas.width}x${canvas.height}` && mix.draw(g, performance.now())) counted();
  requestAnimationFrame(mixLoop);
}
/* Frames a second: shown on the screen and, with in-between frames, how many of them the game drew. */
let shown = 0, since = performance.now(), gameSince = 0;
function counted() {
  shown++;
  const now = performance.now();
  if (now - since < 1000) return;
  const rate = (n) => Math.round(n * 1000 / (now - since));
  let text = `${rate(shown)} frames a second`;
  if (gpu && video.smooth || !gpu && mixing) {
    const game = gpu ? gpu.stats.gpuFrames + gpu.stats.rdramFrames : mixFrames;
    text += ` (${rate(game - gameSince)} from the game)`;
    gameSince = game;
  }
  $("rate").textContent = text;
  shown = 0; since = now;
}
function useRenderer(renderer, scale, smooth) {
  const old = $("screen"), canvas = old.cloneNode(false);
  old.replaceWith(canvas);
  if (gpu) gpu.dispose();
  g = gpu = null;
  gameSince = 0;
  $("video-note").textContent = "";
  if (renderer === "webgl") {
    try {
      if (!gpuSupported()) throw new Error("This browser has no WebGL 2");
      gpu = new GpuRenderer(canvas, scale, smooth);
      gpu.onShow = counted;
      if (menu) gpu.setTextureFilter(menu.model.get("texfilter"));
      globalThis.n64Gpu = gpu; // its stats, for the console (frames drawn on the GPU, from RDRAM)
    } catch (error) {
      $("video-note").textContent = `${error.message || error}: drawing in software instead.`;
      renderer = "software";
    }
  }
  if (!gpu) g = canvas.getContext("2d");
  mixing = 0; mix.reset();
  if (!gpu && smooth && options) { // an export that carries the options blends; Play keeps its software renderer as it was
    mixing = 1;
    requestAnimationFrame(mixLoop);
  }
  canvas.style.imageRendering = gpu ? "auto" : "";
  video.renderer = renderer;
  video.scale = scale;
  video.smooth = smooth;
  $("renderer").value = renderer;
  $("scale").value = String(scale);
  $("smooth").checked = smooth;
  $("scale-choice").hidden = renderer !== "webgl";
  if (menu) { menu.ui.sync("fps60", smooth ? "ON" : "OFF"); menu.ui.sync("scale", scale + "X"); }
  try { localStorage.setItem(VIDEO, JSON.stringify(video)); } catch {}
  if (menu) menu.applyScaling();
}
$("renderer").onchange = (e) => useRenderer(e.target.value, video.scale, video.smooth);
$("scale").onchange = (e) => useRenderer(video.renderer, Number(e.target.value), video.smooth);
$("smooth").onchange = (e) => useRenderer(video.renderer, video.scale, e.target.checked);
useRenderer(video.renderer, video.scale, video.smooth);
function frame(rgb, w, h) {
  if (gpu) { gpu.showRGB(rgb, w, h); return; } // a frame from RDRAM (one the CPU wrote), on the GPU's canvas
  const canvas = $("screen");
  if (canvas.width !== w || canvas.height !== h) { canvas.width = w; canvas.height = h; }
  if (mixing) { mix.push(rgb, w, h, performance.now()); mixFrames++; return; } // drawn at the display's refresh (mixLoop)
  const image = g.createImageData(w, h), p = image.data;
  for (let i = 0, j = 0; i < w * h; i++, j += 3) { p[i * 4] = rgb[j]; p[i * 4 + 1] = rgb[j + 1]; p[i * 4 + 2] = rgb[j + 2]; p[i * 4 + 3] = 255; }
  g.putImageData(image, 0, 0);
  counted();
}
let audio = null, next = 0;
$("sound").onclick = (e) => {
  if (audio) return;
  audio = new AudioContext();
  const gain = audio.createGain();
  gain.connect(audio.destination);
  menu.attachGain(gain);
  e.target.textContent = "Sound playing";
};
function sound(lr, frames, hz) {
  if (!audio || !frames) return;
  const buf = audio.createBuffer(2, frames, hz), L = buf.getChannelData(0), R = buf.getChannelData(1);
  for (let i = 0; i < frames; i++) { L[i] = lr[i * 2] / 32768; R[i] = lr[i * 2 + 1] / 32768; }
  const src = audio.createBufferSource();
  src.buffer = buf;
  src.connect(menu.gain());
  if (next < audio.currentTime + 0.02 || next > audio.currentTime + 0.5) next = audio.currentTime + 0.08;
  src.start(next);
  next += frames / hz;
}
$("full").onclick = () => menu.apply("fullscreen", document.fullscreenElement === $("play") ? "OFF" : "ON");
$("settings").onclick = () => menu.ui.toggle();

/* ---------------------------------------------------------------- the settings menu (settings.js: the window build's rows) */
const SETTINGS = `${STORE}-settings`;
menu = (() => {
  let saved = {};
  try { saved = JSON.parse(localStorage.getItem(SETTINGS) || "{}"); } catch {}
  // what a row starts as with nothing kept: the project's port options (options.json), and the page's own video choices
  const model = menuModel(saved, { ...(options || {}), fps60: video.smooth ? "ON" : "OFF", scale: video.scale + "X" });
  let gain = null, touched = Object.keys(saved).includes("smooth");
  const applyScaling = () => { // untouched, each renderer keeps its own look (software: sharp pixels; WebGL: smooth)
    if (touched) $("screen").style.imageRendering = model.get("smooth") === "SMOOTH" ? "auto" : "pixelated";
  };
  const api = {
    model, gain: () => gain,
    applyScaling,
    volume() { return Number(model.get("volume")) / 100; },
    apply(key, text, initial) {
      if (key === "smooth") { if (!initial) touched = true; applyScaling(); }
      else if (key === "aspect") $("play").dataset.aspect = text; // the page's CSS lays the canvas out (index.html)
      else if (key === "texfilter") { if (gpu) gpu.setTextureFilter(text); }
      else if (key === "scale") { if (!initial && Number(text[0]) !== video.scale) useRenderer(video.renderer, Number(text[0]), video.smooth); }
      else if (key === "fps60") { if (!initial && (text === "ON") !== video.smooth) useRenderer(video.renderer, video.scale, text === "ON"); }
      else if (key === "fps") $("rate").hidden = text !== "ON";
      else if (key === "rumble" && text === "OFF") shaker.stopAll(); // (the game finds no pak next time it asks)
      else if (key === "volume" && gain) gain.gain.value = Number(text) / 100;
      else if (key === "fullscreen" && !initial) {
        const full = document.fullscreenElement === $("play");
        if (text === "ON" && !full) $("play").requestFullscreen?.().catch(() => api.ui.sync("fullscreen", "OFF"));
        if (text === "OFF" && full) document.exitFullscreen();
      }
    },
    attachGain(node) { gain = node; gain.gain.value = api.volume(); },
  };
  api.ui = mountMenu($("play"), model, {
    apply: api.apply,
    remember: (record) => { try { localStorage.setItem(SETTINGS, JSON.stringify(record)); } catch {} },
    toggled: (open) => { if (open) down.clear(); },
  });
  // the browser's own Escape or the page's Full screen button: the row follows what is really so
  addEventListener("fullscreenchange", () => api.ui.sync("fullscreen", document.fullscreenElement === $("play") ? "ON" : "OFF"));
  return api;
})();

/* ---------------------------------------------------------------- the game's save (its EEPROM), per ROM */
let saveKey = "";
const eepromLoad = () => {
  try {
    const text = localStorage.getItem(saveKey);
    return text ? Uint8Array.from(atob(text), (c) => c.charCodeAt(0)) : null;
  } catch { return null; }
};
const eepromSave = (bytes) => { try { localStorage.setItem(saveKey, btoa(String.fromCharCode(...bytes))); } catch {} };
const sramLoad = () => {
  try {
    const text = localStorage.getItem(saveKey + "-sram");
    return text ? Uint8Array.from(atob(text), (c) => c.charCodeAt(0)) : null;
  } catch { return null; }
};
const sramSave = (bytes) => { try { localStorage.setItem(saveKey + "-sram", btoa(String.fromCharCode(...bytes))); } catch {} };

/* ---------------------------------------------------------------- the debug inspector (F3 or the backquote) */
/* An export made for release has no inspector.js: the import fails and the page is as it was. */
async function mountDebugTools(running) {
  try {
    const { mountInspector } = await import("./inspector.js");
    const config = await fetch("inspector.json").then((r) => (r.ok ? r.json() : {})).catch(() => ({}));
    if (config.enabled === false || !running || !running.memory) return;
    const ex = running.host || {};
    inspector = mountInspector($("play"), {
      memory: running.memory,
      task: () => (ex.port_web_last_task ? ex.port_web_last_task() >>> 0 : 0),
      tasks: () => (ex.port_web_task_count ? ex.port_web_task_count() >>> 0 : 0),
    }, config, localStorage);
    inspector.onToggle = (open) => { if (open) down.clear(); };
    $("keys").textContent += " · F3: inspector";
  } catch { inspector = null; }
}

/* ---------------------------------------------------------------- start */
async function play(bytes) {
  $("error").textContent = "";
  status("Starting the game…");
  for (const b of document.querySelectorAll("#start button, #start label")) b.setAttribute("aria-disabled", "true");
  try {
    const rom = asZ64(bytes);
    saveKey = `${STORE}-save-` + Array.from(rom.subarray(0x10, 0x18), (b) => b.toString(16).padStart(2, "0")).join("");
    // ?verbose=1 says more; any PORT_ option of the host's can be given the same way (?PORT_INTERP_TRACE=1)
    const params = new URLSearchParams(location.search);
    const env = { PORT_VERBOSE: params.get("verbose") || "0" };
    for (const [k, v] of params) if (/^PORT_[A-Z_]+$/.test(k)) env[k] = v;
    // the port option "splash screen": a card before the game starts (it isn't started until the card has gone), or laid over
    // its boot logos while it runs underneath
    const splash = splashPlan(options);
    if (splash && splash.mode === "BEFORE") { status(""); await showSplash(document, window, splash).done; status("Starting the game…"); }
    const running = await start({ rom, env,
      io: { frame, audio: sound, input, padPlugged, padInput, padPak, padRumble, eepromLoad, eepromSave, sramLoad, sramSave, gpu: () => gpu, log: (line) => console.log(line),
        error: fail } });
    $("start").hidden = true;
    $("play").hidden = false;
    if (splash && splash.mode === "INSTEAD") showSplash(document, window, splash);
    await mountDebugTools(running);
  } catch (error) {
    status("");
    fail(error);
  } finally {
    for (const b of document.querySelectorAll("#start button, #start label")) b.removeAttribute("aria-disabled");
  }
}
if (!supported()) fail("This browser can't run the game: it has no WebAssembly.");
if (location.protocol === "file:") fail("Open this page from a web server, not as a file: browsers only load WebAssembly over http. For example, run `python3 -m http.server` in this folder and open http://localhost:8000/.");
$("rom").onchange = async (e) => {
  const file = e.target.files[0];
  if (!file) return;
  const bytes = new Uint8Array(await file.arrayBuffer());
  await kept("rom", bytes.slice());
  play(bytes);
};
kept("rom").then((saved) => {
  if (saved) { $("again").hidden = false; $("again").onclick = () => play(new Uint8Array(saved)); }
});
