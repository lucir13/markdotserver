# markdotserver

A lightweight, read-only HTTP server for browsing an existing documentation tree of
Markdown documents, Graphviz diagrams, images and plain text files.

Point it at a directory and open a browser. There is no configuration file, build
step, database or generated site, and the server never modifies the documentation
directory.

[![CI](https://github.com/lucir13/markdotserver/actions/workflows/ci.yml/badge.svg)](https://github.com/lucir13/markdotserver/actions/workflows/ci.yml)
[![PyPI](https://img.shields.io/pypi/v/markdotserver.svg)](https://pypi.org/project/markdotserver/)
[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/lucir13/markdotserver/blob/main/LICENSE)

## Features

- Server-side rendered two-pane interface with a resizable, collapsible sidebar.
- Files and Headings tabs, nested directory tree and heading navigation.
- Markdown rendering with heading anchors, Pygments highlighting, task lists,
  tables, relative-link rewriting and safe URL handling.
- Graphviz `.dot` and `.gv` documents rendered to SVG through the OS `dot`
  executable, with zoom, fit page, fit width, fit height and download controls.
- Embedded Graphviz fences rendered to inline SVG data URIs.
- Image, SVG and plain-text viewing.
- Directory URLs render an index of their visible entries.
- Bookmarkable document URLs, direct navigation, browser history and heading deep
  links.
- Fragment-swap navigation served entirely from local assets, with a normal
  full-page fallback.
- Light and dark themes plus persistent sidebar, tab and tree state.
- Strict Content-Security-Policy and security headers on every response, with no
  inline scripts or styles in the page shell.
- Path confinement, hidden-path filtering, symlink-escape checks, a depth-bounded
  tree and read-only operation.
- Bounded caching for the directory tree and rendered diagrams, and a dedicated
  worker pool so slow documents cannot stall the rest of the server.

## Install

`markdotserver` requires Python 3.12 or newer, Graphviz with the `dot` executable on
`PATH`, and a modern browser.

Install Graphviz first, for example:

```bash
# Debian / Ubuntu
sudo apt install graphviz

# Fedora / RHEL
sudo dnf install graphviz

# macOS
brew install graphviz
```

Verify it with `dot -V`.

Then install the viewer from PyPI:

```bash
python -m pip install markdotserver
```

Verify the installation:

```bash
markdotserver --version
```

## Quick start

Point the server at an existing documentation directory:

```bash
markdotserver --root /path/to/docs
```

Open <http://127.0.0.1:8000/>. The root must already exist and be readable. If it
contains `README.md`, `readme.md`, `index.md` or `INDEX.md`, `/` redirects to that
document; otherwise a welcome page is shown.

## Command-line options

```text
--root DIRECTORY                  documentation root (default: current directory)
--host HOST                       bind interface (default: 127.0.0.1)
--port PORT                       bind port (default: 8000)
--graphviz-engine EXECUTABLE      Graphviz executable (default: dot)
--graphviz-timeout SECONDS        Graphviz render timeout (default: 10.0)
--max-graphviz-source-bytes BYTES maximum DOT source size (default: 2000000)
--max-graphviz-output-bytes BYTES maximum rendered SVG size (default: 32000000)
--max-text-file-bytes BYTES       maximum text document size (default: 5000000)
--max-tree-depth DEPTH            maximum directory tree depth (default: 32)
--tree-cache-ttl SECONDS          directory tree cache lifetime (default: 2.0)
--max-embedded-diagrams COUNT     embedded diagrams per document (default: 32)
--render-deadline SECONDS         per-document render deadline (default: 30.0)
--render-workers COUNT            shared rendering pool size (default: 4)
--svg-cache-entries COUNT         rendered SVGs kept in memory (default: 32)
--version                         print the version
```

## From a source checkout

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
python -m pip install -e .
python -m markdotserver --root examples --port 8765
```

Open <http://127.0.0.1:8765/>. The server redirects to `examples/README.md`.

## Supported formats

| Extension | Display |
|---|---|
| `.md`, `.markdown` | Rendered Markdown with headings and links |
| `.dot`, `.gv` | SVG rendered by Graphviz |
| `.svg`, `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp` | Image asset |
| `.txt` | Escaped plain text |
| directory | Index of the visible entries |

All other file types are omitted from the tree and rejected by direct requests.

### Embedded Graphviz

Fence DOT source in Markdown with `dot` or `graphviz`:

````markdown
```dot
digraph G {
  a -> b;
}
```
````

The diagram is rendered when the page is requested and embedded as an SVG data URI.
No temporary files are written.

### Relative links

Links and images in Markdown are resolved relative to the source document. Supported
documents are served through the viewer, images through the asset route and Graphviz
images through the SVG route. Unsafe URL schemes are removed, and raw HTML is
disabled.

## Remote access

Keep the default loopback bind and forward the port over SSH:

```bash
# On the server
markdotserver --root /srv/docs --port 8765

# On the client
ssh -L 8765:127.0.0.1:8765 user@server.example.com
```

Then open <http://127.0.0.1:8765/> locally.

## Security summary

- Route paths are validated and resolved against the documentation root; traversal,
  absolute paths, hidden names and symlink escapes are rejected. Reads and asset
  responses open the final component with `O_NOFOLLOW` so it cannot be swapped for
  a symlink in between.
- Markdown raw HTML is disabled and unsafe URL schemes are stripped.
- SVGs are served as image assets with `nosniff` and a sandboxing CSP.
- Graphviz runs without a shell, with fixed arguments, stdin/stdout only, source
  and output size limits and a hard timeout, and its output is validated as SVG
  without scripts, event handlers or `javascript:` links before it is served.
- Every response carries `nosniff`, `Referrer-Policy`, `X-Frame-Options` and a
  Content-Security-Policy; pages use a strict policy with no `'unsafe-inline'`.
- Rendering is bounded: tree depth, embedded diagrams per document, a per-document
  render deadline and a fixed-size worker pool.
- The server has no write endpoints and never modifies the documentation directory.
- There is no authentication or HTTPS. Do not expose the viewer to untrusted
  networks.

**Graphviz is not a sandbox.** DOT files must be trusted; malicious graphs can still
consume resources or exploit Graphviz bugs. See
[Security](https://github.com/lucir13/markdotserver/blob/main/docs/security.md).

## Testing

```bash
python -m pip install --group test
pytest -q
```

Lint and type checks, enforced by CI:

```bash
python -m pip install --group dev
ruff check src tests
black --check src tests
mypy
```

The suite uses temporary directories and fake renderers, with optional integration
tests against the real `dot` executable. Browser-only interactions are verified
manually against `examples/`.

## Documentation

- [Documentation index](https://github.com/lucir13/markdotserver/blob/main/docs/index.md)
- [Installation](https://github.com/lucir13/markdotserver/blob/main/docs/installation.md)
- [Usage](https://github.com/lucir13/markdotserver/blob/main/docs/usage.md)
- [Supported formats](https://github.com/lucir13/markdotserver/blob/main/docs/formats.md)
- [Architecture](https://github.com/lucir13/markdotserver/blob/main/docs/architecture.md)
- [Security](https://github.com/lucir13/markdotserver/blob/main/docs/security.md)
- [Testing](https://github.com/lucir13/markdotserver/blob/main/docs/testing.md)
- [Limitations](https://github.com/lucir13/markdotserver/blob/main/docs/limitations.md)
- [Detailed design](https://github.com/lucir13/markdotserver/blob/main/docs/design.md)
- [Changelog](https://github.com/lucir13/markdotserver/blob/main/CHANGELOG.md)
- [Security policy](https://github.com/lucir13/markdotserver/blob/main/SECURITY.md)
- [Third-party notices](https://github.com/lucir13/markdotserver/blob/main/THIRD_PARTY_NOTICES.md)

## Project status

The project is feature-complete: package scaffolding, configuration and path
confinement, Graphviz and Markdown rendering, the HTTP interface, the two-pane
interface, the example tree, complete documentation, hardening and acceptance
verification are all in place. Releases are published on
[PyPI](https://pypi.org/project/markdotserver/). See the
[detailed design](https://github.com/lucir13/markdotserver/blob/main/docs/design.md)
for the architecture and implementation decisions.

## Licence

MIT. See [LICENSE](https://github.com/lucir13/markdotserver/blob/main/LICENSE). Reuse
and redistribution are permitted provided the
copyright notice and permission notice in that file are retained with the software.
