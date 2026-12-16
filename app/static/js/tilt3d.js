// CineMatch 3D tilt: cards lean towards the mouse, with a moving light sheen and
// the emoji/icon popping forward. Works on any page; no libraries.
//
// Only rotates the card itself (no overlapping layers), so clicks land exactly
// where they did before. Skipped on touch screens and for reduced-motion users.
(function () {
  if (!window.matchMedia("(hover: hover) and (pointer: fine)").matches) return;
  if (window.matchMedia("(prefers-reduced-motion: reduce)").matches) return;

  var TARGETS = [
    [".mood-tile", 14],
    [".feature-card", 10],
    [".movie-card", 9],
    [".cm-hero h1", 5],
  ];

  function attach(el, max) {
    // the 3D stage (scene3d.js) moves these elements itself
    var root = document.documentElement.classList;
    if (root.contains("stage-pending") || root.contains("stage-3d")) return;
    if (el.dataset.tilt) return;
    el.dataset.tilt = "1";
    el.classList.add("tilt-3d");
    var rect = null;
    var raf = 0;
    var px = 0.5;
    var py = 0.5;

    function apply() {
      raf = 0;
      var rx = (0.5 - py) * max;
      var ry = (px - 0.5) * max;
      el.classList.add("tilting");
      el.style.transform = "perspective(900px) rotateX(" + rx.toFixed(2) + "deg) rotateY(" + ry.toFixed(2) + "deg) translateZ(0) translateY(-4px)";
      el.style.setProperty("--gx", (px * 100).toFixed(1) + "%");
      el.style.setProperty("--gy", (py * 100).toFixed(1) + "%");
      el.style.setProperty("--dx", ((px - 0.5) * 2).toFixed(3));
      el.style.setProperty("--dy", ((py - 0.5) * 2).toFixed(3));
    }

    el.addEventListener("pointerenter", function () { rect = el.getBoundingClientRect(); });
    el.addEventListener("pointermove", function (e) {
      if (!rect) rect = el.getBoundingClientRect();
      px = Math.min(1, Math.max(0, (e.clientX - rect.left) / rect.width));
      py = Math.min(1, Math.max(0, (e.clientY - rect.top) / rect.height));
      if (!raf) raf = requestAnimationFrame(apply);
    });
    el.addEventListener("pointerleave", function () {
      if (raf) cancelAnimationFrame(raf);
      raf = 0;
      rect = null;
      el.classList.remove("tilting");
      el.style.transform = "";
      ["--gx", "--gy", "--dx", "--dy"].forEach(function (p) { el.style.removeProperty(p); });
    });
    // the card moves when the page scrolls or grows; measure again on the next move
    window.addEventListener("scroll", function () { rect = null; }, { passive: true });
    el.addEventListener("toggle", function () { rect = null; }, true); // <details> opening
  }

  function scan() {
    TARGETS.forEach(function (t) {
      document.querySelectorAll(t[0]).forEach(function (el) { attach(el, t[1]); });
    });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", scan);
  else scan();
})();
