import flet as ft
from src.ui.theme import AppTheme
from src.backend.downloader import DownloaderBackend
from src.backend.settings import SettingsManager
from src.backend.history import HistoryManager
from src.backend.search_history import SearchHistoryManager
from src.ui.settings_view import SettingsView
from src.ui.download_card import DownloadCard
from src.ui.fetch_dialog import FetchDialog
from src.backend.bug_report import set_clipboard_text

class MainView(ft.Container):
    def __init__(self, page: ft.Page):
        super().__init__()
        self._page = page
        self.expand = True
        self.bgcolor = AppTheme.BACKGROUND
        if AppTheme.BG_IMAGE:
            self.image = ft.DecorationImage(
                src=AppTheme.BG_IMAGE,
                fit=ft.BoxFit.COVER,
                opacity=AppTheme.BG_OPACITY
            )
        self.padding = 0  # Changed to 0 so sidebar touches edge
        
        self.backend = DownloaderBackend(run_thread=self._page.run_thread)
        self.settings = SettingsManager()
        self.history_manager = HistoryManager()
        self.search_history_manager = SearchHistoryManager()
        
        self._history_dirty = True
        self._last_history_filter = None
        self._filesize_cache = {}
        self._history_page_limit = 24
        self._downloads_page_limit = 30
        self._downloads_dirty = True
        
        self.all_downloads = []
        self.downloads_list_container = ft.Container(expand=True)
        self.current_mode = "search"
        self.setup_ui()
        self.load_history()

    def load_history(self):
        items = self.history_manager.get_all()
        for item in items:
            state = item.get('download_state', 'active')
            if state == 'active':
                state = 'paused'  # Don't auto-start on load
                
            card = DownloadCard(
                page=self._page,
                info=item.get('info', {}),
                backend=self.backend,
                format_id=item.get('format_id'),
                is_audio=item.get('is_audio', False),
                output_path=item.get('output_path'),
                settings=self.settings,
                video_ext=item.get('video_ext'),
                audio_codec=item.get('audio_codec'),
                audio_quality=item.get('audio_quality'),
                embed_thumbnail=item.get('embed_thumbnail'),
                embed_subtitles=item.get('embed_subtitles'),
                subtitle_lang=item.get('subtitle_lang'),
                custom_filename=item.get('custom_filename'),
                is_image=item.get('is_image', False),
                image_ext=item.get('image_ext'),
                on_state_change=self.on_card_state_change,
                restored_task_id=item.get('task_id'),
                restored_state=state,
                final_filepath=item.get('final_filepath'),
                on_redownload=self.open_fetch_dialog,
                restored_log_text=item.get('log_text', ""),
                source_mode=item.get('source_mode', 'audio' if item.get('is_audio') else 'video'),
                restored_playlist_id=item.get('playlist_id'),
                restored_playlist_title=item.get('playlist_title'),
                restored_playlist_url=item.get('playlist_url')
            )
            self.all_downloads.append(card)
        self._downloads_dirty = True
        self._history_dirty = True

    def setup_ui(self):
        # Navigation Sidebar
        self.nav_rail = ft.NavigationRail(
            selected_index=0,
            label_type=ft.NavigationRailLabelType.ALL,
            min_width=110,
            bgcolor=AppTheme.SURFACE,
            group_alignment=-0.85,
            leading=ft.Column([
                ft.Container(height=10),
                ft.Icon(ft.Icons.DOWNLOAD_ROUNDED, color=AppTheme.PRIMARY, size=32),
                ft.Text("Any\nDownloader", size=14, weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY, text_align=ft.TextAlign.CENTER),
                ft.Container(height=20),
            ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            destinations=[
                ft.NavigationRailDestination(
                    icon=ft.Icons.EXPLORE_OUTLINED, 
                    selected_icon=ft.Icons.EXPLORE, 
                    label="Search"
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icons.WATCH_LATER_OUTLINED, 
                    selected_icon=ft.Icons.WATCH_LATER, 
                    label="History"
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icons.DOWNLOAD_OUTLINED, 
                    selected_icon=ft.Icons.DOWNLOAD, 
                    label="Downloads"
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icons.SETTINGS_OUTLINED, 
                    selected_icon=ft.Icons.SETTINGS, 
                    label="Settings"
                ),
                ft.NavigationRailDestination(
                    icon=ft.Icons.INFO_OUTLINE, 
                    selected_icon=ft.Icons.INFO, 
                    label="About"
                ),
            ],
            on_change=self.on_nav_change,
        )

        # Header
        self.header_text = ft.Text("Media Downloader", size=28, weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY)
        self.clear_all_btn = ft.TextButton(
            "Clear History",
            icon=ft.Icons.DELETE_SWEEP_ROUNDED,
            style=ft.ButtonStyle(color=AppTheme.ERROR),
            visible=False,
            on_click=self.clear_all_history
        )
        header = ft.Row([
            self.header_text,
            ft.Container(expand=True),
            self.clear_all_btn,
        ], alignment=ft.MainAxisAlignment.START)

        # URL Input
        self.url_input = ft.TextField(
            hint_text="Paste YouTube, Spotify, Instagram, or any link here...",
            expand=True,
            border_color=ft.Colors.TRANSPARENT,
            focused_border_color=AppTheme.PRIMARY,
            color=AppTheme.TEXT_PRIMARY,
            bgcolor=AppTheme.SURFACE,
            border_radius=12,
            prefix_icon=ft.Icons.LINK_ROUNDED,
            text_size=16,
            content_padding=20,
            on_submit=self.fetch_info
        )
        
        self.fetch_btn = ft.FilledButton(
            "Search",
            icon=ft.Icons.SEARCH_ROUNDED,
            style=ft.ButtonStyle(
                color=ft.Colors.WHITE,
                bgcolor=AppTheme.PRIMARY,
                shape=ft.RoundedRectangleBorder(radius=12),
                padding=ft.Padding(left=24, right=24, top=18, bottom=18),
            ),
            on_click=self.fetch_info
        )
        
        self.loading_ring = ft.ProgressRing(color=AppTheme.PRIMARY, width=20, height=20, visible=False)
        self.input_row = ft.Row([self.url_input, self.loading_ring, self.fetch_btn], spacing=15, vertical_alignment=ft.CrossAxisAlignment.CENTER)

        def create_toolbar_btn(btn_text, icon, color, on_click):
            return ft.FilledButton(
                btn_text,
                icon=icon,
                on_click=on_click,
                style=ft.ButtonStyle(
                    color={ft.ControlState.DEFAULT: color, ft.ControlState.HOVERED: ft.Colors.WHITE},
                    bgcolor={ft.ControlState.DEFAULT: ft.Colors.TRANSPARENT, ft.ControlState.HOVERED: color},
                    shape=ft.RoundedRectangleBorder(radius=8),
                    elevation=0,
                    padding=ft.padding.Padding(left=16, right=16, top=15, bottom=15),
                )
            )

        self.pause_all_btn = create_toolbar_btn("Pause", ft.Icons.PAUSE_CIRCLE_OUTLINED, AppTheme.ACCENT, self.pause_all_downloads)
        self.resume_all_btn = create_toolbar_btn("Resume", ft.Icons.PLAY_CIRCLE_OUTLINED, AppTheme.SUCCESS, self.resume_all_downloads)
        self.stop_all_btn = create_toolbar_btn("Stop", ft.Icons.STOP_CIRCLE_OUTLINED, AppTheme.ERROR, self.stop_all_downloads)
        self.open_folder_btn = create_toolbar_btn("Folder", ft.Icons.FOLDER_OPEN_ROUNDED, AppTheme.TEXT_SECONDARY, self.open_global_download_folder)
        
        self.filter_dropdown = ft.Dropdown(
            options=[
                ft.dropdown.Option("All"),
                ft.dropdown.Option("Active"),
                ft.dropdown.Option("Paused"),
                ft.dropdown.Option("Queued"),
                ft.dropdown.Option("Completed"),
                ft.dropdown.Option("Stopped"),
                ft.dropdown.Option("Error"),
            ],
            value="All",
            width=150,
            text_size=14,
            border_color=AppTheme.SURFACE_VARIANT,
            bgcolor=AppTheme.SURFACE,
            color=AppTheme.TEXT_PRIMARY,
            on_select=self.on_filter_change,
            border_radius=12,
            menu_style=AppTheme.get_dropdown_menu_style(),
            content_padding=ft.padding.Padding(left=15, right=15, top=5, bottom=5),
        )
        
        self.history_toolbar = ft.Container(
            content=ft.Row([
                self.filter_dropdown,
                ft.Container(expand=True),
                self.pause_all_btn,
                self.resume_all_btn,
                self.stop_all_btn,
                self.open_folder_btn
            ], spacing=10),
            padding=10,
            bgcolor=ft.Colors.TRANSPARENT,
            border_radius=10,
            visible=False
        )

        # Main Layout Content Area
        
        # Search View
        search_icon = ft.Icon(ft.Icons.CLOUD_DOWNLOAD_OUTLINED, size=64, color=AppTheme.PRIMARY)
        search_title = ft.Text("Download Anything", size=42, weight=ft.FontWeight.W_900, color=AppTheme.TEXT_PRIMARY, text_align=ft.TextAlign.CENTER)
        search_subtitle = ft.Text("Paste a link below to instantly download video or audio in high quality.", size=16, color=AppTheme.TEXT_SECONDARY, text_align=ft.TextAlign.CENTER)
        
        # Supported platforms chips
        def platform_chip(text, icon, on_click=None):
            return ft.Container(
                content=ft.Row([ft.Icon(icon, size=16, color=AppTheme.TEXT_SECONDARY), ft.Text(text, size=13, color=AppTheme.TEXT_SECONDARY)], spacing=4),
                padding=ft.Padding(left=12, right=12, top=6, bottom=6),
                bgcolor=AppTheme.SURFACE,
                border_radius=20,
                on_click=on_click,
                tooltip="Show all supported sites" if text == "More..." else None,
            )

        def _show_supported_sites(e):
            categories = {
                "Video & Streaming": [
                    ("YouTube", "youtube.com"),
                    ("Twitch", "twitch.tv"),
                    #("Kick", "kick.com"),
                    ("Trovo", "trovo.live"),
                    #("CHZZK", "chzzk.naver.com"),
                    ("Vimeo", "vimeo.com"),
                    ("Dailymotion", "dailymotion.com"),
                    #("Rumble", "rumble.com"),
                ],
                "Music & Audio": [
                    ("Spotify", "spotify.com"),
                    ("Apple Music", "music.apple.com"),
                    ("SoundCloud", "soundcloud.com"),
                    ("YT Music", "music.youtube.com"),
                    ("Tidal", "tidal.com"),
                    ("Deezer", "deezer.com"),
                    ("JioSaavn", "jiosaavn.com"),
                    ("Gaana", "gaana.com"),
                    ("Last.fm", "last.fm"),
                    ("Bandcamp", "bandcamp.com"),
                ],
                "Social Media": [
                    ("Instagram", "instagram.com"),
                    ("Twitter / X", "x.com"),
                    ("Facebook", "facebook.com"),
                    ("TikTok", "tiktok.com"),
                    ("Reddit", "reddit.com"),
                    ("LinkedIn", "linkedin.com"),
                    ("Snapchat", "snapchat.com"),
                    ("Patreon", "patreon.com"),
                    ("Bluesky", "bsky.app"),
                    ("VK", "vk.com"),
                ],
                "Images & Art": [
                    ("Pinterest", "pinterest.com"),
                    ("Tumblr", "tumblr.com"),
                    ("ArtStation", "artstation.com"),
                    ("DeviantArt", "deviantart.com"),
                    ("Behance", "behance.net"),
                    ("Imgur", "imgur.com"),
                    ("Wallpaper Cave", "wallpapercave.com"),
                    ("Danbooru", "danbooru.donmai.us"),
                    ("Wallhaven", "wallhaven.cc"),
                    ("Tenor", "tenor.com"),
                ],
                "Anime & Manga": [
                    ("9Anime", "9anime.org.lv"),
                    ("MangaDex", "mangadex.org"),
                    ("Webtoon", "webtoons.com"),
                    ("Tapas", "tapas.io"),
                    ("MangaFire", "mangafire.to"),
                    ("MangaRead", "mangaread.org"),
                    ("MangaTaro", "mangataro.org"),
                    ("Rawkuma", "rawkuma.net"),
                    ("Dynasty Reader", "dynasty-scans.com"),
                    ("WeebCentral", "weebcentral.com"),
                ],
                "NSFW": [
                    ("Pornhub", "pornhub.com"),
                    ("XVideos", "xvideos.com"),
                    ("XNXX", "xnxx.com"),
                    ("xhamster", "xhamster.com"),
                    ("xozilla", "xozilla.xxx"),
                    ("vikiporn", "vikiporn.com"),
                    #("Aladin", "aladin.com"),
                    #("Porndr", "porndr.com"),
                    #("Xtits", "xtits.xxx"),
                    ("tik.porn", "tik.porn"),
                    ("pornpics", "pornpics.com"),
                    ("HentaiHere", "hentaihere.com"),
                    #("Simply-Hentai", "simply-hentai.com"),
                    ("nHentai", "nhentai.net"),
                ]
            }
            
            custom_icons = {
                "danbooru.donmai.us": "https://c1.tablecdn.com/pa/danbooru-anime-api-api.jpg",
                "wallhaven.cc": "https://encrypted-tbn0.gstatic.com/images?q=tbn:ANd9GcQwQmpQPh-suKAlSxDLT8WED_iFQ_sW7roGZ9oBhgoWL4GpfnZRa_c4jeED&s=10",
                "tumblr.com": "https://avatars.githubusercontent.com/u/366151?s=280&v=4",
            }
            
            list_view = ft.Column(
                expand=True,
                spacing=20,
                scroll=ft.ScrollMode.AUTO,
            )
            
            for cat_name, sites in categories.items():
                grid = ft.GridView(
                    runs_count=4,
                    max_extent=120,
                    child_aspect_ratio=1.0,
                    spacing=10,
                    run_spacing=10,
                )
                for site, domain in sites:
                    img_src = custom_icons.get(domain, f"https://www.google.com/s2/favicons?domain={domain}&sz=128")
                    grid.controls.append(
                        ft.Container(
                            content=ft.Column([
                                ft.Image(src=img_src, width=36, height=36, border_radius=8),
                                ft.Text(site, weight=ft.FontWeight.W_600, size=12, color=AppTheme.TEXT_PRIMARY, text_align=ft.TextAlign.CENTER)
                            ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
                            bgcolor=AppTheme.SURFACE_VARIANT,
                            border_radius=10,
                            padding=8
                        )
                    )
                
                list_view.controls.append(
                    ft.Container(
                        content=ft.Column([
                            ft.Text(cat_name, size=16, weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                            grid
                        ], spacing=10),
                        padding=ft.Padding(left=0, top=0, right=15, bottom=0)
                    )
                )
            
            def close_dlg(e):
                dlg.open = False
                self._page.update()
                
            dlg = ft.AlertDialog(
                title=ft.Row([ft.Icon(ft.Icons.PUBLIC_ROUNDED, color=AppTheme.PRIMARY), ft.Text("Supported Sites", weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY)]),
                content=ft.Container(
                    content=ft.Column([
                        ft.Text("Any Downloader natively supports fetching from 1000+ websites. Here are some popular ones:", color=AppTheme.TEXT_SECONDARY),
                        ft.Container(content=list_view, height=400, width=550),
                    ], tight=True, spacing=15),
                    width=550,
                ),
                bgcolor=AppTheme.SURFACE,
                shape=ft.RoundedRectangleBorder(radius=10),
                actions=[
                    ft.TextButton(
                        "View all 1000+ supported sites", 
                        icon=ft.Icons.OPEN_IN_NEW_ROUNDED,
                        url="https://github.com/sayandey021/AnyDownloader/blob/main/docs/SUPPORTED_SITES.md"
                    ),
                    ft.TextButton("Close", on_click=close_dlg)
                ],
                actions_alignment=ft.MainAxisAlignment.SPACE_BETWEEN,
            )
            self._page.overlay.append(dlg)
            dlg.open = True
            self._page.update()
            
        platforms_row = ft.Row([
            platform_chip("YouTube", ft.Icons.SMART_DISPLAY_ROUNDED),
            platform_chip("Spotify", ft.Icons.AUDIOTRACK_OUTLINED),
            platform_chip("Instagram", ft.Icons.CAMERA_ALT_OUTLINED),
            platform_chip("Twitter", ft.Icons.CHAT_BUBBLE_OUTLINE),
            platform_chip("More...", ft.Icons.MORE_HORIZ, on_click=_show_supported_sites),
        ], alignment=ft.MainAxisAlignment.CENTER, spacing=10)
        
        # Create a container around the input row to constrain its width
        search_box_container = ft.Container(
            content=self.input_row,
            width=700,
            padding=ft.Padding(left=0, right=0, top=10, bottom=10)
        )
        
        self.search_view = ft.Column([
            ft.Container(expand=True),  # Spacer
            ft.Column([
                search_icon,
                ft.Container(height=10),
                search_title,
                search_subtitle,
                ft.Container(height=30),
                search_box_container,
                ft.Container(height=20),
                platforms_row
            ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Container(expand=True)   # Spacer
        ], expand=True)

        # History View (2-Column Card Grid)
        self.history_title_text = ft.Text("History", size=26, weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY)
        self.history_filter_segment = ft.SegmentedButton(
            selected=["all"],
            on_change=self.on_history_filter_change,
            segments=[
                ft.Segment(value="all", label=ft.Text("All")),
                ft.Segment(value="downloads", label=ft.Text("Downloads")),
                ft.Segment(value="searches", label=ft.Text("Searches")),
            ],
            show_selected_icon=False,
        )
        self.clear_search_history_btn = ft.TextButton(
            "Clear History",
            icon=ft.Icons.DELETE_SWEEP_ROUNDED,
            style=ft.ButtonStyle(color=AppTheme.ERROR),
            on_click=self.clear_all_search_history
        )
        self.search_history_grid = ft.ResponsiveRow(spacing=12, run_spacing=12)
        self.search_history_list = self.search_history_grid  # compatibility alias
        self.search_history_scroll = ft.Column(
            [
                ft.Container(
                    content=self.search_history_grid,
                    padding=ft.Padding(left=0, top=4, right=16, bottom=20),
                )
            ],
            expand=True,
            scroll=ft.ScrollMode.AUTO,
        )
        self.search_history_view = ft.Column([
            ft.Row([
                self.history_title_text,
                ft.Container(expand=True),
                self.history_filter_segment,
                self.clear_search_history_btn
            ], alignment=ft.MainAxisAlignment.START, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ft.Divider(height=20, color=AppTheme.SURFACE_VARIANT),
            self.search_history_scroll
        ], expand=True)

        # Downloads View
        self.history_view = ft.Column([
            header,
            self.history_toolbar,
            ft.Divider(height=20, color=AppTheme.SURFACE_VARIANT),
            self.downloads_list_container
        ], expand=True)

        self.main_area = ft.Container(
            content=self.search_view,
            expand=True,
            padding=30
        )

        # Combine sidebar and main area
        self.content = ft.Row([
            self.nav_rail,
            ft.VerticalDivider(width=1, color=AppTheme.SURFACE_VARIANT),
            self.main_area
        ], expand=True, spacing=0)

        self.snack_bar = ft.SnackBar(
            content=ft.Text("", color=AppTheme.TEXT_PRIMARY),
            bgcolor=AppTheme.PRIMARY,
            duration=3000
        )
        self._page.overlay.append(self.snack_bar)

        self.fetch_cancel_btn = ft.TextButton("Cancel", on_click=self.cancel_fetch, style=ft.ButtonStyle(color=AppTheme.TEXT_SECONDARY))
        self.fetching_dialog = ft.AlertDialog(
            modal=True,
            title=ft.Text("Fetching Metadata", color=AppTheme.TEXT_PRIMARY, size=18, weight=ft.FontWeight.BOLD),
            content=ft.Row([
                ft.ProgressRing(width=20, height=20, color=AppTheme.PRIMARY),
                ft.Text(" Please wait...", color=AppTheme.TEXT_SECONDARY)
            ], spacing=20),
            actions=[self.fetch_cancel_btn],
            actions_alignment=ft.MainAxisAlignment.END,
            bgcolor=AppTheme.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=10)
        )

    def cancel_fetch(self, e):
        self._cancel_fetch = True
        self.set_loading(False)
        self._page.update()
        self.show_snack("Fetching cancelled.", ft.Colors.ORANGE)

    def clear_all_history(self, e):
        def on_confirm(e):
            dlg.open = False
            self._page.update()
            
            for card in list(self.all_downloads):
                if card.download_state not in ("active", "paused", "queued"):
                    card.is_deleted = True
                    if card.task_id:
                        self.history_manager.remove(card.task_id)
            self.refresh_downloads_list()
            self.show_snack("History cleared", AppTheme.SUCCESS)
            
        def on_cancel(e):
            dlg.open = False
            self._page.update()

        dlg = ft.AlertDialog(
            title=ft.Text("Clear History", color=AppTheme.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
            content=ft.Text("Are you sure you want to clear all history? Active, paused, and queued downloads will not be affected.", color=AppTheme.TEXT_SECONDARY),
            bgcolor=AppTheme.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=10),
            actions=[
                ft.TextButton("Cancel", on_click=on_cancel, style=ft.ButtonStyle(color=AppTheme.TEXT_SECONDARY)),
                ft.TextButton("Clear", style=ft.ButtonStyle(color=AppTheme.ERROR), on_click=on_confirm),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dlg)
        dlg.open = True
        self._page.update()

    def on_history_filter_change(self, e):
        self._history_page_limit = 24
        self.refresh_search_history(force=True)

    def _format_file_size(self, size_bytes):
        if not size_bytes or size_bytes <= 0:
            return ""
        for unit in ['B', 'KB', 'MB', 'GB']:
            if size_bytes < 1024.0:
                return f"{size_bytes:.2f} {unit}"
            size_bytes /= 1024.0
        return f"{size_bytes:.2f} TB"

    def _format_time_ago(self, ts):
        if not ts or ts <= 0:
            return "Recent"
        import time
        diff = time.time() - ts
        if diff < 60:
            return "Just now"
        if diff < 3600:
            return f"{int(diff // 60)}m ago"
        if diff < 86400:
            return f"{int(diff // 3600)}h ago"
        if diff < 604800:
            return f"{int(diff // 86400)}d ago"
        import datetime
        return datetime.date.fromtimestamp(ts).strftime("%b %d")

    def _get_domain_display(self, url):
        if not url:
            return "Link"
        import re
        m = re.search(r'https?://(?:www\.)?([^/]+)', url)
        if not m:
            return "Web"
        d = m.group(1).lower()
        if 'youtube' in d or 'youtu.be' in d: return "YouTube"
        if 'spotify' in d: return "Spotify"
        if 'instagram' in d: return "Instagram"
        if 'twitter' in d or 'x.com' in d: return "Twitter"
        if 'soundcloud' in d: return "SoundCloud"
        if 'tiktok' in d: return "TikTok"
        if 'reddit' in d: return "Reddit"
        if 'twitch' in d: return "Twitch"
        return d.split('.')[0].capitalize()

    def clear_all_search_history(self, e):
        selected_filter = "all"
        if hasattr(self, 'history_filter_segment') and self.history_filter_segment.selected:
            selected_filter = list(self.history_filter_segment.selected)[0]

        def on_confirm(e):
            dlg.open = False
            self._page.update()
            
            if selected_filter in ("all", "searches"):
                self.search_history_manager.clear_all()
            if selected_filter in ("all", "downloads"):
                for item in list(self.history_manager.get_all()):
                    self.history_manager.remove(item.get('task_id'))
            self.refresh_search_history(force=True)
            self.show_snack("History cleared", AppTheme.SUCCESS)
            
        def on_cancel(e):
            dlg.open = False
            self._page.update()

        label = "all" if selected_filter == "all" else f"{selected_filter}"
        dlg = ft.AlertDialog(
            title=ft.Text("Clear History", color=AppTheme.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
            content=ft.Text(f"Are you sure you want to clear your {label} history?", color=AppTheme.TEXT_SECONDARY),
            bgcolor=AppTheme.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=10),
            actions=[
                ft.TextButton("Cancel", on_click=on_cancel, style=ft.ButtonStyle(color=AppTheme.TEXT_SECONDARY)),
                ft.TextButton("Clear", style=ft.ButtonStyle(color=AppTheme.ERROR), on_click=on_confirm),
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dlg)
        dlg.open = True
        self._page.update()

    def on_nav_change(self, e):
        idx = e.control.selected_index
        if idx == 0:
            self.current_mode = "search"
            self.header_text.value = "Search"
            self.url_input.label = "Media or Playlist URL"
            self.url_input.hint_text = "Paste YouTube, Spotify, Instagram, or other supported URL here"
            self.input_row.visible = True
            self.history_toolbar.visible = False
            self.clear_all_btn.visible = False
            self.main_area.content = self.search_view
        elif idx == 1:
            self.current_mode = "search_history"
            if getattr(self, '_history_dirty', True):
                self.refresh_search_history()
            self.main_area.content = self.search_history_view
        elif idx == 2:
            self.current_mode = "downloads"
            self.header_text.value = "Downloads"
            self.input_row.visible = False
            self.history_toolbar.visible = True
            self.clear_all_btn.visible = True
            self.main_area.content = self.history_view
            if getattr(self, '_downloads_dirty', True):
                self.refresh_downloads_list(force=True)
        elif idx == 3:
            self.current_mode = "settings"
            self.header_text.value = "Settings"
            if not hasattr(self, 'settings_view'):
                self.settings_view = SettingsView(self._page, show_back_button=False, on_theme_changed=self.rebuild_app)
            self.settings_view.sync_from_settings()
            self.main_area.content = self.settings_view
            self.input_row.visible = False
            self.clear_all_btn.visible = False
            self.history_toolbar.visible = False
        elif idx == 4:
            self.current_mode = "about"
            self.header_text.value = "About Any Downloader"
            if not hasattr(self, 'about_view'):
                from src.ui.about_view import AboutView
                self.about_view = AboutView(self._page)
            self.main_area.content = self.about_view
            self.input_row.visible = False
            self.clear_all_btn.visible = False
            self.history_toolbar.visible = False
            
        try:
            self.main_area.update()
            self.nav_rail.update()
        except Exception:
            self.safe_update()

    def rebuild_app(self, show_notification=True):
        title_bar = getattr(self._page, 'custom_title_bar', None)
        if title_bar and hasattr(title_bar, 'update_theme'):
            title_bar.update_theme()

        # Hot-swap the entire MainView on the page to instantly apply the new theme globally
        self._page.controls.clear()
        
        # Create a completely new instance of MainView which will evaluate the newly updated AppTheme colors
        new_view = MainView(self._page)
        
        # Restore the user's position back to the Settings tab visually
        new_view.nav_rail.selected_index = 3
        
        class DummyEvent:
            class DummyControl:
                def __init__(self):
                    self.selected_index = 3
            def __init__(self):
                self.control = self.DummyControl()
                
        new_view.on_nav_change(DummyEvent())
        
        if title_bar:
            self._page.add(ft.Column([title_bar, new_view], spacing=0, expand=True))
        else:
            self._page.add(new_view)

        if show_notification:
            new_view.show_snack("Theme applied!", AppTheme.SUCCESS)

    def safe_update(self):
        try:
            _ = self.page
            self.update()
            self._page.update()
        except RuntimeError:
            pass

    def fetch_info(self, e):
        raw_input = self.url_input.value.strip()
        if not raw_input:
            self.show_snack("Please enter a valid URL", AppTheme.ERROR)
            return

        # Extract URL if the input contains extra text (e.g., from a mobile "Share" button)
        import re
        url_match = re.search(r'(https?://[^\s]+)', raw_input)
        if url_match:
            url = url_match.group(1)
        else:
            url = raw_input

        self._cancel_fetch = False
        self.set_loading(True)
        self.url_input.value = ""
        self.update()
        self._page.update()

        self._page.run_thread(self._fetch_thread, url)

    def _fetch_thread(self, url):
        try:
            info = self.backend.get_video_info(url, getattr(self, 'settings', None))
            
            # If the user clicked Cancel, simply ignore the result
            if getattr(self, '_cancel_fetch', False):
                return

            self.set_loading(False)
            import time
            time.sleep(0.1) # Allow the fetching dialog to close properly
            
            if info:
                if info.get('_spotify_needs_login'):
                    self.show_login_prompt_dialog(
                        url=url,
                        platform='spotify',
                        message=info.get('_spotify_login_reason') or "Log into Spotify to load all tracks from this playlist.",
                        scenario='spotify_playlist',
                        partial_info=info,
                    )
                else:
                    self._open_fetched_info(url, info)
            else:
                self.show_error_panel("Unable to process this link. It may be invalid, private, or currently unsupported.")
                
            self.safe_update()
        except Exception as e:
            if getattr(self, '_cancel_fetch', False):
                return
            import traceback
            print(f"[ERROR] Fetching video info failed: {url}")
            traceback.print_exc()
            self.set_loading(False)
            import time
            time.sleep(0.1)
            from src.backend.cookie_manager import LoginRequiredError
            if isinstance(e, LoginRequiredError):
                self.show_login_prompt_dialog(
                    url=url,
                    platform=e.platform,
                    message=e.message,
                    scenario=e.scenario,
                    login_url=e.login_url,
                    platform_label=e.platform_label,
                    is_already_logged_in=e.is_already_logged_in,
                )
            else:
                err_msg = str(e)
                if (
                    "Stories require" in err_msg
                    or "Instagram blocks" in err_msg
                    or "Browser cookie extraction" in err_msg
                    or "Browser Login" in err_msg
                ):
                    self.show_error_panel(err_msg)
                else:
                    self.show_error_panel("Unable to process this link. It may be invalid, private, or currently unsupported.")
            self.safe_update()

    def _open_fetched_info(self, url, info):
        info['original_url'] = url
        title = info.get('title') or info.get('fulltitle') or 'Unknown Title'
        thumb_url = info.get('thumbnail')
        if not thumb_url and info.get('thumbnails'):
            thumb_url = info['thumbnails'][0]['url']

        # Fallback for playlists without a top-level thumbnail
        if not thumb_url and info.get('entries'):
            entries = info.get('entries', [])
            if entries:
                first = entries[0]
                thumb_url = first.get('thumbnail') or (first.get('thumbnails', [{}])[0].get('url', '') if first.get('thumbnails') else '')

        # Fallback for archive.org cover photos
        if not thumb_url and 'archive.org/details/' in url:
            import re
            m = re.search(r'archive\.org/details/([^/?#&]+)', url)
            if m:
                thumb_url = f"https://archive.org/services/img/{m.group(1)}"

        if thumb_url:
            if thumb_url.startswith('//'):
                thumb_url = 'https:' + thumb_url
            elif thumb_url.startswith('/'):
                domain = info.get('webpage_url', 'https://archive.org').split('/')[2]
                thumb_url = f"https://{domain}{thumb_url}"

        self.search_history_manager.add_search(url, title, thumb_url)
        self._history_dirty = True

        self.show_snack("Video info fetched!", AppTheme.SUCCESS)
        self.open_fetch_dialog(info)

    def show_login_prompt_dialog(
        self,
        url,
        platform,
        message,
        scenario="content",
        login_url=None,
        platform_label=None,
        is_already_logged_in=False,
        partial_info=None,
    ):
        from src.backend.cookie_manager import CookieManager, PLATFORM_LOGIN_CONFIG

        resolved_key, resolved_label, resolved_url = CookieManager.get_login_target_for_url(url)
        plat_key = platform or resolved_key
        plat_label = platform_label or resolved_label or "Account"
        target_login_url = login_url or resolved_url

        status_text = ft.Text("", size=12, color=AppTheme.PRIMARY, visible=False)
        body_controls = [
            ft.Text(message, color=AppTheme.TEXT_SECONDARY, selectable=True),
        ]
        if scenario in ("story", "post", "profile_pic") and plat_key in ("instagram", "facebook", "x"):
            body_controls.append(
                ft.Text(
                    "Note: For private accounts, make sure you sign in with an account that follows or has access to that profile.",
                    size=12,
                    color=AppTheme.TEXT_SECONDARY,
                )
            )
        body_controls.append(status_text)

        def close_dlg(e=None):
            dlg.open = False
            self._page.update()

        def on_continue_partial(e):
            dlg.open = False
            self._page.update()
            self._open_fetched_info(url, partial_info)

        cancel_btn = ft.TextButton("Cancel", on_click=close_dlg)
        actions = [cancel_btn]

        if partial_info is not None:
            partial_count = len(partial_info.get("entries") or [])
            continue_btn = ft.TextButton(
                f"Continue ({partial_count} tracks)",
                on_click=on_continue_partial,
            )
            actions.append(continue_btn)
        else:
            continue_btn = None

        login_btn = None
        if target_login_url:
            btn_text = f"Re-login to {plat_label}" if is_already_logged_in else f"Login to {plat_label}"

            def on_login_click(e):
                import os
                import threading

                login_btn.disabled = True
                if continue_btn:
                    continue_btn.disabled = True
                status_text.value = f"Opening {plat_label} login browser... Sign in and click Done & Save."
                status_text.color = AppTheme.PRIMARY
                status_text.visible = True
                self._page.update()

                def _run_login():
                    out_file, err = CookieManager.open_login_window_with_status(target_login_url)

                    def _after_login():
                        has_file = bool(out_file and os.path.exists(out_file) and os.path.getsize(out_file) > 0)
                        if has_file and getattr(self, "settings", None) is not None:
                            self.settings.set("cookies_path", out_file)
                            self.settings.save()
                        if plat_key == "spotify":
                            self.backend.invalidate_spotify_auth_cache()
                        if hasattr(self, "settings_view"):
                            try:
                                self.settings_view.sync_from_settings()
                            except Exception:
                                pass

                        logged_in_ok = (
                            CookieManager.is_platform_logged_in(plat_key, out_file)
                            if (plat_key and plat_key in PLATFORM_LOGIN_CONFIG)
                            else has_file
                        )

                        if logged_in_ok:
                            dlg.open = False
                            self._page.update()
                            self.url_input.value = url
                            self.show_snack(f"Logged in to {plat_label}! Retrying fetch...", AppTheme.SUCCESS)
                            self.fetch_info(None)
                        else:
                            login_btn.disabled = False
                            if continue_btn:
                                continue_btn.disabled = False
                            status_text.value = (
                                f"Browser login error: {err[:160]}"
                                if err
                                else f"No active {plat_label} login detected. Please finish signing in and click Done & Save."
                            )
                            status_text.color = AppTheme.ERROR
                            status_text.visible = True
                            self._page.update()

                    if hasattr(self._page, "run_thread") and self._page.run_thread:
                        self._page.run_thread(_after_login)
                    else:
                        _after_login()

                threading.Thread(target=_run_login, daemon=True).start()

            login_btn = ft.FilledButton(
                btn_text,
                icon=ft.Icons.LOGIN_ROUNDED,
                on_click=on_login_click,
                style=ft.ButtonStyle(
                    color=ft.Colors.WHITE,
                    bgcolor=AppTheme.PRIMARY,
                    shape=ft.RoundedRectangleBorder(radius=8),
                ),
            )
            actions.append(login_btn)

        dlg = ft.AlertDialog(
            title=ft.Row([
                ft.Icon(ft.Icons.LOCK_OUTLINE_ROUNDED, color=AppTheme.PRIMARY),
                ft.Text(
                    f"{plat_label} Login Recommended" if partial_info is not None else "Login Required",
                    weight=ft.FontWeight.BOLD,
                    color=AppTheme.TEXT_PRIMARY,
                ),
            ]),
            content=ft.Container(
                content=ft.Column(body_controls, tight=True, spacing=10),
                width=430,
                padding=10,
            ),
            bgcolor=AppTheme.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=10),
            actions=actions,
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dlg)
        dlg.open = True
        self._page.update()

    def show_error_panel(self, message):
        def close_dlg(e):
            dlg.open = False
            self._page.update()

        dlg = ft.AlertDialog(
            title=ft.Row([ft.Icon(ft.Icons.ERROR_OUTLINE, color=AppTheme.ERROR), ft.Text("Fetch Error", weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY)]),
            content=ft.Container(
                content=ft.Text(message, color=AppTheme.TEXT_SECONDARY, selectable=True),
                width=400,
                padding=10
            ),
            bgcolor=AppTheme.SURFACE,
            shape=ft.RoundedRectangleBorder(radius=10),
            actions=[
                ft.TextButton("Close", on_click=close_dlg)
            ],
            actions_alignment=ft.MainAxisAlignment.END,
        )
        self._page.overlay.append(dlg)
        dlg.open = True
        self._page.update()

    def open_fetch_dialog(self, info):
        self._current_dialog = FetchDialog(
            self._page, 
            info, 
            self.settings, 
            on_download=self.add_download,
            on_close=self.clear_dialog,
            audio_only_mode=False
        )
        self._page.show_dialog(self._current_dialog)

    def _create_history_card(self, item):
        url = item['url']
        title = item['title']
        thumb = item['thumbnail']
        subtitle = item['subtitle']
        final_fp = item['final_filepath']
        itype = item['type']
        raw_data = item['raw']

        def make_click_handler(u, fp):
            def handler(e):
                import os
                if fp and os.path.exists(fp):
                    os.startfile(fp)
                elif u:
                    self.url_input.value = u
                    self.nav_rail.selected_index = 0
                    class DummyControl:
                        def __init__(self):
                            self.selected_index = 0
                    class DummyEvent:
                        def __init__(self):
                            self.control = DummyControl()
                    self.on_nav_change(DummyEvent())
                    self.fetch_info(None)
            return handler

        def make_delete_handler(u, it, raw):
            def handler(e):
                if it == 'search':
                    self.search_history_manager.remove_search(u)
                elif it == 'download':
                    tid = raw.get('task_id')
                    if tid:
                        self.history_manager.remove(tid)
                self.refresh_search_history(force=True)
            return handler

        # Thumbnail element
        thumb_icon = ft.Icons.AUDIOTRACK_ROUNDED if ('MP3' in subtitle or 'Spotify' in subtitle) else ft.Icons.SMART_DISPLAY_ROUNDED
        if thumb:
            thumb_element = ft.Image(
                src=thumb,
                width=110,
                height=62,
                fit=ft.BoxFit.COVER,
                border_radius=8,
                error_content=ft.Container(
                    content=ft.Icon(thumb_icon, size=24, color=AppTheme.TEXT_SECONDARY),
                    width=110,
                    height=62,
                    bgcolor=AppTheme.SURFACE_VARIANT,
                    border_radius=8,
                    alignment=ft.Alignment(0, 0)
                )
            )
        else:
            thumb_element = ft.Container(
                content=ft.Icon(thumb_icon, size=24, color=AppTheme.TEXT_SECONDARY),
                width=110,
                height=62,
                bgcolor=AppTheme.SURFACE_VARIANT,
                border_radius=8,
                alignment=ft.Alignment(0, 0)
            )

        # Popup menu options
        menu_items = []
        import os

        def make_menu_item(icon_name, label_text, on_click_fn, is_destructive=False, icon_color=None):
            i_col = AppTheme.ERROR if is_destructive else (icon_color or AppTheme.PRIMARY)
            t_col = AppTheme.ERROR if is_destructive else AppTheme.TEXT_PRIMARY
            return ft.PopupMenuItem(
                content=ft.Row([
                    ft.Container(
                        content=ft.Icon(icon_name, size=16, color=i_col),
                        width=24,
                        alignment=ft.Alignment(-1, 0)
                    ),
                    ft.Text(label_text, size=13, weight=ft.FontWeight.W_500, color=t_col),
                ], spacing=8, vertical_alignment=ft.CrossAxisAlignment.CENTER),
                height=36,
                padding=ft.Padding(left=12, right=16, top=0, bottom=0),
                on_click=on_click_fn
            )

        if final_fp and os.path.exists(final_fp):
            def make_open_file(p):
                return lambda _: os.startfile(p)
            def make_open_folder(p):
                import subprocess
                return lambda _: subprocess.Popen(
                    f'explorer /select,"{p}"',
                    creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0
                )
            menu_items.append(make_menu_item(ft.Icons.PLAY_ARROW_ROUNDED, "Open File", make_open_file(final_fp), icon_color=AppTheme.SUCCESS))
            menu_items.append(make_menu_item(ft.Icons.FOLDER_OPEN_ROUNDED, "Show in Folder", make_open_folder(final_fp), icon_color=AppTheme.ACCENT))

        if url:
            def make_search_again(u):
                def h(_):
                    self.url_input.value = u
                    self.nav_rail.selected_index = 0
                    class DummyControl:
                        def __init__(self):
                            self.selected_index = 0
                    class DummyEvent:
                        def __init__(self):
                            self.control = DummyControl()
                    self.on_nav_change(DummyEvent())
                    self.fetch_info(None)
                return h
            def make_copy_url(u):
                def h(_):
                    set_clipboard_text(u, self._page)
                    self.show_snack("Link copied to clipboard", AppTheme.SUCCESS)
                return h
            def make_open_browser(u):
                import webbrowser
                return lambda _: webbrowser.open(u)

            menu_items.append(make_menu_item(ft.Icons.SEARCH_ROUNDED, "Search Again", make_search_again(url), icon_color=AppTheme.PRIMARY))
            menu_items.append(make_menu_item(ft.Icons.CONTENT_COPY_ROUNDED, "Copy Link", make_copy_url(url), icon_color=AppTheme.ACCENT))
            menu_items.append(make_menu_item(ft.Icons.OPEN_IN_NEW_ROUNDED, "Open in Browser", make_open_browser(url), icon_color=AppTheme.TEXT_SECONDARY))

        # Divider before destructive action
        if menu_items:
            menu_items.append(
                ft.PopupMenuItem(
                    content=ft.Divider(height=1, thickness=1, color=AppTheme.SURFACE_VARIANT),
                    height=9,
                    disabled=True,
                    padding=ft.Padding(left=8, right=8, top=4, bottom=4),
                )
            )

        menu_items.append(make_menu_item(
            ft.Icons.DELETE_OUTLINE_ROUNDED,
            "Remove from History",
            make_delete_handler(url, itype, raw_data),
            is_destructive=True
        ))

        card = ft.Container(
            col={"xs": 12, "sm": 12, "md": 6, "lg": 6, "xl": 6},
            bgcolor=AppTheme.SURFACE,
            border_radius=12,
            padding=10,
            border=ft.Border.all(1, AppTheme.SURFACE_VARIANT),
            content=ft.Row([
                # 16:9 Thumbnail
                ft.Container(
                    content=thumb_element,
                    width=110,
                    height=62,
                    border_radius=8,
                    bgcolor=ft.Colors.BLACK,
                    alignment=ft.Alignment(0, 0),
                    clip_behavior=ft.ClipBehavior.ANTI_ALIAS,
                ),
                # Title & Metadata
                ft.Column([
                    ft.Text(
                        title,
                        size=13,
                        weight=ft.FontWeight.W_600,
                        color=AppTheme.TEXT_PRIMARY,
                        max_lines=2,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                    ft.Text(
                        subtitle,
                        size=11,
                        color=AppTheme.TEXT_SECONDARY,
                        max_lines=1,
                        overflow=ft.TextOverflow.ELLIPSIS,
                    ),
                ], expand=True, spacing=4, alignment=ft.MainAxisAlignment.CENTER),
                # Options Menu
                ft.PopupMenuButton(
                    items=menu_items,
                    icon=ft.Icons.MORE_VERT_ROUNDED,
                    icon_color=AppTheme.TEXT_SECONDARY,
                    icon_size=18,
                    tooltip="Options",
                    bgcolor=AppTheme.SURFACE,
                    shadow_color=ft.Colors.BLACK,
                    elevation=14,
                    shape=ft.RoundedRectangleBorder(
                        radius=12,
                        side=ft.BorderSide(1, AppTheme.SURFACE_VARIANT)
                    ),
                    menu_padding=ft.Padding(left=4, top=6, right=4, bottom=6),
                    splash_radius=18,
                )
            ], spacing=12, vertical_alignment=ft.CrossAxisAlignment.CENTER),
            ink=True,
            on_click=make_click_handler(url, final_fp),
        )
        return card

    def refresh_search_history(self, force=False):
        selected_filter = "all"
        if hasattr(self, 'history_filter_segment') and self.history_filter_segment.selected:
            selected_filter = list(self.history_filter_segment.selected)[0]

        # Fast path: Skip rebuilding if already rendered and not dirty
        if not force and not getattr(self, '_history_dirty', True) and getattr(self, '_last_history_filter', None) == selected_filter:
            return

        downloads = self.history_manager.get_all()
        searches = self.search_history_manager.get_all()

        def parse_download_item(d):
            info = d.get('info', {})
            url = info.get('webpage_url') or info.get('url') or info.get('original_url') or ""
            title = info.get('title') or d.get('custom_filename') or "Untitled Download"
            thumb = info.get('thumbnail')
            if not thumb and info.get('thumbnails'):
                thumb = info['thumbnails'][0].get('url')
            
            is_audio = d.get('is_audio', False)
            ext = (d.get('audio_codec') or 'MP3' if is_audio else d.get('video_ext') or 'MP4').upper()
            
            res = info.get('resolution') or (f"{info.get('height')}p" if info.get('height') else None)
            fps = info.get('fps')
            if res and fps and not is_audio and not str(res).endswith('fps'):
                quality = f"{res}{fps}" if str(res).endswith('p') else f"{res}p{fps}"
            elif res:
                quality = f"{res}p" if str(res).isdigit() else str(res)
            elif is_audio:
                quality = f"{d.get('audio_quality', '320')}kbps" if str(d.get('audio_quality', '')).isdigit() else "Audio"
            else:
                quality = "HD"
                
            final_fp = d.get('final_filepath')
            size_str = ""
            import os
            if final_fp:
                if not hasattr(self, '_filesize_cache'):
                    self._filesize_cache = {}
                if final_fp in self._filesize_cache:
                    size_str = self._filesize_cache[final_fp]
                elif os.path.exists(final_fp):
                    try:
                        sz = os.path.getsize(final_fp)
                        size_str = self._format_file_size(sz)
                        self._filesize_cache[final_fp] = size_str
                    except Exception:
                        size_str = ""
                        self._filesize_cache[final_fp] = ""
                else:
                    self._filesize_cache[final_fp] = ""
            if not size_str:
                if info.get('filesize'):
                    size_str = self._format_file_size(info['filesize'])
                elif info.get('filesize_approx'):
                    size_str = self._format_file_size(info['filesize_approx'])
                
            parts = [p for p in [ext, quality, size_str] if p]
            subtitle = " • ".join(parts) if parts else "Completed"
            
            return {
                'type': 'download',
                'url': url,
                'title': title,
                'thumbnail': thumb,
                'subtitle': subtitle,
                'final_filepath': final_fp,
                'timestamp': d.get('timestamp', 0),
                'raw': d
            }

        def parse_search_item(s):
            url = s.get('url', '')
            title = s.get('title') or url
            thumb = s.get('thumbnail')
            domain = self._get_domain_display(url)
            time_ago = self._format_time_ago(s.get('timestamp', 0))
            subtitle = f"{domain} • {time_ago}"
            return {
                'type': 'search',
                'url': url,
                'title': title,
                'thumbnail': thumb,
                'subtitle': subtitle,
                'final_filepath': None,
                'timestamp': s.get('timestamp', 0),
                'raw': s
            }

        items_to_display = []
        if selected_filter == "downloads":
            items_to_display = [parse_download_item(d) for d in downloads]
        elif selected_filter == "searches":
            items_to_display = [parse_search_item(s) for s in searches]
        else:
            # "all" - combine both, deduplicating by URL (downloads take precedence)
            seen_urls = set()
            for d in downloads:
                parsed = parse_download_item(d)
                if parsed['url']:
                    seen_urls.add(parsed['url'])
                items_to_display.append(parsed)
            for s in searches:
                if s.get('url') not in seen_urls:
                    items_to_display.append(parse_search_item(s))

        # Sort newest first
        items_to_display.sort(key=lambda x: x['timestamp'], reverse=True)

        self.search_history_grid.controls.clear()
        
        if not items_to_display:
            self.clear_search_history_btn.visible = False
            self.search_history_grid.controls.append(
                ft.Container(
                    content=ft.Column([
                        ft.Icon(ft.Icons.HISTORY_ROUNDED, size=48, color=AppTheme.TEXT_SECONDARY),
                        ft.Text("No history yet.", size=16, weight=ft.FontWeight.W_600, color=AppTheme.TEXT_PRIMARY),
                        ft.Text("Searched and downloaded media will appear here.", size=13, color=AppTheme.TEXT_SECONDARY),
                    ], horizontal_alignment=ft.CrossAxisAlignment.CENTER, spacing=6),
                    padding=60,
                    alignment=ft.Alignment(0, 0),
                    col={"xs": 12, "sm": 12, "md": 12, "lg": 12},
                )
            )
        else:
            self.clear_search_history_btn.visible = True
            page_limit = getattr(self, '_history_page_limit', 24)
            displayed_items = items_to_display[:page_limit]

            for item in displayed_items:
                self.search_history_grid.controls.append(self._create_history_card(item))

            if len(items_to_display) > page_limit:
                remaining = len(items_to_display) - page_limit
                def load_more_history(e):
                    self._history_page_limit += 24
                    self.refresh_search_history(force=True)

                load_more_btn = ft.Container(
                    content=ft.FilledButton(
                        f"Load More History ({remaining} remaining)",
                        icon=ft.Icons.EXPAND_MORE_ROUNDED,
                        style=ft.ButtonStyle(
                            bgcolor=AppTheme.SURFACE_VARIANT,
                            color=AppTheme.TEXT_PRIMARY,
                            shape=ft.RoundedRectangleBorder(radius=10),
                            padding=ft.Padding(left=20, right=20, top=14, bottom=14)
                        ),
                        on_click=load_more_history
                    ),
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding(top=10, bottom=20, left=0, right=0),
                    col={"xs": 12, "sm": 12, "md": 12, "lg": 12}
                )
                self.search_history_grid.controls.append(load_more_btn)
        
        self._history_dirty = False
        self._last_history_filter = selected_filter

        try:
            if hasattr(self, 'search_history_scroll'):
                self.search_history_scroll.update()
            elif hasattr(self, 'search_history_list'):
                self.search_history_list.update()
        except Exception:
            pass

    def clear_dialog(self):
        if hasattr(self, '_current_dialog') and getattr(self._current_dialog, 'open', False):
            self._page.pop_dialog()

    def add_download(self, info, format_id, is_audio, output_path, 
                     video_ext=None, audio_codec=None, audio_quality=None,
                     embed_thumbnail=None, embed_subtitles=None, subtitle_lang=None,
                     custom_filename=None, selected_entries=None, is_image=False, image_ext=None, is_thumbnail=False, is_manga=False,
                     enable_sponsorblock=None):
        self.clear_dialog()
        self._history_dirty = True
        
        # For manga batches or playlists with selected entries
        if is_manga and selected_entries:
            import os
            import re
            
            playlist_title = info.get('title', 'Manga Batch')
            safe_title = re.sub(r'[\\/*?:"<>|]', "", playlist_title)
            
            manga_ext = image_ext or 'pdf'
            
            # Ignore default yt-dlp templates that get passed in from the UI for playlists
            if not custom_filename or '%(' in custom_filename:
                manga_filename = f"{safe_title}.pdf" if manga_ext == 'pdf' else safe_title
            else:
                if manga_ext == 'pdf':
                    manga_filename = custom_filename if custom_filename.lower().endswith('.pdf') else f"{custom_filename}.pdf"
                else:
                    manga_filename = custom_filename

            card = DownloadCard(
                page=self._page,
                info=info,
                backend=self.backend,
                format_id=format_id,
                is_audio=False,
                output_path=output_path,
                settings=self.settings,
                custom_filename=manga_filename,
                is_image=False,
                image_ext=manga_ext,
                is_manga=True,
                selected_entries=selected_entries,
                on_state_change=self.on_card_state_change,
                on_redownload=self.open_fetch_dialog,
                restored_state="queued",
                source_mode=self.current_mode
            )
            self.all_downloads.insert(0, card)
            
        elif selected_entries:
            import os
            import re
            import uuid
            
            playlist_id = str(uuid.uuid4())
            create_folder = self.settings.get('create_playlist_folder', True)
            playlist_title = info.get('title', 'Playlist')
            playlist_url = info.get('original_url') or info.get('webpage_url') or info.get('url')
            
            playlist_output_path = output_path
            if create_folder:
                safe_title = re.sub(r'[\\/*?:"<>|]', "", playlist_title)
                playlist_output_path = os.path.join(output_path, safe_title)
                
            playlist_template = self.settings.get('playlist_filename_template', '%(playlist_index)s - %(title)s.%(ext)s')
            
            for i, entry in enumerate(selected_entries, start=1):
                idx = entry.get('playlist_index')
                if idx is None:
                    idx = i
                
                # Pre-format playlist variables since yt-dlp won't know the playlist context during individual downloads
                resolved_template = playlist_template
                resolved_template = re.sub(r'%\(playlist\)s', str(playlist_title), resolved_template)
                resolved_template = re.sub(r'%\(playlist_index\)s', str(idx), resolved_template)
                resolved_template = re.sub(r'%\(playlist_index\)([0-9]+)d', lambda m: format(int(idx), m.group(1)), resolved_template)

                # For mixed media, detect each entry's type from its format metadata
                entry_is_image = is_image
                entry_format_id = format_id
                entry_image_ext = image_ext
                entry_video_ext = video_ext
                
                formats = entry.get('formats', [])
                if formats:
                    vcodec = formats[0].get('vcodec', '')
                    entry_url = entry.get('url', '')
                    url_ext = entry_url.split('?')[0].split('.')[-1].lower() if '.' in entry_url.split('?')[0] else ''
                    
                    if vcodec == 'image' or url_ext in ('jpg', 'jpeg', 'png', 'webp', 'gif', 'bmp', 'tiff', 'pdf'):
                        entry_is_image = True
                        entry_format_id = 'best'
                        entry_image_ext = image_ext or (url_ext if url_ext in ('jpg', 'jpeg', 'png', 'webp', 'gif', 'pdf') else 'jpg')
                        entry_video_ext = None
                    else:
                        entry_is_image = False
                        entry_format_id = format_id
                        entry_image_ext = None

                card = DownloadCard(
                    page=self._page,
                    info=entry,
                    backend=self.backend,
                    format_id=entry_format_id,
                    is_audio=is_audio,
                    output_path=playlist_output_path,
                    settings=self.settings,
                    video_ext=entry_video_ext,
                    audio_codec=audio_codec,
                    audio_quality=audio_quality,
                    embed_thumbnail=embed_thumbnail,
                    embed_subtitles=embed_subtitles,
                    subtitle_lang=subtitle_lang,
                    custom_filename=resolved_template,
                    is_image=entry_is_image,
                    image_ext=entry_image_ext,
                    is_thumbnail=is_thumbnail,
                    on_state_change=self.on_card_state_change,
                    on_redownload=self.open_fetch_dialog,
                    restored_state="queued",
                    source_mode=self.current_mode,
                    restored_playlist_id=playlist_id,
                    restored_playlist_title=playlist_title,
                    restored_playlist_url=playlist_url,
                    enable_sponsorblock=enable_sponsorblock
                )
                self.all_downloads.insert(0, card)
        else:
            card = DownloadCard(
                page=self._page,
                info=info,
                backend=self.backend,
                format_id=format_id,
                is_audio=is_audio,
                output_path=output_path,
                settings=self.settings,
                video_ext=video_ext,
                audio_codec=audio_codec,
                audio_quality=audio_quality,
                embed_thumbnail=embed_thumbnail,
                embed_subtitles=embed_subtitles,
                subtitle_lang=subtitle_lang,
                custom_filename=custom_filename,
                is_image=is_image,
                image_ext=image_ext,
                is_thumbnail=is_thumbnail,
                on_state_change=self.on_card_state_change,
                on_redownload=self.open_fetch_dialog,
                source_mode=self.current_mode,
                enable_sponsorblock=enable_sponsorblock
            )
            self.all_downloads.insert(0, card)
            
        self.refresh_downloads_list()
        self.process_queue()
        
        # Navigate to Downloads tab
        if getattr(self, 'nav_rail', None):
            self.nav_rail.selected_index = 2
            class DummyControl:
                def __init__(self):
                    self.selected_index = 2
            class DummyEvent:
                def __init__(self):
                    self.control = DummyControl()
            self.on_nav_change(DummyEvent())
        
    def process_queue(self):
        max_concurrent = int(self.settings.get('max_concurrent_downloads', 3))
        
        # Count currently active downloads
        active_count = sum(1 for card in self.all_downloads if getattr(card, 'download_state', '') == 'active')
        
        # Find queued downloads
        queued_cards = [card for card in self.all_downloads if getattr(card, 'download_state', '') == 'queued']
        
        # Start queued downloads if we have capacity
        while active_count < max_concurrent and queued_cards:
            next_card = queued_cards.pop(-1)
            
            next_card.download_state = "active"
            next_card.status_text.value = "Starting..."
            next_card.update_actions()
            next_card.start_task()
            active_count += 1
            
        self.safe_update()
        
    def on_card_state_change(self, card):
        self._history_dirty = True
        self._downloads_dirty = True
        if self.current_mode == "downloads":
            self.refresh_downloads_list(force=True)
        self.process_queue()
        
    def on_filter_change(self, e):
        print(f"[DEBUG] on_filter_change triggered with value: {e.control.value}")
        if getattr(self, 'filter_dropdown', None):
            self.filter_dropdown.value = e.control.value
        self._downloads_page_limit = 30
        self.refresh_downloads_list(filter_val_override=e.control.value, force=True)

    def pause_all_downloads(self, e):
        for card in list(self.all_downloads):
            if card.download_state == "active":
                card.pause_download(e)

    def resume_all_downloads(self, e):
        for card in list(self.all_downloads):
            if card.download_state == "paused":
                card.resume_download(e)

    def stop_all_downloads(self, e):
        for card in list(self.all_downloads):
            if card.download_state in ("active", "paused", "queued"):
                card.stop_download(e)

    def open_global_download_folder(self, e):
        import os
        default_folder = self.settings.get('download_path', '')
        if not default_folder or not os.path.exists(default_folder):
            default_folder = os.path.join(os.path.expanduser('~'), 'Downloads')
        if os.path.exists(default_folder):
            os.startfile(default_folder)
            self.show_snack("Opening folder...", AppTheme.SUCCESS)
        else:
            self.show_snack("Default folder not found", AppTheme.ERROR)

    def refresh_downloads_list(self, filter_val_override=None, force=False):
        if self.current_mode != "downloads" and not force:
            self._downloads_dirty = True
            return

        # Remove deleted cards safely
        to_remove = [c for c in self.all_downloads if getattr(c, 'is_deleted', False)]
        for c in to_remove:
            self.all_downloads.remove(c)
            
        # Sort so running/active downloads are at the top, followed by queued, then others.
        def get_state_priority(card):
            state = getattr(card, 'download_state', '')
            if state == 'active': return 0
            if state == 'queued': return 1
            if state == 'paused': return 2
            return 3
            
        self.all_downloads.sort(key=get_state_priority)
        
        filter_val = getattr(self, 'filter_dropdown', None)
        if filter_val_override is not None:
            f_val = filter_val_override.lower()
        else:
            f_val = filter_val.value.lower() if filter_val and filter_val.value else "all"
        
        print(f"[DEBUG] refresh_downloads_list called. current_mode={self.current_mode}, f_val={f_val}, total_cards={len(self.all_downloads)}")
        
        if not hasattr(self, 'playlist_folders'):
            self.playlist_folders = {}
            
        if not hasattr(self, 'downloads_list') or not self.downloads_list:
            self.downloads_list = ft.Column(expand=True, spacing=10, scroll=ft.ScrollMode.AUTO)
            if hasattr(self, 'downloads_list_container'):
                self.downloads_list_container.content = self.downloads_list

        main_view_ref = self
        
        class PlaylistFolder(ft.Container):
            def __init__(self, title, child_cards):
                super().__init__()
                self.child_cards = []
                self.is_expanded = False
                self.list_col = ft.Column([], visible=False, spacing=0)
                self.icon = ft.Icon(ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED, color=AppTheme.TEXT_SECONDARY)
                
                self.actions_row = ft.Row(spacing=0)
                
                thumb_src = None
                for c in child_cards:
                    if getattr(c, 'thumbnail', None) and c.thumbnail.src:
                        thumb_src = c.thumbnail.src
                        break
                        
                if thumb_src:
                    self.icon_element = ft.Image(
                        src=thumb_src,
                        width=56,
                        height=56,
                        fit=ft.BoxFit.COVER,
                        border_radius=5,
                        error_content=ft.Container(
                            content=ft.Icon(ft.Icons.FOLDER_SPECIAL_ROUNDED, size=30, color=AppTheme.PRIMARY),
                            width=56,
                            height=56,
                            bgcolor=AppTheme.SURFACE_VARIANT,
                            border_radius=5,
                            alignment=ft.Alignment(0, 0)
                        )
                    )
                else:
                    self.icon_element = ft.Container(
                        content=ft.Icon(ft.Icons.FOLDER_SPECIAL_ROUNDED, size=30, color=AppTheme.PRIMARY),
                        width=56,
                        height=56,
                        bgcolor=AppTheme.SURFACE_VARIANT,
                        border_radius=5,
                        alignment=ft.Alignment(0, 0)
                    )
                
                self.title_text_ctl = ft.Text(title, weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY, max_lines=1, overflow=ft.TextOverflow.ELLIPSIS)
                self.status_text_ctl = ft.Text("", size=12, color=AppTheme.TEXT_SECONDARY)
                
                self.header = ft.Container(
                    content=ft.Row([
                        self.icon_element,
                        ft.Column([
                            self.title_text_ctl,
                            self.status_text_ctl
                        ], expand=True, spacing=2),
                        self.actions_row,
                        self.icon
                    ]),
                    padding=15,
                    bgcolor=AppTheme.SURFACE_VARIANT,
                    border_radius=10,
                    on_click=self.toggle,
                    ink=True
                )
                self.content = ft.Column([self.header, self.list_col], spacing=5)
                self.margin = ft.Margin(left=0, top=0, right=15, bottom=10)
                self.update_content(child_cards)
                
            def toggle(self, e):
                self.is_expanded = not self.is_expanded
                self.list_col.visible = self.is_expanded
                self.icon.name = ft.Icons.KEYBOARD_ARROW_UP_ROUNDED if self.is_expanded else ft.Icons.KEYBOARD_ARROW_DOWN_ROUNDED
                self.update()
                
            def update_content(self, child_cards):
                self.child_cards = child_cards
                self.list_col.controls = child_cards
                
                completed_count = sum(1 for c in child_cards if getattr(c, 'download_state', '') == "completed")
                active_count = sum(1 for c in child_cards if getattr(c, 'download_state', '') == "active")
                queued_count = sum(1 for c in child_cards if getattr(c, 'download_state', '') == "queued")
                total = len(child_cards)
                remaining_count = total - completed_count
                
                if remaining_count == 0:
                    status_text = f"All {total} items completed"
                elif active_count > 0:
                    status_text = f"{active_count} downloading, {remaining_count} remaining, {total} total"
                elif queued_count > 0:
                    status_text = f"{queued_count} queued, {remaining_count} remaining, {total} total"
                else:
                    status_text = f"{remaining_count} remaining, {total} total"
                    
                self.status_text_ctl.value = status_text
                
                self.actions_row.controls.clear()
                
                has_active = any(getattr(c, 'download_state', '') == "active" for c in child_cards)
                has_paused = any(getattr(c, 'download_state', '') == "paused" for c in child_cards)
                has_queued = any(getattr(c, 'download_state', '') == "queued" for c in child_cards)
                
                def open_loc(e):
                    import os
                    if self.child_cards:
                        target = getattr(self.child_cards[0], 'output_path', '')
                        if not target or not os.path.exists(target):
                            final_fp = getattr(self.child_cards[0], 'final_filepath', '')
                            if final_fp: target = os.path.dirname(final_fp)
                        if target and os.path.exists(target):
                            os.startfile(target)
                            main_view_ref.show_snack("Opening folder...", AppTheme.SUCCESS)
                        else:
                            main_view_ref.show_snack("Folder not found", AppTheme.ERROR)
                            
                def pause_all(e):
                    for c in self.child_cards:
                        if getattr(c, 'download_state', '') == "active":
                            c.pause_download(e)
                    main_view_ref.show_snack("Paused playlist", AppTheme.ACCENT)
                    
                def resume_all(e):
                    for c in self.child_cards:
                        if getattr(c, 'download_state', '') in ("paused", "queued", "error", "cancelled"):
                            c.resume_download(e)
                    main_view_ref.show_snack("Resuming playlist...", AppTheme.SUCCESS)
                    
                def stop_all(e):
                    for c in self.child_cards:
                        if getattr(c, 'download_state', '') in ("active", "paused", "queued"):
                            c.stop_download(e)
                    main_view_ref.show_snack("Stopped playlist", AppTheme.ERROR)
                    
                def delete_all(e):
                    dlg = ft.AlertDialog(
                        title=ft.Text("Delete Playlist", color=AppTheme.TEXT_PRIMARY, weight=ft.FontWeight.BOLD),
                        content=ft.Text("Remove this playlist from the list or also delete downloaded files?", color=AppTheme.TEXT_SECONDARY),
                        bgcolor=AppTheme.SURFACE,
                        shape=ft.RoundedRectangleBorder(radius=10),
                        actions=[
                            ft.TextButton("Cancel", on_click=lambda e: close_dlg(dlg)),
                            ft.TextButton("Remove from List", on_click=lambda e: remove_all(dlg)),
                            ft.TextButton("Delete from Storage", style=ft.ButtonStyle(color=AppTheme.ERROR), on_click=lambda e: delete_files(dlg)),
                        ],
                        actions_alignment=ft.MainAxisAlignment.END,
                    )
                    main_view_ref._page.overlay.append(dlg)
                    dlg.open = True
                    main_view_ref._page.update()
                    
                def close_dlg(dlg):
                    dlg.open = False
                    main_view_ref._page.update()
                    
                def remove_all(dlg):
                    close_dlg(dlg)
                    for c in self.child_cards:
                        c.remove_from_list(None)
                    
                def delete_files(dlg):
                    close_dlg(dlg)
                    
                    folder_path = None
                    if self.child_cards:
                        folder_path = getattr(self.child_cards[0], 'output_path', '')
                        
                    for c in self.child_cards:
                        c.delete_from_storage(None)
                        
                    if folder_path:
                        import os
                        try:
                            if os.path.exists(folder_path) and os.path.isdir(folder_path):
                                # Only delete the directory if it's completely empty to prevent accidental data loss
                                if not os.listdir(folder_path):
                                    os.rmdir(folder_path)
                        except Exception as e:
                            print(f"[DEBUG] Failed to remove empty playlist folder: {e}")
                        
                if has_active:
                    self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.PAUSE_ROUNDED, icon_color=AppTheme.ACCENT, tooltip="Pause All", on_click=pause_all))
                elif has_paused or has_queued:
                    self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.PLAY_ARROW_ROUNDED, icon_color=AppTheme.SUCCESS, tooltip="Resume All", on_click=resume_all))
                else:
                    has_error = any(getattr(c, 'download_state', '') == "error" for c in child_cards)
                    if has_error:
                        def retry_errors(e):
                            for c in self.child_cards:
                                if getattr(c, 'download_state', '') == "error":
                                    c.retry_download(e)
                            main_view_ref.show_snack("Retrying errored downloads...", AppTheme.PRIMARY)
                        
                        self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.REFRESH_ROUNDED, icon_color=AppTheme.PRIMARY, tooltip="Retry Errors", on_click=retry_errors))
                    
                if has_active or has_paused or has_queued:
                    self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.STOP_ROUNDED, icon_color=AppTheme.ERROR, tooltip="Stop All", on_click=stop_all))
                    
                self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.FOLDER_OPEN_ROUNDED, icon_color=AppTheme.TEXT_SECONDARY, tooltip="Open Folder", on_click=open_loc))
                
                if not has_active:
                    self.actions_row.controls.append(ft.IconButton(icon=ft.Icons.DELETE_OUTLINE_ROUNDED, icon_color=AppTheme.ERROR, tooltip="Delete Playlist", on_click=delete_all))
        
        visible_count = 0
        groups = {}
        
        for card in self.all_downloads:
            should_show = False
            if self.current_mode == "downloads":
                if f_val == "all":
                    should_show = True
                elif f_val == "active" and card.download_state == "active":
                    should_show = True
                elif f_val == "paused" and card.download_state == "paused":
                    should_show = True
                elif f_val == "queued" and card.download_state == "queued":
                    should_show = True
                elif f_val == "completed" and card.download_state == "completed":
                    should_show = True
                elif f_val == "stopped" and card.download_state == "cancelled":
                    should_show = True
                elif f_val == "error" and card.download_state == "error":
                    should_show = True
            
            card.visible = should_show
            if should_show:
                visible_count += 1
                pid = getattr(card, 'playlist_id', None)
                if pid:
                    if pid not in groups:
                        groups[pid] = {'title': getattr(card, 'playlist_title', 'Playlist'), 'cards': []}
                    groups[pid]['cards'].append(card)
                    
        new_controls = []
        added_groups = set()
        for card in self.all_downloads:
            if not card.visible:
                continue
            pid = getattr(card, 'playlist_id', None)
            if pid:
                if pid not in added_groups:
                    group_data = groups[pid]
                    if pid not in self.playlist_folders:
                        self.playlist_folders[pid] = PlaylistFolder(group_data['title'], group_data['cards'])
                    else:
                        self.playlist_folders[pid].update_content(group_data['cards'])
                    new_controls.append(self.playlist_folders[pid])
                    added_groups.add(pid)
            else:
                new_controls.append(card)
                
        print(f"[DEBUG] refresh_downloads_list matched {visible_count} cards out of {len(self.all_downloads)}")
                
        page_limit = getattr(self, '_downloads_page_limit', 30)
        if len(new_controls) > page_limit:
            displayed = new_controls[:page_limit]
            remaining = len(new_controls) - page_limit

            def load_more_downloads(e):
                self._downloads_page_limit += 30
                self.refresh_downloads_list(force=True)

            displayed.append(
                ft.Container(
                    content=ft.FilledButton(
                        f"Load More Downloads ({remaining} remaining)",
                        icon=ft.Icons.EXPAND_MORE_ROUNDED,
                        style=ft.ButtonStyle(
                            bgcolor=AppTheme.SURFACE_VARIANT,
                            color=AppTheme.TEXT_PRIMARY,
                            shape=ft.RoundedRectangleBorder(radius=10),
                            padding=ft.Padding(left=20, right=20, top=14, bottom=14)
                        ),
                        on_click=load_more_downloads
                    ),
                    alignment=ft.Alignment.CENTER,
                    padding=ft.Padding(top=10, bottom=20, left=0, right=0)
                )
            )
            self.downloads_list.controls = displayed
        else:
            self.downloads_list.controls = new_controls

        self._downloads_dirty = False
        if hasattr(self, 'downloads_list_container'):
            try:
                self.downloads_list_container.update()
            except Exception:
                pass

    def set_loading(self, is_loading):
        self.loading_ring.visible = is_loading
        self.url_input.disabled = is_loading
        self.fetch_btn.disabled = is_loading
        if is_loading:
            if not getattr(self.fetching_dialog, 'open', False):
                self._page.show_dialog(self.fetching_dialog)
        else:
            if getattr(self.fetching_dialog, 'open', False):
                self._page.pop_dialog()
        self._page.update()

    def show_snack(self, message, color):
        if getattr(self, 'snack_bar', None) in self._page.overlay:
            self._page.overlay.remove(self.snack_bar)
            
        self.snack_bar = ft.SnackBar(
            content=ft.Text(message, color=AppTheme.TEXT_PRIMARY),
            bgcolor=color,
            duration=3000
        )
        self._page.overlay.append(self.snack_bar)
        self.snack_bar.open = True
        self._page.update()
