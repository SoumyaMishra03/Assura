"""Shared filename sanitisation helpers (never trust client-supplied paths)."""

from __future__ import annotations

from pathlib import PurePath, PureWindowsPath


def clean_filename(filename: str | None) -> str:
    """Return only the final filename component (never a client path)."""

    raw = (filename or "").strip()
    if not raw:
        return "document"
    # Handle both POSIX and Windows separators from browser clients.
    name = PureWindowsPath(raw).name
    name = PurePath(name).name
    name = "".join(ch for ch in name if ch.isprintable() and ch not in '<>:"|?*').strip()
    name = name.lstrip(".") or "document"
    return name[:255]
