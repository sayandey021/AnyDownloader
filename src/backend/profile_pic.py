import html
import json
import os
import re
import urllib.parse
from typing import Any, Dict, Optional, Tuple

import requests

from src.backend.cookie_manager import CookieManager

_BROWSER_UA = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 (KHTML, like Gecko) Chrome/131.0.0.0 Safari/537.36"
)

_INSTAGRAM_RESERVED = {
    "p", "reel", "reels", "stories", "tv", "explore", "accounts", "direct",
    "about", "legal", "developer", "api", "static", "share", "channel",
    "audio", "ar", "s", "download", "challenge", "privacy", "terms",
}

_X_RESERVED = {
    "home", "explore", "notifications", "messages", "i", "search", "settings",
    "compose", "intent", "share", "hashtag", "login", "signup", "tos",
    "privacy", "jobs", "about", "download", "help", "logout",
}

_FACEBOOK_RESERVED = {
    "watch", "reel", "reels", "stories", "share", "sharer", "photo",
    "video", "videos", "events", "groups", "pages", "marketplace", "gaming",
    "login", "recover", "help", "policies", "settings", "plugins", "dialog",
    "tr", "friends", "bookmarks", "notifications", "messages", "memories",
    "saved", "ads", "business", "legal", "privacy",
}


def detect_social_profile_url(url: str) -> Optional[Tuple[str, str]]:
    """Return (platform, identifier) if url points to a social media profile page."""
    if not url or not isinstance(url, str):
        return None
    clean_url = url.strip().split("#")[0]

    # Instagram: instagram.com/<username>
    m = re.match(r"^https?://(?:www\.)?instagram\.com/([A-Za-z0-9._]+)/?(?:\?.*)?$", clean_url, re.IGNORECASE)
    if m:
        username = m.group(1)
        if username.lower() not in _INSTAGRAM_RESERVED:
            return "instagram", username

    # X / Twitter: x.com/<username> or twitter.com/<username>
    m = re.match(r"^https?://(?:www\.|mobile\.)?(?:x|twitter)\.com/([A-Za-z0-9_]{1,30})/?(?:\?.*)?$", clean_url, re.IGNORECASE)
    if m:
        username = m.group(1)
        if username.lower() not in _X_RESERVED:
            return "x", username

    # Facebook: facebook.com/profile.php?id=... or facebook.com/<username>
    m = re.match(r"^https?://(?:www\.|m\.|mbasic\.)?facebook\.com/profile\.php\?(?:.*&)?id=(\d+)", clean_url, re.IGNORECASE)
    if m:
        return "facebook", m.group(1)

    m = re.match(r"^https?://(?:www\.|m\.|mbasic\.)?facebook\.com/([A-Za-z0-9.]+)/?(?:\?.*)?$", clean_url, re.IGNORECASE)
    if m:
        username = m.group(1)
        if username.lower() not in _FACEBOOK_RESERVED and not username.lower().endswith(".php"):
            return "facebook", username

    # TikTok: tiktok.com/@<username>
    m = re.match(r"^https?://(?:www\.|m\.)?tiktok\.com/@([A-Za-z0-9._]+)/?(?:\?.*)?$", clean_url, re.IGNORECASE)
    if m:
        return "tiktok", m.group(1)

    # YouTube: youtube.com/@handle, /channel/..., /c/..., /user/... (with optional /featured or /about)
    m = re.match(
        r"^https?://(?:www\.|m\.)?youtube\.com/(@[A-Za-z0-9._-]+|channel/UC[A-Za-z0-9_-]+|c/[A-Za-z0-9._-]+|user/[A-Za-z0-9._-]+)(?:/(?:featured|about))?/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "youtube", m.group(1)

    # Threads: threads.net/@<username> or threads.com/@<username>
    m = re.match(r"^https?://(?:www\.)?threads\.(?:net|com)/@([A-Za-z0-9._]+)/?(?:\?.*)?$", clean_url, re.IGNORECASE)
    if m:
        return "threads", m.group(1)

    return None


def _load_cookies_for_domains(domains: Tuple[str, ...], settings: Optional[dict] = None) -> Dict[str, str]:
    """Load non-empty cookie name->value pairs matching domains from Netscape files & browser profile DB."""
    cookies: Dict[str, str] = {}
    cookies_path = settings.get("cookies_path") if settings else None

    for cookie_file in CookieManager._get_cookie_files(cookies_path):
        try:
            with open(cookie_file, "r", encoding="utf-8", errors="ignore") as f:
                for raw_line in f:
                    line = raw_line.strip()
                    if not line or line.startswith("#"):
                        continue
                    parts = line.split("\t")
                    if len(parts) < 7:
                        continue
                    dom = parts[0].lstrip(".").lower()
                    name, val = parts[5], parts[6]
                    if name and val.strip() and any(d in dom or dom in d for d in domains):
                        cookies.setdefault(name, val)
        except Exception:
            pass

    for host_key, _path, _sec, _exp, name, val in CookieManager._read_profile_cookies():
        dom = host_key.lstrip(".").lower()
        if name and val.strip() and any(d in dom or dom in d for d in domains):
            cookies.setdefault(name, val)

    return cookies


def _http_get(
    url: str,
    headers: Optional[Dict[str, str]] = None,
    cookies: Optional[Dict[str, str]] = None,
    timeout: int = 15,
):
    """GET URL preferring curl_cffi TLS impersonation if available, falling back to requests."""
    req_headers = {"User-Agent": _BROWSER_UA, **(headers or {})}
    try:
        from curl_cffi import requests as cffi_requests
        return cffi_requests.get(
            url,
            headers=req_headers,
            cookies=cookies or None,
            impersonate="chrome120",
            timeout=timeout,
            allow_redirects=True,
        )
    except Exception:
        return requests.get(
            url,
            headers=req_headers,
            cookies=cookies or None,
            timeout=timeout,
            allow_redirects=True,
        )


def _extract_og_image(html_text: str) -> str:
    for pattern in (
        r'<meta[^>]+property=["\']og:image["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:image["\']',
    ):
        m = re.search(pattern, html_text, re.IGNORECASE)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _extract_og_title(html_text: str) -> str:
    for pattern in (
        r'<meta[^>]+property=["\']og:title["\'][^>]+content=["\']([^"\']+)["\']',
        r'<meta[^>]+content=["\']([^"\']+)["\'][^>]+property=["\']og:title["\']',
    ):
        m = re.search(pattern, html_text, re.IGNORECASE)
        if m:
            return html.unescape(m.group(1)).strip()
    return ""


def _unescape_json_url(raw_url: str) -> str:
    return raw_url.replace("\\/", "/").replace("\\u0026", "&").replace("\\u0025", "%").strip()


def _infer_image_ext(img_url: str) -> str:
    path = urllib.parse.urlparse(img_url).path.lower()
    if "." in path:
        ext = path.rsplit(".", 1)[-1]
        if ext == "jpeg":
            return "jpg"
        if ext in ("jpg", "png", "webp", "gif"):
            return ext
    return "jpg"


def _upgrade_x_avatar_url(avatar_url: str) -> str:
    """Convert X/Twitter thumbnail avatar URLs (_normal, _bigger, etc.) to original HD."""
    if not avatar_url:
        return avatar_url
    return re.sub(r"_(?:normal|bigger|mini|200x200|400x400)(\.[a-zA-Z0-9]+)$", r"\1", avatar_url)


def _upgrade_youtube_avatar_url(avatar_url: str) -> str:
    """Upgrade Google/YouTube avatar sizing parameter (=s900, =s176, etc.) to full original (=s0)."""
    if not avatar_url:
        return avatar_url
    if "yt3." in avatar_url or "googleusercontent.com" in avatar_url:
        if re.search(r"=(?:s|w)\d+[^/?#]*$", avatar_url):
            return re.sub(r"=(?:s|w)\d+[^/?#]*$", "=s0", avatar_url)
    return avatar_url


def _extract_yt_initial_data(html_text: str) -> Optional[dict]:
    """Parse ytInitialData JSON from YouTube HTML using JSONDecoder.raw_decode."""
    for pat in (
        r"var\s+ytInitialData\s*=\s*",
        r'window\[["\']ytInitialData["\']\]\s*=\s*',
    ):
        m = re.search(pat, html_text)
        if m:
            start = m.end()
            while start < len(html_text) and html_text[start].isspace():
                start += 1
            if start < len(html_text) and html_text[start] == "{":
                try:
                    data, _ = json.JSONDecoder().raw_decode(html_text, start)
                    if isinstance(data, dict):
                        return data
                except Exception:
                    pass
    return None


def _fetch_instagram_avatar(username: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    cookies = _load_cookies_for_domains(("instagram.com",), settings)
    api_url = f"https://www.instagram.com/api/v1/users/web_profile_info/?username={urllib.parse.quote(username)}"
    headers = {
        "x-ig-app-id": "936619743392459",
        "Referer": f"https://www.instagram.com/{username}/",
        "Accept": "application/json",
    }
    try:
        resp = _http_get(api_url, headers=headers, cookies=cookies)
        if resp.status_code == 200:
            data = resp.json()
            user = (data.get("data") or {}).get("user") or {}
            pic = user.get("profile_pic_url_hd") or user.get("profile_pic_url") or ""
            display = user.get("full_name") or user.get("username") or username
            if pic:
                return pic, display
    except Exception:
        pass

    try:
        resp = _http_get(
            f"https://www.instagram.com/{username}/",
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            for pat in (r'"profile_pic_url_hd"\s*:\s*"([^"]+)"', r'"profile_pic_url"\s*:\s*"([^"]+)"'):
                m = re.search(pat, text)
                if m:
                    return _unescape_json_url(m.group(1)), username
            og_img = _extract_og_image(text)
            if og_img and "instagram.com/static" not in og_img:
                og_title = _extract_og_title(text).split("(")[0].strip() or username
                return og_img, og_title
    except Exception:
        pass

    return None


def _fetch_x_avatar(username: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    try:
        resp = _http_get(f"https://api.fxtwitter.com/{urllib.parse.quote(username)}", headers={"Accept": "application/json"})
        if resp.status_code == 200:
            data = resp.json()
            user = data.get("user") or {}
            avatar = _upgrade_x_avatar_url(user.get("avatar_url") or "")
            display = user.get("name") or user.get("screen_name") or username
            if avatar:
                return avatar, display
    except Exception:
        pass

    cookies = _load_cookies_for_domains(("x.com", "twitter.com"), settings)
    try:
        resp = _http_get(
            f"https://x.com/{username}",
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            m = re.search(r'"profile_image_url_https"\s*:\s*"([^"]+)"', text)
            if m:
                return _upgrade_x_avatar_url(_unescape_json_url(m.group(1))), username
            og_img = _extract_og_image(text)
            if og_img and "abs.twimg.com" not in og_img:
                return _upgrade_x_avatar_url(og_img), username
    except Exception:
        pass

    return None


def _fetch_facebook_avatar(identifier: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    cookies = _load_cookies_for_domains(("facebook.com",), settings)
    try:
        resp = _http_get(
            original_url,
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            for pat in (
                r'"profile_picture"\s*:\s*\{\s*"uri"\s*:\s*"([^"]+)"',
                r'"profilePicLarge"\s*:\s*\{\s*"uri"\s*:\s*"([^"]+)"',
                r'"avatar"\s*:\s*\{\s*"uri"\s*:\s*"([^"]+)"',
            ):
                m = re.search(pat, text)
                if m:
                    pic = _unescape_json_url(m.group(1))
                    og_title = _extract_og_title(text).split("|")[0].strip() or identifier
                    return pic, og_title
            og_img = _extract_og_image(text)
            if og_img and "fbcdn.net" in og_img:
                og_title = _extract_og_title(text).split("|")[0].strip() or identifier
                return og_img, og_title
    except Exception:
        pass

    try:
        graph_url = (
            f"https://graph.facebook.com/{urllib.parse.quote(identifier)}/picture"
            "?type=large&width=1080&height=1080&redirect=false"
        )
        resp = _http_get(graph_url, headers={"Accept": "application/json"}, cookies=cookies)
        if resp.status_code == 200:
            pic = ((resp.json() or {}).get("data") or {}).get("url") or ""
            if pic and not (resp.json().get("data") or {}).get("is_silhouette"):
                return pic, identifier
    except Exception:
        pass

    return None


def _fetch_tiktok_avatar(username: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    cookies = _load_cookies_for_domains(("tiktok.com",), settings)
    try:
        resp = _http_get(
            f"https://www.tiktok.com/@{username}",
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            m = re.search(
                r'<script[^>]+id="__UNIVERSAL_DATA_FOR_REHYDRATION__"[^>]*>(.*?)</script>',
                text,
                re.DOTALL,
            )
            if m:
                try:
                    data = json.loads(m.group(1))
                    user = (
                        data.get("__DEFAULT_SCOPE__", {})
                        .get("webapp.user-detail", {})
                        .get("userInfo", {})
                        .get("user", {})
                    )
                    pic = user.get("avatarLarger") or user.get("avatarMedium") or user.get("avatarThumb") or ""
                    display = user.get("nickname") or user.get("uniqueId") or username
                    if pic:
                        return pic, display
                except Exception:
                    pass
            og_img = _extract_og_image(text)
            if og_img:
                return og_img, username
    except Exception:
        pass
    return None


def _fetch_youtube_avatar(path_id: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    cookies = _load_cookies_for_domains(("youtube.com", "google.com"), settings)
    cookies.setdefault("CONSENT", "YES+cb")
    try:
        resp = _http_get(
            f"https://www.youtube.com/{path_id}",
            headers={"Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            data = _extract_yt_initial_data(text)
            if data:
                meta = (data.get("metadata") or {}).get("channelMetadataRenderer") or {}
                title = meta.get("title") or path_id
                thumbs = (meta.get("avatar") or {}).get("thumbnails") or []

                header = data.get("header") or {}
                if not thumbs:
                    # Modern YouTube 2024+ pageHeaderRenderer layout
                    ph = header.get("pageHeaderRenderer") or {}
                    title = ph.get("pageTitle") or title
                    ph_vm = (ph.get("content") or {}).get("pageHeaderViewModel") or {}
                    av_vm = (
                        ((ph_vm.get("image") or {}).get("decoratedAvatarViewModel") or {})
                        .get("avatar", {})
                        .get("avatarViewModel", {})
                    )
                    thumbs = (av_vm.get("image") or {}).get("sources") or []

                if not thumbs:
                    c4 = header.get("c4TabbedHeaderRenderer") or {}
                    thumbs = (c4.get("avatar") or {}).get("thumbnails") or []
                    title = c4.get("title") or title

                if thumbs:
                    best = max(thumbs, key=lambda t: t.get("width", 0) * t.get("height", 0))
                    pic = _upgrade_youtube_avatar_url(best.get("url") or "")
                    if pic:
                        return pic, title

            # Direct regex fallback for YouTube channel avatar CDN URLs
            m_yt3 = re.search(
                r'https://yt3\.(?:googleusercontent\.com|ggpht\.com)/[A-Za-z0-9_=-]+-c-k-c0x00ffffff-no-rj',
                text,
            )
            if m_yt3:
                og_title = _extract_og_title(text) or path_id
                return _upgrade_youtube_avatar_url(m_yt3.group(0)), og_title

            og_img = _extract_og_image(text)
            if og_img and ("yt3." in og_img or "googleusercontent.com" in og_img):
                og_title = _extract_og_title(text) or path_id
                return _upgrade_youtube_avatar_url(og_img), og_title
    except Exception:
        pass
    return None


def _fetch_threads_avatar(username: str, original_url: str, settings: Optional[dict]) -> Optional[Tuple[str, str]]:
    cookies = _load_cookies_for_domains(("threads.net", "threads.com", "instagram.com"), settings)
    try:
        resp = _http_get(
            f"https://www.threads.net/@{username}",
            headers={"Accept": "text/html,application/xhtml+xml"},
            cookies=cookies,
        )
        if resp.status_code == 200:
            text = resp.text
            for pat in (r'"profile_pic_url"\s*:\s*"([^"]+)"', r'"hd_profile_pic_url_info"\s*:\s*\{[^}]*"url"\s*:\s*"([^"]+)"'):
                m = re.search(pat, text)
                if m:
                    return _unescape_json_url(m.group(1)), username
            og_img = _extract_og_image(text)
            if og_img:
                return og_img, username
    except Exception:
        pass
    return None


_FETCHERS = {
    "instagram": _fetch_instagram_avatar,
    "x": _fetch_x_avatar,
    "facebook": _fetch_facebook_avatar,
    "tiktok": _fetch_tiktok_avatar,
    "youtube": _fetch_youtube_avatar,
    "threads": _fetch_threads_avatar,
}


def fetch_profile_picture_info(url: str, settings: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """Extract an HD social media profile picture as a single-image info dict."""
    detected = detect_social_profile_url(url)
    if not detected:
        return None
    platform, identifier = detected
    fetcher = _FETCHERS.get(platform)
    if not fetcher:
        return None

    res = fetcher(identifier, url, settings)
    if not res:
        return None
    avatar_url, display_name = res
    if not avatar_url:
        return None

    if avatar_url.startswith("//"):
        avatar_url = "https:" + avatar_url
    ext = _infer_image_ext(avatar_url)
    handle = identifier.lstrip("@").split("/")[-1]
    clean_display = (display_name or handle).strip()
    if handle and handle.lower() not in clean_display.lower():
        title = f"{clean_display} (@{handle}) - Profile Picture"
    else:
        title = f"{clean_display} - Profile Picture"

    return {
        "_type": "video",
        "_is_profile_picture": True,
        "id": f"{platform}_{handle}_avatar",
        "title": title,
        "fulltitle": title,
        "uploader": clean_display,
        "artist": clean_display,
        "original_url": url,
        "webpage_url": url,
        "url": avatar_url,
        "thumbnail": avatar_url,
        "duration": 0,
        "ext": ext,
        "vcodec": "image",
        "acodec": "none",
        "formats": [
            {
                "format_id": "best",
                "url": avatar_url,
                "ext": ext,
                "vcodec": "image",
                "acodec": "none",
            }
        ],
    }
