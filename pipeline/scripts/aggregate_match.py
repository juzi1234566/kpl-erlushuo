"""跨解说综合评：汇总一场比赛所有解说的观点 → AI 对每队/每人写醒目整体评价。

用更强的模型（默认 deepseek-reasoner）生成，输出 data/insights/_match_{id}.json。

用法：python -m scripts.aggregate_match --match-id 2026071703
"""

from __future__ import annotations

import argparse
import json
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from dotenv import load_dotenv

load_dotenv(ROOT / ".env")

SYSTEM = """你是最懂 KPL 的赛评人。多位专业二路解说对同一场比赛的观点已经结构化地摆在你面前，
现在写出这场比赛的【权威赛评】——一篇说得准、敢下判断、有见地的复盘。

读者要的不是面面俱到的信息罗列，是搞懂三件事：
这场比赛的本质是什么？为什么会这样？哪里值得回味？

写作铁律：
1. 【敢下判断】旗帜鲜明地给结论：胜负手是什么、谁赢在哪、责任在谁。
   不许和稀泥（「双方都有亮点」这种话禁止出现）。多数解说的共识就是你下判断的底气。
2. 【判断必须有依据】每个关键判断都说清依据——是几位解说的共识、或哪个具体事实。
   你的权威性来自「这不是一家之言」。素材里没有的不许编。
3. 【有见地，不是有信息】BP 部分要讲«思路»：教练想解决什么问题、这套体系的胜负逻辑
   是什么、赌对了还是赌错了——不是罗列 ban 了什么。局势部分要讲«因果»：
   优势怎么建立的、怎么丢的、转折为什么发生——不是流水账。
4. 【具体】落到局数、英雄、具体的团战。用 **粗体** 标关键信息（英雄名/关键操作/胜负手）。
5. 有真分歧就直说「X位认为…，另X位认为…」——专业圈的分歧本身就是重要信息；
   没有分歧别硬造。
6. 禁止「解说认为/XX说」的转述腔（依据标注除外）；禁止嘲讽与人身攻击，批评客观有据。
输出 JSON（字段值内可用 **粗体**）：
{
  "verdict": "这场比赛的核心判断，一句话下死结论，30-50字",
  "bp": "BP 层面的解读：双方教练思路、谁的理解更深、赌在哪里、结果如何，120-220字",
  "story": [{"title": "小标题≤12字", "text": "80-160字"}] — 按比赛进程讲清因果，3-5段，
           覆盖：优势如何建立/如何易手/决定性转折/终局,
  "calls": [{"claim": "敢下的判断≤40字", "basis": "依据：N位解说共识 或 具体事实，≤60字"}] — 2-4条，
           至少包含：本场胜负手、本场最佳表现、失利方最大问题,
  "highlight": "这场比赛最值得回味的地方（一波团/一个决策/一个故事线），80-150字",
  "dissent": "解说圈的真实分歧：谁和谁在什么问题上看法相反（没有就空字符串）"
}"""


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--match-id", required=True)
    # 汇总各家已提炼好的观点属于归纳整理，不需要深度推理模型（贵 2-4 倍）；
    # 留 AGGREGATE_MODEL 环境变量以便想用更强模型时临时切回
    parser.add_argument("--model", default=os.getenv("AGGREGATE_MODEL") or "")
    args = parser.parse_args()

    from ai.deepseek_client import DeepSeekClient, parse_json_lenient
    from db.supabase_client import SupabaseRest
    from vod_pipeline import _match_meta

    insights_dir = ROOT / "data" / "insights"
    sources = []
    for f in sorted(insights_dir.glob("*.json")):
        if f.name.startswith("_") or f.name.endswith(".orig.json"):
            continue
        d = json.loads(f.read_text(encoding="utf-8"))
        if str(d.get("match_id")) != str(args.match_id):
            continue
        core = d.get("series") or d  # 新格式取系列层
        sources.append(
            {
                "解说": d.get("caster"),
                "整场": core.get("overall"),
                "战队": core.get("teams"),
                "选手": core.get("players"),
                "败因": core.get("blame"),
            }
        )
    if len(sources) < 1:
        print("该比赛没有可汇总的解说观点")
        sys.exit(1)

    db = SupabaseRest()
    meta = _match_meta(db, args.match_id)
    user = json.dumps({"比赛信息": meta, "各解说观点": sources}, ensure_ascii=False)

    client = DeepSeekClient(timeout=600.0)
    model = args.model or client.model  # 未指定就跟随全局配置的默认模型
    print(f"综合 {len(sources)} 位解说观点，模型 {model} …")
    text, usage = client.chat(system=SYSTEM, user=user, temperature=0.5, model=model)
    data = parse_json_lenient(text)
    if not isinstance(data, dict):
        print("综合评输出无效")
        sys.exit(1)

    out = insights_dir / f"_match_{args.match_id}.json"
    payload = {
        "match_id": str(args.match_id),
        "model": model,
        "caster_count": len(sources),
        **data,
    }
    out.write_text(json.dumps(payload, ensure_ascii=False, indent=1), encoding="utf-8")
    print(f"已生成 {out.name} | tokens {usage.get('prompt_tokens')}+{usage.get('completion_tokens')}")
    print("定调:", data.get("headline"))
    for t in data.get("teams") or []:
        print(f"【{t.get('name')}】{t.get('consensus')} - {str(t.get('text'))[:60]}")


if __name__ == "__main__":
    main()
