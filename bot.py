#!/usr/bin/env python3
"""
Telegram group join/leave tracker (stdlib only).

Usage:
    python3 bot.py run          # start the tracker (long polling)
    python3 bot.py log [N]      # print last N events (default 50)

Environment:
    BOT_TOKEN        required, from @BotFather
    DB_PATH          SQLite file (default: members.db next to this script)
    NOTIFY_CHAT_ID   optional, your Telegram user id -> get a DM on every join/leave
    WATCH_CHAT_IDS   optional, comma-separated group ids to track (default: all groups the bot is admin in)
"""
import json
import logging
import os
import sqlite3
import sys
import time
import urllib.error
import urllib.request
from datetime import datetime, timezone

HERE = os.path.dirname(os.path.abspath(__file__))
TOKEN = os.environ.get("BOT_TOKEN", "")
DB_PATH = os.environ.get("DB_PATH", os.path.join(HERE, "members.db"))
NOTIFY_CHAT_ID = os.environ.get("NOTIFY_CHAT_ID", "").strip()
WATCH_CHAT_IDS = {int(x) for x in os.environ.get("WATCH_CHAT_IDS", "").split(",") if x.strip()}

log = logging.getLogger("tracker")


# ---------- Telegram API ----------

def api(method, **params):
    req = urllib.request.Request(
        f"https://api.telegram.org/bot{TOKEN}/{method}",
        data=json.dumps(params).encode(),
        headers={"Content-Type": "application/json"},
    )
    try:
        with urllib.request.urlopen(req, timeout=70) as r:
            body = json.load(r)
    except urllib.error.HTTPError as e:
        body = json.loads(e.read() or b"{}")
    if not body.get("ok"):
        raise RuntimeError(f"{method} failed: {body.get('error_code')} {body.get('description')}")
    return body["result"]


# ---------- Storage ----------

def db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS events (
            id          INTEGER PRIMARY KEY AUTOINCREMENT,
            ts          TEXT NOT NULL,
            chat_id     INTEGER NOT NULL,
            chat_title  TEXT,
            user_id     INTEGER NOT NULL,
            username    TEXT,
            full_name   TEXT,
            event       TEXT NOT NULL,      -- joined | left | removed
            old_status  TEXT,
            new_status  TEXT,
            actor_id    INTEGER,
            actor_name  TEXT,
            invite_link TEXT
        )""")
    conn.execute("CREATE TABLE IF NOT EXISTS state (key TEXT PRIMARY KEY, value TEXT)")
    return conn


def get_offset(conn):
    row = conn.execute("SELECT value FROM state WHERE key='offset'").fetchone()
    return int(row[0]) if row else 0


def set_offset(conn, offset):
    conn.execute("INSERT OR REPLACE INTO state(key, value) VALUES('offset', ?)", (str(offset),))


# ---------- Event logic ----------

def is_member(cm):
    status = cm["status"]
    if status in ("creator", "administrator", "member"):
        return True
    if status == "restricted":
        return bool(cm.get("is_member"))
    return False  # left, kicked


def full_name(u):
    return " ".join(filter(None, [u.get("first_name"), u.get("last_name")])) or str(u["id"])


def classify(cmu):
    """Return 'joined' / 'left' / 'removed', or None for non-membership changes (promotions etc.)."""
    was, now = is_member(cmu["old_chat_member"]), is_member(cmu["new_chat_member"])
    if not was and now:
        return "joined"
    if was and not now:
        user_id = cmu["new_chat_member"]["user"]["id"]
        return "left" if cmu["from"]["id"] == user_id else "removed"
    return None


def handle(conn, cmu):
    chat = cmu["chat"]
    if WATCH_CHAT_IDS and chat["id"] not in WATCH_CHAT_IDS:
        return
    event = classify(cmu)
    if not event:
        return
    user = cmu["new_chat_member"]["user"]
    actor = cmu["from"]
    link = (cmu.get("invite_link") or {}).get("invite_link")
    if cmu.get("via_join_request"):
        link = (link or "") + " (join request)"
    ts = datetime.fromtimestamp(cmu["date"], timezone.utc).isoformat()

    conn.execute(
        """INSERT INTO events(ts, chat_id, chat_title, user_id, username, full_name, event,
                              old_status, new_status, actor_id, actor_name, invite_link)
           VALUES (?,?,?,?,?,?,?,?,?,?,?,?)""",
        (ts, chat["id"], chat.get("title"), user["id"], user.get("username"), full_name(user), event,
         cmu["old_chat_member"]["status"], cmu["new_chat_member"]["status"],
         actor["id"], full_name(actor), link),
    )

    who = full_name(user) + (f" (@{user['username']})" if user.get("username") else "") + f" [id {user['id']}]"
    icon = {"joined": "➕", "left": "➖", "removed": "⛔"}[event]
    text = f"{icon} {who} {event} «{chat.get('title')}»"
    if event == "removed":
        text += f" by {full_name(actor)}"
    if link and event == "joined":
        text += f"\nvia {link}"
    log.info(text)

    if NOTIFY_CHAT_ID:
        try:
            api("sendMessage", chat_id=NOTIFY_CHAT_ID, text=text)
        except Exception as e:
            log.warning("notify failed: %s", e)


# ---------- Main loop ----------

def run():
    if not TOKEN:
        sys.exit("BOT_TOKEN is not set")
    me = api("getMe")
    log.info("Running as @%s, db=%s", me["username"], DB_PATH)
    api("deleteWebhook")  # long polling cannot run while a webhook is set

    conn = db()
    offset = get_offset(conn)
    backoff = 1
    while True:
        try:
            updates = api("getUpdates", offset=offset, timeout=50, allowed_updates=["chat_member"])
            for upd in updates:
                if "chat_member" in upd:
                    handle(conn, upd["chat_member"])
                offset = upd["update_id"] + 1
                set_offset(conn, offset)
                conn.commit()
            backoff = 1
        except KeyboardInterrupt:
            break
        except Exception as e:
            log.error("%s (retry in %ss)", e, backoff)
            time.sleep(backoff)
            backoff = min(backoff * 2, 60)


def show_log(n=50):
    rows = db().execute(
        "SELECT ts, event, full_name, username, user_id, chat_title FROM events ORDER BY id DESC LIMIT ?", (n,)
    ).fetchall()
    for ts, event, name, username, uid, chat in reversed(rows):
        print(f"{ts[:19]}  {event:8} {name}{' @' + username if username else ''} [{uid}]  {chat}")


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    cmd = sys.argv[1] if len(sys.argv) > 1 else "run"
    if cmd == "run":
        run()
    elif cmd == "log":
        show_log(int(sys.argv[2]) if len(sys.argv) > 2 else 50)
    else:
        sys.exit(__doc__)
