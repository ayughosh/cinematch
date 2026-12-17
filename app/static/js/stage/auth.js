// Log in / Register: a street corner at night.
// The old login collage comes back as two advertising columns that slowly turn,
// with posters being pasted over older ones; the form is a paper ticket
// floating between them.
import { THREE, PX, wobble, reduceMotion, posterUrls, loadTexture } from "./core.js";
import { addRoom, addDust } from "./atmos.js";

export async function buildAuth(stage) {
  const main = document.querySelector("main");
  const card = main.querySelector(".auth-card");
  card.classList.add("ticket-form");
  const stub = document.createElement("div");
  stub.className = "ticket-stub";
  stub.setAttribute("aria-hidden", "true");
  stub.innerHTML = "<span>ADMIT ONE</span><span>CINEMATCH</span><span>No. 000713</span>";
  card.prepend(stub);

  addRoom(stage, { z: -1400, warmth: 0.8 });
  addDust(stage, 140);
  addGround(stage);
  if (document.fonts && document.fonts.ready) await document.fonts.ready;

  const oCard = stage.addDom(card, {}, { from: { z: -600, rx: 25, y: -200 }, speed: 4 });
  main.hidden = true;

  // posters arrive one by one and get pasted onto blank panels as they load
  const textures = [];
  const columns = [makeColumn(stage, textures, 0), makeColumn(stage, textures, 1)];
  const classics = [0, 1, 2, 3, 4, 5].map((i) => `/static/images/classics/${i}.jpg`);
  classics.forEach((u) => loadTexture(u).then((t) => t && textures.push(t)));
  posterUrls(24).then((urls) => urls.filter((u) => !u.includes("/classics/")).forEach((u) => loadTexture(u).then((t) => t && textures.push(t))));

  function layout(view) {
    const narrow = view.w < 820;
    const w = card.offsetWidth;
    const h = card.offsetHeight;
    stage.setContentHeight(Math.max(view.h - 58, h + 80));
    stage.setPose(oCard, { x: 0, y: -29, z: 0, rz: wobble(4, 1.2) });
    if (oCard.userData.slab) oCard.remove(oCard.userData.slab);
    oCard.userData.slab = stage.slab(oCard, w, h, { depth: 3, color: 0xefe3c8 });
    if (!oCard.userData.shadow) stage.shadow(oCard, w, h, { dz: 160, dx: 30, dy: -40, opacity: 0.55 });
    const colH = Math.min(view.h * 0.95, 900);
    columns.forEach((c, i) => {
      c.group.scale.setScalar(colH / 900);
      if (narrow) {
        // on a phone the columns peek out from behind the ticket on both sides
        c.group.visible = true;
        c.group.position.set((i ? 1 : -1) * (view.w / 2 + 60) * PX, (-view.h / 2 + 10) * PX, -520 * PX);
      } else {
        c.group.visible = true;
        const side = i ? 1 : -1;
        c.group.position.set(side * (w / 2 + Math.min(320, view.w * 0.2)) * PX, (-view.h / 2 + 30) * PX, -380 * PX);
      }
    });
  }
  stage.onResize(layout);

  stage.onFrame((dt) => {
    if (stage.still) columns.forEach((c) => c.settle() && stage.invalidate());
  });
  stage.onFrame((dt) => columns.forEach((c) => c.update(dt)), { decor: true });

  if (!reduceMotion) {
    stage.rig.offset.set(0, 0.8, 6);
    stage.rig.target.set(0, 0, 0);
  }
}

function addGround(stage) {
  const ground = new THREE.Mesh(
    new THREE.PlaneGeometry(80, 40),
    new THREE.MeshStandardMaterial({ color: 0x0e0b0a, roughness: 0.35, metalness: 0.2 })
  );
  ground.rotation.x = -Math.PI / 2;
  ground.position.set(0, -stage.view.h / 2 * PX - 0.1, -5);
  stage.scene.add(ground);
  stage.onResize((view) => { ground.position.y = (-view.h / 2 + 30) * PX; });
  // street lamps over each column
  [-1, 1].forEach((side) => {
    const lamp = new THREE.SpotLight(0xffbf7a, 160, 0, 0.6, 0.7, 1.4);
    lamp.position.set(side * 5, 7, 1);
    lamp.target.position.set(side * 3.5, -2, -4);
    stage.scene.add(lamp, lamp.target);
  });
}

const aspectOf = (t) => (t && t.image && t.image.height ? t.image.width / t.image.height : 2 / 3);

const BLANK = (() => {
  const c = document.createElement("canvas");
  c.width = c.height = 4;
  const ctx = c.getContext("2d");
  ctx.fillStyle = "#3a332b";
  ctx.fillRect(0, 0, 4, 4);
  const t = new THREE.CanvasTexture(c);
  t.colorSpace = THREE.SRGBColorSpace;
  return t;
})();

