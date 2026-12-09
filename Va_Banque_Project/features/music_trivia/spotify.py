from dataclasses import dataclass
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import secrets
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

from dotenv import load_dotenv
import requests
from spotipy import Spotify
from spotipy.cache_handler import MemoryCacheHandler
from spotipy.exceptions import SpotifyException, SpotifyOauthError
from spotipy.oauth2 import SpotifyOAuth

from features.music_trivia.data import Song
from shared.config import PROJECT_DIR


_AUTH_SCOPES = "streaming user-read-playback-state user-modify-playback-state"
_AUTH_SCOPE_SET = frozenset(_AUTH_SCOPES.split())
_CALLBACK_PATH = "/callback"
_CALLBACK_SERVER: ThreadingHTTPServer | None = None
_CALLBACK_ADDRESS: tuple[str, int, str] | None = None
_AUTH_LOCK = threading.Lock()
_PENDING_AUTH_STATES: dict[str, float] = {}
_AUTH_RESULTS: dict[str, tuple[dict[str, Any] | None, str | None]] = {}
_AUTH_STATE_TTL_SECONDS = 900


@dataclass(frozen=True)
class SpotifyTrack:
    uri: str
    title: str
    artists: tuple[str, ...]
    album: str
    release_date: str
    image_url: str | None
    duration_ms: int
    spotify_url: str


class SpotifyTrackNotFound(ValueError):
    """Raised when Spotify search returns no track for a database song."""


def _create_oauth(state: str | None = None) -> SpotifyOAuth:
    load_dotenv(PROJECT_DIR.parent / ".env", override=True)
    client_id = os.getenv("SPOTIFY_CLIENT_ID", "").strip()
    client_secret = os.getenv("SPOTIFY_CLIENT_SECRET", "").strip()
    redirect_uri = os.getenv("YOUR_APP_REDIRECT_URI", "").strip()
    if not client_id or not client_secret or not redirect_uri:
        raise ValueError(
            "Spotify configuration is incomplete. Set SPOTIFY_CLIENT_ID, "
            "SPOTIFY_CLIENT_SECRET, and YOUR_APP_REDIRECT_URI in the "
            "repository-root .env file."
        )
    return SpotifyOAuth(
        client_id=client_id,
        client_secret=client_secret,
        redirect_uri=redirect_uri,
        state=state,
        scope=_AUTH_SCOPES,
        show_dialog=True,
        open_browser=False,
        requests_timeout=15,
        cache_handler=MemoryCacheHandler(),
    )


def _store_auth_result(
    state: str,
    token_info: dict[str, Any] | None,
    error: str | None,
) -> None:
    with _AUTH_LOCK:
        _AUTH_RESULTS[state] = (token_info, error)


def _callback_handler(callback_path: str) -> type[BaseHTTPRequestHandler]:
    class SpotifyCallbackHandler(BaseHTTPRequestHandler):
        def do_GET(self) -> None:
            request = urlsplit(self.path)
            if request.path != callback_path:
                self.send_error(404)
                return

            query = parse_qs(request.query)
            state = query.get("state", [""])[0]
            with _AUTH_LOCK:
                registered_at = _PENDING_AUTH_STATES.pop(state, None)
            if not state or registered_at is None:
                self._respond(
                    400,
                    "This Spotify login request is invalid or has expired.",
                )
                return

            if time.time() - registered_at > _AUTH_STATE_TTL_SECONDS:
                _store_auth_result(
                    state,
                    None,
                    "Spotify login expired. Please start login again.",
                )
                self._respond(
                    400,
                    "Spotify login expired. Return to the app.",
                    close_window=True,
                    auth_state=state,
                )
                return

            spotify_error = query.get("error", [""])[0]
            if spotify_error:
                _store_auth_result(
                    state,
                    None,
                    f"Spotify authorization was not completed: {spotify_error}.",
                )
                self._respond(
                    200,
                    "Spotify authorization was not completed. You can close this window.",
                    close_window=True,
                    auth_state=state,
                )
                return

            code = query.get("code", [""])[0]
            if not code:
                _store_auth_result(
                    state,
                    None,
                    "Spotify did not return an authorization code.",
                )
                self._respond(
                    400,
                    "Spotify did not return an authorization code.",
                    auth_state=state,
                )
                return

            try:
                oauth = _create_oauth(state)
                token_info = oauth.get_access_token(
                    code=code,
                    as_dict=True,
                    check_cache=False,
                )
                if not isinstance(token_info, dict):
                    raise ValueError("Spotify returned invalid token information.")
                granted_scopes = set(
                    str(token_info.get("scope", "")).split()
                )
                missing_scopes = sorted(_AUTH_SCOPE_SET - granted_scopes)
                if missing_scopes:
                    raise ValueError(
                        "Spotify authorization is missing required permissions: "
                        + ", ".join(missing_scopes)
                    )
            except (
                SpotifyOauthError,
                SpotifyException,
                requests.RequestException,
                OSError,
                ValueError,
            ) as error:
                _store_auth_result(
                    state,
                    None,
                    f"Could not complete Spotify login: {error}",
                )
                self._respond(
                    400,
                    "Spotify login could not be completed. Return to the app for details.",
                    auth_state=state,
                )
                return

            _store_auth_result(state, token_info, None)
            self._respond(
                200,
                "Spotify login complete. You can close this window.",
                close_window=True,
                auth_state=state,
            )

        def _respond(
            self,
            status_code: int,
            message: str,
            *,
            close_window: bool = False,
            auth_state: str | None = None,
        ) -> None:
            import html

            escaped_message = html.escape(message)
            close_script = "window.close();" if close_window else ""
            notify_script = ""
            if auth_state:
                encoded_state = json.dumps(auth_state)
                notify_script = (
                    "if (window.opener) {"
                    "window.opener.postMessage("
                    "{type: 'spotify-auth-complete', state: "
                    f"{encoded_state}"
                    "}, '*');}"
                )
            body = (
                "<!doctype html><html><head><meta charset='utf-8'>"
                "<title>Spotify login</title></head><body>"
                f"<p>{escaped_message}</p><script>{notify_script}"
                f"{close_script}</script>"
                "</body></html>"
            ).encode("utf-8")
            self.send_response(status_code)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, _format: str, *args: object) -> None:
            return

    return SpotifyCallbackHandler


