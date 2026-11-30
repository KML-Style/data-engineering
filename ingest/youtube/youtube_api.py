"""YouTube Data API access and transcript retrieval."""

import logging
import os
import re
import time

import requests
from dotenv import load_dotenv
from youtube_transcript_api import (
    CouldNotRetrieveTranscript,
    NoTranscriptFound,
    TranscriptsDisabled,
    YouTubeTranscriptApi,
)

load_dotenv()

log = logging.getLogger(__name__)

API_BASE = "https://www.googleapis.com/youtube/v3"
VIDEO_ID_RE = re.compile(r"(?:v=|youtu\.be/|shorts/|embed/)([A-Za-z0-9_-]{11})")
BARE_ID_RE = re.compile(r"[A-Za-z0-9_-]{11}")
DURATION_RE = re.compile(
    r"P(?:(\d+)D)?(?:T(?:(\d+)H)?(?:(\d+)M)?(?:(\d+(?:\.\d+)?)S)?)?"
)


class YouTubeAPIError(RuntimeError):
    """A sanitized API error that never includes request URLs or API keys."""


class TranscriptFetchError(RuntimeError):
    """Transcript retrieval failed temporarily and may succeed on a later run."""


class RejectedVideo(Exception):
    """The video is not usable for this ingestion."""


def extract_video_id(url_or_id):
    url_or_id = url_or_id.strip()
    if BARE_ID_RE.fullmatch(url_or_id):
        return url_or_id
    match = VIDEO_ID_RE.search(url_or_id)
    if not match:
        raise ValueError(f"Cannot extract a video id from: {url_or_id}")
    return match.group(1)


def _request_json(endpoint, params, retries=3):
    api_key = os.getenv("YOUTUBE_API_KEY")
    if not api_key:
        raise YouTubeAPIError("YOUTUBE_API_KEY is not set")

    request_params = {**params, "key": api_key}
    for attempt in range(retries):
        try:
            response = requests.get(
                f"{API_BASE}/{endpoint}",
                params=request_params,
                timeout=30,
            )
        except requests.RequestException as exc:
            if attempt + 1 == retries:
                raise YouTubeAPIError(
                    f"YouTube API network error ({type(exc).__name__})"
                ) from None
            time.sleep(2**attempt)
            continue

        if response.status_code == 429 or response.status_code >= 500:
            if attempt + 1 == retries:
                raise YouTubeAPIError(
                    f"YouTube API temporarily unavailable (HTTP {response.status_code})"
                )
            retry_after = response.headers.get("Retry-After")
            try:
                delay = min(max(float(retry_after), 0), 30) if retry_after else 2**attempt
            except ValueError:
                delay = 2**attempt
            time.sleep(delay)
            continue

        try:
            body = response.json()
        except ValueError:
            raise YouTubeAPIError("YouTube API returned invalid JSON") from None

        error = body.get("error")
        if response.status_code >= 400 or error:
            reason = None
            if error:
                errors = error.get("errors") or []
                if errors:
                    reason = errors[0].get("reason")
            detail = f": {reason}" if reason else ""
            raise YouTubeAPIError(
                f"YouTube API request failed (HTTP {response.status_code}){detail}"
            )
        return body

    raise YouTubeAPIError("YouTube API request failed after retries")


def search_videos(query, max_results):
    """Search public videos with YouTube Data API v3."""
    body = _request_json(
        "search",
        {
            "part": "snippet",
            "type": "video",
            "q": query,
            "maxResults": max_results,
        },
    )
    results = []
    for item in body.get("items", []):
        video_id = (item.get("id") or {}).get("videoId")
        if not video_id:
            continue
        snippet = item.get("snippet") or {}
        results.append(
            {
                "id": video_id,
                "title": snippet.get("title") or "",
                "channel": snippet.get("channelTitle") or "",
            }
        )
    return results


def _duration_seconds(duration):
    match = DURATION_RE.fullmatch(duration or "")
    if not match:
        return None
    days, hours, minutes, seconds = match.groups()
    total = (
        int(days or 0) * 86400
        + int(hours or 0) * 3600
        + int(minutes or 0) * 60
        + float(seconds or 0)
    )
    return int(total)


def fetch_metadata(video_id):
    """Fetch metadata for one public video via YouTube Data API v3."""
    body = _request_json(
        "videos",
        {
            "part": "snippet,contentDetails,statistics",
            "id": video_id,
        },
    )
    items = body.get("items") or []
    if not items:
        raise RejectedVideo("video is unavailable or not public")

    info = items[0]
    snippet = info.get("snippet") or {}
    content = info.get("contentDetails") or {}
    statistics = info.get("statistics") or {}
    published_at = snippet.get("publishedAt")
    return {
        "title": snippet.get("title"),
        "description": snippet.get("description"),
        "channel": snippet.get("channelTitle"),
        "channel_id": snippet.get("channelId"),
        "upload_date": published_at[:10] if published_at else None,
        "duration_seconds": _duration_seconds(content.get("duration")),
        "view_count": int(statistics["viewCount"]) if statistics.get("viewCount") else None,
        "tags": snippet.get("tags") or [],
        "url": f"https://www.youtube.com/watch?v={video_id}",
    }


def pick_track(tracks, languages):
    candidates = list(tracks)
    for want_generated in (False, True):
        for lang in languages:
            for track in candidates:
                if track.is_generated == want_generated and track.language_code.split("-")[0] == lang:
                    return track
    return None


def fetch_transcript(video_id, languages, retries=3):
    if retries < 1:
        raise ValueError("retries must be at least 1")
    last_error = None
    for attempt in range(1, retries + 1):
        try:
            tracks = YouTubeTranscriptApi().list(video_id)
            track = pick_track(tracks, languages)
            if track is None:
                raise RejectedVideo(f"no transcript in allowed languages {languages}")

            snippets = track.fetch().to_raw_data()
            full_text = " ".join(s["text"].replace("\n", " ") for s in snippets).strip()
            return {
                "language": track.language_code,
                "is_generated": track.is_generated,
                "transcript_source": "auto" if track.is_generated else "manual",
                "snippets": snippets,
                "full_text": full_text,
            }
        except (NoTranscriptFound, TranscriptsDisabled):
            raise RejectedVideo("no transcript available") from None
        except RejectedVideo:
            raise
        except CouldNotRetrieveTranscript as exc:
            last_error = exc
            if attempt < retries:
                wait = 2**attempt
                log.warning(
                    "[%s] transcript attempt %d/%d failed; retrying in %ds",
                    video_id,
                    attempt,
                    retries,
                    wait,
                )
                time.sleep(wait)
    raise TranscriptFetchError(
        f"transcript retrieval failed ({type(last_error).__name__})"
    )


def check_language(transcript):
    """Record an optional language-detection signal without rejecting the video."""
    try:
        from langdetect import DetectorFactory, detect
    except ImportError:
        transcript["language_detected"] = None
        transcript["language_mismatch"] = None
        return

    DetectorFactory.seed = 0
    if not transcript["full_text"]:
        detected = None
    else:
        try:
            detected = detect(transcript["full_text"][:5000])
        except Exception:
            detected = None
    announced = transcript["language"].split("-")[0]
    transcript["language_detected"] = detected
    transcript["language_mismatch"] = detected is not None and detected != announced
