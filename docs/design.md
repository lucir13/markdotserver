# markdotserver — detailed design

| Field | Value |
|---|---|
| Status | Implementation-ready |
| Version | 0.3.0 |
| Target platform | Linux, Python 3.12+ (Ubuntu 24.04+ primary) |
| Licence | MIT |

## 1. Overview

`markdotserver` is a small, self-hosted, read-only documentation viewer. It is
conceptually similar to `python -m http.server`, but instead of exposing source
files it renders documentation:

- Markdown is converted to HTML on demand.
- Graphviz `.dot` and `.gv` files are rendered to SVG on demand.
- Images, SVG files and plain text are displayed safely.
- A two-pane browser interface provides a directory tree, a headings table of
  contents, a toolbar and a document pane.

The viewer serves an existing directory tree as-is. It does not write to the
documentation directory, generate a static site, require a manifest or require
frontend tooling.

## 2. Goals and non-goals

### Goals

- Start with one command pointing at any existing directory.
- Render Markdown and Graphviz on demand.
- Resolve relative Markdown links and images against the source document.
- Support embedded Graphviz diagrams in Markdown.
- Provide bookmarkable document URLs, deep links and browser history navigation.
- Use server-side HTML rendering with fragment swaps for partial updates.
- Keep the implementation small, modular and dependency-light.
- Confine all filesystem access to the configured documentation root.
- Reflect external file changes without restarting the server.
- Provide automated pytest coverage for filesystem, rendering and HTTP behaviour.

### Non-goals for this version

The following are deliberately deferred:

- Full-text search.
- Automatic file watching or live reload.
- Caching of rendered Markdown or document text; only the directory tree and
  rendered SVG are cached, both bounded and in memory.
- Per-request choice of Graphviz layout engine; the executable is selected once at
  startup with `--graphviz-engine`.
- Mermaid, PlantUML or PDF rendering.
- Keyboard shortcuts and recently viewed documents.
- File upload, editing, deletion, terminal access or any write operation.
- Authentication, HTTPS and public-Internet deployment hardening.
- SQLite or any persistent storage.

## 3. Principles

1. **Render on demand.** No generated files and no build directory.
2. **Server-side first.** HTML is produced by Jinja2; the interface script only
   swaps fragments.
3. **Read-only.** The application never creates, modifies or deletes documentation
   files, including Graphviz intermediates.
4. **Simple boundaries.** Filesystem access, rendering, HTTP routing and presentation
   are separate modules.
5. **Safe by default.** Raw Markdown HTML is disabled, URLs are validated, paths are
   resolved and confined, and supported asset types are allowlisted.
6. **No unnecessary abstraction.** Use small functions and dataclasses, not class
   hierarchies or dependency-injection frameworks.
7. **Incremental delivery.** Each milestone ends with tests that can run alone.

## 4. Runtime architecture

```text
                  ┌──────────────────────────────────────────┐
                  │ Browser                                  │
                  │ HTML + small vanilla JS (no libraries)   │
                  └───────────────────┬──────────────────────┘
                                      │ HTTP
                  ┌───────────────────▼──────────────────────┐
                  │ Uvicorn / FastAPI                        │
                  │                                          │
                  │ routes.py                                │
                  │   ├── AppConfig / app.state              │
                  │   ├── Filesystem                         │
                  │   ├── MarkdownRenderer ──┐               │
                  │   ├── GraphvizRenderer ◄──┘              │
                  │   └── Jinja2 templates                   │
                  └───────────────────┬──────────────────────┘
                                      │ subprocess (stdin/stdout)
                  ┌───────────────────▼──────────────────────┐
                  │ dot -Tsvg                                │
                  │ (locally installed Graphviz executable)  │
                  └──────────────────────────────────────────┘
```

- The server is one process running under Uvicorn.
- Filesystem reads and rendering are synchronous functions. Async route handlers call
  them off the event loop: fast filesystem reads go through `asyncio.to_thread`, while
  Markdown rendering and Graphviz subprocesses run on a dedicated bounded
  `ThreadPoolExecutor` (`render_workers` threads, shared process-wide), so a few slow
  documents cannot exhaust the default pool and stall cheap routes.
- No background workers, queues or scheduled tasks are required.
- Fragment requests receive HTML fragments. Other requests receive the complete page.

### Request flow: Markdown document

1. Route resolves and validates the requested path through `Filesystem.inspect()`,
   which returns the resolved path, the root-relative path and the file kind in one
   step; later reads reuse the resolved path.
2. The file is read as UTF-8 text.
3. `MarkdownRenderer.render()` parses the document, assigns heading IDs, rewrites
   relative links and images, highlights code and renders embedded Graphviz.
4. The renderer returns HTML and a heading tree.
5. The route returns either the complete `index.html` page or a fragment containing
   the document plus out-of-band headings/toolbar replacements.

### Request flow: Graphviz document

1. Route resolves and reads the DOT source.
2. `GraphvizRenderer.render_svg()` runs `dot -Tsvg` with a timeout and size limit.
3. The route first renders the source to detect errors and produce a readable error
   panel if needed.
4. On success the document pane references the SVG with
   `<img src="/api/svg/{path}">`; the browser fetches the SVG from the dedicated
   image response route. The renderer memoises successful output on a digest of the
   source, so the probe and the image fetch share one subprocess.
5. Zoom, fit page, fit width, fit height and download controls are shown in the toolbar.

## 5. Project layout

