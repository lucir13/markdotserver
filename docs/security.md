# Security

`markdotserver` is a read-only viewer for documentation that the operator trusts. It
is not a multi-user service, a content-management system or a sandbox for hostile
files.

## Trust model

Trusted:

- the operator running the server
- the contents of the configured documentation directory
- the local Graphviz installation
- the local browser

Untrusted:

- HTTP clients and their requested paths
- Markdown links, images and raw HTML
- file names discovered while walking the tree
- remote network exposure

The default bind address is `127.0.0.1`. There is no authentication, authorisation,
HTTPS or rate limiting.

## Path confinement

Every route that reads a file resolves the request through `Filesystem`. The checks
are centralised in one module so a new route cannot accidentally bypass them, and a
route resolves a given path at most once: `Filesystem.inspect()` returns the real path,
the root-relative path and the file kind together, and the later read uses the already
resolved path through `read_resolved()`.

The following are rejected:

| Input | Result |
|---|---|
| `..` path components | `400 Bad request` |
| Absolute POSIX paths or Windows drive paths | `400 Bad request` |
| Backslashes on Windows, where they separate components | `400 Bad request` |
| Null bytes | `400 Bad request` |
| Hidden names such as `.git`, `.env` or `.hidden.md` | `404 Not found` |
| Symlinks resolving outside the root | `404 Not found` |
| Symlinks resolving through a hidden component | `404 Not found` |
| Missing paths | `404 Not found` |
| Non-regular files where a file is required | `404 Not found` |
| Unsupported extensions | `404 Not found` |
| Files larger than the configured limit | `413 Content too large` |

A backslash is an ordinary filename character on POSIX, so it is accepted there. On
Windows it separates path components and is rejected, because accepting it would let a
single component name describe a traversal. The tree listing and the router agree on
this, so a file that appears in navigation is always reachable.

Validation order:

1. Reject null bytes, absolute paths, drive prefixes and `..`. On Windows also reject
   backslashes.
2. Reject any component whose name starts with `.`.
3. Join the remaining components to the root and resolve symlinks strictly.
4. Require the resolved real path to be relative to the resolved root.
5. Re-check the resolved path for hidden components.
6. Apply the expected file or directory type.

Because the check uses resolved real paths, a symlink inside the root is allowed only
when its target is also inside the root. The tree walk skips entries that fail these
checks, so escapes and hidden targets do not appear in navigation. Directory symlink
cycles are detected with an ancestor set, each symlinked directory is expanded at
most once per build so sibling links to one target cannot multiply the tree
exponentially, and the walk stops descending at `max_tree_depth` so a deeply nested
or self-referential tree cannot exhaust the stack.

There is still a window between resolving a path and opening it. Text reads and
binary asset responses therefore both open by descriptor with `O_NOFOLLOW` and
check the size with `fstat()` on that same descriptor, so swapping the final
component for a symlink or growing the file in between does not change what is
served. Intermediate directory components are not protected the same way: an actor
who can rename directories inside the documentation tree while requests are in
flight could still race the resolution. Serve only trees whose writers you trust.

Double-encoded traversal is covered by tests. The application receives the decoded
route path; encoded dot segments still fail validation after decoding. Unsupported
files are also omitted from the directory tree.

## Markdown safety

Markdown is parsed with raw HTML disabled. Inline HTML is escaped and displayed as
text.

Links and images are sanitised after scheme normalisation:

- `http`, `https` and `mailto` are preserved.
- `javascript`, `data`, `file`, `vbscript` and unknown schemes never become clickable
  links. Markdown-It rejects the link before rendering, and a sanitising rule acts as
  a second layer for unusual inputs.
- Control characters and whitespace inside a scheme are ignored when detecting it.
- External links get `rel="noopener noreferrer"`.
- Relative targets are normalised against the directory of the source document and
  rewritten to the matching `/view/`, `/assets/` or `/api/svg/` route. A bare relative
  href cannot work as-is, because the browser address is `/view/<dir>/<doc>`, not the
  document's own path.
