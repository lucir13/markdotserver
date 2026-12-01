# Contributing to markdotserver

Thanks for your interest. This file covers the essentials; the [docs](docs/)
describe the design in depth. For security issues, do not open a public issue —
see [SECURITY.md](SECURITY.md).

## Development setup

You need Python 3.12+ and Graphviz (`dot` on `PATH`).

```bash
python -m pip install --upgrade pip
python -m pip install -e . --group dev --group test
```

## Quality gates

CI runs the same checks you should run before pushing:

```bash
ruff check src tests
black --check src tests
mypy
pytest -q
```

Add or update tests for any behaviour change, and update `docs/` when
user-visible behaviour changes.

## Project principles

**Lightweight.** markdotserver is a single-user, read-only viewer with no
build step, database or configuration file. Keep it that way.

- Avoid new runtime dependencies. If one is unavoidable, declare it in
  `pyproject.toml` with a permissive lower bound and record its licence in
  `THIRD_PARTY_NOTICES.md`.
- Do not vendor third-party source code into the repository.
- Front-end assets stay original project code served from `static/`: no CDN
  links, web fonts, analytics or third-party scripts.

**Self-contained and offline-capable.** The server and every page it renders
must work without network access. Pages make no external requests; all CSS,
JavaScript and syntax highlighting are served or generated locally. Nothing
may phone home, fetch at runtime or require an account.

**Read-only and confined.** The server never writes to the documentation
root, and nothing outside the root may be reachable. Preserve the path
confinement, hidden-path filtering and symlink-escape checks described in
[docs/security.md](docs/security.md).

## Licence headers

Every Python module, CSS/JavaScript asset and Jinja template must carry SPDX
licence headers on its first two lines; `tests/license_test.py` enforces this.
Use the comment style of the file type — `#` for Python, `/* */` for CSS/JS,
`{#- -#}` for Jinja templates (whitespace-controlled so the header leaves no
trace in rendered output) — for example:

```python
# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
```

## Pull requests

Keep changes focused: one concern per pull request, with a clear description
of the problem and the approach.