```text
pyproject.toml
README.md
LICENSE
SECURITY.md
THIRD_PARTY_NOTICES.md

src/
└── markdotserver/
    ├── __init__.py
    ├── __main__.py
    ├── app.py
    ├── config.py
    ├── filesystem.py
    ├── markdown_renderer.py
    ├── graphviz_renderer.py
    ├── routes.py
    ├── templates/
    │   ├── base.html
    │   ├── index.html
    │   └── partials/
    │       ├── toolbar.html
    │       ├── directory_tree.html
    │       ├── headings.html
    │       ├── document.html
    │       └── error.html
    └── static/
        ├── css/app.css
        └── js/
            ├── app.js
            └── theme.js

tests/
├── app_test.py
├── config_test.py
├── filesystem_test.py
├── graphviz_renderer_test.py
├── license_test.py
├── main_test.py
├── markdown_renderer_test.py
├── routes_test.py
└── scaffold_test.py

docs/
├── index.md
├── design.md
└── ... (installation, usage, formats, architecture, security, testing, limitations)

examples/
├── README.md
├── markdown_features.md
├── architecture/
│   ├── overview.md
│   └── pipeline.dot
├── diagrams/
│   ├── flowchart.dot
│   ├── state_machine.dot
│   └── clusters.dot
└── images/
    └── screenshot.png
```

Tests live in a top-level `tests/` directory, one `*_test.py` module per source
module, so they are never packaged into the wheel.

### Module responsibilities

| Module | Responsibility |
|---|---|
| `config.py` | `AppConfig`, CLI value validation, root validation, limits. |
| `filesystem.py` | Path confinement, file kinds, directory listing/tree, default document, text reads. |
| `markdown_renderer.py` | Markdown parsing, heading IDs, TOC data, link rewriting, syntax highlighting, embedded DOT. |
| `graphviz_renderer.py` | DOT-to-SVG subprocess execution, timeout, limits, output validation, errors. |
| `routes.py` | HTTP routes, request mode handling, response assembly, status codes. |
| `app.py` | `create_app(config)`, static/template setup, exception handlers. |
| `__main__.py` | `argparse`, validation failure reporting, programmatic Uvicorn startup. |
| Templates | HTML shell, toolbar, tree, headings, document and error fragments. |
| `app.css` / `app.js` | Layout, typography, themes, resizing, fragment navigation, zoom controls. |

## 6. Configuration and startup

### Command line

```bash
python -m markdotserver --root /path/to/documentation
python -m markdotserver --root /path/to/documentation --host 127.0.0.1 --port 8000
```

| Argument | Default | Meaning |
|---|---|---|
| `--root` | current working directory | Documentation root; must exist, be a directory and be readable. |
| `--host` | `127.0.0.1` | Uvicorn bind address. |
| `--port` | `8000` | Uvicorn TCP port. |
| `--graphviz-engine` | `dot` | Graphviz executable used to render diagrams. |
| `--graphviz-timeout` | `10.0` | Maximum seconds allowed for one Graphviz render. |
| `--max-graphviz-source-bytes` | `2000000` | Maximum DOT source size in bytes. |
| `--max-graphviz-output-bytes` | `32000000` | Maximum rendered SVG size in bytes. |
| `--max-text-file-bytes` | `5000000` | Maximum Markdown, SVG or plain-text document size in bytes. |
| `--max-tree-depth` | `32` | Maximum depth of the sidebar directory tree. |
| `--tree-cache-ttl` | `2.0` | Seconds the directory tree is cached between scans. |
| `--max-embedded-diagrams` | `32` | DOT fences rendered per document. |
| `--render-deadline` | `30.0` | Seconds before a document stops rendering fences. |
| `--render-workers` | `4` | Dedicated Markdown/Graphviz thread pool size. |
| `--svg-cache-entries` | `32` | Memoised rendered SVGs. |
| `--version` | — | Print the package version and exit. |
| `--help` | — | Standard argparse help. |

A port that cannot be bound prints `cannot serve on HOST:PORT` and exits with status
`2` instead of a traceback; `Ctrl+C` exits cleanly with status `0`. The listener
socket is bound before Uvicorn starts and handed to it, because Uvicorn reports bind
failures itself (and exits with status `1`) when it does the binding — pre-binding is
what makes the friendly message and the documented exit status real rather than dead
code.

### `AppConfig`

`AppConfig` is a frozen dataclass:

```text
root: Path                         # resolved, absolute, validated
host: str
port: int
graphviz_engine: str = "dot"       # exposed as --graphviz-engine
graphviz_timeout: float = 10.0
max_graphviz_source_bytes: int = 2_000_000
max_graphviz_output_bytes: int = 32_000_000  # small graphs can expand enormously
max_text_file_bytes: int = 5_000_000
max_tree_depth: int = 32           # tree walk and template recursion bound
tree_cache_ttl: float = 2.0        # seconds a built tree is reused
max_embedded_diagrams: int = 32    # DOT fences rendered per document
render_deadline: float = 30.0      # seconds before a document stops rendering fences
render_workers: int = 4            # dedicated Markdown/Graphviz thread pool
svg_cache_entries: int = 32        # memoised rendered SVGs
```

Every field is validated: integers must be positive `int`s, durations finite positive
floats, and the host/port/engine must be usable. Invalid values raise `ConfigError`
before Uvicorn starts.

`--root` is validated before Uvicorn starts:

1. Expand the user path and resolve it strictly.
2. Require an existing directory.
3. Require read and execute permission.
4. Store the resolved path, so later containment checks compare real paths.

Validation failures print a concise message to stderr and exit with status 2.

### `src/` layout and startup

The package uses a `src/` layout. After one editable install, the required command
works from the repository root:

```bash
pip install -e .
python -m markdotserver --root examples
```

`pyproject.toml` also exposes a `markdotserver` console script for convenience, but
`python -m markdotserver` is the documented primary entry point.

## 7. Filesystem model and path confinement

### File kinds

| Kind | Extensions | Rendering |
|---|---|---|
| `MARKDOWN` | `.md`, `.markdown` | Markdown HTML |
| `GRAPHVIZ` | `.dot`, `.gv` | Generated SVG |
| `SVG` | `.svg` | SVG image |
| `IMAGE` | `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp` | Image |
| `TEXT` | `.txt` | Preformatted text |
| `DIRECTORY` | — | Expandable tree node |
| `UNSUPPORTED` | everything else | Hidden from tree; rejected by routes |

