import re
from datetime import date
from urllib.parse import urljoin, urlparse

import requests
from bs4 import BeautifulSoup

if __package__:
    from .core import make_article
else:
    from core import make_article

HEADERS = {"User-Agent": "PressCollector/1.0"}
MAXIFOOT_ARTICLE_PATH_RE = re.compile(r"/football/article-\d+\.htm")
MAXIFOOT_ENTRY_RE = re.compile(
    r"(?P<day>\d{2})/(?P<month>\d{2})/(?P<year>\d{4})\s*-\s*(?P<title>.+)"
)


class MaxifootArchiveSource:
    extract_content = True

    def __init__(self, archive_url, start_date, end_date):
        self.name = f"Maxifoot Ligue 1 Archives {start_date:%Y-%m}"
        self.archive_url = archive_url
        self.start_date = start_date
        self.end_date = end_date

    def collect(self):
        response = requests.get(self.archive_url, headers=HEADERS, timeout=30)
        response.raise_for_status()
        soup = BeautifulSoup(response.content, "html.parser")

        found = {}
        for link in soup.select("a[href]"):
            url = urljoin(self.archive_url, link["href"])
            if not MAXIFOOT_ARTICLE_PATH_RE.fullmatch(urlparse(url).path):
                continue

            match = MAXIFOOT_ENTRY_RE.fullmatch(link.get_text(" ", strip=True))
            if not match:
                continue

            published_date = date(
                int(match["year"]), int(match["month"]), int(match["day"])
            )
            if not self.start_date <= published_date <= self.end_date:
                continue

            found[url] = make_article(
                self.name,
                url,
                title=match["title"].strip(),
                published=published_date.isoformat(),
                tags=("article", "ligue-1"),
            )

        if not found:
            raise RuntimeError(f"No articles found in Maxifoot archive: {self.archive_url}")
        return list(found.values())


MAXIFOOT_ARCHIVE_MONTHS = [
    (29, date(2024, 7, 1), date(2024, 7, 31)),
    (28, date(2024, 8, 1), date(2024, 8, 31)),
    (27, date(2024, 9, 1), date(2024, 9, 30)),
    (26, date(2024, 10, 1), date(2024, 10, 31)),
    (25, date(2024, 11, 1), date(2024, 11, 30)),
    (24, date(2024, 12, 1), date(2024, 12, 31)),
    (23, date(2025, 1, 1), date(2025, 1, 31)),
    (22, date(2025, 2, 1), date(2025, 2, 28)),
    (21, date(2025, 3, 1), date(2025, 3, 31)),
    (20, date(2025, 4, 1), date(2025, 4, 30)),
    (19, date(2025, 5, 1), date(2025, 5, 31)),
    (18, date(2025, 6, 1), date(2025, 6, 30)),
]

SOURCES = [
    MaxifootArchiveSource(
        f"https://www.maxifoot.fr/foot-matchs_ligue1-{archive_id}.htm",
        start_date,
        end_date,
    )
    for archive_id, start_date, end_date in MAXIFOOT_ARCHIVE_MONTHS
]