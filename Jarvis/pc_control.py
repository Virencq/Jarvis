"""Lightweight Windows PC control helpers for Jarvis (zero extra dependencies).

Uses only Python stdlib plus already-required `psutil` and `pyautogui`.
"""

from __future__ import annotations

import ctypes
import os
import shutil
import subprocess
import sys
import tempfile
from pathlib import Path

import psutil

IS_WIN = sys.platform == "win32"


def _pyautogui():
    import pyautogui

    return pyautogui


def _foreground_hwnd() -> int:
    if not IS_WIN:
        return 0
    return int(ctypes.windll.user32.GetForegroundWindow())


def window_action(action: str) -> str:
    """Control the active window: minimize, maximize, restore, close, snap left/right, desktop."""
    if not IS_WIN:
        return "Window controls are supported on Windows only."
    act = action.strip().lower()
    if act == "desktop":
        _pyautogui().hotkey("win", "d")
        return "Showing desktop."
    if act == "switch":
        _pyautogui().hotkey("alt", "tab")
        return "Switched window."
    if act == "snap left":
        _pyautogui().hotkey("win", "left")
        return "Snapped window left."
    if act == "snap right":
        _pyautogui().hotkey("win", "right")
        return "Snapped window right."

    hwnd = _foreground_hwnd()
    if not hwnd:
        return "No active window found."
    user32 = ctypes.windll.user32
    if act == "minimize":
        user32.ShowWindow(hwnd, 6)  # SW_MINIMIZE
        return "Window minimized."
    if act == "maximize":
        user32.ShowWindow(hwnd, 3)  # SW_MAXIMIZE
        return "Window maximized."
    if act == "restore":
        user32.ShowWindow(hwnd, 9)  # SW_RESTORE
        return "Window restored."
    if act == "close":
        user32.PostMessageW(hwnd, 0x0010, 0, 0)  # WM_CLOSE
        return "Closing active window."
    return f"Unknown window action: {action}"


def _run_ps(script: str, timeout: int = 8) -> subprocess.CompletedProcess[str]:
    flags = getattr(subprocess, "CREATE_NO_WINDOW", 0)
    return subprocess.run(
        ["powershell", "-NoProfile", "-Command", script],
        capture_output=True,
        text=True,
        timeout=timeout,
        creationflags=flags,
    )


def get_brightness() -> int | None:
    """Return current screen brightness (0-100) on Windows, or None if unavailable."""
    if not IS_WIN:
        return None
    try:
        r = _run_ps(
            "(Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness)"
            ".CurrentBrightness"
        )
        val = r.stdout.strip().splitlines()[0].strip()
        return max(0, min(100, int(val)))
    except Exception:
        return None


def set_brightness(level: int) -> str:
    """Set Windows screen brightness (0-100) via WMI."""
    lvl = max(0, min(100, int(level)))
    if not IS_WIN:
        return "Brightness control is supported on Windows only."
    try:
        r = _run_ps(
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods;"
            f" Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{{Timeout=1;Brightness={lvl}}}"
        )
        if r.returncode != 0:
            return "Could not adjust brightness on this display."
        return f"Brightness set to {lvl} percent."
    except Exception:
        return "Could not adjust brightness on this display."


def adjust_brightness(delta: int) -> str:
    if not IS_WIN:
        return "Brightness control is supported on Windows only."
    try:
        r = _run_ps(
            f"$cur = (Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightness).CurrentBrightness; "
            f"$next = [Math]::Max(0, [Math]::Min(100, [int]$cur + ({int(delta)}))); "
            "$m = Get-CimInstance -Namespace root/WMI -ClassName WmiMonitorBrightnessMethods; "
            "Invoke-CimMethod -InputObject $m -MethodName WmiSetBrightness -Arguments @{Timeout=1;Brightness=$next} | Out-Null; "
            "Write-Output $next"
        )
        if r.returncode != 0:
            return "Could not adjust brightness on this display."
        val = r.stdout.strip().splitlines()[-1].strip()
        return f"Brightness set to {int(val)} percent."
    except Exception:
        return "Could not adjust brightness on this display."


def disk_status(path: str | None = None) -> str:
    target = path or ("C:\\" if IS_WIN else "/")
    usage = shutil.disk_usage(target)
    free_gb = usage.free / (1024**3)
    total_gb = usage.total / (1024**3)
    used_pct = round(usage.used * 100 / usage.total) if usage.total else 0
    return f"System drive is {used_pct} percent full, with {free_gb:.1f} GB free out of {total_gb:.1f} GB."


def morning_brief() -> str:
    cpu = round(psutil.cpu_percent(interval=0.2))
    mem = psutil.virtual_memory()
    parts = [f"CPU is at {cpu} percent.", f"RAM is at {round(mem.percent)} percent."]
    bat = psutil.sensors_battery()
    if bat is not None:
        state = "charging" if bat.power_plugged else "on battery"
        parts.append(f"Battery is at {round(bat.percent)} percent, {state}.")
    parts.append(disk_status())
    return " ".join(parts)


def empty_recycle_bin() -> str:
    """Empty the Windows Recycle Bin without confirmation UI (caller must confirm)."""
    if not IS_WIN:
        return "Recycle Bin cleanup is supported on Windows only."
    # SHERB_NOCONFIRMATION | SHERB_NOPROGRESSUI | SHERB_NOSOUND = 0x7
    res = ctypes.windll.shell32.SHEmptyRecycleBinW(None, None, 0x7)
    if res in (0, -2147418113):  # S_OK or E_UNEXPECTED (already empty)
        return "Recycle Bin is now empty."
    return f"Could not empty Recycle Bin (code {res})."


def clean_temp_files() -> str:
    """Best-effort delete of user temp files (skips locked/in-use files)."""
    tmp = Path(os.environ.get("TEMP") or tempfile.gettempdir())
    if not tmp.is_dir():
        return "Temp folder not found."
    removed = 0
    freed = 0
    for entry in tmp.iterdir():
        try:
            if entry.is_file() or entry.is_symlink():
                size = entry.stat().st_size
                entry.unlink(missing_ok=True)
                removed += 1
                freed += size
            elif entry.is_dir():
                size = sum(f.stat().st_size for f in entry.rglob("*") if f.is_file())
                shutil.rmtree(entry, ignore_errors=True)
                removed += 1
                freed += size
        except OSError:
            continue
    mb = freed / (1024**2)
    return f"Cleaned {removed} temp items, freeing about {mb:.1f} MB."


def type_text(text: str) -> str:
    if not text:
        return "Tell me what to type."
    _pyautogui().write(text, interval=0.01)
    return "Typed it."


def scroll(direction: str = "down", steps: int = 5) -> str:
    amount = abs(int(steps)) * 120
    if direction.lower() == "down":
        amount = -amount
    _pyautogui().scroll(amount)
    return f"Scrolled {direction}."


def click(button: str = "left") -> str:
    btn = button.lower() if button.lower() in ("left", "right", "middle") else "left"
    _pyautogui().click(button=btn)
    return f"{btn.capitalize()} clicked."


def press_shortcut(keys: list[str]) -> str:
    if not keys:
        return "No shortcut specified."
    _pyautogui().hotkey(*keys)
    return "Shortcut sent."
