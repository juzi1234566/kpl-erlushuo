# -*- coding: utf-8 -*-
"""主笔赛评上云：data/featured/{match_id}.json → Supabase featured_reviews。

用法：
  python -m scripts.ingest_featured --match-id 2026073103
  python -m scripts.ingest_featured --all
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id")
    ap.add_argument("--all", action="store_true")
    args = ap.parse_args()

    from db.supabase_client import SupabaseRest

    d = ROOT / "data" / "featured"
    files = sorted(d.glob("*.json")) if args.all else [d / f"{args.match_id}.json"]
    files = [f for f in files if f.exists()]
    if not files:
        print("没有可上传的赛评")
        sys.exit(1)

    db = SupabaseRest()
    rows = []
    for f in files:
        p = json.loads(f.read_text(encoding="utf-8"))
        pages = p.get("pages") or []
        rows.append(
            {
                "match_id": str(p["match_id"]),
                "caster": p["caster"],
                "bvid": p.get("bvid"),
                "page_start": pages[0] if pages else None,
                "payload": {
                    **(p.get("review") or {}),
                    "games": p.get("games") or [],
                    "pages": pages,
                },
                "cross_refs": p.get("cross") or {},
                "status": "approved",
            }
        )
    db.upsert("featured_reviews", rows, on_conflict="match_id")
    print(f"已上传 {len(rows)} 篇主笔赛评：{[r['match_id'] for r in rows]}")


if __name__ == "__main__":
    main()
