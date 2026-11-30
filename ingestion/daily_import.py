"""Pull lineups, match details, players and coaches from API-Football, a share every day.

Each run spends what is left of today's request quota on three blocks:

  lineups  one /fixtures request per fixture. Lineups go to raw_football_lineups;
           events, team statistics and player match stats go to
           raw_football_match_details.
  players  /players by team and season (20 players per page), to raw_football_players.
  coaches  /coachs by team, to raw_football_coaches.

The quota is split in proportion to the requests each block still needs, and
every block with work left gets at least one request per run, so all three
fill up together and finish around the same day. Champions League qualifying
rounds are skipped.

Progress is kept in MongoDB (import_tasks and api_usage), so the script can be
stopped and rerun at any time: finished work is never requested again.

Requests are counted per UTC day and per API key, so several runs with the same
key stay under that account's limit. Runs with different keys, on different
machines, can share one database at the same time: each run reserves a task
before fetching it, so no two runs fetch the same thing.

Usage:
  python daily_import.py                    spend today's remaining quota
  python daily_import.py --max-requests 3   small test run
  python daily_import.py --status           show progress, send no requests

On a paid plan:
  python daily_import.py --daily-limit 7500 --fixtures-per-request 20 --max-page 0
"""

import argparse
import hashlib
import math
import os
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

from dotenv import load_dotenv
from pymongo import MongoClient, ReplaceOne, ReturnDocument, UpdateOne
from pymongo.errors import PyMongoError
from requests import RequestException, get

load_dotenv(override=True)  # .env wins over a variable left over in the terminal

API_BASE = "https://v3.football.api-sports.io"
SOURCE = "api-football"
REQUEST_DELAY_SECONDS = 7  # keeps requests under 10 per minute
RATE_LIMIT_WAIT_SECONDS = 65
MAX_ATTEMPTS = 3  # per task, counted across runs
MAX_CONSECUTIVE_FAILURES = 3  # stop the run: the problem is bigger than one task
DEFAULT_PAGES_PER_TEAM = 3  # player pages per team-season, until real totals are known
FREE_PLAN_MAX_PAGE = 3  # the free plan rejects /players pages above 3
CLAIM_MINUTES = 15  # a task reserved by one run is skipped by other runs for this long

CHAMPIONS_LEAGUE = "2"
QUALIFYING_ROUNDS = {
	"Preliminary Round",
	"1st Qualifying Round",
	"2nd Qualifying Round",
	"3rd Qualifying Round",
	"Play-offs",  # the qualifying play-off, not "Knockout Round Play-offs"
}

FIXTURES = "raw_football_fixtures"
LINEUPS = "raw_football_lineups"
MATCH_DETAILS = "raw_football_match_details"
PLAYERS = "raw_football_players"
COACHES = "raw_football_coaches"
TASKS = "import_tasks"
USAGE = "api_usage"
BLOCKS = ("lineups", "players", "coaches")


class ApiError(Exception):
	"""The request failed or the API answered with an error."""


class QuotaUsedUp(Exception):
	"""No requests left today, or in this run."""


def utc_now():
	return datetime.now(timezone.utc)


def utc_day():
	return utc_now().strftime("%Y-%m-%d")


def timestamp(moment):
	# Always with microseconds, so stored timestamps compare correctly as strings.
	return moment.isoformat(timespec="microseconds")


def key_fingerprint(api_key):
	"""Short one-way ID for an API key: the database never stores the key itself."""
	return hashlib.sha256(api_key.encode()).hexdigest()[:12] if api_key else None


def key_hint(api_key):
	return "..." + api_key[-4:] if api_key else "no key"


