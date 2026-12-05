-- Sub-chapter ("bab") titles from sunnah.com's HadithTable dump, joined
-- through sunnah_ref (see 2026-12-05-sunnah-refs.sql). Applied 2026-12-05 with
-- `supabase db query --linked -f`; values loaded separately.
--
-- Our `chapters` are a book's big divisions (Bukhari's "Revelation"); these
-- are the smaller headings inside them ("How the Divine Revelation started
-- being revealed to Allah's Messenger"). Stored in full; some Bukhari titles
-- quote whole verses and run past 1,000 characters, so the bot shortens them.
--
-- NULL where the source has no title or only a placeholder ("CHAPTER",
-- "Section 1"), where the title just repeats the chapter name (all of Hisn
-- al-Muslim), and for books the dump doesn't cover or that have no sections
-- (Malik, Darimi, Ahmad, Shama'il, the forties). Mishkat's " - Section N"
-- suffix is dropped, so every row under one heading shares one title.
alter table hadiths
  add column if not exists section_english text,
  add column if not exists section_arabic text;

notify pgrst, 'reload schema';
