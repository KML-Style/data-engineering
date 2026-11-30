import os
import unittest
from unittest.mock import patch

from ingest.youtube.youtube_api import (
    YouTubeAPIError,
    _duration_seconds,
    fetch_metadata,
    search_videos,
)


class YouTubeAPITests(unittest.TestCase):
    @patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"})
    @patch("ingest.youtube.youtube_api.requests.get")
    def test_search_maps_official_api_results(self, get):
        response = get.return_value
        response.status_code = 200
        response.json.return_value = {
            "items": [
                {
                    "id": {"videoId": "abcdefghijk"},
                    "snippet": {"title": "Match", "channelTitle": "Club"},
                }
            ]
        }

        results = search_videos("club match", 5)

        self.assertEqual(
            results,
            [{"id": "abcdefghijk", "title": "Match", "channel": "Club"}],
        )
        self.assertEqual(get.call_args.kwargs["params"]["maxResults"], 5)
        self.assertEqual(get.call_args.kwargs["params"]["key"], "test-key")

    @patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"})
    @patch("ingest.youtube.youtube_api.requests.get")
    def test_metadata_maps_duration_and_publication_date(self, get):
        response = get.return_value
        response.status_code = 200
        response.json.return_value = {
            "items": [
                {
                    "snippet": {
                        "title": "Match",
                        "publishedAt": "2024-06-01T10:00:00Z",
                        "tags": ["football"],
                    },
                    "contentDetails": {"duration": "PT1H2M3S"},
                    "statistics": {"viewCount": "123"},
                }
            ]
        }

        metadata = fetch_metadata("abcdefghijk")

        self.assertEqual(metadata["upload_date"], "2024-06-01")
        self.assertEqual(metadata["duration_seconds"], 3723)
        self.assertEqual(metadata["view_count"], 123)
        self.assertEqual(metadata["tags"], ["football"])

    @patch.dict(os.environ, {"YOUTUBE_API_KEY": "test-key"})
    @patch("ingest.youtube.youtube_api.requests.get")
    def test_quota_error_is_reported_without_exposing_key(self, get):
        response = get.return_value
        response.status_code = 403
        response.json.return_value = {
            "error": {"errors": [{"reason": "quotaExceeded"}]}
        }

        with self.assertRaisesRegex(YouTubeAPIError, "quotaExceeded") as error:
            search_videos("club match", 5)

        self.assertNotIn("test-key", str(error.exception))

    def test_iso_duration_parser_handles_days_and_minutes(self):
        self.assertEqual(_duration_seconds("P1DT2H3M4S"), 93784)
        self.assertEqual(_duration_seconds("PT45M"), 2700)
        self.assertIsNone(_duration_seconds("unknown"))


if __name__ == "__main__":
    unittest.main()
