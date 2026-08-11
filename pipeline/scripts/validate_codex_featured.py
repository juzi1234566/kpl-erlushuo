# -*- coding: utf-8 -*-
"""纯本地主笔赛评校验器。

本脚本只读取 ``data/featured``、``data/transcripts`` 和可选的
``data/insights/_stats_*.json``。它不加载 ``.env``，不连接 Supabase，
也不调用任何 LLM 或网络接口。

用法：
  python -m scripts.validate_codex_featured --match-id 2026073103
  python -m scripts.validate_codex_featured --match-id 2026073103 --match-id 2026073003
  python -m scripts.validate_codex_featured --all-targets
  python -m scripts.validate_codex_featured --all-files

退出码：0=全部通过；1=至少一项错误。缺少官方战绩只记 warning，不会阻断
尚未补齐战绩缓存的本地草稿。
"""

from __future__ import annotations

import argparse
from difflib import SequenceMatcher
import json
import re
import sys
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Optional


ROOT = Path(__file__).resolve().parents[1]
_NORMALISE_RE = re.compile(r"[^0-9a-z\u4e00-\u9fff]+")
_TIMESTAMP_RE = re.compile(r"^(?P<minutes>\d{1,2}):(?P<seconds>\d{2})$")
_BODY_TIMESTAMP_RE = re.compile(r"(?<!\d)\d{1,2}:\d{2}(?!\d)")
_SOURCE_DISPLAY_MIN_LENGTH_RATIO = 0.75
_SOURCE_DISPLAY_MIN_SIMILARITY = 0.65
_MAX_SOURCE_SEGMENT_GAP_MS = 3_000


@dataclass(frozen=True)
class Finding:
    severity: str
    code: str
    location: str
    message: str


@dataclass
class ValidationReport:
    match_id: str
    file: Path
    findings: list[Finding] = field(default_factory=list)

    def add(self, severity: str, code: str, location: str, message: str) -> None:
        self.findings.append(Finding(severity, code, location, message))

    @property
    def errors(self) -> list[Finding]:
        return [item for item in self.findings if item.severity == "error"]

    @property
    def warnings(self) -> list[Finding]:
        return [item for item in self.findings if item.severity == "warning"]

    @property
    def ok(self) -> bool:
        return not self.errors


@dataclass(frozen=True)
class _SourceSpan:
    start: int
    end: int
    start_ms: int


@dataclass(frozen=True)
class TranscriptPage:
    page: int
    game_no: int
    corpus: str
    spans: tuple[_SourceSpan, ...]

    def quote_time_deltas(self, text: str, declared_seconds: int) -> list[float]:
        """返回每个精确原文命中的时间差（秒），空列表表示无法回源。"""
        probe = normalise(text)
        if not probe:
            return []
        deltas: list[float] = []
        cursor = 0
        while True:
            position = self.corpus.find(probe, cursor)
            if position < 0:
                break
            span = next(
                (
                    candidate
                    for candidate in self.spans
                    if candidate.start <= position < candidate.end
                ),
                None,
            )
            if span is not None:
                deltas.append(abs(span.start_ms / 1000 - declared_seconds))
            cursor = position + 1
        return deltas


def normalise(value: Any) -> str:
    """去掉标点、空白和 Markdown，仅保留可用于严格回源的正文字符。"""
    return _NORMALISE_RE.sub("", str(value or "").lower())


def parse_timestamp(value: Any) -> Optional[int]:
    """解析前端支持的 ``mm:ss``；格式或秒数非法时返回 None。"""
    match = _TIMESTAMP_RE.fullmatch(str(value or ""))
    if not match:
        return None
    seconds = int(match.group("seconds"))
    if seconds >= 60:
        return None
    return int(match.group("minutes")) * 60 + seconds


def _read_json(path: Path) -> Any:
    return json.loads(path.read_text(encoding="utf-8"))


