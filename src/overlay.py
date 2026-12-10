"""Full-screen transparent topmost click-through overlay widget."""

from __future__ import annotations

import ctypes
import ctypes.wintypes as wt
import os
import sys
import time
from collections import deque
from pathlib import Path
from typing import Callable

import win32con
import win32gui
from PyQt6.QtCore import QAbstractNativeEventFilter, QEasingCurve, QLineF, QPropertyAnimation, QRectF, Qt, QTimer, pyqtSignal
from PyQt6.QtGui import QColor, QCursor, QFont, QFontMetrics, QGuiApplication, QPainter, QPen
from PyQt6.QtWidgets import QWidget

from src.config import AppConfig, POWER_MODE_OPTIONS
from src.decorations import FairyLightString, TaskbarIcicleDecoration
from src.interaction import InteractionController, SnowmanState
from src.snow_engine import SnowEngine
from src.snow_physics import (
    DEFAULT_ICICLE_STILL_THRESHOLD,
    SnowPhysicsEngine,
    SurfaceInput,
    TASKBAR_SURFACE_ID,
)
from src.system_monitor import get_system_power_status, is_fullscreen_app_active
from src.tray_menu import GiftContextMenu
from src.window_tracker import VisibleEdgeSegment, WindowTracker, is_window_vanished

WM_HOTKEY = 0x0312
HOTKEY_ID_DEBUG = 1
HOTKEY_ID_SNOWMAN = 2
MOD_CONTROL = 0x0002
MOD_SHIFT = 0x0004
MOD_NOREPEAT = 0x4000
VK_D = 0x44
VK_S = 0x53

_USER32 = ctypes.windll.user32
_USER32.GetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int]
_USER32.GetWindowLongPtrW.restype = ctypes.c_ssize_t
_USER32.SetWindowLongPtrW.argtypes = [wt.HWND, ctypes.c_int, ctypes.c_ssize_t]
_USER32.SetWindowLongPtrW.restype = ctypes.c_ssize_t


class GlobalHotkeyFilter(QAbstractNativeEventFilter):
    """Native Win32 event filter dispatching WM_HOTKEY callbacks."""

    def __init__(self, callbacks: dict[int, Callable[[], object]]) -> None:
        super().__init__()
        self._callbacks = callbacks

    def nativeEventFilter(self, event_type: object, message: object) -> tuple[bool, int]:
        if bytes(event_type) == b"windows_generic_MSG" and message is not None:  # type: ignore[arg-type]
            msg = wt.MSG.from_address(int(message))  # type: ignore[arg-type]
            if msg.message == WM_HOTKEY:
                cb = self._callbacks.get(int(msg.wParam))
                if cb is not None:
                    cb()
                    return (True, 0)
        return (False, 0)


