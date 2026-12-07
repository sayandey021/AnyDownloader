import html
import json
import re
import urllib.parse
from typing import Any, Dict, List, Optional, Tuple

from src.backend.cookie_manager import LoginRequiredError
from src.backend.profile_pic import (
    _http_get,
    _infer_image_ext,
    _load_cookies_for_domains,
    _unescape_json_url,
)

_IG_APP_ID = "936619743392459"


class StoryAuthError(LoginRequiredError):
    """Raised when a story requires user login cookies that are missing or expired."""

    def __init__(self, message: str, platform: Optional[str] = None, scenario: str = "story", is_already_logged_in: bool = False):
        if platform is None:
            low = (message or "").lower()
            if "instagram" in low:
                platform = "instagram"
            elif "facebook" in low:
                platform = "facebook"
            elif "snapchat" in low:
                platform = "snapchat"
        super().__init__(
            platform=platform,
            message=message,
            scenario=scenario,
            is_already_logged_in=is_already_logged_in,
        )


def detect_story_url(url: str) -> Optional[Tuple[str, str, Optional[str]]]:
    """Return (platform, target_id, item_id) if url is a social media story/highlight link."""
    if not url or not isinstance(url, str):
        return None
    clean_url = url.strip().split("#")[0]

    # Instagram Highlights: instagram.com/stories/highlights/<id>/
    m = re.match(
        r"^https?://(?:www\.)?instagram\.com/stories/highlights/(\d+)/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "instagram_highlight", m.group(1), None

    # Instagram Stories: instagram.com/stories/<username>/<story_id>/
    m = re.match(
        r"^https?://(?:www\.)?instagram\.com/stories/([A-Za-z0-9._]+)(?:/(\d+))?/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "instagram_story", m.group(1), m.group(2)

    # Facebook Stories: facebook.com/stories/<bucket_or_user>/<story_id>/
    m = re.match(
        r"^https?://(?:www\.|m\.|mbasic\.)?facebook\.com/stories/([^/?#]+)(?:/([^/?#]+))?/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "facebook_story", m.group(1), m.group(2)

    # Snapchat Public Stories: snapchat.com/add/<username> or snapchat.com/@<username> or story.snapchat.com/s/<username>
    m = re.match(
        r"^https?://(?:www\.)?snapchat\.com/(?:add/|@)([A-Za-z0-9._-]+)/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "snapchat_story", m.group(1), None

    m = re.match(
        r"^https?://story\.snapchat\.com/s/([A-Za-z0-9._-]+)/?(?:\?.*)?$",
        clean_url,
        re.IGNORECASE,
    )
    if m:
        return "snapchat_story", m.group(1), None

    return None


def _build_video_story_entry(
    entry_id: str,
    title: str,
    video_url: str,
    original_url: str,
    uploader: str,
    thumb_url: str = "",
    duration: float = 0.0,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> Dict[str, Any]:
    fmt: Dict[str, Any] = {
        "format_id": "best",
        "url": video_url,
        "ext": "mp4",
        "vcodec": "h264",
        "acodec": "aac",
    }
    if width:
        fmt["width"] = width
    if height:
        fmt["height"] = height
    return {
        "_type": "video",
        "id": entry_id,
        "title": title,
        "fulltitle": title,
        "uploader": uploader,
        "artist": uploader,
        "original_url": original_url,
        "webpage_url": original_url,
        "url": video_url,
        "thumbnail": thumb_url or None,
        "duration": duration,
        "ext": "mp4",
        "width": width,
        "height": height,
        "formats": [fmt],
    }


def _build_image_story_entry(
    entry_id: str,
    title: str,
    image_url: str,
    original_url: str,
    uploader: str,
    width: Optional[int] = None,
    height: Optional[int] = None,
) -> Dict[str, Any]:
    ext = _infer_image_ext(image_url)
    fmt: Dict[str, Any] = {
        "format_id": "best",
        "url": image_url,
        "ext": ext,
        "vcodec": "image",
        "acodec": "none",
    }
    if width:
        fmt["width"] = width
    if height:
        fmt["height"] = height
    return {
        "_type": "video",
        "_is_direct_image": True,
        "id": entry_id,
        "title": title,
        "fulltitle": title,
        "uploader": uploader,
        "artist": uploader,
        "original_url": original_url,
        "webpage_url": original_url,
        "url": image_url,
        "thumbnail": image_url,
        "duration": 0,
        "ext": ext,
        "vcodec": "image",
        "acodec": "none",
        "width": width,
        "height": height,
        "formats": [fmt],
    }


def _wrap_story_entries(
    entries: List[Dict[str, Any]],
    playlist_id: str,
    playlist_title: str,
    uploader: str,
    original_url: str,
) -> Optional[Dict[str, Any]]:
    if not entries:
        return None
    if len(entries) == 1:
        return entries[0]
    thumb = next((e.get("thumbnail") for e in entries if e.get("thumbnail")), None)
    return {
        "_type": "playlist",
        "id": playlist_id,
        "title": playlist_title,
        "uploader": uploader,
        "original_url": original_url,
        "webpage_url": original_url,
        "thumbnail": thumb,
        "entries": entries,
    }


def _fetch_instagram_stories(
    kind: str,
    target_id: str,
    story_id: Optional[str],
    original_url: str,
    settings: Optional[dict],
) -> Optional[Dict[str, Any]]:
    cookies = _load_cookies_for_domains(("instagram.com",), settings)
    if not cookies.get("sessionid"):
        raise StoryAuthError(
            "Instagram Stories require logging in. Go to Settings > General > Browser Login and click 'Login to Instagram'."
        )

    headers = {
        "x-ig-app-id": _IG_APP_ID,
        "Referer": "https://www.instagram.com/",
        "Accept": "application/json",
    }
    if cookies.get("csrftoken"):
        headers["x-csrftoken"] = cookies["csrftoken"]

    if kind == "instagram_highlight":
        reel_id = f"highlight:{target_id}"
        uploader_default = f"Highlight {target_id}"
    else:
        if target_id.isdigit():
            user_id = target_id
            uploader_default = target_id
        else:
            prof_resp = _http_get(
                f"https://www.instagram.com/api/v1/users/web_profile_info/?username={urllib.parse.quote(target_id)}",
                headers={**headers, "Referer": f"https://www.instagram.com/{target_id}/"},
                cookies=cookies,
            )
            if prof_resp.status_code in (401, 403):
                raise StoryAuthError(
                    "Instagram session expired or unauthorized. Please re-login to Instagram.",
                    platform="instagram",
                    is_already_logged_in=True,
                )
            if prof_resp.status_code != 200:
                return None
            user_obj = ((prof_resp.json() or {}).get("data") or {}).get("user") or {}
            user_id = str(user_obj.get("id") or "")
            if not user_id:
                return None
            uploader_default = user_obj.get("username") or target_id
        reel_id = user_id

    reel_resp = _http_get(
        f"https://www.instagram.com/api/v1/feed/reels_media/?reel_ids={urllib.parse.quote(reel_id)}",
        headers=headers,
        cookies=cookies,
    )
    if reel_resp.status_code in (401, 403):
        raise StoryAuthError(
            "Instagram session expired or unauthorized. Please re-login to Instagram.",
            platform="instagram",
            is_already_logged_in=True,
        )
    if reel_resp.status_code != 200:
        return None

    data = reel_resp.json() or {}
    reels_map = data.get("reels") or {}
    reel = reels_map.get(reel_id)
    if not reel and data.get("reels_media"):
        reel = data["reels_media"][0]
    if not reel:
        return None

    user_meta = reel.get("user") or {}
    uploader = user_meta.get("username") or uploader_default
    reel_title = reel.get("title") or f"{uploader} - Story"
    items = reel.get("items") or []

    if story_id:
        matched = [
            it for it in items
            if str(it.get("pk") or "") == story_id or str(it.get("id") or "").split("_")[0] == story_id
        ]
        if matched:
            items = matched

    entries: List[Dict[str, Any]] = []
    for idx, item in enumerate(items, start=1):
        pk = str(item.get("pk") or item.get("id") or idx)
        title = f"{uploader} - Story {pk}"
        candidates = (item.get("image_versions2") or {}).get("candidates") or []
        best_img = max(candidates, key=lambda c: c.get("width", 0) * c.get("height", 0)) if candidates else None
        thumb_url = best_img.get("url", "") if best_img else ""

        video_versions = item.get("video_versions") or []
        if video_versions:
            best_vid = max(video_versions, key=lambda v: v.get("width", 0) * v.get("height", 0))
            vid_url = best_vid.get("url") or ""
            if vid_url:
                entries.append(
                    _build_video_story_entry(
                        entry_id=f"ig_story_{pk}",
                        title=title,
                        video_url=vid_url,
                        original_url=original_url,
                        uploader=uploader,
                        thumb_url=thumb_url,
                        duration=float(item.get("video_duration") or 0),
                        width=best_vid.get("width"),
                        height=best_vid.get("height"),
                    )
                )
        elif thumb_url:
            entries.append(
                _build_image_story_entry(
                    entry_id=f"ig_story_{pk}",
                    title=title,
                    image_url=thumb_url,
                    original_url=original_url,
                    uploader=uploader,
                    width=best_img.get("width") if best_img else None,
                    height=best_img.get("height") if best_img else None,
                )
            )

    return _wrap_story_entries(entries, f"ig_stories_{target_id}", f"{reel_title}s" if kind == "instagram_story" else reel_title, uploader, original_url)


def _fetch_facebook_stories(
    bucket_id: str,
    story_id: Optional[str],
    original_url: str,
    settings: Optional[dict],
) -> Optional[Dict[str, Any]]:
    cookies = _load_cookies_for_domains(("facebook.com",), settings)
    entries: List[Dict[str, Any]] = []
    seen_media = set()
    uploader = bucket_id

    for target_url in (
        original_url,
        f"https://mbasic.facebook.com/stories/{urllib.parse.quote(bucket_id)}/{urllib.parse.quote(story_id) if story_id else ''}",
    ):
        try:
            resp = _http_get(
                target_url,
                headers={"Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"},
                cookies=cookies,
            )
            if resp.status_code != 200:
                continue
            text = resp.text

            # Try extracting video stream URLs embedded in Relay/GraphQL JSON
            for pat in (
                r'"playable_url_quality_hd"\s*:\s*"([^"]+)"',
                r'"browser_native_hd_url"\s*:\s*"([^"]+)"',
                r'"playable_url"\s*:\s*"([^"]+)"',
                r'"browser_native_sd_url"\s*:\s*"([^"]+)"',
            ):
                for m in re.finditer(pat, text):
                    v_url = _unescape_json_url(m.group(1))
                    if v_url.startswith("http") and v_url not in seen_media:
                        seen_media.add(v_url)
                        idx = len(entries) + 1
                        entries.append(
                            _build_video_story_entry(
                                entry_id=f"fb_story_{bucket_id}_{idx}",
                                title=f"Facebook Story - {idx}",
                                video_url=v_url,
                                original_url=original_url,
                                uploader=uploader,
                            )
                        )

            # Extract mbasic /video_redirect/?src=... links
            for m in re.finditer(r'/video_redirect/\?src=([^"\'&<>]+)', text):
                v_url = urllib.parse.unquote(html.unescape(m.group(1)))
                if v_url.startswith("http") and v_url not in seen_media:
                    seen_media.add(v_url)
                    idx = len(entries) + 1
                    entries.append(
                        _build_video_story_entry(
                            entry_id=f"fb_story_{bucket_id}_{idx}",
                            title=f"Facebook Story - {idx}",
                            video_url=v_url,
                            original_url=original_url,
                            uploader=uploader,
                        )
                    )

            # Extract story photo attachments if no video URLs matched
            if not entries:
                for pat in (
                    r'"previewImage"\s*:\s*\{\s*"uri"\s*:\s*"([^"]+)"',
                    r'"image"\s*:\s*\{\s*"uri"\s*:\s*"(https:[^"]+fbcdn\.net[^"]+)"',
                ):
                    for m in re.finditer(pat, text):
                        img_url = _unescape_json_url(m.group(1))
                        if img_url.startswith("http") and img_url not in seen_media and "emoji" not in img_url:
                            seen_media.add(img_url)
                            idx = len(entries) + 1
                            entries.append(
                                _build_image_story_entry(
                                    entry_id=f"fb_story_{bucket_id}_{idx}",
                                    title=f"Facebook Story - {idx}",
                                    image_url=img_url,
                                    original_url=original_url,
                                    uploader=uploader,
                                )
                            )

            if entries:
                break
        except Exception:
            pass

    if not entries:
        if not cookies.get("c_user"):
            raise StoryAuthError(
                "Facebook Stories require logging in. Go to Settings > General > Browser Login and click 'Login to Facebook'.",
                platform="facebook",
            )
        raise StoryAuthError(
            "Facebook could not load this story with your current session. Your session may have expired or it is only visible to friends.",
            platform="facebook",
            is_already_logged_in=True,
        )

    return _wrap_story_entries(entries, f"fb_stories_{bucket_id}", "Facebook Story", uploader, original_url)


def _fetch_snapchat_stories(
    username: str,
    original_url: str,
    settings: Optional[dict],
) -> Optional[Dict[str, Any]]:
    cookies = _load_cookies_for_domains(("snapchat.com",), settings)
    target = original_url if "snapchat.com" in original_url.lower() else f"https://www.snapchat.com/add/{username}"
    try:
        resp = _http_get(
            target,
            headers={"Accept": "text/html,application/xhtml+xml", "Accept-Language": "en-US,en;q=0.9"},
            cookies=cookies,
        )
        if resp.status_code != 200:
            return None
        m = re.search(
            r'<script[^>]+id="__NEXT_DATA__"[^>]*>(.*?)</script>',
            resp.text,
            re.DOTALL,
        )
        if not m:
            return None

        payload = json.loads(m.group(1))
        page_props = (payload.get("props") or {}).get("pageProps") or {}
        story = page_props.get("story") or {}
        snap_list = list(story.get("snapList") or [])
        if not snap_list:
            for key in ("curatedHighlights", "spotlightHighlights"):
                for hl in page_props.get(key) or []:
                    snap_list.extend(hl.get("snapList") or [])

        user_info = page_props.get("userProfile", {}).get("publicProfileInfo") or {}
        uploader = user_info.get("title") or user_info.get("username") or username

        entries: List[Dict[str, Any]] = []
        for idx, snap in enumerate(snap_list, start=1):
            urls = snap.get("snapUrls") or {}
            media_url = urls.get("mediaUrl") or ""
            if not media_url:
                continue
            thumb_url = (urls.get("mediaPreviewUrl") or {}).get("value") or ""
            snap_id = str((snap.get("snapId") or {}).get("value") or idx)
            title = f"{uploader} - Snap {idx}"
            # snapMediaType: 0 = image, 1 = video
            is_video = snap.get("snapMediaType") == 1 or ".mp4" in media_url.lower()
            if is_video:
                entries.append(
                    _build_video_story_entry(
                        entry_id=f"snap_{snap_id}",
                        title=title,
                        video_url=media_url,
                        original_url=original_url,
                        uploader=uploader,
                        thumb_url=thumb_url,
                    )
                )
            else:
                entries.append(
                    _build_image_story_entry(
                        entry_id=f"snap_{snap_id}",
                        title=title,
                        image_url=media_url,
                        original_url=original_url,
                        uploader=uploader,
                    )
                )

        return _wrap_story_entries(entries, f"snap_stories_{username}", f"{uploader} - Story", uploader, original_url)
    except Exception:
        return None


def fetch_story_info(url: str, settings: Optional[dict] = None) -> Optional[Dict[str, Any]]:
    """Fetch social media story/highlight items (video, photo, or mixed)."""
    detected = detect_story_url(url)
    if not detected:
        return None
    kind, target_id, story_id = detected
    if kind in ("instagram_story", "instagram_highlight"):
        return _fetch_instagram_stories(kind, target_id, story_id, url, settings)
    if kind == "facebook_story":
        return _fetch_facebook_stories(target_id, story_id, url, settings)
    if kind == "snapchat_story":
        return _fetch_snapchat_stories(target_id, url, settings)
    return None
