-- The Telegram bot (telegram_bot.py). Applied 2026-12-06 through the Supabase
-- connector (migration telegram_chat_state_and_flag_platform), before the first
-- Telegram deploy. Additive only: the Discord bot reads none of it.
--
-- telegram_chat_state is the Telegram version of discord_channel_state: one row
-- per group or channel the bot posts in, with the same reading position and
-- settings columns so daily.plan_day reads both the same way.
--
-- bot_id is part of the key because the dev bot shares this database. Each bot
-- only ever reads its own rows; without that, the dev bot's 6 PM run would try
-- the production bot's chats, fail, and mark them stopped.
--
-- RLS on with no policies, like the other tables: only the bot's secret key
-- reads or writes it.

begin;

create table if not exists telegram_chat_state (
  bot_id             bigint      not null,
  chat_id            text        not null,  -- negative for groups and channels
  chat_type          text        not null check (chat_type in ('group', 'supergroup', 'channel')),
  chat_title         text,
  chat_username      text,                  -- public @name, when the chat has one
  member_count       integer,               -- refreshed on each delivery
  last_hadith_no     integer     not null default 1,
  last_name_no       integer     not null default 1,
  last_book_id       integer     not null default 1,
  last_chapter_id    integer     not null default 1,
  hadiths_per_day    integer,
  names_per_day      integer,
  ayah_enabled       boolean,               -- null means on, as on Discord
  skip_weak_hadiths  boolean     not null default false,
  last_sent_at       timestamptz,
  -- Same meaning as on discord_channel_state: the broadcast sends only where
  -- stopped_at is null, and the reason is set or cleared with it.
  stopped_at         timestamptz,
  stopped_reason     text,
  created_at         timestamptz not null default now(),
  updated_at         timestamptz not null default now(),
  primary key (bot_id, chat_id),
  constraint telegram_stopped_reason_known
    check (stopped_reason in ('bot_removed', 'chat_deleted', 'stopped_by_admin')),
  constraint telegram_stopped_set_together
    check ((stopped_at is null) = (stopped_reason is null))
);

alter table telegram_chat_state enable row level security;

-- Which app a report came from, so a reply goes back the right way: a Discord
-- DM, or a message in the reporter's private chat with the Telegram bot.
-- The unique key stays (hadith_id, user_id): Telegram user ids are at most 13
-- digits and Discord's are 17 or more, so the two can't collide, and leaving
-- the key alone means the running Discord bot's upsert keeps working.
alter table hadith_flags
  add column if not exists platform text not null default 'discord'
    check (platform in ('discord', 'telegram'));

commit;
