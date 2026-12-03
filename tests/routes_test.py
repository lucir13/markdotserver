# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""HTTP route tests for the documentation viewer."""

from __future__ import annotations

import base64
import os
from collections.abc import Iterator
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from markdotserver.app import create_app
from markdotserver.config import AppConfig
from markdotserver.graphviz_renderer import (
    GraphvizNotFound,
    GraphvizRenderError,
    GraphvizTimeout,
)

PNG_BYTES = (
    b"\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01"
    b"\x00\x00\x00\x01\x08\x06\x00\x00\x00"
)
SVG_BYTES = (
    b'<svg xmlns="http://www.w3.org/2000/svg"><rect width="1" height="1"/></svg>'
)


class FakeGraphviz:
    """Deterministic Graphviz double with failure triggers."""

    def __init__(self) -> None:
        self.sources: list[str] = []

    def cache_key(self, source: str) -> str:
        import hashlib

        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    def render_svg(self, source: str) -> bytes:
        self.sources.append(source)
        lowered = source.lower()
        if "broken" in lowered:
            raise GraphvizRenderError("invalid DOT syntax near line 1")
        if "missing-engine" in lowered:
            raise GraphvizNotFound("Graphviz executable not found: dot")
        if "slow-engine" in lowered:
            raise GraphvizTimeout("Graphviz rendering timed out after 1 seconds")
        if "explode" in lowered:
            raise RuntimeError("unexpected renderer failure")
        return SVG_BYTES


@pytest.fixture()
def docs(tmp_path: Path) -> Path:
    (tmp_path / "README.md").write_text(
        "# Welcome\n\nSee [Guide](docs/guide.md).\n", encoding="utf-8"
    )
    docs_dir = tmp_path / "docs"
    docs_dir.mkdir()
    (docs_dir / "guide.md").write_text(
        "# Guide\n\n## Install\n\n```dot\ndigraph G { a -> b }\n```\n\n## Usage\n",
        encoding="utf-8",
    )
    (docs_dir / "diagram.dot").write_text(
        "digraph G { start -> end; }", encoding="utf-8"
    )
    (docs_dir / "broken.dot").write_text("digraph broken { a -> }", encoding="utf-8")
    (docs_dir / "missing.dot").write_text(
        "digraph missing-engine { a }", encoding="utf-8"
    )
    (docs_dir / "slow.dot").write_text("digraph slow-engine { a }", encoding="utf-8")
    (docs_dir / "explode.dot").write_text("digraph explode { a }", encoding="utf-8")
    images = tmp_path / "images"
    images.mkdir()
    (images / "pic.png").write_bytes(PNG_BYTES)
    (images / "pic.svg").write_text(SVG_BYTES.decode("utf-8"), encoding="utf-8")
    (tmp_path / "notes.txt").write_text("plain <text> & more", encoding="utf-8")
    (tmp_path / ".hidden.md").write_text("# Hidden\n", encoding="utf-8")
    (tmp_path / "unsupported.bin").write_bytes(b"\x00\x01")
    (tmp_path / "empty").mkdir()
    return tmp_path


@pytest.fixture()
def app(docs: Path) -> FastAPI:
    application = create_app(AppConfig(root=docs), graphviz=FakeGraphviz())
    application.state.fake_graphviz = application.state.graphviz
    return application


@pytest.fixture()
def client(app: FastAPI) -> Iterator[TestClient]:
    with TestClient(app) as test_client:
        yield test_client


def get(client: TestClient, url: str, **kwargs: Any) -> Any:
    kwargs.setdefault("follow_redirects", False)
    return client.get(url, **kwargs)


def test_home_redirects_to_default_document(client: TestClient) -> None:
    response = get(client, "/")

    assert response.status_code == 307
    assert response.headers["location"] == "/view/README.md"
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_home_without_default_document_shows_welcome(tmp_path: Path) -> None:
    (tmp_path / "notes.txt").write_text("notes", encoding="utf-8")
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        response = get(client, "/")

    assert response.status_code == 200
    assert "No default document" in response.text
    assert 'id="directory-tree"' in response.text
    assert 'href="/reload"' in response.text


def test_reload_redirects_to_the_current_document(client: TestClient) -> None:
    response = get(client, "/reload/docs/guide.md")

    assert response.status_code == 303
    assert response.headers["location"] == "/view/docs/guide.md"
    assert response.headers["cache-control"] == "no-store"


def test_reload_preserves_source_mode(client: TestClient) -> None:
    response = get(client, "/reload/docs/guide.md?mode=source")

    assert response.status_code == 303
    assert response.headers["location"] == "/view/docs/guide.md?mode=source"


def test_reload_home_redirects_to_the_root(client: TestClient) -> None:
    response = get(client, "/reload")

    assert response.status_code == 303
    assert response.headers["location"] == "/"


