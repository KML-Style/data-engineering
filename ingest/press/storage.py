import os
from typing import Any, Iterable, Mapping, Protocol

from dotenv import load_dotenv
from pymongo import MongoClient, UpdateOne
from pymongo.database import Database

BRONZE_DATABASE = "banality_bronze"
SILVER_DATABASE = "banality_silver"


class PressStore(Protocol):
    def ping(self) -> None: ...

    def upsert_bronze_list(
        self,
        source_name: str,
        articles: Iterable[Mapping[str, Any]],
    ) -> None: ...

    def upsert_bronze_articles(
        self,
        articles: Iterable[Mapping[str, Any]],
    ) -> int: ...

    def bronze_content_ids(self, article_ids: list[str]) -> set[str]: ...

    def iter_bronze_articles(self) -> Iterable[dict[str, Any]]: ...

    def replace_bronze_article(self, article: Mapping[str, Any]) -> None: ...

    def get_silver_article(self, article_id: str) -> dict[str, Any] | None: ...

    def replace_silver_article(self, article: Mapping[str, Any]) -> None: ...

    def delete_silver_article(self, article_id: str) -> None: ...

    def get_cleaning_state(self, article_id: str) -> dict[str, Any] | None: ...

    def replace_cleaning_state(
        self,
        article_id: str,
        state: Mapping[str, Any],
    ) -> None: ...


class MongoPressStore:
    def __init__(self, bronze_database: Database, silver_database: Database):
        self.bronze_lists = bronze_database["raw_lists"]
        self.bronze_articles = bronze_database["raw_articles"]
        self.silver_articles = silver_database["cleaned_articles"]
        self.cleaning_state = silver_database["cleaning_state"]

    def ping(self) -> None:
        self.bronze_articles.database.client.admin.command("ping")

    def upsert_bronze_list(
        self,
        source_name: str,
        articles: Iterable[Mapping[str, Any]],
    ) -> None:
        article_ids = []
        for article in articles:
            article_id = article.get("id")
            if not isinstance(article_id, str) or not article_id:
                raise ValueError("Bronze article has no valid id")
            article_ids.append(article_id)
        self.bronze_lists.replace_one(
            {"_id": source_name},
            {
                "_id": source_name,
                "source": source_name,
                "article_ids": article_ids,
                "article_count": len(article_ids),
            },
            upsert=True,
        )

    def upsert_bronze_articles(
        self,
        articles: Iterable[Mapping[str, Any]],
    ) -> int:
        operations = []
        for article in articles:
            article_id = article.get("id")
            if not isinstance(article_id, str) or not article_id:
                raise ValueError("Bronze article has no valid id")
            operations.append(
                UpdateOne(
                    {"_id": article_id},
                    {"$set": dict(article)},
                    upsert=True,
                )
            )
        if not operations:
            return 0
        result = self.bronze_articles.bulk_write(operations, ordered=False)
        return result.upserted_count + result.modified_count

    def bronze_content_ids(self, article_ids: list[str]) -> set[str]:
        if not article_ids:
            return set()
        return {
            document["_id"]
            for document in self.bronze_articles.find(
                {
                    "_id": {"$in": article_ids},
                    "content": {"$type": "string"},
                },
                {"_id": 1},
            )
        }

    def iter_bronze_articles(self) -> Iterable[dict[str, Any]]:
        cursor = self.bronze_articles.find(
            {"content": {"$type": "string"}}
        ).sort("_id", 1)
        for document in cursor:
            article = dict(document)
            article["id"] = article.pop("_id")
            yield article

    def replace_bronze_article(self, article: Mapping[str, Any]) -> None:
        article_id = article.get("id")
        if not isinstance(article_id, str) or not article_id:
            raise ValueError("Bronze article has no valid id")
        replacement = dict(article)
        replacement["_id"] = article_id
        self.bronze_articles.replace_one(
            {"_id": article_id},
            replacement,
            upsert=True,
        )

    def get_silver_article(self, article_id: str) -> dict[str, Any] | None:
        document = self.silver_articles.find_one({"_id": article_id})
        if document is None:
            return None
        article = dict(document)
        article["id"] = article.pop("_id")
        return article

    def replace_silver_article(self, article: Mapping[str, Any]) -> None:
        article_id = article.get("id")
        if not isinstance(article_id, str) or not article_id:
            raise ValueError("Silver article has no valid id")
        replacement = dict(article)
        replacement["_id"] = article_id
        self.silver_articles.replace_one(
            {"_id": article_id},
            replacement,
            upsert=True,
        )

    def delete_silver_article(self, article_id: str) -> None:
        self.silver_articles.delete_one({"_id": article_id})

    def get_cleaning_state(self, article_id: str) -> dict[str, Any] | None:
        document = self.cleaning_state.find_one({"_id": article_id})
        if document is None:
            return None
        state = dict(document)
        state.pop("_id", None)
        return state

    def replace_cleaning_state(
        self,
        article_id: str,
        state: Mapping[str, Any],
    ) -> None:
        self.cleaning_state.replace_one(
            {"_id": article_id},
            {"_id": article_id, **dict(state)},
            upsert=True,
        )


_client: MongoClient | None = None
_store: PressStore | None = None


def get_press_store() -> PressStore:
    global _client, _store
    if _store is not None:
        return _store

    load_dotenv(override=False)
    uri = os.environ.get("MONGODB_URI", "").strip()
    if not uri:
        raise ValueError("Missing required MongoDB configuration: MONGODB_URI")
    _client = MongoClient(uri)
    _store = MongoPressStore(
        _client[BRONZE_DATABASE],
        _client[SILVER_DATABASE],
    )
    return _store


def close_mongodb() -> None:
    global _client, _store
    if _client is not None:
        _client.close()
    _client = None
    _store = None
