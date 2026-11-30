"""Offline test of daily_import.py: fake API, in-memory MongoDB, no real requests.

Run from the repo root:
  pip install -r ingestion/requirements-dev.txt
  python ingestion/tests/test_daily_import.py
"""
import contextlib
import io
import os
import sys
from unittest import mock

# Safety first: fake credentials so nothing can reach the real cluster or API.
os.environ["MONGODB_URI"] = "mongodb://fake-host-not-real"
os.environ["APISPORTS_API_KEY"] = "fake-key"

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))  # ingestion/
import inspect  # noqa: E402

import dotenv  # noqa: E402
import mongomock  # noqa: E402
from mongomock.collection import BulkOperationBuilder  # noqa: E402

# daily_import loads .env with override=True, which would replace the fake values above.
dotenv.load_dotenv = lambda *args, **kwargs: False
import daily_import as di  # noqa: E402

assert os.environ["APISPORTS_API_KEY"] == "fake-key" and "fake" in os.environ["MONGODB_URI"], "real .env leaked into the test"


def _drop_unknown_kwargs(method):
	# Test-only shim: mongomock 4.3 predates arguments newer pymongo passes (such as sort).
	known = inspect.signature(method).parameters

	def wrapper(self, *args, **kwargs):
		return method(self, *args, **{k: v for k, v in kwargs.items() if k in known})

	return wrapper


for _name in ("add_insert", "add_update", "add_replace", "add_delete"):
	if hasattr(BulkOperationBuilder, _name):
		setattr(BulkOperationBuilder, _name, _drop_unknown_kwargs(getattr(BulkOperationBuilder, _name)))

MONGO = mongomock.MongoClient()


class ClientProxy:
	def __init__(self, uri):
		assert "fake" in uri, uri

	def __enter__(self):
		return MONGO

	def __exit__(self, *args):
		return False


def fixture(fixture_id, league, season, round_name, home, away):
	return {
		"source": "api-football",
		"endpoint": "fixtures",
		"params": {"league": league, "season": season},
		"fixture_id": fixture_id,
		"fetched_at": "2026-11-09T16:01:46+00:00",
		"payload": {
			"fixture": {"id": fixture_id},
			"league": {"id": int(league), "season": int(season), "round": round_name},
			"teams": {"home": {"id": home}, "away": {"id": away}},
		},
	}


def other_loader_fixture(fixture_id, league, season, round_name, home, away):
	# Same API payload, different wrapper: what another loader wrote into the shared collection.
	doc = fixture(fixture_id, league, season, round_name, home, away)
	return {"fixture_id": fixture_id, "batch_date": "2026-11-30", "ingested_at": "2026-11-30T17:22:26+00:00", "payload": doc["payload"]}


FIXTURES = [
	fixture(1001, "39", "2024", "Regular Season - 1", 33, 36),
	fixture(1002, "39", "2024", "Regular Season - 2", 36, 33),
	fixture(900, "39", "2023", "Regular Season - 1", 33, 40),
	fixture(2001, "2", "2024", "1st Qualifying Round", 5000, 5001),
	fixture(2002, "2", "2024", "Knockout Round Play-offs", 33, 500),
	fixture(2003, "2", "2024", "Play-offs", 5002, 33),
]
PLAYER_PAGES = {33: 3}  # team 33 has 3 pages in every season, others 1
COACHES = {33: [1, 2], 36: [2], 40: [3], 500: []}


class FakeResponse:
	def __init__(self, body, remaining=None):
		self.body = body
		self.headers = {} if remaining is None else {"x-ratelimit-requests-remaining": str(remaining)}

	def raise_for_status(self):
		pass

	def json(self):
		return self.body


