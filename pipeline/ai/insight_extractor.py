"""二路解说观点提取：带说话人标签的转写稿 → 详细结构化赛评。

产出维度（按观赛爽点设计）：
- BP 点评：双方教练禁选思路好坏、阵容强弱判断、赛前预测（含应验/打脸判定）
- 局势叙事：前期/中期/后期怎么发展、转折点在哪
- 战队与选手：全过程详细评价（不是一句话总结），高光与低谷
- 分锅：这把输在谁，解说怎么分锅
- 金句：值得单独拿出来的整活/毒奶/暴论原话

流程：map 分块提取候选 → reduce 归并成长文 → 风控过滤 → quote 回源校验。
"""

from __future__ import annotations

import json
import os
from dataclasses import dataclass, field
from typing import Any, Optional

from ai.deepseek_client import DeepSeekClient, FatalLLMError, parse_json_lenient
from asr.funasr_transcriber import Segment

# 一局二路解说转写约 1 万字。chunk 越小 → map 调用次数越多 → 每次都要重付
# 一遍 prompt 模板/roster/赛事信息的输入费。模型上下文都在 64K 以上，装得下，
# 所以按"一局尽量一次喂完"来切，调用次数减半，账单也跟着减半。
CHUNK_CHARS = int(os.getenv("CHUNK_CHARS") or 12000)
CHUNK_OVERLAP = 300
RISK_THRESHOLD = 6.0

# 电竞常用词（ASR 高频错认对象），校对与热词共用
ESPORTS_TERMS = [
    "零封", "被零封", "让一追二", "让二追三", "团灭", "抢龙", "偷家", "大龙", "暴君",
    "主宰", "先知主宰", "兵线", "高地", "水晶", "闪现", "名刀", "金身", "复活甲",
    "破军", "逐日", "红buff", "蓝buff", "一血", "五杀", "经济差", "打野", "中路",
    "对抗路", "发育路", "游走", "开团", "拉扯", "换血", "越塔",
]

POLISH_SYSTEM = """你是电竞视频转写校对员。给你的引用来自语音识别，含同音/近音错字。
只做【最小还原修正】：
- 只修明显的同音错字与识别错误（例：KS级→KSG、被零住→被零封、大师命→大司命）
- 人名/队名/英雄名对齐给定词表
- 不改语序、不增删内容、不润色；拿不准的保持原样
输出 JSON：{"quotes": ["修正后文本", ...]}，数组长度与输入一致、顺序一致。"""

MAP_SYSTEM = """你是电竞解说内容分析师。你收到王者荣耀职业比赛（KPL）二路解说的转写片段。
提取以下几类内容（宁多勿漏，reduce 阶段会归并）：
1. bp——BP/选人阶段的点评：ban 了什么放了什么、教练思路好坏、阵容强弱判断
2. prediction——胜负/局势预测：「这把稳了」「赢不了」之类的判断性发言
3. team_eval——对某支战队的评价（运营、团战、节奏）
4. player_eval——对某位选手的评价（操作、状态、决策、失误）
5. turning_point——关键转折点的点评（抢龙、团战、偷家等改变局势的时刻）
6. golden_quote——金句/整活/暴论/毒奶，单独听都有意思的原话
忽略：单纯的实况复述、与比赛无关的闲聊、广告口播。
只输出合法 JSON，不要 Markdown。"""

MAP_USER_TEMPLATE = """【比赛信息】
{match_meta}

【选手名单】（含本场所用英雄。转写是语音识别产物，人名/英雄名常有同音错字——
必须纠正对齐到名单；解说常用英雄名代指选手，请按名单换算成选手名）
{roster}

【转写片段】（格式：[毫秒时间戳] 文本）
{chunk}

输出 JSON 数组，每项：
{{
  "kind": "bp" | "prediction" | "team_eval" | "player_eval" | "turning_point" | "golden_quote",
  "subject": "涉及的战队或选手名（对齐名单；无明确对象填空字符串）",
  "point": "解说说了什么。必须写清具体事：谁、用什么英雄、在哪个阶段、做了什么、结果如何。禁止只写「表现好/操作细节丰富」这类形容词——那样下游就没素材可用了",
  "quote": {{"text": "解说原话（转写原文的连续子串，15-80字）", "start_ms": 对应时间戳}}
}}
没有可提取内容就输出 []。"""

