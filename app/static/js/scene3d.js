// CineMatch 3D world (Three.js).
//
// One full-screen WebGL canvas sits behind every page: a dark cinema space with
// spinning film reels, running film strips, a projector beam and mood particles
// (confetti, hearts, sparks, rain, embers, stars). On result pages the posters on
// the page float in the background as 3D cards. The camera follows the mouse and
// the page scroll, so the flat page sits in front of a real 3D scene.
//
// Rules this file keeps:
//  * The canvas never takes clicks (pointer-events: none), so every tile and
//    button stays clickable.
//  * It is an extra layer only. If WebGL, the module or a texture fails, the
//    page works exactly as before.
//  * It stays light on laptops without a dedicated GPU: capped pixel ratio, a
//    "lite" mode (fewer particles, 30fps) when the GPU is slow or software-only,
//    paused when the tab is hidden, and a still frame for reduced-motion users.
//
// Three.js is vendored at /static/vendor/three.module.min.js and mapped to
// "three" by the import map in base.html.

import * as THREE from "three";

const body = document.body;
const MOODS = ["happy", "romantic", "thrilling", "sad", "intense", "tired"];
const mood = MOODS.find((m) => body.classList.contains(m + "-mode")) || "default";
const isChat = body.classList.contains("chat-body");
const reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
const isSmall = window.matchMedia("(max-width: 768px)").matches;
const finePointer = window.matchMedia("(hover: hover) and (pointer: fine)").matches;

// ---- mood themes -----------------------------------------------------------
// sprite: particle shape · vel: drift in units/second (x, y) · sway: side-to-side
// twinkle: 0..1 brightness pulse · size: [min, max] particle size
const THEMES = {
  default:   { colors: ["#ff5d73", "#ffb347", "#9b8cff", "#ffffff"], sprite: "dot",    vel: [0, 0.18],  sway: 0.25, twinkle: 0.6, size: [0.6, 1.5] },
  happy:     { colors: ["#2ecc71", "#ffd166", "#ff5d73", "#4cc9f0", "#ffffff"], sprite: "square", vel: [0, -0.9], sway: 0.9, twinkle: 0.15, size: [0.6, 1.2] },
  romantic:  { colors: ["#ff4d6d", "#ff8fa3", "#ffccd5"], sprite: "heart",  vel: [0, 0.55],  sway: 0.6,  twinkle: 0.25, size: [0.9, 2.1] },
  thrilling: { colors: ["#ffc107", "#fff3b0", "#ffffff"], sprite: "star",   vel: [0, 0.05],  sway: 0.1,  twinkle: 1.0,  size: [0.7, 1.8], flash: true },
  sad:       { colors: ["#3fa7d6", "#a9d6ff", "#7fb8e6"], sprite: "streak", vel: [-0.5, -7], sway: 0,    twinkle: 0.1,  size: [1.0, 2.2] },
  intense:   { colors: ["#ff6b35", "#ffb347", "#ff3d00"], sprite: "dot",    vel: [0, 1.7],   sway: 0.6,  twinkle: 0.9,  size: [0.5, 1.4] },
  tired:     { colors: ["#9b8cff", "#d9d4ff", "#ffffff"], sprite: "star",   vel: [0, 0.04],  sway: 0.08, twinkle: 1.0,  size: [0.6, 1.6], moon: true },
};
const theme = THEMES[mood];
const accent = new THREE.Color(theme.colors[0]);
const accent2 = new THREE.Color(theme.colors[1]);

// ---- renderer ----------------------------------------------------------------
// Probe for WebGL2 (what Three.js needs) before building anything, so browsers
// without it skip the 3D layer quietly. A hardware context gets the full scene;
// a slow software-only one still runs, but in lite mode.
function hasWebGL2(caveat) {
  try {
    const gl = document.createElement("canvas").getContext("webgl2", { failIfMajorPerformanceCaveat: caveat });
    if (!gl) return false;
    const lose = gl.getExtension("WEBGL_lose_context");
    if (lose) lose.loseContext();
    return true;
  } catch (e) {
    return false;
  }
}

function makeRenderer(canvas) {
  const fast = hasWebGL2(true);
  if (!fast && !hasWebGL2(false)) return null;
  try {
    const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: false, powerPreference: "low-power" });
    return { renderer, lite: !fast };
  } catch (e) {
    return null;
  }
}

const canvas = document.createElement("canvas");
canvas.id = "cm-3d";
canvas.setAttribute("aria-hidden", "true");
const made = makeRenderer(canvas);
if (made) start(made.renderer, made.lite || isSmall);

