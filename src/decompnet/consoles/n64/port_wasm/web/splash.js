/* The port's splash screen (the port option "Splash screen", port/wasm/splash.py): the card an export carries as
   splash.png, shown before the game starts or over its boot logos. No page in the plan, so it runs under node
   (tests/test_port_splash.py). */

/* What options.json asks for: null for "Original" (or no options), else {mode, ms, src}. */
export function splashPlan(options) {
  if (!options || (options.splash !== "BEFORE" && options.splash !== "INSTEAD")) return null;
  const seconds = Number(options.splash_seconds);
  return { mode: options.splash, ms: Math.min(60, Math.max(1, Number.isFinite(seconds) && seconds > 0 ? seconds : 3)) * 1000, src: "splash.png" };
}

/* The card over the whole page for plan.ms, or until a key, a click or a tap: {done} resolves when it has gone, {skip()} ends
   it now. `timers` is for tests. The element is removed when it ends, so nothing of it stays over the game. */
export function showSplash(doc, win, plan, timers = { set: setTimeout, clear: clearTimeout }) {
  const cover = doc.createElement("div");
  cover.id = "splash";
  cover.setAttribute("role", "img");
  cover.setAttribute("aria-label", "Splash screen: press any key to skip");
  cover.style.cssText = "position:fixed;inset:0;z-index:50;background:#000;display:flex;align-items:center;justify-content:center";
  const image = doc.createElement("img");
  image.src = plan.src;
  image.alt = "";
  image.style.cssText = "max-width:100%;max-height:100%;aspect-ratio:4/3;object-fit:contain;image-rendering:auto";
  cover.append(image);
  doc.body.append(cover);
  let finish, ended = false;
  const done = new Promise((resolve) => { finish = resolve; });
  const events = ["keydown", "pointerdown"];
  const skip = () => {
    if (ended) return;
    ended = true;
    timers.clear(timer);
    for (const e of events) win.removeEventListener(e, skip, true);
    cover.remove();
    finish();
  };
  for (const e of events) win.addEventListener(e, skip, true);
  const timer = timers.set(skip, plan.ms);
  return { done, skip };
}
