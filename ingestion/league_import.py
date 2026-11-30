"""Download and optionally import fixtures for European competitions.
"""


import argparse
import json
import os
import sys
import time
from requests import RequestException, get

from pymongo import MongoClient, ReplaceOne
from tqdm import tqdm

from dotenv import load_dotenv

load_dotenv(override=True)  # .env wins over a variable left over in the terminal


API_URL = "https://v3.football.api-sports.io/fixtures"
COMPETITIONS = {
	"Bundesliga": 78,
	"Ligue 1": 61,
	"La Liga": 140,
	"Premier League": 39,
	"Champions League": 2,
}
SEASONS = (2022, 2023, 2024)  # 22-23, 23-24, and 24-25
MONGO_BATCH_SIZE = 500
REQUEST_DELAY_SECONDS = 7  # keeps requests under 10 per minute


def get_json(url, api_key, params):
	for attempt in range(3):
		try:
			response = get(
				url,
				params=params,
				headers={"x-apisports-key": api_key, "Accept": "application/json"},
				timeout=60,
			)
			response.raise_for_status()
			return response.json()
		except (RequestException, ValueError) as exc:
			if attempt == 2:
				raise RuntimeError(f"API request failed: {exc}") from exc
			time.sleep(2**attempt)


def fetch_fixtures(api_key, league_id, season):
	first_page = get_json(API_URL, api_key, {"league": league_id, "season": season})
	errors = first_page.get("errors") or {}
	if errors:
		raise RuntimeError(f"API error for league {league_id}, season {season}: {errors}")

	fixtures = first_page.get("response", [])
	paging = first_page.get("paging", {})
	total_pages = int(paging.get("total", 1))
	for page in range(2, total_pages + 1):
		time.sleep(REQUEST_DELAY_SECONDS)
		result = get_json(
			API_URL,
			api_key,
			{"league": league_id, "season": season, "page": page},
		)
		if result.get("errors"):
			raise RuntimeError(
				f"API error for league {league_id}, season {season}, page {page}: "
				f"{result['errors']}"
			)
		fixtures.extend(result.get("response", []))
	return fixtures


def import_to_mongodb(fixtures, uri, database_name, collection_name):
	operations = []
	for fixture in fixtures:
		fixture_id = fixture.get("fixture", {}).get("id")
		if fixture_id is None:
			raise RuntimeError("API fixture is missing fixture.id")
		operations.append(
			ReplaceOne({"_id": fixture_id}, fixture, upsert=True)
		)

	upserted = 0
	modified = 0
	with MongoClient(uri) as client:
		client.admin.command("ping")
		collection = client[database_name][collection_name]
		with tqdm(
			total=len(operations),
			desc="Importing fixtures",
			unit="fixture",
			file=sys.stderr,
		) as progress:
			for start in range(0, len(operations), MONGO_BATCH_SIZE):
				batch = operations[start : start + MONGO_BATCH_SIZE]
				result = collection.bulk_write(batch, ordered=False)
				upserted += result.upserted_count
				modified += result.modified_count
				progress.update(len(batch))
	return upserted, modified


def main():
	parser = argparse.ArgumentParser(description="Import API-Sports football fixtures")
	parser.add_argument("--output", default="fixtures.json", help="JSON output path")
	parser.add_argument(
		"--mongo-uri",
		default=os.getenv("MONGODB_URI") or os.getenv("MONGO_URI"),
		help="MongoDB URI; defaults to MONGODB_URI or MONGO_URI",
	)
	parser.add_argument(
		"--mongo-database",
		default=os.getenv("MONGODB_DATABASE") or os.getenv("MONGO_DATABASE") or "banality_bronze",
		help="MongoDB database name",
	)
	parser.add_argument(
		"--mongo-collection",
		default=os.getenv("MONGODB_COLLECTION") or os.getenv("MONGO_COLLECTION") or "raw_football_fixtures",
		help="MongoDB collection name",
	)
	args = parser.parse_args()

	api_key = os.getenv("APISPORTS_API_KEY") or os.getenv("API_FOOTBALL_KEY")
	if not api_key:
		parser.error("set APISPORTS_API_KEY or API_FOOTBALL_KEY")

	if not args.mongo_uri:
		print(
			"MongoDB import skipped: set MONGODB_URI or pass --mongo-uri.",
			file=sys.stderr,
		)

	targets = [
		(league_name, league_id, season)
		for league_name, league_id in COMPETITIONS.items()
		for season in SEASONS
	]
	imported = []
	for index, (league_name, league_id, season) in enumerate(targets):
		if index:
			time.sleep(REQUEST_DELAY_SECONDS)

		print(f"Fetching {league_name} ({season}-{str(season + 1)[-2:]})...", file=sys.stderr)
		fixtures = fetch_fixtures(api_key, league_id, season)
		for fixture in fixtures:
			fixture["competition"] = league_name
			fixture["competition_id"] = league_id
			fixture["season"] = season
		imported.extend(fixtures)

		# Save after every request so a later failure keeps earlier results.
		with open(args.output, "w", encoding="utf-8") as output:
			json.dump(imported, output, ensure_ascii=False, indent=2)

		if args.mongo_uri:
			upserted, modified = import_to_mongodb(
				fixtures,
				args.mongo_uri,
				args.mongo_database,
				args.mongo_collection,
			)
			print(
				f"Pushed {len(fixtures)} fixtures to "
				f"MongoDB {args.mongo_database}.{args.mongo_collection} "
				f"({upserted} inserted, {modified} updated)"
			)

	print(f"Imported {len(imported)} fixtures into {args.output}")


if __name__ == "__main__":
	main()
