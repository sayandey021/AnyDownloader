import flet as ft
from src.ui.theme import AppTheme
from src.ui.bug_report_dialog import open_bug_report_dialog

class AboutView(ft.Container):
    def __init__(self, page: ft.Page):
        super().__init__()
        self._page = page
        self.expand = True
        self.alignment = ft.Alignment(0, 0)
        self.padding = 20
        self.setup_ui()

    def setup_ui(self):
        def create_button(text, icon, url=None, color=None, bgcolor=AppTheme.SURFACE, on_click=None):
            return ft.FilledButton(
                text,
                icon=icon,
                icon_color=color,
                color=AppTheme.TEXT_PRIMARY,
                bgcolor=bgcolor,
                style=ft.ButtonStyle(
                    shape=ft.RoundedRectangleBorder(radius=20),
                    padding=ft.padding.Padding(20, 15, 20, 15)
                ),
                url=url,
                on_click=on_click
            )

        # Main Logo
        logo = ft.Image(
            src="icon.png",
            width=100,
            height=100,
            fit=ft.BoxFit.CONTAIN
        )

        title = ft.Text("Any Downloader", size=32, weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY)
        version = ft.Text("Version 1.9.7", size=16, color=AppTheme.TEXT_SECONDARY)
        
        developer = ft.Text("Developed by Sayan Dey", size=18, color=AppTheme.TEXT_PRIMARY)
        
        description = ft.Text(
            "A fast and lightweight media and audio download client.\nBuilt with Python, Flet, and yt-dlp.",
            size=14,
            color=AppTheme.TEXT_SECONDARY,
            text_align=ft.TextAlign.CENTER
        )

        buttons_row = ft.Row([
            create_button("GitHub", ft.Icons.CODE, "https://github.com/sayandey021/AnyDownloader", ft.Colors.WHITE),
            create_button("LinkedIn", ft.Icons.LINK, "https://www.linkedin.com/in/sayan-dey021/", ft.Colors.BLUE_400),
            create_button("Report a Bug", ft.Icons.BUG_REPORT_ROUNDED, url=None, color=ft.Colors.RED_400, on_click=lambda e: open_bug_report_dialog(self._page)),
            create_button("Rate the App", ft.Icons.STAR_ROUNDED, "ms-windows-store://review/?ProductId=9N8S0WBRF23F", ft.Colors.YELLOW_600)
        ], alignment=ft.MainAxisAlignment.CENTER, spacing=15, wrap=True)

        support_text = ft.Text(
            "Building free software takes time and passion.\nIf Any Downloader has helped you, please consider supporting its development.\nEvery coffee counts! ☕❤️",
            size=14,
            color=AppTheme.TEXT_SECONDARY,
            text_align=ft.TextAlign.CENTER,
            italic=True
        )

        kofi_btn = ft.FilledButton(
            "Support me on Ko-fi",
            icon=ft.Icons.COFFEE,
            icon_color=ft.Colors.WHITE,
            color=ft.Colors.WHITE,
            bgcolor="#FF5E5B",
            style=ft.ButtonStyle(
                shape=ft.RoundedRectangleBorder(radius=20),
                padding=ft.padding.Padding(25, 15, 25, 15)
            ),
            url="https://ko-fi.com/sayandey"
        )

        main_content = ft.Column([
            logo,
            title,
            version,
            ft.Container(height=10),
            developer,
            ft.Container(height=10),
            description,
            ft.Container(height=30),
            buttons_row,
            ft.Container(height=30),
            support_text,
            kofi_btn
        ], alignment=ft.MainAxisAlignment.CENTER, horizontal_alignment=ft.CrossAxisAlignment.CENTER)

        def _show_version_history(e):
            changelog_content = ft.Column([
                ft.Text("v1.9.7 (Current)", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Upgraded to Flet 1.0.4 with refreshed Flutter runner engine and full compatibility.\n• MSIX High-DPI Blank Icon Fix: Unified MRT resources.pri index bundling all scale factors (100%–400%) and target sizes.\n• Unplated & Light-Unplated Assets: Added altform-lightunplated variants for crisp taskbar icons across all Windows 11 themes.\n• Packaged AUMID Property Alignment: Streamlined native taskbar integration without conflicting unpackaged relaunch commands.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.9.6", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Native Windows Title Bar with Windows 11 Snap Layouts & dynamic DWM caption color matching.\n• High-performance UI: Instant tab switching (< 10ms) & lazy chunk pagination for History and Downloads.\n• In-App Diagnostic Bug Reporting with automatic system logs & screenshot capture.\n• Process recursion loop fix with multi-layer guards for flet_launcher.\n• Taskbar icon persistence & implicit shortcut self-healing.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.9.4", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Fixed backend engine version detection (yt-dlp & spotdl) showing 'Not Installed' in packaged executable on clean PCs.\n• Bundled package dist-info metadata in PyInstaller build scripts.\n• Single-instance enforcement: relaunching from taskbar or shortcut restores & brings existing window to front instead of opening a duplicate.\n• Fixed taskbar right-click menu icon blue border/plate by adding unplated MSIX assets and PRI indexing.\n• Fixed version string formatting in Settings and force-refresh on manual update checks.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.9.3", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Fixed CMD/console window briefly flashing when opening Settings tab on Windows.\n• Defer engine version discovery to a background thread with lightweight loading indicator.\n• Low-level silent process guards for child subprocesses.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.9.1", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Custom frameless Title Bar with native dragging, Windows 11-style controls, and dynamic theme integration.\n• Overhauled History tab to a responsive 2-column card grid with 16:9 thumbnails and metadata tags.\n• Enhanced floating context menu with color-coded actions and safety divider.\n• Instant tab-switching (< 0.01ms) with in-memory caching and dirty tracking.\n• Injected custom app icon into flet.exe for proper Windows taskbar and Alt+Tab display.\n• Fixed scrollbar overlap and title bar persistence bugs.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.9.0", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Backend Engines & Dependencies updater (yt-dlp, spotdl, curl_cffi) with auto-check schedule (daily, weekly, monthly, manual).\n• SponsorBlock integration for YouTube: automatically cut or mark sponsors, intros, promos, and more.\n• Granular SponsorBlock category selection with quick presets.\n• Save with Chapters: option to preserve and embed chapter markers in downloads.\n• Inline SponsorBlock toggle in Fetch Dialog for instant per-download control.\n• Added new General settings tab; cleanly moved normal options from Advanced.\n• Multi-subtitle embedding: specify multiple languages (e.g. en, es, hi) or 'all' to embed multiple subtitle tracks.\n• Modern rounded Fluent UI & dropdown redesign with interactive template guides.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.8.3", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Fixed app restart failure when Python is installed in paths with spaces.\n• Fixed dependency compatibility issues with curl_cffi and spotdl.\n• Pinned Flet UI library to prevent desktop runtime socket protocol mismatches.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.8.2", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Mejor UI bug fixed.\n• Some site icons fixed.\n• Some new sites varified.\n• Fixed YouTube 403 Errors (updated yt-dlp).\n• Fixed UI Dialog 'already opened' crashes.", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.8.0", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Pdf and Epub support added for manga and comic sites.\n• Playlists are now group themselves to organize the downloads.\n• Some old sites are fixed and also added support for large no. of new sites.\n• In about tab now 'Report a Bug' and 'Rate App' buttons added.\n• Download tab multiple bug fixed.\n• Download fetch panel bug fixed", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.7.0", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• HW acceleration support added\n• App icon bug fixed\n• Advanced settings page redesigned\n• Developer mode bug fixed", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.6.0", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Added supported sites list in 'More' button on Search page\n• Added GIF support for Image downloads\n• Added portrait video resolutions (1920p, 1280p, 640p) and improved resolution tags\n• Added 'Lossless' quality option and accurate file size calculations for .wav and .flac downloads\n• UI updates\n• Known bug Fixes", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.5.1", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Improve website support as native audio platforms\n• Added fallback format logic to prevent download crashes when exact resolutions are missing\n• Replaced silent fetch errors with a prominent Error Panel\n• Improved Sidebar navigation icons with proper fill animations\n• Added percentage to background opacity slider\n• Added setting to suppress notifications\n• UI improvements and settings tweaks", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.5", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Completely revamped search interface and centralized History tab\n• Redesigned Settings with modern UI components (Segmented buttons, color chips)\n• Improved playlist thumbnail fallback logic and filename formatting\n• Fixed developer options layout and Troubleshoot visibility\n• Reused download tasks for retries\n• Better setup screen with restart prompt", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.4", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Added automatic missing dependency installer on first startup\n• Significantly improved FFmpeg download speeds by switching to a faster GitHub mirror", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.3", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Complete redesign of Troubleshoot page with advanced system diagnostics\n• Added live 'Loaded System DLLs' viewer for Windows\n• Added smart 'Fix Missing' button that resolves dependencies silently\n• Improved image opacity slider step configuration\n• Improved Windows batch build scripts (CWD fixes)", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.2", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Added Version History in-app dialog\n• UI alignment fixes and Flet API updates\n• Improved background image settings", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.1", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Added Spotify and Apple Music support\n• Improved metadata embedding\n• Dark/Light theme enhancements", color=AppTheme.TEXT_SECONDARY, size=13),
                ft.Divider(color=AppTheme.SURFACE_VARIANT),
                ft.Text("v1.0", weight=ft.FontWeight.BOLD, color=AppTheme.PRIMARY),
                ft.Text("• Initial release\n• Basic YouTube downloading\n• Playlist support", color=AppTheme.TEXT_SECONDARY, size=13),
            ], scroll=ft.ScrollMode.AUTO, height=450, width=600, spacing=5)
            
            def _close_dialog(e):
                dlg.open = False
                self._page.update()
                
            dlg = ft.AlertDialog(
                title=ft.Row([ft.Icon(ft.Icons.HISTORY_ROUNDED, color=AppTheme.PRIMARY), ft.Text("Version History", color=AppTheme.TEXT_PRIMARY, weight=ft.FontWeight.BOLD)]),
                content=changelog_content,
                bgcolor=AppTheme.SURFACE,
                shape=ft.RoundedRectangleBorder(radius=10),
                actions=[
                    ft.TextButton("Close", on_click=_close_dialog)
                ],
                actions_alignment=ft.MainAxisAlignment.END,
            )
            self._page.overlay.append(dlg)
            dlg.open = True
            self._page.update()

        version_history_btn = ft.Container(
            content=ft.FilledButton(
                "Version History",
                icon=ft.Icons.HISTORY_ROUNDED,
                color=AppTheme.TEXT_PRIMARY,
                bgcolor=AppTheme.SURFACE_VARIANT,
                on_click=_show_version_history
            ),
            top=10,
            right=10
        )

        self.content = ft.Stack([
            ft.Container(content=main_content, alignment=ft.Alignment(0, 0), expand=True),
            version_history_btn
        ], expand=True)
