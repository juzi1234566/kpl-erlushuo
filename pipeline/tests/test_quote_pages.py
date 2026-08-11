import sys
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from ai.quote_pages import enrich_payload_pages, match_quote_page  # noqa: E402
from scripts.backfill_featured_pages import complete_contiguous_pages, resolve_pages  # noqa: E402


class QuotePageTest(unittest.TestCase):
    def test_matches_unique_transcript_page(self) -> None:
        match = match_quote_page(
            "这把KSG是要拿钟馗的节奏",
            {6: "第一局的其他内容", 8: "他说这把KSG是要拿钟馗的节奏然后锁了英雄"},
        )
        self.assertIsNotNone(match)
        self.assertEqual(match[0], 8)

    def test_ambiguous_quote_is_not_guessed(self) -> None:
        self.assertIsNone(match_quote_page("这把阵容不错", {6: "这把阵容不错", 7: "这把阵容不错"}))

    def test_enriches_games_and_predictions(self) -> None:
        payload = {
            "games": [{"game_no": 2, "quote": {"t": "10:04", "text": "原话"}}],
            "prediction_check": [{"t": "10:04", "said": "钟馗预测"}],
        }
        stats = enrich_payload_pages(payload, [6, 8], {6: "其他", 8: "钟馗预测"})
        self.assertEqual(payload["games"][0]["page"], 8)
        self.assertEqual(payload["games"][0]["quote"]["page"], 8)
        self.assertEqual(payload["prediction_check"][0]["page"], 8)
        self.assertEqual(stats["unresolved"], 0)

    def test_partial_review_uses_official_game_count_for_pages(self) -> None:
        row = {
            "match_id": "no-local-fixture",
            "page_start": 4,
            "payload": {"games": [{"game_no": 1}, {"game_no": 2}, {"game_no": 3}]},
        }

        self.assertEqual(resolve_pages(row, official_game_count=5), [4, 5, 6, 7, 8])

    def test_incomplete_known_pages_extend_only_when_contiguous(self) -> None:
        self.assertEqual(complete_contiguous_pages([49, 50, 51, 52, 53], 6), [49, 50, 51, 52, 53, 54])
        self.assertEqual(complete_contiguous_pages([6, 9], 3), [6, 9])


if __name__ == "__main__":
    unittest.main()