The kind mapping is a single module-level table. Adding a new renderable format means
adding a kind mapping, a rendering branch and a template branch.

### Entry model

```text
Entry:
    name: str                 # display name
    path: str                 # POSIX-style path relative to the root
    kind: FileKind
    children: tuple[Entry]    # directories only
```

JSON serialization uses `name`, `path`, `kind` and, for directories, `children`.

### Directory listing rules

- Skip names beginning with `.` (hidden files and directories).
- Show directories and supported files. Unsupported files are omitted.
- Sort directories before files.
- Within each group sort case-insensitively by name, with a stable name tie-breaker.
- Resolve symlinks; omit entries whose resolved target is outside the root, hidden,
  or not a regular directory/file.
- Directories are navigation nodes and also viewable URLs: `/view/<dir>` renders an
  index of the directory's visible entries.

The tree is built in full, which keeps it usable without JavaScript and avoids
per-directory JSON round trips, but the result is cached for `tree_cache_ttl` seconds
because a build stats every visible file. The toolbar Reload control navigates through
`/reload`, which invalidates the cache before the full page load. The walk stops
descending at `max_tree_depth` and marks the cut-off directory with `truncated=True`,
which the template renders as
"Deeper levels are not listed." This keeps both the Python walk and the recursive
Jinja macro finite even for pathological trees.

### Resolution algorithm

All route-provided paths go through one resolver:

1. Reject null bytes. Reject backslashes only on Windows, where they separate path
   components; on POSIX a backslash is an ordinary filename character, and the tree
   and the router must agree on what is reachable.
2. Reject absolute paths and Windows drive/UNC-like forms.
3. Split the URL path into POSIX components.
4. Reject any `..` component.
5. Reject any component beginning with `.` (hidden).
6. Join the components to the configured root and resolve the result strictly.
7. Require the resolved target to be inside the resolved root using
   `Path.is_relative_to`.
8. Re-check the resolved relative components for hidden names. This catches a
   non-hidden symlink whose target is inside the root but under a hidden directory.
9. Require the expected object type (file or directory).
10. Determine the `FileKind` and enforce an explicit allowlist for the route.

URL decoding happens before this function is called. A double-encoded traversal
sequence remains a literal filename and cannot escape the root; single-encoded
traversal is rejected by the component rules. Symlinks are allowed only when their
resolved target remains inside the root.

### Default document

When no document is specified, the root is checked in this exact order:

1. `README.md`
2. `readme.md`
3. `index.md`
4. `INDEX.md`

If one exists and is a supported Markdown file, `GET /` responds with a `307`
redirect to `/view/{path}`. If none exists, `GET /` renders the welcome page.

The welcome page shows the documentation directory name and a list of available
documents generated from the same visible tree.

### Text reads

- Markdown, DOT and text are read with `utf-8-sig` and `errors="replace"`.
- Text-like source endpoints have a configurable maximum size. Oversized files
  produce `413 Payload Too Large` rather than consuming unbounded memory.
- Binary images are streamed from a descriptor opened with `O_NOFOLLOW`; they are
  never decoded as text, and the final path component cannot be swapped for a
  symlink between resolution and reading.

## 8. Rendering architecture

The route dispatches on `FileKind`:

| Kind | Rendered pane | Source mode |
|---|---|---|
| `MARKDOWN` | Markdown HTML + heading TOC | Escaped Markdown source |
| `GRAPHVIZ` | SVG diagram + diagram controls | Escaped DOT source |
| `IMAGE` | `<img>` pointing to `/assets/...` | Not available |
| `SVG` | `<img>` pointing to `/assets/...` | Escaped SVG source |
| `TEXT` | `<pre>` | Escaped source |
| `DIRECTORY` | Not viewable; 404 | — |

### 8.1 Markdown renderer

#### Parser configuration

`markdown-it-py` is configured with the `default` preset, which covers headings,
paragraphs, ordered/unordered and nested lists, tables, blockquotes, inline code,
fenced code, horizontal rules, links and images. `mdit-py-plugins` adds task lists.
Pygments provides syntax highlighting.

```text
MarkdownIt("default", {
    "html": False,
    "linkify": False,
    "typographer": False,
})
+ tasklists_plugin
+ custom fence renderer (Pygments + DOT)
+ custom link_open / image rules
+ heading-ID core rule
```

Raw HTML is disabled by default. There is no configuration switch to enable it.

#### Heading IDs and table of contents

A core rule walks heading tokens after block parsing. For each heading:

1. Extract plain text from the inline token (text and inline-code content; markup is
   not included).
2. Generate a GitHub-style slug: lowercase, remove punctuation, trim, replace runs
   of whitespace with `-`. Unicode word characters are retained.
3. If empty, use `section`.
4. Track collisions and append `-2`, `-3`, and so on for duplicates. The suffix
   probe checks every id already assigned (not just the base slug), so a literal
   heading such as `A-2` cannot collide with a generated `a-2`. Ids used by the
   page shell (`content`, `toolbar`, `sidebar`, `headings`, ...) are reserved up
   front, so a heading can never duplicate an application element id or shadow
   the skip-link anchor.
5. Set the `id` attribute on the heading token.

The same token pass produces the TOC data:

```text
Heading(level, text, id)
```

The server groups headings into a nested structure using a level stack. Skipped
levels are placed at the nearest available parent. The template renders nested
lists; the client does not build the TOC.

#### Link and image rewriting

Resolution is relative to the containing Markdown file, not the application root.

