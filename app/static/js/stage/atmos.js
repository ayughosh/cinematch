// The room the interface lives in: a painted brick wall, warm lamps, dust in the
// light, posters pasted on the wall, and the mood particles from the old site.
import { THREE, PX, loadTexture, wobble, reduceMotion } from "./core.js";

export const WALL_Z = -60; // px behind the HTML layer

// ---- the wall --------------------------------------------------------------------
function brickCanvas() {
  const c = document.createElement("canvas");
  c.width = c.height = 512;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#17110e";
  ctx.fillRect(0, 0, 512, 512);
  const rows = 16;
  const bh = 512 / rows;
  const bw = 512 / 4;
  let seed = 7;
  const rnd = () => ((seed = (seed * 16807) % 2147483647) / 2147483647);
  for (let r = 0; r < rows; r++) {
    const off = r % 2 ? bw / 2 : 0;
    for (let i = -1; i < 5; i++) {
      const x = i * bw + off;
      const shade = 34 + rnd() * 18;
      ctx.fillStyle = `rgb(${shade + 4 | 0},${shade * 0.8 | 0},${shade * 0.7 | 0})`;
      ctx.fillRect(x + 3, r * bh + 3, bw - 6, bh - 6);
      // worn paint and chips
      for (let k = 0; k < 10; k++) {
        ctx.fillStyle = `rgba(${rnd() > 0.5 ? "255,230,200" : "0,0,0"},${rnd() * 0.06})`;
        ctx.fillRect(x + 3 + rnd() * (bw - 10), r * bh + 3 + rnd() * (bh - 8), 2 + rnd() * 10, 1 + rnd() * 4);
      }
    }
  }
  // grime streaks
  for (let k = 0; k < 40; k++) {
    ctx.fillStyle = `rgba(0,0,0,${rnd() * 0.08})`;
    ctx.fillRect(rnd() * 512, 0, 1 + rnd() * 3, 512);
  }
  return c;
}

export function addRoom(stage, { warmth = 1, z = WALL_Z } = {}) {
  const { scene } = stage;
  const brick = brickCanvas();
  const map = new THREE.CanvasTexture(brick);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  const bump = new THREE.CanvasTexture(brick);
  bump.wrapS = bump.wrapT = THREE.RepeatWrapping;
  const SIZE = 9000; // px
  map.repeat.set(SIZE / 300, SIZE / 300);
  bump.repeat.copy(map.repeat);
  const wall = new THREE.Mesh(
    new THREE.PlaneGeometry(SIZE * PX, SIZE * PX),
    // matte paint: Lambert is much cheaper than PBR and looks the same on brick
    new THREE.MeshLambertMaterial(stage.lite ? { map } : { map, bumpMap: bump, bumpScale: 2.5 })
  );
  wall.position.set(0, -SIZE * PX * 0.3, z * PX);
  scene.add(wall);

  scene.add(new THREE.HemisphereLight(0xffe2c4, 0x140c08, 0.55 * warmth));
  // lamps above the wall, like the lights over a cinema's poster cases
  const lamps = [];
  [-0.38, 0, 0.38].forEach((fx, i) => {
    const spot = new THREE.SpotLight(0xffc98f, 0, 0, 0.75, 0.85, 1.4);
    spot.userData = { fx, i };
    scene.add(spot, spot.target);
    lamps.push(spot);
  });
  function placeLamps(view) {
    lamps.forEach((spot) => {
      const x = spot.userData.fx * view.w * PX;
      spot.position.set(x, view.h * 0.62 * PX, 4.5);
      spot.target.position.set(x * 1.1, -view.h * 0.15 * PX, z * PX);
      spot.intensity = 70 * warmth;
    });
  }
  stage.onResize(placeLamps);
  // lamps follow you down a tall page
  stage.onFrame(() => {
    const y = stage.camera.position.y;
    lamps.forEach((s) => { s.position.y = y + stage.view.h * 0.62 * PX; s.target.position.y = y - stage.view.h * 0.15 * PX; });
  });
  return { wall, lamps };
}

