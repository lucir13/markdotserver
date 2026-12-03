# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""HTTP routes for the read-only documentation viewer.

Every route resolves paths through :class:`~markdotserver.filesystem.Filesystem`,
so traversal, hidden names, unsupported files and symlink escapes are rejected in
one place. Blocking filesystem work, Markdown rendering and Graphviz subprocesses
run in worker threads rather than on the event loop.
"""

from __future__ import annotations

import asyncio
import html
import logging
import os
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from functools import partial
from pathlib import Path, PurePosixPath
from typing import Any, Literal
from urllib.parse import quote

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import (
    HTMLResponse,
    JSONResponse,
    PlainTextResponse,
    RedirectResponse,
    Response,
    StreamingResponse,
)

from markdotserver.filesystem import (
    SOURCE_KINDS,
    Entry,
    FileKind,
    UnsupportedFile,
    is_asset,
    is_document,
    is_source,
)
from markdotserver.graphviz_renderer import GraphvizError
from markdotserver.markdown_renderer import Heading

__all__ = [
    "SECURITY_HEADERS",
    "DocumentView",
    "encode_path",
    "error_response",
    "router",
]

router = APIRouter()

_LOGGER = logging.getLogger("markdotserver")

#: Applied to every response the application generates. The page markup contains
#: no inline scripts and no inline style blocks, so neither ``script-src`` nor
#: ``style-src`` needs ``'unsafe-inline'``.
_CONTENT_SECURITY_POLICY = (
    "default-src 'self'; "
    "script-src 'self'; "
    "style-src 'self'; "
    "img-src 'self' data:; "
    "font-src 'self'; "
    "connect-src 'self'; "
    "form-action 'none'; "
    "frame-ancestors 'none'; "
    "base-uri 'none'; "
    "object-src 'none'"
)

SECURITY_HEADERS = {
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Content-Security-Policy": _CONTENT_SECURITY_POLICY,
    "Permissions-Policy": (
        "camera=(), microphone=(), geolocation=(), interest-cohort=()"
    ),
}

#: ``/`` and ``/view/`` answer differently for fragment requests, so caches
#: (and embedders who relax ``no-store``) must key on that header.
_DYNAMIC_HEADERS = {
    **SECURITY_HEADERS,
    "Cache-Control": "no-store",
    "Vary": "X-Fragment",
}

#: Graphviz SVG is displayed in an opaque origin: no scripts, no same-origin
#: access, inline presentation styles still allowed. It is only ever loaded
#: through ``<img>`` or ``fetch``, never framed, so framing is refused too.
_SVG_HEADERS = {
    "Content-Security-Policy": (
        "default-src 'none'; style-src 'unsafe-inline'; frame-ancestors 'none'; sandbox"
    ),
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "X-Frame-Options": "DENY",
    "Cache-Control": "no-cache",
}

_ASSET_HEADERS = {**SECURITY_HEADERS, "Cache-Control": "no-cache"}

#: Generated once per process and never changes, so it can be cached by the
#: browser instead of being inlined into every page.
_STYLESHEET_HEADERS = {
    **SECURITY_HEADERS,
    "Cache-Control": "public, max-age=3600",
}

_IMAGE_MEDIA_TYPES = {
    ".gif": "image/gif",
    ".jpeg": "image/jpeg",
    ".jpg": "image/jpeg",
    ".png": "image/png",
    ".svg": "image/svg+xml",
    ".webp": "image/webp",
}

_STATUS_TITLES = {
    400: "Bad request",
    403: "Permission denied",
    404: "Not found",
    413: "Content too large",
    415: "Unsupported media type",
    422: "Unable to render document",
    500: "Server error",
    503: "Graphviz is unavailable",
    504: "Graphviz rendering timed out",
}

_SOURCE_KIND_VALUES = frozenset(kind.value for kind in SOURCE_KINDS)


@dataclass(frozen=True, slots=True)
class DocumentView:
    """The data the document partial needs for one content-pane response."""

    kind: str
    mode: str = "rendered"
    path: str = ""
    html: str = ""
    text: str = ""
    source: str = ""
    error: str = ""
    entries: tuple[Entry, ...] = ()
    lossy_decode: bool = False

    @property
    def source_available(self) -> bool:
        return self.kind in _SOURCE_KIND_VALUES


def encode_path(path: str) -> str:
    """Percent-encode each POSIX path component for use in a URL."""
    return "/".join(quote(part, safe="") for part in path.split("/") if part)


def _wants_fragment(request: Request) -> bool:
    return request.headers.get("X-Fragment", "").strip().lower() == "true"


def _etag_matches(if_none_match: str | None, etag: str) -> bool:
    """Return whether an ``If-None-Match`` header covers the current ETag.

    RFC 9110 §13.1.2 compares the comma-separated entity-tags weakly, so a
    client holding the same representation under a weak validator
    (``W/"..."``) or among a list of validators still gets a ``304`` and no
    Graphviz subprocess runs. ``*`` matches any current representation.
    """
    if not if_none_match:
        return False
    for candidate in if_none_match.split(","):
        candidate = candidate.strip()
        if candidate == "*":
            return True
        if candidate.startswith("W/"):
            candidate = candidate[2:].strip()
        if candidate == etag:
            return True
    return False


def _ascii_fallback(stem: str) -> str:
    """Return a printable-ASCII approximation of a filename stem.

    Accents are decomposed rather than dropped, so ``café`` falls back to
    ``cafe`` for clients that ignore ``filename*``.
    """
    decomposed = unicodedata.normalize("NFKD", stem)
    ascii_only = decomposed.encode("ascii", "ignore").decode("ascii")
    cleaned = "".join(
        char if char.isalnum() or char in "-_." else "_" for char in ascii_only
    ).strip("._")
    return cleaned or "diagram"


def _content_disposition(path: str) -> str:
    """Build an RFC 6266 attachment header that survives non-ASCII names.

    Percent-escapes inside a plain ``filename`` parameter are not decoded by
    browsers, so the raw UTF-8 name has to travel in ``filename*``.
    """
    stem = PurePosixPath(path).stem or "diagram"
    fallback = quote(_ascii_fallback(stem), safe="")
    extended = quote(f"{stem}.svg", safe="")
    return f"attachment; filename=\"{fallback}.svg\"; filename*=UTF-8''{extended}"


def _base_context(request: Request) -> dict[str, object]:
    return {"request": request}


def _render(request: Request, template_name: str, context: dict[str, object]) -> str:
    template = request.app.state.templates.get_template(template_name)
    return str(template.render({**_base_context(request), **context}))


def _html(
    request: Request,
    template_name: str,
    context: dict[str, object],
    *,
    status_code: int = 200,
    headers: dict[str, str] | None = None,
) -> HTMLResponse:
    return HTMLResponse(
        _render(request, template_name, context),
        status_code=status_code,
        headers=headers or dict(_DYNAMIC_HEADERS),
    )


def _page_context(
    *,
    tree: tuple[Entry, ...],
    path: str,
    document: DocumentView,
    headings: tuple[Heading, ...] = (),
) -> dict[str, object]:
    return {
        "tree": tree,
        "path": path,
        "selected": path,
        "document": document,
        "headings": headings,
        "mode": document.mode,
        "kind": document.kind,
        "source_available": document.source_available,
        "document_error": bool(document.error),
        "oob": False,
    }


def _page(
    request: Request,
    context: dict[str, object],
    *,
    status_code: int = 200,
) -> HTMLResponse:
    return _html(request, "index.html", context, status_code=status_code)


def _fragment(
    request: Request,
    context: dict[str, object],
    *,
    status_code: int = 200,
) -> HTMLResponse:
    body = "".join(
        (
            _render(request, "partials/document.html", context),
            _render(request, "partials/toolbar.html", {**context, "oob": True}),
            _render(request, "partials/headings.html", {**context, "oob": True}),
        )
    )
    return HTMLResponse(body, status_code=status_code, headers=dict(_DYNAMIC_HEADERS))


async def _safe_tree(request: Request, *, fresh: bool = False) -> tuple[Entry, ...]:
    """Build the sidebar tree, degrading to an empty tree rather than failing.

    An error page must never depend on the work that just failed, so any problem
    at all here yields an empty tree instead of a second exception.
    """
    try:
        return await asyncio.to_thread(
            request.app.state.filesystem.build_tree, fresh=fresh
        )
    except Exception:
        _LOGGER.warning("could not build the directory tree", exc_info=True)
        return ()


async def _off_loop(request: Request, func: Any, /, *args: Any, **kwargs: Any) -> Any:
    """Run blocking rendering work on the dedicated bounded executor.

    Markdown rendering and Graphviz subprocesses are the slow paths. Keeping them
    off the default ``asyncio.to_thread`` pool means a handful of expensive
    documents cannot starve cheap routes such as ``/health``.
    """
    loop = asyncio.get_running_loop()
    executor = getattr(request.app.state, "render_executor", None)
    return await loop.run_in_executor(executor, partial(func, *args, **kwargs))


async def _inspect(
    request: Request,
    raw_path: str,
    *,
    expect: Literal["file", "directory"] | None = "file",
) -> tuple[Path, str, FileKind]:
    """Resolve a request path exactly once and return its canonical details."""
    return await asyncio.to_thread(
        request.app.state.filesystem.inspect, raw_path, expect=expect
    )


async def _read(
    request: Request, resolved: Path, relative: str, *, max_bytes: int
) -> str:
    return await asyncio.to_thread(
        request.app.state.filesystem.read_resolved,
        resolved,
        raw_path=relative,
        max_bytes=max_bytes,
    )


async def _build_document(
    request: Request,
    raw_path: str,
    mode: str,
) -> tuple[DocumentView, tuple[Heading, ...]]:
    state = request.app.state
    resolved, relative, kind = await _inspect(request, raw_path, expect=None)

    if kind is FileKind.DIRECTORY:
        if mode == "source":
            raise HTTPException(
                status_code=415,
                detail=f"source view is not available for {relative}",
            )
        if request.method == "HEAD":
            # The body is discarded, so skip the listing entirely.
            return (
                DocumentView(kind=kind.value, mode="rendered", path=relative),
                (),
            )
        entries = await asyncio.to_thread(state.filesystem.list_directory, relative)
        return (
            DocumentView(
                kind=kind.value,
                mode="rendered",
                path=relative,
                entries=tuple(entries),
            ),
            (),
        )

    if not is_document(kind):
        raise UnsupportedFile(f"not a viewable file: {raw_path}")

    if mode == "source":
        if not is_source(kind):
            raise HTTPException(
                status_code=415,
                detail=f"source view is not available for {relative}",
            )
        if request.method == "HEAD":
            return (
                DocumentView(kind=kind.value, mode="source", path=relative),
                (),
            )
        source = await _read(
            request, resolved, relative, max_bytes=state.config.max_text_file_bytes
        )
        return (
            DocumentView(
                kind=kind.value,
                mode="source",
                path=relative,
                source=source,
                lossy_decode="\ufffd" in source,
            ),
            (),
        )

    if request.method == "HEAD":
        # A HEAD view would read the file, render Markdown and even probe
        # Graphviz only for the server to throw the body away. Validate the
        # path (above) and stop there.
        return DocumentView(kind=kind.value, mode="rendered", path=relative), ()

    if kind is FileKind.MARKDOWN:
        text = await _read(
            request, resolved, relative, max_bytes=state.config.max_text_file_bytes
        )
        result = await _off_loop(
            request,
            state.markdown_renderer.render,
            text,
            source_path=relative,
        )
        return (
            DocumentView(
                kind=kind.value,
                mode="rendered",
                path=relative,
                html=result.html,
                lossy_decode="\ufffd" in text,
            ),
            result.headings,
        )

    if kind is FileKind.GRAPHVIZ:
        # Use the Graphviz limit, not the text limit: the same file is read
        # again by /api/svg, and the two must agree or a document between the
        # limits renders a page but then fails to produce its image.
        source = await _read(
            request,
            resolved,
            relative,
            max_bytes=state.config.max_graphviz_source_bytes,
        )
        try:
            # The renderer memoises on a digest of the source, so this probe and
            # the <img src="/api/svg/..."> request share one subprocess.
            await _off_loop(request, state.graphviz.render_svg, source)
        except GraphvizError as exc:
            return (
                DocumentView(
                    kind=kind.value,
                    mode="rendered",
                    path=relative,
                    error=str(exc),
                    lossy_decode="\ufffd" in source,
                ),
                (),
            )
        return (
            DocumentView(
                kind=kind.value,
                mode="rendered",
                path=relative,
                lossy_decode="\ufffd" in source,
            ),
            (),
        )

    if kind is FileKind.TEXT:
        text = await _read(
            request, resolved, relative, max_bytes=state.config.max_text_file_bytes
        )
        return (
            DocumentView(
                kind=kind.value,
                mode="rendered",
                path=relative,
                text=text,
                lossy_decode="\ufffd" in text,
            ),
            (),
        )

    # SVG and raster images are displayed through the asset route.
    return DocumentView(kind=kind.value, mode="rendered", path=relative), ()


@router.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse)
async def home(request: Request) -> Response:
    """Redirect to the default document, or show the welcome page."""
    filesystem = request.app.state.filesystem
    default = await asyncio.to_thread(filesystem.default_document)
    if default is not None:
        return RedirectResponse(
            f"/view/{encode_path(default)}",
            status_code=307,
            headers=dict(_DYNAMIC_HEADERS),
        )

    tree = await _safe_tree(request)
    document = DocumentView(kind="welcome", mode="rendered")
    context = _page_context(tree=tree, path="", document=document)
    if _wants_fragment(request):
        return _fragment(request, context)
    return _page(request, context)


async def _reload_redirect(request: Request, path: str, mode: str) -> Response:
    """Drop the cached tree and send the client back to a normal page load.

    A full navigation is deliberate: it refreshes the document, toolbar,
    headings and tree together and works without JavaScript.
    """
    if mode not in ("rendered", "source"):
        raise HTTPException(status_code=400, detail=f"invalid view mode: {mode}")

    await asyncio.to_thread(request.app.state.filesystem.invalidate_tree_cache)

    target = f"/view/{encode_path(path)}" if path else "/"
    if path and mode == "source":
        target += "?mode=source"
    return RedirectResponse(target, status_code=303, headers=dict(_DYNAMIC_HEADERS))


@router.api_route("/reload", methods=["GET", "HEAD"])
async def reload_home(request: Request) -> Response:
    """Reload the welcome page with a freshly scanned directory tree."""
    return await _reload_redirect(request, "", "rendered")


@router.api_route("/reload/{path:path}", methods=["GET", "HEAD"])
async def reload_view(request: Request, path: str, mode: str = "rendered") -> Response:
    """Reload a document with a freshly scanned directory tree."""
    return await _reload_redirect(request, path, mode)


@router.api_route(
    "/view/{path:path}", methods=["GET", "HEAD"], response_class=HTMLResponse
)
async def view(request: Request, path: str, mode: str = "rendered") -> Response:
    """Render a document as a complete page or an HTML fragment."""
    if mode not in ("rendered", "source"):
        raise HTTPException(status_code=400, detail=f"invalid view mode: {mode}")

    document, headings = await _build_document(request, path, mode)
    tree = await _safe_tree(request)
    context = _page_context(
        tree=tree,
        path=document.path,
        document=document,
        headings=headings,
    )
    if _wants_fragment(request):
        return _fragment(request, context)
    return _page(request, context)


@router.api_route("/api/tree", methods=["GET", "HEAD"])
async def tree_json(request: Request) -> Response:
    tree = await _safe_tree(request)
    return JSONResponse(
        {"tree": [entry.to_dict() for entry in tree]},
        headers=dict(_DYNAMIC_HEADERS),
    )


@router.api_route(
    "/api/tree/html", methods=["GET", "HEAD"], response_class=HTMLResponse
)
async def tree_html(request: Request, path: str = "") -> Response:
    # This endpoint forces a rescan and returns only the tree fragment. The
    # interface's Reload control uses /reload instead, which invalidates the
    # tree cache and reloads the complete page.
    tree = await _safe_tree(request, fresh=True)
    return _html(
        request,
        "partials/directory_tree.html",
        {"tree": tree, "path": path, "selected": path, "oob": False},
    )


@router.api_route("/api/headings/{path:path}", methods=["GET", "HEAD"])
async def headings_json(request: Request, path: str) -> Response:
    state = request.app.state
    resolved, relative, kind = await _inspect(request, path)
    if kind is not FileKind.MARKDOWN:
        return JSONResponse({"headings": []}, headers=dict(_DYNAMIC_HEADERS))

    text = await _read(
        request, resolved, relative, max_bytes=state.config.max_text_file_bytes
    )
    headings = await _off_loop(
        request,
        state.markdown_renderer.parse_headings,
        text,
        source_path=relative,
    )
    return JSONResponse(
        {"headings": [heading.to_dict() for heading in headings]},
        headers=dict(_DYNAMIC_HEADERS),
    )


@router.api_route(
    "/api/render/{path:path}", methods=["GET", "HEAD"], response_class=HTMLResponse
)
async def render_fragment(request: Request, path: str) -> Response:
    document, headings = await _build_document(request, path, "rendered")
    context = _page_context(
        tree=(),
        path=document.path,
        document=document,
        headings=headings,
    )
    return _html(request, "partials/document.html", context)


@router.api_route("/api/svg/{path:path}", methods=["GET", "HEAD"])
async def svg(request: Request, path: str, download: str = "0") -> Response:
    state = request.app.state
    resolved, relative, kind = await _inspect(request, path)
    if kind is not FileKind.GRAPHVIZ:
        raise UnsupportedFile(f"not a Graphviz document: {path}")

    source = await _read(
        request,
        resolved,
        relative,
        max_bytes=state.config.max_graphviz_source_bytes,
    )

    # The render cache is keyed on this digest, so a matching If-None-Match
    # means the client already holds exactly what a render would produce.
    etag = f'"{state.graphviz.cache_key(source)}"'
    headers = dict(_SVG_HEADERS)
    headers["ETag"] = etag
    if _etag_matches(request.headers.get("if-none-match"), etag):
        return Response(status_code=304, headers=headers)
    if request.method == "HEAD":
        response = Response(
            status_code=200, media_type="image/svg+xml", headers=headers
        )
        # Starlette stamps an empty-body 200 with ``Content-Length: 0``. A HEAD
        # response should describe the entity a GET would return, or nothing:
        # zero bytes would mislead caches and link checkers.
        if "content-length" in response.headers:
            del response.headers["content-length"]
        return response

    svg_bytes = await _off_loop(request, state.graphviz.render_svg, source)

    if download == "1":
        headers["Content-Disposition"] = _content_disposition(relative)
    return Response(content=svg_bytes, media_type="image/svg+xml", headers=headers)


@router.api_route(
    "/api/source/{path:path}", methods=["GET", "HEAD"], response_class=PlainTextResponse
)
async def source(request: Request, path: str) -> Response:
    state = request.app.state
    resolved, relative, kind = await _inspect(request, path)
    if not is_source(kind):
        raise HTTPException(
            status_code=415,
            detail=f"source view is not available for {relative}",
        )
    text = await _read(
        request, resolved, relative, max_bytes=state.config.max_text_file_bytes
    )
    return PlainTextResponse(text, headers=dict(_DYNAMIC_HEADERS))


_ASSET_CHUNK_BYTES = 65_536


def _stream_descriptor(descriptor: int, size: int) -> Iterator[bytes]:
    """Yield exactly ``size`` bytes of an open descriptor, then close it.

    The response's ``Content-Length`` was taken from ``fstat`` at open time, so
    the stream must match it even if the file grows or shrinks underneath: extra
    bytes are not sent, and a truncated file ends the body early rather than
    blocking.
    """
    remaining = size
    with os.fdopen(descriptor, "rb") as stream:
        while remaining > 0:
            chunk = stream.read(min(_ASSET_CHUNK_BYTES, remaining))
            if not chunk:
                break
            remaining -= len(chunk)
            yield chunk


@router.api_route("/assets/{path:path}", methods=["GET", "HEAD"])
async def asset(request: Request, path: str) -> Response:
    # Assets are served from a descriptor opened with O_NOFOLLOW rather than by
    # re-opening the path, so the final component cannot be swapped for a
    # symlink between resolving and reading.
    resolved, relative, kind = await _inspect(request, path)
    if not is_asset(kind):
        raise UnsupportedFile(f"not a servable asset: {path}")

    media_type = _IMAGE_MEDIA_TYPES.get(PurePosixPath(relative).suffix.lower())
    if media_type is None:
        raise UnsupportedFile(f"unsupported asset type: {path}")
    headers = dict(_SVG_HEADERS if kind is FileKind.SVG else _ASSET_HEADERS)

    descriptor, size = await asyncio.to_thread(
        request.app.state.filesystem.open_asset, resolved, raw_path=relative
    )
    headers["Content-Length"] = str(size)
    if request.method == "HEAD":
        os.close(descriptor)
        return Response(status_code=200, media_type=media_type, headers=headers)
    try:
        return StreamingResponse(
            _stream_descriptor(descriptor, size),
            media_type=media_type,
            headers=headers,
        )
    except BaseException:
        # The response owns the descriptor only once it is constructed.
        os.close(descriptor)
        raise


@router.api_route("/pygments.css", methods=["GET", "HEAD"], response_class=Response)
async def pygments_stylesheet(request: Request) -> Response:
    """Serve the syntax-highlighting stylesheet as one cacheable asset."""
    return Response(
        content=request.app.state.pygments_stylesheet,
        media_type="text/css; charset=utf-8",
        headers=dict(_STYLESHEET_HEADERS),
    )


@router.api_route("/favicon.ico", methods=["GET", "HEAD"])
async def favicon() -> Response:
    """Browsers request this unconditionally; answer cheaply, not a 404 page."""
    return Response(status_code=204, headers=dict(_DYNAMIC_HEADERS))


@router.api_route("/health", methods=["GET", "HEAD"])
async def health() -> Response:
    return JSONResponse({"status": "ok"}, headers=dict(_DYNAMIC_HEADERS))


def _plain_error(status_code: int, title: str, message: str) -> Response:
    """A template-free error body, used when rendering the error page fails."""
    body = (
        '<!doctype html><html lang="en"><head><meta charset="utf-8">'
        f"<title>{html.escape(title)}</title></head><body>"
        f"<h1>{html.escape(title)}</h1>"
        f"<p>HTTP {int(status_code)}</p>"
        f"<p>{html.escape(message)}</p>"
        "</body></html>"
    )
    return HTMLResponse(body, status_code=status_code, headers=dict(_DYNAMIC_HEADERS))


async def error_response(request: Request, status_code: int, message: str) -> Response:
    """Render a safe error page, or an error fragment for fragment requests."""
    title = _STATUS_TITLES.get(status_code, "Request failed")
    try:
        path = str(request.path_params.get("path", ""))
    except Exception:  # noqa: BLE001 - path_params may be absent while routing
        path = ""
    document = DocumentView(kind="error", mode="error", path=path, error=message)
    tree = await _safe_tree(request)
    context = _page_context(tree=tree, path=path, document=document)
    context.update(
        {
            "error_message": message,
            "error_title": title,
            "status_code": status_code,
        }
    )
    try:
        if _wants_fragment(request):
            return _fragment(request, context, status_code=status_code)
        return _page(request, context, status_code=status_code)
    except Exception:
        _LOGGER.exception("could not render the error page for %s", request.url.path)
        return _plain_error(status_code, title, message)
