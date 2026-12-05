-- Exact sunnah.com references for each hadith, matched by text against
-- sunnah.com's own HadithTable dump (2026-12-05).
--
-- Applied 2026-12-05 with `supabase db query --linked -f`; the values were
-- loaded separately, row by row, from the matching run.
--
-- sunnah_ref:    the path after https://sunnah.com/, e.g. "bukhari:5531",
--                "muslim:8a", "nawawi40:7", or "urn/1005720" where sunnah.com
--                reuses a number for two hadiths. NULL when there's no match
--                (Malik, Darimi, most of Bulugh): the bot falls back to search.
-- sunnah_number: sunnah.com's published number as printed, e.g. "272, 273".
alter table hadiths
  add column if not exists sunnah_ref text,
  add column if not exists sunnah_number text;

notify pgrst, 'reload schema';
