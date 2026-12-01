# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Command-line entry point for ``python -m markdotserver``."""

from __future__ import annotations

import argparse
import asyncio
import logging
import socket
import sys
from collections.abc import Sequence
from pathlib import Path

from markdotserver import __version__
from markdotserver.config import AppConfig, ConfigError

__all__ = ["build_parser", "main", "serve"]

_LOGGER = logging.getLogger("markdotserver")

#: Matches uvicorn's default listen backlog.
_LISTEN_BACKLOG = 2048


def build_parser() -> argparse.ArgumentParser:
    """Return the argument parser for the server command line."""
    parser = argparse.ArgumentParser(
        prog="markdotserver",
        description=(
            "Serve a directory of Markdown documents and Graphviz diagrams as a "
            "read-only documentation site."
        ),
    )
    parser.add_argument(
        "--version",
        action="version",
        version=f"%(prog)s {__version__}",
    )
    parser.add_argument(
        "--root",
        default=".",
        metavar="DIRECTORY",
        help="documentation root to serve (default: current directory)",
    )
    parser.add_argument(
        "--host",
        default="127.0.0.1",
        metavar="HOST",
        help="interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=8000,
        metavar="PORT",
        help="port to bind (default: 8000)",
    )
    parser.add_argument(
        "--graphviz-engine",
        default="dot",
        metavar="EXECUTABLE",
        help="Graphviz executable used to render diagrams (default: dot)",
    )
    parser.add_argument(
        "--graphviz-timeout",
        type=float,
        default=10.0,
        metavar="SECONDS",
        help="Graphviz render timeout in seconds (default: 10.0)",
    )
    parser.add_argument(
        "--max-graphviz-source-bytes",
        type=int,
        default=2_000_000,
        metavar="BYTES",
        help="maximum DOT source size in bytes (default: 2000000)",
    )
    parser.add_argument(
        "--max-graphviz-output-bytes",
        type=int,
        default=32_000_000,
        metavar="BYTES",
        help="maximum rendered SVG size in bytes (default: 32000000)",
    )
    parser.add_argument(
        "--max-text-file-bytes",
        type=int,
        default=5_000_000,
        metavar="BYTES",
        help="maximum text document size in bytes (default: 5000000)",
    )
    parser.add_argument(
        "--max-tree-depth",
        type=int,
        default=32,
        metavar="DEPTH",
        help="maximum directory tree depth (default: 32)",
    )
    parser.add_argument(
        "--tree-cache-ttl",
        type=float,
        default=2.0,
        metavar="SECONDS",
        help="directory tree cache lifetime in seconds (default: 2.0)",
    )
    parser.add_argument(
        "--max-embedded-diagrams",
        type=int,
        default=32,
        metavar="COUNT",
        help="maximum embedded Graphviz diagrams per document (default: 32)",
    )
    parser.add_argument(
        "--render-deadline",
        type=float,
        default=30.0,
        metavar="SECONDS",
        help="per-document rendering deadline in seconds (default: 30.0)",
    )
    parser.add_argument(
        "--render-workers",
        type=int,
        default=4,
        metavar="COUNT",
        help="size of the shared rendering worker pool (default: 4)",
    )
    parser.add_argument(
        "--svg-cache-entries",
        type=int,
        default=32,
        metavar="COUNT",
        help="number of rendered SVGs kept in memory (default: 32)",
    )
    return parser


def _configure_logging() -> None:
    """Give the ``markdotserver`` logger somewhere to go.

    uvicorn configures only its own loggers, so without this the application's
    warnings and unhandled-error traces fall back to the root ``lastResort``
    handler. Embedders that already configured logging are left alone.
    """
    if not logging.root.handlers:
        logging.basicConfig(
            level=logging.INFO,
            format="%(levelname)s %(name)s: %(message)s",
        )


def _bind_socket(config: AppConfig) -> socket.socket:
    """Bind and listen on the configured address before uvicorn starts.

    uvicorn reports a bind failure itself and exits with status 1, bypassing
    the friendly error path in :func:`main`. Binding here first means a busy
    port or an unbindable address raises ``OSError`` where the caller can turn
    it into a readable message and a documented exit status. The socket is then
    handed to uvicorn, so there is no close-then-rebind window either.
    """
    last_error: OSError | None = None
    try:
        addresses = socket.getaddrinfo(
            config.host,
            config.port,
            type=socket.SOCK_STREAM,
            flags=socket.AI_PASSIVE,
        )
    except OSError as exc:
        raise OSError(f"cannot resolve {config.host}: {exc}") from exc
    for family, socktype, protocol, _, address in addresses:
        candidate = socket.socket(family, socktype, protocol)
        try:
            candidate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
            candidate.bind(address)
            candidate.listen(_LISTEN_BACKLOG)
        except OSError as exc:
            last_error = exc
            candidate.close()
            continue
        return candidate
    assert last_error is not None  # getaddrinfo returned at least one address
    raise last_error


def _listen_url(listener: socket.socket) -> str:
    """Describe the bound address as a clickable URL."""
    host, port = listener.getsockname()[:2]
    if listener.family == socket.AF_INET6:
        host = f"[{host}]"
    return f"http://{host}:{port}/"


def serve(config: AppConfig) -> None:
    """Run the application with Uvicorn."""
    import uvicorn

    from markdotserver.app import create_app

    _configure_logging()
    listener = _bind_socket(config)
    # uvicorn logs its address only for sockets it bound itself; with a
    # pre-bound socket it assumes a process manager already did. Without this
    # line the server would start without ever printing a URL to open.
    _LOGGER.info("Serving %s on %s", config.root, _listen_url(listener))
    server = uvicorn.Server(uvicorn.Config(create_app(config)))
    try:
        asyncio.run(server.serve(sockets=[listener]))
    finally:
        listener.close()


def main(argv: Sequence[str] | None = None) -> int:
    """Parse arguments, validate configuration and run the server."""
    args = build_parser().parse_args(argv)
    try:
        config = AppConfig(
            root=Path(args.root),
            host=args.host,
            port=args.port,
            graphviz_engine=args.graphviz_engine,
            graphviz_timeout=args.graphviz_timeout,
            max_graphviz_source_bytes=args.max_graphviz_source_bytes,
            max_graphviz_output_bytes=args.max_graphviz_output_bytes,
            max_text_file_bytes=args.max_text_file_bytes,
            max_tree_depth=args.max_tree_depth,
            tree_cache_ttl=args.tree_cache_ttl,
            max_embedded_diagrams=args.max_embedded_diagrams,
            render_deadline=args.render_deadline,
            render_workers=args.render_workers,
            svg_cache_entries=args.svg_cache_entries,
        )
    except ConfigError as exc:
        print(f"markdotserver: {exc}", file=sys.stderr)
        return 2

    try:
        serve(config)
    except KeyboardInterrupt:
        return 0
    except OSError as exc:
        # A busy port or an unbindable address should not produce a traceback.
        print(
            f"markdotserver: cannot serve on {config.host}:{config.port}: {exc}",
            file=sys.stderr,
        )
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
