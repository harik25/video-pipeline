import json
import os
from datetime import date

import requests


def format_message(topics):
    lines = [f"*Today's Top 5 AI Topics* ({date.today().isoformat()})\n"]
    for t in topics:
        lines.append(
            f"*{t['rank']}. {t['title']}*\n"
            f"Potential: {t['potential']} | Freshness: {t['freshness']}\n"
            f"{t['angle']}\n"
            f"<{t['source']}|Source>\n"
        )
    lines.append("To choose: GitHub > Actions > Pick Topic > Run workflow, then enter the number.")
    return "\n".join(lines)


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
    try:
        with open("topics.json") as f:
            topics = json.load(f)["topics"]
        message = format_message(topics)
    except Exception as e:
        message = f"Topic research failed: `{e}`. Check the GitHub Actions log."
    post_to_slack(message)


if __name__ == "__main__":
    main()
