import hashlib
import json
import re
import time
from datetime import datetime, timezone
from urllib.parse import unquote
from urllib.parse import urlparse

import feedparser
import requests

if __package__:
    from .core import BRONZE_DIR, make_article
else:
    from core import BRONZE_DIR, make_article

HEADERS = {"User-Agent": "PressCollector/1.0"}
BEIN_SEED_URLS = ["https://www.beinsports.com/fr-fr/football/ligue-1#news"]
BEIN_ARTICLE_RE = re.compile(
    r"/fr-fr/football/(?:[^/]+/)?articles(-video)?/"
    r"[^/]+-(\d{4}-\d{2}-\d{2})$"
)
BEIN_WAIT_TIME = 8000
BEIN_SLEEP = 0.5


def clean_bein_title(text, slug):
    lines = [line.strip() for line in text.splitlines() if line.strip()]
    if lines and lines[0].lower() == "ligue 1":
        lines = lines[1:]
    title = re.sub(r"\s+", " ", " ".join(lines)).strip()
    if not title or len(title) > 120:
        title = re.sub(r"-\d{4}-\d{2}-\d{2}$", "", slug).replace("-", " ")
    return title


def extract_bein_links(page):
    links = page.locator("a[href]").evaluate_all(
        "elements => elements.map(a => ({title: a.innerText.trim(), url: a.href}))"
    )
    found = {}
    for link in links:
        url = link["url"].split("#")[0].split("?")[0]
        path = urlparse(url).path
        match = BEIN_ARTICLE_RE.search(path)
        if not match:
            continue
        slug = unquote(path.rsplit("/", 1)[-1])
        found[url] = {
            "url": url,
            "is_video": match.group(1) is not None,
            "published": match.group(2),
            "title": clean_bein_title(link["title"], slug),
        }
    return found


def collect_bein(include_videos=False, write_bronze=True):
    from playwright.sync_api import sync_playwright

    by_url = {}
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=False)
        try:
            page = browser.new_page(locale="fr-FR")
            for seed in BEIN_SEED_URLS:
                try:
                    page.goto(seed, wait_until="domcontentloaded")
                    page.wait_for_timeout(BEIN_WAIT_TIME)
                    by_url.update(extract_bein_links(page))
                except Exception as error:
                    print(f"Erreur {seed} : {error}")
                finally:
                    time.sleep(BEIN_SLEEP)
        finally:
            browser.close()

    articles = [
        {
            "id": hashlib.sha256(item["url"].encode("utf-8")).hexdigest(),
            "source": "beIN SPORTS",
            "title": item["title"],
            "url": item["url"],
            "published": item["published"],
            "summary": None,
            "author": None,
            "tags": ["video" if item["is_video"] else "article"],
            "collected_at": datetime.now(timezone.utc).isoformat(),
        }
        for item in by_url.values()
        if include_videos or not item["is_video"]
    ]
    articles.sort(key=lambda article: article["published"], reverse=True)

    if write_bronze:
        timestamp = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
        path = BRONZE_DIR / f"bein_{timestamp}.json"
        path.write_text(
            json.dumps(articles, ensure_ascii=False, indent=4),
            encoding="utf-8",
        )
        print(f"\n{len(articles)} articles retenus -> {path}")
    else:
        print(f"\n{len(articles)} articles retenus")

    return articles


class RSSSource:
    fetch_mode = "requests"          

    def __init__(self, name, feed_url, fetch_mode="requests"):
        self.name, self.feed_url, self.fetch_mode = name, feed_url, fetch_mode

    def collect(self):
        r = requests.get(self.feed_url, headers=HEADERS, timeout=30)
        r.raise_for_status()
        feed = feedparser.parse(r.content)
        return [
            make_article(
                self.name, e.get("link", ""),
                title=e.get("title"), published=e.get("published"),
                summary=e.get("summary"), author=e.get("author"),
                tags=[t.get("term") for t in e.get("tags", [])],
            )
            for e in feed.entries if e.get("link")
        ]


class ListingSource:
    fetch_mode = "requests"

    def __init__(self, name, seeds, path_re, wait_ms=8000, headless=True,
                 fetch_mode="requests", title_re=None, tags=(),
                 link_selector="a[href]"):
        self.name, self.seeds = name, seeds
        self.path_re = re.compile(path_re)
        self.title_re = re.compile(title_re, re.IGNORECASE) if title_re else None
        self.tags = tuple(tags)
        self.link_selector = link_selector
        self.wait_ms, self.headless, self.fetch_mode = wait_ms, headless, fetch_mode

    def matches(self, url, title=""):
        match = self.path_re.search(urlparse(url).path)
        if not match or (self.title_re and not self.title_re.search(title)):
            return None
        return match

    def collect(self):
        from playwright.sync_api import sync_playwright

        found = {}
        with sync_playwright() as p:
            browser = p.chromium.launch(headless=self.headless)
            try:
                page = browser.new_page(locale="fr-FR")
                for seed in self.seeds:
                    page.goto(seed, wait_until="domcontentloaded")
                    page.wait_for_timeout(self.wait_ms)
                    links = page.locator(self.link_selector).evaluate_all(
                        "els => els.map(a => ({title: "
                        "(a.querySelector('.articleCompact__title')?.innerText || a.innerText).trim(), "
                        "url: a.href}))"
                    )
                    for link in links:
                        match = self.matches(link["url"], link["title"])
                        if not match:
                            continue
                        path = urlparse(link["url"]).path
                        date = match.groupdict().get("date")
                        slug = path.rstrip("/").rsplit("/", 1)[-1]
                        title = " ".join(link["title"].split()) or slug.replace("-", " ")
                        found[link["url"]] = make_article(
                            self.name, link["url"], title=title, published=date,
                            tags=self.tags,
                        )
                    time.sleep(0.5)
            finally:
                browser.close()
        return list(found.values())


class BeINSource:
    name = "beIN SPORTS"
    fetch_mode = "requests"

    def collect(self):
        return collect_bein(include_videos=False, write_bronze=False)


SOURCES = [
    BeINSource(),
    ListingSource(
        "Foot Mercato",
        seeds=["https://www.footmercato.net/videos/"],
        path_re=r"/videos/\d+-[^/]+$",
        title_re=r"conf[eé]rence(?: de)? presse|interview|entretien",
        tags=("video",),
    ),
    ListingSource(
        "Foot Mercato Ligue 1",
        seeds=["https://www.footmercato.net/france/ligue-1/club#tabFlash"],
        path_re=r"/a\d+-[^/]+$",
        tags=("article", "flash", "ligue-1"),
        link_selector="#tabFlash a[href]",
    ),
    ListingSource(
        "UEFA",
        seeds=[
            "https://www.uefa.com/uefachampionsleague/video/",
            "https://www.uefa.com/news-media/video/",
        ],
        path_re=r"/(?:[a-z0-9-]+/)?video/[^/]+--[^/]+/?$",
        title_re=r"press conference|conf[eé]rence(?: de)? presse|interview|entretien",
        tags=("video",),
    ),
]