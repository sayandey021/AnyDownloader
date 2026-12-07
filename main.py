import sys
import os
import subprocess
import ctypes
from ctypes import wintypes

# Suppress visible terminal/cmd console flashing for any background subprocesses on Windows
if sys.platform == "win32":
    import _winapi

    _orig_CreateProcess = _winapi.CreateProcess

    def _silent_CreateProcess(app_name, cmd_line, proc_attrs, thread_attrs, inherit_handles, creationflags, env, cwd, startupinfo):
        # Do not force CREATE_NO_WINDOW or SW_HIDE on flet.exe GUI client
        target = (str(app_name or '') + ' ' + str(cmd_line or '')).lower()
        if 'flet.exe' not in target:
            creationflags |= 0x08000000  # CREATE_NO_WINDOW
            # Do not set SW_HIDE on GUI subprocesses like cookie_browser (would hide their window)
            if 'cookie_browser' not in target:
                if startupinfo is None:
                    startupinfo = subprocess.STARTUPINFO()
                startupinfo.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                startupinfo.wShowWindow = 0  # SW_HIDE

        return _orig_CreateProcess(app_name, cmd_line, proc_attrs, thread_attrs, inherit_handles, creationflags, env, cwd, startupinfo)

    _winapi.CreateProcess = _silent_CreateProcess
    if hasattr(subprocess, '_winapi'):
        subprocess._winapi.CreateProcess = _silent_CreateProcess

    _orig_popen = subprocess.Popen

    class _SilentPopen(_orig_popen):
        def __init__(self, *args, **kwargs):
            # Do not force CREATE_NO_WINDOW on flet.exe GUI client
            cmd_args = args[0] if args else kwargs.get("args")
            if isinstance(cmd_args, (list, tuple)):
                cmd_str = " ".join(str(a) for a in cmd_args).lower()
            else:
                cmd_str = str(cmd_args or "").lower()
            is_flet = "flet.exe" in cmd_str
            is_cookie_browser = "cookie_browser" in cmd_str

            if not is_flet:
                creationflags = kwargs.get("creationflags", 0)
                creationflags |= subprocess.CREATE_NO_WINDOW
                kwargs["creationflags"] = creationflags

                if not is_cookie_browser:
                    if "startupinfo" in kwargs and kwargs["startupinfo"] is not None:
                        kwargs["startupinfo"].dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        kwargs["startupinfo"].wShowWindow = 0
                    elif len(args) <= 12:
                        si = subprocess.STARTUPINFO()
                        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
                        si.wShowWindow = 0
                        kwargs["startupinfo"] = si

            super().__init__(*args, **kwargs)

    subprocess.Popen = _SilentPopen

def _ensure_dependencies():
    if getattr(sys, 'frozen', False) or getattr(sys, '_any_downloader_deps_checked', False):
        return
    sys._any_downloader_deps_checked = True
    req_file = os.path.abspath(os.path.join(os.path.dirname(__file__), 'requirements.txt'))
    if not os.path.exists(req_file):
        return
    try:
        import flet, PIL, pystray, yt_dlp, spotdl, requests, bs4, curl_cffi
    except ImportError:
        print("Missing dependencies detected! Installing automatically...")
        try:
            subprocess.run([sys.executable, "-m", "pip", "install", "-r", req_file], check=True, creationflags=0x08000000 if os.name == 'nt' else 0)
            print("Dependencies installed successfully! Restarting...")
            if os.name == 'nt':
                subprocess.call([sys.executable] + sys.argv, creationflags=0x08000000)
                sys.exit(0)
            else:
                os.execv(sys.executable, [sys.executable] + sys.argv[1:])
        except Exception as e:
            print(f"Failed to install dependencies: {e}")

_ensure_dependencies()

import flet as ft
if not hasattr(ft, "ElevatedButton"):
    ft.ElevatedButton = getattr(ft, "FilledButton", getattr(ft, "Button", None))
import threading
from PIL import Image
import pystray

_single_instance_mutex = None
_single_instance_socket = None
_active_page = None

def restore_and_focus_native_window():
    if sys.platform != "win32":
        return
    try:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32

        hwnd = user32.FindWindowW("FLUTTER_RUNNER_WIN32_WINDOW", "Any Downloader")
        if not hwnd:
            hwnd = user32.FindWindowW(None, "Any Downloader")
        if not hwnd:
            hwnd = user32.FindWindowW("FLUTTER_RUNNER_WIN32_WINDOW", None)

        if hwnd:
            # If minimized (iconic), restore it (SW_RESTORE = 9)
            if user32.IsIconic(hwnd):
                user32.ShowWindow(hwnd, 9)  # SW_RESTORE
            else:
                user32.ShowWindow(hwnd, 5)  # SW_SHOW

            # Reliably bring window to foreground across Windows focus-stealing guards
            cur_thread = kernel32.GetCurrentThreadId()
            fg_hwnd = user32.GetForegroundWindow()
            fg_thread = user32.GetWindowThreadProcessId(fg_hwnd, None)
            app_thread = user32.GetWindowThreadProcessId(hwnd, None)

            if fg_thread != 0 and fg_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fg_thread, True)
            if app_thread != 0 and app_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, app_thread, True)

            user32.SetForegroundWindow(hwnd)
            user32.BringWindowToTop(hwnd)
            user32.SetFocus(hwnd)

            if app_thread != 0 and app_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, app_thread, False)
            if fg_thread != 0 and fg_thread != cur_thread:
                user32.AttachThreadInput(cur_thread, fg_thread, False)
    except Exception as e:
        print(f"[SingleInstance] Error restoring window: {e}")

def handle_activate_signal():
    global _active_page
    if _active_page:
        def _do():
            try:
                _active_page.window.visible = True
                _active_page.update()
                _active_page.window.minimized = False
                _active_page.window.focused = True
                _active_page.update()
                try:
                    _active_page.run_task(_active_page.window.to_front)
                except Exception:
                    try:
                        _active_page.window.to_front()
                    except Exception:
                        pass
                _active_page.update()
            except Exception:
                pass
            restore_and_focus_native_window()

        if hasattr(_active_page, 'run_thread') and _active_page.run_thread:
            _active_page.run_thread(_do)
        else:
            _do()
    else:
        restore_and_focus_native_window()

