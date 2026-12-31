import hashlib
import json
import unittest
from types import SimpleNamespace

from ai_backend.services.cliche_extractor import _extract_mentions, _select_pending


class ClicheExtractorTests(unittest.TestCase):
    def setUp(self):
        self.client = SimpleNamespace(
            chat=SimpleNamespace(
                completions=SimpleNamespace(
                    create=lambda **kwargs: SimpleNamespace(
                        choices=[
                            SimpleNamespace(
                                message=SimpleNamespace(
                                    content=json.dumps(
                                        {
                                            "cliches": [
                                                {
                                                    "expression": "collectif",
                                                    "quote": "on est restés solidaires",
                                                },
                                                {
                                                    "expression": "collectif",
                                                    "quote": "on est restés solidaires",
                                                },
                                            ]
                                        }
                                    )
                                )
                            )
                        ]
                    )
                )
            )
        )

    def test_extracts_exact_quote_positions_in_order(self):
        transcript = "on est restés solidaires; oui, on est restés solidaires."

        mentions, invalid_quotes = _extract_mentions(
            self.client, "test-model", transcript
        )

        self.assertEqual(invalid_quotes, 0)
        self.assertEqual(
            mentions,
            [
                {
                    "expression": "collectif",
                    "quote": "on est restés solidaires",
                    "start_char": 0,
                    "end_char": 24,
                },
                {
                    "expression": "collectif",
                    "quote": "on est restés solidaires",
                    "start_char": 31,
                    "end_char": 55,
                },
            ],
        )

    def test_normalizes_case_and_whitespace_but_keeps_source_quote(self):
        self.client.chat.completions.create = lambda **kwargs: SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"cliches":[{"expression":"collectif","quote":"ON EST\\nRESTÉS SOLIDAIRES"}]}'
                    )
                )
            ]
        )

        mentions, invalid_quotes = _extract_mentions(
            self.client, "test-model", "On est restés solidaires"
        )

        self.assertEqual(invalid_quotes, 0)
        self.assertEqual(mentions[0]["quote"], "On est restés solidaires")
        self.assertEqual(mentions[0]["start_char"], 0)
        self.assertEqual(mentions[0]["end_char"], 24)

    def test_skips_quote_not_present_in_transcript(self):
        self.client.chat.completions.create = lambda **kwargs: SimpleNamespace(
            choices=[
                SimpleNamespace(
                    message=SimpleNamespace(
                        content='{"cliches":[{"expression":"collectif","quote":"solidaires ensemble"}]}'
                    )
                )
            ]
        )

        mentions, invalid_quotes = _extract_mentions(
            self.client, "test-model", "on est restés solidaires"
        )

        self.assertEqual(mentions, [])
        self.assertEqual(invalid_quotes, 1)

    def test_limit_applies_to_pending_transcripts_only(self):
        videos = [
            ("video-1", "oldest transcript"),
            ("video-cached", "already processed"),
            ("video-2", "next transcript"),
            ("video-3", "deferred transcript"),
        ]
        cached = {
            "video-cached": (
                hashlib.sha256(b"already processed").hexdigest(),
                "test-model",
                "api-fingerprint",
                1,
            )
        }

        pending, unchanged, deferred = _select_pending(
            videos,
            cached,
            "test-model",
            "api-fingerprint",
            1,
            2,
        )

        self.assertEqual([video_id for video_id, _, _ in pending], ["video-1", "video-2"])
        self.assertEqual(unchanged, 1)
        self.assertEqual(deferred, 1)


if __name__ == "__main__":
    unittest.main()
