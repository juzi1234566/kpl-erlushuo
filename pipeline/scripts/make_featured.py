# -*- coding: utf-8 -*-
"""生成一场比赛的主笔赛评。

用法：
  python -m scripts.make_featured --match-id 2026073103 --caster 时间 \
      --bvid BV1hfGP6aE6e --pages 5,6,7,8 [--dry-run]

产出：data/featured/{match_id}.json（--dry-run 只打印不落盘）
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")


def ts() -> str:
    return time.strftime("%H:%M:%S")


def log(msg: str) -> None:
    print(f"[{ts()}] {msg}", flush=True)


def collect_other_sources(match_id: str, caster: str) -> list[dict]:
    """同场其他解说的既有结论，用于交叉印证。"""
    out = []
    for f in sorted((ROOT / "data" / "insights").glob("BV*.json")):
        if f.name.endswith(".orig.json"):
            continue
        try:
            d = json.loads(f.read_text(encoding="utf-8"))
        except Exception:  # noqa: BLE001
            continue
        if str(d.get("match_id")) != str(match_id) or d.get("caster") == caster:
            continue
        s = d.get("series") or {}
        ov, bl = s.get("overall") or {}, s.get("blame") or {}
        out.append(
            {
                "解说": d.get("caster"),
                "整场结论": ov.get("headline"),
                "要点": (ov.get("points") or [])[:2],
                "败因": bl.get("headline"),
            }
        )
    return out


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--match-id", required=True)
    ap.add_argument("--caster", required=True)
    ap.add_argument("--bvid", required=True)
    ap.add_argument("--pages", required=True, help="逗号分隔，如 5,6,7,8")
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args()

    from ai import featured_review as fr

    pages = [int(x) for x in args.pages.split(",") if x.strip()]
    others = collect_other_sources(args.match_id, args.caster)
    log(f"主笔 {args.caster} | 比赛 {args.match_id} | 分P {pages} | 其他解说 {len(others)} 位")

    t0 = time.time()
    res = fr.generate(
        caster=args.caster,
        match_id=args.match_id,
        bvid=args.bvid,
        pages=pages,
        other_sources=others,
        log=log,
    )
    if res.error:
        log(f"失败：{res.error}")
        sys.exit(1)

    # 分模型核算：便宜模型干粗活、贵模型只写总评，看清钱花在哪
    log(
        f"完成 耗时 {time.time()-t0:.0f}s | "
        f"提取+逐局(flash) {res.prompt_tokens}+{res.completion_tokens} | "
        f"总评(pro) {res.writer_prompt_tokens}+{res.writer_completion_tokens} | "
        f"逐局复盘 {len(res.games)} 篇"
    )

    text = fr.render_text(res)
    print("\n" + text)

    if args.dry_run:
        log("dry-run，未落盘")
        return

    out_dir = ROOT / "data" / "featured"
    out_dir.mkdir(parents=True, exist_ok=True)
    payload = {
        "match_id": str(args.match_id),
        "caster": args.caster,
        "bvid": args.bvid,
        "pages": pages,
        "review": res.review,
        "games": res.games,
        "cross": res.cross,
        "generated_at": time.strftime("%Y-%m-%dT%H:%M:%S"),
        "tokens": [res.prompt_tokens, res.completion_tokens],
    }
    (out_dir / f"{args.match_id}.json").write_text(
        json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out_dir / f"{args.match_id}.txt").write_text(text, encoding="utf-8")
    log(f"已存 data/featured/{args.match_id}.json")


if __name__ == "__main__":
    main()
