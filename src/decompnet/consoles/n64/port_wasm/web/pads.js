/* Gamepads as console controllers in the browser: which port each gamepad is, which console button each of its buttons
   presses, and the Rumble Pak's motor (the same rules as window/pads.h, which tests/test_port_controllers.py keeps in step).
   No page in it, so it runs under node. The Gamepad API's "standard" layout names the buttons by index; SDL's gamepads
   use the same names, so the settings rows carry the same words in both. */

/* the gamepad buttons a console button can be moved to, in the settings rows' order after "DEFAULT"; the number is the
   button's index in the standard layout (8 is Back, which opens the menu; 12 to 15 the d-pad) */
export const SOURCES = { SOUTH: 0, EAST: 1, WEST: 2, NORTH: 3, LSHOULDER: 4, RSHOULDER: 5, LTRIGGER: 6, RTRIGGER: 7, START: 9,
  LSTICK: 10, RSTICK: 11 };
const BITS = { pad_a: 0x8000, pad_b: 0x4000, pad_z: 0x2000, pad_l: 0x0020, pad_r: 0x0010, pad_start: 0x1000 };
/* the port's own layout: A on the bottom face button, B on the other three, Z on either trigger, L and R the shoulders */
const DEFAULT = { pad_a: ["SOUTH"], pad_b: ["EAST", "WEST", "NORTH"], pad_z: ["LTRIGGER", "RTRIGGER"], pad_l: ["LSHOULDER"],
  pad_r: ["RSHOULDER"], pad_start: ["START"] };

/* The console buttons (A, B, Z, L, R, Start) the held gamepad buttons press. `held`: a Set of source names; `choices`:
   {pad_a: "DEFAULT" | "SOUTH" | ...}. */
export function mapButtons(held, choices = {}) {
  let out = 0;
  for (const key of Object.keys(BITS)) {
    const chosen = choices[key];
    const sources = chosen && chosen !== "DEFAULT" && chosen in SOURCES ? [chosen] : DEFAULT[key];
    if (sources.some((s) => held.has(s))) out |= BITS[key];
  }
  return out;
}

const pressed = (b) => !!b && (b.pressed || b.value > 0.5);

/* One gamepad as a controller: {buttons, x, y}. The left stick steers, the right stick is the C buttons, the d-pad is the
   console's. `used` says it was touched at all (the page then hides its touch controls). */
export function readPad(gp, choices = {}) {
  const held = new Set();
  for (const [name, index] of Object.entries(SOURCES)) if (pressed(gp.buttons[index])) held.add(name);
  let buttons = mapButtons(held, choices);
  for (const [index, bit] of [[12, 0x0800], [13, 0x0400], [14, 0x0200], [15, 0x0100]]) if (pressed(gp.buttons[index])) buttons |= bit;
  const [ax = 0, ay = 0, cx = 0, cy = 0] = gp.axes;
  let x = Math.abs(ax) > 0.15 ? Math.round(ax * 80) : 0, y = Math.abs(ay) > 0.15 ? Math.round(-ay * 80) : 0;
  if (cx > 0.5) buttons |= 0x0001;
  if (cx < -0.5) buttons |= 0x0002;
  if (cy > 0.5) buttons |= 0x0004;
  if (cy < -0.5) buttons |= 0x0008;
  const used = buttons !== 0 || x !== 0 || y !== 0;
  return { buttons, x, y, used };
}

export const pack = (p) => ((p.buttons & 0xffff) << 16 | (p.x & 0xff) << 8 | (p.y & 0xff)) >>> 0;

/* Which gamepad is on which console port: the first free port below `players` for each one plugged in, in the order they
   came, and a port stays with its gamepad until it is unplugged (so the game's players don't swap when one leaves). */
export function portAssigner() {
  const ports = [null, null, null, null]; // the gamepad index on each port
  return function assign(list, players) {
    const alive = new Set();
    list.forEach((gp, i) => { if (gp && gp.connected !== false) alive.add(i); });
    for (let p = 0; p < 4; p++) if (ports[p] !== null && (!alive.has(ports[p]) || p >= players)) ports[p] = null;
    for (const i of alive) {
      if (ports.includes(i)) continue;
      const free = ports.findIndex((v, p) => v === null && p < players);
      if (free < 0) break;
      ports[free] = i;
    }
    return ports.slice();
  };
}

/* The Rumble Pak's motor on a gamepad: the browser stops an effect after its duration, so it is renewed while the game
   keeps it on and reset when the game turns it off. `now`/`later` default to the page's timers (a test passes its own). */
export function rumbler({ setInterval: every = globalThis.setInterval, clearInterval: stop = globalThis.clearInterval } = {}) {
  const timers = new Map();
  const shake = (gp) => gp.vibrationActuator.playEffect("dual-rumble", { startDelay: 0, duration: 1500, weakMagnitude: 0.6, strongMagnitude: 0.6 });
  return {
    can: (gp) => !!(gp && gp.vibrationActuator && (gp.vibrationActuator.playEffect || gp.vibrationActuator.pulse)),
    set(port, gp, on) {
      if (timers.has(port)) { stop(timers.get(port)); timers.delete(port); }
      if (!gp || !gp.vibrationActuator) return;
      if (on) {
        Promise.resolve(shake(gp)).catch(() => {});
        timers.set(port, every(() => { Promise.resolve(shake(gp)).catch(() => {}); }, 1200));
      } else Promise.resolve(gp.vibrationActuator.reset?.()).catch(() => {});
    },
    stopAll() { for (const t of timers.values()) stop(t); timers.clear(); },
  };
}
