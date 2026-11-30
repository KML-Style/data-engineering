from datetime import datetime
import json
import logging
import os

from ingest.youtube import bronze_db as mongo

log = logging.getLogger(__name__)

LANG_BY_LEAGUE = {61:"fr", 140:"es", 39: "en", 2: "en"}
KEYWORDS = {
    "fr": [
        ("pre", "conférence de presse avant match"),
        ("post", "conférence de presse après match"),
        ("reaction", "réaction joueur après match"),
    ],
    "es": [
        ("pre", "rueda de prensa previa"),
        ("post", "rueda de prensa tras el partido"),
        ("reaction", "declaraciones jugador tras el partido"),
    ],
    "en": [
        ("pre", "press conference preview"),
        ("post", "post match press conference"),
        ("reaction", "player reaction post match"),
    ],
}

def load_aliases(path):
    if not os.path.isfile(path):
        log.warning("Aliases file not found at %s; using canonical team names", path)
        return {}
    with open(path, encoding="utf-8") as f:
        data = json.load(f)
    return {k: v for k, v in data.items() if not k.startswith("_")}


def club_names(team, aliases):
    entry = aliases.get(str(team["id"]))
    if not entry:
        return[team["name"]]
    names = list(entry.get("aliases", []))
    if entry.get("name") and entry["name"] not in names:
        names.append(entry["name"])
    return names or [team["name"]]


def get_match_from_mongo(leagues=None, season=None, date_from=None, date_to=None, team_ids=None, status=("FT", "AET", "PEN")):
    filter = {"payload.fixture.status.short": {"$in": list(status)}}
    if leagues:
        filter["payload.league.id"] = {"$in": leagues}
    if season:
        filter["payload.league.season"] = season
    if team_ids:
        filter["$or"] = [
            {"payload.teams.home.id": {"$in": team_ids}},
            {"payload.teams.away.id": {"$in": team_ids}},
        ]
    if date_from or date_to:
        dates = {}
        if date_from:
            dates["$gte"] = date_from
        if date_to:
            dates["$lte"] = date_to + "T23:59:59+00:00"
        filter["payload.fixture.date"] = dates
    return filter


def parse_match(doc, aliases):
    """Flatten a bronze document into the few fields the YouTube step needs."""
    p = doc["payload"]
    home, away = p["teams"]["home"], p["teams"]["away"]
    return {
        "fixture_id": p["fixture"]["id"],
        "date": datetime.fromisoformat(p["fixture"]["date"]),
        "league_id": p["league"]["id"],
        "league_name": p["league"].get("name"),
        "round": p["league"].get("round"),
        "home": {"id": home["id"], "name": home["name"]},
        "away": {"id": away["id"], "name": away["name"]},
        "home_names": club_names(home, aliases),
        "away_names": club_names(away, aliases),
    }


def iter_matches(db, filter, aliases, limit=0):
    cursor = db[mongo.FIXTURES].find(filter, {"payload": 1}).sort("payload.fixture.date", 1)
    if limit:
        cursor = cursor.limit(limit)
    for doc in cursor:
        yield parse_match(doc, aliases)


def build_queries(match, per_match=3):
    lang = LANG_BY_LEAGUE.get(match["league_id"], "en")
    home, away = match["home_names"][0], match["away_names"][0]
    return [
        {"kind": kind, "text": f"{home} {away} {keywords}"}
        for kind, keywords in KEYWORDS[lang][:per_match]
    ]