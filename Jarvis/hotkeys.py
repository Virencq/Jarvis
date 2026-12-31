"""Global Windows hotkeys using pure Win32 RegisterHotKey (zero extra dependencies)."""

from __future__ import annotations

import ctypes
import sys
import threading
from collections.abc import Callable

IS_WIN = sys.platform == "win32"

MOD_ALT = 0x0001
MOD_CONTROL = 0x0002
MOD_NOREPEAT = 0x4000
WM_HOTKEY = 0x0312
WM_QUIT = 0x0012

_VK_J = 0x4A
_VK_S = 0x53

HOTKEY_TALK = 1
HOTKEY_STOP = 2


class GlobalHotkeys:
    """Background Win32 message loop for Ctrl+Alt+J (talk) and Ctrl+Alt+S (stop)."""

    def __init__(
        self,
        *,
        on_talk: Callable[[], None] | None = None,
        on_stop: Callable[[], None] | None = None,
    ) -> None:
        self._on_talk = on_talk
        self._on_stop = on_stop
        self._thread: threading.Thread | None = None
        self._thread_id: int = 0
        self._ready = threading.Event()

    def start(self) -> bool:
        if not IS_WIN or self._thread is not None:
            return False
        self._thread = threading.Thread(target=self._run, daemon=True, name="jarvis-hotkeys")
        self._thread.start()
        self._ready.wait(timeout=1.5)
        return self._thread_id != 0

    def stop(self) -> None:
        if IS_WIN and self._thread_id:
            ctypes.windll.user32.PostThreadMessageW(self._thread_id, WM_QUIT, 0, 0)
        self._thread_id = 0
        self._thread = None

    def _run(self) -> None:
        user32 = ctypes.windll.user32
        kernel32 = ctypes.windll.kernel32
        self._thread_id = int(kernel32.GetCurrentThreadId())
        mods = MOD_CONTROL | MOD_ALT | MOD_NOREPEAT
        if self._on_talk:
            user32.RegisterHotKey(None, HOTKEY_TALK, mods, _VK_J)
        if self._on_stop:
            user32.RegisterHotKey(None, HOTKEY_STOP, mods, _VK_S)
        self._ready.set()

        from ctypes import wintypes

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                if msg.message == WM_HOTKEY:
                    if msg.wParam == HOTKEY_TALK and self._on_talk:
                        self._on_talk()
                    elif msg.wParam == HOTKEY_STOP and self._on_stop:
                        self._on_stop()
        finally:
            if self._on_talk:
                user32.UnregisterHotKey(None, HOTKEY_TALK)
            if self._on_stop:
                user32.UnregisterHotKey(None, HOTKEY_STOP)
