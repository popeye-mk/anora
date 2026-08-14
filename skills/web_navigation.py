"""Web navigation skills: open, search, wiki, youtube, photos, spotify, playspotify, playmusic."""

import os
import re
import webbrowser
from typing import Dict, Optional
from urllib.parse import quote as _url_quote


def _rt():
    """Lazy import to avoid circular dependency at import time."""
    import anora
    return anora


# ---------------------------------------------------------------------------
# Internal helpers
# ---------------------------------------------------------------------------

def _normalize_web_target(raw: str) -> str:
    target = (raw or "").strip()
    # Voice/typed phrases like "on the phone" should not become part of URL/query.
    target = re.sub(r"\b(on\s+the\s+phone|in\s+the\s+phone|phone)\b", "", target, flags=re.I)
    target = re.sub(r"\s+", " ", target).strip()
    return target


def _remote_open_marker_result(marker: str, target: str, label: str):
    try:
        rt = _rt()
        if rt._active_ctx().typed_input:
            return rt.CommandResult(True, f"{marker}{target}\n{label}")
    except Exception:
        pass
    return _rt().CommandResult(False, "")


def _remote_open_result(url: str, label: str):
    return _remote_open_marker_result("[OPEN_URL]", url, label)


def _remote_open_app_result(app_uri: str, label: str):
    return _remote_open_marker_result("[OPEN_APP]", app_uri, label)


def _open_app_or_web(app_uri: str, web_url: str) -> str:
    """Try native app URI first (Windows), then fall back to browser URL."""
    app_uri = str(app_uri or "").strip()
    web_url = str(web_url or "").strip()

    if os.name == "nt" and app_uri:
        try:
            os.startfile(app_uri)
            return "app"
        except Exception:
            pass

    webbrowser.open(web_url)
    return "web"


def _find_open_radio_stream_by_genre(genre: str) -> Optional[Dict[str, str]]:
    """Return best matching stream metadata for a genre via the Radio Browser directory."""
    rt = _rt()
    cleaned = re.sub(r"\s+", " ", (genre or "").strip())
    if not cleaned:
        return None

    endpoint = (
        "https://de1.api.radio-browser.info/json/stations/bytag/"
        + _url_quote(cleaned)
        + "?hidebroken=true&order=votes&reverse=true&limit=20"
    )
    try:
        resp = rt.request_with_retry(endpoint, max_retries=1, timeout=7, headers={"User-Agent": "Anora/1.0"})
        if not resp:
            return None
        stations = resp.json() if hasattr(resp, "json") else []
        if not isinstance(stations, list):
            return None

        for station in stations:
            if not isinstance(station, dict):
                continue
            stream_url = str(station.get("url_resolved") or station.get("url") or "").strip()
            if not stream_url or not re.match(r"^https?://", stream_url, re.I):
                continue
            name = str(station.get("name") or "Unknown station").strip() or "Unknown station"
            country = str(station.get("country") or "").strip()
            return {
                "url": stream_url,
                "name": name,
                "country": country,
            }
    except Exception:
        return None
    return None


# ---------------------------------------------------------------------------
# Public helpers (used by skill_open routing)
# ---------------------------------------------------------------------------

def open_search(args: str, speaker):
    rt = _rt()
    query = _normalize_web_target(args)
    if not query:
        return rt.CommandResult(False, "Use: search <what you want to find>")
    if not rt.require_approval("search", query[:120], speaker):
        return rt.CommandResult(False, "Cancelled.")

    url = "https://www.google.com/search?q=" + _url_quote(query)
    try:
        remote_result = _remote_open_result(url, f"Searching for: {query}")
        if remote_result.ok:
            rt.audit({"type": "search_open_remote", "query": query, "url": url})
            return remote_result
        webbrowser.open(url)
        rt.audit({"type": "search_open", "query": query, "url": url})
        return rt.CommandResult(True, f"Searching for: {query}")
    except Exception as exc:
        rt.audit({"type": "search_error", "query": query, "error": str(exc)})
        return rt.CommandResult(False, f"Search failed: {exc}")