- A relative target that escapes the root is left as an ordinary link and is not made
  into an in-app navigation request.
- Raw HTML images are not interpreted.

Linkify and typographer are disabled, so the rendered output is limited to explicit
Markdown syntax.

## Graphviz caveat

> **Graphviz is not a sandbox.** DOT files in the documentation root must be trusted.

The renderer mitigates common operational risks:

- source is passed on standard input and SVG is read from standard output
- no temporary or output files are written
- the subprocess is invoked without a shell
- the executable is chosen by the operator at startup and the flags are fixed; neither
  is ever supplied by HTTP
- one hard timeout is enforced per render
- source size is bounded, and a document page is refused when its source exceeds the
  same bound the image route uses
- output size is bounded too, because a small graph can expand into an enormous SVG
- output is validated before it is served (see below)
- successful output is memoised on a digest of the source, so the diagram page and its
  image request share one subprocess
- diagnostics are escaped before display

Rendered output is checked structurally rather than by scanning raw bytes, so a node
label containing the text `<script>` or `onload=` cannot cause a false rejection. The
checks are:

| Check | Reason |
|---|---|
| Well-formed XML | Refuses truncated or injected markup. |
| Root element is `svg` in the SVG namespace | Refuses an HTML document with an embedded SVG. |
| No `script` element anywhere | Refuses active content. |
| No `on*` attribute on any element | Refuses event handlers. |
| No `href` or `xlink:href` with a `javascript:` scheme, after stripping control characters and whitespace and lower-casing | Refuses script URLs, including obfuscated ones. |

Validation parses the output and walks the element tree. The default output limit
(`max_graphviz_output_bytes`) equals `_DEEP_VALIDATION_LIMIT`, so output the server
accepts is always fully walked. Only if the operator raises the output limit beyond
that value is the walk skipped for the largest diagrams, with just the byte-level
checks running, so a pathological graph cannot make validation itself the slow path.

These controls do not make hostile DOT safe. Graphviz parsers and layout engines have
a large attack surface, and a malicious graph can consume CPU or memory within the
timeout window. Only serve DOT source that you would be willing to process locally.
If the documentation tree contains untrusted contributions, render them in a separate
low-privilege container or omit Graphviz files.

## SVG and image handling

Raster images and SVG files are served through `/assets/`. SVG markup is never inlined
into the HTML page: a file-backed SVG becomes an `<img>` pointing at `/assets/`, and a
Graphviz fence inside Markdown becomes an `<img>` with a `data:image/svg+xml;base64`
URL. Both are image contexts, where active content does not execute.

User-provided SVG files and rendered Graphviz output are returned with the same
headers:

```text
Content-Type: image/svg+xml
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: no-referrer
Cache-Control: no-cache
Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline';
                         frame-ancestors 'none'; sandbox
```

The `sandbox` directive restricts scripts, navigation and external resource loading if
an SVG is opened directly, and `style-src 'unsafe-inline'` is needed because Graphviz
emits presentation styles inline. `frame-ancestors 'none'` and `X-Frame-Options` keep
the image out of a frame on another site; the viewer never frames it.

Only supported image extensions are served. Other file types return `404`.

## Response headers

Every response the application generates carries the same base set. Routes attach the
headers themselves, and an application-level middleware adds any that are missing, so
the mounted static assets and the errors Starlette synthesises (a missing asset, a
method not allowed) are covered too. The middleware never overwrites a value a route
already chose, which is how rendered SVG keeps its stricter policy.

| Header | Value |
|---|---|
| `X-Content-Type-Options` | `nosniff` |
| `Referrer-Policy` | `no-referrer` |
| `X-Frame-Options` | `DENY` |
| `Content-Security-Policy` | see below |
| `Permissions-Policy` | `camera=(), microphone=(), geolocation=(), interest-cohort=()` |

Caching differs by response class:

