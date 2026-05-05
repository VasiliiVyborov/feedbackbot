import os
import re
import sqlite3
from datetime import datetime
from threading import Thread
from flask import Flask
from slack_bolt import App
from slack_bolt.adapter.socket_mode import SocketModeHandler

# --- Konfigurace z Replit Secrets ---
SLACK_BOT_TOKEN = os.environ["SLACK_BOT_TOKEN"]
SLACK_SIGNING_SECRET = os.environ["SLACK_SIGNING_SECRET"]
SLACK_APP_TOKEN = os.environ["SLACK_APP_TOKEN"]

# SQLite databáze - persistuje na Replit storage
DB_PATH = "stats.db"

# VIP list
WHITELISTED_USERS = ["U059WEYQ9DY", "U05EYLZE0RX", "UG2QR5MAR"]

# --- Keep-alive Flask server (pro UptimeRobot) ---
keep_alive_app = Flask("")

@keep_alive_app.route("/")
def home():
    return "Bot is alive! 🤖"

def run_flask():
    keep_alive_app.run(host="0.0.0.0", port=8080)

def keep_alive():
    """Spustí Flask v separátním vlákně - UptimeRobot bude pingovat tento server."""
    t = Thread(target=run_flask)
    t.daemon = True
    t.start()

# --- Slack Bolt aplikace ---
app = App(
    token=SLACK_BOT_TOKEN,
    signing_secret=SLACK_SIGNING_SECRET
)

# --- Databáze ---
def init_db():
    conn = sqlite3.connect(DB_PATH)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS ratings (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            helper_id TEXT NOT NULL,
            rating INTEGER NOT NULL,
            created_at TEXT NOT NULL
        )
    """)
    conn.commit()
    conn.close()

def save_stat(helper_id, rating):
    conn = sqlite3.connect(DB_PATH)
    conn.execute(
        "INSERT INTO ratings (helper_id, rating, created_at) VALUES (?, ?, ?)",
        (helper_id, int(rating), datetime.now().isoformat())
    )
    conn.commit()
    conn.close()

def get_stats(start_date: datetime, end_date: datetime):
    conn = sqlite3.connect(DB_PATH)
    rows = conn.execute(
        """
        SELECT helper_id, AVG(rating), COUNT(*)
        FROM ratings
        WHERE created_at >= ? AND created_at <= ?
        GROUP BY helper_id
        ORDER BY AVG(rating) DESC
        """,
        (start_date.isoformat(), end_date.isoformat())
    ).fetchall()
    conn.close()
    return rows

# --- Event handlery ---

@app.event("reaction_added")
def handle_reaction_added(event, say, client):
    if event["reaction"] != "pr-approved":
        return

    channel_id = event["item"]["channel"]
    message_ts = event["item"]["ts"]
    reactor_id = event["user"]

    result = client.conversations_replies(
        channel=channel_id,
        ts=message_ts,
        inclusive=True,
        limit=1
    )

    if not result.get("messages"):
        return

    msg = result["messages"][0]

    if msg.get("thread_ts") and msg.get("thread_ts") != msg["ts"]:
        return

    user_to_ping = msg["user"]

    blocks = [
        {
            "type": "section",
            "text": {"type": "mrkdwn", "text": f"Hi <@{user_to_ping}>! Did you enjoy our services? Please leave a feedback:"}
        },
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": ":pofb_5star: Amazing", "emoji": True},
                 "value": f"5|{reactor_id}", "action_id": "rate_5"}
            ]
        },
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": ":pofb_4star: Good", "emoji": True},
                 "value": f"4|{reactor_id}", "action_id": "rate_4"}
            ]
        },
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": ":pofb_3star: Okay", "emoji": True},
                 "value": f"3|{reactor_id}", "action_id": "rate_3"}
            ]
        },
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": ":pofb_2star: Poor", "emoji": True},
                 "value": f"2|{reactor_id}", "action_id": "rate_2"}
            ]
        },
        {
            "type": "actions",
            "elements": [
                {"type": "button", "text": {"type": "plain_text", "text": ":pofb_1star: Not Satisfied", "emoji": True},
                 "value": f"1|{reactor_id}", "action_id": "rate_1"}
            ]
        }
    ]
    say(blocks=blocks, thread_ts=message_ts, text="Give Feedback please :)")


@app.action(re.compile("rate_.*"))
def handle_feedback_click(ack, body, client, respond):
    ack()

    raw_value = body["actions"][0]["value"]
    rating_value, helper_id = raw_value.split("|")

    message_ts = body["container"]["thread_ts"]
    channel_id = body["channel"]["id"]

    save_stat(helper_id, rating_value)

    try:
        client.reactions_add(
            channel=channel_id,
            timestamp=message_ts,
            name="android_robot"
        )
    except Exception:
        pass

    respond("Thank you for feedback! Don't forget to check our department's page. Lots of useful info there 😎 <https://sites.google.com/allegro.com/nipster/homepage|NIPster>")


@app.event("app_mention")
def handle_app_mention(event, say):
    thread_ts = event.get("thread_ts", event["ts"])
    say(text="🐶 Haf Haf 🐶", thread_ts=thread_ts)


@app.command("/stats-feedback")
def show_stats(ack, respond, command):
    ack()
    user_id = command["user_id"]

    if user_id not in WHITELISTED_USERS:
        respond("You aren't on VIPs list, no access for you.")
        return

    text = command.get("text", "").strip()
    parts = text.split()

    if len(parts) != 2:
        respond("Wrong format, please write like this: `/stats-feedback 01.01.2026 01.03.2026`")
        return

    try:
        start_date = datetime.strptime(parts[0], "%d.%m.%Y")
        end_date = datetime.strptime(parts[1], "%d.%m.%Y").replace(hour=23, minute=59, second=59)

        rows = get_stats(start_date, end_date)

        if not rows:
            respond("No data for this period.")
            return

        output = f"*Statistics from {parts[0]} till {parts[1]}:*\n"
        for helper_id, avg, count in rows:
            output += f"• <@{helper_id}>: Average {avg:.2f} (scored {count}x)\n"

        respond(output)

    except ValueError:
        respond("Please use format DD.MM.YYYY.")


if __name__ == "__main__":
    init_db()
    keep_alive()  # spustí Flask server pro UptimeRobot
    handler = SocketModeHandler(app, SLACK_APP_TOKEN)
    handler.start()