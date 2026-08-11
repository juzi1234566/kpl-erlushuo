type SourceLocation = {
  page?: number | null;
  game_no?: number | null;
};

export function formatRatioPercent(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${Math.round(value * 100)}%`;
}

/** 官方接口的 participation_rate 已经是 0-100，不是 0-1。 */
export function formatPercentage(value: number | null | undefined): string {
  if (value == null) return "—";
  return `${Math.round(value)}%`;
}

export function mergeGameNumbers(reviewGames: number[], statsGames: number[]): number[] {
  return [...new Set([...reviewGames, ...statsGames])]
    .filter((gameNo) => Number.isFinite(gameNo) && gameNo > 0)
    .sort((a, b) => a - b);
}

export function pageForGame(
  gameNo: number | null | undefined,
  pageStart: number | null | undefined,
  pages?: number[] | null,
): number | null {
  if (!gameNo || gameNo < 1) return null;
  const exact = pages?.[gameNo - 1];
  if (exact && exact > 0) return exact;
  if (pageStart && pageStart > 0) return pageStart + gameNo - 1;
  return null;
}

/**
 * 新数据直接携带 page/game_no。旧数据的复盘说明可能提到别的局，不能拿来猜
 * 来源；无法确认就返回 null，让前端显示时间但不生成一个可能跳错的链接。
 */
export function resolveSourcePage(
  source: SourceLocation | null | undefined,
  pageStart: number | null | undefined,
  pages?: number[] | null,
): number | null {
  if (source?.page && source.page > 0) return source.page;
  return pageForGame(source?.game_no, pageStart, pages);
}
