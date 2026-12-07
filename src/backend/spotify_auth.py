import base64
import hashlib
import html
import http.server
import os
import secrets
import threading
import time
import urllib.parse
import webbrowser
from typing import List, Optional, Tuple

import requests

from src.backend.settings import SettingsManager

SPOTIFY_REDIRECT_URI = "http://127.0.0.1:8888/callback"
SPOTIFY_AUTH_URL = "https://accounts.spotify.com/authorize"
SPOTIFY_TOKEN_URL = "https://accounts.spotify.com/api/token"
SPOTIFY_SCOPES = "playlist-read-private playlist-read-collaborative user-library-read"

_token_refresh_lock = threading.Lock()


def generate_pkce_pair() -> Tuple[str, str]:
    """Generate a (code_verifier, code_challenge) pair for OAuth 2.0 PKCE (S256)."""
    verifier = base64.urlsafe_b64encode(secrets.token_bytes(48)).decode("ascii").rstrip("=")
    digest = hashlib.sha256(verifier.encode("ascii")).digest()
    challenge = base64.urlsafe_b64encode(digest).decode("ascii").rstrip("=")
    return verifier, challenge


def _save_token_response(data: dict, client_id: str) -> str:
    """Persist Spotify OAuth access/refresh token metadata to SettingsManager."""
    settings = SettingsManager()
    access_token = data["access_token"]
    expires_in = int(data.get("expires_in", 3600))
    settings.set("spotify_client_id", client_id)
    settings.set("spotify_access_token", access_token)
    if data.get("refresh_token"):
        settings.set("spotify_refresh_token", data["refresh_token"])
    settings.set("spotify_token_expires", time.time() + expires_in)
    settings.save()
    return access_token


def refresh_spotify_user_token() -> Optional[str]:
    """Refresh the user's Spotify OAuth PKCE access token if a refresh token exists."""
    with _token_refresh_lock:
        settings = SettingsManager()
        access_token = settings.get("spotify_access_token", "")
        expires = float(settings.get("spotify_token_expires", 0) or 0)
        if access_token and time.time() < expires - 60:
            return access_token

        refresh_token = (settings.get("spotify_refresh_token") or "").strip()
        client_id = (settings.get("spotify_client_id") or "").strip()
        if not refresh_token or not client_id:
            return None

        try:
            resp = requests.post(
                SPOTIFY_TOKEN_URL,
                data={
                    "grant_type": "refresh_token",
                    "refresh_token": refresh_token,
                    "client_id": client_id,
                },
                timeout=15,
            )
            if resp.status_code == 200:
                return _save_token_response(resp.json(), client_id)
            if resp.status_code in (400, 401):
                # Token was revoked or client_id changed; clear stale user tokens
                disconnect_spotify()
        except Exception as e:
            print(f"[SPOTIFY AUTH] Refresh token error: {e}")
        return None


def is_spotify_connected() -> bool:
    """Return True if a Spotify OAuth user session (access or refresh token) is stored."""
    settings = SettingsManager()
    return bool(
        (settings.get("spotify_refresh_token") or "").strip()
        or (
            (settings.get("spotify_access_token") or "").strip()
            and time.time() < float(settings.get("spotify_token_expires", 0) or 0) - 60
        )
    )


def disconnect_spotify() -> None:
    """Clear stored Spotify OAuth user tokens."""
    settings = SettingsManager()
    settings.set("spotify_access_token", "")
    settings.set("spotify_refresh_token", "")
    settings.set("spotify_token_expires", 0)
    settings.save()


def load_spotify_browser_cookies() -> List[Tuple[str, str, str, str]]:
    """Read non-expired .spotify.com cookies from Netscape cookies files.

    Returns a list of (domain, path, name, value) tuples.
    """
    from src.backend.cookie_manager import CookieManager

    settings = SettingsManager()
    candidate_paths: List[str] = []
    try:
        default_cookie_path = CookieManager.get_anydownloader_cookie_path(create_dir=False)
    except Exception:
        default_cookie_path = None
    for p in (settings.get("cookies_path"), default_cookie_path):
        if p and isinstance(p, str) and p not in candidate_paths and os.path.exists(p):
            candidate_paths.append(p)

    now = time.time()
    seen: dict[Tuple[str, str, str], str] = {}
    for cookie_file in candidate_paths:
        try:
            with open(cookie_file, "r", encoding="utf-8", errors="ignore") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) < 7:
                        continue
                    domain, _flag, path, _secure, _expires_str, name, value = parts[:7]
                    if "spotify.com" not in domain.lower():
                        continue
                    if not name or not value.strip():
                        continue
                    key = (domain, path or "/", name)
                    if key not in seen:
                        seen[key] = value
        except Exception as e:
            print(f"[SPOTIFY AUTH] Failed reading cookies from {cookie_file}: {e}")

    # Also check QtWebEngine persistent profile DB if sp_dc/sp_key wasn't exported yet
    if not any(n in ("sp_dc", "sp_key") for (_d, _p, n) in seen):
        try:
            for host_key, path, _sec, _exp, name, value in CookieManager._read_profile_cookies():
                if "spotify.com" in host_key.lower() and name and value.strip():
                    key = (host_key, path or "/", name)
                    if key not in seen:
                        seen[key] = value
        except Exception:
            pass

    return [(d, p, n, v) for (d, p, n), v in seen.items()]


