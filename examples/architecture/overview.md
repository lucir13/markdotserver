# Architecture overview

This nested document demonstrates relative links from a subdirectory. The viewer
resolves each link against the document's own directory before rewriting it to a
`/view/` or `/api/svg/` route.

## Navigation from `architecture/`

- Parent directory document: [Example documentation](../README.md)
- Sibling Markdown document: [Markdown features](../markdown_features.md)
- Sibling Graphviz document: [Pipeline](pipeline.dot)
- Image in another directory: [Screenshot](../images/screenshot.png)
- Diagram in another directory: [Flowchart](../diagrams/flowchart.dot)

## Pipeline

The pipeline document renders through the OS Graphviz executable. This is an
external Graphviz image, so the page uses the dedicated SVG route.

![Pipeline stages](pipeline.dot)

## Embedded view of the same graph

The same source can be embedded in a Markdown fence. Embedded diagrams are rendered
to an SVG data URI when the Markdown page is requested.

```dot
digraph pipeline {
  rankdir=LR;
  node [shape=box, style="rounded,filled", fillcolor="#f2f3f0"];

  source [label="DOT source"];
  render [label="dot -Tsvg"];
  response [label="SVG response"];

  source -> render -> response;
}
```

## Boundaries

The server separates three concerns:

1. **Filesystem confinement.** Route paths are validated, resolved and checked
   against the documentation root before any file is read.
2. **Rendering.** Markdown is rendered without raw HTML; Graphviz receives DOT source
   on standard input and returns SVG on standard output.
3. **Presentation.** Jinja2 templates build full pages and HTML fragments from the
   same document partial.

No component writes to the documentation tree. External edits are visible after a
refresh because no render cache is used.

## Next steps

- [Back to the example home](../README.md)
- [Read the Markdown feature tour](../markdown_features.md)
