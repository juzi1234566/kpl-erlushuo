# -*- coding: utf-8 -*-
"""匿名下载并用本机 CPU 补齐指定主播的缺失转写。

这个入口只读取 ``data/raw/bili_view_*.json`` 中已经缓存的视频元数据，
不连接 Supabase、不调用 LLM，也不会加载 ``pipeline/.env``。输出按分P写入
``data/transcripts/{bvid}_p{page}-{page}.json``，可随时中断并安全续跑。

用法：
  python -m scripts.transcribe_backlog --dry-run
  python -m scripts.transcribe_backlog --caster 时间 --threads 8
  python -m scripts.transcribe_backlog --bvid BV1xxxx --page 7 --page 8
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import sys
import time
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Any

# 这支脚本的契约就是“零用户 token”。必须在导入任何可能调用
# load_dotenv() 的项目模块之前禁用 dotenv，并清掉继承进程里的凭据。
os.environ["PYTHON_DOTENV_DISABLED"] = "1"
for _name in (
    "BILI_SESSDATA",
    "ANTHROPIC_API_KEY",
    "DASHSCOPE_API_KEY",
    "DEEPSEEK_API_KEY",
    "FEATURED_API_KEY",
    "HF_TOKEN",
    "HUGGING_FACE_HUB_TOKEN",
    "LLM_API_KEY",
    "MODELSCOPE_API_TOKEN",
    "OPENAI_API_KEY",
    "SUPABASE_ANON_KEY",
    "SUPABASE_SERVICE_ROLE_KEY",
    "SERVERCHAN_SENDKEY",
):
    os.environ.pop(_name, None)

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

_PART_RE = re.compile(r"^(?P<caster>.+?)\s+(?P<game>\d+)(?:-\d+)?$")
_GENERIC_HOTWORDS = (
    "暴君",
    "主宰",
    "风暴龙王",
    "兵线",
    "高地",
    "水晶",
    "打野",
    "中路",
    "对抗路",
    "发育路",
    "游走",
    "开团",
    "拉扯",
    "抢龙",
    "团灭",
    "复活甲",
)


@dataclass(frozen=True)
class BacklogJob:
    bvid: str
    page: int
    cid: int
    caster: str
    game_no: int
    part: str
    duration_s: int
    pubdate: int
    video_title: str

    @property
    def key(self) -> str:
        return f"{self.bvid}_p{self.page}-{self.page}"

    @property
    def out_path(self) -> Path:
        return ROOT / "data" / "transcripts" / f"{self.key}.json"


def _view_payload(path: Path) -> dict:
    obj = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(obj, dict):
        raise TypeError(f"{path} 顶层必须是 JSON object")
    if isinstance(obj.get("data"), dict):
        return obj["data"]
    return obj


def _is_complete_transcript(
    path: Path, *, expected: BacklogJob | None = None
) -> bool:
    """只有可解析且包含完整文本段与归属元数据的 JSON 才算已完成。"""
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return False
    segments = payload.get("segments") if isinstance(payload, dict) else None
    if not isinstance(segments, list) or not segments:
        return False
    required = {"start_ms", "end_ms", "speaker", "text"}
    if not all(
        isinstance(segment, dict)
        and required.issubset(segment)
        and isinstance(segment.get("start_ms"), int)
        and not isinstance(segment.get("start_ms"), bool)
        and isinstance(segment.get("end_ms"), int)
        and not isinstance(segment.get("end_ms"), bool)
        and segment["end_ms"] >= segment["start_ms"] >= 0
        and isinstance(segment.get("speaker"), str)
        and bool(segment["speaker"].strip())
        and isinstance(segment.get("text"), str)
        and bool(segment["text"].strip())
        for segment in segments
    ):
        return False

    meta = payload.get("meta")
    if not isinstance(meta, dict):
        return False
    speaker_map = meta.get("speaker_map")
    if not isinstance(speaker_map, dict) or not speaker_map:
        return False
    if not any(role == "up" for role in speaker_map.values()):
        return False
    for key in ("page", "game_no"):
        value = meta.get(key)
        if not isinstance(value, int) or isinstance(value, bool) or value <= 0:
            return False
    for key in ("bvid", "caster"):
        value = meta.get(key)
        if not isinstance(value, str) or not value.strip():
            return False
    if expected is not None and any(
        meta.get(key) != value
        for key, value in (
            ("bvid", expected.bvid),
            ("page", expected.page),
            ("caster", expected.caster),
            ("game_no", expected.game_no),
        )
    ):
        return False
    return True


def _temporary_sibling(path: Path) -> Path:
    """返回同目录唯一临时路径，保证最终 ``replace`` 是原子的。"""
    return path.with_name(f".{path.name}.{os.getpid()}.{time.time_ns()}.tmp")


def _write_json_atomic(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = _temporary_sibling(path)
    try:
        temporary.write_text(
            json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8"
        )
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def _collect_hotwords(stats_payload: Any) -> list[str]:
    """从本地官方战绩提取队名、选手名和英雄名，不访问任何接口。"""
    words = set(_GENERIC_HOTWORDS)
    games = stats_payload.get("games") if isinstance(stats_payload, dict) else None
    for game in games or []:
        if not isinstance(game, dict):
            continue
        teams = game.get("teams")
        if isinstance(teams, dict):
            for team in teams.values():
                if isinstance(team, dict) and team.get("name"):
                    words.add(str(team["name"]).strip())
        for key in ("bans", "picks"):
            for item in game.get(key) or []:
                if isinstance(item, dict) and item.get("hero"):
                    words.add(str(item["hero"]).strip())
        for player in game.get("players") or []:
            if not isinstance(player, dict):
                continue
            for key in ("team", "player", "hero"):
                if player.get(key):
                    words.add(str(player[key]).strip())
    return sorted(word for word in words if word)


def _job_hotword_context(job: BacklogJob) -> tuple[str | None, str]:
    """按 BVID 找本批 match_id，并从已缓存战绩生成 FunASR 热词。"""
    try:
        from scripts.prepare_codex_featured import BUILTIN_TARGETS

        match_id = next(
            (mid for mid, target in BUILTIN_TARGETS.items() if target.bvid == job.bvid),
            None,
        )
    except (ImportError, AttributeError):
        match_id = None
    if not match_id:
        return None, ""
    stats_path = ROOT / "data" / "insights" / f"_stats_{match_id}.json"
    try:
        stats = json.loads(stats_path.read_text(encoding="utf-8"))
    except (OSError, ValueError, TypeError):
        return match_id, ""
    return match_id, " ".join(_collect_hotwords(stats))


def _job_shard(job: BacklogJob, shard_count: int) -> int:
    """稳定分片；任务完成后从 backlog 消失也不会让其他任务重新排位。"""
    digest = hashlib.sha256(job.key.encode("utf-8")).digest()
    return int.from_bytes(digest[:8], "big") % shard_count


def select_shard(
    jobs: list[BacklogJob], *, shard_count: int, shard_index: int
) -> list[BacklogJob]:
    return [job for job in jobs if _job_shard(job, shard_count) == shard_index]


def discover_jobs(
    *,
    caster: str,
    bvids: set[str] | None = None,
    pages: set[int] | None = None,
    from_date: str | None = None,
) -> list[BacklogJob]:
    """从缓存的视频详情中找出该主播尚无 JSON 的真实分P。"""
    found: dict[tuple[str, int], BacklogJob] = {}
    min_ts = 0
    if from_date:
        min_ts = int(datetime.strptime(from_date, "%Y-%m-%d").timestamp())

    for path in sorted((ROOT / "data" / "raw").glob("bili_view_*.json")):
        try:
            view = _view_payload(path)
        except (OSError, ValueError, TypeError):
            continue
        bvid = str(view.get("bvid") or path.stem.removeprefix("bili_view_"))
        if bvids and bvid not in bvids:
            continue
        pubdate = int(view.get("pubdate") or 0)
        if min_ts and pubdate and pubdate < min_ts:
            continue
        title = str(view.get("title") or "")
        if "二路" not in title:
            continue

        for page_info in view.get("pages") or []:
            part = str(page_info.get("part") or "").strip()
            match = _PART_RE.match(part)
            if not match or match.group("caster").strip() != caster:
                continue
            page = int(page_info.get("page") or 0)
            cid = int(page_info.get("cid") or 0)
            if page <= 0 or cid <= 0:
                continue
            if pages and page not in pages:
                continue
            job = BacklogJob(
                bvid=bvid,
                page=page,
                cid=cid,
                caster=caster,
                game_no=int(match.group("game")),
                part=part,
                duration_s=int(page_info.get("duration") or 0),
                pubdate=pubdate,
                video_title=title,
            )
            if not _is_complete_transcript(job.out_path, expected=job):
                found[(bvid, page)] = job

    return sorted(found.values(), key=lambda j: (j.pubdate, j.bvid, j.page))


def repair_existing_metadata(
    *,
    caster: str,
    bvids: set[str] | None = None,
    dry_run: bool = False,
) -> int:
    """按真实分P标题修正已有稿的主播、局号和页码，不改任何转写正文。"""
    changed = 0
    for path in sorted((ROOT / "data" / "raw").glob("bili_view_*.json")):
        try:
            view = _view_payload(path)
        except (OSError, ValueError, TypeError):
            continue
        bvid = str(view.get("bvid") or path.stem.removeprefix("bili_view_"))
        if bvids and bvid not in bvids:
            continue
        title = str(view.get("title") or "")
        for page_info in view.get("pages") or []:
            part = str(page_info.get("part") or "").strip()
            match = _PART_RE.match(part)
            if not match or match.group("caster").strip() != caster:
                continue
            page = int(page_info.get("page") or 0)
            transcript = ROOT / "data" / "transcripts" / f"{bvid}_p{page}-{page}.json"
            if page <= 0 or not transcript.exists():
                continue
            try:
                payload = json.loads(transcript.read_text(encoding="utf-8"))
            except (OSError, ValueError, TypeError):
                continue
            if not isinstance(payload, dict):
                continue
            meta = payload.get("meta")
            if meta is None:
                meta = {}
                payload["meta"] = meta
            elif not isinstance(meta, dict):
                # 不猜测旧版或损坏文件的含义，避免为了补元数据覆盖原内容。
                continue
            desired = {
                "bvid": bvid,
                "page": page,
                "caster": caster,
                "game_no": int(match.group("game")),
                "part": part,
                "video_title": title,
            }
            if any(meta.get(key) != value for key, value in desired.items()):
                if not dry_run:
                    meta.update(desired)
                    _write_json_atomic(transcript, payload)
                changed += 1
    return changed


def _print_plan(jobs: list[BacklogJob]) -> None:
    total_s = sum(j.duration_s for j in jobs)
    print(f"待转写 {len(jobs)} 个分P，音频约 {total_s / 3600:.2f} 小时", flush=True)
    last_bvid = ""
    for job in jobs:
        if job.bvid != last_bvid:
            day = datetime.fromtimestamp(job.pubdate).strftime("%Y-%m-%d") if job.pubdate else "?"
            print(f"\n{day} {job.bvid} | {job.video_title}", flush=True)
            last_bvid = job.bvid
        print(
            f"  P{job.page:<3} {job.part:<12} {job.duration_s / 60:5.1f} 分钟",
            flush=True,
        )


def _run_job(job: BacklogJob, *, keep_audio: bool) -> tuple[bool, str]:
    from asr.funasr_transcriber import save_transcript, transcribe
    from asr.speaker_attribution import attribute_speakers
    from media.audio_downloader import download_cached_page_audio

    audio_dir = ROOT / "data" / "audio"
    wav: Path | None = None
    temporary_out = _temporary_sibling(job.out_path)
    saved = False
    started = time.time()
    try:
        wav = download_cached_page_audio(
            job.bvid,
            audio_dir,
            page=job.page,
            cid=job.cid,
            duration=job.duration_s,
            sessdata="",
        )
        print(
            f"[{time.strftime('%H:%M:%S')}] {job.key} 下载完成 "
            f"{wav.stat().st_size / 1024 / 1024:.1f} MB",
            flush=True,
        )
        match_id, hotword = _job_hotword_context(job)
        segments = transcribe(wav, hotword=hotword)
        if not segments:
            raise RuntimeError("模型没有返回任何文本段")
        attribution = attribute_speakers(segments, wav)
        job.out_path.parent.mkdir(parents=True, exist_ok=True)
        save_transcript(
            temporary_out,
            segments,
            {
                "speaker_map": attribution.mapping,
                "attribution_confidence": attribution.confidence,
                "attribution_needs_review": attribution.needs_review,
                "attribution_detail": attribution.detail,
                "bvid": job.bvid,
                "page": job.page,
                "caster": job.caster,
                "game_no": job.game_no,
                "part": job.part,
                "video_title": job.video_title,
                "match_id": match_id,
                "hotword_count": len(hotword.split()),
                "asr_device": "cpu",
                "asr_engine": os.getenv("ASR_ENGINE") or "paraformer",
            },
        )
        temporary_out.replace(job.out_path)
        saved = True
        return (
            True,
            f"{len(segments)} 段，耗时 {(time.time() - started) / 60:.1f} 分钟，"
            f"归属置信 {attribution.confidence:.2f}",
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"{type(exc).__name__}: {exc}"
    finally:
        temporary_out.unlink(missing_ok=True)
        # 成功落盘才删音频；失败时保留，方便无须重新下载即可续跑。
        if saved and wav and not keep_audio:
            wav.unlink(missing_ok=True)


def _download_jobs(jobs: list[BacklogJob]) -> None:
    """只预取音频；用于与首次模型下载并行，后续正式转写会直接复用。"""
    from media.audio_downloader import download_cached_page_audio

    audio_dir = ROOT / "data" / "audio"
    ok = 0
    failures: list[str] = []
    for index, job in enumerate(jobs, start=1):
        print(f"\n[{index}/{len(jobs)}] 下载 {job.key} · {job.part}", flush=True)
        try:
            wav = download_cached_page_audio(
                job.bvid,
                audio_dir,
                page=job.page,
                cid=job.cid,
                duration=job.duration_s,
                sessdata="",
            )
            ok += 1
            print(f"  ✅ {wav.stat().st_size / 1024 / 1024:.1f} MB", flush=True)
        except Exception as exc:  # noqa: BLE001
            detail = f"{job.key}: {type(exc).__name__}: {exc}"
            failures.append(detail)
            print(f"  ❌ {detail}", flush=True)
    print(f"\n音频预取完成 {ok}/{len(jobs)}", flush=True)
    if failures:
        raise SystemExit(1)


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--caster", default="时间")
    parser.add_argument("--bvid", action="append", help="只跑指定 BV，可重复传入")
    parser.add_argument(
        "--page", action="append", type=int, help="只跑指定物理分P，可重复传入"
    )
    parser.add_argument("--from-date", help="只处理该日期及以后，格式 YYYY-MM-DD")
    parser.add_argument("--engine", default="paraformer", choices=["paraformer", "sensevoice"])
    parser.add_argument("--threads", type=int, default=8, help="本进程最多使用的 CPU 线程")
    parser.add_argument("--limit", type=int, help="本次最多处理多少个分P")
    parser.add_argument("--shard-count", type=int, default=1)
    parser.add_argument("--shard-index", type=int, default=0)
    parser.add_argument("--keep-audio", action="store_true")
    parser.add_argument("--download-only", action="store_true", help="只匿名下载 WAV，不加载模型")
    parser.add_argument("--repair-meta", action="store_true", help="按分P标题修正已有稿元数据")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args()

    if args.shard_count < 1 or not 0 <= args.shard_index < args.shard_count:
        parser.error("shard-index 必须在 [0, shard-count) 内")
    if args.threads < 1:
        parser.error("threads 必须大于 0")

    os.environ["ASR_DEVICE"] = "cpu"
    os.environ["ASR_ENGINE"] = args.engine
    for thread_var in (
        "OMP_NUM_THREADS",
        "VECLIB_MAXIMUM_THREADS",
        "OPENBLAS_NUM_THREADS",
        "MKL_NUM_THREADS",
        "NUMEXPR_NUM_THREADS",
    ):
        os.environ[thread_var] = str(args.threads)

    if args.repair_meta:
        repaired = repair_existing_metadata(
            caster=args.caster,
            bvids=set(args.bvid or []) or None,
            dry_run=args.dry_run,
        )
        action = "将修正" if args.dry_run else "已修正"
        print(f"{action} {repaired} 份已有转写的来源元数据", flush=True)

    jobs = discover_jobs(
        caster=args.caster,
        bvids=set(args.bvid or []) or None,
        pages=set(args.page or []) or None,
        from_date=args.from_date,
    )
    jobs = select_shard(
        jobs, shard_count=args.shard_count, shard_index=args.shard_index
    )
    if args.limit is not None:
        jobs = jobs[: max(0, args.limit)]
    _print_plan(jobs)
    if args.dry_run or not jobs:
        return

    if args.download_only:
        _download_jobs(jobs)
        return

    import torch

    torch.set_num_threads(args.threads)
    torch.set_num_interop_threads(1)

    ok = 0
    failures: list[str] = []
    for index, job in enumerate(jobs, start=1):
        print(f"\n[{index}/{len(jobs)}] 开始 {job.key} · {job.part}", flush=True)
        success, detail = _run_job(job, keep_audio=args.keep_audio)
        if success:
            ok += 1
            print(f"  ✅ {detail}", flush=True)
        else:
            failures.append(f"{job.key}: {detail}")
            print(f"  ❌ {detail}", flush=True)

    print(f"\n完成 {ok}/{len(jobs)}", flush=True)
    if failures:
        print("失败项：", flush=True)
        for item in failures:
            print(f"  - {item}", flush=True)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
