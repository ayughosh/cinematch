// CineMatch in 3D. Each page names its scene in <body data-stage="...">:
//   home     the lobby wall (stage/home.js)
//   gallery  the curved poster wall for every movie list (stage/gallery.js)
//   auth     the poster columns around the log-in ticket (stage/auth.js)
//   paper    forms pinned to the wall: Couple Mode, Advanced Search (stage/paper.js)
//   chat     Melissa's chat inside the room (stage/paper.js)
//
// 3D is the only view. The page underneath is the normal HTML: if WebGL2 is
// missing, or a build fails twice, that page is shown as it is (never blank).
// Three.js is vendored in /static/vendor and mapped to "three" in base.html.

import { createStage } from "./stage/core.js";

// Report problems to the server log, so a blank page on someone's machine can be diagnosed.
function report(msg) {
  try { navigator.sendBeacon("/client-log", String(msg).slice(0, 1800)); } catch (e) { /* ignore */ }
}
window.addEventListener("error", (e) => report("error: " + e.message + " @ " + (e.filename || "") + ":" + (e.lineno || "")));
window.addEventListener("unhandledrejection", (e) => report("rejection: " + (e.reason && (e.reason.stack || e.reason.message) || e.reason)));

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
  // 3D is the only view. Clear the old "Flat view" choice if a browser still has it.
  try { localStorage.removeItem("cm-flat"); } catch (e) { /* storage off */ }
  const fast = webgl2(true);
  const supported = fast || webgl2(false);
  if (supported) html.classList.add("can-3d");
  // After two failed builds in a row, show this one load as plain HTML (never a blank page).
  const plainOnce = "cm-3d-plain:" + location.pathname;
  if (sessionStorage.getItem(plainOnce)) { sessionStorage.removeItem(plainOnce); return flat(); }
  if (!kind || !BUILDERS[kind] || !supported) return flat();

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
    sessionStorage.removeItem("cm-3d-retry:" + location.pathname);
  } catch (err) {
    // A failed build is usually a blip (the server restarting mid-load): reload once to get 3D back.
    // If it fails again, reload this one page as plain HTML rather than leave it half-built or blank
    // (the build may already have moved the content into the 3D scene). The next page tries 3D again.
    console.error("CineMatch 3D failed to build", err);
    report("build failed on " + location.pathname + ": " + (err && (err.stack || err.message) || err));
    const key = "cm-3d-retry:" + location.pathname;
    if (!sessionStorage.getItem(key)) sessionStorage.setItem(key, "1");
    else { sessionStorage.removeItem(key); sessionStorage.setItem("cm-3d-plain:" + location.pathname, "1"); }
    window.location.reload();
  }
}

main();