REDUCE_SYSTEM = """你是资深电竞编辑，把二路解说的观点写成一篇值得读的赛评。
读者是想搞懂这场比赛的人——他要的是「到底发生了什么、为什么赢、为什么输」。

写作铁律：
1. 【必须具体，这是第一位的】每条内容都要落到实处：哪一局、什么英雄、什么时间点、
   做了什么、造成什么结果。写不出具体的就不写，别用形容词凑数。
   ✗ 反例（等于没写，绝对禁止出现）：
     「操作细节丰富，尽力躲避伤害」「完成精彩操作，打出一波精彩团战」
     「关键局表现稳定」「发挥出色」「表现不稳定」「中后期爆发亮眼」「出装有效」
   ✓ 正例：
     「第二局拿出**吕布**，中期一波**开大接闪现**直接秒掉后羿，顺势带走三人终结比赛」
     「第三局**戈娅**被压两级几乎断粮，硬是靠**末世**在最后团战里打满输出，是唯一的输出点」
     「第四局高地防守那波**大禹大招放空**，被对面反打上高地，直接丢掉赛点」

2. 【写够，别怕长】不要为了短而砍掉信息。一条内容写 40-90 字都可以，
   把来龙去脉讲清楚比压字数重要得多。宁可只写 2 条扎实的，也不要 5 条空的。

3. 【重点加粗】用 Markdown 粗体 **……** 标出关键信息：英雄名、关键操作、
   胜负手、关键数据。每条标 1-3 处，标在真正的信息点上，不要通篇加粗。

4. 【禁止叙述框架】不要写「解说认为」「可温说」「他表示」这类第三人称转述——
   直接把观点当结论说出来。原话放 quote 字段让它自己说话。

5. 【说人话】用解说的原词，别自己堆黑话；转述只做串联，不添油加醋。

6. 【爆点优先】预测按最终比分判定「应验/打脸」——判定备注必须与真实比分一致，不许编。

7. 【安全】转述不得辱骂/人身攻击；每板块 risk 自评 0-10，辱骂/造谣/隐私打高分。

8. quote 原样保留原话，不要改写、不要加粗。
只输出合法 JSON（字段值内可含 Markdown 粗体），不要用 Markdown 代码块包裹 JSON。"""

REDUCE_USER_TEMPLATE = """【比赛信息】（含最终比分，预测应验/打脸判定必须以此为准）
{match_meta}

【选手名单】（players 里的 name 必须严格取自本名单，原样照抄：
不许加队名前后缀，不许把队名当成选手名，不在名单里的一律不要输出）
{roster}

【候选素材】（同一位解说的完整视频分块提取）
{candidates}

输出 JSON（没聊到的板块给 null，不要编造）：
{{
  "bp": {{
    "headline": "BP结论钩子，30字内，点出具体英雄或思路",
    "rating": 教练BP打分1-5,
    "points": ["写清 ban/pick 了什么、意图是什么、有没有奏效，40-90字，关键处加粗", "2-5条"],
    "predictions": [{{"text": "预测原话", "start_ms": 0, "verdict": "应验" | "打脸" | "未验证",
                     "note": "20字内，须与真实比分一致"}}],
    "risk": 0-10
  }},
  "flow": {{
    "early": "前期发生了什么：谁带节奏、哪路先崩、经济差多少，40-90字，关键处加粗",
    "mid": "中期发生了什么：关键团怎么打的、龙权归属，40-90字，关键处加粗",
    "late": "后期与结局：哪一波定的胜负、怎么定的，40-90字，关键处加粗",
    "turning_points": [{{"desc": "这一波谁做了什么、结果如何，30-70字，关键处加粗",
                        "quote": {{"text": "...", "start_ms": 0}}}}],
    "risk": 0-10
  }},
  "overall": {{"sentiment": "好评|差评|中立|复杂", "rating": 1-5,
              "headline": "整场总结钩子，30字内，要有胜负手信息",
              "points": ["具体结论，40-90字，关键处加粗", "2-4条"], "risk": 0-10}},
  "teams": [{{"name": "...", "sentiment": "...", "rating": 1-5,
             "verdict": "一句话结论，35字内",
             "points": ["这队这局怎么打的、赢在哪输在哪，40-90字，关键处加粗", "2-4条"],
             "quotes": [{{"text": "...", "start_ms": 0}}], "risk": 0-10}}],
  "players": [{{"name": "...", "sentiment": "...", "rating": 1-5,
               "verdict": "一句话结论，35字内，点出招牌英雄或核心问题",
               "points": ["每条锁定一局：第N局用什么英雄、做了什么、结果如何，40-90字，关键处加粗", "2-4条"],
               "highlight": "最高光的那个具体操作或团战，讲清怎么打的，30-60字，没有留空",
               "lowlight": "最致命的那次具体失误，讲清怎么失误的，30-60字，没有留空",
               "quotes": [最多2条], "risk": 0-10}}],
  "blame": {{"headline": "败因钩子（客观委婉，点到为止），30字内",
            "main": [{{"name": "责任较大的选手/位置",
                      "reason": "具体是哪一局哪个失误、造成什么后果，30-70字，不用嘲讽词"}}], "risk": 0-10}},
  "golden_quotes": [{{"text": "金句原话", "start_ms": 0, "context": "场景，≤15字"}}],
  "risk": 整体0-10
}}"""


