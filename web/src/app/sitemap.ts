import type { MetadataRoute } from "next";
import { getSupabase } from "@/lib/supabase";

const SITE = "https://erlushuo.xyz";

/** 让搜索引擎能收录到每一场比赛——站里有上百场的独家观点聚合，
 *  不给 sitemap 的话它们永远只是「站内深层页面」，搜不到等于不存在。 */
export default async function sitemap(): Promise<MetadataRoute.Sitemap> {
  const base: MetadataRoute.Sitemap = [
    { url: SITE, changeFrequency: "daily", priority: 1 },
    { url: `${SITE}/matches`, changeFrequency: "daily", priority: 0.9 },
    { url: `${SITE}/about`, changeFrequency: "monthly", priority: 0.3 },
  ];

  const sb = getSupabase();
  if (!sb) return base;

  try {
    const { data: rows } = await sb
      .from("commentary_insights")
      .select("match_id")
      .eq("status", "approved")
      .eq("game_no", 0)
      .limit(2000);
    const matchIds = [...new Set((rows || []).map((r) => r.match_id))];

    const { data: matches } = await sb
      .from("matches")
      .select("id,start_time")
      .in("id", matchIds.length ? matchIds : ["__none__"]);
    const timeOf: Record<string, string | null> = {};
    for (const m of matches || []) timeOf[m.id] = m.start_time;

    const matchUrls: MetadataRoute.Sitemap = matchIds.map((id) => ({
      url: `${SITE}/matches/${id}`,
      lastModified: timeOf[id] ? new Date(timeOf[id]!) : undefined,
      changeFrequency: "weekly" as const,
      priority: 0.8,
    }));

    // 选手页：跨场次的评价汇总，是长尾搜索的主要入口
    const { data: playerRows } = await sb
      .from("commentary_insights")
      .select("subject_name")
      .eq("subject_type", "player")
      .eq("status", "approved")
      .eq("game_no", 0)
      .limit(3000);
    const players = [
      ...new Set(
        (playerRows || [])
          .map((r) => (r.subject_name || "").replace(/[（(][^）)]*[）)]\s*$/, "").trim())
          .filter(Boolean),
      ),
    ];
    const playerUrls: MetadataRoute.Sitemap = players.map((name) => ({
      url: `${SITE}/players/${encodeURIComponent(name)}`,
      changeFrequency: "weekly" as const,
      priority: 0.6,
    }));

    // 解说合集页：直接发给解说本人看的作品集，也是长期入口
    const { data: casterRows } = await sb
      .from("featured_reviews")
      .select("caster")
      .eq("status", "approved")
      .limit(500);
    const casters = [...new Set((casterRows || []).map((r) => r.caster).filter(Boolean))];
    const casterUrls: MetadataRoute.Sitemap = casters.map((c) => ({
      url: `${SITE}/casters/${encodeURIComponent(c)}`,
      changeFrequency: "weekly" as const,
      priority: 0.7,
    }));

    return [...base, ...casterUrls, ...matchUrls, ...playerUrls];
  } catch {
    return base;
  }
}
