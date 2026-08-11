# -*- coding: utf-8 -*-
"""主笔赛评：以一位解说的思路为主线，写一篇说得准、敢下判断的赛评。

和旧的「多解说观点聚合」的根本区别：
- 旧做法把每个人的话切碎塞进固定卡片模板，主笔的思路线被肢解成数据碎片
- 这里保留主笔看比赛的思路链条（预判 → 即时判断 → 复盘结论），成文是一篇文章

结构（BO5 每局是独立的故事，先逐局后总评）：
- 逐局复盘：每局的 BP、走势、转折——细节在这里，页面上默认收起
- 总评：站在系列赛高度讲主线与胜负根本，页面上放最前面

分工（模型分层，钱花在刀刃上）：
- 提取思路流 + 逐局复盘：用便宜模型（听懂 + 描述性写作，够用）
- 总评：用最强模型，且输入是压缩过的逐局复盘而非原始思路流，贵模型的输入量因此砍掉大半

产出的赛评要好到主笔本人愿意转发——这是整条链路的质量标准。
"""

from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from ai.deepseek_client import DeepSeekClient, parse_json_lenient
from ai.source_pages import attach_prediction_locations

ROOT = Path(__file__).resolve().parents[1]

# 一局解说转写约 1 万字，V4 上下文足够一次喂完，不切块以免打断思路的连贯性
MAX_TRANSCRIPT_CHARS = int(os.getenv("FEATURED_MAX_CHARS") or 26000)


def make_client(role: str) -> DeepSeekClient:
    """role: extract（干粗活）| writer（写文章）。独立于站内其他模型配置。"""
    model = os.getenv(
        "FEATURED_EXTRACT_MODEL" if role == "extract" else "FEATURED_WRITER_MODEL"
    )
    return DeepSeekClient(
        api_key=os.getenv("FEATURED_API_KEY"),
        base_url=os.getenv("FEATURED_BASE_URL") or "https://api.deepseek.com",
        model=model,
        timeout=600.0,
    )


# ---------- 说话人筛选 ----------

def pick_main_speaker(segments: list[dict]) -> str:
    """主笔是近场麦克风、全程在说，说话总时长最长的必然是他（官方解说只是背景音）。"""
    dur: dict[str, int] = {}
    for s in segments:
        spk = s.get("speaker") or "?"
        dur[spk] = dur.get(spk, 0) + max(0, (s.get("end_ms") or 0) - (s.get("start_ms") or 0))
    return max(dur, key=dur.get) if dur else "?"


def load_caster_lines(path: Path, max_chars: int = MAX_TRANSCRIPT_CHARS) -> tuple[str, dict]:
    """取出主笔声道的台词（带时间戳）。返回 (文本, 统计)。"""
    raw = json.loads(path.read_text(encoding="utf-8"))
    segments = raw if isinstance(raw, list) else (raw.get("segments") or [])
    main = pick_main_speaker(segments)
    lines, total = [], 0
    for s in segments:
        if s.get("speaker") != main:
            continue
        txt = (s.get("text") or "").strip()
        if not txt:
            continue
        t = (s.get("start_ms") or 0) // 1000
        line = f"[{t // 60:02d}:{t % 60:02d}] {txt}"
        if total + len(line) > max_chars:
            break
        lines.append(line)
        total += len(line)
    stats = {
        "main_speaker": main,
        "kept": len(lines),
        "total_segments": len(segments),
        "chars": total,
    }
    return "\n".join(lines), stats


# ---------- 提示词 ----------

