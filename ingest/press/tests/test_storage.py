import os
import unittest
from unittest.mock import MagicMock, call, patch

from ingest.press import storage


class MongoStorageTests(unittest.TestCase):
    def setUp(self):
        storage.close_mongodb()

    def tearDown(self):
        storage.close_mongodb()

    def test_requires_mongodb_uri(self):
        with patch.dict(os.environ, {}, clear=True), patch.object(
            storage,
            "load_dotenv",
        ):
            with self.assertRaisesRegex(ValueError, "MONGODB_URI"):
                storage.get_press_store()

    def test_reuses_client_and_routes_collections_to_requested_databases(self):
        client = MagicMock()
        bronze_database = MagicMock()
        silver_database = MagicMock()

        def database_for_name(name):
            return {
                storage.BRONZE_DATABASE: bronze_database,
                storage.SILVER_DATABASE: silver_database,
            }[name]

        client.__getitem__.side_effect = database_for_name
        with patch.dict(
            os.environ,
            {
                "MONGODB_URI": "mongodb+srv://example.invalid",
            },
            clear=True,
        ), patch.object(storage, "MongoClient", return_value=client) as factory:
            first = storage.get_press_store()
            second = storage.get_press_store()

        self.assertIs(first, second)
        factory.assert_called_once_with("mongodb+srv://example.invalid")
        self.assertEqual(
            client.__getitem__.call_args_list,
            [call(storage.BRONZE_DATABASE), call(storage.SILVER_DATABASE)],
        )
        self.assertEqual(first.bronze_lists, bronze_database["raw_lists"])
        self.assertEqual(first.bronze_articles, bronze_database["raw_articles"])
        self.assertEqual(first.silver_articles, silver_database["cleaned_articles"])
        self.assertEqual(first.cleaning_state, silver_database["cleaning_state"])


if __name__ == "__main__":
    unittest.main()
