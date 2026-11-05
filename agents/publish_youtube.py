import json
import os
import sys

import requests
from google.oauth2.credentials import Credentials
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError
from googleapiclient.http import MediaFileUpload


def post_to_slack(text):
    r = requests.post(
        "https://slack.com/api/chat.postMessage",
        headers={"Authorization": f"Bearer {os.environ['SLACK_BOT_TOKEN']}"},
        json={"channel": os.environ["SLACK_CHANNEL_ID"], "text": text},
        timeout=30,
    ).json()
    if not r.get("ok"):
        raise RuntimeError(f"Slack error: {r.get('error')}")


def clean_tags(tags):
    out, total = [], 0
    for t in tags:
        t = str(t).replace("<", "").replace(">", "").strip()
        if t and total + len(t) + 1 <= 450:
            out.append(t)
            total += len(t) + 1
    return out


def main():
    state = json.load(open("state/selected.json"))

    if state.get("status") != "VIDEO_APPROVED":
        post_to_slack("Upload blocked: the video is not approved. Run Approve Video first.")
        sys.exit(1)
    if state.get("youtube_video_id"):
        post_to_slack(
            "Upload blocked: this video was already uploaded "
            f"(https://youtu.be/{state['youtube_video_id']})."
        )
        sys.exit(1)

    vid = state["video_id"]
    ver = state["approved_video_version"]
    sver = state["approved_script_version"]
    d = f"state/{vid}"
    video_path = f"{d}/video_v{ver}.mp4"
    thumb_path = f"{d}/thumbnail_v{ver}.png"
    script = json.load(open(f"{d}/script_v{sver}.json"))

    n = int(os.environ.get("TITLE_NUMBER", "1") or 1)
    titles = script["titles"]
    title = titles[n - 1] if 1 <= n <= len(titles) else titles[0]
    title = title[:100]
    description = f"{script['description']}\n\n#Shorts #AI"
    privacy = os.environ.get("PRIVACY", "private")

    creds = Credentials(
        token=None,
        refresh_token=os.environ["YOUTUBE_REFRESH_TOKEN"],
        client_id=os.environ["YOUTUBE_CLIENT_ID"],
        client_secret=os.environ["YOUTUBE_CLIENT_SECRET"],
        token_uri="https://oauth2.googleapis.com/token",
        scopes=["https://www.googleapis.com/auth/youtube.upload"],
    )
    yt = build("youtube", "v3", credentials=creds, cache_discovery=False)

    body = {
        "snippet": {
            "title": title,
            "description": description,
            "tags": clean_tags(script.get("tags", [])),
            "categoryId": "28",
        },
        "status": {
            "privacyStatus": privacy,
            "selfDeclaredMadeForKids": False,
        },
    }

    try:
        request = yt.videos().insert(
            part="snippet,status",
            body=body,
            media_body=MediaFileUpload(
                video_path, mimetype="video/mp4", resumable=True, chunksize=-1
            ),
        )
        response = None
        while response is None:
            _, response = request.next_chunk(num_retries=3)
        youtube_id = response["id"]
    except Exception as e:
        post_to_slack(f"YouTube upload failed: `{str(e)[:400]}`. Check the GitHub Actions log.")
        raise

    state["youtube_video_id"] = youtube_id
    state["youtube_url"] = f"https://youtu.be/{youtube_id}"
    state["youtube_privacy"] = privacy
    state["status"] = "UPLOADED"
    with open("state/selected.json", "w") as f:
        json.dump(state, f, indent=2)

    thumb_note = "set"
    try:
        yt.thumbnails().set(
            videoId=youtube_id,
            media_body=MediaFileUpload(thumb_path, mimetype="image/png"),
        ).execute()
    except HttpError as e:
        thumb_note = f"not set (HTTP {e.resp.status}; custom thumbnails need a verified channel)"
    except Exception as e:
        thumb_note = f"not set ({str(e)[:100]})"

    post_to_slack(
        f"*Upload successful* | `{vid}`\n"
        f"Title: {title}\n"
        f"Visibility: {privacy}\n"
        f"Thumbnail: {thumb_note}\n"
        f"https://youtu.be/{youtube_id}"
    )


if __name__ == "__main__":
    main()
