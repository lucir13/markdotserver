# Example documentation

This directory is a ready-to-serve documentation tree for `markdotserver`. Start the
server with:

```bash
python -m markdotserver --root examples --port 8765
```

Then open <http://127.0.0.1:8765/>. The server redirects to this file because it is
the root `README.md`.

## What to explore

| Document | Demonstrates |
|---|---|
| [Markdown features](markdown_features.md) | Headings, duplicate anchors, task lists, tables, code highlighting and embedded Graphviz. |
| [Architecture overview](architecture/overview.md) | Nested folders and relative links to documents, diagrams and images. |
| [Flowchart](diagrams/flowchart.dot) | A standalone directed Graphviz document. |
| [State machine](diagrams/state_machine.dot) | Cycles and self-loops rendered by Graphviz. |
| [Clusters](diagrams/clusters.dot) | Undirected graphs with clustered subgraphs. |
| [Screenshot](images/screenshot.png) | A raster image opened directly in the viewer. |

## Relative links

Links to supported documents are rewritten and loaded as fragments without a full page
reload. Links to directories open an index of their contents, links to unsupported
files open a styled error page, and links with unsafe schemes are removed during
rendering.

- Back to the [Markdown features](markdown_features.md).
- See the [architecture overview](architecture/overview.md).
- Open the [pipeline diagram](architecture/pipeline.dot).
- Open the [screenshot](images/screenshot.png).

## Embedded diagram

The following fence is rendered by Graphviz when the page is displayed:

```dot
digraph examples {
  rankdir=LR;
  node [shape=box, style="rounded,filled", fillcolor="#e2f0e8"];

  readme [label="examples/README.md"];
  features [label="markdown_features.md"];
  architecture [label="architecture/overview.md"];
  diagrams [label="Graphviz diagrams"];

  readme -> features;
  readme -> architecture;
  readme -> diagrams;
}
```

## Example tree

```text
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

The viewer never writes to this directory. Edit any file and use Reload to see the
change; Reload also rescans the directory tree to show added or removed files.
