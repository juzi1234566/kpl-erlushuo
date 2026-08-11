import { getSupabase } from "./supabase";

// 纯工具函数放在 lib/bili.ts（客户端组件也要用，不能碰 fs）
export { biliUrl, fmtTimestamp, tsToSeconds } from "./bili";

export type DbMatch = {
  id: string;
  team1_id: string | null;
  team2_id: string | null;
  score1: number | null;
  score2: number | null;
  bo: number | null;
  status: number | null;
  start_time: string | null;
  stage_name: string | null;
  stage_desc: string | null;
};

export type DbTeam = {
  id: string;
  name: string;
  abbreviation: string | null;
};

export type DbVodSource = {
  id: string;
  bvid: string;
  title: string | null;
  up_name: string | null;
  caster_name: string | null;
  page_start: number | null;
  pubdate: string | null;
  duration_s: number | null;
};

export type InsightQuote = {
  text: string;
  start_ms: number;
  verdict?: string;
  note?: string;
  context?: string;
};

export type InsightExtra = {
  headline?: string;
  verdict?: string;
  points?: string[];
  predictions?: InsightQuote[];
  turning_points?: { desc: string; quote?: InsightQuote | null }[];
  highlight?: string;
  lowlight?: string;
  main?: { name: string; reason: string }[];
  games_brief?: { game_no: number; one_line: string }[];
  page?: number;
};

export type DbCommentaryInsight = {
  id: string;
  vod_id: string;
  match_id: string;
  subject_type: "overall" | "team" | "player" | "bp" | "flow" | "blame" | "golden";
  subject_name: string;
  sentiment: "好评" | "差评" | "中立" | "复杂";
  rating: number | null;
  summary: string;
  quotes: InsightQuote[] | null;
  extra: InsightExtra | null;
  game_no?: number;
};

/** 一位解说对一场比赛的完整观点：系列赛总评 + 分局详情 */
export type CasterOpinion = {
  vod: DbVodSource;
  series: DbCommentaryInsight[]; // 整场层（overall/team/player/blame，含 games_brief）
  games: { game_no: number; page: number; rows: DbCommentaryInsight[] }[];
};

export type AggregateEntry = {
  name: string;
  text: string;
  consensus: string;
};

/** 跨解说 AI 综合评（deepseek-reasoner 生成） */
export type MatchAggregate = {
  headline: string;
  bp_read?: string;
  pace?: string;
  overall: string;
  teams: AggregateEntry[];
  players: AggregateEntry[];
  controversy?: string;
  caster_count: number;
};

export type StatsPlayer = {
  camp: number;
  team: string;
  player: string;
  hero: string;
  hero_icon: string;
  k: number;
  d: number;
  a: number;
  gold: number;
  hurt_rate: number;
  be_hurt_rate: number;
  participation: number;
  mvp: boolean;
  lose_mvp: boolean;
};

/** 每局官方战绩 */
export type GameStats = {
  game_no: number;
  duration_s: number;
  win_camp: number;
  teams: Record<string, { team_id: string; name: string; kills: number; win: boolean }>;
  bans: { camp: number; hero: string; icon: string }[];
  picks: { camp: number; hero: string; icon: string }[];
  players: StatsPlayer[];
};

// ---------- 主笔赛评（新主角）----------

export type FeaturedSection = { title: string; text: string; quote?: FeaturedQuote };
export type FeaturedPrediction = {
  t: string;
  said: string;
  verdict: string;
  note?: string;
  game_no?: number;
  page?: number;
};
export type FeaturedQuote = { t: string; text: string; game_no?: number; page?: number };

export type FeaturedGame = {
  game_no: number;
  page?: number;
  headline: string;
  bp?: string;
  flow?: string;
  turning_point?: string;
  quote?: FeaturedQuote;
};

export type FeaturedPayload = {
  /** 主笔各局在合集中的真实分P；不连续时不能只靠 page_start 推算。 */
  pages?: number[];
  verdict?: string;
  lede?: string;
  sections?: FeaturedSection[];
  /** 复盘：失利方的问题出在哪（原「分锅」，改为分析立场） */
  review?: string;
  games?: FeaturedGame[];
  prediction_check?: FeaturedPrediction[];
  quotes?: FeaturedQuote[];
  takeaway?: string;
};