class FakeApi:
	def __init__(self, fail_fixtures=(), quota_after=None, fail_all=False, header_remaining=None, pages=None, page_cap=3,
			status_current=0, status_error=None, keys=("fake-key",)):
		self.keys = set(keys)
		self.pages = pages or PLAYER_PAGES
		self.page_cap = page_cap  # like the free plan; None acts like a paid plan
		self.status_current = status_current
		self.status_error = status_error
		self.status_calls = []  # /status is free, so it is kept apart from the counted calls
		self.calls = []
		self.fail_fixtures = set(fail_fixtures)
		self.quota_after = quota_after
		self.fail_all = fail_all
		self.header_remaining = header_remaining

	def __call__(self, url, params, headers, timeout):
		assert headers["x-apisports-key"] in self.keys, "unexpected API key"
		path = url.replace(di.API_BASE, "")
		if path == "/status":
			self.status_calls.append(dict(params))
			if self.status_error:
				return FakeResponse({"errors": self.status_error, "response": []})
			account = {"subscription": {"plan": "Free", "active": True}, "requests": {"current": self.status_current, "limit_day": 100}}
			return FakeResponse({"errors": [], "response": account})
		self.calls.append((path, dict(params)))
		remaining = self.header_remaining
		if self.quota_after is not None and len(self.calls) > self.quota_after:
			return FakeResponse({"errors": {"requests": "You have reached the request limit for the day"}, "response": []})
		if self.fail_all:
			return FakeResponse({"errors": {"token": "bad key"}, "response": []}, remaining)
		if path == "/fixtures":
			fixture_id = params["id"]
			if fixture_id in self.fail_fixtures:
				return FakeResponse({"errors": {"fixture": "not available"}, "response": []}, remaining)
			lineups = [] if fixture_id == 1002 else [{"team": {"id": 1}, "startXI": [], "substitutes": []}]
			item = {"fixture": {"id": fixture_id}, "lineups": lineups, "events": [{"e": 1}], "statistics": [], "players": [{"p": 1}]}
			return FakeResponse({"errors": [], "response": [item]}, remaining)
		if path == "/players":
			team, page = params["team"], params["page"]
			if self.page_cap and page > self.page_cap:
				return FakeResponse({"errors": {"plan": "Free plans are limited to a maximum value of 3 for the Page parameter"}, "response": []}, remaining)
			total = self.pages.get(team, 1)
			items = [{"player": {"id": team * 100 + page * 10 + n}, "statistics": []} for n in range(2)]
			return FakeResponse({"errors": [], "paging": {"current": page, "total": total}, "response": items}, remaining)
		if path == "/coachs":
			items = [{"id": coach_id, "name": f"coach {coach_id}"} for coach_id in COACHES[params["team"]]]
			return FakeResponse({"errors": [], "response": items}, remaining)
		raise AssertionError(f"unexpected path {path}")


def run_main(db_name, api, *extra, day="2026-11-30", key="fake-key"):
	argv = ["daily_import.py", "--mongo-uri", "mongodb://fake-host-not-real", "--mongo-database", db_name, *extra]
	out = io.StringIO()
	err = io.StringIO()
	with mock.patch.dict(os.environ, {"APISPORTS_API_KEY": key}), \
		mock.patch.object(di, "MongoClient", ClientProxy), \
		mock.patch.object(di, "get", api), \
		mock.patch.object(di.time, "sleep", lambda seconds: None), \
		mock.patch.object(di, "utc_day", lambda: day), \
		mock.patch.object(sys, "argv", argv), \
		contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
		di.main()
	return out.getvalue(), err.getvalue()


def fresh_db(name):
	db = MONGO[name]
	db[di.FIXTURES].insert_many([dict(f) for f in FIXTURES])
	return db


def usage(db, key="fake-key", day="2026-11-30"):
	doc = db[di.USAGE].find_one({"_id": f"{day}:{di.key_fingerprint(key)}"})
	return doc["requests"] if doc else 0


def check(condition, message):
	if not condition:
		raise AssertionError(message)
	print("PASS", message)


