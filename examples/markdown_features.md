# Markdown features

This page exercises the Markdown features supported by `markdotserver`. Rendering is
performed on the server with Markdown-It, Pygments and Graphviz.

## Headings and anchors

Every heading receives a stable anchor. Duplicate headings receive a numeric suffix
so each link remains unique.

## Text formatting

Text can be **bold**, *italic*, ~~struck through~~, or `inline code`. Escaped
characters such as \*asterisks\* remain literal.

> Blockquotes are supported. They are useful for notes, warnings and quoted
> material.
>
> Nested paragraphs keep their spacing.

## Lists

### Unordered lists

- First item
- Second item
  - Nested item
  - Another nested item
- Third item

### Ordered lists

1. Install the package.
2. Start the server.
3. Open the documentation in a browser.

### Task lists

- [x] Validate the documentation root.
- [x] Render Markdown and Graphviz.
- [ ] Invent a feature that is not in the plan.

## Tables

| Format | Extension | Rendering |
|---|---|---|
| Markdown | `.md`, `.markdown` | Rendered HTML with headings and links |
| Graphviz | `.dot`, `.gv` | SVG produced by the OS `dot` executable |
| Images | `.png`, `.jpg`, `.jpeg`, `.gif`, `.webp`, `.svg` | Served directly as assets |
| Text | `.txt` | Escaped in a preformatted block |

Tables scroll horizontally when they are wider than the content pane.

## Code highlighting

Fenced code blocks are highlighted by Pygments when a known language is supplied.

```python
from pathlib import Path


def default_document(root: Path) -> Path | None:
    for name in ("README.md", "readme.md", "index.md", "INDEX.md"):
        candidate = root / name
        if candidate.is_file():
            return candidate
    return None
```

```json
{
  "tree": [
    {"name": "README.md", "path": "README.md", "kind": "markdown"}
  ]
}
```

Unlabelled fences and unknown languages fall back to plain text.

```text
No highlighting is applied to this block,
but it remains escaped and monospaced.
```

## Links

Relative document links are rewritten to viewer routes:

- [Back to the example home](README.md)
- [Architecture overview](architecture/overview.md)
- [Pipeline diagram](architecture/pipeline.dot)

Only `http`, `https` and `mailto` schemes are preserved. Other schemes are removed.
The next link is deliberately unsafe and is rendered as plain text rather than a
clickable link:

[unsafe javascript link](javascript:alert('blocked'))

Raw HTML is disabled. This literal text is displayed instead of creating an element:

<script>alert("not executed")</script>

## Images

Raster and SVG images are served from the `/assets/` route:

![Example screenshot](images/screenshot.png)

Graphviz images are rendered on demand from the source file:

![Pipeline](architecture/pipeline.dot)

## Embedded Graphviz

A fenced block labelled `dot` or `graphviz` is rendered to SVG and embedded as a data
URI, so no temporary file is written.

```dot
digraph embedded {
  rankdir=LR;
  node [shape=circle];

  start -> parse -> render -> display;
  display -> start [label="refresh"];
}
```

Invalid DOT produces an inline error panel while the rest of the document remains
readable.

## Duplicate headings

The same heading text can appear more than once.

### Examples

The first `Examples` heading is unique in context.

### Examples

The second `Examples` heading receives a different anchor suffix.

## Deep heading levels

#### Level four

##### Level five

###### Level six

The Headings tab mirrors this hierarchy and highlights the section currently in view.
