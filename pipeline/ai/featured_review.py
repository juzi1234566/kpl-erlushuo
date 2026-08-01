# -*- coding: utf-8 -*-
"""主笔赛评：以一位解说的思路为主线，写一篇说得准、敢下判断的赛评。

和旧的「多解说观点聚合」的根本区别：
- 旧做法把每个人的话切碎塞进固定卡片模板，主笔的思路线被肢解成数据碎片
- 这里保留主笔看比赛的思路链条（预判 → 即时判断 → 复盘结论），成文是一篇文章

分工（模型分层，钱花在刀刃上）：
- 提取思路流：每局 1 次，用便宜快的模型干粗活（听懂就行）
- 撰写赛评：整场 1 次，用最强的模型（这步决定文章好不好看，只调一次，贵也值）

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

【立场】这是「{caster} 怎么看这场比赛」，不是你的独立分析。
主线永远是他的判断，他的锋芒原样保留（他骂得狠的地方别和稀泥地改成中性表述）。
你的价值在于：把口语提炼成利落的书面表达，把他跳跃的判断串成有因果的叙事，
并用官方数据为他的判断补上证据。

【铁律】
1. **敢下判断**：旗帜鲜明给结论——胜负手是什么、谁赢在哪、责任在谁。
   禁止「双方各有亮点」「都有可取之处」这类和稀泥的话。
2. **事实零容错**：比分、胜负、MVP 一律以【官方战绩】为准。
   哪一局谁赢先在心里锁死，写作时反复核对，绝不能出现与战绩矛盾的表述。
   主笔口误说错的地方，以官方战绩为准。
3. **有见地**：BP 部分讲**思路**——教练想解决什么问题、赌的是什么、赌对没有；
   局势部分讲**因果**——优势怎么建立的、怎么丢的、转折为什么发生。不要流水账。
4. **绘声绘色**：这是给人读的文章不是报告。关键的团战要写出画面感和张力，
   善用他原话里的生动表达。但不许为了好看编造素材里没有的细节。
5. **具体**：落到局数、英雄、具体团战。关键信息用 **粗体** 标出。
6. 引用他的原话时保持原样（错字已修正过），用「」括起来，附时间点。
7. 段落之间要有推进感，不要每段都是「他认为…他还认为…」的并列。

输出 JSON（字段值内可用 **粗体**）：
{{
  "verdict": "他对这场比赛的核心判断，一句话下死结论，25-45字",
  "lede": "开篇导语，60-100字：这场比赛的本质，一句话抓住读者",
  "sections": [
    {{"title": "小标题，≤12字", "text": "正文 150-280 字"}}
  ],
  "prediction_check": [
    {{"t": "mm:ss", "said": "他的预测原话", "verdict": "应验|打脸", "note": "结果如何，≤30字"}}
  ],
  "quotes": [{{"t": "mm:ss", "text": "最值得单独留下的原话"}}],
  "takeaway": "读完这场该记住什么，50-80字"
}}
sections 写 4-6 段，按这个顺序推进：
BP 与赛前预判 → 局势演变（可分 2-3 段，讲清优势易手的因果）→ 胜负手 → 他的归因/分锅"""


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


@dataclass
class FeaturedResult:
    caster: str = ""
    match_id: str = ""
    review: dict[str, Any] = field(default_factory=dict)
    cross: dict[str, Any] = field(default_factory=dict)
    flows: list[dict] = field(default_factory=list)
    speaker_stats: list[dict] = field(default_factory=list)
    prompt_tokens: int = 0
    completion_tokens: int = 0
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


def _walk_quotes(review: dict, apply: Optional[list[str]] = None) -> list[str]:
    """收集/回填 review 里所有引用文本（顺序稳定）。"""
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
            res.flows.append({"game": i, "flow": flow})
            log(f"  第{i}局 思路流 {len(flow)} 条（主声道 {stats['kept']}/{stats['total_segments']} 段）")

        if not any(f["flow"] for f in res.flows):
            res.error = "未提取到任何判断"
            return res

        # 2) 撰写赛评（唯一一次强模型调用）
        # 输出是一篇长文，偶尔会因为截断或格式跑偏导致 JSON 解析失败——
        # 这一步的产出就是整条链路的成果，值得多试两次
        user = (
            f"【比赛】{match_id}\n【官方战绩（事实以此为准）】\n{facts}\n"
            f"【选手对照表】{roster}\n\n【{caster} 的逐局思路流】\n"
            + json.dumps(res.flows, ensure_ascii=False)
        )
        review = None
        for attempt in range(3):
            text, usage = writer.chat(
                system=WRITER_SYSTEM.format(caster=caster),
                user=user,
                temperature=0.6 if attempt == 0 else 0.4,  # 重试时降温，输出更规整
            )
            res.prompt_tokens += int(usage.get("prompt_tokens") or 0)
            res.completion_tokens += int(usage.get("completion_tokens") or 0)
            parsed = parse_json_lenient(text)
            if isinstance(parsed, dict) and parsed.get("sections"):
                review = parsed
                break
            log(f"  赛评输出无效，重试（第 {attempt + 2} 次）")
        if not isinstance(review, dict):
            res.error = "赛评输出无效（已重试 3 次）"
            return res

        # 3) 引用校对
        quotes = _walk_quotes(review)
        if quotes:
            _walk_quotes(review, fix_quotes(extractor, quotes, roster))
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
    if r.get("prediction_check"):
        out.append("【预测对账】")
        for p in r["prediction_check"]:
            out.append(f"  [{p.get('t')}]「{p.get('said')}」→ {p.get('verdict')}　{p.get('note','')}")
        out.append("")
    if r.get("quotes"):
        out.append("【原声】")
        for q in r["quotes"]:
            out.append(f"  [{q.get('t')}]「{q.get('text')}」")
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
