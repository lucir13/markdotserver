# Limitations

`markdotserver` deliberately stays small. The following limitations are known and
accepted for this version.

## Deployment and trust

- No authentication or user accounts.
- No HTTPS; use a TLS-terminating reverse proxy if needed.
- No public-deployment hardening, rate limiting or access control.
- The default bind address is loopback only.
- Documentation content, and especially DOT source, is trusted input.
- Graphviz is not sandboxed and may consume CPU or memory up to the timeout.
- The server process can read every file the operating-system account can read, but
  routes are confined to the configured root.

## Rendering

- The Graphviz executable is chosen once at startup (`--graphviz-engine`, default
  `dot`) and cannot be changed per request or per document.
- Mermaid, PlantUML and other diagram languages are not supported.
- PDF and office documents are not supported.
- Raw HTML in Markdown is disabled by design.
- Markdown linkification and typographic replacements are disabled.
- JavaScript embedded in Markdown or SVG is not executed, but URLs and text are
  displayed.
- A single Markdown document renders at most `max_embedded_diagrams` Graphviz fences
  and stops starting new ones after `render_deadline` seconds; the remaining fences
  show an explanatory notice instead of a diagram.
- Very large diagrams can produce large SVG responses and slow pages.
- Rendered SVG is memoised on a digest of the DOT source, but document text is not
  cached: every request re-reads and re-renders Markdown.
- A `HEAD` request to `/api/svg/{path}` validates the path and reads the source but
  does not render it, so it answers `200` even for DOT source that a `GET` would
  fail to render. Link checkers that rely on `HEAD` will not detect broken diagrams.
- There is no custom theme, custom CSS or configuration file.

## Navigation and content

- No full-text search.
- No recent-documents list.
- No keyboard shortcut palette.
- No breadcrumb navigation or previous/next links.
- No live reload or file watching; refresh manually after external edits.
- The tree is built in full rather than loaded lazily, but it is cached for
  `tree_cache_ttl` seconds, so a file added outside the server can take up to that
  long to appear unless the Refresh control is used, which forces a rescan.
- The tree stops descending at `max_tree_depth` levels; a cut-off directory is marked
  as truncated and its deeper contents are not listed.
- Hidden and unsupported files are not listed at all.
- Only one documentation root is served per process.
- The default document is limited to `README.md`, `readme.md`, `index.md` or
  `INDEX.md`.

## Performance

- No persistence, database or generated index.
- Caches are in-memory, bounded and per-process: the directory tree (TTL), rendered
  SVG (LRU, `svg_cache_entries`) and the generated Pygments stylesheet. They do not
  survive a restart and are not shared between processes.
- Markdown rendering and Graphviz subprocesses run on a bounded worker pool
  (`render_workers`); requests beyond the pool queue rather than run concurrently.

## Packaging and browser

- All front-end assets are served locally; the browser makes no external requests.
- The project requires Python 3.12 or newer.
- Graphviz must be installed by the operating system; it is not bundled.
- Node.js, npm and a frontend build are not used and are not required.
- Browser-only features such as drag resizing require JavaScript.

## Deferred work

The following are explicitly out of scope for the core viewer:

- full-text search
- live reload and file watching
- lazy or paginated tree loading
- caching of rendered Markdown
- Mermaid and PlantUML
- PDF viewing
- keyboard shortcuts
- recently viewed documents
- authentication and HTTPS

These are candidates for later work, not hidden features.
