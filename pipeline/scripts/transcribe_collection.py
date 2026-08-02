# -*- coding: utf-8 -*-
"""只做转写：下载分P音频 → FunASR 转写 → 落盘，转完即删音频。

主笔赛评管线的输入就是转写稿，不需要旧的多解说分析（那套要 300 次 AI 调用）。
音频转完就没用了，留着会撑爆磁盘（服务器曾因 36G 音频塞满 50G 盘导致管线静默失效）。

用法：
  python -m scripts.transcribe_collection --bvid BV1xxx --pages 5,6,7,8 [--match-id 2026073103]
"""

from __future__ import annotations

import argparse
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


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--bvid", required=True)
    ap.add_argument("--pages", required=True, help="逗号分隔，如 5,6,7,8")
    ap.add_argument("--match-id", help="给热词表用；不传则用通用词表")
    ap.add_argument("--keep-audio", action="store_true", help="保留音频（默认转完即删）")
    ap.add_argument("--force", action="store_true", help="已有转写也重跑")
    args = ap.parse_args()

    from asr.funasr_transcriber import save_transcript, transcribe
    from asr.speaker_attribution import attribute_speakers
    from media.audio_downloader import audio_key, download_audio

    hotword = ""
    if args.match_id:
        try:
            from vod_pipeline import match_roster_and_hotwords

            _, hotword = match_roster_and_hotwords(args.match_id)
        except Exception as exc:  # noqa: BLE001
            print(f"[{ts()}] 热词加载失败（{exc}），用通用词表", flush=True)

    pages = [int(x) for x in args.pages.split(",") if x.strip()]
    audio_dir = ROOT / "data" / "audio"
    ok = 0

    for page in pages:
        key = audio_key(args.bvid, [page])
        out = ROOT / "data" / "transcripts" / f"{key}.json"
        if out.exists() and not args.force:
            print(f"[{ts()}] P{page} 转写已存在，跳过", flush=True)
            ok += 1
            continue

        t0 = time.time()
        try:
            wav = download_audio(args.bvid, audio_dir, pages=[page])
        except Exception as exc:  # noqa: BLE001
            print(f"[{ts()}] P{page} 下载失败：{exc}", flush=True)
            continue
        print(f"[{ts()}] P{page} 音频 {wav.stat().st_size // 1024 // 1024} MB", flush=True)

        try:
            segments = transcribe(wav, hotword=hotword)
            attribution = attribute_speakers(segments, wav)
            out.parent.mkdir(parents=True, exist_ok=True)
            save_transcript(
                out,
                segments,
                {
                    "speaker_map": attribution.mapping,
                    "attribution_confidence": attribution.confidence,
                },
            )
            ok += 1
            print(
                f"[{ts()}] P{page} 转写完成 {len(segments)} 段 "
                f"耗时 {time.time()-t0:.0f}s 归属置信 {attribution.confidence:.2f}",
                flush=True,
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[{ts()}] P{page} 转写失败：{exc}", flush=True)
        finally:
            if not args.keep_audio:
                wav.unlink(missing_ok=True)

    print(f"[{ts()}] 完成 {ok}/{len(pages)} 局", flush=True)
    sys.exit(0 if ok == len(pages) else 1)


if __name__ == "__main__":
    main()
