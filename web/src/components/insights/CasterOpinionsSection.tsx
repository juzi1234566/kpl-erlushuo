"use client";

import { useState } from "react";
import { track } from "@vercel/analytics";
import type { CasterOpinion, GameStats } from "@/lib/insights";
import UpOpinionCard from "./UpOpinionCard";

function casterName(o: CasterOpinion): string {
  return o.vod.caster_name || o.vod.up_name || "解说";
}

function overallSentiment(o: CasterOpinion): string | null {
  return o.series.find((r) => r.subject_type === "overall")?.sentiment || null;
}

/** 解说观点区：先选人再看观点，避免几十位解说的卡片全部堆出来要翻半天 */
export default function CasterOpinionsSection({
  opinions,
  gameStats,
}: {
  opinions: CasterOpinion[];
  gameStats: Record<number, GameStats>;
}) {
  const sorted = [...opinions].sort((a, b) => casterName(a).localeCompare(casterName(b), "zh"));
  const [active, setActive] = useState(0);

  if (sorted.length === 0) return null;
  const current = sorted[active];

  return (
    <div className="space-y-6">
      {sorted.length > 1 && (
        <div className="plate p-5">
          <p className="tag mb-3">{sorted.length} 位解说，点名字切换看谁的观点</p>
          <div className="flex flex-wrap gap-2">
            {sorted.map((o, i) => {
              const isActive = i === active;
              const sentiment = overallSentiment(o);
              return (
                <button
                  key={o.vod.id}
                  type="button"
                  onClick={() => {
                    setActive(i);
                    // 换解说 = 用户真的在做「对比多家观点」，这是本站的核心价值，
                    // 有多少人用这个功能，直接决定产品成不成立
                    track("switch_caster", { caster: casterName(o) });
                  }}
                  className={`tag border px-3.5 py-1.5 transition-colors duration-300 hover:bg-[rgba(47,122,125,0.07)] ${
                    isActive
                      ? "tag--accent border-[rgba(47,122,125,0.6)] bg-[rgba(47,122,125,0.13)]"
                      : sentiment === "差评"
                        ? "border-seal/40 text-seal"
                        : "border-border/40"
                  }`}
                >
                  {casterName(o)}
                </button>
              );
            })}
          </div>
        </div>
      )}
      <UpOpinionCard key={current.vod.id} opinion={current} gameStats={gameStats} />
    </div>
  );
}
