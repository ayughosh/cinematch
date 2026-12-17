// Movie lists: a curved poster wall that wraps around you.
// Spin it with the wheel, a drag/swipe, the arrow keys or the ◀ ▶ buttons.
// Click a poster (or press Enter on it) and it comes off the wall and opens
// into an info sheet with the real Watched / Where to watch / 🧸 buttons.
import { THREE, PX, wobble, reduceMotion, finePointer } from "./core.js";
import { addCurvedWall, addDust, addMoodParticles } from "./atmos.js";
import { flowRows } from "./layout.js";

const MOODS = ["happy", "romantic", "thrilling", "sad", "intense", "tired"];

export async function buildGallery(stage) {
  const main = document.querySelector("main");
  const head = main.querySelector(".results-head");
  const how = main.querySelector(".comfort-how");
  const nearly = main.querySelector(".nearly");
  const empty = main.querySelector(".empty-state");
  const cards = [...main.querySelectorAll(".movie-grid .movie-card")];
  const mood = MOODS.find((m) => document.body.classList.contains(m + "-mode"));
  const html = document.documentElement;

  addDust(stage, 120);
  if (mood) addMoodParticles(stage, mood, stage.lite ? 200 : 380);

  // ---- header sign + notices -------------------------------------------------------
  head.classList.add("sign");
  const notice = how || nearly ? document.createElement("div") : null;
  if (notice) {
    notice.className = "notice-paper";
    if (how) notice.append(how);
    if (nearly) notice.append(nearly);
  }
  if (document.fonts && document.fonts.ready) await document.fonts.ready;

  const oHead = stage.addDom(head, {}, { from: { y: 400, z: -400, rx: -30 } });
  const oNotice = notice ? stage.addDom(notice, {}, { from: { y: 400, z: -400 } }) : null;
  const oEmpty = empty ? stage.addDom(empty, {}, { from: { z: -800, rx: 30 } }) : null;

  // ---- live region + controls --------------------------------------------------------
  const live = document.createElement("div");
  live.className = "sr-only";
  live.setAttribute("aria-live", "polite");
  const controls = document.createElement("div");
  controls.className = "wall-controls";
  controls.innerHTML =
    '<button type="button" class="wall-btn" data-step="-1" aria-label="Previous films">◀</button>' +
    '<span class="wall-count" aria-hidden="true"></span>' +
    '<button type="button" class="wall-btn" data-step="1" aria-label="Next films">▶</button>' +
    '<span class="wall-hint" aria-hidden="true">drag, scroll or use ← → · click a poster</span>';
  if (cards.length) document.body.append(controls, live);

  // ---- posters --------------------------------------------------------------------------
  const posters = cards.map((card, i) => {
    const title = card.dataset.title || card.querySelector("h6")?.textContent || "Film";
    const poster = card.querySelector(".poster");
    poster.setAttribute("tabindex", "0");
    poster.setAttribute("role", "button");
    poster.setAttribute("aria-label", `${title}: open details`);
    poster.setAttribute("aria-expanded", "false");
    const img = poster.querySelector("img");
    if (img) { img.loading = "eager"; img.draggable = false; }
    const body = card.querySelector(".body");
    const close = document.createElement("button");
    close.type = "button";
    close.className = "sheet-close";
    close.setAttribute("aria-label", "Close details");
    close.textContent = "×";
    body.prepend(close);
    card.classList.add("on-wall");
    card.style.setProperty("--tilt", wobble(i + 3, 1.6).toFixed(2) + "deg");
    const obj = stage.addDom(card, {}, { from: { z: -1400, x: wobble(i, 900), y: wobble(i + 50, 500), ry: wobble(i + 9, 90) }, speed: 5 });
    obj.userData.mode = "wall";
    obj.userData.i = i;
    return { card, poster, body, close, obj, title };
  });
  main.hidden = true;

  // ---- wall geometry -----------------------------------------------------------------------
  const geo = { R: 900, a: 0.3, rows: 2, cols: 1, vis: 1, offset: 0, pw: 200, ph: 300, cy: 0, narrow: false, sheetW: 340 };
  let spin = 0;
  let spinTarget = 0;
  let openIdx = -1;
  let hoverIdx = -1;
  let wallMesh = null;

  function layout(view) {
    geo.narrow = view.w < 760;
    html.classList.toggle("stage-narrow", geo.narrow);
    const navH = 58;
    const maxW = Math.min(view.w - 32, 1240);
    const top = view.h / 2 - navH - 18;
    const rows = [{ items: [{ obj: oHead }], after: 14 }];
    if (oNotice) rows.push({ items: [{ obj: oNotice, tilt: 0.8 }], after: 10 });
    if (oEmpty) rows.push({ items: [{ obj: oEmpty, tilt: 1.2 }], after: 0 });
    const used = flowRows(stage, rows, { top, maxW });
    stage.setContentHeight(view.h - navH);

    geo.R = stage.view.baseZ / PX;
    const free = view.h - navH - used - 18 - 84; // room left for the posters (controls at the bottom)
    geo.rows = !geo.narrow && free > 560 && posters.length > 6 ? 2 : 1;
    const gapY = 28;
    geo.ph = Math.max(180, Math.min(geo.rows === 2 ? 300 : 420, (free - gapY * (geo.rows - 1)) / geo.rows));
    geo.pw = Math.round(geo.ph * 2 / 3);
    if (geo.narrow) { geo.pw = Math.min(geo.pw, Math.round(view.w * 0.62)); geo.ph = Math.round(geo.pw * 1.5); }
    geo.cols = Math.ceil(posters.length / geo.rows);
    geo.a = (geo.pw + (geo.narrow ? 26 : 44)) / geo.R;
    // how many columns fit on screen; the first screenful is centred, then the wall spins
    const half = Math.atan((view.w / 2 - 20) / geo.R);
    geo.vis = Math.max(1, Math.min(geo.cols, Math.floor((2 * half) / geo.a + 0.15)));
    geo.offset = ((geo.vis - 1) / 2) * geo.a;
    geo.cy = top - used - 18 - (free / 2) + 0; // centre of the poster area (px, world y)
    geo.gapY = gapY;
    geo.sheetW = geo.narrow ? geo.pw : Math.min(360, Math.max(300, view.w * 0.26));
    html.style.setProperty("--pw", geo.pw + "px");
    html.style.setProperty("--ph", geo.ph + "px");
    html.style.setProperty("--sheet-w", geo.sheetW + "px");

    if (!wallMesh && posters.length) wallMesh = addCurvedWall(stage, { radius: geo.R + 70, cz: geo.R, height: 5000, arc: 240 });
    // give every poster its thickness and shadow at the new size
    posters.forEach(({ obj }) => {
      if (obj.userData.slab) obj.remove(obj.userData.slab);
      if (obj.userData.shadow) obj.remove(obj.userData.shadow);
      obj.userData.slab = stage.slab(obj, geo.pw, geo.ph, { depth: 4, color: 0xe8dcc4 });
      stage.shadow(obj, geo.pw, geo.ph, { dz: 64, dx: 10, dy: -14, opacity: 0.7 });
    });
    if (oEmpty) stage.shadow(oEmpty, oEmpty.element.offsetWidth, oEmpty.element.offsetHeight);
    if (oNotice) stage.shadow(oNotice, oNotice.element.offsetWidth, oNotice.element.offsetHeight, { dz: 40 });
    spinTarget = clampSpin(spinTarget);
  }
  stage.onResize(layout);

  const maxSpin = () => Math.max(0, (geo.cols - geo.vis) * geo.a);
  const spinFor = (i) => clampSpin(colOf(i) * geo.a - geo.offset);
  const clampSpin = (s) => Math.min(maxSpin(), Math.max(0, s));
  const colOf = (i) => Math.floor(i / geo.rows);
  const rowOf = (i) => i % geo.rows;

  function wallPose(i, lift) {
    const theta = colOf(i) * geo.a - spin - geo.offset;
    const R = geo.R - lift;
    const rowY = geo.cy + ((geo.rows - 1) / 2) * (geo.ph + geo.gapY) - rowOf(i) * (geo.ph + geo.gapY);
    return {
      x: Math.sin(theta) * R,
      y: rowY,
      z: geo.R - Math.cos(theta) * R,
      rx: 0,
      ry: THREE.MathUtils.radToDeg(-theta),
      rz: 0,
      s: lift ? 1.05 : 1,
      theta,
    };
  }

  function openPose() {
    const room = stage.view;
    const totalW = geo.narrow ? geo.pw : geo.pw + geo.sheetW;
    const s = Math.max(0.8, Math.min(1.35, (room.h - 58 - 170) / geo.ph, (room.w - 60) / totalW));
    return {
      x: geo.narrow ? 0 : -(geo.sheetW / 2) * s,
      y: -36, // middle of the screen, between the navbar and the ◀ ▶ buttons
      z: 60, rx: 0, ry: 0, rz: 0, s,
    };
  }

  // ---- frame update ------------------------------------------------------------------------
  stage.onFrame((dt) => {
    spin += (spinTarget - spin) * (1 - Math.exp(-(reduceMotion ? 60 : 7) * dt));
    posters.forEach((p, i) => {
      const o = p.obj;
      if (o.userData.mode === "wall") {
        // while a poster is open the rest of the wall steps back out of its way
        const pose = wallPose(i, openIdx >= 0 ? -320 : hoverIdx === i ? 46 : 0);
        const visible = Math.abs(pose.theta) < 1.35;
        if (o.visible !== visible) o.visible = visible;
        delete pose.theta;
        stage.setPose(o, pose, o.userData.settled);
        if (!o.userData.settled && Math.abs(o.userData.now.z - pose.z) < 4 && Math.abs(o.userData.now.x - pose.x) < 4) o.userData.settled = true;
      } else if (o.userData.mode === "closing") {
        const pose = wallPose(i, openIdx >= 0 ? -320 : 0);
        delete pose.theta;
        stage.setPose(o, pose);
        const n = o.userData.now;
        if (Math.abs(n.x - pose.x) < 6 && Math.abs(n.z - pose.z) < 6) { o.userData.mode = "wall"; o.userData.settled = true; }
      }
    });
    const col = Math.round(spin / (geo.a || 1));
    const count = controls.querySelector(".wall-count");
    const first = Math.min(posters.length, col * geo.rows + 1);
    const lastShown = Math.min(posters.length, (col + geo.vis) * geo.rows);
    const label = `${first}${lastShown > first ? "–" + lastShown : ""} of ${posters.length}`;
    if (count && count.textContent !== label) count.textContent = label;
  });

  // ---- open / close a poster ---------------------------------------------------------------
  function open(i) {
    if (openIdx === i) return;
    if (openIdx >= 0) close(false);
    const p = posters[i];
    openIdx = i;
    spinTarget = spinFor(i);
    p.obj.userData.mode = "open";
    p.obj.userData.settled = false;
    p.obj.visible = true;
    p.obj.userData.speed = 6;
    stage.setPose(p.obj, openPose());
    p.card.classList.add("is-open");
    html.classList.add("poster-open");
    p.poster.setAttribute("aria-expanded", "true");
    live.textContent = `${p.title}, details open. Press Escape to close.`;
    setTimeout(() => p.close.focus({ preventScroll: true }), reduceMotion ? 0 : 380);
  }
  function close(refocus = true) {
    if (openIdx < 0) return;
    const p = posters[openIdx];
    p.card.classList.remove("is-open");
    p.obj.userData.mode = "closing";
    p.poster.setAttribute("aria-expanded", "false");
    html.classList.remove("poster-open");
    openIdx = -1;
    if (refocus) p.poster.focus({ preventScroll: true });
  }

  posters.forEach((p, i) => {
    p.poster.addEventListener("click", (e) => {
      if (dragged) return;
      e.stopPropagation();
      if (openIdx === i) return; // the plot toggle (movie_list.html) still runs
      open(i);
    });
    p.poster.addEventListener("keydown", (e) => {
      if (e.key === "Enter" || e.key === " ") { e.preventDefault(); openIdx === i ? close() : open(i); }
    });
    p.poster.addEventListener("focus", () => {
      if (openIdx < 0) {
        spinTarget = spinFor(i);
        live.textContent = `Film ${i + 1} of ${posters.length}: ${p.title}`;
      }
    });
    p.close.addEventListener("click", (e) => { e.stopPropagation(); close(); });
    if (finePointer) {
      p.poster.addEventListener("pointerenter", () => { hoverIdx = i; });
      p.poster.addEventListener("pointerleave", () => { if (hoverIdx === i) hoverIdx = -1; });
    }
  });
  // clicking empty space closes the open poster
  document.addEventListener("click", (e) => {
    if (openIdx >= 0 && !posters[openIdx].card.contains(e.target) && !controls.contains(e.target) && !e.target.closest(".cm-nav")) close(false);
  });

  // ---- spinning the wall -------------------------------------------------------------------
  function step(dir) {
    if (openIdx >= 0) { const next = Math.min(posters.length - 1, Math.max(0, openIdx + dir * geo.rows)); if (next !== openIdx) open(next); return; }
    spinTarget = clampSpin((Math.round(spinTarget / geo.a) + dir) * geo.a);
  }
  controls.querySelectorAll("[data-step]").forEach((b) => b.addEventListener("click", (e) => { e.stopPropagation(); step(+b.dataset.step); }));
  document.addEventListener("keydown", (e) => {
    if (e.target.closest("input, textarea, select")) return;
    if (e.key === "Escape" && openIdx >= 0) { close(); return; }
    if (e.key === "ArrowRight") { e.preventDefault(); step(1); }
    if (e.key === "ArrowLeft") { e.preventDefault(); step(-1); }
  });
  let snapTimer;
  window.addEventListener("wheel", (e) => {
    if (e.target.closest(".notice-paper, .is-open .body")) return; // let these scroll
    e.preventDefault();
    if (openIdx >= 0) return;
    spinTarget = clampSpin(spinTarget + (Math.abs(e.deltaX) > Math.abs(e.deltaY) ? e.deltaX : e.deltaY) * 0.0016);
    clearTimeout(snapTimer);
    snapTimer = setTimeout(() => { spinTarget = clampSpin(Math.round(spinTarget / geo.a) * geo.a); }, 180);
  }, { passive: false });

  // drag / swipe (and keep the browser from dragging poster images instead)
  document.addEventListener("dragstart", (e) => { if (e.target.closest && e.target.closest(".movie-card")) e.preventDefault(); });
  let down = null;
  let dragged = false;
  window.addEventListener("pointerdown", (e) => {
    if (openIdx >= 0 || e.button !== 0 || e.target.closest("a, button, input, select, textarea, summary, .cm-nav, .wall-controls")) return;
    down = { x: e.clientX, spin: spinTarget };
    dragged = false;
  });
  window.addEventListener("pointermove", (e) => {
    if (!down) return;
    const dx = e.clientX - down.x;
    if (Math.abs(dx) > 6) dragged = true;
    if (dragged) spinTarget = clampSpin(down.spin - dx / geo.R * 1.4);
  });
  window.addEventListener("pointerup", () => {
    if (!down) return;
    down = null;
    if (dragged) {
      spinTarget = clampSpin(Math.round(spinTarget / geo.a) * geo.a);
      setTimeout(() => { dragged = false; }, 0);
    }
  });

  // gentle look into the wall as the page opens
  if (!reduceMotion) {
    stage.rig.offset.set(0, 0.4, 3.5);
    stage.rig.target.set(0, 0, 0);
  }
}
