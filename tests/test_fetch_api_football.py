import os
import unittest
from unittest.mock import MagicMock, patch

from ingest.api_football.fetch_api_football import fetch_fixtures_to_mongo


class FetchFixturesTests(unittest.TestCase):
    @patch.dict(os.environ, {"API_FOOTBALL_KEY": "test-key"})
    @patch("ingest.youtube.fetch_api_football.mongo.get_db")
    @patch("ingest.youtube.fetch_api_football.requests.get")
    def test_upserts_all_fixture_statuses_without_filtering_to_full_time(
        self, get, get_db
    ):
        response = get.return_value
        response.json.return_value = {
            "errors": {},
            "response": [
                {"fixture": {"id": 1, "status": {"short": "FT"}}},
                {"fixture": {"id": 2, "status": {"short": "AET"}}},
                {"fixture": {"id": 3, "status": {"short": "PEN"}}},
            ],
        }
        collection = MagicMock()
        get_db.return_value.__getitem__.return_value = collection

        count = fetch_fixtures_to_mongo(league_id=61, season=2024)

        self.assertEqual(count, 3)
        self.assertEqual(
            get.call_args.kwargs["params"],
            {"league": 61, "season": 2024},
        )
        self.assertEqual(collection.replace_one.call_count, 3)
        collection.create_index.assert_called_once_with("fixture_id", unique=True)

    @patch.dict(os.environ, {"API_FOOTBALL_KEY": ""})
    @patch("ingest.youtube.fetch_api_football.requests.get")
    def test_missing_api_key_fails_before_network_call(self, get):
        with self.assertRaisesRegex(RuntimeError, "API_FOOTBALL_KEY"):
            fetch_fixtures_to_mongo()
        get.assert_not_called()


if __name__ == "__main__":
    unittest.main()