FLOW_SYSTEM = """你是电竞内容研究员。给你一位二路解说在自己直播间里解说某一局 KPL 比赛的转写。

【重要】转写来自个人直播录像，背景混有官方解说的声音。区分方法：
- 主笔（要的）：口语化、有个人色彩、直接下判断和吐槽（「这波不该打」「他这操作有点笨」）
- 官方解说（不要）：字正腔圆的实况播报（「让我们看到」「本局比赛」「双方进入了……」）
凡是官方播报腔的内容一律丢弃。

提取主笔这一局的【思路流】——按时间顺序，他做出的每一个判断：
- 预判：开局/BP 阶段对局势走向的预测
- 即时判断：局中对某波团、某个操作、某人状态的判断
- 复盘结论：局末的总结与归因

铁律：
1. 只要「判断」，不要「实况」。他说「A 打了 B 一下」不是判断；
   他说「这波 A 不该上，经济差太大了」才是判断。
2. 【还原言外之意】把他口语背后的逻辑补全。他说「这波不该接」，
   要写成「他认为此时不该接团（经济落后时接团必亏）」——把判断依据讲出来。
3. 每条附最能代表这个判断的原话（转写原文的连续子串，15-60 字）与时间戳。
   原话里的选手名/英雄名如有同音错字，按给定的对照表修正，其余不许改动。
4. 判断要具体到人和英雄，不要「某选手表现不好」这种含糊表述。
输出 JSON 数组（无内容输出 []）：
[{"t": "mm:ss", "kind": "预判|即时判断|复盘结论",
  "judgment": "他的判断及其逻辑，25-60字", "quote": "原话"}]"""


WRITER_SYSTEM = """你是国内最好的电竞赛评主笔。下面是解说「{caster}」看完一整场 KPL 系列赛
每一局的【思路流】——他在什么时间点、下了什么判断、原话是什么——以及官方战绩事实。

你的任务：把他这场直播里散落的判断，写成一篇**他自己看了都会想转发**的赛评。

【立场】这是一篇**署名专栏**——页面顶部已经写明「以 {caster} 的视角」，
读者从第一眼就知道这是谁的观点。所以正文里**绝对不要再出现「{caster}」这三个字**，
也不要写「他认为」「他指出」「他直接开炮」。就像专栏作家写文章不会每句都说「我认为」一样，
直接把判断当结论陈述出来。

【致命反例】（当前线上就是这么写的，读者反馈"极其出戏"，绝对不许再出现）：
  ✗「{caster}在15:58就断言：「老弟这把优势很大」，狼队靠视野无限入侵野区」
  ✗「用{caster}的话说「都要吃钱」（27:47），经济分配畸形」
  ✗「{caster}直接开炮：「这个赛训比较薄弱」」
【正确写法】——观点直接说，原话单独放 quote 字段：
  ✓ text：「狼队这把视野极度通透，靠着视野优势无限入侵野区，赵云玩得舒服至极。
      而微博的阵容前中后全都要吃经济，连辅助都要分线，畸形的资源分配让他们没人能往前顶。」
    quote：{{"t": "15:58", "text": "老弟这把有一个非常大的优势，就是他阵容的视野比较通透"}}

你的价值在于：把口语提炼成流畅的书面表达，把跳跃的判断串成有因果的叙事，
并用官方数据补上证据。锋芒原样保留（骂得狠的地方别和稀泥改成中性表述）。

【铁律】
1. **敢下判断**：旗帜鲜明给结论——胜负手是什么、谁赢在哪、责任在谁。
   禁止「双方各有亮点」「都有可取之处」这类和稀泥的话。
2. **事实零容错**：比分、胜负、MVP 一律以【官方战绩】为准。
   哪一局谁赢先在心里锁死，写作时反复核对，绝不能出现与战绩矛盾的表述。
   主笔口误说错的地方，以官方战绩为准。
3. **有见地**：BP 部分讲**思路**——教练想解决什么问题、赌的是什么、赌对没有；
   局势部分讲**因果**——优势怎么建立的、怎么丢的、转折为什么发生。不要流水账。
4. **绘声绘色**：这是给人读的文章不是报告。关键的团战要写出画面感和张力，
   善用他原话里的生动表达（化用进正文，而不是加引号照抄）。不许编造素材里没有的细节。
5. **具体**：落到局数、英雄、具体团战。关键信息用 **粗体** 标出。
6. **正文里不要出现引号原话、不要出现时间戳**——原话统一放各段的 quote 字段，
   页面会把它渲染成独立的引用块。正文必须是连贯的叙述，不能被引号切断。
7. 段落之间要有推进感，是一篇文章不是几段并列的摘录。

输出 JSON（字段值内可用 **粗体**）：
{{
  "verdict": "这场比赛的核心判断，一句话下死结论，25-45字",
  "lede": "开篇导语，60-100字：这场比赛的本质，一句话抓住读者",
  "sections": [
    {{"title": "小标题，≤12字",
      "text": "正文 150-280 字。直接陈述判断，不写「他说」，不带引号原话，不带时间戳",
      "quote": {{"t": "mm:ss", "text": "本段最有代表性的一句原话（没有合适的就省略 quote 字段）"}}}}
  ],
  "prediction_check": [
    {{"source_id": "原样复制输入中的预测ID", "t": "mm:ss", "said": "他的预测原话",
      "verdict": "应验|打脸", "note": "结果如何，≤30字"}}
  ],
  "quotes": [{{"t": "mm:ss", "text": "最值得单独留下的原话"}}],
  "takeaway": "读完这场该记住什么，50-80字"
}}
sections 写 4-6 段，按这个顺序推进：
BP 与赛前预判 → 局势演变（可分 2-3 段，讲清优势易手的因果）→ 胜负手 → 他的归因/分锅"""


