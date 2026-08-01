import Link from "next/link";
import Ornament from "@/components/Ornament";
import { getSupabase } from "@/lib/supabase";
import { fetchMatchInsights } from "@/lib/insights";

export const dynamic = "force-dynamic";

const 卖点 = [
  { 题: "BP 点评", 文: "这手 BP 布置了什么思路，赛前预判有没有应验" },
  { 题: "选手评价", 文: "各家解说眼中谁是本场关键，表现如何、原话为证" },
  { 题: "赛后复盘", 文: "胜负手在哪一波，解说怎么看关键决策" },
  { 题: "金句时刻", 文: "解说的精彩原声，点时间戳直跳原视频" },
];

type FeaturedMatch = {
  id: string;
  team1: string;
  team2: string;
  score1: number | null;
  score2: number | null;
  casterCount: number;
  headline: string | null;
};

/** 首页大预览：找最近一场已经出观点的比赛 */
async function loadFeaturedMatch(): Promise<FeaturedMatch | null> {
  const sb = getSupabase();
  if (!sb) return null;
  try {
    const { data: finished } = await sb
      .from("matches")
      .select("id,start_time")
      .eq("status", 2)
      .order("start_time", { ascending: false })
      .limit(20);
    if (!finished?.length) return null;

    const ids = finished.map((m) => m.id);
    const { data: insightRows } = await sb
      .from("commentary_insights")
      .select("match_id")
      .eq("status", "approved")
      .eq("game_no", 0)
      .in("match_id", ids);
    const withOpinions = new Set((insightRows || []).map((r) => r.match_id));
    const matchId = finished.find((m) => withOpinions.has(m.id))?.id;
    if (!matchId) return null;

    const { match, teams, opinions, aggregate } = await fetchMatchInsights(matchId);
    if (!match) return null;
    return {
      id: match.id,
      team1: (match.team1_id && teams[match.team1_id]?.name) || "待定",
      team2: (match.team2_id && teams[match.team2_id]?.name) || "待定",
      score1: match.score1,
      score2: match.score2,
      casterCount: opinions.length,
      headline: aggregate?.headline || null,
    };
  } catch {
    return null;
  }
}

export default async function HomePage() {
  const featured = await loadFeaturedMatch();

  return (
    <div className="space-y-16">
      {/* ---------- 首屏标题 ---------- */}
      <section className="enter text-center">
        <p className="tag tag--accent mb-4">KPL 二路解说观点聚合</p>
        <h1 className="text-3xl leading-relaxed tracking-[0.1em] md:text-4xl">
          比赛打得怎么样，听二路怎么说
        </h1>
        <div className="mt-6 flex justify-center">
          <Ornament className="breathe" />
        </div>
      </section>

      {/* ---------- 最新一场：大预览，全站唯一主 CTA ---------- */}
      {featured ? (
        <Link
          href={`/matches/${featured.id}`}
          className="plate enter-1 block px-8 py-14 text-center transition-colors duration-500 md:px-16 md:py-20"
        >
          <p className="tag tag--accent mb-6">最新出炉 · {featured.casterCount} 位解说都说了什么</p>
          {/* 队名不能被拆行（「重庆狼队」断成「重庆狼/队」），
              手机窄屏放不下就整体缩小字号并收紧字距 */}
          <div className="flex items-center justify-center gap-3 sm:gap-6 md:gap-10">
            <span className="whitespace-nowrap text-lg tracking-normal sm:text-2xl sm:tracking-wider md:text-4xl">
              {featured.team1}
            </span>
            <span className="whitespace-nowrap text-2xl tracking-[0.1em] text-accent sm:text-3xl sm:tracking-[0.2em] md:text-5xl">
              {featured.score1 ?? "-"} : {featured.score2 ?? "-"}
            </span>
            <span className="whitespace-nowrap text-lg tracking-normal sm:text-2xl sm:tracking-wider md:text-4xl">
              {featured.team2}
            </span>
          </div>
          {featured.headline && (
            <p className="mx-auto mt-8 max-w-2xl text-[15px] leading-loose text-muted">
              {featured.headline}
            </p>
          )}
          <p className="btn-plate btn-plate--primary mt-10 inline-block">点击看二路怎么说 →</p>
        </Link>
      ) : (
        <div className="plate enter-1 px-8 py-14 text-center text-muted">
          二路解说观点整理中，敬请期待第一场赛评。
        </div>
      )}

      <div className="enter-2 text-center">
        <Link href="/matches" className="btn-plate">
          更多比赛 · 赛程与观点 →
        </Link>
      </div>

      {/* ---------- 能看到什么 ---------- */}
      <section className="enter-3">
        <div className="mb-8 text-center">
          <p className="tag tag--accent mb-3">你能看到什么</p>
          <h2 className="text-2xl tracking-[0.15em]">每场比赛四个板块</h2>
        </div>
        <div className="plate grid md:grid-cols-4">
          {卖点.map((s, i) => (
            <div
              key={s.题}
              className={`p-7 ${i < 3 ? "border-b border-border/40 md:border-b-0 md:border-r" : ""}`}
            >
              <p className="mb-3 text-base font-semibold tracking-wide">{s.题}</p>
              <p className="text-sm leading-loose text-muted">{s.文}</p>
            </div>
          ))}
        </div>
      </section>
    </div>
  );
}
