import requests
import trafilatura

if __package__:
    from .core import PressStore
    from .storage import get_press_store
    from .video_finder import main_video
else:
    from core import PressStore
    from storage import get_press_store
    from video_finder import main_video

HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
    "Accept-Language": "fr-FR,fr;q=0.9,en;q=0.8",
}
BLOCK_MARKERS = ("Access Denied", "errors.edgesuite.net", "Reference #")
session = requests.Session()

def is_blocked(text):
    return any(m in text[:500] for m in BLOCK_MARKERS)

def fetch_html(url):
    r = session.get(url, headers=HEADERS, timeout=30)
    if r.status_code != 200 or is_blocked(r.text):
        raise RuntimeError(f"HTTP {r.status_code} / bloqué")
    return r.text


def extract_article(article, store: PressStore | None = None):
    try:
        html = fetch_html(article["url"])
        content = trafilatura.extract(html, include_comments=False,
                                      include_tables=False, include_links=False)
        if not content:
            return None
        video = main_video(html, article["url"])
        result = {**article, "content": content, "video": video,
                  "has_video": bool(video), "extraction_status": "success"}
    except Exception as e:
        print(f"Extraction ({article['source']}) : {e}")
        return None
    database = get_press_store() if store is None else store
    database.replace_bronze_article(result)
    return result