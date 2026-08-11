import json
import sys
import tempfile
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from scripts.prepare_codex_featured import BUILTIN_TARGETS  # noqa: E402
from scripts.validate_codex_featured import validate_featured_file  # noqa: E402


MATCH_ID = "test-split-match"


def _transcript(*, page: int, game_no: int, text: str) -> dict:
    return {
        "segments": [
            {
                "start_ms": 1000,
                "end_ms": 5000,
                "speaker": "spk0",
                "text": text,
            },
            {
                "start_ms": 5000,
                "end_ms": 7000,
                "speaker": "spk1",
                "text": "背景官方解说不能作为引用来源",
            },
        ],
        "meta": {
            "speaker_map": {"spk0": "up", "spk1": "other"},
            "caster": "时间",
            "game_no": game_no,
            "bvid": "BV1test",
            "page": page,
            "part": f"时间 {game_no}",
        },
    }


def _featured() -> dict:
    return {
        "match_id": MATCH_ID,
        "caster": "时间",
        "bvid": "BV1test",
        # 第 2 局横跨 P7/P8；pages 仍是一局一个 canonical 页。
        "pages": [6, 7, 9],
        "review": {
            "verdict": "**阵容执行力决定了系列赛走向。**",
            "lede": "前期建立的主动权最终转化成连续推进，失利方始终没找到反制办法。",
            "sections": [
                {
                    "title": "执行力拉开差距",
                    "text": "主动方围绕兵线持续压缩地图，关键团处理得更完整。",
                    "quote": {
                        "t": "00:01",
                        "text": "WST这把大司命必须先进场",
                        "raw_text": "WCD这把大师命必须先进场",
                        "page": 8,
                        "game_no": 2,
                    },
                }
            ],
            "review": "失利方的问题集中在资源置换和接团时机，两处犹豫连续放大劣势。",
            "prediction_check": [
                {
                    "t": "00:01",
                    "said": "第一局我更看好主动进攻的一方",
                    "verdict": "应验",
                    "note": "主动进攻的一方赢下首局。",
                    "page": 6,
                    "game_no": 1,
                }
            ],
            "quotes": [],
            "takeaway": "阵容只是起点，能否把兵线、资源和开团窗口连起来才是胜负手。",
        },
        "games": [
            {
                "game_no": 1,
                "page": 6,
                "headline": "主动进攻阵容兑现前期优势拿下首局",
                "bp": "一方强化前期碰撞，另一方更依赖发育，阵容曲线决定了主动权归属。",
                "flow": "主动方先拿线权，再围绕野区资源滚起优势，最终利用兵线完成推进。",
                "turning_point": "中期关键资源团打出人数差，地图控制从此完全倒向主动方。",
                "quote": {
                    "t": "00:01",
                    "text": "第一局我更看好主动进攻的一方",
                    "page": 6,
                    "game_no": 1,
                },
            },
            {
                "game_no": 2,
                "page": 7,
                "headline": "第二局跨分段鏖战，接团选择成为分水岭",
                "bp": "双方阵容都有正面能力，差别在于谁能先占住关键区域并逼出技能。",
                "flow": "前半段局势胶着，续页中的一次错误接团让均势瞬间变成推进节奏。",
                "turning_point": "续页开局的关键团决策失误，直接让对手接管后续地图资源。",
                "quote": {
                    "t": "00:01",
                    "text": "第二局这波不应该接团",
                    "page": 8,
                    "game_no": 2,
                },
            },
            {
                "game_no": 3,
                "page": 9,
                "headline": "决胜局依靠兵线牵制锁定系列赛",
                "bp": "决胜局补足了前排与持续输出，阵容在中后期拥有更稳定的容错。",
                "flow": "双方前期互有交换，主动方通过边线牵制创造多打少，逐步拆掉高地。",
                "turning_point": "边线先推到高地迫使回防，正面随即开团并终结比赛。",
                "quote": {
                    "t": "00:01",
                    "text": "第三局兵线已经处理不过来了",
                    "page": 9,
                    "game_no": 3,
                },
            },
        ],
        "cross": {},
        "generated_at": "2026-08-11T12:00:00",
    }


class ValidateCodexFeaturedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        (self.root / "data" / "featured").mkdir(parents=True)
        (self.root / "data" / "transcripts").mkdir(parents=True)
        (self.root / "data" / "insights").mkdir(parents=True)
        texts = {
            6: (1, "第一局我更看好主动进攻的一方"),
            7: (2, "第二局前半段双方都没有拉开差距"),
            8: (2, "第二局这波不应该接团，WCD这把大师命必须先进场"),
            9: (3, "第三局兵线已经处理不过来了"),
        }
        for page, (game_no, text) in texts.items():
            path = self.root / "data" / "transcripts" / f"BV1test_p{page}-{page}.json"
            path.write_text(
                json.dumps(_transcript(page=page, game_no=game_no, text=text), ensure_ascii=False),
                encoding="utf-8",
            )
        (self.root / "data" / "insights" / f"_stats_{MATCH_ID}.json").write_text(
            json.dumps(
                {"match_id": MATCH_ID, "games": [{"game_no": i} for i in (1, 2, 3)]}
            ),
            encoding="utf-8",
        )

    def tearDown(self) -> None:
        self.temp.cleanup()

    def _write(self, payload: dict) -> Path:
        path = self.root / "data" / "featured" / f"{payload['match_id']}.json"
        path.write_text(json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        return path

    def _write_builtin(self) -> tuple[dict, Path]:
        match_id = "2026071701"
        target = BUILTIN_TARGETS[match_id]
        body = "阵容执行力决定了比赛最终走向"
        games = []
        for page, game_no in target.page_games:
            source_text = f"第{game_no}局这段真实引用内容足够长"
            transcript = _transcript(page=page, game_no=game_no, text=source_text)
            transcript["meta"].update(
                {"bvid": target.bvid, "caster": target.caster, "match_id": match_id}
            )
            transcript_path = (
                self.root
                / "data"
                / "transcripts"
                / f"{target.bvid}_p{page}-{page}.json"
            )
            transcript_path.write_text(
                json.dumps(transcript, ensure_ascii=False), encoding="utf-8"
            )
            games.append(
                {
                    "game_no": game_no,
                    "page": page,
                    "headline": body,
                    "bp": body,
                    "flow": body,
                    "turning_point": body,
                    "quote": {
                        "t": "00:01",
                        "text": source_text,
                        "page": page,
                        "game_no": game_no,
                    },
                }
            )
        payload = {
            "match_id": match_id,
            "caster": target.caster,
            "bvid": target.bvid,
            "pages": [34, 35, 36],
            "generation": {
                "method": "codex-direct",
                "external_llm_api": False,
            },
            "review": {
                "verdict": body,
                "lede": body,
                "sections": [{"title": "执行力", "text": body}],
                "review": body,
                "prediction_check": [],
                "quotes": [],
                "takeaway": body,
            },
            "games": games,
            "cross": {},
        }
        (self.root / "data" / "insights" / f"_stats_{match_id}.json").write_text(
            json.dumps(
                {"match_id": match_id, "games": [{"game_no": i} for i in (1, 2, 3)]}
            ),
            encoding="utf-8",
        )
        return payload, self._write(payload)

    def test_valid_split_page_and_corrected_quote_with_raw_text(self) -> None:
        report = validate_featured_file(self._write(_featured()), root=self.root)
        self.assertTrue(report.ok, [item.message for item in report.errors])

    def test_fabricated_display_quote_cannot_hide_behind_raw_text(self) -> None:
        payload = _featured()
        payload["review"]["sections"][0]["quote"]["text"] = (
            "完全捏造且与原话毫无关系的展示内容"
        )

        report = validate_featured_file(self._write(payload), root=self.root)

        self.assertIn("source_display_mismatch", {item.code for item in report.errors})

    def test_wrong_quote_page_and_timestamp_are_rejected(self) -> None:
        payload = _featured()
        quote = payload["games"][1]["quote"]
        quote["page"] = 7
        quote["t"] = "00:12"
        report = validate_featured_file(self._write(payload), root=self.root)
        codes = {item.code for item in report.errors}
        self.assertIn("source_text_not_found", codes)

    def test_exact_quote_with_wrong_timestamp_is_rejected(self) -> None:
        payload = _featured()
        payload["games"][0]["quote"]["t"] = "00:12"
        report = validate_featured_file(self._write(payload), root=self.root)
        self.assertIn("source_timestamp_mismatch", {item.code for item in report.errors})

    def test_background_speaker_cannot_be_used_as_source(self) -> None:
        payload = _featured()
        payload["games"][0]["quote"].update(
            {"t": "00:05", "text": "背景官方解说不能作为引用来源"}
        )
        report = validate_featured_file(self._write(payload), root=self.root)
        self.assertIn("source_text_not_found", {item.code for item in report.errors})

    def test_canonical_pages_are_one_per_game(self) -> None:
        payload = _featured()
        payload["pages"] = [6, 7, 8, 9]
        report = validate_featured_file(self._write(payload), root=self.root)
        self.assertIn("pages_game_count", {item.code for item in report.errors})

    def test_third_person_narration_is_rejected(self) -> None:
        payload = _featured()
        payload["review"]["sections"][0]["text"] = "时间在03:15直接指出这波不该接团。"
        report = validate_featured_file(self._write(payload), root=self.root)
        codes = {item.code for item in report.errors}
        self.assertIn("third_person_frame", codes)
        self.assertIn("inline_timestamp", codes)

    def test_transcript_match_id_must_match_when_present(self) -> None:
        transcript_path = self.root / "data" / "transcripts" / "BV1test_p6-6.json"
        transcript = json.loads(transcript_path.read_text(encoding="utf-8"))
        transcript["meta"]["match_id"] = "another-match"
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

        report = validate_featured_file(self._write(_featured()), root=self.root)

        self.assertIn("transcript_match_id_mismatch", {item.code for item in report.errors})

    def test_short_continuous_segments_can_form_one_quote(self) -> None:
        transcript_path = self.root / "data" / "transcripts" / "BV1test_p6-6.json"
        transcript = _transcript(page=6, game_no=1, text="unused")
        transcript["segments"] = [
            {
                "start_ms": 1_000,
                "end_ms": 2_000,
                "speaker": "spk0",
                "text": "第一局我更看好",
            },
            {
                "start_ms": 2_500,
                "end_ms": 4_000,
                "speaker": "spk0",
                "text": "主动进攻的一方",
            },
        ]
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

        report = validate_featured_file(self._write(_featured()), root=self.root)

        self.assertTrue(report.ok, [item.message for item in report.errors])

    def test_segments_separated_by_599_seconds_cannot_form_fake_quote(self) -> None:
        transcript_path = self.root / "data" / "transcripts" / "BV1test_p6-6.json"
        transcript = _transcript(page=6, game_no=1, text="unused")
        transcript["segments"] = [
            {
                "start_ms": 1_000,
                "end_ms": 2_000,
                "speaker": "spk0",
                "text": "第一局我更看好",
            },
            {
                "start_ms": 600_000,
                "end_ms": 602_000,
                "speaker": "spk0",
                "text": "主动进攻的一方",
            },
        ]
        transcript_path.write_text(json.dumps(transcript, ensure_ascii=False), encoding="utf-8")

        report = validate_featured_file(self._write(_featured()), root=self.root)

        self.assertIn("source_text_not_found", {item.code for item in report.errors})

    def test_builtin_target_accepts_verified_identity_and_page_mapping(self) -> None:
        payload, path = self._write_builtin()

        report = validate_featured_file(path, root=self.root)

        self.assertTrue(report.ok, [item.message for item in report.errors])
        self.assertEqual(payload["generation"]["method"], "codex-direct")
        self.assertIs(payload["generation"]["external_llm_api"], False)

    def test_builtin_target_requires_generation_object(self) -> None:
        for replacement in (None, "codex-direct"):
            with self.subTest(replacement=replacement):
                payload, _path = self._write_builtin()
                if replacement is None:
                    payload.pop("generation")
                    expected_code = "generation_required"
                else:
                    payload["generation"] = replacement
                    expected_code = "generation_schema"

                report = validate_featured_file(self._write(payload), root=self.root)

                self.assertIn(expected_code, {item.code for item in report.errors})

    def test_builtin_target_rejects_wrong_method_or_external_api(self) -> None:
        cases = (
            ("method", "external-api", "generation_method"),
            ("external_llm_api", True, "generation_external_llm_api"),
        )
        for key, value, expected_code in cases:
            with self.subTest(key=key, value=value):
                payload, _path = self._write_builtin()
                payload["generation"][key] = value

                report = validate_featured_file(self._write(payload), root=self.root)

                self.assertIn(expected_code, {item.code for item in report.errors})

    def test_builtin_target_rejects_top_level_tokens(self) -> None:
        payload, _path = self._write_builtin()
        payload["tokens"] = {"input": 1, "output": 1}

        report = validate_featured_file(self._write(payload), root=self.root)

        self.assertIn("tokens_forbidden", {item.code for item in report.errors})

    def test_legacy_generation_is_optional_but_must_be_object_when_present(self) -> None:
        payload = _featured()
        payload["generation"] = "legacy-generator"

        report = validate_featured_file(self._write(payload), root=self.root)

        self.assertIn("generation_schema", {item.code for item in report.errors})

    def test_legacy_typed_generation_values_and_tokens_remain_compatible(self) -> None:
        payload = _featured()
        payload["generation"] = {
            "method": "legacy-external-generator",
            "external_llm_api": True,
        }
        payload["tokens"] = {"input": 1, "output": 1}

        report = validate_featured_file(self._write(payload), root=self.root)

        self.assertTrue(report.ok, [item.message for item in report.errors])

    def test_builtin_target_rejects_wrong_identity_and_canonical_pages(self) -> None:
        payload, _path = self._write_builtin()
        payload["bvid"] = "BV1wrong"
        payload["caster"] = "错误主播"
        payload["pages"] = [35, 34, 36]

        report = validate_featured_file(self._write(payload), root=self.root)
        codes = {item.code for item in report.errors}

        self.assertIn("target_bvid_mismatch", codes)
        self.assertIn("target_caster_mismatch", codes)
        self.assertIn("target_canonical_pages_mismatch", codes)

    def test_builtin_target_rejects_source_outside_physical_pages_or_wrong_game(self) -> None:
        payload, _path = self._write_builtin()
        payload["review"]["quotes"] = [
            {
                "t": "00:01",
                "text": "不存在的页也不能作为本场来源",
                "page": 99,
                "game_no": 1,
            },
            {
                "t": "00:01",
                "text": "第2局这段真实引用内容足够长",
                "page": 35,
                "game_no": 1,
            },
        ]

        report = validate_featured_file(self._write(payload), root=self.root)
        codes = {item.code for item in report.errors}

        self.assertIn("source_page_outside_target", codes)
        self.assertIn("source_target_game_mismatch", codes)


if __name__ == "__main__":
    unittest.main()