class _TranscriptIndex:
    def __init__(
        self,
        *,
        root: Path,
        bvid: str,
        caster: str,
        match_id: str,
        report: ValidationReport,
    ) -> None:
        self.root = root
        self.bvid = bvid
        self.caster = caster
        self.match_id = match_id
        self.report = report
        self._cache: dict[int, Optional[TranscriptPage]] = {}

    def get(self, page: int) -> Optional[TranscriptPage]:
        if page in self._cache:
            return self._cache[page]

        location = f"transcript[P{page}]"
        path = self.root / "data" / "transcripts" / f"{self.bvid}_p{page}-{page}.json"
        if not path.exists():
            self.report.add("error", "transcript_missing", location, f"缺少 {path.name}")
            self._cache[page] = None
            return None
        try:
            payload = _read_json(path)
        except (OSError, ValueError, TypeError) as exc:
            self.report.add("error", "transcript_invalid_json", location, str(exc))
            self._cache[page] = None
            return None
        if not isinstance(payload, dict):
            self.report.add("error", "transcript_schema", location, "顶层必须是 JSON object")
            self._cache[page] = None
            return None

        meta = payload.get("meta")
        if not isinstance(meta, dict):
            self.report.add("error", "transcript_meta_missing", location, "缺少 meta object")
            self._cache[page] = None
            return None

        for key, expected in (("bvid", self.bvid), ("page", page), ("caster", self.caster)):
            if meta.get(key) != expected:
                self.report.add(
                    "error",
                    "transcript_meta_mismatch",
                    f"{location}.meta.{key}",
                    f"期望 {expected!r}，实际 {meta.get(key)!r}",
                )
        transcript_match_id = meta.get("match_id")
        if transcript_match_id not in (None, "") and str(transcript_match_id) != self.match_id:
            self.report.add(
                "error",
                "transcript_match_id_mismatch",
                f"{location}.meta.match_id",
                f"期望 {self.match_id!r}，实际 {transcript_match_id!r}",
            )
        game_no = meta.get("game_no")
        if not isinstance(game_no, int) or isinstance(game_no, bool) or game_no <= 0:
            self.report.add(
                "error", "transcript_game_no", f"{location}.meta.game_no", "必须是正整数"
            )
            self._cache[page] = None
            return None

        speaker_map = meta.get("speaker_map")
        if not isinstance(speaker_map, dict):
            self.report.add(
                "error",
                "speaker_map_missing",
                f"{location}.meta.speaker_map",
                "必须有说话人归属，不能用最长声道猜主笔",
            )
            self._cache[page] = None
            return None
        up_speakers = {
            str(speaker)
            for speaker, role in speaker_map.items()
            if str(role).strip().lower() == "up"
        }
        if not up_speakers:
            self.report.add(
                "error", "up_speaker_missing", f"{location}.meta.speaker_map", "没有 UP 声道"
            )
            self._cache[page] = None
            return None

        segments = payload.get("segments")
        if not isinstance(segments, list):
            self.report.add("error", "segments_missing", f"{location}.segments", "必须是数组")
            self._cache[page] = None
            return None

        parts: list[str] = []
        spans: list[_SourceSpan] = []
        cursor = 0
        previous_index: Optional[int] = None
        previous_start_ms: Optional[int] = None
        previous_end_ms: Optional[int] = None
        for index, segment in enumerate(segments):
            if not isinstance(segment, dict) or str(segment.get("speaker") or "") not in up_speakers:
                continue
            text = normalise(segment.get("text"))
            start_ms = segment.get("start_ms")
            if not text or not isinstance(start_ms, int) or isinstance(start_ms, bool):
                continue
            end_ms = segment.get("end_ms")
            if (
                not isinstance(end_ms, int)
                or isinstance(end_ms, bool)
                or end_ms < start_ms
            ):
                end_ms = start_ms
            if spans and (
                previous_index != index - 1
                or previous_start_ms is None
                or start_ms < previous_start_ms
                or previous_end_ms is None
                or start_ms - previous_end_ms > _MAX_SOURCE_SEGMENT_GAP_MS
            ):
                # 查询文本只含字母、数字和汉字；插入哨兵可阻止把相隔很久或
                # 被其他说话人打断的两段台词无缝拼成一条并不存在的引用。
                parts.append("\0")
                cursor += 1
            parts.append(text)
            spans.append(_SourceSpan(cursor, cursor + len(text), start_ms))
            cursor += len(text)
            previous_index = index
            previous_start_ms = start_ms
            previous_end_ms = end_ms

        if not parts:
            self.report.add(
                "error", "up_segments_missing", f"{location}.segments", "UP 声道没有有效文本段"
            )
            self._cache[page] = None
            return None

        result = TranscriptPage(page, game_no, "".join(parts), tuple(spans))
        self._cache[page] = result
        return result


