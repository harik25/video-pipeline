import asyncio
import json
import os
import subprocess
import textwrap

import edge_tts
from PIL import Image, ImageDraw, ImageFont

W, H = 1080, 1920
FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"


def run(cmd, cwd=None):
    p = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True)
    if p.returncode != 0:
        raise RuntimeError(p.stderr[-800:])


def probe(path):
    out = subprocess.check_output(
        ["ffprobe", "-v", "error", "-print_format", "json",
         "-show_streams", "-show_format", path]
    )
    return json.loads(out)


def duration(path):
    return float(probe(path)["format"]["duration"])


def hex2rgb(h):
    h = h.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def gradient(c1, c2):
    top, bot = hex2rgb(c1), hex2rgb(c2)
    img = Image.new("RGB", (W, H))
    d = ImageDraw.Draw(img)
    for y in range(H):
        t = y / (H - 1)
        d.line([(0, y), (W, y)],
               fill=tuple(int(top[i] + (bot[i] - top[i]) * t) for i in range(3)))
    return img


def draw_centered(img, text, size, y_center, max_chars):
    font = ImageFont.truetype(FONT, size)
    lines = textwrap.wrap(text, width=max_chars) or [text]
    d = ImageDraw.Draw(img)
    line_h = int(size * 1.25)
    y = y_center - len(lines) * line_h // 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((W - w) / 2, y), line, font=font, fill="white",
               stroke_width=3, stroke_fill="black")
        y += line_h


def srt_time(t):
    ms = int(round(t * 1000))
    h, ms = divmod(ms, 3600000)
    m, ms = divmod(ms, 60000)
    s, ms = divmod(ms, 1000)
    return f"{h:02}:{m:02}:{s:02},{ms:03}"


def build_srt(infos):
    lines, idx, t0 = [], 1, 0.0
    for narration, speech, total in infos:
        words = narration.split()
        chunks = [" ".join(words[i:i + 4]) for i in range(0, len(words), 4)]
        chars = sum(len(c) for c in chunks) or 1
        t = t0
        for c in chunks:
            d = speech * len(c) / chars
            lines += [str(idx), f"{srt_time(t)} --> {srt_time(t + d)}", c, ""]
            idx += 1
            t += d
        t0 += total
    return "\n".join(lines)


def main():
    state = json.load(open("state/selected.json"))
    vid = state["video_id"]
    ver = int(os.environ["VERSION"])
    d = f"state/{vid}"
    plan = json.load(open(f"{d}/video_plan_v{ver}.json"))
    script = json.load(open(f"{d}/script_v{plan['script_version']}.json"))
    fs = float(plan.get("font_scale", 1.0))

    work = os.path.abspath(f"work_{ver}")
    os.makedirs(work, exist_ok=True)
    infos = []

    for sc in plan["scenes"]:
        n = sc["scene"]
        img_p, mp3_p, mp4_p = f"{work}/s{n}.png", f"{work}/s{n}.mp3", f"{work}/s{n}.mp4"

        img = gradient(*sc["bg"])
        draw_centered(img, sc["screen_text"].upper(), int(110 * fs), 760,
                      max(5, int(11 / fs)))
        img.save(img_p)

        asyncio.run(
            edge_tts.Communicate(sc["narration"], plan["voice"],
                                 rate=plan.get("rate", "+0%")).save(mp3_p)
        )
        speech = duration(mp3_p)
        total = speech + 0.3
        run(["ffmpeg", "-y", "-loop", "1", "-i", img_p, "-i", mp3_p,
             "-c:v", "libx264", "-tune", "stillimage", "-pix_fmt", "yuv420p",
             "-r", "30", "-af", "apad", "-c:a", "aac", "-b:a", "192k",
             "-ar", "44100", "-ac", "2", "-t", f"{total:.3f}", mp4_p])
        infos.append((sc["narration"], speech, total))

    with open(f"{work}/list.txt", "w") as f:
        for sc in plan["scenes"]:
            f.write(f"file 's{sc['scene']}.mp4'\n")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-c", "copy", "joined.mp4"], cwd=work)

    with open(f"{work}/captions.srt", "w") as f:
        f.write(build_srt(infos))

    style = (
        f"FontName=DejaVu Sans,Bold=1,FontSize={int(13 * fs)},"
        "PrimaryColour=&H00FFFFFF&,OutlineColour=&H00000000&,"
        "BorderStyle=1,Outline=3,Shadow=0,Alignment=2,MarginV=60"
    )
    out = os.path.abspath(f"{d}/video_v{ver}.mp4")
    run(["ffmpeg", "-y", "-i", "joined.mp4",
         "-vf", f"subtitles=captions.srt:force_style='{style}'",
         "-c:v", "libx264", "-pix_fmt", "yuv420p", "-r", "30", "-c:a", "copy", out],
        cwd=work)

    thumb = gradient(*plan["scenes"][0]["bg"])
    draw_centered(thumb, script["thumbnail_text"].upper(), 150, H // 2, 8)
    thumb.save(f"{d}/thumbnail_v{ver}.png")

    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    dur = float(info["format"]["duration"])
    if (v["width"], v["height"]) != (W, H):
        raise RuntimeError(f"Wrong size {v['width']}x{v['height']}")
    if not has_audio:
        raise RuntimeError("Video has no audio")
    warnings = []
    if dur > 60:
        warnings.append(f"Longer than 60 seconds ({dur:.0f}s)")
    if dur < 20:
        warnings.append(f"Shorter than 20 seconds ({dur:.0f}s)")

    report = {
        "duration": round(dur, 1),
        "resolution": f"{W}x{H}",
        "voice": plan["voice"],
        "size_mb": round(os.path.getsize(out) / 1e6, 1),
        "warnings": warnings,
    }
    with open(f"{d}/video_v{ver}_report.json", "w") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
