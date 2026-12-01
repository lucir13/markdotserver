# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for validated startup configuration."""

from __future__ import annotations

import math
import os
from dataclasses import FrozenInstanceError
from pathlib import Path

import pytest

from markdotserver.config import AppConfig, ConfigError


def test_defaults(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path)

    assert config.root == tmp_path.resolve()
    assert config.host == "127.0.0.1"
    assert config.port == 8000
    assert config.graphviz_engine == "dot"
    assert config.graphviz_timeout == 10.0
    assert config.max_graphviz_source_bytes == 2_000_000
    assert config.max_graphviz_output_bytes == 32_000_000
    assert config.max_text_file_bytes == 5_000_000


def test_root_is_expanded_and_resolved(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    docs = tmp_path / "docs"
    docs.mkdir()
    monkeypatch.chdir(tmp_path)

    config = AppConfig(root=Path("docs"))

    assert config.root == docs.resolve()
    assert config.root.is_absolute()


def test_missing_root(tmp_path: Path) -> None:
    with pytest.raises(ConfigError, match="does not exist"):
        AppConfig(root=tmp_path / "missing")


def test_file_as_root(tmp_path: Path) -> None:
    file = tmp_path / "file.md"
    file.write_text("# not a directory", encoding="utf-8")

    with pytest.raises(ConfigError, match="not a directory"):
        AppConfig(root=file)


def test_unreadable_root(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("permission checks are bypassed for the superuser")

    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o000)
    try:
        with pytest.raises(ConfigError, match="not readable"):
            AppConfig(root=locked)
    finally:
        locked.chmod(0o755)


def test_config_is_frozen(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path)

    with pytest.raises(FrozenInstanceError):
        config.port = 9000  # type: ignore[misc]


def test_timeout_is_stored_as_float(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path, graphviz_timeout=3)

    assert config.graphviz_timeout == 3.0
    assert isinstance(config.graphviz_timeout, float)


@pytest.mark.parametrize("port", [0, -1, 65536, "8000", None, True])
def test_invalid_port(tmp_path: Path, port: object) -> None:
    with pytest.raises(ConfigError, match="port"):
        AppConfig(root=tmp_path, port=port)  # type: ignore[arg-type]


@pytest.mark.parametrize("host", ["", "   ", None])
def test_invalid_host(tmp_path: Path, host: object) -> None:
    with pytest.raises(ConfigError, match="host"):
        AppConfig(root=tmp_path, host=host)  # type: ignore[arg-type]


@pytest.mark.parametrize("engine", ["", "  ", None])
def test_invalid_engine(tmp_path: Path, engine: object) -> None:
    with pytest.raises(ConfigError, match="engine"):
        AppConfig(root=tmp_path, graphviz_engine=engine)  # type: ignore[arg-type]


@pytest.mark.parametrize("timeout", [0, -1.0, math.inf, math.nan, "10", None, True])
def test_invalid_timeout(tmp_path: Path, timeout: object) -> None:
    with pytest.raises(ConfigError, match="timeout"):
        AppConfig(root=tmp_path, graphviz_timeout=timeout)  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "field_name", ["max_graphviz_source_bytes", "max_text_file_bytes"]
)
@pytest.mark.parametrize("value", [0, -1, 1.5, None, True])
def test_invalid_limits(tmp_path: Path, field_name: str, value: object) -> None:
    with pytest.raises(ConfigError, match=field_name):
        AppConfig(root=tmp_path, **{field_name: value})  # type: ignore[arg-type]


def test_new_defaults(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path)

    assert config.max_tree_depth == 32
    assert config.tree_cache_ttl == 2.0
    assert config.max_embedded_diagrams == 32
    assert config.render_deadline == 30.0
    assert config.render_workers == 4
    assert config.svg_cache_entries == 32


@pytest.mark.parametrize(
    "field_name",
    [
        "max_graphviz_source_bytes",
        "max_graphviz_output_bytes",
        "max_text_file_bytes",
        "max_tree_depth",
        "max_embedded_diagrams",
        "render_workers",
        "svg_cache_entries",
    ],
)
@pytest.mark.parametrize("value", [0, -1, 1.5, None, True])
def test_invalid_integers(tmp_path: Path, field_name: str, value: object) -> None:
    with pytest.raises(ConfigError, match=field_name):
        AppConfig(root=tmp_path, **{field_name: value})  # type: ignore[arg-type]


@pytest.mark.parametrize(
    "field_name", ["graphviz_timeout", "tree_cache_ttl", "render_deadline"]
)
@pytest.mark.parametrize("value", [0, -1.0, math.inf, math.nan, "10", None, True])
def test_invalid_durations(tmp_path: Path, field_name: str, value: object) -> None:
    with pytest.raises(ConfigError, match=field_name):
        AppConfig(root=tmp_path, **{field_name: value})  # type: ignore[arg-type]


@pytest.mark.parametrize("field_name", ["tree_cache_ttl", "render_deadline"])
def test_durations_are_stored_as_floats(tmp_path: Path, field_name: str) -> None:
    config = AppConfig(root=tmp_path, **{field_name: 3})  # type: ignore[arg-type]

    assert getattr(config, field_name) == 3.0
    assert isinstance(getattr(config, field_name), float)