def _positive_int(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value > 0


def _required_string(
    obj: dict[str, Any], key: str, location: str, report: ValidationReport
) -> Optional[str]:
    value = obj.get(key)
    if not isinstance(value, str) or not value.strip():
        report.add("error", "required_string", f"{location}.{key}", "必须是非空字符串")
        return None
    return value


def _framing_patterns(caster: str) -> list[re.Pattern[str]]:
    verbs = r"认为|表示|指出|提到|说道|说|直言|强调|判断|预测|觉得|看来|直接开炮"
    subjects = r"解说|主播|主笔|他|她"
    escaped = re.escape(caster)
    return [
        re.compile(rf"(?:{subjects})(?:曾|就|直接|明确|反复)?(?:{verbs})"),
        re.compile(rf"(?:按照|根据)(?:{subjects}|{escaped})的(?:说法|观点|判断)"),
        re.compile(rf"用(?:{subjects}|{escaped})的话说"),
        re.compile(rf"{escaped}(?:在\d{{1,2}}:\d{{2}})?(?:曾|就|直接|明确)?(?:{verbs})"),
    ]


def _validate_body(
    value: Any,
    *,
    location: str,
    caster: str,
    report: ValidationReport,
) -> None:
    if not isinstance(value, str) or not value.strip():
        report.add("error", "body_missing", location, "正文必须是非空字符串")
        return
    for pattern in _framing_patterns(caster):
        match = pattern.search(value)
        if match:
            report.add(
                "error",
                "third_person_frame",
                location,
                f"正文出现转述框架 {match.group(0)!r}，应直接陈述判断",
            )
            break
    match = _BODY_TIMESTAMP_RE.search(value)
    if match:
        report.add(
            "error",
            "inline_timestamp",
            location,
            f"正文出现时间戳 {match.group(0)!r}，原话与时间应放 quote 字段",
        )


def _validate_source(
    item: Any,
    *,
    text_key: str,
    location: str,
    index: _TranscriptIndex,
    report: ValidationReport,
    expected_game_no: Optional[int] = None,
    target_page_games: Optional[dict[int, int]] = None,
) -> None:
    if not isinstance(item, dict):
        report.add("error", "quote_schema", location, "必须是 object")
        return
    display_text = _required_string(item, text_key, location, report)
    raw_text = item.get("raw_text")
    if raw_text is not None and (not isinstance(raw_text, str) or not raw_text.strip()):
        report.add("error", "raw_text_schema", f"{location}.raw_text", "必须是非空字符串")
        raw_text = None
    source_text = raw_text or display_text
    if raw_text is not None and display_text is not None:
        raw_probe = normalise(raw_text)
        display_probe = normalise(display_text)
        longest = max(len(raw_probe), len(display_probe))
        length_ratio = min(len(raw_probe), len(display_probe)) / longest if longest else 0.0
        similarity = SequenceMatcher(
            None, raw_probe, display_probe, autojunk=False
        ).ratio()
        if (
            length_ratio < _SOURCE_DISPLAY_MIN_LENGTH_RATIO
            or similarity < _SOURCE_DISPLAY_MIN_SIMILARITY
        ):
            report.add(
                "error",
                "source_display_mismatch",
                f"{location}.{text_key}",
                "展示原话与 raw_text 差异过大："
                f"长度比 {length_ratio:.2f}（至少 {_SOURCE_DISPLAY_MIN_LENGTH_RATIO:.2f}），"
                f"相似度 {similarity:.2f}（至少 {_SOURCE_DISPLAY_MIN_SIMILARITY:.2f}）",
            )

    page = item.get("page")
    game_no = item.get("game_no")
    if not _positive_int(page):
        report.add("error", "source_page", f"{location}.page", "必须是正整数")
    if not _positive_int(game_no):
        report.add("error", "source_game_no", f"{location}.game_no", "必须是正整数")
    if expected_game_no is not None and game_no != expected_game_no:
        report.add(
            "error",
            "source_game_mismatch",
            f"{location}.game_no",
            f"该局引用必须是第 {expected_game_no} 局，实际 {game_no!r}",
        )

    declared_seconds = parse_timestamp(item.get("t"))
    if declared_seconds is None:
        report.add(
            "error",
            "source_timestamp",
            f"{location}.t",
            "必须是前端支持的 mm:ss，且 ss < 60",
        )

    if not (_positive_int(page) and _positive_int(game_no)):
        return
    if target_page_games is not None:
        target_game_no = target_page_games.get(page)
        if target_game_no is None:
            report.add(
                "error",
                "source_page_outside_target",
                f"{location}.page",
                f"P{page} 不属于本场目标物理分 P",
            )
        elif target_game_no != game_no:
            report.add(
                "error",
                "source_target_game_mismatch",
                f"{location}.game_no",
                f"目标映射中 P{page} 属于第 {target_game_no} 局，引用却标第 {game_no} 局",
            )
    transcript = index.get(page)
    if transcript is None:
        return
    if transcript.game_no != game_no:
        report.add(
            "error",
            "source_transcript_game_mismatch",
            location,
            f"P{page} 的 transcript.meta.game_no={transcript.game_no}，引用却标第 {game_no} 局",
        )
    if source_text is None or declared_seconds is None:
        return
    probe = normalise(source_text)
    if len(probe) < 6:
        report.add(
            "error",
            "source_text_too_short",
            f"{location}.{text_key}",
            "用于回源的原话至少需要 6 个有效字符",
        )
        return
    deltas = transcript.quote_time_deltas(source_text, declared_seconds)
    if not deltas:
        hint = "；展示文本做过校正时请额外保留 raw_text" if raw_text is None else ""
        report.add(
            "error",
            "source_text_not_found",
            location,
            f"原话无法在 P{page} 的 UP 声道中精确定位{hint}",
        )
        return
    closest = min(deltas)
    if closest > 2.0:
        report.add(
            "error",
            "source_timestamp_mismatch",
            f"{location}.t",
            f"原话能定位，但声明时间与首段相差 {closest:.1f} 秒（允许 2 秒）",
        )


def _validate_stats(
    *, root: Path, match_id: str, game_numbers: list[int], report: ValidationReport
) -> None:
    path = root / "data" / "insights" / f"_stats_{match_id}.json"
    if not path.exists():
        report.add(
            "warning",
            "official_stats_missing",
            "official_stats",
            f"缺少 {path.name}，无法自动核对官方局数",
        )
        return
    try:
        payload = _read_json(path)
        games = payload.get("games") if isinstance(payload, dict) else None
        stats_numbers = sorted(
            int(game["game_no"])
            for game in games or []
            if isinstance(game, dict) and _positive_int(game.get("game_no"))
        )
    except (OSError, ValueError, TypeError, KeyError) as exc:
        report.add("error", "official_stats_invalid", "official_stats", str(exc))
        return
    if stats_numbers != sorted(game_numbers):
        report.add(
            "error",
            "official_game_numbers_mismatch",
            "games",
            f"赛评局号 {sorted(game_numbers)} 与官方战绩 {stats_numbers} 不一致",
        )


def _validate_generation(
    payload: dict[str, Any],
    *,
    require_codex_direct: bool,
    report: ValidationReport,
) -> None:
    """校验生成来源；本批目标必须明确声明未调用外部 LLM。"""
    if "generation" not in payload:
        if require_codex_direct:
            report.add(
                "error",
                "generation_required",
                "generation",
                "内置目标必须提供 generation object",
            )
        return

    generation = payload.get("generation")
    if not isinstance(generation, dict):
        report.add(
            "error",
            "generation_schema",
            "generation",
            "必须是 object",
        )
        return

    if require_codex_direct:
        if generation.get("method") != "codex-direct":
            report.add(
                "error",
                "generation_method",
                "generation.method",
                "内置目标必须精确为 'codex-direct'",
            )
        if generation.get("external_llm_api") is not False:
            report.add(
                "error",
                "generation_external_llm_api",
                "generation.external_llm_api",
                "内置目标必须精确为 false",
            )
        return

    method = generation.get("method")
    if "method" in generation and not isinstance(method, str):
        report.add(
            "error",
            "generation_method_schema",
            "generation.method",
            "若提供必须是 string",
        )
    external_llm_api = generation.get("external_llm_api")
    if "external_llm_api" in generation and not isinstance(external_llm_api, bool):
        report.add(
            "error",
            "generation_external_llm_api_schema",
            "generation.external_llm_api",
            "若提供必须是 boolean",
        )


def validate_featured_file(path: Path, *, root: Path = ROOT) -> ValidationReport:
    """校验一篇本地主笔赛评；只读，返回全部错误与警告。"""
    match_id = path.stem
    report = ValidationReport(match_id=match_id, file=path)
    if not path.exists():
        report.add("error", "featured_missing", "file", f"缺少 {path}")
        return report
    try:
        payload = _read_json(path)
    except (OSError, ValueError, TypeError) as exc:
        report.add("error", "featured_invalid_json", "file", str(exc))
        return report
    if not isinstance(payload, dict):
        report.add("error", "featured_schema", "file", "顶层必须是 JSON object")
        return report

    stored_match_id = payload.get("match_id")
    if str(stored_match_id or "") != match_id:
        report.add(
            "error",
            "match_id_mismatch",
            "match_id",
            f"文件名是 {match_id}，字段为 {stored_match_id!r}",
        )
    bvid = _required_string(payload, "bvid", "root", report) or ""
    caster = _required_string(payload, "caster", "root", report) or ""

    # 本批 14 场有经过本机缓存核对的物理页映射；只对这些目标收紧，旧文章
    # 仍按原有兼容规则校验。
    from scripts.prepare_codex_featured import BUILTIN_TARGETS

    target = BUILTIN_TARGETS.get(match_id)
    target_page_games = dict(target.page_games) if target is not None else None
    _validate_generation(
        payload,
        require_codex_direct=target is not None,
        report=report,
    )
    if target is not None:
        if "tokens" in payload:
            report.add(
                "error",
                "tokens_forbidden",
                "tokens",
                "内置目标禁止顶层 tokens 字段",
            )
        if bvid != target.bvid:
            report.add(
                "error",
                "target_bvid_mismatch",
                "bvid",
                f"内置目标要求 {target.bvid!r}，实际 {bvid!r}",
            )
        if caster != target.caster:
            report.add(
                "error",
                "target_caster_mismatch",
                "caster",
                f"内置目标要求 {target.caster!r}，实际 {caster!r}",
            )

    pages_value = payload.get("pages")
    pages = pages_value if isinstance(pages_value, list) else []
    if not isinstance(pages_value, list) or not pages:
        report.add("error", "pages_schema", "pages", "必须是非空数组")
    elif not all(_positive_int(page) for page in pages):
        report.add("error", "pages_schema", "pages", "每个分 P 必须是正整数")
    elif len(set(pages)) != len(pages):
        report.add("error", "pages_duplicate", "pages", "每局 canonical 分 P 不能重复")
    if target is not None:
        game_numbers_in_target = sorted(set(target_page_games.values()))
        target_canonical_pages = [
            min(page for page, game_no in target.page_games if game_no == expected_game_no)
            for expected_game_no in game_numbers_in_target
        ]
        if pages != target_canonical_pages:
            report.add(
                "error",
                "target_canonical_pages_mismatch",
                "pages",
                f"内置目标 canonical pages 应为 {target_canonical_pages}，实际 {pages}",
            )

    games_value = payload.get("games")
    games = games_value if isinstance(games_value, list) else []
    if not isinstance(games_value, list) or not games:
        report.add("error", "games_schema", "games", "必须是非空数组")

    game_numbers = [
        game.get("game_no")
        for game in games
        if isinstance(game, dict) and _positive_int(game.get("game_no"))
    ]
    expected_numbers = list(range(1, len(games) + 1))
    if sorted(game_numbers) != expected_numbers or len(game_numbers) != len(games):
        report.add(
            "error",
            "game_numbers",
            "games",
            f"game_no 必须无重复且连续为 {expected_numbers}，实际 {game_numbers}",
        )
    if pages and len(pages) != len(games):
        report.add(
            "error",
            "pages_game_count",
            "pages",
            f"pages 是每局 canonical 页，应有 {len(games)} 项，实际 {len(pages)} 项",
        )

    index = _TranscriptIndex(
        root=root, bvid=bvid, caster=caster, match_id=match_id, report=report
    )
    for position, game in enumerate(games):
        location = f"games[{position}]"
        if not isinstance(game, dict):
            report.add("error", "game_schema", location, "必须是 object")
            continue
        game_no = game.get("game_no")
        page = game.get("page")
        for key in ("headline", "bp", "flow", "turning_point"):
            _validate_body(
                game.get(key), location=f"{location}.{key}", caster=caster, report=report
            )
        if not _positive_int(page):
            report.add("error", "game_page", f"{location}.page", "必须是正整数")
        if _positive_int(game_no) and _positive_int(page):
            if len(pages) >= game_no and pages[game_no - 1] != page:
                report.add(
                    "error",
                    "canonical_page_mismatch",
                    f"{location}.page",
                    f"第 {game_no} 局应使用 pages[{game_no - 1}]={pages[game_no - 1]}，实际 {page}",
                )
            transcript = index.get(page)
            if transcript is not None and transcript.game_no != game_no:
                report.add(
                    "error",
                    "canonical_transcript_game_mismatch",
                    f"{location}.page",
                    f"P{page} 属于第 {transcript.game_no} 局，不是第 {game_no} 局",
                )
        if game.get("quote") is not None:
            _validate_source(
                game["quote"],
                text_key="text",
                location=f"{location}.quote",
                index=index,
                report=report,
                expected_game_no=game_no if _positive_int(game_no) else None,
                target_page_games=target_page_games,
            )

    review = payload.get("review")
    if not isinstance(review, dict):
        report.add("error", "review_schema", "review", "必须是 object")
    else:
        for key in ("verdict", "lede", "review", "takeaway"):
            _validate_body(
                review.get(key), location=f"review.{key}", caster=caster, report=report
            )

        sections = review.get("sections")
        if not isinstance(sections, list) or not sections:
            report.add("error", "sections_schema", "review.sections", "必须是非空数组")
        else:
            for position, section in enumerate(sections):
                location = f"review.sections[{position}]"
                if not isinstance(section, dict):
                    report.add("error", "section_schema", location, "必须是 object")
                    continue
                _required_string(section, "title", location, report)
                _validate_body(
                    section.get("text"),
                    location=f"{location}.text",
                    caster=caster,
                    report=report,
                )
                if section.get("quote") is not None:
                    _validate_source(
                        section["quote"],
                        text_key="text",
                        location=f"{location}.quote",
                        index=index,
                        report=report,
                        target_page_games=target_page_games,
                    )

        predictions = review.get("prediction_check")
        if not isinstance(predictions, list):
            report.add(
                "error", "predictions_schema", "review.prediction_check", "必须是数组"
            )
        else:
            for position, prediction in enumerate(predictions):
                location = f"review.prediction_check[{position}]"
                _validate_source(
                    prediction,
                    text_key="said",
                    location=location,
                    index=index,
                    report=report,
                    target_page_games=target_page_games,
                )
                if isinstance(prediction, dict):
                    verdict = prediction.get("verdict")
                    if verdict not in {"应验", "打脸"}:
                        report.add(
                            "error",
                            "prediction_verdict",
                            f"{location}.verdict",
                            "必须是‘应验’或‘打脸’",
                        )
                    _required_string(prediction, "note", location, report)

        quotes = review.get("quotes", [])
        if not isinstance(quotes, list):
            report.add("error", "quotes_schema", "review.quotes", "必须是数组")
        else:
            for position, quote in enumerate(quotes):
                _validate_source(
                    quote,
                    text_key="text",
                    location=f"review.quotes[{position}]",
                    index=index,
                    report=report,
                    target_page_games=target_page_games,
                )

    cross = payload.get("cross", {})
    if not isinstance(cross, dict):
        report.add("error", "cross_schema", "cross", "必须是 object")

    if game_numbers:
        _validate_stats(root=root, match_id=match_id, game_numbers=game_numbers, report=report)
    return report


def _print_report(report: ValidationReport) -> None:
    icon = "✅" if report.ok else "❌"
    print(
        f"{icon} {report.match_id}: errors={len(report.errors)} "
        f"warnings={len(report.warnings)}"
    )
    for item in report.findings:
        print(f"  {item.severity.upper():7} {item.code} @ {item.location}: {item.message}")


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    targets = parser.add_mutually_exclusive_group(required=True)
    targets.add_argument(
        "--match-id",
        action="append",
        help="校验一场；可重复传入以校验本批全部目标",
    )
    targets.add_argument(
        "--all-targets",
        "--all",
        dest="all_targets",
        action="store_true",
        help="校验 prepare_codex_featured 内置的本批14场（缺文件也报错）",
    )
    targets.add_argument(
        "--all-files", action="store_true", help="校验 data/featured 下全部 JSON"
    )
    parser.add_argument("--json", action="store_true", help="输出机器可读 JSON")
    args = parser.parse_args(argv)

    featured_dir = ROOT / "data" / "featured"
    if args.all_files:
        paths = sorted(featured_dir.glob("*.json"))
    elif args.all_targets:
        # 本地映射模块不加载 .env，也没有数据库、LLM 或网络依赖。
        from scripts.prepare_codex_featured import BUILTIN_TARGETS

        paths = [featured_dir / f"{match_id}.json" for match_id in BUILTIN_TARGETS]
    else:
        paths = [featured_dir / f"{match_id}.json" for match_id in args.match_id]
    reports = [validate_featured_file(path) for path in paths]

    if args.json:
        print(
            json.dumps(
                [
                    {
                        "match_id": report.match_id,
                        "file": str(report.file),
                        "ok": report.ok,
                        "findings": [asdict(item) for item in report.findings],
                    }
                    for report in reports
                ],
                ensure_ascii=False,
                indent=2,
            )
        )
    else:
        for report in reports:
            _print_report(report)
        print(
            f"TOTAL files={len(reports)} errors={sum(len(r.errors) for r in reports)} "
            f"warnings={sum(len(r.warnings) for r in reports)}"
        )
    return 1 if any(not report.ok for report in reports) else 0


if __name__ == "__main__":
    sys.exit(main())
