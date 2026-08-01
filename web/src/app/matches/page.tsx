import Link from "next/link";
import { getSupabase } from "@/lib/supabase";

type Row = {
  id: string;
  team1_id: string | null;
  team2_id: string | null;
  score1: number | null;
  score2: number | null;
  status: number | null;
  start_time: string | null;
  stage_desc: string | null;
};

export const dynamic = "force-dynamic";

const ALL_KEY = "all";

async function loadMatches(): Promise<Row[] | null> {
  const sb = getSupabase();
  if (!sb) return null;
  try {
    const { data } = await sb
      .from("matches")
      .select("id,team1_id,team2_id,score1,score2,status,start_time,stage_desc")
      .order("start_time", { ascending: true })
      .limit(500);
    return data || [];
  } catch {
    return null;
  }
}

async function loadTeamNames(rows: Row[]): Promise<Record<string, string>> {
  const sb = getSupabase();
  const names: Record<string, string> = {};
  const ids = [...new Set(rows.flatMap((r) => [r.team1_id, r.team2_id]).filter(Boolean))] as string[];
  if (!sb || !ids.length) return names;
  try {
    const { data } = await sb.from("teams").select("id,name").in("id", ids);
    for (const t of data || []) names[t.id] = t.name;
  } catch {
    /* ignore */
  }
  return names;
}

/** 已完赛场次各自出了哪些主播的观点（game_no=0 是整场层，approved 才算数） */
async function loadCasters(matchIds: string[]): Promise<Record<string, string[]>> {
  const byMatch: Record<string, string[]> = {};
  const sb = getSupabase();
  if (!sb || !matchIds.length) return byMatch;
  try {
    const { data: rows } = await sb
      .from("commentary_insights")
      .select("match_id,vod_id")
      .eq("status", "approved")
      .eq("game_no", 0)
      .in("match_id", matchIds);
    if (!rows?.length) return byMatch;
    const vodIds = [...new Set(rows.map((r) => r.vod_id))];
    const { data: vodRows } = await sb
      .from("vod_sources")
      .select("id,caster_name,up_name")
      .in("id", vodIds);
    const casterOf: Record<string, string> = {};
    for (const v of vodRows || []) casterOf[v.id] = v.caster_name || v.up_name || "解说";
    const seen: Record<string, Set<string>> = {};
    for (const r of rows) {
      const set = (seen[r.match_id] ||= new Set());
      set.add(casterOf[r.vod_id] || "解说");
    }
    for (const [mid, set] of Object.entries(seen)) byMatch[mid] = [...set];
  } catch {
    /* ignore */
  }
  return byMatch;
}

/** 每场的一句话看点——列表里只写「观点整理中」没人想点，
 *  用综合评已经生成好的 headline 当钩子（「AG让二追三，史诗级翻盘」）。 */
async function loadHeadlines(matchIds: string[]): Promise<Record<string, string>> {
  const out: Record<string, string> = {};
  const sb = getSupabase();
  if (!sb || !matchIds.length) return out;
  try {
    const { data } = await sb
      .from("match_aggregates")
      .select("match_id,payload")
      .in("match_id", matchIds);
    for (const r of data || []) {
      const h = (r.payload as { headline?: string } | null)?.headline;
      if (h) out[r.match_id] = h;
    }
  } catch {
    /* ignore */
  }
  return out;
}

/** 没有解说观点时，用官方比分给一句客观看点，总好过一片空白 */
function scoreHook(score1: number | null, score2: number | null): string | null {
  if (score1 == null || score2 == null) return null;
  const hi = Math.max(score1, score2);
  const lo = Math.min(score1, score2);
  const games = hi + lo;
  if (lo === 0) return `${hi}:0 零封`;
  if (hi - lo === 1 && games >= 5) return `${hi}:${lo} 决胜局鏖战`;
  if (lo >= 2 && hi - lo === 1) return `${hi}:${lo} 五五开的一场`;
  return `${hi}:${lo}`;
}

/** 已完赛但还没解说观点的场次里，哪些已经有官方战绩可看 */
async function loadStatsFlags(matchIds: string[]): Promise<Set<string>> {
  const sb = getSupabase();
  if (!sb || !matchIds.length) return new Set();
  try {
    const { data } = await sb
      .from("match_game_stats")
      .select("match_id")
      .in("match_id", matchIds);
    return new Set((data || []).map((r) => r.match_id));
  } catch {
    return new Set();
  }
}

/** 默认展示"当前轮次"：轮次按时间先后排列，取最后一个已经开打（有完赛场次）的轮次 */
function pickDefaultRound(rounds: string[], byRound: Record<string, Row[]>): string {
  let picked = rounds[0] ?? "";
  for (const r of rounds) {
    if ((byRound[r] || []).some((m) => m.status === 2)) picked = r;
  }
  return picked;
}

