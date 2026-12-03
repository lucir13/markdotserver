# Architecture

`markdotserver` is a single-process ASGI application with no database, build step or
background services.

## Module map

```text
src/markdotserver/
├── __main__.py              CLI parsing, configuration, Uvicorn startup
├── config.py                AppConfig, root validation and limits
├── filesystem.py            Confined read-only filesystem and directory tree
├── graphviz_renderer.py     Shell-free dot -Tsvg subprocess with timeout
├── markdown_renderer.py     Markdown-It, Pygments, links, headings, DOT fences
├── app.py                   FastAPI factory, state, templates, static, errors
├── routes.py                HTTP routes and response shaping
├── templates/               Jinja2 full pages and partials
└── static/                  CSS and JavaScript
tests/                       pytest modules, one per source module
```

Tests live in a top-level `tests/` directory rather than inside the package, so they
are never packaged into the wheel. The browser assets are package data, so an editable
install and a wheel both include them.

## Startup

1. `python -m markdotserver` parses arguments.
2. `AppConfig` expands and resolves `--root`, checks that it is a readable directory
   and validates the host, port, Graphviz engine and timeout, the size limits, the
   tree depth and cache lifetime, the embedded-diagram limit, the render deadline and
   the worker and cache sizes.
3. `serve()` binds the configured host and port itself, so a busy or unbindable
   address raises a catchable `OSError` instead of being reported by Uvicorn with
   its own exit status.
4. `create_app()` builds `Filesystem`, `GraphvizRenderer` and `MarkdownRenderer`,
   loads Jinja2 templates and mounts `/static`.
5. Uvicorn serves the application on the already-bound listener socket.

Invalid configuration exits with status `2` before the server starts.

## Application state

`create_app()` stores shared objects on `app.state`:

| Attribute | Purpose |
|---|---|
| `config` | Validated `AppConfig`. |
| `filesystem` | Confined filesystem rooted at the documentation directory. |
| `graphviz` | SVG renderer shared by document pages and embedded fences. |
| `markdown_renderer` | Configured Markdown renderer. |
| `templates` | Jinja2 environment with the `urlpath` filter. |
| `render_executor` | Bounded pool that runs Markdown and Graphviz work. |
| `pygments_light_css` | Generated light-theme Pygments rules. |
| `pygments_dark_css` | Generated dark-theme Pygments rules. |
| `pygments_stylesheet` | Both rule sets combined, served from `/pygments.css`. |

The factory accepts optional `filesystem`, `graphviz` and `markdown` arguments for
deterministic tests. Production callers pass only the configuration.

## Request flow

### Full page

1. Route receives `/view/{path}`.
2. `Filesystem.inspect()` validates path syntax, rejects hidden components, resolves
   symlinks, checks that the real path is inside the root, and returns the canonical
   path, the root-relative path and the kind in a single step. Nothing downstream
   resolves the same path again.
3. A directory resolves to a listing page; anything that is not a document kind is
   rejected.
4. Fast filesystem reads run with `asyncio.to_thread`. Markdown rendering and Graphviz
   subprocesses run on the dedicated bounded `render_executor` instead, so a slow
   document cannot starve cheap routes.
5. Markdown, Graphviz, directory, image or text content is turned into a `DocumentView`.
6. The cached tree and nested headings are collected.
7. `index.html` renders the complete shell and document partial.

### HTML fragment

The same document pipeline runs, but the response contains:

- the document partial
- the toolbar with `data-swap-oob="true"`
- the headings panel with `data-swap-oob="true"`

The URL is pushed by the requesting link, and the content pane is swapped in place.

### Graphviz

A standalone DOT document is read, checked with a probe render, and displayed through
`/api/svg/{path}`. The renderer memoises successful output on a digest of the DOT
source, so the probe and the image request share one subprocess even though they are
two separate HTTP requests. Dedicated SVG headers prevent the response from being
treated as a document.

### Error

Filesystem, Graphviz and HTTP exceptions have registered handlers. They render a
safe error panel inside the full shell for normal requests, or an error fragment with
out-of-band toolbar and headings for fragment requests. Unexpected exceptions are
logged and rendered as a generic `500`.

Error rendering is defensive by construction: the styled error page needs the
directory tree, and building that tree may be exactly what just failed, so the error
path swallows any exception while assembling its context and degrades to an empty
tree. If even the fallback renderer fails, a minimal hard-coded HTML document is
returned, so an error response is never an empty body without a `Content-Type`.

## HTTP interface