| `Cache-Control` | Where |
|---|---|
| `no-store` | Pages, fragments, JSON, source text, errors |
| `no-cache` | Assets and SVG |
| `public, max-age=3600` | `/pygments.css`, which is generated once per process |

Rendered SVG also carries an `ETag` derived from the digest of the DOT source, so a
client revalidating an unchanged diagram is answered `304` without running Graphviz
again. Page and fragment responses additionally send `Vary: X-Fragment`, because the
same URL answers a full page or a fragment depending on that request header.

The page policy is strict, because the templates contain no inline script and no
inline style block:

```text
default-src 'self'; script-src 'self'; style-src 'self'; img-src 'self' data:;
font-src 'self'; connect-src 'self'; form-action 'none'; frame-ancestors 'none';
base-uri 'none'; object-src 'none'
```

`img-src` allows `data:` because an embedded Graphviz fence is inlined as a
`data:image/svg+xml;base64` URL inside an `<img>`. The theme bootstrap lives in
`/static/js/theme.js` and the syntax-highlighting rules are served from
`/pygments.css` rather than being inlined, so neither needs `'unsafe-inline'`.

Rendered SVG is served under a stricter policy of its own, because it is an opaque
document rather than part of the page.

Error pages escape the message and do not include a traceback. Unexpected exceptions
are logged server-side and rendered as a generic message. The error renderer is
deliberately simple and defensive: an error handler that fails while building an error
page used to produce an empty `500` with no `Content-Type`, so it now falls back to a
minimal hard-coded HTML document rather than raising again.

## No writes

The application never opens documentation files for writing and never creates files
inside the documentation root. Specifically:

- Graphviz uses stdin and stdout only.
- There is no upload, edit, delete or rename endpoint.
- There is no database, cache directory or generated site.
- Every cache is in process memory only and is bounded: the directory tree by its TTL,
  rendered SVG by `svg_cache_entries`, and the render thread pool by `render_workers`.
  Nothing is persisted and nothing survives a restart.
- Source and document responses are assembled in memory.

Logs and Python bytecode caches are written by Uvicorn and Python outside the
documentation tree, not by the viewer into the root.

## Resource limits

Sizes and durations that a single request can consume are bounded by the validated
`AppConfig`. None of them is reachable from HTTP.

| Limit | Default | Purpose |
|---|---|---|
| Text source size | 5,000,000 bytes | Refuses to read an oversized document. |
| Graphviz source size | 2,000,000 bytes | Refuses to render an oversized diagram. |
| Graphviz render timeout | 10 seconds | Kills one runaway subprocess. |
| Tree depth | 32 levels | Bounds the walk and the template recursion. |
| Embedded diagrams per document | 32 | Bounds subprocesses started by one file. |
| Render deadline per document | 30 seconds | Stops starting new diagrams once elapsed. |
| Render workers | 4 | Bounds concurrent Markdown and Graphviz work. |
| Cached SVG entries | 32 | Bounds the render cache. |

The directory tree is walked in full, not paginated, but the result is cached for
`tree_cache_ttl` seconds (2 by default) and the walk stops at the depth limit, so a
very large or very deep directory cannot make every request expensive. Rendering runs
on a bounded pool separate from the default thread pool, so a handful of slow documents
cannot stall cheap routes such as `/health`.

The server is intended for ordinary documentation trees on a local machine or trusted
network. It has no rate limiting, so an untrusted client can still issue many cheap
requests.

## Deployment guidance

- Keep the default `127.0.0.1` bind address.
- Use SSH port forwarding for remote access.
- Do not expose the server directly to the public internet.
- Put a reverse proxy with TLS and authentication in front if remote access is
  unavoidable.
- Serve only documentation you trust, especially DOT files.
- Run the process as an account that cannot read unrelated sensitive files.

See [Usage](usage.md) for an SSH forwarding example and [Limitations](limitations.md)
for features that are intentionally absent. To report a vulnerability privately, follow
the [security policy](../SECURITY.md).
