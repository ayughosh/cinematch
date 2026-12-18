// The 3D stage: one Three.js scene drawn by two renderers that share a camera.
//
//  * WebGL draws the physical world: the brick wall, pasted posters, marquee
//    frame and bulbs, poster columns, shadows, dust and mood particles.
//  * CSS3DRenderer places the page's real HTML (links, forms, buttons) into the
//    same 3D space. They stay real elements: clickable, focusable, readable by
//    screen readers, and forms post exactly as before.
//
// Units: 1 CSS pixel = 0.01 world units (PX). The camera is calibrated so the
// z = 0 plane shows HTML at exactly 1:1, so text stays sharp.

import * as THREE from "three";
import { CSS3DRenderer, CSS3DObject } from "../../vendor/CSS3DRenderer.js";

export { THREE };
export const PX = 0.01;
export const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
export const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)").matches;
// The fly-in intro plays once per visit. After that, pages appear straight away,
// so clicking around feels instant instead of waiting for things to fly in.
export const firstVisit = (() => {
  try { const seen = sessionStorage.getItem("cm-intro-seen") === "1"; sessionStorage.setItem("cm-intro-seen", "1"); return !seen; }
  catch (e) { return true; }
})();

const FOV = 40;

export function createStage({ lite = false } = {}) {
  const html = document.documentElement;

  // ---- renderers --------------------------------------------------------------
  const canvas = document.createElement("canvas");
  canvas.id = "cm-3d";
  canvas.setAttribute("aria-hidden", "true");
  const gl = new THREE.WebGLRenderer({ canvas, alpha: false, antialias: false, powerPreference: "high-performance" });
  gl.outputColorSpace = THREE.SRGBColorSpace;
  gl.toneMapping = THREE.ACESFilmicToneMapping;
  gl.toneMappingExposure = 1.05;
  gl.setClearColor(0x0b0908, 1);

  const css = new CSS3DRenderer();
  css.domElement.id = "cm-stage";
  css.domElement.style.pointerEvents = "none";

  const grain = document.createElement("div");
  grain.id = "cm-grain";
  grain.setAttribute("aria-hidden", "true");

  const curtain = document.createElement("div"); // fades to black when you walk into a link
  curtain.id = "cm-curtain";
  curtain.setAttribute("aria-hidden", "true");

  const nav = document.querySelector(".cm-nav");
  document.body.prepend(canvas);
  (nav ? nav.after.bind(nav) : document.body.prepend.bind(document.body))(css.domElement);
  document.body.append(grain, curtain);

  const scene = new THREE.Scene();
  const camera = new THREE.PerspectiveCamera(FOV, 1, 1, 200);
  scene.add(camera);

  // ---- sizing: keep z = 0 at exactly 1 CSS px per px ---------------------------
  const view = { w: 0, h: 0, baseZ: 10 };
  function resize() {
    view.w = window.innerWidth;
    view.h = window.innerHeight;
    camera.aspect = view.w / view.h;
    camera.updateProjectionMatrix();
    view.baseZ = (view.h / 2 / Math.tan(THREE.MathUtils.degToRad(FOV / 2))) * PX;
    gl.setPixelRatio(lite ? Math.min(window.devicePixelRatio || 1, 1) * 0.8 : Math.min(window.devicePixelRatio || 1, 1));
    gl.setSize(view.w, view.h, false);
    css.setSize(view.w, view.h);
    resizeHooks.forEach((fn) => fn(view));
  }
  const resizeHooks = [];
  let resizeTimer;
  window.addEventListener("resize", () => { clearTimeout(resizeTimer); resizeTimer = setTimeout(resize, 100); });

  // ---- input -----------------------------------------------------------------------
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  if (finePointer && !reduceMotion) {
    window.addEventListener("pointermove", (e) => {
      pointer.tx = (e.clientX / view.w) * 2 - 1;
      pointer.ty = (e.clientY / view.h) * 2 - 1;
    }, { passive: true });
  }

  // Tall layouts scroll: a spacer gives the page its height, scrolling moves the camera.
  const spacer = document.createElement("div");
  spacer.id = "cm-spacer";
  spacer.setAttribute("aria-hidden", "true");
  document.body.append(spacer);
  let scrollY = window.scrollY;
  let scrollNow = scrollY;
  window.addEventListener("scroll", () => { scrollY = window.scrollY; }, { passive: true });
  function setContentHeight(px) { spacer.style.height = Math.max(0, Math.round(px)) + "px"; }

  // ---- camera rig ------------------------------------------------------------------
  const rig = {
    offset: new THREE.Vector3(),      // extra camera offset (intro fly-in, dives)
    target: new THREE.Vector3(),
    look: new THREE.Vector3(),        // where the camera looks, relative to rest
    lookTarget: new THREE.Vector3(),
    parallax: reduceMotion ? 0 : 1,
    drift: 0, // set to 1 for a slight handheld-camera sway (off: it keeps the page from ever resting)
  };

  // ---- DOM objects in 3D -----------------------------------------------------------
  const objects = [];
  // Put an element into the scene. pose: {x, y, z} in px, {rx, ry, rz} in degrees.
  function addDom(el, pose = {}, opts = {}) {
    const obj = new CSS3DObject(el);
    // attach now, so the element can be measured before the first frame is drawn
    const cameraEl = css.domElement.firstChild.firstChild;
    if (el.parentNode !== cameraEl) cameraEl.appendChild(el);
    obj.scale.setScalar(PX);
    obj.userData.pose = { x: 0, y: 0, z: 0, rx: 0, ry: 0, rz: 0, s: 1, ...pose };
    obj.userData.now = { ...obj.userData.pose };
    obj.userData.speed = opts.speed || 7;
    if (opts.from && firstVisit && !reduceMotion) Object.assign(obj.userData.now, opts.from);
    applyPose(obj, obj.userData.now);
    (opts.parent || scene).add(obj);
    objects.push(obj);
    return obj;
  }
  function applyPose(obj, p) {
    obj.position.set(p.x * PX, p.y * PX, p.z * PX);
    obj.rotation.set(THREE.MathUtils.degToRad(p.rx), THREE.MathUtils.degToRad(p.ry), THREE.MathUtils.degToRad(p.rz));
    obj.scale.setScalar(PX * p.s);
  }
  function setPose(obj, pose, instant) {
    const cur = obj.userData.pose;
    let changed = false;
    for (const k in pose) if (cur[k] !== pose[k]) { cur[k] = pose[k]; changed = true; }
    if (!changed) return;
    dirty = true;
    if (instant || still) { Object.assign(obj.userData.now, cur); applyPose(obj, obj.userData.now); }
  }
  const KEYS = ["x", "y", "z", "rx", "ry", "rz", "s"];
  function easeObjects(dt) {
    let any = false;
    for (const obj of objects) {
      const { pose, now, speed } = obj.userData;
      const k = 1 - Math.exp(-speed * dt);
      let moving = false;
      for (const key of KEYS) {
        const d = pose[key] - now[key];
        if (Math.abs(d) > 0.01) { now[key] += d * k; moving = true; } else now[key] = pose[key];
      }
      if (moving) { applyPose(obj, now); any = true; }
    }
    return any;
  }

  // A physical slab behind an element: gives the paper/board real thickness.
  function slab(obj, w, h, { depth = 6, color = 0xe9dcc0, roughness = 0.9, z = -1 } = {}) {
    const mesh = new THREE.Mesh(
      new THREE.BoxGeometry(w, h, depth),
      new THREE.MeshStandardMaterial({ color, roughness, metalness: 0 })
    );
    mesh.position.z = z - depth / 2;
    obj.add(mesh);
    return mesh;
  }

  // A soft shadow that the element casts on the wall behind it.
  const shadowTex = makeShadowTexture();
  function shadow(obj, w, h, { dz = 46, opacity = 0.6, dx = 14, dy = -18 } = {}) {
    const mesh = new THREE.Mesh(
      new THREE.PlaneGeometry(w * 1.25, h * 1.25),
      new THREE.MeshBasicMaterial({ map: shadowTex, transparent: true, opacity, depthWrite: false, color: 0x000000 })
    );
    mesh.position.set(dx, dy, -dz);
    mesh.renderOrder = -1;
    obj.add(mesh);
    obj.userData.shadow = mesh;
    return mesh;
  }

  // Walk into a link: the camera dives towards it and the curtain falls, then we navigate.
  function diveTo(obj, href) {
    // Go straight away: a half-second camera dive on every click made the site feel slow.
    void obj;
    window.location.href = href;
  }
  // Coming back with the browser's Back button must not leave the curtain down.
  window.addEventListener("pageshow", (e) => {
    if (e.persisted) { curtain.classList.remove("down"); rig.target.set(0, 0, 0); rig.lookTarget.set(0, 0, 0); }
  });

  // ---- frame loop --------------------------------------------------------------------
  // Decorative animation (bulbs, dust, particles, turning columns) runs only while the
  // machine keeps up. On a slow or software-only GPU the stage goes "still": nothing
  // animates on its own and a frame is drawn only when something actually changes
  // (mouse, scroll, hover, a poster opening), so an idle page costs almost nothing.
  const hooks = [];
  const onFrame = (fn, { decor = false } = {}) => { fn.decor = decor; hooks.push(fn); };
  let running = true;
  let t = 0;
  let last = performance.now();
  let dirty = true;
  let still = reduceMotion;
  const lastCam = new THREE.Vector3(1e9, 0, 0);
  const lastLook = new THREE.Vector3();
  const perf = { since: 0, n: 0, sum: 0, level: lite ? 1 : 0 };

  // Keep the laptop cool: draw at most 30 frames a second, and once nobody has
  // touched the page for a few seconds, stop the decorative motion (dust, bulbs,
  // turning columns) so the GPU can rest. Any mouse move, scroll or key wakes it.
  const FRAME_MS = 1000 / 30;
  const IDLE_MS = 6000;
  let lastDraw = 0;
  let lastInput = performance.now();
  const wake = () => { lastInput = performance.now(); };
  ["pointermove", "pointerdown", "wheel", "scroll", "keydown", "touchstart"].forEach((ev) =>
    window.addEventListener(ev, wake, { passive: true }));
  const idle = () => performance.now() - lastInput > IDLE_MS;

  function update(dt) {
    t += dt;
    const k = 1 - Math.exp(-3 * dt);
    // ease towards targets, then snap, so the page comes fully to rest (nothing creeps)
    const ease = (now, target, kk, eps) => (Math.abs(target - now) < eps ? target : now + (target - now) * kk);
    pointer.x = ease(pointer.x, pointer.tx, k, 1e-4);
    pointer.y = ease(pointer.y, pointer.ty, k, 1e-4);
    scrollNow = ease(scrollNow, scrollY, 1 - Math.exp(-10 * dt), 0.1);
    const kr = 1 - Math.exp(-4 * dt);
    for (const ax of ["x", "y", "z"]) {
      rig.offset[ax] = ease(rig.offset[ax], rig.target[ax], kr, 1e-4);
      rig.look[ax] = ease(rig.look[ax], rig.lookTarget[ax], kr, 1e-4);
    }
    const sy = -scrollNow * PX;
    camera.position.set(
      pointer.x * 0.55 * rig.parallax + rig.offset.x,
      sy - pointer.y * 0.35 * rig.parallax + rig.offset.y,
      view.baseZ + rig.offset.z
    );
    const look = new THREE.Vector3(rig.look.x + pointer.x * 0.12 * rig.parallax, sy + rig.look.y, rig.look.z);
    camera.lookAt(look);
    let changed = !camera.position.equals(lastCam) || !look.equals(lastLook);
    lastCam.copy(camera.position);
    lastLook.copy(look);
    if (easeObjects(dt)) changed = true;
    const resting = still || idle();
    for (const fn of hooks) {
      if (resting && fn.decor) continue;
      if (fn(dt, t) !== false && fn.decor) changed = true; // decorative hooks animate every frame
    }
    return changed;
  }

  function render() {
    gl.render(scene, camera);
    css.render(scene, camera);
  }

  function frame(now) {
    if (!running) return;
    requestAnimationFrame(frame);
    if (now - lastDraw < FRAME_MS - 2) return;
    lastDraw = now;
    const dt = Math.min((now - last) / 1000, 0.1);
    last = now;
    const changed = update(dt);
    if (changed || dirty) {
      const t0 = performance.now();
      render();
      watchPerf(dt, performance.now() - t0);
      dirty = false;
    }
  }

  // After a short warm-up, watch how long frames take and step quality down if needed.
  function watchPerf(dt, renderMs) {
    if (perf.level >= 2) return;
    perf.since += dt;
    if (perf.since < 0.8) return; // shaders compiling, textures uploading
    perf.n++;
    perf.sum += Math.max(dt * 1000, renderMs);
    perf.win = (perf.win || 0) + dt;
    if (perf.n < 3 || (perf.win < 0.8 && perf.n < 24)) return; // judge ~0.8 s at a time
    const avg = perf.sum / perf.n;
    perf.n = 0;
    perf.sum = 0;
    perf.win = 0;
    if (avg < 50) return; // frames are capped at 30 a second (33 ms), so only step down when they run well behind
    perf.level++;
    if (perf.level === 1) {
      lite = true;
      gl.setPixelRatio(0.75);
      gl.setSize(view.w, view.h, false);
      html.classList.add("stage-lite");
    } else {
      setStill();
    }
  }
  function setStill() {
    still = true;
    perf.level = 2;
    // finish every move at once; from now on things jump straight to where they go
    for (const obj of objects) { Object.assign(obj.userData.now, obj.userData.pose); applyPose(obj, obj.userData.now); }
    rig.offset.copy(rig.target);
    rig.look.copy(rig.lookTarget);
    html.classList.add("stage-still");
    dirty = true;
  }

  document.addEventListener("visibilitychange", () => {
    if (document.hidden) running = false;
    else if (!running) { running = true; last = performance.now(); dirty = true; requestAnimationFrame(frame); }
  });
  // If the GPU drops the WebGL context (driver reset, GPU too busy), keep the page's real
  // content on screen and redraw the room when the context comes back.
  canvas.addEventListener("webglcontextlost", (e) => {
    e.preventDefault();
    try { navigator.sendBeacon("/client-log", "webgl context lost on " + location.pathname); } catch (err) { /* ignore */ }
  });
  canvas.addEventListener("webglcontextrestored", () => { dirty = true; });
  window.addEventListener("pointermove", () => { if (still) dirty = true; }, { passive: true });

  function start() {
    if (!firstVisit) { rig.offset.copy(rig.target); rig.look.copy(rig.lookTarget); }
    resize();
    update(0);
    render();
    requestAnimationFrame(() => html.classList.add("stage-ready"));
    requestAnimationFrame(frame);
  }

  return {
    THREE, scene, camera, gl, css, view, pointer, rig, objects,
    get lite() { return lite; },
    get still() { return still; },
    get time() { return t; },
    invalidate() { dirty = true; },
    setStill,
    addDom, setPose, slab, shadow, diveTo, onFrame, onResize: (fn) => resizeHooks.push(fn),
    setContentHeight, start, resize,
  };
}

function makeShadowTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 128;
  const ctx = c.getContext("2d");
  ctx.filter = "blur(14px)";
  ctx.fillStyle = "rgba(0,0,0,0.9)";
  ctx.fillRect(26, 26, 76, 76);
  const tex = new THREE.CanvasTexture(c);
  return tex;
}

// ---- shared helpers for the page scenes ---------------------------------------------

// A little human wobble: the same element always gets the same small tilt.
export function wobble(seed, range = 2.5) {
  const x = Math.sin(seed * 12.9898 + 78.233) * 43758.5453;
  return ((x - Math.floor(x)) * 2 - 1) * range;
}

// Load a texture, resolving to null instead of failing.
const loader = new THREE.TextureLoader();
export function loadTexture(url) {
  return new Promise((resolve) => {
    loader.load(url, (tex) => { tex.colorSpace = THREE.SRGBColorSpace; tex.anisotropy = 4; resolve(tex); }, undefined, () => resolve(null));
  });
}

// Classic posters (frames of the original login collage) plus popular films from TMDB.
export async function posterUrls(limit = 24) {
  const classics = [0, 1, 2, 3, 4, 5].map((i) => `/static/images/classics/${i}.jpg`);
  let popular = [];
  try {
    const res = await fetch("/poster-wall.json");
    if (res.ok) popular = ((await res.json()).posters || []).map((p) => `/tmdb-img/w342/${p.file}`);
  } catch (e) { /* offline: classics only */ }
  const out = [];
  let pi = 0;
  let ci = 0;
  for (let i = 0; i < limit; i++) {
    // a classic every few posters, like a wall that has been pasted over for years
    if (i % 4 === 0 || !popular.length) out.push(classics[ci++ % classics.length]);
    else out.push(popular[pi++ % popular.length]);
  }
  return out;
}
