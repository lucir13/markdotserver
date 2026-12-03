# SPDX-FileCopyrightText: 2026 Alexey Agafonov
# SPDX-License-Identifier: MIT
"""Read-only filesystem access confined to the documentation root."""

from __future__ import annotations

import os
import re
import threading
import time
from dataclasses import dataclass, replace
from enum import StrEnum
from pathlib import Path, PurePosixPath
from typing import Any, Literal

__all__ = [
    "ASSET_KINDS",
    "DEFAULT_DOCUMENT_NAMES",
    "DOCUMENT_KINDS",
    "SOURCE_KINDS",
    "Entry",
    "FileKind",
    "Filesystem",
    "FilesystemError",
    "HiddenPath",
    "InvalidPath",
    "NotADirectory",
    "NotAFile",
    "OutsideRoot",
    "PathNotFound",
    "PermissionDenied",
    "TextTooLarge",
    "UnsupportedFile",
    "is_asset",
    "is_document",
    "is_source",
    "kind_for_name",
    "kind_for_path",
]


class FileKind(StrEnum):
    """The rendering class of a visible path."""

    MARKDOWN = "markdown"
    GRAPHVIZ = "graphviz"
    SVG = "svg"
    IMAGE = "image"
    TEXT = "text"
    DIRECTORY = "directory"
    UNSUPPORTED = "unsupported"


_EXTENSION_KINDS: dict[str, FileKind] = {
    ".md": FileKind.MARKDOWN,
    ".markdown": FileKind.MARKDOWN,
    ".dot": FileKind.GRAPHVIZ,
    ".gv": FileKind.GRAPHVIZ,
    ".svg": FileKind.SVG,
    ".png": FileKind.IMAGE,
    ".jpg": FileKind.IMAGE,
    ".jpeg": FileKind.IMAGE,
    ".gif": FileKind.IMAGE,
    ".webp": FileKind.IMAGE,
    ".txt": FileKind.TEXT,
}

DOCUMENT_KINDS = frozenset(
    {
        FileKind.MARKDOWN,
        FileKind.GRAPHVIZ,
        FileKind.SVG,
        FileKind.IMAGE,
        FileKind.TEXT,
    }
)
SOURCE_KINDS = frozenset(
    {FileKind.MARKDOWN, FileKind.GRAPHVIZ, FileKind.SVG, FileKind.TEXT}
)
ASSET_KINDS = frozenset({FileKind.SVG, FileKind.IMAGE})

DEFAULT_DOCUMENT_NAMES = ("README.md", "readme.md", "index.md", "INDEX.md")

_DRIVE_RE = re.compile(r"^[A-Za-z]:")

#: ``O_NOFOLLOW`` is absent on Windows, where symlinks need a privilege anyway.
_O_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)

#: A backslash separates path components only on Windows. Everywhere else it is
#: an ordinary filename character, so rejecting it would make perfectly legal
#: files unreachable even though the tree lists them.
_BACKSLASH_IS_SEPARATOR = os.sep == "\\"

_DEFAULT_MAX_TREE_DEPTH = 32
_DEFAULT_TREE_CACHE_TTL = 2.0


class FilesystemError(Exception):
    """Base class for filesystem access failures with an HTTP status hint."""

    status_code = 500


class InvalidPath(FilesystemError):
    """The requested path is malformed."""

    status_code = 400


class PathNotFound(FilesystemError):
    """The requested path does not exist."""

    status_code = 404


class OutsideRoot(FilesystemError):
    """The requested path resolves outside the documentation root."""

    status_code = 404


class HiddenPath(FilesystemError):
    """The requested path is hidden or resolves through a hidden component."""

    status_code = 404


class NotAFile(FilesystemError):
    """A file was expected but the path is not a regular file."""

    status_code = 404


class NotADirectory(FilesystemError):
    """A directory was expected but the path is not a directory."""

    status_code = 404


class UnsupportedFile(FilesystemError):
    """The path has a kind that is not allowed for the requested operation."""

    status_code = 404


class PermissionDenied(FilesystemError):
    """The process is not permitted to read the path."""

    status_code = 403


class TextTooLarge(FilesystemError):
    """A text document exceeds the configured size limit."""

    status_code = 413


def kind_for_name(name: str) -> FileKind:
    """Return the kind implied by a path's suffix, ignoring case."""
    suffix = PurePosixPath(name).suffix.lower()
    return _EXTENSION_KINDS.get(suffix, FileKind.UNSUPPORTED)


