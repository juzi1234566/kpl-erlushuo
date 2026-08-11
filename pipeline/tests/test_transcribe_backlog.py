import json
import sys
import tempfile
import unittest
import wave
from pathlib import Path
from unittest import mock


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from media.audio_downloader import _valid_wav  # noqa: E402
from scripts import transcribe_backlog as backlog  # noqa: E402


def _job(page: int) -> backlog.BacklogJob:
    return backlog.BacklogJob(
        bvid="BV1test",
        page=page,
        cid=1000 + page,
        caster="时间",
        game_no=page,
        part=f"时间 {page}",
        duration_s=60,
        pubdate=1,
        video_title="二路测试",
    )


class TranscribeBacklogTest(unittest.TestCase):
    def test_collects_local_team_player_and_hero_hotwords(self) -> None:
        words = backlog._collect_hotwords(
            {
                "games": [
                    {
                        "teams": {"1": {"name": "成都AG超玩会"}},
                        "bans": [{"hero": "大司命"}],
                        "picks": [{"hero": "镜"}],
                        "players": [
                            {"team": "成都AG超玩会", "player": "钟意", "hero": "镜"}
                        ],
                    }
                ]
            }
        )
        self.assertIn("成都AG超玩会", words)
        self.assertIn("钟意", words)
        self.assertIn("大司命", words)
        self.assertEqual(words.count("镜"), 1)

    def test_stable_shards_cover_each_job_once(self) -> None:
        jobs = [_job(page) for page in range(1, 31)]
        shards = [backlog.select_shard(jobs, shard_count=3, shard_index=i) for i in range(3)]
        keys = [job.key for shard in shards for job in shard]
        self.assertCountEqual(keys, [job.key for job in jobs])
        self.assertEqual(len(keys), len(set(keys)))

        remaining = jobs[1:]
        for job in remaining:
            original = next(i for i, shard in enumerate(shards) if job in shard)
            current = next(
                i
                for i in range(3)
                if job in backlog.select_shard(remaining, shard_count=3, shard_index=i)
            )
            self.assertEqual(current, original)

    def test_discover_jobs_can_filter_exact_physical_pages(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(
            backlog, "ROOT", Path(tmp)
        ):
            root = Path(tmp)
            (root / "data" / "raw").mkdir(parents=True)
            (root / "data" / "raw" / "bili_view_BV1test.json").write_text(
                json.dumps(
                    {
                        "bvid": "BV1test",
                        "title": "二路测试",
                        "pages": [
                            {"page": 7, "cid": 77, "part": "时间 1", "duration": 60},
                            {"page": 8, "cid": 88, "part": "时间 2", "duration": 60},
                        ],
                    }
                ),
                encoding="utf-8",
            )

            jobs = backlog.discover_jobs(caster="时间", bvids={"BV1test"}, pages={8})

            self.assertEqual([job.key for job in jobs], ["BV1test_p8-8"])

    def test_complete_transcript_rejects_partial_or_invalid_json(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transcript.json"
            path.write_text('{"segments": [', encoding="utf-8")
            self.assertFalse(backlog._is_complete_transcript(path))
            path.write_text(
                json.dumps(
                    {
                        "segments": [
                            {
                                "start_ms": 0,
                                "end_ms": 100,
                                "speaker": "spk0",
                                "text": "有效文本",
                            }
                        ]
                    }
                ),
                encoding="utf-8",
            )
            self.assertFalse(backlog._is_complete_transcript(path))

    def test_complete_transcript_accepts_valid_segments_and_metadata(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transcript.json"
            path.write_text(
                json.dumps(
                    {
                        "segments": [
                            {
                                "start_ms": 0,
                                "end_ms": 100,
                                "speaker": "spk0",
                                "text": "有效文本",
                            }
                        ],
                        "meta": {
                            "speaker_map": {"spk0": "up"},
                            "page": 7,
                            "game_no": 1,
                            "bvid": "BV1test",
                            "caster": "时间",
                        },
                    }
                ),
                encoding="utf-8",
            )
            self.assertTrue(backlog._is_complete_transcript(path))

    def test_complete_transcript_rejects_metadata_for_another_job(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transcript.json"
            path.write_text(
                json.dumps(
                    {
                        "segments": [
                            {
                                "start_ms": 0,
                                "end_ms": 100,
                                "speaker": "spk0",
                                "text": "有效文本",
                            }
                        ],
                        "meta": {
                            "speaker_map": {"spk0": "up"},
                            "page": 8,
                            "game_no": 1,
                            "bvid": "BV1test",
                            "caster": "时间",
                        },
                    }
                ),
                encoding="utf-8",
            )

            self.assertTrue(backlog._is_complete_transcript(path))
            self.assertFalse(backlog._is_complete_transcript(path, expected=_job(7)))

    def test_complete_transcript_rejects_damaged_metadata(self) -> None:
        valid_meta = {
            "speaker_map": {"spk0": "up"},
            "page": 7,
            "game_no": 1,
            "bvid": "BV1test",
            "caster": "时间",
        }
        damaged_values = {
            "missing_meta": None,
            "empty_speaker_map": {**valid_meta, "speaker_map": {}},
            "speaker_map_without_up": {
                **valid_meta,
                "speaker_map": {"spk0": "other"},
            },
            "invalid_page": {**valid_meta, "page": 0},
            "invalid_game_no": {**valid_meta, "game_no": True},
            "empty_bvid": {**valid_meta, "bvid": " "},
            "empty_caster": {**valid_meta, "caster": ""},
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "transcript.json"
            for case, meta in damaged_values.items():
                with self.subTest(case=case):
                    path.write_text(
                        json.dumps(
                            {
                                "segments": [
                                    {
                                        "start_ms": 0,
                                        "end_ms": 100,
                                        "speaker": "spk0",
                                        "text": "有效文本",
                                    }
                                ],
                                "meta": meta,
                            }
                        ),
                        encoding="utf-8",
                    )
                    self.assertFalse(backlog._is_complete_transcript(path))

    def test_repair_metadata_dry_run_does_not_touch_file(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, mock.patch.object(backlog, "ROOT", Path(tmp)):
            root = Path(tmp)
            (root / "data" / "raw").mkdir(parents=True)
            (root / "data" / "transcripts").mkdir(parents=True)
            (root / "data" / "raw" / "bili_view_BV1test.json").write_text(
                json.dumps(
                    {
                        "bvid": "BV1test",
                        "title": "二路测试",
                        "pages": [
                            {"page": 7, "cid": 77, "part": "时间 2", "duration": 60}
                        ],
                    }
                ),
                encoding="utf-8",
            )
            transcript = root / "data" / "transcripts" / "BV1test_p7-7.json"
            transcript.write_text(
                json.dumps(
                    {
                        "segments": [
                            {
                                "start_ms": 0,
                                "end_ms": 100,
                                "speaker": "spk0",
                                "text": "正文",
                            }
                        ],
                        "meta": {"game_no": 99},
                    }
                ),
                encoding="utf-8",
            )
            before = transcript.read_bytes()
            self.assertEqual(
                backlog.repair_existing_metadata(caster="时间", dry_run=True), 1
            )
            self.assertEqual(transcript.read_bytes(), before)

    def test_wav_validation_checks_format_and_expected_duration(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "audio.wav"
            with wave.open(str(path), "wb") as wav:
                wav.setnchannels(1)
                wav.setsampwidth(2)
                wav.setframerate(16000)
                wav.writeframes(b"\0\0" * 16000)
            self.assertTrue(_valid_wav(path))
            self.assertFalse(_valid_wav(path, expected_duration_s=60))


if __name__ == "__main__":
    unittest.main()
