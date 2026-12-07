/* Showing the game faster than it runs (the port option "60 fps", port/wasm/options.py): where, between the game's last
   two frames, a picture drawn now lies. The same rule as the window build's (window/present.h), so both look alike; no
   page in it, so it runs under node (tests/test_port_options.py).

   The game still runs at the console's retrace; a picture is always one game frame behind, so nothing is guessed about
   what the game will do next and its input isn't delayed beyond that frame. */

/* The newest frame's weight, 0 to 1, at `now` (ms) when the previous frame arrived at `prevAt` and the newest at `curAt`.
   It reaches 1 as the next frame is due and stays there if the game is late. No previous frame: the newest alone. */
export function weight(now, prevAt, curAt) {
  if (!prevAt || curAt <= prevAt) return 1;
  if (now <= curAt) return 0;
  return Math.min(1, (now - curAt) / (curAt - prevAt));
}

/* A blender between two frames on 2D canvases (the software renderer's frames). `target` is the page's canvas context
   (its canvas already the frame's size); `push(rgb, w, h, now)` takes a frame the game made; `draw(now)` shows the picture
   for `now` (call it each display refresh). The two frames are kept as canvases, so a refresh costs two drawImage calls. */
export function blender(makeCanvas) {
  let prev = null, cur = null, prevAt = 0, curAt = 0, size = "";
  return {
    push(rgb, w, h, now) {
      const key = w + "x" + h;
      if (key !== size) { prev = cur = null; prevAt = curAt = 0; size = key; }
      const older = prev;
      prev = cur; prevAt = curAt;
      cur = older || makeCanvas(w, h);
      curAt = now;
      const g = cur.getContext("2d"), image = g.createImageData(w, h), p = image.data;
      for (let i = 0, j = 0; i < w * h; i++, j += 3) { p[i * 4] = rgb[j]; p[i * 4 + 1] = rgb[j + 1]; p[i * 4 + 2] = rgb[j + 2]; p[i * 4 + 3] = 255; }
      g.putImageData(image, 0, 0);
    },
    draw(target, now) {
      if (!cur) return false;
      const t = prev ? weight(now, prevAt, curAt) : 1;
      target.globalAlpha = 1;
      if (prev && t < 1) {
        target.drawImage(prev, 0, 0);
        target.globalAlpha = t;
      }
      target.drawImage(cur, 0, 0);
      target.globalAlpha = 1;
      return true;
    },
    size() { return size; },
    reset() { prev = cur = null; prevAt = curAt = 0; size = ""; },
  };
}