function start(renderer, lite) {
  body.prepend(canvas);
  document.documentElement.classList.add("has-3d");

  const maxRatio = () => (lite ? 0.75 : Math.min(window.devicePixelRatio || 1, 1.5));
  renderer.setPixelRatio(maxRatio());
  renderer.setSize(window.innerWidth, window.innerHeight, false);
  renderer.setClearColor(0x000000, 0);
  renderer.outputColorSpace = THREE.SRGBColorSpace;

  const scene = new THREE.Scene();
  scene.fog = new THREE.FogExp2(0x0d0d14, 0.028);
  const camera = new THREE.PerspectiveCamera(55, window.innerWidth / window.innerHeight, 0.1, 120);
  camera.position.set(0, 0, 12);

  // lights
  scene.add(new THREE.AmbientLight(0xffffff, 0.35));
  const key = new THREE.PointLight(accent, 90, 0, 2);
  key.position.set(9, 6, 4);
  const rim = new THREE.PointLight(accent2, 60, 0, 2);
  rim.position.set(-10, -5, -4);
  const sun = new THREE.DirectionalLight(0xffffff, 0.5);
  sun.position.set(-4, 8, 10);
  scene.add(key, rim, sun);

  const world = new THREE.Group(); // everything that scrolls with the page
  scene.add(world);

  // ---- film reels --------------------------------------------------------------
  const reels = [];
  const reelSpots = isChat
    ? [[-13, 4, -14, 1.0], [13, -5, -18, 1.2]]
    : [[-12, 4.5, -10, 1.0], [12.5, -3, -14, 1.3], [-6, -11, -22, 1.6], [10, 9, -30, 1.8]];
  reelSpots.slice(0, isSmall ? 2 : 4).forEach(([x, y, z, s], i) => {
    const reel = makeReel();
    reel.position.set(x, y, z);
    reel.scale.setScalar(s);
    reel.rotation.set(0.3 * (i % 2 ? -1 : 1), 0.5 * (i % 2 ? 1 : -1), 0);
    reel.userData = { spin: (i % 2 ? -1 : 1) * (0.25 + 0.1 * i), bob: i * 1.7, y };
    world.add(reel);
    reels.push(reel);
  });

  // ---- running film strips -----------------------------------------------------
  const strips = [];
  const stripTex = makeFilmTexture();
  const stripSpots = isChat ? [[0, -6, -24, 0.18]] : [[0, -4, -20, 0.22], [2, 8, -32, -0.15]];
  stripSpots.slice(0, isSmall ? 1 : 2).forEach(([x, y, z, tilt], i) => {
    const tex = stripTex.clone();
    tex.needsUpdate = true;
    tex.wrapS = THREE.RepeatWrapping;
    tex.repeat.set(5, 1);
    const geo = new THREE.PlaneGeometry(70, 2.6, 140, 1);
    const pos = geo.attributes.position;
    for (let v = 0; v < pos.count; v++) {
      const px = pos.getX(v);
      pos.setZ(v, Math.sin(px * 0.12 + i) * 3.2);
      pos.setY(v, pos.getY(v) + Math.cos(px * 0.08 + i * 2) * 1.2);
    }
    geo.computeVertexNormals();
    const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: isChat ? 0.35 : 0.6, side: THREE.DoubleSide, depthWrite: false });
    const strip = new THREE.Mesh(geo, mat);
    strip.position.set(x, y, z);
    strip.rotation.set(-0.25, 0.15 * (i ? -1 : 1), tilt);
    strip.userData = { speed: i ? -0.035 : 0.05 };
    world.add(strip);
    strips.push(strip);
  });

  // ---- projector beam ----------------------------------------------------------
  const beam = makeBeam(new THREE.Vector3(-16, 13, -16), new THREE.Vector3(6, -4, -26), accent2);
  world.add(beam);

  // ---- tired: a moon ------------------------------------------------------------
  if (theme.moon) {
    const moon = new THREE.Mesh(
      new THREE.SphereGeometry(3, 32, 24),
      new THREE.MeshStandardMaterial({ color: 0xe8e4ff, emissive: 0x6c5ce7, emissiveIntensity: 0.25, roughness: 0.9 })
    );
    moon.position.set(13, 8, -34);
    world.add(moon);
  }

  // ---- mood particles ------------------------------------------------------------
  const BOUNDS = { x: 30, y: 20, zNear: 6, zFar: -45 };
  let count = isChat ? 380 : 900;
  if (isSmall) count = Math.round(count * 0.45);
  const particles = makeParticles(count, theme, BOUNDS);
  world.add(particles.points);
  if (lite) particles.points.geometry.setDrawRange(0, Math.round(count * 0.5));

  // ---- posters from the page (results pages) -----------------------------------
  const posters = [];
  loadPosters(world, posters);

  // ---- input: mouse parallax + page scroll ---------------------------------------
  const pointer = { x: 0, y: 0, tx: 0, ty: 0 };
  if (finePointer) {
    window.addEventListener("pointermove", (e) => {
      pointer.tx = (e.clientX / window.innerWidth) * 2 - 1;
      pointer.ty = (e.clientY / window.innerHeight) * 2 - 1;
    }, { passive: true });
  }
  let scrollTarget = 0;
  let scrollNow = 0;
  const readScroll = () => { scrollTarget = window.scrollY || 0; };
  window.addEventListener("scroll", readScroll, { passive: true });
  readScroll();

  let resizeTimer;
  window.addEventListener("resize", () => {
    clearTimeout(resizeTimer);
    resizeTimer = setTimeout(() => {
      camera.aspect = window.innerWidth / window.innerHeight;
      camera.updateProjectionMatrix();
      renderer.setSize(window.innerWidth, window.innerHeight, false);
      particles.setScale(renderer.getPixelRatio());
      if (!running) renderer.render(scene, camera);
    }, 120);
  });

  // ---- thrilling: lightning flashes ----------------------------------------------
  let flash = 0;
  let nextFlash = 2 + Math.random() * 3;

  // ---- frame loop -----------------------------------------------------------------
  let last = performance.now();
  const tick = () => { const now = performance.now(); const d = (now - last) / 1000; last = now; return d; };
  let t = 0;
  let running = !reduceMotion;
  let frameSkip = lite ? 2 : 1; // lite mode draws every 2nd frame (~30fps)
  let frameNo = 0;
  // adaptive quality: watch the real frame time and back off if the machine struggles
  const perf = { samples: 0, total: 0, stage: lite ? 1 : 0 };

  function update(dt) {
    t += dt;
    pointer.x += (pointer.tx - pointer.x) * Math.min(1, dt * 3);
    pointer.y += (pointer.ty - pointer.y) * Math.min(1, dt * 3);
    scrollNow += (scrollTarget - scrollNow) * Math.min(1, dt * 4);

    const drift = finePointer ? 0 : Math.sin(t * 0.2) * 0.6;
    camera.position.x = pointer.x * 1.6 + drift;
    camera.position.y = -pointer.y * 1.0;
    camera.lookAt(0, 0, -12);
    // scrolling travels down through the scene and slightly turns it
    world.position.y = scrollNow * 0.006;
    world.rotation.y = scrollNow * -0.00012;

    reels.forEach((r) => {
      r.rotation.z += r.userData.spin * dt;
      r.position.y = r.userData.y + Math.sin(t * 0.5 + r.userData.bob) * 0.4;
    });
    strips.forEach((s) => { s.material.map.offset.x += s.userData.speed * dt; });
    beam.material.uniforms.uTime.value = t;
    particles.update(dt, t);
    posters.forEach((p, i) => {
      p.quaternion.copy(camera.quaternion);
      p.position.y = p.userData.y + Math.sin(t * 0.4 + i) * 0.5;
      p.material.opacity = Math.min(p.userData.max, p.material.opacity + dt * 0.4);
    });

    if (theme.flash) {
      nextFlash -= dt;
      if (nextFlash <= 0) { flash = 1; nextFlash = 3 + Math.random() * 5; }
      flash = Math.max(0, flash - dt * 2.5);
      key.intensity = 90 + flash * 500;
    }
  }

  function frame() {
    if (!running) return;
    requestAnimationFrame(frame);
    const dt = Math.min(tick(), 0.1);
    frameNo++;
    watchPerf(dt);
    if (frameNo % frameSkip) { pendingDt += dt; return; }
    update(dt + pendingDt);
    pendingDt = 0;
    renderer.render(scene, camera);
  }
  let pendingDt = 0;

  function watchPerf(dt) {
    if (perf.stage >= 2 || frameNo < 30) return; // skip the first frames (shader compile)
    perf.samples++;
    perf.total += dt;
    if (perf.samples < 90) return;
    const avg = (perf.total / perf.samples) * 1000;
    perf.samples = 0;
    perf.total = 0;
    if (perf.stage === 0 && avg > 30) {
      // slow: go lite
      perf.stage = 1;
      lite = true;
      frameSkip = 2;
      renderer.setPixelRatio(0.75);
      renderer.setSize(window.innerWidth, window.innerHeight, false);
      particles.setScale(0.75);
      particles.points.geometry.setDrawRange(0, Math.round(count * 0.5));
    } else if (perf.stage === 1 && avg > 55) {
      // still too slow: keep a still frame and stop animating
      perf.stage = 2;
      stop();
      renderer.render(scene, camera);
    }
  }

  function stop() { running = false; }
  function resume() {
    if (running || reduceMotion || perf.stage >= 2) return;
    running = true;
    tick();
    requestAnimationFrame(frame);
  }

  document.addEventListener("visibilitychange", () => (document.hidden ? stop() : resume()));
  canvas.addEventListener("webglcontextlost", (e) => { e.preventDefault(); stop(); canvas.style.display = "none"; });

  particles.setScale(renderer.getPixelRatio());
  update(0.016);
  renderer.render(scene, camera);
  requestAnimationFrame(() => canvas.classList.add("ready"));
  if (running) requestAnimationFrame(frame);

  // let the page's own scripts (and tests) see what is running
  window.cinematch3d = { mood, get lite() { return lite; }, get running() { return running; }, particles: count, posters };
}

