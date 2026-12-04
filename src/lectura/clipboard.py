"""Cross-platform Unicode clipboard helper using stdlib Win32 ctypes on Windows."""

from __future__ import annotations

import ctypes
import shutil
import subprocess
import sys

_CF_UNICODETEXT = 13
_GMEM_MOVEABLE = 0x0002


class ClipboardUnavailableError(RuntimeError):
    """Raised when no system clipboard backend is accessible."""


def read_clipboard() -> str:
    """Read UTF-16LE/UTF-8 text cleanly from the OS clipboard."""
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        if not user32.OpenClipboard(None):
            raise ClipboardUnavailableError("Failed to open Windows clipboard.")
        try:
            if not user32.IsClipboardFormatAvailable(_CF_UNICODETEXT):
                return ""
            handle = user32.GetClipboardData(_CF_UNICODETEXT)
            if not handle:
                return ""
            locked = kernel32.GlobalLock(handle)
            if not locked:
                raise ClipboardUnavailableError("Failed to lock Windows clipboard memory.")
            try:
                return ctypes.wstring_at(locked)
            finally:
                kernel32.GlobalUnlock(handle)
        finally:
            user32.CloseClipboard()
    else:
        for cmd in (
            ["termux-clipboard-get"],
            ["pbpaste"],
            ["wl-paste", "--no-newline"],
            ["xclip", "-selection", "clipboard", "-o"],
            ["xsel", "--clipboard", "--output"],
        ):
            if shutil.which(cmd[0]):
                proc = subprocess.run(
                    cmd,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    check=True,
                )
                return proc.stdout
        raise ClipboardUnavailableError(
            "No clipboard tool found (tried termux-clipboard-get, pbpaste, wl-paste, "
            "xclip, xsel). Pass --file or --stdin instead."
        )


def write_clipboard(text: str) -> None:
    """Write Unicode text (preserving μg, ≥, ≤, →) cleanly to the OS clipboard."""
    if sys.platform == "win32":
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        buf = ctypes.create_unicode_buffer(text)
        byte_len = ctypes.sizeof(buf)
        handle = kernel32.GlobalAlloc(_GMEM_MOVEABLE, byte_len)
        if not handle:
            raise ClipboardUnavailableError("GlobalAlloc failed for Windows clipboard.")
        locked = kernel32.GlobalLock(handle)
        if not locked:
            kernel32.GlobalFree(handle)
            raise ClipboardUnavailableError("GlobalLock failed for Windows clipboard.")
        try:
            ctypes.memmove(locked, ctypes.addressof(buf), byte_len)
        finally:
            kernel32.GlobalUnlock(handle)

        if not user32.OpenClipboard(None):
            kernel32.GlobalFree(handle)
            raise ClipboardUnavailableError("Failed to open Windows clipboard for writing.")
        try:
            user32.EmptyClipboard()
            if not user32.SetClipboardData(_CF_UNICODETEXT, handle):
                kernel32.GlobalFree(handle)
                raise ClipboardUnavailableError("SetClipboardData(CF_UNICODETEXT) failed.")
        finally:
            user32.CloseClipboard()
    else:
        for cmd in (
            ["termux-clipboard-set"],
            ["pbcopy"],
            ["wl-copy"],
            ["xclip", "-selection", "clipboard", "-in"],
            ["xsel", "--clipboard", "--input"],
        ):
            if shutil.which(cmd[0]):
                subprocess.run(
                    cmd,
                    input=text,
                    text=True,
                    encoding="utf-8",
                    capture_output=True,
                    check=True,
                )
                return
        raise ClipboardUnavailableError(
            "No clipboard tool found (tried termux-clipboard-set, pbcopy, wl-copy, "
            "xclip, xsel). Write output with --out instead."
        )
