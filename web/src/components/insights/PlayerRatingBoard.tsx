import Link from "next/link";
import type { CasterOpinion, GameStats } from "@/lib/insights";
import { aggregatePlayerRatings } from "@/lib/insights";

function Bar({ avg }: { avg: number }) {
  const pct = Math.max(0, Math.min(100, (avg / 5) * 100));
  return (
    <span className="relative inline-block h-1.5 w-24 shrink-0 rounded-full bg-[rgba(38,74,74,0.14)] align-middle">
      <span
        className="absolute left-0 top-0 h-full rounded-full bg-accent"
        style={{ width: `${pct}%` }}
      />
    </span>
  );
}

/** 各家解说对本场选手的打分汇总——「10 位解说给他打了几分」是别处看不到的数据 */
export default function PlayerRatingBoard({
  opinions,
  gameStats = {},
}: {
  opinions: CasterOpinion[];
  gameStats?: Record<number, GameStats>;
}) {
  const rows = aggregatePlayerRatings(opinions, gameStats).filter((r) => r.scores.length >= 2);
  if (rows.length < 2) return null;

  const top = rows[0];
  const bottom = rows[rows.length - 1];

  return (
    <section className="plate p-6 md:p-8">
      <div className="mb-5 flex flex-wrap items-center gap-3">
        <p className="tag tag--accent">解说综合评分</p>
        <span className="tag">汇总 {opinions.length} 位解说的打分</span>
        <span className="seal-ai">AI 汇总</span>
      </div>

      <div className="mb-5 grid gap-3 sm:grid-cols-2">
        <div className="rounded border border-border/50 p-3.5">
          <p className="tag mb-1">本场最高</p>
          <p className="text-[15px]">
            <span className="text-lg font-semibold">{top.name}</span>
            <span className="ml-2 text-accent">{top.avg.toFixed(1)} 分</span>
            <span className="ml-2 text-xs text-faint">{top.good} 位给好评</span>
          </p>
        </div>
        <div className="rounded border border-border/50 p-3.5">
          <p className="tag mb-1">本场最低</p>
          <p className="text-[15px]">
            <span className="text-lg font-semibold">{bottom.name}</span>
            <span className="ml-2 text-seal">{bottom.avg.toFixed(1)} 分</span>
            <span className="ml-2 text-xs text-faint">{bottom.bad} 位给差评</span>
          </p>
        </div>
      </div>

      <div className="space-y-1">
        {rows.map((r, i) => (
          <div
            key={r.name}
            className={`flex flex-wrap items-center gap-x-4 gap-y-1.5 py-2 text-sm ${
              i > 0 ? "border-t border-border/25" : ""
            }`}
          >
            <Link
              href={`/players/${encodeURIComponent(r.name)}`}
              className="w-20 shrink-0 font-medium underline-offset-4 hover:underline"
            >
              {r.name}
            </Link>
            <span className="w-10 shrink-0 font-mono text-accent">{r.avg.toFixed(1)}</span>
            <Bar avg={r.avg} />
            <span className="tag shrink-0">{r.scores.length} 人打分</span>
            <span className="font-mono text-xs text-faint">{r.scores.join(" ")}</span>
            {r.spread >= 2 && <span className="tag text-seal">各家看法差得远</span>}
          </div>
        ))}
      </div>

      <p className="mt-4 text-xs leading-loose text-faint">
        评分由 AI 从各解说的原话中提取（1-5 分），均分仅供参考，点选手名可看他历场评价。
      </p>
    </section>
  );
}
