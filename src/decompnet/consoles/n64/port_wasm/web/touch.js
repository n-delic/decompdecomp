/* The browser, iOS and future WebView touchscreen ports share this controller. Track fingers separately so holding a
   direction and multiple buttons works, and releasing one finger never releases another. Pointer capture also catches
   cancelled drags. When a custom layout (`touch.json`, from the Porting tab's Touch controls editor) is applied, it
   replaces the fallback controls with positioned images, button mappings, sticks/d-pads and pressed/unpressed opacity. */
export function touchController(root) {
  const buttons = new Map();
  let stickPointer = null, x = 0, y = 0;
  let customLayout = null, gamepadActive = false;
  let customControls = [];

  const fallbackStick = root.querySelector("[data-stick]");
  const fallbackDot = fallbackStick ? fallbackStick.querySelector("span") : null;

  function resetFallbackStick() {
    stickPointer = null; x = y = 0;
    if (fallbackDot) fallbackDot.style.transform = "translate(0px, 0px)";
  }

  function updatePadVisibility() {
    if (!root.classList) return;
    const hide = !!(customLayout && customLayout.hide_with_gamepad && gamepadActive);
    root.classList.toggle("touch-pad-hidden", hide);
  }

  function setGamepadActive(active) {
    const next = !!active;
    if (gamepadActive === next) return;
    gamepadActive = next;
    updatePadVisibility();
  }

  function clear() {
    buttons.clear();
    resetFallbackStick();
    for (const c of customControls) c.reset();
  }

  if (fallbackStick) {
    function move(event) {
      if (event.pointerId !== stickPointer) return;
      const rect = fallbackStick.getBoundingClientRect(), radius = Math.max(1, rect.width / 2 - 20);
      let dx = (event.clientX - rect.left - rect.width / 2) / radius;
      let dy = (event.clientY - rect.top - rect.height / 2) / radius;
      const length = Math.hypot(dx, dy);
      if (length > 1) { dx /= length; dy /= length; }
      x = Math.round(dx * 80); y = Math.round(-dy * 80);
      if (fallbackDot) fallbackDot.style.transform = `translate(${dx * radius}px, ${dy * radius}px)`;
    }
    fallbackStick.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      setGamepadActive(false);
      if (stickPointer !== null) return;
      stickPointer = event.pointerId;
      fallbackStick.setPointerCapture(event.pointerId);
      move(event);
    });
    fallbackStick.addEventListener("pointermove", move);
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      fallbackStick.addEventListener(type, (event) => { if (event.pointerId === stickPointer) resetFallbackStick(); });
    }
  }

  for (const button of root.querySelectorAll("[data-button]")) {
    button.addEventListener("pointerdown", (event) => {
      event.preventDefault();
      setGamepadActive(false);
      buttons.set(event.pointerId, Number(button.dataset.button));
      button.setPointerCapture(event.pointerId);
    });
    for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
      button.addEventListener(type, (event) => buttons.delete(event.pointerId));
    }
  }

  function apply(layout) {
    if (!layout || !Array.isArray(layout.controls)) return;
    clear();
    customLayout = layout;
    customControls = [];
    const docEl = document.documentElement;
    if (!layout.enabled) {
      root.hidden = true;
      if (docEl && docEl.classList) docEl.classList.remove("has-custom-touch");
      return;
    }
    root.hidden = false;
    if (root.classList) root.classList.add("touch-custom");
    if (docEl && docEl.classList) docEl.classList.add("has-custom-touch");
    if (typeof root.replaceChildren === "function") root.replaceChildren();
    else root.innerHTML = "";

    for (const cfg of layout.controls) {
      const el = document.createElement("div");
      el.className = "touch-item";
      el.dataset.kind = cfg.kind || "button";
      const idle = (cfg.opacity ?? 45) / 100;
      const pressed = (cfg.opacity_pressed ?? 85) / 100;
      Object.assign(el.style, {
        left: `${(cfg.x ?? 0.5) * 100}%`,
        top: `${(cfg.y ?? 0.5) * 100}%`,
        height: `${(cfg.h ?? 0.15) * 100}%`,
        aspectRatio: `${cfg.w ?? 0.15} / ${cfg.h ?? 0.15}`,
        opacity: String(idle),
      });
      if (cfg.label) el.setAttribute("aria-label", cfg.label);
      const src = cfg.image_png || cfg.image;
      if (src) {
        const img = document.createElement("img");
        img.src = src;
        img.alt = cfg.label || cfg.kind || "";
        img.draggable = false;
        el.append(img);
      }

      if (cfg.kind === "stick") {
        const knob = document.createElement("span");
        knob.className = "touch-knob";
        el.append(knob);
        const state = { pointer: null, x: 0, y: 0, mask: 0,
          reset() {
            this.pointer = null; this.x = 0; this.y = 0;
            knob.style.transform = "translate(0px, 0px)";
            el.style.opacity = String(idle);
          } };
        const update = (event) => {
          if (event.pointerId !== state.pointer) return;
          const rect = el.getBoundingClientRect();
          const rx = Math.max(1, rect.width / 2), ry = Math.max(1, rect.height / 2);
          let dx = (event.clientX - rect.left - rx) / rx;
          let dy = (event.clientY - rect.top - ry) / ry;
          const len = Math.hypot(dx, dy);
          if (len > 1) { dx /= len; dy /= len; }
          state.x = Math.round(dx * 80) || 0; state.y = Math.round(-dy * 80) || 0;
          knob.style.transform = `translate(${dx * rx * 0.6}px, ${dy * ry * 0.6}px)`;
        };
        el.addEventListener("pointerdown", (event) => {
          event.preventDefault();
          setGamepadActive(false);
          if (state.pointer !== null) return;
          state.pointer = event.pointerId;
          el.style.opacity = String(pressed);
          el.setPointerCapture(event.pointerId);
          update(event);
        });
        el.addEventListener("pointermove", update);
        for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
          el.addEventListener(type, (event) => { if (event.pointerId === state.pointer) state.reset(); });
        }
        customControls.push(state);
      } else if (cfg.kind === "dpad") {
        const state = { pointer: null, x: 0, y: 0, mask: 0,
          reset() {
            this.pointer = null; this.x = 0; this.y = 0; this.mask = 0;
            el.style.opacity = String(idle);
          } };
        const update = (event) => {
          if (event.pointerId !== state.pointer) return;
          const rect = el.getBoundingClientRect();
          const rx = Math.max(1, rect.width / 2), ry = Math.max(1, rect.height / 2);
          const dx = (event.clientX - rect.left - rx) / rx;
          const dy = (event.clientY - rect.top - ry) / ry;
          const ax = dx > 0.35 ? 1 : dx < -0.35 ? -1 : 0;
          const ay = dy > 0.35 ? 1 : dy < -0.35 ? -1 : 0;
          if (cfg.output === "stick") {
            state.mask = 0; state.x = (ax * 80) || 0; state.y = (-ay * 80) || 0;
          } else {
            state.x = 0; state.y = 0;
            state.mask = (ay < 0 ? 0x0800 : 0) | (ay > 0 ? 0x0400 : 0) | (ax < 0 ? 0x0200 : 0) | (ax > 0 ? 0x0100 : 0);
          }
        };
        el.addEventListener("pointerdown", (event) => {
          event.preventDefault();
          setGamepadActive(false);
          if (state.pointer !== null) return;
          state.pointer = event.pointerId;
          el.style.opacity = String(pressed);
          el.setPointerCapture(event.pointerId);
          update(event);
        });
        el.addEventListener("pointermove", update);
        for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
          el.addEventListener(type, (event) => { if (event.pointerId === state.pointer) state.reset(); });
        }
        customControls.push(state);
      } else {
        const mask = Number(cfg.mask) || 0;
        const held = new Set();
        const state = { x: 0, y: 0,
          get mask() { return held.size ? mask : 0; },
          reset() { held.clear(); el.style.opacity = String(idle); } };
        el.addEventListener("pointerdown", (event) => {
          event.preventDefault();
          setGamepadActive(false);
          held.add(event.pointerId);
          el.style.opacity = String(pressed);
          el.setPointerCapture(event.pointerId);
        });
        for (const type of ["pointerup", "pointercancel", "lostpointercapture"]) {
          el.addEventListener(type, (event) => {
            held.delete(event.pointerId);
            if (!held.size) el.style.opacity = String(idle);
          });
        }
        customControls.push(state);
      }
      root.append(el);
    }
    updatePadVisibility();
  }

  addEventListener("blur", clear);
  addEventListener("resize", clear);
  document.addEventListener("visibilitychange", () => { if (document.hidden) clear(); });

  return {
    apply,
    setGamepadActive,
    read() {
      let mask = 0, outX = x, outY = y;
      for (const value of buttons.values()) mask |= value;
      for (const c of customControls) {
        mask |= c.mask;
        if (c.x || c.y) { outX = c.x; outY = c.y; }
      }
      return { buttons: mask, x: outX, y: outY };
    },
  };
}
