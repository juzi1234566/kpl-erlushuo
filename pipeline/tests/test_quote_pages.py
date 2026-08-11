import sys
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from ai.quote_pages import enrich_payload_pages, match_quote_page  # noqa: E402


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


if __name__ == "__main__":
    unittest.main()