class ApiClient:
	"""Paces requests and counts each one against this key's quota for today before sending it."""

	def __init__(self, api_key, db, daily_limit, max_requests=None):
		self.api_key = api_key
		self.key_id = key_fingerprint(api_key)
		self.key_hint = key_hint(api_key)
		self.usage = db[USAGE]
		self.daily_limit = daily_limit
		self.run_left = max_requests
		self.header_left = None
		self.header_day = None
		self.last_sent = None

	def _usage_id(self):
		return f"{utc_day()}:{self.key_id}"

	def _update_usage(self, update):
		day = utc_day()
		update = {**update, "$setOnInsert": {"day": day, "key": self.key_id, "key_hint": self.key_hint}}
		self.usage.update_one({"_id": self._usage_id()}, update, upsert=True)

	def used_today(self):
		if not self.key_id:
			return 0
		doc = self.usage.find_one({"_id": self._usage_id()})
		return doc["requests"] if doc else 0

	def _mark_used_up(self):
		self._update_usage({"$max": {"requests": self.daily_limit}})
		self.header_left = 0
		self.header_day = utc_day()

	def left(self):
		left = self.daily_limit - self.used_today()
		if self.header_left is not None and self.header_day == utc_day():
			left = min(left, self.header_left)
		if self.run_left is not None:
			left = min(left, self.run_left)
		return max(left, 0)

	def get(self, path, params):
		error = "no attempt made"
		for attempt in range(3):
			if self.left() <= 0:
				raise QuotaUsedUp("no requests left for today or for this run")
			self._pace()
			self._count()
			try:
				response = get(
					API_BASE + path,
					params=params,
					headers={"x-apisports-key": self.api_key, "Accept": "application/json"},
					timeout=60,
				)
				response.raise_for_status()
				body = response.json()
			except (RequestException, ValueError) as exc:
				error = f"request failed: {exc}"
				time.sleep(2**attempt)
				continue

			self._read_quota_header(response.headers)
			errors = body.get("errors") or {}
			if isinstance(errors, dict) and "requests" in errors:
				self._mark_used_up()
				raise QuotaUsedUp(f"the API says today's quota is used up: {errors['requests']}")
			if isinstance(errors, dict) and "rateLimit" in errors:
				error = f"per-minute limit hit: {errors['rateLimit']}"
				time.sleep(RATE_LIMIT_WAIT_SECONDS)
				continue
			if errors:
				raise ApiError(f"API error: {errors}")
			return body
		raise ApiError(error)

	def check_account(self):
		"""Show which key is in use and the quota API-Football reports for it.

		/status is not counted against the daily quota, so it is not counted here either.
		"""
		masked = self.key_hint
		used = self.used_today()
		self._pace()
		try:
			response = get(
				API_BASE + "/status",
				params={},
				headers={"x-apisports-key": self.api_key, "Accept": "application/json"},
				timeout=30,
			)
			response.raise_for_status()
			body = response.json()
			errors = body.get("errors")
			if isinstance(errors, dict) and "requests" in errors:
				self._mark_used_up()
				print(
					f"API key {masked}: this account has no requests left today, "
					f"API-Football says: {errors['requests']}"
				)
				return
			if errors:
				raise ValueError(errors)
			info = body["response"]
			plan = info["subscription"]["plan"]
			current = int(info["requests"]["current"])
			limit_day = int(info["requests"]["limit_day"])
		except (RequestException, ValueError, KeyError, TypeError) as exc:
			print(f"API key {masked}: could not read the account status ({exc}); carrying on.")
			return
		print(
			f"API key {masked}: {plan} plan, {current} of {limit_day} requests used today by "
			f"API-Football's count; this script has counted {used} today for this key."
		)
		self.header_left = max(limit_day - current, 0)
		self.header_day = utc_day()

	def _pace(self):
		if self.last_sent is not None:
			wait = self.last_sent + REQUEST_DELAY_SECONDS - time.monotonic()
			if wait > 0:
				time.sleep(wait)
		self.last_sent = time.monotonic()

	def _count(self):
		self._update_usage({"$inc": {"requests": 1}, "$set": {"updated_at": utc_now().isoformat()}})
		if self.run_left is not None:
			self.run_left -= 1
		if self.header_left is not None:
			self.header_left -= 1

	def _read_quota_header(self, headers):
		# The API's own count of requests left today. It can lag, so keep the lower figure.
		value = headers.get("x-ratelimit-requests-remaining")
		if value is None or not str(value).isdigit():
			return
		remaining = int(value)
		if self.header_day == utc_day() and self.header_left is not None:
			remaining = min(remaining, self.header_left)
		self.header_left = remaining
		self.header_day = utc_day()


