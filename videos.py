"""Summarise the newest video from each channel with Gemini (public videos only)."""
import json, os, re, time, datetime as dt
import requests, feedparser

CHANNELS = {"Arjun Pangu Market": "@ArjunPanguMarket", "Rupee Driver": "@RupeeDriver"}
IDS = {}  # if auto-detection fails, add e.g. {"@RupeeDriver": "UCxxxxxxxxxxxxxxxxxxxxxx"}
START = time.time()
BUDGET = 15 * 60  # stop starting new work after 15 minutes
MODELS = ["gemini-3.8-flash", "gemini-3.7-flash", "gemini-3.6-flash"]
MAX_NEW, MAX_AGE_DAYS, KEEP_DAYS = 1, 30, 30  # newest first; older days fill in over a few days  # keeps the free video allowance safe

PROMPT = """You are summarising one Tamil stock market video for a learning website. Watch the video and reply with JSON only:
{"headline": one English sentence,
 "tamil_summary": 2 to 3 sentences in Tamil,
 "key_points": 5 to 8 short English points,
 "stocks_in_news": [{"name": "stock or company", "note": "one short English sentence on the news or reason it was discussed"}],
 "nifty": {"support": [numbers], "resistance": [numbers], "comment": "short English text or empty"},
 "bank_nifty": {"support": [numbers], "resistance": [numbers], "comment": "short English text or empty"},
 "market_news": ["short English items about global cues, results, policy or events"]}
Rules: report only what the speaker said and use numbers exactly as spoken; use an empty list when none were given.
Do NOT include buy or sell calls, targets, stop-loss levels or trade set-ups, even if the speaker gives them.
If the video is not about the market, say so in the headline and leave the other fields empty."""

def channel_id(handle):
    if handle in IDS:
        return IDS[handle]
    r = requests.get(f"https://www.youtube.com/{handle}", timeout=30,
                     headers={"User-Agent": "Mozilla/5.0", "Accept-Language": "en"},
                     cookies={"CONSENT": "YES+1", "SOCS": "CAI"})
    for pattern in (r"channel_id=(UC[\w-]{22})", r'"channelId":"(UC[\w-]{22})"', r'"externalId":"(UC[\w-]{22})"'):
        m = re.search(pattern, r.text)
        if m:
            return m.group(1)
    return None

def analyse(url):
    body = {"contents": [{"parts": [{"file_data": {"file_uri": url}}, {"text": PROMPT}]}],
            "generationConfig": {"responseMimeType": "application/json"}}
    last = ""
    for model in MODELS:
        if time.time() - START > BUDGET:
            raise RuntimeError("time budget used 503 Timeout")
        r = None
        for wait in (60, None):
            try:
                r = requests.post(
                    f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent",
                    headers={"x-goog-api-key": os.environ["GEMINI_API_KEY"]}, json=body, timeout=420)
            except requests.exceptions.RequestException as e:
                last = f"{model}: {type(e).__name__}"
                print(last, "- trying the next model")
                r = None
                break
            if r.ok or r.status_code not in (429, 500, 503):
                break
            print(model, "busy or limited:", r.status_code)
            if wait:
                time.sleep(wait)
        if r is not None and r.ok:
            try:
                parts = r.json()["candidates"][0]["content"]["parts"]
                return json.loads("".join(p.get("text", "") for p in parts))
            except (ValueError, KeyError, IndexError) as e:
                last = f"{model}: unreadable answer ({type(e).__name__})"
                continue
        if r is not None:
            last = f"{model}: {r.status_code} {r.text[:400]}"
    raise RuntimeError(last or "No answer from Gemini")

now = dt.datetime.now(dt.timezone.utc)
state = json.load(open("videos.json")) if os.path.exists("videos.json") else {}
videos, failed = state.get("videos", []), state.get("failed", {})
done = {v["id"] for v in videos}
channels = []

for name, handle in CHANNELS.items():
    info = {"name": name, "handle": handle, "found": False}
    channels.append(info)
    try:
        cid = channel_id(handle)
        if not cid:
            print(name, "channel not found")
            continue
        info["found"] = True
        entries = feedparser.parse(f"https://www.youtube.com/feeds/videos.xml?channel_id={cid}").entries
        fresh = []
        for e in entries:
            vid = e.get("yt_videoid") or e.link.split("v=")[-1]
            when = dt.datetime(*e.published_parsed[:6], tzinfo=dt.timezone.utc)
            if (now - when).days <= MAX_AGE_DAYS and vid not in done and failed.get(vid, 0) < 3:
                fresh.append((vid, e.title, when))
        for vid, title, when in fresh[:MAX_NEW]:
            if time.time() - START > BUDGET:
                break
            try:
                result = analyse(f"https://www.youtube.com/watch?v={vid}")
                videos.append({"id": vid, "channel": name, "title": title, "published": when.isoformat(),
                               "link": f"https://www.youtube.com/watch?v={vid}", "analysis": result})
                print(name, "summarised:", title)
            except Exception as ex:
                if not any(k in str(ex) for k in ("503", "429", "500", "Timeout", "ConnectionError")):
                    failed[vid] = failed.get(vid, 0) + 1  # busy AI is not the video's fault: try again later
                print(name, vid, "failed:", str(ex)[:300])
    except Exception as ex:
        print(name, "failed:", ex)

cutoff = now - dt.timedelta(days=KEEP_DAYS)
videos = [v for v in videos if dt.datetime.fromisoformat(v["published"]) > cutoff]
videos.sort(key=lambda v: v["published"], reverse=True)
json.dump({"updated": now.isoformat(), "channels": channels, "videos": videos, "failed": failed},
          open("videos.json", "w"), ensure_ascii=False)
