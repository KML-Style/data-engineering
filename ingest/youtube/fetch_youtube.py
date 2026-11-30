import logging
from datetime import datetime, timezone

from ingest.youtube import bronze_db as mongo
from ingest.youtube.get_matches import (
    build_queries,
    get_match_from_mongo,
    iter_matches,
    load_aliases,
)
from ingest.youtube.process_match import log_rejection, process_match, store_new_video
from ingest.youtube.utils import parse_args
from ingest.youtube.youtube_api import (
    RejectedVideo,
    extract_video_id,
    fetch_metadata,
)

log = logging.getLogger("fetch_youtube")


def now():
    return datetime.now(timezone.utc).isoformat()


def process_debug_urls(db, urls, languages):
    for url in urls:
        video_id = extract_video_id(url)
        try:
            metadata = fetch_metadata(video_id)
            store_new_video(db, video_id, metadata, None, languages)
            log.info("[%s] stored (no match link)", video_id)
        except RejectedVideo as exc:
            log_rejection(db, video_id, str(exc))
            log.warning("[%s] rejected: %s", video_id, exc)


def main(argv=None):
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    args = parse_args(argv)
    db = mongo.get_db(args.mongo_uri, args.mongo_db)
    mongo.ensure_indexes(db)

    if args.url:
        process_debug_urls(db, args.url, args.languages)
        return

    aliases = load_aliases(args.aliases)
    match_filter = get_match_from_mongo(
        args.league, args.season, args.date_from, args.date_to, args.team_id
    )

    if args.list_teams:
        matches = list(iter_matches(db, match_filter, aliases, args.limit))
        teams = {}
        for match in matches:
            for side in ("home", "away"):
                teams[match[side]["id"]] = match[side]["name"]
        for team_id, name in sorted(teams.items(), key=lambda item: item[1]):
            print(f"{'OK     ' if str(team_id) in aliases else 'MISSING'}  {team_id:>6}  {name}")
        return

    if args.force:
        done = set()
    else:
        done = {
            entry["fixture_id"]
            for entry in db[mongo.SEARCH_LOG].find(
                {"status": {"$in": ["linked", "no_video"]}}, {"fixture_id": 1}
            )
        }
        if done:
            match_filter["fixture_id"] = {"$nin": list(done)}

    matches = list(iter_matches(db, match_filter, aliases, args.limit))
    log.info("%d matches selected", len(matches))

    if args.dry_run:
        for match in matches:
            print(
                f"\n{match['date']:%Y-%m-%d} {match['round']}: "
                f"{match['home']['name']} vs {match['away']['name']} "
                f"(fixture {match['fixture_id']})"
            )
            for query in build_queries(match, args.per_match):
                print(f"   [{query['kind']:8}] {query['text']}")
        return

    searched = with_video = without_video = retrying = linked_total = 0
    for match in matches:
        queries, stats = process_match(db, match, args)
        status = (
            "retry"
            if stats["retryable_errors"]
            else "linked" if stats["linked"] else "no_video"
        )
        db[mongo.SEARCH_LOG].replace_one(
            {"fixture_id": match["fixture_id"]},
            {
                "fixture_id": match["fixture_id"],
                "searched_at": now(),
                "queries": [query["text"] for query in queries],
                "status": status,
                **stats,
            },
            upsert=True,
        )
        searched += 1
        linked_total += stats["linked"]
        if status == "retry":
            retrying += 1
            log.warning("match %s needs retry after transient errors", match["fixture_id"])
        elif status == "linked":
            with_video += 1
        else:
            without_video += 1
            log.info(
                "no video for match %s (%s vs %s)",
                match["fixture_id"],
                match["home"]["name"],
                match["away"]["name"],
            )
    log.info(
        "done: %d matches searched | with video: %d | without: %d | "
        "retry: %d | links: %d",
        searched,
        with_video,
        without_video,
        retrying,
        linked_total,
    )


if __name__ == "__main__":
    main()