// ---- dust drifting through the lamp light -------------------------------------------
export function addDust(stage, count = 160) {
  const geo = new THREE.BufferGeometry();
  const pos = new Float32Array(count * 3);
  const spd = new Float32Array(count);
  for (let i = 0; i < count; i++) {
    pos[i * 3] = (Math.random() * 2 - 1) * 12;
    pos[i * 3 + 1] = (Math.random() * 2 - 1) * 8;
    pos[i * 3 + 2] = WALL_Z * PX + Math.random() * 5;
    spd[i] = 0.05 + Math.random() * 0.12;
  }
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  const mat = new THREE.PointsMaterial({ color: 0xffd7a8, size: 0.035, transparent: true, opacity: 0.55, depthWrite: false, blending: THREE.AdditiveBlending, map: dotTexture() });
  const pts = new THREE.Points(geo, mat);
  pts.frustumCulled = false;
  stage.scene.add(pts);
  if (reduceMotion) return pts;
  stage.onFrame((dt, t) => {
    const y0 = stage.camera.position.y;
    for (let i = 0; i < count; i++) {
      const k = i * 3;
      pos[k] += Math.sin(t * 0.3 + i) * 0.02 * dt;
      pos[k + 1] -= spd[i] * dt;
      if (pos[k + 1] < y0 - 8) pos[k + 1] += 16;
      if (pos[k + 1] > y0 + 8) pos[k + 1] -= 16;
    }
    geo.attributes.position.needsUpdate = true;
  }, { decor: true });
  return pts;
}

function dotTexture() {
  const c = document.createElement("canvas");
  c.width = c.height = 32;
  const ctx = c.getContext("2d");
  const g = ctx.createRadialGradient(16, 16, 0, 16, 16, 16);
  g.addColorStop(0, "rgba(255,255,255,1)");
  g.addColorStop(1, "rgba(255,255,255,0)");
  ctx.fillStyle = g;
  ctx.fillRect(0, 0, 32, 32);
  return new THREE.CanvasTexture(c);
}

// ---- posters pasted on the wall ----------------------------------------------------------
function tornEdge(seed) {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 192;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#000";
  ctx.fillRect(0, 0, 128, 192);
  ctx.fillStyle = "#fff";
  ctx.beginPath();
  const pts = [];
  const step = 6;
  for (let x = 0; x <= 128; x += step) pts.push([x, 2 + Math.abs(wobble(seed + x, 3))]);
  for (let y = 0; y <= 192; y += step) pts.push([126 - Math.abs(wobble(seed + y * 3, 2.5)), y]);
  for (let x = 128; x >= 0; x -= step) pts.push([x, 190 - Math.abs(wobble(seed + x * 7, 4))]);
  for (let y = 192; y >= 0; y -= step) pts.push([2 + Math.abs(wobble(seed + y * 5, 2.5)), y]);
  pts.forEach(([x, y], i) => (i ? ctx.lineTo(x, y) : ctx.moveTo(x, y)));
  ctx.fill();
  // one torn-off corner on some posters
  if (seed % 3 === 0) {
    ctx.fillStyle = "#000";
    ctx.beginPath();
    ctx.moveTo(128, 192);
    ctx.lineTo(128 - 30 - (seed % 20), 192);
    ctx.lineTo(128, 192 - 26 - (seed % 17));
    ctx.fill();
  }
  return new THREE.CanvasTexture(c);
}

