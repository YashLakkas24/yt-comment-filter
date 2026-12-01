import os
import csv
import hashlib
from datetime import datetime, timezone

from dotenv import load_dotenv
from googleapiclient.discovery import build
from googleapiclient.errors import HttpError

load_dotenv()
yt = build("youtube", "v3", developerKey=os.getenv("key"))

IDS_FILE = "video_ids.txt"
OUT_FILE = "data/raw_comments.csv"
PER_ORDER = 500  # comments per ordering per video
ORDERS = ["relevance", "time"]  # Top + Newest
FIELDS = [
    "comment_id",
    "video_id",
    "channel_id",
    "video_title",
    "video_published_at",
    "category",
    "order",
    "text",
    "like_count",
    "reply_count",
    "published_at",
    "author_hash",
    "fetched_at",
]


def get_video_meta(video_id):
    """One cheap call (1 quota unit) for title / channel / upload date."""
    resp = yt.videos().list(part="snippet", id=video_id).execute()
    if not resp["items"]:
        return None
    sn = resp["items"][0]["snippet"]
    return {
        "channel_id": sn["channelId"],
        "video_title": sn["title"],
        "video_published_at": sn["publishedAt"],
    }


def hash_author(snippet):
    """Pseudonymous author id (no username stored). Lets us spot one account spamming."""
    cid = (snippet.get("authorChannelId") or {}).get("value")
    return hashlib.sha256(cid.encode()).hexdigest()[:12] if cid else ""


def fetch_comments(video_id, category, meta, order, limit):
    """Page through commentThreads until `limit` comments or no more pages."""
    rows, token = [], None
    fetched_at = datetime.now(timezone.utc).isoformat()
    while len(rows) < limit:
        resp = (
            yt.commentThreads()
            .list(
                part="snippet",
                videoId=video_id,
                maxResults=100,
                order=order,
                textFormat="plainText",
                pageToken=token,
            )
            .execute()
        )
        for item in resp["items"]:
            top = item["snippet"]["topLevelComment"]
            s = top["snippet"]
            rows.append(
                {
                    "comment_id": top["id"],
                    "video_id": video_id,
                    "channel_id": meta["channel_id"],
                    "video_title": meta["video_title"],
                    "video_published_at": meta["video_published_at"],
                    "category": category,
                    "order": order,
                    "text": s["textDisplay"].replace("\r", " ").strip(),
                    "like_count": s["likeCount"],
                    "reply_count": item["snippet"]["totalReplyCount"],
                    "published_at": s["publishedAt"],
                    "author_hash": hash_author(s),
                    "fetched_at": fetched_at,
                }
            )
        token = resp.get("nextPageToken")
        if not token:
            break
    return rows[:limit]


def load_existing():
    """Return (seen comment_ids, already-collected video_ids) from the CSV."""
    seen_comments, done_videos = set(), set()
    if os.path.exists(OUT_FILE):
        with open(OUT_FILE, newline="", encoding="utf-8") as f:
            reader = csv.DictReader(f)
            if reader.fieldnames != FIELDS:
                raise SystemExit(
                    f"{OUT_FILE} has an older column layout. "
                    "Rename or delete it and run again."
                )
            for r in reader:
                seen_comments.add(r["comment_id"])
                done_videos.add(r["video_id"])
    return seen_comments, done_videos


def main():
    os.makedirs(os.path.dirname(OUT_FILE), exist_ok=True)
    seen_comments, done_videos = load_existing()
    new_file = not os.path.exists(OUT_FILE)

    with open(IDS_FILE, encoding="utf-8") as f:
        videos = [
            ln.strip().split(",") for ln in f if ln.strip() and not ln.startswith("#")
        ]

    with open(OUT_FILE, "a", newline="", encoding="utf-8") as out:
        writer = csv.DictWriter(out, fieldnames=FIELDS)
        if new_file:
            writer.writeheader()

        for video_id, category in videos:
            if video_id in done_videos:
                print(f"skip {video_id} (already collected)")
                continue
            added = 0
            try:
                meta = get_video_meta(video_id)
                if meta is None:
                    print(f"skip {video_id}: video not found")
                    continue
                for order in ORDERS:
                    for row in fetch_comments(
                        video_id, category, meta, order, PER_ORDER
                    ):
                        if row["comment_id"] in seen_comments:
                            continue  # same comment appeared in both orderings
                        seen_comments.add(row["comment_id"])
                        writer.writerow(row)
                        added += 1
                out.flush()
                print(
                    f"{video_id} [{category}] {meta['video_title'][:40]}: +{added} comments"
                )
            except HttpError as e:
                reason = e.error_details[0].get("reason", "") if e.error_details else ""
                if reason in ("quotaExceeded", "dailyLimitExceeded"):
                    print("Quota exhausted. Try again tomorrow.")
                    break
                print(
                    f"skip {video_id}: {reason or e.status_code}"
                )  # e.g. commentsDisabled


if __name__ == "__main__":
    main()
