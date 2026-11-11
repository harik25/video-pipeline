"""Find and download free stock footage from the Pixabay API."""
import json
import os
import time

import requests

SEARCH_URL = "https://pixabay.com/api/videos/"
HEADERS = {"User-Agent": "video-pipeline/1.0 (YouTube Shorts renderer)"}
# Pixabay asks for search results to be cached for 24 hours. The cache lives in
# state/ so the workflow commits it and re-renders reuse the same results.
CACHE_PATH = "state/broll_cache.json"
CACHE_SECONDS = 24 * 3600
TARGET_HEIGHT = 1920
MAX_BYTES = 150_000_000


def _load_cache():
    try:
        with open(CACHE_PATH) as f:
            cache = json.load(f)
    except (OSError, ValueError):
        return {}
    now = time.time()
    return {q: e for q, e in cache.items() if now - e.get("t", 0) < CACHE_SECONDS}


def _save_cache(cache):
    os.makedirs(os.path.dirname(CACHE_PATH), exist_ok=True)
    with open(CACHE_PATH, "w") as f:
        json.dump(cache, f)


def _search(query, api_key, cache):
    ckey = query.lower()
    if ckey in cache:
        return cache[ckey]["hits"]
    r = requests.get(
        SEARCH_URL,
        params={"key": api_key, "q": query[:100], "video_type": "film",
                "safesearch": "true", "per_page": 20},
        headers=HEADERS,
        timeout=30,
    )
    if r.status_code != 200:  # don't print the URL: it contains the key
        raise RuntimeError(f"Pixabay returned HTTP {r.status_code}: {r.text[:200]}")
    hits = [
        {"id": h["id"], "pageURL": h.get("pageURL"), "duration": h.get("duration", 0),
         "user": h.get("user"), "videos": h.get("videos", {})}
        for h in r.json().get("hits", [])
    ]
    cache[ckey] = {"t": time.time(), "hits": hits}
    _save_cache(cache)
    return hits


def _renditions(hit):
    return [
        v for v in (hit.get("videos") or {}).values()
        if v.get("url") and v.get("width") and v.get("height")
        and (v.get("size") or 0) <= MAX_BYTES
    ]


def _is_vertical(hit):
    return any(v["height"] > v["width"] for v in _renditions(hit))


def _best_rendition(hit):
    """Smallest file that is still at least 1920 px tall, so the 9:16 crop stays sharp."""
    rends = _renditions(hit)
    if not rends:
        return None
    sharp = [v for v in rends if v["height"] >= TARGET_HEIGHT]
    if sharp:
        return min(sharp, key=lambda v: v["width"] * v["height"])
    return max(rends, key=lambda v: v["width"] * v["height"])


def _variants(query):
    """Pixabay matches every word, so also try a shorter version of long queries."""
    words = query.split()
    out = [" ".join(words)]
    if len(words) > 2:
        out.append(" ".join(words[:2]))
    return out


def _download(url, dest):
    with requests.get(url, headers=HEADERS, stream=True, timeout=180) as r:
        r.raise_for_status()
        with open(dest, "wb") as f:
            for part in r.iter_content(chunk_size=1 << 20):
                f.write(part)


def fetch_clip(queries, min_seconds, used_ids, dest):
    """Try each query in order and download the first clip not used yet.

    Returns a dict describing the clip, or None when nothing was found
    (no API key, no results, or network errors).
    """
    key = os.environ.get("PIXABAY_API_KEY", "").strip()
    if not key:
        return None
    cache = _load_cache()
    for q in queries:
        if not q or not q.strip():
            continue
        for variant in _variants(q):
            try:
                hits = _search(variant, key, cache)
            except (requests.RequestException, RuntimeError) as e:
                msg = e if isinstance(e, RuntimeError) else type(e).__name__
                print(f"Pixabay search failed for {variant!r}: {msg}")
                continue
            fresh = [h for h in hits if h.get("id") not in used_ids]
            # Vertical clips first (less cropping), then clips long enough for the scene.
            fresh.sort(key=lambda h: (not _is_vertical(h),
                                      (h.get("duration") or 0) < min_seconds))
            for h in fresh:
                rend = _best_rendition(h)
                if not rend:
                    continue
                try:
                    _download(rend["url"], dest)
                except requests.RequestException as e:
                    print(f"Download failed for Pixabay video {h['id']}: {type(e).__name__}")
                    continue
                used_ids.add(h["id"])
                return {"source": "pixabay", "query": variant, "id": h["id"],
                        "url": h.get("pageURL"), "author": h.get("user")}
    return None
