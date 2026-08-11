from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from scripts.prepare_codex_featured import (  # noqa: E402
    BUILTIN_TARGETS,
    ContextError,
    build_context,
    render_markdown,
)


class PrepareCodexFeaturedTest(unittest.TestCase):
    def setUp(self) -> None:
        self.temporary = tempfile.TemporaryDirectory()
        self.root = Path(self.temporary.name)

    def tearDown(self) -> None:
        self.temporary.cleanup()

    def write_transcript(
        self,
        match_id: str,
        page: int,
        game_no: int,
        *,
        speaker_map: dict[str, str] | None = None,
        attribution_confidence: float | None = 0.9,
        attribution_needs_review: bool = False,
        up_text: str | None = None,
    ) -> None:
        target = BUILTIN_TARGETS[match_id]
        path = (
            self.root
            / "data"
            / "transcripts"
            / f"{target.bvid}_p{page}-{page}.json"
        )
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(
            json.dumps(
                {
                    "meta": {
                        "match_id": match_id,
                        "bvid": target.bvid,
                        "caster": target.caster,
                        "page": page,
                        "game_no": game_no,
                        "part": f"时间 {game_no}",
                        "speaker_map": speaker_map
                        if speaker_map is not None
                        else {"spk0": "other", "spk1": "up"},
                        "attribution_confidence": attribution_confidence,
                        "attribution_needs_review": attribution_needs_review,
                    },
                    "segments": [
                        {
                            "start_ms": 1_000,
                            "end_ms": 2_000,
                            "speaker": "spk0",
                            "text": f"P{page} 官方播报",
                        },
                        {
                            "start_ms": page * 60_000 + 5_000,
                            "end_ms": page * 60_000 + 7_000,
                            "speaker": "spk1",
                            "text": f"P{page} 主笔判断" if up_text is None else up_text,
                        },
                    ],
                },
                ensure_ascii=False,
            ),
            encoding="utf-8",
        )

    def populate_match(self, match_id: str) -> None:
        for page, game_no in BUILTIN_TARGETS[match_id].page_games:
            self.write_transcript(match_id, page, game_no)

    def test_builtin_mapping_has_all_fourteen_matches_and_sixty_pages(self) -> None:
        self.assertEqual(len(BUILTIN_TARGETS), 14)
        self.assertEqual(sum(len(target.pages) for target in BUILTIN_TARGETS.values()), 60)

    def test_2403_aggregates_both_split_pages_into_game_two(self) -> None:
        self.populate_match("2026072403")

        context = build_context(BUILTIN_TARGETS["2026072403"], root=self.root)

        self.assertEqual(len(context["games"]), 5)
        self.assertEqual(context["games"][1]["game_no"], 2)
        self.assertEqual(context["games"][1]["pages"], [7, 8])
        self.assertEqual(context["games"][1]["canonical_page"], 7)
        self.assertEqual(context["canonical_pages"], [6, 7, 9, 10, 11])
        self.assertEqual(
            [part["page"] for part in context["games"][1]["transcripts"]], [7, 8]
        )

    def test_both_2701_and_2702_have_real_sixth_game(self) -> None:
        for match_id, sixth_page in (("2026072701", 54), ("2026072702", 12)):
            with self.subTest(match_id=match_id):
                self.populate_match(match_id)
                context = build_context(BUILTIN_TARGETS[match_id], root=self.root)
                self.assertEqual([game["game_no"] for game in context["games"]], list(range(1, 7)))
                self.assertEqual(context["games"][-1]["pages"], [sixth_page])

    def test_3003_includes_existing_page_six_through_page_ten(self) -> None:
        self.populate_match("2026073003")

        context = build_context(BUILTIN_TARGETS["2026073003"], root=self.root)

        self.assertEqual(context["target_pages"], [6, 7, 8, 9, 10])
        self.assertEqual(
            [game["pages"] for game in context["games"]], [[6], [7], [8], [9], [10]]
        )

    def test_filters_strictly_by_meta_speaker_map_and_keeps_page_time(self) -> None:
        self.populate_match("2026071701")

        context = build_context(BUILTIN_TARGETS["2026071701"], root=self.root)
        first = context["games"][0]["transcripts"][0]

        self.assertEqual(first["line_count"], 1)
        self.assertEqual(first["lines"][0]["text"], "P34 主笔判断")
        self.assertEqual(first["lines"][0]["page"], 34)
        self.assertEqual(first["lines"][0]["t"], "34:05")
        markdown = render_markdown(context)
        self.assertIn("[P34 34:05] P34 主笔判断", markdown)
        self.assertNotIn("官方播报", markdown)

    def test_rejects_wrong_repaired_game_number(self) -> None:
        self.populate_match("2026072403")
        self.write_transcript("2026072403", 8, 3)

        with self.assertRaisesRegex(ContextError, r"meta\.game_no=G3，预期 G2"):
            build_context(BUILTIN_TARGETS["2026072403"], root=self.root)

    def test_refuses_partial_context_by_default(self) -> None:
        self.write_transcript("2026072701", 49, 1)

        with self.assertRaisesRegex(ContextError, "还缺 5 个目标转写"):
            build_context(BUILTIN_TARGETS["2026072701"], root=self.root)

    def test_requires_explicit_up_role_in_speaker_map(self) -> None:
        target = BUILTIN_TARGETS["2026071701"]
        self.write_transcript(
            "2026071701", 34, 1, speaker_map={"spk0": "other", "spk1": "other"}
        )

        with self.assertRaisesRegex(ContextError, "没有 UP 声道"):
            build_context(target, root=self.root, require_complete=False)

    def test_warns_for_low_confidence_or_explicit_review_signal(self) -> None:
        self.populate_match("2026071701")
        self.write_transcript(
            "2026071701", 34, 1, attribution_confidence=0.5
        )
        self.write_transcript(
            "2026071701",
            35,
            2,
            attribution_confidence=0.9,
            attribution_needs_review=True,
        )

        context = build_context(BUILTIN_TARGETS["2026071701"], root=self.root)
        warnings = "\n".join(context["warnings"])

        self.assertIn("P34 说话人归属需要人工复核（attribution_confidence=0.50）", warnings)
        self.assertIn("P35 说话人归属需要人工复核", warnings)
        self.assertIn("attribution_needs_review=true", warnings)
        self.assertIn("P34 说话人归属需要人工复核", render_markdown(context))

    def test_zero_up_lines_fail_complete_context(self) -> None:
        self.populate_match("2026071701")
        self.write_transcript("2026071701", 34, 1, up_text="")

        with self.assertRaisesRegex(ContextError, "P34 的 UP 声道没有非空文本"):
            build_context(BUILTIN_TARGETS["2026071701"], root=self.root)

    def test_zero_up_lines_are_retained_as_warning_when_missing_is_allowed(self) -> None:
        self.populate_match("2026071701")
        self.write_transcript("2026071701", 34, 1, up_text="")

        context = build_context(
            BUILTIN_TARGETS["2026071701"], root=self.root, require_complete=False
        )

        self.assertIn("P34 的 UP 声道没有非空文本", context["warnings"])
        first = context["games"][0]["transcripts"][0]
        self.assertEqual(first["page"], 34)
        self.assertEqual(first["line_count"], 0)
        self.assertEqual(first["lines"], [])


if __name__ == "__main__":
    unittest.main()