export default async function MatchesPage({
  searchParams,
}: {
  searchParams: Promise<{ round?: string }>;
}) {
  const { round: roundParam } = await searchParams;
  const rows = await loadMatches();
  const teamNames = rows?.length ? await loadTeamNames(rows) : {};
  const finishedIds = (rows || []).filter((r) => r.status === 2).map((r) => r.id);
  const casters = finishedIds.length ? await loadCasters(finishedIds) : {};
  const noOpinionIds = finishedIds.filter((id) => !casters[id]?.length);
  const statsFlags = noOpinionIds.length ? await loadStatsFlags(noOpinionIds) : new Set<string>();
  const headlines = finishedIds.length ? await loadHeadlines(finishedIds) : {};

  const matchCount = rows?.length ?? 0;
  const finished = finishedIds.length;

  // 按轮次分组（stage_desc），保留赛程时间上的先后顺序
  const rounds: string[] = [];
  const byRound: Record<string, Row[]> = {};
  for (const m of rows || []) {
    const r = m.stage_desc || "赛程";
    if (!byRound[r]) {
      byRound[r] = [];
      rounds.push(r);
    }
    byRound[r].push(m);
  }

  const defaultRound = pickDefaultRound(rounds, byRound);
  const activeRound =
    roundParam === ALL_KEY || (roundParam && rounds.includes(roundParam)) ? roundParam! : defaultRound;
  const visibleRows = activeRound === ALL_KEY ? rows || [] : byRound[activeRound] || [];

  return (
    <div className="space-y-12">
      <header className="enter text-center">
        <p className="tag tag--accent mb-4">2026 夏季赛</p>
        <h1 className="text-3xl tracking-[0.15em]">赛程</h1>
        <p className="mt-4 text-xs text-faint">数据来自官方公开赛果</p>
      </header>

      {!rows || rows.length === 0 ? (
        <div className="plate enter-1 p-8 text-center">
          <p className="tag tag--accent mb-4">暂无赛程数据</p>
          <p className="text-[15px] leading-loose text-muted">
            数据管线尚未回填本地赛程，稍后再来看看。
          </p>
        </div>
      ) : (
        <>
          <div className="enter-1">
            <div className="hairline mb-9" />
            <div className="grid grid-cols-3 gap-8 text-center">
              <div>
                <div className="text-3xl tracking-widest">{matchCount}</div>
                <div className="tag mt-3">总场次</div>
              </div>
              <div>
                <div className="text-3xl tracking-widest">{finished}</div>
                <div className="tag mt-3">已完赛</div>
              </div>
              <div>
                <div className="text-3xl tracking-widest">{matchCount - finished}</div>
                <div className="tag mt-3">未开始</div>
              </div>
            </div>
            <div className="hairline mt-9" />
          </div>

          {rounds.length > 1 && (
            <div className="enter-1 flex flex-wrap justify-center gap-3">
              {rounds.map((r) => (
                <Link
                  key={r}
                  href={`/matches?round=${encodeURIComponent(r)}`}
                  className={`tag border px-4 py-2 transition-colors duration-500 hover:bg-[rgba(47,122,125,0.07)] ${
                    activeRound === r
                      ? "tag--accent border-[rgba(47,122,125,0.6)] bg-[rgba(47,122,125,0.13)]"
                      : "border-border/40"
                  }`}
                >
                  {r}
                </Link>
              ))}
              <Link
                href={`/matches?round=${ALL_KEY}`}
                className={`tag border px-4 py-2 transition-colors duration-500 hover:bg-[rgba(47,122,125,0.07)] ${
                  activeRound === ALL_KEY
                    ? "tag--accent border-[rgba(47,122,125,0.6)] bg-[rgba(47,122,125,0.13)]"
                    : "border-border/40"
                }`}
              >
                全部
              </Link>
            </div>
          )}

          <div className="plate enter-2">
            {visibleRows.map((m, i) => {
              const t1 = m.team1_id ? teamNames[m.team1_id] : undefined;
              const t2 = m.team2_id ? teamNames[m.team2_id] : undefined;
              const names = casters[m.id];
              const hasOpinions = m.status === 2 && !!names?.length;
              const hasStatsOnly = m.status === 2 && !hasOpinions && statsFlags.has(m.id);
              const clickable = m.status === 2;

              const hook = headlines[m.id] || (m.status === 2 ? scoreHook(m.score1, m.score2) : null);

              const row = (
                <>
                  <div className="flex flex-wrap items-center justify-between gap-x-5 gap-y-2">
                    <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1 sm:gap-5">
                      <span className="tag w-full shrink-0 sm:w-28">{m.start_time?.slice(5, 16)}</span>
                      <span className="tracking-wide sm:tracking-wider">
                        {t1 || "待定"}
                        <span className="no mx-2 text-xs sm:mx-3">对</span>
                        {t2 || "待定"}
                      </span>
                    </div>
                    <div className="flex items-baseline gap-5">
                      {m.status === 2 && (
                        <span className="tracking-[0.15em]">
                          {m.score1 ?? "-"} : {m.score2 ?? "-"}
                        </span>
                      )}
                      {hasOpinions ? (
                        <span className="tag tag--accent">
                          {names!.length} 位解说 · {names!.slice(0, 3).join("/")} →
                        </span>
                      ) : hasStatsOnly ? (
                        <span className="tag tag--accent">战绩已出 · 观点整理中 →</span>
                      ) : m.status === 2 ? (
                        <span className="tag text-faint">观点整理中 →</span>
                      ) : (
                        <span className="tag text-faint">未开始</span>
                      )}
                    </div>
                  </div>
                  {hook && (
                    <p className="mt-2 text-[13px] leading-relaxed text-muted sm:pl-[7.75rem]">
                      {hook}
                    </p>
                  )}
                </>
              );
              const cls = `block px-6 py-4 text-sm transition-colors duration-500 hover:bg-[rgba(47,122,125,0.07)] ${
                i > 0 ? "border-t border-border/30" : ""
              }`;
              return clickable ? (
                <Link key={m.id} href={`/matches/${m.id}`} className={cls}>
                  {row}
                </Link>
              ) : (
                <div key={m.id} className={cls}>
                  {row}
                </div>
              );
            })}
          </div>
        </>
      )}
    </div>
  );
}
