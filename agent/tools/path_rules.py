"""Pure Windows-safe checks for a single new file or folder name.

Kept free of filesystem access so it runs on every platform. Callers apply it to the
leaf name only; directory containment is still enforced by path_is_within_roots.
"""
from __future__ import annotations

import re

MAX_NAME_LENGTH = 255
_RESERVED = {"con", "prn", "aux", "nul"} | {f"com{i}" for i in range(1, 10)} | {f"lpt{i}" for i in range(1, 10)}
_FORBIDDEN_CHARS = re.compile(r'[<>:"/\\|?*\x00-\x1f]')


def leaf_name_problem(name: str) -> str | None:
    """Return a user-facing reason the name is unsafe on Windows, or None if it is acceptable."""
    if not name or name in {".", ".."}:
        return "Provide a filename, not only a folder"
    if _FORBIDDEN_CHARS.search(name):
        return "File names cannot contain < > : \" / \\ | ? * or control characters"
    if name != name.rstrip(" ."):
        return "File names cannot end with a dot or a space on Windows"
    if len(name) > MAX_NAME_LENGTH:
        return "That file name is too long"
    # Reserved device names are reserved even with an extension (CON.txt), and case-insensitively.
    stem = name.split(".", 1)[0].strip().casefold()
    if stem in _RESERVED:
        return f"{name.split('.', 1)[0]} is a reserved Windows name"
    return None


def trash_entry_name(original: str, stamp: str, token: str) -> str:
    """Name for an entry in .filebot_trash: ``<stamp>-<token>-<original>``, always within the name limit.

    The original stem is shortened (never the extension) when the prefix would push the name past
    MAX_NAME_LENGTH, so a long file can still be moved to the trash on Windows.
    """
    prefix = f"{stamp}-{token}-"
    budget = MAX_NAME_LENGTH - len(prefix)
    if len(original) <= budget:
        return prefix + original
    stem, dot, extension = original.rpartition(".")
    if not dot or not stem:
        stem, extension, dot = original, "", ""
    suffix = (dot + extension) if dot else ""
    if len(suffix) >= budget:  # a pathological extension: keep only what fits
        return prefix + original[:budget]
    return prefix + stem[: budget - len(suffix)] + suffix