// An advertising column, 900 px tall at scale 1, with two rings of posters.
function makeColumn(stage, textures, which) {
  const group = new THREE.Group();
  stage.scene.add(group);
  const r = 150 * PX;
  const H = 900 * PX;
  const green = new THREE.MeshStandardMaterial({ color: 0x1d3a2b, roughness: 0.5, metalness: 0.45 });
  // base, body, ring and domed cap
  const base = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.16, r * 1.22, 60 * PX, 40), green);
  base.position.y = 30 * PX;
  const body = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.99, r * 0.99, 640 * PX, 40), new THREE.MeshStandardMaterial({ color: 0x2b2420, roughness: 0.9 }));
  body.position.y = 60 * PX + 320 * PX;
  const ring = new THREE.Mesh(new THREE.CylinderGeometry(r * 1.14, r * 1.14, 30 * PX, 40), green);
  ring.position.y = 715 * PX;
  const dome = new THREE.Mesh(new THREE.SphereGeometry(r * 1.12, 40, 16, 0, Math.PI * 2, 0, Math.PI / 2), green);
  dome.position.y = 730 * PX;
  dome.scale.y = 0.7;
  const finial = new THREE.Mesh(new THREE.SphereGeometry(16 * PX, 16, 12), green);
  finial.position.y = 852 * PX;
  group.add(base, body, ring, dome, finial);

  // poster panels: 2 rings of 6
  const panels = [];
  const per = 5;
  const panelH = 270 * PX;
  const panelAspect = (r * ((Math.PI * 2) / per) * 0.95) / panelH;
  for (let row = 0; row < 2; row++) {
    for (let k = 0; k < per; k++) {
      const len = (Math.PI * 2) / per;
      const geo = new THREE.CylinderGeometry(r, r, panelH, 12, 1, true, k * len + len * 0.025, len * 0.95);
      const mat = new THREE.ShaderMaterial({
        uniforms: {
          tA: { value: BLANK },
          tB: { value: BLANK },
          p: { value: 0 },
          aA: { value: 1 },
          aB: { value: 1 },
          pa: { value: panelAspect },
          light: { value: new THREE.Vector3(-0.25, 0.45, 1).normalize() },
        },
        vertexShader: `
          varying vec2 vUv; varying vec3 vN;
          void main() {
            vUv = uv;
            vN = normalize(mat3(modelMatrix) * normal);
            gl_Position = projectionMatrix * modelViewMatrix * vec4(position, 1.0);
          }`,
        fragmentShader: `
          uniform sampler2D tA; uniform sampler2D tB; uniform float p; uniform vec3 light;
          uniform float aA; uniform float aB; uniform float pa;
          varying vec2 vUv; varying vec3 vN;
          // fit the poster like CSS object-fit: cover
          vec2 cover(vec2 uv, float ta) {
            vec2 s = ta > pa ? vec2(pa / ta, 1.0) : vec2(1.0, ta / pa);
            return (uv - 0.5) * s + 0.5;
          }
          void main() {
            float edge = 1.0 - p;                      // the new poster is brushed on from the top
            float m = smoothstep(edge - 0.006, edge + 0.006, vUv.y);
            vec3 col = mix(texture2D(tA, cover(vUv, aA)).rgb, texture2D(tB, cover(vUv, aB)).rgb, m);
            float wet = (1.0 - smoothstep(0.0, 0.05, abs(vUv.y - edge))) * step(0.001, p) * step(p, 0.999);
            col *= 1.0 - wet * 0.45;                    // wet paste line
            col *= 1.0 - 0.18 * smoothstep(0.4, 0.5, abs(vUv.x - 0.5)); // paper edges catch less light
            float diff = max(dot(normalize(vN), light), 0.0);
            gl_FragColor = vec4(col * (0.32 + 0.85 * diff), 1.0);
            #include <tonemapping_fragment>
            #include <colorspace_fragment>
          }`,
      });
      const mesh = new THREE.Mesh(geo, mat);
      mesh.position.y = (215 + (1 - row) * 300) * PX;
      group.add(mesh);
      panels.push({ mat, n: -1 });
    }
  }

  let nextSwap = 0.2 + which * 0.3;
  const swaps = []; // panels being pasted right now
  function paste(panel) {
    let n = (Math.floor(Math.random() * textures.length) + which * 3) % textures.length;
    if (n === panel.n && textures.length > 1) n = (n + 1) % textures.length;
    panel.mat.uniforms.tB.value = textures[n];
    panel.mat.uniforms.aB.value = aspectOf(textures[n]);
    panel.n = n;
    panel.speed = 0.7 + Math.random() * 0.4;
    swaps.push(panel);
  }
  function update(dt) {
    if (!reduceMotion) group.rotation.y += dt * 0.12 * (which ? -1 : 1);
    if (!textures.length) return;
    const blanks = panels.filter((pn) => pn.n < 0 && !swaps.includes(pn));
    if (reduceMotion) {
      // no animation: just show the posters
      blanks.forEach((pn, i) => { pn.n = (i + which * 5) % textures.length; pn.mat.uniforms.tA.value = textures[pn.n]; pn.mat.uniforms.aA.value = aspectOf(textures[pn.n]); });
      return;
    }
    // first cover the blank panels, a few at a time, then keep pasting new posters over old ones
    nextSwap -= dt;
    if (nextSwap <= 0) {
      if (blanks.length) { paste(blanks[Math.floor(Math.random() * blanks.length)]); nextSwap = 0.12; }
      else if (!swaps.length) { paste(panels[Math.floor(Math.random() * panels.length)]); nextSwap = 1.2 + Math.random() * 1.6; }
    }
    for (let k = swaps.length - 1; k >= 0; k--) {
      const pn = swaps[k];
      const u = pn.mat.uniforms;
      u.p.value = Math.min(1, u.p.value + dt * pn.speed * (blanks.length ? 2.2 : 1));
      if (u.p.value >= 1) { u.tA.value = u.tB.value; u.aA.value = u.aB.value; u.p.value = 0; swaps.splice(k, 1); }
    }
  }
  // still mode (slow machine): put posters on every blank panel at once, no animation
  function settle() {
    if (!textures.length) return false;
    const blanks = panels.filter((pn) => pn.n < 0);
    blanks.forEach((pn, i) => { pn.n = (i + which * 5) % textures.length; pn.mat.uniforms.tA.value = textures[pn.n]; pn.mat.uniforms.aA.value = aspectOf(textures[pn.n]); pn.mat.uniforms.p.value = 0; });
    swaps.length = 0;
    return blanks.length > 0;
  }
  return { group, update, settle };
}
