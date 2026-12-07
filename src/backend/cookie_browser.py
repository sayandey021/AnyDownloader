import ctypes
import json
import os
import sqlite3
import sys
import threading
import time
import urllib.parse


def _get_parent_pid() -> int:
    try:
        val = os.environ.get("ANYDOWNLOADER_PARENT_PID", "").strip()
        return int(val) if val else 0
    except ValueError:
        return 0


def _is_parent_alive(parent_pid: int) -> bool:
    """Return False once the parent Any Downloader process has exited."""
    if not parent_pid or parent_pid <= 0:
        return True
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32
            SYNCHRONIZE = 0x00100000
            handle = kernel32.OpenProcess(SYNCHRONIZE, False, parent_pid)
            if not handle:
                err = kernel32.GetLastError()
                return err == 5  # ERROR_ACCESS_DENIED means process exists
            try:
                res = kernel32.WaitForSingleObject(handle, 0)
                return res == 258  # WAIT_TIMEOUT -> still running
            finally:
                kernel32.CloseHandle(handle)
        except Exception:
            return True
    try:
        os.kill(parent_pid, 0)
        return True
    except OSError:
        return False


def _resolve_asset_path(filename: str) -> str:
    """Locate an asset file in packaged (_MEIPASS), repo assets, or user data dir."""
    candidates = []
    if getattr(sys, "frozen", False) and hasattr(sys, "_MEIPASS"):
        candidates.append(os.path.join(sys._MEIPASS, "assets", filename))
    repo_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
    candidates.append(os.path.join(repo_root, "assets", filename))
    if filename == "icon.ico":
        candidates.append(os.path.join(os.path.expanduser("~"), ".AnyDownloader", "app_icon.ico"))
    for p in candidates:
        if os.path.isfile(p):
            return p
    return ""


def _load_ui_theme() -> dict:
    """Read Any Downloader's saved theme mode and accent color from settings.json."""
    accents = {
        "Indigo": ("#6366f1", "#4f46e5"),
        "Emerald": ("#10b981", "#059669"),
        "Rose": ("#f43f5e", "#e11d48"),
        "Amber": ("#f59e0b", "#d97706"),
        "Violet": ("#8b5cf6", "#7c3aed"),
        "Sky": ("#0ea5e9", "#0284c7"),
    }
    mode = "dark"
    accent_name = "Rose"
    try:
        if getattr(sys, "frozen", False):
            settings_path = os.path.join(os.path.expanduser("~"), ".AnyDownloader", "settings.json")
        else:
            repo_root = os.path.abspath(os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", ".."))
            settings_path = os.path.join(repo_root, "settings.json")
        if os.path.isfile(settings_path):
            with open(settings_path, "r", encoding="utf-8") as f:
                data = json.load(f)
            mode = data.get("theme", "dark")
            accent_name = data.get("accent_color", "Rose")
    except Exception:
        pass

    primary, primary_hover = accents.get(accent_name, accents["Rose"])
    if mode == "light":
        return {
            "dark": False,
            "bg": "#f1f5f9",
            "surface": "#ffffff",
            "border": "#cbd5e1",
            "text": "#0f172a",
            "text_secondary": "#475569",
            "primary": primary,
            "primary_hover": primary_hover,
        }
    return {
        "dark": True,
        "bg": "#0f172a",
        "surface": "#1e293b",
        "border": "#334155",
        "text": "#f8fafc",
        "text_secondary": "#cbd5e1",
        "primary": primary,
        "primary_hover": primary_hover,
    }


def _platform_display_name(url: str) -> str:
    lower_url = (url or "").lower()
    if "spotify.com" in lower_url:
        return "Spotify"
    if "youtube.com" in lower_url:
        return "YouTube"
    if "instagram.com" in lower_url:
        return "Instagram"
    if "facebook.com" in lower_url:
        return "Facebook"
    if "x.com" in lower_url or "twitter.com" in lower_url:
        return "X (Twitter)"
    host = urllib.parse.urlparse(url).netloc.split(":")[0].lstrip("www.")
    return host or "Account"


def _get_effective_aumid() -> tuple[str, bool]:
    """Return (aumid, is_msix) matching Any Downloader's main window identity."""
    aumid = "SwiftGrab.AnyDownloader.App"
    is_msix = False
    if sys.platform == "win32":
        try:
            kernel32 = ctypes.windll.kernel32
            length = ctypes.c_uint32(0)
            kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), None)
            if length.value > 0:
                buf = ctypes.create_unicode_buffer(length.value)
                if kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), buf) == 0:
                    aumid = f"{buf.value}!AnyDownloader"
                    is_msix = True
        except Exception:
            pass
    return aumid, is_msix