# --- allocation -------------------------------------------------------------
shares = di.allocate(100, {"lineups": 4639, "players": 1100, "coaches": 120})
check(sum(shares.values()) == 100 and min(shares.values()) >= 1, f"allocate 100 sums to 100, each block >= 1: {shares}")
check(shares["lineups"] > shares["players"] > shares["coaches"], "allocate is proportional to work left")
check(di.allocate(2, {"lineups": 10, "players": 10, "coaches": 10}) == {"lineups": 1, "players": 1, "coaches": 0}, "allocate with budget smaller than blocks")
check(di.allocate(100, {"lineups": 5, "players": 0, "coaches": 2}) == {"lineups": 5, "players": 0, "coaches": 2}, "allocate never gives more than the work left")
order = di.interleave({"lineups": 4, "players": 2, "coaches": 1})
check(len(order) == 7 and order[0] != order[1], f"interleave spreads blocks through the run: {order}")

# --- small run: one request per block --------------------------------------
db = fresh_db("t_main")
api = FakeApi()
out, err = run_main("t_main", api, "--max-requests", "3")
check(sorted(path for path, _ in api.calls) == ["/coachs", "/fixtures", "/players"], f"--max-requests 3 sends one request per block: {api.calls}")
tasks = db[di.TASKS]
check(tasks.count_documents({"block": "lineups"}) == 4, "qualifier fixtures 2001 and 2003 get no lineup task")
check(tasks.count_documents({"block": "coaches"}) == 4, "teams only in qualifiers (5000-5002) get no coach task")

# --- full run ----------------------------------------------------------------
api = FakeApi()
out, err = run_main("t_main", api)
requested_fixtures = {params["id"] for path, params in api.calls if path == "/fixtures"}
requested_teams = {params["team"] for path, params in api.calls if path != "/fixtures"}
check(len(api.calls) == 14, f"full run sends the other 14 requests: {len(api.calls)}")
check(not requested_fixtures & {2001, 2003} and not requested_teams & {5000, 5001, 5002}, "qualifier fixtures and teams are never requested")
check(tasks.count_documents({"status": "pending"}) == 0, "every task is done")
check(db[di.LINEUPS].count_documents({}) == 4 and db[di.MATCH_DETAILS].count_documents({}) == 4, "4 lineup and 4 match-detail documents")
check(db[di.PLAYERS].count_documents({}) == 18, f"18 player documents including pages 2-3: {db[di.PLAYERS].count_documents({})}")
check(db[di.COACHES].count_documents({}) == 3, "3 coaches, shared coach stored once")
check(usage(db) == 17, "17 requests counted for the day")
lineup = db[di.LINEUPS].find_one({"fixture_id": 1001})
check(lineup["params"] == {"id": "1001"} and lineup["source"] == "api-football" and isinstance(lineup["payload"], list), "lineup document uses the wrapped format")
details = db[di.MATCH_DETAILS].find_one({"fixture_id": 1001})
check(set(details["payload"]) == {"events", "statistics", "players"}, "match details hold events, statistics and players")
player = db[di.PLAYERS].find_one({"player_id": 3331})
check(player["team_id"] == 33 and player["params"]["page"] == "3", "player documents keep team, season and page")
check("1 fixtures came back without lineups" in out, "status reports the fixture with no lineups")
print("\n--- status output after full run ---\n" + out)

# --- rerun sends nothing -------------------------------------------------------
api = FakeApi()
run_main("t_main", api)
check(api.calls == [], "rerun after everything is done sends no requests")

# --- daily quota reached ----------------------------------------------------
db = fresh_db("t_quota")
api = FakeApi(quota_after=5)
out, err = run_main("t_quota", api)
check(len(api.calls) == 6 and "quota is used up" in err, f"run stops when the API reports the daily limit: {len(api.calls)} calls")
check(usage(db) == 100, "day marked as used up")
api = FakeApi()
run_main("t_quota", api)
check(api.calls == [], "same day rerun sends nothing")
api = FakeApi()
run_main("t_quota", api, day="2026-12-01")
check(len(api.calls) == 12 and db[di.TASKS].count_documents({"status": "pending"}) == 0, f"next day finishes the remaining work: {len(api.calls)} calls")

# --- API's own remaining count is respected ---------------------------------
fresh_db("t_header")
api = FakeApi(header_remaining=2)
run_main("t_header", api)
check(len(api.calls) == 3, f"stops when the API's remaining-requests header reaches 0: {len(api.calls)} calls")

