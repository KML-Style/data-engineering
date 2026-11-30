import unittest

from ingest.youtube.utils import parse_args


class UtilsTests(unittest.TestCase):
    def test_cli_arguments_parse_with_mongodb_default(self):
        args = parse_args(["--dry-run"])

        self.assertEqual(args.mongo_db, "banality_bronze")
        self.assertEqual(args.languages, ["fr", "en", "es"])
        self.assertFalse(args.retry_rejections)

    def test_cli_rejects_more_results_than_youtube_api_allows(self):
        with self.assertRaises(SystemExit):
            parse_args(["--max-results", "51"])


if __name__ == "__main__":
    unittest.main()
