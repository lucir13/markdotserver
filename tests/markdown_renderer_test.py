# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for safe Markdown rendering."""

from __future__ import annotations

import base64
import shutil
import time

import pytest

from markdotserver.graphviz_renderer import GraphvizRenderError
from markdotserver.markdown_renderer import Heading, MarkdownRenderer, MarkdownResult


class FakeGraphviz:
    """Deterministic stand-in for :class:`GraphvizRenderer`."""

    def __init__(
        self,
        svg: bytes = b'<svg xmlns="http://www.w3.org/2000/svg"></svg>',
        error: Exception | None = None,
    ) -> None:
        self.svg = svg
        self.error = error
        self.sources: list[str] = []

    def render_svg(self, source: str) -> bytes:
        self.sources.append(source)
        if self.error is not None:
            raise self.error
        return self.svg


def render(
    source: str,
    *,
    source_path: str = "docs/guide.md",
    graphviz: FakeGraphviz | None = None,
) -> MarkdownResult:
    return MarkdownRenderer(graphviz=graphviz or FakeGraphviz()).render(
        source, source_path=source_path
    )


def flatten(headings: tuple[Heading, ...]) -> list[Heading]:
    flattened: list[Heading] = []
    for heading in headings:
        flattened.append(heading)
        flattened.extend(flatten(heading.children))
    return flattened


def test_inline_formatting() -> None:
    html = render("A *b* and **c** and `d`.").html

    assert "<em>b</em>" in html
    assert "<strong>c</strong>" in html
    assert "<code>d</code>" in html


def test_nested_lists() -> None:
    html = render("- a\n  - b\n- c\n").html

    assert html.count("<ul>") == 2
    assert "<li>a" in html


def test_blockquote() -> None:
    assert "<blockquote>" in render("> quoted\n").html


def test_table() -> None:
    html = render("| a | b |\n|---|---|\n| 1 | 2 |\n").html

    assert "<table>" in html
    assert "<th>a</th>" in html
    assert "<td>1</td>" in html


def test_horizontal_rule() -> None:
    assert "<hr" in render("a\n\n---\n\nb\n").html


def test_raw_html_is_escaped() -> None:
    html = render('<script>alert("x")</script>').html

    assert "<script>" not in html
    assert "&lt;script&gt;" in html


def test_task_lists() -> None:
    html = render("- [x] done\n- [ ] todo\n").html

    assert 'class="contains-task-list"' in html
    assert 'class="task-list-item"' in html
    assert 'checked="checked"' in html
    assert 'disabled="disabled"' in html


def test_pygments_highlighting() -> None:
    html = render("```python\ndef f():\n    return 1\n```\n").html

    assert '<pre class="highlight"><code class="language-python">' in html
    assert '<span class="k">def</span>' in html


def test_unknown_language_falls_back_to_plain_text() -> None:
    html = render("```not-a-language\n<script>alert(1)</script>\n```\n").html

    assert 'class="language-not-a-language"' in html
    assert "&lt;script&gt;" in html
    assert "<script>" not in html


def test_language_class_is_escaped() -> None:
    html = render('```foo"bar\nx\n```\n').html

    assert 'class="language-foo&quot;bar"' in html


def test_heading_levels_and_ids() -> None:
    result = render("# One\n## Two\n### Three\n#### Four\n##### Five\n###### Six\n")
    headings = flatten(result.headings)

    assert [heading.level for heading in headings] == [1, 2, 3, 4, 5, 6]
    assert [heading.id for heading in headings] == [
        "one",
        "two",
        "three",
        "four",
        "five",
        "six",
    ]
    for heading in headings:
        assert f'id="{heading.id}"' in result.html


def test_duplicate_heading_ids() -> None:
    result = render("# Same\n# Same\n# Same\n")

    assert [heading.id for heading in flatten(result.headings)] == [
        "same",
        "same-2",
        "same-3",
    ]


def test_generated_suffix_cannot_collide_with_a_literal_heading() -> None:
    """A literal ``# A-2`` after two ``# A`` headings must get a fresh id."""
    result = render("# A\n# A\n# A-2\n")
    ids = [heading.id for heading in flatten(result.headings)]

    assert len(ids) == len(set(ids))
    assert ids == ["a", "a-2", "a-2-2"]


