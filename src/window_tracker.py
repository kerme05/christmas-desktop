"""Windows top-level window edge tracker with DWM frame bounds and Z-order occlusion clipping."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
from dataclasses import dataclass

import win32api
import win32con
import win32gui
import win32process

DWMWA_EXTENDED_FRAME_BOUNDS = 9
DWMWA_CLOAKED = 14
LWA_ALPHA = 0x00000002

_USER32 = ctypes.windll.user32
_DWMAPI = ctypes.windll.dwmapi

_DWMAPI.DwmGetWindowAttribute.argtypes = [
    wt.HWND,
    wt.DWORD,
    ctypes.c_void_p,
    wt.DWORD,
]
_DWMAPI.DwmGetWindowAttribute.restype = ctypes.HRESULT

_USER32.GetLayeredWindowAttributes.argtypes = [
    wt.HWND,
    ctypes.POINTER(wt.COLORREF),
    ctypes.POINTER(wt.BYTE),
    ctypes.POINTER(wt.DWORD),
]
_USER32.GetLayeredWindowAttributes.restype = wt.BOOL

IGNORED_CLASSES: frozenset[str] = frozenset(
    {
        "Progman",
        "WorkerW",
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
        "NotifyIconOverflowWindow",
        "TopLevelWindowForOverflowXamlIsland",
        "Windows.UI.Core.CoreWindow",
        "ApplicationManager_ImmersiveShellWindow",
        "EdgeUiInputTopWndClass",
        "DummyDWMListenerWindow",
        "ThumbnailDeviceHelperWnd",
        "XamlExplorerHostIslandWindow_WASDK",
        "CEF-OSC-WIDGET",
        "TaskListThumbnailWnd",
        "MultitaskingViewFrame",
        "ForegroundStaging",
        "IME",
        "MSCTFIME UI",
    }
)

TASKBAR_CLASSES: frozenset[str] = frozenset(
    {
        "Shell_TrayWnd",
        "Shell_SecondaryTrayWnd",
    }
)


def enable_dpi_awareness() -> bool:
    """Enable Per-Monitor V2 DPI awareness on Windows (64-bit safe)."""
    try:
        set_ctx = _USER32.SetProcessDpiAwarenessContext
        set_ctx.argtypes = [ctypes.c_void_p]
        set_ctx.restype = ctypes.c_bool
        if set_ctx(ctypes.c_void_p(-4)):
            return True
    except (AttributeError, OSError):
        pass

    try:
        if ctypes.windll.shcore.SetProcessDpiAwareness(2) == 0:
            return True
    except (AttributeError, OSError):
        pass

    try:
        return bool(_USER32.SetProcessDPIAware())
    except (AttributeError, OSError):
        return False


@dataclass(frozen=True, slots=True)
class TrackedWindow:
    """Represents a visible, non-ignored top-level application window."""

    hwnd: int
    title: str
    class_name: str
    rect: tuple[int, int, int, int]


@dataclass(frozen=True, slots=True)
class VisibleEdgeSegment:
    """A visible horizontal segment of a tracked window's top edge in physical pixels."""

    hwnd: int
    title: str
    class_name: str
    x1: int
    x2: int
    y: int
    window_rect: tuple[int, int, int, int]


def clip_horizontal_edge(
    y: int,
    x1: int,
    x2: int,
    occluders: list[tuple[int, int, int, int]],
    min_width: int = 8,
) -> list[tuple[int, int]]:
    """Subtract higher-Z occluder rectangles covering row `y` from `[x1, x2]`."""
    if x2 - x1 < min_width:
        return []

    intervals: list[tuple[int, int]] = [(x1, x2)]
    for o_left, o_top, o_right, o_bottom in occluders:
        if not (o_top <= y < o_bottom) or o_right <= o_left:
            continue

        next_intervals: list[tuple[int, int]] = []
        for a, b in intervals:
            if o_right <= a or o_left >= b:
                next_intervals.append((a, b))
            else:
                if a < o_left:
                    next_intervals.append((a, o_left))
                if o_right < b:
                    next_intervals.append((o_right, b))
        intervals = next_intervals
        if not intervals:
            return []

    return [(a, b) for a, b in intervals if (b - a) >= min_width]


def get_primary_monitor_rect() -> tuple[int, int, int, int]:
    """Return the primary monitor bounds `(left, top, right, bottom)` in physical pixels."""
    try:
        hmon = win32api.MonitorFromPoint((0, 0), win32con.MONITOR_DEFAULTTOPRIMARY)
        info = win32api.GetMonitorInfo(hmon)
        mon = info["Monitor"]
        return (int(mon[0]), int(mon[1]), int(mon[2]), int(mon[3]))
    except Exception:
        return (0, 0, int(_USER32.GetSystemMetrics(0)), int(_USER32.GetSystemMetrics(1)))