def task_id(block, params):
	# Zero-padded so tasks sort in a natural order: fixtures by ID, players by season and team.
	if block == "lineups":
		return f"lineups:{params['fixture_id']:09d}"
	if block == "players":
		return f"players:{params['season']}:{params['team']:07d}:{params['page']:03d}"
	return f"coaches:{params['team']:07d}"


def new_task(block, params):
	return UpdateOne(
		{"_id": task_id(block, params)},
		{
			"$setOnInsert": {
				"block": block,
				"params": params,
				"status": "pending",
				"attempts": 0,
				"created_at": utc_now().isoformat(),
			}
		},
		upsert=True,
	)


def is_qualifier(fixture):
	league = fixture["payload"]["league"]
	return str(league["id"]) == CHAMPIONS_LEAGUE and league["round"] in QUALIFYING_ROUNDS


def seed_tasks(db):
	"""Create a task for all work implied by the stored fixtures. Existing tasks are left alone.

	League and season are read from the API payload, not from the wrapper fields around it,
	so fixtures written by other loaders (with a different wrapper) work too.
	"""
	operations, teams, team_seasons = [], set(), set()
	projection = {"fixture_id": 1, "payload.league": 1, "payload.teams": 1}
	for fixture in db[FIXTURES].find({"payload": {"$exists": True}}, projection):
		if is_qualifier(fixture):
			continue
		season = int(fixture["payload"]["league"]["season"])
		operations.append(new_task("lineups", {"fixture_id": fixture["fixture_id"]}))
		for side in ("home", "away"):
			team = fixture["payload"]["teams"][side]["id"]
			teams.add(team)
			team_seasons.add((team, season))

	operations += [
		new_task("players", {"team": team, "season": season, "page": 1})
		for team, season in sorted(team_seasons)
	]
	operations += [new_task("coaches", {"team": team}) for team in sorted(teams)]
	if not operations:
		return 0
	return db[TASKS].bulk_write(operations, ordered=False).upserted_count


def pending_filter(block, skip=(), max_page=None):
	query = {"block": block, "status": "pending", "attempts": {"$lt": MAX_ATTEMPTS}}
	if skip:
		query["_id"] = {"$nin": list(skip)}
	if block == "players" and max_page:
		# Pages past the plan's limit stay as tasks, ready for a paid plan, but aren't picked.
		query["params.page"] = {"$lte": max_page}
	return query


def remaining_requests(db, fixtures_per_request, max_page=None):
	"""Requests each block still needs. Players are estimated until every team's page count is known."""
	tasks = db[TASKS]
	lineups = math.ceil(tasks.count_documents(pending_filter("lineups")) / fixtures_per_request)
	coaches = tasks.count_documents(pending_filter("coaches"))

	known = [
		task.get("total_pages", 0)
		for task in tasks.find(
			{"block": "players", "params.page": 1, "status": "done"}, {"total_pages": 1}
		)
	]
	if max_page:
		known = [min(total, max_page) for total in known]
	pages_per_team = sum(known) / len(known) if known else DEFAULT_PAGES_PER_TEAM
	unseen = tasks.count_documents({**pending_filter("players"), "params.page": 1})
	players = tasks.count_documents(pending_filter("players", max_page=max_page)) + round(
		unseen * max(pages_per_team - 1, 0)
	)
	return {"lineups": lineups, "players": players, "coaches": coaches}


def allocate(budget, remaining):
	"""Split the budget across blocks in proportion to their remaining work.

	Every block with work left gets one request first, then each further request
	goes to the block with the most work per request already given.
	"""
	shares = {block: 0 for block in remaining}
	active = [block for block, need in remaining.items() if need > 0]
	for block in active:
		if budget == 0:
			break
		shares[block] = 1
		budget -= 1
	while budget > 0:
		open_blocks = [block for block in active if shares[block] < remaining[block]]
		if not open_blocks:
			break
		block = max(open_blocks, key=lambda b: remaining[b] / (shares[b] + 1))
		shares[block] += 1
		budget -= 1
	return shares