GAME_SYSTEM = """你是电竞赛评编辑。下面是解说「{caster}」解说某一局比赛时的判断（思路流），
以及这一局的官方战绩。写出这一局的复盘。

【立场】页面已经署名「以 {caster} 的视角」，所以正文里**绝对不要出现「{caster}」这三个字**，
也不要写「他认为」「他指出」。直接把判断当结论陈述。

【铁律】
1. 具体：落到英雄、时间点、具体那一波团。关键信息用 **粗体**。
2. 敢下判断：这局赢/输在哪，旗帜鲜明地说。禁止「双方各有亮点」式和稀泥。
3. 讲因果：优势怎么建立、怎么丢、哪一波定的胜负——不要流水账。
4. 正文里不带引号原话、不带时间戳，原话统一放 quote 字段。
5. 事实以官方战绩为准，口误以战绩为准，素材里没有的不许编。
6. 立场客观：分析决策与执行的问题，不做人身评判、不用嘲讽词。

输出 JSON（字段值内可用 **粗体**）：
{{
  "headline": "这一局的一句话定性，20-35字，要有胜负手信息",
  "bp": "这局双方 BP 想干什么、谁占了便宜，60-120字（BP 素材少就写简短些）",
  "flow": "这局怎么走的：优势如何建立与易手，120-220字",
  "turning_point": "决定这一局的那一波，讲清怎么发生的、结果如何，60-120字",
  "quote": {{"t": "mm:ss", "text": "本局最有代表性的一句原话"}}
}}"""


SERIES_SYSTEM = """你是国内最好的电竞赛评主笔。下面是解说「{caster}」对一场 BO 系列赛
**每一局的复盘**（已经整理好），以及官方战绩。现在写这场系列赛的**总评**。

【立场】页面已署名「以 {caster} 的视角」，正文里**绝对不要出现「{caster}」这三个字**，
不要写「他认为」。直接陈述判断。

【总评写什么】总评是站在整个系列赛的高度看问题，不要复述每一局的细节（细节读者会去看逐局复盘）：
- 这场比赛的本质是什么，为什么是这个结果
- 贯穿整个系列赛的主线：BP 层面的博弈、双方的调整能力、状态与心态的走向
- 胜负的根本原因

【铁律】
1. 敢下判断，旗帜鲜明，禁止和稀泥。
2. 有见地：讲思路与因果，不是罗列。
3. 具体：可以点到局数与关键英雄，但重在提炼规律。关键信息用 **粗体**。
4. 正文不带引号原话与时间戳。
5. 客观：分析问题不做人身评判、不用嘲讽词。

输出 JSON（字段值内可用 **粗体**）：
{{
  "verdict": "这场比赛的核心判断，一句话下死结论，25-45字",
  "lede": "开篇导语，60-100字：这场比赛的本质，抓住读者",
  "sections": [
    {{"title": "小标题，≤12字", "text": "正文 150-260 字"}}
  ],
  "review": "复盘：失利方的问题出在哪，120-200字。分析 BP、决策、执行层面的问题，客观有据，不带审判口吻",
  "prediction_check": [
    {{"source_id": "原样复制输入中的预测ID", "t": "mm:ss", "said": "他的预测原话",
      "verdict": "应验|打脸", "note": "结果如何，≤30字"}}
  ],
  "takeaway": "读完这场该记住什么，50-80字"
}}
sections 写 2-3 段即可（逐局细节另有版面），聚焦系列赛层面的主线。"""


