import sys
import unittest
from pathlib import Path


PIPELINE = Path(__file__).resolve().parents[1]
if str(PIPELINE) not in sys.path:
    sys.path.insert(0, str(PIPELINE))

from scripts.render_codex_featured import render_featured_text  # noqa: E402


class RenderCodexFeaturedTest(unittest.TestCase):
    def test_renders_ai_label_and_real_source_page(self) -> None:
        text = render_featured_text(
            {
                "caster": "时间",
                "review": {
                    "verdict": "核心",
                    "lede": "导语",
                    "sections": [
                        {
                            "title": "主题",
                            "text": "正文",
                            "quote": {
                                "page": 7,
                                "t": "01:23",
                                "text": "修正后的段落原话",
                                "raw_text": "未经修正的段落原话",
                            },
                        }
                    ],
                    "review": "复盘",
                    "prediction_check": [],
                    "quotes": [
                        {
                            "page": 9,
                            "t": "23:45",
                            "text": "修正后的独立原声",
                            "raw_text": "未经修正的独立原声",
                        }
                    ],
                    "takeaway": "结论",
                },
                "games": [
                    {
                        "game_no": 2,
                        "headline": "标题",
                        "bp": "BP",
                        "flow": "走势",
                        "turning_point": "转折",
                        "quote": {"page": 8, "t": "12:34", "text": "原话"},
                    }
                ],
                "cross": {},
            }
        )
        self.assertIn("AI整理", text)
        self.assertIn("原话[P7 01:23]「修正后的段落原话」", text)
        self.assertLess(text.index("正文"), text.index("原话[P7 01:23]"))
        self.assertIn("原话[P8 12:34]", text)
        self.assertIn("【原声】", text)
        self.assertIn("[P9 23:45]「修正后的独立原声」", text)
        self.assertNotIn("未经修正", text)
        self.assertIn("【记住这些】结论", text)


if __name__ == "__main__":
    unittest.main()
