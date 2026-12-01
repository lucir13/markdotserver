# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for the Graphviz subprocess renderer."""

from __future__ import annotations

import math
import shutil
import subprocess
import threading
from pathlib import Path
from typing import Any

import pytest

import markdotserver.graphviz_renderer as graphviz_renderer
from markdotserver.config import AppConfig
from markdotserver.graphviz_renderer import (
    GraphvizNotFound,
    GraphvizOutputTooLarge,
    GraphvizRenderer,
    GraphvizRenderError,
    GraphvizSourceTooLarge,
    GraphvizTimeout,
)

DOT_AVAILABLE = shutil.which("dot") is not None
requires_dot = pytest.mark.skipif(
    not DOT_AVAILABLE,
    reason="the OS Graphviz 'dot' executable is not installed",
)

DIRECTED = """
digraph pipeline {
    rankdir=LR;
    start [label="Start", shape=box];
    build [label="Build", color=blue];
    test [label="Test", style=filled, fillcolor=lightblue];
    start -> build -> test;
}
"""
UNDIRECTED = "graph network { a -- b; b -- c; c -- a; }"
CYCLE = "digraph cycle { a -> b; b -> c; c -> a; }"
SELF_LOOP = 'digraph loops { node [shape=box]; retry [label="Retry"]; retry -> retry; }'
CLUSTER = """
digraph clusters {
    subgraph cluster_alpha { label="Alpha"; a -> b; }
    subgraph cluster_beta { label="Beta"; c -> d; }
    b -> c;
}
"""


def _completed(
    *,
    stdout: bytes = b"",
    stderr: bytes = b"",
    returncode: int = 0,
) -> subprocess.CompletedProcess[bytes]:
    return subprocess.CompletedProcess(
        args=["dot", "-Tsvg"],
        returncode=returncode,
        stdout=stdout,
        stderr=stderr,
    )


@requires_dot
@pytest.mark.parametrize(
    ("source", "needle"),
    [
        (DIRECTED, b"Start"),
        (UNDIRECTED, None),
        (CYCLE, None),
        (SELF_LOOP, b"Retry"),
        (CLUSTER, b"Alpha"),
    ],
    ids=["directed", "undirected", "cycle", "self-loop", "cluster"],
)
def test_renders_real_graphviz_svg(source: str, needle: bytes | None) -> None:
    svg = GraphvizRenderer().render_svg(source)

    assert isinstance(svg, bytes)
    assert b"<svg" in svg
    assert b"</svg>" in svg
    if needle is not None:
        assert needle in svg


@requires_dot
def test_render_does_not_write_files(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.chdir(tmp_path)

    GraphvizRenderer().render_svg(DIRECTED)

    assert list(tmp_path.iterdir()) == []


@requires_dot
def test_invalid_dot_syntax() -> None:
    with pytest.raises(GraphvizRenderError) as excinfo:
        GraphvizRenderer().render_svg("digraph broken { a -> }")

    assert excinfo.value.status_code == 422
    assert "Graphviz" in str(excinfo.value)


def test_missing_executable() -> None:
    renderer = GraphvizRenderer(executable="markdotserver-definitely-missing-dot")

    with pytest.raises(GraphvizNotFound) as excinfo:
        renderer.render_svg("digraph G { a }")

    assert excinfo.value.status_code == 503
    assert "not found" in str(excinfo.value)


def test_timeout(monkeypatch: pytest.MonkeyPatch) -> None:
    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        raise subprocess.TimeoutExpired(
            cmd=argv, timeout=float(kwargs.get("timeout", 1.0))
        )

    monkeypatch.setattr(graphviz_renderer.subprocess, "run", fake_run)
    renderer = GraphvizRenderer(timeout=0.5)

    with pytest.raises(GraphvizTimeout) as excinfo:
        renderer.render_svg("digraph G { a }")

    assert excinfo.value.status_code == 504
    assert "0.5" in str(excinfo.value)


def test_oversized_source_is_rejected_before_subprocess(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls: list[object] = []
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: calls.append(args),
    )
    renderer = GraphvizRenderer(max_source_bytes=8)

    with pytest.raises(GraphvizSourceTooLarge) as excinfo:
        renderer.render_svg("digraph G { a -> b }")

    assert excinfo.value.status_code == 413
    assert calls == []


def test_oversized_output_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    """A small source can still expand into an enormous SVG."""
    big_svg = (
        b'<svg xmlns="http://www.w3.org/2000/svg">'
        + b"<g><!--"
        + b"x" * 1_000
        + b"--></g>" * 20
        + b"</svg>"
    )
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: _completed(stdout=big_svg),
    )
    renderer = GraphvizRenderer(max_output_bytes=1024)

    with pytest.raises(GraphvizOutputTooLarge) as excinfo:
        renderer.render_svg("digraph G { a }")

    assert excinfo.value.status_code == 413
    assert "limit" in str(excinfo.value)


def test_output_limit_is_checked_before_validation(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: _completed(stdout=b"not svg but too big anyway"),
    )

    with pytest.raises(GraphvizOutputTooLarge):
        GraphvizRenderer(max_output_bytes=8).render_svg("digraph G { a }")