| Markdown construct | Target | Rewritten URL |
|---|---|---|
| Link | `.md`, `.markdown`, `.dot`, `.gv`, `.txt`, `.svg`, image | `/view/{path}` |
| Image | `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.svg` | `/assets/{path}` |
| Image | `.dot`, `.gv` | `/api/svg/{path}` |
| Any | `http:`, `https:`, protocol-relative | Unchanged; external links get `rel="noopener noreferrer"` |
| Any | `mailto:` | Allowed for links, unchanged |
| Any | fragment only (`#section`) | Unchanged |
| Any | root-relative (`/docs/a.md`) | Resolved from the documentation root |
| Any | unsafe scheme (`javascript:`, `data:`, `file:`, ...) | Rejected |
| Any | path escaping the root (`../../...`) | Not rewritten; the route still rejects it if followed |

Relative target computation uses POSIX path joining and normalization. Query strings
and fragments are preserved. Each path component is percent-encoded with `/` allowed
as a separator.

Internal `/view/...` links receive fragment-navigation attributes (`data-get`,
`data-target="#content"`, `data-push-url="true"`). Plain `href` attributes remain, so
navigation works without JavaScript.

#### Syntax highlighting

The custom fence renderer resolves a Pygments lexer by the fence language. Unknown
languages fall back to a plain lexer. Output is escaped HTML wrapped in a
`<pre class="highlight"><code>` block. Language names used in CSS classes are escaped.
Pygments CSS for light and dark themes is generated once at application startup and
served as a separate cacheable stylesheet at `/pygments.css` rather than inlined into
every page, which the page Content-Security-Policy forbids.

#### Embedded Graphviz

Fences with the language identifiers `dot` or `graphviz` are rendered by
`GraphvizRenderer` during Markdown rendering:

````markdown
```dot
digraph G {
    Idle -> Running
    Running -> Finished
    Running -> Failed
    Failed -> Idle
}
```
````

Successful output is embedded as an image:

```html
<figure class="embedded-diagram">
  <img src="data:image/svg+xml;base64,..." alt="Embedded Graphviz diagram">
</figure>
```

Using an image data URL avoids writing intermediate files and avoids injecting
generated SVG markup into the HTML document. It also needs no server-side diagram
store. The tradeoff is a larger HTML response for large diagrams, which is acceptable
for local documentation.

Render failures produce an escaped `<div class="render-error">` with a short,
actionable message. Raw stderr is escaped before display.

External DOT files referenced with image syntax are rendered through
`/api/svg/{path}`, which keeps the HTML small and gives the diagram its own HTTP
resource.

### 8.2 Graphviz renderer

#### Invocation

```text
argv = [engine, "-Tsvg"]          # engine is fixed to "dot" initially
stdin = DOT source encoded as UTF-8
stdout = SVG bytes
stderr = diagnostic bytes
shell = False
timeout = configured seconds
```

The renderer never writes an intermediate file. It rejects DOT input larger than
`max_graphviz_source_bytes` before starting the process. The engine name is not
accepted from HTTP requests.

The Python `graphviz` package is present in the shared environment, but the renderer
invokes the installed executable directly because the package's pipe API does not
expose a hard timeout. This is an explicit implementation decision; the OS-level
Graphviz installation is the actual rendering dependency.

#### Error types

| Error | Trigger | HTTP mapping |
|---|---|---|
| `GraphvizNotFound` | Executable missing or not executable | 503 |
| `GraphvizSourceTooLarge` | Input exceeds the configured limit | 413 |
| `GraphvizOutputTooLarge` | Output exceeds the configured limit | 413 |
| `GraphvizTimeout` | Process exceeds the timeout | 504 |
| `GraphvizRenderError` | Non-zero exit or invalid SVG output | 422 |
| Unexpected exception | Bug or OS failure | 500 |

Errors include sanitized text suitable for display. The standalone document route
catches these errors and renders an error panel with status 200, because the
document itself was found and the viewer successfully explained the rendering
problem. The `/api/svg` route returns the corresponding 4xx/5xx status for direct
requests.

#### SVG validation

Output must be non-empty, no larger than `max_graphviz_output_bytes` (checked before
anything else, since a small graph can expand enormously), start with an XML
declaration, DOCTYPE, comment or the `<svg` tag, and declare the SVG namespace on
that root element. Below `_DEEP_VALIDATION_LIMIT` bytes the output is additionally
parsed as XML and walked: `script` elements, `on*` event-handler attributes and
`javascript:` hyperlinks (after lower-casing and stripping control characters and
whitespace) are rejected. The default output limit equals `_DEEP_VALIDATION_LIMIT`,
so accepted output is always fully walked unless the operator raises the limit. The
checks are structural rather than raw byte scans, so a node label containing the text
`<script>` or `onload=` cannot cause a false rejection. Only validated SVG bytes are
served, and the route does not inject the SVG into the main HTML.

#### SVG response headers

```text
Content-Type: image/svg+xml; charset=utf-8
Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline';
                         frame-ancestors 'none'; sandbox
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: no-referrer
Cache-Control: no-cache
ETag: "<sha256 of the DOT source>"
```

The `ETag` is the same digest the render cache is keyed on, so a matching
`If-None-Match` is answered `304 Not Modified` without running Graphviz again.

When `?download=1` is present, add an RFC 6266 disposition with both a printable-ASCII
fallback (accents decomposed, unsafe characters replaced) and a UTF-8 extended value
for the real name:

```text
Content-Disposition: attachment; filename="<ascii-stem>.svg"; filename*=UTF-8''<percent-encoded>.svg
```

### 8.3 Image, SVG and text rendering

- Raster images and SVG files are displayed with `<img>` and served by `/assets`.
- SVG files are never inlined into the main HTML.
- `/assets` uses an explicit extension-to-MIME allowlist and rejects Markdown, DOT,
  text, unknown files and hidden paths.
- SVG asset responses use the same restrictive CSP and `nosniff` headers as generated
  Graphviz SVGs.
- Text files are escaped and shown in `<pre>` blocks.
- Source mode shows escaped raw source for Markdown, DOT, TXT and SVG. Binary images
  report that source view is unavailable.

