# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Smoke tests for the package scaffold."""

from __future__ import annotations

from importlib.metadata import version

from markdotserver import __version__
from markdotserver.__main__ import build_parser


def test_version_is_declared() -> None:
    assert __version__ == version("markdotserver")


def test_parser_exposes_required_options() -> None:
    parser = build_parser()
    option_destinations = {action.dest for action in parser._actions}
    assert {"root", "host", "port", "graphviz_timeout"} <= option_destinations
