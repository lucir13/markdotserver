# Supported formats

The viewer decides how to display a file from its extension. Extensions are matched
case-insensitively.

| Extension | Kind | Behaviour |
|---|---|---|
| `.md`, `.markdown` | Markdown | Parsed on the server and rendered as HTML with a heading outline. |
| `.dot`, `.gv` | Graphviz | DOT source is rendered to SVG by the OS `dot` executable. |
| `.svg` | SVG image | Served as an image asset with sandboxing response headers. |
| `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp` | Raster image | Served directly as an image asset. |
| `.txt` | Text | Decoded as UTF-8 and displayed in an escaped preformatted block. |

Everything else is unsupported. Unsupported files are omitted from the tree and
return `404` if requested directly.

## Directories

Directories are shown in the tree and are also viewable: a `/view/` URL that resolves
to a directory renders an index listing its visible entries, with links to each
document and subdirectory. An empty or fully hidden directory renders an index that
says there is nothing to list. Requesting a directory with `?mode=source` returns
`415` because a directory has no source text.

## Markdown

Markdown is rendered with Markdown-It using the default preset with raw HTML,
linkify and typographer disabled. Supported syntax includes:

- ATX and setext headings
- paragraphs, emphasis, strong text and strikethrough
- ordered, unordered and nested lists
- task lists via `mdit-py-plugins`
- blockquotes
- fenced and indented code blocks
- tables
- thematic breaks
- inline code
- links, images and reference-style links
- hard and soft line breaks
- inline HTML shown as literal text rather than interpreted

### Heading anchors and the Headings tab

Each heading receives a stable `id`. The slug is lowercased, punctuation is removed,
whitespace becomes hyphens, and repeated slugs receive `-2`, `-3` and so on. The
Headings tab mirrors the heading hierarchy, scrolls to a section, and highlights the
section currently in view.

### Code highlighting

Fenced code blocks with a recognised language are highlighted with Pygments. Unknown
or missing languages fall back to escaped plain text. Light and dark Pygments styles
are scoped to the active theme.

### Raw HTML and unsafe URLs

Raw HTML is disabled, so markup is shown as text and cannot create elements or run
scripts. Inline and reference links are checked after normalising scheme noise such
as control characters and whitespace.

- `http`, `https` and `mailto` links are preserved.
- External links receive `rel="noopener noreferrer"`.
- Other schemes, including `javascript`, `data`, `file` and `vbscript`, never become
  clickable links. Markdown-It rejects them before rendering; the sanitising rule is a
  second layer for unusual inputs.
- Raw HTML images are not interpreted.

### Link and image rewriting

Relative links are resolved against the source document's directory. The result is
normalised and must stay inside the documentation root.

| Target | Rewritten route |
|---|---|
| Supported document | `/view/<path>` |
| Directory | `/view/<path>`, which renders an index |
| Raster or SVG image | `/assets/<path>` |
| Graphviz source used as an image | `/api/svg/<path>` |
| Anchor only (`#section`) | Unchanged |
| External `http`/`https` link or image | Unchanged |
| Unsupported or unknown relative target | `/view/<path>`, which answers with a styled error page |
| Relative target escaping the root | Unchanged link, not an in-app navigation |
| Unsafe scheme | Link removed |

Query strings and fragments are preserved. Document links also receive
fragment-navigation attributes so they can update the content pane without a full page
reload.

A leading `/` in a Markdown link is treated as root-relative, not as a filesystem
absolute path.

## Graphviz

A standalone `.dot` or `.gv` file opens as a diagram page. The server first probes
the source with Graphviz to produce a friendly error when the DOT is invalid, then the
page loads the SVG from `/api/svg/<path>`. Successful renders are memoised on a digest
of the DOT source, so the probe and the image request share a single subprocess even
though they are separate HTTP requests. Editing the file changes the digest and
re-renders automatically.

Graphviz pages provide zoom out, zoom in, fit page, fit width, fit height and
download controls. Download returns the rendered SVG with an attachment filename
based on the source name.

### Embedded diagrams

A fenced block labelled `dot` or `graphviz` is rendered to SVG and embedded in the
Markdown page as a base64 data URI:

````markdown
```dot
digraph G {
  a -> b;
}
```
````

Embedded rendering writes no temporary files. If Graphviz fails, the page shows an
escaped inline error panel and the rest of the document remains readable.

Embedding is bounded: a single document renders at most `max_embedded_diagrams`
(default 32) DOT fences and stops starting new ones once `render_deadline` seconds
(default 30) have elapsed. Fences beyond either bound show an explanatory notice
instead of a diagram, and the rest of the document still renders.

### External diagram images

Markdown image syntax can reference a DOT file:

```markdown
![Pipeline](architecture/pipeline.dot)
```

This rewrites the image to the dedicated SVG route instead of embedding the SVG in the
Markdown HTML.

### Graphviz limits

| Limit | Default | Result when exceeded |
|---|---|---|
| DOT source size | 2,000,000 bytes | `413 Content too large` from both the page and the image route |
| Render time | 10 seconds | `504 Graphviz rendering timed out` |
| Embedded diagrams per document | 32 | Notice in place of each further diagram |
| Per-document render deadline | 30 seconds | Notice in place of each further diagram |

Invalid DOT returns `422` with Graphviz diagnostics where available. A missing or
non-executable Graphviz binary returns `503`.

## Images and SVG

Raster images and SVG files are served through `/assets/`. Responses include
`X-Content-Type-Options: nosniff` and `Cache-Control: no-cache`.

SVGs, including Graphviz output, are returned with:

```text
Content-Type: image/svg+xml
X-Content-Type-Options: nosniff
X-Frame-Options: DENY
Referrer-Policy: no-referrer
Cache-Control: no-cache
Content-Security-Policy: default-src 'none'; style-src 'unsafe-inline';
                         frame-ancestors 'none'; sandbox
```

SVGs are displayed only in image contexts. The viewer does not inline user-provided
SVG markup into the page; an embedded Graphviz fence becomes an `<img>` with a base64
data URI. Rendered Graphviz output is validated before it is served: it must be
well-formed XML with an SVG root in the SVG namespace, and must not contain script
elements, event-handler attributes or `javascript:` hyperlinks.

## Plain text

Text files are decoded as UTF-8 with an optional byte-order mark and displayed inside
an escaped `<pre>` element. Invalid UTF-8 bytes are replaced rather than causing a
server error, and the page shows a notice that some bytes could not be decoded, so a
lossy replacement is never silently passed off as the file's real content. The default
maximum source size is 5,000,000 bytes; larger files return `413`.

## Source view

Markdown, Graphviz, SVG and text documents can be shown as source with
`?mode=source`. Source mode is server-rendered, escaped and bookmarkable. Raster
images do not have a source view and return `415`.