CROSS_SYSTEM = """你是编辑。主笔的核心判断在下面，另附同场其他解说的独立结论。
找出：哪些解说【印证】了主笔的核心判断（说明不是一家之言），哪些给出了【相反】的判断。
只认真实的呼应与冲突，宁缺毋滥，没有就给空数组。禁止编造。
输出 JSON：
{"supports": [{"caster": "...", "point": "他哪个结论印证了主笔，≤40字"}],
 "counters": [{"caster": "...", "point": "他与主笔相反的判断，≤40字"}]}"""


QUOTE_FIX_SYSTEM = """你是电竞转写校对员。下面的引用来自语音识别，含同音错字。
只做最小修正：
- 队名/选手名/英雄名对齐给定名单（例：黑o→Hero、WCD→WST、大师命→大司命）
- 明显的同音错字
不改语序、不增删内容、不润色。拿不准的保持原样。
输出 JSON：{"quotes": ["修正后文本", ...]}，长度与顺序必须与输入一致。"""


DELEAK_SYSTEM = """你是编辑。下面这段赛评正文里混进了作者自己的名字和转述腔
（「XX在15:58断言：…」「用XX的话说…」），页面顶部已经署名，正文这样写会让读者出戏。

改写要求：
- 删掉作者名与「他认为/他指出/他直接开炮」这类转述框架，把观点直接陈述出来
- 删掉正文里的引号原话与时间戳（原话另有专门的展示位置），
  但原话表达的意思要融进正文，信息不能丢
- 其余内容、判断、粗体标记全部保留，不要新增任何素材
只输出 JSON：{"text": "改写后的正文"}"""


def _rewrite_leaked_sections(client: DeepSeekClient, review: dict, caster: str, log) -> dict:
    for s in review.get("sections") or []:
        if not (isinstance(s, dict) and caster in str(s.get("text") or "")):
            continue
        try:
            text, _ = client.chat(
                system=DELEAK_SYSTEM,
                user=f"【作者名】{caster}\n【正文】\n{s.get('text')}",
                temperature=0.3,
            )
            fixed = parse_json_lenient(text)
            new_text = (fixed or {}).get("text") if isinstance(fixed, dict) else None
            if isinstance(new_text, str) and len(new_text) > 40 and caster not in new_text:
                s["text"] = new_text
        except Exception:  # noqa: BLE001
            pass
    return review


@dataclass
class FeaturedResult:
    caster: str = ""
    match_id: str = ""
    review: dict[str, Any] = field(default_factory=dict)   # 总评
    games: list[dict] = field(default_factory=list)        # 逐局复盘
    cross: dict[str, Any] = field(default_factory=dict)
    flows: list[dict] = field(default_factory=list)
    speaker_stats: list[dict] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
    # 便宜模型与贵模型的用量分开记，便于核算真实成本
    writer_prompt_tokens: int = 0
    writer_completion_tokens: int = 0
    error: Optional[str] = None


# ---------- 主流程 ----------