function wrinkleTexture() {
  const c = document.createElement("canvas");
  c.width = 128;
  c.height = 192;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#808080";
  ctx.fillRect(0, 0, 128, 192);
  for (let k = 0; k < 26; k++) {
    ctx.strokeStyle = `rgba(${k % 2 ? 255 : 0},${k % 2 ? 255 : 0},${k % 2 ? 255 : 0},0.18)`;
    ctx.lineWidth = 1 + (k % 3);
    ctx.beginPath();
    const x = (k * 37) % 128;
    ctx.moveTo(x, 0);
    ctx.bezierCurveTo(x + 20, 60, x - 20, 120, x + 8, 192);
    ctx.stroke();
  }
  return new THREE.CanvasTexture(c);
}

// Paste posters across a region of the wall (px): {x0, x1, y0, y1}
export async function pastePosters(stage, urls, region, { size = 230, dim = 0.78 } = {}) {
  const textures = await Promise.all(urls.map(loadTexture));
  const usable = textures.filter(Boolean);
  if (!usable.length) return [];
  const edges = [3, 7, 12].map(tornEdge);
  const wrinkles = wrinkleTexture();
  const group = new THREE.Group();
  stage.scene.add(group);
  const meshes = [];
  const cellW = size * 0.92;
  const cellH = size * 1.42;
  let n = 0;
  for (let y = region.y1; y > region.y0 - cellH; y -= cellH * 0.86) {
    for (let x = region.x0; x < region.x1 + cellW; x += cellW * 0.9) {
      const tex = usable[n % usable.length];
      const seed = n * 3 + 1;
      const img = tex.image;
      const aspect = img && img.width && img.height ? img.width / img.height : 2 / 3;
      const h = size * 1.45 * (0.86 + Math.abs(wobble(seed, 0.16)));
      const w = Math.min(h * aspect, size * 1.3);
      const geo = new THREE.PlaneGeometry(w * PX, h * PX, 6, 8);
      // the paper lifts a little at the edges where the paste gave up
      const p = geo.attributes.position;
      for (let v = 0; v < p.count; v++) {
        const ex = Math.abs(p.getX(v)) / (w * PX / 2);
        const ey = Math.abs(p.getY(v)) / (h * PX / 2);
        p.setZ(v, Math.pow(Math.max(ex, ey), 6) * (0.04 + Math.abs(wobble(seed + v, 0.05))));
      }
      geo.computeVertexNormals();
      const mat = new THREE.MeshLambertMaterial({
        map: tex, alphaMap: edges[n % edges.length], alphaTest: 0.5,
        ...(stage.lite ? {} : { bumpMap: wrinkles, bumpScale: 1.2 }), color: new THREE.Color(dim, dim * 0.97, dim * 0.92),
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.set((x + wobble(seed + 1, 26)) * PX, (y + wobble(seed + 2, 22)) * PX, (WALL_Z + 2 + (n % 5) * 0.6) * PX);
      mesh.rotation.z = THREE.MathUtils.degToRad(wobble(seed + 3, 3.5));
      mesh.renderOrder = n;
      group.add(mesh);
      meshes.push(mesh);
      n++;
    }
  }
  return meshes;
}

// ---- mood particles (from the original mood GIF scenes) ------------------------------------
const THEMES = {
  happy:     { colors: ["#2ecc71", "#ffd166", "#ff5d73", "#4cc9f0", "#ffffff"], sprite: "square", vel: [0, -0.9], sway: 0.9, size: [0.7, 1.3] },
  romantic:  { colors: ["#ff4d6d", "#ff8fa3", "#ffccd5"], sprite: "heart", vel: [0, 0.5], sway: 0.6, size: [1.0, 2.2] },
  thrilling: { colors: ["#ffc107", "#fff3b0", "#ffffff"], sprite: "star", vel: [0, 0.05], sway: 0.1, size: [0.7, 1.8], twinkle: 1 },
  sad:       { colors: ["#7fb8e6", "#a9d6ff"], sprite: "streak", vel: [-0.5, -7], sway: 0, size: [1.0, 2.2] },
  intense:   { colors: ["#ff6b35", "#ffb347", "#ff3d00"], sprite: "dot", vel: [0, 1.6], sway: 0.6, size: [0.5, 1.4], twinkle: 0.9 },
  tired:     { colors: ["#c9c1ff", "#ffffff"], sprite: "star", vel: [0, 0.04], sway: 0.08, size: [0.6, 1.5], twinkle: 1 },
};

export function addMoodParticles(stage, mood, count = 420) {
  const th = THEMES[mood];
  if (!th) return null;
  const B = { x: 14, y: 9 };
  const pos = new Float32Array(count * 3);
  const col = new Float32Array(count * 3);
  const size = new Float32Array(count);
  const phase = new Float32Array(count);
  const palette = th.colors.map((c) => new THREE.Color(c));
  for (let i = 0; i < count; i++) {
    pos[i * 3] = (Math.random() * 2 - 1) * B.x;
    pos[i * 3 + 1] = (Math.random() * 2 - 1) * B.y;
    pos[i * 3 + 2] = WALL_Z * PX + 0.1 + Math.random() * 4.5;
    const c = palette[i % palette.length];
    col.set([c.r, c.g, c.b], i * 3);
    size[i] = th.size[0] + Math.random() * (th.size[1] - th.size[0]);
    phase[i] = Math.random();
  }
  const geo = new THREE.BufferGeometry();
  geo.setAttribute("position", new THREE.BufferAttribute(pos, 3));
  geo.setAttribute("aColor", new THREE.BufferAttribute(col, 3));
  geo.setAttribute("aSize", new THREE.BufferAttribute(size, 1));
  geo.setAttribute("aPhase", new THREE.BufferAttribute(phase, 1));
  const mat = new THREE.ShaderMaterial({
    uniforms: { uMap: { value: sprite(th.sprite) }, uTime: { value: 0 }, uScale: { value: 60 }, uTwinkle: { value: th.twinkle || 0.2 } },
    vertexShader: `
      attribute vec3 aColor; attribute float aSize; attribute float aPhase;
      uniform float uTime; uniform float uScale; uniform float uTwinkle;
      varying vec3 vColor; varying float vAlpha;
      void main() {
        vec4 mv = modelViewMatrix * vec4(position, 1.0);
        gl_PointSize = aSize * uScale / max(-mv.z, 0.5);
        gl_Position = projectionMatrix * mv;
        vAlpha = 1.0 - uTwinkle * 0.5 * (1.0 + sin(uTime * 2.2 + aPhase * 6.2831));
        vColor = aColor;
      }`,
    fragmentShader: `
      uniform sampler2D uMap; varying vec3 vColor; varying float vAlpha;
      void main() {
        vec4 t = texture2D(uMap, gl_PointCoord);
        float a = t.a * vAlpha * 0.85;
        if (a < 0.02) discard;
        gl_FragColor = vec4(vColor * t.rgb, a);
      }`,
    transparent: true,
    depthWrite: false,
  });
  const pts = new THREE.Points(geo, mat);
  pts.frustumCulled = false;
  stage.scene.add(pts);
  stage.onResize((view) => { mat.uniforms.uScale.value = 60 * stage.gl.getPixelRatio() * (view.h / 800); });
  if (reduceMotion) return pts;
  stage.onFrame((dt, t) => {
    mat.uniforms.uTime.value = t;
    const y0 = stage.camera.position.y;
    for (let i = 0; i < count; i++) {
      const k = i * 3;
      pos[k] += (th.vel[0] + Math.sin(t * 0.6 + phase[i] * 6.28) * th.sway) * dt;
      pos[k + 1] += th.vel[1] * (0.6 + phase[i] * 0.8) * dt;
      if (pos[k + 1] > y0 + B.y) pos[k + 1] -= 2 * B.y;
      else if (pos[k + 1] < y0 - B.y) pos[k + 1] += 2 * B.y;
      if (pos[k] > B.x) pos[k] -= 2 * B.x;
      else if (pos[k] < -B.x) pos[k] += 2 * B.x;
    }
    geo.attributes.position.needsUpdate = true;
  }, { decor: true });
  return pts;
}

function sprite(kind) {
  const c = document.createElement("canvas");
  c.width = c.height = 64;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#fff";
  if (kind === "dot" || kind === "star") {
    const g = ctx.createRadialGradient(32, 32, 0, 32, 32, kind === "dot" ? 30 : 14);
    g.addColorStop(0, "rgba(255,255,255,1)");
    g.addColorStop(1, "rgba(255,255,255,0)");
    ctx.fillStyle = g;
    ctx.fillRect(0, 0, 64, 64);
    if (kind === "star") {
      ctx.fillStyle = "rgba(255,255,255,0.9)";
      ctx.beginPath();
      ctx.moveTo(32, 4); ctx.lineTo(35, 29); ctx.lineTo(60, 32); ctx.lineTo(35, 35);
      ctx.lineTo(32, 60); ctx.lineTo(29, 35); ctx.lineTo(4, 32); ctx.lineTo(29, 29);
      ctx.fill();
    }
  } else if (kind === "square") {
    ctx.translate(32, 32);
    ctx.rotate(0.5);
    ctx.fillRect(-12, -8, 24, 16);
  } else if (kind === "heart") {
    ctx.beginPath();
    ctx.moveTo(32, 54);
    ctx.bezierCurveTo(4, 36, 6, 10, 22, 10);
    ctx.bezierCurveTo(28, 10, 32, 15, 32, 20);
    ctx.bezierCurveTo(32, 15, 36, 10, 42, 10);
    ctx.bezierCurveTo(58, 10, 60, 36, 32, 54);
    ctx.fill();
  } else if (kind === "streak") {
    const g = ctx.createLinearGradient(0, 0, 0, 64);
    g.addColorStop(0, "rgba(255,255,255,0)");
    g.addColorStop(1, "rgba(255,255,255,0.9)");
    ctx.fillStyle = g;
    ctx.fillRect(30, 0, 3, 64);
  }
  const tex = new THREE.CanvasTexture(c);
  tex.flipY = false;
  return tex;
}

// A curved brick wall around the camera (the poster gallery stands inside it).
// radius and height in px; the wall's axis passes through (0, y, cz) in px.
export function addCurvedWall(stage, { radius, cz, height = 4000, arc = 220 }) {
  const brick = brickCanvas();
  const map = new THREE.CanvasTexture(brick);
  map.colorSpace = THREE.SRGBColorSpace;
  map.wrapS = map.wrapT = THREE.RepeatWrapping;
  const bump = new THREE.CanvasTexture(brick);
  bump.wrapS = bump.wrapT = THREE.RepeatWrapping;
  const arcRad = THREE.MathUtils.degToRad(arc);
  const len = radius * arcRad;
  map.repeat.set(len / 300, height / 300);
  bump.repeat.copy(map.repeat);
  const geo = new THREE.CylinderGeometry(radius * PX, radius * PX, height * PX, 96, 1, true, Math.PI - arcRad / 2, arcRad);
  const wall = new THREE.Mesh(geo, new THREE.MeshLambertMaterial({ map, ...(stage.lite ? {} : { bumpMap: bump, bumpScale: 2.5 }), side: THREE.BackSide }));
  wall.position.set(0, 0, cz * PX);
  stage.scene.add(wall);
  stage.scene.add(new THREE.HemisphereLight(0xffe2c4, 0x140c08, 0.45));
  const lamp = new THREE.SpotLight(0xffc98f, 70, 0, 0.9, 0.9, 1.3);
  lamp.position.set(0, 6, cz * PX);
  lamp.target.position.set(0, -1, (cz - radius) * PX);
  stage.scene.add(lamp, lamp.target);
  const side = new THREE.PointLight(0xff9a5a, 30, 0, 1.5);
  side.position.set(0, 2, cz * PX);
  stage.scene.add(side);
  return wall;
}