def test_literal_heading_then_generated_suffix_still_unique() -> None:
    result = render("# A-2\n# A\n# A\n")
    ids = [heading.id for heading in flatten(result.headings)]

    assert len(ids) == len(set(ids))
    assert ids == ["a-2", "a", "a-3"]


def test_heading_ids_avoid_page_shell_element_ids() -> None:
    """The shell owns ids such as ``content``; headings must never claim them."""
    result = render("# Content\n# Toolbar\n# Sidebar\n# Headings\n")
    ids = [heading.id for heading in flatten(result.headings)]

    assert "content" not in ids
    assert "toolbar" not in ids
    assert "sidebar" not in ids
    assert "headings" not in ids
    assert ids == ["content-2", "toolbar-2", "sidebar-2", "headings-2"]
    for heading_id in ids:
        assert f'id="{heading_id}"' in result.html


def test_heading_text_strips_inline_markup() -> None:
    result = render("## The `code` and *emphasis*\n")
    heading = flatten(result.headings)[0]

    assert heading.text == "The code and emphasis"
    assert heading.id == "the-code-and-emphasis"


def test_empty_headings_use_section_slug() -> None:
    result = render("#\n#\n")

    assert [heading.id for heading in flatten(result.headings)] == [
        "section",
        "section-2",
    ]


def test_punctuation_and_unicode_slug() -> None:
    result = render("## Hello, World!\n## Héllo Wörld\n")

    assert [heading.id for heading in flatten(result.headings)] == [
        "hello-world",
        "héllo-wörld",
    ]


def test_heading_tree_handles_skipped_levels() -> None:
    result = render("# A\n### C\n## B\n")

    assert len(result.headings) == 1
    assert result.headings[0].id == "a"
    assert [child.id for child in result.headings[0].children] == ["c", "b"]


def test_heading_to_dict() -> None:
    result = render("# A\n## B\n")

    assert result.headings[0].to_dict() == {
        "level": 1,
        "text": "A",
        "id": "a",
        "children": [
            {"level": 2, "text": "B", "id": "b", "children": []},
        ],
    }


def test_document_without_headings() -> None:
    assert render("Just a paragraph.").headings == ()


def test_relative_document_link() -> None:
    html = render("[Other](other.md)").html

    assert 'href="/view/docs/other.md"' in html
    assert 'data-get="/view/docs/other.md"' in html
    assert 'data-target="#content"' in html
    assert 'data-push-url="true"' in html


def test_parent_relative_document_link() -> None:
    assert 'href="/view/README.md"' in render("[Readme](../README.md)").html


def test_root_relative_document_link() -> None:
    assert 'href="/view/README.md"' in render("[Root](/README.md)").html


def test_query_and_fragment_are_preserved() -> None:
    html = render("[Other](other.md?view=1#section)").html

    assert 'href="/view/docs/other.md?view=1#section"' in html


def test_query_and_fragment_are_percent_encoded() -> None:
    """A query containing spaces must not corrupt the rewritten URL."""
    html = render("[Other](<other.md?a=b c#frag x>)").html

    assert 'href="/view/docs/other.md?a=b%20c#frag%20x"' in html


def test_existing_query_escapes_are_not_double_encoded() -> None:
    html = render("[Other](other.md?q=a%20b)").html

    assert 'href="/view/docs/other.md?q=a%20b"' in html


def test_link_to_graphviz_uses_viewer() -> None:
    assert 'href="/view/docs/flow.dot"' in render("[Diagram](flow.dot)").html


@pytest.mark.parametrize(
    ("source", "needle"),
    [
        ("![img](pic.png)", 'src="/assets/docs/pic.png"'),
        ("![img](pic.jpg)", 'src="/assets/docs/pic.jpg"'),
        ("![img](pic.svg)", 'src="/assets/docs/pic.svg"'),
        ("![img](flow.dot)", 'src="/api/svg/docs/flow.dot"'),
        ("![img](flow.gv)", 'src="/api/svg/docs/flow.gv"'),
    ],
)
def test_image_rewriting(source: str, needle: str) -> None:
    assert needle in render(source).html


def test_external_link_keeps_href_and_gains_rel() -> None:
    html = render("[Example](https://example.com/a?b=1#c)").html

    assert 'href="https://example.com/a?b=1#c"' in html
    assert 'rel="noopener noreferrer"' in html
    assert "data-get" not in html


