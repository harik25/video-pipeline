import glob
import json
import os
import re

import requests


def post_to_slack(text):
    r = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"},
        json={"channel": os.environ["SLACK_CHANNEL_ID"], "text": text},
        timeout=30,
    ).json()
    if not r.get("ok"):
        raise RuntimeError(f"Slack error: {r.get('error')}")


def main():
    state = json.load(open("state/selected.json"))
    vid = state["video_id"]
    versions = sorted(
        int(re.search(r"video_v(\d+)\.mp4", p).group(1))
        for p in glob.glob(f"state/{vid}/video_v*.mp4")
    )
    if not versions:
        post_to_slack("No video found to approve. Run Video Creator first.")
        raise SystemExit(1)

    wanted = os.environ.get("VERSION", "").strip()
    version = int(wanted) if wanted else versions[-1]
    if version not in versions:
        post_to_slack(f"Video version {version} does not exist. Available: {versions}")
        raise SystemExit(1)

    state["status"] = "VIDEO_APPROVED"
    state["approved_video_version"] = version
    with open("state/selected.json", "w") as f:
        json.dump(state, f, indent=2)

    post_to_slack(
        f"*Video approved:* `{vid}` version {version}\n"
        "YouTube publisher comes next."
    )


if __name__ == "__main__":
    main()
