# -*- coding: utf-8 -*-
"""给已发布主笔赛评回填引用的真实分 P。

默认只预览；确认统计后加 --apply 写回 Supabase。无法从本机转写高置信匹配的
引用不会猜测，前端会保留时间文字但取消错误链接。
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from ai.quote_pages import enrich_payload_pages, load_main_speaker_text  # noqa: E402

OVERRIDES_PATH = ROOT / "config" / "featured_page_overrides.json"


def complete_contiguous_pages(pages: list[int], official_game_count: int | None) -> list[int]:
    """旧合集均为连续分 P；官方局数更多时补齐被失败赛评漏掉的尾页。"""
    if not pages or not official_game_count or official_game_count <= len(pages):
        return pages
    expected_known = list(range(pages[0], pages[0] + len(pages)))
    if pages != expected_known:
        return pages
    return list(range(pages[0], pages[0] + official_game_count))


def resolve_pages(row: dict, official_game_count: int | None = None) -> list[int]:
    payload = row.get("payload") or {}
    if payload.get("pages"):
        pages = [int(page) for page in payload["pages"]]
        return complete_contiguous_pages(pages, official_game_count)
    local = ROOT / "data" / "featured" / f"{row['match_id']}.json"
    if local.exists():
        data = json.loads(local.read_text(encoding="utf-8"))
        if data.get("pages"):
            pages = [int(page) for page in data["pages"]]
            return complete_contiguous_pages(pages, official_game_count)
    review_game_count = max(
        (int(game.get("game_no") or 0) for game in payload.get("games") or []),
        default=0,
    )
    count = max(int(official_game_count or 0), review_game_count)
    start = int(row.get("page_start") or 0)
    return list(range(start, start + count)) if start and count else []


def apply_overrides(payload: dict, overrides: list[dict]) -> None:
    for override in overrides:
        for prediction in payload.get("prediction_check") or []:
            if not isinstance(prediction, dict) or prediction.get("t") != override.get("t"):
                continue
            needle = str(override.get("said_contains") or "")
            if needle and needle not in str(prediction.get("said") or ""):
                continue
            prediction["game_no"] = int(override["game_no"])
            prediction["page"] = int(override["page"])


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-id")
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--write-local", action="store_true")
    parser.add_argument("--local-only", action="store_true")
    args = parser.parse_args()

    overrides = json.loads(OVERRIDES_PATH.read_text(encoding="utf-8")) if OVERRIDES_PATH.exists() else {}
    db = None
    if args.local_only:
        files = sorted((ROOT / "data" / "featured").glob("*.json"))
        if args.match_id:
            files = [path for path in files if path.stem == args.match_id]
        rows = []
        for path in files:
            data = json.loads(path.read_text(encoding="utf-8"))
            pages = data.get("pages") or []
            rows.append(
                {
                    "match_id": str(data["match_id"]),
                    "caster": data["caster"],
                    "bvid": data.get("bvid"),
                    "page_start": pages[0] if pages else None,
                    "payload": {
                        **(data.get("review") or {}),
                        "games": data.get("games") or [],
                    },
                    "cross_refs": data.get("cross") or {},
                    "status": "approved",
                }
            )
    else:
        from dotenv import load_dotenv

        load_dotenv(ROOT / ".env")
        from db.supabase_client import SupabaseRest

        db = SupabaseRest()
        query = "select=match_id,caster,bvid,page_start,payload,cross_refs,status&limit=500"
        if args.match_id:
            query += f"&match_id=eq.{args.match_id}"
        rows = db.select("featured_reviews", query)

    official_counts: dict[str, int] = {}
    if db is not None:
        for game in db.select("match_game_stats", "select=match_id,game_no&limit=2000"):
            match_id = str(game.get("match_id") or "")
            game_no = int(game.get("game_no") or 0)
            official_counts[match_id] = max(official_counts.get(match_id, 0), game_no)

    original_rows = json.loads(json.dumps(rows, ensure_ascii=False))
    updates = []
    totals = {"resolved": 0, "unresolved": 0, "games": 0}
    for row in rows:
        pages = resolve_pages(row, official_counts.get(str(row["match_id"])))
        bvid = row.get("bvid")
        page_texts: dict[int, str] = {}
        for page in pages:
            path = ROOT / "data" / "transcripts" / f"{bvid}_p{page}-{page}.json"
            if path.exists():
                page_texts[page] = load_main_speaker_text(path)

        apply_overrides(row["payload"], overrides.get(str(row["match_id"]), []))
        stats = enrich_payload_pages(row["payload"], pages, page_texts)
        for key in totals:
            totals[key] += stats[key]
        print(
            f"{row['match_id']} pages={pages} transcripts={len(page_texts)}/{len(pages)} "
            f"resolved={stats['resolved']} unresolved={stats['unresolved']}"
        )
        updates.append(row)

        local = ROOT / "data" / "featured" / f"{row['match_id']}.json"
        if args.write_local and local.exists():
            data = json.loads(local.read_text(encoding="utf-8"))
            local_payload = {
                **(data.get("review") or {}),
                "games": data.get("games") or [],
                "pages": pages,
            }
            apply_overrides(local_payload, overrides.get(str(row["match_id"]), []))
            enrich_payload_pages(local_payload, pages, page_texts)
            data["review"] = {
                key: value for key, value in local_payload.items() if key not in {"games", "pages"}
            }
            data["games"] = local_payload["games"]
            local.write_text(
                json.dumps(data, ensure_ascii=False, indent=1),
                encoding="utf-8",
            )

    print(f"TOTAL {totals} rows={len(updates)} mode={'APPLY' if args.apply else 'DRY-RUN'}")
    if args.apply and updates and db is not None:
        backup_path = Path(tempfile.gettempdir()) / (
            f"kpl-featured-reviews-before-pages-{datetime.now().strftime('%Y%m%d-%H%M%S')}.json"
        )
        backup_path.write_text(
            json.dumps(original_rows, ensure_ascii=False, indent=2),
            encoding="utf-8",
        )
        print(f"写入前备份：{backup_path}")
        db.upsert("featured_reviews", updates, on_conflict="match_id")
        print(f"已回填 {len(updates)} 篇")


if __name__ == "__main__":
    main()