export type FeaturedCross = {
  supports?: { caster: string; point: string }[];
  counters?: { caster: string; point: string }[];
};

export type FeaturedReview = {
  match_id: string;
  caster: string;
  bvid: string | null;
  page_start: number | null;
  payload: FeaturedPayload;
  cross: FeaturedCross | null;
};

/** 一场比赛的主笔赛评（前台主角）。没有则返回 null，页面退回旧的多解说视图 */
export async function fetchFeaturedReview(matchId: string): Promise<FeaturedReview | null> {
  const sb = getSupabase();
  if (!sb) return null;
  try {
    const { data } = await sb
      .from("featured_reviews")
      .select("match_id,caster,bvid,page_start,payload,cross_refs")
      .eq("match_id", matchId)
      .eq("status", "approved")
      .maybeSingle();
    if (!data?.payload) return null;
    return {
      match_id: data.match_id,
      caster: data.caster,
      bvid: data.bvid ?? null,
      page_start: data.page_start ?? null,
      payload: data.payload as FeaturedPayload,
      cross: (data.cross_refs as FeaturedCross) ?? null,
    };
  } catch {
    return null;
  }
}

export type CasterReviewItem = {
  match_id: string;
  verdict: string;
  start_time: string | null;
  team1: string;
  team2: string;
  score1: number | null;
  score2: number | null;
  games: number;
};

/** 某位主笔的全部赛评（作品集页用） */
export async function fetchCasterReviews(caster: string): Promise<CasterReviewItem[]> {
  const sb = getSupabase();
  if (!sb) return [];
  try {
    const { data: rows } = await sb
      .from("featured_reviews")
      .select("match_id,payload")
      .eq("caster", caster)
      .eq("status", "approved")
      .limit(500);
    if (!rows?.length) return [];

    const ids = rows.map((r) => r.match_id);
    const { data: matches } = await sb
      .from("matches")
      .select("id,start_time,team1_id,team2_id,score1,score2")
      .in("id", ids);
    const teamIds = [
      ...new Set((matches || []).flatMap((m) => [m.team1_id, m.team2_id]).filter(Boolean)),
    ] as string[];
    const { data: teamRows } = await sb.from("teams").select("id,name").in("id", teamIds);
    const names: Record<string, string> = {};
    for (const t of teamRows || []) names[t.id] = t.name;
    const matchOf = new Map((matches || []).map((m) => [m.id, m]));

    return rows
      .map((r) => {
        const m = matchOf.get(r.match_id);
        const p = (r.payload || {}) as FeaturedPayload;
        return {
          match_id: r.match_id,
          verdict: (p.verdict || "").replace(/\*\*/g, ""),
          start_time: m?.start_time ?? null,
          team1: (m?.team1_id && names[m.team1_id]) || "待定",
          team2: (m?.team2_id && names[m.team2_id]) || "待定",
          score1: m?.score1 ?? null,
          score2: m?.score2 ?? null,
          games: (p.games || []).length,
        };
      })
      .sort((a, b) => (b.start_time || "").localeCompare(a.start_time || ""));
  } catch {
    return [];
  }
}

/** 本地产出兜底（表还没建 / 还没上云时也能预览） */
export async function fetchLocalFeatured(matchId: string): Promise<FeaturedReview | null> {
  try {
    const { readFile } = await import("fs/promises");
    const path = await import("path");
    const p = path.join(process.cwd(), "..", "pipeline", "data", "featured", `${matchId}.json`);
    const d = JSON.parse(await readFile(p, "utf-8"));
    if (!d?.review) return null;
    return {
      match_id: String(d.match_id),
      caster: d.caster,
      bvid: d.bvid ?? null,
      page_start: Array.isArray(d.pages) ? d.pages[0] : null,
      // 本地是 review / games 分开存的，云端上传时已合并——这里保持一致
      payload: { ...d.review, games: d.games ?? [], pages: d.pages ?? [] },
      cross: d.cross ?? null,
    };
  } catch {
    return null;
  }
}

export type MatchInsights = {
  match: DbMatch | null;
  teams: Record<string, DbTeam>;
  opinions: CasterOpinion[];
  aggregate: MatchAggregate | null;
  gameStats: Record<number, GameStats>;
};

// ---------- JSON → 行 的映射 ----------