def _set_win32_aumid() -> None:
    """Bind this subprocess to Any Downloader's AppUserModelID for taskbar icon grouping."""
    if sys.platform != "win32":
        return
    try:
        aumid, _ = _get_effective_aumid()
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
    except Exception:
        pass


def _set_hwnd_taskbar_properties(hwnd: int, icon_ico: str, display_name: str = "Any Downloader") -> None:
    """Apply AUMID and icon properties to the browser HWND so Windows Taskbar uses Any Downloader's icon."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        from ctypes import wintypes

        class _GUID(ctypes.Structure):
            _fields_ = [
                ("Data1", wintypes.DWORD),
                ("Data2", wintypes.WORD),
                ("Data3", wintypes.WORD),
                ("Data4", wintypes.BYTE * 8),
            ]

        class _PROPERTYKEY(ctypes.Structure):
            _fields_ = [("fmtid", _GUID), ("pid", wintypes.DWORD)]

        class _PROPVARIANT(ctypes.Structure):
            _fields_ = [
                ("vt", ctypes.c_ushort),
                ("wReserved1", wintypes.WORD),
                ("wReserved2", wintypes.WORD),
                ("wReserved3", wintypes.WORD),
                ("pwszVal", wintypes.LPWSTR),
                ("padding", wintypes.DWORD * 2),
            ]

        class _IPropertyStoreVtbl(ctypes.Structure):
            pass

        class _IPropertyStore(ctypes.Structure):
            _fields_ = [("lpVtbl", ctypes.POINTER(_IPropertyStoreVtbl))]

        _STDMETHOD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
        _SETVALUEMETHOD = ctypes.WINFUNCTYPE(
            ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PROPERTYKEY), ctypes.c_void_p
        )
        _IPropertyStoreVtbl._fields_ = [
            ("QueryInterface", _STDMETHOD),
            ("AddRef", _STDMETHOD),
            ("Release", _STDMETHOD),
            ("GetCount", _STDMETHOD),
            ("GetAt", _STDMETHOD),
            ("GetValue", _STDMETHOD),
            ("SetValue", _SETVALUEMETHOD),
            ("Commit", _STDMETHOD),
        ]

        iid_ps = _GUID(0x886d8eeb, 0x8cf2, 0x4446, (wintypes.BYTE * 8)(0x8d, 0x02, 0xcd, 0xba, 0x1d, 0xbd, 0xcf, 0x99))
        fmtid = _GUID(0x9f4c2855, 0x9f79, 0x4b39, (wintypes.BYTE * 8)(0xa8, 0xd0, 0xe1, 0xd4, 0x2d, 0xe1, 0xd5, 0xf3))
        pkey_id = _PROPERTYKEY(fmtid, 5)
        pkey_name = _PROPERTYKEY(fmtid, 4)
        pkey_icon = _PROPERTYKEY(fmtid, 3)

        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        shlwapi = ctypes.windll.shlwapi
        shell32.SHGetPropertyStoreForWindow.argtypes = [
            wintypes.HWND, ctypes.POINTER(_GUID), ctypes.POINTER(ctypes.POINTER(_IPropertyStore))
        ]
        shell32.SHGetPropertyStoreForWindow.restype = ctypes.c_long

        pps = ctypes.POINTER(_IPropertyStore)()
        if shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(iid_ps), ctypes.byref(pps)) != 0 or not pps:
            return

        vtbl = pps.contents.lpVtbl.contents
        aumid, is_msix = _get_effective_aumid()

        def _set_str_prop(pkey, val):
            pv = _PROPVARIANT()
            p_str = wintypes.LPWSTR()
            if shlwapi.SHStrDupW(str(val), ctypes.byref(p_str)) == 0:
                pv.vt = 31
                pv.pwszVal = p_str
                vtbl.SetValue(pps, ctypes.byref(pkey), ctypes.byref(pv))
                ole32.PropVariantClear(ctypes.byref(pv))

        try:
            _set_str_prop(pkey_id, aumid)
            if not is_msix:
                _set_str_prop(pkey_name, display_name)
                if icon_ico and os.path.isfile(icon_ico):
                    _set_str_prop(pkey_icon, f"{os.path.abspath(icon_ico)},0")
            vtbl.Commit(pps)
            shell32.SHChangeNotify(0x08000000, 0, None, None)
        finally:
            vtbl.Release(pps)
    except Exception:
        pass


def _apply_win32_window_branding(hwnd: int, icon_ico: str, dark: bool = True) -> None:
    """Apply Any Downloader's Win32 titlebar dark/light theme and native icons to an HWND."""
    if sys.platform != "win32" or not hwnd:
        return
    try:
        from ctypes import wintypes

        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi

        # 1. DWM dark mode + titlebar caption color matching AppTheme
        dark_val = ctypes.c_int(1 if dark else 0)
        dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(dark_val), ctypes.sizeof(dark_val))
        dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(dark_val), ctypes.sizeof(dark_val))

        bg_colorref = 0x002A170F if dark else 0x00F9F5F1  # BGR for #0f172a / #f1f5f9
        txt_colorref = 0x00FCF8F8 if dark else 0x002A170F  # BGR for #f8fafc / #0f172a
        c_bg = ctypes.c_uint32(bg_colorref)
        c_txt = ctypes.c_uint32(txt_colorref)
        dwmapi.DwmSetWindowAttribute(hwnd, 35, ctypes.byref(c_bg), ctypes.sizeof(c_bg))
        dwmapi.DwmSetWindowAttribute(hwnd, 36, ctypes.byref(c_txt), ctypes.sizeof(c_txt))
        user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, 0x0002 | 0x0001 | 0x0004 | 0x0020)

        # 2. Native Win32 titlebar & taskbar icons
        if icon_ico and os.path.isfile(icon_ico):
            abs_icon = os.path.abspath(icon_ico)
            user32.LoadImageW.argtypes = [
                wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                ctypes.c_int, ctypes.c_int, wintypes.UINT,
            ]
            user32.LoadImageW.restype = wintypes.HANDLE
            user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

            SetClassLongPtrW = getattr(user32, "SetClassLongPtrW", getattr(user32, "SetClassLongW", None))
            if SetClassLongPtrW:
                SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                SetClassLongPtrW.restype = ctypes.c_void_p

            cx_sm = user32.GetSystemMetrics(49) or 16
            cy_sm = user32.GetSystemMetrics(50) or 16
            cx_lg = user32.GetSystemMetrics(11) or 32
            cy_lg = user32.GetSystemMetrics(12) or 32

            h_sm = user32.LoadImageW(None, abs_icon, 1, cx_sm, cy_sm, 0x0010)
            if h_sm:
                user32.SendMessageW(hwnd, 0x0080, 0, h_sm)
                if SetClassLongPtrW:
                    SetClassLongPtrW(hwnd, -34, h_sm)

            h_bg = user32.LoadImageW(None, abs_icon, 1, cx_lg, cy_lg, 0x0010)
            if h_bg:
                user32.SendMessageW(hwnd, 0x0080, 1, h_bg)
                if SetClassLongPtrW:
                    SetClassLongPtrW(hwnd, -14, h_bg)

        # 3. Taskbar AUMID & relaunch icon property store
        _set_hwnd_taskbar_properties(hwnd, icon_ico)
    except Exception:
        pass