def init_single_instance():
    """
    Enforces a single instance on Windows using a Named Mutex and loopback socket.
    Returns True if primary instance, False if secondary instance (which activates existing window and exits).
    """
    if sys.platform != "win32":
        return True

    global _single_instance_mutex, _single_instance_socket
    import tempfile
    import socket

    port_file = os.path.join(tempfile.gettempdir(), "any_downloader_app.port")
    MUTEX_NAME = r"Local\AnyDownloader_SingleInstance_Mutex_2026"
    kernel32 = ctypes.windll.kernel32

    _single_instance_mutex = kernel32.CreateMutexW(None, False, MUTEX_NAME)
    last_error = kernel32.GetLastError()

    # ERROR_ALREADY_EXISTS = 183
    if last_error == 183:
        print("[SingleInstance] Existing instance detected. Sending activate signal...")
        if os.path.exists(port_file):
            try:
                with open(port_file, "r") as f:
                    port = int(f.read().strip())
                s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
                s.settimeout(1.0)
                s.connect(("127.0.0.1", port))
                s.sendall(b"activate\n")
                s.close()
            except Exception as e:
                print(f"[SingleInstance] Socket signal error: {e}")

        # Native fallback: restore and focus existing window handle
        restore_and_focus_native_window()
        return False

    # Primary instance: start background loopback listener
    try:
        _single_instance_socket = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
        _single_instance_socket.bind(("127.0.0.1", 0))
        port = _single_instance_socket.getsockname()[1]
        _single_instance_socket.listen(5)

        with open(port_file, "w") as f:
            f.write(str(port))

        def _ipc_server():
            while True:
                try:
                    conn, _ = _single_instance_socket.accept()
                    data = conn.recv(1024)
                    conn.close()
                    if b"activate" in data:
                        handle_activate_signal()
                except Exception:
                    break

        threading.Thread(target=_ipc_server, daemon=True).start()
    except Exception as e:
        print(f"[SingleInstance] Failed to start IPC server: {e}")

    return True

def kill_child_flet():
    try:
        cmd = f'wmic process where "ParentProcessId={os.getpid()} and (Name=\'flet.exe\' or Name=\'flet_bin.exe\')" get ProcessId'
        output = subprocess.check_output(cmd, shell=True, text=True, creationflags=0x08000000)
        for line in output.splitlines():
            line = line.strip()
            if line.isdigit():
                subprocess.run(["taskkill", "/F", "/PID", line, "/T"], creationflags=0x08000000)
    except Exception:
        pass

def get_msix_aumid():
    if sys.platform != "win32":
        return None
    try:
        kernel32 = ctypes.windll.kernel32
        length = ctypes.c_uint32(0)
        kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), None)
        if length.value > 0:
            name_buffer = ctypes.create_unicode_buffer(length.value)
            if kernel32.GetCurrentPackageFamilyName(ctypes.byref(length), name_buffer) == 0:
                return f"{name_buffer.value}!AnyDownloader"
    except Exception:
        pass
    return None

def get_app_user_model_id():
    msix_id = get_msix_aumid()
    if msix_id:
        return msix_id
    return "SwiftGrab.AnyDownloader.App"

def get_persistent_icon_path():
    """
    Returns a guaranteed, permanent absolute path to icon.ico in the user's
    application directory (%USERPROFILE%\\.AnyDownloader\\app_icon.ico).
    This ensures Windows Shell, Taskbar grouping, and Jump Lists never reference
    transient PyInstaller temp folders (_MEIPASS) that vanish on exit.
    """
    user_dir = os.path.join(os.path.expanduser("~"), ".AnyDownloader")
    os.makedirs(user_dir, exist_ok=True)
    dest_icon = os.path.join(user_dir, "app_icon.ico")

    source_icon = None
    if getattr(sys, 'frozen', False):
        candidate = os.path.join(sys._MEIPASS, "assets", "icon.ico")
        if os.path.isfile(candidate):
            source_icon = candidate
    if not source_icon:
        candidate = os.path.abspath(os.path.join(os.path.dirname(__file__), "assets", "icon.ico"))
        if os.path.isfile(candidate):
            source_icon = candidate

    if source_icon and os.path.isfile(source_icon):
        try:
            if not os.path.isfile(dest_icon) or os.path.getsize(dest_icon) != os.path.getsize(source_icon):
                import shutil
                shutil.copy2(source_icon, dest_icon)
        except Exception:
            pass

    if os.path.isfile(dest_icon):
        return dest_icon
    return source_icon or dest_icon

