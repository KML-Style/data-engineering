import os
from dotenv import load_dotenv
from pymongo import ASCENDING, MongoClient

load_dotenv()

DB_NAME = "banality_bronze"

FIXTURES = "raw_football_fixtures"
VIDEOS = "raw_youtube"  
SEARCH_LOG = "youtube_search_log"  
REJECTIONS = "youtube_rejections"  


def get_db(uri=None, db_name=None):
    """Connect to MongoDB. URI order: argument, env MONGO_URI, local default."""
    uri = uri or os.getenv("MONGO_URI") or "mongodb://localhost:27017"
    return MongoClient(uri)[db_name or DB_NAME]


def ensure_indexes(db):
    db[VIDEOS].create_index([("video_id", ASCENDING)], unique=True)
    db[SEARCH_LOG].create_index([("fixture_id", ASCENDING)], unique=True)
    db[REJECTIONS].create_index([("video_id", ASCENDING), ("scope", ASCENDING)])
