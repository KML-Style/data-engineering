import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

PLAYER_HOSTS = (
    "dailymotion.com", "dai.ly", "youtube.com", "youtube-nocookie.com",
    "youtu.be", "vimeo.com", "jwplatform.com", "brightcove",
)
DM_ID_RE = re.compile(r"dailymotion\.com/(?:embed/)?video/([a-z0-9]+)", re.I)
DM_QUERY_RE = re.compile(r"[?&]video=([a-z0-9]+)", re.I)

PRIORITY = {"og:video": 0, "json-ld": 1, "main-iframe": 2, "main-video": 3}


def _norm(url, base_url):
    url = url.replace("\\/", "/").replace("&amp;", "&").strip()
    if url.startswith("//"):
        url = "https:" + url
    return urljoin(base_url, url)


def _enrich(url, kind):
    item = {"type": kind, "url": url}
    m = DM_ID_RE.search(url) or DM_QUERY_RE.search(url)
    if m:
        item["provider"] = "dailymotion"
        item["video_id"] = m.group(1)
    return item


def find_videos(html, base_url="", main_only=True):
    """Vidéos de l'article uniquement (pas celles des blocs 'liés', menus, etc.).

    Sources utilisées, par ordre de fiabilité :
      1. meta og:video          (vidéo principale déclarée par la page)
      2. JSON-LD VideoObject    (idem, format structuré)
      3. <iframe>/<video> situés dans <main> ou <article> (jamais dans nav/aside/footer)
    Chaque item a un champ "type" qui indique d'où il vient (utile pour déboguer).
    """
    soup = BeautifulSoup(html, "html.parser")
    candidates = []

    for meta in soup.find_all("meta"):
        key = meta.get("property") or meta.get("name") or ""
        if key in ("og:video", "og:video:url", "og:video:secure_url") and meta.get("content"):
            candidates.append(_enrich(_norm(meta["content"], base_url), "og:video"))

    for script in soup.find_all("script", type="application/ld+json"):
        try:
            data = json.loads(script.string or "")
        except (json.JSONDecodeError, TypeError):
            continue
        stack = data if isinstance(data, list) else [data]
        while stack:
            node = stack.pop()
            if isinstance(node, dict):
                node_type = node.get("@type")
                is_video = node_type == "VideoObject" or (
                    isinstance(node_type, list) and "VideoObject" in node_type
                )
                if is_video:
                    for key in ("embedUrl", "contentUrl"):
                        if isinstance(node.get(key), str):
                            candidates.append(_enrich(_norm(node[key], base_url), "json-ld"))
                stack.extend(v for v in node.values() if isinstance(v, (dict, list)))
            elif isinstance(node, list):
                stack.extend(node)

    for bad in soup.find_all(["nav", "aside", "footer", "header"]):
        bad.decompose()
    root = soup.find("article") or soup.find("main") or soup
    if not main_only:
        root = soup
    for tag in root.find_all(["iframe", "video"]):
        src = tag.get("src") or tag.get("data-src")
        if not src:
            continue
        if tag.name == "iframe" and not any(h in src for h in PLAYER_HOSTS):
            continue
        kind = "main-iframe" if tag.name == "iframe" else "main-video"
        candidates.append(_enrich(_norm(src, base_url), kind))

    candidates.sort(key=lambda c: PRIORITY.get(c["type"], 9))
    seen, videos = set(), []
    for c in candidates:
        key = c.get("video_id") or c["url"]
        if key not in seen:
            seen.add(key)
            videos.append(c)
    return videos


def main_video(html, base_url=""):
    """La vidéo principale de la page (ou None)."""
    videos = find_videos(html, base_url)
    return videos[0] if videos else None