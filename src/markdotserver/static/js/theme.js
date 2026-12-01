/* SPDX-FileCopyrightText: 2026 Alexey Agafonov */
/* SPDX-License-Identifier: MIT */
/* Apply the stored or preferred theme before first paint. Kept separate from
   app.js so it can run synchronously in <head> without deferring. */
(() => {
  "use strict";

  const KEY = "markdotserver.theme";
  let stored = null;
  try {
    stored = window.localStorage.getItem(KEY);
  } catch (error) {
    /* storage unavailable */
  }

  const theme =
    stored === "light" || stored === "dark"
      ? stored
      : window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches
        ? "dark"
        : "light";

  document.documentElement.setAttribute("data-theme", theme);
})();
