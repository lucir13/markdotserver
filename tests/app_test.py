# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for the application factory."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient

from markdotserver.app import create_app
from markdotserver.config import AppConfig
from markdotserver.filesystem import Filesystem
from markdotserver.graphviz_renderer import GraphvizRenderer
from markdotserver.markdown_renderer import MarkdownRenderer


def test_create_app_exposes_health(tmp_path: Path) -> None:
    app = create_app(AppConfig(root=tmp_path))

    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_openapi_surface_is_disabled(tmp_path: Path) -> None:
    """The viewer has no schema consumers; the route map must not be served."""
    client = TestClient(create_app(AppConfig(root=tmp_path)))

    for url in ("/openapi.json", "/docs", "/redoc"):
        response = client.get(url)

        assert response.status_code == 404, url


def test_create_app_populates_state(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Home\n", encoding="utf-8")

    app = create_app(AppConfig(root=tmp_path))

    assert app.state.config.root == tmp_path.resolve()
    assert isinstance(app.state.filesystem, Filesystem)
    assert isinstance(app.state.graphviz, GraphvizRenderer)
    assert isinstance(app.state.markdown_renderer, MarkdownRenderer)
    assert app.state.templates.get_template("index.html")
    assert ".highlight" in app.state.pygments_light_css
    assert '[data-theme="dark"] .highlight' in app.state.pygments_dark_css
    assert app.state.pygments_light_css in app.state.pygments_stylesheet
    assert app.state.pygments_dark_css in app.state.pygments_stylesheet
    assert app.state.render_executor is not None


def test_static_assets_are_served(tmp_path: Path) -> None:
    app = create_app(AppConfig(root=tmp_path))
    client = TestClient(app)

    css = client.get("/static/css/app.css")
    script = client.get("/static/js/app.js")

    assert css.status_code == 200
    assert css.headers["content-type"].startswith("text/css")
    assert script.status_code == 200
    assert "javascript" in script.headers["content-type"]


def test_urlpath_filter_percent_encodes_components(tmp_path: Path) -> None:
    app = create_app(AppConfig(root=tmp_path))

    encode = app.state.templates.env.filters["urlpath"]

    assert encode("docs/my file.md") == "docs/my%20file.md"
    assert encode("héllo/wörld.md") == "h%C3%A9llo/w%C3%B6rld.md"


def test_base_template_loads_only_local_assets(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# Home\n", encoding="utf-8")
    app = create_app(AppConfig(root=tmp_path))

    with TestClient(app) as client:
        response = client.get("/view/README.md")
        theme_script = client.get("/static/js/theme.js")
        stylesheet = client.get("/pygments.css")

    assert response.status_code == 200
    sources = re.findall(r'<script[^>]+src="([^"]+)"', response.text)
    assert sources, "expected the interface scripts"
    assert all(source.startswith("/static/") for source in sources)
    assert "unpkg.com" not in response.text

    # The page must satisfy its own Content-Security-Policy, which permits
    # neither inline scripts nor inline style blocks.
    assert "<script>" not in response.text
    assert "<style" not in response.text
    links = re.findall(r'<link[^>]+href="([^"]+)"', response.text)
    assert "/static/css/app.css" in links
    assert "/pygments.css" in links

    assert theme_script.status_code == 200
    assert "markdotserver.theme" in theme_script.text

    assert stylesheet.status_code == 200
    assert stylesheet.headers["content-type"].startswith("text/css")
    assert ".highlight" in stylesheet.text
    assert '[data-theme="dark"] .highlight' in stylesheet.text
    assert stylesheet.headers["cache-control"].startswith("public")
    assert "unpkg.com" not in stylesheet.text


def test_static_mount_and_starlette_errors_get_security_headers(
    tmp_path: Path,
) -> None:
    """Routes set their own headers; the static mount and synthesised errors do not."""
    (tmp_path / "README.md").write_text("# Home\n", encoding="utf-8")
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        responses = [
            client.get("/static/js/theme.js"),
            client.get("/static/css/app.css"),
            client.get("/static/does-not-exist.js"),
        ]

    for response in responses:
        assert response.headers["x-content-type-options"] == "nosniff"
        assert response.headers["x-frame-options"] == "DENY"
        assert response.headers["referrer-policy"] == "no-referrer"
        assert response.headers["content-security-policy"].startswith(
            "default-src 'self'"
        )


def test_middleware_does_not_overwrite_a_stricter_route_policy(
    tmp_path: Path,
) -> None:
    (tmp_path / "README.md").write_text("# Home\n", encoding="utf-8")
    (tmp_path / "pic.svg").write_text(
        '<svg xmlns="http://www.w3.org/2000/svg"></svg>', encoding="utf-8"
    )
    with TestClient(create_app(AppConfig(root=tmp_path))) as client:
        response = client.get("/assets/pic.svg")

    policy = response.headers["content-security-policy"]

    assert response.status_code == 200
    assert policy.startswith("default-src 'none'")
    assert policy.count("default-src") == 1