def configure_flet_runtime():
    if sys.platform == "win32":
        aumid = get_app_user_model_id()
        icon_path = get_persistent_icon_path()
        relaunch_cmd = sys.executable if getattr(sys, 'frozen', False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'

        os.environ["FLET_APP_USER_MODEL_ID"] = aumid
        os.environ["FLET_APP_RELAUNCH_COMMAND"] = relaunch_cmd
        os.environ["FLET_APP_RELAUNCH_DISPLAY_NAME"] = "Any Downloader"
        os.environ["FLET_APP_RELAUNCH_ICON"] = f"{icon_path},0"

        try:
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(aumid)
        except Exception:
            pass
        if not get_msix_aumid():
            try:
                register_aumid_in_registry(aumid, icon_path)
                repair_implicit_app_shortcuts(icon_path)
                ensure_start_menu_shortcut(aumid, icon_path)
            except Exception:
                pass

    if getattr(sys, 'frozen', False):
        # Force Flet to use our patched bundled flet.exe!
        import zipfile
        bundled_zip = os.path.join(sys._MEIPASS, "flet_desktop", "app", "flet-windows.zip")
        extract_dir = os.path.join(os.path.expanduser("~"), ".AnyDownloader", "flet_view")
        flet_exe = os.path.join(extract_dir, "flet", "flet.exe")
        flet_bin = os.path.join(extract_dir, "flet", "flet_bin.exe")
        version_file = os.path.join(extract_dir, "version.txt")
        current_version = str(os.path.getmtime(sys.executable)) if os.path.isfile(sys.executable) else "unknown"

        def _is_flet_launcher(path):
            if not os.path.isfile(path):
                return False
            try:
                with open(path, "rb") as f:
                    chunk = f.read(65536)
                    return b"FletLauncher" in chunk or b"_CorExeMain" in chunk
            except Exception:
                return False

        def _is_flutter_runner(path):
            if not os.path.isfile(path):
                return False
            try:
                with open(path, "rb") as f:
                    content = f.read()
                    return b"flutter" in content.lower() and b"FletLauncher" not in content and b"_CorExeMain" not in content
            except Exception:
                return False

        needs_extract = (
            not os.path.isfile(flet_exe)
            or not os.path.isfile(flet_bin)
            or _is_flet_launcher(flet_bin)
            or not _is_flutter_runner(flet_bin)
        )
        if not needs_extract:
            cached_version = ""
            if os.path.isfile(version_file):
                try:
                    with open(version_file, "r") as f:
                        cached_version = f.read().strip()
                except Exception:
                    pass
            if current_version != cached_version:
                needs_extract = True
                import shutil
                shutil.rmtree(extract_dir, ignore_errors=True)
        else:
            import shutil
            shutil.rmtree(extract_dir, ignore_errors=True)

        if os.path.isfile(bundled_zip) and needs_extract:
            os.makedirs(extract_dir, exist_ok=True)
            try:
                with zipfile.ZipFile(bundled_zip, 'r') as zf:
                    zf.extractall(extract_dir)
                with open(version_file, "w") as f:
                    f.write(current_version)
            except Exception as e:
                print(f"Warning: Failed to extract flet client (might be in use): {e}")

        # Post-extraction sanity checks:
        # 1. If flet_bin is a launcher, remove it immediately to prevent recursive execution
        if os.path.isfile(flet_bin) and _is_flet_launcher(flet_bin):
            try:
                os.remove(flet_bin)
            except Exception:
                pass

        # 2. Only copy flet_exe to flet_bin if flet_exe is genuinely the Flutter runner
        if os.path.isfile(flet_exe) and not os.path.isfile(flet_bin):
            if _is_flutter_runner(flet_exe) and not _is_flet_launcher(flet_exe):
                try:
                    import shutil
                    shutil.copy2(flet_exe, flet_bin)
                except Exception:
                    pass

        # 3. Direct FLET_VIEW_PATH to the valid client
        if os.path.isfile(flet_exe) and _is_flutter_runner(flet_bin):
            os.environ["FLET_VIEW_PATH"] = os.path.join(extract_dir, "flet")
        elif os.path.isfile(flet_exe) and _is_flutter_runner(flet_exe) and not _is_flet_launcher(flet_exe):
            os.environ["FLET_VIEW_PATH"] = os.path.join(extract_dir, "flet")
        else:
            os.environ["FLET_VIEW_PATH"] = os.path.join(sys._MEIPASS, "flet_desktop", "app", "flet")

# COM / Shell Property Store for Taskbar grouping and Jump List relaunch
class _GUID(ctypes.Structure):
    _fields_ = [
        ("Data1", wintypes.DWORD),
        ("Data2", wintypes.WORD),
        ("Data3", wintypes.WORD),
        ("Data4", wintypes.BYTE * 8)
    ]

class _PROPERTYKEY(ctypes.Structure):
    _fields_ = [
        ("fmtid", _GUID),
        ("pid", wintypes.DWORD)
    ]

_IID_IPropertyStore = _GUID(
    0x886d8eeb, 0x8cf2, 0x4446,
    (wintypes.BYTE * 8)(0x8d, 0x02, 0xcd, 0xba, 0x1d, 0xbd, 0xcf, 0x99)
)

_PKEY_FMTID = _GUID(
    0x9f4c2855, 0x9f79, 0x4b39,
    (wintypes.BYTE * 8)(0xa8, 0xd0, 0xe1, 0xd4, 0x2d, 0xe1, 0xd5, 0xf3)
)

_PKEY_AppUserModel_ID = _PROPERTYKEY(_PKEY_FMTID, 5)
_PKEY_AppUserModel_RelaunchCommand = _PROPERTYKEY(_PKEY_FMTID, 2)
_PKEY_AppUserModel_RelaunchDisplayNameResource = _PROPERTYKEY(_PKEY_FMTID, 4)
_PKEY_AppUserModel_RelaunchIconResource = _PROPERTYKEY(_PKEY_FMTID, 3)

class _PROPVARIANT(ctypes.Structure):
    _fields_ = [
        ("vt", ctypes.c_ushort),
        ("wReserved1", wintypes.WORD),
        ("wReserved2", wintypes.WORD),
        ("wReserved3", wintypes.WORD),
        ("pwszVal", wintypes.LPWSTR),
        ("padding", wintypes.DWORD * 2)
    ]

class _IPropertyStoreVtbl(ctypes.Structure):
    pass

class _IPropertyStore(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_IPropertyStoreVtbl))]

_STDMETHOD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p)
_SETVALUEMETHOD = ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_PROPERTYKEY), ctypes.c_void_p)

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

_CLSID_ShellLink = _GUID(0x00021401, 0, 0, (wintypes.BYTE * 8)(0xc0, 0, 0, 0, 0, 0, 0, 0x46))
_IID_IShellLinkW = _GUID(0x000214F9, 0, 0, (wintypes.BYTE * 8)(0xc0, 0, 0, 0, 0, 0, 0, 0x46))
_IID_IPersistFile = _GUID(0x0000010b, 0, 0, (wintypes.BYTE * 8)(0xc0, 0, 0, 0, 0, 0, 0, 0x46))

class _IShellLinkWVtbl(ctypes.Structure):
    pass

class _IShellLinkW(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_IShellLinkWVtbl))]

_IShellLinkWVtbl._fields_ = [
    ("QueryInterface", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, ctypes.POINTER(_GUID), ctypes.c_void_p)),
    ("AddRef", _STDMETHOD),
    ("Release", _STDMETHOD),
    ("GetPath", _STDMETHOD),
    ("GetIDList", _STDMETHOD),
    ("SetIDList", _STDMETHOD),
    ("GetDescription", _STDMETHOD),
    ("SetDescription", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)),
    ("GetWorkingDirectory", _STDMETHOD),
    ("SetWorkingDirectory", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)),
    ("GetArguments", _STDMETHOD),
    ("SetArguments", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)),
    ("GetHotkey", _STDMETHOD),
    ("SetHotkey", _STDMETHOD),
    ("GetShowCmd", _STDMETHOD),
    ("SetShowCmd", _STDMETHOD),
    ("GetIconLocation", _STDMETHOD),
    ("SetIconLocation", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, ctypes.c_int)),
    ("SetRelativePath", _STDMETHOD),
    ("Resolve", _STDMETHOD),
    ("SetPath", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR)),
]

class _IPersistFileVtbl(ctypes.Structure):
    pass

