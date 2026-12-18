#!/usr/bin/env python3
"""Kitchen Bite Club cloud publisher (runs on GitHub Actions, no PC needed).

Commands
  upload     Upload queued videos (queue/*.json without "yt_id") to YouTube as
             private with a scheduled publish time, set the cover, save yt_id.
  crosspost  For every queue item whose YouTube video is now PUBLIC and is not
             yet on Instagram / Facebook, publish it there once (Meta Graph API).
  audit      Daily checks; opens/updates a GitHub issue when something needs the
             owner. Report-only: never changes a video or post.

Secrets (GitHub > Settings > Secrets and variables > Actions):
  YT_CLIENT_ID, YT_CLIENT_SECRET, YT_REFRESH_TOKEN   YouTube (Google OAuth)
  META_PAGE_TOKEN                                    Facebook Page token with
      pages_manage_posts, pages_read_engagement, instagram_basic,
      instagram_content_publish
  (GITHUB_TOKEN is provided by Actions automatically.)
"""
import glob
import json
import os
import sys
import time
import datetime as dt

import requests

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
QUEUE = os.path.join(ROOT, "queue")
STATE = os.path.join(ROOT, "state", "published.json")
PAGES = "https://soorajsa85.github.io/kitchen-bite-club-media/"
IG_USER = os.environ.get("IG_USER_ID", "17841470460838209")
FB_PAGE = os.environ.get("FB_PAGE_ID", "1463334623535260")
GV = os.environ.get("META_API_VERSION", "v23.0")
GRAPH = f"https://graph.facebook.com/{GV}"
CHANNEL = "UC6GUfEbyJmZFWC9KREGu1rA"


def log(*a):
    print(*a, flush=True)


def load(path, default):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except FileNotFoundError:
        return default


def save(path, data):
    os.makedirs(os.path.dirname(path), exist_ok=True)
    with open(path, "w", encoding="utf-8") as f:
        json.dump(data, f, indent=1, ensure_ascii=False)
        f.write("\n")


def queue_items():
    out = []
    for p in sorted(glob.glob(os.path.join(QUEUE, "*.json"))):
        item = load(p, {})
        item["_path"] = p
        out.append(item)
    return out


def write_item(item):
    p = item.pop("_path")
    save(p, item)
    item["_path"] = p


# ---------------------------------------------------------------- YouTube
def yt_token():
    r = requests.post("https://oauth2.googleapis.com/token", data={
        "client_id": os.environ["YT_CLIENT_ID"],
        "client_secret": os.environ["YT_CLIENT_SECRET"],
        "refresh_token": os.environ["YT_REFRESH_TOKEN"],
        "grant_type": "refresh_token"}, timeout=30)
    r.raise_for_status()
    return r.json()["access_token"]


def yt_status(tok, ids):
    if not ids:
        return {}
    r = requests.get("https://www.googleapis.com/youtube/v3/videos", params={
        "part": "status,snippet,statistics", "id": ",".join(ids)},
        headers={"Authorization": f"Bearer {tok}"}, timeout=30)
    r.raise_for_status()
    return {v["id"]: v for v in r.json().get("items", [])}


def cmd_upload():
    items = [i for i in queue_items() if not i.get("yt_id")]
    if not items:
        log("upload: nothing queued")
        return
    tok = yt_token()
    for it in items:
        video = os.path.join(ROOT, it["video"])
        if not os.path.exists(video):
            log(f"upload: {it['slug']}: video file {it['video']} missing, skipped")
            continue
        status = {"privacyStatus": "private", "selfDeclaredMadeForKids": False,
                  "containsSyntheticMedia": bool(it.get("synthetic", False))}
        pa = it.get("publishAt")
        if pa:
            when = dt.datetime.fromisoformat(pa.replace("Z", "+00:00"))
            if when > dt.datetime.now(dt.timezone.utc) + dt.timedelta(minutes=15):
                status["publishAt"] = when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            else:
                status = {**status, "privacyStatus": "public"}
        meta = {"snippet": {"title": it["title"][:100], "description": it.get("description", "")[:4990],
                            "tags": it.get("tags", []), "categoryId": "26",
                            "defaultLanguage": "en", "defaultAudioLanguage": "en"},
                "status": status}
        size = os.path.getsize(video)
        init = requests.post(
            "https://www.googleapis.com/upload/youtube/v3/videos?uploadType=resumable&part=snippet,status",
            headers={"Authorization": f"Bearer {tok}", "Content-Type": "application/json; charset=UTF-8",
                     "X-Upload-Content-Type": "video/mp4", "X-Upload-Content-Length": str(size)},
            data=json.dumps(meta), timeout=60)
        init.raise_for_status()
        with open(video, "rb") as f:
            up = requests.put(init.headers["Location"], data=f,
                              headers={"Content-Type": "video/mp4"}, timeout=1800)
        up.raise_for_status()
        vid = up.json()["id"]
        it["yt_id"] = vid
        it["uploaded_at"] = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")
        cover = it.get("cover")
        if cover and os.path.exists(os.path.join(ROOT, cover)):
            with open(os.path.join(ROOT, cover), "rb") as f:
                t = requests.post("https://www.googleapis.com/upload/youtube/v3/thumbnails/set",
                                  params={"videoId": vid}, data=f,
                                  headers={"Authorization": f"Bearer {tok}", "Content-Type": "image/jpeg"},
                                  timeout=120)
            log(f"upload: thumbnail {'ok' if t.ok else 'failed ' + t.text[:200]}")
        write_item(it)
        log(f"upload: {it['slug']} -> https://youtube.com/shorts/{vid} ({status['privacyStatus']}"
            f"{', goes public ' + status['publishAt'] if 'publishAt' in status else ''})")