# --- one bad fixture does not stop the run ----------------------------------
db = fresh_db("t_fail")
api = FakeApi(fail_fixtures={900})
out, err = run_main("t_fail", api)
bad = db[di.TASKS].find_one({"_id": "lineups:000000900"})
check(bad["status"] == "pending" and bad["attempts"] == 1 and "not available" in bad["last_error"], "failed fixture recorded with its error")
check(db[di.TASKS].count_documents({"status": "pending"}) == 1, "all other tasks still completed")
check(sum(1 for path, params in api.calls if params.get("id") == 900) == 1, "failed fixture tried once per run, not repeated")
for day in ("2026-12-01", "2026-12-02"):
	run_main("t_fail", FakeApi(fail_fixtures={900}), day=day)
api = FakeApi(fail_fixtures={900})
out, err = run_main("t_fail", api, day="2026-12-03")
check(api.calls == [] and "gave up after 3 attempts" in out, "after 3 attempts the fixture is skipped and reported")

# --- systemic failure stops quickly ---------------------------------------------
fresh_db("t_broken")
api = FakeApi(fail_all=True)
out, err = run_main("t_broken", api)
check(len(api.calls) == 3 and "3 failed requests in a row" in err, f"stops after 3 failures in a row: {len(api.calls)} calls")

# --- free plan page limit ---------------------------------------------------------
db = fresh_db("t_pages")
api = FakeApi(pages={33: 4})
out, err = run_main("t_pages", api)
pages_requested = sorted(params["page"] for path, params in api.calls if path == "/players" and params["team"] == 33)
check(pages_requested == [1, 1, 2, 2, 3, 3], f"pages past 3 are never requested on the free plan: {pages_requested}")
check(not any("failed" in line for line in err.splitlines()), "no failed requests from the page limit")
check(db[di.TASKS].count_documents({"block": "players", "params.page": 4, "status": "pending", "attempts": 0}) == 2, "page 4 tasks kept for a paid plan, untouched")
check("2 player pages are past page 3" in out, "status reports the skipped pages")
check("About 0 requests left" in out, "skipped pages aren't counted as work left")
api = FakeApi(pages={33: 4})
run_main("t_pages", api, day="2026-12-01")
check(api.calls == [], "next day on the free plan sends nothing for the skipped pages")
api = FakeApi(pages={33: 4}, page_cap=None)
run_main("t_pages", api, "--max-page", "0", day="2026-12-02")
check(sorted((p["season"], p["page"]) for _, p in api.calls) == [(2023, 4), (2024, 4)], f"--max-page 0 fetches the skipped pages: {api.calls}")
check(db[di.TASKS].count_documents({"status": "pending"}) == 0, "every task done after the paid-plan run")

# --- daily limit flag -----------------------------------------------------------
fresh_db("t_limit")
api = FakeApi()
run_main("t_limit", api, "--daily-limit", "5")
check(len(api.calls) == 5, "--daily-limit caps requests per day")

# --- account check at startup ---------------------------------------------------
fresh_db("t_account")
api = FakeApi()
out, err = run_main("t_account", api, "--max-requests", "1")
check(len(api.status_calls) == 1, "each run asks /status once")
check("API key ...-key: Free plan, 0 of 100 requests used today" in out and "this script has counted 0 today for this key" in out, f"startup line shows the masked key and both counts: {out.splitlines()[:1]}")
check("fake-key" not in out + err, "the full key is never printed")
check(usage(MONGO["t_account"]) == 1, "/status is not counted as a request")

fresh_db("t_account_low")
api = FakeApi(status_current=99)
run_main("t_account_low", api)
check(len(api.calls) == 1, f"account with 1 request left: run sends 1 and stops: {len(api.calls)} calls")

fresh_db("t_account_used")
api = FakeApi(status_current=100)
out, err = run_main("t_account_used", api)
check(api.calls == [], "account already used up: run sends nothing")

fresh_db("t_account_error")
api = FakeApi(status_error={"token": "Error/Missing application key"})
out, err = run_main("t_account_error", api)
check("could not read the account status" in out and len(api.calls) == 17, f"/status error: warns and runs as before: {len(api.calls)} calls")

