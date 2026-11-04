import json
import os
import re
from datetime import date

import anthropic
import requests


def research(focus: str) -> list[dict]:
    prompt = open("prompts/researcher.md").read()
    prompt = prompt.replace("{date}", date.today().isoformat()).replace("{focus}", focus)
    prompt += "\n\nNote: web search is unavailable in this test run. Use your own knowledge."

    client = anthropic.Anthropic(max_retries=5)
    response = client.messages.create(
        model="claude-haiku-5-5",
        max_tokens=2000,
        messages=[{"role": "user", "content": prompt}],
    )
    text = "".join(b.text for b in response.content if b.type == "text")
    match = re.search(r"\{.*\}", text, re.S)
    if not match:
        raise ValueError(f"No JSON in Claude response:\n{text}")
    return json.loads(match.group(0))["topics"]


def format_message(topics: list[dict]) -> str:
    lines = [f"*Today's Top 5 AI Topics* ({date.today().isoformat()})\n"]
    for t in topics:
        lines.append(
            f"*{t['rank']}. {t['title']}*\n"
            f"Potential: {t['potential']} | Freshness: {t['freshness']}\n"
            f"{t['angle']}\n"
            f"<{t['source']}|Source>\n"
        )
    lines.append("Topic selection comes in the next step.")
    return "\n".join(lines)


def post_to_slack(text: str):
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
    focus = os.environ.get("FOCUS", "").strip() or "All AI trends"
    try:
        message = format_message(research(focus))
    except Exception as e:
        message = f"Topic research failed: `{e}`. Check the GitHub Actions log."
    post_to_slack(message)


if __name__ == "__main__":
    main()
