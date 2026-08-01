import type { Metadata } from "next";
import Link from "next/link";
import { notFound } from "next/navigation";
import { fetchMatchInsights } from "@/lib/insights";
import CasterOpinionsSection from "@/components/insights/CasterOpinionsSection";
import AiVerdict from "@/components/insights/AiVerdict";
import GameStatsSection from "@/components/insights/GameStatsSection";
import PlayerRatingBoard from "@/components/insights/PlayerRatingBoard";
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
    const { match, teams, opinions } = await fetchMatchInsights(id);
    if (!match) return { title: "比赛未找到 · KPL二路说" };
    const t1 = (match.team1_id && teams[match.team1_id]?.name) || "待定";
    const t2 = (match.team2_id && teams[match.team2_id]?.name) || "待定";
    const date = (match.start_time || "").slice(0, 10);
    const score = match.status === 2 ? `${match.score1 ?? "-"}:${match.score2 ?? "-"}` : "";
    const title = `${t1} ${score} ${t2}｜${opinions.length} 位二路解说怎么说 · KPL二路说`;
    const names = opinions
      .map((o) => o.vod.caster_name || o.vod.up_name)
      .filter(Boolean)
      .slice(0, 6)
      .join("、");
    const description = opinions.length
      ? `${date} KPL ${t1} vs ${t2} ${score}。汇总 ${opinions.length} 位二路解说（${names} 等）的观点：BP 点评、选手评分、关键团战复盘与原话引用，3 分钟看完全部说法。`
      : `${date} KPL ${t1} vs ${t2} ${score} 官方逐局战绩：阵容、KDA、经济与 MVP。二路解说观点整理中。`;
    return {
      title,
      description,
      openGraph: { title, description, type: "article" },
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
  const { match, teams, opinions, aggregate, gameStats } = await fetchMatchInsights(id);
  if (!match) notFound();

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

      {/* 官方战绩：不等解说观点，官方数据一有就先放出来 */}
      {Object.keys(gameStats).length > 0 && (
        <section className="enter-1">
          <div className="mb-6 text-center">
            <p className="tag tag--accent mb-3">官方战绩</p>
            <h2 className="text-2xl tracking-[0.15em]">逐局数据</h2>
            <p className="mt-3 text-xs text-faint">点开某一局看阵容、KDA 与经济</p>
          </div>
          <GameStatsSection gameStats={gameStats} />
        </section>
      )}

      {/* 二路观点 */}
      <section className="enter-2">
        <div className="mb-8 text-center">
          <p className="tag tag--accent mb-3">这场比赛，二路怎么说</p>
          <h2 className="text-2xl tracking-[0.15em]">解说观点</h2>
          <div className="mt-6 flex justify-center">
            <Ornament className="breathe" />
          </div>
        </div>

        {aggregate && (
          <div className="mb-6">
            <AiVerdict aggregate={aggregate} />
          </div>
        )}

        {opinions.length >= 2 && (
          <div className="mb-6">
            <PlayerRatingBoard opinions={opinions} gameStats={gameStats} />
          </div>
        )}

        {opinions.length === 0 ? (
          <div className="plate p-10 text-center">
            <p className="text-[15px] leading-loose text-muted">
              这场比赛的二路解说观点还没上架，AI 正在陆续分析各家二路视频。
              <br />
              {Object.keys(gameStats).length > 0
                ? "先看上面的官方战绩，观点跑完一个算一个，稍后回来看看。"
                : "稍后再来看看。"}
            </p>
          </div>
        ) : (
          <CasterOpinionsSection opinions={opinions} gameStats={gameStats} />
        )}

        <p className="mx-auto mt-8 max-w-xl text-center text-xs leading-loose text-faint">
          以上观点由 AI 自动提取自各 UP主 的公开解说视频，引用归属原作者，
          点击时间戳可跳转 B站 原视频对应位置。AI 转述可能有误，以原视频为准。
        </p>
      </section>
    </div>
  );
}