def load_official_facts(match_id: str) -> tuple[str, str]:
    """官方战绩摘要 + 选手英雄对照表（用于纠正 ASR 错字与事实校验）。"""
    p = ROOT / "data" / "insights" / f"_stats_{match_id}.json"
    if not p.exists():
        return "", ""
    d = json.loads(p.read_text(encoding="utf-8"))
    facts, roster = [], set()
    for g in d.get("games", []):
        teams = g.get("teams") or {}
        t1, t2 = teams.get("1") or {}, teams.get("2") or {}
        winner = t1.get("name") if t1.get("win") else t2.get("name")
        mvp = next((x for x in (g.get("players") or []) if x.get("mvp")), {})
        facts.append(
            f"第{g.get('game_no')}局：{t1.get('name')} {t1.get('kills')}:{t2.get('kills')} {t2.get('name')}"
            f"　胜者【{winner}】　时长{(g.get('duration_s') or 0)//60}分"
            f"　MVP {mvp.get('player')}({mvp.get('hero')})"
        )
        for pl in g.get("players") or []:
            if pl.get("player"):
                roster.add(f"{pl.get('player')}({pl.get('team')}/{pl.get('hero')})")
    return "\n".join(facts), "、".join(sorted(roster))


def fix_quotes(client: DeepSeekClient, quotes: list[str], roster: str) -> list[str]:
    """引用是主笔本人会逐字盯的地方，错字必须清干净。"""
    if not quotes:
        return quotes
    try:
        text, _ = client.chat(
            system=QUOTE_FIX_SYSTEM,
            user=f"【名单】{roster}\n【引用】\n{json.dumps(quotes, ensure_ascii=False)}",
            temperature=0.1,
        )
        data = parse_json_lenient(text)
        fixed = (data or {}).get("quotes") if isinstance(data, dict) else None
        if isinstance(fixed, list) and len(fixed) == len(quotes):
            return [str(x) for x in fixed]
    except Exception:  # noqa: BLE001
        pass
    return quotes


def _walk_quotes(review: dict, apply: Optional[list[str]] = None, games: Optional[list[dict]] = None) -> list[str]:
    """收集/回填所有引用文本（顺序稳定）。引用是主笔本人会逐字盯的地方。"""
    collected: list[str] = []
    idx = [0]

    def handle(container: dict, key: str) -> None:
        v = container.get(key)
        if not isinstance(v, str) or not v.strip():
            return
        if apply is None:
            collected.append(v)
        else:
            if idx[0] < len(apply):
                container[key] = apply[idx[0]]
            idx[0] += 1

    for g in games or []:
        if isinstance(g, dict) and isinstance(g.get("quote"), dict):
            handle(g["quote"], "text")
    for sec in review.get("sections") or []:
        if isinstance(sec, dict) and isinstance(sec.get("quote"), dict):
            handle(sec["quote"], "text")
    for q in review.get("quotes") or []:
        if isinstance(q, dict):
            handle(q, "text")
    for p in review.get("prediction_check") or []:
        if isinstance(p, dict):
            handle(p, "said")
    return collected


