/* SPDX-FileCopyrightText: 2026 Alexey Agafonov */
/* SPDX-License-Identifier: MIT */
/* markdotserver — theme, sidebar, tabs, tree, headings, navigation and diagram controls. */
(() => {
  "use strict";

  const KEYS = {
    theme: "markdotserver.theme",
    sidebarWidth: "markdotserver.sidebarWidth",
    sidebarCollapsed: "markdotserver.sidebarCollapsed",
    activeTab: "markdotserver.activeTab",
    expandedDirs: "markdotserver.expandedDirs",
  };

  const root = document.documentElement;
  const darkQuery = window.matchMedia
    ? window.matchMedia("(prefers-color-scheme: dark)")
    : null;

  let headingObserver = null;
  let sidebarWidth = 288;

  function read(key, fallback) {
    try {
      const value = window.localStorage.getItem(key);
      return value === null ? fallback : value;
    } catch (error) {
      return fallback;
    }
  }

  function write(key, value) {
    try {
      window.localStorage.setItem(key, value);
    } catch (error) {
      /* storage may be unavailable or full */
    }
  }

  function decodePath(value) {
    try {
      return decodeURIComponent(value);
    } catch (error) {
      return value;
    }
  }

  function layout() {
    return document.getElementById("app-layout");
  }

  function isCollapsed() {
    return Boolean(layout() && layout().classList.contains("sidebar-collapsed"));
  }

  /* Theme ----------------------------------------------------------------- */

  function applyTheme(theme) {
    const value = theme === "dark" ? "dark" : "light";
    root.setAttribute("data-theme", value);
    document.querySelectorAll("#theme-toggle").forEach((button) => {
      const dark = value === "dark";
      button.setAttribute("aria-pressed", String(dark));
      button.textContent = dark ? "Light mode" : "Dark mode";
      button.title = dark ? "Switch to light theme" : "Switch to dark theme";
    });
  }

  function toggleTheme() {
    const next = root.getAttribute("data-theme") === "dark" ? "light" : "dark";
    applyTheme(next);
    write(KEYS.theme, next);
  }

  /* Sidebar --------------------------------------------------------------- */

  function applySidebarWidth(width) {
    const available = Math.min(720, Math.max(240, window.innerWidth * 0.7));
    const clamped = Math.max(180, Math.min(Number(width) || 288, available));
    sidebarWidth = Math.round(clamped);
    root.style.setProperty("--sidebar-width", `${sidebarWidth}px`);
    return sidebarWidth;
  }

  function updateSidebarToggle() {
    const collapsed = isCollapsed();
    document.querySelectorAll("#sidebar-toggle").forEach((button) => {
      button.setAttribute("aria-expanded", String(!collapsed));
      button.textContent = collapsed ? "Show sidebar" : "Hide sidebar";
    });
  }

  function setCollapsed(collapsed, persist = true) {
    if (layout()) {
      layout().classList.toggle("sidebar-collapsed", collapsed);
    }
    updateSidebarToggle();
    if (persist) write(KEYS.sidebarCollapsed, String(collapsed));
  }

  function toggleSidebar() {
    setCollapsed(!isCollapsed());
  }

  function initResizer() {
    const handle = document.getElementById("sidebar-resizer");
    if (!handle || !layout()) {
      return;
    }

    let dragging = false;

    handle.addEventListener("pointerdown", (event) => {
      if (event.button !== 0) {
        return;
      }
      dragging = true;
      document.body.classList.add("resizing");
      if (handle.setPointerCapture) {
        handle.setPointerCapture(event.pointerId);
      }
      event.preventDefault();
    });

    handle.addEventListener("pointermove", (event) => {
      if (!dragging) {
        return;
      }
      const left = layout().getBoundingClientRect().left;
      applySidebarWidth(event.clientX - left);
    });

    function stop(event) {
      if (!dragging) {
        return;
      }
      dragging = false;
      document.body.classList.remove("resizing");
      if (handle.releasePointerCapture && event.pointerId !== undefined) {
        try {
          handle.releasePointerCapture(event.pointerId);
        } catch (error) {
          /* capture already released */
        }
      }
      write(KEYS.sidebarWidth, String(sidebarWidth));
    }

    handle.addEventListener("pointerup", stop);
    handle.addEventListener("pointercancel", stop);

    handle.addEventListener("keydown", (event) => {
      const step = event.shiftKey ? 48 : 16;
      if (event.key === "ArrowLeft") {
        event.preventDefault();
        write(KEYS.sidebarWidth, String(applySidebarWidth(sidebarWidth - step)));
      } else if (event.key === "ArrowRight") {
        event.preventDefault();
        write(KEYS.sidebarWidth, String(applySidebarWidth(sidebarWidth + step)));
      } else if (event.key === "Home") {
        event.preventDefault();
        write(KEYS.sidebarWidth, String(applySidebarWidth(180)));
      } else if (event.key === "End") {
        event.preventDefault();
        write(KEYS.sidebarWidth, String(applySidebarWidth(720)));
      }
    });
  }

  function initViewportWatcher() {
    /* applySidebarWidth clamps against the viewport at call time only, so
       shrinking the window (or rotating a device) can leave the sidebar wider
       than the space available. Re-clamp after the resize settles. */
    if (!window.addEventListener) {
      return;
    }
    let timer = 0;
    window.addEventListener("resize", () => {
      window.clearTimeout(timer);
      timer = window.setTimeout(() => applySidebarWidth(sidebarWidth), 120);
    });
  }

  /* Tabs ------------------------------------------------------------------ */

  function activateTab(name, persist = true) {
    const value = name === "headings" ? "headings" : "files";
    document.querySelectorAll("[data-tab]").forEach((button) => {
      const active = button.dataset.tab === value;
      button.setAttribute("aria-selected", String(active));
      button.classList.toggle("active", active);
      button.tabIndex = active ? 0 : -1;
    });
    document.querySelectorAll("[data-panel]").forEach((panel) => {
      panel.hidden = panel.dataset.panel !== value;
    });
    if (persist) {
      write(KEYS.activeTab, value);
    }
  }

  /* Directory tree -------------------------------------------------------- */

  function storedExpanded() {
    const raw = read(KEYS.expandedDirs, "[]");
    try {
      const parsed = JSON.parse(raw);
      if (Array.isArray(parsed)) {
        return new Set(parsed.filter((item) => typeof item === "string"));
      }
    } catch (error) {
      /* ignore malformed storage */
    }
    return new Set();
  }

  /* localStorage is finite and shared; a user browsing many trees should not
     grow the entry list without bound. Keep the most recently saved entries. */
  const EXPANDED_DIRS_LIMIT = 500;

  function saveExpanded(expanded) {
    let items = [...expanded];
    if (items.length > EXPANDED_DIRS_LIMIT) {
      items = items.slice(items.length - EXPANDED_DIRS_LIMIT);
    }
    write(KEYS.expandedDirs, JSON.stringify(items));
  }

  function selectedPath() {
    const match = window.location.pathname.match(/^\/view\/(.+)$/);
    return match ? decodePath(match[1]) : "";
  }

  function ancestorPaths(path) {
    const parts = path.split("/");
    const ancestors = [];
    for (let index = 1; index < parts.length; index += 1) {
      ancestors.push(parts.slice(0, index).join("/"));
    }
    return ancestors;
  }

  function syncSelectedTree() {
    const current = selectedPath();
    document.querySelectorAll(".tree-file").forEach((item) => {
      const link = item.querySelector("a");
      if (!link) {
        return;
      }
      const href = link.getAttribute("href") || "";
      const path = href.startsWith("/view/")
        ? decodePath(href.slice(6).split("?")[0].split("#")[0])
        : "";
      const selected = path !== "" && path === current;
      item.classList.toggle("selected", selected);
      if (selected) {
        link.setAttribute("aria-current", "page");
      } else {
        link.removeAttribute("aria-current");
      }
    });
  }

  function applyTreeState() {
    const expanded = storedExpanded();
    ancestorPaths(selectedPath()).forEach((path) => expanded.add(path));
    document.querySelectorAll("details[data-dir]").forEach((details) => {
      if (expanded.has(details.dataset.dir)) {
        details.open = true;
      }
    });
    syncSelectedTree();
  }

  function initTreePersistence() {
    document.addEventListener(
      "toggle",
      (event) => {
        const details = event.target;
        if (!(details instanceof HTMLDetailsElement) || !details.dataset.dir) {
          return;
        }
        const expanded = storedExpanded();
        if (details.open) {
          expanded.add(details.dataset.dir);
        } else {
          expanded.delete(details.dataset.dir);
        }
        saveExpanded(expanded);
      },
      true,
    );
  }

  /* Headings -------------------------------------------------------------- */

  function initHeadings() {
    if (headingObserver) {
      headingObserver.disconnect();
      headingObserver = null;
    }

    const content = document.getElementById("content");
    const panel = document.getElementById("headings");
    if (!content || !panel) {
      return;
    }

    const links = [...panel.querySelectorAll('a[href^="#"]')];
    const targets = new Map();
    links.forEach((link) => {
      const id = link.getAttribute("href").slice(1);
      const target = document.getElementById(id);
      if (target) {
        targets.set(target, link);
      }
    });

    links.forEach((link) => {
      link.classList.remove("active");
      link.removeAttribute("aria-current");
    });

    if (!targets.size || !("IntersectionObserver" in window)) {
      return;
    }

    headingObserver = new IntersectionObserver(
      (entries) => {
        entries.forEach((entry) => {
          if (!entry.isIntersecting) {
            return;
          }
          const link = targets.get(entry.target);
          if (!link) {
            return;
          }
          links.forEach((item) => {
            item.classList.remove("active");
            item.removeAttribute("aria-current");
          });
          link.classList.add("active");
          link.setAttribute("aria-current", "location");
        });
      },
      { root: content, rootMargin: "-10% 0px -70% 0px", threshold: 0 },
    );

    targets.forEach((_link, target) => headingObserver.observe(target));
  }

  function scrollToHash() {
    const hash = effectiveHash();
    if (!hash) {
      return;
    }
    let id;
    try {
      id = decodeURIComponent(hash.slice(1));
    } catch (error) {
      return;
    }
    const target = document.getElementById(id);
    if (!target) {
      return;
    }
    window.requestAnimationFrame(() => {
      target.scrollIntoView({ block: "start" });
    });
  }

  /* Diagrams -------------------------------------------------------------- */

  let pendingDiagramAction = null;

  function diagramImage() {
    return document.getElementById("diagram-image");
  }

  function currentScale() {
    const image = diagramImage();
    const value = image ? Number.parseFloat(image.dataset.scale || "1") : 1;
    return Number.isFinite(value) && value > 0 ? value : 1;
  }

  function applyDiagramScale(scale) {
    const image = diagramImage();
    if (!image) {
      return;
    }
    const naturalWidth = image.naturalWidth || image.width || 0;
    if (!naturalWidth) {
      return;
    }
    const value = Math.max(0.1, Math.min(scale, 8));
    image.dataset.scale = String(value);
    image.style.maxWidth = "none";
    image.style.width = `${Math.round(naturalWidth * value)}px`;
    image.style.height = "auto";
  }

  function fitDiagram() {
    const image = diagramImage();
    const viewport = document.getElementById("diagram-viewport");
    if (!image || !viewport || !image.naturalWidth) {
      return;
    }
    const available = Math.max(120, viewport.clientWidth - 32);
    applyDiagramScale(Math.min(1, available / image.naturalWidth));
  }

  function initDiagram() {
    const image = diagramImage();
    pendingDiagramAction = null;
    if (!image) {
      return;
    }
    if (!image.dataset.scale) {
      image.dataset.scale = "1";
    }
    // A control clicked before the SVG has decoded would be a silent no-op,
    // because naturalWidth is still 0. Replay the last request once it loads.
    image.addEventListener(
      "load",
      () => {
        const action = pendingDiagramAction;
        pendingDiagramAction = null;
        if (action) {
          handleDiagramAction(action);
        }
      },
      { once: true },
    );
  }

  function handleDiagramAction(action) {
    const image = diagramImage();
    if (!image) {
      return;
    }
    if (!image.naturalWidth) {
      pendingDiagramAction = action;
      return;
    }
    pendingDiagramAction = null;
    if (action === "zoom-in") {
      applyDiagramScale(currentScale() * 1.2);
    } else if (action === "zoom-out") {
      applyDiagramScale(currentScale() / 1.2);
    } else if (action === "fit") {
      fitDiagram();
    } else if (action === "reset") {
      applyDiagramScale(1);
    }
  }

  /* Fragment navigation ---------------------------------------------------- */

  let activeFragment = null;
  let fragmentToken = 0;
  let fragmentLocation = window.location.pathname + window.location.search;

  /* The skip link targets the content pane itself, so its hash must not be
     mistaken for a heading deep link. */
  const CONTENT_ANCHOR = "#content";

  function effectiveHash() {
    const hash = window.location.hash;
    return hash === CONTENT_ANCHOR ? "" : hash;
  }

  function refreshToolbarState() {
    applyTheme(root.getAttribute("data-theme") || "light");
    updateSidebarToggle();
  }

  function afterFragmentSwap() {
    refreshToolbarState();
    applyTreeState();
    initHeadings();
    initDiagram();
    scrollToHash();
  }

  function swapFragment(html, targetSelector, swapMode) {
    const template = document.createElement("template");
    template.innerHTML = html;
    const incoming = template.content;

    incoming.querySelectorAll("[data-swap-oob]").forEach((element) => {
      const current = element.id ? document.getElementById(element.id) : null;
      if (current) {
        current.replaceWith(element);
      }
    });

    const target = document.querySelector(targetSelector);
    if (!target) {
      return false;
    }
    if (swapMode === "outerHTML") {
      target.replaceWith(...incoming.childNodes);
    } else {
      target.replaceChildren(...incoming.childNodes);
    }
    return true;
  }

  async function fetchFragment(url) {
    if (activeFragment) {
      activeFragment.abort();
    }
    const controller = new AbortController();
    activeFragment = controller;
    fragmentToken += 1;
    const token = fragmentToken;
    try {
      const response = await fetch(url, {
        headers: { "X-Fragment": "true" },
        credentials: "same-origin",
        signal: controller.signal,
      });
      const html = await response.text();
      /* Re-check only after the body has been read. A newer navigation can
         start while this one is still streaming, and swapping the older body
         would leave the pane and the address bar out of order. */
      if (token !== fragmentToken) {
        return null;
      }
      const contentType = response.headers.get("content-type") || "";
      const unrendered = response.status >= 500 && !contentType.includes("text/html");
      if (!html.trim() || unrendered) {
        /* Nothing usable to swap: fall back to a full navigation instead of
           blanking the content pane. */
        return { failed: true };
      }
      return { html, finalUrl: response.url || url };
    } catch (error) {
      if (token !== fragmentToken) {
        return null;
      }
      if (error && error.name === "AbortError") {
        return null;
      }
      return { failed: true };
    } finally {
      if (controller === activeFragment) {
        activeFragment = null;
      }
    }
  }

  function settledUrl(result, requestedUrl) {
    try {
      return new URL(result.finalUrl, window.location.href);
    } catch (error) {
      return new URL(requestedUrl, window.location.href);
    }
  }

  function requestedHash(url) {
    try {
      return new URL(url, window.location.href).hash;
    } catch (error) {
      return "";
    }
  }

  async function navigateToFragment(url, options) {
    const targetSelector = options.target || "#content";
    const result = await fetchFragment(url);
    if (result === null) {
      return;
    }
    if (
      result.failed ||
      !swapFragment(result.html, targetSelector, options.swap || "innerHTML")
    ) {
      /* location.assign() to the current URL with a different hash would only
         move the anchor, leaving the stale pane in place; force a reload. */
      const target = new URL(url, window.location.href);
      if (
        target.pathname === window.location.pathname &&
        target.search === window.location.search
      ) {
        window.location.reload();
      } else {
        window.location.assign(url);
      }
      return;
    }

    const settled = settledUrl(result, url);
    if (options.history === "push") {
      window.history.pushState(
        null,
        "",
        settled.pathname + settled.search + requestedHash(url),
      );
    } else if (options.history === "sync") {
      const next = settled.pathname + settled.search + window.location.hash;
      if (
        next !==
        window.location.pathname + window.location.search + window.location.hash
      ) {
        window.history.replaceState(null, "", next);
      }
    }
    fragmentLocation = window.location.pathname + window.location.search;

    if (targetSelector === "#content" && !effectiveHash()) {
      const content = document.getElementById("content");
      if (content) {
        content.scrollTop = 0;
      }
    }
    afterFragmentSwap();
  }

  function onFragmentClick(event) {
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey
    ) {
      return;
    }
    const element =
      event.target instanceof Element ? event.target.closest("[data-get]") : null;
    if (!element || !element.dataset.get) {
      return;
    }
    event.preventDefault();
    navigateToFragment(element.dataset.get, {
      target: element.dataset.target || "#content",
      swap: element.dataset.swap || "innerHTML",
      history: element.dataset.pushUrl === "true" ? "push" : "none",
    });
  }

  function onFragmentPopState() {
    const current = window.location.pathname + window.location.search;
    if (current === fragmentLocation) {
      scrollToHash();
      return;
    }
    navigateToFragment(window.location.href, {
      target: "#content",
      swap: "innerHTML",
      history: "sync",
    });
  }

  function initFragmentNavigation() {
    document.addEventListener("click", onFragmentClick);
    window.addEventListener("popstate", onFragmentPopState);
  }

  /* Global delegated controls --------------------------------------------- */

  function initControls() {
    document.addEventListener("click", (event) => {
      if (!(event.target instanceof Element)) {
        return;
      }
      const control = event.target.closest(
        "#theme-toggle, #sidebar-toggle, [data-tab], [data-diagram]",
      );
      if (!control) {
        return;
      }
      if (control.id === "theme-toggle") {
        toggleTheme();
      } else if (control.id === "sidebar-toggle") {
        toggleSidebar();
      } else if (control.dataset.tab) {
        activateTab(control.dataset.tab);
      } else if (control.dataset.diagram) {
        handleDiagramAction(control.dataset.diagram);
      }
    });

    document.addEventListener("keydown", (event) => {
      const tab = event.target instanceof Element ? event.target.closest("[data-tab]") : null;
      if (!tab || (event.key !== "ArrowLeft" && event.key !== "ArrowRight")) {
        return;
      }
      event.preventDefault();
      const tabs = [...document.querySelectorAll("[data-tab]")];
      const index = tabs.indexOf(tab);
      const next = tabs[(index + (event.key === "ArrowRight" ? 1 : -1) + tabs.length) % tabs.length];
      if (next) {
        activateTab(next.dataset.tab);
        next.focus();
      }
    });
  }

  /* Initialization -------------------------------------------------------- */

  function init() {
    const theme =
      root.getAttribute("data-theme") ||
      (darkQuery && darkQuery.matches ? "dark" : "light");
    applyTheme(theme);

    const storedWidth = Number.parseInt(read(KEYS.sidebarWidth, ""), 10);
    if (Number.isFinite(storedWidth) && storedWidth > 0) {
      applySidebarWidth(storedWidth);
    }

    setCollapsed(read(KEYS.sidebarCollapsed, "false") === "true", false);
    activateTab(read(KEYS.activeTab, "files"), false);
    initResizer();
    initViewportWatcher();
    initTreePersistence();
    applyTreeState();
    initHeadings();
    initDiagram();
    initControls();
    initFragmentNavigation();
    scrollToHash();

    if (darkQuery && darkQuery.addEventListener) {
      darkQuery.addEventListener("change", (event) => {
        if (!read(KEYS.theme, "")) {
          applyTheme(event.matches ? "dark" : "light");
        }
      });
    }
  }

  if (document.readyState === "loading") {
    document.addEventListener("DOMContentLoaded", init, { once: true });
  } else {
    init();
  }
})();
