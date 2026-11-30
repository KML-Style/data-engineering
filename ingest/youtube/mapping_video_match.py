import unicodedata
import re
from datetime import date, timedelta

WINDOWS = {
    "pre": (3, 1),       # 3 jours avant, 1 jour après
    "post": (0, 4),      # jour du match jusqu'à 4 jours après
    "reaction": (0, 4),
}
DEFAULT_WINDOW = (2, 4)

def normalize(text):
    """Lowercase, no accents, no punctuation: 'Paris Saint-Germain' -> 'paris saint germain'."""
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


def mentions(text_norm, names):
    padded = f" {text_norm} "
    return any(f" {normalize(n)} " in padded for n in names if normalize(n))


def title_check(match, title, channel):
    """Cheap check, usable on search results. Returns (any_club_mentioned, both_clubs_mentioned)."""
    text = normalize(f"{title} {channel}")
    home = mentions(text, match["home_names"])
    away = mentions(text, match["away_names"])
    return (home or away), (home and away)


def in_window(match, kind, upload_date):
    """`upload_date` is 'YYYY-MM-DD' (from the video metadata)."""
    if not upload_date:
        return False
    before, after = WINDOWS.get(kind, DEFAULT_WINDOW)
    match_day = match["date"].date()
    uploaded = date.fromisoformat(upload_date)
    return match_day - timedelta(days=before) <= uploaded <= match_day + timedelta(days=after)
