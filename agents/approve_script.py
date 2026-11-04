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
    )
    data = r.json()
    if not data.get("ok"):
        raise RuntimeError(f"Slack error: {data.get('error')}")


def main():
    with open("state/selected.json") as f:
        state = json.load(f)
    video_id = state["video_id"]

    versions = sorted(
        int(re.search(r"script_v(\d+)\.json", p).group(1))
        for p in glob.glob(f"state/{video_id}/script_v*.json")
    )
    if not versions:
        post_to_slack("No script found to approve. Run Script Writer first.")
        raise SystemExit(1)

    wanted = os.environ.get("VERSION", "").strip()
    version = int(wanted) if wanted else versions[-1]
    if version not in versions:
        post_to_slack(f"Script version {version} does not exist. Available: {versions}")
        raise SystemExit(1)

    state["status"] = "SCRIPT_APPROVED"
    state["approved_script_version"] = version
    with open("state/selected.json", "w") as f:
        json.dump(state, f, indent=2)

    post_to_slack(
        f"*Script approved:* `{video_id}` version {version}\n"
        "Video creator comes next."
    )


if __name__ == "__main__":
    main()
