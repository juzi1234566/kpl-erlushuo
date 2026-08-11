import Link from "next/link";
import Ornament from "@/components/Ornament";
import { getSupabase } from "@/lib/supabase";

export const dynamic = "force-dynamic";

const 卖点 = [
  { 题: "BP 讲思路", 文: "教练想解决什么问题、赌的是什么，赌对了没有" },
  { 题: "局势讲因果", 文: "优势怎么建立、怎么丢的，转折为什么发生" },
  { 题: "敢下判断", 文: "胜负手在哪、责任在谁，不和稀泥" },
  { 题: "预测对账", 文: "他赛前赛中说过的话，应验还是打脸，一条条对" },
];

type FeaturedMatch = {
  id: string;
  team1: string;
  team2: string;
  score1: number | null;
  score2: number | null;
  caster: string;
  verdict: string | null;
};

/** 首页大预览：最近一场已经出主笔赛评的比赛 */
async function loadFeaturedMatch(): Promise<FeaturedMatch | null> {
  const sb = getSupabase();
  if (!sb) return null;
  try {
    const { data: finished } = await sb
      .from("matches")
      .select("id,start_time,team1_id,team2_id,score1,score2")
      .eq("status", 2)
      .order("start_time", { ascending: false })
      .limit(20);
    if (!finished?.length) return null;

    const ids = finished.map((m) => m.id);
    const { data: reviews } = await sb
      .from("featured_reviews")
      .select("match_id,caster,payload")
      .eq("status", "approved")
      .in("match_id", ids);
    if (!reviews?.length) return null;
    const byId = new Map(reviews.map((r) => [r.match_id, r]));
    const match = finished.find((m) => byId.has(m.id));
    if (!match) return null;
    const r = byId.get(match.id)!;

    const teamIds = [match.team1_id, match.team2_id].filter(Boolean) as string[];
    const { data: teamRows } = await sb.from("teams").select("id,name").in("id", teamIds);
    const names: Record<string, string> = {};
    for (const t of teamRows || []) names[t.id] = t.name;

    const verdict = (r.payload as { verdict?: string } | null)?.verdict || "";
    return {
      id: match.id,
      team1: (match.team1_id && names[match.team1_id]) || "待定",
      team2: (match.team2_id && names[match.team2_id]) || "待定",
      score1: match.score1,
      score2: match.score2,
      caster: r.caster,
      verdict: verdict.replace(/\*\*/g, "") || null,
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
        <p className="tag tag--accent mb-4">KPL 二路解说赛评</p>
        <h1 className="text-3xl leading-relaxed tracking-[0.1em] md:text-4xl">
          每场比赛，一篇敢下判断的复盘
        </h1>
        <p className="mx-auto mt-5 max-w-lg text-sm leading-loose text-muted">
          把二路解说直播里的判断，整理成一篇能读的赛评
        </p>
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
          <p className="tag tag--accent mb-6">
            最新赛评 · 以「{featured.caster}」的视角
            <span className="seal-ai ml-3">AI 整理</span>
          </p>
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
          {featured.verdict && (
            <p className="mx-auto mt-8 max-w-2xl text-[15px] leading-[1.9] text-muted md:text-base">
              {featured.verdict}
            </p>
          )}
          <p className="btn-plate btn-plate--primary mt-10 inline-block">读这场赛评 →</p>
        </Link>
      ) : (
        <div className="plate enter-1 px-8 py-14 text-center text-muted">
          赛评整理中，敬请期待。
        </div>
      )}

      <div className="enter-2 text-center">
        <Link href="/matches" className="btn-plate">
          更多比赛 →
        </Link>
      </div>

      {/* ---------- 能看到什么 ---------- */}
      <section className="enter-3">
        <div className="mb-8 text-center">
          <p className="tag tag--accent mb-3">这里的赛评有什么不一样</p>
          <h2 className="text-2xl tracking-[0.15em]">说得准，敢下判断</h2>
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