class _IPersistFile(ctypes.Structure):
    _fields_ = [("lpVtbl", ctypes.POINTER(_IPersistFileVtbl))]

_IPersistFileVtbl._fields_ = [
    ("QueryInterface", _STDMETHOD),
    ("AddRef", _STDMETHOD),
    ("Release", _STDMETHOD),
    ("GetClassID", _STDMETHOD),
    ("IsDirty", _STDMETHOD),
    ("Load", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.DWORD)),
    ("Save", ctypes.WINFUNCTYPE(ctypes.c_long, ctypes.c_void_p, wintypes.LPCWSTR, wintypes.BOOL)),
    ("SaveCompleted", _STDMETHOD),
    ("GetCurFile", _STDMETHOD),
]

def ensure_start_menu_shortcut(aumid, icon_path=None, app_name="Any Downloader"):
    if sys.platform != "win32":
        return
    try:
        ole32 = ctypes.windll.ole32
        shell32 = ctypes.windll.shell32
        shlwapi = ctypes.windll.shlwapi

        appdata = os.environ.get("APPDATA")
        if not appdata:
            return
        programs = os.path.join(appdata, "Microsoft", "Windows", "Start Menu", "Programs")
        os.makedirs(programs, exist_ok=True)
        shortcut_path = os.path.join(programs, f"{app_name}.lnk")

        abs_icon = os.path.abspath(icon_path) if icon_path and os.path.exists(icon_path) else None
        target_exe = sys.executable
        args = "" if getattr(sys, 'frozen', False) else f'"{os.path.abspath(__file__)}"'
        work_dir = os.path.dirname(os.path.abspath(__file__))

        ole32.CoInitialize(None)

        p_sl = ctypes.POINTER(_IShellLinkW)()
        hr = ole32.CoCreateInstance(ctypes.byref(_CLSID_ShellLink), None, 1, ctypes.byref(_IID_IShellLinkW), ctypes.byref(p_sl))
        if hr != 0 or not p_sl:
            return

        sl = p_sl.contents
        sl_vtbl = sl.lpVtbl.contents

        sl_vtbl.SetPath(p_sl, target_exe)
        if args:
            sl_vtbl.SetArguments(p_sl, args)
        sl_vtbl.SetWorkingDirectory(p_sl, work_dir)
        if abs_icon:
            sl_vtbl.SetIconLocation(p_sl, abs_icon, 0)
        sl_vtbl.SetDescription(p_sl, app_name)

        # Bind AUMID to the shortcut
        p_ps = ctypes.POINTER(_IPropertyStore)()
        qi_hr = sl_vtbl.QueryInterface(p_sl, ctypes.byref(_IID_IPropertyStore), ctypes.byref(p_ps))
        if qi_hr == 0 and p_ps:
            ps = p_ps.contents
            ps_vtbl = ps.lpVtbl.contents
            pv = _PROPVARIANT()
            p_str = wintypes.LPWSTR()
            if shlwapi.SHStrDupW(str(aumid), ctypes.byref(p_str)) == 0:
                pv.vt = 31
                pv.pwszVal = p_str
                ps_vtbl.SetValue(p_ps, ctypes.byref(_PKEY_AppUserModel_ID), ctypes.byref(pv))
                ps_vtbl.Commit(p_ps)
                ole32.PropVariantClear(ctypes.byref(pv))
            ps_vtbl.Release(p_ps)

        # Save the shortcut
        p_pf = ctypes.POINTER(_IPersistFile)()
        qi_hr2 = sl_vtbl.QueryInterface(p_sl, ctypes.byref(_IID_IPersistFile), ctypes.byref(p_pf))
        if qi_hr2 == 0 and p_pf:
            pf = p_pf.contents
            pf_vtbl = pf.lpVtbl.contents
            pf_vtbl.Save(p_pf, shortcut_path, True)
            pf_vtbl.Release(p_pf)

        sl_vtbl.Release(p_sl)
        shell32.SHChangeNotify(0x08000000, 0, None, None)
    except Exception as e:
        print(f"[Shortcut] Setup error: {e}")

def register_aumid_in_registry(aumid, icon_path=None, app_name="Any Downloader"):
    if sys.platform != "win32":
        return
    try:
        import winreg
        key_path = rf"Software\Classes\AppUserModelId\{aumid}"
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key_path, 0, winreg.KEY_WRITE) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, app_name)
            if icon_path and os.path.exists(icon_path):
                abs_ico = os.path.abspath(icon_path)
                formatted_res = f"{abs_ico},0"
                winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, abs_ico)
                winreg.SetValueEx(key, "IconPath", 0, winreg.REG_SZ, abs_ico)
                winreg.SetValueEx(key, "IconResource", 0, winreg.REG_SZ, formatted_res)
    except Exception as e:
        print(f"[AUMID] Registry setup error: {e}")

def repair_implicit_app_shortcuts(icon_path):
    """
    Cleans and repairs any cached implicit taskbar shortcuts in
    %APPDATA%\\Microsoft\\Internet Explorer\\Quick Launch\\User Pinned\\ImplicitAppShortcuts
    that reference stale or deleted temporary paths (e.g. old PyInstaller _MEI directories).
    """
    if sys.platform != "win32" or not icon_path or not os.path.exists(icon_path):
        return
    try:
        implicit_dir = os.path.expandvars(r"%APPDATA%\Microsoft\Internet Explorer\Quick Launch\User Pinned\ImplicitAppShortcuts")
        if not os.path.isdir(implicit_dir):
            return

        abs_ico = os.path.abspath(icon_path)
        ico_formatted = f"{abs_ico},0"

        for root, dirs, files in os.walk(implicit_dir):
            for file in files:
                if file.endswith(".lnk") and "Any Downloader" in file:
                    lnk_path = os.path.join(root, file)
                    repaired = False
                    try:
                        import win32com.client
                        shell = win32com.client.Dispatch("WScript.Shell")
                        sc = shell.CreateShortcut(lnk_path)
                        curr_ico = getattr(sc, "IconLocation", "")
                        ico_file = curr_ico.split(",")[0].strip()
                        if not ico_file or not os.path.isfile(ico_file) or "_MEI" in ico_file:
                            sc.IconLocation = ico_formatted
                            sc.Save()
                            repaired = True
                    except Exception:
                        pass
                    if not repaired:
                        try:
                            # If corrupted or unable to update in-place, delete the stale cache so Windows regenerates it
                            os.remove(lnk_path)
                        except Exception:
                            pass
    except Exception as e:
        print(f"[Taskbar] Implicit shortcuts repair error: {e}")

