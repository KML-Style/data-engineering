import hashlib
from datetime import datetime, timezone
from urllib.parse import urlparse, urlunparse

if __package__:
    from .storage import PressStore, get_press_store
else:
    from storage import PressStore, get_press_store


def normalize_url(url):
    p = urlparse(url)
    return urlunparse((p.scheme, p.netloc, p.path.rstrip("/"), "", "", ""))


def make_article(source, url, title=None, published=None, summary=None,
                 author=None, tags=None):
    url = normalize_url(url)
    return {
        "id": hashlib.sha256(url.encode("utf-8")).hexdigest(),
        "source": source,
        "title": title,
        "url": url,
        "published": published,
        "summary": summary,
        "author": author,
        "tags": list(tags or []),
        "collected_at": datetime.now(timezone.utc).isoformat(),
    }


def save_bronze(
    source_name,
    articles,
    store: PressStore | None = None,
):
    database = get_press_store() if store is None else store
    article_list = list(articles)
    saved_count = database.upsert_bronze_articles(article_list)
    database.upsert_bronze_list(source_name, article_list)
    return saved_count