type RawSection = {
  sentiment?: string;
  rating?: number;
  summary?: string;
  headline?: string;
  verdict?: string;
  points?: string[];
  quotes?: InsightQuote[];
} | null;

function makeRow(
  vodId: string,
  matchId: string,
  subject_type: DbCommentaryInsight["subject_type"],
  subject_name: string,
  item: RawSection,
  extra: InsightExtra = {},
  idSuffix = "",
): DbCommentaryInsight | null {
  if (!item) return null;
  const summary =
    item.headline || item.verdict || item.summary || (item.points || [])[0] || "";
  if (!summary && !(item.quotes || []).length) return null;
  return {
    id: `${vodId}-${subject_type}-${subject_name}${idSuffix}`,
    vod_id: vodId,
    match_id: matchId,
    subject_type,
    subject_name,
    sentiment: (item.sentiment as DbCommentaryInsight["sentiment"]) || "中立",
    rating: item.rating ?? null,
    summary,
    quotes: item.quotes || [],
    extra,
  };
}

/* eslint-disable @typescript-eslint/no-explicit-any */
function sectionRows(vodId: string, matchId: string, d: any, idSuffix = ""): DbCommentaryInsight[] {
  const rows: DbCommentaryInsight[] = [];
  const push = (r: DbCommentaryInsight | null) => r && rows.push(r);
  if (d.bp)
    push(
      makeRow(vodId, matchId, "bp", "BP与阵容", d.bp, {
        headline: d.bp.headline,
        points: d.bp.points || [],
        predictions: d.bp.predictions || [],
      }, idSuffix),
    );
  if (d.flow) {
    const flowSummary = [
      d.flow.early && `【前期】${d.flow.early}`,
      d.flow.mid && `【中期】${d.flow.mid}`,
      d.flow.late && `【后期】${d.flow.late}`,
    ]
      .filter(Boolean)
      .join("\n");
    push(
      makeRow(vodId, matchId, "flow", "局势走向", { ...d.flow, summary: flowSummary }, {
        turning_points: d.flow.turning_points || [],
      }, idSuffix),
    );
  }
  if (d.overall)
    push(
      makeRow(vodId, matchId, "overall", "整场比赛", d.overall, {
        headline: d.overall.headline,
        points: d.overall.points || [],
        games_brief: d.games_brief || [],
      }, idSuffix),
    );
  for (const t of d.teams || [])
    push(
      makeRow(vodId, matchId, "team", t.name, t, {
        verdict: t.verdict,
        points: t.points || [],
      }, idSuffix),
    );
  for (const p of d.players || [])
    push(
      makeRow(vodId, matchId, "player", p.name, p, {
        verdict: p.verdict,
        points: p.points || [],
        highlight: p.highlight,
        lowlight: p.lowlight,
      }, idSuffix),
    );
  if (d.blame)
    push(
      makeRow(vodId, matchId, "blame", "赛后分锅", { ...d.blame, summary: d.blame.headline }, {
        headline: d.blame.headline,
        main: d.blame.main || [],
      }, idSuffix),
    );
  if (d.golden_quotes?.length)
    push(
      makeRow(vodId, matchId, "golden", "金句时刻", {
        summary: "金句",
        sentiment: "中立",
        quotes: d.golden_quotes,
      }, {}, idSuffix),
    );
  return rows;
}