def kind_for_path(path: Path) -> FileKind:
    """Return the kind of an existing path, including directories."""
    try:
        if path.is_dir():
            return FileKind.DIRECTORY
        if path.is_file():
            return kind_for_name(path.name)
    except OSError:
        return FileKind.UNSUPPORTED
    return FileKind.UNSUPPORTED


def is_document(kind: FileKind) -> bool:
    """Return whether the kind can be displayed in the content pane."""
    return kind in DOCUMENT_KINDS


def is_source(kind: FileKind) -> bool:
    """Return whether plain-text source mode is available for the kind."""
    return kind in SOURCE_KINDS


def is_asset(kind: FileKind) -> bool:
    """Return whether the kind can be served directly as a binary asset."""
    return kind in ASSET_KINDS


@dataclass(frozen=True, slots=True)
class Entry:
    """One visible node in the directory tree."""

    name: str
    path: str
    kind: FileKind
    children: tuple[Entry, ...] = ()
    truncated: bool = False

    def to_dict(self) -> dict[str, Any]:
        """Return a JSON-safe representation for the tree API."""
        data: dict[str, Any] = {
            "name": self.name,
            "path": self.path,
            "kind": self.kind.value,
        }
        if self.kind is FileKind.DIRECTORY:
            data["children"] = [child.to_dict() for child in self.children]
            if self.truncated:
                data["truncated"] = True
        return data


@dataclass(frozen=True, slots=True)
class _ScanEntry:
    """A listed entry plus the canonical path it was resolved to."""

    entry: Entry
    resolved: Path
    is_symlink: bool = False


def _path_parts(raw_path: str) -> tuple[str, ...]:
    """Split and validate a route-supplied POSIX path into components."""
    if "\x00" in raw_path:
        raise InvalidPath("path contains a null byte")
    if _BACKSLASH_IS_SEPARATOR and "\\" in raw_path:
        raise InvalidPath("backslashes are not allowed in paths")
    if raw_path.startswith("/") or _DRIVE_RE.match(raw_path):
        raise InvalidPath("absolute paths are not allowed")

    parts = tuple(part for part in raw_path.split("/") if part)
    if any(part == ".." for part in parts):
        raise InvalidPath("parent path components are not allowed")
    return parts


def _reject_hidden(parts: tuple[str, ...]) -> None:
    if any(part.startswith(".") for part in parts):
        raise HiddenPath("hidden paths are not accessible")


def _entry_sort_key(item: _ScanEntry) -> tuple[bool, str, str]:
    entry = item.entry
    return (entry.kind is not FileKind.DIRECTORY, entry.name.casefold(), entry.name)