def generate(
    caster: str,
    match_id: str,
    bvid: str,
    pages: list[int],
    other_sources: Optional[list[dict]] = None,
    log=print,
) -> FeaturedResult:
    res = FeaturedResult(caster=caster, match_id=str(match_id))
    extractor = make_client("extract")
    writer = make_client("writer")
    facts, roster = load_official_facts(str(match_id))
    log(f"官方战绩 {len(facts.splitlines())} 局 | 选手表 {len(roster)} 字")
    log(f"模型：提取={extractor.model} 撰写={writer.model}")

    try:
        # 1) 逐局提取思路流
        for i, page in enumerate(pages, 1):
            path = ROOT / "data" / "transcripts" / f"{bvid}_p{page}-{page}.json"
            if not path.exists():
                log(f"  第{i}局 转写缺失({path.name})，跳过")
                continue
            lines, stats = load_caster_lines(path)
            res.speaker_stats.append({"game": i, **stats})
            text, usage = extractor.chat(
                system=FLOW_SYSTEM,
                user=f"【比赛】{facts.splitlines()[i-1] if i <= len(facts.splitlines()) else ''}\n"
                     f"【选手对照表】{roster}\n【转写】\n{lines}",
                temperature=0.3,
            )
            res.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            res.completion_tokens += int(usage.get("completion_tokens") or 0)
            data = parse_json_lenient(text)
            flow = data if isinstance(data, list) else []
            res.flows.append({"game": i, "page": page, "flow": flow})
            log(f"  第{i}局 思路流 {len(flow)} 条（主声道 {stats['kept']}/{stats['total_segments']} 段）")

        if not any(f["flow"] for f in res.flows):
            res.error = "未提取到任何判断"
            return res

        # 2) 逐局复盘——BO5 每局是独立的故事，压进几个主题段会把转折稀释掉。
        #    这步是描述性写作，用便宜模型足够，省下的预算留给总评。
        fact_lines = facts.splitlines()
        for item in res.flows:
            i = item["game"]
            if not item["flow"]:
                continue
            g = None
            for attempt in range(3):
                text, usage = extractor.chat(
                    system=GAME_SYSTEM.format(caster=caster),
                    user=f"【本局战绩（事实以此为准）】{fact_lines[i-1] if i <= len(fact_lines) else ''}\n"
                         f"【选手对照表】{roster}\n【本局思路流】\n"
                         + json.dumps(item["flow"], ensure_ascii=False),
                    temperature=0.5 if attempt == 0 else 0.3,
                )
                res.prompt_tokens += int(usage.get("prompt_tokens") or 0)
                res.completion_tokens += int(usage.get("completion_tokens") or 0)
                parsed_game = parse_json_lenient(text)
                if isinstance(parsed_game, dict) and parsed_game.get("headline"):
                    g = parsed_game
                    break
                if attempt < 2:
                    log(f"  第{i}局 复盘输出无效，重试（第 {attempt + 2} 次）")
            if isinstance(g, dict) and g.get("headline"):
                g["game_no"] = i
                g["page"] = item.get("page")
                if isinstance(g.get("quote"), dict):
                    g["quote"]["game_no"] = i
                    g["quote"]["page"] = item.get("page")
                res.games.append(g)
                log(f"  第{i}局 复盘完成")
            else:
                log(f"  ⚠️ 第{i}局 复盘连续 3 次输出无效，仅发布官方战绩")

        if not res.games:
            res.error = "逐局复盘全部失败"
            return res

        # 3) 总评（唯一一次强模型调用）。
        #    输入用已压缩的逐局复盘而非原始思路流——贵模型的输入量因此砍掉一大半。
        digest = [
            {"局": g.get("game_no"), "定性": g.get("headline"),
             "BP": g.get("bp"), "走势": g.get("flow"), "转折": g.get("turning_point")}
            for g in res.games
        ]
        preds = []
        for item in res.flows:
            for index, flow in enumerate(item["flow"]):
                if not (isinstance(flow, dict) and flow.get("kind") == "预判"):
                    continue
                preds.append(
                    {
                        "source_id": f"g{item['game']}-p{item['page']}-n{index}",
                        "game_no": item["game"],
                        "page": item["page"],
                        "t": flow.get("t"),
                        "said": flow.get("quote"),
                        "judgment": flow.get("judgment"),
                    }
                )
        preds = preds[:12]
        user = (
            f"【比赛】{match_id}\n【官方战绩（事实以此为准）】\n{facts}\n\n"
            f"【逐局复盘】\n{json.dumps(digest, ensure_ascii=False)}\n\n"
            f"【他赛前/局初的预测（用于对账）】\n{json.dumps(preds, ensure_ascii=False)}"
        )
        review = None
        for attempt in range(3):
            text, usage = writer.chat(
                system=SERIES_SYSTEM.format(caster=caster),
                user=user,
                temperature=0.6 if attempt == 0 else 0.4,  # 重试时降温，输出更规整
            )
            res.writer_prompt_tokens += int(usage.get("prompt_tokens") or 0)
            res.writer_completion_tokens += int(usage.get("completion_tokens") or 0)
            parsed = parse_json_lenient(text)
            if isinstance(parsed, dict) and parsed.get("sections"):
                review = parsed
                break
            log(f"  总评输出无效，重试（第 {attempt + 2} 次）")
        if not isinstance(review, dict):
            res.error = "总评输出无效（已重试 3 次）"
            return res
        review = attach_prediction_locations(review, preds)

        # 4) 兜底：模型偶尔仍会把主笔名字写进正文（「时间在15:58断言…」），
        #    而「时间」这个名字本身有歧义，读者会以为是时刻，极其出戏。
        leaked = sum(
            1 for s in (review.get("sections") or [])
            if isinstance(s, dict) and caster in str(s.get("text") or "")
        )
        if leaked:
            log(f"  ⚠️ {leaked} 段正文仍出现主笔名，重写这些段落")
            review = _rewrite_leaked_sections(extractor, review, caster, log)

        # 4) 引用校对
        quotes = _walk_quotes(review, games=res.games)
        if quotes:
            _walk_quotes(review, fix_quotes(extractor, quotes, roster), games=res.games)
            log(f"  引用校对 {len(quotes)} 条")
        res.review = review

        # 4) 其他解说交叉验证
        if other_sources:
            text, usage = extractor.chat(
                system=CROSS_SYSTEM,
                user=f"【主笔核心判断】{review.get('verdict')}\n"
                     f"【主笔结论段】{json.dumps(review.get('sections', [])[-2:], ensure_ascii=False)}\n\n"
                     f"【其他解说结论】\n{json.dumps(other_sources, ensure_ascii=False)}",
                temperature=0.3,
            )
            res.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            res.completion_tokens += int(usage.get("completion_tokens") or 0)
            c = parse_json_lenient(text)
            if isinstance(c, dict):
                res.cross = c
                log(f"  交叉验证：印证 {len(c.get('supports') or [])}，反方 {len(c.get('counters') or [])}")
    except Exception as exc:  # noqa: BLE001
        res.error = str(exc)
    return res


