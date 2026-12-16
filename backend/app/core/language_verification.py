import re


_LANGUAGE_PATTERNS = {
    "telugu": re.compile(r"(?<![a-z])(?:te|telugu)(?![a-z])", re.IGNORECASE),
    "hindi": re.compile(r"(?<![a-z])(?:hi|hindi)(?![a-z])", re.IGNORECASE),
    "hinglish": re.compile(r"(?<![a-z])hinglish(?![a-z])", re.IGNORECASE),
}


def human_verification_language(language: str | None) -> str | None:
    if not isinstance(language, str):
        return None
    for label, pattern in _LANGUAGE_PATTERNS.items():
        if pattern.search(language.strip()):
            return label
    return None
