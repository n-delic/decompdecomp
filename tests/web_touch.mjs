/* Real controller logic with a small pointer-event surface: no ROM, browser or game tools needed. */
import assert from "node:assert/strict";
import fs from "node:fs";
import vm from "node:vm";

function element(dataset = {}) {
  return { dataset, style: {}, listeners: {},
    addEventListener(type, fn) { this.listeners[type] = fn; },
    setPointerCapture(id) { this.captured = id; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 120, height: 120 }; },
    fire(type, id, x = 60, y = 60) {
      this.listeners[type]({ pointerId: id, clientX: x, clientY: y, preventDefault() {} });
    } };
}
const a = element({ button: "32768" }), b = element({ button: "16384" }), stick = element(), dot = element();
stick.querySelector = () => dot;
const root = { querySelector: () => stick, querySelectorAll: () => [a, b] }, events = {}, document = element();
const context = vm.createContext({ document, Map, Math, Number,
  addEventListener(type, fn) { events[type] = fn; } });
const source = fs.readFileSync(new URL("../src/decompnet/consoles/n64/port_wasm/web/touch.js", import.meta.url), "utf8");
vm.runInContext(source.replace("export function", "function"), context);
const controller = context.touchController(root);
stick.fire("pointerdown", 1, 100, 20);
a.fire("pointerdown", 2); b.fire("pointerdown", 3);
assert.equal(controller.read().buttons, 0xc000);
assert.equal(controller.read().x, 57); assert.equal(controller.read().y, 57);
assert.equal(stick.captured, 1);
// A second finger on the stick cannot steal it.
stick.fire("pointerdown", 9, 0, 0); stick.fire("pointerup", 9);
assert.equal(controller.read().x, 57);
a.fire("pointerup", 2);
assert.equal(controller.read().buttons, 0x4000); assert.equal(controller.read().x, 57);
b.fire("pointercancel", 3); stick.fire("lostpointercapture", 1);
assert.equal(controller.read().buttons | controller.read().x | controller.read().y, 0);
// Two fingers on the same button: releasing one keeps the other held.
a.fire("pointerdown", 4); a.fire("pointerdown", 5); a.fire("lostpointercapture", 4);
assert.equal(controller.read().buttons, 0x8000);
events.blur(); assert.equal(controller.read().buttons, 0);
stick.fire("pointerdown", 6, 100, 60); a.fire("pointerdown", 7);
document.hidden = true; document.listeners.visibilitychange();
assert.equal(controller.read().buttons | controller.read().x | controller.read().y, 0);
stick.fire("pointerdown", 8, 60, 20); events.resize(); assert.equal(controller.read().y, 0);

// Custom layout (touch.json, shared by web, iOS and future WebView touchscreen exports).
function makeNode(tag = "div") {
  const classes = new Set();
  const node = {
    tag, dataset: {}, style: {}, attrs: {}, children: [], listeners: {},
    classList: {
      add(c) { classes.add(c); },
      remove(c) { classes.delete(c); },
      toggle(c, on) { if (on) classes.add(c); else classes.delete(c); },
      contains(c) { return classes.has(c); },
    },
    setAttribute(k, v) { this.attrs[k] = v; },
    append(...items) { this.children.push(...items); },
    replaceChildren(...items) { this.children = [...items]; },
    addEventListener(type, fn) { this.listeners[type] = fn; },
    setPointerCapture(id) { this.captured = id; },
    getBoundingClientRect() { return { left: 0, top: 0, width: 100, height: 100 }; },
    fire(type, id, x = 50, y = 50) {
      this.listeners[type]({ pointerId: id, clientX: x, clientY: y, preventDefault() {} });
    },
  };
  return node;
}
const customRoot = makeNode("div");
customRoot.querySelector = () => null;
customRoot.querySelectorAll = () => [];
const doc2 = makeNode("document");
doc2.documentElement = makeNode("html");
doc2.createElement = (tag) => makeNode(tag);
const events2 = {};
const ctx2 = vm.createContext({
  document: doc2, Map, Set, Math, Number, String, Object, Array,
  addEventListener(type, fn) { events2[type] = fn; },
});
vm.runInContext(source.replace("export function", "function"), ctx2);
const custom = ctx2.touchController(customRoot);
custom.apply({
  enabled: true,
  hide_with_gamepad: true,
  controls: [
    { kind: "button", label: "GAS", x: 0.9, y: 0.7, w: 0.12, h: 0.3, mask: 0x8000,
      image_png: "data:image/png;base64,AA==", opacity: 20, opacity_pressed: 90 },
    { kind: "stick", label: "", x: 0.15, y: 0.7, w: 0.3, h: 0.3, opacity: 40, opacity_pressed: 80 },
    { kind: "dpad", output: "dpad", x: 0.3, y: 0.3, w: 0.25, h: 0.25, opacity: 45, opacity_pressed: 85 },
    { kind: "dpad", output: "stick", x: 0.5, y: 0.3, w: 0.25, h: 0.25, opacity: 45, opacity_pressed: 85 },
  ],
});
assert.equal(customRoot.hidden, false);
assert.equal(customRoot.classList.contains("touch-custom"), true);
assert.equal(customRoot.children.length, 4);
const [pedal, cStick, dpad, dpadStick] = customRoot.children;
assert.equal(pedal.style.opacity, "0.2");
assert.equal(pedal.children[0].tag, "img");
assert.equal(pedal.children[0].src, "data:image/png;base64,AA==");
// Hold pedal + push stick simultaneously.
pedal.fire("pointerdown", 10);
assert.equal(pedal.style.opacity, "0.9");
cStick.fire("pointerdown", 11, 100, 50);
assert.equal(cStick.style.opacity, "0.8");
assert.deepEqual({ ...custom.read() }, { buttons: 0x8000, x: 80, y: 0 });
// Gamepad hides controls when hide_with_gamepad is true; touching brings them back.
custom.setGamepadActive(true);
assert.equal(customRoot.classList.contains("touch-pad-hidden"), true);
dpad.fire("pointerdown", 12, 50, 5); // up
assert.equal(customRoot.classList.contains("touch-pad-hidden"), false);
assert.equal(custom.read().buttons, 0x8800);
dpad.fire("pointerup", 12);
cStick.fire("pointerup", 11);
assert.equal(cStick.style.opacity, "0.4");
// D-pad acting as stick pushes full direction.
dpadStick.fire("pointerdown", 13, 5, 50); // left
assert.equal(custom.read().x, -80);
dpadStick.fire("pointerup", 13);
pedal.fire("pointerup", 10);
assert.equal(pedal.style.opacity, "0.2");
assert.deepEqual({ ...custom.read() }, { buttons: 0, x: 0, y: 0 });
// Disabled layout hides root.
custom.apply({ enabled: false, hide_with_gamepad: false, controls: [] });
assert.equal(customRoot.hidden, true);
console.log("Touch input: simultaneous buttons, analog diagonals, cancellation, custom layouts and background reset passed");