def render_text(res: FeaturedResult) -> str:
    """给人读的纯文本版（审稿用）。"""
    r = res.review
    out = [f"══════ 本场赛评 · 以「{res.caster}」的视角 ══════", ""]
    if r.get("verdict"):
        out += [f"【核心判断】{r['verdict']}", ""]
    if r.get("lede"):
        out += [r["lede"], ""]
    for s in r.get("sections") or []:
        out += [f"── {s.get('title')} ──", str(s.get("text")), ""]
    if r.get("review"):
        out += ["── 复盘：问题出在哪 ──", str(r["review"]), ""]
    if res.games:
        out.append("═══ 逐局复盘 ═══")
        for g in res.games:
            out.append("")
            out.append(f"【第{g.get('game_no')}局】{g.get('headline')}")
            if g.get("bp"):
                out.append(f"  BP：{g['bp']}")
            if g.get("flow"):
                out.append(f"  走势：{g['flow']}")
            if g.get("turning_point"):
                out.append(f"  转折：{g['turning_point']}")
            q = g.get("quote")
            if isinstance(q, dict) and q.get("text"):
                out.append(f"  原话[{q.get('t')}]「{q['text']}」")
        out.append("")
    if r.get("prediction_check"):
        out.append("【预测对账】")
        for p in r["prediction_check"]:
            out.append(f"  [{p.get('t')}]「{p.get('said')}」→ {p.get('verdict')}　{p.get('note','')}")
        out.append("")
    if r.get("takeaway"):
        out += [f"【记住这些】{r['takeaway']}", ""]
    if (res.cross.get("supports") or []):
        out.append("【✓ 其他解说印证】")
        for s in res.cross["supports"]:
            out.append(f"  {s.get('caster')}：{s.get('point')}")
    if (res.cross.get("counters") or []):
        out.append("【✗ 不同看法】")
        for s in res.cross["counters"]:
            out.append(f"  {s.get('caster')}：{s.get('point')}")
    return "\n".join(out)
