/** B站链接与时间戳的纯工具函数。
 *
 *  单独成文件的原因：`lib/insights.ts` 里有服务端专用的 `fs/promises` 动态导入，
 *  客户端组件（"use client"）一旦从那里 import 任何东西，打包就会失败。
 *  这些纯函数两端都要用，放这里谁都能安全引用。 */

export function biliUrl(bvid: string, startMs?: number, page?: number | null): string {
  const t = startMs ? Math.max(0, Math.floor(startMs / 1000)) : 0;
  const params: string[] = [];
  if (page && page > 1) params.push(`p=${page}`);
  if (t) params.push(`t=${t}`);
  return `https://www.bilibili.com/video/${bvid}${params.length ? `?${params.join("&")}` : ""}`;
}

/** "mm:ss" → 秒 */
export function tsToSeconds(t?: string): number {
  const m = (t || "").match(/^(\d{1,2}):(\d{2})$/);
  return m ? Number(m[1]) * 60 + Number(m[2]) : 0;
}

export function fmtTimestamp(ms: number): string {
  const s = Math.floor(ms / 1000);
  const m = Math.floor(s / 60);
  return `${m}:${String(s % 60).padStart(2, "0")}`;
}
