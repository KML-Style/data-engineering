import argparse
import os
from datetime import datetime, timezone
import requests
from ingest.youtube import bronze_db as mongo


def fetch_fixtures_to_mongo(
    league_id=61,
    season=2024,
    batch_date=None,
    mongo_uri=None,
    mongo_db=None,
):
    api_key = os.getenv("API_FOOTBALL_KEY")
    if not api_key:
        raise RuntimeError("API_FOOTBALL_KEY is not set")

    db = mongo.get_db(mongo_uri, mongo_db)
    collection = db[mongo.FIXTURES]
    collection.create_index("fixture_id", unique=True)

    existing = collection.count_documents({
        "payload.league.id": int(league_id),
        "payload.league.season": int(season),
    })
    if existing > 0:
        print(f"[SKIP] {existing} fixtures already in MongoDB for league={league_id}, season={season}")
        return existing
    
    url = "https://v3.football.api-sports.io/fixtures"
    headers = {"x-apisports-key": api_key}
    params = {"league": league_id, "season": season}

    response = requests.get(url, headers=headers, params=params, timeout=30)
    response.raise_for_status()
    body = response.json()
    if body.get("errors"):
        raise RuntimeError(f"API-Football returned errors: {body['errors']}")
    fixtures = body.get("response")
    if not isinstance(fixtures, list):
        raise RuntimeError("API-Football response is missing its fixtures list")

    batch_day = batch_date or datetime.now(timezone.utc).strftime("%Y-%m-%d")
    ingested_at = datetime.now(timezone.utc).isoformat()
    for item in fixtures:
        fixture_id = item["fixture"]["id"]
        collection.replace_one(
            {"fixture_id": fixture_id},
            {
                "fixture_id": fixture_id,
                "batch_date": batch_day,
                "ingested_at": ingested_at,
                "payload": item,
            },
            upsert=True,
        )
    return len(fixtures)


def main(argv=None):
    parser = argparse.ArgumentParser(description="Fetch API-Football fixtures into MongoDB.")
    parser.add_argument("--league", type=int, action="append", help="league id (repeatable; default: 61)")
    parser.add_argument("--season", type=int, default=2024, help="season start year (default: 2024)")
    parser.add_argument("--mongo-uri", help="default: env MONGO_URI, else mongodb://localhost:27017")
    parser.add_argument("--mongo-db", default=mongo.DB_NAME)
    args = parser.parse_args(argv)

    for league_id in args.league or [61]:
        count = fetch_fixtures_to_mongo(
            league_id=league_id,
            season=args.season,
            mongo_uri=args.mongo_uri,
            mongo_db=args.mongo_db,
        )
        print(
            f"[OK] {count} fixtures upserted into {args.mongo_db}.{mongo.FIXTURES} "
            f"(league {league_id}, season {args.season})"
        )


if __name__ == "__main__":
    main()
