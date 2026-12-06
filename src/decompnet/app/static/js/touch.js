/* Touch controls for Android, iPhone / iPad, web and future touchscreen exports (port/wasm/touch.py): a screen preview
 * where each control can be dragged, resized, mapped to N64 buttons and given a look (a built-in shape or the user's
 * own picture) and its opacity untouched and pressed. The look is drawn here, as image_png, which exports show. */
let touchState = null;
const TOUCH_BUTTON_ORDER = ["A", "B", "Z", "START", "L", "R", "C-UP", "C-DOWN", "C-LEFT", "C-RIGHT",
  "D-UP", "D-DOWN", "D-LEFT", "D-RIGHT"];

function touchLoadImage(src) {
  return new Promise((resolve, reject) => {
    const img = new Image();
    img.onload = () => resolve(img);
    img.onerror = () => reject(new Error("That picture couldn't be read."));
    img.src = src;
  });
}

function touchRoundRect(g, x, y, w, h, r) {
  g.beginPath();
  g.moveTo(x + r, y); g.arcTo(x + w, y, x + w, y + h, r); g.arcTo(x + w, y + h, x, y + h, r);
  g.arcTo(x, y + h, x, y, r); g.arcTo(x, y, x + w, y, r); g.closePath();
}

/* The control's look as a PNG data URL, at 128 pixels high and its own width */
async function touchRenderLook(c) {
  const h = 128, w = Math.max(8, Math.min(256, Math.round(h * c.w / c.h)));
  const canvas = document.createElement("canvas");
  canvas.width = w; canvas.height = h;
  const g = canvas.getContext("2d");
  if (c.image) {
    const img = await touchLoadImage(c.image);
    g.drawImage(img, 0, 0, w, h);
    return canvas.toDataURL("image/png");
  }
  const edge = Math.max(2, Math.min(w, h) * 0.06);
  g.fillStyle = c.color; g.strokeStyle = "rgba(255,255,255,.7)"; g.lineWidth = edge;
  if (c.shape === "circle" || c.shape === "stick") {
    g.beginPath(); g.ellipse(w / 2, h / 2, w / 2 - edge, h / 2 - edge, 0, 0, Math.PI * 2); g.fill(); g.stroke();
    if (c.shape === "stick") {
      g.fillStyle = "rgba(255,255,255,.55)";
      g.beginPath(); g.ellipse(w / 2, h / 2, w * 0.18, h * 0.18, 0, 0, Math.PI * 2); g.fill();
    }
  } else if (c.shape === "dpad") {
    const t = 0.34;
    g.beginPath();
    g.rect(w * (0.5 - t / 2), edge, w * t, h - 2 * edge); g.rect(edge, h * (0.5 - t / 2), w - 2 * edge, h * t);
    g.fill(); g.stroke();
  } else {
    const r = Math.min(w, h) * (c.shape === "pedal" ? 0.15 : 0.35);
    touchRoundRect(g, edge, edge, w - 2 * edge, h - 2 * edge, r); g.fill(); g.stroke();
    if (c.shape === "pedal") {
      g.strokeStyle = "rgba(0,0,0,.35)"; g.lineWidth = Math.max(2, h * 0.04);
      for (let i = 1; i < 6; i++) { g.beginPath(); g.moveTo(w * 0.22, h * i / 6); g.lineTo(w * 0.78, h * i / 6); g.stroke(); }
    }
  }
  if (c.label) {
    g.fillStyle = "#fff"; g.textAlign = "center"; g.textBaseline = "middle";
    const size = Math.min(h * 0.45, w * 1.6 / Math.max(1, c.label.length));
    g.font = `700 ${size}px system-ui, sans-serif`;
    g.fillText(c.label, w / 2, h / 2 + size * 0.04);
  }
  return canvas.toDataURL("image/png");
}

