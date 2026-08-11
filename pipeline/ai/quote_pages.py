"""旧主笔赛评引用的分 P 回填工具（纯函数，可独立测试）。"""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any


def normalise(text: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(text or "").lower())


def _grams(text: str, size: int = 3) -> set[str]:
    return {text[i : i + size] for i in range(max(0, len(text) - size + 1))}


def quote_score(quote: str, transcript: str) -> float:
    query = normalise(quote)
    content = normalise(transcript)
    if not query or not content:
        return 0.0
    if query in content:
        return 1.0
    query_grams = _grams(query)
    if not query_grams:
        return 0.0
    return len(query_grams & _grams(content)) / len(query_grams)


def match_quote_page(
    quote: str,
    page_texts: dict[int, str],
    *,
    min_score: float = 0.55,
    min_margin: float = 0.12,
) -> tuple[int, float, float] | None:
    ranked = sorted(
        ((quote_score(quote, text), page) for page, text in page_texts.items()),
        reverse=True,
    )
    if not ranked:
        return None
    score, page = ranked[0]
    second = ranked[1][0] if len(ranked) > 1 else 0.0
    margin = score - second
    if score < min_score or margin < min_margin:
        return None
    return page, score, margin


def load_main_speaker_text(path: Path) -> str:
    raw = json.loads(path.read_text(encoding="utf-8"))
    segments = raw if isinstance(raw, list) else (raw.get("segments") or [])
    durations: dict[str, int] = {}
    for segment in segments:
        speaker = str(segment.get("speaker") or "?")
        durations[speaker] = durations.get(speaker, 0) + max(
            0, (segment.get("end_ms") or 0) - (segment.get("start_ms") or 0)
        )
    main = max(durations, key=durations.get) if durations else "?"
    return "".join(
        str(segment.get("text") or "")
        for segment in segments
        if str(segment.get("speaker") or "?") == main
    )


def enrich_payload_pages(
    payload: dict,
    pages: list[int],
    page_texts: dict[int, str],
) -> dict[str, int]:
    """原地补齐 payload 的 pages/game/page；无法确认的预测保持无链接。"""

    stats = {"resolved": 0, "unresolved": 0, "games": 0}
    payload["pages"] = pages

    def page_for_game(game_no: Any) -> int | None:
        return pages[game_no - 1] if isinstance(game_no, int) and 0 < game_no <= len(pages) else None

    for game in payload.get("games") or []:
        if not isinstance(game, dict):
            continue
        page = game.get("page") or page_for_game(game.get("game_no"))
        if page:
            game["page"] = page
            stats["games"] += 1
            quote = game.get("quote")
            if isinstance(quote, dict):
                quote["page"] = page
                quote["game_no"] = game.get("game_no")

    quote_containers: list[tuple[dict, str]] = []
    for prediction in payload.get("prediction_check") or []:
        if isinstance(prediction, dict):
            quote_containers.append((prediction, "said"))
    for section in payload.get("sections") or []:
        quote = section.get("quote") if isinstance(section, dict) else None
        if isinstance(quote, dict):
            quote_containers.append((quote, "text"))
    for quote in payload.get("quotes") or []:
        if isinstance(quote, dict):
            quote_containers.append((quote, "text"))

    for container, text_key in quote_containers:
        if container.get("page"):
            stats["resolved"] += 1
            continue
        matched = match_quote_page(str(container.get(text_key) or ""), page_texts)
        if matched is None:
            stats["unresolved"] += 1
            continue
        page, _, _ = matched
        container["page"] = page
        if page in pages:
            container["game_no"] = pages.index(page) + 1
        stats["resolved"] += 1

    return stats