def interleave(shares):
	"""Order the run's requests so each block's share is spread evenly through it."""
	slots = []
	for block, count in shares.items():
		slots.extend(((index + 0.5) / count, block) for index in range(count))
	return [block for _, block in sorted(slots)]


def envelope(endpoint, params, fetched_at, **keys):
	return {
		"source": SOURCE,
		"endpoint": endpoint,
		"params": {name: str(value) for name, value in params.items()},
		**keys,
		"fetched_at": fetched_at,
	}


UNCLAIM = {"claimed_by": "", "claimed_until": ""}


def claim_tasks(db, block, size, skip, max_page, run_id):
	"""Reserve up to `size` pending tasks for this run, so runs on other machines skip them.

	A reservation expires after CLAIM_MINUTES, so tasks held by a run that crashed come back.
	"""
	now = utc_now()
	query = {
		**pending_filter(block, skip, max_page),
		"$or": [{"claimed_until": {"$exists": False}}, {"claimed_until": {"$lt": timestamp(now)}}],
	}
	reservation = {"claimed_by": run_id, "claimed_until": timestamp(now + timedelta(minutes=CLAIM_MINUTES))}
	claimed = []
	for _ in range(size):
		task = db[TASKS].find_one_and_update(
			query, {"$set": reservation}, sort=[("_id", 1)], return_document=ReturnDocument.AFTER
		)
		if task is None:
			break
		claimed.append(task)
	return claimed


def release_claims(db, tasks):
	if tasks:
		db[TASKS].update_many({"_id": {"$in": [task["_id"] for task in tasks]}}, {"$unset": UNCLAIM})


def mark_done(db, tasks, extra=None):
	db[TASKS].update_many(
		{"_id": {"$in": [task["_id"] for task in tasks]}},
		{"$set": {"status": "done", "done_at": utc_now().isoformat(), **(extra or {})}, "$unset": UNCLAIM},
	)


def record_failure(db, tasks, error):
	db[TASKS].update_many(
		{"_id": {"$in": [task["_id"] for task in tasks]}},
		{
			"$inc": {"attempts": 1},
			"$set": {"last_error": str(error)[:500], "last_attempt_at": utc_now().isoformat()},
			"$unset": UNCLAIM,
		},
	)


def fetch_lineups(db, client, tasks):
	ids = [task["params"]["fixture_id"] for task in tasks]
	params = {"id": ids[0]} if len(ids) == 1 else {"ids": "-".join(str(i) for i in ids)}
	body = client.get("/fixtures", params)
	fetched_at = utc_now().isoformat()

	lineups, details, returned = [], [], set()
	for item in body.get("response", []):
		fixture_id = item["fixture"]["id"]
		if fixture_id not in ids:
			continue
		base = envelope("fixtures", params, fetched_at, fixture_id=fixture_id)
		lineups.append(
			ReplaceOne({"fixture_id": fixture_id}, {**base, "payload": item.get("lineups") or []}, upsert=True)
		)
		details.append(
			ReplaceOne(
				{"fixture_id": fixture_id},
				{**base, "payload": {key: item.get(key) or [] for key in ("events", "statistics", "players")}},
				upsert=True,
			)
		)
		returned.add(fixture_id)

	if not returned:
		raise ApiError(f"no fixture returned for {params}")
	db[LINEUPS].bulk_write(lineups, ordered=False)
	db[MATCH_DETAILS].bulk_write(details, ordered=False)
	mark_done(db, [task for task in tasks if task["params"]["fixture_id"] in returned])
	missing = [task for task in tasks if task["params"]["fixture_id"] not in returned]
	if missing:
		record_failure(db, missing, "fixture not returned by the API")
	return f"{len(returned)} fixture(s)"


