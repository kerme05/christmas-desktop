"""Application entrypoint for the interactive Christmas desktop overlay."""

from __future__ import annotations

import argparse
import json
import math
from pathlib import Path
import sys

from src.window_tracker import enable_dpi_awareness

# Configure Per-Monitor V2 DPI awareness before creating QApplication.
enable_dpi_awareness()

from PyQt6.QtCore import QPoint, QPointF, Qt, QTimer
from PyQt6.QtGui import QColor, QCursor, QGuiApplication, QIcon, QImage, QPainter, QPen, QPixmap
from PyQt6.QtWidgets import QApplication, QSystemTrayIcon

from src.config import CONFIG_PATH, DebouncedConfigSaver, load_config
from src.hotkey_dialog import HotkeyRecorderDialog
from src.overlay import (
    DesktopOverlay,
    GlobalHotkeyFilter,
    HOTKEY_ID_DEBUG,
    HOTKEY_ID_POMODORO,
    HOTKEY_ID_SNOWMAN,
)
from src.pomodoro_widget import PomodoroWidget
from src.snooze_widget import SnoozePickerPopup
from src.tray_menu import ModernTrayMenu


def _render_snowflake_pixmap(px_size: int) -> QPixmap:
    """Render a delicate white hexagonal snowflake onto a transparent square pixmap."""
    img = QImage(px_size, px_size, QImage.Format.Format_ARGB32_Premultiplied)
    img.fill(Qt.GlobalColor.transparent)

    painter = QPainter(img)
    painter.setRenderHint(QPainter.RenderHint.Antialiasing, True)

    cx = px_size * 0.5
    cy = px_size * 0.5
    arm = px_size * 0.37
    stroke = max(1.3, px_size * 0.068)
    branch_stroke = max(1.0, stroke * 0.78)
    sin52 = math.sin(math.radians(52.0))
    cos52 = math.cos(math.radians(52.0))

    def _draw_branches(color: QColor, offset_x: float, offset_y: float, extra_w: float) -> None:
        painter.save()
        painter.translate(cx + offset_x, cy + offset_y)
        main_pen = QPen(color, stroke + extra_w)
        main_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        main_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
        sub_pen = QPen(color, branch_stroke + extra_w)
        sub_pen.setCapStyle(Qt.PenCapStyle.RoundCap)
        sub_pen.setJoinStyle(Qt.PenJoinStyle.RoundJoin)

        for k in range(6):
            painter.save()
            painter.rotate(k * 60.0)
            painter.setPen(main_pen)
            painter.drawLine(QPointF(0.0, 0.0), QPointF(0.0, -arm))

            painter.setPen(sub_pen)
            for frac, bfrac in ((0.44, 0.24), (0.72, 0.30)):
                by = -arm * frac
                blen = arm * bfrac
                painter.drawLine(QPointF(0.0, by), QPointF(-blen * sin52, by - blen * cos52))
                painter.drawLine(QPointF(0.0, by), QPointF(blen * sin52, by - blen * cos52))
            painter.restore()

        painter.setPen(Qt.PenStyle.NoPen)
        painter.setBrush(color)
        painter.drawEllipse(QPointF(0.0, 0.0), stroke * 0.65, stroke * 0.65)
        painter.restore()

    # Subtle drop-shadow outline so the white snowflake remains legible on light or dark taskbars.
    _draw_branches(QColor(15, 23, 42, 115), 0.0, max(0.8, px_size * 0.028), max(0.6, px_size * 0.02))
    _draw_branches(QColor(255, 255, 255, 255), 0.0, 0.0, 0.0)
    painter.end()
    return QPixmap.fromImage(img)


