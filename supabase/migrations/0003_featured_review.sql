-- 主笔赛评：一场比赛一篇，以某位解说的思路为主线
-- 与 commentary_insights（多解说碎片聚合）并存，但前台以本表为主角

create table if not exists featured_reviews (
  match_id text primary key references matches(id) on delete cascade,
  caster text not null,                 -- 主笔解说名
  bvid text,                            -- 原视频，用于跳转与署名
  page_start int,                       -- 主笔在合集中的起始分P
  payload jsonb not null,               -- {verdict, lede, sections[], prediction_check[], quotes[], takeaway}
  cross_refs jsonb,                     -- {supports[], counters[]} 其他解说的印证与反方
  status moderation_status not null default 'approved',
  generated_at timestamptz not null default now(),
  updated_at timestamptz not null default now()
);

alter table featured_reviews enable row level security;
drop policy if exists featured_reviews_public_read on featured_reviews;
create policy featured_reviews_public_read on featured_reviews
  for select using (status = 'approved');

create index if not exists featured_reviews_caster_idx on featured_reviews (caster);
