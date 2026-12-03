# Usage

Start the viewer with a documentation directory:

```bash
python -m markdotserver --root /path/to/docs
```

The directory must already exist and be readable. The server resolves it to an
absolute real path at startup and refuses to start otherwise. It does not create,
modify or initialise anything in that directory.

## Command-line options

```text
python -m markdotserver [--root DIRECTORY] [--host HOST] [--port PORT]
                        [--graphviz-engine EXECUTABLE]
                        [--graphviz-timeout SECONDS]
                        [--max-graphviz-source-bytes BYTES]
                        [--max-graphviz-output-bytes BYTES]
                        [--max-text-file-bytes BYTES] [--max-tree-depth DEPTH]
                        [--tree-cache-ttl SECONDS] [--max-embedded-diagrams COUNT]
                        [--render-deadline SECONDS] [--render-workers COUNT]
                        [--svg-cache-entries COUNT] [--version]
```

| Option | Default | Description |
|---|---|---|
| `--root` | `.` | Documentation root to serve. |
| `--host` | `127.0.0.1` | Interface to bind. |
| `--port` | `8000` | TCP port to bind, from 1 to 65535. |
| `--graphviz-engine` | `dot` | Graphviz executable used to render diagrams, for example `neato` or `circo`. |
| `--graphviz-timeout` | `10.0` | Hard limit for one Graphviz render, in seconds. |
| `--max-graphviz-source-bytes` | `2000000` | Maximum DOT source size in bytes. |
| `--max-graphviz-output-bytes` | `32000000` | Maximum rendered SVG size in bytes. |
| `--max-text-file-bytes` | `5000000` | Maximum Markdown, SVG or plain-text document size in bytes. |
| `--max-tree-depth` | `32` | Maximum depth of the sidebar directory tree. |
| `--tree-cache-ttl` | `2.0` | Seconds the directory tree is cached between scans. |
| `--max-embedded-diagrams` | `32` | Maximum embedded Graphviz diagrams rendered per document. |
| `--render-deadline` | `30.0` | Per-document deadline for rendering embedded diagrams, in seconds. |
| `--render-workers` | `4` | Size of the shared worker pool used for Markdown and Graphviz work. |
| `--svg-cache-entries` | `32` | Number of rendered SVGs memoised in memory. |
| `--version` | — | Print the package version and exit. |

Invalid values, a missing root or a root that is not a directory produce a short
message on standard error and exit status `2`. A port that cannot be bound produces
`cannot serve on HOST:PORT` and the same exit status instead of a traceback, and
`Ctrl+C` exits cleanly with status `0`. The port is bound before the server starts
so bind failures are detected reliably rather than reported by the server runtime.

Further limits are part of the validated `AppConfig` used by the application factory.
They are not command-line options in this version; embedders can set them when
constructing `AppConfig` directly:

| Limit | Default | Effect |
|---|---|---|
| `max_text_file_bytes` | 5,000,000 | Files over the limit return an error instead of being read. |
| `max_graphviz_source_bytes` | 2,000,000 | DOT source over the limit is refused by both the page and the image route. |
| `graphviz_timeout` | 10 seconds | One runaway render is killed. |
| `max_tree_depth` | 32 | The sidebar tree stops descending and marks the cut-off directory as truncated. |
| `tree_cache_ttl` | 2 seconds | How long a built tree is reused before the next request rescans. |
| `max_embedded_diagrams` | 32 | Graphviz fences beyond the cap in one document show a notice instead of a diagram. |
| `render_deadline` | 30 seconds | One document stops starting new diagrams after this long. |
| `render_workers` | 4 | Threads dedicated to Markdown and Graphviz work. |
| `svg_cache_entries` | 32 | Rendered SVGs kept for reuse, keyed on the source digest.

## Open the interface

Open <http://127.0.0.1:8000/>. If the root contains one of these files, the server
redirects to it with HTTP `307`:

1. `README.md`
2. `readme.md`
3. `index.md`
4. `INDEX.md`

If none exists, a welcome page explains that no default document was found and the
file tree remains available.

Document URLs are bookmarkable and can be opened directly:

```text
http://127.0.0.1:8000/view/guide.md
http://127.0.0.1:8000/view/architecture/overview.md
http://127.0.0.1:8000/view/diagrams/flowchart.dot
http://127.0.0.1:8000/view/guide.md?mode=source
```

A URL that points at a directory renders an index of its visible entries, so links to
directories land somewhere useful instead of an error page:

```text
http://127.0.0.1:8000/view/architecture
```

Heading fragments work as ordinary browser fragments:

```text
http://127.0.0.1:8000/view/guide.md#installation
```

The toolbar provides Reload, Rendered/Source where applicable, theme switching and
sidebar controls. Reload performs a full page load, preserving the current view mode
and rescanning the directory tree. Graphviz pages add zoom, fit page, fit width,
fit height and download controls.

## Navigation behaviour

The sidebar lists directories first, then files, both sorted case-insensitively. The
selected document is highlighted and its ancestor directories open automatically.
Directory expansion, sidebar width, collapsed state, theme and active tab are stored
in browser `localStorage`.

With JavaScript enabled, document links request only the content partial and update
the URL, toolbar, headings and tree selection in place. Without JavaScript, the same
links make normal full-page requests. Browser Back and Forward work in both modes.

Markdown links are rewritten relative to the directory of the source document:

- documents, directories and any other relative target open through `/view/`
- images open through `/assets/`
- Graphviz images open through `/api/svg/`

Targets that are not viewable still become `/view/` links and answer with a styled
error page or, for directories, an index. External `http`, `https` and `mailto` links
are preserved. Unsafe schemes are removed from the rendered document, and relative
links that would escape the root are left exactly as written.

## External changes

There is no file watcher. Document text is never cached, so editing a file outside the
server is visible on the next request; use the toolbar Reload control or reload the
browser page to see the change.

The sidebar tree is cached for a couple of seconds, and rendered Graphviz output is
memoised on the content of its source, so an edited diagram re-renders automatically.
After adding or removing files, use the toolbar Reload control: it performs a full
page load and forces a tree rescan rather than waiting for the cache to expire.

## SSH port forwarding

The default bind address only accepts local connections. To view documentation on a
remote machine without exposing a public port, run the server on the remote host and
forward the port over SSH:

On the server:

```bash
python -m markdotserver --root /srv/docs --host 127.0.0.1 --port 8765
```

On the client:

```bash
ssh -L 8765:127.0.0.1:8765 user@server.example.com
```

Then open <http://127.0.0.1:8765/> locally. All traffic is carried inside the SSH
connection.

Binding to `0.0.0.0` exposes the viewer to the network. The application has no
authentication and no HTTPS support, so do not expose it to untrusted networks. See
[Security](security.md).

## Stopping the server

Press `Ctrl+C` in the terminal running the server. Shutdown does not touch the
documentation directory.

## Troubleshooting

| Symptom | Likely cause |
|---|---|
| `documentation root does not exist` | Wrong `--root`, or a typo in the path. |
| `documentation root is not a directory` | `--root` points at a file. |
| `Graphviz executable not found` | Graphviz is not installed, or the `--graphviz-engine` executable is not on `PATH`. |
| `cannot serve on HOST:PORT` | The port is already in use or the address cannot be bound. |
| `Graphviz rendering timed out` | A very large or pathological graph; increase `--graphviz-timeout` or simplify it. |
| Diagram opens as an error panel | Invalid DOT syntax; the message includes Graphviz diagnostics. |
| Page has no styling or no in-page updates | Static assets are blocked. Full-page navigation still works. |

See [Testing](testing.md) for verification commands.
