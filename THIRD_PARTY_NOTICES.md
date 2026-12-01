# Third-party notices

markdotserver itself is MIT licensed; see [LICENSE](LICENSE). This file records the
third-party components it uses, for anyone redistributing or packaging it.

No third-party source is vendored in this repository. Every entry below is installed
or loaded separately.

## Front end

None. All CSS and JavaScript is original project code served from `static/`. Pages
load no third-party scripts, stylesheets or fonts, and the browser makes no external
requests.

## Python runtime dependencies

Declared in `pyproject.toml` and installed into the environment; not bundled here.

| Package | Licence | Project |
|---|---|---|
| FastAPI | MIT | <https://github.com/fastapi/fastapi> |
| Uvicorn | BSD-3-Clause | <https://github.com/encode/uvicorn> |
| Starlette | BSD-3-Clause | <https://github.com/encode/starlette> |
| Jinja2 | BSD-3-Clause | <https://github.com/pallets/jinja> |
| markdown-it-py | MIT | <https://github.com/executablebooks/markdown-it-py> |
| mdit-py-plugins | MIT | <https://github.com/executablebooks/mdit-py-plugins> |
| Pygments | BSD-2-Clause | <https://pygments.org/> |

## Generated assets

- The syntax-highlighting CSS embedded in pages is generated at runtime by Pygments
  (`HtmlFormatter`). It is generated output and is not stored in this repository.
- `examples/images/screenshot.png` is original work created for this project.
- All CSS and JavaScript in `static/` is original project code. No fonts are bundled.

## External tools

- [Graphviz](https://graphviz.org/) is invoked as a separate `dot` process. It is an
  operating-system dependency (EPL-1.0 upstream) installed by the user and never
  redistributed by this project.

## Scope

The runtime dependencies declared in `pyproject.toml` are exactly the packages above;
all are permissively licensed. Test-only dependencies (`pytest`, `httpx2`) are
declared in the `test` dependency group and are not installed with the package. Add a
row here whenever a dependency, vendored asset or bundled font is introduced.
