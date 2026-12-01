"""Workspace naming rule (FR-01.01)."""

from __future__ import annotations

import unicodedata

from app.domain.errors import ValidationFailedError

MAX_WORKSPACE_NAME_LENGTH = 100


def normalize_workspace_name(raw: str) -> str:
    """Trim, NFC-normalise and validate a workspace name.

    Runs of whitespace (spaces, tabs, line breaks) collapse to one space. Arabic and Latin text,
    digits and punctuation are allowed. Other control and format
    characters (including bidi overrides such as U+202E) are rejected because they can make two
    different names look identical in an RTL UI.
    """
    # str.split() without arguments splits on Unicode whitespace only; U+200B/U+202E are not
    # whitespace and are therefore still rejected below.
    name = " ".join(unicodedata.normalize("NFC", raw).split())
    if not name:
        raise ValidationFailedError("name is empty", {"field": "name", "rule": "required"})
    if len(name) > MAX_WORKSPACE_NAME_LENGTH:
        raise ValidationFailedError(
            "name too long", {"field": "name", "rule": "maxLength", "max": MAX_WORKSPACE_NAME_LENGTH}
        )
    for ch in name:
        if unicodedata.category(ch) in {"Cc", "Cf", "Cs", "Co", "Cn"}:
            raise ValidationFailedError(
                "name contains a control or invisible character",
                {"field": "name", "rule": "noControlCharacters", "codepoint": f"U+{ord(ch):04X}"},
            )
    return name
