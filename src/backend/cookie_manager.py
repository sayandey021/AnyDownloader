import atexit
import os
import sqlite3
import subprocess
import sys
import threading
import time
from typing import Dict, List, Optional, Tuple
import urllib.parse


class LoginRequiredError(Exception):
    """Raised when a URL requires platform login/cookies to fetch or download."""

    def __init__(
        self,
        platform: Optional[str],
        message: str,
        scenario: str = "content",
        login_url: Optional[str] = None,
        platform_label: Optional[str] = None,
        is_already_logged_in: bool = False,
    ):
        super().__init__(message)
        self.platform = platform
        self.message = message
        self.scenario = scenario
        cfg = PLATFORM_LOGIN_CONFIG.get(platform or "")
        self.login_url = login_url or (cfg["url"] if cfg else None)
        self.platform_label = platform_label or (
            cfg["label"] if cfg else (platform.title() if platform else "Account")
        )
        self.is_already_logged_in = is_already_logged_in


PLATFORM_LOGIN_CONFIG = {
    'youtube': {
        'label': 'YouTube',
        'url': 'https://www.youtube.com/',
        'domains': ('youtube.com', 'google.com'),
        'auth_cookies': ('SAPISID', 'HSID', 'SSID', 'SID', 'APISID', '__Secure-1PSID', '__Secure-3PSID', 'LOGIN_INFO'),
    },
    'instagram': {
        'label': 'Instagram',
        'url': 'https://www.instagram.com/',
        'domains': ('instagram.com',),
        'auth_cookies': ('sessionid', 'ds_user_id'),
    },
    'facebook': {
        'label': 'Facebook',
        'url': 'https://www.facebook.com/',
        'domains': ('facebook.com',),
        'auth_cookies': ('c_user', 'xs'),
    },
    'x': {
        'label': 'X (Twitter)',
        'url': 'https://x.com/',
        'domains': ('x.com', 'twitter.com'),
        'auth_cookies': ('auth_token', 'twid'),
    },
    'spotify': {
        'label': 'Spotify',
        'url': 'https://open.spotify.com/',
        'domains': ('spotify.com',),
        'auth_cookies': ('sp_dc', 'sp_key'),
    },
}


