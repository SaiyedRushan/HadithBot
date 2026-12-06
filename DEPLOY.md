# Deploying HadithBot on Oracle Cloud (Always Free)

This guide hosts HadithBot 24/7 on an Oracle Cloud **Always Free** VM using Docker.
The database is Supabase (external), so the VM only runs one always-on container.

> **Note:** A Discord bot makes an *outbound* websocket connection — Discord never
> connects *to* you. So you do **not** need to open any inbound ports. The
> health server on `:8080` ([server.py](server.py)) is optional on a dedicated VM;
> see [Optional: expose the health check](#optional-expose-the-health-check).

---

## 1. Create an Oracle Cloud account

1. Sign up at <https://www.oracle.com/cloud/free/>.
2. Pick a **home region** close to you — it **cannot** be changed later.
3. Verify your email and **credit card** (used for identity only; Always Free
   resources are not charged).

"Always Free" resources have no time limit and are separate from the 30-day
trial credits. As long as you only provision Always-Free-eligible shapes, you
won't be billed.

## 2. Launch a VM instance

Console → **Compute → Instances → Create Instance**:

| Setting | Value |
| --- | --- |
| **Image** | Canonical Ubuntu 22.04 (or Oracle Linux) |
| **Shape** | `VM.Standard.A1.Flex` (Arm, 1 OCPU / 6 GB) **or** `VM.Standard.E2.1.Micro` (AMD) — must show **"Always Free eligible"** |
| **SSH keys** | **Upload your own public key** — see the warning below |

> **Do not let the console generate the keypair.** It downloads the private key
> once, to your browser's downloads folder, and Oracle keeps no copy. Lose it and
> you are locked out for good: these images have no default password, so the
> serial console can't rescue you either — recovery means editing the GRUB kernel
> line to boot single-user, or rebuilding the VM.
>
> Generate the key yourself, keep it in `~/.ssh/`, and paste the **public** half:
>
> ```bash
> ssh-keygen -t ed25519 -f ~/.ssh/hadithbot -C hadithbot
> cat ~/.ssh/hadithbot.pub     # paste this into the console
> ```

> **Arm "out of capacity"?** Common in busy regions. Retry later, switch
> availability domain, or use the AMD `E2.1.Micro` shape (more available, still
> enough for this bot).

## 3. SSH in

```bash
ssh ubuntu@<your-instance-public-ip>     # use opc@ for Oracle Linux
```

## 4. Install Docker & deploy

```bash
# Install Docker
sudo apt update && sudo apt install -y docker.io docker-compose-v2 git
sudo usermod -aG docker $USER && newgrp docker

# Clone the repo
git clone https://github.com/SaiyedRushan/HadithBot.git
cd HadithBot

# Create the production .env
nano .env        # fill in the three keys below

# Build and start (uses docker-compose.yml + .env)
docker compose up -d

# Watch logs — look for "Bot logged in as ..."
docker compose logs -f
```

Required `.env` contents (point these at **production**, not your test bot):

```env
DISCORD_TOKEN=your_production_discord_bot_token
SUPABASE_URL=https://your-project-id.supabase.co
SUPABASE_KEY=your_supabase_anon_key
```

`restart: unless-stopped` is already set in
[docker-compose.yml](docker-compose.yml), so the bot auto-restarts on crash or
VM reboot.

## 5. Name the host, then drive it from the Makefile

Add the instance to `~/.ssh/config` once, so neither you nor the Makefile has to
remember an IP or a key path:

```
Host hadithbot
  HostName <your-instance-public-ip>
  User ubuntu
  IdentityFile ~/.ssh/hadithbot
  IdentitiesOnly yes
```

`IdentitiesOnly yes` stops SSH offering every other key first — servers cut you
off after a few failed attempts.

With that in place, `ssh hadithbot` works, and so do the production targets:

```bash
make status     # is it up? container state + recent logs
make logs       # tail the live logs
make health     # gateway state and guild count, from the bot itself
make deploy     # pull main and rebuild (CI does this automatically on push)
make restart    # restart without rebuilding
make shell      # ssh in
```

If you rebuild the VM, edit that one `HostName` line and everything else keeps
working. `make` targets take `VM=` to override, e.g. `make logs VM=hadithbot2`.

## 6. Update / restart / stop

```bash
cd HadithBot
git pull                 # get latest code
docker compose up -d --build   # rebuild & restart with new code

docker compose restart   # restart without rebuilding
docker compose down      # stop and remove the container
docker compose logs -f   # tail logs
```

---

## Optional: expose the health check

Only needed if you want to hit `http://<public-ip>:8080/health` from outside.

1. **Oracle ingress rule:** VCN → Security Lists → default list →
   **Add Ingress Rule**: Source `0.0.0.0/0`, IP Protocol TCP, Destination port `8080`.
2. **Ubuntu firewall:** Oracle Ubuntu images block ports by default —
   ```bash
   sudo iptables -I INPUT 6 -m state --state NEW -p tcp --dport 8080 -j ACCEPT
   sudo netfilter-persistent save
   ```

Endpoints: `/` → `"Hello. I am alive!"`, `/health` → JSON bot status.

---

## Alternative: run without Docker (systemd)

For a single bot, systemd is lighter than Docker.

```bash
sudo apt update && sudo apt install -y git curl
git clone https://github.com/SaiyedRushan/HadithBot.git && cd HadithBot
curl -LsSf https://astral.sh/uv/install.sh | sh   # install uv
source $HOME/.local/bin/env                        # put uv on PATH
uv sync --frozen --no-dev                          # creates .venv with runtime deps
nano .env        # add the three keys
```

Create `/etc/systemd/system/hadithbot.service`:

```ini
[Unit]
Description=HadithBot Discord Bot
After=network.target

[Service]
Type=simple
User=ubuntu
WorkingDirectory=/home/ubuntu/HadithBot
ExecStart=/home/ubuntu/HadithBot/.venv/bin/python server.py
Restart=always

[Install]
WantedBy=multi-user.target
```

> `server.py` reads `.env` via `load_dotenv()`, so no `EnvironmentFile` is
> needed. To run the bot **without** the health server, point `ExecStart` at
> `.../python bot.py` instead.

Enable and start:

```bash
sudo systemctl daemon-reload
sudo systemctl enable --now hadithbot
sudo systemctl status hadithbot      # check it's running
journalctl -u hadithbot -f           # tail logs
```

---

## The name match game's API (api.hadithbot.app)

The game in `activity/` (hosted on Vercel at play.hadithbot.app) calls the bot's
own aiohttp server under `/api`. Caddy on the VM gives that HTTPS:

- Porkbun DNS: `A api.hadithbot.app → <VM public IP>`, `CNAME play.hadithbot.app → cname.vercel-dns.com`.
- Oracle security list and iptables: TCP 80 and 443 open (Caddy needs 80 for the certificate).
- `/etc/caddy/Caddyfile`:

  ```
  api.hadithbot.app {
  	request_body {
  		max_size 64KB
  	}
  	handle /api/* {
  		reverse_proxy localhost:8080
  	}
  	respond 404
  }
  ```

- `.env` on the VM: `DISCORD_CLIENT_ID`, `DISCORD_CLIENT_SECRET`, `ACTIVITY_TOKEN_SECRET`
  and `NAME_MATCH_CHANNELS` (see `.env.example`). Without the first three the API
  routes aren't mounted; with `NAME_MATCH_CHANNELS` empty no card is posted.

## The Telegram bot

The Telegram bot runs as a second container from the same image
(`hadithbot-telegram` in `docker-compose.yml`). It uses long polling, so like
the Discord bot it needs no open port. It sits behind a Compose profile, so a
deploy leaves it off until the VM is set up for it.

The production bot is @TheDailyHadithBot (id 9261458730, set as
`TELEGRAM_PRODUCTION_BOT_ID` in `utils.py`). The dev bot for local testing is
@HadithBotDev_bot. Both were made in @BotFather on the maintainer's own
Telegram account; neither shows who owns it.

1. Apply `sql/2026-12-06-telegram.sql` to the database. Done on 2026-12-06.
2. Add to `.env` on the VM. Done on 2026-12-06 (the old file is kept as `.env.bak-2026-12-06`).

   ```
   TELEGRAM_TOKEN=<@TheDailyHadithBot's token: @BotFather, /mybots, TheDailyHadithBot, API Token>
   TELEGRAM_OWNER_ID=<your Telegram user id>
   COMPOSE_PROFILES=telegram
   ```

3. `docker compose up -d --build`. From then on the CI deploy starts both.
4. Check it with `make health-telegram` and `make logs-telegram`.

Turning it off again: remove `COMPOSE_PROFILES=telegram` from `.env` and run
`docker compose stop hadithbot-telegram`.