def test_reload_rejects_an_invalid_mode(client: TestClient) -> None:
    response = get(client, "/reload/README.md?mode=bogus")

    assert response.status_code == 400
    assert "invalid view mode" in response.text


def test_view_markdown_full_page(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    assert response.status_code == 200
    assert response.text.lower().startswith("<!doctype html>")
    assert '<h1 id="welcome">Welcome</h1>' in response.text
    assert '<article class="markdown">' in response.text
    assert 'id="content"' in response.text
    assert 'id="directory-tree"' in response.text
    assert 'id="toolbar"' in response.text
    assert response.headers["cache-control"] == "no-store"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_view_markdown_fragment_has_oob_updates(client: TestClient) -> None:
    response = get(client, "/view/docs/guide.md", headers={"X-Fragment": "true"})

    assert response.status_code == 200
    assert "<!doctype html>" not in response.text.lower()
    assert '<article class="markdown">' in response.text
    assert "Guide" in response.text
    assert response.text.count('data-swap-oob="true"') == 2
    assert 'id="toolbar"' in response.text
    assert 'id="headings"' in response.text
    assert "Install" in response.text
    assert "Usage" in response.text


def test_view_graphviz_page(client: TestClient) -> None:
    response = get(client, "/view/docs/diagram.dot")

    assert response.status_code == 200
    assert '<img src="/api/svg/docs/diagram.dot"' in response.text
    assert "Download SVG" in response.text


def test_view_graphviz_source_mode(client: TestClient) -> None:
    response = get(client, "/view/docs/diagram.dot?mode=source")

    assert response.status_code == 200
    assert '<pre class="source"' in response.text
    assert "digraph G" in response.text
    assert 'href="/reload/docs/diagram.dot?mode=source"' in response.text
    assert "Rendered</a>" in response.text


def test_graphviz_render_failure_is_a_200_error_panel(client: TestClient) -> None:
    response = get(client, "/view/docs/broken.dot")

    assert response.status_code == 200
    assert 'class="error-panel"' in response.text
    assert "invalid DOT syntax" in response.text
    assert '<img src="/api/svg/docs/broken.dot"' not in response.text


def test_view_image_and_svg(client: TestClient) -> None:
    png = get(client, "/view/images/pic.png")
    svg = get(client, "/view/images/pic.svg")

    assert png.status_code == 200
    assert '<img src="/assets/images/pic.png"' in png.text
    assert svg.status_code == 200
    assert '<img src="/assets/images/pic.svg"' in svg.text


def test_view_text_is_escaped(client: TestClient) -> None:
    response = get(client, "/view/notes.txt")

    assert response.status_code == 200
    assert "&lt;text&gt; &amp; more" in response.text
    assert "<text>" not in response.text


def test_view_source_is_escaped(client: TestClient) -> None:
    response = get(client, "/view/docs/guide.md?mode=source")

    assert response.status_code == 200
    assert '<pre class="source"' in response.text
    assert "# Guide" in response.text
    assert "&lt;" in response.text or "```dot" in response.text


def test_source_mode_for_binary_image_is_415(client: TestClient) -> None:
    response = get(client, "/view/images/pic.png?mode=source")

    assert response.status_code == 415
    assert "source view is not available" in response.text


def test_invalid_view_mode_is_400(client: TestClient) -> None:
    response = get(client, "/view/README.md?mode=bogus")

    assert response.status_code == 400
    assert "invalid view mode" in response.text


@pytest.mark.parametrize(
    "url",
    [
        "/view/missing.md",
        "/view/.hidden.md",
        "/view/unsupported.bin",
    ],
)
def test_unviewable_paths_return_404(client: TestClient, url: str) -> None:
    response = get(client, url)

    assert response.status_code == 404
    assert "<!doctype html>" in response.text.lower()
    assert 'class="error-panel"' in response.text


def test_directory_request_renders_an_index(client: TestClient) -> None:
    """A link to a directory lands somewhere useful instead of a bare 404."""
    response = get(client, "/view/docs")

    assert response.status_code == 200
    assert 'class="directory-index"' in response.text
    assert 'href="/view/docs/guide.md"' in response.text
    assert response.headers["content-security-policy"].startswith("default-src 'self'")


def test_root_directory_request_renders_an_index(client: TestClient) -> None:
    """``/view/`` used to 404 with a misleading "hidden" error because the
    root's canonical relative path was ``"."``, which resolve() rejected."""
    response = get(client, "/view/")

    assert response.status_code == 200
    assert 'class="directory-index"' in response.text
    assert "Documentation root" in response.text
    assert 'href="/view/docs"' in response.text
    assert 'href="/view/notes.txt"' in response.text


def test_root_directory_fragment_has_oob_updates(client: TestClient) -> None:
    response = get(client, "/view/", headers={"X-Fragment": "true"})

    assert response.status_code == 200
    assert 'class="directory-index"' in response.text
    assert response.text.count('data-swap-oob="true"') == 2


def test_view_without_trailing_slash_redirects_to_the_root_index(
    client: TestClient,
) -> None:
    response = get(client, "/view")

    assert response.status_code == 307
    assert urlsplit(response.headers["location"]).path == "/view/"

    followed = client.get("/view")

    assert followed.status_code == 200
    assert 'class="directory-index"' in followed.text


def test_directory_index_lists_nothing_for_an_empty_directory(
    client: TestClient,
) -> None:
    response = get(client, "/view/empty")

    assert response.status_code == 200
    assert "no visible documents" in response.text


def test_directory_source_view_is_unsupported(client: TestClient) -> None:
    assert get(client, "/view/docs?mode=source").status_code == 415


def test_error_fragment_has_oob_updates(client: TestClient) -> None:
    response = get(client, "/view/missing.md", headers={"X-Fragment": "true"})

    assert response.status_code == 404
    assert "<!doctype html>" not in response.text.lower()
    assert 'class="error-panel"' in response.text
    assert response.text.count('data-swap-oob="true"') == 2


@pytest.mark.parametrize(
    "url",
    [
        "/view/%2E%2E/secret.md",
        "/view/docs/%2e%2e/%2e%2e/etc/passwd",
        "/view/%252E%252E/secret.md",
    ],
    ids=["encoded", "nested-lowercase", "double-encoded"],
)
def test_traversal_is_rejected(client: TestClient, url: str) -> None:
    response = get(client, url)

    assert response.status_code == 400
    assert 'class="error-panel"' in response.text


def test_symlink_escape_is_rejected(docs: Path) -> None:
    outside = docs.parent / "outside.md"
    outside.write_text("# Secret\n", encoding="utf-8")
    link = docs / "link.md"
    try:
        link.symlink_to(outside)
    except OSError:
        pytest.skip("symbolic links are not supported")

    with TestClient(
        create_app(AppConfig(root=docs), graphviz=FakeGraphviz())
    ) as client:
        response = get(client, "/view/link.md")

    assert response.status_code == 404


def test_tree_json_is_sorted_and_filters_hidden(client: TestClient) -> None:
    response = get(client, "/api/tree")

    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    tree = response.json()["tree"]
    names = [entry["name"] for entry in tree]
    assert names == ["docs", "empty", "images", "notes.txt", "README.md"]
    assert names[0] == "docs"
    assert ".hidden.md" not in str(tree)
    assert "unsupported.bin" not in str(tree)


def test_tree_html_marks_selected_and_opens_ancestors(client: TestClient) -> None:
    response = get(client, "/api/tree/html?path=docs/guide.md")

    assert response.status_code == 200
    assert 'id="directory-tree"' in response.text
    assert "docs/" in response.text
    assert "<details open" in response.text
    assert 'aria-current="page"' in response.text


def test_headings_json_nested_contract(client: TestClient) -> None:
    response = get(client, "/api/headings/docs/guide.md")

    assert response.status_code == 200
    headings = response.json()["headings"]
    assert headings[0]["id"] == "guide"
    assert [child["id"] for child in headings[0]["children"]] == [
        "install",
        "usage",
    ]


def test_headings_for_non_markdown_is_empty(client: TestClient) -> None:
    response = get(client, "/api/headings/notes.txt")

    assert response.status_code == 200
    assert response.json() == {"headings": []}


def test_headings_for_missing_file_is_404(client: TestClient) -> None:
    assert get(client, "/api/headings/missing.md").status_code == 404


def test_render_fragment_has_no_shell_or_oob(client: TestClient) -> None:
    response = get(client, "/api/render/docs/guide.md")

    assert response.status_code == 200
    assert "<!doctype html>" not in response.text.lower()
    assert '<article class="markdown">' in response.text
    assert "data-swap-oob" not in response.text


def test_render_fragment_for_image(client: TestClient) -> None:
    response = get(client, "/api/render/images/pic.png")

    assert response.status_code == 200
    assert '<img src="/assets/images/pic.png"' in response.text


def test_svg_route_headers_and_content(client: TestClient) -> None:
    response = get(client, "/api/svg/docs/diagram.dot")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.content == SVG_BYTES
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-cache"
    assert response.headers["x-frame-options"] == "DENY"
    assert "sandbox" in response.headers["content-security-policy"]
    assert "frame-ancestors 'none'" in response.headers["content-security-policy"]
    assert "content-disposition" not in response.headers


def test_svg_route_download_disposition(client: TestClient) -> None:
    response = get(client, "/api/svg/docs/diagram.dot?download=1")

    assert response.status_code == 200
    assert (
        response.headers["content-disposition"]
        == "attachment; filename=\"diagram.svg\"; filename*=UTF-8''diagram.svg"
    )


def test_svg_route_download_disposition_keeps_non_ascii_names(
    tmp_path: Path,
) -> None:
    """Percent-escapes in a plain ``filename`` are not decoded by browsers."""
    (tmp_path / "café.dot").write_text("digraph G { a -> b }", encoding="utf-8")
    app = create_app(AppConfig(root=tmp_path), graphviz=FakeGraphviz())
    with TestClient(app) as other:
        response = get(other, "/api/svg/caf%C3%A9.dot?download=1")

    disposition = response.headers["content-disposition"]

    assert response.status_code == 200
    assert 'filename="cafe.svg"' in disposition
    assert "filename*=UTF-8''caf%C3%A9.svg" in disposition


def test_svg_route_rejects_non_graphviz(client: TestClient) -> None:
    assert get(client, "/api/svg/README.md").status_code == 404
    assert get(client, "/api/svg/images/pic.png").status_code == 404


def test_svg_route_maps_invalid_dot_to_422(client: TestClient) -> None:
    response = get(client, "/api/svg/docs/broken.dot")

    assert response.status_code == 422
    assert "invalid DOT syntax" in response.text


def test_svg_route_maps_missing_graphviz_to_503(client: TestClient) -> None:
    response = get(client, "/api/svg/docs/missing.dot")

    assert response.status_code == 503
    assert "Graphviz executable not found" in response.text


def test_svg_route_maps_timeout_to_504(client: TestClient) -> None:
    response = get(client, "/api/svg/docs/slow.dot")

    assert response.status_code == 504
    assert "timed out" in response.text


def test_source_route(client: TestClient) -> None:
    markdown = get(client, "/api/source/README.md")
    graphviz = get(client, "/api/source/docs/diagram.dot")

    assert markdown.status_code == 200
    assert markdown.headers["content-type"].startswith("text/plain")
    assert markdown.text.startswith("# Welcome")
    assert markdown.headers["cache-control"] == "no-store"
    assert graphviz.status_code == 200
    assert "digraph G" in graphviz.text


def test_source_route_rejects_binary_image(client: TestClient) -> None:
    response = get(client, "/api/source/images/pic.png")

    assert response.status_code == 415


def test_asset_route_mime_types(client: TestClient) -> None:
    png = get(client, "/assets/images/pic.png")
    svg = get(client, "/assets/images/pic.svg")

    assert png.status_code == 200
    assert png.headers["content-type"] == "image/png"
    assert png.content == PNG_BYTES
    assert svg.status_code == 200
    assert svg.headers["content-type"].startswith("image/svg+xml")
    assert png.headers["x-content-type-options"] == "nosniff"


@pytest.mark.parametrize(
    "url",
    [
        "/assets/README.md",
        "/assets/docs/diagram.dot",
        "/assets/unsupported.bin",
        "/assets/.hidden.md",
        "/assets/missing.png",
    ],
)
def test_asset_route_rejects_disallowed_files(client: TestClient, url: str) -> None:
    assert get(client, url).status_code == 404


def test_asset_route_rejects_traversal(client: TestClient) -> None:
    assert get(client, "/assets/%2E%2E/secret.png").status_code == 400


def test_asset_stream_sends_exactly_the_declared_size(docs: Path) -> None:
    """``Content-Length`` comes from ``fstat`` at open time; a file that grows
    in between must not push extra bytes into the response."""
    from markdotserver.routes import _stream_descriptor

    path = docs / "images" / "pic.png"
    descriptor = os.open(path, os.O_RDONLY)
    declared = os.fstat(descriptor).st_size
    with open(path, "ab") as stream:
        stream.write(b"late bytes")

    body = b"".join(_stream_descriptor(descriptor, declared))

    assert len(body) == declared
    assert body == PNG_BYTES


def test_asset_stream_stops_early_when_the_file_shrinks(docs: Path) -> None:
    from markdotserver.routes import _stream_descriptor

    path = docs / "images" / "pic.png"
    descriptor = os.open(path, os.O_RDONLY)
    declared = os.fstat(descriptor).st_size
    os.truncate(path, 4)

    body = b"".join(_stream_descriptor(descriptor, declared))

    # Short rather than blocking; the client sees a truncated body and the
    # mismatch against Content-Length, not a stalled connection.
    assert body == PNG_BYTES[:4]


def test_content_changes_without_restart(client: TestClient, docs: Path) -> None:
    first = get(client, "/view/notes.txt")
    assert "plain" in first.text

    (docs / "notes.txt").write_text("updated content", encoding="utf-8")

    second = get(client, "/view/notes.txt")
    assert "updated content" in second.text
    assert "plain" not in second.text


def test_markdown_view_renders_embedded_graphviz(
    client: TestClient, app: FastAPI
) -> None:
    response = get(client, "/api/render/docs/guide.md")

    assert response.status_code == 200
    encoded = base64.b64encode(SVG_BYTES).decode("ascii")
    assert f"data:image/svg+xml;base64,{encoded}" in response.text
    assert any("digraph G" in source for source in app.state.fake_graphviz.sources)


def test_full_page_has_interface_chrome(client: TestClient) -> None:
    response = get(client, "/view/docs/guide.md")

    assert response.status_code == 200
    assert 'role="tablist"' in response.text
    assert 'data-tab="files"' in response.text
    assert 'data-tab="headings"' in response.text
    assert 'id="panel-files"' in response.text
    assert 'id="panel-headings"' in response.text
    assert 'id="sidebar-resizer"' in response.text
    assert 'id="theme-toggle"' in response.text
    assert 'id="sidebar-toggle"' in response.text
    assert 'id="tree-refresh"' not in response.text
    assert 'href="/reload/docs/guide.md"' in response.text
    assert ">Reload</a>" in response.text
    assert 'data-get="/api/tree/html"' not in response.text


def test_markdown_source_toggle_uses_fragment_navigation(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    assert 'data-get="/view/README.md?mode=source"' in response.text
    assert 'data-target="#content"' in response.text
    assert 'data-push-url="true"' in response.text


def test_markdown_page_has_no_diagram_controls(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    assert 'data-diagram="zoom-in"' not in response.text


def test_graphviz_page_has_diagram_viewport_and_controls(client: TestClient) -> None:
    response = get(client, "/view/docs/diagram.dot")

    assert response.status_code == 200
    assert 'id="diagram-viewport"' in response.text
    assert 'id="diagram-image"' in response.text
    assert 'data-diagram="zoom-in"' in response.text
    assert 'data-diagram="zoom-out"' in response.text
    assert 'data-diagram="fit-page"' in response.text
    assert 'data-diagram="fit-width"' in response.text
    assert 'data-diagram="fit-height"' in response.text
    assert 'data-diagram="reset"' not in response.text
    assert "/api/svg/docs/diagram.dot?download=1" in response.text


def test_tree_has_persistence_and_kind_markers(client: TestClient) -> None:
    response = get(client, "/api/tree/html?path=docs/guide.md")

    assert 'data-dir="docs"' in response.text
    assert "tree-marker-markdown" in response.text
    assert "tree-marker-directory" in response.text


def test_headings_empty_state_for_non_markdown(client: TestClient) -> None:
    response = get(client, "/view/notes.txt")

    assert "Headings are available for Markdown documents." in response.text


def test_unexpected_exception_returns_500_page(docs: Path) -> None:
    app = create_app(AppConfig(root=docs), graphviz=FakeGraphviz())
    with TestClient(app, raise_server_exceptions=False) as client:
        response = get(client, "/api/svg/docs/explode.dot")

    assert response.status_code == 500
    assert "unexpected server error" in response.text
    assert "unexpected renderer failure" not in response.text
    assert response.headers["cache-control"] == "no-store"


def test_svg_source_mode_is_escaped(client: TestClient) -> None:
    page = get(client, "/view/images/pic.svg")
    source = get(client, "/view/images/pic.svg?mode=source")

    assert page.status_code == 200
    assert "?mode=source" in page.text
    assert source.status_code == 200
    assert '<pre class="source"' in source.text
    assert "&lt;svg" in source.text
    assert "<svg" not in source.text


@pytest.mark.parametrize(
    "url",
    [
        "/view/bad%00name.md",
        "/view/%2Fetc%2Fpasswd",
        "/view/C%3A%2FWindows%2Fwin.ini",
    ],
)
def test_malformed_route_paths_are_rejected(client: TestClient, url: str) -> None:
    response = get(client, url)

    assert response.status_code == 400
    assert 'class="error-panel"' in response.text


@pytest.mark.skipif(os.sep == "\\", reason="backslashes separate components on Windows")
def test_backslash_filename_is_reachable_through_a_route(tmp_path: Path) -> None:
    """The tree must not advertise a file that the router then refuses."""
    (tmp_path / "README.md").write_text("# home", encoding="utf-8")
    (tmp_path / "back\\slash.md").write_text("# backslash", encoding="utf-8")
    with TestClient(create_app(AppConfig(root=tmp_path))) as other:
        listing = other.get("/api/tree").json()["tree"]
        response = other.get("/view/back%5Cslash.md")

    assert "back\\slash.md" in [entry["name"] for entry in listing]
    assert response.status_code == 200
    assert "<h1" in response.text


def test_unsafe_markdown_is_sanitised_by_route(tmp_path: Path) -> None:
    (tmp_path / "unsafe.md").write_text(
        "# Safe\n\n<script>alert(1)</script>\n\n[bad](javascript:alert(1))\n",
        encoding="utf-8",
    )
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        response = get(client, "/view/unsafe.md")

    assert response.status_code == 200
    article = response.text.split('<article class="markdown">', 1)[1].split(
        "</article>", 1
    )[0]
    assert "<script>" not in article
    assert "&lt;script&gt;" in article
    assert "<a" not in article
    assert 'href="javascript:' not in article


def test_serving_does_not_modify_documentation_root(
    client: TestClient, docs: Path
) -> None:
    def snapshot() -> list[tuple[str, bool, int, int]]:
        return sorted(
            (
                path.relative_to(docs).as_posix(),
                path.is_dir(),
                path.stat().st_mtime_ns,
                path.stat().st_size,
            )
            for path in docs.rglob("*")
        )

    before = snapshot()
    for url in (
        "/",
        "/view/README.md",
        "/view/docs/guide.md?mode=source",
        "/view/docs/diagram.dot",
        "/view/images/pic.png",
        "/api/tree",
        "/api/headings/README.md",
        "/api/svg/docs/diagram.dot?download=1",
        "/assets/images/pic.png",
        "/assets/images/pic.svg",
    ):
        response = get(client, url)
        assert response.status_code < 500
    after = snapshot()

    assert after == before


def test_home_honours_fragment_requests(tmp_path: Path) -> None:
    """A full document injected into #content would duplicate every element id."""
    (tmp_path / "notes.txt").write_text("notes", encoding="utf-8")
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        response = get(client, "/", headers={"X-Fragment": "true"})

    assert response.status_code == 200
    assert "<!doctype html>" not in response.text.lower()
    assert "No default document" in response.text
    assert response.text.count('data-swap-oob="true"') == 2
    assert response.text.count('id="toolbar"') == 1


def test_page_carries_the_security_headers(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    policy = response.headers["content-security-policy"]
    assert policy.startswith("default-src 'self'")
    assert "script-src 'self'" in policy
    assert "'unsafe-inline'" not in policy
    assert "frame-ancestors 'none'" in policy
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"
    assert response.headers["x-content-type-options"] == "nosniff"


def test_fragment_and_error_responses_carry_the_security_headers(
    client: TestClient,
) -> None:
    fragment = get(client, "/view/README.md", headers={"X-Fragment": "true"})
    error = get(client, "/view/missing.md")

    for response in (fragment, error):
        assert "content-security-policy" in response.headers
        assert response.headers["x-content-type-options"] == "nosniff"


def test_health_and_json_routes_are_not_left_bare(client: TestClient) -> None:
    for url in ("/health", "/api/tree", "/api/headings/README.md"):
        response = get(client, url)

        assert response.status_code == 200, url
        assert response.headers["x-content-type-options"] == "nosniff", url
        assert response.headers["cache-control"] == "no-store", url


def test_pygments_stylesheet_is_a_separate_cacheable_asset(
    client: TestClient,
) -> None:
    response = get(client, "/pygments.css")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/css")
    assert response.headers["cache-control"].startswith("public")
    assert ".highlight" in response.text
    assert '[data-theme="dark"] .highlight' in response.text


def test_page_does_not_inline_the_highlighting_stylesheet(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    assert "<style" not in response.text
    assert '<link rel="stylesheet" href="/pygments.css">' in response.text


def test_graphviz_page_and_image_agree_on_the_size_limit(tmp_path: Path) -> None:
    """A file between the two limits used to render a page but fail its image."""
    (tmp_path / "README.md").write_text("# h", encoding="utf-8")
    (tmp_path / "big.dot").write_text("digraph G { a -> b }" * 40, encoding="utf-8")
    config = AppConfig(
        root=tmp_path, max_graphviz_source_bytes=100, max_text_file_bytes=100_000
    )
    with TestClient(create_app(config, graphviz=FakeGraphviz())) as client:
        page = get(client, "/view/big.dot")
        image = get(client, "/api/svg/big.dot")

    assert image.status_code == 413
    assert page.status_code == 413


def test_lossy_decode_is_reported_to_the_reader(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# h", encoding="utf-8")
    (tmp_path / "latin.txt").write_bytes(b"caf\xe9 plain")
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        lossy = get(client, "/view/latin.txt")
        clean = get(client, "/view/README.md")

    assert 'class="decode-warning"' in lossy.text
    assert 'class="decode-warning"' not in clean.text


def test_error_pages_always_have_a_body(client: TestClient) -> None:
    """An error handler that fails itself used to emit an empty 500."""
    for url in (
        "/view/missing.md",
        "/view/unsupported.bin",
        "/view/bad%00name.md",
        "/api/svg/README.md",
        "/assets/notes.txt",
        "/no-such-route",
    ):
        response = get(client, url)

        assert response.status_code >= 400, url
        assert response.text.strip(), f"{url} returned an empty body"
        assert response.headers.get("content-type", "").startswith("text/html"), url


def test_tree_refresh_bypasses_the_cache(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# h", encoding="utf-8")
    config = AppConfig(root=tmp_path, tree_cache_ttl=3600.0)
    with TestClient(create_app(config, graphviz=FakeGraphviz())) as client:
        assert "later.md" not in get(client, "/api/tree").text
        (tmp_path / "later.md").write_text("# later", encoding="utf-8")

        cached = get(client, "/api/tree").text
        refreshed = get(client, "/api/tree/html").text

    assert "later.md" not in cached, "the TTL cache should still be serving"
    assert "later.md" in refreshed, "the forced rescan must see the new file"


def test_reload_invalidates_the_tree_cache(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# h", encoding="utf-8")
    config = AppConfig(root=tmp_path, tree_cache_ttl=3600.0)
    with TestClient(create_app(config, graphviz=FakeGraphviz())) as client:
        assert "later.md" not in get(client, "/api/tree").text
        (tmp_path / "later.md").write_text("# later", encoding="utf-8")

        response = get(client, "/reload/README.md")
        assert response.status_code == 303
        page = get(client, response.headers["location"])

    assert "later.md" in page.text, "Reload must rescan the tree"


def test_directory_index_is_reachable_from_a_markdown_link(
    client: TestClient, app: FastAPI
) -> None:
    (app.state.config.root / "docs" / "sub").mkdir()
    (app.state.config.root / "docs" / "sub" / "inner.md").write_text(
        "# inner", encoding="utf-8"
    )
    app.state.filesystem.invalidate_tree_cache()

    response = get(client, "/view/docs/sub")

    assert response.status_code == 200
    assert 'href="/view/docs/sub/inner.md"' in response.text


def test_headings_endpoint_skips_embedded_graphviz(
    client: TestClient, app: FastAPI
) -> None:
    before = len(app.state.fake_graphviz.sources)

    response = get(client, "/api/headings/docs/guide.md")

    assert response.status_code == 200
    assert [heading["text"] for heading in response.json()["headings"]] == ["Guide"]
    assert len(app.state.fake_graphviz.sources) == before


def test_asset_route_serves_a_file_response_without_a_second_resolve(
    client: TestClient,
) -> None:
    response = get(client, "/assets/images/pic.png")

    assert response.status_code == 200
    assert response.headers["content-type"] == "image/png"
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["x-frame-options"] == "DENY"


def test_svg_asset_keeps_its_sandbox_policy(client: TestClient) -> None:
    response = get(client, "/assets/images/pic.svg")

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/svg+xml")
    assert response.headers["x-content-type-options"] == "nosniff"
    assert response.headers["cache-control"] == "no-cache"
    policy = response.headers["content-security-policy"]
    assert "default-src 'none'" in policy
    assert "sandbox" in policy
    assert "frame-ancestors 'none'" in policy
    assert response.headers["x-frame-options"] == "DENY"
    assert response.headers["referrer-policy"] == "no-referrer"


@pytest.mark.parametrize(
    "url",
    [
        "/",
        "/view/README.md",
        "/api/tree",
        "/api/tree/html",
        "/api/headings/README.md",
        "/api/render/README.md",
        "/api/svg/docs/diagram.dot",
        "/api/source/README.md",
        "/assets/images/pic.png",
        "/pygments.css",
        "/health",
    ],
)
def test_head_is_accepted_without_a_body(client: TestClient, url: str) -> None:
    """Health probes and link checkers use HEAD; FastAPI does not add it to GET."""
    response = client.head(url)

    assert response.status_code != 405, url
    assert response.content == b"", url
    assert response.headers["content-type"], url


def test_head_view_does_not_render_markdown(
    client: TestClient, app: FastAPI, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls = 0
    original = app.state.markdown_renderer.render

    def counting_render(*args: Any, **kwargs: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(*args, **kwargs)

    monkeypatch.setattr(app.state.markdown_renderer, "render", counting_render)

    response = client.head("/view/docs/guide.md")

    assert response.status_code == 200
    assert response.content == b""
    assert calls == 0


def test_head_graphviz_view_does_not_probe_the_renderer(
    client: TestClient, app: FastAPI
) -> None:
    response = client.head("/view/docs/diagram.dot")

    assert response.status_code == 200
    assert response.content == b""
    assert app.state.fake_graphviz.sources == []


def test_head_asset_reports_length_without_a_body(client: TestClient) -> None:
    response = client.head("/assets/images/pic.png")

    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["content-length"] == str(len(PNG_BYTES))
    assert response.headers["content-type"] == "image/png"


def test_svg_route_offers_an_etag_and_honours_if_none_match(
    client: TestClient, app: FastAPI
) -> None:
    first = get(client, "/api/svg/docs/diagram.dot")

    assert first.status_code == 200
    etag = first.headers["etag"]
    assert etag.startswith('"') and etag.endswith('"')
    renders_after_first = len(app.state.fake_graphviz.sources)

    second = get(client, "/api/svg/docs/diagram.dot", headers={"If-None-Match": etag})

    assert second.status_code == 304
    assert second.content == b""
    assert second.headers["etag"] == etag
    assert len(app.state.fake_graphviz.sources) == renders_after_first


def test_svg_route_if_none_match_accepts_rfc_9110_forms(
    client: TestClient, app: FastAPI
) -> None:
    """Weak validators, validator lists, ``*`` and whitespace all count as hits."""
    first = get(client, "/api/svg/docs/diagram.dot")
    etag = first.headers["etag"]
    renders_after_first = len(app.state.fake_graphviz.sources)

    for header in (f"W/{etag}", f'"stale", {etag}', "*", f"  {etag}  "):
        response = get(
            client, "/api/svg/docs/diagram.dot", headers={"If-None-Match": header}
        )

        assert response.status_code == 304, header
        assert response.content == b"", header
        assert len(app.state.fake_graphviz.sources) == renders_after_first, header


def test_svg_route_if_none_match_mismatch_rerenders(
    client: TestClient, app: FastAPI
) -> None:
    first = get(client, "/api/svg/docs/diagram.dot")
    assert first.status_code == 200
    renders_after_first = len(app.state.fake_graphviz.sources)

    for header in ('"stale"', 'W/"stale"'):
        response = get(
            client, "/api/svg/docs/diagram.dot", headers={"If-None-Match": header}
        )

        assert response.status_code == 200, header

    assert len(app.state.fake_graphviz.sources) > renders_after_first


def test_svg_route_head_skips_the_render(client: TestClient, app: FastAPI) -> None:
    response = client.head("/api/svg/docs/diagram.dot")

    assert response.status_code == 200
    assert response.content == b""
    assert response.headers["etag"]
    assert app.state.fake_graphviz.sources == []


def test_svg_route_head_omits_the_empty_content_length(
    client: TestClient, app: FastAPI
) -> None:
    """Starlette stamps an empty-body 200 with ``Content-Length: 0``; HEAD
    must not describe the entity as zero bytes when GET would return SVG."""
    response = client.head("/api/svg/docs/diagram.dot")

    assert response.status_code == 200
    assert "content-length" not in response.headers
    assert response.headers["content-type"] == "image/svg+xml"
    assert app.state.fake_graphviz.sources == []


def test_favicon_is_a_quiet_204(client: TestClient) -> None:
    response = get(client, "/favicon.ico")

    assert response.status_code == 204
    assert response.content == b""
    assert response.headers["x-content-type-options"] == "nosniff"


def test_dynamic_responses_vary_on_the_fragment_header(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    assert "x-fragment" in response.headers["vary"].lower()


def test_page_carries_a_restrictive_permissions_policy(client: TestClient) -> None:
    response = get(client, "/view/README.md")

    policy = response.headers["permissions-policy"]
    assert "camera=()" in policy
    assert "interest-cohort=()" in policy


def test_deep_tree_renders_a_styled_page_instead_of_a_blank_500(
    tmp_path: Path,
) -> None:
    """Unbounded tree recursion used to surface as an empty 500 with no body."""
    (tmp_path / "README.md").write_text("# Home\n", encoding="utf-8")
    current = tmp_path
    for index in range(60):
        current = current / f"level-{index}"
        current.mkdir()
    (current / "deep.md").write_text("# Deep\n", encoding="utf-8")

    config = AppConfig(root=tmp_path, max_tree_depth=8)
    with TestClient(create_app(config), raise_server_exceptions=False) as client:
        page = client.get("/view/README.md")
        tree_html = client.get("/api/tree/html")
        tree_json = client.get("/api/tree")

    assert page.status_code == 200
    assert page.headers["content-type"].startswith("text/html")
    assert page.text.strip()
    assert "Deeper levels are not listed" in page.text
    assert "level-8" in page.text
    assert "level-9" not in page.text

    assert tree_html.status_code == 200
    assert "Deeper levels are not listed" in tree_html.text

    assert tree_json.status_code == 200
    names = {entry["name"] for entry in tree_json.json()["tree"]}
    assert "level-0" in names