def get_dwm_frame_bounds(hwnd: int) -> tuple[int, int, int, int] | None:
    """Query true visual bounds via DWMWA_EXTENDED_FRAME_BOUNDS, falling back to GetWindowRect."""
    rect = wt.RECT()
    hr = _DWMAPI.DwmGetWindowAttribute(
        wt.HWND(hwnd),
        DWMWA_EXTENDED_FRAME_BOUNDS,
        ctypes.byref(rect),
        ctypes.sizeof(rect),
    )
    if hr == 0:
        return (int(rect.left), int(rect.top), int(rect.right), int(rect.bottom))

    try:
        left, top, right, bottom = win32gui.GetWindowRect(hwnd)
        return (int(left), int(top), int(right), int(bottom))
    except Exception:
        return None


def is_window_cloaked(hwnd: int) -> bool:
    """Return True if DWM reports the window as cloaked (e.g., suspended/hidden UWP apps)."""
    cloaked = ctypes.c_int(0)
    hr = _DWMAPI.DwmGetWindowAttribute(
        wt.HWND(hwnd),
        DWMWA_CLOAKED,
        ctypes.byref(cloaked),
        ctypes.sizeof(cloaked),
    )
    return hr == 0 and cloaked.value != 0


def is_window_vanished(hwnd: int) -> bool:
    """Return True if a tracked window was closed, hidden, minimized, or cloaked."""
    try:
        if not win32gui.IsWindow(hwnd):
            return True
        if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
            return True
        if is_window_cloaked(hwnd):
            return True
        return False
    except Exception:
        return True


def is_fully_transparent_layered(hwnd: int, ex_style: int) -> bool:
    """Return True if a WS_EX_LAYERED window has LWA_ALPHA set to 0."""
    if not (ex_style & win32con.WS_EX_LAYERED):
        return False

    alpha = wt.BYTE(255)
    flags = wt.DWORD(0)
    ok = _USER32.GetLayeredWindowAttributes(
        wt.HWND(hwnd),
        None,
        ctypes.byref(alpha),
        ctypes.byref(flags),
    )
    if not ok:
        return False
    return bool(flags.value & LWA_ALPHA) and alpha.value == 0


