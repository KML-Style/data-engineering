import unittest
from unittest.mock import MagicMock, patch

from ingest.youtube import bronze_db as mongo
from ingest.youtube.fetch_youtube import main


class FetchYoutubeTests(unittest.TestCase):
    @patch("ingest.youtube.fetch_youtube.iter_matches")
    @patch("ingest.youtube.fetch_youtube.get_match_from_mongo", return_value={})
    @patch("ingest.youtube.fetch_youtube.load_aliases", return_value={})
    @patch("ingest.youtube.fetch_youtube.mongo.ensure_indexes")
    @patch("ingest.youtube.fetch_youtube.mongo.get_db")
    def test_limit_applies_after_completed_matches_are_excluded(
        self, get_db, ensure_indexes, load_aliases, get_match_filter, iter_matches
    ):
        search_collection = MagicMock()
        search_collection.find.return_value = [
            {"fixture_id": 101},
            {"fixture_id": 202},
        ]
        db = MagicMock()
        db.__getitem__.side_effect = lambda name: search_collection
        get_db.return_value = db
        iter_matches.return_value = []

        main(["--league", "61", "--season", "2024", "--limit", "1", "--dry-run"])

        match_filter = iter_matches.call_args.args[1]
        self.assertEqual(set(match_filter["fixture_id"]["$nin"]), {101, 202})
        self.assertEqual(iter_matches.call_args.args[3], 1)


if __name__ == "__main__":
    unittest.main()
