# Installation

`markdotserver` is a Python package with one OS-level dependency: Graphviz.

## Requirements

| Requirement | Version | Purpose |
|---|---|---|
| Python | 3.12 or newer | Runtime for the server and package. |
| Graphviz | Any recent release providing `dot` | Converts DOT source to SVG. |
| A browser | Current release | Displays the two-pane interface. |

All front-end assets are served locally by the viewer itself. Its JavaScript enables
in-page navigation and fragment updates; links still work as ordinary links and
full-page requests without it. Pages make no external requests, and no Node.js, npm,
bundler or frontend framework is required.

## Install Graphviz

Graphviz must be installed at the operating-system level. The viewer invokes the `dot`
executable directly so it can enforce a hard timeout without a shell; the Python
`graphviz` package is not a dependency.

Debian and Ubuntu:

```bash
sudo apt update
sudo apt install graphviz
```

Fedora and RHEL:

```bash
sudo dnf install graphviz
```

macOS with Homebrew:

```bash
brew install graphviz
```

Windows users should install Graphviz from the official installer and ensure `dot`
is on `PATH`.

Verify the executable:

```bash
dot -V
```

If `dot` is missing, the server still starts, but Graphviz documents and embedded DOT
fences return an error explaining that Graphviz is unavailable.

## Create a virtual environment

From the repository root:

```bash
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install --upgrade pip
```

On Windows, activate with:

```powershell
.venv\Scripts\activate
```

## Install the package

The project uses a `src/` layout and an editable install:

```bash
python -m pip install -e .
```

`pyproject.toml` declares the runtime dependencies directly. Installing the viewer
installs exactly:

- `fastapi`
- `uvicorn`
- `starlette`
- `jinja2`
- `markdown-it-py`
- `mdit-py-plugins` (task lists)
- `pygments`

The test suite additionally uses `pytest` and `httpx2` (the transport behind
`fastapi.testclient.TestClient`). They are declared in the `test` dependency group
(PEP 735, requires pip 25.1 or newer) and installed with:

```bash
python -m pip install --group test
```

Contributors additionally need the `dev` group, which provides the static checks CI
enforces (`ruff`, `black`, `mypy` and the Pygments type stubs):

```bash
python -m pip install --group dev
```

## Verify the installation

```bash
python -m markdotserver --version
python -m markdotserver --root examples --port 8765
```

Open <http://127.0.0.1:8765/>. The server redirects to the default document in the
example tree.

## Run from the repository without installing

An editable install is the documented and tested path because it validates the
packaging and console entry point. If dependencies are already available, the module
can also be run from the repository root with `PYTHONPATH=src`:

```bash
PYTHONPATH=src python -m markdotserver --root examples
```

The `markdotserver` console script is installed by the editable install and accepts
the same arguments.

## Next steps

- [Usage](usage.md)
- [Supported formats](formats.md)