def set_window_relaunch_properties(hwnd, aumid, relaunch_cmd=None, display_name=None, icon_res=None):
    if sys.platform != "win32":
        return False
    try:
        shell32 = ctypes.windll.shell32
        ole32 = ctypes.windll.ole32
        shlwapi = ctypes.windll.shlwapi

        ole32.CoInitialize(None)

        pps = ctypes.POINTER(_IPropertyStore)()
        hr = shell32.SHGetPropertyStoreForWindow(hwnd, ctypes.byref(_IID_IPropertyStore), ctypes.byref(pps))
        if hr != 0 or not pps:
            return False

        store = pps.contents
        vtbl = store.lpVtbl.contents

        def _make_prop(val):
            pv = _PROPVARIANT()
            p_str = wintypes.LPWSTR()
            if shlwapi.SHStrDupW(str(val), ctypes.byref(p_str)) == 0:
                pv.vt = 31  # VT_LPWSTR
                pv.pwszVal = p_str
            return pv

        try:
            if relaunch_cmd:
                pv = _make_prop(relaunch_cmd)
                vtbl.SetValue(pps, ctypes.byref(_PKEY_AppUserModel_RelaunchCommand), ctypes.byref(pv))
                ole32.PropVariantClear(ctypes.byref(pv))

            if display_name:
                pv = _make_prop(display_name)
                vtbl.SetValue(pps, ctypes.byref(_PKEY_AppUserModel_RelaunchDisplayNameResource), ctypes.byref(pv))
                ole32.PropVariantClear(ctypes.byref(pv))

            if icon_res:
                formatted_icon = str(icon_res)
                if "," not in formatted_icon:
                    formatted_icon = f"{os.path.abspath(formatted_icon)},0"
                pv = _make_prop(formatted_icon)
                vtbl.SetValue(pps, ctypes.byref(_PKEY_AppUserModel_RelaunchIconResource), ctypes.byref(pv))
                ole32.PropVariantClear(ctypes.byref(pv))

            if aumid:
                pv = _make_prop(aumid)
                vtbl.SetValue(pps, ctypes.byref(_PKEY_AppUserModel_ID), ctypes.byref(pv))
                ole32.PropVariantClear(ctypes.byref(pv))

            vtbl.Commit(pps)
            return True
        finally:
            vtbl.Release(pps)
    except Exception as e:
        print(f"[PropertyStore] Error: {e}")
        return False

def apply_native_window_styling(window_title="Any Downloader", icon_path=None, dark=True, bg_color=None, text_color=None):
    if sys.platform != "win32":
        return

    icon_path = icon_path or get_persistent_icon_path()

    def _worker():
        import time
        user32 = ctypes.windll.user32
        dwmapi = ctypes.windll.dwmapi
        shell32 = ctypes.windll.shell32
        
        hwnd = None
        for _ in range(60):
            hwnd = user32.FindWindowW("FLUTTER_RUNNER_WIN32_WINDOW", window_title)
            if not hwnd:
                hwnd = user32.FindWindowW(None, window_title)
            if not hwnd:
                hwnd = user32.FindWindowW("FLUTTER_RUNNER_WIN32_WINDOW", None)
            if hwnd:
                break
            time.sleep(0.08)

        if not hwnd:
            return

        try:
            user32.SetWindowTextW(hwnd, window_title)
        except Exception:
            pass

        # 1. Windows 10/11 title bar dark mode
        try:
            val = ctypes.c_int(1 if dark else 0)
            if dwmapi.DwmSetWindowAttribute(hwnd, 20, ctypes.byref(val), ctypes.sizeof(val)) != 0:
                dwmapi.DwmSetWindowAttribute(hwnd, 19, ctypes.byref(val), ctypes.sizeof(val))
        except Exception:
            pass

        # 1b. Windows 11 title bar exact caption and text color matching
        try:
            from src.ui.theme import AppTheme
            hex_bg = bg_color or AppTheme.BACKGROUND
            hex_txt = text_color or AppTheme.TEXT_PRIMARY

            def _to_colorref(hex_str):
                if not hex_str:
                    return None
                s = str(hex_str).lstrip('#')
                if len(s) == 6:
                    r = int(s[0:2], 16)
                    g = int(s[2:4], 16)
                    b = int(s[4:6], 16)
                    return (b << 16) | (g << 8) | r
                return None

            c_bg = _to_colorref(hex_bg)
            if c_bg is not None:
                bg_val = ctypes.c_uint32(c_bg)
                DWMWA_CAPTION_COLOR = 35
                dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_CAPTION_COLOR, ctypes.byref(bg_val), ctypes.sizeof(bg_val))

            c_txt = _to_colorref(hex_txt)
            if c_txt is not None:
                txt_val = ctypes.c_uint32(c_txt)
                DWMWA_TEXT_COLOR = 36
                dwmapi.DwmSetWindowAttribute(hwnd, DWMWA_TEXT_COLOR, ctypes.byref(txt_val), ctypes.sizeof(txt_val))

            # Force non-client area frame to repaint immediately
            SWP_NOMOVE = 0x0002
            SWP_NOSIZE = 0x0001
            SWP_NOZORDER = 0x0004
            SWP_FRAMECHANGED = 0x0020
            user32.SetWindowPos(hwnd, 0, 0, 0, 0, 0, SWP_NOMOVE | SWP_NOSIZE | SWP_NOZORDER | SWP_FRAMECHANGED)
        except Exception as e:
            print(f"[NativeStyling] Caption color error: {e}")

        # 2. Native Win32 window icons (Titlebar small icon + Taskbar big icon)
        if icon_path and os.path.exists(icon_path):
            try:
                abs_icon = os.path.abspath(icon_path)
                WM_SETICON = 0x0080
                ICON_SMALL = 0
                ICON_BIG = 1
                IMAGE_ICON = 1
                LR_LOADFROMFILE = 0x0010

                # Configure 64-bit function prototypes for ctypes safety
                user32.LoadImageW.argtypes = [
                    wintypes.HINSTANCE, wintypes.LPCWSTR, wintypes.UINT,
                    ctypes.c_int, ctypes.c_int, wintypes.UINT
                ]
                user32.LoadImageW.restype = wintypes.HANDLE

                SetClassLongPtrW = getattr(user32, "SetClassLongPtrW", getattr(user32, "SetClassLongW", None))
                if SetClassLongPtrW:
                    SetClassLongPtrW.argtypes = [wintypes.HWND, ctypes.c_int, ctypes.c_void_p]
                    SetClassLongPtrW.restype = ctypes.c_void_p

                user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]

                # Match system scaling metrics for high-DPI clarity
                cx_sm = user32.GetSystemMetrics(49) or 16  # SM_CXSMICON
                cy_sm = user32.GetSystemMetrics(50) or 16  # SM_CYSMICON
                cx_lg = user32.GetSystemMetrics(11) or 32  # SM_CXICON
                cy_lg = user32.GetSystemMetrics(12) or 32  # SM_CYICON

                h_sm = user32.LoadImageW(None, abs_icon, IMAGE_ICON, cx_sm, cy_sm, LR_LOADFROMFILE)
                if h_sm:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_SMALL, h_sm)
                    if SetClassLongPtrW:
                        try:
                            SetClassLongPtrW(hwnd, -34, h_sm)  # GCLP_HICONSM
                        except Exception:
                            pass

                h_bg = user32.LoadImageW(None, abs_icon, IMAGE_ICON, cx_lg, cy_lg, LR_LOADFROMFILE)
                if h_bg:
                    user32.SendMessageW(hwnd, WM_SETICON, ICON_BIG, h_bg)
                    if SetClassLongPtrW:
                        try:
                            SetClassLongPtrW(hwnd, -14, h_bg)  # GCLP_HICON
                        except Exception:
                            pass
            except Exception as e:
                print(f"[NativeStyling] Window icon error: {e}")

        # 3. Taskbar Jump List & AppUserModelID properties
        try:
            is_msix = bool(get_msix_aumid())
            aumid = get_app_user_model_id()
            if not is_msix:
                register_aumid_in_registry(aumid, icon_path, app_name=window_title)
                repair_implicit_app_shortcuts(icon_path)
                ensure_start_menu_shortcut(aumid, icon_path, app_name=window_title)
                relaunch_cmd = sys.executable if getattr(sys, 'frozen', False) else f'"{sys.executable}" "{os.path.abspath(__file__)}"'
                formatted_icon = f"{os.path.abspath(icon_path)},0" if icon_path and os.path.exists(icon_path) else None
                set_window_relaunch_properties(
                    hwnd,
                    aumid=aumid,
                    relaunch_cmd=relaunch_cmd,
                    display_name=window_title,
                    icon_res=formatted_icon
                )
            else:
                # Packaged MSIX apps: Bind window to package AUMID.
                # Windows Shell natively resolves the taskbar and jump list icon from package manifest and PRI.
                # Do NOT set unpackaged relaunch commands/icons, which break shell resolution.
                set_window_relaunch_properties(hwnd, aumid=aumid)
            # Invalidate shell icon caches so the Taskbar reflects the updated icon immediately
            shell32.SHChangeNotify(0x08000000, 0, None, None)
        except Exception as e:
            print(f"[NativeStyling] Property store error: {e}")

    threading.Thread(target=_worker, daemon=True).start()

