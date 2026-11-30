import hashlib, json
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlparse, urlunparse

BRONZE_DIR = Path("bronze"); SILVER_DIR = Path("silver")
for d in (BRONZE_DIR, SILVER_DIR):
    d.mkdir(parents=True, exist_ok=True)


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


def save_bronze(source_name, articles):
    ts = datetime.now(timezone.utc).strftime("%Y%m%d_%H%M%S")
    slug = source_name.lower().replace(" ", "_")
    path = BRONZE_DIR / f"{slug}_{ts}.json"
    path.write_text(json.dumps(articles, ensure_ascii=False, indent=4), encoding="utf-8")
    return path