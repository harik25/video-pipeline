import json
import os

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


def format_message(s, video_id, version):
    lines = [f"*Script review* | `{video_id}` | Version {version}\n"]
    lines.append("*Title options*")
    lines += [f"{i}. {t}" for i, t in enumerate(s["titles"], 1)]
    lines.append(f"\n*Hook*\n_{s['hook']}_")
    lines.append(f"\n*Narration*\n{s['narration']}")
    lines.append("\n*Scenes*")
    for sc in s["scenes"]:
        lines.append(
            f"{sc['scene']}. ({sc['duration_seconds']}s) {sc['visual']} "
            f"| Text: {sc['screen_text']}"
        )
    lines.append(f"\n*CTA:* {s['cta']}")
    lines.append(f"*Estimated length:* {s['estimated_duration_seconds']} seconds")
    lines.append(f"*Thumbnail text:* {s['thumbnail_text']}")
    lines.append(f"\n*Description*\n{s['description']}")
    lines.append(f"*Tags:* {', '.join(s['tags'])}")
    lines.append("\n*Sources*")
    lines += [f"<{u}>" for u in s["sources"]]
    lines.append(
        "\nTo request changes: GitHub > Actions > Script Writer > Run workflow, and type your feedback.\n"
        "To approve: GitHub > Actions > Approve Script > Run workflow."
    )
    return "\n".join(lines)


def main():
    video_id = os.environ["VIDEO_ID"]
    version = os.environ["VERSION"]
    path = f"state/{video_id}/script_v{version}.json"
    try:
        with open(path) as f:
            message = format_message(json.load(f), video_id, version)
    except Exception as e:
        message = f"Script writer failed: `{e}`. Check the GitHub Actions log."
    post_to_slack(message)


if __name__ == "__main__":
    main()
