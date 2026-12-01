# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Render Graphviz DOT source to validated SVG with a hard timeout.

The renderer invokes the locally installed Graphviz executable directly. It never
writes intermediate files, never uses a shell, and never accepts the executable or
engine from an HTTP request.

Successful renders are memoised on a digest of the DOT source, so a diagram page
that probes the source and then serves the ``<img>`` costs one subprocess rather
than two.
"""

from __future__ import annotations

import hashlib
import math
import re
import subprocess
import threading
import xml.etree.ElementTree as ElementTree
from collections import OrderedDict

from markdotserver.config import AppConfig

__all__ = [
    "GraphvizError",
    "GraphvizNotFound",
    "GraphvizOutputTooLarge",
    "GraphvizRenderError",
    "GraphvizRenderer",
    "GraphvizSourceTooLarge",
    "GraphvizTimeout",
]

_MAX_DIAGNOSTIC_CHARS = 2_000
_SVG_NAMESPACE = "http://www.w3.org/2000/svg"
_XLINK_NAMESPACE = "http://www.w3.org/1999/xlink"
_DEFAULT_CACHE_ENTRIES = 32
_MAX_CACHE_BYTES = 64_000_000
#: A bounded DOT source can still produce an enormous SVG (many nodes, huge
#: labels), so the output is capped as well as the input. The default matches
#: the deep-validation limit below, meaning the element walk is never skipped
#: for output the server would actually accept.
_DEFAULT_MAX_OUTPUT_BYTES = 32_000_000
#: Above this size the structural checks still run but the element walk is
#: skipped, so a very large diagram cannot cost more to validate than to render.
#: Only reachable when ``max_output_bytes`` is raised above this limit.
_DEEP_VALIDATION_LIMIT = 32_000_000

_LEADING_TAG_RE = re.compile(
    rb"^\s*(?:<\?xml\b|<!DOCTYPE\b|<!--|<svg\b)", re.IGNORECASE
)
_SVG_ROOT_RE = re.compile(
    rb"""<svg\b[^>]*\bxmlns\s*=\s*(["'])http://www\.w3\.org/2000/svg\1""",
    re.IGNORECASE,
)
_JAVASCRIPT_URI_RE = re.compile(r"javascript\s*:", re.IGNORECASE)


class GraphvizError(Exception):
    """Base class for Graphviz rendering failures with an HTTP status hint."""

    status_code = 500


class GraphvizNotFound(GraphvizError):
    """The Graphviz executable is missing or cannot be executed."""

    status_code = 503


class GraphvizSourceTooLarge(GraphvizError):
    """The DOT source exceeds the configured size limit."""

    status_code = 413


class GraphvizOutputTooLarge(GraphvizError):
    """The rendered SVG exceeds the configured size limit."""

    status_code = 413


class GraphvizTimeout(GraphvizError):
    """The Graphviz process exceeded the configured timeout."""

    status_code = 504


class GraphvizRenderError(GraphvizError):
    """Graphviz failed or produced output that is not SVG."""

    status_code = 422


def _diagnostic(stderr: bytes) -> str:
    """Decode stderr safely and bound its length for display."""
    text = stderr.decode("utf-8", errors="replace").strip()
    if len(text) > _MAX_DIAGNOSTIC_CHARS:
        return text[:_MAX_DIAGNOSTIC_CHARS].rstrip() + "…"
    return text


def _local_name(tag: str) -> str:
    return tag.rpartition("}")[2]


def _walk_svg(root: ElementTree.Element) -> None:
    """Reject script elements, event handlers and ``javascript:`` references.

    Walking the parsed tree rather than scanning the bytes means ordinary node
    labels cannot trigger a false positive: text content is data, not markup.
    """
    for element in root.iter():
        if not isinstance(element.tag, str):
            continue
        if _local_name(element.tag).lower() == "script":
            raise GraphvizRenderError("Graphviz output contains a script element")
        for name, value in element.attrib.items():
            if _local_name(name).lower().startswith("on"):
                raise GraphvizRenderError(
                    "Graphviz output contains an event handler attribute"
                )
            if name in ("href", f"{{{_XLINK_NAMESPACE}}}href") and (
                _JAVASCRIPT_URI_RE.search(re.sub(r"[\x00-\x20\x7f]", "", value))
            ):
                raise GraphvizRenderError(
                    "Graphviz output contains an unsafe hyperlink"
                )


def _validate_svg(payload: bytes) -> None:
    """Check that Graphviz really produced an SVG document."""
    if not payload:
        raise GraphvizRenderError("Graphviz produced no output")
    if not _LEADING_TAG_RE.match(payload):
        raise GraphvizRenderError("Graphviz output is not SVG")
    if not _SVG_ROOT_RE.search(payload):
        raise GraphvizRenderError("Graphviz output is not SVG")
    if len(payload) > _DEEP_VALIDATION_LIMIT:
        return
    try:
        root = ElementTree.fromstring(payload)
    except ElementTree.ParseError as exc:
        raise GraphvizRenderError(
            f"Graphviz output is not well-formed XML: {exc}"
        ) from exc
    if root.tag != f"{{{_SVG_NAMESPACE}}}svg":
        raise GraphvizRenderError("Graphviz output is not an SVG document")
    _walk_svg(root)


class GraphvizRenderer:
    """Convert DOT source to SVG through the OS ``dot`` executable."""

    def __init__(
        self,
        executable: str = "dot",
        timeout: float = 10.0,
        max_source_bytes: int = 2_000_000,
        max_output_bytes: int = _DEFAULT_MAX_OUTPUT_BYTES,
        cache_entries: int = _DEFAULT_CACHE_ENTRIES,
    ) -> None:
        if not isinstance(executable, str) or not executable.strip():
            raise ValueError("executable must be a non-empty string")
        if (
            isinstance(timeout, bool)
            or not isinstance(timeout, (int, float))
            or not math.isfinite(timeout)
            or timeout <= 0
        ):
            raise ValueError(
                f"timeout must be a positive number of seconds: {timeout!r}"
            )
        if (
            isinstance(max_source_bytes, bool)
            or not isinstance(max_source_bytes, int)
            or max_source_bytes <= 0
        ):
            raise ValueError(
                f"max_source_bytes must be a positive integer: {max_source_bytes!r}"
            )
        if (
            isinstance(max_output_bytes, bool)
            or not isinstance(max_output_bytes, int)
            or max_output_bytes <= 0
        ):
            raise ValueError(
                f"max_output_bytes must be a positive integer: {max_output_bytes!r}"
            )
        if (
            isinstance(cache_entries, bool)
            or not isinstance(cache_entries, int)
            or cache_entries < 0
        ):
            raise ValueError(
                f"cache_entries must be a non-negative integer: {cache_entries!r}"
            )

        self.executable = executable
        self.timeout = float(timeout)
        self.max_source_bytes = max_source_bytes
        self.max_output_bytes = max_output_bytes
        self.cache_entries = cache_entries
        self._cache: OrderedDict[bytes, bytes] = OrderedDict()
        self._cache_lock = threading.Lock()
        self._cache_bytes = 0

    @classmethod
    def from_config(cls, config: AppConfig) -> GraphvizRenderer:
        """Build a renderer from the validated application configuration."""
        return cls(
            executable=config.graphviz_engine,
            timeout=config.graphviz_timeout,
            max_source_bytes=config.max_graphviz_source_bytes,
            max_output_bytes=config.max_graphviz_output_bytes,
            cache_entries=config.svg_cache_entries,
        )

    def clear_cache(self) -> None:
        """Forget every memoised render."""
        with self._cache_lock:
            self._cache.clear()
            self._cache_bytes = 0

    def _cache_get(self, digest: bytes) -> bytes | None:
        if not self.cache_entries:
            return None
        with self._cache_lock:
            hit = self._cache.get(digest)
            if hit is None:
                return None
            self._cache.move_to_end(digest)
            return hit

    def _cache_put(self, digest: bytes, payload: bytes) -> None:
        if not self.cache_entries or len(payload) > _MAX_CACHE_BYTES:
            return
        with self._cache_lock:
            # Concurrent duplicate renders can both miss the cache and put the
            # same digest; an overwritten entry must not be counted twice, or
            # the byte budget inflates and the LRU evicts real entries early.
            previous = self._cache.get(digest)
            if previous is not None:
                self._cache_bytes -= len(previous)
            self._cache[digest] = payload
            self._cache_bytes += len(payload)
            self._cache.move_to_end(digest)
            while self._cache and (
                len(self._cache) > self.cache_entries
                or self._cache_bytes > _MAX_CACHE_BYTES
            ):
                _, evicted = self._cache.popitem(last=False)
                self._cache_bytes -= len(evicted)

    def cache_key(self, source: str) -> str:
        """Return the stable cache digest of DOT source, as hexadecimal text.

        The ``/api/svg`` route uses this as an ETag, so a client that already
        holds the render of unchanged source can be answered ``304`` without
        spawning a subprocess.
        """
        # Sources arrive already decoded with errors="replace", so they cannot
        # contain surrogates; a strict encode cannot fail here.
        return hashlib.sha256(source.encode("utf-8")).hexdigest()

    def render_svg(self, source: str) -> bytes:
        """Render DOT source to validated SVG bytes.

        This function is synchronous and intended to run in a worker thread.
        """
        try:
            payload = source.encode("utf-8")
        except UnicodeEncodeError as exc:
            raise GraphvizRenderError("DOT source is not valid UTF-8") from exc

        if len(payload) > self.max_source_bytes:
            raise GraphvizSourceTooLarge(
                f"DOT source is {len(payload)} bytes; "
                f"the limit is {self.max_source_bytes} bytes"
            )

        digest = hashlib.sha256(payload).digest()
        cached = self._cache_get(digest)
        if cached is not None:
            return cached

        svg = self._run(payload)
        self._cache_put(digest, svg)
        return svg

    def _run(self, payload: bytes) -> bytes:
        argv = [self.executable, "-Tsvg"]
        try:
            result = subprocess.run(
                argv,
                input=payload,
                capture_output=True,
                timeout=self.timeout,
                check=False,
            )
        except FileNotFoundError as exc:
            raise GraphvizNotFound(
                f"Graphviz executable not found: {self.executable}"
            ) from exc
        except PermissionError as exc:
            raise GraphvizNotFound(
                f"Graphviz executable is not executable: {self.executable}"
            ) from exc
        except subprocess.TimeoutExpired as exc:
            raise GraphvizTimeout(
                f"Graphviz rendering timed out after {self.timeout:g} seconds"
            ) from exc

        stdout = result.stdout or b""
        stderr = result.stderr or b""

        if len(stdout) > self.max_output_bytes:
            raise GraphvizOutputTooLarge(
                f"Graphviz output is {len(stdout)} bytes; "
                f"the limit is {self.max_output_bytes} bytes"
            )

        if result.returncode != 0:
            message = f"Graphviz failed with exit status {result.returncode}"
            diagnostic = _diagnostic(stderr)
            if diagnostic:
                message = f"{message}: {diagnostic}"
            raise GraphvizRenderError(message)

        _validate_svg(stdout)
        return stdout
