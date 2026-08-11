"use client";

import { useState } from "react";
import { track } from "@vercel/analytics";
import type { FeaturedGame, GameStats } from "@/lib/insights";
import { biliUrl, tsToSeconds } from "@/lib/bili";
import { mergeGameNumbers, pageForGame } from "@/lib/presentation";
import RichText from "./RichText";
import GameStatsBoard from "./GameStatsBoard";

/** 逐局复盘：BO5 每局是独立的故事，默认收起，想看哪局点哪局 */
export default function GameReviews({
  games,
  bvid,
  pageStart,
  pages,
  gameStats = {},
}: {
  games: FeaturedGame[];
  bvid?: string | null;
  pageStart?: number | null;
  pages?: number[];
  gameStats?: Record<number, GameStats>;
}) {
  const [open, setOpen] = useState<number | null>(null);
  const byGame = new Map(games.map((game) => [game.game_no, game]));
  const gameNumbers = mergeGameNumbers(
    games.map((game) => game.game_no),
    Object.keys(gameStats).map(Number),
  );
  const rows: FeaturedGame[] = gameNumbers.map(
    (gameNo) =>
      byGame.get(gameNo) || {
        game_no: gameNo,
        headline: "本局赛评未完整生成，先看官方战绩。",
      },
  );
  if (!rows.length) return null;

  return (
    <section>
      <div className="mb-5 flex flex-wrap items-baseline gap-3">
        <h3 className="text-lg tracking-wide">逐局复盘</h3>
        <span className="text-xs text-faint">点开看这一局的 BP、走势、转折与官方数据</span>
      </div>

      <div className="plate">
        {rows.map((g, i) => {
          const isOpen = open === g.game_no;
          const stats = gameStats[g.game_no];
          const hasReview = Boolean(g.bp || g.flow || g.turning_point || g.quote?.text);
          const winner = stats
            ? Object.values(stats.teams || {}).find((t) => t?.win)?.name
            : undefined;
          // 新数据优先使用精确分 P；旧数据再按局号兼容推算。
          const page =
            g.quote?.page ??
            g.page ??
            pageForGame(g.quote?.game_no ?? g.game_no, pageStart, pages);

          return (
            <div key={g.game_no} className={i > 0 ? "border-t border-border/30" : ""}>
              <button
                type="button"
                onClick={() => {
                  setOpen(isOpen ? null : g.game_no);
                  if (!isOpen) track("expand_game_review", { game: g.game_no });
                }}
                className="w-full px-5 py-4 text-left transition-colors duration-300 hover:bg-[rgba(47,122,125,0.06)]"
              >
                <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1.5">
                  <span className="no shrink-0">第{g.game_no}局</span>
                  {winner && <span className="tag tag--accent shrink-0">{winner} 胜</span>}
                  {!hasReview && <span className="tag shrink-0">仅官方数据</span>}
                  <span className="tag ml-auto shrink-0">{isOpen ? "收起 ▲" : "展开 ▼"}</span>
                </div>
                <p className="mt-2 text-[15px] leading-relaxed">
                  <RichText text={g.headline} />
                </p>
              </button>

              {isOpen && (
                <div className="space-y-5 border-t border-border/20 px-5 pb-6 pt-5">
                  {g.bp && (
                    <div>
                      <p className="tag tag--accent mb-2">BP</p>
                      <p className="text-[15px] leading-[2]">
                        <RichText text={g.bp} />
                      </p>
                    </div>
                  )}
                  {g.flow && (
                    <div>
                      <p className="tag tag--accent mb-2">这局怎么走的</p>
                      <p className="text-[15px] leading-[2]">
                        <RichText text={g.flow} />
                      </p>
                    </div>
                  )}
                  {g.turning_point && (
                    <div>
                      <p className="tag tag--accent mb-2">转折点</p>
                      <p className="text-[15px] leading-[2]">
                        <RichText text={g.turning_point} />
                      </p>
                    </div>
                  )}
                  {/* 官方数据跟着这一局一起看，不必再翻到页面底部另找 */}
                  {stats && (
                    <div>
                      <p className="tag tag--accent mb-2">本局数据</p>
                      <GameStatsBoard stats={stats} />
                    </div>
                  )}
                  {g.quote?.text && (
                    <figure className="border-l-2 border-accent/40 py-1 pl-4">
                      <blockquote className="text-[15px] leading-relaxed text-muted">
                        「{g.quote.text}」
                      </blockquote>
                      <figcaption className="mt-1.5 text-xs text-faint">
                        原话
                        {bvid && page ? (
                          <a
                            href={biliUrl(bvid, tsToSeconds(g.quote.t) * 1000, page)}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="no ml-1 underline-offset-4 hover:underline"
                          >
                            [{g.quote.t}]
                          </a>
                        ) : (
                          <span className="no ml-1">[{g.quote.t}]</span>
                        )}
                      </figcaption>
                    </figure>
                  )}
                </div>
              )}
            </div>
          );
        })}
      </div>
    </section>
  );
}
