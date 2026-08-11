"""给主笔赛评里的预测原话补上真实局数与分 P。"""

from __future__ import annotations

import re
from typing import Any


def _normalise(text: Any) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", "", str(text or "").lower())


def attach_prediction_locations(review: dict, sources: list[dict]) -> dict:
    """把 writer 输出重新绑定到提取阶段的来源。

    writer 会筛选、重排预测，所以不能靠数组下标。优先使用要求模型原样复制的
    source_id；旧模型输出没有 id 时，再用时间戳与原话做保守匹配。
    """

    by_id = {
        str(source.get("source_id")): (index, source)
        for index, source in enumerate(sources)
        if source.get("source_id")
    }
    used: set[int] = set()

    for prediction in review.get("prediction_check") or []:
        if not isinstance(prediction, dict):
            continue

        # page/game_no 只能来自提取阶段的可信来源。writer 即使自行输出了位置，
        # 在完成来源核验前也不能保留，否则未匹配内容会被前端误链。
        prediction.pop("page", None)
        prediction.pop("game_no", None)

        source = None
        source_entry = by_id.get(str(prediction.get("source_id") or ""))
        if source_entry is not None:
            index, candidate = source_entry
            said_matches = _normalise(prediction.get("said")) == _normalise(candidate.get("said"))
            time_matches = str(prediction.get("t") or "") == str(candidate.get("t") or "")
            if index not in used and said_matches and time_matches:
                source = candidate
                used.add(index)
        if source is None:
            said = _normalise(prediction.get("said"))
            timestamp = str(prediction.get("t") or "")
            candidates: list[tuple[int, dict]] = []
            for index, item in enumerate(sources):
                if index in used:
                    continue
                item_said = _normalise(item.get("said"))
                if (
                    said
                    and said == item_said
                    and timestamp
                    and timestamp == str(item.get("t") or "")
                ):
                    candidates.append((index, item))
            if len(candidates) == 1:
                index, source = candidates[0]
                used.add(index)

        if source is not None:
            if source.get("t"):
                prediction["t"] = source["t"]
            if source.get("said"):
                prediction["said"] = source["said"]
            game_no = source.get("game_no")
            page = source.get("page")
            if isinstance(game_no, int) and game_no > 0:
                prediction["game_no"] = game_no
            if isinstance(page, int) and page > 0:
                prediction["page"] = page
        prediction.pop("source_id", None)

    return review
