# -*- coding: utf-8 -*-
"""把本地转写整理成可直接交给 Codex 分析的赛评上下文。

本脚本只读取 ``data/transcripts`` 与 ``data/insights/_stats_*.json``，
不导入项目的网络、数据库或 LLM 客户端。默认必须等一场比赛的目标分P全部
转写完成后才会落盘，避免用残缺上下文生成赛评。

用法::

    python -m scripts.prepare_codex_featured --match-id 2026072403
    python -m scripts.prepare_codex_featured --all
    python -m scripts.prepare_codex_featured --mapping local_targets.json --all

产出::

    data/codex_featured/2026072403.context.json
    data/codex_featured/2026072403.context.md
"""

from __future__ import annotations

import argparse
import json
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

ROOT = Path(__file__).resolve().parents[1]
MIN_ATTRIBUTION_CONFIDENCE = 0.7


class ContextError(ValueError):
    """本地素材不完整或元数据与目标映射冲突。"""


@dataclass(frozen=True)
class MatchTarget:
    match_id: str
    bvid: str
    page_games: tuple[tuple[int, int], ...]
    caster: str = "时间"

    @property
    def pages(self) -> tuple[int, ...]:
        return tuple(page for page, _game_no in self.page_games)


def _target(match_id: str, bvid: str, page_games: dict[int, int]) -> MatchTarget:
    return MatchTarget(match_id, bvid, tuple(sorted(page_games.items())))


# 这14场是2026-07-17至2026-07-31需要补齐的「时间」主笔场次。
# 这里列的是一场赛评所需的完整分P，不只是最初缺失的47个分P。
# 因而总计60页：47个待补页 + 13个已有页。
BUILTIN_TARGETS: dict[str, MatchTarget] = {
    "2026071701": _target("2026071701", "BV1bkKn6dEHf", {34: 1, 35: 2, 36: 3}),
    "2026072203": _target("2026072203", "BV1Bpg16nECZ", {4: 1, 5: 2, 6: 3}),
    "2026072301": _target(
        "2026072301", "BV1mGgS6yEGS", {45: 1, 46: 2, 47: 3, 48: 4}
    ),
    "2026072303": _target(
        "2026072303", "BV1Lvg468EJx", {5: 1, 6: 2, 7: 3, 8: 4}
    ),
    "2026072401": _target("2026072401", "BV1TNge6PEVb", {33: 1, 34: 2, 35: 3}),
    "2026072402": _target(
        "2026072402", "BV1Dega6vEi8", {5: 1, 6: 2, 7: 3, 8: 4}
    ),
    # 第二局在源视频中被拆成 P7「2-1」和 P8「2-2」。
    "2026072403": _target(
        "2026072403", "BV1T2ge6KE7j", {6: 1, 7: 2, 8: 2, 9: 3, 10: 4, 11: 5}
    ),
    "2026072701": _target(
        "2026072701", "BV1SHgZ6zEzA", {49: 1, 50: 2, 51: 3, 52: 4, 53: 5, 54: 6}
    ),
    "2026072702": _target(
        "2026072702", "BV1rm3w6MEm6", {7: 1, 8: 2, 9: 3, 10: 4, 11: 5, 12: 6}
    ),
    "2026072802": _target(
        "2026072802", "BV1SR3q6nE1M", {6: 1, 7: 2, 8: 3, 9: 4, 10: 5}
    ),
    "2026073001": _target(
        "2026073001", "BV1LJ3s6dEj6", {6: 1, 7: 2, 8: 3, 9: 4, 10: 5}
    ),
    "2026073002": _target("2026073002", "BV1Gb346tEnC", {28: 1, 29: 2, 30: 3}),
    "2026073003": _target(
        "2026073003", "BV1LM386zEB1", {6: 1, 7: 2, 8: 3, 9: 4, 10: 5}
    ),
    "2026073101": _target("2026073101", "BV13qGA6ZEpg", {19: 1, 20: 2, 21: 3}),
}


