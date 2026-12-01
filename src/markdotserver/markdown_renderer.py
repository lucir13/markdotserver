# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Safe Markdown rendering with heading anchors, rewritten links and DOT fences."""

from __future__ import annotations

import base64
import html
import posixpath
import re
import time
from dataclasses import dataclass
from pathlib import PurePosixPath
from typing import Any, Protocol
from urllib.parse import quote, unquote, urlsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token
from mdit_py_plugins.tasklists import tasklists_plugin
from pygments import highlight
from pygments.formatters import HtmlFormatter
from pygments.lexers import get_lexer_by_name
from pygments.util import ClassNotFound

from markdotserver.filesystem import FileKind, kind_for_name
from markdotserver.graphviz_renderer import GraphvizError, GraphvizRenderer

__all__ = [
    "CachingSvgRenderer",
    "Heading",
    "MarkdownRenderer",
    "MarkdownResult",
    "SvgRenderer",
]

_EXTERNAL_SCHEMES = frozenset({"http", "https"})
_LINK_SCHEMES = _EXTERNAL_SCHEMES | {"mailto"}
_DOT_LANGUAGES = frozenset({"dot", "graphviz"})

_SCHEME_RE = re.compile(r"^([a-z][a-z0-9+.-]*):")
_SCHEME_NOISE_RE = re.compile(r"[\x00-\x20\x7f]")
_SLUG_PUNCTUATION_RE = re.compile(r"[^\w\s-]", re.UNICODE)
_SLUG_WHITESPACE_RE = re.compile(r"\s+")
_SLUG_DASHES_RE = re.compile(r"-{2,}")

_FORMATTER = HtmlFormatter(nowrap=True)

_DEFAULT_MAX_EMBEDDED_DIAGRAMS = 32
_DEFAULT_RENDER_DEADLINE = 30.0


class SvgRenderer(Protocol):
    """The slice of the Graphviz renderer used for embedded fences."""

    def render_svg(self, source: str) -> bytes: ...


class CachingSvgRenderer(SvgRenderer, Protocol):
    """An :class:`SvgRenderer` that can name its cache entries.

    The ``/api/svg`` route uses the digest as an ETag, so injected doubles in
    route tests must provide it; embedded-fence doubles need only
    ``render_svg``.
    """

    def cache_key(self, source: str) -> str: ...