def create_tray_icon() -> QIcon:
    """Build a crisp multi-resolution white hexagonal snowflake system tray icon."""
    icon = QIcon()
    for sz in (24, 32, 48, 64):
        icon.addPixmap(_render_snowflake_pixmap(sz))
    return icon


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Christmas Desktop Transparent Snow Overlay")
    parser.add_argument("--debug", action="store_true", help="Start with visible red window-edge debug lines.")
    parser.add_argument("--start-snowman", action="store_true", help="Spawn the snowball-rolling mini-game on start.")
    parser.add_argument("--trace-input", action="store_true", help="Log hover/press/drag/release events to stdout.")
    parser.add_argument("--flakes", type=int, default=None, help="Override snowfall particle count.")
    parser.add_argument("--config", type=str, default=None, help="Optional custom config JSON path.")
    parser.add_argument("--icicle-delay", type=float, default=None, help="Override stationary icicle growth delay (s).")
    parser.add_argument("--pomodoro-seconds", type=float, default=None, help="Override Pomodoro timer duration (s).")
    parser.add_argument("--gift-interval-seconds", type=float, default=None, help="Override companion gift drop interval (s).")
    parser.add_argument("--start-pomodoro", action="store_true", help="Start Pomodoro timer immediately on launch.")
    parser.add_argument("--expand-pomodoro", action="store_true", help="Expand the Pomodoro widget card on launch.")
    parser.add_argument("--fly-sleigh", action="store_true", help="Trigger an immediate reindeer sleigh flyby on launch.")
    parser.add_argument("--open-soundscape", action="store_true", help="Open Pomodoro card on the White Noise Mixer tab.")
    parser.add_argument("--open-journal", action="store_true", help="Open Pomodoro card on the Winter Journal tab.")
    parser.add_argument("--open-snooze", action="store_true", help="Open the DawnUI 07·36 Snooze Picker popup.")
    parser.add_argument("--open-hotkeys", action="store_true", help="Open the DawnUI 07·16 Hotkey Recorder dialog.")
    parser.add_argument("--simulate-battery", action="store_true", help="Simulate unplugged battery power state.")
    parser.add_argument("--simulate-ac", action="store_true", help="Simulate plugged-in AC power state.")
    parser.add_argument("--open-menu", action="store_true", help="Open the custom rounded tray menu after launch.")
    parser.add_argument(
        "--open-submenu",
        type=str,
        default=None,
        help="Open the custom tray menu expanded to a submenu key (e.g. snow_intensity, decorations).",
    )
    parser.add_argument("--duration", type=float, default=None, help="Optional auto-exit timeout in seconds.")
    parser.add_argument(
        "--status-file",
        type=str,
        default=None,
        help="Optional JSON file path to write runtime overlay diagnostics.",
    )
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)
    config_path = Path(args.config) if args.config else CONFIG_PATH
    cfg = load_config(config_path)

    QApplication.setHighDpiScaleFactorRoundingPolicy(Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication(sys.argv)
    app.setQuitOnLastWindowClosed(False)
    app.setApplicationName("ChristmasDesktop")

    sim_bat: bool | None = True if args.simulate_battery else (False if args.simulate_ac else None)
    saver = DebouncedConfigSaver(cfg, path=config_path, delay_ms=350, parent=app)
    overlay = DesktopOverlay(
        particle_count=args.flakes,
        debug_mode=(True if args.debug else None),
        trace_input=args.trace_input,
        icicle_still_threshold=args.icicle_delay,
        pomodoro_seconds=args.pomodoro_seconds,
        gift_interval_seconds=args.gift_interval_seconds,
        simulate_battery=sim_bat,
        config=cfg,
    )

    def _on_ambient_changed(track: str, vol: float) -> None:
        if track == "__auto__":
            auto_val = float(vol) >= 0.5
            cfg.ambient_auto_with_focus = auto_val
            overlay.soundscape.set_auto_with_focus(auto_val)
        elif track in ("fireplace", "wind", "musicbox"):
            val = round(max(0.0, min(1.0, float(vol))), 4)
            setattr(cfg, f"ambient_{track}", val)
            overlay.soundscape.set_track_volume(track, val)
        saver.schedule()
        tray_menu.refresh_display()

    def _on_ambient_preview(active: bool) -> None:
        overlay.soundscape.set_preview_active(active)

    def _on_self_note_saved(txt: str) -> None:
        cleaned = str(txt).strip()[:40]
        cfg.next_self_note = cleaned
        overlay.interaction.gift_manager.set_next_self_note(cleaned)
        saver.schedule()

    pomodoro_widget = PomodoroWidget(
        timer=overlay.interaction.pomodoro,
        cfg=cfg,
        on_toggle_focus=overlay.toggle_pomodoro,
        on_reset_focus=overlay.reset_pomodoro,
        on_ambient_changed=_on_ambient_changed,
        on_ambient_preview_toggled=_on_ambient_preview,
        on_replay_note=overlay.replay_gift_note,
        on_self_note_saved=_on_self_note_saved,
    )
    overlay.set_pomodoro_widget(pomodoro_widget)

    snooze_picker = SnoozePickerPopup()
    hotkey_dialog = HotkeyRecorderDialog(cfg=cfg)

    def _screen_bottom_anchor() -> QPoint:
        cursor_pt = QCursor.pos()
        screen = QGuiApplication.screenAt(cursor_pt) or QGuiApplication.primaryScreen()
        if screen is not None:
            avail = screen.availableGeometry()
            return QPoint(avail.right() - 150, avail.bottom() - 8)
        return cursor_pt

    def _open_snooze_picker() -> None:
        hotkey_dialog.close_dialog(animate=False)
        snooze_picker.popup_at(_screen_bottom_anchor(), animate=True)

    def _open_hotkey_dialog() -> None:
        snooze_picker.close_popup(animate=False)
        hotkey_dialog.popup_at(_screen_bottom_anchor(), animate=True)

    tray_menu = ModernTrayMenu(
        cfg=cfg,
        overlay=overlay,
        saver=saver,
        on_quit=app.quit,
        pomodoro_widget=pomodoro_widget,
        on_open_snooze=_open_snooze_picker,
        on_open_hotkeys=_open_hotkey_dialog,
    )
    overlay.set_menu_open_checker(
        lambda: tray_menu.is_any_visible() or snooze_picker.isVisible() or hotkey_dialog.isVisible()
    )

    def _on_pomo_widget_settings() -> None:
        saver.schedule()
        tray_menu.refresh_display()

    def _on_pomo_widget_moved(ax: float, ay: float) -> None:
        cfg.pomodoro_x = round(float(ax), 2)
        cfg.pomodoro_y = round(float(ay), 2)
        saver.schedule()

    def _on_pomo_vis_changed(visible: bool) -> None:
        cfg.show_pomodoro_widget = bool(visible)
        saver.schedule()
        tray_menu.refresh_display()

    pomodoro_widget.settings_changed.connect(_on_pomo_widget_settings)
    pomodoro_widget.position_changed.connect(_on_pomo_widget_moved)
    pomodoro_widget.visibility_changed.connect(_on_pomo_vis_changed)
    pomodoro_widget.state_changed.connect(tray_menu.refresh_display)

    def _on_debug_changed(enabled: bool) -> None:
        cfg.debug_mode = bool(enabled)
        saver.schedule()
        tray_menu.refresh_display()

    def _on_tree_moved(cx: float) -> None:
        cfg.tree_custom_x = round(float(cx), 2)
        saver.schedule()

    def _on_snowman_completed(sx: float) -> None:
        cfg.snowman_completed_x = round(float(sx), 2)
        saver.schedule()

    def _on_snowman_vis_changed(visible: bool) -> None:
        cfg.show_snowman = bool(visible)
        saver.schedule()
        tray_menu.refresh_display()

    def _on_gifts_changed() -> None:
        cfg.collected_gifts = overlay.interaction.gift_manager.to_config_list()
        saver.schedule()
        tray_menu.refresh_display()

    def _on_pomodoro_changed() -> None:
        tray_menu.refresh_display()
        saver.schedule()

    def _on_note_opened(_text: str) -> None:
        cfg.opened_note_history = list(overlay.interaction.gift_manager.opened_note_history)
        pomodoro_widget.refresh_journal()
        saver.schedule()

    def _on_self_note_consumed() -> None:
        cfg.next_self_note = ""
        pomodoro_widget.refresh_journal()
        saver.schedule()

    def _on_snooze_requested(secs: float) -> None:
        overlay.start_snooze(float(secs))
        tray_menu.refresh_display()

    def _format_tooltip() -> str:
        return (
            f"Christmas Desktop (点击打开菜单 | {cfg.hotkey_snowman} 堆雪人 | "
            f"{cfg.hotkey_debug} 调试线 | {cfg.hotkey_pomodoro} 番茄钟)"
        )

    def _on_hotkeys_changed(bindings: dict[str, str]) -> None:
        if "hotkey_snowman" in bindings:
            cfg.hotkey_snowman = str(bindings["hotkey_snowman"])
        if "hotkey_debug" in bindings:
            cfg.hotkey_debug = str(bindings["hotkey_debug"])
        if "hotkey_pomodoro" in bindings:
            cfg.hotkey_pomodoro = str(bindings["hotkey_pomodoro"])
        overlay.rebind_hotkeys(
            {
                HOTKEY_ID_SNOWMAN: cfg.hotkey_snowman,
                HOTKEY_ID_DEBUG: cfg.hotkey_debug,
                HOTKEY_ID_POMODORO: cfg.hotkey_pomodoro,
            }
        )
        tray.setToolTip(_format_tooltip())
        tray_menu.refresh_display()
        saver.schedule()

    def _toggle_pomodoro_hotkey() -> None:
        cfg.show_pomodoro_widget = not cfg.show_pomodoro_widget
        overlay.set_show_pomodoro_widget(cfg.show_pomodoro_widget)
        saver.schedule()
        tray_menu.refresh_display()

    overlay.debug_mode_changed.connect(_on_debug_changed)
    overlay.tree_custom_x_changed.connect(_on_tree_moved)
    overlay.snowman_completed_x_changed.connect(_on_snowman_completed)
    overlay.snowman_visibility_changed.connect(_on_snowman_vis_changed)
    overlay.gifts_changed.connect(_on_gifts_changed)
    overlay.pomodoro_changed.connect(_on_pomodoro_changed)
    overlay.note_opened.connect(_on_note_opened)
    overlay.self_note_consumed.connect(_on_self_note_consumed)
    overlay.snooze_state_changed.connect(lambda _s: tray_menu.refresh_display())
    snooze_picker.snooze_requested.connect(_on_snooze_requested)
    hotkey_dialog.hotkeys_changed.connect(_on_hotkeys_changed)

    hotkey_filter = GlobalHotkeyFilter(
        {
            HOTKEY_ID_DEBUG: overlay.toggle_debug_mode,
            HOTKEY_ID_SNOWMAN: overlay.start_snowman_builder,
            HOTKEY_ID_POMODORO: _toggle_pomodoro_hotkey,
        }
    )
    app.installNativeEventFilter(hotkey_filter)

    tray = QSystemTrayIcon(create_tray_icon(), parent=app)
    tray.setToolTip(_format_tooltip())
    tray.setContextMenu(None)

    def _resolve_tray_anchor() -> QPoint:
        cursor_pt = QCursor.pos()
        tray_geom = tray.geometry()
        if tray_geom.isValid() and tray_geom.width() > 0 and tray_geom.height() > 0:
            if tray_geom.adjusted(-36, -36, 36, 36).contains(cursor_pt):
                return QPoint(cursor_pt.x(), tray_geom.top())
            return QPoint(tray_geom.center().x(), tray_geom.top())
        return cursor_pt

    def _on_tray_activated(reason: QSystemTrayIcon.ActivationReason) -> None:
        if reason in (
            QSystemTrayIcon.ActivationReason.Trigger,
            QSystemTrayIcon.ActivationReason.Context,
        ):
            if tray_menu.is_any_visible():
                tray_menu.close_all()
            else:
                tray_menu.popup_at(_resolve_tray_anchor(), animate=True)

    tray.activated.connect(_on_tray_activated)
    tray.show()

    overlay.show()
    overlay.register_hotkeys()
    pomodoro_widget.place_default(overlay.interaction.tree.bounding_rect())
    if cfg.show_pomodoro_widget:
        pomodoro_widget.show()
        pomodoro_widget.assert_topmost()
    if args.start_snowman:
        QTimer.singleShot(150, overlay.start_snowman_builder)
    if args.start_pomodoro:
        QTimer.singleShot(240, overlay.toggle_pomodoro)
    if args.expand_pomodoro:
        QTimer.singleShot(280, lambda: pomodoro_widget.expand(animate=False))
    if args.fly_sleigh:
        QTimer.singleShot(180, overlay.trigger_sleigh_flyby)
    if args.open_soundscape:
        QTimer.singleShot(280, lambda: overlay.open_pomodoro_widget(tab_key="sound"))
    if args.open_journal:
        QTimer.singleShot(280, lambda: overlay.open_pomodoro_widget(tab_key="journal"))
    if args.open_snooze:
        QTimer.singleShot(340, _open_snooze_picker)
    if args.open_hotkeys:
        QTimer.singleShot(340, _open_hotkey_dialog)

    if args.open_menu or args.open_submenu:
        def _open_initial_menu() -> None:
            screen = QGuiApplication.primaryScreen()
            if screen is not None:
                avail = screen.availableGeometry()
                anchor = QPoint(avail.right() - 120, avail.bottom() + 4)
            else:
                anchor = QPoint(1500, 1020)
            tray_menu.popup_at(anchor, animate=False)
            if args.open_submenu:
                tray_menu.open_submenu_by_key(args.open_submenu, animate=False)

        QTimer.singleShot(420, _open_initial_menu)

    def _dump_status() -> None:
        if not args.status_file:
            return
        payload = overlay.get_diagnostics()
        payload["menu"] = tray_menu.get_geometry_info()
        payload["config_dirty"] = saver.is_dirty
        payload["config_write_count"] = saver.write_count
        out_path = Path(args.status_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        tmp_path = out_path.with_suffix(".tmp")
        tmp_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2), encoding="utf-8")
        tmp_path.replace(out_path)

    status_timer: QTimer | None = None
    if args.status_file:
        status_timer = QTimer(overlay)
        status_timer.setInterval(300)
        status_timer.timeout.connect(_dump_status)
        status_timer.start()
        QTimer.singleShot(450, _dump_status)

    if args.duration is not None and args.duration > 0:
        QTimer.singleShot(int(args.duration * 1000), app.quit)

    def _cleanup() -> None:
        if status_timer is not None:
            status_timer.stop()
        overlay.soundscape.stop_all()
        snooze_picker.close_popup(animate=False)
        hotkey_dialog.close_dialog(animate=False)
        tray_menu.close_all(animate=False)
        overlay._gift_menu.close_menu(animate=False)
        pomodoro_widget.hide()
        saver.flush()
        _dump_status()
        overlay.unregister_hotkeys()
        tray.hide()

    app.aboutToQuit.connect(_cleanup)
    return app.exec()


if __name__ == "__main__":
    raise SystemExit(main())
