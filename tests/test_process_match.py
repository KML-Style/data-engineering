import unittest
from types import SimpleNamespace
from unittest.mock import patch

from ingest.youtube.process_match import process_match
from ingest.youtube.youtube_api import YouTubeAPIError


class ProcessMatchTests(unittest.TestCase):
    def test_search_failure_is_retryable_not_a_no_video_result(self):
        match = {
            "league_id": 61,
            "home_names": ["Home"],
            "away_names": ["Away"],
        }
        args = SimpleNamespace(
            per_match=1,
            max_results=10,
            sleep=0,
            retry_rejections=False,
        )

        with patch(
            "ingest.youtube.process_match.search_videos",
            side_effect=YouTubeAPIError("temporary API failure"),
        ) as search:
            _, stats = process_match(None, match, args)

        search.assert_called_once()
        self.assertEqual(stats["retryable_errors"], 1)
        self.assertEqual(stats["linked"], 0)


if __name__ == "__main__":
    unittest.main()