// ---- builders ---------------------------------------------------------------------

function makeReel() {
  const g = new THREE.Group();
  const metal = new THREE.MeshStandardMaterial({ color: 0x9a9ab0, metalness: 0.75, roughness: 0.3, emissive: accent, emissiveIntensity: 0.12 });
  const film = new THREE.MeshStandardMaterial({ color: 0x15151d, metalness: 0.3, roughness: 0.55, side: THREE.DoubleSide });
  const rimGeo = new THREE.TorusGeometry(2, 0.11, 8, 48);
  [-0.22, 0.22].forEach((z) => {
    const r = new THREE.Mesh(rimGeo, metal);
    r.position.z = z;
    g.add(r);
    // spokes on each side plate
    for (let i = 0; i < 5; i++) {
      const a = (i / 5) * Math.PI * 2;
      const spoke = new THREE.Mesh(new THREE.BoxGeometry(0.22, 1.55, 0.06), metal);
      spoke.position.set(Math.cos(a) * 1.2, Math.sin(a) * 1.2, z);
      spoke.rotation.z = a - Math.PI / 2;
      g.add(spoke);
    }
  });
  const roll = new THREE.Mesh(new THREE.CylinderGeometry(1.35, 1.35, 0.36, 40, 1, true), film);
  roll.rotation.x = Math.PI / 2;
  const rollFace = new THREE.Mesh(new THREE.RingGeometry(0.45, 1.35, 40), film);
  const hub = new THREE.Mesh(new THREE.CylinderGeometry(0.38, 0.38, 0.6, 20), metal);
  hub.rotation.x = Math.PI / 2;
  g.add(roll, rollFace, hub);
  return g;
}

