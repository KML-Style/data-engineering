import argparse
import os
from datetime import datetime, timezone
from ingest.youtube import bronze_db as mongo

def now():
    return datetime.now(timezone.utc).isoformat()

def duration_error(metadata, args):
    duration = metadata.get("duration_seconds") or 0
    if duration < args.min_duration:
        return f"too short ({duration}s)"
    if duration > args.max_duration:
        return f"too long ({duration}s)"
    return None

def add_link(db, video_id, link):
    """Attach one more match to a video already stored (no duplicate for the same fixture)."""
    result = db[mongo.VIDEOS].update_one(
        {"video_id": video_id, "links.fixture_id": {"$ne": link["fixture_id"]}},
        {"$push": {"links": link}},
    )
    if result.modified_count:
        return True
    return db[mongo.VIDEOS].find_one(
        {"video_id": video_id, "links.fixture_id": link["fixture_id"]},
        {"_id": 1},
    ) is not None


def parse_args(argv=None):
    p = argparse.ArgumentParser(description="Find YouTube videos for the matches stored in MongoDB.")
    sel = p.add_argument_group("which matches")
    sel.add_argument("--league", type=int, action="append", help="API-Football league id (repeatable)")
    sel.add_argument("--season", type=int, help="e.g. 2024 for 2024-25")
    sel.add_argument("--date-from", help="YYYY-MM-DD")
    sel.add_argument("--date-to", help="YYYY-MM-DD")
    sel.add_argument("--team-id", type=int, action="append", help="only matches of this club (repeatable)")
    sel.add_argument("--limit", type=int, default=0, help="max number of matches (0 = all)")

    srch = p.add_argument_group("search")
    srch.add_argument("--per-match", type=int, default=3, help="queries per match (1 to 3)")
    srch.add_argument("--max-results", type=int, default=10, help="results per query")
    srch.add_argument("--languages", default="fr,en,es", help="allowed transcript languages")
    srch.add_argument("--min-duration", type=int, default=60)
    srch.add_argument("--max-duration", type=int, default=7200)
    srch.add_argument("--sleep", type=float, default=1.5, help="pause between YouTube calls")

    p.add_argument("--aliases", default=os.path.join(os.path.dirname(os.path.abspath(__file__)), "aliases.json"),
                   help="club aliases file (default: aliases.json next to this script)")
    p.add_argument("--mongo-uri", help="default: env MONGO_URI, else mongodb://localhost:27017")
    p.add_argument("--mongo-db", default=mongo.DB_NAME)
    p.add_argument("--dry-run", action="store_true", help="print the queries, call nothing")
    p.add_argument("--list-teams", action="store_true", help="list the clubs and their alias status")
    p.add_argument("--force", action="store_true", help="search again matches already in the log")
    p.add_argument(
        "--retry-rejections",
        action="store_true",
        help="revisit videos previously rejected as unusable",
    )
    p.add_argument("--url", action="append", default=[], help="debug: fetch one video (url or id)")

    args = p.parse_args(argv)
    if not 1 <= args.per_match <= 3:
        p.error("--per-match must be between 1 and 3")
    if not 1 <= args.max_results <= 50:
        p.error("--max-results must be between 1 and 50")
    if args.min_duration < 0 or args.max_duration < args.min_duration:
        p.error("--min-duration must be non-negative and no greater than --max-duration")
    if args.sleep < 0:
        p.error("--sleep must be non-negative")
    args.languages = [x.strip().lower() for x in args.languages.split(",") if x.strip()]
    if not args.languages:
        p.error("--languages must contain at least one language code")
    return args
