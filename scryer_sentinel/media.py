"""Identical-content block reason parsing and optional library file checks."""

from __future__ import annotations

import os
import re
from dataclasses import dataclass

IDENTICAL_CONTENT_RE = re.compile(
    r"destination exists with identical contents(?:\s*\((\d+)\s*bytes\))?",
    re.IGNORECASE,
)


@dataclass(frozen=True)
class IdenticalContentMatch:
    matched: bool
    size_bytes: int | None
    reason: str


@dataclass(frozen=True)
class FileVerification:
    checked: bool
    exists: bool
    size_matches: bool | None
    path: str | None
    detail: str

    @property
    def ok(self) -> bool:
        if not self.checked:
            return True
        return self.exists and (self.size_matches is not False)

    @property
    def verified_non_empty(self) -> bool:
        if not self.checked or not self.exists or not self.path:
            return False
        try:
            return os.path.isfile(self.path) and os.path.getsize(self.path) > 0
        except OSError:
            return False


def parse_identical_content_reason(reason: str | None) -> IdenticalContentMatch:
    text = reason or ""
    match = IDENTICAL_CONTENT_RE.search(text)
    if not match:
        return IdenticalContentMatch(matched=False, size_bytes=None, reason=text)
    size = int(match.group(1)) if match.group(1) else None
    return IdenticalContentMatch(matched=True, size_bytes=size, reason=text)


def reasons_include_identical_content(reasons: list[str]) -> IdenticalContentMatch:
    for reason in reasons:
        parsed = parse_identical_content_reason(reason)
        if parsed.matched:
            return parsed
    return IdenticalContentMatch(matched=False, size_bytes=None, reason="")


def verify_library_file(
    media_root: str,
    expected_size: int | None,
    torrent_name: str = "",
    title_name: str = "",
) -> FileVerification:
    if not media_root:
        return FileVerification(
            checked=False,
            exists=False,
            size_matches=None,
            path=None,
            detail="MEDIA_ROOT is not mounted; skipped on-disk verification",
        )
    if not os.path.isdir(media_root):
        return FileVerification(
            checked=True,
            exists=False,
            size_matches=None,
            path=None,
            detail=f"MEDIA_ROOT {media_root} is not a directory",
        )
    if expected_size is None:
        found = _find_named_file(media_root, torrent_name, title_name)
        if found:
            return FileVerification(
                checked=True,
                exists=True,
                size_matches=None,
                path=found,
                detail=f"found library file {found}; block reason did not report a byte size",
            )
        return FileVerification(
            checked=True,
            exists=False,
            size_matches=None,
            path=None,
            detail="block reason did not report a byte size and no matching library file was found",
        )

    named = _find_named_file(media_root, torrent_name, title_name)
    if named and os.path.isfile(named):
        actual = os.path.getsize(named)
        matches = actual == expected_size
        return FileVerification(
            checked=True,
            exists=True,
            size_matches=matches,
            path=named,
            detail=(
                f"library file {named} is {actual} bytes; expected {expected_size}"
                if not matches
                else f"library file {named} matches {expected_size} bytes"
            ),
        )

    sized = _find_file_with_size(media_root, expected_size)
    if sized:
        return FileVerification(
            checked=True,
            exists=True,
            size_matches=True,
            path=sized,
            detail=f"found library file {sized} with matching size {expected_size} bytes",
        )
    return FileVerification(
        checked=True,
        exists=False,
        size_matches=False,
        path=None,
        detail=f"no file under {media_root} matched {expected_size} bytes",
    )


def _needles(torrent_name: str, title_name: str) -> list[str]:
    values = []
    for raw in (torrent_name, title_name):
        text = (raw or "").strip().lower()
        if text:
            values.append(text)
            stem = os.path.splitext(text)[0]
            if stem and stem not in values:
                values.append(stem)
    return values


def _find_named_file(media_root: str, torrent_name: str, title_name: str) -> str | None:
    needles = _needles(torrent_name, title_name)
    if not needles:
        return None
    for dirpath, _dirnames, filenames in os.walk(media_root):
        for filename in filenames:
            lowered = filename.lower()
            if any(needle in lowered or lowered in needle for needle in needles):
                return os.path.join(dirpath, filename)
    return None


def _find_file_with_size(media_root: str, expected_size: int) -> str | None:
    for dirpath, _dirnames, filenames in os.walk(media_root):
        for filename in filenames:
            path = os.path.join(dirpath, filename)
            try:
                if os.path.isfile(path) and os.path.getsize(path) == expected_size:
                    return path
            except OSError:
                continue
    return None
