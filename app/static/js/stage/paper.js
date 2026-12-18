// Couple Mode, Advanced Search and other form pages: the page title is a painted
// letterboard sign and each form is a sheet of paper pinned to the lobby wall.
// The forms stay real, flat forms in front of the 3D room (see below).
import { addRoom, addDust } from "./atmos.js";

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
  stage.rig.parallax = 0.35; // a gentle drift behind the form, never under the pointer
  // The forms stay ordinary, flat HTML on top of the 3D room. Floating them in 3D
  // made them drift with the mouse, blurred their text and made the native
  // dropdowns (genre, language) open in the wrong place.
}

// Melissa's chat keeps its own layout (a scrolling conversation), set inside the room.
export async function buildChat(stage) {
  addRoom(stage, { z: -300, warmth: 0.7 });
  addDust(stage, 90);
}
