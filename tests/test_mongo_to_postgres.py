import unittest
from unittest.mock import MagicMock, patch

from ingest.mongo_to_postgres import export_mongo_to_postgres
from ingest.youtube import bronze_db as mongo


class MongoToPostgresTests(unittest.TestCase):
    @patch("ingest.mongo_to_postgres.execute_values")
    @patch("ingest.mongo_to_postgres.get_dw_conn")
    @patch("ingest.mongo_to_postgres.mongo.get_db")
    def test_exports_every_video_match_link(
        self, get_db, get_dw_conn, execute_values
    ):
        video = {
            "video_id": "video-1",
            "metadata": {},
            "transcript": {},
            "links": [
                {"fixture_id": 101, "query_kind": "post", "link_confidence": "high"},
                {
                    "fixture_id": 202,
                    "query_kind": "reaction",
                    "link_confidence": "medium",
                },
            ],
        }
        fixture_collection = MagicMock()
        fixture_collection.find.return_value = []
        video_collection = MagicMock()
        video_collection.find.return_value = [video]
        collections = {
            mongo.FIXTURES: fixture_collection,
            mongo.VIDEOS: video_collection,
        }
        db = MagicMock()
        db.__getitem__.side_effect = collections.__getitem__
        get_db.return_value = db

        conn = MagicMock()
        conn.cursor.return_value.__enter__.return_value = MagicMock()
        get_dw_conn.return_value = conn

        export_mongo_to_postgres("2026-11-30")

        link_insert = next(
            call.args
            for call in execute_values.call_args_list
            if "INSERT INTO bronze.youtube_video_matches" in call.args[1]
        )
        self.assertEqual(
            link_insert[2],
            [
                ("video-1", 101, "post", "high", "2026-11-30"),
                ("video-1", 202, "reaction", "medium", "2026-11-30"),
            ],
        )


if __name__ == "__main__":
    unittest.main()