function makeFilmTexture() {
  const c = document.createElement("canvas");
  c.width = 512;
  c.height = 64;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#0b0b10";
  ctx.fillRect(0, 0, 512, 64);
  // sprocket holes
  ctx.fillStyle = "rgba(255,255,255,0.55)";
  for (let x = 4; x < 512; x += 16) {
    roundRect(ctx, x, 4, 8, 6, 2);
    roundRect(ctx, x, 54, 8, 6, 2);
  }
  // frames, tinted with the mood colours
  for (let i = 0; i < 4; i++) {
    const x = 6 + i * 128;
    const grad = ctx.createLinearGradient(x, 14, x + 116, 50);
    grad.addColorStop(0, theme.colors[i % theme.colors.length] + "cc");
    grad.addColorStop(1, theme.colors[(i + 1) % theme.colors.length] + "55");
    ctx.fillStyle = grad;
    ctx.fillRect(x, 14, 116, 36);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.colorSpace = THREE.SRGBColorSpace;
  return tex;
}

function roundRect(ctx, x, y, w, h, r) {
  ctx.beginPath();
  ctx.moveTo(x + r, y);
  ctx.arcTo(x + w, y, x + w, y + h, r);
  ctx.arcTo(x + w, y + h, x, y + h, r);
  ctx.arcTo(x, y + h, x, y, r);
  ctx.arcTo(x, y, x + w, y, r);
  ctx.fill();
}

// A soft additive light cone from `from` towards `to`.
function makeBeam(from, to, color) {
  const length = from.distanceTo(to);
  const geo = new THREE.CylinderGeometry(0.15, 7, length, 40, 1, true);
  geo.translate(0, -length / 2, 0); // narrow end at the origin, cone points down -Y
  const mat = new THREE.ShaderMaterial({
    uniforms: { uColor: { value: color.clone() }, uTime: { value: 0 }, uLen: { value: length } },
    vertexShader: `
      varying float vAlong; varying vec3 vN; varying vec3 vView;
      uniform float uLen;
      void main() {
        vAlong = -position.y / uLen;
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        vN = normalize(normalMatrix * normal);
        vView = normalize(-mv.xyz);
        gl_Position = projectionMatrix * mv;
      }`,
    fragmentShader: `
      varying float vAlong; varying vec3 vN; varying vec3 vView;
      uniform vec3 uColor; uniform float uTime;
      void main() {
        float edge = pow(abs(dot(vN, vView)), 1.6);
        float fade = pow(1.0 - vAlong, 1.4);
        float flicker = 0.92 + 0.08 * sin(uTime * 9.0) * sin(uTime * 3.7);
        gl_FragColor = vec4(uColor, edge * fade * 0.16 * flicker);
      }`,
    transparent: true,
    depthWrite: false,
    blending: THREE.AdditiveBlending,
    side: THREE.DoubleSide,
  });
  const mesh = new THREE.Mesh(geo, mat);
  mesh.position.copy(from);
  const dir = to.clone().sub(from).normalize();
  mesh.quaternion.setFromUnitVectors(new THREE.Vector3(0, -1, 0), dir);
  return mesh;
}

function spriteTexture(kind) {
  const s = 64;
  const c = document.createElement("canvas");
  c.width = c.height = s;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff";
  if (kind === "dot") {
    const g = ctx.createRadialGradient(32, 32, 0, 32, 32, 32);
    g.addColorStop(0, "rgba(255,255,255,1)");
    g.addColorStop(0.35, "rgba(255,255,255,0.55)");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, s, s);
  } else if (kind === "square") {
    ctx.translate(32, 32);
    ctx.rotate(0.5);
    roundRect(ctx, -12, -8, 24, 16, 3);
  } else if (kind === "heart") {
    ctx.beginPath();
    ctx.moveTo(32, 54);
    ctx.bezierCurveTo(4, 36, 6, 10, 22, 10);
    ctx.bezierCurveTo(28, 10, 32, 15, 32, 20);
    ctx.bezierCurveTo(32, 15, 36, 10, 42, 10);
    ctx.bezierCurveTo(58, 10, 60, 36, 32, 54);
    ctx.fill();
  } else if (kind === "star") {
    const g = ctx.createRadialGradient(32, 32, 0, 32, 32, 14);
    g.addColorStop(0, "rgba(255,255,255,1)");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, s, s);
    ctx.fillStyle = "rgba(255,255,255,0.9)";
    ctx.beginPath();
    ctx.moveTo(32, 2); ctx.lineTo(35, 29); ctx.lineTo(62, 32); ctx.lineTo(35, 35);
    ctx.lineTo(32, 62); ctx.lineTo(29, 35); ctx.lineTo(2, 32); ctx.lineTo(29, 29);
    ctx.closePath();
    ctx.fill();
  } else if (kind === "streak") {
    const g = ctx.createLinearGradient(0, 0, 0, s);
    g.addColorStop(0, "rgba(255,255,255,0)");
    g.addColorStop(1, "rgba(255,255,255,0.9)");
    ctx.fillStyle = g;
    ctx.fillRect(30, 0, 3, s);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.flipY = false; // gl_PointCoord starts at the top, like the canvas
  return tex;
}