SERIES_SYSTEM = """你是资深电竞编辑。同一位解说对一场 BO5 每局的分析已经整理好，
现在汇总成【整场系列赛】总评。这是读者最先看到的部分，要写得值得读。

写作铁律：
- 【必须具体，第一位】每条内容都要落到「第几局、什么英雄、做了什么、结果如何」。
  ✗ 反例（等于没写，绝对禁止出现）：
    「表现稳定」「操作细节丰富」「关键局站得出来」「完成精彩操作」
    「发挥出色」「中后期爆发亮眼」「出装有效」
  ✓ 正例：
    「第二局拿出**吕布**，一波**开大接闪现**秒掉后羿，顺势带走三人终结比赛」
    「第四局**老夫子**在高地单抗两人拖了近 20 秒，队友趁机从另一路推掉水晶」
  素材里没有细节就少写一条，不要用形容词凑数。
- 【写够，别怕长】一条 40-90 字都可以，讲清来龙去脉比压字数重要。
- 【重点加粗】用 Markdown 粗体 **……** 标出英雄名、关键操作、胜负手，每条标 1-3 处。
- 禁止「解说认为/他说」叙述框架，观点直接陈述。
- 选手总评要体现【跨局变化】，且变化要说清是哪一局怎么变的
  （如：「前两局**镜**被压得没资源，第四局换上**关羽**直接单带打崩对面」）。
- 整场评分综合各局，不是简单平均——决胜局表现权重更高。
- risk 自评 0-10。
只输出合法 JSON（字段值内可含 Markdown 粗体），不要用 Markdown 代码块包裹 JSON。"""

SERIES_USER_TEMPLATE = """【比赛信息】（最终比分为准）
{match_meta}

【选手名单】（players 里的 name 必须严格取自本名单，原样照抄：
不许加队名前后缀，不许把队名当成选手名，不在名单里的一律不要输出）
{roster}

【各局分析】（该解说逐局的结构化观点，按局序排列）
{games}

输出 JSON：
{{
  "overall": {{"sentiment": "好评|差评|中立|复杂", "rating": 1-5,
              "headline": "整场总结钩子，30字内，要点出胜负手",
              "points": ["具体结论，40-90字，关键处加粗", "2-5条"], "risk": 0-10}},
  "games_brief": [{{"game_no": 1, "one_line": "该局怎么赢/输的，30-60字，要有具体事件与关键英雄"}}],
  "teams": [{{"name": "...", "sentiment": "...", "rating": 1-5,
             "verdict": "整场一句话，35字内",
             "points": ["这队整场怎么打的、赢在哪输在哪，40-90字，关键处加粗", "2-3条"], "risk": 0-10}}],
  "players": [{{"name": "...", "sentiment": "...", "rating": 1-5,
               "verdict": "整场一句话，35字内，点出招牌英雄或核心问题",
               "points": ["每条锁定一局：第N局用什么英雄、做了什么、结果如何，40-90字，关键处加粗", "2-4条"],
               "risk": 0-10}}],
  "blame": {{"headline": "整场主要败因（客观委婉），30字内",
            "main": [{{"name": "...", "reason": "具体是哪一局哪个失误、造成什么后果，30-70字，不嘲讽"}}], "risk": 0-10}},
  "risk": 0-10
}}"""


