# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Tests for root-confined filesystem access."""

from __future__ import annotations

import os
import time
from pathlib import Path

import pytest

from markdotserver.filesystem import (
    ASSET_KINDS,
    DEFAULT_DOCUMENT_NAMES,
    DOCUMENT_KINDS,
    SOURCE_KINDS,
    Entry,
    FileKind,
    Filesystem,
    HiddenPath,
    InvalidPath,
    NotADirectory,
    NotAFile,
    OutsideRoot,
    PathNotFound,
    PermissionDenied,
    TextTooLarge,
    UnsupportedFile,
    is_asset,
    is_document,
    is_source,
    kind_for_name,
    kind_for_path,
)


def _symlink_or_skip(target: Path, link: Path) -> None:
    try:
        link.symlink_to(target)
    except (OSError, NotImplementedError) as exc:  # pragma: no cover - platform guard
        pytest.skip(f"symlinks are unavailable: {exc}")


@pytest.mark.parametrize(
    ("suffix", "kind"),
    [
        (".md", FileKind.MARKDOWN),
        (".markdown", FileKind.MARKDOWN),
        (".dot", FileKind.GRAPHVIZ),
        (".gv", FileKind.GRAPHVIZ),
        (".svg", FileKind.SVG),
        (".png", FileKind.IMAGE),
        (".jpg", FileKind.IMAGE),
        (".jpeg", FileKind.IMAGE),
        (".gif", FileKind.IMAGE),
        (".webp", FileKind.IMAGE),
        (".txt", FileKind.TEXT),
        (".bin", FileKind.UNSUPPORTED),
        ("", FileKind.UNSUPPORTED),
    ],
)
def test_kind_detection(suffix: str, kind: FileKind) -> None:
    assert kind_for_name(f"document{suffix}") is kind


def test_kind_detection_is_case_insensitive() -> None:
    assert kind_for_name("README.MD") is FileKind.MARKDOWN
    assert kind_for_name("Diagram.DOT") is FileKind.GRAPHVIZ