/** 本地 JSON（pipeline/data/insights）→ CasterOpinion；兼容旧单局格式 */
async function fetchLocalOpinions(matchId: string): Promise<CasterOpinion[]> {
  try {
    const { readdir, readFile } = await import("fs/promises");
    const path = await import("path");
    const dir = path.join(process.cwd(), "..", "pipeline", "data", "insights");
    const files = (await readdir(dir)).filter((f) => f.endsWith(".json") && !f.startsWith("_") && !f.endsWith(".orig.json"));
    const byCaster: Record<string, { opinion: CasterOpinion; gameCount: number }> = {};

    for (const f of files) {
      const d = JSON.parse(await readFile(path.join(dir, f), "utf-8"));
      if (String(d.match_id) !== String(matchId)) continue;
      const vodId = `local-${f}`;
      const vod: DbVodSource = {
        id: vodId,
        bvid: d.bvid,
        title: `${d.caster} 二路解说`,
        up_name: d.caster,
        caster_name: d.caster,
        page_start: Array.isArray(d.pages) ? d.pages[0] : 1,
        pubdate: null,
        duration_s: null,
      };

      let opinion: CasterOpinion;
      let gameCount: number;
      if (Array.isArray(d.games)) {
        // 新格式：分局 + 系列赛汇总
        const series = d.series
          ? sectionRows(vodId, String(matchId), {
              ...d.series,
              games_brief: d.series.games_brief,
            })
          : [];
        const games = d.games.map((g: any) => ({
          game_no: g.game_no,
          page: g.page,
          rows: sectionRows(vodId, String(matchId), g, `-g${g.game_no}`),
        }));
        opinion = { vod, series, games };
        gameCount = d.games.length;
      } else {
        // 旧格式：单局当整场——顶层内容既当 series 也当第 1 局
        const rows = sectionRows(vodId, String(matchId), d);
        opinion = {
          vod,
          series: rows.filter((r) =>
            ["overall", "team", "player", "blame"].includes(r.subject_type),
          ),
          games: [{ game_no: 1, page: vod.page_start || 1, rows }],
        };
        gameCount = 1;
      }

      const prev = byCaster[d.caster];
      if (!prev || gameCount > prev.gameCount) {
        byCaster[d.caster] = { opinion, gameCount };
      }
    }
    return Object.values(byCaster).map((x) => x.opinion);
  } catch {
    return [];
  }
}
async function fetchGameStats(
  sb: ReturnType<typeof getSupabase>,
  matchId: string,
): Promise<Record<number, GameStats>> {
  const out: Record<number, GameStats> = {};
  // 云端优先
  if (sb) {
    try {
      const { data } = await sb
        .from("match_game_stats")
        .select("game_no,payload")
        .eq("match_id", matchId);
      for (const r of data || []) out[r.game_no] = r.payload as GameStats;
      if (Object.keys(out).length) return out;
    } catch {
      /* fall through */
    }
  }
  // 本地回退
  try {
    const { readFile } = await import("fs/promises");
    const path = await import("path");
    const p = path.join(process.cwd(), "..", "pipeline", "data", "insights", `_stats_${matchId}.json`);
    const d = JSON.parse(await readFile(p, "utf-8"));
    for (const g of d.games || []) out[g.game_no] = g as GameStats;
  } catch {
    /* 无战绩数据 */
  }
  return out;
}

async function fetchLocalAggregate(matchId: string): Promise<MatchAggregate | null> {
  try {
    const { readFile } = await import("fs/promises");
    const path = await import("path");
    const p = path.join(
      process.cwd(), "..", "pipeline", "data", "insights", `_match_${matchId}.json`,
    );
    const d = JSON.parse(await readFile(p, "utf-8"));
    return {
      headline: d.headline || "",
      bp_read: d.bp_read || "",
      pace: d.pace || "",
      overall: d.overall || "",
      teams: d.teams || [],
      players: d.players || [],
      controversy: d.controversy || "",
      caster_count: d.caster_count || 0,
    };
  } catch {
    return null;
  }
}

/* eslint-disable @typescript-eslint/no-explicit-any */
async function fetchCloudOpinions(sb: any, matchId: string): Promise<CasterOpinion[]> {
  try {
    const { data: rows, error } = await sb
      .from("commentary_insights")
      .select("id,vod_id,match_id,subject_type,subject_name,sentiment,rating,summary,quotes,extra,game_no")
      .eq("match_id", matchId)
      .eq("status", "approved");
    if (error || !rows?.length) return [];
    const vodIds = [...new Set(rows.map((r: any) => r.vod_id))];
    const { data: vodRows } = await sb
      .from("vod_sources")
      .select("id,bvid,title,up_name,caster_name,page_start,pubdate,duration_s")
      .in("id", vodIds);
    const vodMap: Record<string, DbVodSource> = {};
    for (const v of vodRows || []) vodMap[v.id] = v;

    const opinions: CasterOpinion[] = [];
    for (const vodId of vodIds) {
      const vod = vodMap[vodId as string];
      if (!vod) continue;
      const mine = rows.filter((r: any) => r.vod_id === vodId);
      const series = mine.filter((r: any) => !r.game_no);
      const byGame: Record<number, DbCommentaryInsight[]> = {};
      for (const r of mine) {
        if (r.game_no) (byGame[r.game_no] ||= []).push(r);
      }
      const games = Object.keys(byGame)
        .map(Number)
        .sort((a, b) => a - b)
        .map((no) => ({
          game_no: no,
          page: byGame[no][0]?.extra?.page || (vod.page_start || 1) + no - 1,
          rows: byGame[no],
        }));
      opinions.push({ vod, series, games });
    }
    return opinions;
  } catch {
    return [];
  }
}

