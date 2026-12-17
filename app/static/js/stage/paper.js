// Couple Mode, Advanced Search and other form pages: the page title is a painted
// letterboard sign and each form is a sheet of paper pinned to the lobby wall.
// The forms stay real forms; the two Couple Mode sheets stand out from the page.
import { wobble, reduceMotion } from "./core.js";
import { addRoom, addDust } from "./atmos.js";
import { flowRows } from "./layout.js";

export async function buildPaper(stage) {
  const main = document.querySelector("main");
  const parts = [...main.children].filter((n) => n.nodeType === 1 && n.tagName !== "SCRIPT");
  addRoom(stage);
  addDust(stage);

  parts.forEach((part) => {
    if (part.classList.contains("cm-hero")) part.classList.add("sign", "sign-hero");
    else {
      part.classList.add("paper-stage");
      if (part.classList.contains("cm-card")) part.classList.add("paper");
      part.querySelectorAll(".cm-card").forEach((c, i) => {
        c.classList.add("paper");
        c.style.setProperty("--lift", 26 + i * 8 + "px");
        c.style.setProperty("--turn", (i % 2 ? -3 : 3) + "deg");
      });
    }
  });
  if (document.fonts && document.fonts.ready) await document.fonts.ready;

  const objs = parts.map((part, i) => stage.addDom(part, {}, { from: { z: -700, rx: 25, y: -200 - i * 100 }, speed: 5 }));
  main.hidden = true;

  function layout(view) {
    const maxW = Math.min(view.w - 32, 1100);
    objs.forEach((o) => {
      if (o.element.classList.contains("sign")) return;
      const wide = o.element.querySelector(".row"); // two sheets side by side (Couple Mode)
      o.element.style.width = Math.min(maxW, wide && view.w >= 760 ? 1000 : 640) + "px";
    });
    const top = view.h / 2 - 64 - 24;
    const rows = objs.map((obj, i) => ({ items: [{ obj, tilt: obj.element.classList.contains("sign") ? 0.8 : 0.5, seed: i * 5 }], after: 30 }));
    const used = flowRows(stage, rows, { top, maxW });
    stage.setContentHeight(Math.max(view.h - 58, used + 80));
    objs.forEach((o) => {
      if (o.userData.shadow) o.remove(o.userData.shadow);
      if (!o.element.classList.contains("paper-stage") || o.element.classList.contains("paper")) {
        stage.shadow(o, o.element.offsetWidth, o.element.offsetHeight, { dz: 50 });
      }
    });
  }
  stage.onResize(layout);
  // forms can change height (e.g. a <details> opening); keep the layout honest
  if ("ResizeObserver" in window) {
    let pending = false;
    const ro = new ResizeObserver(() => {
      if (pending) return;
      pending = true;
      requestAnimationFrame(() => { pending = false; layout(stage.view); });
    });
    objs.forEach((o) => ro.observe(o.element));
  }
  if (!reduceMotion) {
    stage.rig.offset.set(0, 0.6, 5);
    stage.rig.target.set(0, 0, 0);
  }
  void wobble;
}

// Melissa's chat keeps its own layout (a scrolling conversation), set inside the room.
export async function buildChat(stage) {
  addRoom(stage, { z: -300, warmth: 0.7 });
  addDust(stage, 90);
}
