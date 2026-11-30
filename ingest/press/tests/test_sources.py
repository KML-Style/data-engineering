import unittest
from typing import Any, Iterable, Mapping
from unittest.mock import Mock, patch

from ingest.press import extractor as press_extractor
from ingest.press import main as press_main
from ingest.press.core import save_bronze
from ingest.press.sources import (
    MaxifootArchiveSource,
    MAXIFOOT_ARCHIVE_MONTHS,
    SOURCES,
)
from ingest.press.storage import PressStore


class MemoryStore:
    def __init__(self):
        self.bronze = {}
        self.bronze_lists = {}
        self.silver = {}
        self.states = {}

    def ping(self) -> None:
        pass

    def upsert_bronze_list(
        self,
        source_name: str,
        articles: Iterable[Mapping[str, Any]],
    ) -> None:
        self.bronze_lists[source_name] = [article["id"] for article in articles]

    def upsert_bronze_articles(
        self,
        articles: Iterable[Mapping[str, Any]],
    ) -> int:
        count = 0
        for article in articles:
            self.bronze.setdefault(article["id"], {}).update(article)
            count += 1
        return count

    def bronze_content_ids(self, article_ids: list[str]) -> set[str]:
        return {
            article_id
            for article_id in article_ids
            if isinstance(self.bronze.get(article_id, {}).get("content"), str)
        }

    def iter_bronze_articles(self) -> Iterable[dict[str, Any]]:
        for article_id in sorted(self.bronze):
            article = self.bronze[article_id]
            if isinstance(article.get("content"), str):
                yield dict(article)

    def replace_bronze_article(self, article: Mapping[str, Any]) -> None:
        self.bronze[article["id"]] = dict(article)

    def get_silver_article(self, article_id: str) -> dict[str, Any] | None:
        article = self.silver.get(article_id)
        return dict(article) if article else None

    def replace_silver_article(self, article: Mapping[str, Any]) -> None:
        self.silver[article["id"]] = dict(article)

    def delete_silver_article(self, article_id: str) -> None:
        self.silver.pop(article_id, None)

    def get_cleaning_state(self, article_id: str) -> dict[str, Any] | None:
        state = self.states.get(article_id)
        return dict(state) if state else None

    def replace_cleaning_state(
        self,
        article_id: str,
        state: Mapping[str, Any],
    ) -> None:
        self.states[article_id] = dict(state)


class MaxifootPipelineTests(unittest.TestCase):
    def test_maxifoot_is_the_only_active_source_for_all_season_months(self):
        self.assertEqual(len(SOURCES), 12)
        self.assertTrue(all(isinstance(source, MaxifootArchiveSource) for source in SOURCES))
        self.assertTrue(all(source.extract_content for source in SOURCES))
        self.assertEqual(
            [source.archive_url.rsplit("-", 1)[-1] for source in SOURCES],
            [f"{archive_id}.htm" for archive_id, _, _ in MAXIFOOT_ARCHIVE_MONTHS],
        )
        self.assertEqual(
            [archive_id for archive_id, _, _ in MAXIFOOT_ARCHIVE_MONTHS],
            list(range(29, 17, -1)),
        )
        self.assertEqual(SOURCES[0].start_date.isoformat(), "2024-07-01")
        self.assertEqual(SOURCES[-1].end_date.isoformat(), "2025-06-30")
        self.assertEqual(
            [source.start_date.strftime("%Y-%m") for source in SOURCES],
            [
                *(f"2024-{month:02d}" for month in range(7, 13)),
                *(f"2025-{month:02d}" for month in range(1, 7)),
            ],
        )

    def test_maxifoot_archive_collects_july_2024_articles(self):
        source = next(
            source for source in SOURCES if isinstance(source, MaxifootArchiveSource)
        )
        html = b"""
            <a href="/football/article-61978.htm">
                31/07/2024 - Interview du joueur
            </a>
            <a href="/football/article-61979.htm">
                01/08/2024 - Article hors du mois demand\xc3\xa9
            </a>
            <a href="/football/article-66708.htm">Article mis en avant</a>
        """
        response = Mock(content=html)
        response.raise_for_status = Mock()

        with patch("ingest.press.sources.requests.get", return_value=response) as get:
            articles = source.collect()

        get.assert_called_once_with(
            source.archive_url,
            headers={"User-Agent": "PressCollector/1.0"},
            timeout=30,
        )
        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["published"], "2024-07-31")
        self.assertEqual(articles[0]["title"], "Interview du joueur")
        self.assertEqual(articles[0]["tags"], ["article", "ligue-1"])

    def test_main_extracts_maxifoot_article_content(self):
        article = {"id": "article-1"}
        source = Mock(name="Maxifoot", extract_content=True)
        source.name = "Maxifoot Ligue 1 Archives 2024-07"
        source.collect.return_value = [article]

        store: PressStore = MemoryStore()
        with patch.object(press_main, "SOURCES", [source]), \
                patch.object(press_main, "save_bronze"), \
                patch.object(press_main, "extract_article", return_value={"content": "text"}) as extract, \
                patch("ingest.press.main.time.sleep"):
            press_main.main(store=store)

        extract.assert_called_once_with(article, store=store)

    def test_extractor_stores_fetched_content_in_bronze(self):
        article = {
            "id": "article-1",
            "source": "Maxifoot",
            "url": "https://www.maxifoot.fr/football/article-61978.htm",
        }

        store = Mock()
        with patch("ingest.press.extractor.fetch_html", return_value="<html></html>"), \
                patch("ingest.press.extractor.trafilatura.extract", return_value="Article text"), \
                patch("ingest.press.extractor.main_video", return_value=None):
            result = press_extractor.extract_article(article, store=store)

        self.assertEqual(result["content"], "Article text")
        store.replace_bronze_article.assert_called_once_with(result)

    def test_save_bronze_upserts_articles_to_store(self):
        store = Mock()
        articles = [{"id": "article-1"}]
        source_name = "Maxifoot Ligue 1 Archives 2024-07"

        result = save_bronze(source_name, articles, store=store)

        store.upsert_bronze_list.assert_called_once_with(source_name, articles)
        store.upsert_bronze_articles.assert_called_once_with(articles)
        self.assertIs(result, store.upsert_bronze_articles.return_value)

    def test_main_respects_zero_limit_for_maxifoot_source(self):
        article = {"id": "article-1"}
        source = Mock(
            name="Maxifoot Ligue 1 Archives 2024-07",
            extract_content=True,
        )
        source.name = "Maxifoot Ligue 1 Archives 2024-07"
        source.collect.return_value = [article]

        store: PressStore = MemoryStore()
        with patch.object(press_main, "SOURCES", [source]), \
                patch.object(press_main, "save_bronze"), \
                patch.object(press_main, "extract_article") as extract:
            press_main.main(limit_per_source=0, store=store)

        extract.assert_not_called()


if __name__ == "__main__":
    unittest.main()