async function loadTouchControls(slug, available) {
  const panel = $("touchPanel");
  if (!panel) return;
  panel.hidden = !available;
  if (!available || touchState?.slug === slug) return;
  touchState = {slug, layout: null, buttons: {}, selected: 0, dirty: false};
  const state = touchState;
  try {
    const reply = await api("/api/port-touch?slug=" + encodeURIComponent(slug));
    if (touchState !== state) return;
    state.layout = reply.layout; state.buttons = reply.buttons; state.shapes = reply.shapes || [];
    await touchRefreshLooks(state);
    touchBind(state);
    touchRender(state);
  } catch (error) {
    $("touchStatus").textContent = "Couldn't read the touch controls: " + error.message;
  }
}

async function touchRefreshLooks(state, only) {
  for (const c of only ? [only] : state.layout.controls) {
    if (!only && c.image_png) continue;
    try { c.image_png = await touchRenderLook(c); }
    catch (error) { $("touchStatus").textContent = error.message; }
  }
}

function touchChanged(state, control) {
  state.dirty = true;
  $("touchStatus").textContent = "Unsaved changes.";
  if (control) touchRefreshLooks(state, control).then(() => touchRender(state));
  else touchRender(state);
}

function touchNewControl(kind) {
  const base = {kind, x: 0.5, y: 0.5, w: 0.16, h: 0.16, mask: 0, output: "dpad", shape: "circle",
    color: "#3a7bd5", image: "", image_png: "", opacity: 45, opacity_pressed: 85, label: ""};
  if (kind === "stick") Object.assign(base, {w: 0.34, h: 0.34, shape: "stick", color: "#888888", label: ""});
  if (kind === "dpad") Object.assign(base, {w: 0.32, h: 0.32, shape: "dpad", color: "#666666"});
  if (kind === "button") Object.assign(base, {label: "A", mask: 0x8000});
  base.id = kind + "-" + Math.random().toString(36).slice(2, 8);
  return base;
}

function touchBind(state) {
  if (touchBind.done) return;
  touchBind.done = true;
  const s = () => touchState;
  $("touchEnabled").onchange = (e) => { s().layout.enabled = e.target.checked; touchChanged(s()); };
  $("touchHidePad").onchange = (e) => { s().layout.hide_with_gamepad = e.target.checked; touchChanged(s()); };
  $("touchAspect").onchange = (e) => { $("touchStage").style.aspectRatio = e.target.value; };
  $("touchShowPressed").onchange = () => touchRender(s());
  for (const [id, kind] of [["touchAddButton", "button"], ["touchAddStick", "stick"], ["touchAddDpad", "dpad"]]) {
    $(id).onclick = () => {
      const c = touchNewControl(kind);
      s().layout.controls.push(c);
      s().selected = s().layout.controls.length - 1;
      touchChanged(s(), c);
    };
  }
  $("touchReset").onclick = async () => {
    if (!confirm("Put back the default touch controls? Your own layout is replaced.")) return;
    const reply = await api("/api/port-touch", {method: "POST", body: {slug: s().slug, reset: true}});
    s().layout = reply.layout; s().selected = 0;
    await touchRefreshLooks(s());
    touchChanged(s());
  };
  $("touchSave").onclick = async () => {
    const st = s(), button = $("touchSave");
    button.disabled = true;
    $("touchStatus").textContent = "Saving…";
    try {
      await touchRefreshLooks(st);
      const reply = await api("/api/port-touch", {method: "POST", body: {slug: st.slug, layout: st.layout}});
      st.layout = reply.layout; st.dirty = false;
      $("touchStatus").textContent = "Saved. The next Android, iPhone / iPad or web export carries these controls.";
      touchRender(st);
    } catch (error) {
      $("touchStatus").textContent = "Couldn't save: " + error.message;
    } finally { button.disabled = false; }
  };
}

