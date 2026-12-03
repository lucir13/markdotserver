# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.3.0] - 2026-12-03

### Added

- Diagram controls for fitting the whole diagram, the width or the height;
  `Fit page` is the default.
- Full-width embedded Graphviz diagrams in Markdown while prose keeps its
  readable measure.

### Changed

- Diagram zoom now operates relative to the currently displayed size.
- Standalone diagrams use a compact, full-pane layout.
- The app shell sizes the content pane from the actual toolbar height.

### Removed

- The `Reset` control; `Fit page` restores the default view.

### Fixed

- Spurious page and diagram scrollbars caused by toolbar wrapping and fit-mode
  rounding.

## [0.2.0] - 2026-12-03

### Added

- `GET /reload` and `GET /reload/{path}` invalidate the directory-tree cache and
  redirect to the welcome page or the current document.

### Changed

- The separate sidebar and toolbar refresh controls are consolidated into one toolbar
  Reload control that performs a full page load, preserves rendered/source mode and
  refreshes the document, headings and directory tree together.

## [0.1.1] - 2026-12-01

### Added

- Publication on [PyPI](https://pypi.org/project/markdotserver/) with a release
  workflow that builds, checks and uploads the sdist and wheel via PyPI Trusted
  Publishing.
- This changelog.

### Changed

- The package version is declared once, in `markdotserver.__version__`; setuptools
  reads it dynamically instead of duplicating it in `pyproject.toml`.
- Documentation now leads with `pip install markdotserver`; the editable install is
  presented as the source-checkout path for contributors.
- README links use absolute GitHub URLs so they resolve on the PyPI project page.
- Added PyPI, Python 3.13 and typing metadata, plus a PyPI version badge.

### Fixed

- The CI lint job installed only the `dev` dependency group, so `mypy` failed on
  `tests/` where `pytest` was unavailable.
- The release workflow now runs the test suite before publishing, so a failing
  commit cannot be uploaded to PyPI.

## [0.1.0] - 2026-12-01

### Added

- Initial release: a read-only HTTP viewer for Markdown, Graphviz, image and plain
  text documentation trees, with path confinement, bounded rendering and a
  two-pane browser interface.

[Unreleased]: https://github.com/lucir13/markdotserver/compare/v0.3.0...HEAD
[0.3.0]: https://github.com/lucir13/markdotserver/compare/v0.2.0...v0.3.0
[0.2.0]: https://github.com/lucir13/markdotserver/compare/v0.1.1...v0.2.0
[0.1.1]: https://github.com/lucir13/markdotserver/compare/v0.1.0...v0.1.1
[0.1.0]: https://github.com/lucir13/markdotserver/releases/tag/v0.1.0