class DesktopOverlay(QWidget):
    """Frameless, transparent, always-on-top, click-through desktop overlay."""

    debug_mode_changed = pyqtSignal(bool)
    tree_custom_x_changed = pyqtSignal(float)
    snowman_completed_x_changed = pyqtSignal(float)
    snowman_visibility_changed = pyqtSignal(bool)
    gifts_changed = pyqtSignal()
    pomodoro_changed = pyqtSignal()

    def __init__(
        self,
        particle_count: int | None = None,
        debug_mode: bool | None = None,
        assets_dir: Path | None = None,
        tree_height: int | None = None,
        tree_light_mode: str | None = None,
        tree_position_mode: str | None = None,
        tree_custom_x: float | None = None,
        trace_input: bool = False,
        icicle_still_threshold: float | None = None,
        pomodoro_seconds: float | None = None,
        gift_interval_seconds: float | None = None,
        simulate_battery: bool | None = None,
        config: AppConfig | None = None,
        parent: QWidget | None = None,
    ) -> None:
        super().__init__(parent)
        cfg = config or AppConfig()

        self.setWindowFlags(
            Qt.WindowType.FramelessWindowHint
            | Qt.WindowType.WindowStaysOnTopHint
            | Qt.WindowType.Tool
            | Qt.WindowType.WindowDoesNotAcceptFocus
        )
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setAttribute(Qt.WidgetAttribute.WA_ShowWithoutActivating, True)
        self.setAttribute(Qt.WidgetAttribute.WA_NoSystemBackground, True)
        self.setMouseTracking(True)

        self.debug_mode = cfg.debug_mode if debug_mode is None else bool(debug_mode)
        self.click_through = True
        self._registered_hotkeys: set[int] = set()
        self._menu_open_checker: Callable[[], bool] | None = None

        self.snow_paused: bool = cfg.snow_paused
        self.snow_intensity: str = cfg.snow_intensity
        self.wind_mode: str = cfg.wind_mode
        self.show_taskbar_lights: bool = cfg.show_taskbar_lights
        self.show_taskbar_snow: bool = cfg.show_taskbar_snow
        self.show_window_icicles: bool = cfg.show_window_icicles
        self.mouse_sweep_enabled: bool = cfg.mouse_sweep_enabled
        self.window_snow_enabled: bool = cfg.window_snow_enabled
        self.sound_enabled: bool = cfg.sound_enabled
        self.power_mode: str = cfg.power_mode if cfg.power_mode in POWER_MODE_OPTIONS else "auto"
        self.auto_hide_fullscreen: bool = cfg.auto_hide_fullscreen
        self.alt_ghost_tree_enabled: bool = cfg.alt_ghost_tree_enabled
        self._simulated_battery: bool | None = simulate_battery
        self._on_battery: bool = False
        self._effective_power_save: bool = False
        self.power_save_mode: bool = (self.power_mode == "eco")
        self._hidden_for_fullscreen: bool = False
        self._fullscreen_reason: str = "none"

        eff_tree_height = cfg.tree_height if tree_height is None else int(tree_height)
        eff_tree_light = cfg.tree_light_mode if tree_light_mode is None else tree_light_mode
        eff_tree_pos = cfg.tree_position_mode if tree_position_mode is None else tree_position_mode
        eff_tree_x = cfg.tree_custom_x if tree_custom_x is None else tree_custom_x
        eff_icicle_delay = (
            DEFAULT_ICICLE_STILL_THRESHOLD if icicle_still_threshold is None else float(icicle_still_threshold)
        )
        eff_pomodoro_secs = (
            float(cfg.pomodoro_minutes) * 60.0 if pomodoro_seconds is None else float(pomodoro_seconds)
        )
        eff_gift_interval_secs = (
            float(cfg.gift_drop_interval_minutes) * 60.0
            if gift_interval_seconds is None
            else float(gift_interval_seconds)
        )

        resolved_assets = assets_dir or (Path(__file__).resolve().parent.parent / "assets")
        self.window_tracker = WindowTracker()
        self.snow_engine = SnowEngine(
            1920.0,
            1080.0,
            particle_count=particle_count,
            intensity=self.snow_intensity,
            wind_mode=self.wind_mode,
            paused=self.snow_paused,
            power_save=self.power_save_mode,
        )
        self.snow_physics = SnowPhysicsEngine(screen_height=1080.0, icicle_still_threshold=eff_icicle_delay)
        self.snow_physics.set_window_snow_enabled(self.window_snow_enabled)
        self.snow_physics.set_taskbar_snow_enabled(self.show_taskbar_snow)
        self.snow_physics.set_window_icicles_enabled(self.show_window_icicles)
        self.snow_physics.set_mouse_sweep_enabled(self.mouse_sweep_enabled)
        self.snow_physics.set_snow_paused(self.snow_paused)
        self.snow_physics.set_snow_intensity(self.snow_intensity)

        self.fairy_lights = FairyLightString()
        self.taskbar_icicles = TaskbarIcicleDecoration()
        self._gift_menu = GiftContextMenu(parent=None)
        self._pomodoro_widget = None
        self._prev_cursor_pos: tuple[float, float] | None = None
        self._cursor_vx: float = 0.0
        self._cursor_vy: float = 0.0
        self.interaction = InteractionController(
            assets_dir=resolved_assets,
            snow_physics=self.snow_physics,
            tree_height=eff_tree_height,
            tree_light_mode=eff_tree_light,
            tree_position_mode=eff_tree_pos,
            tree_custom_x=eff_tree_x,
            show_tree=cfg.show_tree,
            show_snowman=cfg.show_snowman,
            sound_enabled=self.sound_enabled,
            snowman_completed_x=cfg.snowman_completed_x,
            alt_ghost_tree_enabled=self.alt_ghost_tree_enabled,
            gift_drop_interval_seconds=eff_gift_interval_secs,
            pomodoro_seconds=eff_pomodoro_secs,
            pomodoro_label=cfg.pomodoro_label,
            pomodoro_auto_break=cfg.pomodoro_auto_break,
            paint_builtin_pomodoro=True,
            collected_gifts=cfg.collected_gifts,
            gift_notes=cfg.gift_notes,
            on_tree_moved=self.tree_custom_x_changed.emit,
            on_snowman_completed=self.snowman_completed_x_changed.emit,
            on_gifts_changed=self.gifts_changed.emit,
            on_pomodoro_changed=self.pomodoro_changed.emit,
            trace_input=trace_input,
            parent=self,
        )
        self._last_taskbar_y: float = 1018.0

        self._frame_times: deque[float] = deque(maxlen=60)
        self._last_tick = time.perf_counter()
        self._fps = 30.0 if self.power_save_mode else 60.0

        self._fade_in_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_in_anim.setDuration(280)
        self._fade_in_anim.setEasingCurve(QEasingCurve.Type.OutCubic)

        self._fade_out_anim = QPropertyAnimation(self, b"windowOpacity", self)
        self._fade_out_anim.setDuration(220)
        self._fade_out_anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._fade_out_anim.finished.connect(self._on_fullscreen_fade_out_finished)

        self._sync_to_primary_screen()
        self._connect_screen_signals()

        self._frame_timer = QTimer(self)
        self._frame_timer.setTimerType(Qt.TimerType.PreciseTimer)
        self._frame_timer.setInterval(33 if self.power_save_mode else 16)
        self._frame_timer.timeout.connect(self._on_frame_tick)
        self._frame_timer.start()

        self._tracker_timer = QTimer(self)
        self._tracker_timer.setInterval(40)
        self._tracker_timer.timeout.connect(self._refresh_windows)
        self._tracker_timer.start()

        self._fullscreen_timer = QTimer(self)
        self._fullscreen_timer.setInterval(500)
        self._fullscreen_timer.timeout.connect(self._check_fullscreen_state)
        self._fullscreen_timer.start()

        self._power_timer = QTimer(self)
        self._power_timer.setInterval(20_000)
        self._power_timer.timeout.connect(self._refresh_power_state)
        self._power_timer.start()
        self._refresh_power_state()

    def _connect_screen_signals(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is not None:
            screen.geometryChanged.connect(lambda _geom: self._sync_to_primary_screen())
            screen.logicalDotsPerInchChanged.connect(lambda _dpi: self._sync_to_primary_screen())

    def _sync_to_primary_screen(self) -> None:
        screen = QGuiApplication.primaryScreen()
        if screen is None:
            return
        geom = screen.geometry()
        self.setGeometry(geom)
        self.snow_engine.resize(float(geom.width()), float(geom.height()))
        self.snow_physics.set_screen_height(float(geom.height()))
        self._last_taskbar_y = max(100.0, float(geom.height()) - 48.0)

    def showEvent(self, event) -> None:  # type: ignore[override]
        super().showEvent(event)
        self._sync_to_primary_screen()
        self._apply_win32_styles(self.click_through)
        self._refresh_windows()
        ox, oy = self.get_overlay_physical_origin()
        dpr = max(1.0, float(self.devicePixelRatioF()))
        tb_rect = self.window_tracker.get_taskbar_top_rect()
        if tb_rect is not None:
            self._last_taskbar_y = (tb_rect[1] - oy) / dpr
        self.interaction.update(0.0, float(self.width()), self._last_taskbar_y)

    def _apply_win32_styles(self, click_through: bool = True, keep_zorder: bool = False) -> None:
        hwnd = wt.HWND(int(self.winId()))
        ex_style = int(_USER32.GetWindowLongPtrW(hwnd, win32con.GWL_EXSTYLE))
        ex_style |= win32con.WS_EX_LAYERED | win32con.WS_EX_TOOLWINDOW | win32con.WS_EX_NOACTIVATE
        ex_style &= ~win32con.WS_EX_APPWINDOW
        if click_through:
            ex_style |= win32con.WS_EX_TRANSPARENT
        else:
            ex_style &= ~win32con.WS_EX_TRANSPARENT
        _USER32.SetWindowLongPtrW(hwnd, win32con.GWL_EXSTYLE, ex_style)
        flags = (
            win32con.SWP_NOMOVE
            | win32con.SWP_NOSIZE
            | win32con.SWP_NOACTIVATE
            | win32con.SWP_FRAMECHANGED
        )
        insert_after = win32con.HWND_TOPMOST
        if keep_zorder:
            flags |= win32con.SWP_NOZORDER
            insert_after = 0
        win32gui.SetWindowPos(int(self.winId()), insert_after, 0, 0, 0, 0, flags)

    def set_click_through(self, enabled: bool, keep_zorder: bool = True) -> None:
        """Toggle Win32 WS_EX_TRANSPARENT mouse click-through state."""
        self.click_through = bool(enabled)
        if self.isVisible():
            self._apply_win32_styles(self.click_through, keep_zorder=keep_zorder)

    def set_menu_open_checker(self, checker: Callable[[], bool] | None) -> None:
        """Register callback reporting whether the floating tray menu is currently open."""
        self._menu_open_checker = checker

    def set_pomodoro_widget(self, widget: object | None) -> None:
        """Attach external dynamic-island Pomodoro widget sharing the interaction timer."""
        self._pomodoro_widget = widget
        self.interaction.paint_builtin_pomodoro = (widget is None)
        self.interaction._on_pomodoro_completed = (
            getattr(widget, "trigger_completion_celebration", None) if widget is not None else None
        )
        if widget is not None and hasattr(widget, "set_power_save"):
            widget.set_power_save(self._effective_power_save)  # type: ignore[attr-defined]

    def open_pomodoro_widget(self) -> None:
        """Ensure Pomodoro widget is visible and smoothly expanded."""
        pw = self._pomodoro_widget
        if pw is None:
            return
        if hasattr(pw, "show_widget"):
            pw.show_widget(animate=True, expand_card=True, update_config=False)  # type: ignore[attr-defined]
        else:
            self.set_show_pomodoro_widget(True)
            if hasattr(pw, "expand"):
                pw.expand(animate=True)  # type: ignore[attr-defined]

    def set_show_pomodoro_widget(self, visible: bool, animate: bool = True) -> None:
        """Show or hide the external desktop Pomodoro widget."""
        pw = self._pomodoro_widget
        if pw is None:
            return
        if visible:
            if hasattr(pw, "show_widget"):
                pw.show_widget(animate=animate, expand_card=False, update_config=False)  # type: ignore[attr-defined]
            elif not self._hidden_for_fullscreen:
                pw.setWindowOpacity(1.0)  # type: ignore[attr-defined]
                pw.show()  # type: ignore[attr-defined]
                if hasattr(pw, "assert_topmost"):
                    pw.assert_topmost()  # type: ignore[attr-defined]
        else:
            if hasattr(pw, "hide_widget"):
                pw.hide_widget(animate=animate, update_config=False)  # type: ignore[attr-defined]
            else:
                pw.hide()  # type: ignore[attr-defined]

    def register_hotkeys(self) -> bool:
        """Register Ctrl+Shift+D (debug) and Ctrl+Shift+S (snowman builder) global hotkeys."""
        hwnd = wt.HWND(int(self.winId()))
        all_ok = True
        for hk_id, vk, label in (
            (HOTKEY_ID_DEBUG, VK_D, "Ctrl+Shift+D"),
            (HOTKEY_ID_SNOWMAN, VK_S, "Ctrl+Shift+S"),
        ):
            if hk_id in self._registered_hotkeys:
                continue
            ok = bool(_USER32.RegisterHotKey(hwnd, hk_id, MOD_CONTROL | MOD_SHIFT | MOD_NOREPEAT, vk))
            if ok:
                self._registered_hotkeys.add(hk_id)
            else:
                all_ok = False
                print(f"[WARN] Could not register global hotkey {label} (may already be in use).", file=sys.stderr)
        return all_ok

    def unregister_hotkeys(self) -> None:
        """Unregister all registered global hotkeys cleanly on exit."""
        hwnd = wt.HWND(int(self.winId()))
        for hk_id in list(self._registered_hotkeys):
            try:
                _USER32.UnregisterHotKey(hwnd, hk_id)
            except Exception:
                pass
        self._registered_hotkeys.clear()

    def register_debug_hotkey(self) -> bool:
        return self.register_hotkeys()

    def unregister_debug_hotkey(self) -> None:
        self.unregister_hotkeys()

    def start_snowman_builder(self) -> None:
        """Spawn or reset the interactive snowball-rolling snowman builder."""
        was_hidden = not self.interaction.show_snowman
        self.interaction.start_snowman_builder()
        if was_hidden:
            self.snowman_visibility_changed.emit(True)
        self.update()

    def set_snow_paused(self, paused: bool) -> None:
        self.snow_paused = bool(paused)
        self.snow_engine.set_paused(self.snow_paused)
        self.snow_physics.set_snow_paused(self.snow_paused)
        self.update()

    def set_snow_intensity(self, intensity: str) -> None:
        self.snow_engine.set_intensity(intensity)
        self.snow_intensity = self.snow_engine.intensity
        self.snow_physics.set_snow_intensity(self.snow_intensity)
        self.update()

    def set_wind_mode(self, mode: str) -> None:
        self.snow_engine.set_wind_mode(mode)
        self.wind_mode = self.snow_engine.wind_mode
        self.update()

    def set_show_taskbar_lights(self, visible: bool) -> None:
        self.show_taskbar_lights = bool(visible)
        self.update()

    def set_show_taskbar_snow(self, visible: bool) -> None:
        self.show_taskbar_snow = bool(visible)
        self.snow_physics.set_taskbar_snow_enabled(self.show_taskbar_snow)
        self.update()

    def set_show_tree(self, visible: bool) -> None:
        self.interaction.set_show_tree(visible)
        self.update()

    def set_show_snowman(self, visible: bool) -> None:
        self.interaction.set_show_snowman(visible)
        self.update()

    def set_show_window_icicles(self, enabled: bool) -> None:
        self.show_window_icicles = bool(enabled)
        self.snow_physics.set_window_icicles_enabled(self.show_window_icicles and not self._effective_power_save)
        self.update()

    def set_mouse_sweep_enabled(self, enabled: bool) -> None:
        self.mouse_sweep_enabled = bool(enabled)
        self.snow_physics.set_mouse_sweep_enabled(self.mouse_sweep_enabled)

    def set_window_snow_enabled(self, enabled: bool) -> None:
        self.window_snow_enabled = bool(enabled)
        self.snow_physics.set_window_snow_enabled(self.window_snow_enabled)
        self.update()

    def set_sound_enabled(self, enabled: bool) -> None:
        self.sound_enabled = bool(enabled)
        self.interaction.set_sound_enabled(self.sound_enabled)

    def set_auto_hide_fullscreen(self, enabled: bool) -> None:
        self.auto_hide_fullscreen = bool(enabled)
        if not self.auto_hide_fullscreen and self._hidden_for_fullscreen:
            self._resume_from_fullscreen()

    def set_alt_ghost_tree_enabled(self, enabled: bool) -> None:
        self.alt_ghost_tree_enabled = bool(enabled)
        self.interaction.set_alt_ghost_tree_enabled(self.alt_ghost_tree_enabled)
        self.update()

    def set_power_mode(self, mode: str) -> None:
        if mode not in POWER_MODE_OPTIONS:
            raise ValueError(f"Unsupported power mode: {mode!r}")
        self.power_mode = mode
        self._refresh_power_state()

    def set_simulated_battery(self, on_battery: bool | None) -> None:
        self._simulated_battery = on_battery
        self._refresh_power_state()

    def set_power_save_mode(self, enabled: bool) -> None:
        self.set_power_mode("eco" if enabled else "performance")

    def _refresh_power_state(self) -> None:
        if self._simulated_battery is not None:
            self._on_battery = bool(self._simulated_battery)
        else:
            self._on_battery = get_system_power_status().on_battery

        if self.power_mode == "eco":
            eff_eco = True
        elif self.power_mode == "performance":
            eff_eco = False
        else:
            eff_eco = self._on_battery

        self._effective_power_save = eff_eco
        self.power_save_mode = eff_eco
        self._frame_timer.setInterval(33 if eff_eco else 16)
        self.snow_engine.set_power_save(eff_eco)
        self.snow_physics.set_window_icicles_enabled(self.show_window_icicles and not eff_eco)
        if self._pomodoro_widget is not None and hasattr(self._pomodoro_widget, "set_power_save"):
            self._pomodoro_widget.set_power_save(eff_eco)  # type: ignore[attr-defined]
        self.update()

    def _on_fullscreen_fade_out_finished(self) -> None:
        if not self._hidden_for_fullscreen:
            return
        self._frame_timer.stop()
        self._tracker_timer.stop()
        self.hide()

    def _pause_for_fullscreen(self, reason: str) -> None:
        if self._hidden_for_fullscreen:
            return
        self._hidden_for_fullscreen = True
        self._fullscreen_reason = reason
        self._fade_in_anim.stop()
        self._fade_out_anim.stop()
        self._gift_menu.close_menu(animate=False)
        if QWidget.mouseGrabber() is self:
            self.releaseMouse()
        self._prev_cursor_pos = None
        if self._pomodoro_widget is not None and hasattr(self._pomodoro_widget, "fade_out_for_fullscreen"):
            self._pomodoro_widget.fade_out_for_fullscreen()  # type: ignore[attr-defined]
        self._fade_out_anim.setStartValue(float(self.windowOpacity()))
        self._fade_out_anim.setEndValue(0.0)
        self._fade_out_anim.start()

    def _resume_from_fullscreen(self) -> None:
        if not self._hidden_for_fullscreen:
            return
        self._hidden_for_fullscreen = False
        self._fullscreen_reason = "none"
        self._fade_out_anim.stop()
        self._fade_in_anim.stop()
        self._prev_cursor_pos = None
        self._last_tick = time.perf_counter()
        self._frame_times.clear()
        if not self.isVisible():
            self.setWindowOpacity(0.0)
            self.show()
            self._apply_win32_styles(self.click_through, keep_zorder=False)
        self._refresh_windows()
        if not self._tracker_timer.isActive():
            self._tracker_timer.start()
        if not self._frame_timer.isActive():
            self._frame_timer.start()
        self._fade_in_anim.setStartValue(float(self.windowOpacity()))
        self._fade_in_anim.setEndValue(1.0)
        self._fade_in_anim.start()
        if self._pomodoro_widget is not None and hasattr(self._pomodoro_widget, "fade_in_from_fullscreen"):
            self._pomodoro_widget.fade_in_from_fullscreen()  # type: ignore[attr-defined]

    def _check_fullscreen_state(self) -> None:
        if not self.auto_hide_fullscreen:
            if self._hidden_for_fullscreen:
                self._resume_from_fullscreen()
            return
        excluded = {int(self.winId())}
        if self._pomodoro_widget is not None and self._pomodoro_widget.isVisible():  # type: ignore[attr-defined]
            excluded.add(int(self._pomodoro_widget.winId()))  # type: ignore[attr-defined]
        is_fs, reason = is_fullscreen_app_active(excluded_hwnds=excluded, excluded_pid=os.getpid())
        if is_fs and not self._hidden_for_fullscreen:
            self._pause_for_fullscreen(reason)
        elif not is_fs and self._hidden_for_fullscreen:
            self._resume_from_fullscreen()

    def toggle_pomodoro(self) -> str:
        state = self.interaction.pomodoro.toggle_start_pause()
        if self._pomodoro_widget is not None:
            pw = self._pomodoro_widget
            if hasattr(pw, "_timer_odo"):
                pw._timer_odo.set_text(self.interaction.pomodoro.formatted_time(), animate=True)  # type: ignore[attr-defined]
            if hasattr(pw, "_ensure_ticking"):
                pw._ensure_ticking()  # type: ignore[attr-defined]
            pw.update()  # type: ignore[attr-defined]
        self.pomodoro_changed.emit()
        self.update()
        return state

    def reset_pomodoro(self) -> None:
        self.interaction.pomodoro.reset()
        if self._pomodoro_widget is not None:
            pw = self._pomodoro_widget
            if hasattr(pw, "_timer_odo"):
                pw._timer_odo.set_text(self.interaction.pomodoro.formatted_time(), animate=True)  # type: ignore[attr-defined]
            pw.update()  # type: ignore[attr-defined]
        self.pomodoro_changed.emit()
        self.update()

    def drop_gift_now(self) -> bool:
        dropped = self.interaction.gift_manager.drop_new_gift("manual") is not None
        self.update()
        return dropped

    def clear_all_gifts(self) -> None:
        self._gift_menu.close_menu()
        self.interaction.gift_manager.clear_all_gifts()
        self.update()

    def clear_all_snow(self) -> None:
        self.snow_physics.clear_all_snow()
        self.update()

    def trigger_tree_shake(self) -> None:
        self.interaction.trigger_tree_shake()
        self.update()

    def set_tree_position_mode(self, mode: str) -> None:
        """Switch tree placement mode (`bottom_right`, `bottom_left`, `draggable`)."""
        self.interaction.set_tree_position_mode(mode)
        self.update()

    def set_tree_height(self, height: int) -> None:
        """Update Christmas tree logical height (`160` / `200` / `250`)."""
        self.interaction.set_tree_height(height)
        self.update()

    def set_tree_light_mode(self, mode: str) -> None:
        """Update Christmas tree dynamic light mode (`warm_gold` / `festive_multi`)."""
        self.interaction.set_tree_light_mode(mode)
        self.update()

    def set_debug_mode(self, enabled: bool) -> None:
        """Enable or disable visible red debug lines and HUD."""
        new_val = bool(enabled)
        if self.debug_mode == new_val:
            return
        self.debug_mode = new_val
        if self.debug_mode:
            self._refresh_windows()
        self.debug_mode_changed.emit(self.debug_mode)
        self.update()

    def toggle_debug_mode(self) -> bool:
        """Toggle debug edge visualization."""
        self.set_debug_mode(not self.debug_mode)
        return self.debug_mode

    def _refresh_windows(self) -> None:
        hwnd = int(self.winId())
        self.window_tracker.refresh(excluded_hwnds={hwnd}, excluded_pid=os.getpid())

    def _on_frame_tick(self) -> None:
        now = time.perf_counter()
        dt = now - self._last_tick
        self._last_tick = now

        self._frame_times.append(now)
        if len(self._frame_times) >= 2:
            span = self._frame_times[-1] - self._frame_times[0]
            if span > 0.0:
                self._fps = (len(self._frame_times) - 1) / span

        sim_dt = min(0.05, max(0.001, dt))
        hwnd = int(self.winId())
        self.window_tracker.refresh_tracked_fast(excluded_hwnds={hwnd}, excluded_pid=os.getpid())

        ox, oy = self.get_overlay_physical_origin()
        dpr = max(1.0, float(self.devicePixelRatioF()))

        segs_by_hwnd: dict[int, list[tuple[float, float]]] = {}
        for seg in self.window_tracker.segments:
            lx1 = (seg.x1 - ox) / dpr
            lx2 = (seg.x2 - ox) / dpr
            segs_by_hwnd.setdefault(seg.hwnd, []).append((lx1, lx2))

        surfaces: list[SurfaceInput] = []
        for win in self.window_tracker.tracked_windows:
            left, top, right, _ = win.rect
            surfaces.append(
                SurfaceInput(
                    surface_id=win.hwnd,
                    x_left=(left - ox) / dpr,
                    x_right=(right - ox) / dpr,
                    y_top=(top - oy) / dpr,
                    visible_spans=segs_by_hwnd.get(win.hwnd, []),
                    is_static=False,
                )
            )

        tb_rect = self.window_tracker.get_taskbar_top_rect()
        taskbar_surface: SurfaceInput | None = None
        if tb_rect is not None:
            tb_left = (tb_rect[0] - ox) / dpr
            tb_right = (tb_rect[2] - ox) / dpr
            tb_top = (tb_rect[1] - oy) / dpr
            self._last_taskbar_y = tb_top
            taskbar_surface = SurfaceInput(
                surface_id=TASKBAR_SURFACE_ID,
                x_left=tb_left,
                x_right=tb_right,
                y_top=tb_top,
                visible_spans=[(tb_left, tb_right)],
                is_static=True,
            )
        else:
            self._last_taskbar_y = max(100.0, float(self.height()) - 48.0)

        self.interaction.update(
            sim_dt,
            float(self.width()),
            self._last_taskbar_y,
            allow_companion_timer=(not self._hidden_for_fullscreen),
        )

        anchors: list[tuple[float, float, float]] = []
        if self.interaction.show_tree:
            anchors.append((self.interaction.tree.center_x, max(36.0, self.interaction.tree.draw_w * 0.38), 4.2))
        if (
            self.interaction.show_snowman
            and self.interaction.snowman_builder.state == SnowmanState.COMPLETED
            and self.interaction.snowman_builder.completed_snowman is not None
        ):
            anchors.append((self.interaction.snowman_builder.completed_snowman.center_x, 34.0, 3.2))
        self.snow_physics.set_taskbar_support_anchors(anchors)

        self.snow_physics.sync_surfaces(surfaces, taskbar_surface, is_window_vanished, sim_dt)
        self.snow_engine.update(sim_dt, hit_tester=self.snow_physics.try_catch_flake)
        self.snow_physics.update(sim_dt, wind_vx=self.snow_engine.current_wind)
        self.fairy_lights.update(sim_dt)

        pomo_busy = False
        pw = self._pomodoro_widget
        if pw is not None and pw.isVisible():  # type: ignore[attr-defined]
            cur_g = QCursor.pos()
            over_pw = bool(pw.sync_hover_from_cursor(cur_g))  # type: ignore[attr-defined]
            pomo_busy = bool(getattr(pw, "_dragging", False)) or over_pw or bool(
                pw.is_cursor_over_card(cur_g)  # type: ignore[attr-defined]
            )
        menu_open = (
            (bool(self._menu_open_checker()) if self._menu_open_checker is not None else False)
            or self._gift_menu.isVisible()
            or pomo_busy
        )
        if menu_open:
            self._prev_cursor_pos = None
            self._cursor_vx = 0.0
            self._cursor_vy = 0.0
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.interaction.hover_target = None
            if not self.click_through:
                self.set_click_through(True, keep_zorder=True)
            if self.cursor().shape() != Qt.CursorShape.ArrowCursor:
                self.unsetCursor()
            self.update()
            return

        try:
            local_pt = self.mapFromGlobal(QCursor.pos())
            lx = float(local_pt.x())
            ly = float(local_pt.y())
            lbutton_down = bool(_USER32.GetAsyncKeyState(0x01) & 0x8000)
            alt_down = bool(_USER32.GetAsyncKeyState(0x12) & 0x8000)
        except Exception:
            lx, ly, lbutton_down, alt_down = -10000.0, -10000.0, False, False

        if lx > -5000.0 and self._prev_cursor_pos is not None:
            px, py = self._prev_cursor_pos
            inst_vx = (lx - px) / sim_dt
            inst_vy = (ly - py) / sim_dt
            self._cursor_vx = 0.55 * inst_vx + 0.45 * self._cursor_vx
            self._cursor_vy = 0.55 * inst_vy + 0.45 * self._cursor_vy
            if self.mouse_sweep_enabled:
                self.snow_physics.apply_mouse_sweep(px, py, lx, ly, self._cursor_vx, self._cursor_vy, now)
                self.snow_engine.apply_mouse_wind(lx, ly, self._cursor_vx, self._cursor_vy, sim_dt)
            self._prev_cursor_pos = (lx, ly)
        elif lx > -5000.0:
            self._prev_cursor_pos = (lx, ly)
            self._cursor_vx = 0.0
            self._cursor_vy = 0.0

        desired_ct, _hover, force_release = self.interaction.poll_cursor(lx, ly, lbutton_down, alt_down=alt_down)
        if force_release:
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.interaction.on_mouse_release(lx, ly)
            desired_ct, _hover, _ = self.interaction.poll_cursor(lx, ly, False, alt_down=alt_down)

        if self.interaction.is_dragging_active:
            desired_ct = False

        if desired_ct != self.click_through:
            self.set_click_through(desired_ct)

        if not self.click_through:
            desired_cursor = self.interaction.desired_cursor_shape()
            if self.cursor().shape() != desired_cursor:
                self.setCursor(desired_cursor)
        elif self.cursor().shape() != Qt.CursorShape.ArrowCursor:
            self.unsetCursor()

        self.update()

    def mousePressEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.RightButton:
            pos = event.position()
            gid = self.interaction.on_right_click(float(pos.x()), float(pos.y()))
            if gid is not None:
                anchor = event.globalPosition().toPoint()
                self._gift_menu.popup_at(anchor, lambda g=gid: self._remove_single_gift(g))
                event.accept()
                return
        elif event.button() == Qt.MouseButton.LeftButton:
            pos = event.position()
            cursor = self.interaction.on_mouse_press(float(pos.x()), float(pos.y()))
            if self.interaction.is_dragging_active:
                self.grabMouse()
            if cursor is not None:
                self.setCursor(cursor)
            self.update()
            event.accept()
            return
        super().mousePressEvent(event)

    def _remove_single_gift(self, gift_id: int) -> None:
        self.interaction.gift_manager.remove_gift(gift_id)
        self.update()

    def mouseMoveEvent(self, event) -> None:  # type: ignore[override]
        if (event.buttons() & Qt.MouseButton.LeftButton) or self.interaction.is_dragging_active:
            pos = event.position()
            stage_changed = self.interaction.on_mouse_move(float(pos.x()), float(pos.y()))
            if stage_changed and QWidget.mouseGrabber() is self:
                self.releaseMouse()
            self.update()
        super().mouseMoveEvent(event)

    def mouseReleaseEvent(self, event) -> None:  # type: ignore[override]
        if event.button() == Qt.MouseButton.LeftButton:
            if QWidget.mouseGrabber() is self:
                self.releaseMouse()
            pos = event.position()
            self.interaction.on_mouse_release(float(pos.x()), float(pos.y()))
            local_pt = self.mapFromGlobal(QCursor.pos())
            alt_down = bool(_USER32.GetAsyncKeyState(0x12) & 0x8000)
            desired_ct, _hover, _ = self.interaction.poll_cursor(
                float(local_pt.x()), float(local_pt.y()), False, alt_down=alt_down
            )
            if desired_ct != self.click_through:
                self.set_click_through(desired_ct)
            self.setCursor(self.interaction.desired_cursor_shape())
            self.update()
            event.accept()
            return
        super().mouseReleaseEvent(event)

    def get_overlay_physical_origin(self) -> tuple[int, int]:
        """Return physical `(left, top)` of the overlay window for exact coordinate mapping."""
        try:
            left, top, _, _ = win32gui.GetWindowRect(int(self.winId()))
            return (int(left), int(top))
        except Exception:
            return (0, 0)

    def get_diagnostics(self) -> dict[str, object]:
        """Return runtime status diagnostics for inspection and testing."""
        hwnd = int(self.winId())
        ex_style = win32gui.GetWindowLong(hwnd, win32con.GWL_EXSTYLE)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        ox, oy = self.get_overlay_physical_origin()
        return {
            "hwnd": hwnd,
            "hwnd_hex": f"0x{hwnd:08X}",
            "ex_style": ex_style,
            "ex_style_hex": f"0x{ex_style:08X}",
            "has_ws_ex_transparent": bool(ex_style & win32con.WS_EX_TRANSPARENT),
            "has_ws_ex_layered": bool(ex_style & win32con.WS_EX_LAYERED),
            "has_ws_ex_toolwindow": bool(ex_style & win32con.WS_EX_TOOLWINDOW),
            "has_ws_ex_noactivate": bool(ex_style & win32con.WS_EX_NOACTIVATE),
            "dpr": dpr,
            "dpi_percent": round(dpr * 100),
            "logical_size": [self.width(), self.height()],
            "physical_origin": [ox, oy],
            "monitor_rect": list(self.window_tracker.monitor_rect),
            "fps": round(self._fps, 2),
            "particle_count": len(self.snow_engine.particles),
            "snow_paused": self.snow_paused,
            "snow_intensity": self.snow_intensity,
            "wind_mode": self.wind_mode,
            "show_taskbar_lights": self.show_taskbar_lights,
            "show_taskbar_snow": self.show_taskbar_snow,
            "show_tree": self.interaction.show_tree,
            "show_snowman": self.interaction.show_snowman,
            "show_window_icicles": self.show_window_icicles,
            "mouse_sweep_enabled": self.mouse_sweep_enabled,
            "window_snow_enabled": self.window_snow_enabled,
            "sound_enabled": self.sound_enabled,
            "power_mode": self.power_mode,
            "on_battery": self._on_battery,
            "effective_power_save": self._effective_power_save,
            "power_save_mode": self.power_save_mode,
            "auto_hide_fullscreen": self.auto_hide_fullscreen,
            "fullscreen_hidden": self._hidden_for_fullscreen,
            "fullscreen_reason": self._fullscreen_reason,
            "gift_menu_visible": self._gift_menu.isVisible(),
            "debug_mode": self.debug_mode,
            "click_through": self.click_through,
            "tracked_window_count": self.window_tracker.tracked_window_count,
            "taskbar_y": round(self._last_taskbar_y, 1),
            "physics": self.snow_physics.get_stats(),
            "interaction": self.interaction.get_stats(),
            "pomodoro_widget": (
                self._pomodoro_widget.get_diagnostics()  # type: ignore[attr-defined]
                if self._pomodoro_widget is not None
                else None
            ),
            "segments": [
                {
                    "hwnd": seg.hwnd,
                    "hwnd_hex": f"0x{seg.hwnd:08X}",
                    "title": seg.title,
                    "class_name": seg.class_name,
                    "x1": seg.x1,
                    "x2": seg.x2,
                    "y": seg.y,
                    "window_rect": list(seg.window_rect),
                }
                for seg in self.window_tracker.segments
            ],
        }

    def paintEvent(self, event) -> None:  # type: ignore[override]
        painter = QPainter(self)
        dpr = max(1.0, float(self.devicePixelRatioF()))
        self.snow_engine.paint(painter, dpr=dpr)
        self.snow_physics.paint(painter, dpr=dpr)
        if self.show_taskbar_snow:
            tree_cx = self.interaction.tree.center_x if self.interaction.show_tree else None
            self.taskbar_icicles.paint(painter, float(self.width()), self._last_taskbar_y, dpr=dpr, tree_center_x=tree_cx)
        if self.show_taskbar_lights:
            self.fairy_lights.paint(painter, float(self.width()), self._last_taskbar_y, dpr=dpr)
        self.interaction.paint(painter, dpr=dpr, show_taskbar_snow=self.show_taskbar_snow)

        if self.debug_mode:
            self._paint_debug_overlay(painter, dpr)

        painter.end()

    def _paint_debug_overlay(self, painter: QPainter, dpr: float) -> None:
        ox, oy = self.get_overlay_physical_origin()
        segments = self.window_tracker.segments

        edge_pen = QPen(QColor(255, 42, 42, 240), 2.0)
        edge_pen.setCapStyle(Qt.PenCapStyle.FlatCap)
        painter.setPen(edge_pen)

        tag_font = QFont("Consolas", 8)
        tag_font.setBold(True)
        painter.setFont(tag_font)
        tag_metrics = QFontMetrics(tag_font)

        for seg in segments:
            lx1 = (seg.x1 - ox) / dpr
            lx2 = (seg.x2 - ox) / dpr
            ly = (seg.y - oy) / dpr
            ly_draw = max(1.0, ly)

            painter.setPen(edge_pen)
            painter.drawLine(QLineF(lx1, ly_draw, lx2, ly_draw))

            if (lx2 - lx1) >= 74.0:
                self._paint_segment_tag(painter, tag_metrics, seg, lx1, ly_draw)

        self._paint_debug_hud(painter, dpr, segments)

    @staticmethod
    def _paint_segment_tag(
        painter: QPainter,
        fm: QFontMetrics,
        seg: VisibleEdgeSegment,
        lx1: float,
        ly_draw: float,
    ) -> None:
        label = f"0x{seg.hwnd:X} y={seg.y}"
        text_w = fm.horizontalAdvance(label)
        text_h = fm.height()
        box = QRectF(lx1 + 4.0, ly_draw + 3.0, text_w + 8.0, text_h + 2.0)
        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(QColor(18, 22, 30, 195))
        painter.drawRoundedRect(box, 3.0, 3.0)
        painter.setPen(QColor(255, 130, 130, 245))
        painter.drawText(box, Qt.AlignmentFlag.AlignCenter, label)

    def _paint_debug_hud(
        self,
        painter: QPainter,
        dpr: float,
        segments: list[VisibleEdgeSegment],
    ) -> None:
        hud_font = QFont("Consolas", 9)
        painter.setFont(hud_font)
        fm = QFontMetrics(hud_font)

        lines = [
            (
                f"DEBUG MODE | FPS: {self._fps:5.1f} | DPI: {round(dpr * 100)}% ({dpr:.2f}x) "
                f"| Flakes: {len(self.snow_engine.particles)}"
            ),
            (
                f"Segments: {len(segments)} | Windows: {self.window_tracker.tracked_window_count} "
                f"| Clumps: {len(self.snow_physics.clumps)} | Spray: {len(self.snow_physics.spray)} "
                f"| CT: {'ON' if self.click_through else 'OFF'} | Hover: {self.interaction.hover_target or '-'}"
            ),
        ]

        max_rows = 8
        for seg in segments[:max_rows]:
            short_title = (seg.title[:26] + "...") if len(seg.title) > 29 else (seg.title or seg.class_name)
            lines.append(f"0x{seg.hwnd:08X}  y={seg.y:<4d} [{seg.x1}..{seg.x2}]  {short_title}")
        if len(segments) > max_rows:
            lines.append(f"... (+{len(segments) - max_rows} more segments)")

        line_h = fm.height() + 2
        max_w = max(fm.horizontalAdvance(line) for line in lines)
        hud_x = 14.0
        hud_y = 26.0
        panel_rect = QRectF(hud_x, hud_y, max_w + 20.0, len(lines) * line_h + 14.0)

        painter.setPen(QPen(QColor(255, 68, 68, 220), 1.2))
        painter.setBrush(QColor(14, 18, 26, 232))
        painter.drawRoundedRect(panel_rect, 6.0, 6.0)

        y_cursor = hud_y + 7.0 + fm.ascent()
        for idx, text in enumerate(lines):
            painter.setPen(QColor(255, 110, 110, 255) if idx == 0 else QColor(232, 238, 248, 248))
            painter.drawText(
                QRectF(hud_x + 10.0, y_cursor - fm.ascent(), max_w + 4.0, line_h),
                Qt.AlignmentFlag.AlignLeft,
                text,
            )
            y_cursor += line_h
