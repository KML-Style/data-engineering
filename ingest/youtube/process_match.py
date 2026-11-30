import logging
import time

from pymongo.errors import DuplicateKeyError

from ingest.youtube import bronze_db as mongo
from ingest.youtube.get_matches import build_queries
from ingest.youtube.mapping_video_match import in_window, title_check
from ingest.youtube.utils import add_link, duration_error, now
from ingest.youtube.youtube_api import (
    RejectedVideo,
    TranscriptFetchError,
    YouTubeAPIError,
    check_language,
    fetch_metadata,
    fetch_transcript,
    search_videos,
)

log = logging.getLogger("fetch_youtube")


def process_match(db, match, args):
    stats = {
        "results": 0,
        "title_ok": 0,
        "outside_window": 0,
        "rejected": 0,
        "linked": 0,
        "retryable_errors": 0,
    }
    queries = build_queries(match, args.per_match)
    seen = set()

    for query in queries:
        try:
            results = search_videos(query["text"], args.max_results)
        except YouTubeAPIError as exc:
            log.error("search failed for %r: %s", query["text"], exc)
            stats["retryable_errors"] += 1
            continue
        time.sleep(args.sleep)

        for result in results:
            video_id = result["id"]
            if video_id in seen:
                continue
            seen.add(video_id)
            stats["results"] += 1

            any_club, both_clubs = title_check(match, result["title"], result["channel"])
            if not any_club:
                continue
            stats["title_ok"] += 1

            if not args.retry_rejections and db[mongo.REJECTIONS].find_one(
                {"video_id": video_id, "scope": "video"}
            ):
                continue

            stored = db[mongo.VIDEOS].find_one(
                {"video_id": video_id}, {"metadata": 1}
            )
            try:
                metadata = stored["metadata"] if stored else fetch_metadata(video_id)
                if not stored:
                    time.sleep(args.sleep)
            except YouTubeAPIError as exc:
                log.error("[%s] metadata fetch failed: %s", video_id, exc)
                stats["retryable_errors"] += 1
                continue
            except RejectedVideo as exc:
                log_rejection(db, video_id, str(exc))
                stats["rejected"] += 1
                continue

            if not in_window(match, query["kind"], metadata.get("upload_date")):
                stats["outside_window"] += 1
                continue

            error = duration_error(metadata, args)
            if error:
                log_rejection(db, video_id, error)
                stats["rejected"] += 1
                continue

            link = {
                "fixture_id": match["fixture_id"],
                "link_method": "youtube_api+title+date",
                "link_confidence": "high" if both_clubs else "medium",
                "query": query["text"],
                "query_kind": query["kind"],
                "linked_at": now(),
            }
            try:
                linked = (
                    add_link(db, video_id, link)
                    if stored
                    else store_new_video(db, video_id, metadata, link, args.languages)
                )
            except RejectedVideo as exc:
                log_rejection(db, video_id, str(exc))
                stats["rejected"] += 1
                continue
            except TranscriptFetchError as exc:
                log.error("[%s] transcript fetch failed: %s", video_id, exc)
                stats["retryable_errors"] += 1
                continue

            if linked:
                db[mongo.REJECTIONS].delete_one({"video_id": video_id, "scope": "video"})
                stats["linked"] += 1
                log.info(
                    "[%s] linked to match %s | %s",
                    video_id,
                    match["fixture_id"],
                    metadata["title"],
                )
            else:
                log.error("[%s] video disappeared before its match link was stored", video_id)
                stats["retryable_errors"] += 1

    return queries, stats


def log_rejection(db, video_id, reason, scope="video"):
    db[mongo.REJECTIONS].replace_one(
        {"video_id": video_id, "scope": scope},
        {"video_id": video_id, "scope": scope, "reason": reason, "rejected_at": now()},
        upsert=True,
    )


def store_new_video(db, video_id, metadata, link, languages):
    transcript = fetch_transcript(video_id, languages)
    check_language(transcript)
    doc = {
        "video_id": video_id,
        "metadata": metadata,
        "transcript": transcript,
        "links": [link] if link else [],
        "ingested_at": now(),
    }
    try:
        db[mongo.VIDEOS].insert_one(doc)
        return True
    except DuplicateKeyError:
        return add_link(db, video_id, link) if link else True
