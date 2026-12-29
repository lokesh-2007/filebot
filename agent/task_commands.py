"""Translate narrow everyday tasks into reviewable CMD proposals without an LLM."""
from __future__ import annotations

import re


def command_for_task(prompt: str) -> str | None:
    """Return a deterministic command for a supported task, never execute it."""
    value = prompt.strip().rstrip(".?!").casefold()
    tasks = {
        "show my ip address": "ipconfig",
        "what is my ip address": "ipconfig",
        "show system information": "systeminfo",
        "show running processes": "tasklist",
        "who am i": "whoami",
    }
    if value in tasks:
        return tasks[value]
    match = re.fullmatch(
        r"(?:please\s+)?install\s+(?:(?:the\s+)?python\s+(?:package|library)\s+)?"
        r"([a-z0-9][a-z0-9._-]{0,99})(?:\s+(?:python\s+)?(?:package|library))?",
        value,
    )
    if match:
        return "python -m pip install --user --only-binary=:all: -- " + match[1]
    return None