def _normalize_cookie_domain(domain: str, url: str) -> str:
    """Resolve an empty cookie domain from the target login URL."""
    if domain:
        return domain
    lower_url = url.lower()
    if "instagram" in lower_url:
        return ".instagram.com"
    if "facebook" in lower_url:
        return ".facebook.com"
    if "x.com" in lower_url or "twitter.com" in lower_url:
        return ".x.com"
    if "youtube.com" in lower_url:
        return ".youtube.com"
    if "spotify.com" in lower_url:
        return ".spotify.com"
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.split(":")[0].replace("www.", "")
    return f".{host}" if host else ".localhost"


def _site_root_domains(url: str) -> set:
    """Return root domains associated with a login URL (including SSO domains)."""
    lower_url = url.lower()
    if "spotify.com" in lower_url:
        return {"spotify.com"}
    if "youtube.com" in lower_url:
        return {"youtube.com", "google.com"}
    if "instagram" in lower_url:
        return {"instagram.com", "facebook.com"}
    if "facebook" in lower_url:
        return {"facebook.com"}
    if "x.com" in lower_url or "twitter.com" in lower_url:
        return {"x.com", "twitter.com"}
    parsed = urllib.parse.urlparse(url)
    host = parsed.netloc.split(":")[0].lower().lstrip("www.")
    parts = host.split(".")
    if len(parts) >= 2:
        return {".".join(parts[-2:])}
    return {host} if host else set()