def test_cache_key_is_stable_and_content_addressed() -> None:
    renderer = GraphvizRenderer()

    first = renderer.cache_key("digraph G { a }")
    second = renderer.cache_key("digraph G { a }")
    other = renderer.cache_key("digraph G { b }")

    assert first == second
    assert first != other
    assert len(first) == 64


def test_cache_key_matches_the_render_cache_entry(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The ETag digest must identify the memoised render it stands in for."""
    import hashlib

    calls = _count_runs(monkeypatch)
    renderer = GraphvizRenderer()
    renderer.render_svg("digraph G { a }")

    digest = hashlib.sha256(b"digraph G { a }").hexdigest()

    assert renderer.cache_key("digraph G { a }") == digest
    assert len(calls) == 1


def test_non_utf8_source_is_rejected(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: pytest.fail("subprocess must not run"),
    )

    with pytest.raises(GraphvizRenderError, match="UTF-8"):
        GraphvizRenderer().render_svg("\ud800")


def test_nonzero_exit_includes_diagnostic(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: _completed(
            stderr=b"syntax error near line 1", returncode=1
        ),
    )

    with pytest.raises(
        GraphvizRenderError, match="syntax error near line 1"
    ) as excinfo:
        GraphvizRenderer().render_svg("bad")

    assert excinfo.value.status_code == 422


@pytest.mark.parametrize(
    "stdout",
    [b"", b"not svg at all", b'{"error": true}'],
    ids=["empty", "text", "json"],
)
def test_malformed_output_is_rejected(
    monkeypatch: pytest.MonkeyPatch, stdout: bytes
) -> None:
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: _completed(stdout=stdout),
    )

    with pytest.raises(GraphvizRenderError):
        GraphvizRenderer().render_svg("digraph G { a }")


def test_long_stderr_is_truncated(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        graphviz_renderer.subprocess,
        "run",
        lambda *args, **kwargs: _completed(stderr=b"x" * 10_000, returncode=1),
    )

    with pytest.raises(GraphvizRenderError) as excinfo:
        GraphvizRenderer().render_svg("bad")

    message = str(excinfo.value)
    assert len(message) < 2_100
    assert message.endswith("…")


def test_subprocess_invocation_is_shell_free(monkeypatch: pytest.MonkeyPatch) -> None:
    captured: dict[str, object] = {}
    stub = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'

    def fake_run(
        argv: list[str], **kwargs: object
    ) -> subprocess.CompletedProcess[bytes]:
        captured["argv"] = argv
        captured.update(kwargs)
        return _completed(stdout=stub)

    monkeypatch.setattr(graphviz_renderer.subprocess, "run", fake_run)
    renderer = GraphvizRenderer(executable="dot", timeout=3.5)

    svg = renderer.render_svg("digraph G { a }")

    assert svg == stub
    assert captured["argv"] == ["dot", "-Tsvg"]
    assert captured["input"] == b"digraph G { a }"
    assert captured["timeout"] == 3.5
    assert captured["capture_output"] is True
    assert captured["check"] is False
    assert "shell" not in captured


def test_from_config(tmp_path: Path) -> None:
    config = AppConfig(
        root=tmp_path,
        graphviz_engine="neato",
        graphviz_timeout=4.5,
        max_graphviz_source_bytes=1234,
        max_graphviz_output_bytes=5_678,
    )

    renderer = GraphvizRenderer.from_config(config)

    assert renderer.executable == "neato"
    assert renderer.timeout == 4.5
    assert renderer.max_source_bytes == 1234
    assert renderer.max_output_bytes == 5_678


@pytest.mark.parametrize(
    "kwargs",
    [
        {"executable": ""},
        {"executable": "   "},
        {"timeout": 0},
        {"timeout": -1},
        {"timeout": math.inf},
        {"timeout": math.nan},
        {"timeout": True},
        {"max_source_bytes": 0},
        {"max_source_bytes": -1},
        {"max_source_bytes": 1.5},
        {"max_source_bytes": True},
        {"max_output_bytes": 0},
        {"max_output_bytes": -1},
        {"max_output_bytes": 1.5},
        {"max_output_bytes": True},
    ],
)
def test_rejects_invalid_options(kwargs: dict[str, object]) -> None:
    with pytest.raises(ValueError):
        GraphvizRenderer(**kwargs)  # type: ignore[arg-type]


VALID_SVG = b'<svg xmlns="http://www.w3.org/2000/svg"><g id="graph0"/></svg>'


def _count_runs(
    monkeypatch: pytest.MonkeyPatch, stdout: bytes = VALID_SVG
) -> list[list[str]]:
    """Patch subprocess.run and return the list of argv it was called with."""
    calls: list[list[str]] = []

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        calls.append(argv)
        return _completed(stdout=stdout)

    monkeypatch.setattr(graphviz_renderer.subprocess, "run", fake_run)
    return calls


def test_identical_source_is_rendered_once(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """A diagram page probes the source and then serves the image."""
    calls = _count_runs(monkeypatch)
    renderer = GraphvizRenderer()

    first = renderer.render_svg("digraph G { a }")
    second = renderer.render_svg("digraph G { a }")

    assert first == VALID_SVG
    assert second == VALID_SVG
    assert len(calls) == 1


def test_different_sources_are_rendered_separately(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _count_runs(monkeypatch)
    renderer = GraphvizRenderer()

    renderer.render_svg("digraph G { a }")
    renderer.render_svg("digraph G { b }")

    assert len(calls) == 2


def test_failures_are_not_cached(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _count_runs(monkeypatch, stdout=b"not svg")
    renderer = GraphvizRenderer()

    for _ in range(2):
        with pytest.raises(GraphvizRenderError):
            renderer.render_svg("digraph G { a }")

    assert len(calls) == 2


def test_cache_is_bounded_and_can_be_cleared(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    calls = _count_runs(monkeypatch)
    renderer = GraphvizRenderer(cache_entries=2)

    for index in range(4):
        renderer.render_svg(f"digraph G {{ n{index} }}")
    assert len(calls) == 4
    assert len(renderer._cache) == 2

    renderer.render_svg("digraph G { n3 }")
    assert len(calls) == 4, "the newest entry should still be cached"

    renderer.clear_cache()
    renderer.render_svg("digraph G { n3 }")
    assert len(calls) == 5


def test_cache_can_be_disabled(monkeypatch: pytest.MonkeyPatch) -> None:
    calls = _count_runs(monkeypatch)
    renderer = GraphvizRenderer(cache_entries=0)

    renderer.render_svg("digraph G { a }")
    renderer.render_svg("digraph G { a }")

    assert len(calls) == 2


def test_concurrent_duplicate_renders_do_not_double_count_cache_bytes(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Several threads can miss the cache for the same source and each put
    the same digest. Counting a replaced entry twice inflates the byte budget
    and makes the LRU evict real entries far below its limits."""
    renderer = GraphvizRenderer()
    barrier = threading.Barrier(4)

    def fake_run(argv: list[str], **kwargs: Any) -> subprocess.CompletedProcess[bytes]:
        # Hold every caller here so all four puts race for one entry.
        barrier.wait(timeout=5)
        return _completed(stdout=VALID_SVG)

    monkeypatch.setattr(graphviz_renderer.subprocess, "run", fake_run)

    workers = [
        threading.Thread(target=renderer.render_svg, args=("digraph G { a }",))
        for _ in range(4)
    ]
    for worker in workers:
        worker.start()
    for worker in workers:
        worker.join(timeout=10)
    assert all(not worker.is_alive() for worker in workers)

    assert len(renderer._cache) == 1
    assert renderer._cache_bytes == sum(len(p) for p in renderer._cache.values())
    assert renderer._cache_bytes == len(VALID_SVG)


@pytest.mark.parametrize(
    ("stdout", "needle"),
    [
        (b"<svg></svg>", "not SVG"),
        (b"<html><body>nope</body></html>", "not SVG"),
        (b'<svg xmlns="http://www.w3.org/2000/svg"><unclosed>', "well-formed XML"),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "script element",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><g onload="alert(1)"/></svg>',
            "event handler attribute",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"'
            b' xmlns:xlink="http://www.w3.org/1999/xlink">'
            b'<a xlink:href="javascript:alert(1)"><text>x</text></a></svg>',
            "unsafe hyperlink",
        ),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg">'
            b'<a href="JaVaScRiPt:alert(1)"><text>x</text></a></svg>',
            "unsafe hyperlink",
        ),
    ],
    ids=[
        "missing-namespace",
        "html-document",
        "malformed-xml",
        "script-element",
        "event-handler",
        "xlink-javascript",
        "href-javascript-obfuscated",
    ],
)
def test_hostile_svg_output_is_rejected(
    monkeypatch: pytest.MonkeyPatch, stdout: bytes, needle: str
) -> None:
    _count_runs(monkeypatch, stdout=stdout)

    with pytest.raises(GraphvizRenderError, match=needle):
        GraphvizRenderer(cache_entries=0).render_svg("digraph G { a }")


@requires_dot
@pytest.mark.parametrize(
    "source",
    [
        'digraph G { a -> b [label="on load=x"]; }',
        'digraph G { a [label="<script>alert(1)</script>"]; a -> b; }',
        'digraph G { a [URL="http://example.com"]; a -> b; }',
        'digraph G { a [label="javascript: not a link"]; }',
    ],
    ids=[
        "label-looks-like-handler",
        "label-looks-like-script",
        "url-attribute",
        "label-scheme",
    ],
)
def test_legitimate_labels_do_not_trip_validation(source: str) -> None:
    """Text content is data, so a label cannot masquerade as markup."""
    svg = GraphvizRenderer(cache_entries=0).render_svg(source)

    assert svg.startswith(b"<?xml")
    assert b"<svg" in svg


def test_rejects_negative_cache_entries() -> None:
    with pytest.raises(ValueError):
        GraphvizRenderer(cache_entries=-1)


def test_from_config_wires_the_cache(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path, svg_cache_entries=7)

    assert GraphvizRenderer.from_config(config).cache_entries == 7
