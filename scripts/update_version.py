import os
import re
import sys


def _normalize_version(raw: str):
    cleaned = raw.strip().lstrip("vV").strip()
    if not cleaned:
        raise ValueError("Version string cannot be empty.")
    parts = cleaned.split(".")
    if not (1 <= len(parts) <= 4) or not all(p.isdigit() for p in parts):
        raise ValueError(
            f"Invalid version '{raw}'. Use numeric components like 2.0.1 or 2.0.1.0."
        )
    ui_version = ".".join(parts)
    win_parts = list(parts)
    while len(win_parts) < 4:
        win_parts.append("0")
    win_version = ".".join(win_parts[:4])
    return ui_version, win_version


def _read_current_win_version(script_dir: str) -> str:
    msix_path = os.path.join(script_dir, "build_msix.ps1")
    if os.path.exists(msix_path):
        with open(msix_path, "r", encoding="utf-8") as f:
            m = re.search(r'^\$DefaultVersion\s*=\s*"([^"]+)"|^\$Version\s*=\s*"([^"]+)"', f.read(), re.MULTILINE)
            if m:
                val = m.group(1) or m.group(2)
                if val:
                    return val
    return "2.0.0.0"


def main():
    script_dir = os.path.dirname(os.path.abspath(__file__))
    repo_root = os.path.abspath(os.path.join(script_dir, ".."))

    if len(sys.argv) >= 2 and sys.argv[1].strip() == "--print-win":
        print(_read_current_win_version(script_dir))
        return

    if len(sys.argv) < 2:
        print("Usage: python update_version.py <new_version>")
        print("Example: python update_version.py 2.0.1")
        sys.exit(1)

    try:
        ui_version, win_version = _normalize_version(sys.argv[1])
    except ValueError as err:
        print(f"Error: {err}")
        sys.exit(1)

    print(f"Updating version to UI: {ui_version}, Windows/MSIX: {win_version}")

    # 1. Update src/ui/about_view.py
    about_path = os.path.join(repo_root, "src", "ui", "about_view.py")
    if os.path.exists(about_path):
        with open(about_path, "r", encoding="utf-8") as f:
            content = f.read()
        content = re.sub(
            r'version = ft\.Text\("Version [^"]+",',
            f'version = ft.Text("Version {ui_version}",',
            content,
        )
        with open(about_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Updated {about_path}")
    else:
        print(f"Warning: Could not find {about_path}")

    # 2. Update src/backend/bug_report.py
    bug_report_path = os.path.join(repo_root, "src", "backend", "bug_report.py")
    if os.path.exists(bug_report_path):
        with open(bug_report_path, "r", encoding="utf-8") as f:
            content = f.read()
        content = re.sub(
            r'APP_VERSION\s*=\s*"[^"]+"',
            f'APP_VERSION = "{ui_version}"',
            content,
        )
        with open(bug_report_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Updated {bug_report_path}")

    # 3. Update build_msix.ps1 default version
    msix_path = os.path.join(script_dir, "build_msix.ps1")
    if os.path.exists(msix_path):
        with open(msix_path, "r", encoding="utf-8") as f:
            content = f.read()
        content = re.sub(
            r'^\$DefaultVersion\s*=\s*"[^"]+"',
            f'$DefaultVersion = "{win_version}"',
            content,
            flags=re.MULTILINE,
        )
        content = re.sub(
            r'^\$Version\s*=\s*"[^"]+"',
            f'$Version = "{win_version}"',
            content,
            flags=re.MULTILINE,
        )
        with open(msix_path, "w", encoding="utf-8") as f:
            f.write(content)
        print(f"Updated {msix_path}")
    else:
        print(f"Warning: Could not find {msix_path}")

    print("Version update complete!")


if __name__ == "__main__":
    main()