def test_kind_for_path_includes_directories(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()
    (tmp_path / "file.md").write_text("x", encoding="utf-8")

    assert kind_for_path(tmp_path / "docs") is FileKind.DIRECTORY
    assert kind_for_path(tmp_path / "file.md") is FileKind.MARKDOWN
    assert kind_for_path(tmp_path / "missing.md") is FileKind.UNSUPPORTED


def test_kind_allowlists() -> None:
    assert {
        FileKind.MARKDOWN,
        FileKind.GRAPHVIZ,
        FileKind.SVG,
        FileKind.IMAGE,
        FileKind.TEXT,
    } == DOCUMENT_KINDS
    assert {
        FileKind.MARKDOWN,
        FileKind.GRAPHVIZ,
        FileKind.SVG,
        FileKind.TEXT,
    } == SOURCE_KINDS
    assert {FileKind.SVG, FileKind.IMAGE} == ASSET_KINDS

    assert is_document(FileKind.MARKDOWN)
    assert not is_document(FileKind.DIRECTORY)
    assert is_source(FileKind.GRAPHVIZ)
    assert is_source(FileKind.SVG)
    assert not is_source(FileKind.IMAGE)
    assert is_asset(FileKind.SVG)
    assert is_asset(FileKind.IMAGE)
    assert not is_asset(FileKind.MARKDOWN)


def test_listing_sorts_directories_first_case_insensitively(tmp_path: Path) -> None:
    for name in ("zebra", "Alpha", "beta"):
        (tmp_path / name).mkdir()
    for name in ("b.md", "A.md", "c.txt"):
        (tmp_path / name).write_text("x", encoding="utf-8")
    (tmp_path / "ignored.bin").write_text("x", encoding="utf-8")
    (tmp_path / ".hidden.md").write_text("x", encoding="utf-8")
    (tmp_path / ".git").mkdir()

    entries = Filesystem(tmp_path).list_directory()

    assert [entry.name for entry in entries] == [
        "Alpha",
        "beta",
        "zebra",
        "A.md",
        "b.md",
        "c.txt",
    ]


def test_build_tree_reports_nested_structure(tmp_path: Path) -> None:
    (tmp_path / "README.md").write_text("# readme", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "guide.md").write_text("# guide", encoding="utf-8")
    deep = docs / "deep"
    deep.mkdir()
    (deep / "notes.txt").write_text("notes", encoding="utf-8")
    (deep / "data.bin").write_text("bin", encoding="utf-8")

    tree = Filesystem(tmp_path).build_tree()

    assert [entry.name for entry in tree] == ["docs", "README.md"]
    assert tree[0].kind is FileKind.DIRECTORY
    assert [entry.name for entry in tree[0].children] == ["deep", "guide.md"]
    assert tree[0].children[0].children[0].path == "docs/deep/notes.txt"


def test_entry_serialization(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("x", encoding="utf-8")
    docs = tmp_path / "docs"
    docs.mkdir()
    (docs / "b.dot").write_text("digraph {}", encoding="utf-8")

    tree = Filesystem(tmp_path).build_tree()
    payload = [entry.to_dict() for entry in tree]

    assert payload[0]["name"] == "docs"
    assert payload[0]["children"] == [
        {"name": "b.dot", "path": "docs/b.dot", "kind": "graphviz"}
    ]
    assert payload[1] == {"name": "a.md", "path": "a.md", "kind": "markdown"}
    assert "children" not in payload[1]


@pytest.mark.parametrize(
    "raw_path",
    [
        "../secret.md",
        "docs/../../secret.md",
        "/etc/passwd",
        "//server/share/file.md",
        "C:/Windows/win.ini",
        "bad\x00name.md",
    ],
)
def test_rejects_malformed_paths(tmp_path: Path, raw_path: str) -> None:
    with pytest.raises(InvalidPath):
        Filesystem(tmp_path).resolve(raw_path, expect="file")


@pytest.mark.skipif(
    os.sep != "\\",
    reason="a backslash separates path components only on Windows",
)
def test_rejects_backslash_where_it_is_a_separator(tmp_path: Path) -> None:
    with pytest.raises(InvalidPath):
        Filesystem(tmp_path).resolve(r"docs\guide.md", expect="file")


def test_backslash_is_an_ordinary_filename_character_on_posix(tmp_path: Path) -> None:
    """A file the tree lists must also be reachable through a route."""
    if os.sep == "\\":  # pragma: no cover - platform guard
        pytest.skip("backslashes separate path components on Windows")
    target = tmp_path / "back\\slash.md"
    target.write_text("# backslash", encoding="utf-8")

    filesystem = Filesystem(tmp_path)

    assert filesystem.resolve("back\\slash.md", expect="file") == target.resolve()
    assert "back\\slash.md" in [entry.name for entry in filesystem.list_directory()]


@pytest.mark.parametrize(
    "raw_path",
    [".hidden.md", "docs/.hidden.md", ".git/config", "./README.md"],
)
def test_rejects_hidden_paths(tmp_path: Path, raw_path: str) -> None:
    (tmp_path / "docs").mkdir(exist_ok=True)
    (tmp_path / "README.md").write_text("# readme", encoding="utf-8")

    with pytest.raises(HiddenPath):
        Filesystem(tmp_path).resolve(raw_path)


def test_resolves_nested_relative_path(tmp_path: Path) -> None:
    target = tmp_path / "docs" / "guide.md"
    target.parent.mkdir()
    target.write_text("# guide", encoding="utf-8")

    assert (
        Filesystem(tmp_path).resolve("docs/guide.md", expect="file") == target.resolve()
    )


def test_empty_path_resolves_to_root(tmp_path: Path) -> None:
    root = tmp_path.resolve()

    assert Filesystem(tmp_path).resolve("", expect="directory") == root


def test_missing_path(tmp_path: Path) -> None:
    with pytest.raises(PathNotFound):
        Filesystem(tmp_path).resolve("missing.md", expect="file")


def test_file_expectation_rejects_directory(tmp_path: Path) -> None:
    (tmp_path / "docs").mkdir()

    with pytest.raises(NotAFile):
        Filesystem(tmp_path).resolve("docs", expect="file")


def test_directory_expectation_rejects_file(tmp_path: Path) -> None:
    (tmp_path / "guide.md").write_text("# guide", encoding="utf-8")

    with pytest.raises(NotADirectory):
        Filesystem(tmp_path).resolve("guide.md", expect="directory")


def test_symlink_inside_root_is_accepted(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    target = root / "real.md"
    target.write_text("# real", encoding="utf-8")
    _symlink_or_skip(target, root / "alias.md")

    fs = Filesystem(root)

    assert fs.resolve("alias.md", expect="file") == target.resolve()
    assert "alias.md" in [entry.name for entry in fs.list_directory()]


def test_symlink_tree_entry_advertises_the_target_kind(tmp_path: Path) -> None:
    """The view routes classify the resolved path, so the tree must agree."""
    root = tmp_path / "docs"
    root.mkdir()
    (root / "real.txt").write_text("plain", encoding="utf-8")
    (root / "real.dot").write_text("digraph G { a }", encoding="utf-8")
    _symlink_or_skip(root / "real.txt", root / "alias.dot")
    _symlink_or_skip(root / "real.dot", root / "alias.md")

    kinds = {entry.name: entry.kind for entry in Filesystem(root).build_tree()}

    assert kinds["alias.dot"] is FileKind.TEXT
    assert kinds["alias.md"] is FileKind.GRAPHVIZ


def test_symlink_to_unsupported_target_is_omitted(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    (root / "data.bin").write_bytes(b"\x00\x01")
    _symlink_or_skip(root / "data.bin", root / "alias.md")

    assert "alias.md" not in [entry.name for entry in Filesystem(root).list_directory()]


def test_read_enforces_the_kind_of_the_resolved_path(tmp_path: Path) -> None:
    """A symlink named like Markdown must not launder a binary file into text."""
    root = tmp_path / "docs"
    root.mkdir()
    (root / "pic.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    _symlink_or_skip(root / "pic.png", root / "alias.md")

    with pytest.raises(UnsupportedFile):
        Filesystem(root).read_text("alias.md")


def test_open_asset_returns_descriptor_and_size(tmp_path: Path) -> None:
    payload = b"\x89PNG\r\n\x1a\n" * 4
    (tmp_path / "pic.png").write_bytes(payload)

    fs = Filesystem(tmp_path)
    resolved = fs.resolve("pic.png", expect="file")
    descriptor, size = fs.open_asset(resolved, raw_path="pic.png")
    try:
        assert size == len(payload)
        assert os.read(descriptor, size + 1) == payload
    finally:
        os.close(descriptor)


def test_open_asset_rejects_a_missing_file(tmp_path: Path) -> None:
    fs = Filesystem(tmp_path)

    with pytest.raises(PathNotFound):
        fs.open_asset(tmp_path / "missing.png", raw_path="missing.png")


def test_symlink_outside_root_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    outside = tmp_path / "outside.md"
    outside.write_text("# secret", encoding="utf-8")
    _symlink_or_skip(outside, root / "link.md")

    fs = Filesystem(root)

    with pytest.raises(OutsideRoot):
        fs.resolve("link.md", expect="file")
    assert "link.md" not in [entry.name for entry in fs.list_directory()]
    assert "link.md" not in [entry.name for entry in fs.build_tree()]


def test_symlink_to_hidden_target_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    secret_dir = root / ".secret"
    secret_dir.mkdir()
    target = secret_dir / "inside.md"
    target.write_text("# secret", encoding="utf-8")
    _symlink_or_skip(target, root / "visible.md")

    fs = Filesystem(root)

    with pytest.raises(HiddenPath):
        fs.resolve("visible.md", expect="file")
    assert "visible.md" not in [entry.name for entry in fs.list_directory()]


def test_tree_does_not_follow_directory_symlink_cycles(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    (root / "a.md").write_text("x", encoding="utf-8")
    _symlink_or_skip(root, root / "loop")

    tree = Filesystem(root).build_tree()

    assert [entry.name for entry in tree] == ["a.md"]


def test_tree_expands_each_symlink_target_once(tmp_path: Path) -> None:
    """Sibling symlinks to one directory must not multiply the tree.

    The ancestor chain only stops cycles; a DAG of cross links would otherwise
    expand ``k^depth`` nodes before ``max_tree_depth`` cuts it off.
    """
    root = tmp_path / "docs"
    root.mkdir()
    previous = root / "d0"
    previous.mkdir()
    (previous / "leaf.md").write_text("x", encoding="utf-8")
    for index in range(1, 8):
        current = root / f"d{index}"
        current.mkdir()
        (current / "leaf.md").write_text("x", encoding="utf-8")
        _symlink_or_skip(current, previous / "a")
        _symlink_or_skip(current, previous / "b")
        previous = current

    tree = Filesystem(root, max_tree_depth=32).build_tree()

    def count(entries: tuple[Entry, ...]) -> int:
        return sum(1 + count(entry.children) for entry in entries)

    # 8 real directories, 8 leaves, 14 symlink nodes: each target is expanded
    # at most once, so the total stays linear rather than exponential.
    assert count(tree) < 64


def test_tree_lists_a_real_directory_alongside_a_symlink_to_it(
    tmp_path: Path,
) -> None:
    """Deduplication applies to symlinks only; the real directory keeps its children."""
    root = tmp_path / "docs"
    root.mkdir()
    target = root / "a-target"
    target.mkdir()
    (target / "inside.md").write_text("x", encoding="utf-8")
    _symlink_or_skip(target, root / "z-alias")

    tree = Filesystem(root).build_tree()

    by_name = {entry.name: entry for entry in tree}
    assert [child.name for child in by_name["a-target"].children] == ["inside.md"]


def test_unreadable_file_raises_permission_denied(tmp_path: Path) -> None:
    if os.geteuid() == 0:
        pytest.skip("permission checks are bypassed for the superuser")

    path = tmp_path / "secret.md"
    path.write_text("# secret", encoding="utf-8")
    path.chmod(0o000)
    try:
        with pytest.raises(PermissionDenied):
            Filesystem(tmp_path).read_text("secret.md")
    finally:
        path.chmod(0o644)


@pytest.mark.parametrize("name", DEFAULT_DOCUMENT_NAMES)
def test_default_document_detection(tmp_path: Path, name: str) -> None:
    (tmp_path / name).write_text("# default", encoding="utf-8")

    assert Filesystem(tmp_path).default_document() == name


def test_default_document_precedence(tmp_path: Path) -> None:
    for name in reversed(DEFAULT_DOCUMENT_NAMES):
        (tmp_path / name).write_text("# default", encoding="utf-8")
        assert Filesystem(tmp_path).default_document() == name
        (tmp_path / name).unlink()


def test_default_document_absent(tmp_path: Path) -> None:
    (tmp_path / "guide.md").write_text("# guide", encoding="utf-8")

    assert Filesystem(tmp_path).default_document() is None


def test_default_document_ignores_directories(tmp_path: Path) -> None:
    (tmp_path / "README.md").mkdir()

    assert Filesystem(tmp_path).default_document() is None


def test_default_document_ignores_symlink_escape(tmp_path: Path) -> None:
    root = tmp_path / "docs"
    root.mkdir()
    outside = tmp_path / "README.md"
    outside.write_text("# outside", encoding="utf-8")
    _symlink_or_skip(outside, root / "README.md")

    assert Filesystem(root).default_document() is None


def test_read_text_handles_utf8_bom(tmp_path: Path) -> None:
    (tmp_path / "bom.txt").write_bytes(b"\xef\xbb\xbfhello")

    assert Filesystem(tmp_path).read_text("bom.txt") == "hello"


def test_read_text_replaces_invalid_utf8(tmp_path: Path) -> None:
    (tmp_path / "bad.txt").write_bytes(b"hello \xff world")

    assert Filesystem(tmp_path).read_text("bad.txt") == "hello \ufffd world"


def test_read_text_enforces_size_limit(tmp_path: Path) -> None:
    (tmp_path / "big.md").write_text("0123456789", encoding="utf-8")

    with pytest.raises(TextTooLarge):
        Filesystem(tmp_path).read_text("big.md", max_bytes=5)


def test_read_text_rejects_binary_assets(tmp_path: Path) -> None:
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")

    with pytest.raises(UnsupportedFile):
        Filesystem(tmp_path).read_text("image.png")


def test_read_text_rejects_hidden_and_missing_paths(tmp_path: Path) -> None:
    (tmp_path / ".hidden.md").write_text("# hidden", encoding="utf-8")
    fs = Filesystem(tmp_path)

    with pytest.raises(HiddenPath):
        fs.read_text(".hidden.md")
    with pytest.raises(PathNotFound):
        fs.read_text("missing.md")


def test_deep_trees_are_depth_bounded_and_marked_truncated(tmp_path: Path) -> None:
    """Unbounded recursion used to surface as a blank HTTP 500."""
    current = tmp_path
    for index in range(40):
        current = current / f"d{index}"
        current.mkdir()
    (current / "leaf.md").write_text("# leaf", encoding="utf-8")

    filesystem = Filesystem(tmp_path, max_tree_depth=5)
    tree = filesystem.build_tree()

    def walk(entries: tuple[Entry, ...], depth: int = 0) -> int:
        deepest = depth
        for entry in entries:
            if entry.kind is not FileKind.DIRECTORY:
                continue
            assert depth <= filesystem.max_tree_depth, "the depth limit was exceeded"
            if entry.children:
                assert not entry.truncated
                deepest = max(deepest, walk(entry.children, depth + 1))
            else:
                assert entry.truncated, "a cut-off directory should say so"
        return deepest

    assert walk(tree) == 5
    assert "leaf.md" not in str(tree), "nothing below the limit should be listed"


def test_build_tree_is_cached_and_refreshable(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# a", encoding="utf-8")
    filesystem = Filesystem(tmp_path, tree_cache_ttl=60.0)

    first = filesystem.build_tree()
    (tmp_path / "b.md").write_text("# b", encoding="utf-8")
    cached = filesystem.build_tree()

    assert cached is first
    assert [entry.name for entry in cached] == ["a.md"]

    refreshed = filesystem.build_tree(fresh=True)

    assert [entry.name for entry in refreshed] == ["a.md", "b.md"]

    filesystem.invalidate_tree_cache()

    assert [entry.name for entry in filesystem.build_tree()] == ["a.md", "b.md"]


def test_expired_cache_is_rebuilt(tmp_path: Path) -> None:
    (tmp_path / "a.md").write_text("# a", encoding="utf-8")
    filesystem = Filesystem(tmp_path, tree_cache_ttl=0.001)

    filesystem.build_tree()
    (tmp_path / "b.md").write_text("# b", encoding="utf-8")
    time.sleep(0.01)

    assert [entry.name for entry in filesystem.build_tree()] == ["a.md", "b.md"]


def test_inspect_resolves_once_and_reports_the_kind(tmp_path: Path) -> None:
    target = tmp_path / "docs" / "guide.md"
    target.parent.mkdir()
    target.write_text("# guide", encoding="utf-8")
    (tmp_path / "empty").mkdir()
    filesystem = Filesystem(tmp_path)

    resolved, relative, kind = filesystem.inspect("docs/guide.md", expect="file")

    assert resolved == target.resolve()
    assert relative == "docs/guide.md"
    assert kind is FileKind.MARKDOWN

    _, _, directory_kind = filesystem.inspect("empty")

    assert directory_kind is FileKind.DIRECTORY

    (tmp_path / "notes.bin").write_bytes(b"\x00\x01")
    _, notes_relative, notes_kind = filesystem.inspect("notes.bin")

    assert notes_relative == "notes.bin"
    assert notes_kind is FileKind.UNSUPPORTED

    with pytest.raises(InvalidPath):
        filesystem.inspect("docs/../secret.md")


def test_root_relative_path_round_trips_through_list_directory(tmp_path: Path) -> None:
    """The root's relative path used to be ``"."``, which resolve() rejected
    as a hidden component, so the directory index 404-ed."""
    (tmp_path / "a.md").write_text("# a", encoding="utf-8")
    (tmp_path / "docs").mkdir()
    filesystem = Filesystem(tmp_path)

    _, relative, kind = filesystem.inspect("")

    assert relative == ""
    assert kind is FileKind.DIRECTORY
    assert [entry.name for entry in filesystem.list_directory(relative)] == [
        "docs",
        "a.md",
    ]


def test_read_resolved_rejects_non_source_kinds(tmp_path: Path) -> None:
    (tmp_path / "image.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    filesystem = Filesystem(tmp_path)
    resolved = filesystem.resolve("image.png", expect="file")

    with pytest.raises(UnsupportedFile):
        filesystem.read_resolved(resolved, raw_path="image.png")


def test_read_resolved_enforces_the_size_limit(tmp_path: Path) -> None:
    target = tmp_path / "big.md"
    target.write_text("0123456789", encoding="utf-8")
    filesystem = Filesystem(tmp_path)

    with pytest.raises(TextTooLarge):
        filesystem.read_resolved(target.resolve(), raw_path="big.md", max_bytes=5)
