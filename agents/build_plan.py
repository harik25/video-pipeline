import json
import os
import shutil

PALETTES = [
    ("#0f172a", "#1d4ed8"),
    ("#1e1b4b", "#7c3aed"),
    ("#052e16", "#16a34a"),
    ("#431407", "#ea580c"),
    ("#0c4a6e", "#0891b2"),
]


def main():
    state = json.load(open("state/selected.json"))
    vid = state["video_id"]
    script_version = state["approved_script_version"]
    prev = int(os.environ["PREV"])
    ver = int(os.environ["VERSION"])
    d = f"state/{vid}"
    out = f"{d}/video_plan_v{ver}.json"

    plan = None
    if prev > 0:
        old = json.load(open(f"{d}/video_plan_v{prev}.json"))
        if old.get("script_version") == script_version:
            shutil.copy(f"{d}/video_plan_v{prev}.json", out)
            plan = old

    if plan is None:
        script = json.load(open(f"{d}/script_v{script_version}.json"))
        plan = {
            "video_id": vid,
            "script_version": script_version,
            "voice": "en-US-AriaNeural",
            "rate": "+0%",
            "font_scale": 1.0,
            "scenes": [
                {
                    "scene": s["scene"],
                    "narration": s["narration"],
                    "screen_text": s["screen_text"],
                    "bg": list(PALETTES[i % len(PALETTES)]),
                }
                for i, s in enumerate(script["scenes"])
            ],
        }

    voice = os.environ.get("VOICE", "").strip()
    if voice and not voice.startswith("keep"):
        plan["voice"] = voice

    with open(out, "w") as f:
        json.dump(plan, f, indent=2)


if __name__ == "__main__":
    main()
