"""Mask credentials in text returned to an LLM (logs, health output, commands)."""
import re

MASK = '[REDACTED]'
_KEYS = r'(?:pass(?:word|wd)?|pwd|secret|token|api[_-]?key|access[_-]?key|private[_-]?key|authorization|credentials?)'
_PATTERNS = (
    # scheme://user:password@host
    (re.compile(r'(?P<prefix>\b[a-z][a-z0-9+.-]*://[^\s:/@]+:)[^\s@/]+(?=@)', re.IGNORECASE), r'\g<prefix>' + MASK),
    # Authorization: Bearer/Basic <credential>
    (re.compile(r'(?P<prefix>\b(?:bearer|basic)\s+)[A-Za-z0-9._~+/=-]{8,}', re.IGNORECASE), r'\g<prefix>' + MASK),
    # KEY=value, key: value, "key": "value" (key containing a sensitive word)
    (re.compile(r'(?P<prefix>\b[\w.-]*' + _KEYS + r'[\w.-]*\b["\']?\s*[:=]\s*["\']?)'
                r'(?!' + re.escape(MASK) + r')[^\s"\',;&]+', re.IGNORECASE), r'\g<prefix>' + MASK),
    # --password value / --requirepass value (CLI flags only, so prose is not masked)
    (re.compile(r'(?P<prefix>(?<!\S)--?[\w-]*' + _KEYS + r'[\w-]*\s+)(?!-)[^\s"\']+', re.IGNORECASE),
     r'\g<prefix>' + MASK),
)


def redact(text: str) -> tuple[str, int]:
    """Return the masked text and the number of replacements made."""
    total = 0
    for pattern, replacement in _PATTERNS:
        text, count = pattern.subn(replacement, text)
        total += count
    return text, total