def fetch_players(db, client, tasks):
	task = tasks[0]
	team, season, page = (task["params"][key] for key in ("team", "season", "page"))
	params = {"team": team, "season": season, "page": page}
	body = client.get("/players", params)
	fetched_at = utc_now().isoformat()

	operations = []
	for item in body.get("response", []):
		player_id = item["player"]["id"]
		if player_id is None:
			continue
		key = {"player_id": player_id, "team_id": team, "season": season}
		operations.append(
			ReplaceOne(key, {**envelope("players", params, fetched_at, **key), "payload": item}, upsert=True)
		)
	if operations:
		db[PLAYERS].bulk_write(operations, ordered=False)

	extra = None
	if page == 1:
		total_pages = int((body.get("paging") or {}).get("total") or 0)
		extra = {"total_pages": total_pages}
		more = [
			new_task("players", {"team": team, "season": season, "page": number})
			for number in range(2, total_pages + 1)
		]
		if more:
			db[TASKS].bulk_write(more, ordered=False)
	mark_done(db, [task], extra)
	return f"team {team} season {season} page {page}: {len(operations)} players"


def fetch_coaches(db, client, tasks):
	task = tasks[0]
	team = task["params"]["team"]
	params = {"team": team}
	body = client.get("/coachs", params)
	fetched_at = utc_now().isoformat()

	operations = []
	for item in body.get("response", []):
		coach_id = item.get("id")
		if coach_id is None:
			continue
		operations.append(
			ReplaceOne(
				{"coach_id": coach_id},
				{**envelope("coachs", params, fetched_at, coach_id=coach_id), "payload": item},
				upsert=True,
			)
		)
	if operations:
		db[COACHES].bulk_write(operations, ordered=False)
	mark_done(db, [task])
	return f"team {team}: {len(operations)} coaches"


HANDLERS = {"lineups": fetch_lineups, "players": fetch_players, "coaches": fetch_coaches}


def run(db, client, fixtures_per_request, max_page):
	succeeded = {block: 0 for block in BLOCKS}
	failed = 0
	failed_this_run = set()
	consecutive_failures = 0
	run_id = uuid.uuid4().hex[:8]
	while True:
		budget = client.left()
		remaining = remaining_requests(db, fixtures_per_request, max_page)
		if budget <= 0 or not any(remaining.values()):
			return succeeded, failed

		shares = allocate(budget, remaining)
		print(
			f"Plan for {budget} requests: " + ", ".join(f"{b} {shares[b]}" for b in BLOCKS),
			file=sys.stderr,
		)
		progress = False
		for block in interleave(shares):
			size = fixtures_per_request if block == "lineups" else 1
			tasks = claim_tasks(db, block, size, failed_this_run, max_page, run_id)
			if not tasks:
				continue
			try:
				summary = HANDLERS[block](db, client, tasks)
			except QuotaUsedUp as exc:
				release_claims(db, tasks)
				print(f"Stopping: {exc}", file=sys.stderr)
				return succeeded, failed
			except (ApiError, KeyError, TypeError, ValueError) as exc:
				record_failure(db, tasks, exc)
				failed_this_run.update(task["_id"] for task in tasks)
				failed += 1
				consecutive_failures += 1
				print(f"  {block} failed for {tasks[0]['params']}: {exc}", file=sys.stderr)
				if consecutive_failures >= MAX_CONSECUTIVE_FAILURES:
					print(
						f"Stopping after {MAX_CONSECUTIVE_FAILURES} failed requests in a row.",
						file=sys.stderr,
					)
					return succeeded, failed
				continue
			except BaseException:
				release_claims(db, tasks)  # Ctrl+C or a crash: hand the tasks back right away
				raise
			succeeded[block] += 1
			consecutive_failures = 0
			progress = True
			print(f"  {block}: {summary}", file=sys.stderr)
		if not progress:
			return succeeded, failed


