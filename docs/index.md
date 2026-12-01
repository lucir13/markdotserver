# markdotserver documentation

`markdotserver` is a lightweight, read-only HTTP documentation viewer. It serves an
existing directory tree of Markdown documents, Graphviz diagrams, images and plain
text files without a build step, configuration file or database.

## Quick start

```bash
python -m pip install markdotserver
markdotserver --root /path/to/docs
```

Open <http://127.0.0.1:8000/>. Graphviz must be installed at the OS level so `dot` is
on `PATH`. Contributors installing from a source checkout should follow
[Installation](installation.md) instead.

## User documentation

| Page | Contents |
|---|---|
| [Installation](installation.md) | Python and Graphviz prerequisites, PyPI and editable installs, and verification. |
| [Usage](usage.md) | Command-line arguments, default documents, navigation, external edits, SSH port forwarding and troubleshooting. |
| [Supported formats](formats.md) | File kinds, Markdown features, relative links, embedded Graphviz, source mode and limits. |
| [Architecture](architecture.md) | Module map, startup, request flow, HTTP interface, rendering contracts and extension points. |
| [Security](security.md) | Trust model, path confinement, Markdown and SVG handling, Graphviz caveat and deployment guidance. |
| [Testing](testing.md) | Test layout, fakes, security coverage, manual verification and smoke commands. |
| [Limitations](limitations.md) | Known constraints and explicitly deferred work. |

## Design and planning

- [Detailed design](design.md) — architecture, rendering pipeline, HTTP interface,
  user interface, security model and implementation decisions.
- [Example documentation](../examples/README.md) — a ready-to-serve demonstration
  tree with Markdown features, nested links, Graphviz diagrams and an image.
- [Security policy](../SECURITY.md) — supported versions, private vulnerability
  reporting, threat model and hardening checklist.
- [Third-party notices](../THIRD_PARTY_NOTICES.md) — licences of the runtime
  dependencies, Pygments output and the external Graphviz tool.

## Project status

The project is feature-complete. The package installs in editable mode, validates and
confines the documentation root, renders DOT sources to SVG through the OS Graphviz
executable, renders Markdown safely with heading anchors, syntax highlighting,
rewritten links and embedded diagrams, exposes the complete HTTP interface, and
provides the styled two-pane interface with fragment navigation and persistent
preferences. The example tree, complete documentation, security pass and acceptance
verification are included. See the [detailed design](design.md) for the architecture
and implementation decisions.

## Project documentation conventions

- The project overview and quick start live in the repository-root `README.md`.
- Detailed documentation lives in `docs/`.
- The `examples/` directory is a ready-to-serve demonstration documentation tree.
- Documentation describes the software that exists. Deferred features are marked as
  deferred and are not presented as implemented.

## Documentation home page

When the viewer is started with `--root docs`, this file is selected as the default
document because no `README.md` exists at the root of this directory.