class Filesystem:
    """Read-only access to a validated documentation root."""

    def __init__(
        self,
        root: str | Path,
        *,
        max_tree_depth: int = _DEFAULT_MAX_TREE_DEPTH,
        tree_cache_ttl: float = _DEFAULT_TREE_CACHE_TTL,
    ) -> None:
        try:
            resolved = Path(root).expanduser().resolve(strict=True)
        except FileNotFoundError as exc:
            raise PathNotFound(f"documentation root does not exist: {root}") from exc
        except OSError as exc:
            raise InvalidPath(
                f"cannot resolve documentation root {root}: {exc}"
            ) from exc
        if not resolved.is_dir():
            raise NotADirectory(f"documentation root is not a directory: {resolved}")
        self.root = resolved
        self.max_tree_depth = max(1, int(max_tree_depth))
        self.tree_cache_ttl = float(tree_cache_ttl)
        self._tree_lock = threading.Lock()
        self._tree_cache: tuple[float, tuple[Entry, ...]] | None = None

    def relative_path(self, path: Path) -> str:
        """Return a resolved path as a POSIX-style path relative to the root.

        The root itself is spelled ``""``. ``Path.relative_to`` yields ``"."``
        for it, and feeding that back through ``resolve`` would reject it as a
        hidden component, 404-ing the root directory listing.
        """
        if path == self.root:
            return ""
        return path.relative_to(self.root).as_posix()

    def resolve(
        self,
        raw_path: str,
        *,
        expect: Literal["file", "directory"] | None = None,
    ) -> Path:
        """Resolve a route path, rejecting traversal, hidden names and escapes."""
        parts = _path_parts(raw_path)
        _reject_hidden(parts)

        candidate = self.root.joinpath(*parts)
        try:
            resolved = candidate.resolve(strict=True)
        except FileNotFoundError as exc:
            raise PathNotFound(f"path does not exist: {raw_path}") from exc
        except PermissionError as exc:
            raise PermissionDenied(f"permission denied: {raw_path}") from exc
        except RuntimeError as exc:
            raise InvalidPath(f"cannot resolve path: {raw_path}") from exc
        except OSError as exc:
            raise InvalidPath(f"cannot resolve path: {raw_path}") from exc

        if not resolved.is_relative_to(self.root):
            raise OutsideRoot(f"path is outside the documentation root: {raw_path}")
        _reject_hidden(resolved.relative_to(self.root).parts)

        if expect == "file" and not resolved.is_file():
            raise NotAFile(f"not a file: {raw_path}")
        if expect == "directory" and not resolved.is_dir():
            raise NotADirectory(f"not a directory: {raw_path}")
        return resolved

    def inspect(
        self,
        raw_path: str,
        *,
        expect: Literal["file", "directory"] | None = None,
    ) -> tuple[Path, str, FileKind]:
        """Resolve once and return the canonical path, relative path and kind.

        Routes use this instead of calling :meth:`resolve` and then re-deriving
        the kind, which would stat the same path several times.
        """
        resolved = self.resolve(raw_path, expect=expect)
        return resolved, self.relative_path(resolved), kind_for_path(resolved)

    def list_directory(self, raw_path: str = "") -> list[Entry]:
        """Return the visible, sorted entries of one directory."""
        directory = self.resolve(raw_path, expect="directory")
        prefix = "" if directory == self.root else self.relative_path(directory)
        return [item.entry for item in self._list(directory, prefix)]

    def build_tree(self, *, fresh: bool = False) -> tuple[Entry, ...]:
        """Return the complete visible tree below the root.

        The result is cached for ``tree_cache_ttl`` seconds because rebuilding it
        stats every visible file. Pass ``fresh=True`` to force a rescan, or call
        :meth:`invalidate_tree_cache` to make the next normal build rescan.
        """
        with self._tree_lock:
            cached = self._tree_cache
            if (
                not fresh
                and cached is not None
                and (time.monotonic() - cached[0]) < self.tree_cache_ttl
            ):
                return cached[1]
            tree = self._build_tree(
                self.root, "", frozenset({self.root}), 0, {self.root}
            )
            self._tree_cache = (time.monotonic(), tree)
            return tree

    def invalidate_tree_cache(self) -> None:
        """Drop the cached tree so the next build rescans the root."""
        with self._tree_lock:
            self._tree_cache = None

    def default_document(self) -> str | None:
        """Return the preferred default document path, if one exists."""
        for name in DEFAULT_DOCUMENT_NAMES:
            try:
                self.resolve(name, expect="file")
            except FilesystemError:
                continue
            return name
        return None

    def read_text(self, raw_path: str, *, max_bytes: int | None = None) -> str:
        """Read a Markdown, Graphviz, SVG or text file as decoded UTF-8."""
        path = self.resolve(raw_path, expect="file")
        return self.read_resolved(path, raw_path=raw_path, max_bytes=max_bytes)

    def read_resolved(
        self,
        path: Path,
        *,
        raw_path: str,
        max_bytes: int | None = None,
    ) -> str:
        """Read an already-resolved path, enforcing the kind and size limits."""
        # The kind is taken from the resolved path's own name, not the caller's
        # label, so a symlink named ``notes.md`` pointing at ``script.dot`` is
        # treated as what it resolves to.
        if kind_for_name(path.name) not in SOURCE_KINDS:
            raise UnsupportedFile(f"not a text document: {raw_path}")
        return self._read_bytes(path, raw_path, max_bytes=max_bytes)

    def open_asset(self, path: Path, *, raw_path: str) -> tuple[int, int]:
        """Open an already-resolved asset and return ``(descriptor, size)``.

        The caller owns the descriptor. Like text reads, the open uses
        ``O_NOFOLLOW`` so the final component cannot be swapped for a symlink
        between resolution and opening.
        """
        descriptor = self._open_nofollow(path, raw_path)
        try:
            return descriptor, os.fstat(descriptor).st_size
        except OSError as exc:
            os.close(descriptor)
            raise PathNotFound(f"path does not exist: {raw_path}") from exc

    def _open_nofollow(self, path: Path, raw_path: str) -> int:
        # Opening by descriptor with O_NOFOLLOW closes the window between
        # resolving the path and reading it: if the final component is swapped
        # for a symlink in between, the open fails instead of following it.
        try:
            return os.open(path, os.O_RDONLY | _O_NOFOLLOW)
        except PermissionError as exc:
            raise PermissionDenied(f"permission denied: {raw_path}") from exc
        except OSError as exc:
            raise PathNotFound(f"path does not exist: {raw_path}") from exc

    def _read_bytes(self, path: Path, raw_path: str, *, max_bytes: int | None) -> str:
        descriptor = self._open_nofollow(path, raw_path)

        try:
            size = os.fstat(descriptor).st_size
            if max_bytes is not None and size > max_bytes:
                raise TextTooLarge(f"text file exceeds {max_bytes} bytes: {raw_path}")
            with os.fdopen(descriptor, "rb") as stream:
                descriptor = -1
                if max_bytes is None:
                    data = stream.read()
                else:
                    data = stream.read(max_bytes + 1)
        except PermissionError as exc:
            raise PermissionDenied(f"permission denied: {raw_path}") from exc
        except OSError as exc:
            raise PathNotFound(f"path does not exist: {raw_path}") from exc
        finally:
            if descriptor >= 0:
                os.close(descriptor)

        if max_bytes is not None and len(data) > max_bytes:
            # The file grew between the stat and the read.
            raise TextTooLarge(f"text file exceeds {max_bytes} bytes: {raw_path}")

        return data.decode("utf-8-sig", errors="replace")

    def _list(self, directory: Path, prefix: str) -> list[_ScanEntry]:
        items: list[_ScanEntry] = []
        try:
            with os.scandir(directory) as iterator:
                for entry in iterator:
                    item = self._make_entry(entry, prefix)
                    if item is not None:
                        items.append(item)
        except PermissionError as exc:
            raise PermissionDenied(f"permission denied: {prefix or '.'}") from exc
        except OSError as exc:
            raise PathNotFound(
                f"cannot list directory: {prefix or '.'}: {exc}"
            ) from exc
        items.sort(key=_entry_sort_key)
        return items

    def _build_tree(
        self,
        directory: Path,
        prefix: str,
        ancestors: frozenset[Path],
        depth: int,
        expanded: set[Path],
    ) -> tuple[Entry, ...]:
        entries: list[Entry] = []
        for item in self._list(directory, prefix):
            entry = item.entry
            if entry.kind is not FileKind.DIRECTORY:
                entries.append(entry)
                continue
            if depth >= self.max_tree_depth:
                # Stop descending but keep the node visible and honest about it,
                # so neither this function nor the template macro can recurse
                # without bound.
                entries.append(replace(entry, truncated=True))
                continue
            resolved = item.resolved
            if resolved in ancestors:
                continue
            if item.is_symlink and resolved in expanded:
                # The ancestor chain only stops cycles. Sibling symlinks to the
                # same directory form a DAG whose expansion multiplies at every
                # level, so a target any walk already expanded is shown but not
                # descended into again.
                entries.append(replace(entry, truncated=True))
                continue
            expanded.add(resolved)
            children = self._build_tree(
                resolved, entry.path, ancestors | {resolved}, depth + 1, expanded
            )
            entries.append(replace(entry, children=children))
        return tuple(entries)

    def _make_entry(self, item: os.DirEntry[str], prefix: str) -> _ScanEntry | None:
        name = item.name
        if name.startswith("."):
            return None

        try:
            is_symlink = item.is_symlink()
            if is_symlink:
                # Only a symlink can escape the root or hide behind a dotted
                # component, so only symlinks pay for a full realpath.
                resolved = Path(item.path).resolve(strict=True)
                if not resolved.is_relative_to(self.root):
                    return None
                relative = resolved.relative_to(self.root)
                if any(part.startswith(".") for part in relative.parts):
                    return None
                is_dir = resolved.is_dir()
                is_file = resolved.is_file()
                # The link advertises what it resolves to: the view routes
                # classify the resolved path, so the tree must agree or it
                # would promise a diagram and deliver text (or vice versa).
                target_name = resolved.name
            else:
                # The scanned directory is already canonical and visible, so a
                # non-symlink child inherits both properties. ``is_dir`` and
                # ``is_file`` use ``d_type`` here and cost no extra syscall.
                resolved = Path(item.path)
                is_dir = item.is_dir(follow_symlinks=False)
                is_file = item.is_file(follow_symlinks=False)
                target_name = name
        except OSError:
            return None

        if is_dir:
            kind = FileKind.DIRECTORY
        elif is_file:
            kind = kind_for_name(target_name)
            if kind is FileKind.UNSUPPORTED:
                return None
        else:
            return None

        entry_path = f"{prefix}/{name}" if prefix else name
        return _ScanEntry(
            Entry(name=name, path=entry_path, kind=kind),
            resolved,
            is_symlink=is_symlink,
        )