## 9. HTTP interface

### Route summary

| Method | Route | Response |
|---|---|---|
| GET, HEAD | `/` | 307 to default document, or 200 welcome page; fragment-aware |
| GET, HEAD | `/reload` | Invalidate the tree cache and 303 to `/` |
| GET, HEAD | `/reload/{path:path}` | Invalidate the tree cache and 303 to the document; supports `?mode=source` |
| GET, HEAD | `/view/{path:path}` | 200 full page or HTML fragment; directory index for directories; supports `?mode=source` |
| GET, HEAD | `/api/tree` | `application/json` visible tree |
| GET, HEAD | `/api/tree/html` | HTML tree fragment with a forced rescan; API only, not used by the interface |
| GET, HEAD | `/api/headings/{path:path}` | `application/json` heading metadata |
| GET, HEAD | `/api/render/{path:path}` | Rendered HTML fragment |
| GET, HEAD | `/api/svg/{path:path}` | `image/svg+xml`, optional download, `ETag`/`304` revalidation |
| GET, HEAD | `/api/source/{path:path}` | `text/plain; charset=utf-8` |
| GET, HEAD | `/assets/{path:path}` | Allowlisted image MIME type |
| GET, HEAD | `/pygments.css` | Generated syntax-highlighting stylesheet |
| GET, HEAD | `/favicon.ico` | 204 No Content |
| GET, HEAD | `/health` | `application/json` |
| GET, HEAD | `/static/...` | CSS, JavaScript |

`HEAD` is declared explicitly on every application route because FastAPI, unlike
Starlette's own routing, does not derive it from `GET`; health probes and link
checkers use it. `HEAD` requests stop after path validation — no file read, no
Markdown render, no Graphviz subprocess — because the body would be discarded
anyway. `/assets/` still reports the accurate `Content-Length` from `fstat()`.

### Full page versus fragment

- `X-Fragment: true` selects fragment mode.
- `/view/{path}` fragment response contains:
  - The rendered document as the content inner HTML.
  - An out-of-band replacement for the headings panel.
  - An out-of-band replacement for the toolbar, including diagram controls.
- Without the header, `/view/{path}` renders `index.html` with the same data.
- `/reload/{path}` always performs a full redirect and never returns a fragment.
- `/api/render/{path}` always returns a fragment; it is useful for API-level tests
  and future clients.

### Response headers

Dynamic HTML, JSON and source responses use `Cache-Control: no-store`, which ensures
that a reload or re-request observes external file modifications. Assets and SVG use
`no-cache`; `/pygments.css` uses `public, max-age=3600` because it is generated once
per process and never changes.

Every response also carries `X-Content-Type-Options: nosniff`,
`Referrer-Policy: no-referrer`, `X-Frame-Options: DENY` and a Content-Security-Policy.
Pages use a strict policy (`script-src 'self'; style-src 'self'`, no
`'unsafe-inline'`), which the page shell satisfies because it contains no inline
script or style block: the theme bootstrap lives in `/static/js/theme.js` and the
highlighting rules in `/pygments.css`. SVG responses use the stricter sandbox policy
above. An application-level middleware adds any missing header to responses the
routes do not build themselves, such as static assets and Starlette's own 404s,
without overwriting a stricter value a route already chose.

### Error responses

| Status | Situation |
|---|---|
| 400 | Malformed path or invalid query parameter |
| 403 | Permission denied while reading a resolved file |
| 404 | Missing file, hidden path, unsupported type, or path outside root |
| 413 | Text or Graphviz source exceeds the configured limit |
| 415 | Source requested for a binary image |
| 422 | Graphviz input is invalid |
| 503 | Graphviz executable is unavailable |
| 504 | Graphviz rendering timed out |
| 500 | Unexpected server error |

For full-page requests, errors render the complete application shell with an error
panel and an empty headings state. For fragment requests, the response contains the
error fragment plus out-of-band headings/toolbar updates, carrying the error status
code. The interface script swaps error responses into the content pane like any other
fragment.

Outside-root and hidden paths return 404 rather than a distinct 403 to avoid
confirming the existence of protected files. Directory paths are not errors: they
render an index.

Error rendering is deliberately defensive. The styled error page needs the directory
tree, and building that tree is exactly the kind of work that may have just failed, so
the error path catches every exception while assembling its context and degrades to an
empty tree; if even the fallback renderer fails, a minimal hard-coded HTML document is
returned. An error response is never an empty body with no `Content-Type`.

## 10. User interface

### Layout

```text
┌──────────────────────────────────────────────────────────────┐
│ markdotserver | path/to/doc.md | reload | source | theme | ☰ │
├───────────────────┬──────────────────────────────────────────┤
│ Files | Headings  │                                          │
│                   │                                          │
│ ▾ architecture    │   Document content                       │
│   ├ overview.md   │   independently scrollable               │
│   └ pipeline.dot  │                                          │
│ ▸ diagrams        │                                          │
│                   │                                          │
└───────────────────┴──────────────────────────────────────────┘
        resizable              right pane scrolls
```

- The layout uses CSS grid: sidebar width, resizer, content.
- The sidebar and content pane scroll independently.
- The sidebar can be resized by dragging and collapsed to maximize the document area.
- The content column uses a readable maximum width with generous vertical rhythm.
- Top-level embedded diagrams in Markdown span the full content width while prose
  keeps the readable measure.

### Toolbar

- Application name, linking to `/`.
- Current file path relative to the documentation root.
- Reload the whole page: the current document, headings and a freshly scanned tree,
  while preserving the current rendered/source mode.
- Rendered/source view toggle.
- Light/dark theme toggle.
- Sidebar visibility toggle.
- For Graphviz documents in rendered view only:
  - Zoom in.
  - Zoom out.
  - Fit the whole diagram in the page.
  - Fit the diagram to the page width.
  - Fit the diagram to the page height.
  - Download rendered SVG.