configure_flet_runtime()


# Ensure repository root is on sys.path
sys.path.append(os.path.dirname(os.path.abspath(__file__)))

from src.ui.theme import AppTheme
from src.ui.main_view import MainView
from src.ui.title_bar import CustomTitleBar
from src.backend.settings import SettingsManager

tray_icon = None

def setup_tray(page: ft.Page):
    import pystray
    from PIL import Image
    import os
    import threading
    
    def on_show(icon, item):
        page.pubsub.send_all("show_window")
        
    def on_exit(icon, item):
        page.pubsub.send_all("exit_app")
        def _cleanup():
            try:
                icon.stop()
            except:
                pass
        threading.Thread(target=_cleanup, daemon=True).start()
        
    menu = pystray.Menu(
        pystray.MenuItem('Show Any Downloader', on_show, default=True),
        pystray.MenuItem('Exit', on_exit)
    )
    
    image = Image.new('RGB', (64, 64), color='red')
    
    # Resolve assets dir for PyInstaller
    if getattr(sys, 'frozen', False):
        assets_dir = os.path.join(sys._MEIPASS, "assets")
    else:
        assets_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "assets"))
        
    icon_path = os.path.join(assets_dir, "icon.png")
    if os.path.exists(icon_path):
        image = Image.open(icon_path)
        
    global tray_icon
    tray_icon = pystray.Icon("any_downloader", image, "Any Downloader", menu)
    tray_icon.run()

def minimize_to_tray(page: ft.Page):
    page.window.visible = False
    page.update()