# ---------------------------------------------------------------- Meta
_PAGE_TOKEN = None


def meta_token():
    """Page token for the Kitchen Bite Club Page. META_PAGE_TOKEN may hold either the
    Page token itself or the long-lived user token; in the latter case the Page token
    is looked up from it (both never expire)."""
    global _PAGE_TOKEN
    if _PAGE_TOKEN:
        return _PAGE_TOKEN
    tok = os.environ["META_PAGE_TOKEN"].strip()
    r = requests.get(f"{GRAPH}/me/accounts", params={"fields": "id,access_token", "access_token": tok},
                     timeout=30)
    if r.ok:
        for a in r.json().get("data", []):
            if a.get("id") == FB_PAGE and a.get("access_token"):
                _PAGE_TOKEN = a["access_token"]
                log("meta: using Page token derived from the saved user token")
                return _PAGE_TOKEN
    _PAGE_TOKEN = tok  # already a Page token
    return _PAGE_TOKEN


def graph(method, path, **params):
    params["access_token"] = meta_token()
    r = requests.request(method, f"{GRAPH}/{path}", data=params if method == "POST" else None,
                         params=None if method == "POST" else params, timeout=120)
    if not r.ok:
        raise RuntimeError(f"Meta {method} {path}: {r.status_code} {r.text[:300]}")
    return r.json()


def live_captions():
    """Captions already live, so nothing is ever posted twice."""
    ig = graph("GET", f"{IG_USER}/media", fields="caption", limit=50).get("data", [])
    fb = graph("GET", f"{FB_PAGE}/posts", fields="message", limit=50).get("data", [])
    return (" ".join(x.get("caption", "") for x in ig), " ".join(x.get("message", "") for x in fb))


def ig_post(url, caption):
    c = graph("POST", f"{IG_USER}/media", media_type="REELS", video_url=url,
              caption=caption, share_to_feed="true")["id"]
    for _ in range(60):  # up to ~10 min while Instagram processes the video
        st = graph("GET", c, fields="status_code").get("status_code")
        if st == "FINISHED":
            return graph("POST", f"{IG_USER}/media_publish", creation_id=c)["id"]
        if st in ("ERROR", "EXPIRED"):
            raise RuntimeError(f"Instagram processing {st}")
        time.sleep(10)
    raise RuntimeError("Instagram processing timed out")


def fb_post(url, description):
    s = graph("POST", f"{FB_PAGE}/video_reels", upload_phase="start")
    vid = s["video_id"]
    up = requests.post(f"https://rupload.facebook.com/video-upload/{GV}/{vid}",
                       headers={"Authorization": f"OAuth {meta_token()}", "file_url": url}, timeout=300)
    if not up.ok:
        raise RuntimeError(f"Facebook upload: {up.status_code} {up.text[:300]}")
    graph("POST", f"{FB_PAGE}/video_reels", upload_phase="finish", video_id=vid,
          video_state="PUBLISHED", description=description)
    return vid


def caption_for(it, platform):
    link = f"youtube.com/shorts/{it['yt_id']}"
    body = it.get("caption") or it["title"]
    if platform == "ig":
        tail = f"Made it? Share a photo and tag @kitchenbite.club — we'd love to see your version!\n\n▶️ Watch on YouTube: {link} (link in bio)"
    else:
        tail = f"Made it? Share a photo and tag Kitchen Bite Club — we'd love to see your version!\n\n▶️ Watch on YouTube: https://{link}"
    credits = ("\n\n" + it["credits"]) if it.get("credits") else ""
    tags = " ".join(it.get("hashtags", ["#vegetarianrecipes", "#kitchenbiteclub"]))
    return f"{body}\n\n{tail}{credits}\n\n{tags}"