def test_protocol_relative_link_is_external() -> None:
    html = render("[Example](//example.com/x)").html

    assert 'href="//example.com/x"' in html
    assert 'rel="noopener noreferrer"' in html


def test_mailto_link_is_kept() -> None:
    html = render("[Mail](mailto:a@example.com)").html

    assert 'href="mailto:a@example.com"' in html


def test_fragment_only_link_is_unchanged() -> None:
    html = render("# Top\n\n[Top](#top)\n").html

    assert 'href="#top"' in html
    assert "data-get" not in html


def test_link_escaping_root_is_not_rewritten() -> None:
    html = render("[Secret](../../secret.md)").html

    assert 'href="../../secret.md"' in html
    assert "/view/" not in html


def test_percent_encoded_path_is_not_double_encoded() -> None:
    assert 'href="/view/docs/my%20file.md"' in render("[Space](my%20file.md)").html


def test_unicode_path_is_percent_encoded() -> None:
    assert 'href="/view/docs/h%C3%A9llo.md"' in render("[Uni](héllo.md)").html


def test_unsafe_schemes_are_removed() -> None:
    renderer = MarkdownRenderer(graphviz=FakeGraphviz())
    renderer._md.validateLink = lambda url: True  # type: ignore[method-assign]

    result = renderer.render(
        "[js](javascript:alert(1)) "
        "![data](data:image/png;base64,xxx) "
        "[file](file:///etc/passwd) "
        "[vb](vbscript:msgbox(1))",
        source_path="docs/guide.md",
    )

    lowered = result.html.lower()
    assert "javascript:" not in lowered
    assert "data:image" not in lowered
    assert "file://" not in lowered
    assert "vbscript:" not in lowered
    assert "<a" not in lowered


def test_unsafe_scheme_with_noise_is_removed() -> None:
    renderer = MarkdownRenderer(graphviz=FakeGraphviz())
    renderer._md.validateLink = lambda url: True  # type: ignore[method-assign]

    result = renderer.render("[js](< JaVaScRiPt:alert(1)>)\n", source_path="a.md")

    assert "javascript:" not in result.html.lower()
    assert "<a" not in result.html


def test_embedded_dot_fence() -> None:
    svg = b'<svg xmlns="http://www.w3.org/2000/svg"><g/></svg>'
    fake = FakeGraphviz(svg=svg)

    result = render("```dot\ndigraph G { a -> b }\n```\n", graphviz=fake)

    encoded = base64.b64encode(svg).decode("ascii")
    assert 'class="embedded-diagram"' in result.html
    assert f"data:image/svg+xml;base64,{encoded}" in result.html
    assert "digraph G { a -> b }" in fake.sources[0]
    assert 'class="highlight"' not in result.html


def test_graphviz_alias_fence() -> None:
    fake = FakeGraphviz()

    render("```graphviz\ndigraph G {}\n```\n", graphviz=fake)

    assert fake.sources == ["digraph G {}\n"]


def test_embedded_dot_failure_is_escaped() -> None:
    fake = FakeGraphviz(error=GraphvizRenderError("<boom> & bad"))

    result = render("```dot\nbad\n```\n", graphviz=fake)

    assert 'class="render-error"' in result.html
    assert "&lt;boom&gt; &amp; bad" in result.html
    assert "<boom>" not in result.html


@pytest.mark.skipif(
    shutil.which("dot") is None,
    reason="the OS Graphviz 'dot' executable is not installed",
)
def test_real_graphviz_integration() -> None:
    result = MarkdownRenderer().render("```dot\ndigraph G { a -> b }\n```\n")

    assert "data:image/svg+xml;base64," in result.html
    assert "<svg" not in result.html


def test_setext_heading_keeps_the_word_break() -> None:
    """A soft break is a space, so the anchor must match the visible heading."""
    result = render("Hello\nworld\n=====\n", source_path="a.md")

    assert "<h1" in result.html
    headings = flatten(result.headings)

    assert [heading.text for heading in headings] == ["Hello world"]
    assert [heading.id for heading in headings] == ["hello-world"]


def test_multi_line_setext_heading_joins_every_break() -> None:
    result = render("one\ntwo\nthree\n---\n", source_path="a.md")

    assert [(h.text, h.id) for h in flatten(result.headings)] == [
        ("one two three", "one-two-three")
    ]