function touchRender(state) {
  const {layout} = state, stage = $("touchStage");
  $("touchEnabled").checked = layout.enabled;
  $("touchHidePad").checked = layout.hide_with_gamepad;
  stage.querySelectorAll(".touch-control").forEach((n) => n.remove());
  const pressedAll = $("touchShowPressed").checked;
  layout.controls.forEach((c, i) => {
    const node = document.createElement("div");
    node.className = "touch-control" + (i === state.selected ? " selected" : "");
    Object.assign(node.style, {left: c.x * 100 + "%", top: c.y * 100 + "%", height: c.h * 100 + "%",
      aspectRatio: `${c.w} / ${c.h}`, opacity: (pressedAll ? c.opacity_pressed : c.opacity) / 100});
    node.title = `${c.label || c.kind}: drag to move, hold to see it pressed`;
    const img = document.createElement("img");
    img.alt = c.label || c.kind;
    if (c.image_png) img.src = c.image_png;
    const handle = document.createElement("div");
    handle.className = "touch-resize";
    node.append(img, handle);
    node.addEventListener("pointerdown", (e) => touchDrag(state, i, e, e.target === handle));
    stage.append(node);
  });
  touchInspector(state);
}

function touchDrag(state, index, event, resizing) {
  event.preventDefault();
  const stage = $("touchStage"), rect = stage.getBoundingClientRect(), c = state.layout.controls[index];
  const node = event.currentTarget, start = {x: event.clientX, y: event.clientY, cx: c.x, cy: c.y, w: c.w, h: c.h};
  let moved = false;
  if (state.selected !== index) {
    state.selected = index;
    stage.querySelectorAll(".touch-control").forEach((n, i) => n.classList.toggle("selected", i === index));
    touchInspector(state);
  }
  node.style.opacity = c.opacity_pressed / 100; /* held: how it looks pressed */
  node.setPointerCapture(event.pointerId);
  const clamp = (v, lo, hi) => Math.min(hi, Math.max(lo, v));
  const move = (e) => {
    const dx = e.clientX - start.x, dy = e.clientY - start.y;
    if (Math.abs(dx) + Math.abs(dy) > 3) moved = true;
    if (!moved) return;
    if (resizing) {
      c.w = clamp(start.w + 2 * dx / rect.height, 0.03, 1);
      c.h = clamp(start.h + 2 * dy / rect.height, 0.03, 1);
      node.style.height = c.h * 100 + "%"; node.style.aspectRatio = `${c.w} / ${c.h}`;
    } else {
      c.x = clamp(start.cx + dx / rect.width, 0, 1);
      c.y = clamp(start.cy + dy / rect.height, 0, 1);
      node.style.left = c.x * 100 + "%"; node.style.top = c.y * 100 + "%";
    }
  };
  const up = () => {
    node.removeEventListener("pointermove", move);
    node.removeEventListener("pointerup", up);
    node.removeEventListener("pointercancel", up);
    if (moved) touchChanged(state, resizing ? c : null);
    else touchRender(state);
  };
  node.addEventListener("pointermove", move);
  node.addEventListener("pointerup", up);
  node.addEventListener("pointercancel", up);
}