api = FakeApi()
run_main("t_account", api, "--status")
check(api.status_calls == [] and api.calls == [], "--status sends no requests at all, not even /status")

fresh_db("t_account_limit")
api = FakeApi(status_error={"requests": "You have reached the request limit for the day"})
out, err = run_main("t_account_limit", api)
check("this account has no requests left today" in out and api.calls == [], "account at its limit: says so plainly and sends nothing")
check(usage(MONGO["t_account_limit"]) == 100, "account at its limit: its counter is marked full")

# --- two keys, two machines, one database ----------------------------------------
db = fresh_db("t_keys")
both = ("key-of-you-1111", "key-of-friend-2222")
api_you = FakeApi(keys=both)
run_main("t_keys", api_you, "--daily-limit", "3", key=both[0])
check(len(api_you.calls) == 3 and usage(db, both[0]) == 3, "your key spends its own 3")
api_you = FakeApi(keys=both)
run_main("t_keys", api_you, "--daily-limit", "3", key=both[0])
check(api_you.calls == [], "your key used up: same-day rerun sends nothing")
api_friend = FakeApi(keys=both)
out, err = run_main("t_keys", api_friend, "--daily-limit", "3", key=both[1])
check(len(api_friend.calls) == 3 and usage(db, both[1]) == 3, "friend's key has its own counter and spends its own 3")
check(not {repr(c) for c in api_you.calls} & {repr(c) for c in api_friend.calls}, "the second key fetched new work, not the same tasks")
check("key ...1111: 3 of 3" in out and "key ...2222: 3 of 3 (this run's key)" in out, "status lists today's usage per key")
stored = str(list(db[di.USAGE].find()))
check(not any(k in stored for k in both), "the database stores a fingerprint of each key, never the key itself")

# --- reservations: another machine's task is skipped until it expires ----------------
db = fresh_db("t_claims")
run_main("t_claims", FakeApi(), "--max-requests", "0")  # creates the tasks, sends nothing
future = di.timestamp(di.utc_now() + di.timedelta(minutes=5))
db[di.TASKS].update_one({"_id": "lineups:000000900"}, {"$set": {"claimed_by": "other-run", "claimed_until": future}})
api = FakeApi()
run_main("t_claims", api, "--max-requests", "1")
check(api.calls == [("/fixtures", {"id": 1001})], f"task reserved by another run is skipped: {api.calls}")
past = di.timestamp(di.utc_now() - di.timedelta(minutes=1))
db[di.TASKS].update_one({"_id": "lineups:000000900"}, {"$set": {"claimed_until": past}})
api = FakeApi()
run_main("t_claims", api, "--max-requests", "1")
check(api.calls == [("/fixtures", {"id": 900})], f"expired reservation is taken over: {api.calls}")
check(db[di.TASKS].count_documents({"claimed_until": {"$exists": True}}) == 0, "finished tasks keep no reservation")

db = fresh_db("t_claims_quota")
run_main("t_claims_quota", FakeApi(quota_after=2))
check(db[di.TASKS].count_documents({"claimed_until": {"$exists": True}}) == 0, "quota stop hands the task in hand back")

# --- fixtures written by another loader, without params ------------------------------
db = MONGO["t_other_loader"]
db[di.FIXTURES].insert_many([
	fixture(1001, "39", "2024", "Regular Season - 1", 33, 36),
	other_loader_fixture(3001, "61", "2024", "Regular Season - 1", 77, 78),
	other_loader_fixture(3002, "2", "2024", "2nd Qualifying Round", 5003, 5004),
])
out, err = run_main("t_other_loader", FakeApi(), "--status")
check(db[di.TASKS].find_one({"_id": "lineups:000003001"}) is not None, "fixture without params still gets a lineup task")
check(db[di.TASKS].find_one({"_id": "players:2024:0000077:001"}) is not None, "season is read from the payload")
check(db[di.TASKS].find_one({"_id": "lineups:000003002"}) is None, "qualifier without params is still skipped")

print("\nALL TESTS PASSED")