async def main(page: ft.Page):
    global _active_page
    _active_page = page

    def _safe_destroy_window():
        try:
            page.run_task(page.window.destroy)
        except Exception:
            try:
                page.window.destroy()
            except Exception:
                pass

    # Setup thread-safe pubsub receiver for tray events
    def on_tray_message(msg):
        if msg == "show_window":
            page.window.visible = True
            page.update()
            page.window.minimized = False
            page.window.focused = True
            try:
                page.run_task(page.window.to_front)
            except Exception:
                pass
            page.update()
        elif msg == "exit_app":
            page.window.on_event = None
            page.window.prevent_close = False
            _safe_destroy_window()
            
            # Allow time for Flet to gracefully close flet.exe process
            def _fallback():
                import time
                time.sleep(1.0)
                kill_child_flet()
                import os
                os._exit(0)
            threading.Thread(target=_fallback, daemon=True).start()
            
    page.pubsub.subscribe(on_tray_message)
    settings = SettingsManager()
    AppTheme.apply()  # Load saved theme (dark/light) before building UI

    if getattr(sys, 'frozen', False):
        assets_dir = os.path.join(sys._MEIPASS, "assets")
    else:
        assets_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "assets"))
    icon_ico_path = get_persistent_icon_path()

    page.title = "Any Downloader"
    page.window.icon = "icon.ico"
    page.window.brightness = ft.Brightness.DARK if AppTheme.MODE == 'dark' else ft.Brightness.LIGHT
    page.width = 900
    page.height = 700
    page.theme = AppTheme.get_theme()
    page.theme_mode = ft.ThemeMode.LIGHT if AppTheme.MODE == 'light' else ft.ThemeMode.DARK
    page.bgcolor = AppTheme.BACKGROUND
    page.window.bgcolor = AppTheme.BACKGROUND
    page.padding = 0
    page.window.prevent_close = True
    page.window.title_bar_hidden = False
    page.window.visible = False

    apply_native_window_styling("Any Downloader", icon_ico_path, dark=(AppTheme.MODE == 'dark'))

    # Start tray icon immediately
    threading.Thread(target=setup_tray, args=(page,), daemon=True).start()

    def force_exit_app():
        def _cleanup():
            try:
                from src.backend.cookie_manager import CookieManager
                CookieManager.close_active_login_windows()
            except Exception:
                pass
            global tray_icon
            if tray_icon:
                try:
                    tray_icon.stop()
                except Exception:
                    pass
            _safe_destroy_window()
            import time
            time.sleep(1.0)  # Wait for flet.exe to gracefully exit
            kill_child_flet()
            try:
                import tempfile
                pf = os.path.join(tempfile.gettempdir(), "any_downloader_app.port")
                if os.path.exists(pf):
                    os.remove(pf)
            except Exception:
                pass
            import os
            os._exit(0)
        threading.Thread(target=_cleanup, daemon=True).start()

    def handle_close_action(action, remember):
        if remember:
            settings.set('ask_on_close', False)
            settings.set('close_behavior', action)
            settings.save()
            
            # Force the SettingsView to update immediately if it's currently open
            for ctrl in page.controls:
                if hasattr(ctrl, 'settings_view') and getattr(ctrl, 'settings_view', None):
                    ctrl.settings_view.sync_from_settings()
            
        if action == "tray":
            minimize_to_tray(page)
        elif action == "exit":
            page.window.on_event = None
            page.window.prevent_close = False
            page.window.visible = False
            page.update()
            force_exit_app()

    close_icon = ft.Icon(ft.Icons.EXIT_TO_APP_ROUNDED, color=AppTheme.PRIMARY, size=22)
    close_title_text = ft.Text("Close Application", weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY, size=18)
    prompt_text = ft.Text("Do you want to minimize to the system tray or exit the application?", color=AppTheme.TEXT_SECONDARY, size=14)

    remember_checkbox = ft.Checkbox(
        label="Remember my choice",
        value=False,
        active_color=AppTheme.PRIMARY,
        check_color=ft.Colors.WHITE,
        label_style=ft.TextStyle(color=AppTheme.TEXT_SECONDARY, size=13),
    )
    
    def on_minimize(e):
        close_dialog.open = False
        page.update()
        import time
        time.sleep(0.1)  # allow dialog to close before hiding window
        handle_close_action("tray", remember_checkbox.value)
        
    def on_exit(e):
        close_dialog.open = False
        page.update()
        handle_close_action("exit", remember_checkbox.value)
        
    def on_cancel(e):
        close_dialog.open = False
        page.update()

    cancel_btn = ft.TextButton("Cancel", on_click=on_cancel, style=ft.ButtonStyle(color=AppTheme.TEXT_SECONDARY))
    exit_btn = ft.TextButton("Exit App", on_click=on_exit, icon=ft.Icons.POWER_SETTINGS_NEW_ROUNDED, style=ft.ButtonStyle(color=AppTheme.ERROR))
    minimize_btn = ft.FilledButton(
        "Minimize to Tray",
        icon=ft.Icons.MOVE_TO_INBOX_ROUNDED,
        style=ft.ButtonStyle(
            bgcolor=AppTheme.PRIMARY,
            color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=8),
        ),
        on_click=on_minimize,
    )

    close_dialog = ft.AlertDialog(
        modal=True,
        title=ft.Row([close_icon, close_title_text], spacing=10),
        content=ft.Container(
            content=ft.Column([
                prompt_text,
                ft.Container(height=4),
                remember_checkbox
            ], tight=True, spacing=10),
            width=460,
        ),
        bgcolor=AppTheme.SURFACE,
        shape=ft.RoundedRectangleBorder(radius=12),
        actions=[
            cancel_btn,
            exit_btn,
            minimize_btn,
        ],
        actions_alignment=ft.MainAxisAlignment.END,
    )
    
    page.overlay.append(close_dialog)

    def request_close(e=None):
        ask_on_close = settings.get('ask_on_close', True)
        close_behavior = settings.get('close_behavior', 'prompt')
        
        if not ask_on_close:
            if close_behavior == 'tray':
                minimize_to_tray(page)
            else:
                page.window.on_event = None
                page.window.prevent_close = False
                page.window.visible = False
                page.update()
                force_exit_app()
            return
            
        print("Showing close dialog...")
        close_dialog.bgcolor = AppTheme.SURFACE
        close_icon.color = AppTheme.PRIMARY
        close_title_text.color = AppTheme.TEXT_PRIMARY
        prompt_text.color = AppTheme.TEXT_SECONDARY
        remember_checkbox.active_color = AppTheme.PRIMARY
        remember_checkbox.label_style = ft.TextStyle(color=AppTheme.TEXT_SECONDARY, size=13)
        cancel_btn.style = ft.ButtonStyle(color=AppTheme.TEXT_SECONDARY)
        exit_btn.style = ft.ButtonStyle(color=AppTheme.ERROR)
        minimize_btn.style = ft.ButtonStyle(
            bgcolor=AppTheme.PRIMARY,
            color=ft.Colors.WHITE,
            shape=ft.RoundedRectangleBorder(radius=8),
        )
        remember_checkbox.value = False
        close_dialog.open = True
        page.update()
    page.custom_title_bar = None

    def window_event(e):
        event_val = str(getattr(e, "type", getattr(e, "data", ""))).lower()
        print(f"[WINDOW EVENT] data={getattr(e, 'data', None)} type={getattr(e, 'type', None)} event_val={event_val}")
        
        if "close" in event_val:
            request_close()
            return

    page.window.on_event = window_event

    from src.backend.ffmpeg_manager import is_ffmpeg_available, download_ffmpeg

    if is_ffmpeg_available():
        main_view = MainView(page)
        page.add(main_view)

        # Scheduled backend engine update check & auto-update (daily, weekly, monthly)
        def _check_engine_updates_startup():
            try:
                import time
                from src.backend.engine_manager import should_check_for_updates, check_and_auto_update_engines
                if should_check_for_updates():
                    started_at = time.time()
                    results = check_and_auto_update_engines()
                    auto_updated = results.get('auto_updated', False)
                    has_updates = results.get('has_updates', False)

                    if auto_updated or has_updates:
                        remaining = 2.5 - (time.time() - started_at)
                        if remaining > 0:
                            time.sleep(remaining)  # Wait for UI to fully mount

                        def show_banner():
                            if hasattr(main_view, 'settings_view'):
                                main_view.settings_view.refresh_engine_status()

                            if auto_updated and results.get('update_success'):
                                upgraded = results.get('upgraded') or []
                                icon = ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=AppTheme.SUCCESS)
                                msg_text = f"Auto-updated backend engines: {', '.join(upgraded)}."
                            elif auto_updated:
                                upgrades = [k for k, v in results['engines'].items() if v.get('update_available')]
                                icon = ft.Icon(ft.Icons.UPGRADE_ROUNDED, color=AppTheme.PRIMARY)
                                msg_text = f"Engine update available for {', '.join(upgrades)}, but auto-update failed. Check Settings > Advanced."
                            else:
                                upgrades = [k for k, v in results['engines'].items() if v.get('update_available')]
                                icon = ft.Icon(ft.Icons.UPGRADE_ROUNDED, color=AppTheme.PRIMARY)
                                msg_text = f"Engine update available for {', '.join(upgrades)}! Check Settings > Advanced."

                            sb = ft.SnackBar(
                                content=ft.Row([
                                    icon,
                                    ft.Text(msg_text, color=AppTheme.TEXT_PRIMARY),
                                ], spacing=10),
                                bgcolor=AppTheme.SURFACE_VARIANT,
                                duration=6000,
                            )
                            page.overlay.append(sb)
                            sb.open = True
                            page.update()

                        if hasattr(page, 'run_thread') and page.run_thread:
                            page.run_thread(show_banner)
                        else:
                            show_banner()
            except Exception as e:
                print(f"[Main] Engine startup check error: {e}")

        threading.Thread(target=_check_engine_updates_startup, daemon=True).start()
    else:
        progress_bar = ft.ProgressBar(width=400, color=AppTheme.PRIMARY, bgcolor=AppTheme.SURFACE_VARIANT, value=0)
        status_text = ft.Text("Checking dependencies...", size=14, color=AppTheme.TEXT_SECONDARY)
        
        loading_view = ft.Container(
            content=ft.Column(
                [
                    ft.ProgressRing(width=48, height=48, color=AppTheme.PRIMARY, stroke_width=4),
                    ft.Text("First Time Setup", size=24, weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY),
                    ft.Text("Downloading media conversion tools (FFmpeg).\nThis is a one-time process and keeps the app lightweight.", 
                            text_align=ft.TextAlign.CENTER, color=AppTheme.TEXT_SECONDARY),
                    ft.Container(height=20),
                    progress_bar,
                    status_text
                ],
                horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                alignment=ft.MainAxisAlignment.CENTER,
            ),
            expand=True,
        )
        page.add(loading_view)
        
        def update_progress(percent, text):
            progress_bar.value = percent / 100.0 if percent > 0 else None
            status_text.value = text
            page.update()
            
        def download_task():
            try:
                download_ffmpeg(update_progress)
                
                def exit_app(e):
                    force_exit_app()
                    
                restart_btn = ft.FilledButton(
                    "Exit Application",
                    icon=ft.Icons.EXIT_TO_APP_ROUNDED,
                    bgcolor=AppTheme.PRIMARY,
                    color=ft.Colors.WHITE,
                    on_click=exit_app,
                    height=45
                )
                
                page.controls.clear()
                restart_view = ft.Container(
                    content=ft.Column(
                        [
                            ft.Icon(ft.Icons.CHECK_CIRCLE_ROUNDED, color=AppTheme.SUCCESS, size=64),
                            ft.Text("Setup Complete!", size=28, weight=ft.FontWeight.BOLD, color=AppTheme.TEXT_PRIMARY),
                            ft.Text("FFmpeg has been installed successfully.\nPlease manually restart the application to apply the changes.", 
                                    text_align=ft.TextAlign.CENTER, color=AppTheme.TEXT_SECONDARY, size=16),
                            ft.Container(height=20),
                            restart_btn
                        ],
                        horizontal_alignment=ft.CrossAxisAlignment.CENTER,
                        alignment=ft.MainAxisAlignment.CENTER,
                    ),
                    expand=True,
                )
                page.add(restart_view)
                page.update()
            except Exception as e:
                status_text.value = f"Failed to download FFmpeg: {e}\nPlease restart the app or install FFmpeg manually."
                status_text.color = ft.Colors.ERROR
                progress_bar.color = ft.Colors.ERROR
                progress_bar.value = 1.0
                page.update()
                
        threading.Thread(target=download_task, daemon=True).start()

    try:
        await page.window.wait_until_ready_to_show()
    except Exception:
        pass
    page.window.visible = True
    page.update()
    apply_native_window_styling("Any Downloader", icon_ico_path, dark=(AppTheme.MODE == 'dark'))
