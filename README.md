# telegram-member-tracker

A tiny self-hosted service that logs who **joins** and who **leaves** your Telegram group.
Pure Python 3 standard library — no dependencies. Events are stored in SQLite and can optionally be sent to you as a DM.

## How it works

Telegram's Bot API emits a `chat_member` update whenever a member's status changes.
The bot long-polls `getUpdates` with `allowed_updates=["chat_member"]` and records:

| event     | meaning                                   |
|-----------|-------------------------------------------|
| `joined`  | user joined (invite link / join request recorded) |
| `left`    | user left on their own                    |
| `removed` | user was kicked/banned (admin recorded)   |

## Setup

1. Create a bot with [@BotFather](https://t.me/BotFather) (`/newbot`) and copy the token.
2. Add the bot to your group and **promote it to admin** — without admin rights Telegram does not send `chat_member` updates. No specific permissions are needed.
3. (Optional) Get your user id from [@userinfobot](https://t.me/userinfobot) and press **Start** in your bot, so it can DM you.
4. Configure:
   ```bash
   cp .env.example .env   # then edit: BOT_TOKEN, NOTIFY_CHAT_ID, ...
   ```

## Run

```bash
set -a; . ./.env; set +a
python3 bot.py run        # start tracking
python3 bot.py log 100    # show last 100 events
```

### As a systemd service

```bash
sudo useradd -r -s /usr/sbin/nologin tgtracker
sudo mkdir -p /opt/tg-tracker && sudo cp bot.py .env /opt/tg-tracker/
sudo chown -R tgtracker /opt/tg-tracker && sudo chmod 600 /opt/tg-tracker/.env
sudo cp tg-tracker.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now tg-tracker
journalctl -u tg-tracker -f
```

## Configuration

| variable         | required | description |
|------------------|----------|-------------|
| `BOT_TOKEN`      | yes      | token from @BotFather |
| `NOTIFY_CHAT_ID` | no       | your user id — get a DM on every join/leave |
| `WATCH_CHAT_IDS` | no       | comma-separated group ids to track (default: all) |
| `DB_PATH`        | no       | SQLite file (default: `members.db` next to `bot.py`) |

## Limitations

- Only events **after** the bot became admin are recorded; the Bot API cannot list existing members.
- Telegram keeps undelivered updates for 24 h — downtime shorter than that is caught up on restart.
- One token = one consumer: don't share the token with another bot/webhook.

## License

[MIT](LICENSE)