GOLDEN_QC_SYSTEM = """你是内容质检员。给你的「金句」来自语音转写，用于网页展示，标准很高：
必须【通顺、完整、单独读也有意思】。逐条判定：
- fix：有同音错字但句子本身完整有梗 → 修正错字后保留（不改语序不加词）
- delete：句子不完整、读不通、缺上下文看不懂、平淡无梗 → 删除
宁缺毋滥：拿不准就 delete。
输出 JSON：{"results": [{"index": 0, "action": "fix"|"keep"|"delete", "text": "fix 时给修正后文本"}]}"""

REVIEW_SYSTEM = """你是电竞内容的终审编辑。收到一份 AI 生成的整场赛评 JSON（含分局与系列赛汇总），
在【不改变结构、不增删字段】的前提下做终审修订：
1. 事实核对：所有比分、胜负、应验/打脸判定必须与【比赛信息】一致，错了就改
2. 文字质量：修错别字、不通顺的句子、语义不明的表述；人名/队名/英雄名对齐名单
3. 视角检查：删掉残留的「解说认为/他说」式第三人称框架，改为直接陈述
4. 长度：【不要压缩内容】。points 写到 90 字都是正常的，只删真正重复啰嗦的表达。
   局数、英雄名、具体动作、结果、Markdown 粗体标记一律原样保留
5. 【绝对禁止】修改任何 quotes/predictions/golden_quotes 里的 text 字段（那是解说原话）
6. 【绝对禁止】编造新内容——只修不添；素材里没有的细节不许补
输出 JSON：{"payload": <修订后的完整JSON>, "fixes": ["修改说明，每条≤30字", ...]}"""


@dataclass
class InsightResult:
    overall: Optional[dict[str, Any]] = None
    bp: Optional[dict[str, Any]] = None
    flow: Optional[dict[str, Any]] = None
    blame: Optional[dict[str, Any]] = None
    golden_quotes: list[dict[str, Any]] = field(default_factory=list)
    teams: list[dict[str, Any]] = field(default_factory=list)
    players: list[dict[str, Any]] = field(default_factory=list)
    model: str = ""
    prompt_tokens: int = 0
    completion_tokens: int = 0
    raw_map_outputs: list[str] = field(default_factory=list)
    raw_reduce_output: str = ""
    error: Optional[str] = None


