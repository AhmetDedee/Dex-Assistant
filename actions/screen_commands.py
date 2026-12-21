"""Explicit voice commands that enable one-shot screen analysis."""

from __future__ import annotations

import re
import unicodedata


SCREEN_COMMANDS = {
    "ekrandaki soruyu coz": "solve",
    "dex ekrandaki soruyu coz": "solve",
    "dex soruyu coz": "solve",
    "ekrandaki sorulari coz": "solve",
    "ekrani analiz et": "analyze",
    "dex ekrandaki sorular": "solve",
    "dex ekrandaki sorulari": "solve",
    "dex ekrandaki sorulari coz": "solve",
    "dex sorulari coz": "solve",
    "dex ekrandakini coz": "solve",
    "dex ekrani analiz et": "analyze",
}


def normalize_screen_command(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", str(text or "").lower())
    normalized = "".join(char for char in normalized if not unicodedata.combining(char))
    normalized = normalized.replace("ı", "i")
    normalized = re.sub(r"[^\w\s]", " ", normalized)
    return " ".join(normalized.split())


def get_screen_command_action(text: str) -> str | None:
    return SCREEN_COMMANDS.get(normalize_screen_command(text))


def is_screen_command_prefix(text: str) -> bool:
    normalized = normalize_screen_command(text)
    return bool(normalized) and any(
        command.startswith(normalized) for command in SCREEN_COMMANDS
    )