def cmd_crosspost():
    state = load(STATE, {"posted": {}})
    items = [i for i in queue_items() if i.get("yt_id") and not i.get("skip_crosspost")]
    todo = [i for i in items if not (state["posted"].get(i["yt_id"], {}).get("ig")
                                     and state["posted"].get(i["yt_id"], {}).get("fb"))]
    if not todo:
        log("crosspost: nothing new")
        return
    tok = yt_token()
    yt = yt_status(tok, [i["yt_id"] for i in todo])
    ready = [i for i in todo if yt.get(i["yt_id"], {}).get("status", {}).get("privacyStatus") == "public"]
    # Same-hour posting: if nothing is public yet but a queued Short is scheduled to go
    # public within WAIT_MIN minutes, wait for it (GitHub jobs may run up to 6 h).
    wait_min = int(os.environ.get("WAIT_MIN", "0"))
    if not ready and wait_min:
        now = dt.datetime.now(dt.timezone.utc)
        due = []
        for i in todo:
            pa = yt.get(i["yt_id"], {}).get("status", {}).get("publishAt")
            if pa:
                when = dt.datetime.fromisoformat(pa.replace("Z", "+00:00"))
                if now < when <= now + dt.timedelta(minutes=wait_min):
                    due.append(when)
        if due:
            first = min(due)
            secs = (first - now).total_seconds() + 120
            log(f"crosspost: waiting {int(secs // 60)} min for release at {first:%H:%M} UTC")
            time.sleep(secs)
            for _ in range(10):  # YouTube can take a few minutes to flip to public
                yt = yt_status(yt_token(), [i["yt_id"] for i in todo])
                ready = [i for i in todo if yt.get(i["yt_id"], {}).get("status", {}).get("privacyStatus") == "public"]
                if ready:
                    break
                time.sleep(60)
    if not ready:
        log("crosspost: nothing public yet")
        return
    ig_live, fb_live = live_captions()
    problems = []
    for it in ready:
        rec = state["posted"].setdefault(it["yt_id"], {"title": it["title"]})
        url = PAGES + it["video"]
        for plat, live, fn in (("ig", ig_live, ig_post), ("fb", fb_live, fb_post)):
            if rec.get(plat):
                continue
            if it["yt_id"] in live:
                rec[plat] = "already-live"
                continue
            try:
                rec[plat] = fn(url, caption_for(it, plat))
                log(f"crosspost: {it['slug']} -> {plat} {rec[plat]}")
            except Exception as e:  # keep going with the other platform
                problems.append(f"{it['slug']} {plat}: {e}")
                log(f"crosspost: {it['slug']} {plat} FAILED: {e}")
        save(STATE, state)
    if problems:
        open_issue("Cross-post problem", "\n".join(f"- {p}" for p in problems))


# ---------------------------------------------------------------- audit
def open_issue(title, body):
    repo, gh = os.environ.get("GITHUB_REPOSITORY"), os.environ.get("GITHUB_TOKEN")
    if not (repo and gh):
        log(f"ISSUE (not filed, no GITHUB_TOKEN): {title}\n{body}")
        return
    h = {"Authorization": f"Bearer {gh}", "Accept": "application/vnd.github+json"}
    full = f"[KBC] {title}"
    existing = requests.get(f"https://api.github.com/repos/{repo}/issues",
                            params={"state": "open", "labels": "kbc-bot"}, headers=h, timeout=30).json()
    for i in existing if isinstance(existing, list) else []:
        if i["title"] == full:
            requests.post(i["comments_url"], json={"body": body}, headers=h, timeout=30)
            return
    # one open audit issue at a time: close yesterday's when today's opens
    for i in existing if isinstance(existing, list) else []:
        if i["title"].startswith("[KBC] Daily audit"):
            requests.patch(i["url"], json={"state": "closed", "state_reason": "completed"}, headers=h, timeout=30)
    requests.post(f"https://api.github.com/repos/{repo}/issues",
                  json={"title": full, "body": body, "labels": ["kbc-bot"]}, headers=h, timeout=30)


