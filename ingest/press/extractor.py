import json
import requests
import trafilatura

if __package__:
    from .core import SILVER_DIR
    from .video_finder import main_video
else:
    from core import SILVER_DIR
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

def fetch_html(url, mode="requests"):
    if mode == "playwright":
        from playwright.sync_api import sync_playwright

        with sync_playwright() as p:
            b = p.chromium.launch(headless=True)
            try:
                page = b.new_page(locale="fr-FR")
                page.goto(url, wait_until="domcontentloaded")
                page.wait_for_timeout(3000)
                return page.content()
            finally:
                b.close()
    r = session.get(url, headers=HEADERS, timeout=30)
    if r.status_code != 200 or is_blocked(r.text):
        raise RuntimeError(f"HTTP {r.status_code} / bloqué")
    return r.text

def extract_article(article, fetch_mode="requests"):
    try:
        html = fetch_html(article["url"], fetch_mode)
        content = trafilatura.extract(html, include_comments=False,
                                      include_tables=False, include_links=False)
        if not content:
            return None
        video = main_video(html, article["url"])
        result = {**article, "content": content, "video": video,
                  "has_video": bool(video), "extraction_status": "success"}
        (SILVER_DIR / f"{article['id']}.json").write_text(
            json.dumps(result, ensure_ascii=False, indent=4), encoding="utf-8")
        return result
    except Exception as e:
        print(f"Extraction ({article['source']}) : {e}")
        return None