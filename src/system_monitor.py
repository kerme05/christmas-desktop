"""System-level Win32 monitors for fullscreen app auto-hide and battery power status."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass

import win32con
import win32gui
import win32process

from src.window_tracker import get_primary_monitor_rect, is_window_cloaked

QUNS_NOT_PRESENT = 1
QUNS_BUSY = 2
QUNS_RUNNING_D3D_FULL_SCREEN = 3
QUNS_PRESENTATION_MODE = 4
QUNS_ACCEPTS_NOTIFICATIONS = 5
QUNS_QUIET_TIME = 6
QUNS_APP = 7

_FULLSCREEN_IGNORED_CLASSES: frozenset[str] = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "ApplicationManager_ImmersiveShellWindow",
        "Windows.UI.Core.CoreWindow",
        "NotifyIconOverflowWindow",
        "MultitaskingViewFrame",
        "ForegroundStaging",
    }
)

_SHELL32 = ctypes.windll.shell32
_SHELL32.SHQueryUserNotificationState.argtypes = [ctypes.POINTER(ctypes.c_int)]
_SHELL32.SHQueryUserNotificationState.restype = ctypes.HRESULT

_KERNEL32 = ctypes.windll.kernel32


class SYSTEM_POWER_STATUS(ctypes.Structure):
    """Win32 SYSTEM_POWER_STATUS structure returned by GetSystemPowerStatus."""

    _fields_ = [
        ("ACLineStatus", wt.BYTE),
        ("BatteryFlag", wt.BYTE),
        ("BatteryLifePercent", wt.BYTE),
        ("SystemStatusFlag", wt.BYTE),
        ("BatteryLifeTime", wt.DWORD),
        ("BatteryFullLifeTime", wt.DWORD),
    ]


_KERNEL32.GetSystemPowerStatus.argtypes = [ctypes.POINTER(SYSTEM_POWER_STATUS)]
_KERNEL32.GetSystemPowerStatus.restype = wt.BOOL


@dataclass(frozen=True, slots=True)
class PowerStatus:
    """Normalized system power state."""

    ac_line_status: int  # 0=offline(battery), 1=online(AC), 255=unknown
    on_battery: bool
    battery_percent: int | None


def query_user_notification_state() -> int | None:
    """Return raw SHQueryUserNotificationState enum value, or None if unavailable."""
    try:
        state = ctypes.c_int(0)
        hr = int(_SHELL32.SHQueryUserNotificationState(ctypes.byref(state)))
        return int(state.value) if hr == 0 else None
    except Exception:
        return None


def _is_ignored_foreground(
    hwnd: int,
    excluded_hwnds: set[int],
    excluded_pid: int | None,
) -> tuple[bool, str]:
    if not hwnd or hwnd in excluded_hwnds:
        return (True, "excluded")
    try:
        if not win32gui.IsWindow(hwnd) or not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return (True, "hidden")
        if excluded_pid is not None:
            _, pid = win32process.GetWindowThreadProcessId(hwnd)
            if pid == excluded_pid:
                return (True, "self_pid")
        if is_window_cloaked(hwnd):
            return (True, "cloaked")
        cls_name = win32gui.GetClassName(hwnd) or ""
        if cls_name in _FULLSCREEN_IGNORED_CLASSES:
            return (True, cls_name)
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        if ex_style & win32con.WS_EX_TRANSPARENT:
            return (True, "transparent")
        if (ex_style & win32con.WS_EX_TOOLWINDOW) and not (ex_style & win32con.WS_EX_APPWINDOW):
            return (True, "toolwindow")
        return (False, cls_name)
    except Exception:
        return (True, "error")


def is_fullscreen_app_active(
    excluded_hwnds: set[int] | None = None,
    excluded_pid: int | None = None,
) -> tuple[bool, str]:
    """Detect whether a fullscreen app, video player, game, or slideshow is currently active."""
    excluded = excluded_hwnds or set()
    try:
        fg = int(win32gui.GetForegroundWindow())
    except Exception:
        fg = 0

    ignored, cls_name = _is_ignored_foreground(fg, excluded, excluded_pid)

    qstate = query_user_notification_state()
    if qstate in (QUNS_RUNNING_D3D_FULL_SCREEN, QUNS_PRESENTATION_MODE):
        if cls_name != "self_pid":
            return (True, f"quns_{qstate}")

    if ignored or not fg:
        return (False, "none")

    try:
        mon_l, mon_t, mon_r, mon_b = get_primary_monitor_rect()
        if (mon_r - mon_l) <= 0 or (mon_b - mon_t) <= 0:
            return (False, "none")

        wl, wt_y, wr, wb = win32gui.GetWindowRect(fg)
        if wl <= mon_l + 2 and wt_y <= mon_t + 2 and wr >= mon_r - 2 and wb >= mon_b - 2:
            return (True, f"fg_fullscreen:{cls_name}")

        cl, ct, cr, cb = win32gui.GetClientRect(fg)
        if (cr - cl) >= (mon_r - mon_l - 4) and (cb - ct) >= (mon_b - mon_t - 4):
            sx, sy = win32gui.ClientToScreen(fg, (cl, ct))
            if sx <= mon_l + 2 and sy <= mon_t + 2 and (sx + cr - cl) >= mon_r - 2 and (sy + cb - ct) >= mon_b - 2:
                return (True, f"fg_client_fullscreen:{cls_name}")
    except Exception:
        return (False, "none")

    return (False, "none")


def get_system_power_status() -> PowerStatus:
    """Query Windows AC/battery status via Win32 GetSystemPowerStatus."""
    try:
        sps = SYSTEM_POWER_STATUS()
        if _KERNEL32.GetSystemPowerStatus(ctypes.byref(sps)):
            ac = int(sps.ACLineStatus)
            pct = int(sps.BatteryLifePercent)
            return PowerStatus(
                ac_line_status=ac,
                on_battery=(ac == 0),
                battery_percent=(None if pct == 255 else max(0, min(100, pct))),
            )
    except Exception:
        pass
    return PowerStatus(ac_line_status=255, on_battery=False, battery_percent=None)