def open_thing(args: str, speaker):
    rt = _rt()
    target = _normalize_web_target(args)
    if not target:
        return rt.CommandResult(False, "Use: open <website, app, or topic>")

    lowered = target.lower()

    # Route known media intents to specialized handlers.
    if re.search(r"\b(you\s*tube|youtube)\b", lowered):
        youtube_query = re.sub(r"\b(open|on|in|at|you\s*tube|youtube)\b", " ", target, flags=re.I)
        youtube_query = re.sub(r"\s+", " ", youtube_query).strip()
        return skill_youtube(youtube_query, speaker)

    if re.search(r"\bspotify\b", lowered):
        spotify_query = re.sub(r"\b(open|on|in|at|spotify)\b", " ", target, flags=re.I)
        spotify_query = re.sub(r"\s+", " ", spotify_query).strip()
        return skill_spotify(spotify_query, speaker)

    if re.search(r"\b(photo|photos|picture|pictures|gallery)\b", lowered):
        return skill_photos("", speaker)

    # Direct URL open if it looks like a URL/domain.
    looks_like_url = bool(re.match(r"^(https?://|www\.)", target, re.I)) or ("." in target and " " not in target)
    if looks_like_url:
        url = target if re.match(r"^https?://", target, re.I) else f"https://{target.lstrip('/')}"
        if not rt.require_approval("open", url[:120], speaker):
            return rt.CommandResult(False, "Cancelled.")
        try:
            remote_result = _remote_open_result(url, f"Opening {url}")
            if remote_result.ok:
                rt.audit({"type": "open_url_remote", "url": url})
                return remote_result
            webbrowser.open(url)
            rt.audit({"type": "open_url", "url": url})
            return rt.CommandResult(True, f"Opening {url}")
        except Exception as exc:
            rt.audit({"type": "open_url_error", "url": url, "error": str(exc)})
            return rt.CommandResult(False, f"Open failed: {exc}")

    # Fallback to web search for generic requests.
    return open_search(target, speaker)


# ---------------------------------------------------------------------------
# Skill functions
# ---------------------------------------------------------------------------

def skill_open(args, speaker):
    return open_thing(args, speaker)


def skill_search(args, speaker):
    return open_search(args, speaker)


def skill_wiki(args, speaker):
    rt = _rt()
    query = (args or "").strip()
    if not query:
        return rt.CommandResult(False, "Use: wiki <topic>")
    if not rt.require_approval("wiki", query, speaker):
        return rt.CommandResult(False, "Cancelled.")

    summary = rt.wiki_summary(query)
    if summary:
        return rt.CommandResult(True, summary)

    webbrowser.open("https://en.wikipedia.org/wiki/" + _url_quote(query.replace(" ", "_")))
    return rt.CommandResult(True, "Opened Wikipedia.")


def skill_youtube(args, speaker):
    rt = _rt()
    query = (args or "").strip()
    target = query if query else "youtube"
    if not rt.require_approval("open", f"youtube {target}".strip(), speaker):
        rt.audit({"type": "youtube_cancelled"})
        return rt.CommandResult(False, "Cancelled.")
    if query:
        url = "https://www.youtube.com/results?search_query=" + _url_quote(query)
        app_uri = "youtube://results?search_query=" + _url_quote(query)
        print(f"[YouTube] Opening search: {url}")
        try:
            remote_result = _remote_open_result(url, f"Searching YouTube for: {query}")
            if remote_result.ok:
                rt.audit({"type": "youtube_search_remote", "query": query, "url": url, "launch_mode": "remote"})
                print("[YouTube] Search opened on remote client.")
                return remote_result
            launch_mode = _open_app_or_web(app_uri, url)
            rt.audit({"type": "youtube_search", "query": query, "url": url, "launch_mode": launch_mode})
            print("[YouTube] Search opened.")
            return rt.CommandResult(True, f"Searching YouTube for: {query}")
        except Exception as e:
            rt.audit({"type": "youtube_error", "error": str(e)})
            return rt.CommandResult(False, f"YouTube open failed: {e}")
    print("[YouTube] Opening main page")
    try:
        remote_result = _remote_open_result("https://www.youtube.com", "Opening YouTube.")
        if remote_result.ok:
            rt.audit({"type": "youtube_open_remote", "launch_mode": "remote"})
            print("[YouTube] Main page opened on remote client.")
            return remote_result
        launch_mode = _open_app_or_web("youtube:", "https://www.youtube.com")
        rt.audit({"type": "youtube_open", "launch_mode": launch_mode})
        print("[YouTube] Main page opened.")
        return rt.CommandResult(True, "Opening YouTube.")
    except Exception as e:
        rt.audit({"type": "youtube_error", "error": str(e)})
        return rt.CommandResult(False, f"YouTube open failed: {e}")