if __name__ == "__main__":
    if len(sys.argv) >= 4 and sys.argv[1] == "--cookie-browser":
        from src.backend.cookie_browser import run_browser
        run_browser(sys.argv[2], sys.argv[3])
        sys.exit(0)

    if not init_single_instance():
        sys.exit(0)

    # Redirect stdout/stderr to log file ONLY when packaged as an executable.
    # In development mode (python main.py), print everything directly to the terminal.
    if getattr(sys, 'frozen', False):
        temp_dir = os.path.join(os.path.dirname(os.path.abspath(__file__)), "temp")
        os.makedirs(temp_dir, exist_ok=True)
        log_path = os.path.join(temp_dir, "any_downloader_debug.log")
        sys.stdout = open(log_path, "w", encoding="utf-8", buffering=1)
        sys.stderr = sys.stdout
        print("Any Downloader Debug Log Started")

    # Install in-memory log capture ring buffer for in-app bug report system
    try:
        from src.backend.bug_report import install_log_capture
        install_log_capture()
    except Exception:
        pass
    
    # Resolve assets dir for PyInstaller
    if getattr(sys, 'frozen', False):
        assets_dir = os.path.join(sys._MEIPASS, "assets")
    else:
        assets_dir = os.path.abspath(os.path.join(os.path.dirname(__file__), "assets"))
        
    print(f"Assets dir resolved to: {assets_dir}")
    print(f"Does icon.png exist? {os.path.exists(os.path.join(assets_dir, 'icon.png'))}")
    
    ft.run(main, assets_dir=assets_dir, view=ft.AppView.FLET_APP_HIDDEN)
