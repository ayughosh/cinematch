// Home: the cinema lobby wall.
// A marquee with chasing bulbs asks the question, the moods are paper tickets
// pinned under it, and Melissa, Couple Mode and Comfort Films are an index card,
// a pair of stapled tickets and a polaroid. Old and new posters cover the wall.
import { THREE, PX, wobble, reduceMotion, finePointer, posterUrls } from "./core.js";
import { addRoom, addDust, pastePosters, WALL_Z } from "./atmos.js";
import { flowRows } from "./layout.js";

export async function buildHome(stage) {
  const main = document.querySelector("main");
  const h1 = main.querySelector(".cm-hero h1");
  const sub = main.querySelector(".cm-hero .cm-sub");
  const search = main.querySelector(".cm-search");
  const moodLabel = main.querySelector("h5.cm-title");
  const tiles = [...main.querySelectorAll(".mood-tile")];
  const features = [...main.querySelectorAll(".feature-card")];

  addRoom(stage);
  addDust(stage);

  // ---- marquee -------------------------------------------------------------------
  const marquee = el("div", "marquee");
  const name = el("div", "marquee-name", "CINEMATCH");
  name.setAttribute("aria-hidden", "true");
  const board = el("div", "board");
  board.setAttribute("aria-hidden", "true");
  const words = (h1.textContent || "What should we watch tonight?").trim().toUpperCase();
  const split = words.lastIndexOf(" WATCH");
  const lines = split > 0 ? [words.slice(0, split), words.slice(split + 1)] : [words];
  let seed = 1;
  lines.forEach((text) => {
    const row = el("div", "board-row");
    [...text].forEach((ch) => {
      const s = el("span", ch === " " ? "lt sp" : "lt", ch === " " ? " " : ch);
      s.style.setProperty("--r", wobble(seed, 1.6).toFixed(2) + "deg");
      s.style.setProperty("--y", wobble(seed + 9, 1.5).toFixed(1) + "px");
      seed++;
      row.append(s);
    });
    board.append(row);
  });
  h1.classList.add("sr-only");
  marquee.append(name, board, h1);

  // ---- note strip, box office, mood label --------------------------------------------
  const strip = el("div", "note-strip");
  strip.append(sub);
  const box = el("div", "box-office");
  box.append(el("div", "box-office-sign", "BOX OFFICE"), search);
  const label = el("div", "chalk-label");
  label.append(moodLabel);

  // ---- tickets -------------------------------------------------------------------------
  tiles.forEach((a, i) => {
    a.classList.add("ticket");
    a.prepend(el("span", "admit", "ADMIT ONE"));
    a.append(el("span", "serial", `No. ${String(1047 + i * 13).padStart(6, "0")}`));
  });
  features.forEach((a) => {
    const href = a.getAttribute("href") || "";
    a.classList.add(href.includes("ai-agent") ? "note-card" : href.includes("couple") ? "note-tickets" : "note-polaroid");
    a.append(el("span", "pin"));
  });

  if (document.fonts && document.fonts.ready) await document.fonts.ready;

  // ---- into 3D ------------------------------------------------------------------------
  const from = (i) => ({ z: -900, rx: 35, rz: wobble(i, 20), y: -300 });
  const oMarquee = stage.addDom(marquee, {}, { from: from(0), speed: 4 });
  const oStrip = stage.addDom(strip, {}, { from: from(1) });
  const oBox = stage.addDom(box, {}, { from: from(2) });
  const oLabel = stage.addDom(label, {}, { from: from(3) });
  const oTickets = tiles.map((a, i) => stage.addDom(a, {}, { from: from(4 + i), speed: 6 }));
  const oNotes = features.map((a, i) => stage.addDom(a, {}, { from: from(10 + i), speed: 6 }));
  main.hidden = true;

  // marquee frame + bulbs (WebGL), built to the board's measured size
  const frame = new THREE.Group();
  oMarquee.add(frame);
  const bulbs = [];
  function buildFrame() {
    frame.clear();
    bulbs.length = 0;
    const w = marquee.offsetWidth;
    const h = marquee.offsetHeight;
    const pad = 46;
    const shape = roundRect(w / 2 + pad, h / 2 + pad, 26);
    shape.holes.push(roundRect(w / 2 + 4, h / 2 + 4, 8));
    const geo = new THREE.ExtrudeGeometry(shape, { depth: 30, bevelEnabled: true, bevelSize: 4, bevelThickness: 4, bevelSegments: 2, curveSegments: 6 });
    const paint = new THREE.MeshStandardMaterial({ color: 0x5a1712, roughness: 0.6, metalness: 0.3 });
    const mesh = new THREE.Mesh(geo, paint);
    mesh.position.z = -32;
    frame.add(mesh);
    // back panel so the board sits in a box
    const back = new THREE.Mesh(new THREE.BoxGeometry(w + pad * 2, h + pad * 2, 20), new THREE.MeshStandardMaterial({ color: 0x2a0d0a, roughness: 0.8 }));
    back.position.z = -48;
    frame.add(back);
    // bulbs around the frame
    const bulbGeo = new THREE.SphereGeometry(7, 12, 8);
    const glowMat = new THREE.SpriteMaterial({ map: glowTexture(), color: 0xffb35c, transparent: true, blending: THREE.AdditiveBlending, depthWrite: false });
    const rx = w / 2 + pad / 2 + 2;
    const ry = h / 2 + pad / 2 + 2;
    const perim = 2 * (rx * 2 + ry * 2);
    const count = Math.max(24, Math.round(perim / 40));
    const nameGap = name.offsetWidth / 2 + 18; // leave room for the painted name on the top edge
    for (let i = 0; i < count; i++) {
      const [x, y] = pointOnRect(rx, ry, i / count);
      if (y === ry && Math.abs(x) < nameGap) continue;
      const mat = new THREE.MeshBasicMaterial({ color: 0xffe2a8 });
      const bulb = new THREE.Mesh(bulbGeo, mat);
      bulb.position.set(x, y, 4);
      const glow = new THREE.Sprite(glowMat.clone());
      glow.scale.set(56, 56, 1);
      bulb.add(glow);
      frame.add(bulb);
      bulbs.push({ mat, glow, i, dead: i === count - 9 });
    }
    // warm light the marquee throws on the wall and the tickets below
    const glowLight = new THREE.PointLight(0xffb066, 22, 0, 1.6);
    glowLight.position.set(0, -h / 2, 160);
    frame.add(glowLight);
  }

  stage.onFrame((dt, t) => {
    const n = bulbs.length;
    bulbs.forEach((b) => {
      // chase: three bulbs lit in every four, walking round the frame
      let on = reduceMotion ? 1 : ((Math.floor(t * 6) + b.i) % 4 !== 0 ? 1 : 0.18);
      if (b.dead) on *= Math.random() < 0.08 ? 1 : 0.1; // one tired old bulb
      b.mat.color.setRGB(1 * on + 0.15, 0.82 * on + 0.08, 0.55 * on + 0.04);
      b.glow.material.opacity = 0.75 * on;
    });
  }, { decor: true });

  // ---- hover: things lift off the wall --------------------------------------------------
  function lift(obj, amount) {
    const el = obj.element;
    const on = () => {
      const b = obj.userData.base;
      if (!b) return;
      stage.setPose(obj, { z: b.z + amount, rz: b.rz * 0.2, rx: -4, s: 1.04 });
      if (obj.userData.shadow) obj.userData.shadow.material.opacity = 0.35;
    };
    const off = () => {
      const b = obj.userData.base;
      if (!b) return;
      stage.setPose(obj, { z: b.z, rz: b.rz, rx: 0, s: 1 });
      if (obj.userData.shadow) obj.userData.shadow.material.opacity = 0.6;
    };
    if (finePointer) { el.addEventListener("pointerenter", on); el.addEventListener("pointerleave", off); }
    el.addEventListener("focusin", on);
    el.addEventListener("focusout", off);
  }
  [...oTickets, ...oNotes].forEach((o) => lift(o, 60));
  lift(oBox, 16);

  // ---- clicking a ticket or note walks you into it ------------------------------------------
  [...oTickets, ...oNotes].forEach((o) => {
    o.element.addEventListener("click", (e) => {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      stage.diveTo(o, o.element.href);
    });
  });

  // ---- shadows and thickness (sized after layout) ----------------------------------------
  function dress() {
    [...oTickets, ...oNotes, oStrip, oBox, oLabel].forEach((o) => {
      const w = o.element.offsetWidth;
      const h = o.element.offsetHeight;
      if (o.userData.shadow) { o.remove(o.userData.shadow); o.userData.shadow = null; }
      stage.shadow(o, w, h, { dz: 50 });
    });
  }

  // ---- layout ------------------------------------------------------------------------
  let wallBuilt = false;
  function layout(view) {
    const narrow = view.w < 760;
    document.documentElement.style.setProperty("--lt", narrow ? "19px" : view.w < 1100 ? "34px" : "44px");
    const top = view.h / 2 - 64 - (narrow ? 84 : 56); // leave room for the marquee frame and its name
    const maxW = Math.min(view.w - (narrow ? 16 : 40), 1340);
    const rows = [
      { items: [{ obj: oMarquee }], after: narrow ? 64 : 76 },
      { items: [{ obj: oStrip, tilt: 2.2, seed: 3 }, { obj: oBox, seed: 5 }], gap: 34, after: narrow ? 26 : 34 },
      { items: [{ obj: oLabel, tilt: 1.5, seed: 8 }], after: 10 },
      { items: oTickets.map((obj, i) => ({ obj, tilt: 3.2, seed: 20 + i, dy: wobble(i + 40, 6) })), gap: narrow ? 14 : 20, lineGap: 18, after: narrow ? 34 : 46 },
      { items: oNotes.map((obj, i) => ({ obj, tilt: 2.6, seed: 31 + i })), gap: narrow ? 18 : 40, lineGap: 22, after: 40 },
    ];
    const used = flowRows(stage, rows, { top, maxW });
    // tall layouts scroll the camera down the wall
    stage.setContentHeight(Math.max(view.h - 64, used + 120));
    buildFrame();
    dress();
    if (!wallBuilt) {
      wallBuilt = true;
      posterUrls(28).then((urls) => pastePosters(stage, urls, {
        x0: -view.w * 0.8, x1: view.w * 0.8, y0: top - used - view.h * 0.6, y1: top + 260,
      }, { size: narrow ? 170 : 230, dim: 0.34 }));
    }
  }
  stage.onResize(layout);

  // camera flies in from the street
  if (!reduceMotion) {
    stage.rig.offset.set(0, 1.2, 9);
    stage.rig.target.set(0, 0, 0);
  }
}