def test_atx_headings_cannot_span_lines() -> None:
    """A newline ends an ATX heading, so no break token can appear inside one."""
    result = render("## foo\nbar\n", source_path="a.md")

    assert [(h.text, h.id) for h in flatten(result.headings)] == [("foo", "foo")]
    assert "<p>bar</p>" in result.html


@pytest.mark.parametrize(
    ("href", "expected"),
    [
        ("report.pdf", "/view/docs/report.pdf"),
        ("subdir", "/view/docs/subdir"),
        ("archive.tar.gz", "/view/docs/archive.tar.gz"),
        ("no-extension", "/view/docs/no-extension"),
        ("../sibling.md", "/view/sibling.md"),
        ("/absolute-in-root.md", "/view/absolute-in-root.md"),
    ],
    ids=[
        "pdf",
        "directory",
        "tarball",
        "extensionless",
        "parent-dir",
        "root-absolute",
    ],
)
def test_relative_links_always_land_on_a_route(href: str, expected: str) -> None:
    """The browser URL is /view/<dir>/<doc>, so a bare relative href cannot work."""
    html = render(f"[target]({href})\n", source_path="docs/guide.md").html

    assert f'href="{expected}"' in html


def test_links_escaping_the_root_are_left_alone() -> None:
    html = render("[out](../../etc/passwd)\n", source_path="a.md").html

    assert 'href="../../etc/passwd"' in html
    assert "data-get" not in html


def test_embedded_diagrams_are_capped() -> None:
    graphviz = FakeGraphviz()
    renderer = MarkdownRenderer(graphviz=graphviz, max_embedded_diagrams=3)
    fences = "\n\n".join("```dot\ndigraph G { a -> b }\n```" for _ in range(10))

    result = renderer.render(f"# t\n\n{fences}\n", source_path="a.md")

    assert len(graphviz.sources) == 3
    assert result.html.count("embedded-diagram") == 3
    assert "exceeds the limit of 3 embedded Graphviz diagrams" in result.html
    assert result.html.count('role="alert"') == 7


def test_embedded_diagrams_stop_at_the_render_deadline() -> None:
    class SlowGraphviz:
        def __init__(self) -> None:
            self.calls = 0

        def render_svg(self, source: str) -> bytes:
            self.calls += 1
            time.sleep(0.05)
            return b'<svg xmlns="http://www.w3.org/2000/svg"></svg>'

    graphviz = SlowGraphviz()
    renderer = MarkdownRenderer(
        graphviz=graphviz, max_embedded_diagrams=1000, render_deadline=0.12
    )
    fences = "\n\n".join("```dot\ndigraph G { a -> b }\n```" for _ in range(1000))

    result = renderer.render(fences, source_path="a.md")

    assert graphviz.calls < 1000
    assert "rendering deadline" in result.html


def test_non_dot_fences_are_not_limited() -> None:
    renderer = MarkdownRenderer(graphviz=FakeGraphviz(), max_embedded_diagrams=1)
    fences = "\n\n".join("```python\nx = 1\n```" for _ in range(20))

    result = renderer.render(fences, source_path="a.md")

    assert result.html.count('<pre class="highlight">') == 20
    assert "exceeds the limit" not in result.html


def test_parse_headings_does_not_render_the_body() -> None:
    """The headings endpoint must not pay for embedded Graphviz subprocesses."""
    graphviz = FakeGraphviz()
    renderer = MarkdownRenderer(graphviz=graphviz)
    source = "# Title\n\n```dot\ndigraph G { a -> b }\n```\n\n## Sub\n"

    headings = renderer.parse_headings(source, source_path="a.md")

    assert graphviz.sources == []
    assert [(heading.level, heading.text) for heading in headings] == [(1, "Title")]
    assert [(h.level, h.text) for h in flatten(headings)[1:]] == [(2, "Sub")]


def test_parse_headings_matches_render() -> None:
    renderer = MarkdownRenderer(graphviz=FakeGraphviz())
    source = "# A\n\n### B\n\n## C\n\n# A\n"

    parsed = renderer.parse_headings(source, source_path="a.md")
    rendered = renderer.render(source, source_path="a.md").headings

    assert parsed == rendered


def test_renderer_rejects_invalid_limits() -> None:
    with pytest.raises(ValueError):
        MarkdownRenderer(max_embedded_diagrams=0)
    with pytest.raises(ValueError):
        MarkdownRenderer(render_deadline=0)
