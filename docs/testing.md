# Testing

The project uses pytest. Tests live in the top-level `tests/` directory, one module
per source module, and use temporary directories, not personal paths or network
access. They are outside the package so they are never shipped in the wheel.

## Run the suite

From the repository root with the virtual environment active:

```bash
pytest -q
```

Or directly through the environment interpreter:

```bash
.venv/bin/python -m pytest -q
```

The installed editable package and `pythonpath = ["src"]` both make the package
importable; `testpaths = ["tests"]` keeps collection scoped. The test suite is also
the project's acceptance gate.

## Lint and type checks

The `dev` dependency group provides the static checks that CI enforces:

```bash
ruff check src tests
black --check src tests
mypy
```

`mypy` runs in strict mode over both `src/markdotserver` and `tests`, configured in
`pyproject.toml`.

## Test layout

| File | Coverage |
|---|---|
| `scaffold_test.py` | Package import, version and packaging metadata. |
| `license_test.py` | SPDX headers on every module, test and static asset; tests stay out of the package. |
| `config_test.py` | Defaults, root resolution, missing/file/unreadable roots and limit validation, including the tree, cache, deadline and worker settings. |
| `filesystem_test.py` | Sorting, nesting, file kinds, hidden filtering, relative resolution, malformed paths, symlinks, text decoding, size limits, the depth bound with truncation markers, and the tree cache with `fresh=True` and TTL expiry. |
| `graphviz_renderer_test.py` | SVG output, diagnostics, timeout, size limits, missing executable, shell-free invocation, output validation against hostile SVG, legitimate labels that merely look hostile, and the render cache (hit, miss, bound, failures never cached). |
| `markdown_renderer_test.py` | Headings, duplicate IDs, setext headings, code highlighting, link and image rewriting, unsafe schemes, raw HTML, task lists, embedded DOT with the diagram cap and render deadline, and `parse_headings` never invoking Graphviz. |
| `routes_test.py` | Every route, full pages, HTML fragments, JSON shapes, source mode, assets, SVG headers, `HEAD` support, traversal, double encoding, symlinks, backslash names, directory indexes, security headers on every response class, `/pygments.css`, error responses with bodies, and live content changes. |
| `app_test.py` | Factory wiring, static assets, templates, Pygments CSS, the local-only and inline-free page shell, the security-header middleware and exception handlers. |
| `main_test.py` | CLI parsing including `--graphviz-engine`, validation, exit statuses for bind failures and interrupts, and startup wiring. |

## Test doubles

The application factory accepts `filesystem`, `graphviz` and `markdown` keyword
arguments. Route tests inject a fake Graphviz renderer so error taxonomy and response
shaping are deterministic without invoking a subprocess.

Graphviz integration tests use the real executable and are skipped when `dot` is not
installed:

```python
@pytest.mark.skipif(shutil.which("dot") is None, reason="Graphviz is not installed")
```

Markdown tests that need rendering use a fake renderer; a separate integration test
confirms real Graphviz output when available.

## What the security tests cover

- traversal with `..`, including encoded and double-encoded forms
- malformed paths, null bytes and absolute paths
- backslashes: rejected on Windows, servable end-to-end on POSIX where they are
  ordinary filename characters
- hidden files and hidden directories
- symlinks inside and outside the root, and `O_NOFOLLOW` reads
- directories that are not files and files that are not directories
- unsupported assets and documents
- raw HTML and unsafe Markdown schemes
- hostile Graphviz output: non-SVG, malformed XML, script elements, event handlers
  and `javascript:` hrefs, plus legitimate labels that contain similar text
- SVG response headers, sandbox policy and content type
- the page Content-Security-Policy, and the absence of inline scripts and styles
- shell-free Graphviz invocation with fixed arguments
- error pages always carry a body and never leak internal messages
- serving content without modifying the documentation root

Tests create symlinks only when the platform supports them and skip otherwise.
Permission tests skip when running as root.

## Manual verification

Start the example tree:

```bash
python -m markdotserver --root examples --port 8765
```

Then verify:

1. `/` redirects to `/view/README.md`.
2. The tree expands, sorts correctly and highlights the selected file.
3. Markdown, DOT, image and text documents render.
4. Relative links and images work from `architecture/overview.md`.
5. Embedded Graphviz fences in `README.md` and `markdown_features.md` render.
6. The Headings tab scrolls and highlights sections.
7. Source toggle, Reload, theme, sidebar resize and sidebar collapse work.
8. Zoom, fit page, fit width, fit height and download work on `diagrams/flowchart.dot`.
9. A direct document URL, bookmark, Back/Forward and a heading deep link work.
10. A URL that points at a directory, such as `/view/architecture`, shows an index of
    the visible entries instead of an error.
11. Editing a file outside the server appears after Reload; adding a file appears
    after Reload, which bypasses the short-lived tree cache.
12. Traversal, hidden, symlink-escape and unsupported-file requests fail safely, and
    every failure is a styled error page rather than a blank response.
13. The `examples/` tree contains no new or modified files after browsing.

## Command-line smoke checks

```bash
.venv/bin/python -m markdotserver --version
.venv/bin/python -m markdotserver --root examples --port 8765 &
curl -i http://127.0.0.1:8765/
curl -I http://127.0.0.1:8765/view/README.md
curl -I http://127.0.0.1:8765/api/svg/diagrams/flowchart.dot
curl -I http://127.0.0.1:8765/static/css/app.css
curl -I http://127.0.0.1:8765/static/js/app.js
curl -I http://127.0.0.1:8765/pygments.css
curl -I http://127.0.0.1:8765/health
```

`HEAD` returns the same status and `Content-Length` as `GET` with no body, on every
route.

The JavaScript can be syntax-checked without a build step when Node.js happens to be
available:

```bash
node --check src/markdotserver/static/js/app.js
node --check src/markdotserver/static/js/theme.js
```

Node.js is not a project dependency.

## CI expectations

CI runs four jobs: lint (ruff, black and mypy on one Python), tests (the pytest suite
on every supported Python with Graphviz installed), a dependency audit (`pip-audit`)
and, on pull requests, a dependency review.

The test client uses `httpx2` (declared in the `test` dependency group), which
Starlette 1.x imports for its `TestClient` in preference to the deprecated `httpx`
transport. A full run should pass without warnings from project code or upstream.

Browser-only behaviour such as drag resizing and `IntersectionObserver` highlighting
is verified manually; the project does not include a browser automation dependency.

See [Usage](usage.md) and the acceptance criteria mapping in §18 of the
[detailed design](design.md).
