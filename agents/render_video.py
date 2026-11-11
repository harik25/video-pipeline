import asyncio
import json
import os
import random
import subprocess
import textwrap

import edge_tts
from PIL import Image, ImageDraw, ImageEnhance, ImageFont

from broll import fetch_clip

W, H, FPS = 1080, 1920, 30
ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
FONTS_DIR = os.path.join(ROOT, "assets", "fonts")
FONT_FILE = os.path.join(FONTS_DIR, "Anton-Regular.ttf")
FONT_NAME = "Anton"
FALLBACK_FONT = "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf"
MUSIC_DIR = os.path.join(ROOT, "assets", "music")
FALLBACK_QUERY = "technology"

WHITE = "&HFFFFFF&"
HIGHLIGHT = "&H00DDFF&"  # ASS colours are BGR: this is a warm yellow

# Fill the 9:16 frame, darken slightly so captions stay readable, fixed fps.
SEGMENT_VF = (
    f"scale={W}:{H}:force_original_aspect_ratio=increase,crop={W}:{H},"
    f"setsar=1,fps={FPS},eq=brightness=-0.07:saturation=1.1"
)
FINAL_VIDEO = [
    "-c:v", "libx264", "-preset", "medium", "-crf", "23",
    "-maxrate", "6M", "-bufsize", "12M", "-pix_fmt", "yuv420p",
    "-r", str(FPS), "-movflags", "+faststart",
]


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


def font_path():
    return FONT_FILE if os.path.exists(FONT_FILE) else FALLBACK_FONT


# ---------- voice ----------

async def _tts(text, voice, rate, mp3_path):
    try:
        comm = edge_tts.Communicate(text, voice, rate=rate, boundary="WordBoundary")
    except TypeError:  # edge-tts older than 7 sends word boundaries by default
        comm = edge_tts.Communicate(text, voice, rate=rate)
    words = []
    with open(mp3_path, "wb") as f:
        async for chunk in comm.stream():
            if chunk["type"] == "audio":
                f.write(chunk["data"])
            elif chunk["type"] == "WordBoundary":
                start = chunk["offset"] / 1e7  # edge-tts uses 100 ns ticks
                words.append({"start": start,
                              "end": start + chunk["duration"] / 1e7,
                              "text": chunk["text"]})
    return words


def tts(text, voice, rate, mp3_path):
    """Write the voiceover to mp3_path and return word timings in seconds."""
    return asyncio.run(_tts(text, voice, rate, mp3_path))


def estimate_words(text, speech):
    """Fallback timings spread by character count, if TTS gave none."""
    words = text.split()
    chars = sum(len(w) for w in words) or 1
    out, t = [], 0.0
    for w in words:
        d = speech * len(w) / chars
        out.append({"start": t, "end": t + d, "text": w.strip(".,!?;:")})
        t += d
    return out