def meta_health():
    """Read-only Meta check. Returns problem rows (never posts anything)."""
    if not os.environ.get("META_PAGE_TOKEN"):
        return [("Facebook/Instagram", "META_PAGE_TOKEN secret is missing", "Add it in repo Settings > Secrets")]
    rows = []
    try:
        page = graph("GET", FB_PAGE, fields="name")
        ig = graph("GET", IG_USER, fields="username")
        graph("GET", f"{FB_PAGE}/posts", fields="id", limit=1)  # needs a real Page token
        log(f"meta: page '{page.get('name')}' and Instagram @{ig.get('username')} reachable")
        tok = meta_token()
        d = requests.get(f"{GRAPH}/debug_token", params={"input_token": tok, "access_token": tok},
                         timeout=30).json().get("data", {})
        now = time.time()
        for key, what in (("expires_at", "Token"), ("data_access_expires_at", "Data access")):
            t = d.get(key) or 0
            if t:
                days = int((t - now) / 86400)
                log(f"meta: {what} expires in {days} days")
                if days < 21:
                    rows.append(("Facebook/Instagram", f"{what} expires in {days} days",
                                 "Re-run Graph API Explorer > Generate Access Token for Kitchen Bite Club Publisher, then refresh META_PAGE_TOKEN"))
            elif key == "expires_at":
                log("meta: token never expires")
        if not d.get("is_valid", True):
            rows.append(("Facebook/Instagram", "Meta token is no longer valid", "Create a new Page token"))
    except Exception as e:  # report, don't crash the audit
        rows.append(("Facebook/Instagram", f"Meta check failed: {str(e)[:150]}", "Check META_PAGE_TOKEN"))
    return rows


def cmd_metacheck():
    rows = meta_health()
    for r in rows:
        log(" | ".join(r))
    if rows:
        sys.exit(1)
    log("metacheck: all green")


def cmd_audit():
    tok = yt_token()
    up = requests.get("https://www.googleapis.com/youtube/v3/channels",
                      params={"part": "contentDetails", "id": CHANNEL},
                      headers={"Authorization": f"Bearer {tok}"}, timeout=30).json()
    pl = up["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
    ids = [x["contentDetails"]["videoId"] for x in requests.get(
        "https://www.googleapis.com/youtube/v3/playlistItems",
        params={"part": "contentDetails", "playlistId": pl, "maxResults": 50},
        headers={"Authorization": f"Bearer {tok}"}, timeout=30).json().get("items", [])]
    vids = yt_status(tok, ids)
    state = load(STATE, {"posted": {}})
    queued = {i["yt_id"]: i for i in queue_items() if i.get("yt_id")}
    rows = []
    banned = ("egg ", "eggs", "chicken", "beef", "pork", "bacon", "fish ", "prawn", "shrimp", "gelatin", "lamb")
    for vid, v in vids.items():
        s, st, sn = v.get("status", {}), v.get("statistics", {}), v.get("snippet", {})
        live = s.get("privacyStatus") == "public" or s.get("publishAt")
        if not live:
            continue
        t = sn.get("title", "")
        d = (sn.get("description", "") + " ").lower()
        # label-check tips ("some yoghurts contain gelatine") are advice, not ingredients
        d = "\n".join(l for l in d.split("\n") if "label" not in l)
        if queued.get(vid, {}).get("synthetic") and not s.get("containsSyntheticMedia"):
            rows.append((t, "Realistic AI visuals but YouTube's 'Altered or synthetic' is No",
                         "Owner decides: YouTube requires disclosure of realistic AI content"))
        if any(b in d.replace("egg-free", "").replace("eggless", "") for b in banned):
            rows.append((t, "Description mentions a non-vegetarian or egg ingredient", "Check wording"))
        if s.get("madeForKids"):
            rows.append((t, "Marked 'Made for kids'", "Set to No (cooking for adults)"))
        if len(sn.get("title", "")) > 100 or d.count("#") > 15:
            rows.append((t, "Title too long or more than 15 hashtags", "Trim"))
        if s.get("privacyStatus") == "public" and vid in queued and not (
                state["posted"].get(vid, {}).get("ig") and state["posted"].get(vid, {}).get("fb")):
            rows.append((t, "Public on YouTube but not yet on Instagram/Facebook", "Check the cross-post run"))
    rows += meta_health()
    if rows:
        body = "| Video | Issue | Suggested fix |\n|---|---|---|\n" + "\n".join(
            f"| {a} | {b} | {c} |" for a, b, c in rows)
        body += "\n\nAlso check YouTube Studio > Dashboard for copyright claims or strikes (the API cannot read them)."
        open_issue(f"Daily audit {dt.date.today()}", body)
        log(body)
    else:
        log("audit: all green")


if __name__ == "__main__":
    {"upload": cmd_upload, "crosspost": cmd_crosspost, "audit": cmd_audit, "metacheck": cmd_metacheck}[sys.argv[1]]()
