from __future__ import annotations

import re
from dataclasses import dataclass


_SCENE_HEADING = re.compile(
    r"^\s*(?:\d+\s+)?(?:INT\.?|EXT\.?|I/E\.?|INT/EXT\.?|EXT/INT\.?)\s+(.+?)\s*$",
    re.IGNORECASE,
)
_TIME_OF_DAY = re.compile(
    r"\s+-\s+(?=(?:DAY|NIGHT|DAWN|DUSK|MORNING|EVENING|LATER|CONTINUOUS|"
    r"SAME TIME|MOMENTS LATER)\b)",
    re.IGNORECASE,
)
_PROPS = (
    "bag", "book", "bottle", "briefcase", "camera", "cup", "cigarette",
    "glass", "gun", "keys", "knife", "laptop", "letter", "lighter",
    "mug", "newspaper", "phone", "photograph", "remote", "ring",
    "suitcase", "tablet", "umbrella", "wallet", "watch",
)
_COSTUME = (
    "boots", "cap", "coat", "dress", "earrings", "gloves", "hat",
    "hoodie", "jacket", "jeans", "necklace", "pants", "scarf", "shirt",
    "shoes", "skirt", "suit", "sweater", "tie", "trousers", "uniform",
    "wig",
)


@dataclass(frozen=True)
class ScreenplayScene:
    scene_id: str
    heading: str
    location: str
    props: list[str]
    costume: list[str]


def _mentioned_terms(text: str, terms: tuple[str, ...]) -> list[str]:
    found = {
        term
        for term in terms
        if re.search(rf"\b{re.escape(term)}(?:s|es)?\b", text, re.IGNORECASE)
    }
    return sorted(found)


def parse_screenplay_scenes(text: str) -> list[ScreenplayScene]:
    """Split screenplay text at scene headings and list explicit vocabulary matches."""
    headings: list[tuple[int, str, str]] = []
    lines = text.splitlines()
    for index, line in enumerate(lines):
        match = _SCENE_HEADING.fullmatch(line)
        if match:
            heading = line.strip()
            location = _TIME_OF_DAY.split(match.group(1).strip(), maxsplit=1)[0].strip()
            headings.append((index, heading, location))

    scenes: list[ScreenplayScene] = []
    for order, (line_index, heading, location) in enumerate(headings):
        next_line_index = headings[order + 1][0] if order + 1 < len(headings) else len(lines)
        scene_text = "\n".join(lines[line_index + 1:next_line_index])
        scenes.append(
            ScreenplayScene(
                scene_id=f"scene_{order + 1:03}",
                heading=heading,
                location=location,
                props=_mentioned_terms(scene_text, _PROPS),
                costume=_mentioned_terms(scene_text, _COSTUME),
            )
        )
    return scenes