def _merge_netscape_cookies(url: str, output_file: str, cookie_rows: list) -> None:
    """Merge extracted Netscape cookie rows into output_file, replacing stale domains."""
    captured_domains = set(_site_root_domains(url))
    lines = []
    for row in cookie_rows:
        domain, include_subdomains, path, secure, expires, name, value = row
        captured_domains.add(domain.lstrip(".").lower())
        lines.append(f"{domain}\t{include_subdomains}\t{path}\t{secure}\t{expires}\t{name}\t{value}\n")

    existing_lines = []
    if os.path.exists(output_file):
        with open(output_file, "r", encoding="utf-8", errors="ignore") as f:
            existing_lines = f.readlines()

    new_existing = []
    for line in existing_lines:
        if line.startswith("#") or not line.strip():
            new_existing.append(line)
            continue
        parts = line.strip().split("\t")
        if len(parts) >= 7 and captured_domains:
            line_domain = parts[0].lstrip(".").lower()
            if any(d in line_domain or line_domain in d for d in captured_domains):
                continue
        new_existing.append(line)

    os.makedirs(os.path.dirname(os.path.abspath(output_file)), exist_ok=True)
    with open(output_file, "w", encoding="utf-8") as f:
        if not any(l.startswith("# Netscape") for l in new_existing):
            f.write("# Netscape HTTP Cookie File\n")
        for line in new_existing:
            f.write(line)
        for line in lines:
            f.write(line)


def _run_with_pywebview(url: str, output_file: str) -> None:
    import webview

    _set_win32_aumid()
    theme = _load_ui_theme()
    platform_name = _platform_display_name(url)
    window_title = f"Any Downloader — Sign in to {platform_name}"
    icon_ico = _resolve_asset_path("icon.ico")

    def on_shown():
        if sys.platform == "win32":
            try:
                hwnd = ctypes.windll.user32.FindWindowW(None, window_title)
                _apply_win32_window_branding(hwnd, icon_ico, dark=theme["dark"])
            except Exception:
                pass
        parent_pid = _get_parent_pid()
        if parent_pid:
            def _watch_parent():
                while _is_parent_alive(parent_pid):
                    time.sleep(0.5)
                try:
                    window.destroy()
                except Exception:
                    pass
            threading.Thread(target=_watch_parent, daemon=True).start()

    def on_closed():
        cookies = window.get_cookies()
        rows = []
        for c in cookies:
            for key, morsel in c.items():
                domain = _normalize_cookie_domain(morsel["domain"] or "", url)
                include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
                path = morsel["path"] or "/"
                secure = "TRUE" if morsel["secure"] else "FALSE"
                expires = "2147483647"
                rows.append((domain, include_subdomains, path, secure, expires, key, morsel.value))
        _merge_netscape_cookies(url, output_file, rows)

    window = webview.create_window(window_title, url, width=960, height=700)
    window.events.shown += on_shown
    window.events.closed += on_closed
    webview.start(private_mode=False)


