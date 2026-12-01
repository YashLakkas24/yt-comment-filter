import os
import collections

from dotenv import load_dotenv
from googleapiclient.errors import HttpError
from googleapiclient.discovery import build

load_dotenv()
yt = build("youtube", "v3", developerKey=os.getenv("key"))

OUT_FILE = "video_ids.txt"
CATEGORIES = {"10": "music", "1": "movie"}
PAGES = 2
MIN_COMMENTS = 500
MAX_PER_COMMENTS = 3
MAX_PER_CHANNEL = 5
CHARTS = [
    ("IN", "10", "music"),
    ("IN", "1", "movie"),
    ("IN", "20", "gaming"),
]

LANGS = ("hi", "en")
PLAYLISTS = []

CHANNEL_HANDLES = [
    # ("@SomeIndianGamer", "gaming"),
    # ("@AnotherStreamer", "gaming"),
]


def from_charts():
    found = []
    for region, cat_id, label in CHARTS:
        token = None
        for _ in range(PAGES):
            try:
                resp = (
                    yt.videos()
                    .list(
                        part="snippet,statistics",
                        chart="mostPopular",
                        regionCode=region,
                        videoCategoryId=cat_id,
                        maxResults=50,
                        pageToken=token,
                    )
                    .execute()
                )
            except HttpError as e:
                print(f"skip chart {region}/{label}: HTTP {e.status_code}")
                break
            found += [(v, label) for v in resp["items"]]
            token = resp.get("nextPageToken")
            if not token:
                break
    return found


def resolve_handles():
    """Turn @handles into their 'uploads' playlist IDs."""
    playlists = []
    for handle, label in CHANNEL_HANDLES:
        try:
            resp = yt.channels().list(part="contentDetails", forHandle=handle).execute()
            uploads = resp["items"][0]["contentDetails"]["relatedPlaylists"]["uploads"]
            playlists.append((uploads, label))
        except (HttpError, KeyError, IndexError):
            print(f"skip handle {handle}: not found")
    return playlists


def from_playlists(playlists):
    found = []
    for playlist_id, label in playlists:
        token = None
        for _ in range(PAGES):
            try:
                resp = (
                    yt.playlistItems()
                    .list(
                        part="contentDetails",
                        playlistId=playlist_id,
                        maxResults=50,
                        pageToken=token,
                    )
                    .execute()
                )
            except HttpError as e:
                print(f"skip playlist {playlist_id}: HTTP {e.status_code}")
                break
            ids = [i["contentDetails"]["videoId"] for i in resp["items"]]
            if ids:  # fetch stats so we can filter by comment count
                details = (
                    yt.videos()
                    .list(part="snippet,statistics", id=",".join(ids))
                    .execute()
                )
                found += [(v, label) for v in details["items"]]
            token = resp.get("nextPageToken")
            if not token:
                break
    return found


def main():
    existing = set()
    if os.path.exists(OUT_FILE):
        with open(OUT_FILE, encoding="utf-8") as f:
            existing = {
                ln.split(",")[0].strip()
                for ln in f
                if ln.strip() and not ln.startswith("#")
            }

    candidates = from_charts() + from_playlists(PLAYLISTS + resolve_handles())

    per_channel = collections.Counter()
    new_lines = []
    for v, label in candidates:
        vid = v["id"]
        comments = int(v["statistics"].get("commentCount", 0))  # missing if disabled
        channel = v["snippet"]["channelId"]
        lang = (
            v["snippet"].get("defaultAudioLanguage")
            or v["snippet"].get("defaultLanguage")
            or ""
        ).lower()
        if lang and not lang.startswith(LANGS):
            continue  # tagged as another language (e.g. Tamil, Telugu)
        if (
            vid in existing
            or comments < MIN_COMMENTS
            or per_channel[channel] >= MAX_PER_CHANNEL
        ):
            continue
        existing.add(vid)
        per_channel[channel] += 1
        new_lines.append(f"{vid},{label}")
        print(f"{label:7} | {comments:>7} comments | {v['snippet']['title'][:60]}")

    with open(OUT_FILE, "a", encoding="utf-8") as f:
        f.write("\n".join(new_lines) + ("\n" if new_lines else ""))
    print(f"\nAdded {len(new_lines)} videos to {OUT_FILE}")


if __name__ == "__main__":
    main()