async function fetchCloudAggregate(sb: any, matchId: string): Promise<MatchAggregate | null> {
  try {
    const { data } = await sb
      .from("match_aggregates")
      .select("payload,caster_count")
      .eq("match_id", matchId)
      .maybeSingle();
    if (!data?.payload) return null;
    const d = data.payload;
    return {
      headline: d.headline || "",
      bp_read: d.bp_read || "",
      pace: d.pace || "",
      overall: d.overall || "",
      teams: d.teams || [],
      players: d.players || [],
      controversy: d.controversy || "",
      caster_count: data.caster_count || 0,
    };
  } catch {
    return null;
  }
}
/* eslint-enable @typescript-eslint/no-explicit-any */

/** 比赛详情 + 各解说观点（云端优先，本地 JSON 回退） */
export async function fetchMatchInsights(matchId: string): Promise<MatchInsights> {
  const empty: MatchInsights = { match: null, teams: {}, opinions: [], aggregate: null, gameStats: {} };
  const sb = getSupabase();
  if (!sb) return empty;
  try {
    const { data: match } = await sb
      .from("matches")
      .select("id,team1_id,team2_id,score1,score2,bo,status,start_time,stage_name,stage_desc")
      .eq("id", matchId)
      .maybeSingle();
    if (!match) return empty;

    const teamIds = [match.team1_id, match.team2_id].filter(Boolean) as string[];
    const { data: teamRows } = await sb
      .from("teams")
      .select("id,name,abbreviation")
      .in("id", teamIds);
    const teams: Record<string, DbTeam> = {};
    for (const t of teamRows || []) teams[t.id] = t;

    let opinions = await fetchCloudOpinions(sb, matchId);
    if (!opinions.length) opinions = await fetchLocalOpinions(matchId);
    const aggregate =
      (await fetchCloudAggregate(sb, matchId)) || (await fetchLocalAggregate(matchId));
    const gameStats = await fetchGameStats(sb, matchId);
    return { match: match as DbMatch, teams, opinions, aggregate, gameStats };
  } catch {
    return empty;
  }
}

/** 同一个选手常被写成「落尘」和「落尘(南通Hero久竞)」两种，聚合前必须归一，
 *  否则同一人的评分会被拆成两条，均分和人数全是错的。 */
export function normalizePlayerName(name: string): string {
  return name.replace(/[（(][^）)]*[）)]\s*$/, "").trim() || name;
}

/** 官方战绩里的选手名是权威来源，用它校正解说口语里的叫法
 *  （解说说「小七」，官方名单是「七」——不校正就会被算成两个人）。 */
export function buildNameCanonicalizer(
  gameStats: Record<number, GameStats>,
): (name: string) => string {
  const official = new Set<string>();
  for (const g of Object.values(gameStats || {})) {
    for (const p of g.players || []) if (p.player) official.add(p.player);
  }
  const list = [...official];

  return (raw: string): string => {
    const n = normalizePlayerName(raw);
    if (!list.length || official.has(n)) return n;
    // 口语昵称多是在官方名上加「小/大/老」前缀，或省略后缀；取最长的包含关系匹配
    const hit = list
      .filter((o) => n.includes(o) || o.includes(n))
      .sort((a, b) => b.length - a.length)[0];
    return hit || n;
  };
}

export type PlayerRatingAgg = {
  name: string;
  avg: number;
  scores: number[];
  good: number;
  bad: number;
  /** 最高分与最低分之差，≥2 说明各家看法差得远 */
  spread: number;
};