def skill_photos(args, speaker):
    rt = _rt()
    del args
    if not rt.require_approval("open", "photos", speaker):
        rt.audit({"type": "photos_cancelled"})
        return rt.CommandResult(False, "Cancelled.")

    # Remote typed sessions: send one open marker back to the client.
    if os.name == "nt":
        remote_result = _remote_open_app_result("ms-photos:", "Opening Photos.")
    else:
        remote_result = _remote_open_result("https://photos.google.com", "Opening Photos.")
    if remote_result.ok:
        rt.audit({"type": "photos_open_remote"})
        return remote_result

    # Prefer Windows Photos app URI, then fall back to Pictures folder.
    if os.name == "nt":
        try:
            os.startfile("ms-photos:")
            rt.audit({"type": "photos_open", "launch_mode": "app"})
            return rt.CommandResult(True, "Opening Photos.")
        except Exception:
            pass

        try:
            pictures_dir = os.path.join(os.path.expanduser("~"), "Pictures")
            os.startfile(pictures_dir)
            rt.audit({"type": "photos_open", "launch_mode": "folder", "path": pictures_dir})
            return rt.CommandResult(True, "Opening your Pictures folder.")
        except Exception as exc:
            rt.audit({"type": "photos_error", "error": str(exc)})
            return rt.CommandResult(False, f"Photos open failed: {exc}")

    return rt.CommandResult(False, "Photos shortcut is currently supported on Windows.")


def skill_spotify(args, speaker):
    rt = _rt()
    query = (args or "").strip()
    if not rt.require_approval("open", f"spotify {query}".strip(), speaker):
        return rt.CommandResult(False, "Cancelled.")
    if query:
        url = "https://open.spotify.com/search/" + _url_quote(query)
        app_uri = "spotify:search:" + _url_quote(query)
        remote_result = _remote_open_result(url, f"Searching Spotify for: {query}")
        if remote_result.ok:
            rt.audit({"type": "spotify_search_remote", "query": query, "url": url, "target": app_uri})
            return remote_result
        launch_mode = _open_app_or_web(app_uri, url)
        rt.audit({"type": "spotify_search", "query": query, "url": url, "launch_mode": launch_mode})
        return rt.CommandResult(True, f"Searching Spotify for: {query}")
    remote_result = _remote_open_result("https://open.spotify.com", "Opening Spotify.")
    if remote_result.ok:
        rt.audit({"type": "spotify_open_remote", "target": "spotify:"})
        return remote_result
    launch_mode = _open_app_or_web("spotify:", "https://open.spotify.com")
    rt.audit({"type": "spotify_open", "launch_mode": launch_mode})
    return rt.CommandResult(True, "Opening Spotify.")


def skill_playspotify(args, speaker):
    rt = _rt()
    song = (args or "").strip()
    if not song:
        return rt.CommandResult(False, "Use: playspotify <song or artist>")
    if not rt.require_approval("open", f"spotify play {song[:80]}", speaker):
        return rt.CommandResult(False, "Cancelled.")
    url = "https://open.spotify.com/search/" + _url_quote(song)
    app_uri = "spotify:search:" + _url_quote(song)
    remote_result = _remote_open_result(url, f"Opened Spotify results for: {song}. Press play on the first match.")
    if remote_result.ok:
        rt.audit({"type": "spotify_play_request_remote", "query": song, "url": url, "target": app_uri})
        return remote_result
    launch_mode = _open_app_or_web(app_uri, url)
    rt.audit({"type": "spotify_play_request", "query": song, "url": url, "launch_mode": launch_mode})
    return rt.CommandResult(True, f"Opened Spotify results for: {song}. Press play on the first match.")


