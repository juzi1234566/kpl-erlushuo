import type { FeaturedReview as FR, GameStats } from "@/lib/insights";
import GameReviews from "./GameReviews";
import { biliUrl } from "@/lib/insights";
import RichText from "./RichText";

function tsToSeconds(t: string): number {
  const m = t.match(/^(\d{1,2}):(\d{2})$/);
  return m ? Number(m[1]) * 60 + Number(m[2]) : 0;
}

/** 时间戳直接跳回主笔原视频对应位置——这是给主笔导流，也是观点可溯源的凭据 */
function TsLink({ bvid, page, t }: { bvid?: string | null; page?: number | null; t?: string }) {
  if (!t) return null;
  if (!bvid) return <span className="no ml-1 text-xs">[{t}]</span>;
  return (
    <a
      href={biliUrl(bvid, tsToSeconds(t) * 1000, page ?? null)}
      target="_blank"
      rel="noopener noreferrer"
      className="no ml-1 text-xs underline-offset-4 hover:underline"
    >
      [{t}]
    </a>
  );
}

export default function FeaturedReview({
  review,
  gameStats = {},
}: {
  review: FR;
  gameStats?: Record<number, GameStats>;
}) {
  const { payload: p, cross, caster, bvid, page_start: page } = review;
  const preds = p.prediction_check || [];
  const hit = preds.filter((x) => x.verdict === "应验").length;

  return (
    <article className="space-y-8">
      {/* 署名 + 核心判断 */}
      <header className="plate px-6 py-8 md:px-10 md:py-10">
        <div className="mb-5 flex flex-wrap items-center gap-3">
          <span className="tag tag--accent">本场赛评</span>
          <span className="text-[15px]">
            以 <span className="text-lg font-semibold tracking-wide">{caster}</span> 的视角
          </span>
          {bvid && (
            <a
              href={biliUrl(bvid, undefined, page ?? null)}
              target="_blank"
              rel="noopener noreferrer"
              className="tag tag--accent transition-colors duration-500 hover:text-foreground"
            >
              看他的原直播 →
            </a>
          )}
        </div>

        {p.verdict && (
          <p className="text-xl font-semibold leading-relaxed md:text-2xl">
            <RichText text={p.verdict} />
          </p>
        )}
        {p.lede && (
          <p className="mt-5 text-[15px] leading-[2] text-muted">
            <RichText text={p.lede} />
          </p>
        )}
      </header>

      {/* 正文 */}
      {(p.sections || []).map((s, i) => (
        <section key={i} className="plate px-6 py-7 md:px-10 md:py-8">
          <h3 className="mb-4 text-lg tracking-wide">{s.title}</h3>
          <p className="text-[15px] leading-[2.05]">
            <RichText text={s.text} />
          </p>
          {/* 原话独立成块，不挤进正文——嵌在句子里会把叙述切碎，读着出戏 */}
          {s.quote?.text && (
            <figure className="mt-5 border-l-2 border-accent/40 py-1 pl-4">
              <blockquote className="text-[15px] leading-relaxed text-muted">
                「{s.quote.text}」
              </blockquote>
              <figcaption className="mt-1.5 text-xs text-faint">
                原话
                <TsLink bvid={bvid} page={page} t={s.quote.t} />
              </figcaption>
            </figure>
          )}
        </section>
      ))}

      {/* 复盘：失利方的问题（分析立场，不做审判） */}
      {p.review && (
        <section className="plate px-6 py-7 md:px-10 md:py-8">
          <h3 className="mb-4 text-lg tracking-wide">复盘：问题出在哪</h3>
          <p className="text-[15px] leading-[2.05]">
            <RichText text={p.review} />
          </p>
        </section>
      )}

      {/* 逐局复盘：细节在这里，默认收起 */}
      {(p.games || []).length > 0 && (
        <GameReviews
          games={p.games!}
          bvid={bvid}
          pageStart={page}
          gameStats={gameStats}
        />
      )}

      {/* 预测对账：敢下判断的人才有这一栏 */}
      {preds.length > 0 && (
        <section className="plate px-6 py-7 md:px-10 md:py-8">
          <div className="mb-5 flex flex-wrap items-center gap-3">
            <h3 className="text-lg tracking-wide">赛前赛中预测，对账</h3>
            <span className="tag">
              {hit}/{preds.length} 应验
            </span>
          </div>
          <div className="space-y-4">
            {preds.map((x, i) => (
              <div key={i} className="flex flex-wrap items-start gap-3">
                <span
                  className={x.verdict === "应验" ? "tag tag--accent shrink-0" : "seal-ai shrink-0"}
                >
                  {x.verdict === "应验" ? "应验" : "打脸"}
                </span>
                <div className="flex-1 text-sm leading-relaxed">
                  <span className="text-muted">
                    「{x.said}」
                    <TsLink bvid={bvid} page={page} t={x.t} />
                  </span>
                  {x.note && <span className="ml-2 text-xs text-faint">{x.note}</span>}
                </div>
              </div>
            ))}
          </div>
        </section>
      )}

      {/* 原声 */}
      {(p.quotes || []).length > 0 && (
        <section className="plate px-6 py-7 md:px-10 md:py-8">
          <h3 className="mb-4 text-lg tracking-wide">原声</h3>
          <div className="space-y-3">
            {(p.quotes || []).map((q, i) => (
              <p
                key={i}
                className="border-l-2 border-accent/30 pl-4 text-[15px] leading-relaxed text-muted"
              >
                「{q.text}」
                <TsLink bvid={bvid} page={page} t={q.t} />
              </p>
            ))}
          </div>
        </section>
      )}

      {/* 结语 */}
      {p.takeaway && (
        <section className="plate px-6 py-7 md:px-10 md:py-8">
          <h3 className="mb-4 text-lg tracking-wide">记住这些</h3>
          <p className="text-[15px] leading-[2]">
            <RichText text={p.takeaway} />
          </p>
        </section>
      )}

      {/* 交叉验证：主笔的判断不是孤证 */}
      {((cross?.supports || []).length > 0 || (cross?.counters || []).length > 0) && (
        <section className="plate px-6 py-7 md:px-10 md:py-8">
          <h3 className="mb-2 text-lg tracking-wide">其他解说怎么看</h3>
          <p className="mb-5 text-xs text-faint">同场其他二路解说的独立结论，用于印证或对照</p>
          {(cross?.supports || []).length > 0 && (
            <div className="mb-5">
              <p className="tag tag--accent mb-3">观点一致</p>
              <div className="space-y-2.5">
                {cross!.supports!.map((s, i) => (
                  <p key={i} className="text-sm leading-relaxed">
                    <span className="font-medium">{s.caster}</span>
                    <span className="ml-2 text-muted">{s.point}</span>
                  </p>
                ))}
              </div>
            </div>
          )}
          {(cross?.counters || []).length > 0 && (
            <div>
              <p className="tag text-seal mb-3">看法不同</p>
              <div className="space-y-2.5">
                {cross!.counters!.map((s, i) => (
                  <p key={i} className="text-sm leading-relaxed">
                    <span className="font-medium">{s.caster}</span>
                    <span className="ml-2 text-muted">{s.point}</span>
                  </p>
                ))}
              </div>
            </div>
          )}
        </section>
      )}
    </article>
  );
}