/** 跨解说聚合本场选手评分——本站独有的数据，别处看不到 */
export function aggregatePlayerRatings(
  opinions: CasterOpinion[],
  gameStats: Record<number, GameStats> = {},
): PlayerRatingAgg[] {
  const canon = buildNameCanonicalizer(gameStats);
  const bucket: Record<string, { scores: number[]; good: number; bad: number }> = {};
  for (const o of opinions) {
    for (const r of o.series) {
      if (r.subject_type !== "player" || !r.rating) continue;
      const key = canon(r.subject_name);
      const b = (bucket[key] ||= { scores: [], good: 0, bad: 0 });
      b.scores.push(r.rating);
      if (r.sentiment === "好评") b.good += 1;
      if (r.sentiment === "差评") b.bad += 1;
    }
  }
  return Object.entries(bucket)
    .map(([name, b]) => ({
      name,
      avg: b.scores.reduce((s, x) => s + x, 0) / b.scores.length,
      scores: [...b.scores].sort((a, c) => c - a),
      good: b.good,
      bad: b.bad,
      spread: Math.max(...b.scores) - Math.min(...b.scores),
    }))
    .sort((a, b) => b.avg - a.avg);
}


// ---------- 选手档案 ----------

export type PlayerReview = {
  match_id: string;
  caster: string;
  bvid: string;
  page_start: number | null;
  sentiment: DbCommentaryInsight["sentiment"];
  rating: number | null;
  verdict: string;
  points: string[];
  quotes: InsightQuote[];
};

/** 某选手的跨场次跨主播评价（云端优先，本地回退） */
export async function fetchPlayerReviews(name: string): Promise<PlayerReview[]> {
  const sb = getSupabase();
  if (sb) {
    try {
      const { data } = await sb
        .from("commentary_insights")
        .select("match_id,sentiment,rating,summary,quotes,extra,vod_id")
        .eq("subject_type", "player")
        .eq("subject_name", name)
        .eq("game_no", 0)
        .eq("status", "approved");
      if (data?.length) {
        const vodIds = [...new Set(data.map((i) => i.vod_id))];
        const { data: vodRows } = await sb
          .from("vod_sources")
          .select("id,bvid,caster_name,up_name,page_start")
          .in("id", vodIds);
        const vodMap: Record<string, { bvid: string; caster: string; page_start: number | null }> = {};
        for (const v of vodRows || [])
          vodMap[v.id] = {
            bvid: v.bvid,
            caster: v.caster_name || v.up_name || "解说",
            page_start: v.page_start,
          };
        return data.map((i) => ({
          match_id: i.match_id,
          caster: vodMap[i.vod_id]?.caster || "解说",
          bvid: vodMap[i.vod_id]?.bvid || "",
          page_start: vodMap[i.vod_id]?.page_start ?? null,
          sentiment: i.sentiment,
          rating: i.rating,
          verdict: i.extra?.verdict || i.summary || "",
          points: i.extra?.points || [],
          quotes: i.quotes || [],
        }));
      }
    } catch {
      /* fall through */
    }
  }
  try {
    const { readdir, readFile } = await import("fs/promises");
    const path = await import("path");
    const dir = path.join(process.cwd(), "..", "pipeline", "data", "insights");
    const files = (await readdir(dir)).filter((f) => f.endsWith(".json") && !f.startsWith("_") && !f.endsWith(".orig.json"));
    const best: Record<string, { review: PlayerReview; games: number }> = {};
    for (const f of files) {
      /* eslint-disable-next-line @typescript-eslint/no-explicit-any */
      const d: any = JSON.parse(await readFile(path.join(dir, f), "utf-8"));
      const key = `${d.match_id}:${d.caster}`;
      const games = Array.isArray(d.games) ? d.games.length : 1;
      const source = d.series || d; // 新格式取系列赛层，旧格式取顶层
      for (const pl of source?.players || []) {
        if (pl.name !== name) continue;
        const review: PlayerReview = {
          match_id: String(d.match_id),
          caster: d.caster,
          bvid: d.bvid,
          page_start: Array.isArray(d.pages) ? d.pages[0] : 1,
          sentiment: pl.sentiment || "中立",
          rating: pl.rating ?? null,
          verdict: pl.verdict || "",
          points: pl.points || [],
          quotes: pl.quotes || [],
        };
        if (!best[key] || games > best[key].games) best[key] = { review, games };
      }
    }
    return Object.values(best).map((x) => x.review);
  } catch {
    return [];
  }
}