class CookieManager:
    _active_processes: set = set()
    _process_lock = threading.Lock()

    @staticmethod
    def get_anydownloader_cookie_path(create_dir: bool = True):
        appdata = os.getenv('APPDATA')
        if not appdata:
            appdata = os.path.expanduser('~')
        path = os.path.join(appdata, 'AnyDownloader', 'anydownloader_cookies.txt')
        if create_dir:
            os.makedirs(os.path.dirname(path), exist_ok=True)
        return path

    @staticmethod
    def _get_cookie_files(cookies_path: Optional[str] = None) -> List[str]:
        candidates: List[str] = []
        try:
            default_path = CookieManager.get_anydownloader_cookie_path(create_dir=False)
        except Exception:
            default_path = None
        for p in (cookies_path, default_path):
            if p and isinstance(p, str) and p not in candidates and os.path.exists(p):
                candidates.append(p)
        return candidates

    @staticmethod
    def platform_key_for_url(url: str) -> Optional[str]:
        lower_url = (url or '').lower()
        for key, cfg in PLATFORM_LOGIN_CONFIG.items():
            if any(d in lower_url for d in cfg['domains']):
                return key
        return None

    @staticmethod
    def _decrypt_cookie_value(value: str, encrypted_value: bytes) -> str:
        if value:
            return value
        if not encrypted_value or sys.platform != 'win32':
            return ''
        # QtWebEngine stores plaintext value on Windows; handle raw DPAPI blobs if present
        if encrypted_value.startswith((b'v10', b'v11', b'v20')):
            return ''
        try:
            import ctypes
            from ctypes import wintypes

            class _DATA_BLOB(ctypes.Structure):
                _fields_ = [('cbData', wintypes.DWORD), ('pbData', ctypes.POINTER(ctypes.c_byte))]

            crypt32 = ctypes.windll.crypt32
            kernel32 = ctypes.windll.kernel32
            buf = ctypes.create_string_buffer(encrypted_value, len(encrypted_value))
            blob_in = _DATA_BLOB(len(encrypted_value), ctypes.cast(buf, ctypes.POINTER(ctypes.c_byte)))
            blob_out = _DATA_BLOB()
            if crypt32.CryptUnprotectData(ctypes.byref(blob_in), None, None, None, None, 0, ctypes.byref(blob_out)):
                try:
                    raw = ctypes.string_at(blob_out.pbData, blob_out.cbData)
                    return raw.decode('utf-8', errors='ignore')
                finally:
                    kernel32.LocalFree(blob_out.pbData)
        except Exception:
            pass
        return ''

    @staticmethod
    def _read_profile_cookies(profile_cookies_db: Optional[str] = None) -> List[Tuple[str, str, bool, str, str, str]]:
        """Read cookies from QtWebEngine's persistent SQLite Cookies DB."""
        if not profile_cookies_db:
            try:
                default_cookie_path = CookieManager.get_anydownloader_cookie_path(create_dir=False)
                profile_cookies_db = os.path.join(
                    os.path.dirname(default_cookie_path), 'browser_profile', 'Cookies'
                )
            except Exception:
                return []
        if not profile_cookies_db or not os.path.exists(profile_cookies_db):
            return []

        rows_out: List[Tuple[str, str, bool, str, str, str]] = []
        now_sec = int(time.time())
        try:
            conn = sqlite3.connect(profile_cookies_db, timeout=1)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT host_key, path, is_secure, expires_utc, name, value, encrypted_value FROM cookies"
                )
                for host_key, path, is_secure, expires_utc, name, value, encrypted_value in cur.fetchall():
                    if not name:
                        continue
                    dec_val = CookieManager._decrypt_cookie_value(value or '', bytes(encrypted_value or b''))
                    if not dec_val.strip():
                        continue
                    if expires_utc:
                        unix_exp = int(expires_utc / 1_000_000 - 11644473600)
                        expires_str = str(unix_exp if unix_exp > now_sec else 2147483647)
                    else:
                        expires_str = "2147483647"
                    rows_out.append((host_key or '', path or '/', bool(is_secure), expires_str, name, dec_val))
            finally:
                conn.close()
        except Exception as e:
            print(f"[CookieManager] Failed reading browser profile cookies: {e}")
        return rows_out

    @staticmethod
    def get_logged_in_platforms(cookies_path: Optional[str] = None) -> Dict[str, bool]:
        """Inspect Netscape cookie files and browser profile DB, returning login status per platform."""
        status = {k: False for k in PLATFORM_LOGIN_CONFIG}

        def _mark_cookie(domain: str, name: str, value: str):
            if not name or not value.strip():
                return
            dom = domain.lstrip('.').lower()
            for key, cfg in PLATFORM_LOGIN_CONFIG.items():
                if status[key]:
                    continue
                if any(d in dom or dom in d for d in cfg['domains']) and name in cfg['auth_cookies']:
                    status[key] = True

        for cookie_file in CookieManager._get_cookie_files(cookies_path):
            try:
                with open(cookie_file, 'r', encoding='utf-8', errors='ignore') as f:
                    for raw_line in f:
                        line = raw_line.strip()
                        if not line or line.startswith('#'):
                            continue
                        parts = line.split('\t')
                        if len(parts) < 7:
                            continue
                        domain, _flag, _path, _secure, _expires_str, name, value = parts[:7]
                        _mark_cookie(domain, name, value)
            except Exception as e:
                print(f"[CookieManager] Failed reading cookies from {cookie_file}: {e}")

        for host_key, _path, _is_secure, _exp, name, value in CookieManager._read_profile_cookies():
            _mark_cookie(host_key, name, value)

        return status

    @staticmethod
    def is_platform_logged_in(platform_key: str, cookies_path: Optional[str] = None) -> bool:
        return CookieManager.get_logged_in_platforms(cookies_path).get(platform_key, False)

    @staticmethod
    def logout_platform(platform_key: str, cookies_path: Optional[str] = None) -> bool:
        """Remove a platform's cookies from Netscape cookie files and QtWebEngine browser profile."""
        cfg = PLATFORM_LOGIN_CONFIG.get(platform_key)
        if not cfg:
            return False

        domains = cfg['domains']
        removed_any = False

        for cookie_file in CookieManager._get_cookie_files(cookies_path):
            try:
                with open(cookie_file, 'r', encoding='utf-8', errors='ignore') as f:
                    lines = f.readlines()
                kept = []
                changed = False
                for raw_line in lines:
                    stripped = raw_line.strip()
                    if not stripped or stripped.startswith('#'):
                        kept.append(raw_line)
                        continue
                    parts = stripped.split('\t')
                    if len(parts) >= 7:
                        dom = parts[0].lstrip('.').lower()
                        if any(d in dom or dom in d for d in domains):
                            changed = True
                            removed_any = True
                            continue
                    kept.append(raw_line)
                if changed:
                    with open(cookie_file, 'w', encoding='utf-8') as f:
                        f.writelines(kept)
            except Exception as e:
                print(f"[CookieManager] Failed removing cookies from {cookie_file}: {e}")

        # Also purge cached session cookies from the QtWebEngine persistent profile if present
        try:
            default_cookie_path = CookieManager.get_anydownloader_cookie_path(create_dir=False)
            profile_cookies_db = os.path.join(
                os.path.dirname(default_cookie_path), 'browser_profile', 'Cookies'
            )
            if os.path.exists(profile_cookies_db):
                conn = sqlite3.connect(profile_cookies_db, timeout=2)
                try:
                    cur = conn.cursor()
                    for d in domains:
                        cur.execute("DELETE FROM cookies WHERE host_key LIKE ?", (f"%{d}%",))
                        if cur.rowcount:
                            removed_any = True
                    conn.commit()
                finally:
                    conn.close()
        except Exception as e:
            print(f"[CookieManager] Browser profile cookie cleanup note: {e}")

        return removed_any

    @staticmethod
    def close_active_login_windows():
        """Terminate any open embedded login browser subprocesses."""
        with CookieManager._process_lock:
            procs = list(CookieManager._active_processes)

        for proc in procs:
            try:
                if proc.poll() is None:
                    proc.terminate()
                    try:
                        proc.wait(timeout=1.0)
                    except Exception:
                        if os.name == 'nt':
                            subprocess.run(
                                ['taskkill', '/F', '/T', '/PID', str(proc.pid)],
                                stdout=subprocess.DEVNULL,
                                stderr=subprocess.DEVNULL,
                                creationflags=subprocess.CREATE_NO_WINDOW,
                            )
                        else:
                            proc.kill()
            except Exception:
                pass

    @staticmethod
    def open_login_window_with_status(url):
        """Launch the cookie login browser subprocess and return (output_file, error_message)."""
        output_file = CookieManager.get_anydownloader_cookie_path()
        script_path = os.path.join(os.path.dirname(os.path.abspath(__file__)), 'cookie_browser.py')

        if getattr(sys, 'frozen', False):
            cmd = [sys.executable, '--cookie-browser', url, output_file]
        else:
            py_exe = sys.executable
            if os.name == 'nt':
                pythonw = os.path.join(os.path.dirname(py_exe), 'pythonw.exe')
                if os.path.exists(pythonw):
                    py_exe = pythonw
            cmd = [py_exe, script_path, url, output_file]

        proc = None
        try:
            creation_flags = subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
            env = os.environ.copy()
            env['ANYDOWNLOADER_PARENT_PID'] = str(os.getpid())
            proc = subprocess.Popen(
                cmd,
                stderr=subprocess.PIPE,
                text=True,
                env=env,
                creationflags=creation_flags,
            )
            with CookieManager._process_lock:
                CookieManager._active_processes.add(proc)

            _stdout, stderr_text = proc.communicate()
            if proc.returncode != 0:
                err = (stderr_text or '').strip() or f"Login browser exited with code {proc.returncode}"
                print(f"[CookieManager] Failed to run cookie browser: {err}")
                return None, err
            return output_file, None
        except Exception as e:
            print(f"[CookieManager] Failed to run cookie browser: {e}")
            return None, str(e)
        finally:
            if proc is not None:
                with CookieManager._process_lock:
                    CookieManager._active_processes.discard(proc)

    @staticmethod
    def open_login_window(url):
        output_file, _err = CookieManager.open_login_window_with_status(url)
        return output_file

    @staticmethod
    def get_login_target_for_url(url: str) -> Tuple[Optional[str], str, Optional[str]]:
        """Resolve (platform_key, display_label, login_url) for any supported/social URL."""
        key = CookieManager.platform_key_for_url(url)
        lower = (url or "").lower()
        if not key:
            if "youtu.be/" in lower:
                key = "youtube"
            elif "fb.watch/" in lower or "fb.com/" in lower:
                key = "facebook"
            elif "instagr.am/" in lower:
                key = "instagram"
            elif "threads.net" in lower or "threads.com" in lower:
                key = "instagram"
        if key and key in PLATFORM_LOGIN_CONFIG:
            cfg = PLATFORM_LOGIN_CONFIG[key]
            return key, cfg["label"], cfg["url"]

        extra_sites = (
            ("tiktok.com", "tiktok", "TikTok", "https://www.tiktok.com/login"),
            ("bilibili.com", "bilibili", "Bilibili", "https://www.bilibili.com/"),
            ("reddit.com", "reddit", "Reddit", "https://www.reddit.com/login"),
            ("tumblr.com", "tumblr", "Tumblr", "https://www.tumblr.com/login"),
            ("vimeo.com", "vimeo", "Vimeo", "https://vimeo.com/log_in"),
            ("twitch.tv", "twitch", "Twitch", "https://www.twitch.tv/login"),
            ("snapchat.com", "snapchat", "Snapchat", "https://accounts.snapchat.com/"),
        )
        for dom, site_key, label, login_url in extra_sites:
            if dom in lower:
                return site_key, label, login_url

        parsed = urllib.parse.urlparse(url or "")
        if parsed.scheme in ("http", "https") and parsed.netloc:
            host = parsed.netloc.split(":")[0]
            clean_host = host[4:] if host.startswith("www.") else host
            label = clean_host.split(".")[0].title() if clean_host else "Website"
            return None, label, f"{parsed.scheme}://{parsed.netloc}/"
        return None, "Account", None

    @staticmethod
    def classify_auth_error(
        url: str,
        error_msg: str,
        scenario: str = "post",
        cookies_path: Optional[str] = None,
    ) -> Optional[LoginRequiredError]:
        """Inspect an extractor error string and return LoginRequiredError if auth/cookies are needed."""
        err_low = (error_msg or "").lower()
        if not err_low:
            return None

        auth_markers = (
            "sign in to confirm",
            "use --cookies-from-browser",
            "login required",
            "log in to view",
            "must log in",
            "you need to log in",
            "only available to logged-in",
            "only available for registered users",
            "members-only",
            "available to this channel's members",
            "join this channel",
            "confirm your age",
            "age-restricted",
            "private video",
            "this video may be private",
            "instagram api is not granting access",
            "instagram blocks",
            "requested content is not available",
            "checkpoint_required",
            "rate-limit reached",
            "http error 401",
            "http error 403",
            "403: forbidden",
            "http error 412",
            "precondition failed",
            "blocked by network security",
            "http redirect to login page",
            "followers only",
            "protected",
            "requires authentication",
            "sign in if you've been granted access",
        )
        if not any(m in err_low for m in auth_markers):
            return None

        plat_key, label, login_url = CookieManager.get_login_target_for_url(url)
        logged_in = bool(plat_key and plat_key in PLATFORM_LOGIN_CONFIG and CookieManager.is_platform_logged_in(plat_key, cookies_path))

        if plat_key == "youtube":
            if "members-only" in err_low or "join this channel" in err_low:
                msg = "This YouTube video is for channel members only. Log in with an eligible YouTube account to download it."
            elif "private" in err_low:
                msg = "This YouTube video is private. Log in with an authorized Google/YouTube account to access it."
            elif "age" in err_low:
                msg = "YouTube requires signing in to verify your age for this video."
            else:
                msg = "YouTube requires signing in (bot/account verification) to fetch this video."
        elif plat_key == "instagram":
            if logged_in:
                msg = (
                    "Instagram could not access this post with your current session. "
                    "Your session may have expired, or it belongs to a private account you don't follow."
                )
            else:
                msg = "Instagram requires logging in to view or download this post/reel."
        elif plat_key == "facebook":
            msg = (
                "Facebook could not access this video/post (your session may have expired, or you must follow/be friends with the account)."
                if logged_in
                else "Facebook requires logging in to view this post or friends-only/private video."
            )
        elif plat_key == "x":
            msg = (
                "X (Twitter) restricted this post. If it belongs to a protected account, make sure your logged-in account follows them."
                if logged_in
                else "X (Twitter) requires logging in to view sensitive or protected posts."
            )
        else:
            msg = f"{label} requires logging in or valid session cookies to access this content."

        return LoginRequiredError(
            platform=plat_key,
            message=msg,
            scenario=scenario,
            login_url=login_url,
            platform_label=label,
            is_already_logged_in=logged_in,
        )


atexit.register(CookieManager.close_active_login_windows)