def _positive_int(value: Any, *, label: str) -> int:
    if isinstance(value, bool):
        raise ContextError(f"{label} 必须是正整数")
    try:
        result = int(value)
    except (TypeError, ValueError) as exc:
        raise ContextError(f"{label} 必须是正整数") from exc
    if result <= 0:
        raise ContextError(f"{label} 必须是正整数")
    return result


def _parse_target(match_id: str, raw: Any) -> MatchTarget:
    if not isinstance(raw, dict):
        raise ContextError(f"映射 {match_id} 必须是 object")
    bvid = str(raw.get("bvid") or "").strip()
    if not bvid:
        raise ContextError(f"映射 {match_id} 缺少 bvid")
    caster = str(raw.get("caster") or "时间").strip()
    raw_pages = raw.get("pages")
    if not isinstance(raw_pages, list) or not raw_pages:
        raise ContextError(f"映射 {match_id}.pages 必须是非空数组")
    page_games: dict[int, int] = {}
    for index, item in enumerate(raw_pages):
        if not isinstance(item, dict):
            raise ContextError(f"映射 {match_id}.pages[{index}] 必须是 object")
        page = _positive_int(item.get("page"), label=f"{match_id}.pages[{index}].page")
        game_no = _positive_int(
            item.get("game_no"), label=f"{match_id}.pages[{index}].game_no"
        )
        if page in page_games:
            raise ContextError(f"映射 {match_id} 重复定义 P{page}")
        page_games[page] = game_no
    return MatchTarget(str(match_id), bvid, tuple(sorted(page_games.items())), caster)


