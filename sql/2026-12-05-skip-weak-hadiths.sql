-- Per-channel setting to leave out hadiths graded weak (da'if), using
-- hadiths.grade from 2026-12-05-hadith-grades.sql. Off for every channel: an
-- admin turns it on with `/bismillah setup skip_weak_hadiths:True`. Hadiths
-- graded fabricated (mawdu') are left out for every channel whatever this says;
-- that rule lives in the bot's queries, not here.
-- Applied 2026-12-05 with `supabase db query --linked -f`, before deploying
-- the code that reads it.

alter table discord_channel_state
  add column if not exists skip_weak_hadiths boolean not null default false;

notify pgrst, 'reload schema';