def has_spotify_browser_cookies() -> bool:
    """Return True if an authenticated Spotify session cookie (sp_dc/sp_key) is saved."""
    return any(name in ("sp_dc", "sp_key") and bool(val.strip()) for _d, _p, name, val in load_spotify_browser_cookies())


def connect_spotify_pkce(client_id: str, timeout: int = 120) -> Tuple[bool, str]:
    """Run OAuth 2.0 Authorization Code with PKCE via a loopback HTTP callback."""
    client_id = (client_id or "").strip()
    if not client_id:
        return False, "Please enter a Spotify Client ID first."

    verifier, challenge = generate_pkce_pair()
    state = secrets.token_urlsafe(24)
    result = {"code": None, "error": None}
    done_event = threading.Event()

    class _CallbackHandler(http.server.BaseHTTPRequestHandler):
        def log_message(self, format, *args):
            pass

        def do_GET(self):
            parsed = urllib.parse.urlparse(self.path)
            if parsed.path != "/callback":
                self.send_response(404)
                self.end_headers()
                return

            params = urllib.parse.parse_qs(parsed.query)
            req_state = params.get("state", [""])[0]
            if req_state != state:
                result["error"] = "State mismatch during Spotify authorization."
                body = "<h2>Authorization Failed</h2><p>Invalid state parameter. You may close this tab.</p>"
                status = 400
            elif "error" in params:
                err = params["error"][0]
                result["error"] = f"Spotify authorization denied: {err}"
                body = f"<h2>Authorization Cancelled</h2><p>{html.escape(err)}. You may close this tab.</p>"
                status = 400
            elif "code" in params:
                result["code"] = params["code"][0]
                body = (
                    "<h2>Spotify Connected!</h2>"
                    "<p>You can close this browser tab and return to Any Downloader.</p>"
                )
                status = 200
            else:
                result["error"] = "Missing authorization code in Spotify callback."
                body = "<h2>Authorization Failed</h2><p>Missing authorization code.</p>"
                status = 400

            self.send_response(status)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.end_headers()
            self.wfile.write(
                f"<!doctype html><html><body style='font-family:sans-serif;text-align:center;padding:40px;'>{body}</body></html>".encode("utf-8")
            )
            done_event.set()

    class _ReusableHTTPServer(http.server.HTTPServer):
        allow_reuse_address = True

    try:
        server = _ReusableHTTPServer(("127.0.0.1", 8888), _CallbackHandler)
    except OSError as e:
        return False, f"Could not start local callback server on port 8888: {e}"

    server.timeout = 0.5

    def _serve():
        deadline = time.time() + timeout
        while not done_event.is_set() and time.time() < deadline:
            server.handle_request()
        if not done_event.is_set():
            done_event.set()

    server_thread = threading.Thread(target=_serve, daemon=True)
    server_thread.start()

    auth_params = urllib.parse.urlencode(
        {
            "client_id": client_id,
            "response_type": "code",
            "redirect_uri": SPOTIFY_REDIRECT_URI,
            "code_challenge_method": "S256",
            "code_challenge": challenge,
            "state": state,
            "scope": SPOTIFY_SCOPES,
        }
    )
    webbrowser.open(f"{SPOTIFY_AUTH_URL}?{auth_params}")

    done_event.wait(timeout=timeout + 1)
    try:
        server.server_close()
    except Exception:
        pass

    if result["error"]:
        return False, result["error"]
    if not result["code"]:
        return False, "Spotify authorization timed out. Please try again."

    try:
        resp = requests.post(
            SPOTIFY_TOKEN_URL,
            data={
                "grant_type": "authorization_code",
                "code": result["code"],
                "redirect_uri": SPOTIFY_REDIRECT_URI,
                "client_id": client_id,
                "code_verifier": verifier,
            },
            timeout=15,
        )
        if resp.status_code != 200:
            err_desc = resp.text[:200]
            return False, f"Token exchange failed ({resp.status_code}): {err_desc}"
        _save_token_response(resp.json(), client_id)
        return True, "Spotify account connected successfully!"
    except Exception as e:
        return False, f"Token exchange error: {e}"