def load_targets(mapping_path: Path | None = None) -> dict[str, MatchTarget]:
    """读取可选JSON映射；未指定时返回内置14场映射的副本。

    外部格式为 ``{match_id: {bvid, caster?, pages: [{page, game_no}]}}``。
    """
    if mapping_path is None:
        return dict(BUILTIN_TARGETS)
    try:
        raw = json.loads(mapping_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise ContextError(f"无法读取映射 {mapping_path}: {exc}") from exc
    if not isinstance(raw, dict) or not raw:
        raise ContextError("映射文件顶层必须是非空 object")
    return {str(match_id): _parse_target(str(match_id), item) for match_id, item in raw.items()}


def format_mmss(milliseconds: int) -> str:
    seconds = max(0, int(milliseconds)) // 1000
    return f"{seconds // 60:02d}:{seconds % 60:02d}"


def _load_json(path: Path, *, label: str) -> Any:
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        raise
    except (OSError, json.JSONDecodeError) as exc:
        raise ContextError(f"无法读取{label} {path}: {exc}") from exc


def _stats_by_game(root: Path, match_id: str) -> tuple[dict[int, dict], Path | None]:
    path = root / "data" / "insights" / f"_stats_{match_id}.json"
    if not path.exists():
        return {}, None
    raw = _load_json(path, label="官方战绩")
    if not isinstance(raw, dict):
        raise ContextError(f"官方战绩 {path} 顶层必须是 object")
    actual_match_id = str(raw.get("match_id") or "")
    if actual_match_id and actual_match_id != match_id:
        raise ContextError(f"官方战绩 {path} 的 match_id={actual_match_id}，预期 {match_id}")
    result: dict[int, dict] = {}
    for index, game in enumerate(raw.get("games") or []):
        if not isinstance(game, dict):
            raise ContextError(f"官方战绩 {path} games[{index}] 必须是 object")
        game_no = _positive_int(game.get("game_no"), label=f"{path.name} games[{index}].game_no")
        if game_no in result:
            raise ContextError(f"官方战绩 {path} 重复定义 G{game_no}")
        result[game_no] = game
    return result, path


def _transcript_path(root: Path, bvid: str, page: int) -> Path:
    return root / "data" / "transcripts" / f"{bvid}_p{page}-{page}.json"


def _up_lines(
    transcript: dict, *, source: Path, page: int
) -> tuple[list[dict[str, Any]], list[str]]:
    meta = transcript.get("meta")
    if not isinstance(meta, dict):
        raise ContextError(f"转写 {source} 缺少 meta")
    speaker_map = meta.get("speaker_map")
    if not isinstance(speaker_map, dict) or not speaker_map:
        raise ContextError(f"转写 {source} 缺少 meta.speaker_map，不能可靠筛选 UP")
    up_speakers = sorted(
        str(speaker)
        for speaker, role in speaker_map.items()
        if str(role).strip().lower() == "up"
    )
    if not up_speakers:
        raise ContextError(f"转写 {source} 的 meta.speaker_map 没有 UP 声道")
    up_set = set(up_speakers)
    segments = transcript.get("segments")
    if not isinstance(segments, list):
        raise ContextError(f"转写 {source} 的 segments 必须是数组")
    lines: list[dict[str, Any]] = []
    for index, segment in enumerate(segments):
        if not isinstance(segment, dict):
            raise ContextError(f"转写 {source} segments[{index}] 必须是 object")
        if str(segment.get("speaker") or "") not in up_set:
            continue
        text = str(segment.get("text") or "").strip()
        if not text:
            continue
        start_ms = max(0, int(segment.get("start_ms") or 0))
        end_ms = max(start_ms, int(segment.get("end_ms") or start_ms))
        lines.append(
            {
                "page": page,
                "t": format_mmss(start_ms),
                "start_ms": start_ms,
                "end_ms": end_ms,
                "text": text,
            }
        )
    return lines, up_speakers


def _attribution_warning(meta: dict, *, page: int) -> str | None:
    """把ASR说话人归属的复核信号转成上下文中的显式警告。"""
    confidence = meta.get("attribution_confidence")
    numeric_confidence = (
        float(confidence)
        if isinstance(confidence, (int, float)) and not isinstance(confidence, bool)
        else None
    )
    low_confidence = (
        numeric_confidence is not None
        and numeric_confidence < MIN_ATTRIBUTION_CONFIDENCE
    )
    needs_review = meta.get("attribution_needs_review") is True
    if not low_confidence and not needs_review:
        return None
    details = []
    if numeric_confidence is not None:
        details.append(f"attribution_confidence={numeric_confidence:.2f}")
    if needs_review:
        details.append("attribution_needs_review=true")
    detail = f"（{', '.join(details)}）" if details else ""
    return f"P{page} 说话人归属需要人工复核{detail}"


def build_context(
    target: MatchTarget, *, root: Path = ROOT, require_complete: bool = True
) -> dict[str, Any]:
    """按转写 ``meta.game_no`` 聚合；内置页局映射只用于完整性校验。"""
    missing: list[str] = []
    page_payloads: list[dict[str, Any]] = []
    warnings: list[str] = []

    for expected_page, expected_game_no in target.page_games:
        path = _transcript_path(root, target.bvid, expected_page)
        if not path.exists():
            missing.append(str(path))
            continue
        raw = _load_json(path, label="转写")
        if not isinstance(raw, dict):
            raise ContextError(f"转写 {path} 顶层必须是 object")
        meta = raw.get("meta")
        if not isinstance(meta, dict):
            raise ContextError(f"转写 {path} 缺少 meta")
        page = _positive_int(meta.get("page"), label=f"{path.name} meta.page")
        game_no = _positive_int(meta.get("game_no"), label=f"{path.name} meta.game_no")
        bvid = str(meta.get("bvid") or "")
        caster = str(meta.get("caster") or "")
        if page != expected_page:
            raise ContextError(f"转写 {path} meta.page=P{page}，预期 P{expected_page}")
        if game_no != expected_game_no:
            raise ContextError(f"转写 {path} meta.game_no=G{game_no}，预期 G{expected_game_no}")
        if bvid != target.bvid:
            raise ContextError(f"转写 {path} meta.bvid={bvid!r}，预期 {target.bvid!r}")
        if caster != target.caster:
            raise ContextError(f"转写 {path} meta.caster={caster!r}，预期 {target.caster!r}")
        attribution_warning = _attribution_warning(meta, page=page)
        if attribution_warning:
            warnings.append(attribution_warning)
        lines, up_speakers = _up_lines(raw, source=path, page=page)
        if not lines:
            message = f"P{page} 的 UP 声道没有非空文本"
            if require_complete:
                raise ContextError(message)
            warnings.append(message)
        page_payloads.append(
            {
                "page": page,
                # 分组必须来自修正后的转写元数据，而不是页码顺序推断。
                "game_no": game_no,
                "part": str(meta.get("part") or ""),
                "source": str(path),
                "up_speakers": up_speakers,
                "attribution_confidence": meta.get("attribution_confidence"),
                "line_count": len(lines),
                "lines": lines,
            }
        )

    if missing and require_complete:
        joined = "\n  ".join(missing)
        raise ContextError(f"{target.match_id} 还缺 {len(missing)} 个目标转写：\n  {joined}")
    if missing:
        warnings.append(f"缺少 {len(missing)} 个目标转写，当前上下文不完整")

    stats_by_game, stats_path = _stats_by_game(root, target.match_id)
    if stats_path is None:
        warnings.append(f"缺少 data/insights/_stats_{target.match_id}.json")

    grouped: dict[int, list[dict[str, Any]]] = {}
    for page_payload in page_payloads:
        grouped.setdefault(int(page_payload["game_no"]), []).append(page_payload)

    expected_games = sorted({game_no for _page, game_no in target.page_games})
    games: list[dict[str, Any]] = []
    for game_no in expected_games:
        pages = sorted(grouped.get(game_no, []), key=lambda item: int(item["page"]))
        if not pages:
            warnings.append(f"G{game_no} 暂无转写")
        games.append(
            {
                "game_no": game_no,
                "pages": [int(item["page"]) for item in pages],
                # featured 顶层 pages 是“一局一页”；拆分局取该局首个分P。
                "canonical_page": int(pages[0]["page"]) if pages else None,
                "official_stats": stats_by_game.get(game_no),
                "transcripts": pages,
            }
        )

    canonical_pages = [
        int(game["canonical_page"])
        for game in games
        if game.get("canonical_page") is not None
    ]

    return {
        "schema_version": 1,
        "purpose": "codex_featured_review_context",
        "match_id": target.match_id,
        "bvid": target.bvid,
        "caster": target.caster,
        "target_pages": list(target.pages),
        "canonical_pages": canonical_pages,
        "featured_handoff": {
            "pages_rule": "顶层 pages 每局只放 canonical_page；拆分局引用仍标真实分P",
            "quote_rule": (
                "引用只能来自下方 UP lines；t 与真实分P页内时间一致。若修正错字，"
                "quote.text 放修正文，quote.raw_text 保留 lines.text 原串"
            ),
        },
        "source_files": {
            "stats": str(stats_path) if stats_path else None,
            "transcripts": [item["source"] for item in page_payloads],
        },
        "warnings": warnings,
        "games": games,
    }


def _compact_stats(stats: dict[str, Any] | None) -> str:
    if stats is None:
        return "（本地没有官方战绩）"
    return "```json\n" + json.dumps(stats, ensure_ascii=False, indent=2) + "\n```"


def render_markdown(context: dict[str, Any]) -> str:
    """把结构化上下文渲染成保留真实页码与页内时间戳的 Markdown。"""
    lines = [
        f"# {context['match_id']} · {context['caster']}赛评分析素材",
        "",
        f"- BVID：`{context['bvid']}`",
        f"- 完整分P：{', '.join(f'P{x}' for x in context['target_pages'])}",
        f"- Featured canonical pages：{', '.join(f'P{x}' for x in context['canonical_pages'])}",
        "- 台词筛选：只保留各转写 `meta.speaker_map` 标为 `up` 的声道",
        "- 引用规则：使用真实 `P页码 + mm:ss`；校正错字时另存未经修改的 `raw_text`",
    ]
    warnings = context.get("warnings") or []
    if warnings:
        lines.extend(["", "## 素材警告", ""])
        lines.extend(f"- {warning}" for warning in warnings)

    for game in context.get("games") or []:
        game_no = int(game["game_no"])
        pages_label = ", ".join(f"P{x}" for x in game.get("pages") or []) or "无"
        canonical = game.get("canonical_page")
        canonical_label = f"P{canonical}" if canonical is not None else "无"
        lines.extend(
            [
                "",
                f"## G{game_no}（{pages_label}；canonical {canonical_label}）",
                "",
                "### 官方战绩",
                "",
                _compact_stats(game.get("official_stats")),
            ]
        )
        for transcript in game.get("transcripts") or []:
            part = transcript.get("part") or "未命名分P"
            lines.extend(
                [
                    "",
                    f"### P{transcript['page']} · {part}",
                    "",
                ]
            )
            for item in transcript.get("lines") or []:
                lines.append(f"[P{item['page']} {item['t']}] {item['text']}")
    return "\n".join(lines).rstrip() + "\n"


def _write_text_atomic(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(
        mode="w", encoding="utf-8", dir=path.parent, prefix=f".{path.name}.", delete=False
    ) as handle:
        temporary = Path(handle.name)
        handle.write(text)
    try:
        temporary.replace(path)
    finally:
        temporary.unlink(missing_ok=True)


def write_context(context: dict[str, Any], output_dir: Path) -> tuple[Path, Path]:
    match_id = str(context["match_id"])
    json_path = output_dir / f"{match_id}.context.json"
    markdown_path = output_dir / f"{match_id}.context.md"
    _write_text_atomic(
        json_path, json.dumps(context, ensure_ascii=False, indent=2) + "\n"
    )
    _write_text_atomic(markdown_path, render_markdown(context))
    return json_path, markdown_path


def _selected_targets(
    targets: dict[str, MatchTarget], match_ids: Iterable[str], select_all: bool
) -> list[MatchTarget]:
    requested = list(match_ids)
    if select_all:
        requested = sorted(targets)
    if not requested:
        raise ContextError("请指定 --match-id（可重复）或 --all")
    unknown = sorted(set(requested) - set(targets))
    if unknown:
        raise ContextError(f"未知 match_id: {', '.join(unknown)}")
    return [targets[match_id] for match_id in requested]


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--match-id", action="append", default=[], help="比赛ID，可重复")
    parser.add_argument("--all", action="store_true", help="处理映射中的全部比赛")
    parser.add_argument("--mapping", type=Path, help="可选的本地目标映射JSON")
    parser.add_argument(
        "--output-dir", type=Path, default=ROOT / "data" / "codex_featured"
    )
    parser.add_argument(
        "--allow-missing",
        action="store_true",
        help="允许生成残缺上下文（默认缺任何目标转写都会停止）",
    )
    args = parser.parse_args()

    try:
        targets = load_targets(args.mapping)
        selected = _selected_targets(targets, args.match_id, args.all)
        for target in selected:
            context = build_context(
                target, root=ROOT, require_complete=not args.allow_missing
            )
            json_path, markdown_path = write_context(context, args.output_dir)
            print(
                f"{target.match_id}: {len(context['games'])}局，"
                f"{len(context['source_files']['transcripts'])}个分P -> "
                f"{json_path}, {markdown_path}",
                flush=True,
            )
    except ContextError as exc:
        print(f"错误：{exc}", file=sys.stderr)
        raise SystemExit(2) from exc


if __name__ == "__main__":
    main()