function touchInspector(state) {
  const box = $("touchInspector"), c = state.layout.controls[state.selected];
  if (!c) { box.innerHTML = `<p class="small muted">Add a control, or click one in the preview to change it.</p>`; return; }
  const maps = TOUCH_BUTTON_ORDER.map((name) => `<label><input type="checkbox" data-mask="${state.buttons[name]}"
    ${c.mask & state.buttons[name] ? "checked" : ""}> ${esc(name)}</label>`).join("");
  const shapes = (state.shapes.length ? state.shapes : ["circle", "rounded", "pedal", "stick", "dpad"])
    .map((s) => `<option value="${s}" ${c.shape === s ? "selected" : ""}>${s}</option>`).join("");
  box.innerHTML = `
    <label>Type <select data-field="kind">
      <option value="button" ${c.kind === "button" ? "selected" : ""}>Button</option>
      <option value="stick" ${c.kind === "stick" ? "selected" : ""}>Analog stick</option>
      <option value="dpad" ${c.kind === "dpad" ? "selected" : ""}>D-pad (four ways)</option></select></label>
    ${c.kind === "button" ? `<div class="small">Presses (one or more)</div><div class="touch-maps">${maps}</div>` : ""}
    ${c.kind === "dpad" ? `<label>Acts as <select data-field="output">
      <option value="dpad" ${c.output === "dpad" ? "selected" : ""}>the d-pad</option>
      <option value="stick" ${c.output === "stick" ? "selected" : ""}>the stick, pushed all the way</option></select></label>` : ""}
    <label>Label <input data-field="label" maxlength="12" value="${esc(c.label)}"></label>
    <label>Shape <select data-field="shape">${shapes}</select></label>
    <label>Colour <input type="color" data-field="color" value="${esc(c.color)}"></label>
    <label>Picture <input type="file" accept="image/*" data-image></label>
    ${c.image ? `<button class="ghost small-btn" type="button" data-clear-image>Use the shape instead of the picture</button>` : ""}
    <label>Opacity, not pressed: <b>${c.opacity}%</b><input type="range" min="0" max="100" data-field="opacity" value="${c.opacity}"></label>
    <label>Opacity, pressed: <b>${c.opacity_pressed}%</b><input type="range" min="0" max="100" data-field="opacity_pressed" value="${c.opacity_pressed}"></label>
    <div class="row"><button class="ghost small-btn" type="button" data-duplicate>Duplicate</button>
      <button class="ghost small-btn" type="button" data-delete>Delete</button></div>`;
  const lookFields = new Set(["label", "shape", "color"]);
  box.querySelectorAll("[data-field]").forEach((input) => {
    input.oninput = input.onchange = (e) => {
      const field = input.dataset.field;
      c[field] = ["opacity", "opacity_pressed"].includes(field) ? Number(input.value) : input.value;
      if (field === "kind") {
        if (c.kind === "stick") c.shape = "stick";
        if (c.kind === "dpad") c.shape = "dpad";
        touchChanged(state, c);
        return;
      }
      if (lookFields.has(field)) { if (e.type === "change" || field === "label") touchChanged(state, c); return; }
      if (field.startsWith("opacity")) {
        input.previousElementSibling.textContent = c[field] + "%";
        state.dirty = true; $("touchStatus").textContent = "Unsaved changes.";
        const node = $("touchStage").querySelectorAll(".touch-control")[state.selected];
        if (node) node.style.opacity = c[field] / 100;
        return;
      }
      touchChanged(state);
    };
  });
  box.querySelectorAll("[data-mask]").forEach((input) => {
    input.onchange = () => { c.mask ^= Number(input.dataset.mask); touchChanged(state); };
  });
  box.querySelector("[data-image]").onchange = async (e) => {
    const file = e.target.files[0];
    if (!file) return;
    try {
      const img = await touchLoadImage(URL.createObjectURL(file));
      const scale = Math.min(1, 256 / Math.max(img.width, img.height));
      const canvas = document.createElement("canvas");
      canvas.width = Math.max(1, Math.round(img.width * scale)); canvas.height = Math.max(1, Math.round(img.height * scale));
      canvas.getContext("2d").drawImage(img, 0, 0, canvas.width, canvas.height);
      c.image = canvas.toDataURL("image/png");
      c.w = c.h * img.width / img.height; /* its own shape */
      touchChanged(state, c);
    } catch (error) { $("touchStatus").textContent = error.message; }
  };
  box.querySelector("[data-clear-image]")?.addEventListener("click", () => { c.image = ""; touchChanged(state, c); });
  box.querySelector("[data-duplicate]").onclick = () => {
    const copy = {...c, id: c.kind + "-" + Math.random().toString(36).slice(2, 8), x: Math.min(1, c.x + 0.05), y: Math.min(1, c.y + 0.05)};
    state.layout.controls.push(copy); state.selected = state.layout.controls.length - 1; touchChanged(state);
  };
  box.querySelector("[data-delete]").onclick = () => {
    state.layout.controls.splice(state.selected, 1); state.selected = Math.max(0, state.selected - 1); touchChanged(state);
  };
}