def _ensure_callback_server(redirect_uri: str) -> None:
    global _CALLBACK_SERVER, _CALLBACK_ADDRESS

    parsed_uri = urlsplit(redirect_uri)
    if (
        parsed_uri.scheme != "http"
        or parsed_uri.hostname != "127.0.0.1"
        or parsed_uri.port is None
        or parsed_uri.path != _CALLBACK_PATH
    ):
        raise ValueError(
            "YOUR_APP_REDIRECT_URI must be an HTTP loopback callback URL "
            "in the form http://127.0.0.1:<port>/callback."
        )
    address = (parsed_uri.hostname, parsed_uri.port, parsed_uri.path)
    with _AUTH_LOCK:
        if _CALLBACK_SERVER is not None:
            if _CALLBACK_ADDRESS != address:
                raise ValueError(
                    "The running Spotify callback server does not match "
                    "YOUR_APP_REDIRECT_URI."
                )
            return

        server = ThreadingHTTPServer(
            (parsed_uri.hostname, parsed_uri.port),
            _callback_handler(parsed_uri.path),
        )
        server.daemon_threads = True
        _CALLBACK_SERVER = server
        _CALLBACK_ADDRESS = address
        threading.Thread(
            target=server.serve_forever,
            name="spotify-oauth-callback",
            daemon=True,
        ).start()


def begin_login() -> tuple[str, str, str]:
    state = secrets.token_urlsafe(32)
    oauth = _create_oauth(state)
    _ensure_callback_server(oauth.redirect_uri)
    with _AUTH_LOCK:
        expired_states = [
            pending_state
            for pending_state, created_at in _PENDING_AUTH_STATES.items()
            if time.time() - created_at > _AUTH_STATE_TTL_SECONDS
        ]
        for expired_state in expired_states:
            _PENDING_AUTH_STATES.pop(expired_state, None)
            _AUTH_RESULTS.pop(expired_state, None)
        _PENDING_AUTH_STATES[state] = time.time()
    parsed_uri = urlsplit(oauth.redirect_uri)
    callback_origin = f"{parsed_uri.scheme}://{parsed_uri.netloc}"
    return state, oauth.get_authorize_url(state=state), callback_origin


def take_login_result(
    state: str,
) -> tuple[dict[str, Any] | None, str | None] | None:
    with _AUTH_LOCK:
        return _AUTH_RESULTS.pop(state, None)


def refresh_token_if_needed(token_info: dict[str, Any]) -> dict[str, Any]:
    oauth = _create_oauth()
    if not oauth.is_token_expired(token_info):
        return token_info

    refresh_token = token_info.get("refresh_token")
    if not isinstance(refresh_token, str) or not refresh_token:
        raise SpotifyOauthError(
            "Spotify authorization expired. Log in to Spotify again."
        )
    refreshed = oauth.refresh_access_token(refresh_token)
    if not isinstance(refreshed, dict):
        raise SpotifyOauthError("Spotify did not return refreshed token data.")
    refreshed.setdefault("refresh_token", refresh_token)
    return refreshed


def create_spotify_client(access_token: str) -> Spotify:
    return Spotify(auth=access_token, requests_timeout=15)


def search_song(client: Spotify, song: Song) -> SpotifyTrack:
    query = (
        f'track:"{song.title.replace(chr(34), "")}" '
        f'artist:"{song.artist.replace(chr(34), "")}" '
        f"year:{song.year}"
    )
    response = client.search(q=query, type="track", limit=1)
    tracks = response.get("tracks", {}).get("items", [])
    if not tracks:
        raise SpotifyTrackNotFound(
            f"Spotify found no match for {song.artist} — {song.title} ({song.year})."
        )

    track = tracks[0]
    album = track.get("album") or {}
    artists = tuple(
        str(artist.get("name", "")).strip()
        for artist in track.get("artists", [])
        if artist.get("name")
    )
    if not track.get("uri") or not track.get("name") or not artists:
        raise ValueError("Spotify returned an incomplete track match.")
    images = album.get("images") or []
    image_url = next(
        (
            str(image["url"])
            for image in images
            if isinstance(image, dict) and image.get("url")
        ),
        None,
    )
    return SpotifyTrack(
        uri=str(track["uri"]),
        title=str(track["name"]),
        artists=artists,
        album=str(album.get("name") or "Unknown album"),
        release_date=str(album.get("release_date") or "Unknown"),
        image_url=image_url,
        duration_ms=int(track.get("duration_ms") or 0),
        spotify_url=str(
            (track.get("external_urls") or {}).get("spotify") or ""
        ),
    )