| Method and path | Response |
|---|---|
| `GET /` | Redirect to the default document, or the welcome page. Fragment-aware. |
| `GET /reload` | Invalidate the tree cache, then redirect to `/`. |
| `GET /reload/{path}` | Invalidate the tree cache, then redirect to the document; supports `?mode=source`. |
| `GET /view/{path}` | Full page, or HTML fragment when `X-Fragment: true`. |
| `GET /view/{directory}` | Index listing of the visible entries in that directory. |
| `GET /view/{path}?mode=source` | Source text for Markdown, Graphviz, SVG or text. |
| `GET /api/tree` | JSON tree: `{"tree": [...]}`. |
| `GET /api/tree/html` | Rendered tree partial with a forced rescan; API only. |
| `GET /api/headings/{path}` | JSON headings: `{"headings": [...]}`. |
| `GET /api/render/{path}` | Document partial for one file. |
| `GET /api/svg/{path}` | Rendered SVG, or an attachment with `?download=1`; carries an `ETag` and answers `304` to a matching `If-None-Match`. |
| `GET /api/source/{path}` | Plain-text source for supported documents. |
| `GET /assets/{path}` | Raster or SVG image asset. |
| `GET /pygments.css` | Generated syntax-highlighting stylesheet, cacheable. |
| `GET /favicon.ico` | `204 No Content`; the viewer has no icon of its own. |
| `GET /health` | `{"status": "ok"}`. |

Every route also accepts `HEAD`. FastAPI does not derive `HEAD` from `GET` the way
Starlette's own routing does, and health probes and link checkers commonly use it, so
the methods are declared explicitly. `HEAD` stops after path validation: no file is
read, no Markdown is rendered and no Graphviz process runs, because the body would be
discarded anyway.

Dynamic responses use `Cache-Control: no-store` (pages and JSON) or `no-cache`
(assets and SVG); `/pygments.css` is the one cacheable asset the application
generates. Every response the application produces carries the same security header
set: `X-Content-Type-Options: nosniff`, `Referrer-Policy: no-referrer`,
`X-Frame-Options: DENY` and a `Content-Security-Policy`. Routes attach the headers
themselves, and an application-level middleware fills in any that are missing, which
covers the mounted static filesystem and the responses Starlette synthesises without
overwriting a stricter value a route already chose. Rendered SVG is served under a
stricter sandbox policy of its own.

## Rendering contracts

- **Markdown renderer** returns HTML plus a nested heading outline. It owns link
  rewriting, image rewriting, Pygments output, duplicate heading IDs and embedded DOT
  fences.
- **Graphviz renderer** accepts DOT text, writes it to the subprocess on standard
  input and returns validated SVG bytes. It never writes files, never invokes a shell
  and never accepts an executable or flags from HTTP input.
- **Filesystem** is the only component that resolves route paths. Every route that
  touches a file goes through it. It also owns the depth-bounded, TTL-cached directory
  tree and reads files through a descriptor opened with `O_NOFOLLOW`.

## Templates and assets

- `base.html` contains the document shell only. It has no inline script and no inline
  style block, so the page satisfies its own Content-Security-Policy. Every script and
  stylesheet is served locally.
- `index.html` composes the toolbar, sidebar, tree, headings and content pane.
- Partials under `templates/partials/` cover the toolbar, tree, headings, document
  variants (including the directory index) and error panel.
- `static/css/app.css` contains the responsive light/dark layout.
- `static/js/theme.js` is the pre-paint theme bootstrap. It is separate from `app.js`
  so it can run synchronously in `<head>` without being deferred.
- `static/js/app.js` implements theme, sidebar, tabs, tree expansion, headings,
  diagram controls and fragment navigation.

All rendering is server-side. JavaScript enhances navigation and local preferences;
it does not render documents.

## Concurrency and caching

FastAPI handles requests asynchronously. Fast filesystem reads run with
`asyncio.to_thread`; Markdown rendering and Graphviz subprocesses run on a separate
bounded pool so that a few expensive documents cannot exhaust the default pool and
stall every other route, including `/health`.

Three caches bound the cost of a request:

| Cache | Scope | Invalidation |
|---|---|---|
| Directory tree | Per `Filesystem`, TTL of `tree_cache_ttl` seconds | Expiry, or `/reload` invalidates the cache; `/api/tree/html` forces a rescan |
| Rendered SVG | Per renderer, keyed on a digest of the DOT source | Content-addressed, so an edited file misses automatically; LRU-bounded by `svg_cache_entries` |
| Pygments CSS | Per process, generated once at startup | Never changes for the life of the process |

Document text itself is never cached: an external edit is visible on the next request.

Rendering is also bounded. The tree stops descending at `max_tree_depth` and marks the
cut-off directory as truncated, which keeps both the Python recursion and the Jinja
macro recursion finite. A single Markdown document renders at most
`max_embedded_diagrams` Graphviz fences and stops starting new ones once
`render_deadline` seconds have elapsed, so one file cannot hold a worker thread
indefinitely.

## Extension points

- Add a file kind in `filesystem.py`, then branch in `_build_document()` and the
  document partial.
- Add Markdown syntax through Markdown-It plugins in `MarkdownRenderer`.
- Replace Graphviz behaviour by injecting a different renderer into `create_app()`.
- Add a route in `routes.py`; keep path access routed through `Filesystem`.

## Related documentation

- [Security model](security.md)
- [Testing](testing.md)
- [Detailed design](design.md)
