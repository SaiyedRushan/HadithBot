# HadithBot

A Discord bot that sends daily Islamic hadiths and the 99 beautiful names of Allah to configured Discord channels. The bot automatically sends messages at 6:00 PM Toronto time and provides slash commands for interactive hadith and name retrieval.

## Features

- **Daily Automated Messages**: Sends hadiths and Allah's names daily at 6:00 PM Toronto time
- **Supabase Database**: Stores hadith data and tracks channel states using Supabase
- **Verse of the Day**: An optional Quran verse each day, with links to its tafsir
- **Slash Commands**: Interactive commands for retrieving specific or random hadiths and names
- **Multi-Channel Support**: Can be configured to send messages to multiple Discord channels
- **State Persistence**: Tracks progress through hadiths and names for each channel
- **Error Handling**: Comprehensive logging and error recovery mechanisms

## Architecture

- **Discord Bot** (`bot.py`): Main bot logic with slash commands and scheduled tasks
- **Database Layer** (`db.py`): Supabase integration for data storage and retrieval
- **Utilities** (`utils.py`): Data models and message formatting functions
- **Web Server** (`server.py`): runs the bot plus a small health check server on port 8080
- **Telegram Bot** (`telegram_bot.py`): the same daily message in Telegram groups and channels, run by `telegram_server.py` in its own container (see [HadithBot on Telegram](#hadithbot-on-telegram))
- **Daily batch** (`daily.py`): picks each day's names and hadiths for a channel or chat. Both bots go through it, so they pick the same way.
- **Data Files**: Local JSON files containing the 99 names of Allah

## Project Files

- `bot.py` - Main Discord bot application
- `server.py` - Production entry point: the bot plus a health check on port 8080
- `db.py` - Database operations and Supabase integration
- `utils.py` - Data models and utility functions
- `daily.py` - Today's names and hadiths for one channel or chat, shared by both bots
- `telegram_bot.py` - The Telegram bot: commands, settings buttons, reports and the 6 PM job
- `telegram_format.py` - Everything the Telegram bot says, as HTML and buttons (no database, easy to test)
- `telegram_server.py` - Production entry point for the Telegram bot, with a health check on port 8081
- `telegram_api.py` - Sends a Telegram message from the Discord bot (replies to Telegram reports)
- `test_setup.py` - Setup verification script
- `update_site.py` - Regenerates the site's usage counts and community wall (`make site`)
- `update_books_page.py` - Regenerates `docs/books.html`, the book/chapter id reference (`make books`)
- `OUTREACH.md` - Copy-paste templates for introducing the bot to new communities
- `outreach/msa-contacts.md` / `.csv` - Researched MSA contact list, tiered by how reachable they are
- `APP_DIRECTORY.md` - Discord App Directory listing copy, assets and eligibility notes
- `REDDIT.md` - Ready-to-post Reddit drafts, screenshot to attach, and answers to the usual comments
- `assets/appdir/` - Icon and carousel images for the App Directory listing
- `pyproject.toml` / `uv.lock` - Dependencies and lockfile (managed with uv)
- `Makefile` - Common dev tasks (`make dev` / `test` / `lint`)
- `.env.example` - Environment variables template
- `Dockerfile` - Container configuration
- `docker-compose.yml` - Multi-container orchestration
- `Procfile` - Heroku deployment configuration
- `data/99names.json` - The 99 beautiful names of Allah
- `docs/data/communities.json` - Communities listed on the website, opt-in only

## HadithBot on Telegram

The Telegram bot, [@TheDailyHadithBot](https://t.me/TheDailyHadithBot), posts
the same daily message as the Discord bot, at the same time (6:00 PM Toronto),
to Telegram groups and channels.

- **Adding it:** add the bot to a group, or make it an admin of a channel with
  permission to post messages. It says hello with a **Start daily messages**
  button. An admin taps it.
- **Settings:** after Start (or `/setup`), the bot posts the settings with
  buttons for hadiths a day, names a day, the Quran verse, weak hadiths and Stop.
  Only admins can press them.
- **Commands:** `/setup`, `/stop` and `/startfrom <book> <chapter> [hadith]` for
  admins; `/hadith`, `/name` and `/help` for everyone. `/sendnow` sends today's
  message straight away, and only works for `TELEGRAM_OWNER_ID`.
- **A day's post** is 3 to 5 messages and only the first one makes a sound in
  members' phones.
- **Report a mistake** under a hadith opens a private chat with the bot, which
  asks what's wrong and saves it to `hadith_flags` with `platform = 'telegram'`.
  The report is posted to `DISCORD_ALERT_WEBHOOK`, shows up in
  `/bismillah flags`, and `/bismillah flag-reply` answers it in that private chat.

Chats are stored in `telegram_chat_state` (`sql/2026-12-06-telegram.sql`), keyed
by the bot's id as well as the chat's, because the dev bot and the production
bot share the database. Each bot only reads its own rows.

To run it locally, use a separate test bot (the maintainer's is
@HadithBotDev_bot, made with @BotFather), put its token in `.env` as
`TELEGRAM_TOKEN`, and run `make dev-telegram`. Set `TELEGRAM_OWNER_ID` to your
own Telegram user id to use `/sendnow`, which sends today's message straight
away (`/sendnow <chat id>` from a private chat for a channel).

## Prerequisites

- Python 3.11+
- Discord Bot Token
- Supabase Account and Project
- [uv](https://docs.astral.sh/uv/) (Python package/dependency manager)

## Local Development Setup

### 1. Clone the Repository

```bash
git clone https://github.com/SaiyedRushan/HadithBot.git
cd HadithBot
```

### 2. Install Dependencies

This project uses [uv](https://docs.astral.sh/uv/). With uv installed:

```bash
uv sync
```

This creates a `.venv` with all dependencies (runtime + dev) from `uv.lock`.
Run commands with `uv run ...`, or use the `Makefile` shortcuts:

```bash
make dev      # run the bot with autoreload on save
make test     # run tests
make lint     # static checks (undefined names, bad imports)
```

### 3. Environment Configuration

Create a `.env` file in the project root:

```env
# Discord Bot Configuration
DISCORD_TOKEN=your_discord_bot_token_here

# Supabase Configuration
SUPABASE_URL=your_supabase_project_url
SUPABASE_KEY=your_supabase_anon_key
```

### 4. Discord Bot Setup

1. Go to [Discord Developer Portal](https://discord.com/developers/applications)
2. Create a new application and bot
3. Copy the bot token to your `.env` file
4. Enable the following bot permissions:
   - View Channel
   - Send Messages
5. Invite the bot with the `bot` and `applications.commands` scopes. Slash
   commands come from that second scope, not from a permission bit.

### 5. Supabase Setup

1. Create a new project at [Supabase](https://supabase.com)
2. Set up the following tables in your Supabase database:

#### `discord_channel_state` table:

```sql
CREATE TABLE discord_channel_state (
    channel_id TEXT PRIMARY KEY,
    channel_name TEXT,
    guild_id TEXT,
    guild_name TEXT,
    guild_member_count INTEGER,
    last_hadith_no INTEGER NOT NULL DEFAULT 1,
    last_name_no INTEGER NOT NULL DEFAULT 1,
    last_book_id INTEGER NOT NULL DEFAULT 1,
    last_chapter_id INTEGER NOT NULL DEFAULT 1,
    hadiths_per_day INTEGER NOT NULL DEFAULT 3,
    names_per_day INTEGER NOT NULL DEFAULT 3,
    last_sent_at TIMESTAMP WITH TIME ZONE,
    stopped_at TIMESTAMP WITH TIME ZONE,
    stopped_reason TEXT,
    warned_at TIMESTAMP WITH TIME ZONE,
    embed_warned_at TIMESTAMP WITH TIME ZONE,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
    updated_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

`channel_name`, `guild_name`, and `guild_id` are stored purely for readability
(so you can tell rows apart in the Supabase dashboard) — the bot keys everything
off `channel_id`. They're refreshed on every save, so renames stay in sync.

`guild_member_count` is how many people are in that server, as Discord reported
it on the last save. It's the only thing the site's "people in those servers"
figure is built from, and it's a count and nothing else: no member is named,
identified or stored. Adding the column to an existing database:

```sql
ALTER TABLE discord_channel_state ADD COLUMN guild_member_count INTEGER;
```

then run `python backfill_channel_names.py` once to fill it in for servers the
bot is already in.

`stopped_at` is when the channel stopped getting the daily message, and `NULL`
means it still gets it. It is the only thing the broadcast, the site counts and
the stale-channel check look at. `stopped_reason` says why, and is always set
or cleared with it:

| `stopped_reason` | What happened | Starts again when |
| --- | --- | --- |
| `bot_removed` | The bot was kicked or banned, or the server was deleted | The bot is added back to the server |
| `channel_deleted` | Discord says the channel no longer exists | Never (Discord doesn't reuse channel ids) |
| `stopped_by_admin` | Someone ran `/bismillah stop` | Someone runs `/bismillah setup` in that channel |

Rows are never deleted. The reading position is worth keeping, so a channel
that starts again carries on from the hadith it stopped at instead of
restarting at the beginning. A channel that is already stopped keeps its first
reason and date: a deleted channel in a server that later kicks and re-adds the
bot stays deleted.

`bot_removed` is kept accurate in two ways, both run only by the production
bot (the dev bot shares the database). `on_guild_remove` and `on_guild_join`
handle it live, and a reconcile on every startup compares the stored servers
against the ones Discord hands the bot on connect, which covers a kick that
happened while the bot was down. `channel_deleted` is set when Discord reports
the deletion, or at the next broadcast if the bot was offline at the time.

`warned_at` is when the server's owner was last told that the hadith couldn't
be posted in this channel, and `embed_warned_at` when they were last told the
game card went out as plain text because the bot has no Embed Links there.
Either is sent at most once a week while the problem lasts, and cleared once
it's fixed. They're kept on the row so a restart doesn't send them again.

These columns came in with `sql/2026-10-25-stops-and-warnings.sql`, which also
filled in `stopped_at` and `stopped_reason` from the `active` and `removed_at`
columns they replace. Those two were dropped the next day by
`sql/2026-10-26-drop-active-removed-at.sql`.

#### `hadiths` table:

```sql
CREATE TABLE hadiths (
    id SERIAL PRIMARY KEY,
    id_in_book INTEGER NOT NULL,
    book_id INTEGER NOT NULL,
    chapter_id INTEGER NOT NULL,
    english_narrator TEXT,
    english_text TEXT NOT NULL,
    created_at TIMESTAMP WITH TIME ZONE DEFAULT NOW()
);
```

#### `chapters` table:

```sql
CREATE TABLE chapters (
    id SERIAL PRIMARY KEY,
    english TEXT NOT NULL,
    arabic TEXT,
    book_id INTEGER NOT NULL
);
```

#### `books_metadata` table:

```sql
CREATE TABLE books_metadata (
    id SERIAL PRIMARY KEY,
    english_title TEXT NOT NULL,
    arabic_title TEXT
);
```

#### `hadith_flags` table:

```sql
CREATE TABLE hadith_flags (
    id          BIGINT GENERATED ALWAYS AS IDENTITY PRIMARY KEY,
    hadith_id   BIGINT NOT NULL REFERENCES hadiths(id) ON DELETE CASCADE,
    user_id     TEXT   NOT NULL,
    guild_id    TEXT,
    guild_name  TEXT,
    channel_id  TEXT,
    reason      TEXT,
    resolved    BOOLEAN NOT NULL DEFAULT FALSE,
    created_at  TIMESTAMP WITH TIME ZONE NOT NULL DEFAULT NOW(),
    -- one standing flag per person per hadith; re-flagging updates the reason
    UNIQUE (hadith_id, user_id)
);

CREATE INDEX hadith_flags_open_idx
    ON hadith_flags (created_at DESC) WHERE NOT resolved;
CREATE INDEX hadith_flags_hadith_idx ON hadith_flags (hadith_id);
```

Readers report a suspect hadith with the 🚩 button under each message. The
`UNIQUE (hadith_id, user_id)` constraint is what makes a flag count mean "this
many people" rather than "this many clicks" — a second report from the same
reader updates their note instead of adding a row.

3. Copy your Supabase URL and anon key to the `.env` file

### 6. Verify Setup

Run the setup test script to verify everything is configured correctly:

```bash
python test_setup.py
```

This script will check:

- Python version compatibility
- Required dependencies installation
- Environment variables configuration
- Data files existence
- Database connectivity
- Data loading functionality

## Running Locally

### Option 1: Run Bot Only

```bash
python bot.py
```

### Option 2: Run with Web Server (Recommended for Production)

```bash
python server.py
```

This starts the Discord bot and a health check server on port 8080.

## Testing

### Manual Testing Commands

Once the bot is running and added to your Discord server, you can test it using these slash commands:

#### Setup Commands

```
/bismillah setup channel:#reminders hadiths_per_day:3 names_per_day:3 start_book_id:1 start_chapter_id:1 start_hadith_id:1 start_name:1
```

Sets up daily messages for a channel. Every option is optional — blank keeps the
current value, so re-running it to change the counts won't reset the reading
position. It refuses (and saves nothing) if the bot can't post in the channel.

```
/bismillah setup quran_verse:False
```

Every channel's daily message starts with a verse of the Quran, with buttons for
Ibn Kathir's tafsir, the verse on Quran.com and a ChatGPT question about it. This
turns it off (and `quran_verse:True` turns it back on). Every channel gets the same verse each day: `quran.py` picks it
from the date and fetches it once from alquran.cloud (Arabic plus Saheeh
International), so there is no Quran table in the database.

```
/bismillah setup skip_weak_hadiths:True
```

Leaves out hadiths graded weak (da'if) in that channel, so it only gets ones graded
sahih or hasan, plus ungraded ones (whole books such as Riyad as-Salihin, Malik and
Hisn al-Muslim have no grades). Off by default; `skip_weak_hadiths:False` turns it off
again. Hadiths graded fabricated (mawdu') are never sent to any channel, whatever
this says, and `/bismillah specific` refuses them. Grades come from sunnah.com
(`hadiths.grade`); the filter is `utils.grade_filter`, applied in `db.get_next_hadiths`
and `db.get_random_hadith`. Skipped hadiths are passed over, so the channel's place
in the book still moves forward.

```
/bismillah diagnose
/bismillah diagnose send_test:True
```

Checks every configured channel and reports what's blocking it — the first thing
to run when messages aren't arriving. `send_test` attempts a real post and shows
Discord's own error.

You shouldn't usually need to run it unprompted. The bot speaks up on its own as
soon as it loses access to a channel it posts in, whether that's **Send
Messages** being denied or the channel being made private, and again if the
daily send fails for any other reason. It DMs the server owner with the channel name, the permissions to grant and how
to turn the messages off instead. If the owner's DMs are closed it posts the same
notice in the system channel, or any other channel it can still write to. It
warns once per channel and stays quiet until delivery works again.

#### Hadith Commands

```
/bismillah random
/bismillah specific book_no:1 chapter_no:1 hadith_no:1
```

#### Name Commands

```
/bismillah random_name
/bismillah specific_name number:1
/bismillah specific_names number:1
```

#### Management Commands

```
/bismillah stop channel:#reminders
/bismillah status
```

`stop` pauses daily messages (the reading position is kept, so resuming picks up
where it left off). `status` lists the configured channels in the server.

### Testing Daily Messages

```
/bismillah send-now
```

Sends the channel's daily message immediately, running the same
`run_daily_broadcast()` the 6:00 PM scheduler calls — so what you see is what the
scheduled send would produce. It's a real delivery, not a preview: the reading
position advances.

### Unit Testing

```bash
make test          # pytest
make lint          # ruff
```

The suite covers message formatting, hadith progression, and the stale-channel
logic. Tests under `tests/` are pure unit tests with no network or database; the
root-level `test_setup.py` and `test_hadith_progression.py` are interactive smoke
scripts that hit the live database, and are excluded from collection by
`pytest.ini`.

### Monitoring

```bash
make status        # container state + recent logs
make health        # gateway state and guild count
make logs          # tail the live logs
```

A [scheduled workflow](.github/workflows/stale-channel-check.yml) runs
`check_stale_channels.py` each morning and reports any active channel that
didn't receive its daily message — the failure mode that is otherwise silent
until someone in the server mentions it. Set `DISCORD_ALERT_WEBHOOK` as a
repository secret to receive the report as a Discord message.

## Production Deployment

### Environment Variables

Ensure these environment variables are set in your production environment:

```env
DISCORD_TOKEN=your_production_discord_bot_token
SUPABASE_URL=your_production_supabase_url
SUPABASE_KEY=your_production_supabase_key
```

### Deployment Options

#### Option 1: Traditional Server Deployment

1. **Install dependencies**:

```bash
uv sync --frozen --no-dev
```

2. **Run it**:

```bash
uv run python server.py
```

3. **Set up process manager** (systemd, supervisor, etc.):

```ini
# /etc/systemd/system/hadithbot.service
[Unit]
Description=HadithBot Discord Bot
After=network.target

[Service]
Type=simple
User=your_user
WorkingDirectory=/path/to/HadithBot
Environment=PATH=/path/to/HadithBot/.venv/bin
ExecStart=/path/to/HadithBot/.venv/bin/python server.py
Restart=always

[Install]
WantedBy=multi-user.target
```

#### Option 2: Docker Deployment

**Using Docker Compose (Recommended)**:

```bash
# Copy environment file
cp .env.example .env
# Edit .env with your actual values

# Build and run
docker compose up -d

# View logs
docker compose logs -f

# Stop
docker compose down
```

**Using Docker directly**:

```bash
# Build the image
docker build -t hadithbot .

# Run the container
docker run -d \
  --name hadithbot \
  -p 8080:8080 \
  --env-file .env \
  -v $(pwd)/data:/app/data:ro \
  hadithbot

# View logs
docker logs -f hadithbot
```

The project includes a `Dockerfile` and `docker-compose.yml` for easy containerized deployment.

#### Option 3: Cloud Platform Deployment

**Heroku**:

The project includes a `Procfile` for Heroku deployment.

1. Deploy:

```bash
heroku create your-hadithbot-app
heroku config:set DISCORD_TOKEN=your_token
heroku config:set SUPABASE_URL=your_url
heroku config:set SUPABASE_KEY=your_key
git push heroku main
```

**Railway/Render**: Similar process with their respective deployment methods.

### Production Monitoring

#### Health Check Endpoint

`server.py` answers on port 8080:

```
GET http://your-domain:8080/
Response: "Hello. I am alive!"

GET http://your-domain:8080/health
Response: {"status":"healthy","bot":"online","latency":"34.94ms","guilds":16}
```

`/health` returns 503 until the bot has logged in to Discord.

#### Logging

The bot includes comprehensive logging. Monitor logs for:

- Daily message delivery status
- Database connection issues
- Discord API errors
- Command execution errors

#### Database Monitoring

Monitor your Supabase dashboard for:

- API usage
- Database performance
- Error rates

### Scheduled Tasks

The bot automatically handles daily message scheduling using Discord.py's task loops. No external cron jobs are required.

**Daily Schedule**: 6:00 PM Toronto Time (America/Toronto timezone)

### Scaling Considerations

- **Single Instance**: The current architecture is designed for single-instance deployment
- **Database**: Supabase handles scaling automatically
- **Rate Limits**: Discord API rate limits are handled by the discord.py library
- **Memory Usage**: Minimal - only loads the 99 names JSON file into memory

## Troubleshooting

### Common Issues

1. **Bot not responding to commands**:
   - Verify bot permissions in Discord server
   - Check if commands are synced (`await self.tree.sync()` in setup_hook)
   - Ensure bot token is correct

2. **Database connection errors**:
   - Verify Supabase URL and key
   - Check Supabase project status
   - Ensure tables exist with correct schema

3. **Daily messages not sending**:
   - Check timezone configuration
   - Verify channel IDs in database
   - Review bot permissions in target channels

4. **Import errors**:
   - Ensure all dependencies are installed
   - Check Python version (3.11+ required)
   - Verify data files exist in `data/` directory

### Debug Mode

Enable debug logging by modifying the logging level in `bot.py`:

```python
logging.basicConfig(level=logging.DEBUG)
```

## Contributing

1. Fork the repository
2. Create a feature branch
3. Make your changes
4. Test thoroughly
5. Submit a pull request

## License

This project is open source. Please ensure compliance with Discord's Terms of Service and API guidelines when using this bot.
