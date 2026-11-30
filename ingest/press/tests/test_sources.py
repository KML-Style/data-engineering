import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import Mock, patch

from ingest.press import main as press_main
from ingest.press.sources import (
    BeINSource,
    ListingSource,
    SOURCES,
    extract_bein_links,
)


class ListingSourceTests(unittest.TestCase):
    def test_registered_sources_match_relevant_pages_only(self):
        sources = {source.name: source for source in SOURCES}

        footmercato = sources["Foot Mercato"]
        fm_url = "https://www.footmercato.net/videos/123-entretien-avec-un-joueur"
        self.assertIsNotNone(footmercato.matches(fm_url, "Interview du joueur"))
        self.assertIsNone(footmercato.matches(fm_url, "Résumé du match"))

        flash = sources["Foot Mercato Ligue 1"]
        flash_url = "https://www.footmercato.net/a1234567890-article-de-ligue-1"
        self.assertIsNotNone(flash.matches(flash_url))
        self.assertIsNone(flash.matches(
            "https://www.footmercato.net/videos/123-resume-de-match"
        ))

        uefa = sources["UEFA"]
        uefa_url = (
            "https://www.uefa.com/uefachampionsleague/video/"
            "02aa-1234-5678-1000--press-conference/"
        )
        self.assertIsNotNone(uefa.matches(uefa_url, "Champions League press conference"))
        self.assertIsNone(uefa.matches(uefa_url, "Match highlights"))

    def test_bein_source_uses_dedicated_collector_without_duplicate_bronze(self):
        source = next(source for source in SOURCES if source.name == "beIN SPORTS")
        self.assertIsInstance(source, BeINSource)
        articles = [{"id": f"article-{index}"} for index in range(13)]

        with patch("ingest.press.sources.collect_bein", return_value=articles) as collect:
            self.assertEqual(source.collect(), articles)

        collect.assert_called_once_with(include_videos=False, write_bronze=False)

    def test_collect_creates_articles_for_matching_links(self):
        source = ListingSource(
            "Test",
            seeds=["https://example.test/videos/"],
            path_re=r"/videos/\d+-[^/]+$",
            title_re=r"interview",
            tags=("video",),
        )
        links = [
            {"title": "Interview joueur", "url": "https://example.test/videos/123-interview"},
            {"title": "Résumé", "url": "https://example.test/videos/456-resume"},
        ]

        class FakeLocator:
            def evaluate_all(self, _script):
                return links

        class FakePage:
            def goto(self, *_args, **_kwargs):
                pass

            def wait_for_timeout(self, _duration):
                pass

            def locator(self, _selector):
                return FakeLocator()

        class FakeBrowser:
            closed = False

            def new_page(self, **_kwargs):
                return FakePage()

            def close(self):
                self.closed = True

        browser = FakeBrowser()

        class FakeChromium:
            def launch(self, **_kwargs):
                return browser

        class FakePlaywright:
            chromium = FakeChromium()

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                pass

        with patch("playwright.sync_api.sync_playwright", return_value=FakePlaywright()):
            with patch("ingest.press.sources.time.sleep"):
                articles = source.collect()

        self.assertEqual(len(articles), 1)
        self.assertEqual(articles[0]["title"], "Interview joueur")
        self.assertEqual(articles[0]["tags"], ["video"])
        self.assertTrue(browser.closed)

    def test_footmercato_flash_collects_all_article_links_in_its_panel(self):
        source = ListingSource(
            "Foot Mercato Ligue 1",
            seeds=["https://www.footmercato.net/france/ligue-1/club#tabFlash"],
            path_re=r"/a\d+-[^/]+$",
            link_selector="#tabFlash a[href]",
            tags=("article", "flash", "ligue-1"),
        )
        links = [
            {"title": f"Article {index}", "url": f"https://www.footmercato.net/a{index}-article"}
            for index in range(3)
        ]

        class FakeLocator:
            def evaluate_all(self, _script):
                return links

        class FakePage:
            selected = None

            def goto(self, *_args, **_kwargs):
                pass

            def wait_for_timeout(self, _duration):
                pass

            def locator(self, selector):
                self.selected = selector
                return FakeLocator()

        class FakeBrowser:
            def new_page(self, **_kwargs):
                return page

            def close(self):
                pass

        page = FakePage()

        class FakeChromium:
            def launch(self, **_kwargs):
                return FakeBrowser()

        class FakePlaywright:
            chromium = FakeChromium()

            def __enter__(self):
                return self

            def __exit__(self, *_args):
                pass

        with patch("playwright.sync_api.sync_playwright", return_value=FakePlaywright()):
            with patch("ingest.press.sources.time.sleep"):
                articles = source.collect()

        self.assertEqual(len(articles), 3)
        self.assertEqual(page.selected, "#tabFlash a[href]")
        self.assertEqual(
            [article["url"] for article in articles],
            [link["url"] for link in links],
        )

    def test_bein_collector_accepts_current_article_paths(self):
        links = [
            {
                "title": "Article",
                "url": "https://www.beinsports.com/fr-fr/football/articles/article-2026-11-30",
            },
            {
                "title": "Video",
                "url": "https://www.beinsports.com/fr-fr/football/articles-video/video-2026-11-30",
            },
        ]

        class FakeLocator:
            def evaluate_all(self, _script):
                return links

        class FakePage:
            def locator(self, _selector):
                return FakeLocator()

        result = extract_bein_links(FakePage())

        self.assertEqual(list(result), [link["url"] for link in links])
        self.assertEqual(result[links[0]["url"]]["published"], "2026-11-30")
        self.assertFalse(result[links[0]["url"]]["is_video"])
        self.assertTrue(result[links[1]["url"]]["is_video"])

    def test_main_respects_zero_limit_for_bein_source(self):
        article = {"id": "article-1"}
        source = Mock(name="beIN SPORTS", fetch_mode="requests")
        source.name = "beIN SPORTS"
        source.collect.return_value = [article]

        with TemporaryDirectory() as temp_dir:
            with patch.object(press_main, "SOURCES", [source]), \
                    patch.object(press_main, "SILVER_DIR", Path(temp_dir)), \
                    patch.object(press_main, "save_bronze"), \
                    patch.object(press_main, "extract_article") as extract:
                press_main.main(limit_per_source=0)

        extract.assert_not_called()

    def test_main_processes_all_articles_returned_by_bein_collector(self):
        source = next(source for source in SOURCES if source.name == "beIN SPORTS")
        articles = [{"id": f"article-{index}"} for index in range(13)]
        output = StringIO()

        with TemporaryDirectory() as temp_dir:
            with patch("ingest.press.sources.collect_bein", return_value=articles), \
                    patch.object(press_main, "SOURCES", [source]), \
                    patch.object(press_main, "SILVER_DIR", Path(temp_dir)), \
                    patch.object(press_main, "save_bronze"), \
                    patch.object(press_main, "extract_article", return_value=True) as extract, \
                    patch("ingest.press.main.time.sleep"), \
                    redirect_stdout(output):
                press_main.main()

        self.assertEqual(extract.call_count, 13)
        self.assertIn("[beIN SPORTS] 13 trouvés, 13/13 extraits", output.getvalue())


if __name__ == "__main__":
    unittest.main()