The toolbar is replaced out-of-band on fragment navigation so diagram controls appear and
disappear correctly.

### Sidebar tabs

**Files**

- Nested `<details>`/`<summary>` tree.
- Directories sort before files; both groups sort alphabetically.
- Icons or markers distinguish directories, Markdown, Graphviz, images and text.
- The selected file is highlighted.
- Hidden files and directories are absent.
- The selected document's ancestor directories are open on full page load.
- Expansion state is persisted in `localStorage` and restored after page reloads.
- A toolbar Reload performs a full page load and reveals newly created or deleted
  files by invalidating the tree cache.
- The tree is built server-side; no lazy per-directory JSON requests are made.

**Headings**

- Nested list generated from the current Markdown document's headings.
- Clicking a heading scrolls the content pane to the corresponding section.
- An `IntersectionObserver` highlights the currently visible section.
- Empty state is shown for documents without headings and for non-Markdown files.
- Switching tabs does not reload or re-request the current document.

### Client state

Persisted in `localStorage`:

| Key | Value |
|---|---|
| `markdotserver.theme` | `light` or `dark` |
| `markdotserver.sidebarWidth` | Pixel width |
| `markdotserver.sidebarCollapsed` | Boolean |
| `markdotserver.activeTab` | `files` or `headings` |
| `markdotserver.expandedDirs` | JSON array of directory paths |

Theme selection falls back to `prefers-color-scheme`. A small synchronous head script,
`/static/js/theme.js`, applies the stored theme before CSS paints to avoid a flash. It
is an external file, not an inline block, so the strict page CSP holds.

### Fragment navigation and history

- Document links, tree links and Markdown internal links use `data-get` with
  `data-target="#content"` and `data-push-url="true"`.
- The URL changes to `/view/{path}`; Back and Forward re-fetch the fragment and swap
  it in place.
- A direct or bookmarked `/view/{path}` request returns the complete interface.
- Deep links such as `/view/guide.md#installation` scroll to the heading after load
  or after a fragment swap.
- A fragment response includes out-of-band updates for headings and toolbar.
- After each swap, JavaScript:
  - Restores/reapplies expanded directories.
  - Highlights the selected tree entry.
  - Reinitializes heading observation.
  - Initializes diagram zoom controls if present.
  - Scrolls to `location.hash` when present.

### Graphviz controls

- A standalone diagram gets a fixed stage that fills the visible content pane, so
  fit-to-page and fit-to-height have a stable target and zooming scrolls inside
  the stage instead of growing the page.
- Scale is applied to the `<img>` width/height, not via CSS `transform`, so the
  scroll container receives correct dimensions.
- Zoom in/out multiply the current displayed scale by 1.2.
- Fit page uses `min(stage width / natural width, stage height / natural height)`.
- Fit width uses `stage width / natural width`.
- Fit height uses `stage height / natural height`.
- Fit page is the default. Fit operations may enlarge small diagrams and are
  reapplied when the content pane is resized.
- There is no separate reset: Fit page always restores the default view.
- Download links to `/api/svg/{path}?download=1`.

### Accessibility

- Semantic landmarks (`header`, `aside`, `main`, `nav`).
- Buttons have visible or screen-reader labels.
- Tabs use appropriate ARIA roles and state.
- Focus remains visible.
- Keyboard users can expand tree directories and activate all toolbar controls.
- Images have meaningful `alt` text.

## 11. Security model

### Trust model

The viewer is intended for trusted local documentation and private development
environments. Authentication and HTTPS are out of scope. It binds to `127.0.0.1` by
default and is expected to be accessed through an SSH tunnel when used remotely.

### Threats and mitigations

| Threat | Mitigation |
|---|---|
| Directory traversal (`../`, encoded traversal) | Component rejection, strict resolution, resolved-root containment check. |
| Symlink escape | Resolve links and reject targets outside root; re-check resolved hidden components. |
| Hidden file exposure | Filter tree and reject hidden path components on every route. |
| Arbitrary file download | Explicit route allowlists; `/assets` only serves image MIME types. |
| Markdown XSS | `html=False`; unsafe URL scheme rejection; Jinja autoescaping; escaped code and errors. |
| Script in SVG | SVG served as an image with restrictive CSP and `nosniff`; never inlined; Graphviz output validated for scripts, event handlers and `javascript:` links. |
| Shell injection | Graphviz argv is fixed; no shell; no HTTP-controlled executable or flags. |
| Command execution from docs | Documentation content is parsed/rendered only; never evaluated. |
| Unbounded Graphviz work | Input size limit, timeout, operator-chosen engine, embedded-diagram cap, per-document render deadline, bounded worker pool. |
| Unbounded tree work | Depth limit with truncation markers; TTL cache. |
| Symlink swap between resolve and read | Reads open by descriptor with `O_NOFOLLOW` and check the size with `fstat` on the same descriptor. |
| Path disclosure in errors | Outside-root and hidden targets return generic 404. |
| Write access | No upload/edit/delete routes; no temp files in the documentation root. |

### Important Graphviz caveat

Graphviz is not a security sandbox. DOT input can reference external files through
image attributes and can cause significant CPU/memory use. The timeout and input
limit reduce accidental damage but do not make arbitrary untrusted DOT safe. The
documentation must state that only trusted documentation should be served.

### Deliberate omissions

- No authentication.
- No TLS.
- No CSRF tokens because there are no state-changing endpoints.
- No public-Internet hardening guidance beyond recommending an SSH tunnel/reverse
  proxy with authentication if exposure is required.

## 12. Performance and file changes

- Document text is never cached: every request reads the current file, so modified
  files are reflected on the next document request.
- Fast filesystem reads run through `asyncio.to_thread`; Markdown rendering and
  Graphviz subprocesses run on a dedicated bounded pool, keeping the event loop
  responsive and preventing a few slow documents from starving cheap routes.
