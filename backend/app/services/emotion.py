from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True)
class EmotionDef:
    key: str
    name: str
    priority: int
    order: int
    keywords: tuple[str, ...]
    color_light: str
    color_dark: str


def suggest(text: str, emotions: list[EmotionDef], negations: list[str]) -> dict:
    """Longest-match keyword scan.

    A hit is voided when a negation ends within two characters before the keyword.
    Voiding a hit does not flip it to the opposite emotion.
    """
    items: list[tuple[str, EmotionDef]] = []
    for emotion in emotions:
        for keyword in emotion.keywords:
            keyword = keyword.strip()
            if keyword:
                items.append((keyword, emotion))
    items.sort(key=lambda item: (-len(item[0]), item[1].priority, item[1].order, item[0]))
    negation_words = sorted({word.strip() for word in negations if word.strip()}, key=len, reverse=True)

    hits: list[dict] = []
    voided: list[dict] = []
    index = 0
    length = len(text)
    while index < length:
        found: tuple[str, EmotionDef] | None = None
        for keyword, emotion in items:
            if text.startswith(keyword, index):
                found = (keyword, emotion)
                break
        if found is None:
            index += 1
            continue
        keyword, emotion = found
        end = index + len(keyword)
        if _negated(text, index, negation_words):
            voided.append(
                {"keyword": keyword, "start": index, "end": end, "emotion_key": emotion.key, "voided": True}
            )
        else:
            hits.append(
                {
                    "keyword": keyword,
                    "start": index,
                    "end": end,
                    "emotion_key": emotion.key,
                    "emotion_name": emotion.name,
                    "priority": emotion.priority,
                    "order": emotion.order,
                }
            )
        index = end

    buckets: dict[str, dict] = {}
    for hit in hits:
        bucket = buckets.get(hit["emotion_key"])
        if bucket is None:
            bucket = {
                "key": hit["emotion_key"],
                "name": hit["emotion_name"],
                "priority": hit["priority"],
                "order": hit["order"],
                "count": 0,
                "keywords": [],
            }
            buckets[hit["emotion_key"]] = bucket
        bucket["count"] += 1
        bucket["keywords"].append(hit["keyword"])
    candidates = sorted(buckets.values(), key=lambda item: (item["priority"], -item["count"], item["order"]))
    primary = candidates[0]["key"] if candidates else ""
    return {
        "primary": primary,
        "ambiguous": len(candidates) > 1,
        "candidates": candidates,
        "hits": hits,
        "voided": voided,
    }


def _negated(text: str, start: int, negations: list[str]) -> bool:
    earliest = max(0, start - 2)
    for end in range(start, earliest - 1, -1):
        for word in negations:
            begin = end - len(word)
            if begin >= 0 and text[begin:end] == word:
                return True
    return False


def first_sentence(text: str, limit: int = 30) -> str:
    """Deterministic cut of the first sentence. Not a summary model."""
    cleaned = " ".join(text.replace("\n", " ").split())
    if not cleaned:
        return ""
    cut = len(cleaned)
    for index, char in enumerate(cleaned):
        if char in "。？！?!":
            cut = index + 1
            break
    snippet = cleaned[:cut]
    if len(snippet) > limit:
        snippet = snippet[:limit]
    return snippet
