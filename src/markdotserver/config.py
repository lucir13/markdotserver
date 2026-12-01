# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Validated runtime configuration for markdotserver."""

from __future__ import annotations

import math
import os
from dataclasses import dataclass
from pathlib import Path

__all__ = ["AppConfig", "ConfigError"]

_INT_FIELDS = (
    "max_graphviz_source_bytes",
    "max_graphviz_output_bytes",
    "max_text_file_bytes",
    "max_tree_depth",
    "max_embedded_diagrams",
    "render_workers",
    "svg_cache_entries",
)
_FLOAT_FIELDS = (
    "graphviz_timeout",
    "tree_cache_ttl",
    "render_deadline",
)


class ConfigError(ValueError):
    """Raised when a configuration value is missing or invalid."""


def _resolve_root(value: str | Path) -> Path:
    """Expand and strictly resolve the documentation root, then validate it."""
    raw = Path(value).expanduser()
    try:
        root = raw.resolve(strict=True)
    except FileNotFoundError as exc:
        raise ConfigError(f"documentation root does not exist: {raw}") from exc
    except OSError as exc:
        detail = exc.strerror or str(exc)
        raise ConfigError(f"cannot resolve documentation root {raw}: {detail}") from exc
    except RuntimeError as exc:
        raise ConfigError(f"cannot resolve documentation root {raw}: {exc}") from exc

    if not root.is_dir():
        raise ConfigError(f"documentation root is not a directory: {root}")
    if not os.access(root, os.R_OK | os.X_OK):
        raise ConfigError(f"documentation root is not readable: {root}")
    return root


def _check_positive_int(name: str, value: object) -> None:
    if isinstance(value, bool) or not isinstance(value, int) or value <= 0:
        raise ConfigError(f"{name} must be a positive integer: {value!r}")


def _check_positive_float(name: str, value: object) -> None:
    if (
        isinstance(value, bool)
        or not isinstance(value, (int, float))
        or not math.isfinite(value)
        or value <= 0
    ):
        raise ConfigError(f"{name} must be a positive number of seconds: {value!r}")


@dataclass(frozen=True, slots=True)
class AppConfig:
    """Immutable, validated configuration for one server process.

    The root is normalised to an absolute, resolved path during construction so
    every later containment check compares real paths.
    """

    root: Path
    host: str = "127.0.0.1"
    port: int = 8000
    graphviz_engine: str = "dot"
    graphviz_timeout: float = 10.0
    max_graphviz_source_bytes: int = 2_000_000
    max_graphviz_output_bytes: int = 32_000_000
    max_text_file_bytes: int = 5_000_000
    max_tree_depth: int = 32
    tree_cache_ttl: float = 2.0
    max_embedded_diagrams: int = 32
    render_deadline: float = 30.0
    render_workers: int = 4
    svg_cache_entries: int = 32

    def __post_init__(self) -> None:
        object.__setattr__(self, "root", _resolve_root(self.root))

        if not isinstance(self.host, str) or not self.host.strip():
            raise ConfigError("host must be a non-empty string")

        if (
            isinstance(self.port, bool)
            or not isinstance(self.port, int)
            or not 1 <= self.port <= 65535
        ):
            raise ConfigError(
                f"port must be an integer between 1 and 65535: {self.port!r}"
            )

        if (
            not isinstance(self.graphviz_engine, str)
            or not self.graphviz_engine.strip()
        ):
            raise ConfigError("graphviz engine must be a non-empty string")

        for field_name in _FLOAT_FIELDS:
            _check_positive_float(field_name, getattr(self, field_name))
            object.__setattr__(self, field_name, float(getattr(self, field_name)))

        for field_name in _INT_FIELDS:
            _check_positive_int(field_name, getattr(self, field_name))
