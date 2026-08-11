import ast
import sys
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from ai.source_pages import attach_prediction_locations  # noqa: E402


class AttachPredictionLocationsTest(unittest.TestCase):
    def test_active_series_prompt_requires_source_id_round_trip(self) -> None:
        tree = ast.parse((PIPELINE / "ai" / "featured_review.py").read_text(encoding="utf-8"))
        series_system = next(
            node.value.value
            for node in tree.body
            if isinstance(node, ast.Assign)
            and any(isinstance(target, ast.Name) and target.id == "SERIES_SYSTEM" for target in node.targets)
            and isinstance(node.value, ast.Constant)
            and isinstance(node.value.value, str)
        )
        self.assertIn('"source_id": "原样复制输入中的预测ID"', series_system)

    def test_source_id_survives_writer_reordering(self) -> None:
        review = {
            "prediction_check": [
                {
                    "source_id": "g3-p8-n0",
                    "page": 99,
                    "game_no": 9,
                    "t": "10:04",
                    "said": "这把KSG是要拿钟馗的节奏",
                }
            ]
        }
        sources = [
            {
                "source_id": "g3-p8-n0",
                "game_no": 3,
                "page": 8,
                "t": "10:04",
                "said": "这把KSG是要拿钟馗的节奏",
            }
        ]

        attach_prediction_locations(review, sources)

        prediction = review["prediction_check"][0]
        self.assertEqual(prediction["game_no"], 3)
        self.assertEqual(prediction["page"], 8)
        self.assertNotIn("source_id", prediction)

    def test_legacy_writer_output_matches_by_quote_and_timestamp(self) -> None:
        review = {
            "prediction_check": [
                {"t": "06:57", "said": "我比较看好KSG啊，但是也不好说啊。"}
            ]
        }
        sources = [
            {
                "source_id": "g1-p6-n0",
                "game_no": 1,
                "page": 6,
                "t": "06:57",
                "said": "我比较看好KSG啊，但是也不好说啊",
            }
        ]

        attach_prediction_locations(review, sources)

        self.assertEqual(review["prediction_check"][0]["page"], 6)

    def test_unmatched_prediction_does_not_get_fake_page(self) -> None:
        review = {
            "prediction_check": [
                {
                    "source_id": "writer-invented",
                    "page": 99,
                    "game_no": 9,
                    "t": "01:00",
                    "said": "完全不同的内容",
                }
            ]
        }

        attach_prediction_locations(review, [])

        prediction = review["prediction_check"][0]
        self.assertNotIn("page", prediction)
        self.assertNotIn("game_no", prediction)
        self.assertNotIn("source_id", prediction)

    def test_wrong_or_repeated_source_id_is_not_trusted(self) -> None:
        review = {
            "prediction_check": [
                {"source_id": "g2-p7-n0", "t": "02:00", "said": "真实原话"},
                {"source_id": "g2-p7-n0", "t": "09:00", "said": "另一句话"},
            ]
        }
        sources = [
            {
                "source_id": "g2-p7-n0",
                "game_no": 2,
                "page": 7,
                "t": "02:00",
                "said": "真实原话",
            }
        ]

        attach_prediction_locations(review, sources)

        self.assertEqual(review["prediction_check"][0]["page"], 7)
        self.assertNotIn("page", review["prediction_check"][1])
        self.assertNotIn("source_id", review["prediction_check"][1])


if __name__ == "__main__":
    unittest.main()