function el(tag, cls, text) {
  const e = document.createElement(tag);
  if (cls) e.className = cls;
  if (text != null) e.textContent = text;
  return e;
}

function roundRect(hw, hh, r) {
  const s = new THREE.Shape();
  s.moveTo(-hw + r, -hh);
  s.lineTo(hw - r, -hh);
  s.quadraticCurveTo(hw, -hh, hw, -hh + r);
  s.lineTo(hw, hh - r);
  s.quadraticCurveTo(hw, hh, hw - r, hh);
  s.lineTo(-hw + r, hh);
  s.quadraticCurveTo(-hw, hh, -hw, hh - r);
  s.lineTo(-hw, -hh + r);
  s.quadraticCurveTo(-hw, -hh, -hw + r, -hh);
  return s;
}

// point at fraction f (0..1) around a rectangle of half-size rx, ry, clockwise from top-left
function pointOnRect(rx, ry, f) {
  const w = rx * 2;
  const h = ry * 2;
  let d = f * 2 * (w + h);
  if (d < w) return [-rx + d, ry];
  d -= w;
  if (d < h) return [rx, ry - d];
  d -= h;
  if (d < w) return [rx - d, -ry];
  d -= w;
  return [-rx, -ry + d];
}

function glowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const ctx = c.getContext("2d");
  const g = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
  g.addColorStop(0, "rgba(255,255,255,0.9)");
  g.addColorStop(0.25, "rgba(255,255,255,0.35)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 64, 64);
  return new THREE.CanvasTexture(c);
}