- Graphviz pages render once as a validation/probe and then the browser requests
  `/api/svg`. The renderer memoises successful output on a SHA-256 digest of the DOT
  source (LRU-bounded by `svg_cache_entries`; failures are never cached), so the two
  requests share one subprocess. An edited file changes the digest and re-renders.
- The directory tree is cached for `tree_cache_ttl` seconds; the toolbar Reload
  invalidates the cache and forces a rescan on the following page load, and new or
  deleted files otherwise become visible within the TTL without a server restart.
- The Pygments stylesheet is generated once per process and served from
  `/pygments.css` with a one-hour browser cache, instead of being inlined into every
  page.
- One document renders at most `max_embedded_diagrams` Graphviz fences and stops
  starting new ones after `render_deadline` seconds, so a single pathological file
  cannot hold a worker indefinitely.

## 13. Dependencies and packaging

### Explicit dependency set

`pyproject.toml` declares the runtime dependencies of the viewer directly. Test-only
packages live in a PEP 735 dependency group and are never installed with the package:

```toml
[project]
name = "markdotserver"
dynamic = ["version"]
requires-python = ">=3.12"
readme = "README.md"
dependencies = [
    "fastapi>=0.115",
    "uvicorn>=0.30",
    "starlette>=0.40",
    "jinja2>=3.1",
    "markdown-it-py>=3.0",
    "mdit-py-plugins>=0.4",
    "pygments>=2.21",
]

[project.scripts]
markdotserver = "markdotserver.__main__:main"

[dependency-groups]
test = [
    "pytest>=8.0",
    "httpx2>=2.10.0",
]
dev = [
    "ruff>=0.6",
    "black>=24.0",
    "mypy>=1.11",
    "types-Pygments>=2.17",
]

[tool.setuptools.dynamic]
version = { attr = "markdotserver.__version__" }

[tool.setuptools.packages.find]
where = ["src"]

[tool.setuptools.package-data]
markdotserver = [
    "templates/*.html",
    "templates/partials/*.html",
    "static/css/*",
    "static/js/*",
]

[tool.pytest.ini_options]
pythonpath = ["src"]
testpaths = ["tests"]
```

Runtime dependencies carry lower bounds — the oldest releases the implementation is
verified against — rather than being unpinned, so embedders get reproducible behaviour
without being forced onto exact versions. The `dev` group adds the static checks CI
enforces: `ruff`, `black`, `mypy` (strict, configured in `pyproject.toml`) and the
Pygments type stubs.

The package version is declared once, in `src/markdotserver/__init__.py`, and read by
setuptools through `[tool.setuptools.dynamic]`. Release tags must match
`markdotserver.__version__`; the release workflow enforces this before publishing.

### Directly required packages

| Package | Use |
|---|---|
| `fastapi` | ASGI application and routing. |
| `uvicorn` | Server runtime. |
| `starlette` | Exception types imported directly; ASGI core behind FastAPI. |
| `jinja2` | Server-side templates. |
| `markdown-it-py` | Markdown parsing and rendering. |
| `mdit-py-plugins` | Task-list extension. |
| `pygments` | Syntax highlighting and generated CSS. |
| `pytest` | Test runner (`test` group). |
| `httpx2` | Transport used by `fastapi.testclient.TestClient` (`test` group). |

The Graphviz Python package is not a dependency; the runtime invokes the OS `dot`
executable directly for timeout control.

### System and browser dependencies

- Graphviz executables, installed at OS level:

  ```bash
  sudo apt install graphviz
  ```

- No third-party front-end library; fragment navigation is implemented in
  `static/js/app.js`. Pages make no external requests.
- No Node.js, npm, bundler, Tabulator, CSS framework, database or SQLite.

## 14. Testing strategy

Tests use pytest and `tmp_path`, never personal directories, existing documentation,
network access or CDN availability.

### Test files

All test modules live in the top-level `tests/` directory.

| File | Coverage |
|---|---|
| `scaffold_test.py` | Package import, version and packaging metadata. |
| `license_test.py` | SPDX headers on modules, tests and static assets; tests stay out of the package. |
| `config_test.py` | Defaults, root validation, missing/file/unreadable roots, limit validation including tree, cache, deadline and worker settings. |
| `filesystem_test.py` | Sorting, nesting, kinds, hidden filtering, relative resolution, traversal, backslash handling per platform, symlinks inside/outside, missing paths, text limits, depth bound with truncation, tree cache with TTL and `fresh=True`. |
| `markdown_renderer_test.py` | Basic rendering, tables, fenced code, task lists, headings, duplicate IDs, setext headings, relative links/images, DOT links, embedded DOT (real/mocked) with cap and deadline, HTML escaping, unsafe schemes, `parse_headings` without rendering. |
| `graphviz_renderer_test.py` | Directed/undirected graphs, cycles, self-loops, clusters, SVG validation against hostile output, legitimate labels that look hostile, invalid syntax, missing executable, timeout, size limit, argv/no-shell checks, render cache hit/miss/bound. |
| `routes_test.py` | Full page, HTML fragment, `HEAD` on every route, redirects, welcome, directory indexes, tree JSON/HTML with cache bypass, headings JSON, rendered fragment, SVG, embedded SVG, source, assets, content types, security headers, `/pygments.css`, errors with bodies, traversal/symlink/hidden rejection, modification without restart. |
| `app_test.py` | Factory setup, static/template mounts, template rendering, inline-free page shell, security-header middleware, exception handlers. |
| `main_test.py` | CLI parsing including `--graphviz-engine`, validation, exit statuses, startup wiring. |

### Integration versus mocks

- Real Graphviz tests are marked/skipped when `shutil.which("dot")` is absent.
- Missing-executable, timeout, oversized input and malformed-output tests use mocks
  or deliberately invalid inputs.
- HTTP tests may inject a fake renderer into the application factory to avoid making
  route tests depend on Graphviz availability.