def skill_playmusic(args, speaker):
    rt = _rt()
    genre = re.sub(r"\s+", " ", (args or "").strip())
    if not genre:
        return rt.CommandResult(
            True,
            "What kind of music do you want? Say: play music <genre>. Example: play music jazz.",
        )

    if not rt.require_approval("open", f"play open radio {genre[:80]}", speaker):
        return rt.CommandResult(False, "Cancelled.")

    stream = _find_open_radio_stream_by_genre(genre)
    if stream:
        url = stream["url"]
        station_label = stream["name"]
        country = stream.get("country", "")
        if country:
            station_label = f"{station_label} ({country})"

        label = (
            f"Playing {genre} from open radio directory: {station_label}. "
            "If playback does not start automatically, press play in the browser tab."
        )
        remote_result = _remote_open_result(url, label)
        if remote_result.ok:
            rt.audit({"type": "open_music_stream_remote", "genre": genre, "station": station_label, "url": url})
            return remote_result

        webbrowser.open(url)
        rt.audit({"type": "open_music_stream", "genre": genre, "station": station_label, "url": url})
        return rt.CommandResult(True, label)

    fallback_url = "https://openverse.org/audio/?q=" + _url_quote(genre)
    fallback_label = f"I could not find a live stream for {genre}. Opened open-licensed audio results instead."
    remote_result = _remote_open_result(fallback_url, fallback_label)
    if remote_result.ok:
        rt.audit({"type": "open_music_fallback_remote", "genre": genre, "url": fallback_url})
        return remote_result

    webbrowser.open(fallback_url)
    rt.audit({"type": "open_music_fallback", "genre": genre, "url": fallback_url})
    return rt.CommandResult(True, fallback_label)


# ---------------------------------------------------------------------------
# Skill registry
# ---------------------------------------------------------------------------

SKILLS = [
    {
        "name": "open",
        "fn": skill_open,
        "aliases": ["launch", "start app", "open app", "open website"],
    },
    {
        "name": "search",
        "fn": skill_search,
        "aliases": [
            "find", "search for", "look up", "google", "bing search", "look this up",
            "search the web", "search online", "web search", "go search",
            "can you search", "search the internet", "look it up",
            "zoeken", "zoek", "zoek op", "zoek op internet",
            "recherche", "cherche", "cherche sur internet",
        ],
    },
    {
        "name": "wiki",
        "fn": skill_wiki,
        "aliases": [
            "wikipedia", "look up wikipedia", "check wiki", "wiki info", "search wikipedia",
        ],
    },
    {
        "name": "youtube",
        "fn": skill_youtube,
        "aliases": [
            "you tube", "youtube video", "watch", "yt", "video",
            "open youtube", "go to youtube", "open you tube", "go to you tube",
            "open youtube and play",
        ],
    },
    {
        "name": "photos",
        "fn": skill_photos,
        "aliases": [
            "open photo", "open photos", "open my photo", "open my photos",
            "open picture", "open pictures", "open gallery", "open my gallery",
        ],
    },
    {
        "name": "spotify",
        "fn": skill_spotify,
        "aliases": [
            "music", "open spotify", "spotify music", "go to spotify",
        ],
    },
    {
        "name": "playspotify",
        "fn": skill_playspotify,
        "aliases": [
            "play spotify", "play on spotify", "play song on spotify",
        ],
    },
    {
        "name": "playmusic",
        "fn": skill_playmusic,
        "aliases": [
            "play music", "play song", "put on some music",
            "open source music", "play open source music",
            "turn on the music", "turn on music",
        ],
    },
]
