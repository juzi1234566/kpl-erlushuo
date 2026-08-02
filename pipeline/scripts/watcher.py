"""云端监听器：盯住 kpl二路 的空间，新二路合集视频一出现立即全链处理。

- 每 POLL_MINUTES 分钟拉一次投稿列表（带风控退避）
- 标题过滤（须含「二路」，排除第一视角等）→ 匹配已完赛场次
- 新视频 → 逐主播全链（转写/分析/终审/质检/综合评/战绩/上云）
- 状态存 data/watcher_state.json，幂等可随时重启

用法（服务器上由 systemd 常驻）：python -m scripts.watcher
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import time
from datetime import datetime
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

CONFIG_PATH = ROOT / "config" / "casters.json"
STATE_PATH = ROOT / "data" / "watcher_state.json"
PYTHON = sys.executable

POLL_MINUTES = 10
MATCH_REFRESH_MINUTES = 15
# 主笔：前台赛评以他的思路为主线。他没解说的场次才退回多解说聚合视图
FEATURED_CASTER = os.getenv("FEATURED_CASTER") or "时间"
BACKOFF_MINUTES = 30  # B站风控后的退避
STALE_DAYS = 3  # 只追这几天内发布的视频，更早的存量不补跑


def ts() -> str:
    return time.strftime("%m-%d %H:%M:%S")


def log(msg: str) -> None:
    print(f"[{ts()}] {msg}", flush=True)


def load_state() -> dict:
    if STATE_PATH.exists():
        return json.loads(STATE_PATH.read_text(encoding="utf-8"))
    return {"processed_bvids": []}


def save_state(state: dict) -> None:
    STATE_PATH.parent.mkdir(parents=True, exist_ok=True)
    STATE_PATH.write_text(json.dumps(state, ensure_ascii=False, indent=1), encoding="utf-8")


def run_step(args: list[str]) -> bool:
    log(f"  $ {' '.join(args)}")
    proc = subprocess.run([PYTHON, "-m", *args], cwd=str(ROOT))
    return proc.returncode == 0


def ensure_transcripts(bvid: str, pages: list[int]) -> bool:
    """确保这几个分P的转写就位（赛评管线的输入）。已有的会自动跳过。"""
    missing = [
        p for p in pages
        if not (ROOT / "data" / "transcripts" / f"{bvid}_p{p}-{p}.json").exists()
    ]
    if not missing:
        return True
    log(f"  需转写 {len(missing)} 局：P{missing}")
    ok = run_step(
        ["scripts.transcribe_collection", "--bvid", bvid, "--pages", ",".join(map(str, missing))]
    )
    return ok and all(
        (ROOT / "data" / "transcripts" / f"{bvid}_p{p}-{p}.json").exists() for p in pages
    )


def make_featured(match_id: str, caster: str, bvid: str, pages: list[int]) -> bool:
    """生成并上传主笔赛评。失败不影响主流程——赛评没出，页面会回落到「整理中」。"""
    ok = run_step(
        [
            "scripts.make_featured",
            "--match-id", match_id,
            "--caster", caster,
            "--bvid", bvid,
            "--pages", ",".join(map(str, pages)),
        ]
    )
    if ok:
        run_step(["scripts.ingest_featured", "--match-id", match_id])
        log(f"📝 主笔赛评已出：{match_id} · {caster}")
    else:
        log(f"⚠️ 主笔赛评生成失败：{match_id} · {caster}")
    return ok


def backfill_game_stats(matches: list[dict], limit: int = 5) -> None:
    """官方战绩不依赖二路解说视频，完赛了就该有——跟解说观点是两条独立的线，
    不能等某个视频被扫到才顺带抓，否则很多已完赛场次会一直没有战绩可看。"""
    from db.supabase_client import SupabaseRest

    db = SupabaseRest()
    have = {r["match_id"] for r in db.select("match_game_stats", "select=match_id")}
    missing = [m["id"] for m in matches if m.get("status") == 2 and m["id"] not in have]
    if not missing:
        return
    log(f"官方战绩补抓：{len(missing)} 场缺战绩，本轮先抓 {min(limit, len(missing))} 场")
    for match_id in missing[:limit]:
        run_step(["scripts.fetch_game_stats", "--match-id", match_id])
        time.sleep(2)


def refresh_matches_if_stale(matches: list[dict], matches_at: float) -> tuple[list[dict], float]:
    """赛程按 MATCH_REFRESH_MINUTES 过期刷新；单场比赛主播很多时内层循环可能跑很久，
    调用方需要在每位主播处理完都探一次，不能只在外层循环顶部探一次，否则大合集会把刷新饿死太久。"""
    if time.time() - matches_at <= MATCH_REFRESH_MINUTES * 60:
        return matches, matches_at
    from db.supabase_client import SupabaseRest

    run_step(["scripts.sync_to_supabase"])  # 赛程
    db = SupabaseRest()
    matches = db.select("matches", "select=id,team1_id,team2_id,status,start_time&limit=500")
    log(f"赛程刷新：{sum(1 for m in matches if m.get('status') == 2)} 场完赛")
    return matches, time.time()


def main() -> None:
    from scripts.night_batch import parse_caster_groups  # 复用分P解析

    cfg = json.loads(CONFIG_PATH.read_text(encoding="utf-8"))
    mid = int(cfg["collection_up_mid"])
    must = cfg.get("video_must_contain") or []
    exclude = cfg.get("video_exclude") or []
    wanted = cfg.get("casters") or []
    max_casters = int(cfg.get("max_casters_per_match") or 6)
    max_games = int(cfg.get("max_games_per_caster") or 5)

    state = load_state()
    matches: list[dict] = []
    matches_at = 0.0

    log(f"监听启动 mid={mid} 每 {POLL_MINUTES} 分钟一轮")
    while True:
        try:
            from signals.vod_matcher import guess_match
            from sources.bilibili_adapter import BilibiliAdapter

            matches, matches_at = refresh_matches_if_stale(matches, matches_at)
            backfill_game_stats(matches)

            with BilibiliAdapter(raw_dir=ROOT / "data" / "raw") as api:
                videos = api.list_up_videos(mid, page_size=15)

                for v in videos:
                    bvid = v.get("bvid")
                    title = v.get("title") or ""
                    if not bvid or bvid in state["processed_bvids"]:
                        continue
                    if must and not any(k in title for k in must):
                        continue
                    if any(k in title for k in exclude):
                        continue
                    pub = datetime.fromtimestamp(int(v.get("created") or 0))
                    if (datetime.now() - pub).days > STALE_DAYS:
                        # 太旧的视频不追（上线前的存量内容），标记跳过
                        state["processed_bvids"].append(bvid)
                        save_state(state)
                        continue
                    g = guess_match(title, pub, matches)
                    if not g.match_id or g.confidence < 0.8:
                        continue

                    # 每场比赛的主播总预算（同场比赛可能分多个视频发布，如 B站阵容/外站阵容各一个）
                    done_casters = state.setdefault("match_casters", {}).setdefault(g.match_id, [])
                    budget = max_casters - len(done_casters)
                    if budget <= 0:
                        log(f"⏭️ {bvid} 比赛 {g.match_id} 主播预算已满，跳过 | {title[:40]}")
                        state["processed_bvids"].append(bvid)
                        save_state(state)
                        continue

                    log(f"🆕 新视频 {bvid} → 比赛 {g.match_id} | {title[:40]}")
                    api.sleep_politely()
                    view = api.get_view(bvid)
                    groups = parse_caster_groups(view.get("pages") or [])
                    # 配置了名单就只做名单里的人，其他一律不管（不再拿非名单主播补足预算）
                    if wanted:
                        ordered = [c for c in wanted if c in groups and c not in done_casters]
                    else:
                        ordered = [c for c in groups if c not in done_casters]
                    ordered = ordered[:budget]
                    log(f"  主播: {ordered}（合集共 {len(groups)} 位，本场预算余 {budget}）")

                    run_step(["scripts.fetch_game_stats", "--match-id", g.match_id])
                    ok_count = 0
                    for caster in ordered:
                        matches, matches_at = refresh_matches_if_stale(matches, matches_at)
                        pages = groups[caster][:max_games]

                        # 前台只展示主笔赛评，所以主笔直接走赛评管线：
                        # 下载音频 → 转写 → 提取思路流 → 逐局复盘 → 总评。
                        # 旧的多解说分析（analyze_collection 那套 300 次调用）不再需要，
                        # 它产出的碎片化观点前台已经不展示了。
                        if caster == FEATURED_CASTER:
                            if not ensure_transcripts(bvid, pages):
                                log(f"  {caster} 转写失败，跳过")
                                continue
                            if make_featured(g.match_id, caster, bvid, pages):
                                ok_count += 1
                                done_casters.append(caster)
                                save_state(state)
                            continue

                        # 非主笔：当前不处理（保留分支以便日后启用备选主笔）
                        log(f"  跳过 {caster}（前台只出主笔赛评）")

                    if ok_count > 0:
                        state["processed_bvids"].append(bvid)
                        state["processed_bvids"] = state["processed_bvids"][-200:]
                        save_state(state)
                        log(f"✅ {bvid} 完成 {ok_count}/{len(ordered)} 位主播并已上云")
                    else:
                        # 全部失败：不标记，稍后重试；连续失败 3 次才放弃
                        fails = state.setdefault("fail_counts", {})
                        fails[bvid] = fails.get(bvid, 0) + 1
                        if fails[bvid] >= 3:
                            state["processed_bvids"].append(bvid)
                            log(f"❌ {bvid} 连续 {fails[bvid]} 次全部失败，放弃")
                        else:
                            log(f"🔁 {bvid} 本轮全部失败（第 {fails[bvid]} 次），下轮重试")
                        save_state(state)

            time.sleep(POLL_MINUTES * 60)
        except KeyboardInterrupt:
            log("手动停止")
            break
        except Exception as exc:  # noqa: BLE001
            log(f"⚠️ 本轮异常（{exc}），{BACKOFF_MINUTES} 分钟后重试")
            time.sleep(BACKOFF_MINUTES * 60)


if __name__ == "__main__":
    main()
