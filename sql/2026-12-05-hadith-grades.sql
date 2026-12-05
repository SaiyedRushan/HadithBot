-- Hadith grades from sunnah.com's HadithTable dump, joined through sunnah_ref
-- (see 2026-12-05-sunnah-refs.sql). Applied 2026-12-05 with
-- `supabase db query --linked -f`; values loaded separately.
--
-- grade:      one of sahih / hasan / daif / mawdu, for filtering. NULL when
--             the source gives no grade (Riyad, Bulugh, Hisn, the forties,
--             Malik, Darimi, Mishkat rows Al-Albani hadn't studied) or its
--             parts are graded differently.
-- grade_text: the source's own wording, tidied, e.g. "Hasan Sahih",
--             "Da'if in chain", "Sahih li ghairih". Shown to readers.
-- grade_by:   who graded it, as sunnah.com credits it: Al-Albani (Abu Dawud,
--             Mishkat), Darussalam (Tirmidhi, Nasa'i, Ibn Majah, Ahmad),
--             Zubair 'Ali Za'i (Shama'il, some Mishkat). NULL for Bukhari and
--             Muslim (sahih as a whole) and where sunnah.com names nobody.
alter table hadiths
  add column if not exists grade text
    check (grade in ('sahih', 'hasan', 'daif', 'mawdu')),
  add column if not exists grade_text text,
  add column if not exists grade_by text;

notify pgrst, 'reload schema';