def print_status(db, client, fixtures_per_request, daily_limit, max_page):
	tasks = db[TASKS]
	print("\nProgress:")
	for block in BLOCKS:
		total = tasks.count_documents({"block": block})
		done = tasks.count_documents({"block": block, "status": "done"})
		gave_up = tasks.count_documents(
			{"block": block, "status": "pending", "attempts": {"$gte": MAX_ATTEMPTS}}
		)
		note = f", {gave_up} gave up after {MAX_ATTEMPTS} attempts" if gave_up else ""
		print(f"  {block:<8} {done} of {total} tasks done{note}")
	print("  (player tasks grow as each team's page count becomes known)")
	if max_page:
		beyond = tasks.count_documents(
			{"block": "players", "status": "pending", "params.page": {"$gt": max_page}}
		)
		if beyond:
			print(
				f"  {beyond} player pages are past page {max_page} and skipped on this plan "
				"(fetch them later with --max-page 0 on a paid plan)"
			)

	left = sum(remaining_requests(db, fixtures_per_request, max_page).values())
	days = math.ceil(left / daily_limit) if left else 0
	print(f"About {left} requests left: roughly {days} more days at {daily_limit} a day.")
	today = list(db[USAGE].find({"day": utc_day()}).sort("_id", 1))
	if not today:
		print("Requests counted today (UTC): none yet")
	else:
		print("Requests counted today (UTC), per API key:")
		for doc in today:
			mine = " (this run's key)" if doc.get("key") == client.key_id else ""
			print(f"  key {doc.get('key_hint', '?')}: {doc['requests']} of {daily_limit}{mine}")

	for name in (LINEUPS, MATCH_DETAILS, PLAYERS, COACHES):
		print(f"  {name}: {db[name].count_documents({})} documents")
	empty = db[LINEUPS].count_documents({"payload": {"$size": 0}})
	if empty:
		print(f"  {empty} fixtures came back without lineups")
	try:
		print(f"Database data size: {db.command('dbStats')['dataSize'] / 1e6:.1f} MB")
	except (PyMongoError, NotImplementedError, KeyError):
		pass  # size is optional information


def ensure_indexes(db):
	db[LINEUPS].create_index("fixture_id", unique=True)
	db[MATCH_DETAILS].create_index("fixture_id", unique=True)
	db[PLAYERS].create_index([("player_id", 1), ("team_id", 1), ("season", 1)], unique=True)
	db[COACHES].create_index("coach_id", unique=True)
	db[TASKS].create_index([("block", 1), ("status", 1)])


def main():
	parser = argparse.ArgumentParser(
		description="Pull lineups, match details, players and coaches, sharing the daily quota"
	)
	parser.add_argument(
		"--daily-limit", type=int, default=100, help="requests per UTC day allowed by your plan"
	)
	parser.add_argument("--max-requests", type=int, help="stop this run after this many requests")
	parser.add_argument(
		"--fixtures-per-request",
		type=int,
		default=1,
		choices=range(1, 21),
		metavar="1-20",
		help="fixtures per lineup request; more than 1 needs a paid plan",
	)
	parser.add_argument(
		"--max-page",
		type=int,
		default=FREE_PLAN_MAX_PAGE,
		help=f"highest /players page your plan allows (free plan: {FREE_PLAN_MAX_PAGE}; 0 for no limit)",
	)
	parser.add_argument("--status", action="store_true", help="show progress without sending requests")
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
	args = parser.parse_args()

	if not args.mongo_uri:
		parser.error("set MONGODB_URI or pass --mongo-uri")
	api_key = os.getenv("APISPORTS_API_KEY") or os.getenv("API_FOOTBALL_KEY")
	if not api_key and not args.status:
		parser.error("set APISPORTS_API_KEY or API_FOOTBALL_KEY")

	with MongoClient(args.mongo_uri) as mongo:
		db = mongo[args.mongo_database]
		ensure_indexes(db)
		created = seed_tasks(db)
		if created:
			print(f"Added {created} new tasks.", file=sys.stderr)

		max_page = args.max_page or None
		client = ApiClient(api_key, db, args.daily_limit, args.max_requests)
		if not args.status:
			client.check_account()
			succeeded, failed = run(db, client, args.fixtures_per_request, max_page)
			print(
				"This run: "
				+ ", ".join(f"{succeeded[b]} {b}" for b in BLOCKS)
				+ f" requests succeeded, {failed} failed."
			)
		print_status(db, client, args.fixtures_per_request, args.daily_limit, max_page)


if __name__ == "__main__":
	main()
