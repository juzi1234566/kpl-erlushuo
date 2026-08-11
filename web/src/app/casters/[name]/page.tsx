import type { Metadata } from "next";
import Link from "next/link";
import { fetchCasterReviews } from "@/lib/insights";
import Ornament from "@/components/Ornament";

export const dynamic = "force-dynamic";

export async function generateMetadata({
  params,
}: {
  params: Promise<{ name: string }>;
}): Promise<Metadata> {
  const { name: raw } = await params;
  const name = decodeURIComponent(raw);
  const reviews = await fetchCasterReviews(name);
  const title = `${name} 的二路赛评合集｜${reviews.length} 场 · KPL二路说`;
  const description = `把 ${name} 每场直播里的判断整理成文字复盘，共 ${reviews.length} 场：BP 思路、逐局转折、胜负手与预测对账，每条原话可跳回原视频。`;
  return { title, description, openGraph: { title, description, type: "profile" } };
}

function fmtDate(iso: string | null): string {
  const m = (iso || "").match(/^(\d{4})-(\d{2})-(\d{2})/);
  return m ? `${Number(m[2])}月${Number(m[3])}日` : "";
}

export default async function CasterPage({
  params,
}: {
  params: Promise<{ name: string }>;
}) {
  const { name: raw } = await params;
  const name = decodeURIComponent(raw);
  const reviews = await fetchCasterReviews(name);
  const totalGames = reviews.reduce((s, r) => s + r.games, 0);

  return (
    <div className="space-y-14">
      {/* 头部：这是谁的合集 */}
      <header className="enter text-center">
        <p className="tag tag--accent mb-4">二路解说赛评合集</p>
        <p className="mb-4"><span className="seal-ai">AI 整理</span></p>
        <h1 className="text-3xl tracking-[0.15em] md:text-4xl">{name}</h1>
        <p className="mx-auto mt-5 max-w-lg text-[15px] leading-loose text-muted">
          把每场直播里的判断整理成文字复盘，看不了直播的人也能读到
        </p>
        <div className="mt-6 flex justify-center">
          <Ornament className="breathe" />
        </div>
      </header>

      {reviews.length > 0 && (
        <div className="enter-1">
          <div className="hairline mb-9" />
          <div className="grid grid-cols-2 gap-8 text-center">
            <div>
              <div className="text-3xl tracking-widest">{reviews.length}</div>
              <div className="tag mt-3">场赛评</div>
            </div>
            <div>
              <div className="text-3xl tracking-widest">{totalGames}</div>
              <div className="tag mt-3">局复盘</div>
            </div>
          </div>
          <div className="hairline mt-9" />
        </div>
      )}

      {/* 立场声明：观点归属与撤下承诺，放在正文前面，一眼能看到 */}
      <section className="plate enter-1 px-6 py-7 md:px-10">
        <p className="tag tag--accent mb-4">关于这些内容</p>
        <div className="space-y-3 text-[15px] leading-[1.95] text-muted">
          <p>
            <span className="text-foreground">内容来源：</span>
            {name} 公开发布的二路解说视频。文字由 AI
            整理成文，观点与判断均属 {name} 本人，本站不做二次创作、不添加立场。
          </p>
          <p>
            <span className="text-foreground">可溯源：</span>
            每条引用都标了原话与时间点，点击可直接跳转回 B站 原视频的对应位置。
          </p>
          <p>
            <span className="text-foreground">非商业：</span>
            本站为粉丝自建，无会员、无广告、不接商单。
          </p>
          <p>
            <span className="text-seal">如本人不希望被整理：</span>
            发邮件至 3365132306@qq.com，我会在 24 小时内全部下线，不需要任何理由。
          </p>
        </div>
      </section>

      {/* 赛评列表 */}
      {reviews.length === 0 ? (
        <div className="plate p-10 text-center text-muted">
          还没有 {name} 的赛评。
        </div>
      ) : (
        <section className="enter-2">
          <h2 className="mb-5 text-lg tracking-wide">全部赛评</h2>
          <div className="plate">
            {reviews.map((r, i) => (
              <Link
                key={r.match_id}
                href={`/matches/${r.match_id}`}
                className={`block px-5 py-4 transition-colors duration-300 hover:bg-[rgba(47,122,125,0.06)] ${
                  i > 0 ? "border-t border-border/30" : ""
                }`}
              >
                <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
                  <span className="tag shrink-0">{fmtDate(r.start_time)}</span>
                  <span className="tracking-wide">
                    {r.team1}
                    <span className="no mx-2 text-xs">对</span>
                    {r.team2}
                  </span>
                  <span className="tracking-[0.15em]">
                    {r.score1 ?? "-"} : {r.score2 ?? "-"}
                  </span>
                  {r.games > 0 && <span className="tag ml-auto shrink-0">{r.games} 局复盘</span>}
                </div>
                {r.verdict && (
                  <p className="mt-2 text-[13px] leading-relaxed text-muted">{r.verdict}</p>
                )}
              </Link>
            ))}
          </div>
        </section>
      )}

      <div className="enter-3 text-center">
        <Link href="/matches" className="btn-plate">
          看全部比赛 →
        </Link>
      </div>
    </div>
  );
}
