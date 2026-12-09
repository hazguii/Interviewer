"""Small macOS integrations (via PyObjC). Everything fails soft: the app works without them."""
from __future__ import annotations

import subprocess


def set_app_name(name: str) -> None:
    """Menu bar / Dock name when launched through the Python interpreter."""
    try:
        from Foundation import NSBundle
        info = NSBundle.mainBundle().localizedInfoDictionary() or NSBundle.mainBundle().infoDictionary()
        if info is not None:
            info["CFBundleName"] = name
    except Exception:
        pass


def hide_from_screen_capture(widget, hidden: bool = True) -> bool:
    """Exclude a window from screenshots and screen sharing (NSWindow.sharingType = none).
    Screen-sharing apps then show an empty area instead of this window."""
    from PySide6.QtGui import QGuiApplication
    if QGuiApplication.platformName() != "cocoa":  # winId() is an NSView* only on the macOS platform
        return False
    try:
        import objc
        from AppKit import NSWindowSharingNone, NSWindowSharingReadOnly
        view = objc.objc_object(c_void_p=int(widget.winId()))
        window = view.window()
        if window is None:
            return False
        window.setSharingType_(NSWindowSharingNone if hidden else NSWindowSharingReadOnly)
        return True
    except Exception:
        return False


def notify(title: str, message: str) -> None:
    def esc(s: str) -> str:
        return s.replace("\\", "\\\\").replace('"', '\\"')
    subprocess.Popen(["osascript", "-e", f'display notification "{esc(message)}" with title "{esc(title)}"'],
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)


def reveal_in_finder(path) -> None:
    subprocess.Popen(["open", "-R", str(path)])


def open_file(path) -> None:
    subprocess.Popen(["open", str(path)])