function makeParticles(count, th, B) {
  const pos = new Float32Array(count * 3);
  const col = new Float32Array(count * 3);
  const size = new Float32Array(count);
  const phase = new Float32Array(count);
  const speed = new Float32Array(count);
  const palette = th.colors.map((c) => new THREE.Color(c));
  for (let i = 0; i < count; i++) {
    pos[i * 3] = (Math.random() * 2 - 1) * B.x;
    pos[i * 3 + 1] = (Math.random() * 2 - 1) * B.y;
    pos[i * 3 + 2] = B.zFar + Math.random() * (B.zNear - B.zFar);
    const c = palette[i % palette.length];
    col[i * 3] = c.r; col[i * 3 + 1] = c.g; col[i * 3 + 2] = c.b;
    size[i] = th.size[0] + Math.random() * (th.size[1] - th.size[0]);
    phase[i] = Math.random();
    speed[i] = 0.6 + Math.random() * 0.8;
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3).setUsage(THREE.DynamicDrawUsage));
  geo.setAttribute("aColor", new THREE.BufferAttribute(col, 3));
  geo.setAttribute("aSize", new THREE.BufferAttribute(size, 1));
  geo.setAttribute("aPhase", new THREE.BufferAttribute(phase, 1));
  const mat = new THREE.ShaderMaterial({
    uniforms: {
      uMap: { value: spriteTexture(th.sprite) },
      uTime: { value: 0 },
      uScale: { value: 100 },
      uTwinkle: { value: th.twinkle },
      uOpacity: { value: isChat ? 0.55 : 0.9 },
    },
    vertexShader: `
      attribute vec3 aColor; attribute float aSize; attribute float aPhase;
      uniform float uTime; uniform float uScale; uniform float uTwinkle;
      varying vec3 vColor; varying float vAlpha;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        float d = -mv.z;
        gl_PointSize = aSize * uScale / max(d, 0.5);
        gl_Position = projectionMatrix * mv;
        float tw = 1.0 - uTwinkle * 0.5 * (1.0 + sin(uTime * 2.2 + aPhase * 6.2831));
        vAlpha = tw * smoothstep(0.5, 4.0, d) * (1.0 - 0.85 * smoothstep(18.0, 55.0, d));
        vColor = aColor;
      }`,
    fragmentShader: `
      uniform sampler2D uMap; uniform float uOpacity;
      varying vec3 vColor; varying float vAlpha;
      void main() {
        vec4 t = texture2D(uMap, gl_PointCoord);
        float a = t.a * vAlpha * uOpacity;
        if (a < 0.01) discard;
        gl_FragColor = vec4(vColor * t.rgb, a);
      }`,
    transparent: true,
    depthWrite: false,
    blending: th.sprite === "dot" || th.sprite === "star" ? THREE.AdditiveBlending : THREE.NormalBlending,
  });
  const points = new THREE.Points(geo, mat);
  points.frustumCulled = false;
  const [vx, vy] = th.vel;
  return {
    points,
    setScale(ratio) {
      mat.uniforms.uScale.value = 120 * ratio * (window.innerHeight / 900);
    },
    update(dt, t) {
      mat.uniforms.uTime.value = t;
      const a = geo.attributes.position;
      const p = a.array;
      for (let i = 0; i < count; i++) {
        const k = i * 3;
        const sp = speed[i];
        p[k] += (vx * sp + Math.sin(t * 0.6 + phase[i] * 6.28) * th.sway) * dt;
        p[k + 1] += vy * sp * dt;
        if (p[k + 1] > B.y) p[k + 1] -= 2 * B.y;
        else if (p[k + 1] < -B.y) p[k + 1] += 2 * B.y;
        if (p[k] > B.x) p[k] -= 2 * B.x;
        else if (p[k] < -B.x) p[k] += 2 * B.x;
      }
      a.needsUpdate = true;
    },
  };
}

