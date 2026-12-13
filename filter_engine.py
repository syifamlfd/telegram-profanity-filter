"""Profanity detection engine with leetspeak and obfuscation normalization."""

from __future__ import annotations

import re
from pathlib import Path

LEET_MAP = str.maketrans({
    "@": "a",
    "4": "a",
    "3": "e",
    "1": "i",
    "0": "o",
    "$": "s",
    "5": "s",
    "7": "t",
    "8": "b",
})

# Collapse 3 or more consecutive identical characters into 1 (e.g. "anjiiing" -> "anjing")
_REPEATED_CHARS_RE = re.compile(r"(.)\1{2,}")
_NON_ALNUM_RE = re.compile(r"[^a-z0-9]+")
_INWORD_BANG_RE = re.compile(r"(?<=[a-z0-9])!(?=[a-z0-9])")


def normalize_token(token: str) -> str:
    """Normalize a single whitespace-delimited token."""
    lowered = token.lower().translate(LEET_MAP)
    lowered = _INWORD_BANG_RE.sub("i", lowered)
    stripped = _NON_ALNUM_RE.sub("", lowered)
    return _REPEATED_CHARS_RE.sub(r"\1", stripped)


def normalize_text(text: str) -> str:
    """Normalize full text into space-separated normalized tokens."""
    if not text:
        return ""
    tokens = [normalize_token(part) for part in text.split()]
    return " ".join(t for t in tokens if t)


class ProfanityFilter:
    """Loads, manages, and matches a list of blocked words or phrases."""

    def __init__(self, words_file: str | Path) -> None:
        self.words_file = Path(words_file)
        self.words: list[str] = []
        self._patterns: list[tuple[str, re.Pattern[str]]] = []
        self.reload()

    def reload(self) -> int:
        """Reload bad words from disk and compile regex patterns."""
        if not self.words_file.exists():
            self.words = []
            self._patterns = []
            return 0

        loaded: list[str] = []
        seen: set[str] = set()
        for raw_line in self.words_file.read_text(encoding="utf-8").splitlines():
            line = raw_line.strip()
            if not line or line.startswith("#"):
                continue
            normalized = normalize_text(line)
            if normalized and normalized not in seen:
                seen.add(normalized)
                loaded.append(normalized)

        self.words = loaded
        self._patterns = [
            (word, re.compile(rf"\b{re.escape(word)}\b"))
            for word in self.words
        ]
        return len(self.words)

    def find_match(self, text: str | None) -> str | None:
        """Return the first matched bad word/phrase in text, or None if clean."""
        if not text:
            return None
        normalized = normalize_text(text)
        if not normalized:
            return None
        for word, pattern in self._patterns:
            if pattern.search(normalized):
                return word
        return None

    def add_word(self, word: str) -> bool:
        """Add a word/phrase to the list and persist it. Returns False if already present."""
        normalized = normalize_text(word)
        if not normalized or normalized in self.words:
            return False

        existing_lines: list[str] = []
        if self.words_file.exists():
            existing_lines = self.words_file.read_text(encoding="utf-8").splitlines()
        existing_lines.append(normalized)
        self.words_file.write_text("\n".join(existing_lines) + "\n", encoding="utf-8")
        self.reload()
        return True

    def remove_word(self, word: str) -> bool:
        """Remove a word/phrase from the list and persist it. Returns False if not found."""
        normalized = normalize_text(word)
        if not normalized or normalized not in self.words:
            return False

        if self.words_file.exists():
            kept_lines: list[str] = []
            for raw_line in self.words_file.read_text(encoding="utf-8").splitlines():
                stripped = raw_line.strip()
                if stripped and not stripped.startswith("#") and normalize_text(stripped) == normalized:
                    continue
                kept_lines.append(raw_line)
            self.words_file.write_text("\n".join(kept_lines) + "\n", encoding="utf-8")

        self.reload()
        return True
