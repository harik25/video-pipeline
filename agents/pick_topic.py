import json
import os
from datetime import datetime, timezone

import requests


def post_to_slack(text):
    r = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"},
        json={"channel": os.environ["SLACK_CHANNEL_ID"], "text": text},
        timeout=30,
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Slack error: {data.get('error')}")


def main():
    number = int(os.environ["TOPIC_NUMBER"])
    with open("state/topics.json") as f:
        topics = json.load(f)["topics"]

    chosen = next((t for t in topics if t["rank"] == number), None)
    if chosen is None:
        post_to_slack(f"No topic number {number}. Pick a number from the latest list.")
        raise SystemExit(1)

    video_id = datetime.now(timezone.utc).strftime("YT_%Y%m%d_%H%M")
    state = {"video_id": video_id, "topic": chosen, "status": "TOPIC_APPROVED"}
    with open("state/selected.json", "w") as f:
        json.dump(state, f, indent=2)

    post_to_slack(
        f"*Topic selected:* {chosen['title']}\n"
        f"{chosen['angle']}\n"
        f"Video ID: `{video_id}`\n"
        "Script writer comes next."
    )


if __name__ == "__main__":
    main()