- Tests never access the network; the page shell is asserted to reference only local
  assets and to contain no inline script or style block.

### Commands

```bash
pytest
pytest -q
pytest tests/routes_test.py -q
```

Static checks run over both trees:

```bash
ruff check src tests
black --check src tests
mypy
```

### Manual acceptance verification

1. Start against `examples/`.
2. Open `/`; confirm redirect to `README.md`.
3. Expand tree directories, open Markdown and DOT documents.
4. Follow relative links and image references.
5. Confirm embedded Graphviz fences render.
6. Check headings navigation, source toggle, theme, sidebar resize/collapse.
7. Bookmark a document URL and open it directly.
8. Use Back/Forward and a heading deep link.
9. Modify a Markdown file externally and use Reload.
10. Create/delete a file and use Reload; confirm the tree is rescanned immediately
    rather than waiting for the tree cache TTL.
11. Open a directory URL such as `/view/architecture`; confirm the index listing.
12. Attempt traversal, hidden and symlink-escape URLs; confirm styled 400/404 pages.
13. Confirm the documentation directory has no new or modified files.

## 15. Documentation and examples

- Repository-root `README.md`: project overview, quick start, prerequisites,
  command examples, documentation links and licence.
- `docs/`: installation, usage, formats, architecture, security, testing and
  limitations, in addition to this design.
- `examples/`: a ready-to-serve tree containing:
  - A default `README.md`.
  - A document demonstrating Markdown features.
  - Nested Markdown with relative links to documents, DOT files and images.
  - Directed, undirected, cyclic, self-looping and clustered DOT examples.
  - A small raster image asset.

Documentation must not claim that Graphviz rendering of untrusted DOT is safe.

## 16. Known limitations

- No authentication, HTTPS or public deployment support.
- Graphviz is treated as trusted input; not a sandbox.
- The Graphviz engine is fixed at startup; there is no per-document engine choice.
- The tree is built in full rather than lazily loaded, though it is depth-bounded and
  cached for a short TTL.
- Rendered Markdown is not cached; only the tree and rendered SVG are.
- No live reload; manual reload is required for external changes, and a file added
  outside the server can take up to the tree TTL to appear unless Reload is used.
- No search, recent documents, keyboard shortcuts, Mermaid, PlantUML or PDF.
- Large diagrams can produce large inline HTML for embedded fences, which is why the
  number of embedded diagrams per document and the per-document render time are
  bounded.

## 17. Implementation decision record

| Decision | Choice | Rationale |
|---|---|---|
| Package name | `markdotserver` | Explicit project naming requirement; matches repository. |
| Code layout | `src/markdotserver/` | Isolates package code; standard modern Python layout. |
| Startup | `python -m markdotserver` after `pip install -e .` | Required command while retaining `src/` layout. |
| Packaging | `pyproject.toml` only | Explicit permissive runtime dependencies; test-only packages in a PEP 735 dependency group. |
| Graphviz invocation | Direct `dot -Tsvg` subprocess | Hard timeout and no-shell execution; Python package pipe lacks timeout. |
| Embedded DOT | `<img>` with SVG data URL | No temp files, no server-side diagram store, image-only rendering context. |
| External DOT image | `/api/svg/{path}` | HTML stays small; dedicated SVG response and download. |
| Standalone DOT page | Probe render + `<img src="/api/svg/...">` | Friendly errors plus image-context rendering; the source-digest memoisation makes the second request a cache hit. |
| Tree loading | Full tree, depth-bounded, TTL-cached | No-JS usability; avoids lazy-navigation complexity; the cache removes the per-request rebuild cost and Reload forces a rescan. |
| SVG render cache | In-renderer LRU keyed on a SHA-256 digest of the source | Content-addressed, so an edited file misses automatically; keeping it inside `GraphvizRenderer` leaves `app.state.graphviz` injectable for tests. |
| Document text cache | None | Simpler correctness; external changes visible immediately. |
| Test location | Top-level `tests/` | Test modules inside `src/` would be packaged into the wheel. |
| Page CSP | Strict, no `'unsafe-inline'` | Forces the theme bootstrap into `/static/js/theme.js` and Pygments CSS into `/pygments.css`; no inline script or style survives. |
| Slow-work pool | Dedicated bounded `ThreadPoolExecutor`, shared process-wide | Isolates Markdown/Graphviz from `asyncio.to_thread`; sharing avoids leaking threads across repeated `create_app()` calls in tests. |
| HEAD support | Declared explicitly per route | FastAPI does not derive HEAD from GET; probes and link checkers rely on it. |
| Default document | `307` redirect | URL reflects the displayed document; direct links remain bookmarkable. |
| Raw Markdown HTML | Disabled | Removes the main Markdown XSS vector. |
| Source view | `?mode=source` | Server-rendered, bookmarkable, no client-side source fetching. |
| Error pages | Full shell or fragment | Direct URLs reconstruct the interface; fragment swaps show readable errors. |
| Front end | No third-party JS; fragment swaps in `app.js` | Zero external requests, offline use and no CDN supply chain for a single-user local viewer. |

## 18. Acceptance criteria mapping

| Criterion | Design section |
|---|---|
| One-command startup against arbitrary directory | §6 |
| No config file or build step | §1, §6 |
| Expandable left tree | §10 |
| Markdown rendered on selection | §8.1, §10 |
| DOT rendered on selection | §8.2, §10 |
| Headings tab navigation | §8.1, §10 |
| Relative links between docs/diagrams | §8.1 |
| Embedded Graphviz | §8.1 |
| Bookmarkable document URLs | §6, §9, §10 |
| Fragment navigation | §9, §10 |
| External changes without restart | §12 |
| Root confinement | §7, §11 |
| No documentation writes | §3, §7, §8.2 |
| Automated tests pass | §14 |
| No unnecessary services/databases/frameworks | §13 |