@dataclass(frozen=True, slots=True)
class Heading:
    """One entry in the document table of contents."""

    level: int
    text: str
    id: str
    children: tuple[Heading, ...] = ()

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe nested representation."""
        return {
            "level": self.level,
            "text": self.text,
            "id": self.id,
            "children": [child.to_dict() for child in self.children],
        }


@dataclass(frozen=True, slots=True)
class MarkdownResult:
    """Rendered Markdown HTML and its nested heading outline."""

    html: str
    headings: tuple[Heading, ...]


@dataclass(frozen=True, slots=True)
class _Decision:
    url: str | None = None
    fragment: bool = False
    external: bool = False
    unsafe: bool = False


@dataclass(frozen=True, slots=True)
class _Target:
    path: str = ""
    query: str = ""
    fragment: str = ""
    external: bool = False
    fragment_only: bool = False
    unsafe: bool = False


#: Inline tokens that separate words. Without them a multi-line setext heading
#: such as ``Hello`` / ``world`` would produce the anchor ``helloworld`` while
#: the rendered heading reads "Hello world".
_BREAK_TOKENS = frozenset({"softbreak", "hardbreak"})

#: Element IDs the page shell already uses. A heading that slugified to one of
#: these would render a duplicate DOM id, and the client treats ``#content`` as
#: the skip-link anchor rather than a heading deep link, so generated heading
#: anchors must never claim them.
_RESERVED_HEADING_IDS = frozenset(
    {
        "app-layout",
        "content",
        "diagram-image",
        "diagram-viewport",
        "directory-tree",
        "headings",
        "panel-files",
        "panel-headings",
        "sidebar",
        "sidebar-resizer",
        "sidebar-toggle",
        "tab-files",
        "tab-headings",
        "theme-toggle",
        "toolbar",
        "tree-refresh",
    }
)


def _inline_text(token: Token | None) -> str:
    if token is None:
        return ""
    if token.type in ("text", "code_inline", "image"):
        return token.content
    if token.type in _BREAK_TOKENS:
        return " "
    if not token.children:
        return ""
    return "".join(_inline_text(child) for child in token.children)


def _slugify(text: str) -> str:
    value = _SLUG_PUNCTUATION_RE.sub("", text.strip().lower())
    value = _SLUG_WHITESPACE_RE.sub("-", value)
    value = _SLUG_DASHES_RE.sub("-", value).strip("-")
    return value or "section"


def _heading_rule(state: Any) -> None:
    used: dict[str, int] = {}
    assigned: set[str] = set(_RESERVED_HEADING_IDS)
    headings: list[tuple[int, str, str]] = []
    tokens = state.tokens

    for index, token in enumerate(tokens):
        if token.type != "heading_open":
            continue
        inline = tokens[index + 1] if index + 1 < len(tokens) else None
        text = _inline_text(inline).strip()
        base = _slugify(text)
        # Counting bases alone is not enough: after two ``A`` headings, a
        # literal ``A-2`` heading would collide with the generated ``a-2``.
        # Probe the assigned set until the candidate is genuinely free.
        count = used.get(base, 0)
        while True:
            count += 1
            heading_id = base if count == 1 else f"{base}-{count}"
            if heading_id not in assigned:
                break
        used[base] = count
        assigned.add(heading_id)
        token.attrSet("id", heading_id)
        headings.append((int(token.tag[1:]), text, heading_id))

    state.env["headings"] = headings


@dataclass
class _HeadingBuilder:
    level: int
    text: str
    id: str
    children: list[_HeadingBuilder]


def _build_toc(flat: list[tuple[int, str, str]]) -> tuple[Heading, ...]:
    roots: list[_HeadingBuilder] = []
    stack: list[_HeadingBuilder] = []

    for level, text, heading_id in flat:
        node = _HeadingBuilder(level, text, heading_id, [])
        while stack and stack[-1].level >= level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)

    def freeze(nodes: list[_HeadingBuilder]) -> tuple[Heading, ...]:
        return tuple(
            Heading(node.level, node.text, node.id, freeze(node.children))
            for node in nodes
        )

    return freeze(roots)


def _detect_scheme(value: str) -> str | None:
    normalised = _SCHEME_NOISE_RE.sub("", value).lower()
    match = _SCHEME_RE.match(normalised)
    return match.group(1) if match else None


def _parse_target(value: str, *, allowed_schemes: frozenset[str]) -> _Target:
    scheme = _detect_scheme(value)
    if scheme is not None:
        if scheme in allowed_schemes:
            return _Target(external=True)
        return _Target(unsafe=True)

    try:
        parts = urlsplit(value)
    except ValueError:
        return _Target(unsafe=True)

    if parts.netloc:
        return _Target(external=True)
    if not parts.path:
        return _Target(
            query=parts.query,
            fragment=parts.fragment,
            fragment_only=bool(parts.fragment),
        )
    return _Target(path=parts.path, query=parts.query, fragment=parts.fragment)


def _resolve_path(path: str, source_path: str) -> str | None:
    if path.startswith("/"):
        candidate = path.lstrip("/")
    else:
        base = PurePosixPath(source_path).parent
        candidate = str(base / path) if str(base) != "." else path

    normalised = posixpath.normpath(candidate)
    if (
        normalised in ("", ".", "..")
        or normalised.startswith("../")
        or normalised.startswith("/")
    ):
        return None
    return normalised


#: Characters left alone when quoting a query or fragment. ``%`` is kept so
#: existing escapes are not double-encoded; everything else (spaces, quotes)
#: is percent-encoded so the rewritten URL stays well-formed.
_QUERY_SAFE = "%=&/?@:;+,$!~*'()-._"


def _build_url(prefix: str, path: str, query: str, fragment: str) -> str:
    quoted = "/".join(quote(unquote(part), safe="") for part in path.split("/"))
    url = f"{prefix}{quoted}"
    if query:
        url = f"{url}?{quote(query, safe=_QUERY_SAFE)}"
    if fragment:
        url = f"{url}#{quote(fragment, safe=_QUERY_SAFE)}"
    return url


def _decide_link(href: str, source_path: str) -> _Decision:
    target = _parse_target(href, allowed_schemes=_LINK_SCHEMES)
    if target.unsafe:
        return _Decision(unsafe=True)
    if target.external:
        return _Decision(external=True)
    if target.fragment_only or not target.path:
        return _Decision()

    resolved = _resolve_path(target.path, source_path)
    if resolved is None:
        # A target that escapes the root is deliberately left as written: it
        # cannot be mapped to any route, the browser resolves it to a path the
        # server answers with a styled 404, and rewriting it would imply the
        # viewer can serve it. Documented in docs/security.md.
        return _Decision()
    # Every in-root relative link is rewritten, whatever its extension. Leaving
    # the original href in place would resolve it against ``/view/<dir>/<doc>``,
    # which can never be correct, so a link to a directory or to an unsupported
    # file must still land on a route that can explain itself.
    return _Decision(
        url=_build_url("/view/", resolved, target.query, target.fragment),
        fragment=True,
    )


def _decide_image(src: str, source_path: str) -> _Decision:
    target = _parse_target(src, allowed_schemes=_EXTERNAL_SCHEMES)
    if target.unsafe:
        return _Decision(unsafe=True)
    if target.external or target.fragment_only or not target.path:
        return _Decision()

    resolved = _resolve_path(target.path, source_path)
    if resolved is None:
        return _Decision()

    kind = kind_for_name(resolved)
    if kind in (FileKind.IMAGE, FileKind.SVG):
        prefix = "/assets/"
    elif kind is FileKind.GRAPHVIZ:
        prefix = "/api/svg/"
    else:
        return _Decision()
    return _Decision(url=_build_url(prefix, resolved, target.query, target.fragment))


def _strip_link_token(token: Token) -> None:
    token.type = "text"
    token.content = ""
    token.attrs = {}


def _attribute(token: Token, name: str) -> str:
    """Read a token attribute as text.

    ``attrGet`` is typed as ``str | int | float | None`` because attributes can
    carry numeric values; a URL attribute is always treated as text here.
    """
    value = token.attrGet(name)
    return "" if value is None else str(value)


def _rewrite_link(link_token: Token, source_path: str) -> bool:
    decision = _decide_link(_attribute(link_token, "href"), source_path)
    if decision.unsafe:
        return False
    if decision.url is not None:
        link_token.attrSet("href", decision.url)
        if decision.fragment:
            link_token.attrSet("data-get", decision.url)
            link_token.attrSet("data-target", "#content")
            link_token.attrSet("data-push-url", "true")
    if decision.external:
        link_token.attrSet("rel", "noopener noreferrer")
    return True


def _link_rule(state: Any) -> None:
    source_path = state.env.get("source_path", "")

    for token in state.tokens:
        if token.type != "inline" or not token.children:
            continue

        dropped_link_depth = 0
        for child in token.children:
            if child.type == "link_open":
                if dropped_link_depth:
                    _strip_link_token(child)
                    dropped_link_depth += 1
                elif not _rewrite_link(child, source_path):
                    _strip_link_token(child)
                    dropped_link_depth = 1
            elif child.type == "link_close":
                if dropped_link_depth:
                    _strip_link_token(child)
                    dropped_link_depth -= 1
            elif child.type == "image":
                decision = _decide_image(_attribute(child, "src"), source_path)
                if decision.unsafe:
                    child.type = "text"
                    child.content = child.content or _attribute(child, "alt") or "image"
                    child.attrs = {}
                elif decision.url is not None:
                    child.attrSet("src", decision.url)


def _highlight_code(source: str, language: str) -> str:
    try:
        lexer = (
            get_lexer_by_name(language, stripall=False)
            if language
            else get_lexer_by_name("text")
        )
    except ClassNotFound:
        lexer = get_lexer_by_name("text")

    body = highlight(source, lexer, _FORMATTER)
    class_attr = (
        f' class="language-{html.escape(language, quote=True)}"' if language else ""
    )
    return f'<pre class="highlight"><code{class_attr}>{body}</code></pre>\n'


def _render_error(message: str) -> str:
    escaped = html.escape(message, quote=True)
    return f'<div class="render-error" role="alert"><p>{escaped}</p></div>\n'


class MarkdownRenderer:
    """Render Markdown safely with a nested heading outline."""

    def __init__(
        self,
        graphviz: SvgRenderer | None = None,
        *,
        max_embedded_diagrams: int = _DEFAULT_MAX_EMBEDDED_DIAGRAMS,
        render_deadline: float = _DEFAULT_RENDER_DEADLINE,
    ) -> None:
        if max_embedded_diagrams <= 0:
            raise ValueError("max_embedded_diagrams must be a positive integer")
        if render_deadline <= 0:
            raise ValueError("render_deadline must be a positive number of seconds")

        self._graphviz = graphviz or GraphvizRenderer()
        self._max_embedded_diagrams = max_embedded_diagrams
        self._render_deadline = float(render_deadline)

        markdown = MarkdownIt(
            "default",
            {"html": False, "linkify": False, "typographer": False},
        ).use(tasklists_plugin)
        markdown.core.ruler.push("markdotserver_headings", _heading_rule)
        markdown.core.ruler.push("markdotserver_links", _link_rule)

        def fence(
            renderer: Any,
            tokens: Any,
            index: int,
            options: Any,
            env: Any,
        ) -> str:
            return self._render_fence(tokens[index], env)

        markdown.add_render_rule("fence", fence)
        self._md = markdown

    def render(self, source: str, *, source_path: str = "") -> MarkdownResult:
        """Render Markdown source for a document at a root-relative path."""
        env: dict[str, Any] = self._environment(source_path)
        output = self._md.render(source, env)
        headings = _build_toc(env.get("headings", []))
        return MarkdownResult(html=output, headings=headings)

    def parse_headings(
        self, source: str, *, source_path: str = ""
    ) -> tuple[Heading, ...]:
        """Return the heading outline without rendering the document body.

        Running only the core chain skips the renderer entirely, so embedded
        Graphviz fences cost nothing here. The heading endpoint would otherwise
        pay for a full page render just to list the anchors.
        """
        env: dict[str, Any] = self._environment(source_path)
        self._md.parse(source, env)
        return _build_toc(env.get("headings", []))

    def _environment(self, source_path: str) -> dict[str, Any]:
        return {
            "source_path": source_path,
            "diagrams_rendered": 0,
            "deadline": time.monotonic() + self._render_deadline,
        }

    def _render_fence(self, token: Token, env: Any) -> str:
        info = (token.info or "").strip()
        language = info.split(maxsplit=1)[0] if info else ""
        if language.lower() in _DOT_LANGUAGES:
            return self._render_embedded_graphviz(token.content, env)
        return _highlight_code(token.content, language)

    def _render_embedded_graphviz(self, source: str, env: Any) -> str:
        # A single document could otherwise spawn an unbounded number of
        # subprocesses and hold a worker thread for the whole time.
        rendered = int(env.get("diagrams_rendered", 0)) + 1
        if isinstance(env, dict):
            env["diagrams_rendered"] = rendered
        if rendered > self._max_embedded_diagrams:
            return _render_error(
                "Embedded diagram not rendered: this document exceeds the limit of "
                f"{self._max_embedded_diagrams} embedded Graphviz diagrams."
            )
        if time.monotonic() > float(env.get("deadline", float("inf"))):
            return _render_error(
                "Embedded diagram not rendered: the rendering deadline of "
                f"{self._render_deadline:g} seconds for this document was exceeded."
            )

        try:
            svg = self._graphviz.render_svg(source)
        except GraphvizError as exc:
            return _render_error(str(exc))

        data = base64.b64encode(svg).decode("ascii")
        return (
            '<figure class="embedded-diagram">\n'
            f'<img src="data:image/svg+xml;base64,{data}" '
            'alt="Embedded Graphviz diagram">\n'
            "</figure>\n"
        )