class InsightExtractor:
    def __init__(self, client: Optional[DeepSeekClient] = None) -> None:
        self.client = client or DeepSeekClient(timeout=300.0)

    # ---------- 主入口 ----------

    def extract(
        self,
        *,
        segments: list[Segment],
        speaker_map: dict[str, str],
        match_meta: dict[str, Any],
        roster: Optional[list[dict[str, Any]]] = None,
    ) -> InsightResult:
        up_segments = [s for s in segments if speaker_map.get(s.speaker) == "up"]
        if not up_segments:
            return InsightResult(error="没有归属为 UP主 的发言段")
        if not self.client.configured:
            return InsightResult(error="DEEPSEEK_API_KEY 未配置")

        result = InsightResult(model=self.client.model)
        roster = roster or []
        try:
            candidates = self._map_phase(up_segments, match_meta, roster, result)
            if not candidates:
                result.error = "未提取到评价性内容"
                return result
            self._reduce_phase(candidates, match_meta, roster, result)
            self._verify_quotes(result, up_segments)
            self._polish_quotes(result, match_meta, roster)
            self._risk_filter(result)
        except FatalLLMError:
            raise  # 欠费/Key 失效：往上抛，让整个任务立刻停，不要一局局接着白试
        except Exception as exc:  # noqa: BLE001
            result.error = str(exc)
        return result

    # ---------- map ----------

    def _chunks(self, segments: list[Segment]) -> list[str]:
        lines = [f"[{s.start_ms}] {s.text}" for s in segments]
        chunks: list[str] = []
        cur: list[str] = []
        size = 0
        for line in lines:
            cur.append(line)
            size += len(line)
            if size >= CHUNK_CHARS:
                chunks.append("\n".join(cur))
                tail: list[str] = []
                tail_size = 0
                for prev in reversed(cur):
                    tail_size += len(prev)
                    tail.insert(0, prev)
                    if tail_size >= CHUNK_OVERLAP:
                        break
                cur = tail
                size = tail_size
        if cur:
            chunks.append("\n".join(cur))
        return chunks

    def _map_phase(
        self,
        segments: list[Segment],
        match_meta: dict[str, Any],
        roster: list[dict[str, Any]],
        result: InsightResult,
    ) -> list[dict[str, Any]]:
        candidates: list[dict[str, Any]] = []
        for chunk in self._chunks(segments):
            user = MAP_USER_TEMPLATE.format(
                match_meta=json.dumps(match_meta, ensure_ascii=False),
                roster=json.dumps(roster, ensure_ascii=False),
                chunk=chunk,
            )
            text, usage = self.client.chat(system=MAP_SYSTEM, user=user, temperature=0.3)
            result.raw_map_outputs.append(text)
            result.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            result.completion_tokens += int(usage.get("completion_tokens") or 0)
            data = parse_json_lenient(text)
            if isinstance(data, list):
                candidates.extend(x for x in data if isinstance(x, dict))
        return candidates

    # ---------- reduce ----------

    def _reduce_phase(
        self,
        candidates: list[dict[str, Any]],
        match_meta: dict[str, Any],
        roster: list[dict[str, Any]],
        result: InsightResult,
    ) -> None:
        user = REDUCE_USER_TEMPLATE.format(
            match_meta=json.dumps(match_meta, ensure_ascii=False),
            roster=json.dumps(roster, ensure_ascii=False),
            candidates=json.dumps(candidates, ensure_ascii=False),
        )
        text, usage = self.client.chat(system=REDUCE_SYSTEM, user=user, temperature=0.5)
        result.raw_reduce_output = text
        result.prompt_tokens += int(usage.get("prompt_tokens") or 0)
        result.completion_tokens += int(usage.get("completion_tokens") or 0)
        data = parse_json_lenient(text)
        if not isinstance(data, dict):
            raise ValueError("reduce 输出不是 JSON 对象")

        def as_dict(v: Any) -> Optional[dict[str, Any]]:
            return v if isinstance(v, dict) else None

        result.overall = as_dict(data.get("overall"))
        result.bp = as_dict(data.get("bp"))
        result.flow = as_dict(data.get("flow"))
        result.blame = as_dict(data.get("blame"))
        result.golden_quotes = [x for x in (data.get("golden_quotes") or []) if isinstance(x, dict)]
        result.teams = [x for x in (data.get("teams") or []) if isinstance(x, dict)]
        result.players = [x for x in (data.get("players") or []) if isinstance(x, dict)]
        if result.overall is not None:
            result.overall.setdefault("risk", data.get("risk") or 0)

    # ---------- 校验与风控 ----------

    def _verify_quotes(self, result: InsightResult, segments: list[Segment]) -> None:
        """所有 quote 回转写子串定位：命中用该段 start_ms，未命中丢弃。"""

        def locate(text: str) -> Optional[int]:
            probe = str(text).strip().replace(" ", "")[:30]
            if not probe:
                return None
            for s in segments:
                if probe in s.text.replace(" ", ""):
                    return s.start_ms
            short = probe[:12]
            for s in segments:
                if short and short in s.text.replace(" ", ""):
                    return s.start_ms
            return None

        def verify_list(quotes: Any) -> list[dict[str, Any]]:
            verified = []
            for q in quotes or []:
                if not isinstance(q, dict) or not q.get("text"):
                    continue
                ms = locate(q["text"])
                if ms is not None:
                    q2 = dict(q)
                    q2["start_ms"] = ms
                    q2["speaker"] = "up"
                    verified.append(q2)
            return verified

        for group in (result.teams, result.players):
            for item in group:
                item["quotes"] = verify_list(item.get("quotes"))
        if result.bp:
            result.bp["predictions"] = verify_list(result.bp.get("predictions"))
        if result.flow:
            for tp in result.flow.get("turning_points") or []:
                if isinstance(tp, dict) and isinstance(tp.get("quote"), dict):
                    ok = verify_list([tp["quote"]])
                    tp["quote"] = ok[0] if ok else None
        result.golden_quotes = verify_list(result.golden_quotes)

    def _collect_quote_refs(self, result: InsightResult) -> list[dict[str, Any]]:
        refs: list[dict[str, Any]] = []
        for group in (result.teams, result.players):
            for item in group:
                refs.extend(q for q in (item.get("quotes") or []) if isinstance(q, dict))
        if result.bp:
            refs.extend(q for q in (result.bp.get("predictions") or []) if isinstance(q, dict))
        if result.flow:
            for tp in result.flow.get("turning_points") or []:
                if isinstance(tp, dict) and isinstance(tp.get("quote"), dict):
                    refs.append(tp["quote"])
        refs.extend(q for q in result.golden_quotes if isinstance(q, dict))
        return [q for q in refs if q.get("text")]

    def _polish_quotes(
        self,
        result: InsightResult,
        match_meta: dict[str, Any],
        roster: list[dict[str, Any]],
    ) -> None:
        """引用最小还原校对：修同音错字，人名/术语对齐词表。失败则静默保留原文。"""
        refs = self._collect_quote_refs(result)
        if not refs:
            return
        glossary = sorted(
            {
                *(p.get("player") or "" for p in roster),
                *(p.get("team") or "" for p in roster),
                *(h for p in roster for h in (p.get("heroes") or [])),
                *ESPORTS_TERMS,
                str(match_meta.get("team_a") or ""),
                str(match_meta.get("team_b") or ""),
            }
            - {""}
        )
        payload = {"词表": glossary, "quotes": [q["text"] for q in refs]}
        try:
            text, usage = self.client.chat(
                system=POLISH_SYSTEM,
                user=json.dumps(payload, ensure_ascii=False),
                temperature=0.1,
            )
            result.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            result.completion_tokens += int(usage.get("completion_tokens") or 0)
            data = parse_json_lenient(text)
            fixed = (data or {}).get("quotes") if isinstance(data, dict) else None
            if isinstance(fixed, list) and len(fixed) == len(refs):
                for q, new_text in zip(refs, fixed):
                    if isinstance(new_text, str) and new_text.strip():
                        # 长度暴涨说明被改写而非校对，弃用
                        if len(new_text) <= len(q["text"]) * 1.5:
                            q["raw_text"] = q["text"]
                            q["text"] = new_text.strip()
        except Exception:  # noqa: BLE001
            pass

    def _risk_filter(self, result: InsightResult) -> None:
        result.teams = [t for t in result.teams if float(t.get("risk") or 0) <= RISK_THRESHOLD]
        result.players = [p for p in result.players if float(p.get("risk") or 0) <= RISK_THRESHOLD]
        for attr in ("overall", "bp", "flow", "blame"):
            section = getattr(result, attr)
            if section and float(section.get("risk") or 0) > RISK_THRESHOLD:
                setattr(result, attr, None)

    # ---------- 金句质检 ----------

    def qc_golden_quotes(
        self,
        quotes: list[dict[str, Any]],
        glossary: Optional[list[str]] = None,
    ) -> tuple[list[dict[str, Any]], dict[str, int]]:
        """金句展示前质检：错字修正、不完整/无梗的删除。宁缺毋滥。"""
        usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
        items = [q for q in quotes if isinstance(q, dict) and q.get("text")]
        if not items:
            return [], usage_total
        payload = {
            "词表": glossary or [],
            "金句": [{"index": i, "text": q["text"]} for i, q in enumerate(items)],
        }
        try:
            text, usage = self.client.chat(
                system=GOLDEN_QC_SYSTEM,
                user=json.dumps(payload, ensure_ascii=False),
                temperature=0.1,
            )
            usage_total["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            usage_total["completion_tokens"] = int(usage.get("completion_tokens") or 0)
            data = parse_json_lenient(text)
            results = (data or {}).get("results") if isinstance(data, dict) else None
            if not isinstance(results, list):
                return items, usage_total
            kept: list[dict[str, Any]] = []
            decisions = {int(r.get("index", -1)): r for r in results if isinstance(r, dict)}
            for i, q in enumerate(items):
                r = decisions.get(i)
                action = (r or {}).get("action") or "keep"
                if action == "delete":
                    continue
                if action == "fix" and (r or {}).get("text"):
                    q = {**q, "raw_text": q.get("raw_text") or q["text"], "text": str(r["text"]).strip()}
                kept.append(q)
            return kept, usage_total
        except Exception:  # noqa: BLE001
            return items, usage_total

    # ---------- 终审 ----------

    def review_payload(
        self,
        *,
        payload: dict[str, Any],
        match_meta: dict[str, Any],
        roster: Optional[list[dict[str, Any]]] = None,
    ) -> tuple[dict[str, Any], list[str], dict[str, int]]:
        """成品终审：事实核对+文字修订。失败返回原 payload。"""
        usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
        user = json.dumps(
            {
                "比赛信息": match_meta,
                "选手名单": roster or [],
                "待审赛评": payload,
            },
            ensure_ascii=False,
        )
        try:
            # 终审要把整场所有局的成品一次性送审，输入是单局的好几倍——轻量模型
            # 处理这种大输入会慢到拖垮整个任务（实测卡十几分钟被超时杀掉，
            # 连前面跑好的结果都没能落盘）。所以这里允许单独指定更快的模型，
            # 且失败就保留原稿：终审只做润色与事实核对，不是必需环节。
            text, usage = self.client.chat(
                system=REVIEW_SYSTEM,
                user=user,
                temperature=0.2,
                model=os.getenv("REVIEW_MODEL") or None,
                timeout=float(os.getenv("REVIEW_TIMEOUT") or 180),
                max_retries=2,
            )
            usage_total["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
            usage_total["completion_tokens"] = int(usage.get("completion_tokens") or 0)
            data = parse_json_lenient(text)
            reviewed = (data or {}).get("payload") if isinstance(data, dict) else None
            fixes = (data or {}).get("fixes") if isinstance(data, dict) else None
            if not isinstance(reviewed, dict):
                return payload, ["终审输出无效，保留原稿"], usage_total
            # 结构校验：games 数量一致才接受
            if len(reviewed.get("games") or []) != len(payload.get("games") or []):
                return payload, ["终审改动结构，保留原稿"], usage_total
            # 防御：引用原文强制还原（终审绝不允许动原话）
            self._restore_quote_texts(payload, reviewed)
            return reviewed, [str(f) for f in (fixes or [])], usage_total
        except Exception as exc:  # noqa: BLE001
            return payload, [f"终审失败：{exc}"], usage_total

    @staticmethod
    def _restore_quote_texts(original: Any, reviewed: Any) -> None:
        """并行遍历，把 reviewed 里所有 quote 的 text/raw_text 还原为 original 的值。"""
        if isinstance(original, dict) and isinstance(reviewed, dict):
            for key, value in original.items():
                if key in ("text", "raw_text") and isinstance(value, str) and key in reviewed:
                    reviewed[key] = value
                elif key in reviewed:
                    InsightExtractor._restore_quote_texts(value, reviewed[key])
        elif isinstance(original, list) and isinstance(reviewed, list):
            for a, b in zip(original, reviewed):
                InsightExtractor._restore_quote_texts(a, b)

    # ---------- 系列赛汇总 ----------

    def aggregate_series(
        self,
        *,
        game_payloads: list[dict[str, Any]],
        match_meta: dict[str, Any],
        roster: Optional[list[dict[str, Any]]] = None,
    ) -> tuple[Optional[dict[str, Any]], dict[str, int]]:
        """各局分析 → 整场系列赛总评。返回 (series dict 或 None, usage)。"""
        usage_total = {"prompt_tokens": 0, "completion_tokens": 0}
        if not game_payloads:
            return None, usage_total
        user = SERIES_USER_TEMPLATE.format(
            match_meta=json.dumps(match_meta, ensure_ascii=False),
            roster=json.dumps(roster or [], ensure_ascii=False),
            games=json.dumps(game_payloads, ensure_ascii=False),
        )
        text, usage = self.client.chat(system=SERIES_SYSTEM, user=user, temperature=0.5)
        usage_total["prompt_tokens"] = int(usage.get("prompt_tokens") or 0)
        usage_total["completion_tokens"] = int(usage.get("completion_tokens") or 0)
        data = parse_json_lenient(text)
        if not isinstance(data, dict):
            return None, usage_total
        # 系列赛层风控
        for key in ("overall", "blame"):
            sec = data.get(key)
            if isinstance(sec, dict) and float(sec.get("risk") or 0) > RISK_THRESHOLD:
                data[key] = None
        data["teams"] = [t for t in (data.get("teams") or []) if isinstance(t, dict) and float(t.get("risk") or 0) <= RISK_THRESHOLD]
        data["players"] = [p for p in (data.get("players") or []) if isinstance(p, dict) and float(p.get("risk") or 0) <= RISK_THRESHOLD]
        return data, usage_total
