# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for the command-line startup path."""

from __future__ import annotations

import socket
from pathlib import Path

import pytest

import markdotserver.__main__ as cli
from markdotserver.__main__ import build_parser, main
from markdotserver.config import AppConfig


def test_parser_defaults() -> None:
    args = build_parser().parse_args([])

    assert args.root == "."
    assert args.host == "127.0.0.1"
    assert args.port == 8000
    assert args.graphviz_timeout == 10.0
    assert args.max_graphviz_source_bytes == 2_000_000
    assert args.max_graphviz_output_bytes == 32_000_000
    assert args.max_text_file_bytes == 5_000_000
    assert args.max_tree_depth == 32
    assert args.tree_cache_ttl == 2.0
    assert args.max_embedded_diagrams == 32
    assert args.render_deadline == 30.0
    assert args.render_workers == 4
    assert args.svg_cache_entries == 32


def test_missing_root_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_status = main(["--root", str(tmp_path / "missing")])
    captured = capsys.readouterr()

    assert exit_status == 2
    assert "does not exist" in captured.err
    assert captured.out == ""


def test_file_as_root_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    file = tmp_path / "file.md"
    file.write_text("# not a directory", encoding="utf-8")

    exit_status = main(["--root", str(file)])
    captured = capsys.readouterr()

    assert exit_status == 2
    assert "not a directory" in captured.err


def test_invalid_timeout_exits_two(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    exit_status = main(["--root", str(tmp_path), "--graphviz-timeout", "0"])
    captured = capsys.readouterr()

    assert exit_status == 2
    assert "timeout" in captured.err


def test_valid_root_calls_serve(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "README.md").write_text("# readme", encoding="utf-8")
    served: list[AppConfig] = []
    monkeypatch.setattr(cli, "serve", served.append)

    exit_status = main(
        [
            "--root",
            str(tmp_path),
            "--host",
            "0.0.0.0",
            "--port",
            "9000",
            "--graphviz-timeout",
            "2.5",
        ]
    )

    assert exit_status == 0
    assert len(served) == 1
    config = served[0]
    assert config.root == tmp_path.resolve()
    assert config.host == "0.0.0.0"
    assert config.port == 9000
    assert config.graphviz_timeout == 2.5


def test_parser_exposes_the_graphviz_engine() -> None:
    args = build_parser().parse_args([])

    assert args.graphviz_engine == "dot"


def test_engine_is_passed_through_to_the_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[AppConfig] = []
    monkeypatch.setattr(cli, "serve", served.append)

    exit_status = main(["--root", str(tmp_path), "--graphviz-engine", "neato"])

    assert exit_status == 0
    assert served[0].graphviz_engine == "neato"


def test_bind_failure_exits_two_with_a_message(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    def refuse(config: AppConfig) -> None:
        raise OSError(98, "Address already in use")

    monkeypatch.setattr(cli, "serve", refuse)

    exit_status = main(["--root", str(tmp_path), "--port", "9000"])
    captured = capsys.readouterr()

    assert exit_status == 2
    assert "cannot serve on 127.0.0.1:9000" in captured.err
    assert "Traceback" not in captured.err


def test_keyboard_interrupt_is_a_clean_exit(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def interrupt(config: AppConfig) -> None:
        raise KeyboardInterrupt

    monkeypatch.setattr(cli, "serve", interrupt)

    assert main(["--root", str(tmp_path)]) == 0


def test_tuning_flags_reach_the_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    served: list[AppConfig] = []
    monkeypatch.setattr(cli, "serve", served.append)

    exit_status = main(
        [
            "--root",
            str(tmp_path),
            "--max-graphviz-source-bytes",
            "1234",
            "--max-graphviz-output-bytes",
            "5678",
            "--max-text-file-bytes",
            "999",
            "--max-tree-depth",
            "8",
            "--tree-cache-ttl",
            "0.5",
            "--max-embedded-diagrams",
            "3",
            "--render-deadline",
            "5.0",
            "--render-workers",
            "2",
            "--svg-cache-entries",
            "7",
        ]
    )

    assert exit_status == 0
    config = served[0]
    assert config.max_graphviz_source_bytes == 1234
    assert config.max_graphviz_output_bytes == 5678
    assert config.max_text_file_bytes == 999
    assert config.max_tree_depth == 8
    assert config.tree_cache_ttl == 0.5
    assert config.max_embedded_diagrams == 3
    assert config.render_deadline == 5.0
    assert config.render_workers == 2
    assert config.svg_cache_entries == 7


def test_bind_socket_fails_on_a_busy_port(tmp_path: Path) -> None:
    """The pre-bind must surface the error uvicorn would otherwise swallow."""
    blocker = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        blocker.bind(("127.0.0.1", 0))
        blocker.listen(1)
        port = blocker.getsockname()[1]

        with pytest.raises(OSError):
            cli._bind_socket(AppConfig(root=tmp_path, port=port))
    finally:
        blocker.close()


def test_bind_socket_returns_a_listening_socket(tmp_path: Path) -> None:
    probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    probe.bind(("127.0.0.1", 0))
    free_port = probe.getsockname()[1]
    probe.close()

    listener = cli._bind_socket(
        AppConfig(root=tmp_path, host="127.0.0.1", port=free_port)
    )
    try:
        assert listener.getsockname()[1] == free_port
        # A listening socket stays in LISTEN; connecting to it must succeed.
        connection = socket.create_connection(listener.getsockname(), timeout=2)
        connection.close()
    finally:
        listener.close()


def test_bind_socket_reports_an_unresolvable_host(tmp_path: Path) -> None:
    config = AppConfig(root=tmp_path, host="no.such.host.invalid", port=8000)

    with pytest.raises(OSError, match="cannot resolve"):
        cli._bind_socket(config)


def _free_port(host: str, family: int) -> int:
    probe = socket.socket(family, socket.SOCK_STREAM)
    probe.bind((host, 0))
    port = int(probe.getsockname()[1])
    probe.close()
    return port


def test_listen_url_formats_ipv4(tmp_path: Path) -> None:
    port = _free_port("127.0.0.1", socket.AF_INET)
    listener = cli._bind_socket(AppConfig(root=tmp_path, host="127.0.0.1", port=port))
    try:
        assert cli._listen_url(listener) == f"http://127.0.0.1:{port}/"
    finally:
        listener.close()


def test_listen_url_brackets_ipv6(tmp_path: Path) -> None:
    try:
        port = _free_port("::1", socket.AF_INET6)
        listener = cli._bind_socket(AppConfig(root=tmp_path, host="::1", port=port))
    except OSError:
        pytest.skip("IPv6 loopback is unavailable")
    try:
        assert cli._listen_url(listener) == f"http://[::1]:{port}/"
    finally:
        listener.close()


def test_serve_logs_the_listen_address(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """uvicorn skips its address line for pre-bound sockets, so serve() must
    print one itself or the server starts without a URL to open."""
    import uvicorn

    async def fake_serve(self: object, sockets: object = None) -> None:
        return None

    monkeypatch.setattr(uvicorn.Server, "serve", fake_serve)
    port = _free_port("127.0.0.1", socket.AF_INET)
    config = AppConfig(root=tmp_path, host="127.0.0.1", port=port)

    with caplog.at_level("INFO", logger="markdotserver"):
        cli.serve(config)

    messages = [record.getMessage() for record in caplog.records]
    assert any(
        "Serving" in message and f"http://127.0.0.1:{port}/" in message
        for message in messages
    )
