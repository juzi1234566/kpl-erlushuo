"use client";

import { useState } from "react";
import { track } from "@vercel/analytics";
import type { GameStats } from "@/lib/insights";
import GameStatsBoard from "./GameStatsBoard";

function mvpOf(stats: GameStats): { player: string; hero: string } | null {
  const p = stats.players.find((x) => x.mvp);
  return p ? { player: p.player, hero: p.hero } : null;
}

function winnerOf(stats: GameStats): string | null {
  for (const t of Object.values(stats.teams || {})) {
    if (t?.win) return t.name;
  }
  return null;
}

/** 官方战绩：一局一行，默认收起，点开才展开——避免五局数据一次摊开要翻半天 */
export default function GameStatsSection({
  gameStats,
}: {
  gameStats: Record<number, GameStats>;
}) {
  const games = Object.entries(gameStats)
    .map(([no, stats]) => ({ no: Number(no), stats }))
    .sort((a, b) => a.no - b.no);
  const [open, setOpen] = useState<number | null>(null);

  if (!games.length) return null;

  return (
    <div className="plate">
      {games.map(({ no, stats }, i) => {
        const isOpen = open === no;
        const mvp = mvpOf(stats);
        const winner = winnerOf(stats);
        const min = Math.floor(stats.duration_s / 60);
        const sec = stats.duration_s % 60;
        return (
          <div key={no} className={i > 0 ? "border-t border-border/30" : ""}>
            <button
              type="button"
              onClick={() => {
                setOpen(isOpen ? null : no);
                if (!isOpen) track("expand_stats", { game: no });
              }}
              className="flex w-full flex-wrap items-center justify-between gap-3 px-5 py-3.5 text-left transition-colors duration-300 hover:bg-[rgba(47,122,125,0.06)]"
            >
              <span className="flex flex-wrap items-baseline gap-4">
                <span className="no shrink-0">第{no}局</span>
                {winner && <span className="text-[15px] tracking-wide">{winner} 胜</span>}
                <span className="tag">
                  {min}:{String(sec).padStart(2, "0")}
                </span>
              </span>
              <span className="flex flex-wrap items-center gap-3">
                {mvp && (
                  <span className="text-sm">
                    <span className="tag tag--accent mr-2">MVP</span>
                    <span className="font-semibold">{mvp.player}</span>
                    <span className="ml-1.5 text-muted">{mvp.hero}</span>
                  </span>
                )}
                <span className="tag">{isOpen ? "收起 ▲" : "展开 ▼"}</span>
              </span>
            </button>
            {isOpen && (
              <div className="border-t border-border/20 px-4 pb-4 pt-4">
                <GameStatsBoard stats={stats} />
              </div>
            )}
          </div>
        );
      })}
    </div>
  );
}