class WindowTracker:
    """Polls top-level windows in Z-order and computes visible top-edge segments."""

    def __init__(self, min_window_width: int = 80, min_window_height: int = 40, min_segment_width: int = 8) -> None:
        self.min_window_width = min_window_width
        self.min_window_height = min_window_height
        self.min_segment_width = min_segment_width
        self.segments: list[VisibleEdgeSegment] = []
        self.tracked_windows: list[TrackedWindow] = []
        self.tracked_window_count: int = 0
        self.monitor_rect: tuple[int, int, int, int] = get_primary_monitor_rect()
        self.taskbar_rect: tuple[int, int, int, int] | None = None

    def get_taskbar_top_rect(self) -> tuple[int, int, int, int] | None:
        """Return the primary taskbar bounding rectangle in physical pixels, if visible."""
        return self.taskbar_rect

    def refresh(
        self,
        excluded_hwnds: set[int] | None = None,
        excluded_pid: int | None = None,
    ) -> list[VisibleEdgeSegment]:
        """Refresh top-edge segments from the current Z-order window stack."""
        excluded_set = excluded_hwnds or set()
        mon_left, mon_top, mon_right, mon_bottom = get_primary_monitor_rect()
        self.monitor_rect = (mon_left, mon_top, mon_right, mon_bottom)

        occluders: list[tuple[int, int, int, int]] = []
        new_segments: list[VisibleEdgeSegment] = []
        new_windows: list[TrackedWindow] = []
        found_taskbar: tuple[int, int, int, int] | None = None

        def _enum_cb(hwnd: int, _: object) -> bool:
            nonlocal found_taskbar
            try:
                if hwnd in excluded_set:
                    return True

                if excluded_pid is not None:
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    if pid == excluded_pid:
                        return True

                if not win32gui.IsWindowVisible(hwnd) or win32gui.IsIconic(hwnd):
                    return True

                if is_window_cloaked(hwnd):
                    return True

                class_name = win32gui.GetClassName(hwnd)
                ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)

                if class_name in TASKBAR_CLASSES:
                    rect = get_dwm_frame_bounds(hwnd)
                    if rect is not None and rect[2] > rect[0] and rect[3] > rect[1]:
                        occluders.append(rect)
                        if class_name == "Shell_TrayWnd" and found_taskbar is None and rect[1] < mon_bottom - 2:
                            found_taskbar = rect
                    return True

                if class_name in IGNORED_CLASSES:
                    return True

                if (ex_style & win32con.WS_EX_TOOLWINDOW) and not (ex_style & win32con.WS_EX_APPWINDOW):
                    return True

                if (ex_style & win32con.WS_EX_TRANSPARENT) or (ex_style & win32con.WS_EX_NOACTIVATE):
                    return True

                if is_fully_transparent_layered(hwnd, ex_style):
                    return True

                rect = get_dwm_frame_bounds(hwnd)
                if rect is None:
                    return True

                left, top, right, bottom = rect
                if (right - left) < self.min_window_width or (bottom - top) < self.min_window_height:
                    return True

                if right <= mon_left or left >= mon_right or bottom <= mon_top or top >= mon_bottom:
                    return True

                title = win32gui.GetWindowText(hwnd) or ""
                new_windows.append(
                    TrackedWindow(
                        hwnd=hwnd,
                        title=title,
                        class_name=class_name,
                        rect=rect,
                    )
                )

                if mon_top <= top < mon_bottom:
                    edge_x1 = max(left, mon_left)
                    edge_x2 = min(right, mon_right)
                    if (edge_x2 - edge_x1) >= self.min_segment_width:
                        visible_spans = clip_horizontal_edge(
                            top,
                            edge_x1,
                            edge_x2,
                            occluders,
                            min_width=self.min_segment_width,
                        )
                        for seg_x1, seg_x2 in visible_spans:
                            new_segments.append(
                                VisibleEdgeSegment(
                                    hwnd=hwnd,
                                    title=title,
                                    class_name=class_name,
                                    x1=seg_x1,
                                    x2=seg_x2,
                                    y=top,
                                    window_rect=rect,
                                )
                            )

                occluders.append(rect)
            except Exception:
                return True
            return True

        win32gui.EnumWindows(_enum_cb, None)

        self.segments = new_segments
        self.tracked_windows = new_windows
        self.tracked_window_count = len(new_windows)
        self.taskbar_rect = found_taskbar
        return new_segments

    def refresh_tracked_fast(
        self,
        excluded_hwnds: set[int] | None = None,
        excluded_pid: int | None = None,
    ) -> list[VisibleEdgeSegment]:
        """Fast 60 Hz update of already-tracked windows without full EnumWindows."""
        excluded_set = excluded_hwnds or set()
        mon_left, mon_top, mon_right, mon_bottom = self.monitor_rect

        occluders: list[tuple[int, int, int, int]] = []
        if self.taskbar_rect is not None:
            occluders.append(self.taskbar_rect)

        new_segments: list[VisibleEdgeSegment] = []
        new_windows: list[TrackedWindow] = []

        for w in self.tracked_windows:
            hwnd = w.hwnd
            if hwnd in excluded_set or is_window_vanished(hwnd):
                continue

            if excluded_pid is not None:
                try:
                    _, pid = win32process.GetWindowThreadProcessId(hwnd)
                    if pid == excluded_pid:
                        continue
                except Exception:
                    continue

            rect = get_dwm_frame_bounds(hwnd)
            if rect is None:
                continue

            left, top, right, bottom = rect
            if (right - left) < self.min_window_width or (bottom - top) < self.min_window_height:
                continue
            if right <= mon_left or left >= mon_right or bottom <= mon_top or top >= mon_bottom:
                continue

            new_windows.append(
                TrackedWindow(
                    hwnd=hwnd,
                    title=w.title,
                    class_name=w.class_name,
                    rect=rect,
                )
            )

            if mon_top <= top < mon_bottom:
                edge_x1 = max(left, mon_left)
                edge_x2 = min(right, mon_right)
                if (edge_x2 - edge_x1) >= self.min_segment_width:
                    visible_spans = clip_horizontal_edge(
                        top,
                        edge_x1,
                        edge_x2,
                        occluders,
                        min_width=self.min_segment_width,
                    )
                    for seg_x1, seg_x2 in visible_spans:
                        new_segments.append(
                            VisibleEdgeSegment(
                                hwnd=hwnd,
                                title=w.title,
                                class_name=w.class_name,
                                x1=seg_x1,
                                x2=seg_x2,
                                y=top,
                                window_rect=rect,
                            )
                        )

            occluders.append(rect)

        self.segments = new_segments
        self.tracked_windows = new_windows
        self.tracked_window_count = len(new_windows)
        return new_segments
