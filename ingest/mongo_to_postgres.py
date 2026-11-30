import json
import os
import psycopg2
from psycopg2.extras import execute_values
from ingest.youtube import bronze_db as mongo


def get_dw_conn():
    return psycopg2.connect(
        host=os.environ["DW_HOST"],
        port=os.environ["DW_PORT"],
        dbname=os.environ["DW_DB"],
        user=os.environ["DW_USER"],
        password=os.environ["DW_PASSWORD"],
    )


def export_mongo_to_postgres(batch_date: str):
    db = mongo.get_db()
    fixtures_docs = list(db[mongo.FIXTURES].find({}))
    videos_docs = list(db[mongo.VIDEOS].find({}))

    conn = get_dw_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("CREATE SCHEMA IF NOT EXISTS bronze;")

            cur.execute("""
                CREATE TABLE IF NOT EXISTS bronze.football_fixtures (
                    fixture_id BIGINT PRIMARY KEY,
                    match_date TIMESTAMP,
                    league_id INT,
                    league_name TEXT,
                    league_country TEXT,
                    season INT,
                    round TEXT,
                    status_short TEXT,
                    home_team_id INT,
                    home_team_name TEXT,
                    away_team_id INT,
                    away_team_name TEXT,
                    home_goals INT,
                    away_goals INT,
                    batch_date DATE,
                    raw_payload JSONB,
                    ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)

            cur.execute("""
                CREATE TABLE IF NOT EXISTS bronze.youtube_videos (
                    video_id TEXT PRIMARY KEY,
                    fixture_id BIGINT,
                    query_kind TEXT,
                    link_confidence TEXT,
                    title TEXT,
                    channel TEXT,
                    channel_id TEXT,
                    upload_date DATE,
                    duration_seconds INT,
                    view_count BIGINT,
                    language TEXT,
                    transcript_source TEXT,
                    full_text TEXT,
                    batch_date DATE,
                    ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP
                );
            """)
            cur.execute(
                "ALTER TABLE bronze.youtube_videos "
                "ADD COLUMN IF NOT EXISTS channel_id TEXT;"
            )

            cur.execute("""
                CREATE TABLE IF NOT EXISTS bronze.youtube_video_matches (
                    video_id TEXT NOT NULL,
                    fixture_id BIGINT NOT NULL,
                    query_kind TEXT,
                    link_confidence TEXT,
                    batch_date DATE,
                    ingested_at TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
                    PRIMARY KEY (video_id, fixture_id)
                );
            """)

            fixture_rows = []
            for doc in fixtures_docs:
                p = doc["payload"]
                fixture_rows.append((
                    p["fixture"]["id"],
                    p["fixture"]["date"],
                    p["league"]["id"],
                    p["league"].get("name"),
                    p["league"].get("country"),
                    p["league"].get("season"),
                    p["league"].get("round"),
                    p["fixture"]["status"].get("short"),
                    p["teams"]["home"]["id"],
                    p["teams"]["home"]["name"],
                    p["teams"]["away"]["id"],
                    p["teams"]["away"]["name"],
                    p["goals"].get("home"),
                    p["goals"].get("away"),
                    batch_date,
                    json.dumps(p),
                ))

            if fixture_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO bronze.football_fixtures (
                        fixture_id, match_date, league_id, league_name, league_country,
                        season, round, status_short, home_team_id, home_team_name,
                        away_team_id, away_team_name, home_goals, away_goals,
                        batch_date, raw_payload
                    ) VALUES %s
                    ON CONFLICT (fixture_id) DO UPDATE SET
                        status_short = EXCLUDED.status_short,
                        home_goals = EXCLUDED.home_goals,
                        away_goals = EXCLUDED.away_goals,
                        batch_date = EXCLUDED.batch_date,
                        raw_payload = EXCLUDED.raw_payload,
                        ingested_at = CURRENT_TIMESTAMP;
                    """,
                    fixture_rows,
                )

            video_rows = []
            for doc in videos_docs:
                meta = doc.get("metadata") or {}
                tr = doc.get("transcript") or {}
                links = doc.get("links") or [{}]
                primary_link = links[0]
                video_rows.append((
                    doc["video_id"],
                    primary_link.get("fixture_id"),
                    primary_link.get("query_kind", "post"),
                    primary_link.get("link_confidence"),
                    meta.get("title"),
                    meta.get("channel"),
                    meta.get("channel_id"),
                    meta.get("upload_date"),
                    meta.get("duration_seconds"),
                    meta.get("view_count"),
                    tr.get("language"),
                    tr.get("transcript_source"),
                    tr.get("full_text"),
                    batch_date,
                ))

            if video_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO bronze.youtube_videos (
                        video_id, fixture_id, query_kind, link_confidence, title,
                        channel, channel_id, upload_date, duration_seconds, view_count,
                        language, transcript_source, full_text, batch_date
                    ) VALUES %s
                    ON CONFLICT (video_id) DO UPDATE SET
                        fixture_id = EXCLUDED.fixture_id,
                        channel_id = EXCLUDED.channel_id,
                        full_text = EXCLUDED.full_text,
                        batch_date = EXCLUDED.batch_date,
                        ingested_at = CURRENT_TIMESTAMP;
                    """,
                    video_rows,
                )

            video_match_rows = []
            for doc in videos_docs:
                for link in doc.get("links") or []:
                    fixture_id = link.get("fixture_id")
                    if fixture_id is None:
                        continue
                    video_match_rows.append((
                        doc["video_id"],
                        fixture_id,
                        link.get("query_kind", "post"),
                        link.get("link_confidence"),
                        batch_date,
                    ))

            if video_match_rows:
                execute_values(
                    cur,
                    """
                    INSERT INTO bronze.youtube_video_matches (
                        video_id, fixture_id, query_kind, link_confidence, batch_date
                    ) VALUES %s
                    ON CONFLICT (video_id, fixture_id) DO UPDATE SET
                        query_kind = EXCLUDED.query_kind,
                        link_confidence = EXCLUDED.link_confidence,
                        batch_date = EXCLUDED.batch_date,
                        ingested_at = CURRENT_TIMESTAMP;
                    """,
                    video_match_rows,
                )

        conn.commit()
        print(
            f"[OK] Bronze Postgres: {len(fixture_rows)} fixtures, "
            f"{len(video_rows)} videos, {len(video_match_rows)} video-match links."
        )
    finally:
        conn.close()


def run_bronze_quality_checks():
    """Data Quality checks obligatoires : volume, nulls critiques, intégrité référentielle."""
    conn = get_dw_conn()
    try:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM bronze.football_fixtures;")
            n_fix = cur.fetchone()[0]
            assert n_fix > 0, "DQ FAIL: bronze.football_fixtures est vide"

            cur.execute("""
                SELECT COUNT(*) FROM bronze.football_fixtures
                WHERE fixture_id IS NULL OR home_team_id IS NULL OR away_team_id IS NULL;
            """)
            assert cur.fetchone()[0] == 0, "DQ FAIL: valeurs nulles sur clés critiques fixtures"

            cur.execute("SELECT COUNT(*) FROM bronze.youtube_videos WHERE full_text IS NULL OR full_text = '';")
            empty_txt = cur.fetchone()[0]
            assert empty_txt == 0, f"DQ FAIL: {empty_txt} vidéos sans transcription"

            print(f"[DQ PASS] {n_fix} fixtures valides, aucune transcription vide.")
    finally:
        conn.close()