def _run_with_qtwebengine(url: str, output_file: str) -> None:
    from PySide6.QtCore import QSize, Qt, QTimer, QUrl
    from PySide6.QtGui import QColor, QIcon, QPainter, QPen, QPixmap
    from PySide6.QtWebEngineCore import QWebEnginePage, QWebEngineProfile
    from PySide6.QtWebEngineWidgets import QWebEngineView
    from PySide6.QtWidgets import (
        QApplication,
        QHBoxLayout,
        QLabel,
        QMainWindow,
        QPushButton,
        QVBoxLayout,
        QWidget,
    )

    _set_win32_aumid()
    theme = _load_ui_theme()
    platform_name = _platform_display_name(url)
    icon_ico = _resolve_asset_path("icon.ico")
    icon_png = _resolve_asset_path("icon.png")

    app = QApplication.instance() or QApplication(sys.argv)
    app.setApplicationName("Any Downloader")
    app.setApplicationDisplayName("Any Downloader")

    app_icon = QIcon(icon_ico or icon_png) if (icon_ico or icon_png) else QIcon()
    if not app_icon.isNull():
        app.setWindowIcon(app_icon)

    profile_dir = os.path.join(os.path.dirname(os.path.abspath(output_file)), "browser_profile")
    os.makedirs(profile_dir, exist_ok=True)

    profile = QWebEngineProfile("AnyDownloaderLogin", app)
    profile.setPersistentStoragePath(profile_dir)
    profile.setPersistentCookiesPolicy(QWebEngineProfile.PersistentCookiesPolicy.AllowPersistentCookies)

    collected = {}

    def on_cookie_added(cookie):
        raw_domain = cookie.domain() or ""
        domain = _normalize_cookie_domain(raw_domain, url)
        name = bytes(cookie.name()).decode("utf-8", errors="ignore")
        value = bytes(cookie.value()).decode("utf-8", errors="ignore")
        path = cookie.path() or "/"
        include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
        secure = "TRUE" if cookie.isSecure() else "FALSE"
        now_sec = int(time.time())
        exp_dt = cookie.expirationDate()
        if exp_dt.isValid():
            exp_sec = int(exp_dt.toSecsSinceEpoch())
            # Avoid local PC clock skew causing valid server cookies to look expired
            expires = str(exp_sec if exp_sec > now_sec else 2147483647)
        else:
            expires = "2147483647"
        if name:
            collected[(domain.lower(), path, name)] = (
                domain,
                include_subdomains,
                path,
                secure,
                expires,
                name,
                value,
            )

    def on_cookie_removed(cookie):
        domain = _normalize_cookie_domain(cookie.domain() or "", url).lower()
        name = bytes(cookie.name()).decode("utf-8", errors="ignore")
        path = cookie.path() or "/"
        collected.pop((domain, path, name), None)

    cookie_store = profile.cookieStore()
    cookie_store.cookieAdded.connect(on_cookie_added)
    cookie_store.cookieRemoved.connect(on_cookie_removed)

    class _LoginWindow(QMainWindow):
        def closeEvent(self, event):
            site_roots = _site_root_domains(url)
            rows = []
            for row in collected.values():
                d_clean = row[0].lstrip(".").lower()
                if not site_roots or any(root in d_clean or d_clean in root for root in site_roots):
                    rows.append(row)
            if rows:
                _merge_netscape_cookies(url, output_file, rows)
            super().closeEvent(event)

    window = _LoginWindow()
    window.setWindowTitle(f"Any Downloader — Sign in to {platform_name}")
    if not app_icon.isNull():
        window.setWindowIcon(app_icon)
    window.resize(960, 700)

    def _flush_and_close():
        cookie_store.loadAllCookies()
        QTimer.singleShot(150, window.close)

    container = QWidget()
    container.setStyleSheet(f"background-color: {theme['bg']};")
    layout = QVBoxLayout(container)
    layout.setContentsMargins(0, 0, 0, 0)
    layout.setSpacing(0)

    banner = QWidget()
    banner.setStyleSheet(
        f"background-color: {theme['surface']}; border-bottom: 1px solid {theme['border']};"
    )
    banner_layout = QHBoxLayout(banner)
    banner_layout.setContentsMargins(14, 10, 14, 10)
    banner_layout.setSpacing(10)

    if icon_png:
        logo_lbl = QLabel()
        pix = QPixmap(icon_png).scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
        logo_lbl.setPixmap(pix)
        logo_lbl.setStyleSheet("border: none;")
        banner_layout.addWidget(logo_lbl)

    title_col = QVBoxLayout()
    title_col.setContentsMargins(0, 0, 0, 0)
    title_col.setSpacing(1)
    brand_lbl = QLabel(f"Any Downloader  •  Sign in to {platform_name}")
    brand_lbl.setStyleSheet(
        f"color: {theme['text']}; font-size: 13px; font-weight: 700; border: none;"
    )
    hint_lbl = QLabel("Complete your sign-in below, then click 'Done & Save' or close this window.")
    hint_lbl.setStyleSheet(
        f"color: {theme['text_secondary']}; font-size: 11px; border: none;"
    )
    title_col.addWidget(brand_lbl)
    title_col.addWidget(hint_lbl)
    banner_layout.addLayout(title_col, 1)

    def _make_nav_icon(kind: str) -> QIcon:
        icon = QIcon()
        for mode, hex_col in (
            (QIcon.Mode.Normal, theme["text"]),
            (QIcon.Mode.Disabled, theme["border"]),
        ):
            pix = QPixmap(32, 32)
            pix.setDevicePixelRatio(2.0)
            pix.fill(Qt.GlobalColor.transparent)
            painter = QPainter(pix)
            painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)
            pen = QPen(QColor(hex_col), 1.8)
            pen.setCapStyle(Qt.PenCapStyle.RoundCap)
            pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
            painter.setPen(pen)
            if kind == "back":
                painter.drawLine(12, 8, 4, 8)
                painter.drawLine(8, 4, 4, 8)
                painter.drawLine(4, 8, 8, 12)
            elif kind == "reload":
                painter.drawArc(3, 3, 10, 10, 45 * 16, 275 * 16)
                painter.drawLine(12, 3, 12, 6)
                painter.drawLine(12, 6, 9, 6)
            painter.end()
            icon.addPixmap(pix, mode)
        return icon

    nav_btn_style = (
        f"QPushButton {{ background-color: {theme['bg']}; "
        f"border: 1px solid {theme['border']}; border-radius: 8px; padding: 0px; }}"
        f"QPushButton:hover:!disabled {{ background-color: {theme['surface']}; border-color: {theme['primary']}; }}"
        f"QPushButton:pressed:!disabled {{ background-color: {theme['border']}; }}"
        f"QPushButton:disabled {{ background-color: {theme['surface']}; border-color: {theme['border']}; }}"
    )

    view = QWebEngineView()
    page = QWebEnginePage(profile, view)
    view.setPage(page)

    back_btn = QPushButton()
    back_btn.setIcon(_make_nav_icon("back"))
    back_btn.setIconSize(QSize(16, 16))
    back_btn.setFixedSize(34, 34)
    back_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    back_btn.setToolTip("Back")
    back_btn.setStyleSheet(nav_btn_style)
    back_btn.setEnabled(False)
    back_btn.clicked.connect(view.back)

    reload_btn = QPushButton()
    reload_btn.setIcon(_make_nav_icon("reload"))
    reload_btn.setIconSize(QSize(16, 16))
    reload_btn.setFixedSize(34, 34)
    reload_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    reload_btn.setToolTip("Reload / Retry")
    reload_btn.setStyleSheet(nav_btn_style)
    reload_btn.clicked.connect(view.reload)

    def _sync_nav_state(*_args):
        back_btn.setEnabled(view.history().canGoBack())

    view.urlChanged.connect(_sync_nav_state)
    view.loadFinished.connect(lambda _ok: (cookie_store.loadAllCookies(), _sync_nav_state()))

    done_btn = QPushButton("Done && Save")
    done_btn.setFixedHeight(34)
    done_btn.setCursor(Qt.CursorShape.PointingHandCursor)
    done_btn.setStyleSheet(
        f"QPushButton {{ background-color: {theme['primary']}; color: #ffffff; "
        f"border: none; border-radius: 8px; padding: 0px 16px; font-size: 12px; font-weight: 700; }}"
        f"QPushButton:hover {{ background-color: {theme['primary_hover']}; }}"
    )
    done_btn.clicked.connect(_flush_and_close)

    banner_layout.addWidget(back_btn)
    banner_layout.addWidget(reload_btn)
    banner_layout.addWidget(done_btn)

    view.setUrl(QUrl(url))

    layout.addWidget(banner)
    layout.addWidget(view, 1)
    window.setCentralWidget(container)

    def _read_db_cookie_rows(db_path: str) -> dict:
        db_rows = {}
        if not os.path.exists(db_path):
            return db_rows
        site_roots = _site_root_domains(url)
        now_sec = int(time.time())
        try:
            conn = sqlite3.connect(db_path, timeout=2)
            try:
                cur = conn.cursor()
                cur.execute(
                    "SELECT host_key, path, is_secure, expires_utc, name, value FROM cookies"
                )
                for host_key, c_path, is_secure, expires_utc, c_name, c_val in cur.fetchall():
                    if not c_name or not (c_val or "").strip():
                        continue
                    domain = _normalize_cookie_domain(host_key or "", url)
                    d_clean = domain.lstrip(".").lower()
                    if site_roots and not any(root in d_clean or d_clean in root for root in site_roots):
                        continue
                    include_subdomains = "TRUE" if domain.startswith(".") else "FALSE"
                    secure = "TRUE" if is_secure else "FALSE"
                    if expires_utc:
                        unix_exp = int(expires_utc / 1_000_000 - 11644473600)
                        expires = str(unix_exp if unix_exp > now_sec else 2147483647)
                    else:
                        expires = "2147483647"
                    path_str = c_path or "/"
                    db_rows[(domain.lower(), path_str, c_name)] = (
                        domain,
                        include_subdomains,
                        path_str,
                        secure,
                        expires,
                        c_name,
                        c_val,
                    )
            finally:
                conn.close()
        except Exception:
            pass
        return db_rows

    window.show()
    try:
        _apply_win32_window_branding(int(window.winId()), icon_ico, dark=theme["dark"])
    except Exception:
        pass
    window.raise_()
    window.activateWindow()

    parent_pid = _get_parent_pid()
    parent_timer = None
    if parent_pid:
        parent_timer = QTimer(window)
        parent_timer.setInterval(500)
        parent_timer.timeout.connect(lambda: window.close() if not _is_parent_alive(parent_pid) else None)
        parent_timer.start()

    # Load existing persistent cookies once Chromium NetworkContext is initialized
    QTimer.singleShot(400, cookie_store.loadAllCookies)
    app.exec()

    # Release QtWebEngine objects so Chromium flushes Cookies DB, then export any persisted + session cookies
    try:
        view.setPage(None)
        page.deleteLater()
        view.deleteLater()
        del page, view, profile
        app.processEvents()
    except Exception:
        pass

    merged_rows = _read_db_cookie_rows(os.path.join(profile_dir, "Cookies"))
    site_roots = _site_root_domains(url)
    for k, row in collected.items():
        d_clean = row[0].lstrip(".").lower()
        if not site_roots or any(root in d_clean or d_clean in root for root in site_roots):
            merged_rows[k] = row
    if merged_rows:
        _merge_netscape_cookies(url, output_file, list(merged_rows.values()))


def run_browser(url: str, output_file: str) -> None:
    """Open an embedded browser window to sign in and export cookies in Netscape format."""
    try:
        import webview  # noqa: F401
        _run_with_pywebview(url, output_file)
        return
    except ImportError:
        pass

    try:
        from PySide6 import QtWebEngineWidgets  # noqa: F401
        _run_with_qtwebengine(url, output_file)
        return
    except ImportError:
        pass

    print(
        "No embedded browser engine available. Install 'pywebview' or 'PySide6' to use browser login.",
        file=sys.stderr,
    )
    sys.exit(1)


if __name__ == "__main__":
    if len(sys.argv) > 2:
        run_browser(sys.argv[1], sys.argv[2])
