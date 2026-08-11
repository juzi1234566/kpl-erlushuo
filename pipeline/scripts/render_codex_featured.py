# -*- coding: utf-8 -*-
"""把本地 featured JSON 确定性渲染成带 AI 标识的审稿文本。

只读 JSON、写同名 ``.txt``；不加载 ``.env``，不连接网络、数据库或 LLM。
"""

from __future__ import annotations

import argparse
import json
import tempfile
from pathlib import Path
from typing import Any


ROOT = Path(__file__).resolve().parents[1]


def render_featured_text(payload: dict[str, Any]) -> str:
    caster = str(payload.get("caster") or "主笔")
    review = payload.get("review") if isinstance(payload.get("review"), dict) else {}
    games = payload.get("games") if isinstance(payload.get("games"), list) else []
    cross = payload.get("cross") if isinstance(payload.get("cross"), dict) else {}
    out = [f"══════ 本场赛评 · AI整理「{caster}」解说内容 ══════", ""]
    if review.get("verdict"):
        out.extend([f"【核心判断】{review['verdict']}", ""])
    if review.get("lede"):
        out.extend([str(review["lede"]), ""])
    for section in review.get("sections") or []:
        if not isinstance(section, dict):
            continue
        out.extend([f"── {section.get('title', '')} ──", str(section.get("text") or "")])
        quote = section.get("quote")
        if isinstance(quote, dict) and quote.get("text"):
            out.append(
                f"  原话[P{quote.get('page')} {quote.get('t')}]「{quote['text']}」"
            )
        out.append("")
    if review.get("review"):
        out.extend(["── 复盘：问题出在哪 ──", str(review["review"]), ""])

    if games:
        out.append("═══ 逐局复盘 ═══")
        for game in games:
            if not isinstance(game, dict):
                continue
            out.extend(["", f"【第{game.get('game_no')}局】{game.get('headline', '')}"])
            if game.get("bp"):
                out.append(f"  BP：{game['bp']}")
            if game.get("flow"):
                out.append(f"  走势：{game['flow']}")
            if game.get("turning_point"):
                out.append(f"  转折：{game['turning_point']}")
            quote = game.get("quote")
            if isinstance(quote, dict) and quote.get("text"):
                out.append(
                    f"  原话[P{quote.get('page')} {quote.get('t')}]「{quote['text']}」"
                )
        out.append("")

    predictions = review.get("prediction_check") or []
    if predictions:
        out.append("【预测对账】")
        for prediction in predictions:
            if not isinstance(prediction, dict):
                continue
            out.append(
                f"  [P{prediction.get('page')} {prediction.get('t')}]"
                f"「{prediction.get('said', '')}」→ {prediction.get('verdict', '')}　"
                f"{prediction.get('note', '')}"
            )
        out.append("")

    quotes = review.get("quotes") or []
    if quotes:
        out.append("【原声】")
        for quote in quotes:
            if not isinstance(quote, dict) or not quote.get("text"):
                continue
            out.append(
                f"  [P{quote.get('page')} {quote.get('t')}]「{quote['text']}」"
            )
        out.append("")
    if review.get("takeaway"):
        out.extend([f"【记住这些】{review['takeaway']}", ""])

    supports = cross.get("supports") or []
    if supports:
        out.append("【✓ 其他解说印证】")
        for item in supports:
            if isinstance(item, dict):
                out.append(f"  {item.get('caster', '')}：{item.get('point', '')}")
    counters = cross.get("counters") or []
    if counters:
        out.append("【✗ 不同看法】")
        for item in counters:
            if isinstance(item, dict):
                out.append(f"  {item.get('caster', '')}：{item.get('point', '')}")
    return "\n".join(out).rstrip() + "\n"


def _write_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        temporary = Path(handle.name)
        handle.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--match-id", action="append", help="比赛ID，可重复")
    group.add_argument("--all-targets", action="store_true", help="渲染本批14场")
    args = parser.parse_args()
    if args.all_targets:
        from scripts.prepare_codex_featured import BUILTIN_TARGETS

        match_ids = sorted(BUILTIN_TARGETS)
    else:
        match_ids = args.match_id
    featured_dir = ROOT / "data" / "featured"
    for match_id in match_ids:
        source = featured_dir / f"{match_id}.json"
        payload = json.loads(source.read_text(encoding="utf-8"))
        if not isinstance(payload, dict):
            raise ValueError(f"{source} 顶层必须是 object")
        target = source.with_suffix(".txt")
        _write_atomic(target, render_featured_text(payload))
        print(f"{match_id}: {target}")


if __name__ == "__main__":
    main()
