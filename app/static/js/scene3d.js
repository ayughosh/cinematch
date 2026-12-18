// CineMatch in 3D. Each page names its scene in <body data-stage="...">:
//   home     the lobby wall (stage/home.js)
//   gallery  the curved poster wall for every movie list (stage/gallery.js)
//   auth     the poster columns around the log-in ticket (stage/auth.js)
//   paper    forms pinned to the wall: Couple Mode, Advanced Search (stage/paper.js)
//   chat     Melissa's chat inside the room (stage/paper.js)
//
// The page underneath is the normal HTML. If WebGL2 is missing, the person
// chose "Flat view", or anything here fails, that page is shown as it is.
// Three.js is vendored in /static/vendor and mapped to "three" in base.html.

import { createStage } from "./stage/core.js";

const html = document.documentElement;
const kind = document.body.dataset.stage;
const BUILDERS = {
  home: () => import("./stage/home.js").then((m) => m.buildHome),
  gallery: () => import("./stage/gallery.js").then((m) => m.buildGallery),
  auth: () => import("./stage/auth.js").then((m) => m.buildAuth),
  paper: () => import("./stage/paper.js").then((m) => m.buildPaper),
  chat: () => import("./stage/paper.js").then((m) => m.buildChat),
};

function webgl2(caveat) {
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

function flat() {
  html.classList.remove("stage-pending");
}

async function main() {
  const wantsFlat = localStorage.getItem("cm-flat") === "1" || Number(sessionStorage.getItem("cm-3d-failed") || 0) >= 2;
  const fast = webgl2(true);
  const supported = fast || webgl2(false);
  if (supported) html.classList.add("can-3d");
  setupToggle(wantsFlat);
  if (!kind || !BUILDERS[kind] || wantsFlat || !supported) return flat();

  try {
    const lite = !fast || window.matchMedia("(max-width: 760px)").matches;
    const build = await BUILDERS[kind]();
    const stage = createStage({ lite });
    html.classList.add("stage-3d", "stage-" + kind);
    if (lite) html.classList.add("stage-lite");
    await build(stage);
    stage.start();
    html.classList.remove("stage-pending");
    window.cinematch3d = { kind, stage, get lite() { return stage.lite; } };
    sessionStorage.removeItem("cm-3d-failed");
  } catch (err) {
    // never leave someone with a broken page: show the flat version instead
    console.error("CineMatch 3D failed, showing the flat page", err);
    // One failure is often a blip (the server restarting mid-load), so try 3D once more;
    // only after two failures in a row stay on the flat page for the rest of the visit.
    sessionStorage.setItem("cm-3d-failed", String(Number(sessionStorage.getItem("cm-3d-failed") || 0) + 1));
    window.location.reload();
  }
}

function setupToggle(isFlat) {
  const btn = document.getElementById("view-toggle");
  if (!btn) return;
  btn.textContent = isFlat ? "🎞️ 3D view" : "📄 Flat view";
  btn.setAttribute("aria-pressed", String(!isFlat));
  btn.addEventListener("click", () => {
    if (isFlat) { localStorage.removeItem("cm-flat"); sessionStorage.removeItem("cm-3d-failed"); }
    else localStorage.setItem("cm-flat", "1");
    window.location.reload();
  });
}

main();
