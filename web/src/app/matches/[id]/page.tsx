import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { fetchMatchInsights, fetchFeaturedReview, fetchLocalFeatured } from "@/lib/insights";
import FeaturedReview from "@/components/insights/FeaturedReview";
import GameStatsSection from "@/components/insights/GameStatsSection";
import Ornament from "@/components/Ornament";

export const dynamic = "force-dynamic";

/** 每场比赛给一个独立标题——用户搜的是「XX vs XX 二路解说」「XX 表现」，
 *  全站共用一个标题的话，这上百场内容在搜索引擎里等于不存在。 */
export async function generateMetadata({
  params,
}: {
  params: Promise<{ id: string }>;
}): Promise<Metadata> {
  const { id } = await params;
  try {
    const { match, teams } = await fetchMatchInsights(id);
    if (!match) return { title: "比赛未找到 · KPL二路说" };
    const featured = (await fetchFeaturedReview(id)) || (await fetchLocalFeatured(id));
    const t1 = (match.team1_id && teams[match.team1_id]?.name) || "待定";
    const t2 = (match.team2_id && teams[match.team2_id]?.name) || "待定";
    const date = (match.start_time || "").slice(0, 10);
    const score = match.status === 2 ? `${match.score1 ?? "-"}:${match.score2 ?? "-"}` : "";
    const title = featured
      ? `${t1} ${score} ${t2}｜${featured.caster}的赛评 · KPL二路说`
      : `${t1} ${score} ${t2}｜逐局战绩 · KPL二路说`;
    const plain = (featured?.payload.verdict || "").replace(/\*\*/g, "");
    const description = featured
      ? `${date} KPL ${t1} vs ${t2} ${score}。${plain} —— AI 依据二路解说 ${featured.caster} 的公开直播整理：BP 思路、局势因果、胜负手与预测对账，附原话时间戳可跳转原视频。`
      : `${date} KPL ${t1} vs ${t2} ${score} 官方逐局战绩：阵容、KDA、经济与 MVP。`;
    return {
      title,
      description,
      openGraph: { title, description, type: "article" },
      twitter: { card: "summary", title, description },
    };
  } catch {
    return { title: "比赛详情 · KPL二路说" };
  }
}

function fmtTime(iso: string | null): string {
  // 库里的 start_time 数值本身就是北京时间（官方接口原样入库），
  // 只是带了 +00:00 后缀——直接按字面量取，不做时区换算
  if (!iso) return "时间待定";
  const m = iso.match(/^(\d{4})-(\d{2})-(\d{2})T(\d{2}):(\d{2})/);
  if (!m) return iso;
  return `${Number(m[2])}月${Number(m[3])}日 ${m[4]}:${m[5]}`;
}

export default async function MatchDetailPage({
  params,
}: {
  params: Promise<{ id: string }>;
}) {
  const { id } = await params;
  const { match, teams, gameStats } = await fetchMatchInsights(id);
  if (!match) notFound();
  const featured = (await fetchFeaturedReview(id)) || (await fetchLocalFeatured(id));

  const t1 = match.team1_id ? teams[match.team1_id] : null;
  const t2 = match.team2_id ? teams[match.team2_id] : null;
  const finished = match.status === 2;

  return (
    <div className="space-y-14">
      <Link
        href="/matches"
        className="tag enter inline-block transition-colors duration-500 hover:text-foreground"
      >
        ← 返回赛程
      </Link>

      {/* 比赛头部 */}
      <header className="plate enter-1 px-6 py-12 text-center md:px-12">
        <p className="tag tag--accent mb-6">
          {match.stage_desc || match.stage_name || "2026 夏季赛"} · {fmtTime(match.start_time)}
        </p>
        <div className="flex items-center justify-center gap-3 sm:gap-6 md:gap-10">
          <span className="whitespace-nowrap text-lg tracking-normal sm:text-2xl sm:tracking-wider md:text-3xl">
            {t1?.name || "待定"}
          </span>
          <span className="whitespace-nowrap text-2xl tracking-[0.1em] sm:text-3xl sm:tracking-[0.2em] md:text-4xl">
            {finished ? `${match.score1 ?? "-"} : ${match.score2 ?? "-"}` : "对阵"}
          </span>
          <span className="whitespace-nowrap text-lg tracking-normal sm:text-2xl sm:tracking-wider md:text-3xl">
            {t2?.name || "待定"}
          </span>
        </div>
        <p className="tag mt-6">{finished ? "已完赛" : "未开始"}</p>
      </header>

      {/* 主笔赛评——本页主角 */}
      <section className="enter-2">
        {featured ? (
          <>
            <FeaturedReview review={featured} gameStats={gameStats} />
            <p className="mx-auto mt-8 max-w-xl text-center text-xs leading-loose text-faint">
              本文由 AI 依据 {featured.caster} 的公开解说内容整理成文，观点归属原作者，
              点时间戳可跳转原视频对应位置。AI 转述可能有偏差，以原视频为准。
            </p>
          </>
        ) : (
          <div className="plate p-10 text-center">
            <div className="mb-6 flex justify-center">
              <Ornament className="breathe" />
            </div>
            <p className="text-[15px] leading-loose text-muted">
              这场比赛的赛评还在整理中。
              <br />
              {Object.keys(gameStats).length > 0
                ? "先看下面的官方逐局战绩，稍后回来看解说观点。"
                : "稍后再来看看。"}
            </p>
          </div>
        )}
      </section>

      {/* 没有赛评时才单独列战绩；有赛评的话战绩已并入逐局复盘，避免页面上出现两个「第N局」 */}
      {!featured && Object.keys(gameStats).length > 0 && (
        <section className="enter-3">
          <div className="mb-6 text-center">
            <p className="tag tag--accent mb-3">官方战绩</p>
            <h2 className="text-2xl tracking-[0.15em]">逐局数据</h2>
            <p className="mt-3 text-xs text-faint">点开某一局看阵容、KDA 与经济</p>
          </div>
          <GameStatsSection gameStats={gameStats} />
        </section>
      )}

    </div>
  );
}
