// Lays out 3D objects in rows, top to bottom, wrapping when a row is too wide.
// Sizes come from the real HTML elements (offsetWidth/offsetHeight), so the 3D
// layout always matches what the browser actually drew.
import { wobble } from "./core.js";

// rows: [{ items: [{obj, tilt}], gap, after }], returns the total height used (px)
export function flowRows(stage, rows, { top, maxW, gap = 22, defaultAfter = 30, apply = true } = {}) {
  let y = top;
  let used = 0;
  rows.forEach((row) => {
    const g = row.gap ?? gap;
    const sized = row.items.map((it) => ({ ...it, w: it.obj.element.offsetWidth, h: it.obj.element.offsetHeight }));
    // wrap into lines that fit
    const lines = [];
    let line = [];
    let lineW = 0;
    sized.forEach((it) => {
      if (line.length && lineW + g + it.w > maxW) { lines.push(line); line = []; lineW = 0; }
      lineW += (line.length ? g : 0) + it.w;
      line.push(it);
    });
    if (line.length) lines.push(line);
    lines.forEach((ln, li) => {
      const h = Math.max(...ln.map((it) => it.h));
      const w = ln.reduce((s, it) => s + it.w, 0) + g * (ln.length - 1);
      let x = -w / 2;
      ln.forEach((it, i) => {
        const tilt = it.tilt ?? 0;
        const pose = { x: x + it.w / 2, y: y - h / 2 + (it.dy || 0), z: it.z || 0, rz: tilt ? wobble(i + li * 7 + (it.seed || 0), tilt) : 0 };
        it.obj.userData.base = pose;
        if (apply) stage.setPose(it.obj, pose);
        x += it.w + g;
      });
      y -= h + (li < lines.length - 1 ? (row.lineGap ?? g) : 0);
    });
    y -= row.after ?? defaultAfter;
  });
  used = top - y;
  return used;
}