# ---------- visuals ----------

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
    font = ImageFont.truetype(font_path(), size)
    lines = textwrap.wrap(text, width=max_chars) or [text]
    d = ImageDraw.Draw(img)
    line_h = int(size * 1.2)
    y = y_center - len(lines) * line_h // 2
    for line in lines:
        w = d.textlength(line, font=font)
        d.text(((W - w) / 2, y), line, font=font, fill="white",
               stroke_width=max(3, size // 18), stroke_fill="black")
        y += line_h


def make_segment(src, is_image, mp3, total, out):
    """One scene: footage cropped to 9:16 plus its voiceover, exactly `total` long."""
    inp = ["-loop", "1", "-i", src] if is_image else ["-stream_loop", "-1", "-i", src]
    run(["ffmpeg", "-y", *inp, "-i", mp3,
         "-map", "0:v:0", "-map", "1:a:0", "-vf", SEGMENT_VF, "-af", "apad",
         "-t", f"{total:.3f}",
         "-c:v", "libx264", "-preset", "veryfast", "-crf", "20", "-pix_fmt", "yuv420p",
         "-c:a", "aac", "-b:a", "192k", "-ar", "44100", "-ac", "2", out])


# ---------- captions ----------

def ass_time(t):
    cs = int(round(max(t, 0) * 100))
    h, cs = divmod(cs, 360000)
    m, cs = divmod(cs, 6000)
    s, cs = divmod(cs, 100)
    return f"{h}:{m:02}:{s:02}.{cs:02}"


def esc(text):
    return text.replace("\\", "").replace("{", "(").replace("}", ")").replace("\n", " ")


def chunk_words(words, max_words=3, max_chars=18, max_gap=0.35):
    chunks, cur = [], []
    for w in words:
        if cur:
            joined = " ".join(x["text"] for x in cur + [w])
            if (len(cur) >= max_words or len(joined) > max_chars
                    or w["start"] - cur[-1]["end"] > max_gap):
                chunks.append(cur)
                cur = []
        cur.append(w)
    if cur:
        chunks.append(cur)
    return chunks


def caption_events(chunks):
    """2-3 words on screen at a time, the word being spoken in yellow."""
    events = []
    for ci, ch in enumerate(chunks):
        next_start = chunks[ci + 1][0]["start"] if ci + 1 < len(chunks) else None
        for wi, w in enumerate(ch):
            start = w["start"]
            if wi + 1 < len(ch):
                end = ch[wi + 1]["start"]
            else:
                end = w["end"] + 0.25
                if next_start is not None:
                    end = min(end, next_start)
            end = max(end, start + 0.05)
            parts = []
            for j, x in enumerate(ch):
                t = esc(x["text"].upper())
                parts.append(f"{{\\c{HIGHLIGHT}}}{t}{{\\c{WHITE}}}" if j == wi else t)
            pop = "{\\fscx85\\fscy85\\t(0,90,\\fscx100\\fscy100)}" if wi == 0 else ""
            events.append(f"Dialogue: 1,{ass_time(start)},{ass_time(end)},Caption,,0,0,0,,"
                          f"{pop}{' '.join(parts)}")
    return events


def build_ass(chunks, headlines, fs):
    cap, head = int(124 * fs), int(72 * fs)
    header = f"""[Script Info]
ScriptType: v4.00+
PlayResX: {W}
PlayResY: {H}
WrapStyle: 0
ScaledBorderAndShadow: yes

[V4+ Styles]
Format: Name, Fontname, Fontsize, PrimaryColour, SecondaryColour, OutlineColour, BackColour, Bold, Italic, Underline, StrikeOut, ScaleX, ScaleY, Spacing, Angle, BorderStyle, Outline, Shadow, Alignment, MarginL, MarginR, MarginV, Encoding
Style: Caption,{FONT_NAME},{cap},&H00FFFFFF,&H00FFFFFF,&H00000000,&H80000000,0,0,0,0,100,100,1,0,1,8,4,2,80,80,620,1
Style: Headline,{FONT_NAME},{head},&H00FFFFFF,&H00FFFFFF,&H40000000,&H00000000,0,0,0,0,100,100,0,0,3,18,0,8,110,110,250,1

[Events]
Format: Layer, Start, End, Style, Name, MarginL, MarginR, MarginV, Effect, Text
"""
    lines = [f"Dialogue: 0,{ass_time(a)},{ass_time(b)},Headline,,0,0,0,,{esc(t.upper())}"
             for a, b, t in headlines if t.strip()]
    return header + "\n".join(lines + caption_events(chunks)) + "\n"


# ---------- music ----------

def pick_music(plan):
    if float(plan.get("music_volume", 0.12)) <= 0 or not os.path.isdir(MUSIC_DIR):
        return None
    files = sorted(f for f in os.listdir(MUSIC_DIR)
                   if f.lower().endswith((".mp3", ".m4a", ".wav")))
    if not files:
        return None
    wanted = plan.get("music")
    name = wanted if wanted in files else random.Random(plan["video_id"]).choice(files)
    return os.path.join(MUSIC_DIR, name)


# ---------- thumbnail ----------

def save_thumbnail(frame_png, text, out_png):
    img = Image.open(frame_png).convert("RGB").resize((W, H))
    img = ImageEnhance.Brightness(img).enhance(0.55)
    draw_centered(img, text.upper(), 170, H // 2, 9)
    # YouTube rejects thumbnails over 2 MB, so shrink until it fits.
    for scale in (1.0, 0.75, 0.6, 0.5):
        img.resize((int(W * scale), int(H * scale))).save(out_png, optimize=True)
        if os.path.getsize(out_png) < 2_000_000:
            break


# ---------- main ----------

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
    used_ids, chunks, headlines, clips, warnings = set(), [], [], [], []
    t0 = 0.0

    for sc in plan["scenes"]:
        n = sc["scene"]
        mp3_p, mp4_p = f"{work}/s{n}.mp3", f"{work}/s{n}.mp4"

        words = tts(sc["narration"], plan["voice"], plan.get("rate", "+0%"), mp3_p)
        speech = duration(mp3_p)
        if not words:
            words = estimate_words(sc["narration"], speech)
            warnings.append(f"Scene {n}: estimated caption timing")
        total = speech + 0.3

        clip_p = f"{work}/clip{n}.mp4"
        info = fetch_clip([sc.get("broll_query"), FALLBACK_QUERY], total, used_ids, clip_p)
        if info:
            make_segment(clip_p, False, mp3_p, total, mp4_p)
            clips.append({"scene": n, **info})
        else:
            img_p = f"{work}/s{n}.png"
            gradient(*sc["bg"]).save(img_p)
            make_segment(img_p, True, mp3_p, total, mp4_p)
            warnings.append(f"Scene {n}: no stock clip, used plain background")

        seg = duration(mp4_p)  # real length keeps captions in sync
        chunks += chunk_words([{**w, "start": w["start"] + t0, "end": w["end"] + t0}
                               for w in words])
        if plan.get("show_headline", True):
            headlines.append((t0, t0 + seg, sc.get("screen_text", "")))
        t0 += seg

    with open(f"{work}/list.txt", "w") as f:
        for sc in plan["scenes"]:
            f.write(f"file 's{sc['scene']}.mp4'\n")
    run(["ffmpeg", "-y", "-f", "concat", "-safe", "0", "-i", "list.txt",
         "-c", "copy", "joined.mp4"], cwd=work)
    total_dur = duration(f"{work}/joined.mp4")

    with open(f"{work}/captions.ass", "w", encoding="utf-8") as f:
        f.write(build_ass(chunks, headlines, fs))
    fonts_rel = os.path.relpath(FONTS_DIR, work).replace("\\", "/")
    subs = f"subtitles=captions.ass:fontsdir={fonts_rel}"

    out = os.path.abspath(f"{d}/video_v{ver}.mp4")
    music = pick_music(plan)
    if music:
        vol = float(plan.get("music_volume", 0.12))
        fade = max(total_dur - 1.5, 0)
        graph = (
            "[0:a]asplit=2[voice][key];"
            f"[1:a]aformat=sample_rates=44100:channel_layouts=stereo,volume={vol},"
            f"afade=t=in:d=0.5,afade=t=out:st={fade:.2f}:d=1.5[bgm];"
            "[bgm][key]sidechaincompress=threshold=0.02:ratio=10:attack=15:release=350[duck];"
            "[voice][duck]amix=inputs=2:duration=first:normalize=0[a];"
            f"[0:v]{subs}[v]"
        )
        run(["ffmpeg", "-y", "-i", "joined.mp4", "-stream_loop", "-1", "-i", music,
             "-filter_complex", graph, "-map", "[v]", "-map", "[a]", *FINAL_VIDEO,
             "-c:a", "aac", "-b:a", "192k", "-t", f"{total_dur:.3f}", out], cwd=work)
    else:
        run(["ffmpeg", "-y", "-i", "joined.mp4", "-vf", subs, *FINAL_VIDEO,
             "-c:a", "copy", out], cwd=work)

    run(["ffmpeg", "-y", "-ss", "1", "-i", f"{work}/s{plan['scenes'][0]['scene']}.mp4",
         "-frames:v", "1", f"{work}/thumb_bg.png"])
    save_thumbnail(f"{work}/thumb_bg.png", script["thumbnail_text"],
                   f"{d}/thumbnail_v{ver}.png")

    info = probe(out)
    v = next(s for s in info["streams"] if s["codec_type"] == "video")
    has_audio = any(s["codec_type"] == "audio" for s in info["streams"])
    dur = float(info["format"]["duration"])
    if (v["width"], v["height"]) != (W, H):
        raise RuntimeError(f"Wrong size {v['width']}x{v['height']}")
    if not has_audio:
        raise RuntimeError("Video has no audio")
    if dur > 60:
        warnings.append(f"Longer than 60 seconds ({dur:.0f}s)")
    if dur < 20:
        warnings.append(f"Shorter than 20 seconds ({dur:.0f}s)")

    report = {
        "duration": round(dur, 1),
        "resolution": f"{W}x{H}",
        "voice": plan["voice"],
        "size_mb": round(os.path.getsize(out) / 1e6, 1),
        "music": os.path.basename(music) if music else None,
        "clips": clips,
        "warnings": warnings,
    }
    with open(f"{d}/video_v{ver}_report.json", "w") as f:
        json.dump(report, f, indent=2)


if __name__ == "__main__":
    main()
