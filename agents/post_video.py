import json
import os

import requests

TOKEN = os.environ["SLACK_BOT_TOKEN"]
CHANNEL = os.environ["SLACK_CHANNEL_ID"]
AUTH = {"Authorization": f"Bearer {TOKEN}"}


def post_text(text):
    r = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers=AUTH,
        json={"channel": CHANNEL, "text": text},
        timeout=30,
    ).json()
    if not r.get("ok"):
        raise RuntimeError(f"Slack error: {r.get('error')}")


def upload(path, title, comment):
    size = os.path.getsize(path)
    r = requests.post(
        "https://slack.com/api/files.getUploadURLExternal",
        headers=AUTH,
        data={"filename": os.path.basename(path), "length": size},
        timeout=30,
    ).json()
    if not r.get("ok"):
        raise RuntimeError(f"Slack error: {r.get('error')}")
    with open(path, "rb") as f:
        requests.post(r["upload_url"], data=f, timeout=300)
    c = requests.post(
        "https://slack.com/api/files.completeUploadExternal",
        headers=AUTH,
        json={
            "files": [{"id": r["file_id"], "title": title}],
            "channel_id": CHANNEL,
            "initial_comment": comment,
        },
        timeout=30,
    ).json()
    if not c.get("ok"):
        raise RuntimeError(f"Slack error: {c.get('error')}")


def main():
    vid = os.environ.get("VIDEO_ID")
    ver = os.environ.get("VERSION")
    if not (vid and ver):
        post_text("Video creator failed before rendering. Check the GitHub Actions log.")
        return
    d = f"state/{vid}"
    video = f"{d}/video_v{ver}.mp4"
    report_path = f"{d}/video_v{ver}_report.json"
    if not (os.path.exists(video) and os.path.exists(report_path)):
        post_text("Video creator failed. Check the GitHub Actions log.")
        return
    rep = json.load(open(report_path))
    comment = (
        f"*Video review* | `{vid}` | Version {ver}\n"
        f"Duration: {rep['duration']}s | {rep['resolution']} | "
        f"Voice: {rep['voice']} | {rep['size_mb']} MB\n"
    )
    if rep["warnings"]:
        comment += "Warnings: " + "; ".join(rep["warnings"]) + "\n"
    comment += (
        "To request changes: GitHub > Actions > Video Creator > Run workflow, and type your feedback.\n"
        "To approve: GitHub > Actions > Approve Video > Run workflow."
    )
    upload(video, f"{vid} v{ver}", comment)


if __name__ == "__main__":
    main()