// Float up to 10 posters from the page's results grid as 3D cards.
function loadPosters(world, posters) {
  const imgs = [...document.querySelectorAll(".movie-card .poster img")]
    .map((img) => img.getAttribute("src") || "")
    .filter((src) => src.includes("image.tmdb.org"))
    .slice(0, isSmall ? 5 : 10);
  if (!imgs.length) return;
  const loader = new THREE.TextureLoader();
  loader.setCrossOrigin("anonymous");
  const geo = new THREE.PlaneGeometry(2.4, 3.6);
  imgs.forEach((src, i) => {
    loader.load(
      src.replace("/w342/", "/w185/"),
      (tex) => {
        tex.colorSpace = THREE.SRGBColorSpace;
        const mat = new THREE.MeshBasicMaterial({ map: tex, transparent: true, opacity: 0, side: THREE.DoubleSide, depthWrite: false });
        const card = new THREE.Mesh(geo, mat);
        const a = (i / imgs.length) * Math.PI * 2;
        const y = ((i % 3) - 1) * 5 - (i / imgs.length) * 6;
        card.position.set(Math.cos(a) * 15, y, -22 + Math.sin(a) * 8);
        card.userData = { y, max: 0.32 };
        world.add(card);
        posters.push(card);
      },
      undefined,
      () => {} // a blocked or missing poster just isn't shown
    );
  });
}
